"""Conversation lane (G38-G41): CHAINS.md A-F against a recording fake of the native layer.

The fake models what ground truth checks live: Chrome windows (ids, z-order, tabs) with Chrome's
reopen-closed stack, the front app, Preview's frame, the desktop picture, the output volume and the
windows of Calculator/TextEdit. Every native call is recorded so the tests assert the actions per segment.
"""

from __future__ import annotations

import asyncio
import copy
import json
import pathlib
import re
import time
from typing import Any

import pytest

from core import conversation as conv
from core.conversation import (
    BrowserState,
    ConversationLane,
    classify_speech,
    install,
    is_question,
    is_stop_command,
    parse_voice_mode_toggle,
    segment_utterance,
    try_abort,
)

FIXTURES = json.loads((pathlib.Path(__file__).parent / "fixtures" / "chains.json").read_text())
CHAINS = FIXTURES["chains"]
SCREEN = {"x": 0, "y": 25, "w": 1512, "h": 920}


class FakeMac:
    """Recording fake of BipNative + the AppleScript probes the lane reads (ground truth for the tests)."""

    def __init__(self, *, chrome: bool = True, front: str = "Google Chrome", volume: int = 20, tabs_visible: bool = True) -> None:
        self.tabs_visible = tabs_visible  # False = like the daemon's CGWindowList probe: windows yes, tabs unknown
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.running: list[str] = ["Finder"] + (["Google Chrome"] if chrome else [])
        self.front = front if (chrome or front != "Google Chrome") else "Finder"
        self._next_id = 100
        # Chrome windows, front first: [id, tabs]
        self.windows: list[list[int]] = [[self._new_id(), 1]] if chrome else []
        self.original_id = self.windows[0][0] if self.windows else 0
        self.closed: list[tuple[str, int]] = []  # ("tab", 1) | ("window", tabs)
        self.files: dict[str, bytes] = {}
        self.wallpaper = "W0"
        self._wall_backup: str | None = None
        self.volume_level = volume
        self.muted = False
        self.frames: dict[str, dict[str, int]] = {}
        self.preview_file = ""
        self.scrolls: list[tuple[str, str, int]] = []
        self.press_gate: asyncio.Event | None = None
        self.spotlight: list[str] = []
        self.minimized: list[int] = []
        self.swallow_keys: list[str] = []  # chords that land on nothing once (17176: a 2nd cmd+n added no window)
        self.screenshot_fails = False
        self.fullscreen: set[int] = set()  # window ids in native full screen (each its own Space)
        self.fs_inherit = False  # macOS: cmd+n from a full-screen window opens a full-screen window
        self.normalized: dict[int, dict[str, int]] = {}
        self.closed_by_id: list[int] = []

    def _new_id(self) -> int:
        self._next_id += 1
        return self._next_id

    # ---- Effects protocol
    async def front_app(self) -> str:
        return self.front

    async def tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((name, dict(args)))
        if name == "press_keys":
            if self.press_gate is not None:
                await self.press_gate.wait()
            if str(args["keys"]) in self.swallow_keys:
                self.swallow_keys.remove(str(args["keys"]))
                return {"ok": True}
            return self._keys(str(args["keys"]))
        if name == "invoke_menu":
            if list(args.get("path", [])) == ["Window", "Minimize"] and args.get("app") == "Google Chrome" and self.windows:
                self.minimized.append(self.windows.pop(0)[0])
                return {"ok": True}
            return {"ok": False, "detail": "menu item not found"}
        if name == "open_app":
            app = str(args["app"])
            if app not in self.running:
                self.running.append(app)
                if app == "Google Chrome" and not self.windows:
                    self.windows = [[self._new_id(), 1]]
                self.frames.setdefault(app, {"x": 200, "y": 120, "w": 640, "h": 480})
            self.front = app
            return {"ok": True}
        if name == "quit_app":
            app = str(args["app"])
            if app in self.running:
                self.running.remove(app)
            if self.front == app:
                self.front = "Finder"
            return {"ok": True}
        if name == "find_files":
            q = str(args["query"]).lower()
            return {"ok": True, "data": {"files": [f for f in self.spotlight if q in f.lower()]}}
        if name == "open_file":
            self.preview_file = str(args["path"])
            if "Preview" not in self.running:
                self.running.append("Preview")
            self.front = "Preview"
            self.frames["Preview"] = {"x": 300, "y": 200, "w": 600, "h": 400}
            return {"ok": True}
        if name == "arrange_window":
            app, layout = str(args["app"]), str(args["layout"])
            if layout == "maximize":
                self.frames[app] = dict(SCREEN)
            elif layout == "left_half":
                self.frames[app] = {"x": 0, "y": 25, "w": 756, "h": 920}
            elif layout == "right_half":
                self.frames[app] = {"x": 756, "y": 25, "w": 756, "h": 920}
            elif layout in {"bigger", "smaller"}:
                f = self.frames.get(app, {"x": 400, "y": 200, "w": 700, "h": 500})
                k = 1.2 if layout == "bigger" else 0.8
                self.frames[app] = {**f, "w": min(SCREEN["w"], int(f["w"] * k)), "h": min(SCREEN["h"], int(f["h"] * k))}
            else:
                self.frames[app] = {"x": 400, "y": 200, "w": 700, "h": 500}
            return {"ok": True}
        if name == "set_volume":
            if "level" in args:
                self.volume_level = int(args["level"])
            if "muted" in args:
                self.muted = bool(args["muted"])
            return {"ok": True}
        if name == "scroll":
            self.scrolls.append((self.front, str(args["direction"]), int(args.get("amount", 3))))
            return {"ok": True}
        return {"ok": True}

    def _keys(self, keys: str) -> dict[str, Any]:
        if self.front != "Google Chrome":
            return {"ok": True}
        if keys == "cmd+t":
            self.windows[0][1] += 1
        elif keys == "cmd+w":
            if not self.windows:
                return {"ok": True}
            self.windows[0][1] -= 1
            self.closed.append(("tab", 1))
            if self.windows[0][1] == 0:
                self.windows.pop(0)
                self.closed[-1] = ("window", 1)
        elif keys == "cmd+n":
            inherit = self.fs_inherit and bool(self.windows) and self.windows[0][0] in self.fullscreen
            self.windows.insert(0, [self._new_id(), 1])
            if inherit:
                self.fullscreen.add(self.windows[0][0])
        elif keys == "cmd+shift+w":
            if self.windows:
                _wid, tabs = self.windows.pop(0)
                self.closed.append(("window", tabs))
        elif keys == "cmd+shift+t":
            if self.closed:
                kind, tabs = self.closed.pop()
                if kind == "window" or not self.windows:
                    self.windows.insert(0, [self._new_id(), tabs])
                else:
                    self.windows[0][1] += 1
        return {"ok": True}

    async def browser_state(self, app: str) -> BrowserState | None:
        if app != "Google Chrome" or app not in self.running:
            return None
        if not self.windows:
            return BrowserState(windows=0, tabs=0 if self.tabs_visible else -1)
        return BrowserState(
            windows=len(self.windows),
            tabs=self.windows[0][1] if self.tabs_visible else -1,
            front_id=str(self.windows[0][0]),
            ids=tuple(str(w[0]) for w in self.windows),
            fullscreen=tuple(str(w[0]) for w in self.windows if w[0] in self.fullscreen),
        )

    async def normalize_window(self, app: str, window_id: str, index: int = 0) -> bool:
        wid = int(window_id)
        self.fullscreen.discard(wid)
        self.normalized[wid] = {"x": 180 + 30 * index, "y": 110 + 30 * index, "w": 907, "h": 552}
        return True

    async def close_window(self, app: str, window_id: str) -> bool:
        for i, w in enumerate(self.windows):
            if str(w[0]) == window_id:
                self.windows.pop(i)
                self.fullscreen.discard(w[0])
                self.closed.append(("window", w[1]))
                self.closed_by_id.append(w[0])
                self.calls.append(("close_window", {"id": window_id}))
                return True
        return False

    async def raise_window(self, app: str, window_id: str) -> bool:
        for i, w in enumerate(self.windows):
            if str(w[0]) == window_id:
                self.windows.insert(0, self.windows.pop(i))
                return True
        return False

    async def running_apps(self) -> list[str]:
        return list(self.running)

    async def window_count(self, app: str) -> int | None:
        return len(self.windows) if app == "Google Chrome" else None

    async def take_screenshot(self) -> str:
        if self.screenshot_fails:
            return ""
        path = f"/Users/qa/Desktop/Screenshot {len(self.files) + 1}.png"
        self.files[path] = b"png"
        self.calls.append(("take_screenshot", {"path": path}))
        return path

    async def file_exists(self, path: str) -> bool:
        return path in self.files

    async def set_wallpaper(self, path: str) -> dict[str, Any]:
        if self._wall_backup is None:
            self._wall_backup = self.wallpaper
        self.wallpaper = path
        return {"ok": True}

    async def restore_wallpaper(self) -> dict[str, Any]:
        if self._wall_backup is None:
            return {"ok": False}
        self.wallpaper, self._wall_backup = self._wall_backup, None
        return {"ok": True}

    async def volume(self) -> tuple[int, bool] | None:
        return (self.volume_level, self.muted)

    async def window_frame(self, app: str) -> dict[str, Any] | None:
        return dict(self.frames[app]) if app in self.frames else None

    async def desktop(self, phrase: str) -> dict[str, Any] | None:
        words = phrase.split()
        amount = 5 if "lot" in words else (1 if "bit" in words else 3)
        self.scrolls.append((self.front, words[1], amount))
        self.calls.append(("smart_scroll", {"phrase": phrase}))
        return {"ok": True}


