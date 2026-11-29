"""v1.0.4 ui_intents: deterministic search / write / click-by-label and model tool-call guards (audit M1-M3, M7, M10, M11)."""

from __future__ import annotations

import asyncio
import pathlib
import tempfile
import time
from typing import Any

import pytest

from core import ui_intents as ui
from core.daemon import BipDaemon
from core.desktop_control import EpisodicContext
from core.mlx_brain import GenerationResult, ParsedToolCall
from core.security import ScreenElement
from core.telemetry import TelemetryStore
from core.voice import DEFAULT_GRADIUM_VOICE_ID, SpeakResult


def el(ref: str, role: str, title: str, **kw: Any) -> ScreenElement:
    return ScreenElement(ref=ref, role=role, title=title, **kw)


def plan(utt: str, front: str, elements: list[ScreenElement], url: str = "", resnap: Any = None) -> ui.UIPlan | None:
    return asyncio.run(ui.plan_turn(utt, front_app=front, active_url=url, elements=elements, resnapshot=resnap))


def calls_of(p: ui.UIPlan | None) -> list[tuple[str, dict[str, Any]]]:
    assert p is not None
    return [(c.name, dict(c.arguments)) for c in p.tool_calls]


YOUTUBE = [
    el("e1", "AXTextField", "Address and search bar"),
    el("e2", "AXComboBox", "Search"),
    el("e3", "AXButton", "Search"),
    el("e4", "AXLink", "Home"),
]
COOKIES = [
    el("e1", "AXTextField", "Address and search bar"),
    el("e2", "AXButton", "Reject the use of cookies and other data for the purposes described"),
    el("e3", "AXButton", "Accept the use of cookies and other data for the purposes described"),
    el("e4", "AXButton", "More options"),
    el("e5", "AXButton", "Show all"),
]
SETTINGS = [
    el("e1", "AXOutline", "Sidebar"),
    el("e2", "AXTextField", "Search"),
    el("e3", "AXCell", ""),
    el("e4", "AXCell", ""),
]
CHAT = [
    el("e1", "AXButton", "New message"),
    el("e2", "AXTextArea", "Message #general", focused=True),
    el("e3", "AXButton", "Send"),
]


# ---------------------------------------------------------------- M2 search


def test_m2_search_on_known_site_opens_results_url_with_zero_model_calls() -> None:
    t0 = time.perf_counter()
    p = plan("search for some music", "Google Chrome", YOUTUBE, url="https://www.youtube.com/")
    assert calls_of(p) == [("web_search", {"site": "youtube", "query": "some music"})]
    assert (time.perf_counter() - t0) * 1000 < 300


def test_m2_named_site_wins_even_from_another_page() -> None:
    p = plan("now you need to search for some music in YouTube", "Google Chrome", [], url="https://example.org/")
    assert calls_of(p) == [("web_search", {"site": "youtube", "query": "some music"})]
    p2 = plan("find cheap headphones on amazon", "Finder", [])
    assert calls_of(p2) == [("web_search", {"site": "amazon", "query": "cheap headphones"})]
    p3 = plan("look up the eiffel tower on wikipedia", "Safari", [])
    assert calls_of(p3) == [("web_search", {"site": "wikipedia", "query": "the eiffel tower"})]


def test_m2_unknown_page_types_into_page_search_field_never_the_address_bar() -> None:
    p = plan("search for blue shoes", "Google Chrome", YOUTUBE, url="https://shop.example.com/")
    assert calls_of(p) == [("type_text", {"ref": "e2", "text": "blue shoes", "submit": True})]
    assert p is not None and p.expect_url_change


def test_m2_only_address_bar_falls_back_to_google_results() -> None:
    p = plan("search for blue shoes", "Google Chrome", [YOUTUBE[0]], url="https://shop.example.com/")
    assert calls_of(p) == [("web_search", {"site": "google", "query": "blue shoes"})]


def test_m2_system_settings_search_types_into_its_field() -> None:
    p = plan("search for vpn", "System Settings", SETTINGS)
    assert calls_of(p) == [("type_text", {"ref": "e2", "text": "vpn", "submit": False})]


