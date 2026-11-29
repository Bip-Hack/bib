"""Autonomous Multi-Step Computer-Use Pipelines & Strategy Engine for Bip.

Provides four composable pillars built strictly on Bip's frozen 21-tool schema
(`core.tools_schema.TOOL_NAMES`) and deterministic security firewall
(`core.security.validate_tool_call`, `sanitize_screen_elements`):

1. **Adaptive UI/Page Settle & State-Diff Detector**:
   - `compute_screen_signature(front_app, window_title, active_url, elements)`
   - `wait_for_screen_settle(refresh_fn, ...)` — finishes in ~250 ms on fast
     native apps and waits cleanly up to 3.0–3.5 s for web pages (Maps/Gmail).
2. **Strategy Escalation Ladder**:
   - `StrategyTier`: `AX_NATIVE -> CHROME_CDP -> KEYBOARD_SHORTCUT ->
     VISION_OCR -> GEMINI_VISION`
   - `StrategyEscalator`: tracks consecutive zero-diff steps via screen
     signatures and escalates to the next viable tier (skipping `CHROME_CDP`
     when detached and `GEMINI_VISION` when `offline=True`).
3. **Flagship Autonomous Multi-Step Pipelines** (`detect_computer_use_pipeline`):
   - `maps_directions`: RFC 3986 Google Maps directions URL + live route summary.
   - `spotify_search_play`: Specific artist/track/genre search & playback on
     Spotify (never Apple Music, cleanly separated from generic music resume).
   - `gmail_read_last`: Gmail inbox open + chrome-stripped latest email summary.
   - `invoice_read_and_remind`: Multi-app invoice read (local, PII/IBAN-safe)
     -> due-date / total extraction -> Apple Reminder creation.
4. **Live Progress Captions** (`PipelineProgress`) and end-to-end execution
   (`execute_pipeline`) for Mascot speech bubbles and daemon integration.
"""

from __future__ import annotations

import asyncio
import hashlib
import inspect
import re
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from enum import StrEnum
from typing import Any
from urllib.parse import quote, urlparse

from core.security import (
    REDACTED_SECURE_FIELD,
    REDACTED_UNTRUSTED_TEXT,
    ScreenElement,
    detect_pii,
    detect_prompt_injection,
    sanitize_screen_elements,
    strip_invisible_and_control,
    validate_tool_call,
)
from core.tools_schema import TOOL_NAMES

__all__ = [
    "PIPELINE_NAMES",
    "STRATEGY_LADDER",
    "InvoiceFacts",
    "PipelineProgress",
    "PipelineRunResult",
    "PipelineSpec",
    "PipelineStep",
    "SettleResult",
    "StrategyDecision",
    "StrategyEscalator",
    "StrategyTier",
    "build_maps_directions_url",
    "build_spotify_search_url",
    "compute_screen_signature",
    "compute_target_due_iso",
    "detect_computer_use_pipeline",
    "execute_pipeline",
    "extract_gmail_summary",
    "extract_invoice_facts",
    "extract_maps_route_summary",
    "find_google_consent_ref",
    "find_spotify_search_ref",
    "format_invoice_reminder_summary",
    "maps_fallback_summary",
    "wait_for_screen_settle",
]

# ---------------------------------------------------------------------------
# Type Aliases & Constants
# ---------------------------------------------------------------------------

RefreshFn = Callable[[], Awaitable[Any] | Any]
ExecuteToolFn = Callable[[str, dict[str, Any]], Awaitable[Any] | Any]
OnProgressFn = Callable[["PipelineProgress"], Awaitable[None] | None]
SleepFn = Callable[[float], Awaitable[None]]
ClockFn = Callable[[], float]

PIPELINE_NAMES: frozenset[str] = frozenset(
    {
        "maps_directions",
        "spotify_search_play",
        "gmail_read_last",
        "invoice_read_and_remind",
    }
)

MAX_UTTERANCE_CHARS = 1024
MAX_LOCATION_CHARS = 160
MAX_QUERY_CHARS = 120
MAX_SIGNATURE_ELEMENTS = 60
MAX_SETTLE_POLLS = 200
GMAIL_INBOX_URL = "https://mail.google.com/mail/u/0/#inbox"

_HIGH_SENSITIVITY_PII: frozenset[str] = frozenset({"iban", "ssn", "credit_card"})
_INVOICE_SKIP_PII: frozenset[str] = frozenset({"iban", "ssn", "credit_card", "email", "phone"})

_WHITESPACE_RE = re.compile(r"\s+")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_UNSAFE_URL_SCHEME_RE = re.compile(
    r"(?:javascript|vbscript|data|file|about|ftp|http|https)\s*:|://",
    re.IGNORECASE,
)
_LEADING_WRAPPER_RE = re.compile(
    r"^(?:(?:hey\s+bip|ok(?:ay)?\s+bip|bip)[\s,.:;-]+)*"
    r"(?:(?:please|kindly)[\s,]+)*"
    r"(?:(?:can|could|would|will)\s+you\s+)?"
    r"(?:(?:please|kindly)\s+)?"
    r"(?:go\s+ahead\s+and\s+)?",
    re.IGNORECASE,
)
_TRAILING_PUNCT_RE = re.compile(r"[.!?,\s]+$")
_TRAILING_PLEASE_RE = re.compile(r"(?:[\s,]+(?:please|thanks|thank\s+you))+$", re.IGNORECASE)
_ISO_DATETIME_NO_SEC_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$")

_SENSITIVE_BANK_WORD_RE = re.compile(
    r"\b(?:iban|bic|swift(?:\s+code)?|routing\s+number|account\s+number|password|passcode)\b",
    re.IGNORECASE,
)

# App canonicalization for settle matching and invoice app detection.
_APP_CANONICAL_MAP: dict[str, str] = {
    "notes": "Notes",
    "apple notes": "Notes",
    "preview": "Preview",
    "chrome": "Google Chrome",
    "google chrome": "Google Chrome",
    "safari": "Safari",
    "finder": "Finder",
    "spotify": "Spotify",
    "mail": "Mail",
    "apple mail": "Mail",
    "reminders": "Reminders",
}

# ---------------------------------------------------------------------------
# Internal Text & Snapshot Sanitization Helpers
# ---------------------------------------------------------------------------


def _clean_inline(text: str, *, max_len: int = 240) -> str:
    if not isinstance(text, str):
        return ""
    cleaned = strip_invisible_and_control(text)
    cleaned = _WHITESPACE_RE.sub(" ", cleaned).strip()
    if len(cleaned) > max_len:
        cleaned = cleaned[:max_len].rstrip()
    return cleaned


def _normalize_utterance(utterance: str) -> tuple[str, str]:
    """Return `(case_preserved, lowercase)` with wake and politeness wrappers removed."""
    if not isinstance(utterance, str) or not utterance or len(utterance) > MAX_UTTERANCE_CHARS:
        return "", ""
    cleaned = _clean_inline(utterance, max_len=MAX_UTTERANCE_CHARS)
    if not cleaned:
        return "", ""
    stripped = _LEADING_WRAPPER_RE.sub("", cleaned).strip()
    stripped = _TRAILING_PUNCT_RE.sub("", stripped).strip()
    stripped = _TRAILING_PLEASE_RE.sub("", stripped).strip()
    stripped = _TRAILING_PUNCT_RE.sub("", stripped).strip()
    if not stripped:
        return "", ""
    return stripped, stripped.lower()


def _is_safe_text_line(
    text: str,
    *,
    block_pii: frozenset[str] = frozenset(),
    block_bank_words: bool = False,
) -> bool:
    """Return False for empty, redacted, prompt-injected, or disallowed PII lines."""
    if not isinstance(text, str):
        return False
    cleaned = strip_invisible_and_control(text).strip()
    if not cleaned:
        return False
    if REDACTED_SECURE_FIELD in cleaned or REDACTED_UNTRUSTED_TEXT in cleaned:
        return False
    if detect_prompt_injection(cleaned):
        return False
    if block_bank_words and _SENSITIVE_BANK_WORD_RE.search(cleaned):
        return False
    if block_pii and block_pii.intersection(detect_pii(cleaned)):
        return False
    return True


def _sanitize_page_text_lines(
    page_text: str,
    *,
    block_pii: frozenset[str] = frozenset(),
    block_bank_words: bool = False,
) -> tuple[list[str], int]:
    """Split and sanitize untrusted page text into safe lines plus redacted count."""
    if not isinstance(page_text, str) or not page_text.strip():
        return [], 0
    normalized = page_text.replace("\r\n", "\n").replace("\r", "\n")
    safe: list[str] = []
    skipped = 0
    for raw_line in normalized.split("\n"):
        cleaned = strip_invisible_and_control(raw_line).strip()
        if not cleaned:
            continue
        if not _is_safe_text_line(
            cleaned,
            block_pii=block_pii,
            block_bank_words=block_bank_words,
        ):
            skipped += 1
            continue
        safe.append(cleaned)
    return safe, skipped


def _coerce_snapshot(raw: Any) -> dict[str, Any]:
    """Coerce any snapshot object or mapping into a sanitized normalized dict."""
    if raw is None:
        return {
            "front_app": "",
            "window_title": "",
            "active_url": "",
            "elements": [],
            "page_text": "",
        }

    if isinstance(raw, Mapping):
        front_app = str(raw.get("front_app") or raw.get("active_app") or "")
        window_title = str(raw.get("window_title") or raw.get("title") or "")
        active_url = str(raw.get("active_url") or raw.get("url") or "")
        raw_elements = raw.get("elements")
        if raw_elements is None:
            raw_elements = raw.get("screen_elements") or ()
        raw_page_text = str(raw.get("page_text") or raw.get("ocr_text") or "")
    else:
        front_app = str(getattr(raw, "front_app", "") or getattr(raw, "active_app", "") or "")
        window_title = str(getattr(raw, "window_title", "") or getattr(raw, "title", "") or "")
        active_url = str(getattr(raw, "active_url", "") or getattr(raw, "url", "") or "")
        raw_elements = getattr(raw, "elements", None)
        if raw_elements is None:
            raw_elements = getattr(raw, "screen_elements", ()) or ()
        raw_page_text = str(getattr(raw, "page_text", "") or getattr(raw, "ocr_text", "") or "")

    sanitized_elements, _ = sanitize_screen_elements(raw_elements)
    safe_window_title = (
        _clean_inline(window_title, max_len=240) if _is_safe_text_line(window_title) else ""
    )
    safe_page_lines, _ = _sanitize_page_text_lines(raw_page_text)
    return {
        "front_app": _clean_inline(front_app, max_len=100),
        "window_title": safe_window_title,
        "active_url": _clean_inline(active_url, max_len=512),
        "elements": sanitized_elements,
        "page_text": "\n".join(safe_page_lines),
    }


def _matches_expected_app(front_app: str, expect_app: str) -> bool:
    actual = front_app.strip().lower()
    expected = expect_app.strip().lower()
    if not expected:
        return True
    if not actual:
        return False
    if expected == actual or expected in actual or actual in expected:
        return True
    canon_actual = _APP_CANONICAL_MAP.get(actual, actual).lower()
    canon_expected = _APP_CANONICAL_MAP.get(expected, expected).lower()
    return canon_actual == canon_expected or canon_expected in canon_actual


# ---------------------------------------------------------------------------
# Pillar 1: Adaptive UI/Page Settle & State-Diff Detector
# ---------------------------------------------------------------------------


def compute_screen_signature(
    front_app: str,
    window_title: str,
    active_url: str,
    elements: Sequence[ScreenElement | Mapping[str, Any]] | None,
) -> str:
    """Compute a fast deterministic 16-hex-char fingerprint of sanitized live UI state."""
    sanitized, _ = sanitize_screen_elements(elements or ())
    clean_app = _clean_inline(str(front_app or ""), max_len=100).lower()
    clean_title = (
        _clean_inline(str(window_title or ""), max_len=180)
        if _is_safe_text_line(str(window_title or ""))
        else REDACTED_UNTRUSTED_TEXT
    )
    clean_url = _clean_inline(str(active_url or ""), max_len=400)

    parts: list[str] = [f"app={clean_app}", f"title={clean_title}", f"url={clean_url}"]
    for elem in sanitized[:MAX_SIGNATURE_ELEMENTS]:
        title = REDACTED_SECURE_FIELD if elem.is_secure_field else elem.title
        parts.append(
            f"{elem.ref}|{elem.role.lower()}|{title}|"
            f"{int(elem.focused)}|{int(elem.enabled)}"
        )
    digest = hashlib.sha256("\n".join(parts).encode("utf-8", errors="replace")).hexdigest()
    return digest[:16]


@dataclass(slots=True)
class SettleResult:
    """Structured result returned by `wait_for_screen_settle`."""

    settled: bool
    reason: str
    initial_signature: str
    final_signature: str
    changed: bool
    elapsed_ms: float
    polls: int
    snapshot: dict[str, Any] = field(default_factory=dict)
    matched_hint: str | None = None


