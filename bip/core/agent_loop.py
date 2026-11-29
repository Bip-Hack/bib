"""Multi-Step Computer Use Agent Loop for Bip.

Provides an Observe -> Plan -> Act -> Verify loop that preserves Bip's
sub-second fast path (1 iteration, 0 extra LLM calls) for atomic single-step
commands while seamlessly escalating compound goals, post-navigation actions,
and recoverable UI errors into bounded multi-step execution (<= 4 iterations,
<= 12.0 s wall-clock cap).

All runtime dependencies (`plan_fn`, `execute_step_fn`, `refresh_screen_fn`,
`on_progress_fn`, `sleep_fn`) are cleanly injected so `core/daemon.py` can
wire this module in ~30 lines and unit tests run offline in <0.5 s.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import re
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

from core.mlx_brain import ParsedToolCall
from core.security import (
    REDACTED_SECURE_FIELD,
    REDACTED_UNTRUSTED_TEXT,
    ScreenElement,
    detect_pii,
    detect_prompt_injection,
    sanitize_screen_elements,
    sanitize_untrusted_text,
    strip_invisible_and_control,
)
from core.tools_schema import TOOL_NAMES

__all__ = [
    "AgentLoop",
    "AgentLoopResult",
    "DEFAULT_MAX_ITERATIONS",
    "DEFAULT_SETTLE_SEC",
    "DEFAULT_WALL_CLOCK_CAP_SEC",
    "MAX_LOOP_CONTEXT_CHARS",
    "NAVIGATION_TOOLS",
    "PlanOutcome",
    "STATE_CHANGING_TOOLS",
    "ScreenSnapshot",
    "StepRecord",
    "answer_screen_question_locally",
    "canonical_action_fingerprint",
    "extract_utterance_clauses",
    "format_honest_outcome",
    "format_loop_context",
    "format_step_progress",
    "infer_remaining_goal",
    "is_recoverable_error",
    "needs_multi_step",
    "suggest_deterministic_recovery",
    "summarize_screen_for_question",
]

DEFAULT_MAX_ITERATIONS = 4
DEFAULT_WALL_CLOCK_CAP_SEC = 12.0
DEFAULT_SETTLE_SEC = 0.35
ADAPTIVE_SETTLE_FIRST_POLL_SEC = 0.06
ADAPTIVE_SETTLE_POLL_SEC = 0.10
MAX_LOOP_CONTEXT_CHARS = 180

NAVIGATION_TOOLS: frozenset[str] = frozenset({"open_app", "open_url", "click"})
STATE_CHANGING_TOOLS: frozenset[str] = frozenset(
    {
        "open_app",
        "open_url",
        "click",
        "press_keys",
        "invoke_menu",
        "scroll",
        "web_search",
        "open_file",
        "type_text",
        "create_note",
        "arrange_window",
    }
)
_NO_REPEAT_SUCCEEDED_TOOLS: frozenset[str] = frozenset(
    {
        "open_app",
        "open_url",
        "arrange_window",
        "create_note",
        "create_reminder",
        "create_event",
        "set_volume",
        "system_toggle",
        "start_timer",
        "web_search",
        "quit_app",
    }
)
_REPEATABLE_NAV_TOOLS: frozenset[str] = frozenset({"scroll", "press_keys"})
_TERMINAL_SECURITY_STATUSES: frozenset[str] = frozenset({"denied", "blocked", "confirm_required"})
_RECOVERY_EQUIVALENT_TOOLS: dict[str, frozenset[str]] = {
    "invoke_menu": frozenset({"invoke_menu", "press_keys", "click"}),
    "click": frozenset({"click", "press_keys", "invoke_menu"}),
    "type_text": frozenset({"type_text", "create_note"}),
    "media_control": frozenset({"media_control", "click", "press_keys"}),
}

# ---------------------------------------------------------------------------
# Data Models
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class ScreenSnapshot:
    """Normalized, sanitized live screen snapshot consumed by `AgentLoop`."""

    front_app: str = ""
    window_title: str = ""
    window_id: int | str | None = None
    active_url: str = ""
    snapshot_id: str = ""
    elements: list[ScreenElement] = field(default_factory=list)
    ax_ms: float = 0.0

    @classmethod
    def from_any(cls, raw: ScreenSnapshot | Mapping[str, Any] | None) -> ScreenSnapshot:
        """Coerce a `ScreenSnapshot` or raw mapping into a sanitized `ScreenSnapshot`."""
        if raw is None:
            return cls()
        if isinstance(raw, ScreenSnapshot):
            sanitized, _ = sanitize_screen_elements(raw.elements)
            return cls(
                front_app=str(raw.front_app or ""),
                window_title=str(raw.window_title or ""),
                window_id=raw.window_id,
                active_url=str(raw.active_url or ""),
                snapshot_id=str(raw.snapshot_id or ""),
                elements=sanitized,
                ax_ms=float(raw.ax_ms or 0.0),
            )
        raw_elements = raw.get("elements")
        if raw_elements is None:
            raw_elements = raw.get("screen_elements") or []
        sanitized, _ = sanitize_screen_elements(raw_elements)
        return cls(
            front_app=str(raw.get("front_app") or ""),
            window_title=str(raw.get("window_title") or ""),
            window_id=raw.get("window_id"),
            active_url=str(raw.get("active_url") or ""),
            snapshot_id=str(raw.get("snapshot_id") or ""),
            elements=sanitized,
            ax_ms=float(raw.get("ax_ms") or 0.0),
        )


@dataclass(slots=True)
class PlanOutcome:
    """Structured output of a single planner iteration."""

    tool_calls: list[ParsedToolCall] = field(default_factory=list)
    plain_text: str = ""
    raw_output: str = ""
    llm_ms: float = 0.0
    cache_hit: bool = False


@dataclass(slots=True)
class StepRecord:
    """Execution record for a single tool invocation within an agent run."""

    step: int
    iteration: int
    tool: str
    args: dict[str, Any] = field(default_factory=dict)
    ok: bool = True
    status: str = "ok"
    detail: str = ""
    ms: float = 0.0
    recoverable: bool = False
    recovered: bool = False
    raw_result: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class AgentLoopResult:
    """Final structured result returned by `AgentLoop.run(...)`."""

    utterance: str
    status: str
    spoken_ack: str
    steps: list[StepRecord] = field(default_factory=list)
    iterations: int = 0
    llm_calls: int = 0
    total_llm_ms: float = 0.0
    total_ms: float = 0.0
    plain_text: str = ""
    local_screen_answer: str | None = None
    final_screen: ScreenSnapshot | None = None
    stop_reason: str = ""
    awaiting_confirm: bool = False
    timed_out: bool = False


# Callback type aliases
PlanFn = Callable[[str, str, ScreenSnapshot, int], Awaitable[Any]]
ExecuteStepFn = Callable[[str, dict[str, Any], int], Awaitable[StepRecord | Mapping[str, Any]]]
RefreshScreenFn = Callable[[], Awaitable[ScreenSnapshot | Mapping[str, Any] | None]]
OnProgressFn = Callable[[int, int, str], Awaitable[None] | None]
SleepFn = Callable[[float], Awaitable[None]]
ClockFn = Callable[[], float]

# ---------------------------------------------------------------------------
# Internal normalization helpers
# ---------------------------------------------------------------------------


def _coerce_tool_call(item: Any) -> ParsedToolCall | None:
    if isinstance(item, ParsedToolCall):
        return ParsedToolCall(
            name=str(item.name).strip(),
            arguments=dict(item.arguments) if isinstance(item.arguments, Mapping) else {},
            raw=item.raw,
            format=item.format,
        )
    if isinstance(item, StepRecord):
        return ParsedToolCall(name=item.tool, arguments=dict(item.args))
    if isinstance(item, Mapping):
        name = str(item.get("name") or item.get("tool") or "").strip()
        if not name:
            return None
        raw_args = item.get("arguments")
        if raw_args is None:
            raw_args = item.get("args", {})
        args = dict(raw_args) if isinstance(raw_args, Mapping) else {}
        return ParsedToolCall(name=name, arguments=args)
    if isinstance(item, str) and item.strip():
        return ParsedToolCall(name=item.strip(), arguments={})
    name_attr = getattr(item, "name", None) or getattr(item, "tool", None)
    if isinstance(name_attr, str) and name_attr.strip():
        raw_args = getattr(item, "arguments", None)
        if raw_args is None:
            raw_args = getattr(item, "args", {})
        args = dict(raw_args) if isinstance(raw_args, Mapping) else {}
        return ParsedToolCall(name=name_attr.strip(), arguments=args)
    return None


def _coerce_plan_outcome(raw: Any) -> PlanOutcome:
    if isinstance(raw, PlanOutcome):
        return raw
    if raw is None:
        return PlanOutcome()
    if isinstance(raw, Mapping):
        raw_calls = raw.get("tool_calls") or raw.get("calls") or []
        calls = [c for item in raw_calls if (c := _coerce_tool_call(item)) is not None]
        return PlanOutcome(
            tool_calls=calls,
            plain_text=str(raw.get("plain_text") or ""),
            raw_output=str(raw.get("raw_output") or ""),
            llm_ms=float(raw.get("llm_ms") or 0.0),
            cache_hit=bool(raw.get("cache_hit", False)),
        )
    if (
        isinstance(raw, tuple)
        and len(raw) == 2
        and isinstance(raw[0], Sequence)
        and isinstance(raw[1], str)
    ):
        calls = [c for item in raw[0] if (c := _coerce_tool_call(item)) is not None]
        return PlanOutcome(tool_calls=calls, plain_text=raw[1])
    if isinstance(raw, Sequence) and not isinstance(raw, (str, bytes)):
        calls = [c for item in raw if (c := _coerce_tool_call(item)) is not None]
        return PlanOutcome(tool_calls=calls)
    # Duck-typed GenerationResult from core.mlx_brain
    raw_calls = getattr(raw, "tool_calls", None)
    if raw_calls is not None:
        calls = [c for item in raw_calls if (c := _coerce_tool_call(item)) is not None]
        return PlanOutcome(
            tool_calls=calls,
            plain_text=str(getattr(raw, "plain_text", "") or ""),
            raw_output=str(getattr(raw, "raw_output", "") or ""),
            llm_ms=float(getattr(raw, "llm_ms", 0.0) or 0.0),
            cache_hit=bool(getattr(raw, "cache_hit", False)),
        )
    return PlanOutcome()


def _coerce_step_record(
    item: StepRecord | Mapping[str, Any],
    *,
    default_step: int = 1,
    default_iteration: int = 1,
    default_tool: str = "",
    default_args: Mapping[str, Any] | None = None,
    elapsed_ms: float = 0.0,
) -> StepRecord:
    if isinstance(item, StepRecord):
        return item
    tool = str(item.get("tool") or item.get("name") or default_tool).strip()
    raw_args = item.get("args")
    if raw_args is None:
        raw_args = item.get("arguments")
    args = dict(raw_args) if isinstance(raw_args, Mapping) else dict(default_args or {})
    raw_status = str(item.get("status") or "").strip().lower()
    if "ok" in item:
        ok = bool(item["ok"])
    else:
        ok = raw_status in {"", "ok", "success"}
    if not raw_status:
        status = "ok" if ok else "error"
    else:
        status = raw_status
    if status in _TERMINAL_SECURITY_STATUSES:
        ok = False
    detail = str(item.get("detail") or item.get("error") or item.get("reason") or "").strip()
    ms = float(item.get("ms") if item.get("ms") is not None else elapsed_ms)
    recoverable = (
        bool(item["recoverable"])
        if "recoverable" in item
        else (not ok and is_recoverable_error(tool, detail, status))
    )
    recovered = bool(item.get("recovered", False))
    return StepRecord(
        step=int(item.get("step") or default_step),
        iteration=int(item.get("iteration") or default_iteration),
        tool=tool,
        args=args,
        ok=ok,
        status=status,
        detail=detail,
        ms=ms,
        recoverable=recoverable,
        recovered=recovered,
        raw_result=dict(item),
    )


def canonical_action_fingerprint(tool: str, args: Mapping[str, Any]) -> tuple[str, str]:
    """Build a canonical hashable fingerprint for duplicate-call detection."""
    normalized: dict[str, Any] = {}
    for key in sorted(args.keys()):
        val = args[key]
        if isinstance(val, str):
            normalized[key] = " ".join(val.strip().lower().split())
        elif isinstance(val, list):
            normalized[key] = [
                " ".join(v.strip().lower().split()) if isinstance(v, str) else v for v in val
            ]
        else:
            normalized[key] = val
    return (tool.strip().lower(), json.dumps(normalized, sort_keys=True, separators=(",", ":")))


# ---------------------------------------------------------------------------
# Error Classification
# ---------------------------------------------------------------------------

_NON_RECOVERABLE_ERROR_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\btcc\s+permission\s+denied\b", re.I),
    re.compile(r"\bpermission\s+denied\b", re.I),
    re.compile(r"\bscreen_recording_permission_missing\b", re.I),
    re.compile(r"\baccessibility\s+permission\b", re.I),
    re.compile(r"\bpath_outside_allowlist\b", re.I),
    re.compile(r"\bpii_scrub_blocked\b", re.I),
    re.compile(r"\bunsafe_url_scheme\b", re.I),
    re.compile(r"\bescalate_sensitive_context\b", re.I),
    re.compile(r"\bnot\s+installed\b", re.I),
    re.compile(r"\bfile\s+does\s+not\s+exist\b", re.I),
    re.compile(r"\bapplication\s+not\s+found\b", re.I),
    re.compile(r"\bunknown\s+tool\b", re.I),
    re.compile(
        r"\bunsupported\s+(?:native\s+tool|setting|media\s+action|scroll\s+direction)\b", re.I
    ),
    re.compile(r"\bno\s+displays\s+available\b", re.I),
    re.compile(r"\bdefault\s+audio\s+output\s+device\s+unavailable\b", re.I),
)

_RECOVERABLE_ERROR_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bno\s+accessible\s+window\b", re.I),
    re.compile(r"\bwindow\s+not\s+found\b", re.I),
    re.compile(r"\bwindow_not_found\b", re.I),
    re.compile(r"\bno\s+target\s+application\b", re.I),
    re.compile(r"\btop-level\s+menu\s+not\s+found\b", re.I),
    re.compile(r"\bmenu_not_found\b", re.I),
    re.compile(r"\bmenu\s+item\s+not\s+found\b", re.I),
    re.compile(r"\bmenu_item_not_found\b", re.I),
    re.compile(r"\bmenubar_unavailable\b", re.I),
    re.compile(r"\belement\s+not\s+found\b", re.I),
    re.compile(r"\bunknown\s+element\s+ref\b", re.I),
    re.compile(r"\bnot\s+present\s+in\s+the\s+active\s+screen\s+snapshot\b", re.I),
    re.compile(r"\bstale\b", re.I),
    re.compile(r"\bempty\s+rect\b", re.I),
    re.compile(r"\baxpress\s+failed\b", re.I),
    re.compile(r"\bax_arrange_failed\b", re.I),
    re.compile(r"\bapplication\s+not\s+running\b", re.I),
    re.compile(r"\bnot\s+running\b", re.I),
    re.compile(r"\bhid_media_key_failed\b", re.I),
    re.compile(r"\btimed?\s*out\b", re.I),
    re.compile(r"\bnot\s+ready\b", re.I),
    re.compile(r"\bno\s+focused\b", re.I),
    re.compile(r"\binvalid\s+menu\s+path\b", re.I),
)


_PHANTOM_REF_ERROR_RE = re.compile(
    r"(?:\bunknown\s+element\s+ref\b|\bnot\s+present\s+in\s+the\s+active\s+screen\s+snapshot\b|\bnot\s+in\s+snapshot\b)",
    re.I,
)
_REF_TARGET_TOOLS: frozenset[str] = frozenset({"click", "type_text"})


def _is_phantom_ref_error(tool: str, detail: str) -> bool:
    """Return True if a click/type_text failure indicates a non-existent snapshot ref."""
    if tool not in _REF_TARGET_TOOLS:
        return False
    return bool(_PHANTOM_REF_ERROR_RE.search(detail or ""))


def _is_ref_in_snapshot(ref: str, screen: ScreenSnapshot) -> bool:
    """Return True if `ref` exists in `screen.elements`."""
    clean_ref = ref.strip()
    if not clean_ref or not screen.elements:
        return False
    return any(el.ref == clean_ref for el in screen.elements)


def _screen_fingerprint(
    screen: ScreenSnapshot,
) -> tuple[str, str, str, int, tuple[tuple[str, str, str], ...]]:
    """Lightweight fingerprint of a ScreenSnapshot to detect UI state transitions."""
    elem_sig = tuple((el.ref, el.role, el.title) for el in screen.elements[:32])
    return (
        screen.front_app.strip().lower(),
        screen.window_title.strip(),
        screen.active_url.strip(),
        len(screen.elements),
        elem_sig,
    )


def is_recoverable_error(tool: str, detail: str, status: str = "error") -> bool:
    """Return True if a failed tool call can plausibly recover after a screen refresh / replan."""
    norm_status = status.strip().lower()
    if norm_status in _TERMINAL_SECURITY_STATUSES:
        return False
    text = detail.strip()
    if not text:
        return tool in {"click", "type_text", "invoke_menu", "arrange_window", "media_control"}
    for pat in _NON_RECOVERABLE_ERROR_PATTERNS:
        if pat.search(text):
            return False
    for pat in _RECOVERABLE_ERROR_PATTERNS:
        if pat.search(text):
            return True
    return False


# ---------------------------------------------------------------------------
# Compound Utterance & Clause Intent Analysis
# ---------------------------------------------------------------------------

_CONNECTOR_SPLIT_RE = re.compile(
    r"(?:\s*;\s*|\s*,\s*(?:and\s+then|then|and)\s+|\s+(?:and\s+then|then|after\s+that)\s+|\s+and\s+)",
    re.I,
)

# Leading action starters that confirm a post-"and" segment is a distinct goal clause
# (prevents false splits on nouns like "buy milk and eggs" or "Tom and Jerry").
_CLAUSE_ACTION_START_RE = re.compile(
    r"^(?:please\s+|also\s+|just\s+|now\s+)?"
    r"(?:open|launch|start|switch\s+to|focus|go\s+to|navigate\s+to|visit|"
    r"play|pause|resume|stop|skip|next|previous|"
    r"write|type|enter|dictate|create|make|add|draft|note|jot|compose|reply|send|"
    r"read|summarize|tell\s+me|check|show\s+me|what(?:'s|\s+is)|who|look\s+at|"
    r"click|tap|press|hit|select|choose|pick|submit|"
    r"search|find|look\s+up|google|youtube|"
    r"scroll|swipe|page\s+(?:up|down)|"
    r"put|snap|move|tile|place|arrange|maximize|center|resize|"
    r"set|turn|toggle|mute|unmute|enable|disable|"
    r"remind|schedule|book|close|quit|export|save|print|copy|paste|refresh|reload)\b",
    re.I,
)

# Secondary layout clause without repeated verb, e.g. "Chrome on the left and Notes on the right".
_IMPLICIT_LAYOUT_CLAUSE_RE = re.compile(
    r"^(?:put\s+|snap\s+|move\s+|place\s+)?[A-Za-z0-9 ._-]{1,32}\s+"
    r"(?:on\s+the\s+|to\s+the\s+)?(?:left(?:\s+half)?|right(?:\s+half)?|center|full\s*screen|maximized?|next\s+(?:display|screen|monitor))\b",
    re.I,
)

_CLAUSE_INTENT_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "read_screen",
        re.compile(
            r"\b(?:read|summarize|check|tell\s+me|what(?:'s|\s+is))\b.*\b(?:screen|mail|e-?mail|e-?mails|inbox|message|messages|note|page|window|tab|it|that)\b"
            r"|\bread\s+(?:my\s+|the\s+)?(?:last|latest|newest|top|first|unread)\b"
            r"|\bwho\s+(?:just\s+)?(?:e-?mailed|mailed|sent\s+(?:me\s+)?(?:an?\s+|the\s+|my\s+)?(?:last\s+|latest\s+)?(?:e-?mail|mail|message))\b",
            re.I,
        ),
    ),
    (
        "arrange_window",
        re.compile(
            r"\b(?:put|snap|move|tile|place|arrange|maximize|center)\b.*"
            r"\b(?:left|right|half|maximize|center|next\s+(?:display|screen|monitor))\b"
            r"|^[A-Za-z0-9 ._-]{1,32}\s+(?:on\s+the\s+|to\s+the\s+)?"
            r"(?:left|right|center|next\s+(?:display|screen|monitor))\b",
            re.I,
        ),
    ),
    (
        "media",
        re.compile(
            r"\b(?:play|pause|resume|skip|next\s+(?:song|track)|previous\s+(?:song|track)|toggle\s+(?:music|playback))\b",
            re.I,
        ),
    ),
    (
        "write_note",
        re.compile(
            r"\b(?:write|type|create|make|add|draft|jot|dictate)\b.*\b(?:note|list|memo|text|something|about|saying|that)\b"
            r"|^(?:write|type|enter|dictate)\s+\S+",
            re.I,
        ),
    ),
    (
        "click",
        re.compile(r"\b(?:click|tap|select|choose|pick|hit)\s+(?:on\s+)?\S+", re.I),
    ),
    (
        "search",
        re.compile(r"\b(?:search|look\s+up|find|google)\b", re.I),
    ),
    (
        "open_url",
        re.compile(
            r"\b(?:go\s+to|navigate\s+to|visit)\s+\S+|https?://|\b\w+\.(?:com|org|net|io|dev|ai)\b",
            re.I,
        ),
    ),
    (
        "scroll",
        re.compile(r"\bscroll\s+(?:up|down|left|right)\b", re.I),
    ),
    (
        "press_keys",
        re.compile(
            r"\b(?:press|hit)\s+(?:cmd|command|ctrl|control|alt|option|shift|return|enter|escape|tab|space)\b",
            re.I,
        ),
    ),
    (
        "invoke_menu",
        re.compile(r"\b(?:menu|export\s+as|file\s+menu|edit\s+menu)\b", re.I),
    ),
    (
        "volume",
        re.compile(r"\b(?:volume|mute|unmute|louder|quieter)\b", re.I),
    ),
    (
        "toggle",
        re.compile(
            r"\b(?:dark\s+mode|light\s+mode|do\s+not\s+disturb|dnd|wi-?fi|bluetooth|night\s+shift)\b",
            re.I,
        ),
    ),
    (
        "timer",
        re.compile(r"\b(?:timer|countdown|alarm)\b", re.I),
    ),
    (
        "reminder",
        re.compile(r"\b(?:remind|reminder)\b", re.I),
    ),
    (
        "event",
        re.compile(r"\b(?:calendar|schedule|meeting|event)\b", re.I),
    ),
    (
        "open_app",
        re.compile(r"\b(?:open|launch|start|switch\s+to|focus)\s+\S+", re.I),
    ),
)

_INTENT_SATISFIED_BY_TOOLS: dict[str, frozenset[str]] = {
    "open_app": frozenset({"open_app", "open_url", "open_file"}),
    "open_url": frozenset({"open_url", "web_search"}),
    "media": frozenset({"media_control", "click", "press_keys"}),
    "write_note": frozenset({"create_note", "type_text"}),
    "click": frozenset({"click", "invoke_menu", "press_keys"}),
    "search": frozenset({"web_search", "web_answer", "find_files", "type_text"}),
    "arrange_window": frozenset({"arrange_window"}),
    "scroll": frozenset({"scroll"}),
    "press_keys": frozenset({"press_keys"}),
    "invoke_menu": frozenset({"invoke_menu", "press_keys"}),
    "volume": frozenset({"set_volume"}),
    "toggle": frozenset({"system_toggle"}),
    "timer": frozenset({"start_timer"}),
    "reminder": frozenset({"create_reminder"}),
    "event": frozenset({"create_event"}),
    "read_screen": frozenset({"web_answer", "escalate"}),
}

# Higher-level tools that already subsume a preceding "open <App>" clause.
_OPEN_SUBSUMING_TOOLS: frozenset[str] = frozenset(
    {"create_note", "create_reminder", "create_event", "web_search", "open_url", "arrange_window"}
)


def extract_utterance_clauses(utterance: str) -> list[str]:
    """Split a compound utterance into distinct actionable clauses without false splits."""
    cleaned = " ".join(utterance.strip().split())
    if not cleaned:
        return []

    raw_parts = [p.strip(" ,;.") for p in _CONNECTOR_SPLIT_RE.split(cleaned) if p.strip(" ,;.")]
    if len(raw_parts) <= 1:
        return [cleaned]

    clauses: list[str] = [raw_parts[0]]
    for part in raw_parts[1:]:
        is_actionable = bool(
            _CLAUSE_ACTION_START_RE.match(part) or _IMPLICIT_LAYOUT_CLAUSE_RE.match(part)
        )
        if is_actionable:
            clauses.append(part)
        else:
            clauses[-1] = f"{clauses[-1]} and {part}"
    return clauses


def _classify_clause_intent(clause: str) -> str:
    for intent, pat in _CLAUSE_INTENT_RULES:
        if pat.search(clause):
            return intent
    return "generic_action"


def _unfulfilled_clauses(
    utterance: str, succeeded_steps: Sequence[StepRecord]
) -> list[tuple[str, str]]:
    """Return `(clause_text, intent)` pairs not yet fulfilled by `succeeded_steps`."""
    clauses = extract_utterance_clauses(utterance)
    if len(clauses) <= 1:
        return []

    # Build multiset of succeeded tool names so repeated intents (e.g., 2 arrange_window)
    # require matching multiplicity.
    tool_counts: dict[str, int] = {}
    for st in succeeded_steps:
        tool_counts[st.tool] = tool_counts.get(st.tool, 0) + 1

    classified = [(c, _classify_clause_intent(c)) for c in clauses]
    remaining_counts = dict(tool_counts)
    unfulfilled: list[tuple[str, str]] = []

    # First match non-open_app clauses so a subsuming tool (e.g. create_note) consumes first.
    matched_indices: set[int] = set()
    for idx, (_clause, intent) in enumerate(classified):
        if intent == "open_app":
            continue
        allowed_tools = _INTENT_SATISFIED_BY_TOOLS.get(intent, frozenset())
        for tool_name in allowed_tools:
            if remaining_counts.get(tool_name, 0) > 0:
                remaining_counts[tool_name] -= 1
                matched_indices.add(idx)
                break
        else:
            if intent == "generic_action" and len(succeeded_steps) >= len(clauses):
                matched_indices.add(idx)

    # Next match open_app clauses (either directly via open_app/open_url, or subsumed when a later
    # action clause already succeeded via a self-opening tool like create_note / web_search).
    has_subsuming = any(st.tool in _OPEN_SUBSUMING_TOOLS for st in succeeded_steps)
    for idx, (_clause, intent) in enumerate(classified):
        if intent != "open_app":
            continue
        allowed_tools = _INTENT_SATISFIED_BY_TOOLS["open_app"]
        for tool_name in allowed_tools:
            if remaining_counts.get(tool_name, 0) > 0:
                remaining_counts[tool_name] -= 1
                matched_indices.add(idx)
                break
        else:
            if has_subsuming and len(matched_indices) >= len(clauses) - 1:
                matched_indices.add(idx)

    for idx, pair in enumerate(classified):
        if idx not in matched_indices:
            unfulfilled.append(pair)
    return unfulfilled


def infer_remaining_goal(utterance: str, step_results: Sequence[Any]) -> str | None:
    """Return a concise hint for the next unfulfilled clause in a compound utterance, if any."""
    records = [_coerce_step_record(r, default_step=i) for i, r in enumerate(step_results, 1)]
    succeeded = [r for r in records if r.ok]
    unfulfilled = _unfulfilled_clauses(utterance, succeeded)
    if not unfulfilled:
        return None
    clause_text = unfulfilled[0][0].strip()
    return clause_text[:60]


# ---------------------------------------------------------------------------
# Requirement 1: Fast Path vs. Multi-Step Decision
# ---------------------------------------------------------------------------


def needs_multi_step(
    utterance: str,
    planned_tools: Sequence[Any],
    step_results: Sequence[Any],
) -> bool:
    """Decide whether execution must continue into another Observe->Plan->Act iteration.

    Returns False on single-step atomic commands that succeeded (zero extra LLM calls)
    and on security blocks / human confirmation gates.
    Returns True when:
      a) A compound / multi-stage goal still has unfulfilled clauses.
      b) A step failed with a recoverable error (not yet recovered).
      c) A navigation/open action (`open_app`, `open_url`, `click`) completed as an
         intermediate step of a multi-stage goal.
    """
    records = [_coerce_step_record(r, default_step=i) for i, r in enumerate(step_results, 1)]
    planned = [c for item in planned_tools if (c := _coerce_tool_call(item)) is not None]

    if not records and not planned:
        return False

    # Never loop around security blocks or human confirmations.
    if any(r.status in _TERMINAL_SECURITY_STATUSES for r in records):
        return False

    # Identify unrecovered failures.
    succeeded_tools_after: set[str] = set()
    unrecovered_recoverable = False
    unrecovered_fatal = False
    unrecovered_phantom_refs = 0
    saw_later_success = False
    for r in reversed(records):
        if r.ok:
            succeeded_tools_after.add(r.tool)
            saw_later_success = True
        elif r.recovered or bool(
            _RECOVERY_EQUIVALENT_TOOLS.get(r.tool, frozenset({r.tool})) & succeeded_tools_after
        ):
            continue
        else:
            if not saw_later_success and _is_phantom_ref_error(r.tool, r.detail):
                unrecovered_phantom_refs += 1
            if r.recoverable or is_recoverable_error(r.tool, r.detail, r.status):
                unrecovered_recoverable = True
            else:
                unrecovered_fatal = True

    # Phantom-ref circuit breaker: stop after at most 1 retry on repeated unknown refs.
    if unrecovered_phantom_refs >= 2:
        return False

    if unrecovered_recoverable:
        return True
    if unrecovered_fatal:
        return False

    # All executed steps succeeded (or recovered): check compound utterance fulfillment.
    succeeded = [r for r in records if r.ok]
    unfulfilled = _unfulfilled_clauses(utterance, succeeded)
    if unfulfilled:
        return True

    # Single-step atomic command succeeded cleanly -> fast path, zero extra LLM call.
    return False


# ---------------------------------------------------------------------------
# Requirement 2: Compact Loop Context Formatter (<= 180 chars added)
# ---------------------------------------------------------------------------


def _compact_step_token(rec: StepRecord) -> str:
    tool = rec.tool
    args = rec.args
    arg_str = ""
    if tool == "open_app":
        arg_str = str(args.get("app", ""))
    elif tool == "quit_app":
        arg_str = str(args.get("app", ""))
    elif tool == "arrange_window":
        app = str(args.get("app", "")).strip()
        layout = str(args.get("layout", "")).strip()
        arg_str = f"{app}:{layout}" if app else layout
    elif tool in {"click", "type_text"}:
        arg_str = str(args.get("ref", ""))
    elif tool == "media_control":
        arg_str = str(args.get("action", ""))
    elif tool == "set_volume":
        arg_str = f"muted={args['muted']}" if "muted" in args else str(args.get("level", ""))
    elif tool == "system_toggle":
        arg_str = f"{args.get('setting', '')}={args.get('state', '')}"
    elif tool == "invoke_menu":
        path = args.get("path")
        arg_str = ">".join(str(p) for p in path) if isinstance(path, list) else ""
    elif tool == "open_url":
        parsed = urlparse(str(args.get("url", "")))
        arg_str = parsed.netloc or str(args.get("url", ""))
    elif tool == "web_search":
        arg_str = f"{args.get('site', '')}:{args.get('query', '')}"
    elif tool in {"create_note", "create_reminder", "create_event"}:
        arg_str = str(args.get("title", ""))
    elif tool == "start_timer":
        arg_str = f"{args.get('duration_sec', '')}s"
    elif tool == "press_keys":
        arg_str = str(args.get("keys", ""))
    elif tool == "scroll":
        arg_str = str(args.get("direction", ""))
    elif args:
        first_val = next(iter(args.values()))
        arg_str = str(first_val)

    safe_arg = strip_invisible_and_control(arg_str).replace('"', "'").replace(",", ";")[:20]
    if rec.ok:
        outcome = "ok"
    elif rec.status in _TERMINAL_SECURITY_STATUSES:
        outcome = rec.status
    else:
        outcome = "err"
    return f"{rec.step}:{tool}({safe_arg})={outcome}"


def _clean_ctx_val(text: str, max_len: int) -> str:
    cleaned = strip_invisible_and_control(text).replace('"', "'")
    if len(cleaned) > max_len:
        if max_len <= 3:
            return cleaned[:max_len]
        return cleaned[: max_len - 1].rstrip() + "…"
    return cleaned


def format_loop_context(
    base_context: str,
    step_history: Sequence[Any],
    last_error: str | None = None,
    remaining_hint: str | None = None,
) -> str:
    """Append compact `steps_done="..."` and optional `last_err="..."` (<= 180 chars added)."""
    base = base_context.rstrip()
    records = [_coerce_step_record(r, default_step=i) for i, r in enumerate(step_history, 1)]
    clean_err = _clean_ctx_val(last_error, 64) if last_error else ""
    clean_rem = _clean_ctx_val(remaining_hint, 36) if remaining_hint else ""

    if not records and not clean_err and not clean_rem:
        return base

    def _assemble(tokens: list[str], err_txt: str, rem_txt: str) -> str:
        parts: list[str] = []
        if tokens:
            parts.append(f'steps_done="{",".join(tokens)}"')
        if err_txt:
            parts.append(f'last_err="{err_txt}"')
        if rem_txt:
            parts.append(f'next="{rem_txt}"')
        return (" " + " ".join(parts)) if parts else ""

    tokens = [_compact_step_token(r) for r in records]
    suffix = _assemble(tokens, clean_err, clean_rem)
    if len(suffix) <= MAX_LOOP_CONTEXT_CHARS:
        return base + suffix

    # 1. Trim remaining hint first if over budget.
    if clean_rem:
        clean_rem = ""
        suffix = _assemble(tokens, clean_err, clean_rem)
        if len(suffix) <= MAX_LOOP_CONTEXT_CHARS:
            return base + suffix

    # 2. Keep most recent steps if history is long.
    while len(tokens) > 2 and len(suffix) > MAX_LOOP_CONTEXT_CHARS:
        tokens = tokens[1:]
        suffix = _assemble(tokens, clean_err, clean_rem)
    if len(suffix) <= MAX_LOOP_CONTEXT_CHARS:
        return base + suffix

    # 3. Trim last_err to fit budget cleanly while preserving closing quote.
    if clean_err:
        base_without_err = _assemble(tokens, "", "")
        avail_for_err = MAX_LOOP_CONTEXT_CHARS - len(base_without_err) - len(' last_err=""')
        if avail_for_err >= 8:
            clean_err = _clean_ctx_val(clean_err, avail_for_err)
        else:
            clean_err = ""
        suffix = _assemble(tokens, clean_err, "")
        if len(suffix) <= MAX_LOOP_CONTEXT_CHARS:
            return base + suffix

    # 4. Final hard cap on steps_done so <= MAX_LOOP_CONTEXT_CHARS is guaranteed.
    if tokens:
        avail_steps = MAX_LOOP_CONTEXT_CHARS - len(' steps_done=""')
        joined = ",".join(tokens)
        if len(joined) > avail_steps:
            joined = joined[-avail_steps:]
        suffix = f' steps_done="{joined}"'
    else:
        suffix = suffix[:MAX_LOOP_CONTEXT_CHARS]
    return base + suffix


# ---------------------------------------------------------------------------
# Requirement 3: Local Screen Reader / Summarizer (< 1 ms, 100% Offline)
# ---------------------------------------------------------------------------

_WAKE_PREFIX_RE = re.compile(r"^(?:(?:hey|hi|ok|okay)\s+)?bip[\s,:!-]+", re.I)

_APP_QUESTION_RE = re.compile(
    r"^(?:what|which)\s+(?:app|application|program|window)\s+(?:is\s+(?:open|active|focused|in\s+front|running)|am\s+i\s+(?:in|using|on))\b"
    r"|^(?:where\s+am\s+i)\??$",
    re.I,
)

_INVOICE_DUE_QUESTION_RE = re.compile(
    r"(?:"
    r"\bwhen\s+(?:is|are)\s+(?:(?:this|the|my|that)\s+)?(?:invoice|bill|rechnung|payment|receipt|it)\s+due\b"
    r"|\bwhen\s+is\s+(?:the\s+|this\s+|my\s+)?(?:(?:invoice|bill|payment)\s+)?due\s+date\b"
    r"|\bwhen\s+is\s+this\s+due\b"
    r"|\b(?:what(?:'s|\s+is)|tell\s+me|check)\s+(?:(?:the|this|my)\s+)?(?:(?:invoice|bill|payment)\s+)?due\s+date\b"
    r"|\bdue\s+date\s+(?:of|for|on)\s+(?:this|the|my)\s+(?:invoice|bill|receipt|document)\b"
    r"|\bwann\s+ist\s+(?:die|diese|meine)\s+rechnung\s+f[äa]llig\b"
    r"|\b(?:(?:was|wann)\s+ist\s+das\s+f[äa]lligkeitsdatum|bis\s+wann\s+(?:ist\s+(?:die|diese)\s+rechnung\s+zahlbar|muss\s+ich\s+(?:das\s+)?(?:bezahlen|zahlen)))\b"
    r")",
    re.I,
)

_INVOICE_AMOUNT_QUESTION_RE = re.compile(
    r"(?:"
    r"\bhow\s+much\s+(?:is|does)\s+(?:this|the|my|that)\s+(?:invoice|bill|receipt|total|payment)(?:\s+(?:cost|for|due))?\b"
    r"|\bhow\s+much\s+(?:is\s+due|do\s+i\s+owe)\b"
    r"|\b(?:what(?:'s|\s+is)|tell\s+me|check)\s+(?:the\s+)?(?:(?:invoice|bill|receipt)\s+)?(?:grand\s+total|total(?:\s+(?:amount|due|cost|price))?|amount\s+due|balance\s+due|sum(?:\s+due)?)(?:\s+(?:on|of|for)\s+(?:this|the|my)\s+(?:invoice|bill|receipt|screen|page))?\b"
    r"|\b(?:wie\s+hoch\s+ist\s+(?:die|diese)\s+rechnung|was\s+ist\s+der\s+(?:gesamtbetrag|endbetrag|rechnungsbetrag)|wie\s+viel\s+(?:kostet|muss\s+ich\s+zahlen))\b"
    r")",
    re.I,
)

_SCREEN_READ_QUESTION_RE = re.compile(
    r"^(?:"
    r"what(?:'s|\s+is|\s+are)\s+(?:currently\s+)?on\s+(?:my\s+|the\s+)?screen\b"
    r"|what\s+(?:do|can)\s+you\s+see(?:\s+on\s+(?:my\s+|the\s+)?screen)?\b"
    r"|read\s+(?:me\s+)?(?:my\s+|the\s+)?screen\b"
    r"|describe\s+(?:my\s+|the\s+)?screen\b"
    r"|summarize\s+(?:my\s+|the\s+)?(?:screen|window|page)\b"
    r"|what(?:'s|\s+is)\s+(?:open|shown|showing|displayed)\s+(?:on\s+(?:my\s+|the\s+)?screen|right\s+now)\b"
    r")",
    re.I,
)

_EMAIL_READ_QUESTION_RE = re.compile(
    r"^(?:"
    r"(?:read|check|summarize|tell\s+me)\s+(?:me\s+)?(?:my\s+|the\s+)?(?:last|latest|newest|top|first|recent|unread)\s+(?:e-?mail|mail|message)\b"
    r"|(?:read|check)\s+(?:my\s+)?(?:inbox|e-?mails?|mail)\b"
    r"|what(?:'s|\s+is)\s+(?:my\s+|the\s+)?(?:last|latest|newest|top|first|unread)\s+(?:e-?mail|mail|message)\b"
    r"|what(?:'s|\s+is)\s+in\s+my\s+inbox\b"
    r"|what\s+does\s+(?:my\s+|the\s+)?(?:last|latest|top)?\s*(?:e-?mail|mail|message)\s+say\b"
    r"|who\s+(?:just\s+)?(?:e-?mailed|mailed|messaged)\s+me\b"
    r"|who\s+sent\s+(?:me\s+)?(?:the\s+|my\s+)?(?:last|latest|newest|recent|an?)\s+(?:e-?mail|mail|message)\b"
    r")",
    re.I,
)

_NAV_PREFIX_RE = re.compile(
    r"^(?:please\s+)?(?:open|launch|go\s+to|switch\s+to|visit|navigate\s+to)\s+.+?\s+(?:and|then)\s+",
    re.I,
)

_SENSITIVE_PII_LABELS: frozenset[str] = frozenset({"iban", "ssn", "credit_card"})
_INVOICE_SENSITIVE_PII_LABELS: frozenset[str] = frozenset({"iban", "ssn", "credit_card", "email"})
_IBAN_WORD_RE = re.compile(r"\biban\b", re.I)

_DUE_KEYWORD_RE = re.compile(
    r"\b(?:payment\s+due|due\s+date|due(?:\s+(?:by|on))?|payable\s+(?:by|on|before)|pay\s+by|"
    r"f[äa]llig(?:keitsdatum)?(?:\s+am)?|zahlbar\s+bis|zahlungsziel)\b",
    re.I,
)
_NON_DUE_DATE_LABEL_RE = re.compile(
    r"\b(?:invoice\s+date|issue(?:d)?\s+date|date\s+issued|rechnungsdatum|ausstellungsdatum|"
    r"created|modified|departure|arrival|date\s+of\s+birth)\b",
    re.I,
)
_INVOICE_DOC_CUE_RE = re.compile(
    r"\b(?:invoice|rechnung|bill|receipt|amount\s+due|balance\s+due|total|gesamt(?:betrag|summe)?|"
    r"endbetrag|summe|vat|mwst|ust|zahlbar|f[äa]llig|payable|settled|paid)\b",
    re.I,
)
_PAID_STATUS_RE = re.compile(
    r"\b(?:paid(?:\s+in\s+full)?|already\s+paid|total\s+settled|settled|bezahlt)\b",
    re.I,
)
_RECEIPT_DATE_PREF_RE = re.compile(
    r"\b(?:departure|settled|paid|invoice\s+date|issue(?:d)?\s+date|date)\b",
    re.I,
)

_MONTHS_EN_DE = (
    r"(?:Jan(?:uary|uar)?|Feb(?:ruary|ruar)?|Mar(?:ch)?|M[äa]rz|Apr(?:il)?|May|Mai|"
    r"Jun(?:e|i)?|Jul(?:y|i)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Okt(?:ober)?|"
    r"Nov(?:ember)?|Dec(?:ember)?|Dez(?:ember)?)"
)
_WEEKDAYS_EN_DE = (
    r"(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday|"
    r"Montag|Dienstag|Mittwoch|Donnerstag|Freitag|Samstag|Sonntag)"
)
_DATE_VALUE_RE = re.compile(
    rf"(?:"
    rf"\b{_WEEKDAYS_EN_DE},?\s+{_MONTHS_EN_DE}\.?\s+\d{{1,2}}(?:st|nd|rd|th)?(?:,?\s+20\d{{2}})?\b"
    rf"|\b{_WEEKDAYS_EN_DE},?\s+\d{{1,2}}\.?\s+{_MONTHS_EN_DE}\.?(?:\s+20\d{{2}})?\b"
    rf"|\b20\d{{2}}[-/]\d{{1,2}}[-/]\d{{1,2}}\b"
    rf"|\b\d{{1,2}}\.\d{{1,2}}\.(?:20\d{{2}}|\d{{2}})\b"
    rf"|\b\d{{1,2}}/\d{{1,2}}/(?:20\d{{2}}|\d{{2}})\b"
    rf"|\b{_MONTHS_EN_DE}\.?\s+\d{{1,2}}(?:st|nd|rd|th)?(?:,?\s+20\d{{2}})?\b"
    rf"|\b\d{{1,2}}\.?\s+{_MONTHS_EN_DE}\.?(?:\s+20\d{{2}})?\b"
    rf"|\b{_WEEKDAYS_EN_DE}\b"
    rf")",
    re.I,
)
_RELATIVE_DUE_RE = re.compile(
    r"\b(?:within\s+\d+\s+days?|net\s+\d+|upon\s+receipt|immediately|sofort|in\s+\d+\s+tagen)\b",
    re.I,
)

_TOTAL_KEYWORD_RE = re.compile(
    r"(?<!sub)(?<!sub-)(?<!sub\s)\b(?:grand\s+total|total(?:\s+(?:amount|due|settled|payable|price))?|"
    r"amount\s+due|balance\s+due|gesamt(?:betrag|summe)?|endbetrag|(?<!zwischen)summe|"
    r"rechnungsbetrag|zu\s+zahlen(?:der\s+betrag)?)\b",
    re.I,
)
_AMOUNT_VALUE_RE = re.compile(
    r"(?:"
    r"(?:[€$£]|(?:EUR|USD|GBP|CHF)\b)\s*\d+(?:[.,]\d{3})*(?:[.,]\d{1,2})?"
    r"|\b\d+(?:[.,]\d{3})*(?:[.,]\d{1,2})?\s*(?:[€$£]|(?:EUR|USD|GBP|CHF)\b)"
    r")",
    re.I,
)
_PLAIN_DECIMAL_RE = re.compile(r"\b\d{1,3}(?:[.,]\d{3})*[.,]\d{2}\b")
_CURRENCY_UNIT_RE = re.compile(r"([€$£]|\b(?:EUR|USD|GBP|CHF)\b)")

_EMAIL_APPS: frozenset[str] = frozenset(
    {
        "mail",
        "apple mail",
        "gmail",
        "spark",
        "outlook",
        "microsoft outlook",
        "thunderbird",
        "mimestream",
        "airmail",
        "superhuman",
        "canary mail",
        "edison mail",
        "hey",
    }
)
_BROWSER_APPS: frozenset[str] = frozenset(
    {
        "google chrome",
        "chrome",
        "safari",
        "arc",
        "firefox",
        "brave browser",
        "brave",
        "microsoft edge",
        "edge",
        "chromium",
        "opera",
        "vivaldi",
        "orion",
    }
)
_EMAIL_WINDOW_CUE_RE = re.compile(
    r"\b(?:gmail|inbox|mail|e-?mail|outlook|proton\s*mail|fastmail|webmail|roundcube|posteingang)\b",
    re.I,
)
_EMAIL_CHROME_TITLES: frozenset[str] = frozenset(
    {
        "compose",
        "inbox",
        "starred",
        "snoozed",
        "sent",
        "drafts",
        "more",
        "less",
        "search mail",
        "search in mail",
        "show search options",
        "back",
        "reload",
        "refresh",
        "settings",
        "quick settings",
        "apps",
        "google apps",
        "account",
        "google account",
        "menu",
        "main menu",
        "close",
        "minimize",
        "primary",
        "social",
        "promotions",
        "updates",
        "forums",
        "categories",
        "spam",
        "trash",
        "bin",
        "all mail",
        "scheduled",
        "important",
        "chats",
        "labels",
        "support",
        "select",
        "select all",
        "archive",
        "delete",
        "mark as unread",
        "mark as read",
        "report spam",
        "move to",
        "newer",
        "older",
        "reply",
        "reply all",
        "forward",
        "gmail",
        "mail",
        "calendar",
        "keep",
        "tasks",
        "contacts",
        "meet",
        "new meeting",
        "join a meeting",
        "get add-ons",
        "hide side panel",
        "show side panel",
        "not starred",
        "not important",
        "sign out",
        "active",
        "status",
        "print all",
        "in new window",
    }
)
_EMAIL_CHROME_PATTERN_RE = re.compile(
    r"^(?:"
    r"(?:inbox|starred|snoozed|sent|drafts|spam|trash|bin|all\s+mail|important|scheduled|"
    r"social|promotions|updates|forums|primary|posteingang|gesendet|entw[üu]rfe)"
    r"(?:\s*[\(\[]?\d[\d,]*[\)\]]?)?"
    r"|\d+\s*[-–—]\s*\d+\s+of\s+[\d,]+"
    r"|google\s+account\b.*"
    r"|search\s+(?:in\s+)?mail\b.*"
    r"|select\s+(?:all|none|read|unread|starred|unstarred)\b.*"
    r"|\d{1,2}:\d{2}(?:\s*[ap]\.?m\.?)?"
    r"|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\.?\s+\d{1,2}"
    r")$",
    re.I,
)

_BOILERPLATE_CHROME_TITLES: frozenset[str] = frozenset(
    {
        "close",
        "minimize",
        "zoom",
        "back",
        "forward",
        "reload",
        "refresh",
        "search",
        "menu",
        "toolbar",
        "window",
        "ok",
        "cancel",
        "more",
        "settings",
        "help",
        "file",
        "edit",
        "view",
        "format",
        "history",
        "bookmarks",
        "profiles",
        "tab",
        "tabs",
        "new tab",
        "sidebar",
        "hide sidebar",
        "show sidebar",
        "share",
        "downloads",
    }
)

_CONTENT_ROLES: frozenset[str] = frozenset(
    {
        "axstatictext",
        "statictext",
        "text",
        "heading",
        "axheading",
        "cell",
        "axcell",
        "row",
        "axrow",
        "link",
        "axlink",
        "textarea",
        "axtextarea",
        "listitem",
        "article",
        "group",
    }
)


def _is_safe_readable_text(text: str) -> bool:
    """Return False for redacted, injected, or high-sensitivity PII (IBAN/SSN/card) lines."""
    cleaned = text.strip()
    if not cleaned:
        return False
    if cleaned in {REDACTED_UNTRUSTED_TEXT, REDACTED_SECURE_FIELD}:
        return False
    if REDACTED_UNTRUSTED_TEXT in cleaned or REDACTED_SECURE_FIELD in cleaned:
        return False
    if detect_prompt_injection(cleaned):
        return False
    if _IBAN_WORD_RE.search(cleaned):
        return False
    if _SENSITIVE_PII_LABELS.intersection(detect_pii(cleaned)):
        return False
    return True


def _is_safe_invoice_text(text: str) -> bool:
    """Return False for redacted, injected, or invoice-unsafe PII (IBAN/SSN/card/email) lines."""
    if not _is_safe_readable_text(text):
        return False
    if _INVOICE_SENSITIVE_PII_LABELS.intersection(detect_pii(text)):
        return False
    return True


def _safe_invoice_lines(elements: Sequence[ScreenElement], window_title: str) -> list[str]:
    """Collect sanitized, non-redacted, non-IBAN/email invoice lines in on-screen order."""
    lines: list[str] = []
    for el in elements:
        if el.is_secure_field:
            continue
        title = el.title.strip()
        if not _is_safe_invoice_text(title):
            continue
        lines.append(title)
    if window_title and _is_safe_invoice_text(window_title):
        lines.append(window_title)
    return lines


def _extract_receipt_date(lines: Sequence[str]) -> str | None:
    """Extract a clean reference date (e.g., departure/receipt date) from sanitized lines."""
    for line in lines:
        if not _RECEIPT_DATE_PREF_RE.search(line):
            continue
        m_date = _DATE_VALUE_RE.search(line)
        if m_date:
            return m_date.group(0).strip(" .,:;")
    for line in lines:
        m_date = _DATE_VALUE_RE.search(line)
        if m_date:
            return m_date.group(0).strip(" .,:;")
    return None


def _extract_invoice_amount_value(
    elements: Sequence[ScreenElement],
    window_title: str,
) -> str | None:
    """Extract raw currency total/amount string from sanitized invoice/receipt elements."""
    lines = _safe_invoice_lines(elements, window_title)
    if not lines:
        return None

    # Pass 1: Line has a non-subtotal total keyword and a currency amount (prefer after keyword).
    for line in lines:
        m_kw = _TOTAL_KEYWORD_RE.search(line)
        if not m_kw:
            continue
        after_kw = line[m_kw.end() :]
        m_amt = _AMOUNT_VALUE_RE.search(after_kw) or _AMOUNT_VALUE_RE.search(line)
        if m_amt:
            return " ".join(m_amt.group(0).split())

    # Pass 2: Adjacent element pair (e.g., cell "Total Settled (incl. VAT)" -> cell "532.00 EUR").
    elem_lines = [
        el.title.strip()
        for el in elements
        if not el.is_secure_field and _is_safe_invoice_text(el.title)
    ]
    for idx, line in enumerate(elem_lines):
        if not _TOTAL_KEYWORD_RE.search(line):
            continue
        label_unit_m = _CURRENCY_UNIT_RE.search(line)
        for nxt in elem_lines[idx + 1 : idx + 3]:
            m_amt = _AMOUNT_VALUE_RE.search(nxt)
            if m_amt:
                return " ".join(m_amt.group(0).split())
            m_dec = _PLAIN_DECIMAL_RE.search(nxt)
            if m_dec:
                dec = m_dec.group(0)
                if label_unit_m:
                    unit = label_unit_m.group(1)
                    return f"{unit}{dec}" if unit in {"€", "$", "£"} else f"{dec} {unit}"
                return dec

    # Pass 3: Fallback to the last currency amount shown on an invoice/document screen.
    has_invoice_cue = any(_INVOICE_DOC_CUE_RE.search(line) for line in lines)
    all_amounts: list[str] = []
    for line in lines:
        for m_amt in _AMOUNT_VALUE_RE.finditer(line):
            all_amounts.append(" ".join(m_amt.group(0).split()))
    if all_amounts and (has_invoice_cue or len(all_amounts) == 1):
        return all_amounts[-1]

    return None


def _extract_invoice_due_answer(
    elements: Sequence[ScreenElement],
    window_title: str,
) -> str | None:
    """Extract due date (or honest paid/settled receipt status) from sanitized elements."""
    lines = _safe_invoice_lines(elements, window_title)
    if not lines:
        return None

    # Pass 1: Line contains both a due-date cue and an explicit date (prefer date after cue).
    for line in lines:
        m_kw = _DUE_KEYWORD_RE.search(line)
        if not m_kw:
            continue
        after_kw = line[m_kw.end() :]
        m_date = _DATE_VALUE_RE.search(after_kw) or _DATE_VALUE_RE.search(line)
        if m_date:
            due_val = m_date.group(0).strip(" .,:;")
            return f"According to the invoice on screen, it's due on {due_val}."

    # Pass 2: Adjacent element pair (e.g., label "Due Date" followed by value "December 5, 2026").
    elem_lines = [
        el.title.strip()
        for el in elements
        if not el.is_secure_field and _is_safe_invoice_text(el.title)
    ]
    for idx, line in enumerate(elem_lines):
        if not _DUE_KEYWORD_RE.search(line):
            continue
        for nxt in elem_lines[idx + 1 : idx + 3]:
            m_date = _DATE_VALUE_RE.search(nxt)
            if m_date:
                due_val = m_date.group(0).strip(" .,:;")
                return f"According to the invoice on screen, it's due on {due_val}."
            m_rel = _RELATIVE_DUE_RE.search(nxt)
            if m_rel:
                rel_val = m_rel.group(0).strip(" .,:;")
                return f"According to the invoice on screen, it's due {rel_val}."

    # Pass 3: Same line has a due-date cue and a relative due phrase (e.g. "Due within 14 days").
    for line in lines:
        if not _DUE_KEYWORD_RE.search(line):
            continue
        m_rel = _RELATIVE_DUE_RE.search(line)
        if m_rel:
            rel_val = m_rel.group(0).strip(" .,:;")
            return f"According to the invoice on screen, it's due {rel_val}."

    has_invoice_cue = any(_INVOICE_DOC_CUE_RE.search(line) for line in lines)

    # Pass 3b: Already-paid / settled receipt with no future due date (e.g. travel receipt).
    if has_invoice_cue and any(_PAID_STATUS_RE.search(line) for line in lines):
        amount = _extract_invoice_amount_value(elements, window_title)
        rec_date = _extract_receipt_date(lines)
        if amount and rec_date:
            return f"This receipt is already marked paid — total settled is {amount} ({rec_date})."
        if amount:
            return f"This receipt is already marked paid — total settled is {amount}."
        if rec_date:
            return f"This receipt is already marked paid ({rec_date}), so no payment is due."
        return "This receipt is already marked paid, so no payment is due."

    # Pass 4: Fallback on invoice-like screens with an unlabeled date (never issue/departure).
    if has_invoice_cue:
        for line in lines:
            if _NON_DUE_DATE_LABEL_RE.search(line):
                continue
            m_date = _DATE_VALUE_RE.search(line)
            if m_date:
                due_val = m_date.group(0).strip(" .,:;")
                return f"According to the invoice on screen, it's due on {due_val}."

        # Pass 5: Invoice/receipt with a visible total amount but no listed due date.
        amount = _extract_invoice_amount_value(elements, window_title)
        if amount:
            rec_date = _extract_receipt_date(lines)
            if rec_date:
                return (
                    f"No due date is listed on this invoice — "
                    f"the total shown is {amount} ({rec_date})."
                )
            return f"No due date is listed on this invoice — the total shown is {amount}."

    return None


def _extract_invoice_amount_answer(
    elements: Sequence[ScreenElement],
    window_title: str,
) -> str | None:
    """Extract a total / amount due from sanitized invoice/document elements in <1 ms."""
    amount = _extract_invoice_amount_value(elements, window_title)
    if amount is None:
        return None
    return f"The total shown on screen is {amount}."


def _is_email_chrome_label(title: str) -> bool:
    """Return True if a label is generic browser or Gmail/Mail navigation chrome."""
    low = title.strip().lower()
    if low in _EMAIL_CHROME_TITLES or low in _BOILERPLATE_CHROME_TITLES:
        return True
    return bool(_EMAIL_CHROME_PATTERN_RE.match(low))


def _is_email_context(
    front_app: str,
    window_title: str,
    elements: Sequence[ScreenElement],
) -> bool:
    """Return True when the active window is Mail, Gmail, or a browser displaying email."""
    app_low = front_app.strip().lower()
    if app_low in _EMAIL_APPS:
        return True
    if window_title and _EMAIL_WINDOW_CUE_RE.search(window_title):
        return True
    if app_low in _BROWSER_APPS:
        chrome_hits = 0
        for el in elements:
            if el.is_secure_field:
                continue
            low = el.title.strip().lower()
            if low in {
                "compose",
                "search mail",
                "search in mail",
                "inbox",
                "starred",
                "snoozed",
                "drafts",
            }:
                chrome_hits += 1
                if chrome_hits >= 2 or low in {"compose", "search mail", "search in mail"}:
                    return True
    return False


def _extract_email_rows(elements: Sequence[ScreenElement]) -> list[str]:
    """Extract top substantive email subject/sender rows in on-screen order."""
    content_rows: list[str] = []
    fallback_rows: list[str] = []
    seen_lower: set[str] = set()

    for el in elements:
        if el.is_secure_field:
            continue
        title = el.title.strip()
        if not _is_safe_readable_text(title):
            continue
        if len(title) < 6 or not any(ch.isalpha() for ch in title):
            continue
        if _is_email_chrome_label(title):
            continue
        low = title.lower()
        if low in seen_lower:
            continue
        seen_lower.add(low)

        if el.role.lower() in _CONTENT_ROLES:
            content_rows.append(title)
        else:
            fallback_rows.append(title)

    return content_rows if content_rows else fallback_rows


def _clip_email_item(text: str, max_len: int = 90) -> str:
    clipped = text.strip()[:max_len].rstrip(" .,:;")
    return clipped


def _extract_readable_labels(elements: Sequence[ScreenElement]) -> list[str]:
    """Select meaningful, non-redacted, non-chrome labels prioritized by content value."""
    prioritized: list[tuple[int, str]] = []
    seen_lower: set[str] = set()

    for el in elements:
        if el.is_secure_field:
            continue
        title = el.title.strip()
        if not _is_safe_readable_text(title):
            continue
        low = title.lower()
        if low in _BOILERPLATE_CHROME_TITLES or low in seen_lower:
            continue
        # Skip single-character icons or punctuation.
        if len(title) < 2 or not any(ch.isalnum() for ch in title):
            continue
        seen_lower.add(low)

        role_low = el.role.lower()
        score = 0
        if role_low in _CONTENT_ROLES:
            score += 3
        if len(title) >= 12:
            score += 2
        if " " in title:
            score += 1
        if el.focused:
            score += 1
        prioritized.append((score, title))

    # Stable sort: higher content score first while preserving on-screen order for ties.
    prioritized.sort(key=lambda pair: -pair[0])
    return [title for _, title in prioritized]


def summarize_screen_for_question(
    utterance: str,
    front_app: str,
    window_title: str,
    elements: Sequence[ScreenElement | Mapping[str, Any]],
) -> str | None:
    """Answer direct screen-reading questions locally (< 1 ms, 100% offline).

    Returns a clean, honest 1-2 sentence spoken summary from sanitized live AX
    elements and window metadata, or `None` if the utterance is not a direct
    screen-reading question or lacks readable screen context.
    """
    cleaned_utt = " ".join(utterance.strip().split())
    if not cleaned_utt:
        return None
    cleaned_utt = _WAKE_PREFIX_RE.sub("", cleaned_utt).strip()
    if not cleaned_utt:
        return None

    # Do not short-circuit compound navigation-first requests ("open Gmail and read my last mail")
    # before navigation executes; caller invokes this on the read clause after refresh.
    if _NAV_PREFIX_RE.match(cleaned_utt):
        return None

    is_app_q = bool(_APP_QUESTION_RE.search(cleaned_utt))
    is_invoice_due_q = bool(_INVOICE_DUE_QUESTION_RE.search(cleaned_utt))
    is_invoice_amt_q = bool(_INVOICE_AMOUNT_QUESTION_RE.search(cleaned_utt))
    is_email_q = bool(_EMAIL_READ_QUESTION_RE.search(cleaned_utt))
    is_screen_q = bool(_SCREEN_READ_QUESTION_RE.search(cleaned_utt))
    if not (is_app_q or is_invoice_due_q or is_invoice_amt_q or is_email_q or is_screen_q):
        return None

    sanitized, _alerts = sanitize_screen_elements(elements)
    app = strip_invisible_and_control(front_app or "")
    if app.lower() == "unknown":
        app = ""
    raw_win, win_alerts = sanitize_untrusted_text(window_title or "")
    win = "" if win_alerts or raw_win == REDACTED_UNTRUSTED_TEXT else raw_win

    # 1. Direct "what app / window is open" query.
    if is_app_q:
        if not app and not win:
            return None
        if app and win and win.lower() != app.lower():
            return f'You have {app} open on "{win[:80]}".'
        if app:
            return f"You have {app} open."
        return f'The active window is "{win[:80]}".'

    # 2. Targeted invoice / document due-date and total/amount Q&A (Stage Command #2, < 1 ms).
    if is_invoice_due_q:
        return _extract_invoice_due_answer(sanitized, win)
    if is_invoice_amt_q:
        return _extract_invoice_amount_answer(sanitized, win)

    # 3. Email / Gmail inbox reading query (only when active window is Mail/Gmail/email tab).
    if is_email_q:
        if not _is_email_context(app, win, sanitized):
            return None
        email_rows = _extract_email_rows(sanitized)
        if not email_rows:
            return None
        selected: list[str] = []
        char_budget = 210
        for row in email_rows[:3]:
            clipped = _clip_email_item(row)
            if not clipped:
                continue
            if selected and len(clipped) > char_budget:
                break
            selected.append(clipped)
            char_budget -= len(clipped) + 6
        if not selected:
            return None
        if len(selected) == 1:
            return f"Your latest email on screen is: {selected[0]}."
        if len(selected) == 2:
            return f"Your latest email on screen is: {selected[0]}. Next: {selected[1]}."
        return f"Your latest email on screen is: {selected[0]}. Next: {selected[1]}; {selected[2]}."

    # 4. General "what's on my screen" / "read my screen" query.
    labels = _extract_readable_labels(sanitized)
    if not app and not win and not labels:
        return None

    intro = ""
    if app and win and win.lower() != app.lower():
        intro = f'You are in {app} on "{win[:70]}".'
    elif app:
        intro = f"You are in {app}."
    elif win:
        intro = f'You are viewing "{win[:70]}".'

    if labels:
        snippet_items: list[str] = []
        char_budget = 140
        for lbl in labels[:4]:
            clipped = lbl[:64].rstrip()
            if len(clipped) > char_budget and snippet_items:
                break
            snippet_items.append(f'"{clipped}"')
            char_budget -= len(clipped) + 4
        joined = ", ".join(snippet_items)
        if intro:
            return f"{intro} Visible items include {joined}."
        return f"On screen I see {joined}."

    # App/window known, no substantive AX labels (e.g., blank page or opaque canvas).
    if intro:
        return intro
    return None


answer_screen_question_locally = summarize_screen_for_question


# ---------------------------------------------------------------------------
# Requirement 4: Honest Outcome Summarizer
# ---------------------------------------------------------------------------

_LAYOUT_SPOKEN: dict[str, str] = {
    "left_half": "on the left",
    "right_half": "on the right",
    "maximize": "maximized",
    "center": "centered",
    "next_display": "to the next display",
}

_SETTING_SPOKEN: dict[str, str] = {
    "dark_mode": "Dark Mode",
    "dnd": "Do Not Disturb",
    "wifi": "Wi-Fi",
    "bluetooth": "Bluetooth",
    "night_shift": "Night Shift",
}

_SITE_SPOKEN: dict[str, str] = {
    "google": "Google",
    "youtube": "YouTube",
    "maps": "Maps",
    "amazon": "Amazon",
    "wikipedia": "Wikipedia",
    "github": "GitHub",
}

_NO_WINDOW_FOR_RE = re.compile(r"no\s+accessible\s+window\s+for\s+(.+)", re.I)
_TOP_MENU_NOT_FOUND_RE = re.compile(r"top-level\s+menu\s+not\s+found\s*:\s*(.+)", re.I)
_MENU_ITEM_NOT_FOUND_RE = re.compile(r"menu\s+item\s+not\s+found\s*:\s*(.+)", re.I)
_APP_NOT_FOUND_RE = re.compile(r"application\s+not\s+found\s*:\s*(.+)", re.I)
_APP_NOT_RUNNING_RE = re.compile(r"application\s+not\s+running\s*:\s*(.+)", re.I)
_FILE_MISSING_RE = re.compile(r"file\s+does\s+not\s+exist\s*:\s*(.+)", re.I)
_TCC_DENIED_RE = re.compile(r"([A-Za-z]+)\s+tcc\s+permission\s+denied", re.I)


def _format_failure_sentence(rec: StepRecord) -> str:
    """Turn an unrecovered failed `StepRecord` into a crisp, honest, specific 1-sentence reason."""
    detail = strip_invisible_and_control(rec.detail)
    tool = rec.tool
    args = rec.args

    if rec.status == "confirm_required":
        return detail if detail.endswith((".", "?")) else f"{detail or 'Confirmation required'}."
    if rec.status in {"denied", "blocked"}:
        if detail:
            return detail if detail.endswith(".") else f"{detail}."
        return "That action was blocked by safety policy."

    # Pattern 1: No accessible window for <App>
    m_win = _NO_WINDOW_FOR_RE.search(detail)
    if m_win or "no accessible window" in detail.lower():
        app = (
            m_win.group(1).strip(" .") if m_win else str(args.get("app", "")).strip()
        ) or "That app"
        if tool == "arrange_window":
            return f"{app} didn't have an open window to arrange."
        if tool == "open_app":
            return f"{app} didn't open a window."
        return f"{app} doesn't have an open window right now."

    # Pattern 2: Top-level menu not found: <Menu>
    m_top_menu = _TOP_MENU_NOT_FOUND_RE.search(detail)
    if m_top_menu:
        menu_name = m_top_menu.group(1).strip(" .")
        app = str(args.get("app", "")).strip()
        if app:
            return f"Couldn't find a menu called {menu_name} in {app}."
        return f"Couldn't find a menu called {menu_name}."

    # Pattern 3: Menu item not found: <Item>
    m_item_menu = _MENU_ITEM_NOT_FOUND_RE.search(detail)
    if m_item_menu or "menu_item_not_found" in detail.lower():
        path = args.get("path")
        item_name = (
            m_item_menu.group(1).strip(" .")
            if m_item_menu
            else (str(path[-1]) if isinstance(path, list) and path else "that menu item")
        )
        app = str(args.get("app", "")).strip()
        if app:
            return f"Couldn't find the menu item {item_name} in {app}."
        return f"Couldn't find the menu item {item_name}."

    # Pattern 4: Element not found / stale ref
    low_detail = detail.lower()
    if any(
        tok in low_detail
        for tok in (
            "element not found",
            "unknown element ref",
            "not present in the active screen snapshot",
            "empty rect",
            "axpress failed",
        )
    ):
        ref = str(args.get("ref", "")).strip()
        if tool == "type_text":
            return "Couldn't find that text field on screen."
        if ref:
            return f"Couldn't find element {ref} on screen."
        return "Couldn't find that element on screen."

    # Pattern 5: Application not found / not running
    m_app_missing = _APP_NOT_FOUND_RE.search(detail)
    if m_app_missing:
        app = m_app_missing.group(1).strip(" .")
        return f"Couldn't find an app called {app}."
    m_app_stopped = _APP_NOT_RUNNING_RE.search(detail)
    if m_app_stopped:
        app = m_app_stopped.group(1).strip(" .")
        return f"{app} isn't running right now."

    # Pattern 6: File missing
    m_file = _FILE_MISSING_RE.search(detail)
    if m_file:
        raw_path = m_file.group(1).strip(" .")
        filename = raw_path.rsplit("/", 1)[-1] or raw_path
        return f"Couldn't find the file {filename}."

    # Pattern 7: TCC / macOS permission denied
    m_tcc = _TCC_DENIED_RE.search(detail)
    if m_tcc:
        service = m_tcc.group(1).strip()
        return f"{service} permission is denied in macOS settings."
    if "screen_recording_permission_missing" in low_detail:
        return "Screen Recording permission is needed in macOS settings."

    # Pattern 8: open_app failed specifically
    if tool == "open_app":
        app = str(args.get("app", "")).strip() or "that app"
        if "no window" in low_detail or "window" in low_detail:
            return f"{app} didn't open a window."
        if detail:
            return f"Couldn't open {app}: {detail.rstrip('.')}."
        return f"Couldn't open {app}."

    # Pattern 9: Generic specific detail
    if detail:
        sentence = detail[0].upper() + detail[1:] if len(detail) > 1 else detail.upper()
        return sentence if sentence.endswith((".", "!", "?")) else f"{sentence}."

    return f"Couldn't finish {tool.replace('_', ' ')}."


def _format_step_clause(rec: StepRecord, *, capitalize: bool = False) -> str:
    """Format a single succeeded `StepRecord` into a short verb phrase."""
    tool = rec.tool
    args = rec.args
    phrase = ""

    if tool == "open_app":
        app = str(args.get("app", "the app")).strip() or "the app"
        phrase = f"opened {app}"
    elif tool == "quit_app":
        app = str(args.get("app", "the app")).strip() or "the app"
        phrase = f"quit {app}"
    elif tool == "arrange_window":
        app = str(args.get("app", "")).strip()
        layout = _LAYOUT_SPOKEN.get(str(args.get("layout", "")), "arranged")
        if app:
            phrase = f"put {app} {layout}"
        else:
            phrase = f"put the window {layout}"
    elif tool == "media_control":
        action = str(args.get("action", "toggle")).lower()
        phrase = {
            "play": "started playing music",
            "pause": "paused playback",
            "toggle": "toggled playback",
            "next": "skipped to the next track",
            "previous": "went back a track",
        }.get(action, "controlled playback")
    elif tool == "create_note":
        title = str(args.get("title", "")).strip()
        phrase = f'created the note "{title[:40]}"' if title else "created the note"
    elif tool == "create_reminder":
        title = str(args.get("title", "")).strip()
        phrase = f'added the reminder "{title[:40]}"' if title else "added the reminder"
    elif tool == "create_event":
        title = str(args.get("title", "")).strip()
        phrase = f'scheduled "{title[:40]}"' if title else "created the calendar event"
    elif tool == "type_text":
        phrase = "typed your text"
    elif tool == "click":
        phrase = "clicked the item"
    elif tool == "open_url":
        parsed = urlparse(str(args.get("url", "")))
        host = parsed.netloc.removeprefix("www.") or "the link"
        phrase = f"opened {host}"
    elif tool == "web_search":
        site = _SITE_SPOKEN.get(str(args.get("site", "")).lower(), "the web")
        query = str(args.get("query", "")).strip()[:40]
        phrase = f"searched {site} for {query}" if query else f"searched {site}"
    elif tool == "set_volume":
        if args.get("muted") is True:
            phrase = "muted audio"
        elif args.get("muted") is False:
            phrase = "unmuted audio"
        elif "level" in args:
            phrase = f"set volume to {args['level']}%"
        else:
            phrase = "updated volume"
    elif tool == "system_toggle":
        setting = _SETTING_SPOKEN.get(
            str(args.get("setting", "")), str(args.get("setting", "setting"))
        )
        state = str(args.get("state", "toggle")).lower()
        if state in {"on", "off"}:
            phrase = f"turned {setting} {state}"
        else:
            phrase = f"toggled {setting}"
    elif tool == "start_timer":
        sec = int(args.get("duration_sec", 0) or 0)
        if sec >= 60 and sec % 60 == 0:
            mins = sec // 60
            phrase = f"started a {mins}-minute timer"
        elif sec > 0:
            phrase = f"started a {sec}-second timer"
        else:
            phrase = "started the timer"
    elif tool == "invoke_menu":
        path = args.get("path")
        leaf = str(path[-1]) if isinstance(path, list) and path else "the menu item"
        phrase = f'triggered "{leaf}"'
    elif tool == "press_keys":
        keys = str(args.get("keys", "")).strip()
        phrase = f"pressed {keys}" if keys else "sent the shortcut"
    elif tool == "scroll":
        direction = str(args.get("direction", "down")).lower()
        phrase = f"scrolled {direction}"
    elif tool == "find_files":
        query = str(args.get("query", "")).strip()[:32]
        phrase = f'searched files for "{query}"' if query else "searched your files"
    elif tool == "open_file":
        raw_path = str(args.get("path", "")).strip()
        filename = raw_path.rsplit("/", 1)[-1] if raw_path else "the file"
        phrase = f"opened {filename}"
    elif tool == "web_answer":
        phrase = "fetched the answer"
    elif tool == "escalate":
        phrase = "completed the visual action"
    else:
        phrase = f"ran {tool.replace('_', ' ')}"

    if capitalize and phrase:
        return phrase[0].upper() + phrase[1:]
    return phrase


def format_honest_outcome(
    utterance: str,
    step_records: Sequence[Any],
    fallback_ack: str = "",
) -> str:
    """Produce an honest, crisp 1-sentence spoken outcome from actual step records.

    Never claims success when an unrecovered step failed; reports the specific
    human-readable failure reason from `detail` instead.
    """
    _ = utterance  # Reserved for future context-aware phrasing
    records = [_coerce_step_record(r, default_step=i) for i, r in enumerate(step_records, 1)]
    if not records:
        return fallback_ack.strip()

    # Check for security/confirmation gates first (always take priority).
    for rec in records:
        if rec.status in _TERMINAL_SECURITY_STATUSES:
            if fallback_ack.strip():
                return fallback_ack.strip()
            return _format_failure_sentence(rec)

    # Identify unrecovered failures vs. succeeded steps.
    succeeded_tools_after: set[str] = set()
    unrecovered_failures: list[StepRecord] = []
    for rec in reversed(records):
        if rec.ok:
            succeeded_tools_after.add(rec.tool)
        elif rec.recovered or bool(
            _RECOVERY_EQUIVALENT_TOOLS.get(rec.tool, frozenset({rec.tool})) & succeeded_tools_after
        ):
            continue
        else:
            unrecovered_failures.append(rec)
    unrecovered_failures.reverse()

    if unrecovered_failures:
        # Report the primary unrecovered failure honestly and specifically.
        return _format_failure_sentence(unrecovered_failures[-1])

    succeeded = [r for r in records if r.ok]
    if not succeeded:
        return fallback_ack.strip() or "Couldn't complete that action."

    if len(succeeded) == 1:
        if fallback_ack.strip():
            return fallback_ack.strip()
        return f"{_format_step_clause(succeeded[0], capitalize=True)}."

    # Special crisp phrasing for two-window side-by-side arrangement.
    if (
        len(succeeded) == 2
        and succeeded[0].tool == "arrange_window"
        and succeeded[1].tool == "arrange_window"
    ):
        a1 = str(succeeded[0].args.get("app", "the first window")).strip() or "the first window"
        l1 = _LAYOUT_SPOKEN.get(str(succeeded[0].args.get("layout", "")), "arranged")
        a2 = str(succeeded[1].args.get("app", "the second window")).strip() or "the second window"
        l2 = _LAYOUT_SPOKEN.get(str(succeeded[1].args.get("layout", "")), "arranged")
        return f"Put {a1} {l1} and {a2} {l2}."

    # Combine 2+ succeeded steps into a single punchy sentence.
    phrases: list[str] = []
    for idx, rec in enumerate(succeeded):
        phrase = _format_step_clause(rec, capitalize=(idx == 0))
        if phrase not in phrases:
            phrases.append(phrase)

    if len(phrases) == 1:
        return f"{phrases[0]}."
    if len(phrases) == 2:
        return f"{phrases[0]} and {phrases[1]}."
    head = ", ".join(phrases[:-1])
    return f"{head}, and {phrases[-1]}."


# ---------------------------------------------------------------------------
# Progress Formatting & Deterministic Recovery
# ---------------------------------------------------------------------------


def format_step_progress(
    step_idx: int,
    tool: str,
    args: Mapping[str, Any],
    elements: Sequence[ScreenElement] | None = None,
) -> str:
    """Format a live Mascot bubble status line like 'Step 1: Opening Spotify'."""
    action_text = ""
    if tool == "open_app":
        app = str(args.get("app", "app")).strip() or "app"
        action_text = f"Opening {app}"
    elif tool == "quit_app":
        app = str(args.get("app", "app")).strip() or "app"
        action_text = f"Quitting {app}"
    elif tool == "media_control":
        act = str(args.get("action", "play")).lower()
        action_text = {
            "play": "Playing music",
            "pause": "Pausing media",
            "toggle": "Toggling playback",
            "next": "Skipping track",
            "previous": "Previous track",
        }.get(act, "Controlling media")
    elif tool == "arrange_window":
        app = str(args.get("app", "")).strip()
        layout = str(args.get("layout", "")).replace("_", " ").strip()
        action_text = f"Arranging {app} ({layout})" if app else f"Arranging window ({layout})"
    elif tool == "create_note":
        action_text = "Creating note"
    elif tool == "create_reminder":
        action_text = "Creating reminder"
    elif tool == "create_event":
        action_text = "Creating event"
    elif tool == "type_text":
        action_text = "Typing text"
    elif tool == "click":
        ref = str(args.get("ref", "")).strip()
        label = ""
        if ref and elements:
            for el in elements:
                if (
                    el.ref == ref
                    and el.title
                    and el.title not in {REDACTED_UNTRUSTED_TEXT, REDACTED_SECURE_FIELD}
                ):
                    label = el.title[:28]
                    break
        action_text = f"Clicking {label}" if label else "Clicking element"
    elif tool == "open_url":
        parsed = urlparse(str(args.get("url", "")))
        host = parsed.netloc.removeprefix("www.") or "link"
        action_text = f"Opening {host}"
    elif tool == "web_search":
        site = _SITE_SPOKEN.get(str(args.get("site", "")).lower(), "web")
        action_text = f"Searching {site}"
    elif tool == "invoke_menu":
        path = args.get("path")
        joined = " > ".join(str(p) for p in path[:2]) if isinstance(path, list) and path else "menu"
        action_text = f"Opening {joined}"
    elif tool == "set_volume":
        if args.get("muted") is True:
            action_text = "Muting audio"
        elif "level" in args:
            action_text = f"Setting volume to {args['level']}%"
        else:
            action_text = "Adjusting volume"
    elif tool == "system_toggle":
        setting = _SETTING_SPOKEN.get(
            str(args.get("setting", "")), str(args.get("setting", "setting"))
        )
        action_text = f"Updating {setting}"
    elif tool == "start_timer":
        action_text = "Starting timer"
    elif tool == "press_keys":
        action_text = f"Pressing {args.get('keys', 'shortcut')}"
    elif tool == "scroll":
        action_text = f"Scrolling {args.get('direction', 'down')}"
    elif tool == "find_files":
        action_text = "Searching files"
    elif tool == "open_file":
        action_text = "Opening file"
    elif tool == "web_answer":
        action_text = "Looking up answer"
    elif tool == "escalate":
        action_text = "Using visual mode"
    else:
        action_text = f"Running {tool.replace('_', ' ')}"

    return f"Step {step_idx}: {action_text}"


def suggest_deterministic_recovery(
    failed_step: StepRecord,
    screen: ScreenSnapshot | None,
    attempted_fingerprints: set[tuple[str, str]] | None = None,
    *,
    utterance: str = "",
) -> list[ParsedToolCall]:
    """Propose safe deterministic recovery actions when a recoverable step fails."""
    attempted = attempted_fingerprints or set()
    detail = failed_step.detail
    low_detail = detail.lower()
    tool = failed_step.tool
    args = failed_step.args

    # 1. arrange_window failed (no open window / app not running) -> open_app then retry.
    if tool == "arrange_window" and (
        "no accessible window" in low_detail or "not running" in low_detail
    ):
        m = _NO_WINDOW_FOR_RE.search(detail) or _APP_NOT_RUNNING_RE.search(detail)
        app = str(args.get("app") or (m.group(1) if m else "")).strip(" .")
        if app:
            open_call = ParsedToolCall(name="open_app", arguments={"app": app})
            open_fp = canonical_action_fingerprint(open_call.name, open_call.arguments)
            if open_fp not in attempted:
                retry_call = ParsedToolCall(name="arrange_window", arguments=dict(args))
                return [open_call, retry_call]

    # 2. click failed with stale/missing ref -> match utterance label in refreshed snapshot.
    if (
        tool == "click"
        and screen is not None
        and screen.elements
        and any(
            tok in low_detail for tok in ("element not found", "unknown element ref", "not present")
        )
    ):
        failed_ref = str(args.get("ref", "")).strip()
        utt_tokens = [
            tok
            for tok in re.findall(r"[a-z0-9]+", utterance.lower())
            if len(tok) >= 3
            and tok not in {"click", "tap", "press", "the", "button", "link", "and", "first"}
        ]
        if utt_tokens:
            for el in screen.elements:
                if el.ref == failed_ref or el.is_secure_field:
                    continue
                title_low = el.title.lower()
                if any(tok in title_low for tok in utt_tokens):
                    cand = ParsedToolCall(name="click", arguments={"ref": el.ref})
                    if canonical_action_fingerprint(cand.name, cand.arguments) not in attempted:
                        return [cand]

    return []


# ---------------------------------------------------------------------------
# Requirement 5: Clean Async AgentLoop
# ---------------------------------------------------------------------------


class AgentLoop:
    """Bounded async Observe -> Plan -> Act -> Verify computer-use loop.

    Features:
      - Sub-second fast path (1 iteration, 0 extra LLM calls) for single-step atomic tools.
      - Direct < 1 ms local screen reader for screen-reading queries.
      - Automatic settle + AX screen refresh after nav actions (`open_app`, `open_url`, `click`)
        and recoverable UI errors.
      - Compact `steps_done` / `last_err` context injection (<= 180 chars added).
      - Infinite-loop guard via canonical `(tool, args)` fingerprinting.
      - Hard caps on iterations (`max_iterations=4`) and wall-clock (`wall_clock_cap_sec=12.0`).
      - Live progress callbacks `on_progress_fn(step_idx, total_hint, message)`.
    """

    def __init__(
        self,
        *,
        plan_fn: PlanFn | None = None,
        execute_step_fn: ExecuteStepFn | None = None,
        refresh_screen_fn: RefreshScreenFn | None = None,
        on_progress_fn: OnProgressFn | None = None,
        sleep_fn: SleepFn | None = None,
        clock_fn: ClockFn | None = None,
        max_iterations: int = DEFAULT_MAX_ITERATIONS,
        wall_clock_cap_sec: float = DEFAULT_WALL_CLOCK_CAP_SEC,
        settle_sec: float = DEFAULT_SETTLE_SEC,
        enable_deterministic_recovery: bool = True,
        adaptive_settle: bool | None = None,
    ) -> None:
        if max_iterations < 1:
            raise ValueError("max_iterations must be >= 1")
        if wall_clock_cap_sec <= 0:
            raise ValueError("wall_clock_cap_sec must be > 0")
        if settle_sec < 0:
            raise ValueError("settle_sec must be >= 0")

        self._plan_fn = plan_fn
        self._execute_step_fn = execute_step_fn
        self._refresh_screen_fn = refresh_screen_fn
        self._on_progress_fn = on_progress_fn
        self._custom_sleep_fn = sleep_fn is not None
        self._sleep_fn: SleepFn = sleep_fn or asyncio.sleep
        self._clock_fn: ClockFn = clock_fn or time.monotonic
        self.max_iterations = int(max_iterations)
        self.wall_clock_cap_sec = float(wall_clock_cap_sec)
        self.settle_sec = float(settle_sec)
        self.enable_deterministic_recovery = bool(enable_deterministic_recovery)
        self._adaptive_settle_override = adaptive_settle

    async def _emit_progress(
        self,
        cb: OnProgressFn | None,
        step_idx: int,
        total_hint: int,
        message: str,
    ) -> None:
        if cb is None:
            return
        maybe_awaitable = cb(step_idx, total_hint, message)
        if inspect.isawaitable(maybe_awaitable):
            await maybe_awaitable

    async def _refresh_screen(
        self,
        refresh_fn: RefreshScreenFn | None,
        current: ScreenSnapshot,
    ) -> ScreenSnapshot:
        if refresh_fn is None:
            return current
        try:
            refreshed = await refresh_fn()
        except Exception:
            return current
        if refreshed is None:
            return current
        return ScreenSnapshot.from_any(refreshed)

    async def _adaptive_settle(
        self,
        refresh_fn: RefreshScreenFn | None,
        sleep_fn: SleepFn,
        baseline: ScreenSnapshot,
        *,
        use_adaptive: bool = True,
        max_settle_sec: float | None = None,
    ) -> ScreenSnapshot:
        """Poll `refresh_fn` adaptively (0.06s, then 0.10s up to `settle_sec`) until UI changes."""
        cap = self.settle_sec if max_settle_sec is None else max(0.0, float(max_settle_sec))
        if cap <= 0.0:
            return await self._refresh_screen(refresh_fn, baseline)
        if refresh_fn is None:
            await sleep_fn(cap)
            return baseline
        if not use_adaptive:
            await sleep_fn(cap)
            return await self._refresh_screen(refresh_fn, baseline)

        baseline_fp = _screen_fingerprint(baseline)
        latest = baseline
        elapsed = 0.0
        first_poll = True
        while elapsed < cap - 1e-9:
            step_delay = ADAPTIVE_SETTLE_FIRST_POLL_SEC if first_poll else ADAPTIVE_SETTLE_POLL_SEC
            first_poll = False
            wait = min(step_delay, cap - elapsed)
            if wait <= 1e-9:
                break
            await sleep_fn(round(wait, 6))
            elapsed += wait
            latest = await self._refresh_screen(refresh_fn, latest)
            if _screen_fingerprint(latest) != baseline_fp:
                return latest
        return latest

    def _update_context_front_app(self, base_context: str, screen: ScreenSnapshot) -> str:
        """Keep `front_app=...` in base_context consistent when refreshed screen changes app."""
        if not screen.front_app:
            return base_context
        if "front_app=" not in base_context:
            return base_context
        return re.sub(
            r"front_app=[^\s]+",
            f"front_app={strip_invisible_and_control(screen.front_app)}",
            base_context,
            count=1,
        )

    async def run(
        self,
        utterance: str,
        *,
        base_context: str = "",
        screen: ScreenSnapshot | Mapping[str, Any] | None = None,
        plan_fn: PlanFn | None = None,
        execute_step_fn: ExecuteStepFn | None = None,
        refresh_screen_fn: RefreshScreenFn | None = None,
        on_progress_fn: OnProgressFn | None = None,
        sleep_fn: SleepFn | None = None,
        fallback_ack: str = "",
    ) -> AgentLoopResult:
        """Execute an utterance through the fast path or multi-step agent loop."""
        active_plan_fn = plan_fn or self._plan_fn
        active_exec_fn = execute_step_fn or self._execute_step_fn
        active_refresh_fn = refresh_screen_fn or self._refresh_screen_fn
        active_progress_fn = on_progress_fn or self._on_progress_fn
        active_sleep_fn = sleep_fn or self._sleep_fn

        t_start = self._clock_fn()
        current_screen = ScreenSnapshot.from_any(screen)
        screen_observed = (screen is not None) or (active_refresh_fn is not None)
        if self._adaptive_settle_override is not None:
            use_adaptive = self._adaptive_settle_override
        else:
            custom_sleep_supplied = (sleep_fn is not None) or self._custom_sleep_fn
            use_adaptive = (not custom_sleep_supplied) or (self.settle_sec == DEFAULT_SETTLE_SEC)

        # 0. Direct < 1 ms local screen reader for pure screen-reading questions.
        direct_answer = summarize_screen_for_question(
            utterance,
            current_screen.front_app,
            current_screen.window_title,
            current_screen.elements,
        )
        if direct_answer is not None:
            return AgentLoopResult(
                utterance=utterance,
                status="answer",
                spoken_ack=direct_answer,
                steps=[],
                iterations=0,
                llm_calls=0,
                total_llm_ms=0.0,
                total_ms=round((self._clock_fn() - t_start) * 1000.0, 2),
                plain_text=direct_answer,
                local_screen_answer=direct_answer,
                final_screen=current_screen,
                stop_reason="screen_reader",
            )

        if active_plan_fn is None:
            raise ValueError("AgentLoop.run requires a plan_fn callback")
        if active_exec_fn is None:
            raise ValueError("AgentLoop.run requires an execute_step_fn callback")

        clauses = extract_utterance_clauses(utterance)
        steps: list[StepRecord] = []
        llm_calls = 0
        total_llm_ms = 0.0
        last_plain_text = ""
        stop_reason = "completed"
        timed_out = False
        iterations_run = 0

        # Duplicate / infinite-loop & phantom-ref tracking.
        attempt_counts: dict[tuple[str, str], int] = {}
        failed_at_step: dict[tuple[str, str], int] = {}
        succeeded_fps: set[tuple[str, str]] = set()
        last_state_change_step = 0
        last_error: str | None = None
        phantom_ref_failures = 0
        phantom_ref_refreshed = False

        for iteration in range(1, self.max_iterations + 1):
            # Wall-clock cap check before starting iteration 2+.
            if iteration > 1 and (self._clock_fn() - t_start) >= self.wall_clock_cap_sec:
                stop_reason = "wall_clock_cap"
                timed_out = True
                break

            iterations_run = iteration

            # On iteration 2+, if the remaining unfulfilled clause is a screen-read clause
            # (e.g., "open Gmail and read my last mail" after Gmail opened & refreshed),
            # try answering locally from the freshly observed screen before spending an LLM call!
            remaining_hint = infer_remaining_goal(utterance, steps) if iteration > 1 else None
            if iteration > 1 and remaining_hint and last_error is None:
                post_nav_answer = summarize_screen_for_question(
                    remaining_hint,
                    current_screen.front_app,
                    current_screen.window_title,
                    current_screen.elements,
                )
                if post_nav_answer is not None:
                    return AgentLoopResult(
                        utterance=utterance,
                        status="ok",
                        spoken_ack=post_nav_answer,
                        steps=steps,
                        iterations=iterations_run,
                        llm_calls=llm_calls,
                        total_llm_ms=round(total_llm_ms, 2),
                        total_ms=round((self._clock_fn() - t_start) * 1000.0, 2),
                        plain_text=post_nav_answer,
                        local_screen_answer=post_nav_answer,
                        final_screen=current_screen,
                        stop_reason="screen_reader",
                    )

            ctx_base = self._update_context_front_app(base_context, current_screen)
            if iteration == 1:
                loop_context = ctx_base
            else:
                loop_context = format_loop_context(
                    ctx_base,
                    steps,
                    last_error=last_error,
                    remaining_hint=remaining_hint,
                )

            plan_t0 = self._clock_fn()
            raw_plan = await active_plan_fn(utterance, loop_context, current_screen, iteration)
            plan_outcome = _coerce_plan_outcome(raw_plan)
            llm_calls += 1
            plan_elapsed_ms = (
                plan_outcome.llm_ms
                if plan_outcome.llm_ms > 0
                else (self._clock_fn() - plan_t0) * 1000.0
            )
            total_llm_ms += plan_elapsed_ms
            if plan_outcome.plain_text:
                last_plain_text = plan_outcome.plain_text

            # Filter out known-invalid tool names, phantom refs, and duplicate / looping calls.
            raw_calls = [c for c in plan_outcome.tool_calls if c.name in TOOL_NAMES]
            candidate_calls: list[ParsedToolCall] = []
            blocked_by_duplicate = False
            blocked_by_phantom_ref = False
            for call in raw_calls:
                if (
                    phantom_ref_failures >= 1
                    and call.name in _REF_TARGET_TOOLS
                    and not _is_ref_in_snapshot(str(call.arguments.get("ref", "")), current_screen)
                ):
                    blocked_by_phantom_ref = True
                    continue
                fp = canonical_action_fingerprint(call.name, call.arguments)
                if fp in failed_at_step and last_state_change_step <= failed_at_step[fp]:
                    blocked_by_duplicate = True
                    continue
                if attempt_counts.get(fp, 0) >= 2 and call.name not in _REPEATABLE_NAV_TOOLS:
                    blocked_by_duplicate = True
                    continue
                if fp in succeeded_fps and call.name in _NO_REPEAT_SUCCEEDED_TOOLS:
                    blocked_by_duplicate = True
                    continue
                candidate_calls.append(call)

            # If planner returned nothing or repeated a failing call after a recoverable error,
            # attempt deterministic recovery before giving up.
            if not candidate_calls and self.enable_deterministic_recovery and steps:
                last_failed = next(
                    (r for r in reversed(steps) if not r.ok and not r.recovered and r.recoverable),
                    None,
                )
                if last_failed is not None:
                    recovery_calls = suggest_deterministic_recovery(
                        last_failed,
                        current_screen,
                        set(attempt_counts.keys()),
                        utterance=utterance,
                    )
                    if recovery_calls:
                        candidate_calls = recovery_calls
                        blocked_by_duplicate = False
                        blocked_by_phantom_ref = False

            if not candidate_calls:
                if blocked_by_phantom_ref:
                    stop_reason = "phantom_ref_circuit_breaker"
                elif blocked_by_duplicate:
                    stop_reason = "duplicate_guard"
                else:
                    stop_reason = "no_more_actions"
                break

            total_hint = max(len(clauses), len(steps) + len(candidate_calls), 1)
            batch_had_nav = False
            batch_had_state_change = False
            batch_had_recoverable_err = False
            refreshed_in_batch = False
            stop_now = False

            for idx_in_batch, call in enumerate(candidate_calls):
                if (self._clock_fn() - t_start) >= self.wall_clock_cap_sec and len(steps) > 0:
                    stop_reason = "wall_clock_cap"
                    timed_out = True
                    stop_now = True
                    break

                fp = canonical_action_fingerprint(call.name, call.arguments)
                if fp in failed_at_step and last_state_change_step <= failed_at_step[fp]:
                    stop_reason = "duplicate_guard"
                    stop_now = True
                    break

                step_idx = len(steps) + 1
                progress_msg = format_step_progress(
                    step_idx,
                    call.name,
                    call.arguments,
                    elements=current_screen.elements,
                )
                await self._emit_progress(active_progress_fn, step_idx, total_hint, progress_msg)

                step_t0 = self._clock_fn()
                raw_step_res = await active_exec_fn(call.name, dict(call.arguments), step_idx)
                step_elapsed_ms = round((self._clock_fn() - step_t0) * 1000.0, 2)
                rec = _coerce_step_record(
                    raw_step_res,
                    default_step=step_idx,
                    default_iteration=iteration,
                    default_tool=call.name,
                    default_args=call.arguments,
                    elapsed_ms=step_elapsed_ms,
                )
                rec.step = step_idx
                rec.iteration = iteration
                steps.append(rec)
                attempt_counts[fp] = attempt_counts.get(fp, 0) + 1

                if rec.status in _TERMINAL_SECURITY_STATUSES:
                    stop_reason = rec.status
                    stop_now = True
                    break

                if rec.ok:
                    succeeded_fps.add(fp)
                    last_error = None
                    # Mark earlier recoverable failures of this/equivalent tool as recovered.
                    for prev in steps[:-1]:
                        if not prev.ok and not prev.recovered:
                            equiv = _RECOVERY_EQUIVALENT_TOOLS.get(
                                prev.tool, frozenset({prev.tool})
                            )
                            if rec.tool in equiv:
                                prev.recovered = True
                    if call.name in STATE_CHANGING_TOOLS:
                        last_state_change_step = step_idx
                        batch_had_state_change = True
                        phantom_ref_failures = 0
                        phantom_ref_refreshed = False
                    if call.name in NAVIGATION_TOOLS:
                        batch_had_nav = True

                    # Intra-batch adaptive settle + AX refresh when a nav step precedes another step.
                    if idx_in_batch + 1 < len(candidate_calls) and call.name in NAVIGATION_TOOLS:
                        current_screen = await self._adaptive_settle(
                            active_refresh_fn,
                            active_sleep_fn,
                            current_screen,
                            use_adaptive=use_adaptive,
                        )
                        if active_refresh_fn is not None:
                            screen_observed = True
                else:
                    failed_at_step[fp] = step_idx
                    last_error = rec.detail or f"{call.name} failed"
                    is_phantom_err = _is_phantom_ref_error(call.name, rec.detail) or (
                        call.name in _REF_TARGET_TOOLS
                        and screen_observed
                        and not current_screen.elements
                        and "element not found" in rec.detail.lower()
                    )
                    if is_phantom_err:
                        phantom_ref_failures += 1
                        if phantom_ref_refreshed:
                            stop_reason = "phantom_ref_circuit_breaker"
                            stop_now = True
                            break
                        current_screen = await self._refresh_screen(
                            active_refresh_fn, current_screen
                        )
                        if active_refresh_fn is not None:
                            screen_observed = True
                        phantom_ref_refreshed = True
                        refreshed_in_batch = True
                        batch_had_recoverable_err = True
                        break
                    if rec.recoverable:
                        batch_had_recoverable_err = True
                        # Break inner batch so we refresh AX screen before planning recovery.
                        break
                    stop_reason = "unrecoverable_error"
                    stop_now = True
                    break

            if stop_now:
                break

            should_continue = needs_multi_step(utterance, candidate_calls, steps)
            if not should_continue:
                stop_reason = "fast_path" if iteration == 1 else "completed"
                break

            if iteration >= self.max_iterations:
                stop_reason = "max_iterations"
                break

            if (self._clock_fn() - t_start) >= self.wall_clock_cap_sec:
                stop_reason = "wall_clock_cap"
                timed_out = True
                break

            # Observe phase before next iteration: adaptive settle after state changes, then refresh.
            if not refreshed_in_batch:
                if (batch_had_nav or batch_had_state_change) and self.settle_sec > 0:
                    current_screen = await self._adaptive_settle(
                        active_refresh_fn,
                        active_sleep_fn,
                        current_screen,
                        use_adaptive=use_adaptive,
                    )
                    if active_refresh_fn is not None:
                        screen_observed = True
                elif batch_had_nav or batch_had_recoverable_err or active_refresh_fn is not None:
                    current_screen = await self._refresh_screen(active_refresh_fn, current_screen)
                    if active_refresh_fn is not None:
                        screen_observed = True

        # Compute final status and honest spoken acknowledgement.
        awaiting_confirm = any(r.status == "confirm_required" for r in steps)
        has_denied = any(r.status in {"denied", "blocked"} for r in steps)
        succeeded_tools_after: set[str] = set()
        has_unrecovered_failure = False
        for r in reversed(steps):
            if r.ok:
                succeeded_tools_after.add(r.tool)
            elif r.recovered or bool(
                _RECOVERY_EQUIVALENT_TOOLS.get(r.tool, frozenset({r.tool})) & succeeded_tools_after
            ):
                continue
            else:
                has_unrecovered_failure = True
                break

        if awaiting_confirm:
            final_status = "confirm_required"
        elif has_denied:
            final_status = "denied"
        elif has_unrecovered_failure:
            final_status = "error"
        elif steps:
            final_status = "ok"
        elif last_plain_text:
            final_status = "answer"
        else:
            final_status = "error"

        if stop_reason == "phantom_ref_circuit_breaker" and not current_screen.elements:
            app_name = strip_invisible_and_control(current_screen.front_app or "")
            if app_name and app_name.lower() != "unknown":
                spoken_ack = f"I can't see clickable elements in {app_name} right now."
            else:
                spoken_ack = "I can't see clickable elements on screen right now."
        elif not steps and last_plain_text:
            spoken_ack = last_plain_text
        else:
            spoken_ack = format_honest_outcome(
                utterance,
                steps,
                fallback_ack=fallback_ack if len(steps) <= 1 else "",
            )

        return AgentLoopResult(
            utterance=utterance,
            status=final_status,
            spoken_ack=spoken_ack,
            steps=steps,
            iterations=iterations_run,
            llm_calls=llm_calls,
            total_llm_ms=round(total_llm_ms, 2),
            total_ms=round((self._clock_fn() - t_start) * 1000.0, 2),
            plain_text=last_plain_text,
            local_screen_answer=None,
            final_screen=current_screen,
            stop_reason=stop_reason,
            awaiting_confirm=awaiting_confirm,
            timed_out=timed_out,
        )