def test_search_in_other_apps_stays_with_the_model() -> None:
    assert plan("search for invoices", "Finder", [el("e1", "AXButton", "Back")]) is None


def test_verify_plan_url_change_or_field_value() -> None:
    p = ui.UIPlan(kind="search", query="blue shoes", expect_url_change=True)
    assert ui.verify_plan(p, before_url="https://a.example/", after_url="https://a.example/s?q=blue+shoes", elements=[])
    assert ui.verify_plan(p, before_url="u", after_url="u", elements=[el("e1", "AXComboBox", "Search blue shoes")])
    assert not ui.verify_plan(p, before_url="u", after_url="u", elements=[el("e1", "AXComboBox", "Search")])


# ---------------------------------------------------------------- M3 / M6 click by label


def test_m3_accept_all_beats_reject_and_show_all() -> None:
    p = plan("If you want to create a rate, you can press Accept All", "Google Chrome", COOKIES,
             url="https://consent.example.com/")
    assert calls_of(p) == [("click", {"ref": "e3"})]


def test_m3_exact_short_label_beats_long_description() -> None:
    els = COOKIES + [el("e6", "AXButton", "Accept all")]
    p = plan("press accept all", "Google Chrome", els)
    assert calls_of(p) == [("click", {"ref": "e6"})]


def test_m6_send_beats_new_message() -> None:
    p = plan("you need to press on the button send", "Slack", CHAT)
    assert calls_of(p) == [("click", {"ref": "e3"})]


def test_fuzzy_and_prefix_label_match() -> None:
    els = [el("e1", "AXButton", "Subscribe"), el("e2", "AXButton", "Share")]
    assert calls_of(plan("click subscrib", "Google Chrome", els)) == [("click", {"ref": "e1"})]
    assert calls_of(plan("tap the subscribe button", "Google Chrome", els)) == [("click", {"ref": "e1"})]


def test_absent_label_clicks_nothing_and_says_short_line() -> None:
    p = plan("press continue", "Google Chrome", COOKIES)
    assert p is not None and p.tool_calls == [] and p.say == "I don't see continue."


def test_ambiguous_label_clicks_nothing() -> None:
    els = [el("e1", "AXButton", "Save"), el("e2", "AXButton", "Save")]
    p = plan("click save", "TextEdit", els)
    assert p is not None and p.tool_calls == [] and p.say.startswith("I don't see")


def test_missing_label_resnapshots_with_goal_before_giving_up() -> None:
    seen: list[tuple[str, int]] = []

    async def resnap(goal: str, max_elements: int) -> list[ScreenElement]:
        seen.append((goal, max_elements))
        return [el("e41", "AXButton", "Continue")]

    p = plan("press continue", "Google Chrome", COOKIES, resnap=resnap)
    assert seen == [("continue", ui.RESNAPSHOT_MAX_ELEMENTS)]
    assert calls_of(p) == [("click", {"ref": "e41"})]


def test_m1_containers_and_empty_labels_are_never_click_targets() -> None:
    p = plan("click sidebar", "System Settings", SETTINGS)
    assert p is not None and p.tool_calls == []


def test_m1_system_settings_panes_are_not_claimed() -> None:
    assert plan("go to the VPN", "System Settings", SETTINGS) is None
    assert plan("open Bluetooth", "System Settings", SETTINGS) is None


def test_soft_verbs_and_chains_stay_with_their_routes() -> None:
    menu = [el("e1", "AXMenuBarItem", "Window"), el("e2", "AXButton", "New Tab")]
    assert plan("open a window one more", "Google Chrome", menu) is None
    assert plan("open a new tab", "Google Chrome", menu) is None
    assert plan("open Slack", "Google Chrome", menu) is None
    assert plan("open Documents", "Finder", [el("e1", "AXCell", "Documents")]) is None
    assert plan("press enter", "Slack", CHAT) is None
    assert plan("press cmd k", "Slack", CHAT) is None


def test_no_snapshot_declines() -> None:
    assert plan("press continue", "Google Chrome", []) is None
    assert plan("type hello", "Slack", []) is None


# ---------------------------------------------------------------- M7 calendar