def _find_matching_hint(snapshot: Mapping[str, Any], hints: Sequence[str]) -> str | None:
    clean_hints = [h.strip() for h in hints if isinstance(h, str) and h.strip()]
    if not clean_hints:
        return None
    corpus_parts: list[str] = []
    win_title = str(snapshot.get("window_title") or "")
    if _is_safe_text_line(win_title):
        corpus_parts.append(win_title)
    for elem in snapshot.get("elements") or ():
        if isinstance(elem, ScreenElement):
            if not elem.is_secure_field and _is_safe_text_line(elem.title):
                corpus_parts.append(elem.title)
    page_text = str(snapshot.get("page_text") or "")
    if page_text:
        safe_lines, _ = _sanitize_page_text_lines(page_text)
        corpus_parts.extend(safe_lines)
    haystack = "\n".join(corpus_parts).lower()
    if not haystack:
        return None
    for hint in clean_hints:
        if hint.lower() in haystack:
            return hint
    return None


async def wait_for_screen_settle(
    refresh_fn: RefreshFn,
    *,
    initial_sig: str = "",
    expect_app: str | None = None,
    expect_url_contains: str | None = None,
    expect_text_hints: Sequence[str] = (),
    timeout_sec: float = 3.0,
    poll_interval_sec: float = 0.25,
    sleep_fn: SleepFn = asyncio.sleep,
    clock_fn: ClockFn = time.monotonic,
) -> SettleResult:
    """Adaptively poll `refresh_fn` until expected app/URL/hints appear or UI stabilizes.

    Finishes in ~250 ms on fast native apps while waiting cleanly up to `timeout_sec`
    for dynamic web pages such as Google Maps or Gmail.
    """
    bounded_timeout = max(0.0, float(timeout_sec))
    bounded_interval = max(0.01, float(poll_interval_sec))
    start = clock_fn()
    deadline = start + bounded_timeout

    clean_hints = tuple(h.strip() for h in expect_text_hints if isinstance(h, str) and h.strip())
    url_needle = (
        expect_url_contains.strip().lower()
        if isinstance(expect_url_contains, str) and expect_url_contains.strip()
        else None
    )
    app_target = (
        expect_app.strip()
        if isinstance(expect_app, str) and expect_app.strip()
        else None
    )

    polls = 0
    prev_sig = ""
    last_sig = initial_sig
    last_snapshot: dict[str, Any] = _coerce_snapshot(None)
    got_snapshot = False
    had_error = False

    while polls < MAX_SETTLE_POLLS:
        polls += 1
        try:
            raw_snap = refresh_fn()
            if inspect.isawaitable(raw_snap):
                raw_snap = await raw_snap
            snapshot = _coerce_snapshot(raw_snap)
            got_snapshot = True
        except Exception:
            had_error = True
            snapshot = last_snapshot

        if got_snapshot:
            last_snapshot = snapshot
            sig = compute_screen_signature(
                snapshot["front_app"],
                snapshot["window_title"],
                snapshot["active_url"],
                snapshot["elements"],
            )
            last_sig = sig

            app_ok = app_target is None or _matches_expected_app(snapshot["front_app"], app_target)
            url_ok = url_needle is None or (url_needle in snapshot["active_url"].lower())
            matched_hint = _find_matching_hint(snapshot, clean_hints) if clean_hints else None

            if clean_hints:
                if matched_hint is not None and app_ok and url_ok:
                    elapsed_ms = max(0.0, (clock_fn() - start) * 1000.0)
                    return SettleResult(
                        settled=True,
                        reason="hint_matched",
                        initial_signature=initial_sig,
                        final_signature=sig,
                        changed=(bool(initial_sig) and sig != initial_sig) or (not initial_sig),
                        elapsed_ms=elapsed_ms,
                        polls=polls,
                        snapshot=snapshot,
                        matched_hint=matched_hint,
                    )
            elif app_target is not None or url_needle is not None:
                if app_ok and url_ok:
                    elapsed_ms = max(0.0, (clock_fn() - start) * 1000.0)
                    reason = "url_matched" if url_needle is not None else "app_matched"
                    return SettleResult(
                        settled=True,
                        reason=reason,
                        initial_signature=initial_sig,
                        final_signature=sig,
                        changed=(bool(initial_sig) and sig != initial_sig) or (not initial_sig),
                        elapsed_ms=elapsed_ms,
                        polls=polls,
                        snapshot=snapshot,
                    )
            else:
                if initial_sig:
                    if sig != initial_sig and prev_sig == sig:
                        elapsed_ms = max(0.0, (clock_fn() - start) * 1000.0)
                        return SettleResult(
                            settled=True,
                            reason="signature_stabilized",
                            initial_signature=initial_sig,
                            final_signature=sig,
                            changed=True,
                            elapsed_ms=elapsed_ms,
                            polls=polls,
                            snapshot=snapshot,
                        )
                elif polls >= 2 and prev_sig == sig:
                    elapsed_ms = max(0.0, (clock_fn() - start) * 1000.0)
                    return SettleResult(
                        settled=True,
                        reason="signature_stabilized",
                        initial_signature=initial_sig,
                        final_signature=sig,
                        changed=False,
                        elapsed_ms=elapsed_ms,
                        polls=polls,
                        snapshot=snapshot,
                    )
            prev_sig = sig

        remaining = deadline - clock_fn()
        if remaining <= 0.0:
            break
        await sleep_fn(min(bounded_interval, remaining))

    elapsed_ms = max(0.0, (clock_fn() - start) * 1000.0)
    reason = "refresh_error" if (had_error and not got_snapshot) else "timeout"
    changed = bool(initial_sig) and bool(last_sig) and (last_sig != initial_sig)
    return SettleResult(
        settled=False,
        reason=reason,
        initial_signature=initial_sig,
        final_signature=last_sig,
        changed=changed,
        elapsed_ms=elapsed_ms,
        polls=polls,
        snapshot=last_snapshot,
    )


# ---------------------------------------------------------------------------
# Pillar 2: Strategy Escalation Ladder
# ---------------------------------------------------------------------------


class StrategyTier(StrEnum):
    """Ordered computer-use execution tiers from fastest/local to visual cloud."""

    AX_NATIVE = "AX_NATIVE"
    CHROME_CDP = "CHROME_CDP"
    KEYBOARD_SHORTCUT = "KEYBOARD_SHORTCUT"
    VISION_OCR = "VISION_OCR"
    GEMINI_VISION = "GEMINI_VISION"


STRATEGY_LADDER: tuple[StrategyTier, ...] = (
    StrategyTier.AX_NATIVE,
    StrategyTier.CHROME_CDP,
    StrategyTier.KEYBOARD_SHORTCUT,
    StrategyTier.VISION_OCR,
    StrategyTier.GEMINI_VISION,
)


@dataclass(frozen=True, slots=True)
class StrategyDecision:
    """Outcome of recording a step's UI state diff against `StrategyEscalator`."""

    tier: StrategyTier
    escalated: bool
    previous_tier: StrategyTier
    zero_diff_streak: int
    reason: str
    exhausted: bool = False
    skipped_tiers: tuple[StrategyTier, ...] = ()


class StrategyEscalator:
    """Tracks consecutive zero-diff steps and escalates across viable strategy tiers."""

    def __init__(
        self,
        *,
        cdp_attached: bool = False,
        offline: bool = False,
        vision_ocr_available: bool = True,
        zero_diff_threshold: int = 1,
        start_tier: StrategyTier = StrategyTier.AX_NATIVE,
    ) -> None:
        if zero_diff_threshold < 1:
            raise ValueError("zero_diff_threshold must be >= 1")
        self._cdp_attached = bool(cdp_attached)
        self._offline = bool(offline)
        self._vision_ocr_available = bool(vision_ocr_available)
        self._zero_diff_threshold = int(zero_diff_threshold)
        self._start_tier = start_tier
        self._viable_tiers: tuple[StrategyTier, ...] = self._compute_viable_tiers()
        self._index: int = self._resolve_start_index(start_tier)
        self._zero_diff_streak: int = 0
        self._last_signature: str = ""
        self._exhausted: bool = False
        self._history: list[StrategyDecision] = []

    def _compute_viable_tiers(self) -> tuple[StrategyTier, ...]:
        tiers: list[StrategyTier] = []
        for tier in STRATEGY_LADDER:
            if tier == StrategyTier.CHROME_CDP and not self._cdp_attached:
                continue
            if tier == StrategyTier.VISION_OCR and not self._vision_ocr_available:
                continue
            if tier == StrategyTier.GEMINI_VISION and self._offline:
                continue
            tiers.append(tier)
        if not tiers:
            return (StrategyTier.AX_NATIVE,)
        return tuple(tiers)

    def _resolve_start_index(self, tier: StrategyTier) -> int:
        if tier in self._viable_tiers:
            return self._viable_tiers.index(tier)
        start_pos = STRATEGY_LADDER.index(tier)
        for idx, candidate in enumerate(self._viable_tiers):
            if STRATEGY_LADDER.index(candidate) >= start_pos:
                return idx
        return len(self._viable_tiers) - 1

    @property
    def current_tier(self) -> StrategyTier:
        return self._viable_tiers[self._index]

    @property
    def viable_tiers(self) -> tuple[StrategyTier, ...]:
        return self._viable_tiers

    @property
    def zero_diff_streak(self) -> int:
        return self._zero_diff_streak

    @property
    def last_signature(self) -> str:
        return self._last_signature

    @property
    def exhausted(self) -> bool:
        return self._exhausted

    @property
    def history(self) -> tuple[StrategyDecision, ...]:
        return tuple(self._history)

    @property
    def offline(self) -> bool:
        return self._offline

    @property
    def cdp_attached(self) -> bool:
        return self._cdp_attached

    def set_capabilities(
        self,
        *,
        cdp_attached: bool | None = None,
        offline: bool | None = None,
        vision_ocr_available: bool | None = None,
    ) -> None:
        """Update runtime capability flags and keep current tier valid."""
        prev = self.current_tier
        if cdp_attached is not None:
            self._cdp_attached = bool(cdp_attached)
        if offline is not None:
            self._offline = bool(offline)
        if vision_ocr_available is not None:
            self._vision_ocr_available = bool(vision_ocr_available)
        self._viable_tiers = self._compute_viable_tiers()
        self._index = self._resolve_start_index(prev)
        self._exhausted = False

    def reset(self) -> None:
        self._viable_tiers = self._compute_viable_tiers()
        self._index = self._resolve_start_index(self._start_tier)
        self._zero_diff_streak = 0
        self._last_signature = ""
        self._exhausted = False
        self._history.clear()

    def record_step(
        self,
        before_sig: str,
        after_sig: str,
        *,
        step_ok: bool = True,
        error_detail: str = "",
    ) -> StrategyDecision:
        """Record a step's before/after screen signature and escalate if stuck."""
        prev_tier = self.current_tier
        self._last_signature = after_sig

        ui_changed = bool(step_ok) and bool(after_sig) and (before_sig != after_sig)
        if ui_changed:
            self._zero_diff_streak = 0
            decision = StrategyDecision(
                tier=prev_tier,
                escalated=False,
                previous_tier=prev_tier,
                zero_diff_streak=0,
                reason="state_changed",
                exhausted=False,
            )
            self._history.append(decision)
            return decision

        self._zero_diff_streak += 1
        if self._zero_diff_streak < self._zero_diff_threshold:
            decision = StrategyDecision(
                tier=prev_tier,
                escalated=False,
                previous_tier=prev_tier,
                zero_diff_streak=self._zero_diff_streak,
                reason="zero_diff_waiting",
                exhausted=False,
            )
            self._history.append(decision)
            return decision

        if self._index + 1 < len(self._viable_tiers):
            next_tier = self._viable_tiers[self._index + 1]
            prev_pos = STRATEGY_LADDER.index(prev_tier)
            next_pos = STRATEGY_LADDER.index(next_tier)
            skipped = tuple(STRATEGY_LADDER[prev_pos + 1 : next_pos])
            self._index += 1
            streak_before_reset = self._zero_diff_streak
            self._zero_diff_streak = 0
            reason = (
                f"step_error_escalated:{_clean_inline(error_detail, max_len=60)}"
                if (not step_ok and error_detail)
                else ("step_error_escalated" if not step_ok else "zero_diff_escalated")
            )
            decision = StrategyDecision(
                tier=next_tier,
                escalated=True,
                previous_tier=prev_tier,
                zero_diff_streak=streak_before_reset,
                reason=reason,
                exhausted=False,
                skipped_tiers=skipped,
            )
            self._history.append(decision)
            return decision

        self._exhausted = True
        decision = StrategyDecision(
            tier=prev_tier,
            escalated=False,
            previous_tier=prev_tier,
            zero_diff_streak=self._zero_diff_streak,
            reason="ladder_exhausted",
            exhausted=True,
        )
        self._history.append(decision)
        return decision

    def record_snapshots(
        self,
        before_snapshot: Any,
        after_snapshot: Any,
        *,
        step_ok: bool = True,
        error_detail: str = "",
    ) -> StrategyDecision:
        """Compute signatures for two snapshots and delegate to `record_step`."""
        before = _coerce_snapshot(before_snapshot)
        after = _coerce_snapshot(after_snapshot)
        before_sig = compute_screen_signature(
            before["front_app"],
            before["window_title"],
            before["active_url"],
            before["elements"],
        )
        after_sig = compute_screen_signature(
            after["front_app"],
            after["window_title"],
            after["active_url"],
            after["elements"],
        )
        return self.record_step(
            before_sig,
            after_sig,
            step_ok=step_ok,
            error_detail=error_detail,
        )


