"""v1.0.4 live fixes of the conversation lane (09:31-09:44 audit): every case runs on the recording FakeMac.

Window intents never end silent, close-all, STT repetition drops, social phrases, composer send, chat channels,
typing, the Trash, wallpaper restore and undo (persisted backup), local answers, timers, "open the <app>", quit.
"""

from __future__ import annotations

import asyncio
import pathlib
from typing import Any

import pytest

from core import conversation as conv
from core.conversation import WorkingMemory, is_repetition_hallucination, is_social, dedupe_repeated_sentence
from tests.test_conversation import FakeMac, make_lane, run, say


class Mac104(FakeMac):
    """FakeMac plus the v1.0.4 effects: the focused text field, Bip's HUD timers, Trash phrases, the screenshot folder."""

    def __init__(self, **kw: Any) -> None:
        super().__init__(**kw)
        self.field: dict[str, Any] | None = {"role": "AXTextArea", "editable": True, "value": ""}
        self.send_clears = True
        self.timers: list[str] = []
        self.cancelled: list[str] = []
        self.desktop_phrases: list[str] = []
        self.shot_on_disk = ""
        self.disk_backup = False
        self.last_photo: tuple[str, float] | None = None

    def remember_image(self, path: str) -> None:
        import time as _t

        self.last_photo = (path, _t.time())

    def last_image(self) -> tuple[str, float] | None:
        return self.last_photo

    async def tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        if name == "type_raw":
            self.calls.append((name, dict(args)))
            if self.field is not None:
                self.field["value"] += str(args["text"])
            return {"ok": True}
        if name == "start_timer":
            self.calls.append((name, dict(args)))
            self.timers.append(f"tm_{len(self.timers)}")
            return {"ok": True}
        if name == "press_keys" and args.get("keys") == "return":
            self.calls.append((name, dict(args)))
            if self.field is not None and self.send_clears:
                self.field["value"] = ""
            return {"ok": True}
        if name == "press_keys" and args.get("keys") == "cmd+k":
            self.calls.append((name, dict(args)))
            return {"ok": True}
        return await super().tool(name, args)

    async def focused_field(self, app: str) -> dict[str, Any] | None:
        return dict(self.field) if self.field is not None else None

    async def cancel_timers(self, *, every: bool) -> int:
        targets = list(self.timers) if every else self.timers[-1:]
        self.cancelled += targets
        self.timers = [t for t in self.timers if t not in targets]
        return len(targets)

    async def desktop(self, phrase: str) -> dict[str, Any] | None:
        if "trash" in phrase:
            self.desktop_phrases.append(phrase)
            return {"ok": True}
        return await super().desktop(phrase)

    async def latest_screenshot(self) -> str:
        return self.shot_on_disk

    async def has_wallpaper_backup(self) -> bool:
        return self.disk_backup


def _tools(mac: FakeMac) -> list[tuple[str, dict[str, Any]]]:
    return [c for c in mac.calls if c[0] not in {"smart_scroll"}]


# ---------------------------------------------------------------------------------------------------------------
# (e) window intents never end as silent no-ops; (h) close all windows
# ---------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "chain",
    [
        ["close the window"],
        ["open one more window"],
        ["open a window", "one more one more", "and one more", "and one more"],
        ["Yeah, can you close the window please"],
        ["close all the windows"],
        ["close all the chrome windows"],
    ],
)
def test_e_window_intents_act_or_speak_never_silent(chain: list[str]) -> None:
    mac = Mac104()
    lane, model, traces, spoken = make_lane(mac)
    for utt in chain:
        before = len(spoken)
        out = run(say(lane, utt))
        assert out is not None, utt  # the lane owns it: never the model, never the legacy path
        assert out["tools"] or len(spoken) > before, (utt, out)
        assert out["steps"] and all(s["tool"] for s in out["steps"]), out
    assert model.texts == []
    assert traces[-1]["steps"]  # the trace a tester reads has its steps (09:36: "steps []" was the missing key)


def test_e_a_window_intent_with_no_tool_and_no_line_becomes_a_spoken_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    mac = Mac104()
    lane, _model, _traces, spoken = make_lane(mac)

    async def _noop(act: conv.Action) -> bool:
        return True  # a regression that returns early without the chord

    monkeypatch.setattr(lane.executor, "run", _noop)
    out = run(say(lane, "open one more window"))
    assert out["status"] == "error" and spoken and len(spoken[0].split()) <= 10