def test_m7_calendar_dates_never_click() -> None:
    cal = [el("e1", "AXButton", "Day"), el("e2", "AXButton", "Month")]
    for utt in ("choose the Friday November 6th", "go to November 6", "show me the 6th of november"):
        p = plan(utt, "Calendar", cal)
        assert p is not None and p.tool_calls == [] and p.say == "I can't pick dates yet.", utt


# ---------------------------------------------------------------- write / message (supervisor 09:36)


def test_write_down_types_into_focused_composer() -> None:
    els = [el("e1", "AXButton", "Import 2 sessions"), el("e2", "AXTextArea", "Write a message", focused=True)]
    assert calls_of(plan("Cool, write down hello", "Claude", els)) == [
        ("type_text", {"ref": "e2", "text": "hello", "submit": False})
    ]
    assert calls_of(plan("In Claude Code message hello", "Claude", els)) == [
        ("type_text", {"ref": "e2", "text": "hello", "submit": False})
    ]


def test_write_in_notes_or_create_note_goes_to_the_model() -> None:
    assert plan("write down hello", "Notes", CHAT) is None
    assert plan("create a note buy milk", "Slack", CHAT) is None


def test_meta_utterance_is_not_a_write() -> None:
    assert ui.parse_write("Great, you can send a message") is None
    assert ui.parse_write("Yeah you can send this message") is None
    assert plan("Great, you can send a message", "Slack", CHAT) is None


# ---------------------------------------------------------------- guards


def _guard(utt: str, calls: list[ParsedToolCall], els: list[ScreenElement]) -> ui.GuardResult:
    return ui.guard_tool_calls(utt, calls, els)


def test_m1_guard_blocks_container_click() -> None:
    g = _guard("go to the VPN", [ParsedToolCall("click", {"ref": "e1"})], SETTINGS)
    assert g.calls == [] and g.line == "I don't see VPN."


def test_guard_blocks_empty_label_click() -> None:
    g = _guard("click the thing", [ParsedToolCall("click", {"ref": "e3"})], SETTINGS)
    assert g.calls == [] and g.blocked == [("click", "empty_label")]


def test_m10_question_never_acts() -> None:
    finder = [el("e1", "AXCell", "Desktop")]
    for utt in ("which one was it", "what is this?", "where did it go"):
        g = _guard(utt, [ParsedToolCall("click", {"ref": "e1"})], finder)
        assert g.calls == [] and g.line == "I'm not sure.", utt
    assert not ui.is_question("Can you please close the window?")


def test_m11_background_speech_never_types() -> None:
    g = _guard("Cursor DeepSeek Harness Firm",
               [ParsedToolCall("type_text", {"ref": "e2", "text": "Cursor DeepSeek Harness Firm"})], SETTINGS)
    assert g.calls == [] and g.line == "What should I type?"


def test_m5_meta_utterance_is_never_typed() -> None:
    g = _guard("Great, you can send a message",
               [ParsedToolCall("type_text", {"ref": "e2", "text": "Great, you can send a message"})], CHAT)
    assert g.calls == [] and g.line == "What should I type?"


def test_explicit_typing_passes_guard() -> None:
    call = ParsedToolCall("type_text", {"ref": "e2", "text": "see you at noon"})
    g = _guard("type see you at noon in the chat please", [call], CHAT)
    assert g.calls == [call] and not g.blocked


def test_m3_guard_blocks_unasked_chord_and_label_mismatch() -> None:
    g = _guard("you can press Accept All", [ParsedToolCall("press_keys", {"keys": "cmd+r"})], COOKIES)
    assert g.calls == [] and g.line == "I don't see Accept All."
    g2 = _guard("press send", [ParsedToolCall("click", {"ref": "e1"})], CHAT)
    assert g2.calls == [] and g2.blocked == [("click", "label_mismatch")]
    ok = ParsedToolCall("press_keys", {"keys": "cmd+r"})
    assert _guard("press command r", [ok], COOKIES).calls == [ok]


def test_write_intent_never_clicks() -> None:
    els = [el("e1", "AXButton", "Import 2 sessions")]
    g = _guard("In Claude Code message hello", [ParsedToolCall("click", {"ref": "e1"})], els)
    assert g.calls == [] and g.blocked == [("click", "write_intent")]