class FakeTurnPath:
    """Stands in for the 2B model turn path; speaks through the lane's gate like `_speak_line` does."""

    def __init__(self, mac: FakeMac) -> None:
        self.mac = mac
        self.texts: list[str] = []
        self.lane: ConversationLane | None = None
        self.answers: dict[str, str] = {}
        self.spoken: list[str] = []

    async def __call__(self, text: str) -> dict[str, Any]:
        self.texts.append(text)
        line = self.answers.get(text, "Ooh, all set!")
        if text == "july":
            self.mac.front = "Preview"
            self.mac.frames["Preview"] = {"x": 300, "y": 200, "w": 600, "h": 400}
        assert self.lane is not None
        if self.lane.gate_speech(line):
            self.spoken.append(line)
        return {"status": "ok", "tools": []}


def make_lane(mac: FakeMac, *, mode: str = "quiet") -> tuple[ConversationLane, FakeTurnPath, list[dict[str, Any]], list[str]]:
    model = FakeTurnPath(mac)
    traces: list[dict[str, Any]] = []
    spoken: list[str] = []

    async def speak(line: str) -> float:
        spoken.append(line)
        return 0.0

    apps = {"slack": "Slack", "telegram": "Telegram", "notes": "Notes", "calculator": "Calculator", "textedit": "TextEdit"}
    lane = ConversationLane(
        mac,
        fallback=model,
        speak=speak,
        record_trace=lambda ev, payload: traces.append({"event_type": ev, **payload}),
        resolve_app=lambda name: apps.get(name),
        voice_mode=mode,
    )
    model.lane = lane
    lane.latest_screenshot = lambda: next(reversed(mac.files), "")
    return lane, model, traces, spoken


async def say(lane: ConversationLane, text: str) -> dict[str, Any] | None:
    """One utterance as the daemon hook runs it: the lane, or the existing turn path (simulated) when it defers.

    A deferred single legacy-owned segment (open_app, screenshot, scroll, volume...) runs on the fake through a
    scratch executor, standing in for the existing deterministic path; the lane then learns from its "turn" trace.
    A deferred unparsed utterance goes to the fake model path.
    """
    lane.begin_turn(text)
    out = await lane.handle(text)
    if out is not None:
        await lane.speak_result(out)
        return out
    pending = lane.pending_observe
    if pending is not None and pending.kind == "typed":
        assert lane._fallback is not None
        await lane._fallback(text)  # the model types; the lane only remembers what was typed
        trace = lane.annotate_turn_trace({"status": "ok", "spoken_ack": ""})
        return {"segments": [{"kind": "model", "route": "model", "ok": True}], "speech_reason": trace["speech_reason"], "model_calls": 1}
    if pending is not None:
        legacy = conv.ChainExecutor(lane.fx, copy.deepcopy(lane.mem))  # the existing path knows the last photo
        await legacy.run(pending.copy())
        kind, route, model_calls = pending.kind, "legacy", 0
    else:
        assert lane._fallback is not None
        await lane._fallback(text)
        kind, route, model_calls = "model", "model", 1
    trace = lane.annotate_turn_trace({"status": "ok", "spoken_ack": ""})
    return {"segments": [{"kind": kind, "route": route, "ok": True}], "speech_reason": trace["speech_reason"], "model_calls": model_calls}


def chrome_counts(mac: FakeMac) -> tuple[int, int]:
    return (len(mac.windows), mac.windows[0][1] if mac.windows else 0)


def check_expect(mac: FakeMac, expect: dict[str, Any]) -> None:  # noqa: C901
    for key, val in expect.items():
        if key == "chrome_windows":
            assert len(mac.windows) == val, (key, chrome_counts(mac))
        elif key == "chrome_tabs":
            assert mac.windows[0][1] == val
        elif key == "original_window_open":
            assert any(w[0] == mac.original_id for w in mac.windows) is val
        elif key == "screenshots":
            assert len(mac.files) == val
        elif key == "front_app":
            assert mac.front == val
        elif key == "preview_file":
            assert mac.preview_file == val
        elif key == "preview_shows_screenshot":
            assert mac.preview_file in mac.files
        elif key == "preview_maximized":
            assert mac.frames["Preview"] == SCREEN
        elif key == "wallpaper_is_screenshot":
            assert mac.wallpaper in mac.files
        elif key == "wallpaper":
            assert mac.wallpaper == val
        elif key == "last_scroll":
            assert mac.scrolls[-1] == tuple(val)
        elif key == "volume":
            assert mac.volume_level == val
        elif key == "muted":
            assert mac.muted is val
        elif key == "left":
            assert mac.frames[val]["x"] == 0
        elif key == "right":
            assert mac.frames[val]["x"] > 0
        elif key == "left_wider":
            left = min(("Calculator", "TextEdit"), key=lambda a: mac.frames[a]["x"])
            right = "TextEdit" if left == "Calculator" else "Calculator"
            assert mac.frames[left]["w"] > mac.frames[right]["w"]
        elif key == "not_running":
            assert not any(a in mac.running for a in val)
        else:  # pragma: no cover - a fixture key without a check is a test bug
            raise AssertionError(f"unchecked expect key {key}")


def run(coro: Any) -> Any:
    return asyncio.run(coro)


# ---------------------------------------------------------------------------------------------------------------
# G39 segmenter
# ---------------------------------------------------------------------------------------------------------------


def test_chain_a_segments_without_and_with_punctuation() -> None:
    expected = [s["segments"][0] for s in CHAINS["CHAIN-A"]["steps"]]
    assert segment_utterance(CHAINS["CHAIN-A"]["one_utterance"]) == expected
    assert segment_utterance(CHAINS["CHAIN-A"]["punctuated"]) == expected


@pytest.mark.parametrize(("utterance", "segments"), FIXTURES["segmenter_cases"])
def test_segmenter_cases(utterance: str, segments: list[str]) -> None:
    assert segment_utterance(utterance) == segments