def test_h_close_all_chrome_windows_closes_every_window_by_id_never_quits_or_clicks() -> None:
    mac = Mac104()
    lane, model, *_ = make_lane(mac)
    run(say(lane, "open a window one more"))
    assert len(mac.windows) == 3
    out = run(say(lane, "close all the chrome windows"))
    assert mac.windows == [] and len(mac.closed_by_id) == 3
    assert out["model_calls"] == 0 and "quit_app" not in [c[0] for c in mac.calls] and "click" not in [c[0] for c in mac.calls]
    out = run(say(lane, "close all windows in chrome"))
    assert out["status"] == "error"  # nothing left: a plain line, not a silent ok


# ---------------------------------------------------------------------------------------------------------------
# item 2: STT repetition hallucinations and repeated sentences
# ---------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "utt",
    [
        "Tuesday Tuesday Tuesday Tuesday Tuesday Tuesday",
        "1.5% 1.5% 1.5% 1.5% 1.5%",
        "thank you so much thank you so much thank you so much thank you so much",
        "the the the the the the the the the",
    ],
)
def test_h1_h3_stt_repetitions_are_dropped_silently(utt: str) -> None:
    assert is_repetition_hallucination(utt)
    mac = Mac104()
    lane, model, _traces, spoken = make_lane(mac)
    out = run(say(lane, utt))
    assert out is not None and out["tools"] == [] and model.texts == [] and spoken == []
    assert out["segments"][0]["kind"] == "dropped"


@pytest.mark.parametrize("utt", ["one more one more one more one more", "scroll down scroll down scroll down scroll down", "open a window"])
def test_real_repeats_are_not_hallucinations(utt: str) -> None:
    assert not is_repetition_hallucination(utt)


def test_m12_verbatim_repeated_sentence_runs_once() -> None:
    assert dedupe_repeated_sentence("Can you please close the window? Can you please close the window") == "Can you please close the window?"
    mac = Mac104()
    lane, *_ = make_lane(mac)
    run(say(lane, "open a window one more"))
    out = run(say(lane, "Can you please close the window? Can you please close the window"))
    assert [s["kind"] for s in out["segments"]] == ["window_close"]
    assert len(mac.windows) == 2


# ---------------------------------------------------------------------------------------------------------------
# 09:40: social phrases never act
# ---------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("utt", ["thank you", "Thanks!", "Great. Um. Thank you", "cool", "ok", "nice", "um", "perfect, thanks"])
def test_social_phrases_never_act_quiet_is_silent_talkative_says_anytime(utt: str) -> None:
    assert is_social(utt)
    for mode, want in (("quiet", []), ("talkative", ["Anytime!"])):
        mac = Mac104()
        lane, model, _traces, spoken = make_lane(mac, mode=mode)
        n = len(mac.calls)
        out = run(say(lane, utt))
        assert out is not None and out["tools"] == [] and len(mac.calls) == n and model.texts == []
        assert spoken == want


@pytest.mark.parametrize("utt", ["close it", "open slack", "thank you open slack", "great, close the window"])
def test_commands_are_not_social(utt: str) -> None:
    assert not is_social(utt)


# ---------------------------------------------------------------------------------------------------------------
# items 3 / a: send, chat channels, typing
# ---------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("utt", ["send it", "send the message", "send this message", "press send", "you can send", "send it now"])
def test_send_presses_return_when_the_focused_field_holds_text_and_verifies_it_emptied(utt: str) -> None:
    mac = Mac104()
    mac.field = {"role": "AXTextArea", "editable": True, "value": "hello there"}
    lane, model, _traces, spoken = make_lane(mac)
    out = run(say(lane, utt))
    assert out is not None and ("press_keys", {"keys": "return"}) in mac.calls and out["status"] == "ok"
    assert model.texts == [] and spoken == []


def test_send_with_an_empty_field_or_a_composer_that_keeps_the_text_says_so() -> None:
    mac = Mac104()
    lane, _model, _traces, spoken = make_lane(mac)
    run(say(lane, "send it"))
    assert ("press_keys", {"keys": "return"}) not in mac.calls and spoken == ["Couldn't send it."]
    mac.field = {"role": "AXTextArea", "editable": True, "value": "draft"}
    mac.send_clears = False
    run(say(lane, "send the message"))
    assert spoken[-1] == "Couldn't send it."