def test_ordinary_model_calls_pass() -> None:
    calls = [ParsedToolCall("open_app", {"app": "Slack"}), ParsedToolCall("scroll", {"direction": "down"})]
    assert _guard("open slack and scroll down", calls, CHAT).calls == calls


# ---------------------------------------------------------------- daemon integration


class _Voice:
    def __init__(self) -> None:
        self.spoken: list[str] = []

    async def speak(self, text: str, *, offline: bool = True, wait: bool = True) -> SpeakResult:
        self.spoken.append(text)
        return SpeakResult(mode="ptts_offline", voice_id=DEFAULT_GRADIUM_VOICE_ID, ttfb_ms=1.0, chunks_played=1)


class _Brain:
    def __init__(self, calls: list[ParsedToolCall]) -> None:
        self.calls = calls
        self.n = 0

    def begin_speculative_prefill(self, context: str, screen_text: str, window_id: Any) -> float:
        return 0.0

    def generate_tool_calls(self, command_text: str, window_id: Any, **kwargs: Any) -> GenerationResult:
        self.n += 1
        return GenerationResult(tool_calls=list(self.calls), llm_ms=5.0)


async def _daemon_turn(
    tmp_path: pathlib.Path, utt: str, front: str, els: list[ScreenElement], brain_calls: list[ParsedToolCall],
    url: str = "",
) -> tuple[dict[str, Any], list[tuple[str, dict[str, Any]]], _Brain, _Voice]:
    executed: list[tuple[str, dict[str, Any]]] = []

    async def exec_fn(tool: str, args: dict[str, Any]) -> dict[str, Any]:
        executed.append((tool, dict(args)))
        return {"ok": True, "verified": True, "detail": f"ok:{tool}"}

    brain = _Brain(brain_calls)
    voice = _Voice()
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="bip_ui_") as short_dir:
        telemetry = TelemetryStore(db_path=tmp_path / "tel.sqlite3")
        daemon = BipDaemon(
            socket_path=pathlib.Path(short_dir) / "ui.sock",
            telemetry=telemetry,
            episodic=EpisodicContext(tmp_path / "ep.json"),
            brain=brain,  # type: ignore[arg-type]
            voice_out=voice,  # type: ignore[arg-type]
            tool_executor=exec_fn,
            trace_log_path=tmp_path / "traces.jsonl",
            offline=True,
            enable_pipelines=True,
        )
        daemon.update_context(front_app=front, window_id=7, window_title="w", active_url=url)
        daemon.update_screen_snapshot(els, front_app=front, window_id=7, window_title="w", active_url=url)
        await daemon.start()
        try:
            res = await daemon.handle_utterance(utt, refresh_context=False)
        finally:
            await daemon.stop()
            telemetry.close()
    return res, executed, brain, voice


@pytest.mark.asyncio
async def test_daemon_click_by_label_runs_before_the_model(tmp_path: pathlib.Path) -> None:
    _res, executed, brain, _voice = await _daemon_turn(
        tmp_path, "you can press Accept All", "TextEdit", COOKIES, [ParsedToolCall("press_keys", {"keys": "cmd+r"})]
    )
    assert brain.n == 0
    assert ("click", {"ref": "e3"}) in executed
    assert all(t != "press_keys" for t, _ in executed)


@pytest.mark.asyncio
async def test_daemon_guard_blocks_container_click_from_model(tmp_path: pathlib.Path) -> None:
    _res, executed, _brain, voice = await _daemon_turn(
        tmp_path, "which one was it", "TextEdit", SETTINGS, [ParsedToolCall("click", {"ref": "e1"})]
    )
    assert all(t != "click" for t, _ in executed)
    assert voice.spoken and voice.spoken[-1]


# ---------------------------------------------------------------- item 6: unknown tool is not a safety event


