"""Bib browser mode runner: turns a parsed `BrowserIntent` into browser actions and Bib events.

The runner owns sequencing (open, wait for the page, guide, capture, plan) and the
approval contract. It never mutates a page on its own: clicks, fills and submits come
back as a `pending` operation that the server parks behind the approval card (and 2FA
for risky ones) and later hands to `execute_pending`.
"""

from __future__ import annotations

import asyncio
import re
import time
import urllib.parse
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Literal

try:
    from .browser import (
        FILLABLE_ROLES,
        BrowserController,
        BrowserIntent,
        LocalProfile,
        NetworkProbe,
        ResolvedBrowser,
        RiskVerdict,
        BROWSERS,
        WEB_GUIDES,
        build_search_url,
        known_sites,
        classify_click,
        find_guide,
        find_text_block,
        is_sensitive_field,
        load_local_profile,
        match_element,
        page_field_flags,
        parse_browser_intent,
        plan_profile_fill,
        rect_of,
        resolve_profile_value,
        site_domain,
        union_rect,
        url_host,
    )
except ImportError:
    from browser import (  # type: ignore[no-redef]
        FILLABLE_ROLES,
        BrowserController,
        BrowserIntent,
        LocalProfile,
        NetworkProbe,
        ResolvedBrowser,
        RiskVerdict,
        BROWSERS,
        WEB_GUIDES,
        build_search_url,
        known_sites,
        classify_click,
        find_guide,
        find_text_block,
        is_sensitive_field,
        load_local_profile,
        match_element,
        page_field_flags,
        parse_browser_intent,
        plan_profile_fill,
        rect_of,
        resolve_profile_value,
        site_domain,
        union_rect,
        url_host,
    )

SourceMode = Literal["online", "offline"]
# (page_title, page_url, page_text) -> (summary, llm_ms)
Summarizer = Callable[[str, str, str], Awaitable[tuple[str, float]]]
# (elements, goal, app_name, window_title) -> element dict to point at, or None
GuidePicker = Callable[[list[dict[str, Any]], str, str, str], Awaitable[dict[str, Any] | None]]

_CLICK_TARGET_ROLES = {
    "AXButton", "AXLink", "AXCheckBox", "AXRadioButton", "AXPopUpButton", "AXMenuButton", "AXTab", "AXMenuItem",
    "AXDisclosureTriangle", "AXComboBox", "AXTextField", "AXSearchField", "AXTextArea",
}


@dataclass
class BrowserOutcome:
    action: str
    speech: str = ""
    ok: bool = True
    beam: str = "done"
    mood: str = "happy"
    text: str | None = None
    target_rect: dict[str, int] | None = None
    window_rect: dict[str, int] | None = None
    target_label: str = ""
    query: str | None = None
    url: str | None = None
    page_title: str | None = None
    browser_name: str | None = None
    source_mode: SourceMode = "offline"
    executed: bool = False
    pending: dict[str, Any] | None = None
    risk: RiskVerdict = field(default_factory=lambda: RiskVerdict("safe"))
    delivery: str | None = None
    ax_ms: float = 0.0
    llm_ms: float = 0.0
    exec_ms: float = 0.0
    elements_seen: int = 0
    error: str | None = None
    steps: list[str] = field(default_factory=list)

    @property
    def source_label(self) -> str:
        browser = self.browser_name or "Browser"
        if self.error == "offline":
            return f"Online only · {browser} · Mac is offline"
        if self.error == "offline_only":
            return f"Online only · {browser} · Offline-Only Mode is on"
        if self.source_mode == "online":
            return f"Online · {browser}"
        return f"Offline · {browser} page, on-device"


def _window_rect(capture: dict[str, Any]) -> dict[str, int] | None:
    window = capture.get("window") if isinstance(capture.get("window"), dict) else None
    return rect_of(window) if window else None


def _page_meta(capture: dict[str, Any]) -> tuple[str, str]:
    area = capture.get("web_area") if isinstance(capture.get("web_area"), dict) else {}
    return str(area.get("title") or ""), str(area.get("url") or "")


def _find_sign_in(elements: list[dict[str, Any]]) -> dict[str, Any] | None:
    for label in ("sign in", "log in", "anmelden", "einloggen"):
        found = match_element(elements, label, roles={"AXLink", "AXButton"}, min_score=0.7)
        if found is not None:
            return found
    return None


def _short_host(url: str | None) -> str:
    host = url_host(url)
    return host.removeprefix("www.") if host else ""