def test_send_in_a_people_app_confirms_when_bip_typed_the_text_in_this_utterance() -> None:
    mac = Mac104(front="Slack")
    mac.running.append("Slack")
    lane, _model, _traces, spoken = make_lane(mac)
    out = run(say(lane, "type see you at five then send it"))
    assert [s["kind"] for s in out["segments"]] == ["type_text", "send_composer"]
    assert ("press_keys", {"keys": "return"}) not in mac.calls and spoken == ["Send it?"]
    run(say(lane, "yes"))
    assert ("press_keys", {"keys": "return"}) in mac.calls and mac.field["value"] == ""


def test_send_in_slack_of_text_the_user_typed_needs_no_confirm() -> None:
    mac = Mac104(front="Slack")
    mac.field = {"role": "AXTextArea", "editable": True, "value": "my own words"}
    lane, *_ = make_lane(mac)
    run(say(lane, "send it"))
    assert ("press_keys", {"keys": "return"}) in mac.calls


@pytest.mark.parametrize(
    ("utt", "name"),
    [("open the general channel", "general"), ("go to the random channel in slack", "random"),
     ("open design in slack", "design"), ("message anna in slack", "anna"), ("choose the dev channel", "dev")],
)
def test_slack_channels_go_through_the_quick_switcher(utt: str, name: str) -> None:
    mac = Mac104(front="Slack")
    mac.running.append("Slack")
    lane, model, *_ = make_lane(mac)
    run(say(lane, utt))
    seq = [c for c in mac.calls if c[0] in {"press_keys", "type_raw"}]
    assert seq == [("press_keys", {"keys": "cmd+k"}), ("type_raw", {"text": name, "submit": False}), ("press_keys", {"keys": "return"})]
    assert model.texts == []


def test_type_x_types_only_x() -> None:
    mac = Mac104(front="Notes")
    lane, model, *_ = make_lane(mac)
    planned = lane.plan("type hello world")
    assert planned[0].action.kind == "type_text" and planned[0].action.args == {"text": "hello world"}
    run(say(lane, "type hello world then send it"))
    assert [c for c in mac.calls if c[0] == "type_raw"] == [("type_raw", {"text": "hello world", "submit": False})]
    assert model.texts == []


# ---------------------------------------------------------------------------------------------------------------
# item 4: Trash, screenshot -> wallpaper, quit
# ---------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("utt", ["open the trash bin", "open the recycle bin", "show me the bin", "go to the trash can"])
def test_c2_trash_aliases_open_the_trash(utt: str) -> None:
    mac = Mac104(front="Finder")
    lane, *_ = make_lane(mac)
    out = run(say(lane, utt))
    assert out is not None and mac.desktop_phrases == ["open the trash"]


@pytest.mark.parametrize(
    ("utt", "phrase"),
    [("recover the first file", "restore the first file from the trash"), ("put back the first file", "restore the first file from the trash"),
     ("restore it", "recover the file from the trash"), ("recover it from the trash", "recover the file from the trash")],
)
def test_m9_restore_from_trash_uses_the_existing_recover_route(utt: str, phrase: str) -> None:
    mac = Mac104(front="Finder")
    lane, *_ = make_lane(mac)
    run(say(lane, "open the recycle bin"))
    run(say(lane, utt))
    assert mac.desktop_phrases[-1] == phrase


@pytest.mark.parametrize("utt", ["put the last screenshot as the wallpaper", "set the screenshot as my wallpaper", "make the latest screenshot the background"])
def test_c3_latest_screenshot_becomes_the_wallpaper(utt: str) -> None:
    mac = Mac104()
    mac.shot_on_disk = "/Users/x/Desktop/Screenshot 1.png"
    lane, model, *_ = make_lane(mac)
    out = run(say(lane, utt))
    assert out is not None and mac.wallpaper == "/Users/x/Desktop/Screenshot 1.png" and model.texts == []


def test_c5_quit_x_parses_as_quit_never_open() -> None:
    """Single 'quit X' keeps the legacy route (risky apps confirm, G25); the grammar itself never reads it as open."""
    mac = Mac104()
    mac.running.append("Slack")
    lane, *_ = make_lane(mac)
    planned = lane.plan("quit slack")
    assert planned[0].action is not None and planned[0].action.kind == "quit_apps"
    run(say(lane, "quit slack"))
    assert ("open_app", {"app": "Slack"}) not in mac.calls and "Slack" not in mac.running