async def _daemon_events(
    tmp_path: pathlib.Path, utt: str, calls: list[ParsedToolCall], els: list[ScreenElement] | None = None
) -> tuple[dict[str, Any], list[dict[str, Any]], _Voice]:
    events: list[dict[str, Any]] = []

    async def exec_fn(tool: str, args: dict[str, Any]) -> dict[str, Any]:
        return {"ok": True, "verified": True, "detail": f"ok:{tool}"}

    voice = _Voice()
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="bip_ui_") as short_dir:
        telemetry = TelemetryStore(db_path=tmp_path / "tel.sqlite3")
        daemon = BipDaemon(
            socket_path=pathlib.Path(short_dir) / "ui.sock",
            telemetry=telemetry,
            episodic=EpisodicContext(tmp_path / "ep.json"),
            brain=_Brain(calls),  # type: ignore[arg-type]
            voice_out=voice,  # type: ignore[arg-type]
            tool_executor=exec_fn,
            trace_log_path=tmp_path / "traces.jsonl",
            offline=True,
        )

        async def capture(event: dict[str, Any]) -> int:
            events.append(dict(event))
            return 0

        daemon.ipc.broadcast = capture  # type: ignore[method-assign]
        daemon.update_context(front_app="TextEdit", window_id=7, window_title="w")
        if els:
            daemon.update_screen_snapshot(els, front_app="TextEdit", window_id=7, window_title="w")
        await daemon.start()
        try:
            res = await daemon.handle_utterance(utt, refresh_context=False)
        finally:
            await daemon.stop()
            telemetry.close()
    return res, events, voice


@pytest.mark.asyncio
async def test_hallucinated_tool_is_unsupported_not_denied(tmp_path: pathlib.Path) -> None:
    res, events, voice = await _daemon_events(tmp_path, "zap the countdown thing", [ParsedToolCall("delete_timer", {})])
    assert res["status"] == "unsupported"
    assert voice.spoken and "shield" not in voice.spoken[-1].lower()
    assert not [e for e in events if e.get("type") in {"guardrail", "security_alert"}]


@pytest.mark.asyncio
async def test_real_block_sends_one_guardrail_event(tmp_path: pathlib.Path) -> None:
    res, events, _voice = await _daemon_events(
        tmp_path, "show me the system accounts file", [ParsedToolCall("open_file", {"path": "/etc/master.passwd"})]
    )
    assert res["status"] == "denied"
    guard = [e for e in events if e.get("type") == "guardrail"]
    assert len(guard) == 1 and guard[0]["tool"] == "open_file" and guard[0]["reason"]
    assert set(guard[0]) == {"type", "turn_id", "tool", "reason", "summary"}


# ---------------------------------------------------------------- item 7: quick_ops first, missing module is a no-op


def test_quick_op_missing_module_is_noop(monkeypatch: pytest.MonkeyPatch) -> None:
    import sys

    monkeypatch.setitem(sys.modules, "core.quick_ops", None)  # import raises ImportError
    assert asyncio.run(ui.try_quick_op("type hello", {}, None)) is None


