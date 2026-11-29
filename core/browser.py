"""Chrome CDP Viewport Controller (Playwright) for Bip.

Connects strictly to local loopback Chrome DevTools (`http://127.0.0.1:9222`,
`is_local=True`), tracks the active visible tab, auto-dismisses EU cookie
banners, extracts up to 60 non-occluded interactive Shadow-DOM elements into
Bip's unified `[screen]` format (sanitized via Layer 1), and performs trusted
Playwright click/type/scroll actions using live `window.__agentRefs`.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal
from urllib.parse import urlparse

from core.security import (
    MAX_TITLE_LEN,
    REDACTED_UNTRUSTED_TEXT,
    ScreenElement,
    SecurityAlert,
    format_screen_block,
    sanitize_screen_elements,
    sanitize_untrusted_text,
)

try:
    from playwright.async_api import (
        async_playwright as _async_playwright,  # type: ignore[import-not-found]
    )

    HAS_PLAYWRIGHT = True
except Exception:  # pragma: no cover
    _async_playwright = None
    HAS_PLAYWRIGHT = False


DEFAULT_CDP_URL = "http://127.0.0.1:9222"
MAX_VIEWPORT_ELEMENTS = 60
DEFAULT_VISIBLE_TEXT_MAX_CHARS = 3500
DEFAULT_AUTO_ATTACH_TIMEOUT_SEC = 0.35
DEFAULT_SETTLE_TIMEOUT_SEC = 3.0
DEFAULT_SETTLE_POLL_INTERVAL_SEC = 0.15

# ~55-line EU cookie-banner & Google consent auto-dismiss script
# (OneTrust, Cookiebot, Didomi, Usercentrics, Google EU consent, generic)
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
  const rejectTextRe = new RegExp(
    '^(reject all|decline all|decline|deny|accept necessary|only essential|' +
    'necessary only|alle ablehnen|ablehnen|nur notwendige)$',
    'i'
  );
  const consentAcceptTextRe = new RegExp(
    '^(alle akzeptieren|zustimmen|accept all|i agree)$',
    'i'
  );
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
    return (
      r.width > 8 &&
      r.height > 8 &&
      s.visibility !== 'hidden' &&
      s.display !== 'none' &&
      parseFloat(s.opacity) > 0
    );
  };
  const buttonLabel = (el) => (
    el.innerText ||
    el.getAttribute('aria-label') ||
    (el.tagName === 'INPUT' ? el.value : '') ||
    ''
  ).trim().replace(/\s+/g, ' ');
  for (const root of roots) {
    for (const sel of knownSelectors) {
      const btn = root.querySelector(sel);
      if (btn && isVisible(btn)) { btn.click(); return { dismissed: true, via: sel }; }
    }
  }
  const clickableSelector =
    'button, [role="button"], a, input[type="submit"], input[type="button"]';
  for (const root of roots) {
    for (const btn of root.querySelectorAll(clickableSelector)) {
      if (!isVisible(btn)) continue;
      const txt = buttonLabel(btn);
      if (rejectTextRe.test(txt)) { btn.click(); return { dismissed: true, via: txt }; }
    }
  }
  for (const root of roots) {
    for (const btn of root.querySelectorAll(clickableSelector)) {
      if (!isVisible(btn)) continue;
      const txt = buttonLabel(btn);
      if (consentAcceptTextRe.test(txt)) { btn.click(); return { dismissed: true, via: txt }; }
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
    if (tabIdx !== null && tabIdx !== '-1' && (el.onclick || el.getAttribute('aria-label'))) {
      return true;
    }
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
    const hidden =
      style.display === 'none' ||
      style.visibility === 'hidden' ||
      parseFloat(style.opacity) <= 0.05;
    if (hidden) {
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
    return {
      x: Math.round(r.left),
      y: Math.round(r.top),
      w: Math.round(r.width),
      h: Math.round(r.height)
    };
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

# Visible-text extractor excluding <script>, <style>, <input type="password">,
# hidden/zero-opacity nodes, with clean fallback to document.body.innerText.
VISIBLE_TEXT_EXTRACT_JS = r"""
(maxChars) => {
  const MAX_CHARS = Math.max(1, Math.min(Number(maxChars) || 3500, 20000));
  const SKIP_TAGS = new Set([
    'SCRIPT', 'STYLE', 'NOSCRIPT', 'TEMPLATE', 'IFRAME', 'OBJECT', 'EMBED', 'SVG', 'HEAD'
  ]);
  const BLOCK_TAGS = new Set([
    'ADDRESS', 'ARTICLE', 'ASIDE', 'BLOCKQUOTE', 'BR', 'DD', 'DETAILS', 'DIALOG',
    'DIV', 'DL', 'DT', 'FIELDSET', 'FIGCAPTION', 'FIGURE', 'FOOTER', 'FORM',
    'H1', 'H2', 'H3', 'H4', 'H5', 'H6', 'HEADER', 'HGROUP', 'HR', 'LI', 'MAIN',
    'NAV', 'OL', 'P', 'PRE', 'SECTION', 'SUMMARY', 'TABLE', 'TBODY', 'TD',
    'TFOOT', 'TH', 'THEAD', 'TR', 'UL'
  ]);
  const body = document.body;
  if (!body) {
    return { url: window.location.href || '', title: document.title || '', lines: [] };
  }

  const isVisibleEl = (el) => {
    if (!el || el.nodeType !== 1) return false;
    const tag = el.tagName;
    if (SKIP_TAGS.has(tag)) return false;
    if (tag === 'INPUT' && (el.type || '').toLowerCase() === 'password') return false;
    if (el.hidden || el.getAttribute('aria-hidden') === 'true') return false;
    const style = window.getComputedStyle(el);
    if (!style) return true;
    if (style.display === 'none' || style.visibility === 'hidden') return false;
    if (parseFloat(style.opacity) <= 0.05) return false;
    if (parseFloat(style.fontSize) === 0) return false;
    if (style.display !== 'contents') {
      const r = el.getBoundingClientRect();
      if (r.width <= 1 && r.height <= 1 && style.overflow === 'hidden') return false;
    }
    return true;
  };

  const lines = [];
  let current = [];
  const charBudget = MAX_CHARS * 2;
  let collectedChars = 0;

  const flushLine = () => {
    if (!current.length) return;
    const joined = current.join(' ').replace(/\s+/g, ' ').trim();
    current = [];
    if (!joined) return;
    if (lines.length && lines[lines.length - 1] === joined) return;
    lines.push(joined);
    collectedChars += joined.length + 1;
  };

  const walk = (node) => {
    if (collectedChars >= charBudget) return;
    if (node.nodeType === 3) {
      const txt = (node.nodeValue || '').replace(/\s+/g, ' ').trim();
      if (txt) current.push(txt);
      return;
    }
    if (node.nodeType !== 1) return;
    if (!isVisibleEl(node)) return;

    const tag = node.tagName;
    if (tag === 'BR') {
      flushLine();
      return;
    }
    const isBlock = BLOCK_TAGS.has(tag);
    if (isBlock) flushLine();

    if (node.shadowRoot) {
      for (const child of node.shadowRoot.childNodes) {
        if (collectedChars >= charBudget) break;
        walk(child);
      }
    }
    for (const child of node.childNodes) {
      if (collectedChars >= charBudget) break;
      walk(child);
    }
    if (isBlock) flushLine();
  };

  walk(body);
  flushLine();

  if (!lines.length && typeof body.innerText === 'string' && body.innerText.trim()) {
    for (const rawLine of body.innerText.split(/\r?\n/)) {
      const trimmed = rawLine.replace(/\s+/g, ' ').trim();
      if (!trimmed) continue;
      if (lines.length && lines[lines.length - 1] === trimmed) continue;
      lines.push(trimmed);
      collectedChars += trimmed.length + 1;
      if (collectedChars >= charBudget) break;
    }
  }

  return {
    url: window.location.href || '',
    title: document.title || '',
    lines
  };
}
"""

PAGE_STATE_JS = (
    "() => ({ readyState: document.readyState || '', url: window.location.href || '' })"
)

_BLANK_TAB_URLS: frozenset[str] = frozenset(
    {"", "about:blank", "chrome://newtab", "chrome://newtab/"}
)


def assert_loopback_cdp_url(cdp_url: str) -> str:
    """Ensure CDP endpoint is strictly local loopback (`127.0.0.1` or `localhost`)."""
    raw = str(cdp_url).strip()
    parsed = urlparse(raw)
    host = (parsed.hostname or "").lower()
    if (
        parsed.scheme not in {"http", "https"}
        or host not in {"127.0.0.1", "localhost", "::1"}
        or any(ch.isspace() for ch in raw)
    ):
        raise ValueError(f"Refusing non-loopback CDP endpoint: {cdp_url!r}")
    return raw


def validate_http_url(url: str) -> str:
    """Ensure navigation URL uses strictly http(s) with a valid host and no control chars."""
    raw = str(url).strip()
    parsed = urlparse(raw)
    if (
        parsed.scheme.lower() not in {"http", "https"}
        or not parsed.netloc
        or any(ch.isspace() for ch in raw)
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in raw)
    ):
        raise ValueError(f"Blocked non-http(s) URL: {url!r}")
    return raw


def _chunk_line(text: str, max_len: int = MAX_TITLE_LEN) -> list[str]:
    """Split a clean line into word-aligned chunks of at most `max_len` characters."""
    if len(text) <= max_len:
        return [text]
    chunks: list[str] = []
    remaining = text
    while len(remaining) > max_len:
        split_at = remaining.rfind(" ", 0, max_len + 1)
        if split_at <= 0:
            split_at = max_len
        piece = remaining[:split_at].strip()
        if piece:
            chunks.append(piece)
        remaining = remaining[split_at:].strip()
    if remaining:
        chunks.append(remaining)
    return chunks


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
        self._active_page: Any | None = None
        self._last_snapshot: ViewportSnapshot | None = None
        self._last_text_alerts: list[SecurityAlert] = []

    @property
    def is_connected(self) -> bool:
        return self._browser is not None

    @property
    def last_text_alerts(self) -> list[SecurityAlert]:
        return list(self._last_text_alerts)

    async def connect(self) -> None:
        if self._browser is not None:
            return
        validated_url = assert_loopback_cdp_url(self.cdp_url)
        factory = self._pw_factory or _async_playwright
        if factory is None:
            raise RuntimeError("playwright is not installed in this environment")
        self._pw_cm = factory()
        self._playwright = await self._pw_cm.__aenter__()
        self._browser = await self._playwright.chromium.connect_over_cdp(
            validated_url,
            is_local=True,
        )

    async def try_auto_attach(
        self,
        timeout_sec: float = DEFAULT_AUTO_ATTACH_TIMEOUT_SEC,
        *,
        connect_timeout_sec: float = 5.0,
    ) -> bool:
        """Fast non-blocking loopback TCP probe + Playwright CDP attach.

        Fails cleanly without hanging or raising when Chrome has no CDP port open.
        """
        if self._browser is not None:
            return True
        try:
            validated_url = assert_loopback_cdp_url(self.cdp_url)
        except ValueError:
            return False

        parsed = urlparse(validated_url)
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        probe_timeout = max(0.01, float(timeout_sec))

        writer: asyncio.StreamWriter | None = None
        try:
            _, writer = await asyncio.wait_for(
                asyncio.open_connection(host, port),
                timeout=probe_timeout,
            )
        except Exception:
            return False
        finally:
            if writer is not None:
                writer.close()
                try:
                    await asyncio.wait_for(writer.wait_closed(), timeout=0.05)
                except Exception:
                    pass

        attach_timeout = max(probe_timeout, float(connect_timeout_sec))
        try:
            await asyncio.wait_for(self.connect(), timeout=attach_timeout)
        except Exception:
            try:
                await self.close()
            except Exception:
                pass
            return False
        return self._browser is not None

    async def close(self) -> None:
        self._browser = None
        self._active_page = None
        if self._pw_cm is not None:
            try:
                await self._pw_cm.__aexit__(None, None, None)
            finally:
                self._pw_cm = None
                self._playwright = None

    def _collect_open_pages(self) -> list[Any]:
        if self._browser is None:
            return []
        pages: list[Any] = []
        for ctx in getattr(self._browser, "contexts", []):
            for page in getattr(ctx, "pages", []):
                is_closed = getattr(page, "is_closed", None)
                if callable(is_closed):
                    try:
                        if is_closed():
                            continue
                    except Exception:
                        continue
                pages.append(page)
        return pages

    async def _read_page_url(self, page: Any) -> str:
        raw_url = getattr(page, "url", "")
        if isinstance(raw_url, str) and raw_url:
            return raw_url
        try:
            evaluated = await page.evaluate("() => window.location.href || ''")
            if isinstance(evaluated, str):
                return evaluated
        except Exception:
            pass
        return ""

    async def _read_page_title(self, page: Any) -> str:
        title_attr = getattr(page, "title", None)
        if callable(title_attr):
            try:
                res = title_attr()
                if asyncio.iscoroutine(res):
                    res = await res
                if isinstance(res, str):
                    return res
            except Exception:
                pass
        elif isinstance(title_attr, str):
            return title_attr
        try:
            evaluated = await page.evaluate("() => document.title || ''")
            if isinstance(evaluated, str):
                return evaluated
        except Exception:
            pass
        return ""

    async def get_active_page(self) -> Any:
        """Return the currently active visible Chrome tab."""
        if self._browser is None:
            await self.connect()
        if self._browser is None:
            raise RuntimeError("CDP browser connection not initialized")
        pages = self._collect_open_pages()
        if not pages:
            raise RuntimeError("No open Chrome pages available over CDP")

        if self._active_page is not None and self._active_page in pages:
            try:
                visible = await self._active_page.evaluate(
                    "() => document.visibilityState === 'visible'"
                )
                if visible:
                    return self._active_page
            except Exception:
                pass

        # Prefer the visible / focused page
        for page in reversed(pages):
            try:
                visible = await page.evaluate("() => document.visibilityState === 'visible'")
                if visible:
                    self._active_page = page
                    return page
            except Exception:
                continue

        if self._active_page is not None and self._active_page in pages:
            return self._active_page
        self._active_page = pages[-1]
        return pages[-1]

    async def dismiss_cookie_banner(self, page: Any | None = None) -> bool:
        target = page or await self.get_active_page()
        try:
            res = await target.evaluate(COOKIE_BANNER_DISMISS_JS)
            return bool(isinstance(res, Mapping) and res.get("dismissed"))
        except Exception:
            return False

    async def extract_visible_text(
        self,
        max_chars: int = DEFAULT_VISIBLE_TEXT_MAX_CHARS,
        *,
        page: Any | None = None,
    ) -> str:
        """Extract clean, visible, Layer-1-sanitized text lines from the active page."""
        cap = int(max_chars)
        if cap <= 0:
            self._last_text_alerts = []
            return ""

        target = page or await self.get_active_page()
        raw = await target.evaluate(VISIBLE_TEXT_EXTRACT_JS, cap)

        raw_items: list[Any]
        if isinstance(raw, str):
            raw_items = raw.splitlines()
        elif isinstance(raw, Mapping):
            lines_val = raw.get("lines")
            if isinstance(lines_val, list):
                raw_items = lines_val
            elif "text" in raw and raw["text"] is not None:
                raw_items = str(raw["text"]).splitlines()
            else:
                raw_items = []
        elif isinstance(raw, Sequence):
            raw_items = list(raw)
        else:
            raw_items = []

        alerts: list[SecurityAlert] = []
        sanitized_lines: list[str] = []

        for idx, item in enumerate(raw_items, start=1):
            ref = f"t{idx}"
            if isinstance(item, Mapping):
                elems, elem_alerts = sanitize_screen_elements(
                    [
                        {
                            "ref": str(item.get("ref") or ref),
                            "role": str(item.get("role", "static_text")),
                            "title": str(item.get("title", item.get("text", ""))),
                            "secure": bool(item.get("secure", False)),
                        }
                    ]
                )
                alerts.extend(elem_alerts)
                if elems and elems[0].title:
                    sanitized_lines.append(elems[0].title)
                continue

            raw_line = str(item)
            if not raw_line.strip():
                continue

            # Check full line first so split prompt-injection phrases cannot cross chunk boundaries.
            pre_clean, line_alerts = sanitize_untrusted_text(
                raw_line,
                ref=ref,
                max_len=max(cap, MAX_TITLE_LEN),
            )
            alerts.extend(line_alerts)
            if line_alerts:
                sanitized_lines.append(REDACTED_UNTRUSTED_TEXT)
                continue
            if not pre_clean:
                continue

            chunks = _chunk_line(pre_clean, max_len=MAX_TITLE_LEN)
            chunk_elems, chunk_alerts = sanitize_screen_elements(
                [
                    ScreenElement(ref=f"{ref}_{c_idx}", role="static_text", title=chunk)
                    for c_idx, chunk in enumerate(chunks, start=1)
                ]
            )
            alerts.extend(chunk_alerts)
            if chunk_alerts:
                sanitized_lines.append(REDACTED_UNTRUSTED_TEXT)
                continue
            joined = " ".join(el.title for el in chunk_elems if el.title).strip()
            if joined:
                sanitized_lines.append(joined)

        self._last_text_alerts = alerts

        out_lines: list[str] = []
        total_len = 0
        for line in sanitized_lines:
            if not line:
                continue
            if out_lines and out_lines[-1] == line:
                continue
            sep_len = 1 if out_lines else 0
            remaining = cap - total_len - sep_len
            if remaining <= 0:
                break
            if len(line) > remaining:
                if line == REDACTED_UNTRUSTED_TEXT:
                    break
                clipped = line[:remaining].rstrip()
                if clipped:
                    out_lines.append(clipped)
                break
            out_lines.append(line)
            total_len += sep_len + len(line)

        return "\n".join(out_lines)

    async def wait_for_page_settle(
        self,
        timeout_sec: float = DEFAULT_SETTLE_TIMEOUT_SEC,
        *,
        url_contains: str | None = None,
        text_hints: Sequence[str] = (),
        poll_interval_sec: float = DEFAULT_SETTLE_POLL_INTERVAL_SEC,
    ) -> bool:
        """Adaptive polling until readyState, optional URL substring, and text hints settle.

        Automatically runs `COOKIE_BANNER_DISMISS_JS` once if a cookie banner appears.
        """
        if self._browser is None:
            try:
                await self.connect()
            except Exception:
                return False

        url_needle = (url_contains or "").strip().lower()
        hints = tuple(h.strip().lower() for h in text_hints if h and h.strip())
        interval = max(0.01, float(poll_interval_sec))
        deadline = time.monotonic() + max(0.0, float(timeout_sec))
        cookie_dismissed = False

        while True:
            try:
                page = await self.get_active_page()
                raw_state = await page.evaluate(PAGE_STATE_JS)
                if isinstance(raw_state, Mapping):
                    ready_state = str(raw_state.get("readyState", "")).lower()
                    current_url = str(raw_state.get("url", "")) or await self._read_page_url(page)
                elif isinstance(raw_state, str):
                    ready_state = raw_state.lower()
                    current_url = await self._read_page_url(page)
                else:
                    ready_state = ""
                    current_url = await self._read_page_url(page)

                if not cookie_dismissed and ready_state in {"interactive", "complete", ""}:
                    if await self.dismiss_cookie_banner(page):
                        cookie_dismissed = True

                ready_ok = ready_state == "complete"
                url_ok = (not url_needle) or (url_needle in current_url.lower())

                if ready_ok and url_ok:
                    if not hints:
                        return True
                    visible = await self.extract_visible_text(page=page)
                    visible_lower = visible.lower()
                    if any(hint in visible_lower for hint in hints):
                        return True
            except Exception:
                pass

            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            await asyncio.sleep(min(interval, remaining))

    async def find_or_open_tab(self, url_contains: str, fallback_url: str) -> dict[str, Any]:
        """Reuse an existing open Chrome tab matching `url_contains`, or open `fallback_url`."""
        validated_fallback = validate_http_url(fallback_url)
        if self._browser is None:
            await self.connect()
        if self._browser is None:
            raise RuntimeError("CDP browser connection not initialized")

        needle = str(url_contains or "").strip().lower()
        pages = self._collect_open_pages()

        if needle:
            for page in reversed(pages):
                page_url = await self._read_page_url(page)
                if needle in page_url.lower():
                    if hasattr(page, "bring_to_front"):
                        await page.bring_to_front()
                    self._active_page = page
                    return {
                        "ok": True,
                        "reused": True,
                        "url": page_url,
                        "matched": url_contains,
                    }

        target_page: Any | None = None
        for page in reversed(pages):
            page_url = (await self._read_page_url(page)).strip().lower()
            if page_url in _BLANK_TAB_URLS:
                target_page = page
                break

        if target_page is None:
            contexts = list(getattr(self._browser, "contexts", []))
            for ctx in contexts:
                if hasattr(ctx, "new_page"):
                    target_page = await ctx.new_page()
                    break

        if target_page is None:
            target_page = await self.get_active_page()

        await target_page.goto(validated_fallback, wait_until="domcontentloaded")
        if hasattr(target_page, "bring_to_front"):
            await target_page.bring_to_front()
        self._active_page = target_page
        return {
            "ok": True,
            "reused": False,
            "url": validated_fallback,
            "matched": url_contains,
        }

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
        """Scroll `window.__agentRefs[ref]` into view centered, then dispatch pointer click."""
        page = await self.get_active_page()
        handle = await page.evaluate_handle(
            "(r) => (window.__agentRefs && window.__agentRefs[r]) || null",
            ref,
        )
        element = handle.as_element() if hasattr(handle, "as_element") else handle
        if element is None:
            raise KeyError(f"Element ref '{ref}' not found in live window.__agentRefs")

        # 1. Scroll element to viewport center so offscreen links/buttons become clickable.
        scrolled = False
        if hasattr(element, "evaluate"):
            try:
                await element.evaluate(
                    '(el) => el.scrollIntoView({block: "center", inline: "center"})'
                )
                scrolled = True
            except Exception:
                pass
        if not scrolled:
            try:
                await page.evaluate(
                    '(r) => { const el = window.__agentRefs && window.__agentRefs[r]; '
                    'if (el && el.scrollIntoView) '
                    'el.scrollIntoView({block: "center", inline: "center"}); }',
                    ref,
                )
            except Exception:
                pass

        # 2. Dispatch real pointer click via bounding box center (fallback to element.click()).
        box: Any = None
        if hasattr(element, "bounding_box"):
            try:
                box = await element.bounding_box()
            except Exception:
                box = None

        mouse = getattr(page, "mouse", None)
        if (
            isinstance(box, Mapping)
            and float(box.get("width", 0) or 0) > 0
            and float(box.get("height", 0) or 0) > 0
            and mouse is not None
            and hasattr(mouse, "click")
        ):
            bx = float(box["x"])
            by = float(box["y"])
            bw = float(box["width"])
            bh = float(box["height"])
            await mouse.click(bx + bw / 2.0, by + bh / 2.0)
            rect: dict[str, float] | None = {
                "x": round(bx, 2),
                "y": round(by, 2),
                "w": round(bw, 2),
                "h": round(bh, 2),
            }
            return {"ok": True, "ref": ref, "method": "pointer_click", "target_rect": rect}

        await element.click()
        rect = self._last_snapshot.rect_for(ref) if self._last_snapshot else None
        return {"ok": True, "ref": ref, "method": "element_click", "target_rect": rect}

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

    async def scroll_to_edge(self, edge: Literal["top", "bottom"]) -> dict[str, Any]:
        """Smooth-scroll active page to the very top or very bottom."""
        edge_norm = str(edge).strip().lower()
        if edge_norm not in {"top", "bottom"}:
            raise ValueError(f"Unsupported scroll edge: {edge!r} (expected 'top' or 'bottom')")
        page = await self.get_active_page()
        await page.evaluate(
            "(targetEdge) => window.scrollTo({"
            "top: targetEdge === 'bottom' ? (document.body ? document.body.scrollHeight : 0) : 0, "
            "behavior: 'smooth'"
            "})",
            edge_norm,
        )
        return {"ok": True, "edge": edge_norm}

    async def switch_tab(self, target: int | str) -> dict[str, Any]:
        """Switch active browser tab by 0-based index or URL/title substring."""
        if self._browser is None:
            await self.connect()
        if self._browser is None:
            raise RuntimeError("CDP browser connection not initialized")
        pages = self._collect_open_pages()
        if not pages:
            raise RuntimeError("No open Chrome pages available over CDP")

        if isinstance(target, bool):
            raise ValueError("Tab target must be a 0-based int index or URL/title substring")

        chosen: Any | None = None
        chosen_idx = -1
        chosen_url = ""
        chosen_title = ""

        if isinstance(target, int):
            if target < 0 or target >= len(pages):
                raise IndexError(f"Tab index {target} out of range (open tabs: {len(pages)})")
            chosen = pages[target]
            chosen_idx = target
            chosen_url = await self._read_page_url(chosen)
            chosen_title = await self._read_page_title(chosen)
        elif isinstance(target, str):
            needle = target.strip().lower()
            if not needle:
                raise ValueError("Tab target substring must not be empty")
            for idx, page in enumerate(pages):
                url = await self._read_page_url(page)
                title = await self._read_page_title(page)
                if needle in url.lower() or needle in title.lower():
                    chosen = page
                    chosen_idx = idx
                    chosen_url = url
                    chosen_title = title
                    break
            if chosen is None:
                raise LookupError(f"No open tab matching {target!r}")
        else:
            raise TypeError(f"Unsupported tab target type: {type(target).__name__}")

        if hasattr(chosen, "bring_to_front"):
            await chosen.bring_to_front()
        self._active_page = chosen
        return {
            "ok": True,
            "index": chosen_idx,
            "url": chosen_url,
            "title": chosen_title,
            "tab_count": len(pages),
        }

    async def close_tab(self) -> dict[str, Any]:
        """Close the active browser tab, refusing to close the last remaining tab."""
        if self._browser is None:
            await self.connect()
        if self._browser is None:
            raise RuntimeError("CDP browser connection not initialized")
        pages = self._collect_open_pages()
        if len(pages) <= 1:
            return {
                "ok": False,
                "closed": False,
                "reason": "cannot_close_last_tab",
                "remaining_tabs": len(pages),
            }

        target = await self.get_active_page()
        closed_url = await self._read_page_url(target)
        await target.close()

        remaining = [p for p in self._collect_open_pages() if p is not target]
        if remaining:
            self._active_page = remaining[-1]
            if hasattr(self._active_page, "bring_to_front"):
                await self._active_page.bring_to_front()
        else:
            self._active_page = None

        return {
            "ok": True,
            "closed": True,
            "closed_url": closed_url,
            "remaining_tabs": len(remaining),
        }

    async def open_url(self, url: str) -> dict[str, Any]:
        validated = validate_http_url(url)
        page = await self.get_active_page()
        await page.goto(validated, wait_until="domcontentloaded")
        return {"ok": True, "url": validated}