# ---------------------------------------------------------------------------------------------------------------
# G38 speech policy
# ---------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("utterance", "line", "reason"),
    [
        ("open slack", "Ooh, app is up and ready to roll!", "none"),
        ("open slack", "Boom, Slack is open!", "none"),
        ("make a screenshot", "Screenshot saved to Desktop!", "none"),
        ("what did i just type", "Buy milk.", "answer"),
        ("how many notes do i have", "You have 12 notes.", "answer"),
        ("can you tell me the time", "It's 9:41.", "answer"),
        ("close the tab", "No browser tab open.", "failure"),
        ("open figma", "I couldn't find Figma.", "failure"),
        ("open my report", "June or July?", "clarify"),
        ("send it to mom", "Send report-July to Mom on Telegram?", "confirm"),
        ("delete the file", "Move report.pdf to Trash?", "confirm"),
        ("can you open slack", "Slack is up!", "none"),
    ],
)
def test_classify_speech(utterance: str, line: str, reason: str) -> None:
    assert classify_speech(utterance, line) == reason


def test_questions_and_toggles_and_stop_words() -> None:
    assert is_question("what did i just type")
    assert is_question("is it raining")
    assert not is_question("can you open slack")
    assert not is_question("open the tab")
    assert parse_voice_mode_toggle("be quiet") == "quiet"
    assert parse_voice_mode_toggle("okay talk to me") == "talkative"
    assert parse_voice_mode_toggle("talk to me about the weather") is None
    for word in ("stop", "cancel", "wait", "never mind", "stop it"):
        assert is_stop_command(word)
    assert not is_stop_command("no wait telegram")


def test_default_voice_mode_env() -> None:
    assert conv.default_voice_mode({}) == "quiet"
    assert conv.default_voice_mode({"BIP_VOICE_MODE": "talkative"}) == "talkative"
    assert conv.default_voice_mode({"BIP_VOICE_MODE": "nonsense"}) == "quiet"


def test_quiet_gate_drops_narration_keeps_answers() -> None:
    mac = FakeMac()
    lane, _model, _traces, _spoken = make_lane(mac)
    lane.begin_turn("open slack")
    assert lane.gate_speech("Ooh, app is up and ready to roll!") is False
    assert lane.turn_suppressed == ["Ooh, app is up and ready to roll!"]
    trace = lane.annotate_turn_trace({"spoken_ack": "Ooh, app is up and ready to roll!"})
    assert trace["spoken_ack"] == "" and trace["speech_reason"] == "none"
    assert trace["suppressed_ack"].startswith("Ooh")
    lane.begin_turn("what time is it")
    assert lane.gate_speech("It's 9:41.") is True
    assert lane.annotate_turn_trace({"spoken_ack": "It's 9:41."})["speech_reason"] == "answer"


def test_talkative_mode_and_runtime_toggle() -> None:
    mac = FakeMac()
    lane, _model, traces, spoken = make_lane(mac)
    out = run(say(lane, "talk to me"))
    assert out is not None and lane.voice_mode == "talkative"
    lane.begin_turn("open slack")
    assert lane.gate_speech("Slack is up!") is True
    run(say(lane, "open the tab"))
    assert spoken == ["Done."]
    run(say(lane, "be quiet"))
    assert lane.voice_mode == "quiet"
    run(say(lane, "open the tab"))
    assert spoken == ["Done."]
    assert traces[-1]["speech_reason"] == "none" and traces[-1]["spoken_ack"] == ""


# ---------------------------------------------------------------------------------------------------------------
# CHAIN-A (G39 + G40): one utterance and 13 quick utterances, 0 model calls, 0 speech
# ---------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("variant", ["one_utterance", "punctuated"])
def test_chain_a_one_utterance(variant: str) -> None:
    mac = FakeMac()
    lane, model, traces, spoken = make_lane(mac)
    t0 = time.perf_counter()
    out = run(say(lane, CHAINS["CHAIN-A"][variant]))
    elapsed = time.perf_counter() - t0
    assert out is not None
    steps = CHAINS["CHAIN-A"]["steps"]
    assert [s["kind"] for s in out["segments"]] == [s["kinds"][0] for s in steps]
    assert all(s["ok"] for s in out["segments"]), out["segments"]
    assert out["model_calls"] == 0 and model.texts == []
    assert out["speech_reason"] == "none" and spoken == []
    assert traces[-1]["spoken_ack"] == "" and traces[-1]["speech_reason"] == "none"
    # Final ground truth: 5 windows (original + 4 reopened), screenshot shown maximized, wallpaper back to W0.
    assert len(mac.windows) == 5 and any(w[0] == mac.original_id for w in mac.windows)
    assert mac.front == "Preview" and mac.preview_file in mac.files and mac.frames["Preview"] == SCREEN
    assert mac.wallpaper == "W0"
    # Actions per segment (the chords the live Chrome gets).
    keys = [args["keys"] for name, args in mac.calls if name == "press_keys"]
    assert keys == ["cmd+t", "cmd+w", "cmd+n", "cmd+n", "cmd+n", "cmd+n"] + ["cmd+shift+t"] * 4
    assert len([c for c in mac.calls if c[0] == "close_window"]) == 4  # by id, any Space (v1.0.3)
    # Effect-driven: no fixed sleeps, so the fake chain is near-instant.
    assert elapsed < 1.0
    assert all(isinstance(s["ms"], float) for s in out["segments"])


def test_chain_a_thirteen_quick_utterances() -> None:
    mac = FakeMac()
    lane, model, traces, spoken = make_lane(mac)
    for step in CHAINS["CHAIN-A"]["steps"]:
        out = run(say(lane, step["utterance"]))
        assert out is not None, step
        assert [s["kind"] for s in out["segments"]] == step["kinds"], (step, out["segments"])
        assert out["speech_reason"] == step["speech_reason"]
        check_expect(mac, step["expect"])
    assert model.texts == [] and spoken == []
    assert all(t["spoken_ack"] == "" for t in traces)


def test_close_all_of_them_never_closes_preexisting_windows() -> None:
    mac = FakeMac()
    lane, *_ = make_lane(mac)
    run(say(lane, "open a window open a new one"))
    # The user clicks the original window to the front between utterances.
    run(mac.raise_window("Google Chrome", str(mac.original_id)))
    run(say(lane, "close both of them"))
    assert [w[0] for w in mac.windows] == [mac.original_id]


def test_burst_group_resets_on_a_new_kind() -> None:
    mac = FakeMac()
    lane, *_ = make_lane(mac)
    run(say(lane, "open a window one more"))
    run(say(lane, "open a tab"))
    run(say(lane, "two more"))
    assert lane.mem.burst_kind == "tab" and len(lane.mem.burst) == 3
    assert mac.windows[0][1] == 4


# ---------------------------------------------------------------------------------------------------------------
# CHAIN-B..F
# ---------------------------------------------------------------------------------------------------------------


def _run_chain(name: str, mac: FakeMac, *, answers: dict[str, str] | None = None) -> tuple[ConversationLane, FakeTurnPath, list[str]]:
    lane, model, _traces, spoken = make_lane(mac)
    model.answers.update(answers or {})
    for step in CHAINS[name]["steps"]:
        out = run(say(lane, step["utterance"]))
        assert out is not None, step
        assert [s["kind"] for s in out["segments"]] == step["kinds"], (step, out["segments"])
        assert out["speech_reason"] == step["speech_reason"], (step, out)
        if "line" in step:
            assert spoken[-1] == step["line"]
        check_expect(mac, step.get("expect", {}))
    return lane, model, spoken