# ---------------------------------------------------------------------------
# Pillar 4 (Data Models): Progress Captions & Validated Pipeline Specs
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class PipelineProgress:
    """Live step-by-step progress caption for the Mascot speech bubble."""

    pipeline_name: str
    step_index: int
    total_steps: int
    caption: str
    tier: StrategyTier = StrategyTier.AX_NATIVE
    status: str = "running"

    def to_dict(self) -> dict[str, Any]:
        return {
            "pipeline_name": self.pipeline_name,
            "step_index": self.step_index,
            "total_steps": self.total_steps,
            "caption": self.caption,
            "tier": str(self.tier),
            "status": self.status,
        }


@dataclass(frozen=True, slots=True)
class PipelineStep:
    """Validated tool step inside an autonomous multi-step computer-use pipeline."""

    tool: str
    args: dict[str, Any] = field(default_factory=dict)
    caption: str = ""
    expect_app: str | None = None
    expect_url_contains: str | None = None
    expect_text_hints: tuple[str, ...] = ()
    settle_timeout_sec: float = 2.0
    optional: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.tool, str) or self.tool not in TOOL_NAMES:
            raise ValueError(f"Pipeline step tool {self.tool!r} is not in frozen TOOL_NAMES")
        if not isinstance(self.args, Mapping):
            raise TypeError(f"Pipeline step args for {self.tool!r} must be a mapping")
        copied_args = dict(self.args)
        validation = validate_tool_call(self.tool, copied_args)
        if not validation.ok:
            raise ValueError(
                f"Pipeline step {self.tool!r} failed security validation: {validation.reason}"
            )
        object.__setattr__(self, "args", copied_args)
        object.__setattr__(self, "caption", _clean_inline(self.caption, max_len=140))
        object.__setattr__(
            self,
            "expect_text_hints",
            tuple(str(h).strip() for h in self.expect_text_hints if str(h).strip()),
        )
        object.__setattr__(self, "settle_timeout_sec", max(0.0, float(self.settle_timeout_sec)))

    def as_tool_call(self) -> dict[str, Any]:
        return {"tool": self.tool, "args": dict(self.args)}


@dataclass(frozen=True, slots=True)
class PipelineSpec:
    """Detected autonomous computer-use pipeline plan ready for execution."""

    name: str
    utterance: str
    steps: tuple[PipelineStep, ...]
    progress_captions: tuple[str, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)
    fallback_summary: str = ""

    def __post_init__(self) -> None:
        if self.name not in PIPELINE_NAMES:
            raise ValueError(f"Unknown pipeline name {self.name!r}")
        if not self.steps:
            raise ValueError(f"Pipeline {self.name!r} must contain at least one validated step")
        object.__setattr__(self, "steps", tuple(self.steps))
        object.__setattr__(
            self,
            "progress_captions",
            tuple(_clean_inline(c, max_len=140) for c in self.progress_captions if str(c).strip()),
        )
        object.__setattr__(self, "metadata", dict(self.metadata))

    def as_tool_calls(self) -> list[dict[str, Any]]:
        return [step.as_tool_call() for step in self.steps]


@dataclass(slots=True)
class PipelineRunResult:
    """Structured result from end-to-end execution of a `PipelineSpec`."""

    pipeline_name: str
    status: str
    spoken_summary: str
    executed_steps: list[dict[str, Any]] = field(default_factory=list)
    progress_events: list[PipelineProgress] = field(default_factory=list)
    settle_results: list[SettleResult] = field(default_factory=list)
    final_tier: StrategyTier = StrategyTier.AX_NATIVE
    escalations: list[StrategyDecision] = field(default_factory=list)
    extracted_data: dict[str, Any] = field(default_factory=dict)
    elapsed_ms: float = 0.0


# ---------------------------------------------------------------------------
# Pipeline 1: Google Maps Directions (`maps_directions`)
# ---------------------------------------------------------------------------


def _validate_maps_place(raw: str, *, field_name: str) -> str:
    if not isinstance(raw, str):
        raise ValueError(f"Invalid {field_name}: must be string")
    if _CONTROL_CHARS_RE.search(raw):
        raise ValueError(f"Rejected control characters in Maps {field_name}")
    cleaned = _clean_inline(raw, max_len=MAX_LOCATION_CHARS)
    if not cleaned:
        raise ValueError(f"Empty Maps {field_name}")
    if _UNSAFE_URL_SCHEME_RE.search(cleaned):
        raise ValueError(f"Rejected URL/scheme injection in Maps {field_name}: {cleaned!r}")
    if ".." in cleaned or "/" in cleaned or "\\" in cleaned:
        raise ValueError(f"Rejected path-injection character in Maps {field_name}: {cleaned!r}")
    if detect_prompt_injection(cleaned):
        raise ValueError(f"Rejected prompt injection in Maps {field_name}")
    return cleaned


def build_maps_directions_url(destination: str, origin: str = "") -> str:
    """Build a strictly RFC 3986 percent-encoded Google Maps directions URL."""
    clean_dest = _validate_maps_place(destination, field_name="destination")
    enc_dest = quote(clean_dest, safe="")
    if isinstance(origin, str) and origin.strip():
        clean_origin = _validate_maps_place(origin, field_name="origin")
        enc_origin = quote(clean_origin, safe="")
        url = f"https://www.google.com/maps/dir/{enc_origin}/{enc_dest}"
    else:
        url = f"https://www.google.com/maps/dir//{enc_dest}"

    parsed = urlparse(url)
    if (
        parsed.scheme != "https"
        or parsed.netloc != "www.google.com"
        or not parsed.path.startswith("/maps/dir/")
    ):
        raise ValueError("Generated Maps URL failed host/path verification")
    validation = validate_tool_call("open_url", {"url": url})
    if not validation.ok:
        raise ValueError(f"Generated Maps URL failed tool validation: {validation.reason}")
    return url


def maps_fallback_summary(destination: str, origin: str = "") -> str:
    """Honest fallback when Maps route metrics are still loading or behind consent."""
    clean_dest = _clean_inline(destination, max_len=80) or "your destination"
    clean_origin = _clean_inline(origin, max_len=80)
    if clean_origin:
        return (
            f"I opened Google Maps directions from {clean_origin} "
            f"to {clean_dest} in your browser."
        )
    return f"I opened Google Maps directions to {clean_dest} in your browser."


_MAPS_DURATION_RE = re.compile(
    r"\b(?:"
    r"\d{1,2}\s*(?:hr|hrs|hour|hours|h|std\.?)\s+\d{1,2}\s*(?:min\.?|mins|minute|minutes|m)(?!\w)"
    r"|\d{1,2}\s*(?:hr|hrs|hour|hours|std\.?)(?!\w)"
    r"|\d{1,3}\s*(?:min\.?|mins|minute|minutes)(?!\w)"
    r")",
    re.IGNORECASE,
)
_MAPS_DISTANCE_RE = re.compile(
    r"\b\d{1,4}(?:[.,]\d{1,3})?\s*(?:km|mi|miles?|m)\b",
    re.IGNORECASE,
)
_MAPS_VIA_RE = re.compile(
    r"\bvia\s+([A-Z0-9ÄÖÜß][A-Za-z0-9ÄÖÜäöüß .\-/]{0,36}?)"
    r"(?=(?:\s*[·•,|()]|\s+\d|\s+(?:fastest|shortest|usual|tolls|ferry|traffic)\b|[.;!?]|$))",
    re.IGNORECASE,
)
_MAPS_CONSENT_RE = re.compile(
    r"\b(?:before\s+you\s+continue(?:\s+to\s+google)?|bevor\s+sie\s+zu\s+google(?:\s+weitergehen)?|"
    r"accept\s+all|reject\s+all|alle\s+akzeptieren|alle\s+ablehnen|zustimmen|"
    r"we\s+use\s+cookies|privacy\s+and\s+terms)\b",
    re.IGNORECASE,
)
_GOOGLE_CONSENT_BUTTON_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^(?:alle\s+akzeptieren|accept\s+all)$", re.IGNORECASE),
    re.compile(r"^(?:alle\s+ablehnen|reject\s+all)$", re.IGNORECASE),
    re.compile(r"^(?:i\s+agree|zustimmen)$", re.IGNORECASE),
    re.compile(
        r"\b(?:alle\s+akzeptieren|accept\s+all|alle\s+ablehnen|reject\s+all|i\s+agree|zustimmen)\b",
        re.IGNORECASE,
    ),
)
_CLICKABLE_CONSENT_ROLES: frozenset[str] = frozenset(
    {
        "axbutton",
        "button",
        "axlink",
        "link",
        "submit",
    }
)


def _is_google_consent_snapshot(snapshot: Mapping[str, Any]) -> bool:
    """Return True when a live browser snapshot is stuck on Google's EU consent wall."""
    active_url = str(snapshot.get("active_url") or "").lower()
    if "consent.google." in active_url:
        return True

    window_title = str(snapshot.get("window_title") or "").lower()
    page_text = str(snapshot.get("page_text") or "").lower()
    for text in (window_title, page_text):
        if (
            "consent.google.com" in text
            or "bevor sie zu google" in text
            or "before you continue" in text
        ):
            return True

    for elem in snapshot.get("elements") or ():
        title = (
            elem.title
            if isinstance(elem, ScreenElement)
            else str(elem.get("title") or "") if isinstance(elem, Mapping) else ""
        ).lower()
        if "bevor sie zu google" in title or "before you continue" in title:
            return True
    return False


def find_google_consent_ref(
    elements: Sequence[ScreenElement | Mapping[str, Any]],
) -> str | None:
    """Locate a clickable EU Google consent button ref (`eN`) in sanitized live elements."""
    sanitized, _ = sanitize_screen_elements(elements or ())
    best_ref: str | None = None
    best_score = -1

    for elem in sanitized:
        if elem.is_secure_field or not elem.enabled:
            continue
        if not elem.ref or not re.fullmatch(r"e[1-9][0-9]*", elem.ref):
            continue
        if not elem.title or not _is_safe_text_line(elem.title):
            continue

        title = _clean_inline(elem.title, max_len=120)
        matched_rank: int | None = None
        for rank, pat in enumerate(_GOOGLE_CONSENT_BUTTON_PATTERNS):
            if pat.search(title):
                matched_rank = rank
                break
        if matched_rank is None:
            continue

        role_low = elem.role.lower()
        score = (10 - matched_rank * 2) + (3 if role_low in _CLICKABLE_CONSENT_ROLES else 0)
        if score > best_score:
            best_score = score
            best_ref = elem.ref

    return best_ref


def _normalize_duration_label(raw: str) -> str:
    compact = _WHITESPACE_RE.sub(" ", raw.strip())
    compact = re.sub(r"\b(?:std\.?|hours?|hrs|h)(?!\w)", "hr", compact, flags=re.IGNORECASE)
    compact = re.sub(r"\b(?:minutes?|mins|min\.?)(?!\w)", "min", compact, flags=re.IGNORECASE)
    return compact


def extract_maps_route_summary(
    elements: Sequence[ScreenElement | Mapping[str, Any]],
    page_text: str = "",
    destination: str = "",
    origin: str = "",
) -> str | None:
    """Extract a crisp spoken summary of the best Google Maps route from sanitized UI text."""
    sanitized, _ = sanitize_screen_elements(elements or ())
    candidate_lines: list[str] = []
    for elem in sanitized:
        if elem.is_secure_field:
            continue
        if _is_safe_text_line(elem.title, block_pii=_HIGH_SENSITIVITY_PII):
            candidate_lines.append(elem.title)
    page_lines, _ = _sanitize_page_text_lines(page_text, block_pii=_HIGH_SENSITIVITY_PII)
    candidate_lines.extend(page_lines)

    if not candidate_lines:
        return None

    # Ignore pure Google consent wall with no route metrics.
    duration: str | None = None
    distance: str | None = None
    via_hint: str | None = None

    for line in candidate_lines:
        if _MAPS_CONSENT_RE.search(line):
            continue
        if duration is None:
            m_dur = _MAPS_DURATION_RE.search(line)
            if m_dur:
                duration = _normalize_duration_label(m_dur.group(0))
        if distance is None:
            m_dist = _MAPS_DISTANCE_RE.search(line)
            if m_dist:
                # Avoid matching single-letter 'm' from durations like '10 m' when 'min' exists.
                dist_str = _WHITESPACE_RE.sub(" ", m_dist.group(0).strip())
                if not re.fullmatch(r"\d+\s*m", dist_str, re.IGNORECASE) or int(
                    re.match(r"\d+", dist_str).group(0)  # type: ignore[union-attr]
                ) >= 50:
                    distance = dist_str
        if via_hint is None:
            m_via = _MAPS_VIA_RE.search(line)
            if m_via:
                via_clean = m_via.group(1).strip(" .,:;-")
                if via_clean and _is_safe_text_line(via_clean, block_pii=_HIGH_SENSITIVITY_PII):
                    via_hint = f"via {via_clean}"

    if not duration:
        return None

    clean_dest = _clean_inline(destination, max_len=80)
    clean_origin = _clean_inline(origin, max_len=80)
    if clean_origin and clean_dest:
        prefix = f"I opened Google Maps from {clean_origin} to {clean_dest}."
    elif clean_dest:
        prefix = f"I opened Google Maps to {clean_dest}."
    else:
        prefix = "I opened Google Maps."

    if duration and distance:
        detail = f"Best route is {duration} ({distance})"
    elif duration:
        detail = f"Best route is {duration}"
    else:
        detail = f"Best route is {distance}"

    if via_hint:
        detail = f"{detail} {via_hint}"
    return f"{prefix} {detail}."