class BrowserModeRunner:
    def __init__(
        self,
        controller: BrowserController | None = None,
        network: NetworkProbe | None = None,
        summarizer: Summarizer | None = None,
        guide_picker: GuidePicker | None = None,
        profile_loader: Callable[[], LocalProfile] = load_local_profile,
    ) -> None:
        self.controller = controller or BrowserController()
        self.network = network or NetworkProbe()
        self.summarizer = summarizer
        self.guide_picker = guide_picker
        self.profile_loader = profile_loader

    # ------------------------------------------------------------------ routing

    async def resolve_route(self, intent: BrowserIntent, pid: int | None) -> ResolvedBrowser | None:
        """Explicit web prompts always route; page-relative ones only when a browser is frontmost."""
        if intent.explicit_web:
            return await self.controller.resolve_browser(pid, intent.preferred_bundle_id)
        return await self.controller.is_browser_frontmost(pid)

    async def run(
        self,
        intent: BrowserIntent,
        browser: ResolvedBrowser,
        *,
        prompt: str,
        dry_run: bool = False,
    ) -> BrowserOutcome:
        handler = getattr(self, f"_run_{intent.kind}")
        try:
            outcome: BrowserOutcome = await handler(intent, browser, prompt=prompt, dry_run=dry_run)
        except Exception as exc:  # A browser hiccup must never take the engine request down with it.
            print(f"[plov-browser] {intent.kind} failed: {exc!r}")
            outcome = BrowserOutcome(
                action=f"browser_{intent.kind}", ok=False, beam="alert", mood="alert",
                speech=f"Something went wrong in {browser.spec.app_name}. Nothing was clicked or typed.",
                error=repr(exc)[:300],
            )
        outcome.browser_name = outcome.browser_name or browser.spec.app_name
        return outcome

    def _offline_refusal(self, browser: ResolvedBrowser, what: str) -> BrowserOutcome:
        offline_only = getattr(self.network, "block_reason", None) == "offline_only"
        reason = "Offline-Only Mode is on in Settings" if offline_only else "this Mac is offline"
        return BrowserOutcome(
            action="browser_offline",
            ok=False,
            beam="alert",
            mood="alert",
            source_mode="online",
            browser_name=browser.spec.app_name,
            speech=(
                f"{what} needs Wi-Fi, and {reason}. "
                "I can still read, summarize, scroll and search inside pages that are already open."
            ),
            error="offline_only" if offline_only else "offline",
        )

    # ------------------------------------------------------------------ navigation

    async def _navigate(
        self,
        browser: ResolvedBrowser,
        url: str,
        *,
        label: str,
        new_tab: bool,
        dry_run: bool,
        action: str,
        query: str | None = None,
        wait: bool = True,
    ) -> tuple[BrowserOutcome, dict[str, Any]]:
        if not await self.network.is_online():
            return self._offline_refusal(browser, f"Opening {label}"), {}
        if dry_run:
            return (
                BrowserOutcome(
                    action=action, speech=f"Dry run: would open {label} in {browser.spec.app_name}.", source_mode="online",
                    url=url, query=query, target_label=label,
                ),
                {},
            )
        started = time.perf_counter()
        result = await self.controller.open_url(browser, url, new_tab=new_tab)
        if not result.get("ok"):
            return (
                BrowserOutcome(
                    action=action, ok=False, beam="alert", mood="alert", source_mode="online", url=url, query=query,
                    speech=f"I couldn't open {label} in {browser.spec.app_name}.", error=str(result.get("detail") or ""),
                ),
                {},
            )
        page: dict[str, Any] = {}
        if wait:
            page = await self.controller.wait_for_page(browser, expected_host=url_host(url), timeout_sec=15.0)
        exec_ms = round((time.perf_counter() - started) * 1000.0, 2)
        title, page_url = _page_meta(page) if page.get("ok") else ("", url)
        wanted_host = url_host(url).removeprefix("www.")
        landed_host = url_host(page_url).removeprefix("www.")
        # Signed-out Gmail bounces to accounts.google.com or workspace.google.com; a redirect that
        # stays on the same site still counts as having arrived.
        page["arrived"] = bool(page.get("ok")) and (
            not wanted_host
            or landed_host.endswith(wanted_host)
            or landed_host.startswith("accounts.")
            or site_domain(landed_host) == site_domain(wanted_host)
        )
        where = "a new tab" if new_tab else browser.spec.app_name
        speech = f"Opened {label} in {where}." if page["arrived"] else f"Opening {label} in {where}."
        outcome = BrowserOutcome(
            action=action,
            speech=speech,
            executed=True,
            source_mode="online",
            url=page_url or url,
            page_title=title or None,
            query=query,
            target_label=label,
            delivery=str(result.get("delivery") or "applescript"),
            exec_ms=exec_ms,
            ax_ms=float(page.get("capture_ms") or 0.0),
            window_rect=_window_rect(page) if page else None,
            elements_seen=len(page.get("elements") or []),
        )
        return outcome, page

    async def _run_open(self, intent: BrowserIntent, browser: ResolvedBrowser, *, prompt: str, dry_run: bool) -> BrowserOutcome:
        assert intent.url is not None
        label = intent.site.label if intent.site else _short_host(intent.url) or intent.url
        outcome, page = await self._navigate(
            browser, intent.url, label=label, new_tab=intent.new_tab, dry_run=dry_run, action="browser_open",
        )
        if intent.guide_goal and outcome.ok and outcome.executed and not page.get("arrived"):
            outcome.ok = False
            outcome.beam = "alert"
            outcome.mood = "alert"
            outcome.speech = f"{label} didn't finish loading, so I can't show you around yet. Try again in a moment."
            return outcome
        if intent.guide_goal and outcome.ok and outcome.executed:
            guide = await self._guide_on_page(browser, intent.guide_goal, site_key=intent.site.key if intent.site else None)
            guide.exec_ms = outcome.exec_ms
            guide.delivery = outcome.delivery
            guide.source_mode = "online"
            guide.url = guide.url or outcome.url
            if guide.ok:
                guide.speech = f"{label} is open. {guide.speech}"
            return guide
        return outcome

    async def _run_search(self, intent: BrowserIntent, browser: ResolvedBrowser, *, prompt: str, dry_run: bool) -> BrowserOutcome:
        query = (intent.query or "").strip()
        site_label = intent.site.label if intent.site else "Google"
        url = build_search_url(query, intent.site)
        outcome, _page = await self._navigate(
            browser, url, label=f"{site_label} results for “{query}”", new_tab=intent.new_tab, dry_run=dry_run,
            action="browser_search", query=query,
        )
        if outcome.ok and outcome.executed:
            outcome.speech = f"Searching {site_label} for {query}."
            outcome.target_label = site_label
        return outcome

    async def _run_new_tab(self, intent: BrowserIntent, browser: ResolvedBrowser, *, prompt: str, dry_run: bool) -> BrowserOutcome:
        if intent.url:
            label = intent.site.label if intent.site else _short_host(intent.url) or intent.url
            outcome, _page = await self._navigate(
                browser, intent.url, label=label, new_tab=True, dry_run=dry_run, action="browser_new_tab",
            )
            return outcome
        if dry_run:
            return BrowserOutcome(action="browser_new_tab", speech="Dry run: would open a new tab.")
        if not await self.controller.activate(browser):
            return BrowserOutcome(action="browser_new_tab", ok=False, beam="alert", mood="alert", speech=f"I couldn't bring {browser.spec.app_name} to the front.")
        result = await self.controller.hotkey("cmd+t")
        return BrowserOutcome(
            action="browser_new_tab", ok=bool(result.get("ok")), executed=bool(result.get("ok")),
            speech="Opened a new tab." if result.get("ok") else "I couldn't open a new tab.",
            delivery="hotkey", source_mode="offline",
        )

    async def _run_history(self, which: Literal["back", "forward", "reload"], browser: ResolvedBrowser, dry_run: bool) -> BrowserOutcome:
        words = {"back": "Going back", "forward": "Going forward", "reload": "Reloading the page"}
        if dry_run:
            return BrowserOutcome(action=f"browser_{which}", speech=f"Dry run: {words[which].lower()}.")
        started = time.perf_counter()
        before = await self._tab_info_within(browser, 2.0)
        result = await self.controller.history(browser, which)
        info: dict[str, Any] = {}
        # Report the page we actually landed on, not the one still painted when the button was pressed,
        # within a fixed budget: heavy pages (Gmail in Safari) rebuild their AX tree slowly mid-navigation.
        deadline = time.monotonic() + 2.5
        while result.get("ok") and time.monotonic() < deadline:
            await asyncio.sleep(0.3)
            info = await self._tab_info_within(browser, max(0.2, deadline - time.monotonic() + 1.0))
            if which == "reload" or (info.get("url") and info.get("url") != before.get("url")):
                break
        title = str(info.get("title") or "")
        ok = bool(result.get("ok"))
        speech = f"{words[which]}." + (f" Now on {title}." if ok and title else "")
        if not ok and result.get("detail") == "button_disabled":
            return BrowserOutcome(
                action=f"browser_{which}", ok=False, beam="alert", mood="focused",
                speech=f"There is no page to go {which} to in this tab.",
            )
        return BrowserOutcome(
            action=f"browser_{which}", ok=ok, executed=ok, beam="done" if ok else "alert",
            speech=speech if ok else f"I couldn't {'reload the page' if which == 'reload' else 'go ' + which} in {browser.spec.app_name}.",
            source_mode="online", page_title=title or None, url=str(info.get("url") or "") or None,
            delivery=str(result.get("delivery") or ""), exec_ms=round((time.perf_counter() - started) * 1000.0, 2),
            error=None if ok else str(result.get("detail") or "history_failed"),
        )

    async def _tab_info_within(self, browser: ResolvedBrowser, timeout_sec: float) -> dict[str, Any]:
        try:
            return await asyncio.wait_for(self.controller.active_tab_info(browser), timeout=timeout_sec)
        except asyncio.TimeoutError:
            return {}

    async def _run_back(self, intent: BrowserIntent, browser: ResolvedBrowser, *, prompt: str, dry_run: bool) -> BrowserOutcome:
        return await self._run_history("back", browser, dry_run)

    async def _run_forward(self, intent: BrowserIntent, browser: ResolvedBrowser, *, prompt: str, dry_run: bool) -> BrowserOutcome:
        return await self._run_history("forward", browser, dry_run)

    async def _run_reload(self, intent: BrowserIntent, browser: ResolvedBrowser, *, prompt: str, dry_run: bool) -> BrowserOutcome:
        return await self._run_history("reload", browser, dry_run)

    # ------------------------------------------------------------------ tabs

    async def _run_list_tabs(self, intent: BrowserIntent, browser: ResolvedBrowser, *, prompt: str, dry_run: bool) -> BrowserOutcome:
        tabs, error = await self.controller.list_tabs(browser)
        if not tabs:
            return BrowserOutcome(action="browser_tabs", ok=False, beam="alert", mood="alert", speech="I couldn't read the open tabs.", error=error)
        lines = [f"{tab.index}. {tab.title or _short_host(tab.url)}" + ("  (current)" if tab.active else "") for tab in tabs]
        titles = [tab.title or _short_host(tab.url) for tab in tabs if tab.title or tab.url]
        spoken = ", ".join(titles[:5]) + (f", and {len(titles) - 5} more" if len(titles) > 5 else "")
        return BrowserOutcome(
            action="browser_tabs",
            text="\n".join(lines),
            speech=f"You have {len(tabs)} tabs open in {browser.spec.app_name}: {spoken}." if spoken else f"You have {len(tabs)} tabs open.",
        )

    async def _run_switch_tab(self, intent: BrowserIntent, browser: ResolvedBrowser, *, prompt: str, dry_run: bool) -> BrowserOutcome:
        tabs, error = await self.controller.list_tabs(browser)
        if not tabs:
            return BrowserOutcome(action="browser_switch_tab", ok=False, beam="alert", mood="alert", speech="I couldn't read the open tabs.", error=error)
        active = next((tab for tab in tabs if tab.active), tabs[0])
        target = None
        if intent.tab_index is not None:
            target = next((tab for tab in tabs if tab.index == intent.tab_index), None)
        elif intent.tab_query == "@next":
            target = tabs[active.index % len(tabs)]
        elif intent.tab_query == "@previous":
            target = tabs[(active.index - 2) % len(tabs)]
        elif intent.tab_query == "@last":
            target = tabs[-1]
        elif intent.tab_query:
            wanted = intent.tab_query.lower()
            scored = []
            for tab in tabs:
                haystack = f"{tab.title} {_short_host(tab.url)}".lower()
                if wanted in haystack:
                    scored.append((0 if haystack.startswith(wanted) else 1, tab.index, tab))
            target = min(scored)[2] if scored else None
        if target is None:
            return BrowserOutcome(
                action="browser_switch_tab", ok=False, beam="alert", mood="alert",
                speech=f"I can't find that tab. There are {len(tabs)} tabs open.",
            )
        if dry_run:
            return BrowserOutcome(action="browser_switch_tab", speech=f"Dry run: would switch to tab {target.index}.")
        result = await self.controller.switch_tab(browser, target.index)
        ok = bool(result.get("ok"))
        return BrowserOutcome(
            action="browser_switch_tab", ok=ok, executed=ok, beam="done" if ok else "alert",
            speech=f"Switched to tab {target.index}: {target.title or _short_host(target.url)}." if ok else "I couldn't switch tabs.",
            page_title=target.title, url=target.url, delivery=str(result.get("delivery") or "applescript"),
        )

    # ------------------------------------------------------------------ reading

    async def _capture_or_fail(
        self, browser: ResolvedBrowser, action: str, **kwargs: Any
    ) -> tuple[dict[str, Any] | None, BrowserOutcome | None]:
        capture = await self.controller.capture(browser, **kwargs)
        if not capture.get("ok"):
            error = str(capture.get("error") or "no page content")
            speech = "I can't see any web page content in the front browser window."
            if capture.get("trusted") is False:
                speech = "BIP needs Accessibility permission to read web pages."
            return None, BrowserOutcome(action=action, ok=False, beam="alert", mood="alert", speech=speech, error=error)
        return capture, None

    async def _run_summarize(self, intent: BrowserIntent, browser: ResolvedBrowser, *, prompt: str, dry_run: bool) -> BrowserOutcome:
        capture, failure = await self._capture_or_fail(browser, "browser_summary", max_text_chars=6000, max_elements=40)
        if failure:
            return failure
        assert capture is not None
        title, url = _page_meta(capture)
        page_text = str(capture.get("text") or "").strip()
        base = BrowserOutcome(
            action="browser_summary", page_title=title or None, url=url or None,
            ax_ms=float(capture.get("capture_ms") or 0.0), window_rect=_window_rect(capture),
            elements_seen=len(capture.get("elements") or []), source_mode="offline",
        )
        if len(page_text) < 40:
            base.ok = False
            base.beam = "alert"
            base.speech = "This page has almost no readable text for me to summarize."
            return base
        if self.summarizer is None:
            base.text = page_text[:600]
            base.speech = f"{title}: {page_text[:240]}"
            return base
        summary, llm_ms = await self.summarizer(title, url, page_text)
        base.llm_ms = llm_ms
        summary = summary.strip()
        if not summary:
            base.ok = False
            base.beam = "alert"
            base.speech = "The local model couldn't summarize this page."
            return base
        base.text = summary
        base.speech = summary
        return base

    async def _run_read(self, intent: BrowserIntent, browser: ResolvedBrowser, *, prompt: str, dry_run: bool) -> BrowserOutcome:
        capture, failure = await self._capture_or_fail(browser, "browser_read", max_text_chars=2400, max_elements=20)
        if failure:
            return failure
        assert capture is not None
        title, url = _page_meta(capture)
        page_text = str(capture.get("text") or "").strip()
        spoken = page_text[:700].rsplit(" ", 1)[0] if len(page_text) > 700 else page_text
        return BrowserOutcome(
            action="browser_read", text=page_text or None, speech=spoken or "There is no readable text on screen.",
            ok=bool(page_text), page_title=title or None, url=url or None, ax_ms=float(capture.get("capture_ms") or 0.0),
        )

    async def _run_scroll(self, intent: BrowserIntent, browser: ResolvedBrowser, *, prompt: str, dry_run: bool) -> BrowserOutcome:
        capture, failure = await self._capture_or_fail(browser, "browser_scroll", max_text_chars=200, max_elements=1, max_nodes=60)
        if failure:
            return failure
        assert capture is not None
        direction = intent.direction or "down"
        if dry_run:
            return BrowserOutcome(action="browser_scroll", speech=f"Dry run: would scroll {direction}.")
        result = await self.controller.scroll(browser, capture.get("web_area"), direction, intent.amount or "page")
        ok = bool(result.get("ok"))
        words = {"down": "Scrolled down.", "up": "Scrolled up.", "top": "Back at the top.", "bottom": "At the bottom of the page."}
        return BrowserOutcome(
            action="browser_scroll", ok=ok, executed=ok, beam="done" if ok else "alert",
            speech=words.get(direction, "Scrolled.") if ok else "I couldn't scroll this page.",
            delivery="scroll_wheel", ax_ms=float(capture.get("capture_ms") or 0.0),
        )

    async def _run_find(self, intent: BrowserIntent, browser: ResolvedBrowser, *, prompt: str, dry_run: bool) -> BrowserOutcome:
        needle = (intent.text or "").strip()
        if not needle:
            return BrowserOutcome(action="browser_find", ok=False, beam="alert", speech="What should I look for?")
        if dry_run:
            return BrowserOutcome(action="browser_find", speech=f"Dry run: would find “{needle}”.")
        started = time.perf_counter()
        # The browser's own find bar highlights every match and scrolls the first one into view.
        # Keystrokes go to the frontmost app, so never type unless the browser really is in front.
        if not await self.controller.activate(browser):
            return BrowserOutcome(
                action="browser_find", ok=False, beam="alert", mood="alert",
                speech=f"I couldn't bring {browser.spec.app_name} to the front, so I didn't type anything.",
            )
        await self.controller.hotkey("cmd+f")
        await asyncio.sleep(0.15)
        await self.controller.type_text(needle)
        await asyncio.sleep(0.1)
        await self.controller.hotkey("return")
        await asyncio.sleep(0.35)
        # Escape closes the find bar but keeps the match selected and scrolled into view; while the
        # bar is open Chromium briefly withholds its page tree from Accessibility.
        await self.controller.hotkey("escape")
        await asyncio.sleep(0.25)
        capture = await self.controller.capture(browser, max_text_chars=12000, max_elements=40)
        block = find_text_block(list(capture.get("text_blocks") or []), needle) if capture.get("ok") else None
        exec_ms = round((time.perf_counter() - started) * 1000.0, 2)
        if block is None:
            whole = await self.controller.capture(browser, include_offscreen=True, max_text_chars=40000, max_elements=10, max_nodes=6000)
            if whole.get("ok") and find_text_block(list(whole.get("text_blocks") or []), needle) is not None:
                return BrowserOutcome(
                    action="browser_find", speech=f"“{needle}” is on this page; the browser highlighted it.",
                    executed=True, delivery="find_bar", exec_ms=exec_ms,
                )
            return BrowserOutcome(
                action="browser_find", ok=False, beam="alert", mood="alert", executed=True,
                speech=f"I couldn't find “{needle}” on this page.", delivery="find_bar", exec_ms=exec_ms,
            )
        return BrowserOutcome(
            action="browser_find", speech=f"Found “{needle}”. It's highlighted here.", executed=True,
            target_rect=rect_of(block), target_label=str(block.get("text") or "")[:80], delivery="find_bar",
            exec_ms=exec_ms, window_rect=_window_rect(capture), ax_ms=float(capture.get("capture_ms") or 0.0),
        )

    # ------------------------------------------------------------------ acting (approval-gated)

    async def _capture_for_action(self, browser: ResolvedBrowser, action: str) -> tuple[dict[str, Any] | None, BrowserOutcome | None]:
        return await self._capture_or_fail(
            browser, action, include_offscreen=True, max_elements=300, max_text_chars=400, max_nodes=5000,
        )

    def _pending_base(self, browser: ResolvedBrowser) -> dict[str, Any]:
        return {"bundle_id": browser.spec.bundle_id, "pid": browser.pid}

    async def _run_click(self, intent: BrowserIntent, browser: ResolvedBrowser, *, prompt: str, dry_run: bool) -> BrowserOutcome:
        wanted = (intent.label or "").strip()
        capture, failure = await self._capture_for_action(browser, "click")
        if failure:
            return failure
        assert capture is not None
        elements = list(capture.get("elements") or [])
        visible = [el for el in elements if el.get("visible", True)]
        target = match_element(visible, wanted, roles=_CLICK_TARGET_ROLES, role_hint=intent.role_hint) or match_element(
            elements, wanted, roles=_CLICK_TARGET_ROLES, role_hint=intent.role_hint
        )
        if target is None:
            return BrowserOutcome(
                action="click", ok=False, beam="alert", mood="alert", elements_seen=len(elements),
                speech=f"I can't find “{wanted}” on this page.", ax_ms=float(capture.get("capture_ms") or 0.0),
            )
        label = str(target.get("title") or wanted)
        role = str(target.get("role") or "")
        is_field = role in FILLABLE_ROLES
        if is_field and is_sensitive_field(target):
            return BrowserOutcome(
                action="click", ok=False, beam="alert", mood="alert", target_rect=rect_of(target), target_label=label,
                speech="That's a password or payment field. I'll point at it, but you type that part yourself.",
            )
        has_credentials, has_payment = page_field_flags(elements)
        verdict = RiskVerdict("approval", "focus_field", "focus") if is_field else classify_click(
            label, page_has_credentials=has_credentials, page_has_payment=has_payment
        )
        op = {
            **self._pending_base(browser),
            "op": "focus" if is_field else "press",
            "path": target.get("path"),
            "role": role,
            "label": label,
        }
        speech = f"Ready to click “{label}”. Approve to continue."
        if verdict.requires_2fa:
            speech = f"“{label}” is a {verdict.category or 'risky'} action. Confirm with 2FA before I click it."
        return BrowserOutcome(
            action="click",
            speech=speech,
            beam="alert" if verdict.requires_2fa else "active",
            mood="alert" if verdict.requires_2fa else "focused",
            target_rect=rect_of(target),
            window_rect=_window_rect(capture),
            target_label=label,
            pending=op,
            risk=verdict,
            elements_seen=len(elements),
            ax_ms=float(capture.get("capture_ms") or 0.0),
        )

    async def _run_submit(self, intent: BrowserIntent, browser: ResolvedBrowser, *, prompt: str, dry_run: bool) -> BrowserOutcome:
        capture, failure = await self._capture_for_action(browser, "submit")
        if failure:
            return failure
        assert capture is not None
        elements = list(capture.get("elements") or [])
        buttons = [el for el in elements if el.get("role") in {"AXButton", "AXLink"} and el.get("enabled", True)]
        target = None
        for wanted in ("submit", "send", "absenden", "continue", "next", "weiter", "sign in", "log in", "anmelden", "save", "speichern", "search", "suchen", "order", "pay", "post", "ok"):
            target = match_element(buttons, wanted, roles={"AXButton"}, min_score=0.7) or target
            if target is not None:
                break
        if target is None:
            return BrowserOutcome(action="submit", ok=False, beam="alert", mood="alert", speech="I can't find a submit button on this page.")
        intent.label = str(target.get("title") or "Submit")
        has_credentials, has_payment = page_field_flags(elements)
        verdict = classify_click(intent.label, page_has_credentials=has_credentials, page_has_payment=has_payment)
        if verdict.level == "safe":
            verdict = RiskVerdict("approval", "form_submit", "submit")
        op = {**self._pending_base(browser), "op": "press", "path": target.get("path"), "role": target.get("role"), "label": intent.label}
        return BrowserOutcome(
            action="submit",
            speech=(
                f"Ready to submit with “{intent.label}”. Confirm with 2FA first."
                if verdict.requires_2fa
                else f"Ready to submit the form with “{intent.label}”. Approve to send it."
            ),
            beam="alert" if verdict.requires_2fa else "active",
            mood="alert" if verdict.requires_2fa else "focused",
            target_rect=rect_of(target), window_rect=_window_rect(capture), target_label=intent.label,
            pending=op, risk=verdict, elements_seen=len(elements), ax_ms=float(capture.get("capture_ms") or 0.0),
        )

    async def _run_fill(self, intent: BrowserIntent, browser: ResolvedBrowser, *, prompt: str, dry_run: bool) -> BrowserOutcome:
        capture, failure = await self._capture_for_action(browser, "fill")
        if failure:
            return failure
        assert capture is not None
        elements = list(capture.get("elements") or [])
        profile = self.profile_loader()
        fields = [el for el in elements if el.get("role") in FILLABLE_ROLES | {"AXSecureTextField"}]
        ax_ms = float(capture.get("capture_ms") or 0.0)

        if intent.field:
            value = resolve_profile_value(intent.text, profile)
            if re.search(r"\b(?:password|passwort|kennwort|pin|cvv|card number)\b", f"{intent.field} {intent.text or ''}", re.IGNORECASE):
                return BrowserOutcome(
                    action="fill", ok=False, beam="alert", mood="alert",
                    speech="I never type passwords, PINs or card numbers. Please enter that yourself.",
                )
            if not value:
                return BrowserOutcome(
                    action="fill", ok=False, beam="alert", mood="alert",
                    speech="I don't know that value yet. Add BIB_USER_NAME or BIB_USER_EMAIL to the local .env.",
                )
            target = match_element([el for el in fields if el.get("visible", True)], intent.field, min_score=0.3) or match_element(
                fields, intent.field, min_score=0.3
            )
            if target is None and len(fields) == 1:
                target = fields[0]
            if target is None:
                return BrowserOutcome(
                    action="fill", ok=False, beam="alert", mood="alert", elements_seen=len(elements),
                    speech=f"I can't find the “{intent.field}” field on this page.", ax_ms=ax_ms,
                )
            if is_sensitive_field(target):
                return BrowserOutcome(
                    action="fill", ok=False, beam="alert", mood="alert", target_rect=rect_of(target),
                    target_label=str(target.get("title") or ""),
                    speech="That's a password or payment field. I never type into those; it's all yours.",
                )
            label = str(target.get("title") or target.get("placeholder") or intent.field)
            items = [{"path": target.get("path"), "role": target.get("role"), "label": label, "value": value}]
            return self._fill_outcome(browser, capture, items, skipped=[], ax_ms=ax_ms, elements=elements, rect=rect_of(target))

        plan = plan_profile_fill(fields, profile, want=intent.text)
        if not plan.items:
            reason = "I don't see any name or email fields on this page."
            if plan.missing and not profile.full_name:
                reason = "I don't know your name yet. Add BIB_USER_NAME to the local .env."
            if plan.skipped_sensitive:
                reason += " Password and payment fields are always yours to fill."
            return BrowserOutcome(action="fill", ok=False, beam="alert", mood="alert", speech=reason, elements_seen=len(elements), ax_ms=ax_ms)
        items = [{"path": item.path, "role": item.role, "label": item.label, "value": item.value} for item in plan.items]
        rect = union_rect([item.rect for item in plan.items if item.rect])
        return self._fill_outcome(browser, capture, items, skipped=plan.skipped_sensitive, ax_ms=ax_ms, elements=elements, rect=rect)

    def _fill_outcome(
        self,
        browser: ResolvedBrowser,
        capture: dict[str, Any],
        items: list[dict[str, Any]],
        *,
        skipped: list[str],
        ax_ms: float,
        elements: list[dict[str, Any]],
        rect: dict[str, int] | None,
    ) -> BrowserOutcome:
        labels = [str(item["label"]) for item in items]
        target_label = labels[0] if len(labels) == 1 else f"{len(labels)} fields: " + ", ".join(labels)
        summary = " · ".join(f"{item['label']} → {item['value']}" for item in items)
        speech = f"Ready to fill {', '.join(labels)}. Approve and I'll type it in; I won't submit."
        if skipped:
            speech += " I'm leaving the password and payment fields to you."
        return BrowserOutcome(
            action="fill",
            speech=speech,
            beam="active",
            mood="focused",
            text=summary,
            target_rect=rect,
            window_rect=_window_rect(capture),
            target_label=target_label,
            pending={**self._pending_base(browser), "op": "fill", "items": items},
            risk=RiskVerdict("approval", "form_fill", "fill"),
            elements_seen=len(elements),
            ax_ms=ax_ms,
        )

    # ------------------------------------------------------------------ guides

    async def _run_guide(self, intent: BrowserIntent, browser: ResolvedBrowser, *, prompt: str, dry_run: bool) -> BrowserOutcome:
        goal = intent.guide_goal or prompt
        if intent.site is not None:
            capture = await self.controller.capture(browser, max_elements=5, max_text_chars=200, max_nodes=80)
            _title, url = _page_meta(capture) if capture.get("ok") else ("", "")
            if not url_host(url).endswith(url_host(intent.site.home_url).removeprefix("www.")):
                outcome, _page = await self._navigate(
                    browser, intent.site.home_url, label=intent.site.label, new_tab=False, dry_run=dry_run, action="browser_open",
                )
                if not outcome.ok or not outcome.executed:
                    return outcome
        return await self._guide_on_page(browser, goal, site_key=intent.site.key if intent.site else None)

    async def _guide_on_page(self, browser: ResolvedBrowser, goal: str, *, site_key: str | None) -> BrowserOutcome:
        capture, failure = await self._capture_or_fail(
            browser, "browser_guide", include_offscreen=False, max_elements=300, max_text_chars=600, max_nodes=5000,
        )
        if failure:
            return failure
        assert capture is not None
        elements = list(capture.get("elements") or [])
        title, url = _page_meta(capture)
        host = url_host(url)
        ax_ms = float(capture.get("capture_ms") or 0.0)
        guide = find_guide(goal, host, site_key)
        # The same recipe, matched by site only, still explains the steps while a login page is showing.
        planned = guide or next((g for g in WEB_GUIDES if g.site_key == site_key and g.matches(goal, g.hosts[0], site_key)), None)
        planned_steps = [f"{idx}. {step.instruction}" for idx, step in enumerate(planned.steps, start=1)] if planned else []

        path = urllib.parse.urlparse(url).path.lower() if url else ""
        on_login_page = host.startswith(("accounts.", "login.", "signin.", "auth.")) or bool(re.search(r"/(?:signin|sign-in|login|log-in)\b", path))
        sign_in = _find_sign_in(elements)
        if on_login_page or (guide is None and site_key is not None and sign_in is not None):
            fields = [el for el in elements if el.get("role") in {"AXTextField", "AXSecureTextField"} and el.get("visible", True)]
            login = sign_in or (fields[0] if fields else None)
            site_name = next((spec.label for spec in [s for s in known_sites() if s.key == site_key]), "This site")
            return BrowserOutcome(
                action="browser_guide", ok=False, beam="alert", mood="focused",
                speech=f"{site_name} needs you to sign in first. I never type passwords, so that part is yours. Then ask me again.",
                text=("After you sign in:\n" + "\n".join(planned_steps)) if planned_steps else None,
                steps=planned_steps,
                target_rect=rect_of(login), target_label=str((login or {}).get("title") or "Sign in"),
                page_title=title or None, url=url or None, ax_ms=ax_ms, window_rect=_window_rect(capture),
            )

        if guide is not None:
            steps = [f"{idx}. {step.instruction}" for idx, step in enumerate(guide.steps, start=1)]
            for idx, step in enumerate(guide.steps):
                roles = set(step.roles) or None
                target = None
                for label in step.labels:
                    target = match_element(elements, label, roles=roles, min_score=0.7)
                    if target is not None:
                        break
                if target is None:
                    continue
                return BrowserOutcome(
                    action="browser_guide",
                    speech=f"{guide.title}. Step {idx + 1}: {step.instruction}",
                    text="\n".join(steps),
                    steps=steps,
                    target_rect=rect_of(target),
                    target_label=str(target.get("title") or step.labels[0]),
                    page_title=title or None,
                    url=url or None,
                    ax_ms=ax_ms,
                    window_rect=_window_rect(capture),
                    elements_seen=len(elements),
                    source_mode="online",
                )
            return BrowserOutcome(
                action="browser_guide", speech=f"{guide.title}. {guide.steps[0].instruction}", text="\n".join(steps), steps=steps,
                page_title=title or None, url=url or None, ax_ms=ax_ms, elements_seen=len(elements), source_mode="online",
            )

        # "click Store" / "open the pricing page": the goal names the element, so match it by label
        # before asking the model, and only point at it (clicking stays an approval-gated command).
        named = parse_browser_intent(goal)
        if named is not None and named.kind == "click" and named.label:
            target = match_element(elements, named.label, min_score=0.7)
            if target is not None:
                label = str(target.get("title") or named.label).strip()
                return BrowserOutcome(
                    action="browser_guide", speech=f"There's “{label}”. Say “click {label}” and I'll ask before clicking.",
                    text=f"“{label}” is here.", target_rect=rect_of(target), target_label=label,
                    page_title=title or None, url=url or None, ax_ms=ax_ms, window_rect=_window_rect(capture),
                    elements_seen=len(elements), source_mode="online",
                )

        if self.guide_picker is not None and elements:
            started = time.perf_counter()
            app_name = browser.spec.app_name
            target = await self.guide_picker(elements, goal, app_name, title)
            llm_ms = round((time.perf_counter() - started) * 1000.0, 2)
            if target is not None:
                label = str(target.get("title") or "").strip()
                return BrowserOutcome(
                    action="browser_guide", speech=f"Start here: {label}.", text=f"To {goal}, start with “{label}”.",
                    target_rect=rect_of(target), target_label=label, page_title=title or None, url=url or None,
                    ax_ms=ax_ms, llm_ms=llm_ms, window_rect=_window_rect(capture), elements_seen=len(elements), source_mode="online",
                )
        return BrowserOutcome(
            action="browser_guide", ok=False, beam="alert", mood="focused", page_title=title or None, url=url or None,
            speech=f"I don't see a clear starting point for “{goal}” on this page.", ax_ms=ax_ms, elements_seen=len(elements),
        )

    # ------------------------------------------------------------------ approved execution

    async def execute_pending(self, op: dict[str, Any], *, confirmed: bool) -> BrowserOutcome:
        bundle_id = str(op.get("bundle_id") or "")
        spec = BROWSERS.get(bundle_id)
        if spec is None:
            return BrowserOutcome(action="click", ok=False, beam="alert", mood="alert", speech="That browser is no longer available.")
        browser = ResolvedBrowser(spec=spec, pid=op.get("pid"), frontmost=False)
        started = time.perf_counter()
        kind = str(op.get("op") or "")

        if kind == "fill":
            filled: list[str] = []
            problems: list[str] = []
            for item in op.get("items") or []:
                result = await self.controller.act(
                    browser, "set-value", path=item.get("path"), role=item.get("role"), label=item.get("label"),
                    value=str(item.get("value") or ""), confirmed=confirmed,
                )
                if result.get("ok"):
                    filled.append(str(item.get("label")))
                elif result.get("blocked"):
                    problems.append(f"{item.get('label')} (sensitive field, left for you)")
                else:
                    problems.append(f"{item.get('label')} ({result.get('reason') or 'not filled'})")
            ok = bool(filled) and not problems
            speech = f"Filled {', '.join(filled)}. Review it and submit when you're ready." if filled else "I couldn't fill the form."
            if problems:
                speech += " Skipped: " + "; ".join(problems) + "."
            return BrowserOutcome(
                action="fill", ok=bool(filled), executed=bool(filled), beam="done" if ok else "alert",
                mood="happy" if ok else "alert", speech=speech, browser_name=spec.app_name,
                delivery="ax_set_value", exec_ms=round((time.perf_counter() - started) * 1000.0, 2),
                target_label=", ".join(filled),
            )

        action = "focus" if kind == "focus" else "press"
        result = await self.controller.act(
            browser, action, path=op.get("path"), role=op.get("role"), label=op.get("label"), confirmed=confirmed,
        )
        exec_ms = round((time.perf_counter() - started) * 1000.0, 2)
        label = str(op.get("label") or "")
        frame = None
        if result.get("w") and result.get("h"):
            frame = {"x": int(result["x"]), "y": int(result["y"]), "w": int(result["w"]), "h": int(result["h"])}
        if not result.get("ok"):
            reason = str(result.get("reason") or result.get("error") or "unknown")
            speech = f"I couldn't click “{label}”."
            if reason == "element_not_found":
                speech = f"“{label}” is gone from the page, so I didn't click anything."
            elif result.get("blocked"):
                speech = f"Safety guard kept “{label}” unclicked."
            return BrowserOutcome(
                action="click", ok=False, beam="alert", mood="alert", speech=speech, error=reason,
                browser_name=spec.app_name, exec_ms=exec_ms, target_rect=frame, target_label=label,
            )
        if action == "focus":
            return BrowserOutcome(
                action="click", executed=True, speech=f"“{label}” is ready for typing.", browser_name=spec.app_name,
                delivery=str(result.get("delivery") or "ax_focus"), exec_ms=exec_ms, target_rect=frame, target_label=label,
            )
        await asyncio.sleep(0.7)
        info = await self.controller.active_tab_info(browser)
        title = str(info.get("title") or "")
        return BrowserOutcome(
            action="click", executed=True, browser_name=spec.app_name, target_rect=frame, target_label=label,
            speech=f"Clicked “{label}”." + (f" Now on {title}." if title else ""),
            delivery=str(result.get("delivery") or "ax_press"), exec_ms=exec_ms, page_title=title or None,
            url=str(info.get("url") or "") or None,
        )