def test_chain_b_questions_answer_actions_silent() -> None:
    mac = FakeMac()
    answers = {s["utterance"]: s["answer"] for s in CHAINS["CHAIN-B"]["steps"] if "answer" in s}
    lane, model, spoken = _run_chain("CHAIN-B", mac, answers=answers)
    assert model.spoken == ["You have 12 notes."]
    assert spoken == ["Buy milk."]  # answered from working memory, 0 model calls
    assert "Notes" not in mac.running
    assert model.texts == ["make a new note", "type buy milk", "how many notes do i have"]


def test_chain_c_failures_and_choices_speak_briefly() -> None:
    mac = FakeMac(chrome=False, front="Finder")
    mac.spotlight = list(CHAINS["CHAIN-C"]["fixture_state"]["files"])
    answers = {"send report-July to mom": "Send report-July to Mom on Telegram?"}
    _lane, model, spoken = _run_chain("CHAIN-C", mac, answers=answers)
    assert spoken == ["No browser tab open.", "June or July?"]
    assert model.texts == ["send report-July to mom"]  # "it" resolved to the opened file
    assert model.spoken == ["Send report-July to Mom on Telegram?"]
    assert mac.frames["Preview"] == SCREEN
    assert not [c for c in mac.calls if c[0] == "press_keys"]


def test_chain_d_corrections_and_repeats() -> None:
    mac = FakeMac()
    _lane, model, spoken = _run_chain("CHAIN-D", mac)
    assert model.texts == [] and spoken == []
    assert [s[0] for s in mac.scrolls] == ["Telegram", "Telegram", "Telegram", "Slack"]


def test_chain_e_volume_relative_and_undo() -> None:
    mac = FakeMac(volume=20)
    _lane, model, spoken = _run_chain("CHAIN-E", mac)
    assert model.texts == [] and spoken == []


def test_chain_f_windows_side_by_side() -> None:
    mac = FakeMac()
    _lane, model, spoken = _run_chain("CHAIN-F", mac)
    assert model.texts == [] and spoken == []
    quits = [a["app"] for n, a in mac.calls if n == "quit_app"]
    assert sorted(quits) == ["Calculator", "TextEdit"]


def test_mixed_utterance_hands_only_unparsed_segments_to_the_model() -> None:
    mac = FakeMac()
    lane, model, _traces, _spoken = make_lane(mac)
    out = run(say(lane, "open notes and play some jazz then close it"))
    assert out is not None
    assert [s["route"] for s in out["segments"]] == ["grammar", "model", "grammar"]
    assert model.texts == ["play some jazz"]
    assert out["model_calls"] == 1


def test_unparsed_utterance_goes_to_existing_path_untouched() -> None:
    mac = FakeMac()
    lane, model, *_ = make_lane(mac)
    lane.begin_turn("summarize this page")
    assert run(lane.handle("summarize this page")) is None
    assert model.texts == []


def test_single_legacy_segment_defers_and_memory_learns_from_it() -> None:
    mac = FakeMac()
    lane, model, *_ = make_lane(mac)
    lane.latest_screenshot = lambda: next(reversed(mac.files), "")
    lane.begin_turn("open slack")
    assert run(lane.handle("open slack")) is None and lane.pending_observe is not None
    lane.annotate_turn_trace({"status": "ok"})
    assert lane.mem.apps[0] == "Slack" and lane.mem.last_action is not None
    run(say(lane, "make a screenshot"))
    assert lane.mem.latest(("screenshot",)) is not None
    out = run(say(lane, "open it"))
    assert out is not None and out["segments"][0]["kind"] == "open_file" and mac.front == "Preview"
    # A failed legacy turn teaches nothing.
    lane.begin_turn("open telegram")
    run(lane.handle("open telegram"))
    lane.annotate_turn_trace({"status": "error"})
    assert lane.mem.apps[0] == "Preview"
    assert model.texts == []


def test_failed_segment_stops_dependent_segments_and_speaks_once() -> None:
    mac = FakeMac(chrome=False, front="Finder")
    lane, _model, _traces, spoken = make_lane(mac)
    out = run(say(lane, "close the tab open a window"))
    assert out is not None
    # The window does not need the tab: it still runs (CHAINS.md R2); one short line names the failure.
    assert [s["kind"] for s in out["segments"]] == ["tab_close", "window_new"]
    assert spoken == ["No browser tab open."]
    assert out["speech_reason"] == "failure"
    mac2 = FakeMac()
    mac2.screenshot_fails = True
    lane2, _m, _t, spoken2 = make_lane(mac2)
    out2 = run(say(lane2, "make a screenshot open it make it bigger volume to 40"))
    assert out2 is not None
    assert [s["kind"] for s in out2["segments"]] == ["screenshot", "skipped", "skipped", "volume_set"]
    assert spoken2 == ["Couldn't take the screenshot."] and mac2.volume_level == 40


def test_do_the_same_for_slack_and_open_it_typing() -> None:
    mac = FakeMac()
    lane, *_ = make_lane(mac)
    run(say(lane, "open telegram scroll down"))
    run(say(lane, "do the same for slack"))
    assert mac.scrolls[-1] == ("Slack", "down", 3)
    run(say(lane, "take a screenshot open it put it as wallpaper"))
    assert mac.wallpaper in mac.files and mac.front == "Preview"
    run(say(lane, "put it back"))
    assert mac.wallpaper == "W0"


def test_working_memory_expires_and_new_topic_resets() -> None:
    now = [1000.0]
    mac = FakeMac()
    lane, *_ = make_lane(mac)
    lane.mem.clock = lambda: now[0]
    run(say(lane, "open a window"))
    assert lane.mem.last_action is not None
    run(say(lane, "new topic"))
    assert lane.mem.last_action is None
    run(say(lane, "open a window"))
    now[0] += conv.MEMORY_TTL_SEC + 1
    lane.begin_turn("one more")
    assert run(lane.handle("one more")) is None


# ---------------------------------------------------------------------------------------------------------------
# G41 stop word and queue
# ---------------------------------------------------------------------------------------------------------------


def test_stop_aborts_a_running_chain_at_once() -> None:
    async def scenario() -> tuple[dict[str, Any], dict[str, Any] | None, int]:
        mac = FakeMac()
        lane, *_ = make_lane(mac)
        mac.press_gate = asyncio.Event()
        task = asyncio.create_task(say(lane, "open a window one more one more one more"))
        for _ in range(50):
            await asyncio.sleep(0)
            if lane.running and mac.calls:
                break
        abort_res = try_abort(lane, "stop")
        mac.press_gate.set()
        out = await task
        return out, abort_res, len([c for c in mac.calls if c[0] == "press_keys"])

    out, abort_res, presses = run(scenario())
    assert abort_res is not None and abort_res["status"] == "aborted"
    assert out["status"] == "aborted"
    assert presses == 1


def test_idle_stop_keeps_its_old_meaning() -> None:
    mac = FakeMac()
    lane, *_ = make_lane(mac)
    assert try_abort(lane, "stop") is None
    lane.begin_turn("stop")
    assert run(lane.handle("stop")) is None


# ---------------------------------------------------------------------------------------------------------------
# Daemon hook: install() gates _speak_line, answer cards and turn traces
# ---------------------------------------------------------------------------------------------------------------


class _Trace:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []

    def record(self, event_type: str, payload: Any) -> None:
        self.events.append((event_type, dict(payload)))


class _IPC:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    async def broadcast(self, event: dict[str, Any]) -> None:
        self.events.append(dict(event))


class _Resolver:
    def match_entity(self, name: str, *, categories: Any = ()) -> Any:
        return None


class _FakeDaemon:
    def __init__(self) -> None:
        self.trace = _Trace()
        self.ipc = _IPC()
        self.spoken: list[str] = []
        self.entity_resolver = _Resolver()
        self.native_client = None

    async def _speak_line(self, text: str, *, emit_speaking: bool = True) -> float:
        self.spoken.append(text)
        return 0.0