# Maps intent regexes
_MAPS_SUFFIX_RE = re.compile(
    r"(?:\s+(?:on|in|with|using|via)\s+(?:google\s+)?maps)?$",
    re.IGNORECASE,
)
_MAPS_ROUTE_FROM_TO_RE = re.compile(
    r"^(?:(?:find|show(?:\s+me)?|get|give\s+me|open|plan)\s+(?:the\s+|a\s+)?)?"
    r"(?:route|directions?|way|drive|trip)\s+from\s+(?P<origin>.+?)\s+to\s+(?P<dest>.+?)$",
    re.IGNORECASE,
)
_MAPS_DIRECTIONS_TO_RE = re.compile(
    r"^(?:"
    r"(?:find|show(?:\s+me)?|get|give\s+me|open|check)\s+(?:the\s+)?"
    r"(?:way|directions?|route|best\s+route)\s+to\s+"
    r"|directions?\s+to\s+"
    r"|route\s+to\s+"
    r"|how\s+(?:do\s+i|can\s+i|to)\s+get\s+to\s+"
    r"|navigate(?:\s+me)?\s+to\s+"
    r")(?P<dest>.+?)$",
    re.IGNORECASE,
)
_MAPS_OPEN_AND_FIND_RE = re.compile(
    r"^(?:open|launch)\s+(?:google\s+)?maps(?:[\s,]+and|\s*,)\s+"
    r"(?:(?:find|show(?:\s+me)?|get)\s+(?:the\s+)?)?"
    r"(?:(?:way|directions?|route)\s+(?:from\s+(?P<origin>.+?)\s+)?to\s+|navigate\s+to\s+)"
    r"(?P<dest>.+?)$",
    re.IGNORECASE,
)


def _strip_maps_suffix(raw: str) -> str:
    return _MAPS_SUFFIX_RE.sub("", raw.strip()).strip(" ,.!?")


def _detect_maps_pipeline(
    clean_case: str,
    *,
    preferences: Mapping[str, str] | None = None,
) -> PipelineSpec | None:
    origin = ""
    dest = ""

    m_open = _MAPS_OPEN_AND_FIND_RE.match(clean_case)
    if m_open:
        origin = (m_open.group("origin") or "").strip()
        dest = _strip_maps_suffix(m_open.group("dest") or "")
    else:
        m_from_to = _MAPS_ROUTE_FROM_TO_RE.match(clean_case)
        if m_from_to:
            origin = m_from_to.group("origin").strip(" ,.!?")
            dest = _strip_maps_suffix(m_from_to.group("dest"))
        else:
            m_to = _MAPS_DIRECTIONS_TO_RE.match(clean_case)
            if m_to:
                dest = _strip_maps_suffix(m_to.group("dest"))

    if not dest:
        return None

    if not origin and preferences:
        pref_city = str(preferences.get("home_city", "")).strip()
        if pref_city and pref_city.lower() != dest.lower():
            origin = pref_city

    # Validate & build URL (rejects URL/control/path injection cleanly).
    try:
        maps_url = build_maps_directions_url(dest, origin)
    except ValueError:
        return None

    hints = ("min", "hr", "km", "mile", dest.lower())
    open_caption = "Opening Google Maps…"
    load_caption = f"Loading routes to {dest}…"
    read_caption = "Reading route summary…"
    step = PipelineStep(
        tool="open_url",
        args={"url": maps_url},
        caption=open_caption,
        expect_url_contains="google.com/maps",
        expect_text_hints=hints,
        settle_timeout_sec=3.5,
    )
    return PipelineSpec(
        name="maps_directions",
        utterance=clean_case,
        steps=(step,),
        progress_captions=(open_caption, load_caption, read_caption),
        metadata={
            "destination": dest,
            "origin": origin,
            "url": maps_url,
            "settle_timeout_sec": 3.5,
            "expect_text_hints": list(hints),
        },
        fallback_summary=maps_fallback_summary(dest, origin),
    )


# ---------------------------------------------------------------------------
# Pipeline 2: Spotify Specific Search & Play (`spotify_search_play`)
# ---------------------------------------------------------------------------

SPOTIFY_PLAY_SIGNATURE_LINE = "Too damn easy!"

_SPOTIFY_FORBIDDEN_RE = re.compile(
    r"\b(?:pause|stop|skip|next|previous|quit|close|mute|apple\s+music)\b",
    re.IGNORECASE,
)
_SPOTIFY_GENERIC_QUERY_WORDS: frozenset[str] = frozenset(
    {
        "",
        "music",
        "some music",
        "my music",
        "a song",
        "song",
        "songs",
        "something",
        "anything",
        "it",
        "playback",
        "audio",
        "tracks",
        "track",
        "spotify",
        "my spotify",
        "resume",
        "resume music",
    }
)
_SPOTIFY_OPEN_AND_PLAY_RE = re.compile(
    r"^(?:open|launch|start)\s+spotify(?:[\s,]+and\s+|\s*,\s*|\s+)"
    r"(?:play|put\s+on|start\s+playing|search(?:\s+for)?\s+and\s+play)\s+"
    r"(?P<query>.+?)$",
    re.IGNORECASE,
)
_SPOTIFY_PLAY_ON_RE = re.compile(
    r"^(?:play|put\s+on|start\s+playing)\s+(?P<query>.+?)\s+(?:on|in)\s+spotify$",
    re.IGNORECASE,
)
# Spoken nicknames Spotify's search does not resolve to the song itself (29.11 demo: "play rickroll").
_SPOTIFY_QUERY_ALIASES_RE = re.compile(
    r"^(?:a\s+|the\s+)?rick[\s-]*?(?:roll|role|rolled|rolling)(?:\s+song)?$", re.IGNORECASE
)
_SPOTIFY_RICKROLL_QUERY = "Never Gonna Give You Up Rick Astley"
_SPOTIFY_LEADING_FILLER_RE = re.compile(
    r"^(?:some|the\s+song|the\s+track|the\s+album|the\s+playlist|a\s+little)\s+",
    re.IGNORECASE,
)


def build_spotify_search_url(query: str) -> str:
    """Build a strictly RFC 3986 percent-encoded Spotify Web search URL."""
    if not isinstance(query, str) or _CONTROL_CHARS_RE.search(query):
        raise ValueError("Invalid Spotify search query")
    cleaned = _clean_inline(query, max_len=MAX_QUERY_CHARS)
    if not cleaned or _UNSAFE_URL_SCHEME_RE.search(cleaned) or detect_prompt_injection(cleaned):
        raise ValueError(f"Unsafe Spotify search query: {query!r}")
    url = f"https://open.spotify.com/search/{quote(cleaned, safe='')}"
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.netloc != "open.spotify.com":
        raise ValueError("Generated Spotify URL failed host/scheme verification")
    validation = validate_tool_call("open_url", {"url": url})
    if not validation.ok:
        raise ValueError(f"Generated Spotify URL failed tool validation: {validation.reason}")
    return url


_SPOTIFY_TEXT_ROLES: frozenset[str] = frozenset(
    {
        "axtextfield",
        "axsearchfield",
        "axcombobox",
        "textbox",
        "searchbox",
        "combobox",
        "input",
    }
)
_SPOTIFY_SEARCH_LABEL_RE = re.compile(
    r"\b(?:search|what\s+do\s+you\s+want\s+to\s+play|quick\s+search|find\s+in\s+spotify)\b",
    re.IGNORECASE,
)


def find_spotify_search_ref(
    elements: Sequence[ScreenElement | Mapping[str, Any]],
) -> str | None:
    """Locate the active Spotify search box ref (`eN`) in sanitized live AX elements."""
    sanitized, _ = sanitize_screen_elements(elements or ())
    best_ref: str | None = None
    best_score = -1

    for elem in sanitized:
        if elem.is_secure_field or not elem.enabled:
            continue
        if not elem.ref or not re.fullmatch(r"e[1-9][0-9]*", elem.ref):
            continue
        if not _is_safe_text_line(elem.title) and elem.title != "":
            continue
        role_low = elem.role.lower()
        is_text_role = role_low in _SPOTIFY_TEXT_ROLES
        label_matches = bool(_SPOTIFY_SEARCH_LABEL_RE.search(elem.title))
        if not is_text_role and not label_matches:
            continue
        score = 0
        if is_text_role:
            score += 2
        if label_matches:
            score += 3
        if elem.focused:
            score += 4
        if score > best_score:
            best_score = score
            best_ref = elem.ref
    return best_ref


def _el_field(el: Any, key: str) -> str:
    if isinstance(el, Mapping):
        return str(el.get(key) or "")
    return str(getattr(el, key, "") or "")


def _norm_words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower().replace("'", ""))


def _spotify_title_matches(words: list[str], q: list[str]) -> bool:
    """A result titled like the query: the title starts with the query, or the title sits inside the query and
    covers at least half of it (29.11: "AC DC Back in Black" -> the top result is titled "Back In Black")."""
    if words[: len(q)] == q and len(words) <= len(q) + 6:
        return True
    n = len(words)
    if n * 2 < len(q):
        return False
    return any(q[i : i + n] == words for i in range(len(q) - n + 1))


def find_spotify_top_result_play_ref(elements: Sequence[Any], query: str) -> str | None:
    """Ref of the Play button that belongs to the first search result titled like `query`.

    Spotify's AX order puts a result's row or link first and its own "Play" button right after it.
    """
    q = _norm_words(query)
    if not q:
        return None
    items = list(elements or ())
    for i, el in enumerate(items):
        role = _el_field(el, "role").lower()
        if not any(r in role for r in ("row", "link", "cell", "button", "statictext", "heading")):
            continue
        title = " ".join(_el_field(el, k) for k in ("title", "label", "description")).strip()
        words = _norm_words(title)
        if not words or not _spotify_title_matches(words, q):
            continue
        for nxt in items[i + 1 : i + 9]:
            n_role = _el_field(nxt, "role").lower()
            n_title = " ".join(_el_field(nxt, k) for k in ("title", "label")).strip().lower()
            if "button" in n_role and (n_title == "play" or n_title.startswith(f"play {q[0]}")):
                ref = _el_field(nxt, "ref")
                if re.fullmatch(r"e[1-9][0-9]*", ref):
                    return ref
    return None


def _detect_spotify_search_pipeline(clean_case: str) -> PipelineSpec | None:
    if _SPOTIFY_FORBIDDEN_RE.search(clean_case):
        return None

    raw_query = ""
    m_open = _SPOTIFY_OPEN_AND_PLAY_RE.match(clean_case)
    if m_open:
        raw_query = m_open.group("query")
    else:
        m_play = _SPOTIFY_PLAY_ON_RE.match(clean_case)
        if m_play:
            raw_query = m_play.group("query")
        else:
            return None

    query = _clean_inline(raw_query, max_len=MAX_QUERY_CHARS).strip(" \"'.,!?")
    if query.lower() in _SPOTIFY_GENERIC_QUERY_WORDS:
        return None
    stripped_filler = _SPOTIFY_LEADING_FILLER_RE.sub("", query).strip()
    if stripped_filler.lower() in _SPOTIFY_GENERIC_QUERY_WORDS:
        return None
    query = stripped_filler or query
    if _SPOTIFY_QUERY_ALIASES_RE.match(query):
        query = _SPOTIFY_RICKROLL_QUERY
    if not query or len(query) < 2:
        return None

    try:
        web_search_url = build_spotify_search_url(query)
    except ValueError:
        return None

    cap_open = "Opening Spotify…"
    cap_search = f"Searching Spotify for {query}…"
    cap_play = f"Playing {query} on Spotify…"

    steps = (
        PipelineStep(
            tool="open_app",
            args={"app": "Spotify"},
            caption=cap_open,
            expect_app="Spotify",
            settle_timeout_sec=2.0,
        ),
        PipelineStep(
            tool="press_keys",
            args={"keys": "cmd+l"},
            caption=cap_search,
            expect_app="Spotify",
            settle_timeout_sec=1.0,
        ),
        PipelineStep(
            tool="media_control",
            args={"action": "play"},
            caption=cap_play,
            expect_app="Spotify",
            settle_timeout_sec=0.5,
        ),
    )
    return PipelineSpec(
        name="spotify_search_play",
        utterance=clean_case,
        steps=steps,
        progress_captions=(cap_open, cap_search, cap_play),
        metadata={
            "search_query": query,
            "spotify_web_search_url": web_search_url,
            "dynamic_type_after_step": 2,
            "never_apple_music": True,
        },
        fallback_summary=f"I opened Spotify and started playback for {query}.",
    )


# ---------------------------------------------------------------------------
# Pipeline 3: Gmail Inbox Read (`gmail_read_last`)
# ---------------------------------------------------------------------------