def test_g_open_the_app_with_an_article_opens_the_app() -> None:
    mac = Mac104(front="Finder")
    lane, *_ = make_lane(mac)
    out = run(say(lane, "Open the Chrome"))
    assert out is not None and out["segments"][0]["args"]["app"] == "Google Chrome"
    assert not any(c[0] == "open_url" for c in mac.calls)


# ---------------------------------------------------------------------------------------------------------------
# 09:40: wallpaper restore in every phrasing, "put it back" undoes Bip's last reversible action, persisted backup
# ---------------------------------------------------------------------------------------------------------------

RESTORE_PHRASES = [
    "put back the previous wallpaper", "put back the old wallpaper", "put back the original wallpaper", "restore my wallpaper",
    "change the wallpaper back", "undo the wallpaper", "previous wallpaper", "old wallpaper back", "the wallpaper back please",
    "go back to my wallpaper", "Yeah, I mean, can you put back the previous wallpaper", "put the wallpaper back",
    "can you put my old walpaper back", "bring back my background",
]


@pytest.mark.parametrize("utt", RESTORE_PHRASES)
def test_every_wallpaper_restore_phrasing_is_claimed(utt: str) -> None:
    mac = Mac104()
    lane, model, *_ = make_lane(mac)
    run(say(lane, "take a screenshot"))
    run(say(lane, "put it as wallpaper"))
    assert mac.wallpaper != "W0"
    out = run(say(lane, utt))
    assert out is not None and mac.wallpaper == "W0", utt
    assert model.texts == [] and "media_control" not in [c[0] for c in mac.calls]


@pytest.mark.parametrize("utt", ["put it back", "change it back", "undo that", "revert it", "I actually can can you put it back please"])
def test_put_it_back_after_a_wallpaper_change_restores_it(utt: str) -> None:
    mac = Mac104()
    lane, model, *_ = make_lane(mac)
    run(say(lane, "take a screenshot"))
    run(say(lane, "put it as wallpaper"))
    out = run(say(lane, utt))
    assert out is not None and mac.wallpaper == "W0" and model.texts == [], utt
    assert not any(c[0] == "arrange_window" for c in mac.calls)


def test_put_it_back_undoes_the_last_reversible_action_volume() -> None:
    mac = Mac104(volume=20)
    lane, *_ = make_lane(mac)
    run(say(lane, "open a window"))
    run(say(lane, "set the volume to 60"))
    run(say(lane, "put it back"))
    assert mac.volume_level == 20


def test_undo_with_nothing_of_bips_falls_through_and_a_persisted_backup_restores() -> None:
    mac = Mac104()
    lane, model, _traces, spoken = make_lane(mac)
    lane.begin_turn("undo that")
    assert run(lane.handle("undo that")) is None  # nothing of Bip's: the existing route presses cmd+z (M18/N10)
    mac.disk_backup = True  # a backup persisted before a daemon restart

    async def _restore() -> dict[str, Any]:
        mac.wallpaper = "W0-restored"
        return {"ok": True}

    mac.restore_wallpaper = _restore  # type: ignore[method-assign]
    run(say(lane, "put it back"))
    assert mac.wallpaper == "W0-restored"


def test_restore_without_any_backup_says_a_natural_line() -> None:
    mac = Mac104()
    lane, _model, _traces, spoken = make_lane(mac)
    run(say(lane, "put back the previous wallpaper"))
    assert spoken == ["I don't remember your old wallpaper, sorry!"]


def test_wallpaper_backup_persists_on_disk_and_clears(tmp_path: pathlib.Path) -> None:
    conv.save_wallpaper_backup(tmp_path, b"<plist/>", ["/Users/x/Pictures/mine.heic"])
    plist, paths = conv.load_wallpaper_backup(tmp_path)
    assert plist == b"<plist/>" and paths == ["/Users/x/Pictures/mine.heic"]
    conv.clear_wallpaper_backup(tmp_path)
    assert conv.load_wallpaper_backup(tmp_path) == (None, [])
    assert conv.load_wallpaper_backup(tmp_path / "missing") == (None, [])