def test_install_gates_speech_cards_and_traces(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BIP_VOICE_MODE", raising=False)
    d = _FakeDaemon()
    lane = install(d)

    async def scenario() -> None:
        lane.begin_turn("open slack")
        await d._speak_line("Ooh, app is up and ready to roll!")
        await d.ipc.broadcast({"type": "answer_card", "source": "local", "text": "Boom, done!"})
        d.trace.record("turn", {"spoken_ack": "Ooh, app is up and ready to roll!"})
        lane.begin_turn("what's on my screen")
        await d._speak_line("Chrome with your inbox.")
        await d.ipc.broadcast({"type": "answer_card", "source": "local", "text": "Chrome with your inbox."})
        d.trace.record("turn", {"spoken_ack": "Chrome with your inbox."})

    run(scenario())
    assert d.spoken == ["Chrome with your inbox."]
    assert [e["text"] for e in d.ipc.events] == ["Chrome with your inbox."]
    (_, t1), (_, t2) = d.trace.events
    assert t1["spoken_ack"] == "" and t1["speech_reason"] == "none" and t1["suppressed_ack"].startswith("Ooh")
    assert t2["spoken_ack"] == "Chrome with your inbox." and t2["speech_reason"] == "answer"


def test_install_talkative_mode_speaks_everything(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BIP_VOICE_MODE", "talkative")
    d = _FakeDaemon()
    lane = install(d)
    lane.begin_turn("open slack")
    run(d._speak_line("Boom, Slack is open!"))
    assert d.spoken == ["Done."]  # v1.0.4: talkative acks are deterministic, never the model's line


def test_browser_state_from_cg_windows() -> None:
    wins = [conv.CGWindow("Google Chrome", 7, 0, 0, 800, 600), conv.CGWindow("Slack", 3, 0, 0, 800, 600),
            conv.CGWindow("Google Chrome", 9, 10, 10, 800, 600)]
    st = conv.browser_state_from_windows("Google Chrome", wins)
    assert st == BrowserState(windows=2, tabs=-1, front_id="7", ids=("7", "9"))
    assert conv.browser_state_from_windows("Safari", wins).windows == 0


def test_lane_sends_no_apple_events_to_other_apps() -> None:
    """G49: Bip.app has no Automation grant, so any `tell application` would put a TCC prompt on screen."""
    src = (pathlib.Path(conv.__file__)).read_text()
    assert "tell application" not in src.lower()
    assert "system events" not in src.lower()


def test_chain_a_with_cg_ground_truth_only_tabs_unverified_and_silent() -> None:
    """Like live: CGWindowList counts windows but not tabs. Tab segments are unverified, silent, never abort."""
    mac = FakeMac(tabs_visible=False)
    lane, model, _traces, spoken = make_lane(mac)
    out = run(say(lane, CHAINS["CHAIN-A"]["one_utterance"]))
    assert out is not None and all(s["ok"] for s in out["segments"]), out["segments"]
    verified = [s["verified"] for s in out["segments"]]
    assert verified[0] is None and verified[1] is None  # tab open / tab close: no tab ground truth
    assert all(v is True for v in verified[2:8])  # windows: CG ground truth
    assert spoken == [] and model.texts == [] and out["speech_reason"] == "none"
    assert len(mac.windows) == 5 and mac.wallpaper == "W0"


def test_g50_close_all_of_them_closes_only_the_group_and_never_quits_the_browser() -> None:
    mac = FakeMac()
    lane, *_ = make_lane(mac)
    run(say(lane, "open a window one more one more"))
    run(say(lane, "close all of them"))
    assert [w[0] for w in mac.windows] == [mac.original_id]
    assert not [c for c in mac.calls if c[0] == "quit_app"]
    assert "Google Chrome" in mac.running
    # With no group at all: a short failure line, nothing closed, nothing quit.
    mac2 = FakeMac()
    lane2, _m, _t, spoken2 = make_lane(mac2)
    run(say(lane2, "open chrome"))
    run(say(lane2, "close all of them"))
    assert len(mac2.windows) == 1 and "Google Chrome" in mac2.running
    assert not [c for c in mac2.calls if c[0] in {"quit_app", "press_keys"}]
    assert spoken2 == ["Nothing to close."]


def test_browser_and_window_chords_with_repeats() -> None:
    mac = FakeMac()
    lane, model, _traces, spoken = make_lane(mac)
    out = run(say(lane, "next tab one more go back reload minimize it"))
    assert out is not None
    assert [s["kind"] for s in out["segments"]] == ["keys"] * 4 + ["minimize"]
    keys = [a["keys"] for n, a in mac.calls if n == "press_keys"]
    assert keys == ["ctrl+tab", "ctrl+tab", "cmd+[", "cmd+r"]
    assert ("invoke_menu", {"app": "Google Chrome", "path": ["Window", "Minimize"]}) in mac.calls
    assert out["segments"][-1]["verified"] is True and mac.minimized
    assert model.texts == [] and spoken == []
    # "go back to slack" stays an app switch, never browser back.
    run(say(lane, "open slack scroll down go back to telegram"))
    assert mac.front == "Telegram"


def test_browser_chord_without_a_browser_says_so() -> None:
    mac = FakeMac(chrome=False, front="Finder")
    lane, _model, _traces, spoken = make_lane(mac)
    run(say(lane, "reload the page"))
    assert spoken == ["No browser window open."]


def test_rapid_wallpaper_turns_stay_in_the_lane_when_it_knows_the_picture() -> None:
    mac = FakeMac()
    lane, *_ = make_lane(mac)
    run(say(lane, "make a screenshot"))  # legacy single turn; the lane learns the path
    lane.begin_turn("put it as wallpaper")
    out = run(lane.handle("put it as wallpaper"))
    assert out is not None and out["segments"][0]["kind"] == "wallpaper_set" and mac.wallpaper in mac.files
    await_out = run(say(lane, "put the wallpaper back"))
    assert await_out is not None and mac.wallpaper == "W0"
    # Without a known picture the legacy camera/wallpaper path keeps the turn.
    lane2, *_ = make_lane(FakeMac())
    lane2.begin_turn("put it as wallpaper")
    assert run(lane2.handle("put it as wallpaper")) is None


def test_test_daemons_never_touch_the_real_desktop_picture(monkeypatch: pytest.MonkeyPatch) -> None:
    """Regression (08:17): a test daemon's lane set the REAL wallpaper of the Mac running pytest."""
    built: list[bool] = []
    monkeypatch.setattr(conv, "_ObjC", lambda: built.append(True))
    fx = conv.DaemonEffects(_FakeDaemon())
    assert fx.live is False
    assert run(fx.set_wallpaper("/tmp/x.png"))["ok"] is False
    assert run(fx.restore_wallpaper())["ok"] is False
    fx.live = True  # even a "live" flag cannot act while pytest runs
    assert run(fx.set_wallpaper("/tmp/x.png"))["ok"] is False
    assert built == []


def test_g54_volume_steps_never_unmute_and_trace_mute_state() -> None:
    mac = FakeMac(volume=30)
    mac.muted = True
    lane, _model, traces, spoken = make_lane(mac)
    for text in ("a bit louder", "louder", "too loud", "volume to 30", "put it back"):
        run(say(lane, text))
        assert mac.muted is True, text
    assert not [a for n, a in mac.calls if n == "set_volume" and a.get("muted") is False]
    seg_ctx = [t["segments"][0]["context"] for t in traces if t.get("segments")]
    assert all(c.get("muted_before") is True and c.get("muted_after") is True for c in seg_ctx if "muted_before" in c)
    run(say(lane, "unmute"))
    assert mac.muted is False and spoken == []


def test_segment_trace_carries_front_app_and_window_ids() -> None:
    mac = FakeMac()
    lane, _model, traces, _spoken = make_lane(mac)
    run(say(lane, "open a window one more"))
    segs = traces[-1]["segments"]
    assert segs[0]["context"]["front_before"] == "Google Chrome"
    assert segs[0]["context"]["windows_before"] == 1 and segs[0]["context"]["windows_after"] == 2
    assert segs[1]["context"]["front_window_after"] == str(mac.windows[0][0])


def test_go_back_to_app_runs_in_the_lane_not_the_model() -> None:
    mac = FakeMac()
    lane, model, *_ = make_lane(mac)
    for text in ("go back to slack", "switch to telegram", "back to slack"):
        lane.begin_turn(text)
        out = run(lane.handle(text))
        assert out is not None and out["segments"][0]["kind"] == "open_app", text
    assert mac.front == "Slack" and model.texts == []
    lane.begin_turn("open slack")
    assert run(lane.handle("open slack")) is None  # plain "open X" keeps the legacy route (G1, Spotify)


@pytest.mark.parametrize(
    ("text", "keys"),
    [("zoom in", "cmd+="), ("zoom out", "cmd+-"), ("go full screen", "ctrl+cmd+f"), ("make it full screen", "ctrl+cmd+f")],
)
def test_g58_zoom_and_full_screen_are_not_window_maximize(text: str, keys: str) -> None:
    mac = FakeMac()
    lane, *_ = make_lane(mac)
    out = run(say(lane, text))
    assert out is not None and out["segments"][0]["kind"] == "keys"
    assert [a["keys"] for n, a in mac.calls if n == "press_keys"] == [keys]
    assert not [c for c in mac.calls if c[0] == "arrange_window"]


def test_bare_fullscreen_keeps_the_legacy_video_route() -> None:
    lane, *_ = make_lane(FakeMac())
    lane.begin_turn("fullscreen")
    assert run(lane.handle("fullscreen")) is None


def test_open_named_file_single_hit_opens_and_ordinal_choice() -> None:
    mac = FakeMac()
    mac.spotlight = ["/Users/qa/Desktop/bip-qa/invoice.pdf"]
    lane, _model, _traces, spoken = make_lane(mac)
    run(say(lane, "open my invoice"))
    assert mac.preview_file.endswith("invoice.pdf") and spoken == []
    mac.spotlight = ["/Users/qa/a/notes-old.txt", "/Users/qa/a/notes-new.txt"]
    run(say(lane, "open my meeting"))
    assert spoken[-1] == "I couldn't find your meeting."
    mac.spotlight = ["/Users/qa/Desktop/bip-qa/plan-a.pdf", "/Users/qa/Desktop/bip-qa/plan-b.pdf"]
    run(say(lane, "open my plan"))
    assert spoken[-1] == "A or b?"
    run(say(lane, "the second one"))
    assert mac.preview_file.endswith("plan-b.pdf")
    # folders stay on the legacy desktop_control path
    lane.begin_turn("open my downloads")
    assert run(lane.handle("open my downloads")) is None
    # "open the nodes" (typo of Notes) stays on the legacy fuzzy recovery path
    lane.begin_turn("open the nodes")
    assert run(lane.handle("open the nodes")) is None
    lane._looks_like_app = lambda name: name == "nodes"
    lane.begin_turn("open my nodes")
    assert run(lane.handle("open my nodes")) is None


def test_distinguishing_words() -> None:
    assert conv.distinguishing_words(["report-June.pdf", "report-July.pdf"]) == ["June", "July"]
    assert conv.distinguishing_words(["Q1 budget.xlsx", "Q2 budget.xlsx"]) == ["Q1", "Q2"]


def test_g39_swallowed_cmd_n_is_retried_once_and_named_on_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(conv, "CAP_WINDOW", 0.1)
    mac = FakeMac()
    mac.swallow_keys = ["cmd+n"]
    lane, _model, traces, spoken = make_lane(mac)
    out = run(say(lane, "open a window open a new one"))
    assert out is not None and all(s["ok"] for s in out["segments"]) and len(mac.windows) == 3
    assert out["segments"][0]["context"].get("retried") is True
    mac.swallow_keys = ["cmd+n", "cmd+n"]
    out = run(say(lane, "one more make a screenshot"))
    assert out is not None and [s["kind"] for s in out["segments"]] == ["window_new", "screenshot"]
    assert out["segments"][0]["ok"] is False and out["segments"][1]["ok"] is True
    assert spoken == ["Couldn't open another window."]


def test_g40_failed_window_keeps_its_kind_for_one_more(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(conv, "CAP_WINDOW", 0.1)
    mac = FakeMac()
    mac.swallow_keys = ["cmd+n", "cmd+n"]
    lane, *_ = make_lane(mac)
    run(say(lane, "open a window"))
    out = run(say(lane, "open a new one"))
    assert out is not None and out["segments"][0]["kind"] == "window_new"
    out = run(say(lane, "one more"))
    assert out is not None and out["segments"][0]["kind"] == "window_new"
    assert not [a for n, a in mac.calls if n == "press_keys" and a["keys"] == "cmd+t"]


@pytest.mark.parametrize("text", ["switch back to slack", "jump to telegram", "go back to slack", "flip over to slack",
                                  "switch to the slack app"])
def test_g59_app_switch_never_reaches_the_model(text: str) -> None:
    mac = FakeMac()
    lane, model, _traces, spoken = make_lane(mac)
    out = run(say(lane, text))
    assert out is not None and out["segments"][0]["kind"] == "open_app" and model.texts == []
    # v1.0.1: an unknown target is never failed in the lane; the legacy path gets it.
    lane.begin_turn("switch back to zorblax")
    assert run(lane.handle("switch back to zorblax")) is None
    assert spoken == []


def test_g60_lane_turn_broadcasts_latency(monkeypatch: pytest.MonkeyPatch) -> None:
    d = _FakeDaemon()
    d._emit_status = lambda *a, **k: asyncio.sleep(0)  # type: ignore[attr-defined]

    class _WE:
        enabled = False

    d.wake_engine = _WE()
    lane = install(d)
    mac = FakeMac()
    lane.fx = mac
    lane.executor.fx = mac
    out = run(conv.handle_turn(d, lane, "open a window one more"))
    assert out is not None and out["latency"]["model"] is None
    lat = [e for e in d.ipc.events if e.get("type") == "latency"]
    assert lat and lat[-1]["turn_id"] == out["turn_id"] and lat[-1]["total_post_release_ms"] >= 0


@pytest.mark.parametrize(
    "line",
    [
        "Wait wait wait... just checking in! Tap yes if you really want me to do that.",
        "Hold on! Should I really quit TextEdit?",
        "Quick check before I do that one.",  # no confirm words at all: the pending confirm decides
        "Boom, ready when you are!",
    ],
)
def test_r31_every_confirm_required_turn_speaks(line: str) -> None:
    """R31: a turn waiting for a yes must speak its prompt (speech_reason confirm), whatever the persona wording."""
    d = _FakeDaemon()
    d._pending_turn_meta = {"a_1": {"tool": "quit_app"}}  # type: ignore[attr-defined]
    lane = install(d)
    lane.begin_turn("close both")
    run(d._speak_line(line))
    d.trace.record("turn", {"spoken_ack": line, "status": "awaiting_confirm"})
    assert len(d.spoken) == 1 and len(d.spoken[0].split()) <= 10 and d.spoken[0].endswith(("?", ".", "!"))
    assert d.trace.events[-1][1]["speech_reason"] == "confirm" and d.trace.events[-1][1]["spoken_ack"] == d.spoken[0]


def test_r31_without_a_pending_confirm_narration_stays_silent() -> None:
    d = _FakeDaemon()
    d._pending_turn_meta = {}  # type: ignore[attr-defined]
    lane = install(d)
    lane.begin_turn("open slack")
    run(d._speak_line("Boom, ready when you are!"))
    assert d.spoken == []


@pytest.mark.parametrize("text", ["switch back to slack", "switch back to telegram"])
def test_f1_switch_back_to_app_is_a_lane_app_switch(text: str) -> None:
    """17176 F1: 'switch back to <app>' reached the model, which clicked 'Log out' in Telegram."""
    mac = FakeMac()
    lane, model, *_ = make_lane(mac)
    lane.begin_turn(text)
    out = run(lane.handle(text))
    assert out is not None and out["segments"][0]["kind"] == "open_app" and out["model_calls"] == 0
    assert model.texts == [] and not [c for c in mac.calls if c[0] == "click"]


def test_g50_close_all_after_opening_an_app_sends_no_chord() -> None:
    mac = FakeMac()
    lane, _model, _traces, spoken = make_lane(mac)
    run(say(lane, "open chrome open a tab"))
    tabs = mac.windows[0][1]
    lane.mem.burst = [conv.Entity(kind="app", app="Google Chrome")]
    lane.mem.burst_kind = "app"
    run(say(lane, "close all of them"))
    assert mac.windows[0][1] == tabs and len(mac.windows) == 1 and "Google Chrome" in mac.running
    assert spoken[-1] == "Nothing to close."


def test_browser_state_counts_one_chrome_process_and_skips_strips() -> None:
    """17176: mbp runs a windowless main Chrome (9189) and T3 instances; count only the pid that owns the front window."""
    wins = [conv.CGWindow("Google Chrome", 70421, 0, 0, 1728, 1084, pid=37485),
            conv.CGWindow("Google Chrome", 501, 0, 0, 900, 700, pid=9189),
            conv.CGWindow("Google Chrome", 502, 0, 0, 900, 700, pid=9189)]
    assert conv.browser_state_from_windows("Google Chrome", wins).ids == ("70421",)
    assert conv.browser_state_from_windows("Google Chrome", wins, pid=9189).ids == ("501", "502")
    assert conv.browser_state_from_windows("Google Chrome", wins, pid=9189).front_id == "501"


def test_daemon_effects_pin_the_chorded_chrome_pid(monkeypatch: pytest.MonkeyPatch) -> None:
    """Two Chrome pids, one windowless: a cmd+n in the front pid is counted there only; new id = after minus before."""
    monkeypatch.setattr(conv, "_cg_driver", lambda: object())
    world = {"wins": [conv.CGWindow("Google Chrome", 10, 0, 0, 900, 700, pid=200),
                      conv.CGWindow("Google Chrome", 77, 0, 0, 1728, 32, pid=300)]}  # strips are filtered upstream
    fx = conv.DaemonEffects(_FakeDaemon())

    async def _wins() -> list[conv.CGWindow]:
        return list(world["wins"])

    fx._windows = _wins  # type: ignore[method-assign]
    st = run(fx.browser_state("Google Chrome"))
    assert st is not None and st.ids == ("10",) and fx._pin_pid == 200
    # Another process's window comes to the front mid-chain: the pinned count is unchanged.
    world["wins"].insert(0, conv.CGWindow("Google Chrome", 90, 0, 0, 1728, 1084, pid=300))
    assert run(fx.browser_state("Google Chrome")).ids == ("10",)
    world["wins"].insert(0, conv.CGWindow("Google Chrome", 11, 0, 0, 900, 700, pid=200))
    assert run(fx.browser_state("Google Chrome")).ids == ("11", "10")
    fx.unpin()
    assert run(fx.browser_state("Google Chrome")).ids == ("11", "10")


def test_window_ref_is_the_new_id_not_the_front_id() -> None:
    mac = FakeMac()
    lane, *_ = make_lane(mac)
    run(say(lane, "open a window"))
    new_id = str(mac.windows[0][0])
    run(mac.raise_window("Google Chrome", str(mac.original_id)))
    assert lane.mem.burst[-1].ref == new_id
    assert lane.mem.burst[-1].ref != str(mac.original_id)



@pytest.mark.parametrize(
    "text",
    ["go to downloads", "go to applications", "go to my home folder", "open my documents", "show me the trash",
     "go to icloud drive", "switch to the desktop folder", "open recents"],
)
def test_v101_folder_navigation_goes_to_the_legacy_finder_route(text: str) -> None:
    """47175 final L03/N13/N15: folders reached the lane as app_unknown ("I don't see downloads."), no action."""
    mac = FakeMac()
    lane, model, _traces, spoken = make_lane(mac)
    lane.begin_turn(text)
    assert run(lane.handle(text)) is None, text
    assert spoken == [] and model.texts == [] and not [c for c in mac.calls if c[0] == "find_files"]


@pytest.mark.parametrize("text", ["open my files", "open finder", "open the file manager"])
def test_v101_my_files_opens_finder(text: str) -> None:
    mac = FakeMac()
    lane, _model, _traces, spoken = make_lane(mac)
    out = run(say(lane, text))
    assert out is not None and out["segments"][0]["kind"] == "open_app" and mac.front == "Finder"
    assert spoken == [] and not [c for c in mac.calls if c[0] == "find_files"]



def test_v103_new_windows_from_a_full_screen_window_end_up_normal_and_the_users_window_stays() -> None:
    """Andrii 09:16: 23 Chrome windows, each a native full-screen Space; Bip must open small, normal windows."""
    mac = FakeMac()
    mac.fs_inherit = True
    mac.fullscreen.add(mac.original_id)  # the user's own window is in full screen
    lane, model, _traces, spoken = make_lane(mac)
    out = run(say(lane, "open a window open a new one one more one more"))
    assert out is not None and all(s["ok"] for s in out["segments"]) and spoken == [] and model.texts == []
    new = [w[0] for w in mac.windows if w[0] != mac.original_id]
    # Only the first one inherited full screen; once it is normal, the next cmd+n windows open normal by themselves.
    assert len(new) == 4 and not (set(new) & mac.fullscreen) and set(mac.normalized) == {new[-1]}
    assert mac.original_id in mac.fullscreen and mac.original_id not in mac.normalized  # never touched
    # "close all of them" closes exactly the group by id, the user's full-screen window stays
    run(say(lane, "close all of them"))
    assert [w[0] for w in mac.windows] == [mac.original_id] and sorted(mac.closed_by_id) == sorted(new)
    # "open them again": reopened windows are normalized too
    mac.normalized.clear()
    mac.closed[-4:] = [("window", 1)] * 4
    mac.fs_inherit = False
    real_keys = mac._keys

    def _reopen_full_screen(keys: str) -> dict[str, Any]:
        res = real_keys(keys)
        if keys == "cmd+shift+t":
            mac.fullscreen.add(mac.windows[0][0])  # Chrome restores a window into its own full-screen Space
        return res

    mac._keys = _reopen_full_screen  # type: ignore[method-assign]
    run(say(lane, "open them again"))
    assert len(mac.windows) == 5 and mac.fullscreen == {mac.original_id} and len(mac.normalized) == 4
    assert len({(f["x"], f["y"]) for f in mac.normalized.values()}) == 4  # cascaded, not stacked


def test_v103_close_all_of_them_reaches_windows_in_other_spaces() -> None:
    mac = FakeMac()
    lane, *_ = make_lane(mac)
    run(say(lane, "open a window one more"))
    group = [w[0] for w in mac.windows[:2]]
    mac.fullscreen.update(group)  # the user sent both to full screen Spaces (off the current Space)
    run(say(lane, "close all of them"))
    assert [w[0] for w in mac.windows] == [mac.original_id] and sorted(mac.closed_by_id) == sorted(group)
    assert not [a for n, a in mac.calls if n == "press_keys" and a["keys"] == "cmd+shift+w"]


@pytest.mark.parametrize("text", ["make it bigger", "bigger", "make the window bigger", "maximize it"])
def test_v103_make_it_bigger_never_enters_native_full_screen(text: str) -> None:
    mac = FakeMac()
    lane, *_ = make_lane(mac)
    run(say(lane, "take a screenshot open it"))
    run(say(lane, text))
    assert ("arrange_window", {"app": "Preview", "layout": "maximize"}) in mac.calls
    assert not [a for n, a in mac.calls if n == "press_keys" and a["keys"] == "ctrl+cmd+f"]


def test_v103_only_explicit_full_screen_phrasing_sends_the_full_screen_chord() -> None:
    mac = FakeMac()
    lane, *_ = make_lane(mac)
    run(say(lane, "make it full screen"))
    assert [a["keys"] for n, a in mac.calls if n == "press_keys"] == ["ctrl+cmd+f"]


def test_v103_browser_state_from_ax_lists_every_space() -> None:
    wins = [{"id": "5", "fullscreen": True, "minimized": False, "focused": False},
            {"id": "9", "fullscreen": False, "minimized": True, "focused": True}]
    st = conv.browser_state_from_ax(wins)
    assert st.windows == 2 and st.front_id == "9" and st.ids == ("5", "9") and st.fullscreen == ("5",)


def test_v103_daemon_effects_outside_live_never_use_ax() -> None:
    fx = conv.DaemonEffects(_FakeDaemon())
    assert fx.live is False
    assert run(fx.normalize_window("Google Chrome", "5")) is False
    assert run(fx.close_window("Google Chrome", "5")) is False



RAW_ERRORS = [
    ("open vs code", "Command timed out after 6.0s: /usr/bin/osascript."),
    ("open vs code", "Couldn't open Visual Studio Code: Failed to open Visual Studio Code: Timed out opening Visual Studio Code.app."),
    ("open the products menu", "Menu 'Products' not found in Google Chrome. Available menus: Apple, Chrome, File, Edit, View, History, Bookmarks, Profiles, Tab, Window, Help."),
    ("show thumbnails", "Menu item 'Thumbnails' not found under 'View' in Google Chrome."),
    ("open bluetooth", "Couldn't find an app called Bluetooth."),
    ("go to the vpn", "I don't see VPN."),
    ("click accept", "Click failed: ref e12 not in snapshot (AXButton)."),
    ("open notes", "native_uds_error: [Errno 61] Connection refused"),
    ("open mail", "Error: osascript exited with code 1: execution error: Not authorized to send Apple events to Mail. (-1743)"),
    ("summarize it", "I'm offline right now, so I can't escalate to Gemini."),
    ("do it", "Unsupported native tool: frobnicate"),
    ("close the window", "Traceback (most recent call last): KeyError: 'window_id'"),
]
_FORBIDDEN = re.compile(
    r"(?i)osascript|applescript|apple event|\bax[a-z]*\b|\bref\b|\be\d+\b|\d+(?:\.\d+)?\s*s\b|seconds?|timed? ?out|timeout|"
    r"failed to|\berror\b|exception|traceback|\.app\b|/|:|available|errno|_"
)


@pytest.mark.parametrize(("utterance", "raw"), RAW_ERRORS)
def test_v104_raw_errors_become_short_natural_lines(utterance: str, raw: str) -> None:
    d = _FakeDaemon()
    lane = install(d)
    lane.begin_turn(utterance)
    run(d._speak_line(raw))
    assert len(d.spoken) == 1, raw
    line = d.spoken[0]
    assert len(line.split()) <= 10 and not _FORBIDDEN.search(line), (raw, line)
    d.trace.record("turn", {"spoken_ack": raw})
    assert d.trace.events[-1][1]["raw_ack"] == raw and d.trace.events[-1][1]["spoken_ack"] == line


def test_v104_failure_lines_name_the_target_and_rotate() -> None:
    sh = conv.SpeechShaper()
    a = sh.failure("Couldn't open Visual Studio Code: Failed to open Visual Studio Code: Timed out opening Visual Studio Code.app.")
    assert "VS Code" in a
    b = sh.failure("Couldn't open Visual Studio Code: Failed to open Visual Studio Code: Timed out opening Visual Studio Code.app.")
    assert a != b and "VS Code" in b
    assert "Products" in sh.failure("Menu 'Products' not found in Google Chrome. Available menus: Apple, Chrome, File.")
    assert "Bluetooth" in sh.failure("Couldn't find an app called Bluetooth.")
    assert sh.failure("Command timed out after 6.0s: /usr/bin/osascript.", "open vs code").find("VS Code") >= 0
    # clean lane lines stay as they are
    assert sh.failure("No browser tab open.") == "No browser tab open."
    assert sh.failure("Couldn't open another window.") == "Couldn't open another window."


def test_v104_model_acks_never_spoken_and_offline_tail_does_not_leak() -> None:
    """M8: 'Haha, knocked every single one ... Still offline.' was spoken aloud in quiet mode."""
    for mode in ("quiet", "talkative"):
        d = _FakeDaemon()
        lane = install(d)
        lane.voice_mode = mode
        lane.begin_turn("close all the windows in chrome")
        run(d._speak_line("Haha, knocked every single one of those out in half a second! Still offline."))
        run(d._speak_line("Hey, pulled that app right up for you!"))
        assert d.spoken == ([] if mode == "quiet" else ["Done.", "Done."][:len(d.spoken)])
        assert all(len(x.split()) <= 4 for x in d.spoken)


def test_v104_talkative_acks_are_deterministic_and_short() -> None:
    d = _FakeDaemon()
    d.entity_resolver = type("R", (), {"match_entity": lambda self, n, categories=(): type("M", (), {"resolved": n.title(), "score": 100.0})()})()
    lane = install(d)
    lane.voice_mode = "talkative"
    lane.begin_turn("open slack")
    run(d._speak_line("Ooh, Slack is up and ready to roll!"))
    lane.begin_turn("quit spotify")
    run(d._speak_line("Hey, pulled that app right up for you!"))
    assert d.spoken == ["Opened Slack.", "Closed Spotify."]


def test_v104_answers_and_questions_are_capped_and_sentences_never_repeat() -> None:
    d = _FakeDaemon()
    lane = install(d)
    lane.begin_turn("what is on my calendar")
    run(d._speak_line("The calendar shows November 2026 with three reminders. First one is dentist. Second is gym and many other things "
                      "that go on and on forever and ever."))
    assert len(d.spoken[0].split()) <= 25 and d.spoken[0].count(".") <= 2
    lane.begin_turn("close the window")
    run(d._speak_line("Couldn't close the window. Couldn't close the window."))
    run(d._speak_line("Couldn't close the window."))
    assert d.spoken[1:] == ["Couldn't close the window."]


def test_v104_answer_cards_and_status_bubbles_are_shaped() -> None:
    d = _FakeDaemon()
    lane = install(d)
    lane.begin_turn("open products menu")
    raw = "Menu 'Products' not found in Google Chrome. Available menus: Apple, Chrome."
    run(d.ipc.broadcast({"type": "answer_card", "source": "local", "text": raw}))
    run(d.ipc.broadcast({"type": "status", "state": "blocked", "say": raw}))
    run(d._speak_line(raw))
    texts = [e.get("text") or e.get("say") for e in d.ipc.events]
    assert texts[0] == texts[1] == d.spoken[0] and "Available" not in texts[0]


def test_spotify_signature_line_is_spoken_in_quiet_mode() -> None:
    # 29.11: Andrii wants "Too damn easy!" when Bip starts the song, quiet mode or not.
    from core.pipelines import SPOTIFY_PLAY_SIGNATURE_LINE

    mac = FakeMac()
    lane, _model, _traces, _spoken = make_lane(mac)
    assert lane.voice_mode == "quiet"
    lane.begin_turn("open spotify and play ac dc back in black")
    assert lane.gate_speech(SPOTIFY_PLAY_SIGNATURE_LINE) is True
    assert lane.turn_spoken == ["Too damn easy!"]