_APPLE_MAIL_GUARD_RE = re.compile(
    r"\b(?:apple\s+mail|mail\s+app|(?:in|on|via|using)\s+mail)\b",
    re.IGNORECASE,
)
_GMAIL_COMPOSE_SEND_GUARD_RE = re.compile(
    r"\b(?:compose|send|reply|forward|draft|delete|archive|"
    r"write\s+(?:an?\s+|a\s+new\s+)?(?:e-?mail|mail|message))\b",
    re.IGNORECASE,
)
_GMAIL_READ_LAST_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"^(?:open|launch|go\s+to|check|show(?:\s+me)?|pull\s+up|bring\s+up|switch\s+to)\s+"
        r"(?:my\s+)?gmail(?:\s+inbox)?"
        r"(?:\s+(?:in|on)\s+(?:google\s+)?chrome)?"
        r"(?:[\s,]+(?:and(?:\s+then)?|then)|\s*,)\s+"
        r"(?:read(?:\s+me)?|check|show(?:\s+me)?|summarize|tell\s+me(?:\s+about)?|see|get)\s+"
        r"(?:my\s+|the\s+)?(?:last|latest|newest|most\s+recent|recent|top|first|unread)\s+"
        r"(?:e-?mails?|mails?|messages?|gmail)"
        r"(?:\s+(?:to\s+me|for\s+me|in\s+(?:google\s+)?chrome))?$",
        re.IGNORECASE,
    ),
    re.compile(
        r"^(?:read(?:\s+me)?|check|show(?:\s+me)?|summarize|tell\s+me(?:\s+about)?|"
        r"what(?:'s|\s+is))\s+"
        r"(?:my\s+|the\s+)?(?:last|latest|newest|most\s+recent|recent|top|first|unread)\s+"
        r"(?:(?:e-?mails?|mails?|messages?)\s+(?:in|on|from)\s+(?:my\s+)?gmail(?:\s+inbox)?|"
        r"gmail(?:\s+(?:e-?mails?|mails?|messages?))?)"
        r"(?:\s+(?:to\s+me|for\s+me|in\s+(?:google\s+)?chrome))?$",
        re.IGNORECASE,
    ),
    re.compile(
        r"^(?:open|check|look\s+in|search)\s+(?:my\s+)?gmail(?:\s+inbox)?\s+for\s+"
        r"(?:my\s+|the\s+)?(?:last|latest|newest|most\s+recent|recent|top|first|unread)\s+"
        r"(?:e-?mails?|mails?|messages?)$",
        re.IGNORECASE,
    ),
)

_GMAIL_CHROME_EXACT: frozenset[str] = frozenset(
    {
        "compose",
        "inbox",
        "starred",
        "snoozed",
        "sent",
        "drafts",
        "primary",
        "promotions",
        "social",
        "updates",
        "forums",
        "search mail",
        "search in mail",
        "search",
        "more",
        "less",
        "settings",
        "quick settings",
        "support",
        "help",
        "google apps",
        "google account",
        "gmail",
        "mail",
        "chat",
        "chats",
        "spaces",
        "meet",
        "new meeting",
        "join a meeting",
        "categories",
        "labels",
        "all mail",
        "spam",
        "trash",
        "bin",
        "scheduled",
        "important",
        "select",
        "select all",
        "refresh",
        "skip to content",
        "main menu",
        "active",
        "status",
        "storage",
        "terms",
        "privacy",
        "program policies",
        "manage",
        "account",
        "unread",
        "read",
        "delete",
        "archive",
        "mark as read",
        "mark as unread",
        "snooze",
        "add to tasks",
        "move to",
        "sign in",
        "back",
        "forward",
        "reload",
        "newer",
        "older",
        "not starred",
        "star",
        "unstar",
        "calendar",
        "keep",
        "tasks",
        "contacts",
        "get add-ons",
        "show side panel",
        "hide side panel",
    }
)

_GMAIL_CHROME_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"^(?:inbox|starred|snoozed|sent|drafts|spam|trash|all\s+mail|promotions|social|updates)\s+\d+$",
        re.IGNORECASE,
    ),
    re.compile(r"^\d[\d,]*\s*[–-]\s*\d[\d,]*\s+of\s+[\d,]+$", re.IGNORECASE),
    re.compile(r"^\d{1,2}:\d{2}\s*(?:am|pm)?$", re.IGNORECASE),
    re.compile(r"^(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\s+\d{1,2}$", re.IGNORECASE),
    re.compile(r"^\d+(?:\.\d+)?\s*(?:gb|mb)\s+of\s+\d+\s*(?:gb|tb)\s+used$", re.IGNORECASE),
    re.compile(r"^google\s+account[:\s].*$", re.IGNORECASE),
    re.compile(r"^(?:show\s+search\s+options|advanced\s+search|clear\s+search)$", re.IGNORECASE),
    re.compile(r"^https?://", re.IGNORECASE),
    re.compile(r"^[\d\s.,:/-]+$"),
)

_GMAIL_LEADING_STATUS_RE = re.compile(
    r"^(?:(?:unread|read|starred|important|has\s+attachment|attachment)[\s,:-]+)+",
    re.IGNORECASE,
)
_GMAIL_TRAILING_TIME_RE = re.compile(
    r"[\s,·•|-]+(?:\d{1,2}:\d{2}\s*(?:am|pm)?|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\s+\d{1,2})$",
    re.IGNORECASE,
)


def _is_gmail_chrome(text: str) -> bool:
    low = text.strip().lower()
    if not low or len(low) < 2:
        return True
    if low in _GMAIL_CHROME_EXACT:
        return True
    return any(pat.match(low) for pat in _GMAIL_CHROME_PATTERNS)


def _clip_clean(text: str, max_len: int = 96) -> str:
    cleaned = _clean_inline(text, max_len=max_len)
    return cleaned.rstrip(" .,:;-")


def _parse_single_gmail_row(row: str) -> tuple[str, str, str] | None:
    """Parse a combined Gmail row string into `(sender, subject, snippet)` if structured."""
    stripped = _GMAIL_LEADING_STATUS_RE.sub("", row.strip())
    stripped = _GMAIL_TRAILING_TIME_RE.sub("", stripped).strip(" ,.-|")
    if not stripped or _is_gmail_chrome(stripped):
        return None

    for sep in (" — ", " – ", " - ", " | "):
        if sep in stripped:
            parts = [
                p.strip()
                for p in stripped.split(sep)
                if p.strip() and not _is_gmail_chrome(p)
            ]
            if len(parts) >= 3:
                return parts[0], parts[1], " ".join(parts[2:])
            if len(parts) == 2:
                return parts[0], parts[1], ""

    if ", " in stripped:
        parts = [p.strip() for p in stripped.split(", ") if p.strip() and not _is_gmail_chrome(p)]
        if len(parts) >= 3:
            return parts[0], parts[1], ", ".join(parts[2:])
        if len(parts) == 2 and len(parts[0]) <= 40:
            return parts[0], parts[1], ""

    return None


def extract_gmail_summary(
    elements: Sequence[ScreenElement | Mapping[str, Any]],
    page_text: str = "",
) -> str | None:
    """Strip Gmail UI chrome and summarize the top real email (sender + subject + snippet)."""
    sanitized, _ = sanitize_screen_elements(elements or ())
    candidates: list[str] = []
    seen_lower: set[str] = set()

    def _add_candidate(raw: str) -> None:
        cleaned = _clean_inline(raw, max_len=240)
        if not cleaned or len(cleaned) < 3 or not any(ch.isalpha() for ch in cleaned):
            return
        if not _is_safe_text_line(cleaned, block_pii=_HIGH_SENSITIVITY_PII, block_bank_words=True):
            return
        if _is_gmail_chrome(cleaned):
            return
        low = cleaned.lower()
        if low in seen_lower:
            return
        seen_lower.add(low)
        candidates.append(cleaned)

    for elem in sanitized:
        if elem.is_secure_field:
            continue
        _add_candidate(elem.title)

    page_lines, _ = _sanitize_page_text_lines(
        page_text,
        block_pii=_HIGH_SENSITIVITY_PII,
        block_bank_words=True,
    )
    for line in page_lines:
        _add_candidate(line)

    if not candidates:
        return None

    # Pass 1: Combined Gmail row element (sender - subject - snippet or comma-delimited ARIA row).
    for item in candidates:
        parsed = _parse_single_gmail_row(item)
        if parsed is not None:
            sender, subject, snippet = parsed
            sender_c = _clip_clean(sender, 48)
            subject_c = _clip_clean(subject, 80)
            snippet_c = _clip_clean(snippet, 110)
            if sender_c and subject_c and snippet_c:
                return f'Your latest email is from {sender_c}, subject "{subject_c}": {snippet_c}.'
            if sender_c and subject_c:
                return f'Your latest email is from {sender_c}, subject "{subject_c}".'

    # Pass 2: Adjacent elements representing sender -> subject -> optional snippet.
    if len(candidates) >= 2 and len(candidates[0]) <= 48:
        sender_c = _clip_clean(candidates[0], 48)
        subject_c = _clip_clean(candidates[1], 80)
        snippet_c = _clip_clean(candidates[2], 110) if len(candidates) >= 3 else ""
        if snippet_c:
            return f'Your latest email is from {sender_c}, subject "{subject_c}": {snippet_c}.'
        return f'Your latest email is from {sender_c}, subject "{subject_c}".'

    # Pass 3: Single substantive email line.
    return f"Your latest email says: {_clip_clean(candidates[0], 140)}."


def _detect_gmail_read_last_pipeline(clean_case: str) -> PipelineSpec | None:
    if (
        "@" in clean_case
        or _APPLE_MAIL_GUARD_RE.search(clean_case)
        or _GMAIL_COMPOSE_SEND_GUARD_RE.search(clean_case)
    ):
        return None
    if not any(pat.match(clean_case) for pat in _GMAIL_READ_LAST_PATTERNS):
        return None

    cap_open = "Opening Gmail inbox…"
    cap_wait = "Loading latest messages…"
    cap_read = "Reading your latest email…"
    step = PipelineStep(
        tool="open_url",
        args={"url": GMAIL_INBOX_URL},
        caption=cap_open,
        expect_url_contains="mail.google.com",
        expect_text_hints=("inbox", "compose", "primary", "starred"),
        settle_timeout_sec=3.5,
    )
    return PipelineSpec(
        name="gmail_read_last",
        utterance=clean_case,
        steps=(step,),
        progress_captions=(cap_open, cap_wait, cap_read),
        metadata={
            "url": GMAIL_INBOX_URL,
            "settle_timeout_sec": 3.5,
        },
        fallback_summary="I opened your Gmail inbox, though the latest message hasn't loaded yet.",
    )


# ---------------------------------------------------------------------------
# Pipeline 4: Multi-App Invoice -> Due Date -> Reminder (`invoice_read_and_remind`)
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class InvoiceFacts:
    """Locally extracted, PII/IBAN-redacted invoice facts."""

    due_date_raw: str | None = None
    due_date_iso: str | None = None
    total_amount: str | None = None
    invoice_number: str | None = None
    redacted_count: int = 0

    @property
    def has_facts(self) -> bool:
        return bool(self.due_date_raw or self.total_amount)


_MONTH_MAP: dict[str, int] = {
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
}
_WEEKDAY_MAP: dict[str, int] = {
    "monday": 0,
    "mon": 0,
    "tuesday": 1,
    "tue": 1,
    "tues": 1,
    "wednesday": 2,
    "wed": 2,
    "thursday": 3,
    "thu": 3,
    "thur": 3,
    "thurs": 3,
    "friday": 4,
    "fri": 4,
    "saturday": 5,
    "sat": 5,
    "sunday": 6,
    "sun": 6,
}

_DUE_KEYWORD_RE = re.compile(
    r"\b(?:due\s*(?:date|by|on)?|payment\s+due|pay(?:able)?\s+by|fällig(?:\s+am)?|zahlbar\s+bis)\b",
    re.IGNORECASE,
)
_NON_DUE_DATE_RE = re.compile(
    r"\b(?:issue\s+date|issued|invoice\s+date|created|date\s+of\s+birth|dob|billing\s+period)\b",
    re.IGNORECASE,
)
_DATE_VALUE_RE = re.compile(
    r"(?:"
    r"\b\d{4}-\d{2}-\d{2}\b"
    r"|\b(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
    r"jul(?:y)?|aug(?:ust)?|sep(?:t|tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
    r"\s+\d{1,2}(?:st|nd|rd|th)?(?:,?\s+\d{4})?\b"
    r"|\b\d{1,2}(?:st|nd|rd|th)?\s+"
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
    r"jul(?:y)?|aug(?:ust)?|sep(?:t|tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
    r"(?:,?\s+\d{4})?\b"
    r"|\b\d{1,2}\.\d{1,2}\.\d{4}\b"
    r"|\b\d{1,2}/\d{1,2}/\d{4}\b"
    r")",
    re.IGNORECASE,
)
_RELATIVE_DUE_RE = re.compile(
    r"\b(?:within\s+(?P<within>\d{1,3})\s+days?|in\s+(?P<in_days>\d{1,3})\s+days?|"
    r"net\s+(?P<net>\d{1,3}))\b",
    re.IGNORECASE,
)
_TOTAL_KEYWORD_RE = re.compile(
    r"(?<!sub)\b(?:total(?:\s+(?:due|amount|settled|payable))?|"
    r"amount\s+due|balance\s+due|grand\s+total|gesamtbetrag|summe)\b",
    re.IGNORECASE,
)
_SUBTOTAL_ONLY_RE = re.compile(r"\bsub[-\s]?total\b", re.IGNORECASE)
_AMOUNT_VALUE_RE = re.compile(
    r"(?:[€$£]\s*\d{1,3}(?:[.,]\d{3})*(?:[.,]\d{2})?"
    r"|\d{1,3}(?:[.,]\d{3})*(?:[.,]\d{2})\s*(?:EUR|USD|GBP|CHF|€|\$|£))\b",
    re.IGNORECASE,
)
_INVOICE_NUM_RE = re.compile(
    r"\b(?:invoice\s*(?:no\.?|number|#)|inv)[\s:#-]*([A-Z0-9][A-Z0-9-]{2,20})\b",
    re.IGNORECASE,
)
_INVOICE_DOC_CUE_RE = re.compile(r"\b(?:invoice|rechnung|bill|statement|amount\s+due)\b", re.I)