def test_daemon_effects_restore_reads_the_persisted_backup(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A fresh DaemonEffects (after a restart) finds the backup; the live write itself stays off under pytest."""
    fx = conv.DaemonEffects.__new__(conv.DaemonEffects)
    fx._wall_prev, fx._wall_plist = [], None
    monkeypatch.setattr(fx, "_wall_backup_dir", lambda: tmp_path, raising=False)
    assert run(fx.has_wallpaper_backup()) is False
    conv.save_wallpaper_backup(tmp_path, b"<plist/>", ["/a.heic"])
    assert run(fx.has_wallpaper_backup()) is True


# ---------------------------------------------------------------------------------------------------------------
# 09:36 b, c: local answers
# ---------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("utt", ["what can you do", "So what else can you do?", "what can you help me with"])
def test_b_capabilities_answered_locally_in_20_words(utt: str) -> None:
    mac = Mac104()
    lane, model, _traces, spoken = make_lane(mac)
    run(say(lane, utt))
    assert model.texts == [] and len(spoken) == 1 and len(spoken[0].split()) <= 20


@pytest.mark.parametrize(
    ("utt", "want"),
    [("can you see slack", "Yep, Slack is open."), ("is slack open", "Yep, Slack is open."), ("is notes open", "Nope, Notes isn't open."),
     ("is chrome open", "Yep, Chrome is right in front."), ("do I have telegram open", "Nope, Telegram isn't open.")],
)
def test_c_yes_no_app_questions_answered_from_the_running_apps(utt: str, want: str) -> None:
    mac = Mac104()
    mac.running.append("Slack")
    lane, model, _traces, spoken = make_lane(mac)
    run(say(lane, utt))
    assert model.texts == [] and spoken == [want]


# ---------------------------------------------------------------------------------------------------------------
# 09:44 f: timers and alarms
# ---------------------------------------------------------------------------------------------------------------


def test_f_timers_set_ask_answer_and_cancel() -> None:
    mac = Mac104()
    lane, model, _traces, spoken = make_lane(mac)
    run(say(lane, "set an alarm for 5 minutes"))
    assert ("start_timer", {"duration_sec": 300, "label": "Timer"}) in mac.calls
    run(say(lane, "put an alarm"))
    assert spoken == ["For how long?"]
    run(say(lane, "on 5 minutes maybe"))
    assert len(mac.timers) == 2
    run(say(lane, "delete the alarm that I just created"))
    assert mac.cancelled == ["tm_1"]
    run(say(lane, "start a timer for ten seconds"))
    run(say(lane, "cancel all the timers"))
    assert mac.timers == [] and len(mac.cancelled) == 3
    run(say(lane, "can you delete the alarm"))
    assert spoken[-1] == "No timer running."
    assert model.texts == [] and not any(c[0] in {"delete_file", "delete_file_confirm", "delete_timer"} for c in mac.calls)


@pytest.mark.parametrize(("text", "sec"), [("5 minutes", 300), ("on 5 minutes maybe", 300), ("ten seconds", 10), ("half an hour", 1800),
                                           ("1.5 hours", 5400), ("a minute", 60), ("nothing here", 0)])
def test_duration_parse(text: str, sec: int) -> None:
    assert conv._duration_sec(text) == sec


def test_working_memory_has_timer_slot() -> None:
    assert WorkingMemory().timer_ask_ts == 0.0
    assert asyncio.iscoroutinefunction(Mac104().cancel_timers)


# ---------------------------------------------------------------------------------------------------------------
# 10:13 CHAIN-P: one current image (wallpaper_manager last_photo.json)
# ---------------------------------------------------------------------------------------------------------------


def test_chain_p_a_newer_photo_beats_the_older_screenshot_for_put_it_as_wallpaper() -> None:
    import time as _t

    mac = Mac104()
    lane, model, *_ = make_lane(mac)
    run(say(lane, "take a screenshot"))
    shot = lane.mem.latest(("screenshot",)).ref
    assert mac.last_photo is not None and mac.last_photo[0] == shot  # the screenshot joined the shared memory
    mac.last_photo = ("/Users/qa/Pictures/Photo Booth Library/Pictures/Photo 1.jpg", _t.time() + 1.0)  # C's take_photo
    run(say(lane, "put it as a wallpaper"))
    assert mac.wallpaper == "/Users/qa/Pictures/Photo Booth Library/Pictures/Photo 1.jpg" and model.texts == []


def test_chain_p_screenshot_alone_still_sets_the_screenshot() -> None:
    mac = Mac104()
    lane, model, *_ = make_lane(mac)
    run(say(lane, "take a screenshot"))
    shot = lane.mem.latest(("screenshot",)).ref
    run(say(lane, "put it as a wallpaper"))
    assert mac.wallpaper == shot and model.texts == []


# ---------------------------------------------------------------------------------------------------------------
# 10:22: quick_ops (Worker F) owns "again" / "open it" when its last op is newer than the lane's
# ---------------------------------------------------------------------------------------------------------------


def _qo_state_after_folder(path: str) -> Any:
    import time as _t

    from core import quick_ops

    st = quick_ops.QuickOpsState()
    st.last = quick_ops.LastOp(kind="folder", params={"path": path}, ok=True, ts=_t.monotonic() + 0.01)
    st.last_folder = pathlib.Path(path)
    return st


def test_quick_ops_folder_then_open_it_is_handed_to_quick_ops() -> None:
    mac = Mac104(front="Finder")
    lane, model, *_ = make_lane(mac)
    run(say(lane, "take a screenshot"))  # the lane's own, OLDER entity
    st = _qo_state_after_folder("/Users/qa/Desktop/untitled folder")
    lane.quick_state = lambda: st
    for utt in ("open it", "do it again", "try again"):
        lane.begin_turn(utt)
        assert run(lane.handle(utt)) is None, utt  # unclaimed: the daemon's quick_ops step runs next
    assert not any(c[0] == "open_file" for c in mac.calls)


def test_lane_screenshot_after_a_quick_op_keeps_open_it_in_the_lane() -> None:
    mac = Mac104(front="Finder")
    lane, model, *_ = make_lane(mac)
    st = _qo_state_after_folder("/Users/qa/Desktop/untitled folder")
    lane.quick_state = lambda: st
    import time as _t

    _t.sleep(0.02)
    run(say(lane, "take a screenshot"))
    shot = lane.mem.latest(("screenshot",)).ref
    out = run(say(lane, "open it"))
    assert out is not None and mac.preview_file == shot


def test_handle_turn_marks_quick_ops_stale_after_a_lane_action() -> None:
    from tests.test_conversation import _FakeDaemon

    d = _FakeDaemon()
    lane = conv.install(d)
    st = _qo_state_after_folder("/tmp/x")
    lane.quick_state = lambda: st
    lane._mark_quick_ops_stale()
    assert st.stale is True


# ---------------------------------------------------------------------------------------------------------------
# item 6 (10:07): jokes and small talk, always spoken, 0 model calls
# ---------------------------------------------------------------------------------------------------------------

JOKE_ASKS = ["tell me a joke", "make a joke", "say something funny", "can you tell me a joke", "tell me another joke", "make me laugh"]
TALK = ["how are you", "what's up", "are you ok", "do you like me", "who are you", "what's your name", "good job",
        "you're funny", "I love you", "you're stupid", "you suck"]


def test_jokes_table_is_clean_short_and_big_enough() -> None:
    assert len(conv.JOKES) >= 30 and len(set(conv.JOKES)) == len(conv.JOKES)
    assert all(len(j.split()) <= 25 and j.count(".") + j.count("?") + j.count("!") <= 3 for j in conv.JOKES)
    for _key, _rx, variants in conv.SMALL_TALK:
        assert len(variants) == 3 and all(len(v.split()) <= 15 for v in variants)


@pytest.mark.parametrize("mode", ["quiet", "talkative"])
@pytest.mark.parametrize("utt", JOKE_ASKS + TALK)
def test_small_talk_routes_to_the_lane_with_zero_model_calls_and_speaks(utt: str, mode: str) -> None:
    mac = Mac104()
    lane, model, _traces, spoken = make_lane(mac, mode=mode)
    n = len(mac.calls)
    out = run(say(lane, utt))
    assert out is not None and out["model_calls"] == 0 and model.texts == [] and len(mac.calls) == n, utt
    assert len(spoken) == 1 and spoken[0], utt
    assert not any(c[0] == "invoke_menu" for c in mac.calls)


def test_jokes_never_repeat_until_the_deck_is_used_up_and_another_one_follows_a_joke() -> None:
    mac = Mac104()
    lane, _model, _traces, spoken = make_lane(mac)
    run(say(lane, "tell me a joke"))
    for _ in range(len(conv.JOKES) - 1):
        run(say(lane, "another one"))
    assert len(spoken) == len(conv.JOKES) and set(spoken) == set(conv.JOKES)


def test_another_one_without_a_joke_is_still_a_window_repeat() -> None:
    mac = Mac104()
    lane, *_ = make_lane(mac)
    run(say(lane, "open a window"))
    run(say(lane, "another one"))
    assert len(mac.windows) == 3


def test_variants_rotate_and_stupid_is_self_deprecating() -> None:
    st = conv.SmallTalk(seed=1)
    a, b, c = (st.reply("you're stupid") for _ in range(3))
    assert len({a, b, c}) == 3 and all("Wink" in x for x in (a, b, c))


def test_thank_you_after_a_joke_says_anytime_even_in_quiet_mode() -> None:
    mac = Mac104()
    lane, _model, _traces, spoken = make_lane(mac, mode="quiet")
    run(say(lane, "thank you"))
    assert spoken == []
    run(say(lane, "tell me a joke"))
    run(say(lane, "thank you"))
    assert spoken[-1] == "Anytime!" and len(spoken) == 2


# ---------------------------------------------------------------------------------------------------------------
# 10:05 regression: AX is an enhancement, never a gate (the oracle's ctypes raised TypeError -> every window died)
# ---------------------------------------------------------------------------------------------------------------


def test_ax_bridge_any_construction_error_means_no_ax(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Boom:
        def __init__(self) -> None:
            raise TypeError("the _handle attribute of the second argument must be an integer")

    monkeypatch.setattr(conv, "_AX", None)
    monkeypatch.setattr(conv, "_AXBridge", _Boom)
    assert conv._ax_bridge() is None


def test_daemon_effects_ax_calls_that_raise_fall_back(monkeypatch: pytest.MonkeyPatch) -> None:
    class _BadAX:
        def __getattr__(self, name: str) -> Any:
            def _raise(*a: Any, **k: Any) -> Any:
                raise TypeError("broken bridge")

            return _raise

    monkeypatch.setattr(conv, "_ax_bridge", lambda: _BadAX())
    fx = conv.DaemonEffects.__new__(conv.DaemonEffects)
    fx.live, fx._pin_pid, fx._pin_app, fx._objc = True, 42, "Google Chrome", None
    assert run(fx.close_window("Google Chrome", "7")) is False
    assert run(fx.normalize_window("Google Chrome", "7")) is False


def test_failure_line_of_a_crashed_segment_is_grammatical(monkeypatch: pytest.MonkeyPatch) -> None:
    mac = Mac104()
    lane, _model, _traces, spoken = make_lane(mac)
    run(say(lane, "open a window"))

    async def _boom(act: conv.Action) -> bool:
        raise TypeError("x")

    monkeypatch.setattr(lane.executor, "run", _boom)
    run(say(lane, "one more"))
    assert spoken[-1] == "Couldn't open another window."


def test_timer_steps_carry_args_for_the_trace() -> None:
    mac = Mac104()
    lane, _model, traces, _spoken = make_lane(mac)
    run(say(lane, "set a timer for 5 minutes"))
    st = [s for s in traces[-1]["steps"] if s["tool"] == "start_timer"]
    assert st and st[0]["args"]["duration_sec"] == 300 and st[0]["outcome"] == "ok"


# ---------------------------------------------------------------------------------------------------------------
# 10:08 oracle regressions in ui_intents: M21 (compound write) and M23 (verb typo is not a search)
# ---------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("utt", ["opne telegram", "oepn slack", "colse it"])
def test_m23_a_transposed_command_verb_is_never_a_bare_search(utt: str) -> None:
    from core import ui_intents

    assert ui_intents.parse_bare_query(utt) is None


@pytest.mark.parametrize("utt", ["lofi beats", "star wars", "shop shoes", "Music"])
def test_real_bare_queries_still_search(utt: str) -> None:
    from core import ui_intents

    assert ui_intents.parse_bare_query(utt) == utt


def test_m21_open_app_and_write_is_left_to_the_compound_route() -> None:
    from core import ui_intents

    assert ui_intents._OPEN_THEN_RE.match("open notes and write buy milk")
    assert not ui_intents._OPEN_THEN_RE.match("write buy milk")


@pytest.mark.parametrize("raw", ["I don't see a text field.", "Couldn't find the AXTextArea.", "I don't see an element called e12."])
def test_ax_roles_are_never_spoken_as_names(raw: str) -> None:
    line = conv.SpeechShaper().failure(raw)
    assert "Text Field" not in line and "AX" not in line and "e12" not in line and "A " not in line[1:], line
    assert "VPN" in conv.SpeechShaper().failure("I don't see VPN.")
