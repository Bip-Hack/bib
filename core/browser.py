"""Chrome CDP Viewport Controller (Playwright) for Bip.

Connects strictly to local loopback Chrome DevTools (`http://127.0.0.1:9222`,
`is_local=True`), tracks the active visible tab, auto-dismisses EU cookie
banners, extracts up to 60 non-occluded interactive Shadow-DOM elements into
Bip's unified `[screen]` format (sanitized via Layer 1), and performs trusted
Playwright click/type/scroll actions using live `window.__agentRefs`.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

from core.security import (
    ScreenElement,
    SecurityAlert,
    format_screen_block,
    sanitize_screen_elements,
)

try:
    from playwright.async_api import async_playwright as _async_playwright  # type: ignore[import-not-found]

    HAS_PLAYWRIGHT = True
except Exception:  # pragma: no cover
    _async_playwright = None
    HAS_PLAYWRIGHT = False


DEFAULT_CDP_URL = "http://127.0.0.1:9222"
MAX_VIEWPORT_ELEMENTS = 60

# ~40-line EU cookie-banner auto-dismiss script (OneTrust, Cookiebot, Didomi, Usercentrics, generic)
COOKIE_BANNER_DISMISS_JS = r"""
() => {
  const knownSelectors = [
    '#onetrust-reject-all-handler',
    '#CybotCookiebotDialogBodyButtonDecline',
    '#didomi-notice-disagree-button',
    'button[data-testid="uc-deny-all-button"]',
    'button[id*="reject" i]',
    'button[id*="decline" i]',
    'button[aria-label*="reject" i]',
    'button[aria-label*="ablehnen" i]'
  ];
  const rejectTextRe = /^(reject all|decline all|decline|deny|accept necessary|only essential|necessary only|alle ablehnen|ablehnen|nur notwendige)$/i;
  const roots = [document];
  const collectRoots = (root) => {
    for (const el of root.querySelectorAll('*')) {
      if (el.shadowRoot) { roots.push(el.shadowRoot); collectRoots(el.shadowRoot); }
    }
  };
  collectRoots(document);
  const isVisible = (el) => {
    const r = el.getBoundingClientRect();
    const s = window.getComputedStyle(el);
    return r.width > 8 && r.height > 8 && s.visibility !== 'hidden' && s.display !== 'none' && parseFloat(s.opacity) > 0;
  };
  for (const root of roots) {
    for (const sel of knownSelectors) {
      const btn = root.querySelector(sel);
      if (btn && isVisible(btn)) { btn.click(); return { dismissed: true, via: sel }; }
    }
  }
  for (const root of roots) {
    for (const btn of root.querySelectorAll('button, [role="button"], a')) {
      if (!isVisible(btn)) continue;
      const txt = (btn.innerText || btn.getAttribute('aria-label') || '').trim();
      if (rejectTextRe.test(txt)) { btn.click(); return { dismissed: true, via: txt }; }
    }
  }
  return { dismissed: false, via: null };
}
"""

# Single-shot Shadow-DOM-piercing viewport extractor (<=60 non-occluded interactive elements)
VIEWPORT_EXTRACT_JS = r"""
(maxElements) => {
  const MAX_ITEMS = Math.min(Number(maxElements) || 60, 60);
  const INTERACTIVE_TAGS = new Set(['A', 'BUTTON', 'INPUT', 'TEXTAREA', 'SELECT', 'SUMMARY']);
  const INTERACTIVE_ROLES = new Set([
    'button', 'link', 'textbox', 'searchbox', 'checkbox', 'radio',
    'tab', 'menuitem', 'combobox', 'switch', 'option', 'slider'
  ]);
  const vw = window.innerWidth || document.documentElement.clientWidth || 0;
  const vh = window.innerHeight || document.documentElement.clientHeight || 0;
  const refs = {};
  const results = [];
  const seen = new Set();

  const deepElementFromPoint = (x, y) => {
    let el = document.elementFromPoint(x, y);
    while (el && el.shadowRoot) {
      const inner = el.shadowRoot.elementFromPoint(x, y);
      if (!inner || inner === el) break;
      el = inner;
    }
    return el;
  };

  const isInteractive = (el) => {
    if (!el || el.nodeType !== 1) return false;
    if (el.disabled || el.getAttribute('aria-disabled') === 'true') return false;
    const tag = el.tagName;
    if (tag === 'INPUT' && (el.type || '').toLowerCase() === 'hidden') return false;
    if (INTERACTIVE_TAGS.has(tag)) return true;
    const role = (el.getAttribute('role') || '').toLowerCase();
    if (INTERACTIVE_ROLES.has(role)) return true;
    if (el.isContentEditable) return true;
    const tabIdx = el.getAttribute('tabindex');
    if (tabIdx !== null && tabIdx !== '-1' && (el.onclick || el.getAttribute('aria-label'))) return true;
    return false;
  };

  const getRole = (el) => {
    const tag = el.tagName;
    if (tag === 'INPUT' && (el.type || '').toLowerCase() === 'password') return 'AXSecureTextField';
    const ariaRole = (el.getAttribute('role') || '').toLowerCase();
    if (ariaRole) return ariaRole;
    if (tag === 'A') return 'link';
    if (tag === 'BUTTON') return 'button';
    if (tag === 'TEXTAREA') return 'textbox';
    if (tag === 'SELECT') return 'combobox';
    if (tag === 'INPUT') {
      const t = (el.type || 'text').toLowerCase();
      if (t === 'submit' || t === 'button') return 'button';
      if (t === 'checkbox') return 'checkbox';
      if (t === 'radio') return 'radio';
      return 'textbox';
    }
    return el.isContentEditable ? 'textbox' : 'button';
  };

  const getLabel = (el, secure) => {
    if (secure) return 'Password';
    const pieces = [
      el.getAttribute('aria-label'),
      el.getAttribute('placeholder'),
      el.getAttribute('title'),
      el.tagName === 'INPUT' ? el.value : el.innerText,
      el.getAttribute('name')
    ];
    for (const p of pieces) {
      if (p && String(p).trim()) return String(p).trim().replace(/\s+/g, ' ').slice(0, 160);
    }
    return el.tagName.toLowerCase();
  };

  const isInViewportAndVisible = (el) => {
    const style = window.getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden' || parseFloat(style.opacity) <= 0.05) {
      return null;
    }
    const r = el.getBoundingClientRect();
    if (r.width < 4 || r.height < 4) return null;
    if (r.bottom <= 0 || r.right <= 0 || r.top >= vh || r.left >= vw) return null;
    const cx = Math.min(vw - 1, Math.max(1, r.left + r.width / 2));
    const cy = Math.min(vh - 1, Math.max(1, r.top + r.height / 2));
    const topEl = deepElementFromPoint(cx, cy);
    if (topEl && topEl !== el && !el.contains(topEl) && !topEl.contains(el)) {
      return null;
    }
    return { x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height) };
  };

  const walk = (root) => {
    if (results.length >= MAX_ITEMS) return;
    const nodes = root.querySelectorAll('*');
    for (const el of nodes) {
      if (results.length >= MAX_ITEMS) break;
      if (isInteractive(el) && !seen.has(el)) {
        const rect = isInViewportAndVisible(el);
        if (rect) {
          seen.add(el);
          const ref = 'e' + String(results.length + 1);
          const secure = el.tagName === 'INPUT' && (el.type || '').toLowerCase() === 'password';
          refs[ref] = el;
          results.push({
            ref,
            role: getRole(el),
            title: getLabel(el, secure),
            focused: document.activeElement === el,
            enabled: !el.disabled,
            secure,
            rect
          });
        }
      }
      if (el.shadowRoot) {
        walk(el.shadowRoot);
      }
    }
  };

  walk(document);
  window.__agentRefs = refs;
  return {
    url: window.location.href,
    title: document.title || '',
    elements: results
  };
}
"""


def assert_loopback_cdp_url(cdp_url: str) -> str:
    """Ensure CDP endpoint is strictly local loopback (`127.0.0.1` or `localhost`)."""
    parsed = urlparse(cdp_url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in {"http", "https"} or host not in {"127.0.0.1", "localhost", "::1"}:
        raise ValueError(f"Refusing non-loopback CDP endpoint: {cdp_url!r}")
    return cdp_url


@dataclass(slots=True)
class ViewportSnapshot:
    url: str
    title: str
    elements: list[ScreenElement] = field(default_factory=list)
    screen_text: str = ""
    alerts: list[SecurityAlert] = field(default_factory=list)
    cookie_banner_dismissed: bool = False

    @property
    def refs(self) -> set[str]:
        return {el.ref for el in self.elements}

    def rect_for(self, ref: str) -> dict[str, float] | None:
        for el in self.elements:
            if el.ref == ref:
                return el.rect
        return None


class BrowserController:
    """Chrome CDP viewport controller with Shadow-DOM extraction and trusted actions."""

    def __init__(
        self,
        cdp_url: str = DEFAULT_CDP_URL,
        *,
        playwright_factory: Any | None = None,
        browser: Any | None = None,
    ) -> None:
        self.cdp_url = assert_loopback_cdp_url(cdp_url)
        self._pw_factory = playwright_factory
        self._pw_cm: Any | None = None
        self._playwright: Any | None = None
        self._browser: Any | None = browser
        self._last_snapshot: ViewportSnapshot | None = None

    @property
    def is_connected(self) -> bool:
        return self._browser is not None

    async def connect(self) -> None:
        if self._browser is not None:
            return
        factory = self._pw_factory or _async_playwright
        if factory is None:
            raise RuntimeError("playwright is not installed in this environment")
        self._pw_cm = factory()
        self._playwright = await self._pw_cm.__aenter__()
        self._browser = await self._playwright.chromium.connect_over_cdp(
            self.cdp_url,
            is_local=True,
        )

    async def close(self) -> None:
        self._browser = None
        if self._pw_cm is not None:
            try:
                await self._pw_cm.__aexit__(None, None, None)
            finally:
                self._pw_cm = None
                self._playwright = None

    async def get_active_page(self) -> Any:
        """Return the currently active visible Chrome tab."""
        if self._browser is None:
            await self.connect()
        if self._browser is None:
            raise RuntimeError("CDP browser connection not initialized")
        pages: list[Any] = []
        for ctx in getattr(self._browser, "contexts", []):
            pages.extend(getattr(ctx, "pages", []))
        if not pages:
            raise RuntimeError("No open Chrome pages available over CDP")

        # Prefer the visible / focused page
        for page in reversed(pages):
            try:
                visible = await page.evaluate("() => document.visibilityState === 'visible'")
                if visible:
                    return page
            except Exception:
                continue
        return pages[-1]

    async def dismiss_cookie_banner(self, page: Any | None = None) -> bool:
        target = page or await self.get_active_page()
        try:
            res = await target.evaluate(COOKIE_BANNER_DISMISS_JS)
            return bool(isinstance(res, Mapping) and res.get("dismissed"))
        except Exception:
            return False

    async def extract_viewport(
        self,
        *,
        auto_dismiss_cookies: bool = True,
        max_elements: int = MAX_VIEWPORT_ELEMENTS,
    ) -> ViewportSnapshot:
        """Single-shot Shadow-DOM extraction sanitized via Layer-1 firewall."""
        page = await self.get_active_page()
        dismissed = False
        if auto_dismiss_cookies:
            dismissed = await self.dismiss_cookie_banner(page)

        cap = min(max(1, max_elements), MAX_VIEWPORT_ELEMENTS)
        raw = await page.evaluate(VIEWPORT_EXTRACT_JS, cap)
        raw_elements = raw.get("elements", []) if isinstance(raw, Mapping) else []
        sanitized, alerts = sanitize_screen_elements(raw_elements[:cap])
        snapshot = ViewportSnapshot(
            url=str(raw.get("url", "")) if isinstance(raw, Mapping) else "",
            title=str(raw.get("title", "")) if isinstance(raw, Mapping) else "",
            elements=sanitized,
            screen_text=format_screen_block(sanitized),
            alerts=alerts,
            cookie_banner_dismissed=dismissed,
        )
        self._last_snapshot = snapshot
        return snapshot

    async def click_ref(self, ref: str) -> dict[str, Any]:
        """Trusted Playwright click on live `window.__agentRefs[ref]`."""
        page = await self.get_active_page()
        handle = await page.evaluate_handle(
            "(r) => (window.__agentRefs && window.__agentRefs[r]) || null",
            ref,
        )
        element = handle.as_element() if hasattr(handle, "as_element") else handle
        if element is None:
            raise KeyError(f"Element ref '{ref}' not found in live window.__agentRefs")
        await element.click()
        rect = self._last_snapshot.rect_for(ref) if self._last_snapshot else None
        return {"ok": True, "ref": ref, "target_rect": rect}

    async def type_ref(self, ref: str, text: str, *, submit: bool = False) -> dict[str, Any]:
        """Trusted Playwright fill/type into live `window.__agentRefs[ref]`."""
        page = await self.get_active_page()
        handle = await page.evaluate_handle(
            "(r) => (window.__agentRefs && window.__agentRefs[r]) || null",
            ref,
        )
        element = handle.as_element() if hasattr(handle, "as_element") else handle
        if element is None:
            raise KeyError(f"Element ref '{ref}' not found in live window.__agentRefs")
        await element.click()
        if hasattr(element, "fill"):
            await element.fill(text)
        else:
            await element.type(text)
        if submit and hasattr(page, "keyboard"):
            await page.keyboard.press("Enter")
        rect = self._last_snapshot.rect_for(ref) if self._last_snapshot else None
        return {"ok": True, "ref": ref, "submitted": submit, "target_rect": rect}

    async def scroll(self, direction: str, amount: int = 3) -> dict[str, Any]:
        page = await self.get_active_page()
        px = max(1, min(5, int(amount))) * 240
        dx, dy = {
            "down": (0, px),
            "up": (0, -px),
            "right": (px, 0),
            "left": (-px, 0),
        }.get(direction, (0, px))
        await page.evaluate("([x, y]) => window.scrollBy(x, y)", [dx, dy])
        return {"ok": True, "direction": direction, "dx": dx, "dy": dy}

    async def open_url(self, url: str) -> dict[str, Any]:
        parsed = urlparse(url)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
            raise ValueError(f"Blocked non-http(s) URL: {url!r}")
        page = await self.get_active_page()
        await page.goto(url, wait_until="domcontentloaded")
        return {"ok": True, "url": url}