def _parse_date_to_iso(raw_date: str, *, reference_year: int | None = None) -> str | None:
    """Parse common English/ISO/EU date strings into `YYYY-MM-DD`, or None."""
    text = raw_date.strip(" .,:;")
    if not text:
        return None
    year_default = reference_year if reference_year is not None else datetime.now().year

    # ISO: YYYY-MM-DD
    m_iso = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", text)
    if m_iso:
        try:
            return date(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3))).isoformat()
        except ValueError:
            return None

    # EU dotted: DD.MM.YYYY
    m_dot = re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", text)
    if m_dot:
        try:
            return date(int(m_dot.group(3)), int(m_dot.group(2)), int(m_dot.group(1))).isoformat()
        except ValueError:
            return None

    # Slash: MM/DD/YYYY or DD/MM/YYYY
    m_slash = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", text)
    if m_slash:
        first, second, yr = int(m_slash.group(1)), int(m_slash.group(2)), int(m_slash.group(3))
        month, day = (second, first) if first > 12 else (first, second)
        try:
            return date(yr, month, day).isoformat()
        except ValueError:
            return None

    # Month Day[, Year]
    m_mdy = re.fullmatch(
        r"([A-Za-z]+)\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(\d{4}))?",
        text,
    )
    if m_mdy:
        month_num = _MONTH_MAP.get(m_mdy.group(1).lower())
        if month_num is not None:
            yr = int(m_mdy.group(3)) if m_mdy.group(3) else year_default
            try:
                return date(yr, month_num, int(m_mdy.group(2))).isoformat()
            except ValueError:
                return None

    # Day Month[, Year]
    m_dmy = re.fullmatch(
        r"(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]+)(?:,?\s+(\d{4}))?",
        text,
    )
    if m_dmy:
        month_num = _MONTH_MAP.get(m_dmy.group(2).lower())
        if month_num is not None:
            yr = int(m_dmy.group(3)) if m_dmy.group(3) else year_default
            try:
                return date(yr, month_num, int(m_dmy.group(1))).isoformat()
            except ValueError:
                return None

    return None


def extract_invoice_facts(
    elements: Sequence[ScreenElement | Mapping[str, Any]],
    window_title: str = "",
    page_text: str = "",
) -> InvoiceFacts:
    """Locally extract due date, total, and invoice number while skipping PII/IBAN/injections."""
    sanitized, sec_alerts = sanitize_screen_elements(elements or ())
    redacted_count = len(sec_alerts)
    safe_lines: list[str] = []

    for elem in sanitized:
        if elem.is_secure_field:
            redacted_count += 1
            continue
        if not _is_safe_text_line(
            elem.title,
            block_pii=_INVOICE_SKIP_PII,
            block_bank_words=True,
        ):
            if elem.title.strip():
                redacted_count += 1
            continue
        safe_lines.append(elem.title.strip())

    if window_title:
        if _is_safe_text_line(window_title, block_pii=_INVOICE_SKIP_PII, block_bank_words=True):
            safe_lines.append(_clean_inline(window_title, max_len=200))
        else:
            redacted_count += 1

    page_lines, page_skipped = _sanitize_page_text_lines(
        page_text,
        block_pii=_INVOICE_SKIP_PII,
        block_bank_words=True,
    )
    redacted_count += page_skipped
    safe_lines.extend(page_lines)

    if not safe_lines:
        return InvoiceFacts(redacted_count=redacted_count)

    due_raw: str | None = None
    due_iso: str | None = None
    total_amount: str | None = None
    invoice_number: str | None = None

    # Invoice number
    for line in safe_lines:
        m_inv = _INVOICE_NUM_RE.search(line)
        if m_inv:
            invoice_number = m_inv.group(1).strip()
            break

    # Due date Pass 1: same line with due keyword + explicit date
    for line in safe_lines:
        m_kw = _DUE_KEYWORD_RE.search(line)
        if not m_kw:
            continue
        after_kw = line[m_kw.end() :]
        m_date = _DATE_VALUE_RE.search(after_kw) or _DATE_VALUE_RE.search(line)
        if m_date:
            due_raw = m_date.group(0).strip(" .,:;")
            due_iso = _parse_date_to_iso(due_raw)
            break

    # Due date Pass 2: adjacent label/value pair (e.g., "Due Date" -> "December 5, 2026")
    if due_raw is None:
        for idx, line in enumerate(safe_lines):
            if not _DUE_KEYWORD_RE.search(line):
                continue
            for nxt in safe_lines[idx + 1 : idx + 3]:
                m_date = _DATE_VALUE_RE.search(nxt)
                if m_date:
                    due_raw = m_date.group(0).strip(" .,:;")
                    due_iso = _parse_date_to_iso(due_raw)
                    break
                m_rel = _RELATIVE_DUE_RE.search(nxt)
                if m_rel:
                    due_raw = m_rel.group(0).strip(" .,:;")
                    break
            if due_raw is not None:
                break

    # Due date Pass 3: same line relative due phrase ("Due within 14 days", "Net 30")
    if due_raw is None:
        for line in safe_lines:
            if not _DUE_KEYWORD_RE.search(line):
                continue
            m_rel = _RELATIVE_DUE_RE.search(line)
            if m_rel:
                due_raw = m_rel.group(0).strip(" .,:;")
                break

    # Due date Pass 4: unlabeled date on invoice document (never issue/birth date)
    if due_raw is None and any(_INVOICE_DOC_CUE_RE.search(ln) for ln in safe_lines):
        for line in safe_lines:
            if _NON_DUE_DATE_RE.search(line):
                continue
            m_date = _DATE_VALUE_RE.search(line)
            if m_date:
                due_raw = m_date.group(0).strip(" .,:;")
                due_iso = _parse_date_to_iso(due_raw)
                break

    # Total Pass 1: same line with total keyword (never subtotal)
    for line in safe_lines:
        if _SUBTOTAL_ONLY_RE.search(line):
            continue
        m_kw = _TOTAL_KEYWORD_RE.search(line)
        if not m_kw:
            continue
        after_kw = line[m_kw.end() :]
        m_amt = _AMOUNT_VALUE_RE.search(after_kw) or _AMOUNT_VALUE_RE.search(line)
        if m_amt:
            total_amount = _WHITESPACE_RE.sub(" ", m_amt.group(0).strip())
            break

    # Total Pass 2: adjacent label/value pair
    if total_amount is None:
        for idx, line in enumerate(safe_lines):
            if _SUBTOTAL_ONLY_RE.search(line) or not _TOTAL_KEYWORD_RE.search(line):
                continue
            for nxt in safe_lines[idx + 1 : idx + 3]:
                m_amt = _AMOUNT_VALUE_RE.search(nxt)
                if m_amt:
                    total_amount = _WHITESPACE_RE.sub(" ", m_amt.group(0).strip())
                    break
            if total_amount is not None:
                break

    # Total Pass 3: last currency amount on a clearly invoice-like screen
    if total_amount is None and any(_INVOICE_DOC_CUE_RE.search(ln) for ln in safe_lines):
        amounts = [
            _WHITESPACE_RE.sub(" ", m.group(0).strip())
            for ln in safe_lines
            if not _SUBTOTAL_ONLY_RE.search(ln)
            for m in _AMOUNT_VALUE_RE.finditer(ln)
        ]
        if amounts:
            total_amount = amounts[-1]

    return InvoiceFacts(
        due_date_raw=due_raw,
        due_date_iso=due_iso,
        total_amount=total_amount,
        invoice_number=invoice_number,
        redacted_count=redacted_count,
    )


_SPOKEN_TIME_RE = re.compile(
    r"\bat\s+(?P<hour>\d{1,2})(?::(?P<minute>\d{2}))?\s*(?P<ampm>am|pm)?\b",
    re.IGNORECASE,
)
_SPOKEN_WEEKDAY_RE = re.compile(
    r"\b(?P<next>next\s+)?(?P<day>monday|mon|tuesday|tues?|wednesday|wed|"
    r"thursday|thurs?|friday|fri|saturday|sat|sunday|sun)\b",
    re.IGNORECASE,
)
_SPOKEN_IN_DAYS_RE = re.compile(r"\bin\s+(?P<days>\d{1,3})\s+days?\b", re.IGNORECASE)


def _extract_time_hm(text: str, default_hour: int, default_minute: int) -> tuple[int, int]:
    m_time = _SPOKEN_TIME_RE.search(text)
    if not m_time:
        return default_hour, default_minute
    hour = int(m_time.group("hour"))
    minute = int(m_time.group("minute") or 0)
    ampm = (m_time.group("ampm") or "").lower()
    if ampm == "pm" and 1 <= hour < 12:
        hour += 12
    elif ampm == "am" and hour == 12:
        hour = 0
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return default_hour, default_minute
    return hour, minute


def compute_target_due_iso(
    spoken_when: str | None = None,
    *,
    invoice_facts: InvoiceFacts | None = None,
    now: datetime | None = None,
    default_hour: int = 9,
    default_minute: int = 0,
) -> str | None:
    """Compute a `YYYY-MM-DDTHH:MM` due timestamp from spoken day/time or invoice facts."""
    ref_now = now if now is not None else datetime.now()
    spoken = _clean_inline(spoken_when or "", max_len=120)
    hour, minute = _extract_time_hm(spoken, default_hour, default_minute)
    target_date: date | None = None

    if spoken:
        low = spoken.lower()
        if "tomorrow" in low:
            target_date = ref_now.date() + timedelta(days=1)
        elif "today" in low:
            target_date = ref_now.date()
        else:
            m_in = _SPOKEN_IN_DAYS_RE.search(spoken)
            if m_in:
                target_date = ref_now.date() + timedelta(days=int(m_in.group("days")))
            else:
                m_wd = _SPOKEN_WEEKDAY_RE.search(spoken)
                if m_wd:
                    wd_num = _WEEKDAY_MAP[m_wd.group("day").lower()]
                    delta = (wd_num - ref_now.weekday()) % 7
                    is_explicit_next = bool(m_wd.group("next"))
                    if delta == 0 and (
                        is_explicit_next or (ref_now.hour, ref_now.minute) >= (hour, minute)
                    ):
                        delta = 7
                    target_date = ref_now.date() + timedelta(days=delta)
                else:
                    m_date = _DATE_VALUE_RE.search(spoken)
                    if m_date:
                        parsed_iso = _parse_date_to_iso(
                            m_date.group(0),
                            reference_year=ref_now.year,
                        )
                        if parsed_iso is not None:
                            candidate = date.fromisoformat(parsed_iso)
                            if (
                                candidate < ref_now.date()
                                and not re.search(r"\b\d{4}\b", m_date.group(0))
                            ):
                                try:
                                    candidate = date(
                                        ref_now.year + 1, candidate.month, candidate.day
                                    )
                                except ValueError:
                                    pass
                            target_date = candidate

    if target_date is None and invoice_facts is not None:
        if invoice_facts.due_date_iso:
            try:
                target_date = date.fromisoformat(invoice_facts.due_date_iso)
            except ValueError:
                target_date = None
        elif invoice_facts.due_date_raw:
            m_rel = _RELATIVE_DUE_RE.search(invoice_facts.due_date_raw)
            if m_rel:
                days_str = m_rel.group("within") or m_rel.group("in_days") or m_rel.group("net")
                if days_str:
                    target_date = ref_now.date() + timedelta(days=int(days_str))

    if target_date is None:
        return None
    formatted = f"{target_date.isoformat()}T{hour:02d}:{minute:02d}"
    return formatted if _ISO_DATETIME_NO_SEC_RE.fullmatch(formatted) else None


def format_invoice_reminder_summary(
    facts: InvoiceFacts | None,
    reminder_title: str,
    due_iso: str | None = None,
    *,
    reminder_created: bool = True,
) -> str:
    """Synthesize a crisp honest spoken summary covering invoice facts AND the reminder."""
    clean_title = _clean_inline(reminder_title, max_len=80) or "Pay invoice"
    due_human = f" for {due_iso.replace('T', ' at ')}" if due_iso else ""

    if facts is not None and facts.due_date_raw and facts.total_amount:
        invoice_part = f"The invoice is due on {facts.due_date_raw} (total {facts.total_amount})"
    elif facts is not None and facts.due_date_raw:
        invoice_part = f"The invoice is due on {facts.due_date_raw}"
    elif facts is not None and facts.total_amount:
        invoice_part = f"The invoice total is {facts.total_amount}, though no due date was visible"
    else:
        invoice_part = "I couldn't read a due date on screen"

    if reminder_created:
        return f'{invoice_part}, and I added a reminder "{clean_title}"{due_human}.'
    return f'{invoice_part}, and I could not create the reminder "{clean_title}".'


