"""Browser mode: intent parsing, safety policy, runner sequencing and the server approval contract."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

ENGINE_DIR = Path(__file__).resolve().parents[1]
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

import browser  # noqa: E402
import server  # noqa: E402
from browser import (  # noqa: E402
    BROWSERS,
    LocalProfile,
    NetworkProbe,
    ResolvedBrowser,
    classify_click,
    is_sensitive_field,
    match_element,
    parse_browser_intent,
    plan_profile_fill,
    resolve_profile_value,
)
from browser_mode import BrowserModeRunner  # noqa: E402

CHROME = BROWSERS["com.google.Chrome"]


# ---------------------------------------------------------------------------
# Intent parsing
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("prompt", "kind", "fields"),
    [
        ("open Gmail and show me how to make a filter", "open", {"url": "https://mail.google.com/", "guide_goal": "make a filter", "explicit_web": True}),
        ("search flights Berlin to Paris on Google Flights", "search", {"query": "flights Berlin to Paris", "explicit_web": True}),
        ("summarize this page", "summarize", {"explicit_web": False}),
        ("fill this form with my name", "fill", {"use_profile": True}),
        ("scroll down a bit", "scroll", {"direction": "down", "amount": "small"}),
        ("scroll to the top", "scroll", {"direction": "top"}),
        ("go back", "back", {}),
        ("open a new tab with wikipedia", "new_tab", {"url": "https://en.wikipedia.org/", "new_tab": True}),
        ("switch to tab 2", "switch_tab", {"tab_index": 2}),
        ("next tab", "switch_tab", {"tab_query": "@next"}),
        ("what tabs do I have open?", "list_tabs", {}),
        ("click the Images link", "click", {"label": "Images", "role_hint": "AXLink"}),
        ("find 'pricing' on this page", "find", {"text": "pricing"}),
        ("submit this form", "submit", {}),
        ("type hello world into the search box", "fill", {"field": "search", "text": "hello world"}),
        ("go to https://httpbin.org/forms/post", "open", {"url": "https://httpbin.org/forms/post"}),
        ("search youtube for lofi beats", "search", {"query": "lofi beats"}),
        ("google best pizza berlin", "search", {"query": "best pizza berlin"}),
        ("öffne gmail", "open", {"url": "https://mail.google.com/"}),
        ("open github in a new tab", "open", {"url": "https://github.com/", "new_tab": True}),
        ("open gmail in safari", "open", {"preferred_bundle_id": "com.apple.Safari"}),
        ("open Safari and go to apple.com", "open", {"url": "https://apple.com", "preferred_bundle_id": "com.apple.Safari"}),
        ("open chrome and search for cats", "search", {"query": "cats", "preferred_bundle_id": "com.google.Chrome"}),
        ("go to apple.com and click Store", "open", {"url": "https://apple.com", "guide_goal": "click Store"}),
    ],
)
def test_parses_browser_commands(prompt: str, kind: str, fields: dict[str, Any]) -> None:
    intent = parse_browser_intent(prompt)
    assert intent is not None, prompt
    assert intent.kind == kind
    for key, value in fields.items():
        assert getattr(intent, key) == value, (prompt, key)


@pytest.mark.parametrize(
    "prompt",
    ["Open Downloads", "open Notes", "open maps", "open Safari", "öffne Chrome", "open the chrome browser", "Who won the world cup 2014?", "How do I export this as PDF?", "Empty Trash now", "hey"],
)
def test_desktop_prompts_are_not_hijacked(prompt: str) -> None:
    assert parse_browser_intent(prompt) is None


def test_search_url_is_encoded_and_site_specific() -> None:
    intent = parse_browser_intent("search flights Berlin to Paris on Google Flights")
    assert intent is not None and intent.site is not None
    assert browser.build_search_url(intent.query or "", intent.site) == "https://www.google.com/travel/flights?q=flights+Berlin+to+Paris"


# ---------------------------------------------------------------------------
# Safety policy
# ---------------------------------------------------------------------------


def test_click_risk_levels() -> None:
    assert classify_click("Learn more").level == "approval"
    assert classify_click("Sign in").level == "approval"
    assert classify_click("Sign in", page_has_credentials=True).requires_2fa
    assert classify_click("Send").requires_2fa
    assert classify_click("Jetzt kaufen").requires_2fa
    assert classify_click("Submit order").requires_2fa
    assert classify_click("Delete account").requires_2fa
    assert classify_click("Continue", page_has_payment=True).requires_2fa
    assert classify_click("Submit").level == "approval"


def test_sensitive_fields_are_never_planned() -> None:
    elements = [
        {"id": 1, "path": "0.1", "role": "AXTextField", "title": "First name", "x": 10, "y": 10, "w": 100, "h": 20},
        {"id": 2, "path": "0.2", "role": "AXTextField", "title": "Last name", "x": 10, "y": 40, "w": 100, "h": 20},
        {"id": 3, "path": "0.3", "role": "AXSecureTextField", "title": "Password", "secure": True, "x": 10, "y": 70, "w": 100, "h": 20},
        {"id": 4, "path": "0.4", "role": "AXTextField", "title": "Card number", "x": 10, "y": 100, "w": 100, "h": 20},
        {"id": 5, "path": "0.5", "role": "AXTextField", "title": "E-mail address", "x": 10, "y": 130, "w": 100, "h": 20},
    ]
    plan = plan_profile_fill(elements, LocalProfile(full_name="Ada Lovelace", email="ada@example.com"))
    assert [(item.label, item.value) for item in plan.items] == [
        ("First name", "Ada"),
        ("Last name", "Lovelace"),
        ("E-mail address", "ada@example.com"),
    ]
    assert plan.skipped_sensitive == ["Password", "Card number"]
    assert is_sensitive_field(elements[2]) and is_sensitive_field(elements[3])

    name_only = plan_profile_fill(elements, LocalProfile(full_name="Ada Lovelace", email="ada@example.com"), want="my name")
    assert [item.kind for item in name_only.items] == ["first_name", "last_name"]


def test_profile_values_and_label_matching() -> None:
    profile = LocalProfile(full_name="Ada Lovelace", email=None)
    assert resolve_profile_value("my name", profile) == "Ada Lovelace"
    assert resolve_profile_value("my first name", profile) == "Ada"
    assert resolve_profile_value("hello", profile) == "hello"
    fields = [{"role": "AXTextField", "title": "E-Mail oder Telefonnummer", "x": 0, "y": 0, "w": 1, "h": 1}]
    assert match_element(fields, "email", min_score=0.3) is fields[0]


# ---------------------------------------------------------------------------
# Runner with a fake controller (no real browser)
# ---------------------------------------------------------------------------


class FakeController:
    def __init__(self, capture: dict[str, Any], *, frontmost_ok: bool = True) -> None:
        self._capture = capture
        self.frontmost_ok = frontmost_ok
        self.calls: list[tuple[str, Any]] = []

    async def capture(self, browser_target: Any, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("capture", kwargs))
        return self._capture

    async def act(self, browser_target: Any, action: str, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("act", {"action": action, **kwargs}))
        return {"ok": True, "delivery": "ax_set_value" if action == "set-value" else "ax_press", "x": 1, "y": 2, "w": 3, "h": 4}

    async def activate(self, browser_target: Any) -> bool:
        self.calls.append(("activate", None))
        return self.frontmost_ok

    async def hotkey(self, combo: str) -> dict[str, Any]:
        self.calls.append(("hotkey", combo))
        return {"ok": True}

    async def type_text(self, text: str) -> dict[str, Any]:
        self.calls.append(("type", text))
        return {"ok": True}

    async def open_url(self, browser_target: Any, url: str, *, new_tab: bool = False) -> dict[str, Any]:
        self.calls.append(("open_url", url))
        return {"ok": True, "delivery": "ax_address_bar"}

    async def wait_for_page(self, browser_target: Any, *, expected_host: str | None, timeout_sec: float = 10.0) -> dict[str, Any]:
        return self._capture

    async def active_tab_info(self, browser_target: Any) -> dict[str, Any]:
        area = self._capture.get("web_area") or {}
        return {"title": area.get("title"), "url": area.get("url")}


class FixedNetwork:
    def __init__(self, online: bool) -> None:
        self.online = online

    async def is_online(self) -> bool:
        return self.online


def _page(url: str, elements: list[dict[str, Any]], text: str = "") -> dict[str, Any]:
    return {
        "ok": True,
        "capture_ms": 12.0,
        "web_area": {"title": "Page", "url": url, "x": 0, "y": 100, "w": 1200, "h": 800},
        "window": {"title": "Page", "x": 0, "y": 30, "w": 1200, "h": 900},
        "elements": elements,
        "text_blocks": [],
        "text": text,
    }


CHROME_TARGET = ResolvedBrowser(spec=CHROME, pid=4242, frontmost=True)


@pytest.mark.anyio
async def test_navigation_is_refused_offline_but_summary_runs_locally() -> None:
    page = _page("https://example.com/", [], text="Example Domain. This domain is for use in documentation examples. " * 3)

    async def summarizer(title: str, url: str, text: str) -> tuple[str, float]:
        return "A placeholder page for documentation examples.", 42.0

    runner = BrowserModeRunner(controller=FakeController(page), network=FixedNetwork(False), summarizer=summarizer)  # type: ignore[arg-type]
    opened = await runner.run(parse_browser_intent("open gmail"), CHROME_TARGET, prompt="open gmail")  # type: ignore[arg-type]
    assert opened.ok is False and opened.action == "browser_offline"
    assert opened.source_label.startswith("Online only")

    summary = await runner.run(parse_browser_intent("summarize this page"), CHROME_TARGET, prompt="summarize this page")  # type: ignore[arg-type]
    assert summary.ok and summary.text == "A placeholder page for documentation examples."
    assert summary.source_mode == "offline" and summary.llm_ms == 42.0


@pytest.mark.anyio
async def test_clicks_and_fills_only_return_pending_operations() -> None:
    elements = [
        {"id": 1, "path": "0.0", "role": "AXTextField", "title": "Customer name", "x": 10, "y": 10, "w": 100, "h": 20, "visible": True},
        {"id": 2, "path": "0.1", "role": "AXSecureTextField", "title": "Password", "secure": True, "x": 10, "y": 40, "w": 100, "h": 20, "visible": True},
        {"id": 3, "path": "0.2", "role": "AXButton", "title": "Pay now", "x": 10, "y": 70, "w": 100, "h": 20, "visible": True},
        {"id": 4, "path": "0.3", "role": "AXLink", "title": "Learn more", "x": 10, "y": 100, "w": 100, "h": 20, "visible": True},
    ]
    controller = FakeController(_page("https://shop.example/", elements))
    runner = BrowserModeRunner(controller=controller, network=FixedNetwork(True), profile_loader=lambda: LocalProfile("Ada Lovelace"))  # type: ignore[arg-type]

    learn = await runner.run(parse_browser_intent("click Learn more"), CHROME_TARGET, prompt="click Learn more")  # type: ignore[arg-type]
    assert learn.pending == {"bundle_id": CHROME.bundle_id, "pid": 4242, "op": "press", "path": "0.3", "role": "AXLink", "label": "Learn more"}
    assert learn.risk.level == "approval"

    pay = await runner.run(parse_browser_intent("click Pay now"), CHROME_TARGET, prompt="click Pay now")  # type: ignore[arg-type]
    assert pay.risk.requires_2fa and pay.pending is not None

    fill = await runner.run(parse_browser_intent("fill this form with my name"), CHROME_TARGET, prompt="fill this form with my name")  # type: ignore[arg-type]
    assert fill.pending is not None and fill.pending["items"] == [
        {"path": "0.0", "role": "AXTextField", "label": "Customer name", "value": "Ada Lovelace"}
    ]
    assert "password" in fill.speech.lower()

    refused = await runner.run(parse_browser_intent("type hunter2 into the password field"), CHROME_TARGET, prompt="x")  # type: ignore[arg-type]
    assert refused.ok is False and refused.pending is None
    # Nothing on the page was touched before approval.
    assert not [call for call in controller.calls if call[0] in {"act", "type", "hotkey"}]

    done = await runner.execute_pending(fill.pending, confirmed=True)
    assert done.executed and done.action == "fill"
    assert controller.calls[-1] == ("act", {"action": "set-value", "path": "0.0", "role": "AXTextField", "label": "Customer name", "value": "Ada Lovelace", "confirmed": True})


@pytest.mark.anyio
async def test_find_never_types_when_the_browser_is_not_in_front() -> None:
    controller = FakeController(_page("https://example.com/", []), frontmost_ok=False)
    runner = BrowserModeRunner(controller=controller, network=FixedNetwork(True))  # type: ignore[arg-type]
    outcome = await runner.run(parse_browser_intent("find 'pricing' on this page"), CHROME_TARGET, prompt="x")  # type: ignore[arg-type]
    assert outcome.ok is False
    assert not [call for call in controller.calls if call[0] in {"type", "hotkey"}]


@pytest.mark.anyio
async def test_gmail_guide_points_at_search_options_and_handles_sign_in() -> None:
    inbox = _page(
        "https://mail.google.com/mail/u/0/#inbox",
        [{"id": 1, "path": "1.2", "role": "AXButton", "title": "Advanced search options", "x": 900, "y": 120, "w": 50, "h": 40, "visible": True}],
    )
    runner = BrowserModeRunner(controller=FakeController(inbox), network=FixedNetwork(True))  # type: ignore[arg-type]
    intent = parse_browser_intent("open Gmail and show me how to make a filter")
    guide = await runner.run(intent, CHROME_TARGET, prompt="open Gmail and show me how to make a filter")  # type: ignore[arg-type]
    assert guide.ok and guide.action == "browser_guide"
    assert guide.target_rect == {"x": 900, "y": 120, "w": 50, "h": 40}
    assert len(guide.steps) == 3 and guide.source_mode == "online"

    sign_in = _page(
        "https://accounts.google.com/v3/signin/identifier?continue=https://mail.google.com/",
        [{"id": 1, "path": "0.4", "role": "AXTextField", "title": "Email or phone", "x": 300, "y": 300, "w": 300, "h": 40, "visible": True}],
    )
    runner = BrowserModeRunner(controller=FakeController(sign_in), network=FixedNetwork(True))  # type: ignore[arg-type]
    login = await runner.run(intent, CHROME_TARGET, prompt="open Gmail and show me how to make a filter")  # type: ignore[arg-type]
    assert login.ok is False and "sign in" in login.speech.lower() and "never type passwords" in login.speech
    assert login.target_rect == {"x": 300, "y": 300, "w": 300, "h": 40}


# ---------------------------------------------------------------------------
# Controller: pid targeting and AppleScript argv hygiene
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_controller_skips_headless_instances_and_passes_urls_as_argv() -> None:
    calls: list[list[str]] = []

    async def runner(args: list[str], timeout_sec: float) -> tuple[int, str, str]:
        calls.append(args)
        if args[1:2] == ["browser-pick"]:
            return 0, '{"ok":true,"instances":[{"pid":11,"windows":0,"frontmost":true},{"pid":22,"windows":1,"frontmost":false}]}', ""
        if args[0] == "ps":
            return 0, ("chrome --headless=new" if args[-1] == "11" else "chrome"), ""
        if args[1:2] == ["web-nav"]:
            return 1, '{"ok":false,"error":"address_field_not_found"}', ""
        return 0, "ok", ""

    controller = browser.BrowserController(plov_ax_bin="/bin/plov-ax", runner=runner)
    pid, count, has_window = await controller.pick_instance(CHROME)
    assert (pid, count, has_window) == (22, 2, True)

    # A lone instance may fall back to AppleScript, with the URL passed as argv, never spliced into code.
    target = ResolvedBrowser(spec=CHROME, pid=22, frontmost=False, instances=1)
    hostile = 'https://example.com/" & do shell script "touch /tmp/pwned'
    result = await controller.open_url(target, hostile)
    script_call = next(call for call in calls if call[0] == "osascript")
    assert result["delivery"] == "applescript"
    assert script_call[-1] == hostile and hostile not in script_call[2]

    ambiguous = ResolvedBrowser(spec=CHROME, pid=22, frontmost=False, instances=3)
    calls.clear()
    failed = await controller.open_url(ambiguous, "https://example.com/")
    assert failed["ok"] is False and not any(call[0] == "osascript" for call in calls)


# ---------------------------------------------------------------------------
# Server contract: routing, approval card, 2FA
# ---------------------------------------------------------------------------


@pytest.fixture
def browser_server(monkeypatch: pytest.MonkeyPatch):
    elements = [
        {"id": 1, "path": "0.3", "role": "AXLink", "title": "Learn more", "x": 10, "y": 100, "w": 100, "h": 20, "visible": True},
        {"id": 2, "path": "0.4", "role": "AXButton", "title": "Send", "x": 10, "y": 130, "w": 100, "h": 20, "visible": True},
    ]
    controller = FakeController(_page("https://example.com/", elements, text="Example page text that is long enough to summarize well."))
    fake_runner = BrowserModeRunner(controller=controller, network=FixedNetwork(True))  # type: ignore[arg-type]

    async def frontmost_chrome(intent: Any, pid: int | None) -> ResolvedBrowser | None:
        return ResolvedBrowser(spec=CHROME, pid=4242, frontmost=True) if pid == 4242 or intent.explicit_web else None

    monkeypatch.setattr(fake_runner, "resolve_route", frontmost_chrome)
    monkeypatch.setattr(server, "browser_runner", fake_runner)
    monkeypatch.setattr(server.voice_daemon, "speak_nonblocking", lambda *args, **kwargs: None)
    server.pending_actions.clear()
    with TestClient(server.app) as client:
        yield client, controller
    server.pending_actions.clear()


def test_server_parks_browser_clicks_behind_approval_and_2fa(browser_server) -> None:
    client, controller = browser_server
    resp = client.post("/api/command", json={"prompt": "click Learn more", "pid": 4242, "voice_enabled": False})
    body = resp.json()
    assert body["requires_approval"] is True and body["requires_confirmation"] is False
    assert body["skill"] == "browser" and body["bytes_sent_cloud"] == 0
    assert not [call for call in controller.calls if call[0] == "act"]

    approved = client.post(f"/api/actions/{body['action_id']}/approve", json={"confirmed": True}).json()
    assert approved["executed"] is True and approved["action"] == "click"
    assert controller.calls[-1][0] == "act" and controller.calls[-1][1]["action"] == "press"

    risky = client.post("/api/command", json={"prompt": "click Send", "pid": 4242, "voice_enabled": False}).json()
    assert risky["requires_confirmation"] is True and risky["risk_level"] == "high_2fa"
    denied = client.post(f"/api/actions/{risky['action_id']}/approve", json={"confirmed": False})
    assert denied.status_code == 403


def test_server_leaves_desktop_prompts_alone_and_labels_sources(browser_server, monkeypatch: pytest.MonkeyPatch) -> None:
    client, _controller = browser_server
    summary = client.post("/api/command", json={"prompt": "summarize this page", "pid": 4242, "voice_enabled": False}).json()
    assert summary["action"] == "browser_summary" and summary["source_label"] == "Offline · Google Chrome page, on-device"

    routed: list[str] = []

    async def fake_teach(**kwargs: Any) -> dict[str, Any]:
        routed.append("teach")
        return {"ok": True, "action": "teach"}

    monkeypatch.setattr(server, "_run_teach_pipeline", fake_teach)
    # No browser in front: page-relative prompts fall through to the normal desktop pipeline.
    client.post("/api/command", json={"prompt": "show me how to export as PDF", "pid": 7, "voice_enabled": False})
    assert routed == ["teach"]


def test_voice_turns_run_browser_commands(browser_server) -> None:
    client, _controller = browser_server
    resp = client.post(
        "/api/voice/stream-turn",
        json={"prompt": "summarize this page", "pid": 4242, "voice_enabled": False, "stream": False},
    )
    body = resp.json()
    assert body["type"] == "done" and body["action"] == "browser_summary"

    woken = client.post(
        "/api/voice/stream-turn",
        json={"prompt": "Hey Bib, summarize this page", "pid": 4242, "voice_enabled": False, "stream": False},
    ).json()
    assert woken["action"] == "browser_summary"


# ---------------------------------------------------------------------------
# Settings window wiring
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_network_probe_obeys_settings_policy() -> None:
    reasons: list[str | None] = ["offline_only"]
    probe = NetworkProbe(targets=(), policy=lambda: reasons[0])
    probe.override = True
    assert await probe.is_online() is False and probe.block_reason == "offline_only"

    page = _page("https://example.com/", [])
    runner = BrowserModeRunner(controller=FakeController(page), network=probe)  # type: ignore[arg-type]
    refused = await runner.run(parse_browser_intent("open gmail"), CHROME_TARGET, prompt="open gmail")  # type: ignore[arg-type]
    assert refused.error == "offline_only" and "Offline-Only Mode" in refused.speech
    assert refused.source_label == "Online only · Google Chrome · Offline-Only Mode is on"

    reasons[0] = None
    assert await probe.is_online() is True and probe.block_reason is None


def test_settings_window_controls_browser_mode(browser_server, monkeypatch: pytest.MonkeyPatch) -> None:
    client, controller = browser_server
    store = server.settings_store
    monkeypatch.setattr(store, "browser_mode_enabled", store.browser_mode_enabled)
    monkeypatch.setattr(store, "browser_profile_name", store.browser_profile_name)
    monkeypatch.setattr(store, "browser_profile_email", store.browser_profile_email)
    monkeypatch.setattr(store, "dry_run", store.dry_run)

    saved = client.post(
        "/api/settings",
        json={"browser_profile_name": "  Ada Lovelace ", "browser_profile_email": "ada@example.com"},
    ).json()["settings"]
    assert saved["browser_mode_enabled"] is True
    assert saved["browser_profile_name"] == "Ada Lovelace" and saved["browser_profile_email"] == "ada@example.com"
    profile = server._browser_profile()
    assert profile.full_name == "Ada Lovelace" and profile.email == "ada@example.com"

    # Dry-Run in Settings previews navigation without touching the browser.
    client.post("/api/settings", json={"dry_run": True})
    preview = client.post("/api/command", json={"prompt": "open wikipedia", "pid": 4242, "voice_enabled": False}).json()
    assert preview["action"] == "browser_open" and preview["speech"].startswith("Dry run")
    assert not [call for call in controller.calls if call[0] == "open_url"]
    client.post("/api/settings", json={"dry_run": False})

    # Turning browser mode off hands browser prompts back to the normal pipeline.
    client.post("/api/settings", json={"browser_mode_enabled": False})
    assert server.settings_store.browser_mode_enabled is False
    assert asyncio.run(server._resolve_browser_route("summarize this page", 4242, teach_mode=None)) is None


@pytest.mark.anyio
async def test_open_then_click_points_at_the_named_element_without_clicking() -> None:
    elements = [
        {"id": 1, "path": "0.1", "role": "AXLink", "title": " Deutschland ", "x": 10, "y": 10, "w": 80, "h": 20, "visible": True},
        {"id": 2, "path": "0.2", "role": "AXLink", "title": "Store", "x": 120, "y": 10, "w": 40, "h": 20, "visible": True},
    ]
    controller = FakeController(_page("https://www.apple.com/de/", elements))

    async def wrong_picker(*_args: Any) -> dict[str, Any]:
        return elements[0]

    runner = BrowserModeRunner(controller=controller, network=FixedNetwork(True), guide_picker=wrong_picker)  # type: ignore[arg-type]
    prompt = "go to apple.com and click Store"
    outcome = await runner.run(parse_browser_intent(prompt), CHROME_TARGET, prompt=prompt)  # type: ignore[arg-type]
    assert outcome.action == "browser_guide" and outcome.target_label == "Store"
    assert outcome.pending is None and not [call for call in controller.calls if call[0] == "act"]