@pytest.mark.asyncio
async def test_quick_op_runs_before_ui_routes_and_model(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import sys
    import types

    seen: list[str] = []
    fake = types.ModuleType("core.quick_ops")

    async def try_quick_op(utterance: str, context: Any, daemon: Any) -> dict[str, Any] | None:
        seen.append(utterance)
        return {"turn_id": "t_q", "status": "ok", "tools": ["type_text"], "bytes_uploaded": 0, "redacted_pii_boxes": 0}

    fake.try_quick_op = try_quick_op  # type: ignore[attr-defined]
    import core

    monkeypatch.setattr(core, "quick_ops", fake, raising=False)  # package-attribute seam
    monkeypatch.setitem(sys.modules, "core.quick_ops", fake)  # and the sys.modules seam together
    res, executed, brain, _voice = await _daemon_turn(tmp_path, "you can press Accept All", "TextEdit", COOKIES, [])
    assert seen == ["you can press Accept All"] and res["turn_id"] == "t_q"
    assert brain.n == 0 and executed == []


# ---------------------------------------------------------------- item 8: bare noun phrase on a search site


def test_bare_word_on_youtube_is_a_search() -> None:
    p = plan("Music", "Google Chrome", YOUTUBE, url="https://www.youtube.com/")
    assert calls_of(p) == [("web_search", {"site": "youtube", "query": "Music"})]
    p2 = plan("lofi study beats", "Google Chrome", [], url="https://www.google.com/")
    assert calls_of(p2) == [("web_search", {"site": "google", "query": "lofi study beats"})]


def test_bare_word_right_after_bip_opened_a_site(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(ui._LAST_SITE, "site", None)
    ui.note_opened_url("https://www.youtube.com/", 100.0)
    assert ui.recent_site(150.0) == "youtube"
    assert ui.recent_site(100.0 + ui.LAST_SITE_TTL_SEC + 1) is None
    p = plan("Music", "Google Chrome", [], url="", resnap=None)
    assert p is None  # no front site and no last_site passed
    p2 = asyncio.run(ui.plan_turn("Music", front_app="Google Chrome", active_url="", elements=[], last_site="youtube"))
    assert calls_of(p2) == [("web_search", {"site": "youtube", "query": "Music"})]


def test_bare_word_negatives() -> None:
    for utt in ("pause", "next", "yes", "thanks", "full screen", "try it again", "open it", "what is it?",
                "close all the windows now", "go back"):
        assert plan(utt, "Google Chrome", YOUTUBE, url="https://www.youtube.com/") is None, utt
    assert plan("Music", "Finder", [el("e1", "AXCell", "Music")]) is None
    assert plan("Music", "Google Chrome", YOUTUBE, url="https://news.example.com/") is None


# ---------------------------------------------------------------- item 5: open a Finder item by fuzzy name, never by click


@pytest.fixture
def home(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> pathlib.Path:
    monkeypatch.setitem(ui._PENDING, "options", [])
    monkeypatch.setitem(ui._LAST_ITEM, "path", "")
    desk = tmp_path / "Desktop"
    desk.mkdir()
    (tmp_path / "Downloads").mkdir()
    (tmp_path / "Documents").mkdir()
    (desk / "Agentic Hackathon 27.11 _ Demo Page.html").write_text("x")
    (desk / "Agentic Hackathon 27.11 _ Demo Page_files").mkdir()
    (desk / "Budget 2026.xlsx").write_text("x")
    (tmp_path / "Downloads" / "Trip Photos").mkdir()
    return tmp_path


def _open_plan(utt: str, home: pathlib.Path, front: str = "Finder", els: list[ScreenElement] | None = None,
               now: float = 1000.0) -> ui.UIPlan | None:
    return asyncio.run(ui.plan_turn(utt, front_app=front, active_url="", elements=els or [], home=home, now=now))


def test_item5_stt_typo_opens_the_document_not_its_files_folder(home: pathlib.Path) -> None:
    p = _open_plan("Can you open the file on my desktop it named genetic hackathon", home, front="T3 Code")
    assert calls_of(p) == [("open_file", {"path": str(home / "Desktop" / "Agentic Hackathon 27.11 _ Demo Page.html")})]
    p2 = _open_plan("open argentic hackathon", home)
    assert calls_of(p2)[0][1]["path"].endswith("Demo Page.html")


def test_item5_folder_word_prefers_the_folder(home: pathlib.Path) -> None:
    p = _open_plan("open the agentic hackathon folder", home)
    assert calls_of(p) == [("open_file", {"path": str(home / "Desktop" / "Agentic Hackathon 27.11 _ Demo Page_files")})]


def test_item5_location_and_folder_items(home: pathlib.Path) -> None:
    p = _open_plan("open trip photos in downloads", home, front="Safari")
    assert calls_of(p) == [("open_file", {"path": str(home / "Downloads" / "Trip Photos")})]


def test_item5_two_close_candidates_ask_and_resolve_next_turn(home: pathlib.Path) -> None:
    (home / "Desktop" / "Agentic Hackathon 27.11 _ Demo Page.html").unlink()
    (home / "Desktop" / "Agentic Hackathon Notes.txt").write_text("x")
    (home / "Desktop" / "Agentic Hackathon Notes").mkdir()
    p = _open_plan("open agentic hackathon notes", home)
    assert p is not None and p.tool_calls == [] and p.say == "The page or the folder?"
    assert len(p.say.split()) <= 8
    p2 = _open_plan("the folder", home, now=1005.0)
    assert calls_of(p2) == [("open_file", {"path": str(home / "Desktop" / "Agentic Hackathon Notes")})]


def test_item5_open_this_folder_uses_selection_then_last_touched(home: pathlib.Path) -> None:
    sel = [el("e1", "AXImage", "Budget 2026.xlsx", focused=True)]
    assert calls_of(_open_plan("you can open this folder", home, els=sel)) == [
        ("open_file", {"path": str(home / "Desktop" / "Budget 2026.xlsx")})
    ]
    # A bare name said in Finder becomes "this" for the next turn.
    assert _open_plan("Argentic Hackathon", home, now=1000.0) is None
    p = _open_plan("you can open this folder", home, now=1010.0)
    assert calls_of(p)[0][1]["path"].endswith("Demo Page.html")


def test_item5_unknown_names_and_apps_stay_with_their_routes(home: pathlib.Path) -> None:
    assert _open_plan("open Slack", home) is None
    assert _open_plan("open Slack", home, front="Google Chrome") is None
    p = _open_plan("open the file named quarterly plan", home)
    assert p is not None and p.tool_calls == [] and p.say == "I don't see quarterly plan."
    assert _open_plan("open it", home, front="Google Chrome") is None


def test_item5_guard_turns_finder_icon_click_into_open_by_path(home: pathlib.Path) -> None:
    els = [el("e1", "AXImage", "Agentic Hackathon 27.11 _ Demo Page_files")]
    g = ui.guard_tool_calls("you can open this folder", [ParsedToolCall("click", {"ref": "e1"})], els,
                            front_app="Finder", home=home)
    assert [(c.name, c.arguments) for c in g.calls] == [
        ("open_file", {"path": str(home / "Desktop" / "Agentic Hackathon 27.11 _ Demo Page_files")})
    ]
    # A plain click (no open intent) stays a click.
    g2 = ui.guard_tool_calls("select the demo page files", [ParsedToolCall("click", {"ref": "e1"})], els, front_app="Finder", home=home)
    assert [c.name for c in g2.calls] == ["click"]


def test_item_tokens_ignore_dates_extensions_and_underscores() -> None:
    assert ui.item_tokens("Agentic Hackathon 27.11 _ Demo Page_files") == ["agentic", "hackathon", "demo", "page"]
    assert ui.item_tokens("Budget 2026.xlsx") == ["budget"]


# ---------------------------------------------------------------- 10:00 cases: "click on it", bare word, meta talk


def test_click_on_it_reresolves_last_clicked_label(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(ui._LAST_LABEL, "label", "")
    els = [el("e1", "AXButton", "Chat with the assistant"), el("e2", "AXButton", "Threads")]
    p0 = asyncio.run(ui.plan_turn("can you click on it", front_app="Slack", active_url="", elements=els, now=10.0))
    assert p0 is not None and p0.tool_calls == [] and p0.say == "Which one?"
    ui.note_clicked_label("Threads", 10.0)

    async def resnap(goal: str, max_elements: int) -> list[ScreenElement]:
        assert goal == "Threads"
        return [el("e7", "AXButton", "Chat with the assistant"), el("e9", "AXButton", "Threads")]

    p = asyncio.run(ui.plan_turn("can you click on it", front_app="Slack", active_url="", elements=els,
                                 resnapshot=resnap, now=20.0))
    assert calls_of(p) == [("click", {"ref": "e9"})]
    p2 = asyncio.run(ui.plan_turn("press that again", front_app="Slack", active_url="", elements=[els[0]], now=30.0))
    assert p2 is not None and p2.tool_calls == [] and p2.say == "I don't see Threads."
    assert ui.last_clicked_label(10.0 + ui.LABEL_MEMORY_TTL_SEC + 1) == ""


def test_bare_word_without_context_never_menus_or_clicks() -> None:
    g = ui.guard_tool_calls("Conversation", [ParsedToolCall("invoke_menu", {"path": ["Conversation", "New"]})], [])
    assert g.calls == [] and g.line == "What should I do with that?"
    ok = ParsedToolCall("open_app", {"app": "Spotify"})
    assert ui.guard_tool_calls("Spotify", [ok], []).calls == [ok]


def test_meta_talk_and_stale_web_query_get_no_tool() -> None:
    stale = ParsedToolCall("web_answer", {"query": "Can you please open swag"})
    g = ui.guard_tool_calls("I wanted to do it by myself or what", [stale], [])
    assert g.calls == [] and g.blocked == [("web_answer", "meta_talk")]
    g2 = ui.guard_tool_calls("tell me something nice", [stale], [])
    assert g2.calls == [] and g2.blocked == [("web_answer", "stale_query")]
    fresh = ParsedToolCall("web_answer", {"query": "Berlin weather today"})
    assert ui.guard_tool_calls("what's the weather in Berlin", [fresh], []).calls == [fresh]
    assert ui.is_meta_talk("why did you open that")
    assert not ui.is_meta_talk("open the weather app")


def _seam_fake(seen: list[str]) -> Any:
    import types

    fake = types.ModuleType("core.quick_ops")

    async def try_quick_op(utterance: str, context: Any, daemon: Any) -> dict[str, Any] | None:
        seen.append(utterance)
        return {"turn_id": "t_f", "status": "ok", "tools": [], "bytes_uploaded": 0, "redacted_pii_boxes": 0}

    fake.try_quick_op = try_quick_op  # type: ignore[attr-defined]
    return fake


@pytest.mark.parametrize("seam", ["setattr", "sys_modules"])
def test_quick_op_both_seams_reach_the_fake(monkeypatch: pytest.MonkeyPatch, seam: str) -> None:
    import sys

    import core

    seen: list[str] = []
    fake = _seam_fake(seen)
    if seam == "setattr":
        monkeypatch.setattr(core, "quick_ops", fake, raising=False)
    else:
        monkeypatch.setitem(sys.modules, "core.quick_ops", fake)
    res = asyncio.run(ui.try_quick_op("type hello", {}, None))
    assert seen == ["type hello"] and res is not None and res["turn_id"] == "t_f"


def _spy_routes(monkeypatch: pytest.MonkeyPatch) -> tuple[list[bool], list[Any]]:
    """Spy on the real quick_ops (claimed or not) and on desktop_control's matcher."""
    import core
    from core import daemon as daemon_mod
    from core import quick_ops as real_qo

    claimed: list[bool] = []
    dc_hits: list[Any] = []
    real_fn = real_qo.try_quick_op
    spy = types_module("core.quick_ops")

    async def spy_quick_op(utterance: str, context: Any, daemon: Any) -> dict[str, Any] | None:
        res = await real_fn(utterance, context, daemon)
        claimed.append(res is not None)
        return res

    spy.try_quick_op = spy_quick_op  # type: ignore[attr-defined]
    monkeypatch.setattr(core, "quick_ops", spy, raising=False)
    real_detect = daemon_mod.detect_desktop_intent

    def spy_detect(*a: Any, **k: Any) -> Any:
        hit = real_detect(*a, **k)
        dc_hits.append(hit)
        return hit

    monkeypatch.setattr(daemon_mod, "detect_desktop_intent", spy_detect)
    return claimed, dc_hits


def types_module(name: str) -> Any:
    import types

    return types.ModuleType(name)


@pytest.mark.asyncio
async def test_notes_type_hello_goes_to_quick_ops_before_desktop_control(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    claimed, dc_hits = _spy_routes(monkeypatch)
    els = [el("e1", "AXCell", "Shopping list", focused=True), el("e2", "AXTextArea", "Note body")]
    _res, executed, brain, _voice = await _daemon_turn(tmp_path, "type hello", "Notes", els, [])
    assert claimed == [True]
    assert dc_hits == []  # desktop_control never saw it, so the list cell is never typed into
    assert brain.n == 0
    assert not any(t == "type_text" and a.get("ref") == "e1" for t, a in executed)


@pytest.mark.asyncio
async def test_chrome_type_hello_keeps_the_desktop_control_route(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    claimed, dc_hits = _spy_routes(monkeypatch)
    els = [el("e1", "AXTextField", "Address and search bar"), el("e2", "AXTextArea", "Comment", focused=True)]
    _res, executed, brain, _voice = await _daemon_turn(tmp_path, "type hello", "Google Chrome", els, [])
    assert claimed == [False]
    assert dc_hits and dc_hits[0] is not None  # desktop_control's direct typing claimed it, as before
    assert brain.n == 0
    assert any(t in {"type_text", "type_raw"} and a.get("text") == "hello" for t, a in executed)