_INVOICE_WORD_RE = re.compile(r"\binvoice\b", re.IGNORECASE)
_INVOICE_READ_DUE_RE = re.compile(
    r"\b(?:when\s+it(?:'s|\s+is)\s+due|when\s+(?:the|this)\s+invoice\s+is\s+due|"
    r"due\s+date|read\s+(?:the|this)\s+invoice|check\s+(?:when|the)\s+.*invoice|"
    r"tell\s+me\s+when\s+.*due)\b",
    re.IGNORECASE,
)
_INVOICE_REMIND_RE = re.compile(
    r"\b(?:add|create|set|make)\s+(?:a\s+)?reminder\b|\bremind\s+me\b",
    re.IGNORECASE,
)
_INVOICE_OPEN_APP_RE = re.compile(
    r"\bopen\s+(?P<app>apple\s+notes|notes|preview|google\s+chrome|chrome|safari|finder)\b",
    re.IGNORECASE,
)
_INVOICE_FIND_RE = re.compile(
    r"\bfind\s+(?:the\s+|my\s+)?(?P<query>[A-Za-z0-9][A-Za-z0-9 _-]{1,50}?invoice)\b",
    re.IGNORECASE,
)
_INVOICE_NAME_RE = re.compile(
    r"\b(?:the|this|my)\s+(?P<name>[A-Za-z0-9][A-Za-z0-9 _-]{1,40}?)\s+invoice\b",
    re.IGNORECASE,
)
_INVOICE_REMIND_WHEN_RE = re.compile(
    r"(?:(?:add|create|set|make)\s+(?:a\s+)?reminder|remind\s+me(?:\s+to\s+pay(?:\s+it)?)?)"
    r"\s+(?:for|on|by)\s+(?P<when>.+?)$",
    re.IGNORECASE,
)


def _detect_invoice_remind_pipeline(
    clean_case: str,
    *,
    now: datetime | None = None,
) -> PipelineSpec | None:
    if not _INVOICE_WORD_RE.search(clean_case):
        return None
    if not (_INVOICE_READ_DUE_RE.search(clean_case) and _INVOICE_REMIND_RE.search(clean_case)):
        return None

    m_app = _INVOICE_OPEN_APP_RE.search(clean_case)
    target_app = _APP_CANONICAL_MAP.get(m_app.group("app").lower()) if m_app else None

    m_find = _INVOICE_FIND_RE.search(clean_case)
    file_query = _clean_inline(m_find.group("query"), max_len=80) if m_find else ""

    m_name = _INVOICE_NAME_RE.search(clean_case)
    if file_query:
        invoice_label = file_query
    elif m_name:
        prefix_word = _clean_inline(m_name.group("name"), max_len=40)
        if prefix_word.lower() in {"berlin", "rent", "cloud", "aws", "office", "tax", "hotel"} or (
            len(prefix_word.split()) <= 3 and prefix_word.lower() not in {"when", "this", "that"}
        ):
            invoice_label = f"{prefix_word} invoice"
        else:
            invoice_label = "invoice"
    else:
        invoice_label = "invoice"

    reminder_title = f"Pay {invoice_label}"

    m_when = _INVOICE_REMIND_WHEN_RE.search(clean_case)
    spoken_when = _clean_inline(m_when.group("when"), max_len=80) if m_when else ""
    initial_due_iso = compute_target_due_iso(spoken_when, now=now) if spoken_when else None

    steps: list[PipelineStep] = []
    captions: list[str] = []

    if target_app:
        cap_app = f"Opening {target_app}…"
        captions.append(cap_app)
        steps.append(
            PipelineStep(
                tool="open_app",
                args={"app": target_app},
                caption=cap_app,
                expect_app=target_app,
                settle_timeout_sec=2.0,
            )
        )

    if file_query:
        cap_find = f"Finding {file_query}…"
        captions.append(cap_find)
        steps.append(
            PipelineStep(
                tool="find_files",
                args={"query": file_query},
                caption=cap_find,
                settle_timeout_sec=1.0,
                optional=True,
            )
        )

    captions.append("Reading invoice due date locally…")

    rem_args: dict[str, Any] = {"title": reminder_title}
    if initial_due_iso is not None:
        rem_args["due_iso"] = initial_due_iso
    cap_rem = f'Creating reminder "{reminder_title}"…'
    captions.append(cap_rem)
    steps.append(
        PipelineStep(
            tool="create_reminder",
            args=rem_args,
            caption=cap_rem,
            settle_timeout_sec=0.5,
        )
    )

    return PipelineSpec(
        name="invoice_read_and_remind",
        utterance=clean_case,
        steps=tuple(steps),
        progress_captions=tuple(captions),
        metadata={
            "target_app": target_app or "",
            "file_query": file_query,
            "invoice_label": invoice_label,
            "reminder_title": reminder_title,
            "spoken_when": spoken_when,
            "initial_due_iso": initial_due_iso or "",
            "local_only": True,
        },
        fallback_summary=format_invoice_reminder_summary(
            None,
            reminder_title,
            initial_due_iso,
            reminder_created=True,
        ),
    )


# ---------------------------------------------------------------------------
# Unified Pipeline Detector
# ---------------------------------------------------------------------------


def detect_computer_use_pipeline(
    utterance: str,
    *,
    now: datetime | None = None,
    preferences: Mapping[str, str] | None = None,
) -> PipelineSpec | None:
    """Detect whether an utterance matches one of Bip's flagship computer-use pipelines.

    Returns a validated `PipelineSpec` (every step verified against `TOOL_NAMES`
    and `core.security.validate_tool_call`) or `None` if no pipeline matches.
    """
    _ = preferences  # Reserved for user preference hooks (e.g., preferred browser/app).
    clean_case, _ = _normalize_utterance(utterance)
    if not clean_case:
        return None

    for detector in (
        lambda text: _detect_invoice_remind_pipeline(text, now=now),
        lambda text: _detect_maps_pipeline(text, preferences=preferences),
        _detect_gmail_read_last_pipeline,
        _detect_spotify_search_pipeline,
    ):
        spec = detector(clean_case)
        if spec is not None:
            return spec
    return None


# ---------------------------------------------------------------------------
# Autonomous Pipeline Executor
# ---------------------------------------------------------------------------


async def _emit_progress(
    on_progress_fn: OnProgressFn | None,
    events: list[PipelineProgress],
    event: PipelineProgress,
) -> None:
    events.append(event)
    if on_progress_fn is not None:
        res = on_progress_fn(event)
        if inspect.isawaitable(res):
            await res


async def _invoke_tool(
    execute_tool_fn: ExecuteToolFn,
    tool: str,
    args: dict[str, Any],
    *,
    snapshot_refs: Sequence[str] | None = None,
) -> tuple[bool, dict[str, Any]]:
    """Validate tool call with Layer 2 security before invoking `execute_tool_fn`."""
    validation = validate_tool_call(tool, args, snapshot_refs=snapshot_refs)
    if not validation.ok:
        return False, {"ok": False, "status": "blocked", "detail": validation.reason}
    raw_res = execute_tool_fn(tool, dict(args))
    if inspect.isawaitable(raw_res):
        raw_res = await raw_res
    if isinstance(raw_res, Mapping):
        ok = bool(raw_res.get("ok", raw_res.get("status", "ok") == "ok"))
        return ok, dict(raw_res)
    if isinstance(raw_res, bool):
        return raw_res, {"ok": raw_res, "status": "ok" if raw_res else "error"}
    return True, {"ok": True, "status": "ok", "detail": str(raw_res or "")}


async def execute_pipeline(
    spec: PipelineSpec,
    *,
    execute_tool_fn: ExecuteToolFn,
    refresh_screen_fn: RefreshFn,
    on_progress_fn: OnProgressFn | None = None,
    escalator: StrategyEscalator | None = None,
    now: datetime | None = None,
    sleep_fn: SleepFn = asyncio.sleep,
    clock_fn: ClockFn = time.monotonic,
    resnapshot_fn: Callable[[str, int], Awaitable[Sequence[Any] | None]] | None = None,
) -> PipelineRunResult:
    """Execute a validated `PipelineSpec` with settle, escalation, and extraction.

    `resnapshot_fn(goal, max_elements)`: a goal-ranked, larger snapshot (Spotify's top search result).
    """
    start = clock_fn()
    strat = escalator if escalator is not None else StrategyEscalator()
    progress_events: list[PipelineProgress] = []
    executed_steps: list[dict[str, Any]] = []
    settle_results: list[SettleResult] = []
    escalations: list[StrategyDecision] = []
    extracted_data: dict[str, Any] = {}

    async def _get_snapshot() -> dict[str, Any]:
        raw = refresh_screen_fn()
        if inspect.isawaitable(raw):
            raw = await raw
        return _coerce_snapshot(raw)

    current_snap = await _get_snapshot()
    current_sig = compute_screen_signature(
        current_snap["front_app"],
        current_snap["window_title"],
        current_snap["active_url"],
        current_snap["elements"],
    )

    total_steps = max(len(spec.steps), len(spec.progress_captions))

    if spec.name == "maps_directions":
        step = spec.steps[0]
        await _emit_progress(
            on_progress_fn,
            progress_events,
            PipelineProgress(spec.name, 1, total_steps, step.caption, strat.current_tier),
        )
        ok, res = await _invoke_tool(execute_tool_fn, step.tool, step.args)
        executed_steps.append({"tool": step.tool, "args": dict(step.args), "ok": ok, "result": res})

        dest = str(spec.metadata.get("destination", ""))
        origin = str(spec.metadata.get("origin", ""))
        await _emit_progress(
            on_progress_fn,
            progress_events,
            PipelineProgress(
                spec.name,
                2,
                total_steps,
                f"Loading routes to {dest}…" if dest else "Loading routes…",
                strat.current_tier,
            ),
        )
        settle = await wait_for_screen_settle(
            refresh_screen_fn,
            initial_sig=current_sig,
            expect_url_contains=step.expect_url_contains,
            expect_text_hints=step.expect_text_hints,
            timeout_sec=step.settle_timeout_sec,
            sleep_fn=sleep_fn,
            clock_fn=clock_fn,
        )
        settle_results.append(settle)
        decision = strat.record_step(current_sig, settle.final_signature, step_ok=ok)
        if decision.escalated:
            escalations.append(decision)

        # If another app (e.g. Spotify) stayed frontmost after open_url, activate Chrome once
        # so consent/route AX inspection actually reads the browser window.
        snap_front = str(settle.snapshot.get("front_app") or "").strip().lower()
        if snap_front and not any(
            b in snap_front for b in ("chrome", "safari", "arc", "brave", "firefox", "edge")
        ):
            await _invoke_tool(execute_tool_fn, "open_app", {"app": "Google Chrome"})
            await sleep_fn(0.4)
            settle = replace(settle, snapshot=await _get_snapshot())

        # EU Google Consent Wall recovery (`consent.google.com`):
        # Press PageDown twice (works regardless of mouse cursor position) + scroll if
        # Accept/Reject button is below the fold, click it, and re-settle off consent.google.com.
        if _is_google_consent_snapshot(settle.snapshot):
            consent_elements = settle.snapshot.get("elements", ())
            consent_ref = find_google_consent_ref(consent_elements)
            if consent_ref is None:
                await _invoke_tool(execute_tool_fn, "press_keys", {"keys": "pagedown"})
                await sleep_fn(0.25)
                await _invoke_tool(execute_tool_fn, "press_keys", {"keys": "pagedown"})
                await sleep_fn(0.35)
                scrolled_snap = await _get_snapshot()
                consent_elements = scrolled_snap.get("elements", ())
                consent_ref = find_google_consent_ref(consent_elements)
                if consent_ref is None:
                    await _invoke_tool(
                        execute_tool_fn,
                        "scroll",
                        {"direction": "down", "amount": 10},
                    )
                    await sleep_fn(0.35)
                    scrolled_snap = await _get_snapshot()
                    consent_elements = scrolled_snap.get("elements", ())
                    consent_ref = find_google_consent_ref(consent_elements)
            if consent_ref is not None:
                valid_refs = [
                    el.ref for el in consent_elements if isinstance(el, ScreenElement)
                ]
                click_args = {"ref": consent_ref}
                ok_consent, res_consent = await _invoke_tool(
                    execute_tool_fn,
                    "click",
                    click_args,
                    snapshot_refs=valid_refs,
                )
                executed_steps.append(
                    {
                        "tool": "click",
                        "args": click_args,
                        "ok": ok_consent,
                        "result": res_consent,
                    }
                )
                extracted_data["consent_dismissed_ref"] = consent_ref
                if ok_consent:
                    consent_sig = settle.final_signature
                    settle = await wait_for_screen_settle(
                        refresh_screen_fn,
                        initial_sig=consent_sig,
                        expect_url_contains=step.expect_url_contains,
                        expect_text_hints=step.expect_text_hints,
                        timeout_sec=2.5,
                        sleep_fn=sleep_fn,
                        clock_fn=clock_fn,
                    )
                    settle_results.append(settle)
                    dec_consent = strat.record_step(
                        consent_sig, settle.final_signature, step_ok=ok_consent
                    )
                    if dec_consent.escalated:
                        escalations.append(dec_consent)

        await _emit_progress(
            on_progress_fn,
            progress_events,
            PipelineProgress(
                spec.name,
                3,
                total_steps,
                "Reading route summary…",
                strat.current_tier,
            ),
        )
        summary = extract_maps_route_summary(
            settle.snapshot.get("elements", ()),
            settle.snapshot.get("page_text", ""),
            destination=dest,
            origin=origin,
        )
        if summary is not None:
            extracted_data["route_summary"] = summary
            spoken = summary
            status = "ok"
        else:
            spoken = spec.fallback_summary or maps_fallback_summary(dest, origin)
            status = "fallback" if ok else "error"

        return PipelineRunResult(
            pipeline_name=spec.name,
            status=status,
            spoken_summary=spoken,
            executed_steps=executed_steps,
            progress_events=progress_events,
            settle_results=settle_results,
            final_tier=strat.current_tier,
            escalations=escalations,
            extracted_data=extracted_data,
            elapsed_ms=max(0.0, (clock_fn() - start) * 1000.0),
        )

    if spec.name == "gmail_read_last":
        step = spec.steps[0]
        await _emit_progress(
            on_progress_fn,
            progress_events,
            PipelineProgress(spec.name, 1, total_steps, step.caption, strat.current_tier),
        )
        ok, res = await _invoke_tool(execute_tool_fn, step.tool, step.args)
        executed_steps.append({"tool": step.tool, "args": dict(step.args), "ok": ok, "result": res})

        await _emit_progress(
            on_progress_fn,
            progress_events,
            PipelineProgress(
                spec.name,
                2,
                total_steps,
                "Loading latest messages…",
                strat.current_tier,
            ),
        )
        settle = await wait_for_screen_settle(
            refresh_screen_fn,
            initial_sig=current_sig,
            expect_url_contains=step.expect_url_contains,
            expect_text_hints=step.expect_text_hints,
            timeout_sec=step.settle_timeout_sec,
            sleep_fn=sleep_fn,
            clock_fn=clock_fn,
        )
        settle_results.append(settle)
        decision = strat.record_step(current_sig, settle.final_signature, step_ok=ok)
        if decision.escalated:
            escalations.append(decision)

        await _emit_progress(
            on_progress_fn,
            progress_events,
            PipelineProgress(
                spec.name,
                3,
                total_steps,
                "Reading your latest email…",
                strat.current_tier,
            ),
        )
        front_name = str(settle.snapshot.get("front_app") or "").strip().lower()
        browser_tokens = ("chrome", "safari", "arc", "brave", "firefox", "edge", "dia", "browser")
        is_browser_front = (not front_name) or any(tok in front_name for tok in browser_tokens)
        summary = (
            extract_gmail_summary(
                settle.snapshot.get("elements", ()),
                settle.snapshot.get("page_text", ""),
            )
            if is_browser_front
            else None
        )
        if summary is not None:
            extracted_data["email_summary"] = summary
            spoken = summary
            status = "ok"
        else:
            spoken = spec.fallback_summary
            status = "fallback" if ok else "error"

        return PipelineRunResult(
            pipeline_name=spec.name,
            status=status,
            spoken_summary=spoken,
            executed_steps=executed_steps,
            progress_events=progress_events,
            settle_results=settle_results,
            final_tier=strat.current_tier,
            escalations=escalations,
            extracted_data=extracted_data,
            elapsed_ms=max(0.0, (clock_fn() - start) * 1000.0),
        )

    if spec.name == "spotify_search_play":
        query = str(spec.metadata.get("search_query", ""))
        web_url = str(spec.metadata.get("spotify_web_search_url", ""))
        typed_in_spotify = False

        # Step 1: open_app("Spotify")
        open_step = spec.steps[0]
        await _emit_progress(
            on_progress_fn,
            progress_events,
            PipelineProgress(spec.name, 1, total_steps, open_step.caption, strat.current_tier),
        )
        ok1, res1 = await _invoke_tool(execute_tool_fn, open_step.tool, open_step.args)
        executed_steps.append(
            {"tool": open_step.tool, "args": dict(open_step.args), "ok": ok1, "result": res1}
        )
        settle1 = await wait_for_screen_settle(
            refresh_screen_fn,
            initial_sig=current_sig,
            expect_app=open_step.expect_app,
            timeout_sec=open_step.settle_timeout_sec,
            sleep_fn=sleep_fn,
            clock_fn=clock_fn,
        )
        settle_results.append(settle1)
        dec1 = strat.record_step(current_sig, settle1.final_signature, step_ok=ok1)
        if dec1.escalated:
            escalations.append(dec1)
        current_sig = settle1.final_signature

        # Step 2: press_keys("cmd+l") -> discover AX search ref -> click + type_text(ref, query)
        key_step = spec.steps[1]
        await _emit_progress(
            on_progress_fn,
            progress_events,
            PipelineProgress(spec.name, 2, total_steps, key_step.caption, strat.current_tier),
        )
        ok2, res2 = await _invoke_tool(execute_tool_fn, key_step.tool, key_step.args)
        executed_steps.append(
            {"tool": key_step.tool, "args": dict(key_step.args), "ok": ok2, "result": res2}
        )
        settle2 = await wait_for_screen_settle(
            refresh_screen_fn,
            initial_sig=current_sig,
            timeout_sec=key_step.settle_timeout_sec,
            sleep_fn=sleep_fn,
            clock_fn=clock_fn,
        )
        settle_results.append(settle2)
        dec2 = strat.record_step(current_sig, settle2.final_signature, step_ok=ok2)
        if dec2.escalated:
            escalations.append(dec2)
        current_sig = settle2.final_signature

        live_elements = settle2.snapshot.get("elements", ())
        search_ref = find_spotify_search_ref(live_elements)
        if search_ref is not None and query:
            valid_refs = [el.ref for el in live_elements if isinstance(el, ScreenElement)]
            click_args = {"ref": search_ref}
            ok_click, res_click = await _invoke_tool(
                execute_tool_fn,
                "click",
                click_args,
                snapshot_refs=valid_refs,
            )
            executed_steps.append(
                {"tool": "click", "args": click_args, "ok": ok_click, "result": res_click}
            )
            # Replace the old query, never append to it (29.11: "ACDC Back in SlackACDC AC DC Back in Black").
            select_args = {"keys": "cmd+a"}
            ok_sel, res_sel = await _invoke_tool(execute_tool_fn, "press_keys", select_args)
            executed_steps.append({"tool": "press_keys", "args": select_args, "ok": ok_sel, "result": res_sel})
            type_args = {"ref": search_ref, "text": query, "submit": True}
            ok_type, res_type = await _invoke_tool(
                execute_tool_fn,
                "type_text",
                type_args,
                snapshot_refs=valid_refs,
            )
            executed_steps.append(
                {"tool": "type_text", "args": type_args, "ok": ok_type, "result": res_type}
            )
            typed_in_spotify = ok_type
            extracted_data["spotify_search_ref"] = search_ref
            if ok_type:
                await sleep_fn(0.8)
        elif web_url and not strat.offline:
            url_args = {"url": web_url}
            ok_url, res_url = await _invoke_tool(execute_tool_fn, "open_url", url_args)
            executed_steps.append(
                {"tool": "open_url", "args": url_args, "ok": ok_url, "result": res_url}
            )
            extracted_data["spotify_web_fallback_url"] = web_url

        # Step 3: play the searched song itself. 29.11 live: media_control("play") only resumed whatever was
        # loaded, so "play Never Gonna Give You Up" kept the old track. Press the top result's own Play button.
        play_step = spec.steps[2]
        await _emit_progress(
            on_progress_fn,
            progress_events,
            PipelineProgress(spec.name, 3, total_steps, play_step.caption, strat.current_tier),
        )
        ok3 = False
        res3: Any = None
        if typed_in_spotify and resnapshot_fn is not None:
            for attempt in range(4):  # results render within ~0.3-1.5 s
                try:
                    els = await resnapshot_fn(f"play {query}", 200)
                except Exception:  # noqa: BLE001
                    els = None
                play_ref = find_spotify_top_result_play_ref(els or (), query)
                if play_ref is not None:
                    play_args = {"ref": play_ref}
                    ok3, res3 = await _invoke_tool(execute_tool_fn, "click", play_args)
                    executed_steps.append({"tool": "click", "args": play_args, "ok": ok3, "result": res3})
                    extracted_data["spotify_top_result_play_ref"] = play_ref
                    break
                if attempt < 3:
                    await sleep_fn(0.4)
        if not ok3:
            ok3, res3 = await _invoke_tool(execute_tool_fn, play_step.tool, play_step.args)
            executed_steps.append(
                {"tool": play_step.tool, "args": dict(play_step.args), "ok": ok3, "result": res3}
            )
        extracted_data["search_query"] = query
        extracted_data["typed_in_spotify"] = typed_in_spotify

        if ok3:
            spoken = SPOTIFY_PLAY_SIGNATURE_LINE  # Andrii's call 29.11: Bip's line when the song starts
            status = "ok"
        else:
            spoken = f"I opened Spotify, though playback for {query} didn't start."
            status = "error"

        return PipelineRunResult(
            pipeline_name=spec.name,
            status=status,
            spoken_summary=spoken,
            executed_steps=executed_steps,
            progress_events=progress_events,
            settle_results=settle_results,
            final_tier=strat.current_tier,
            escalations=escalations,
            extracted_data=extracted_data,
            elapsed_ms=max(0.0, (clock_fn() - start) * 1000.0),
        )

    # Pipeline 4: invoice_read_and_remind
    step_num = 0
    latest_snapshot = current_snap
    reminder_title = str(spec.metadata.get("reminder_title", "Pay invoice"))
    spoken_when = str(spec.metadata.get("spoken_when", ""))

    # Run pre-reminder steps (open_app, optional find_files)
    pre_steps = [s for s in spec.steps if s.tool != "create_reminder"]
    for step in pre_steps:
        step_num += 1
        # Skip optional find_files if invoice facts are already visible on screen.
        if step.tool == "find_files" and step.optional:
            existing_facts = extract_invoice_facts(
                latest_snapshot.get("elements", ()),
                latest_snapshot.get("window_title", ""),
                latest_snapshot.get("page_text", ""),
            )
            if existing_facts.has_facts:
                extracted_data["skipped_find_files"] = True
                continue

        await _emit_progress(
            on_progress_fn,
            progress_events,
            PipelineProgress(spec.name, step_num, total_steps, step.caption, strat.current_tier),
        )
        ok_s, res_s = await _invoke_tool(execute_tool_fn, step.tool, step.args)
        executed_steps.append(
            {"tool": step.tool, "args": dict(step.args), "ok": ok_s, "result": res_s}
        )
        settle_s = await wait_for_screen_settle(
            refresh_screen_fn,
            initial_sig=current_sig,
            expect_app=step.expect_app,
            timeout_sec=step.settle_timeout_sec,
            sleep_fn=sleep_fn,
            clock_fn=clock_fn,
        )
        settle_results.append(settle_s)
        dec_s = strat.record_step(current_sig, settle_s.final_signature, step_ok=ok_s)
        if dec_s.escalated:
            escalations.append(dec_s)
        current_sig = settle_s.final_signature
        latest_snapshot = settle_s.snapshot

    # Observe & extract invoice facts locally (zero cloud upload, PII/IBAN stripped)
    step_num += 1
    await _emit_progress(
        on_progress_fn,
        progress_events,
        PipelineProgress(
            spec.name,
            step_num,
            total_steps,
            "Reading invoice due date locally…",
            strat.current_tier,
        ),
    )
    facts = extract_invoice_facts(
        latest_snapshot.get("elements", ()),
        latest_snapshot.get("window_title", ""),
        latest_snapshot.get("page_text", ""),
    )
    target_due_iso = compute_target_due_iso(
        spoken_when or None,
        invoice_facts=facts,
        now=now,
    )

    rem_args: dict[str, Any] = {"title": reminder_title}
    if target_due_iso is not None:
        rem_args["due_iso"] = target_due_iso

    step_num += 1
    await _emit_progress(
        on_progress_fn,
        progress_events,
        PipelineProgress(
            spec.name,
            step_num,
            total_steps,
            f'Creating reminder "{reminder_title}"…',
            strat.current_tier,
        ),
    )
    ok_rem, res_rem = await _invoke_tool(execute_tool_fn, "create_reminder", rem_args)
    executed_steps.append(
        {"tool": "create_reminder", "args": rem_args, "ok": ok_rem, "result": res_rem}
    )

    extracted_data["invoice_facts"] = {
        "due_date_raw": facts.due_date_raw,
        "due_date_iso": facts.due_date_iso,
        "total_amount": facts.total_amount,
        "invoice_number": facts.invoice_number,
        "redacted_count": facts.redacted_count,
    }
    extracted_data["reminder_due_iso"] = target_due_iso

    spoken = format_invoice_reminder_summary(
        facts,
        reminder_title,
        target_due_iso,
        reminder_created=ok_rem,
    )
    status = "ok" if (ok_rem and facts.has_facts) else ("fallback" if ok_rem else "error")

    return PipelineRunResult(
        pipeline_name=spec.name,
        status=status,
        spoken_summary=spoken,
        executed_steps=executed_steps,
        progress_events=progress_events,
        settle_results=settle_results,
        final_tier=strat.current_tier,
        escalations=escalations,
        extracted_data=extracted_data,
        elapsed_ms=max(0.0, (clock_fn() - start) * 1000.0),
    )
