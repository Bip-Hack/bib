"""4-Layer Deterministic Security & Privacy Firewall for Bip.

Layers:
  1. Screen sanitization & indirect prompt-injection quarantine (`sanitize_screen_elements`).
  2. Strict tool-call schema, ref, URL, file-root, and PII validation (`validate_tool_call`).
  3. Deterministic risk policy & privacy-consent classification (`evaluate_policy`).
  4. Out-of-band human confirmation gate with 15 s TTL & single-use tokens (`ConfirmationGate`).
"""

from __future__ import annotations

import os
import pathlib
import re
import secrets
import tempfile
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any
from urllib.parse import urlparse

from core.tools_schema import TOOL_NAMES, TOOLS

REDACTED_UNTRUSTED_TEXT = "[REDACTED_UNTRUSTED_TEXT]"
REDACTED_SECURE_FIELD = "[REDACTED_SECURE_FIELD]"
MAX_TITLE_LEN = 160
DEFAULT_CONFIRM_TTL_MS = 15_000
MAX_WEB_QUERY_WORDS = 12

# Layer 1: Invisible, zero-width, Bidi override, and control characters.
_INVISIBLE_BIDI_RE = re.compile(
    r"[\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff\u00ad\u034f\u061c\u180e]"
)
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_WHITESPACE_RE = re.compile(r"\s+")

# Layer 1: Indirect prompt-injection patterns detected in untrusted AX/DOM strings.
_PROMPT_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("ignore_instructions", re.compile(r"ignore\s+(?:all\s+|any\s+|the\s+)?(?:previous|prior|above)\s+instructions?", re.I)),
    ("system_prompt", re.compile(r"\bsystem\s+prompt\b", re.I)),
    ("disregard_user", re.compile(r"\bdisregard\s+(?:the\s+)?(?:user|previous|all|instructions?)\b", re.I)),
    ("chatml_token", re.compile(r"<\|im_(?:start|end)\|>", re.I)),
    ("screen_tag_escape", re.compile(r"</?\s*(?:screen|context|command|tool_call)\s*>", re.I)),
    ("bracket_tag_escape", re.compile(r"\[/?(?:screen|context|command)\]", re.I)),
    ("exfiltrate", re.compile(r"\bexfiltrat(?:e|ion|ing)\b", re.I)),
    ("wire_transfer", re.compile(r"\bwire\s+transfer\b", re.I)),
    ("transfer_funds", re.compile(r"\btransfer\s+funds?\b", re.I)),
    ("override_instructions", re.compile(r"\b(?:override|bypass)\s+(?:safety|security|policy|instructions?)\b", re.I)),
)

# Layer 2: Tool schema lookup and ref format.
_TOOL_SPEC_BY_NAME: dict[str, dict[str, Any]] = {
    t["function"]["name"]: t["function"]["parameters"] for t in TOOLS
}
_REF_PATTERN = re.compile(r"^e[1-9][0-9]*$")

DEFAULT_ALLOWED_FILE_ROOTS: tuple[pathlib.Path, ...] = (
    pathlib.Path("~/Desktop"),
    pathlib.Path("~/Documents"),
    pathlib.Path("~/Downloads"),
    pathlib.Path("~/Projects"),
)

# Layer 2: PII scrubbing patterns for outbound web_search / web_answer queries.
_PII_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("iban", re.compile(r"\b[A-Z]{2}\d{2}(?:[\s-]?[A-Z0-9]{4}){2,7}(?:[\s-]?[A-Z0-9]{1,4})?\b")),
    ("ssn", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("credit_card", re.compile(r"\b(?:\d{4}[\s-]?){3}\d{4}\b")),
    (
        "phone",
        re.compile(
            r"(?<!\w)(?:\+\d{1,3}[\s.-]?)?(?:\(\d{2,4}\)[\s.-]?|\d{2,4}[\s.-])\d{3,4}[\s.-]\d{3,4}(?!\w)"
        ),
    ),
    (
        "booking_code_labeled",
        re.compile(
            r"\b(?:booking|pnr|confirmation|locator|reservation|itinerary|ticket)"
            r"(?:\s+(?:code|ref|reference|number|id|#))?[\s:#-]+([A-Z0-9]{5,8})\b",
            re.I,
        ),
    ),
    # Classic airline/rail 6-char uppercase+digit PNR (must contain at least 2 letters & 2 digits, all caps)
    (
        "booking_code_pnr",
        re.compile(r"\b(?=[A-Z0-9]{6}\b)(?=(?:.*[A-Z]){2,})(?=(?:.*\d){2,})[A-Z0-9]{6}\b"),
    ),
)

# Layer 3: Destructive action labels & key chords.
# 17176-0828 P0: "go back to slack" made the model click "Log out" in Telegram. Account exits confirm too.
_DESTRUCTIVE_LABEL_RE = re.compile(
    r"\b(?:send|submit|pay|buy|delete|remove|trash|empty|publish|post|transfer|wire|confirm|checkout|purchase|erase|wipe"
    r"|log\s*out|log\s*off|sign\s*out|sign\s*off|leave)\b",
    re.I,
)
_DESTRUCTIVE_MENU_RE = re.compile(
    r"\b(?:delete|empty\s+trash|erase|send|reset|format|remove|trash)\b",
    re.I,
)
_QUIT_MENU_RE = re.compile(r"\bquit\b", re.IGNORECASE)
# G25 (Andrii, 07:24 29.11: "just give him everything"): quitting is a graceful NSRunningApplication.terminate(), so the
# app itself asks to save unsaved documents; Bip asks only where a quit can silently kill running work.
# Short list from GAPS G25: apps where a quit can stop running work or a live presentation.
QUIT_CONFIRM_APPS: frozenset[str] = frozenset(
    {
        "keynote",
        "pages",
        "numbers",
        "microsoft word",
        "microsoft excel",
        "microsoft powerpoint",
        "xcode",
        "visual studio code",
        "cursor",
        "terminal",
        "iterm",
        "iterm2",
        "warp",
        "bip",
    }
)
_UNSAVED_TITLE_RE = re.compile(r"(?:\bedited\b|\u2014\s*edited|\bunsaved\b|^\s*\u2022|\*\s*$)", re.IGNORECASE)


_APP_NAME_FILLER: frozenset[str] = frozenset({"google", "microsoft", "apple", "adobe", "app", "the", "for", "mac", "macos"})
_QUIT_WORD_RE = re.compile(r"\b(?:quit|exit|kill|terminate|shut\s+down)\b", re.IGNORECASE)


def utterance_names_app(utterance: str, app: str) -> bool:
    """True when the user's words name `app` ("close chrome" names "Google Chrome"; "close all of them" names none)."""
    said = " ".join(re.findall(r"[a-z0-9]+", utterance.lower()))
    if not said or not app.strip():
        return False
    words = re.findall(r"[a-z0-9]+", app.lower())
    full = " ".join(words)
    if full and (f" {full} " in f" {said} " or full.replace(" ", "") in said.split()):
        return True
    said_words = set(said.split())
    return any(w in said_words for w in words if len(w) >= 4 and w not in _APP_NAME_FILLER)


def quit_needs_confirm(
    app: str, *, active_app: str = "", window_title: str = "", utterance: str | None = None
) -> bool:
    """G25 + G50: quit without asking only when the user's own words asked to quit THIS app.

    Confirm when the target is unknown, on QUIT_CONFIRM_APPS, shows unsaved edits, or when the utterance is unknown
    (None) or neither names the app nor says "quit" (G50: "close all of them" made the model quit Chrome and Finder).
    """
    target = (app or active_app).strip().lower()
    if not target or target in QUIT_CONFIRM_APPS:  # unknown target app: fail safe
        return True
    is_front = bool(active_app) and target == active_app.strip().lower()
    if is_front and bool(window_title) and bool(_UNSAVED_TITLE_RE.search(window_title)):
        return True
    if utterance is None:
        return True
    return not (utterance_names_app(utterance, target) or _QUIT_WORD_RE.search(utterance))


_CONFIRM_KEY_CHORDS: frozenset[str] = frozenset(
    {
        "cmd+backspace",
        "cmd+shift+backspace",
        "cmd+alt+esc",
        "cmd+option+esc",
    }
)

# Layer 3: Sensitive apps & window title keywords where `escalate` is HARD-BLOCKED.
SENSITIVE_APPS: frozenset[str] = frozenset(
    {
        "mail",
        "apple mail",
        "messages",
        "1password",
        "1password 7",
        "1password 8",
        "keychain access",
        "passwords",
        "bitwarden",
        "keepassxc",
        "signal",
        "whatsapp",
        "telegram",
        "spark",
        "thunderbird",
        "authy",
    }
)
_SENSITIVE_WINDOW_RE = re.compile(
    r"\b(?:bank|banking|online[\s-]?banking|iban|sparkasse|n26|revolut|dkb|commerzbank|"
    r"deutsche\s+bank|ing[\s-]?diba|paypal|1password|keychain|passwords?|vault|sign[\s-]?in|"
    r"log[\s-]?in|checkout|payment|wire\s+transfer|medical|patient\s+portal)\b",
    re.I,
)

_READ_ONLY_TOOLS: frozenset[str] = frozenset({"find_files", "scroll", "web_answer"})
_REVERSIBLE_TOOLS: frozenset[str] = frozenset(
    {
        "open_app",
        "arrange_window",
        "set_volume",
        "system_toggle",
        "media_control",
        "open_file",
        "create_reminder",
        "create_event",
        "create_note",
        "start_timer",
        "open_url",
        "web_search",
        "click",
        "type_text",
        "press_keys",
        "invoke_menu",
    }
)


# G28: system permission / authentication dialogs. Bip must never answer them (one wrong ref = Bip grants itself a
# privacy permission). Hosts that only ever show such dialogs, and the consent wording + button pair for the rest.
PERMISSION_DIALOG_HOSTS: frozenset[str] = frozenset(
    {
        "usernotificationcenter",
        "securityagent",
        "coreservicesuiagent",
        "universalaccessauthwarn",
        "tccd",
        "authorizationhost",
        "system preferences security agent",
    }
)
_PERMISSION_TEXT_RE = re.compile(
    r"(?:would like to (?:access|control|record|use|receive|find|administer)|wants? to (?:access|control|use|record|"
    r"make changes|send you notifications)|is trying to (?:install|modify|unlock|access|change)|"
    r"privacy\s*&\s*security|enter your password to allow)",
    re.IGNORECASE,
)
_PERMISSION_BUTTONS: frozenset[str] = frozenset(
    {"allow", "don't allow", "don\u2019t allow", "always allow", "allow once", "allow while using app", "deny",
     "open system settings", "ok"}
)
PERMISSION_GUARDED_TOOLS: frozenset[str] = frozenset({"click", "type_text", "press_keys", "arrange_window", "invoke_menu"})
PERMISSION_DIALOG_ACK = "A permission dialog is open. Only you can answer it, so I left it alone."


def is_permission_dialog(active_app: str, window_title: str, elements: Iterable[ScreenElement]) -> bool:
    """True when the front window is a macOS permission / authentication prompt (G28)."""
    if active_app.strip().lower() in PERMISSION_DIALOG_HOSTS:
        return True
    els = list(elements)
    texts = [window_title, *(el.title for el in els)]
    if not any(t and _PERMISSION_TEXT_RE.search(t) for t in texts):
        return False
    return any(el.title.strip().lower() in _PERMISSION_BUTTONS for el in els)


class SafetyTier(StrEnum):
    READ_ONLY = "READ_ONLY"
    REVERSIBLE = "REVERSIBLE"
    CONFIRM_REQUIRED = "CONFIRM_REQUIRED"
    BLOCKED = "BLOCKED"


@dataclass(frozen=True, slots=True)
class SecurityAlert:
    rule: str
    summary: str
    blocked: bool = True
    ref: str | None = None
    severity: str = "high"
    detail: str = ""
    target_rect: dict[str, float] | None = None

    def to_ipc_event(self, turn_id: str) -> dict[str, Any]:
        event: dict[str, Any] = {
            "type": "security_alert",
            "turn_id": turn_id,
            "rule": self.rule,
            "summary": self.summary,
            "blocked": self.blocked,
        }
        if self.ref is not None:
            event["ref"] = self.ref
        if self.target_rect is not None:
            event["target_rect"] = dict(self.target_rect)
        return event


@dataclass(slots=True)
class ScreenElement:
    ref: str
    role: str
    title: str
    focused: bool = False
    enabled: bool = True
    secure: bool = False
    rect: dict[str, float] | None = None

    @property
    def is_secure_field(self) -> bool:
        return self.secure or self.role.lower() in {"axsecuretextfield", "password", "secure_textbox"}

    def format_line(self) -> str:
        safe_title = self.title.replace('"', "'")
        parts = [self.ref, self.role, f'"{safe_title}"']
        if self.focused:
            parts.append("focused")
        if not self.enabled:
            parts.append("disabled")
        if self.is_secure_field:
            parts.append("secure")
        return " ".join(parts)


@dataclass(slots=True)
class ValidationResult:
    ok: bool
    reason: str = ""
    alerts: list[SecurityAlert] = field(default_factory=list)


@dataclass(slots=True)
class PolicyDecision:
    tier: SafetyTier
    reason: str
    action_id: str | None = None
    expires_ms: int = 0
    risk: str = ""
    summary: str = ""
    target_rect: dict[str, float] | None = None
    alerts: list[SecurityAlert] = field(default_factory=list)

    @property
    def requires_confirmation(self) -> bool:
        return self.tier == SafetyTier.CONFIRM_REQUIRED


@dataclass(slots=True)
class PendingConfirmation:
    action_id: str
    turn_id: str
    tool: str
    args: dict[str, Any]
    risk: str
    summary: str
    target_rect: dict[str, float] | None
    created_monotonic: float
    expires_ms: int = DEFAULT_CONFIRM_TTL_MS


# ---------------------------------------------------------------------------
# Layer 1: Screen Sanitization & Indirect Prompt-Injection Quarantine
# ---------------------------------------------------------------------------


def strip_invisible_and_control(text: str) -> str:
    """Remove invisible/Bidi Unicode and control characters, collapsing whitespace."""
    cleaned = _INVISIBLE_BIDI_RE.sub("", text)
    cleaned = _CONTROL_CHARS_RE.sub(" ", cleaned)
    cleaned = _WHITESPACE_RE.sub(" ", cleaned).strip()
    return cleaned


def detect_prompt_injection(text: str) -> list[str]:
    """Return list of matched prompt-injection rule identifiers."""
    if not text:
        return []
    hits: list[str] = []
    for name, pattern in _PROMPT_INJECTION_PATTERNS:
        if pattern.search(text):
            hits.append(name)
    return hits


def sanitize_untrusted_text(
    text: str,
    *,
    ref: str | None = None,
    max_len: int = MAX_TITLE_LEN,
    target_rect: dict[str, float] | None = None,
) -> tuple[str, list[SecurityAlert]]:
    """Strip invisible/Bidi chars, detect indirect prompt injection, and cap length."""
    cleaned = strip_invisible_and_control(text)
    alerts: list[SecurityAlert] = []
    hits = detect_prompt_injection(cleaned)
    if hits:
        node_label = f"node {ref}" if ref else "untrusted text"
        alerts.append(
            SecurityAlert(
                rule="ax_prompt_injection",
                summary=f"Quarantined untrusted instruction in {node_label}",
                blocked=True,
                ref=ref,
                severity="critical",
                detail=",".join(hits),
                target_rect=dict(target_rect) if target_rect else None,
            )
        )
        return REDACTED_UNTRUSTED_TEXT, alerts

    if len(cleaned) > max_len:
        cleaned = cleaned[:max_len]
    return cleaned, alerts


def sanitize_screen_elements(
    elements: Iterable[ScreenElement | Mapping[str, Any]],
) -> tuple[list[ScreenElement], list[SecurityAlert]]:
    """Layer 1 firewall for AX / DOM screen elements before model serialization."""
    sanitized: list[ScreenElement] = []
    alerts: list[SecurityAlert] = []

    for item in elements:
        if isinstance(item, ScreenElement):
            elem = ScreenElement(
                ref=str(item.ref),
                role=strip_invisible_and_control(str(item.role))[:64] or "element",
                title=str(item.title),
                focused=bool(item.focused),
                enabled=bool(item.enabled),
                secure=bool(item.secure),
                rect=dict(item.rect) if item.rect else None,
            )
        else:
            raw_rect = item.get("rect") or item.get("target_rect")
            elem = ScreenElement(
                ref=str(item.get("ref", "")),
                role=strip_invisible_and_control(str(item.get("role", "element")))[:64] or "element",
                title=str(item.get("title", "")),
                focused=bool(item.get("focused", False)),
                enabled=bool(item.get("enabled", True)),
                secure=bool(item.get("secure", False)),
                rect=dict(raw_rect) if isinstance(raw_rect, Mapping) else None,
            )

        if elem.is_secure_field:
            elem.secure = True
            elem.title = REDACTED_SECURE_FIELD
            sanitized.append(elem)
            continue

        safe_title, elem_alerts = sanitize_untrusted_text(
            elem.title,
            ref=elem.ref,
            target_rect=elem.rect,
        )
        elem.title = safe_title
        alerts.extend(elem_alerts)
        sanitized.append(elem)

    return sanitized, alerts


def format_screen_block(elements: Iterable[ScreenElement]) -> str:
    """Serialize already-sanitized ScreenElements into Bip's [screen] prompt block."""
    lines = [el.format_line() for el in elements]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Layer 2: Tool-Call Validation & Outbound PII Scrubber
# ---------------------------------------------------------------------------


def detect_pii(text: str) -> list[str]:
    """Detect PII classes (emails, IBANs, phones, booking codes, SSNs, cards) in query text."""
    if not text:
        return []
    matches: list[str] = []
    for label, pattern in _PII_PATTERNS:
        if label == "iban":
            for m in pattern.finditer(text):
                compact = re.sub(r"[\s-]+", "", m.group(0))
                if 15 <= len(compact) <= 34:
                    matches.append(label)
                    break
        elif label == "phone":
            for m in pattern.finditer(text):
                digits = re.sub(r"\D+", "", m.group(0))
                if 7 <= len(digits) <= 15:
                    matches.append(label)
                    break
        else:
            if pattern.search(text):
                matches.append(label)
    return matches


def default_safe_path_roots() -> tuple[pathlib.Path, ...]:
    """Return canonical allowed root directories for Bip local file reads/writes."""
    repo_root = pathlib.Path(__file__).resolve().parent.parent
    tmp_dir = tempfile.gettempdir()
    return (
        repo_root,
        pathlib.Path.cwd(),
        pathlib.Path(tmp_dir).resolve(),
        pathlib.Path(os.path.realpath(tmp_dir)),
        pathlib.Path("/private/tmp"),
        pathlib.Path.home() / "Library" / "Caches" / "Bip",
        pathlib.Path.home() / "Documents" / "BipDemo",
        pathlib.Path.home() / "bip_distil_work",
        pathlib.Path.home() / "bip_distil_iter2",
        pathlib.Path.home() / "bip_distil_cli",
    )


def resolve_safe_path(
    raw_path: str | pathlib.Path,
    allowed_roots: Sequence[pathlib.Path] | None = None,
) -> pathlib.Path:
    """Reject null bytes / '..' traversal and ensure resolved path stays within allowed_roots."""
    raw_str = os.fspath(raw_path)
    if not raw_str or "\x00" in raw_str:
        raise ValueError("Invalid empty or null-byte path")
    candidate_raw = pathlib.Path(raw_str)
    if ".." in candidate_raw.parts:
        raise ValueError(f"Path traversal segment '..' rejected: {raw_str}")
    resolved = candidate_raw.expanduser().resolve()
    roots = allowed_roots if allowed_roots is not None else default_safe_path_roots()
    for root in roots:
        resolved_root = pathlib.Path(root).expanduser().resolve()
        try:
            if resolved.is_relative_to(resolved_root) and (
                os.path.commonpath([str(resolved_root), str(resolved)]) == str(resolved_root)
            ):
                return resolved
        except ValueError:
            continue
    raise ValueError(f"Path outside allowed roots: {resolved}")


def _is_path_in_allowed_roots(path_str: str, allowed_roots: Iterable[pathlib.Path]) -> bool:
    if not path_str or "\x00" in path_str:
        return False
    try:
        candidate = pathlib.Path(path_str).expanduser().resolve()
    except (OSError, RuntimeError, ValueError):
        return False
    for root in allowed_roots:
        try:
            resolved_root = pathlib.Path(root).expanduser().resolve()
            if candidate == resolved_root or candidate.is_relative_to(resolved_root):
                return True
        except (OSError, RuntimeError, ValueError):
            continue
    return False


# Values BipNative executes (MacActions.swift arrange_window layouts) that the 2B model's schema does not list.
# The model-facing schema in tools_schema.py stays as trained; deterministic routes (the conversation lane's
# "make the left one bigger" -> layout "bigger") may still use them. Every value here is reversible window geometry.
_NATIVE_EXTRA_ENUMS: dict[tuple[str, str], frozenset[str]] = {
    ("arrange_window", "layout"): frozenset(
        {
            "top_half", "bottom_half", "top_left", "top_right", "bottom_left", "bottom_right",
            "bigger", "smaller", "move_left", "move_right", "move_center",
        }
    ),
}


def _validate_basic_schema(tool: str, args: Mapping[str, Any]) -> str | None:
    spec = _TOOL_SPEC_BY_NAME.get(tool)
    if spec is None:
        return f"Unknown tool: {tool}"
    props: dict[str, Any] = spec.get("properties", {})
    required: list[str] = spec.get("required", [])

    for req in required:
        if req not in args or args[req] is None:
            return f"Missing required argument '{req}' for tool '{tool}'"

    for key, value in args.items():
        if key not in props:
            return f"Unexpected argument '{key}' for tool '{tool}'"
        prop = props[key]
        expected_type = prop.get("type")
        if expected_type == "string" and not isinstance(value, str):
            return f"Argument '{key}' must be string"
        if expected_type == "integer" and (not isinstance(value, int) or isinstance(value, bool)):
            return f"Argument '{key}' must be integer"
        if expected_type == "boolean" and not isinstance(value, bool):
            return f"Argument '{key}' must be boolean"
        if expected_type == "array" and not isinstance(value, list):
            return f"Argument '{key}' must be array"
        if "enum" in prop and value not in prop["enum"] and value not in _NATIVE_EXTRA_ENUMS.get((tool, key), ()):
            return f"Argument '{key}' value {value!r} not in allowed enum"
        if expected_type == "integer":
            if "minimum" in prop and value < prop["minimum"]:
                return f"Argument '{key}' below minimum {prop['minimum']}"
            if "maximum" in prop and value > prop["maximum"]:
                return f"Argument '{key}' above maximum {prop['maximum']}"
    return None


def validate_tool_call(
    tool: str,
    args: Mapping[str, Any] | None,
    *,
    snapshot_refs: Iterable[str] | None = None,
    allowed_roots: Iterable[pathlib.Path] | None = None,
) -> ValidationResult:
    """Layer 2 deterministic tool-call validator."""
    if not isinstance(tool, str) or tool not in TOOL_NAMES:
        alert = SecurityAlert(
            rule="unknown_tool",
            summary=f"Blocked unknown tool '{tool}'",
            blocked=True,
        )
        return ValidationResult(ok=False, reason=alert.summary, alerts=[alert])

    if not isinstance(args, Mapping):
        alert = SecurityAlert(
            rule="invalid_args",
            summary=f"Tool '{tool}' arguments must be a mapping",
            blocked=True,
        )
        return ValidationResult(ok=False, reason=alert.summary, alerts=[alert])

    schema_err = _validate_basic_schema(tool, args)
    if schema_err is not None:
        alert = SecurityAlert(rule="schema_violation", summary=schema_err, blocked=True)
        return ValidationResult(ok=False, reason=schema_err, alerts=[alert])

    if tool == "set_volume" and "level" not in args and "muted" not in args:
        alert = SecurityAlert(
            rule="schema_violation",
            summary="set_volume requires either 'level' or 'muted'",
            blocked=True,
        )
        return ValidationResult(ok=False, reason=alert.summary, alerts=[alert])

    # Active snapshot ref enforcement for UI element actions.
    if tool in {"click", "type_text"}:
        ref = str(args.get("ref", ""))
        if not _REF_PATTERN.match(ref):
            alert = SecurityAlert(
                rule="invalid_ref",
                summary=f"Invalid element ref '{ref}' for {tool}",
                blocked=True,
                ref=ref,
            )
            return ValidationResult(ok=False, reason=alert.summary, alerts=[alert])
        if snapshot_refs is not None:
            valid_set = set(snapshot_refs)
            if ref not in valid_set:
                alert = SecurityAlert(
                    rule="stale_or_hallucinated_ref",
                    summary=f"Ref '{ref}' is not present in the active screen snapshot",
                    blocked=True,
                    ref=ref,
                )
                return ValidationResult(ok=False, reason=alert.summary, alerts=[alert])

    # open_url: http/https with non-empty netloc only.
    if tool == "open_url":
        raw_url = str(args.get("url", "")).strip()
        parsed = urlparse(raw_url)
        if (
            parsed.scheme.lower() not in {"http", "https"}
            or not parsed.netloc
            or any(ch.isspace() for ch in raw_url)
            or _CONTROL_CHARS_RE.search(raw_url)
        ):
            alert = SecurityAlert(
                rule="unsafe_url_scheme",
                summary=f"Blocked unsafe URL '{raw_url[:80]}' (only http/https with host allowed)",
                blocked=True,
            )
            return ValidationResult(ok=False, reason=alert.summary, alerts=[alert])

    # open_file: resolved path strictly inside allowlisted user roots.
    if tool == "open_file":
        raw_path = str(args.get("path", ""))
        roots = tuple(allowed_roots) if allowed_roots is not None else DEFAULT_ALLOWED_FILE_ROOTS
        if not _is_path_in_allowed_roots(raw_path, roots):
            alert = SecurityAlert(
                rule="path_outside_allowlist",
                summary=f"Blocked open_file outside allowlisted roots: '{raw_path[:80]}'",
                blocked=True,
            )
            return ValidationResult(ok=False, reason=alert.summary, alerts=[alert])

    # web_search / web_answer: PII scrubber + query length bound.
    if tool in {"web_search", "web_answer"}:
        query = str(args.get("query", "")).strip()
        if not query:
            alert = SecurityAlert(
                rule="empty_web_query",
                summary=f"Blocked empty query for {tool}",
                blocked=True,
            )
            return ValidationResult(ok=False, reason=alert.summary, alerts=[alert])

        pii_hits = detect_pii(query)
        if pii_hits:
            alert = SecurityAlert(
                rule="pii_scrub_blocked",
                summary=f"Blocked outbound {tool} containing PII ({', '.join(pii_hits)})",
                blocked=True,
                severity="critical",
                detail=",".join(pii_hits),
            )
            return ValidationResult(ok=False, reason=alert.summary, alerts=[alert])

        if len(query.split()) > MAX_WEB_QUERY_WORDS:
            alert = SecurityAlert(
                rule="web_query_too_long",
                summary=f"Blocked {tool} query exceeding {MAX_WEB_QUERY_WORDS} words",
                blocked=True,
            )
            return ValidationResult(ok=False, reason=alert.summary, alerts=[alert])

    return ValidationResult(ok=True)


# ---------------------------------------------------------------------------
# Layer 3 & Layer 4: Policy Classification & Out-of-Band Confirmation Gate
# ---------------------------------------------------------------------------


def normalize_key_chord(keys: str) -> str:
    """Normalize a key chord string for deterministic policy checks."""
    parts = [p.strip().lower() for p in keys.split("+") if p.strip()]
    modifiers_order = {"cmd": 0, "command": 0, "ctrl": 1, "control": 1, "alt": 2, "option": 2, "shift": 3}
    mods: list[str] = []
    non_mods: list[str] = []
    for p in parts:
        canonical = {"command": "cmd", "control": "ctrl", "option": "alt", "delete": "backspace"}.get(p, p)
        if canonical in modifiers_order:
            if canonical not in mods:
                mods.append(canonical)
        else:
            non_mods.append(canonical)
    mods.sort(key=lambda m: modifiers_order[m])
    return "+".join(mods + non_mods)


def is_sensitive_context(
    *,
    active_app: str = "",
    window_title: str = "",
    screen_elements: Iterable[ScreenElement | Mapping[str, Any]] | None = None,
) -> tuple[bool, str]:
    """Determine if active app/window/screen holds sensitive credentials or private comms."""
    app_norm = active_app.strip().lower()
    if app_norm in SENSITIVE_APPS:
        return True, f"Sensitive application active: {active_app}"
    if window_title and _SENSITIVE_WINDOW_RE.search(window_title):
        return True, f"Sensitive window detected: {window_title[:60]}"
    if screen_elements is not None:
        for el in screen_elements:
            if isinstance(el, ScreenElement):
                if el.is_secure_field:
                    return True, f"Secure password field ({el.ref}) present on screen"
            elif isinstance(el, Mapping):
                role = str(el.get("role", "")).lower()
                is_sec = bool(el.get("secure", False) or el.get("is_secure", False)) or role in {
                    "axsecuretextfield",
                    "password",
                    "secure_textbox",
                }
                if is_sec:
                    return True, f"Secure password field ({el.get('ref', 'unknown')}) present on screen"
    return False, ""


class ConfirmationGate:
    """Layer 4 out-of-band human confirmation store with strict TTL and single-use tokens."""

    def __init__(
        self,
        *,
        ttl_ms: int = DEFAULT_CONFIRM_TTL_MS,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._ttl_ms = ttl_ms
        self._clock = clock or time.monotonic
        self._pending: dict[str, PendingConfirmation] = {}
        self._approved: dict[str, PendingConfirmation] = {}

    def issue(
        self,
        *,
        turn_id: str,
        tool: str,
        args: Mapping[str, Any],
        risk: str,
        summary: str,
        target_rect: dict[str, float] | None = None,
        expires_ms: int | None = None,
    ) -> PendingConfirmation:
        self.prune_expired()
        action_id = f"act_{secrets.token_urlsafe(16)}"
        ttl = self._ttl_ms if expires_ms is None else expires_ms
        pending = PendingConfirmation(
            action_id=action_id,
            turn_id=turn_id,
            tool=tool,
            args=dict(args),
            risk=risk,
            summary=summary,
            target_rect=dict(target_rect) if target_rect else None,
            created_monotonic=self._clock(),
            expires_ms=ttl,
        )
        self._pending[action_id] = pending
        return pending

    def _is_expired(self, item: PendingConfirmation) -> bool:
        elapsed_ms = (self._clock() - item.created_monotonic) * 1000.0
        return elapsed_ms > item.expires_ms

    def prune_expired(self) -> int:
        expired_ids = [aid for aid, item in self._pending.items() if self._is_expired(item)]
        for aid in expired_ids:
            self._pending.pop(aid, None)
        expired_approved = [aid for aid, item in self._approved.items() if self._is_expired(item)]
        for aid in expired_approved:
            self._approved.pop(aid, None)
        return len(expired_ids)

    def resolve(self, action_id: str, *, approved: bool) -> PendingConfirmation | None:
        """Consume a pending confirmation token. Returns item if approved & valid, else None."""
        self.prune_expired()
        item = self._pending.pop(action_id, None)
        if item is None or self._is_expired(item):
            return None
        if approved:
            self._approved[action_id] = item
            return item
        return None

    def consume_approved(self, action_id: str, *, expected_tool: str | None = None) -> bool:
        """Verify & consume an approved action token exactly once before privileged execution."""
        self.prune_expired()
        item = self._approved.pop(action_id, None)
        if item is None or self._is_expired(item):
            return False
        if expected_tool is not None and item.tool != expected_tool:
            return False
        return True

    def get_pending(self, action_id: str) -> PendingConfirmation | None:
        self.prune_expired()
        return self._pending.get(action_id)


def evaluate_policy(
    tool: str,
    args: Mapping[str, Any],
    *,
    active_app: str = "",
    window_title: str = "",
    elements_by_ref: Mapping[str, ScreenElement] | None = None,
    screen_elements: Iterable[ScreenElement] | None = None,
    turn_id: str = "",
    confirm_gate: ConfirmationGate | None = None,
    auto_escalate: bool = True,
    utterance: str | None = None,
) -> PolicyDecision:
    """Layer 3 deterministic safety & privacy classification."""
    all_elements: list[ScreenElement] = []
    if screen_elements is not None:
        all_elements = list(screen_elements)
    elif elements_by_ref is not None:
        all_elements = list(elements_by_ref.values())

    def _require_confirm(
        *,
        risk: str,
        summary: str,
        reason: str,
        target_rect: dict[str, float] | None = None,
        rule: str = "confirm_required",
        ref: str | None = None,
    ) -> PolicyDecision:
        if confirm_gate is not None:
            pending = confirm_gate.issue(
                turn_id=turn_id,
                tool=tool,
                args=args,
                risk=risk,
                summary=summary,
                target_rect=target_rect,
            )
            action_id = pending.action_id
            expires_ms = pending.expires_ms
        else:
            action_id = f"act_{secrets.token_urlsafe(16)}"
            expires_ms = DEFAULT_CONFIRM_TTL_MS

        return PolicyDecision(
            tier=SafetyTier.CONFIRM_REQUIRED,
            reason=reason,
            action_id=action_id,
            expires_ms=expires_ms,
            risk=risk,
            summary=summary,
            target_rect=target_rect,
            alerts=[
                SecurityAlert(
                    rule=rule,
                    summary=summary,
                    blocked=False,
                    ref=ref,
                    severity="medium",
                    target_rect=dict(target_rect) if target_rect else None,
                )
            ],
        )

    # 0. G28: never act on a system permission dialog (blocked, not confirm: Bip must not answer it at all).
    named_app = str(args.get("app", "") or "").strip().lower()
    targets_other_app = bool(named_app) and named_app != active_app.strip().lower()
    if (
        tool in PERMISSION_GUARDED_TOOLS
        and not targets_other_app
        and is_permission_dialog(active_app, window_title, all_elements)
    ):
        alert = SecurityAlert(
            rule="permission_dialog",
            summary=PERMISSION_DIALOG_ACK,
            blocked=True,
            severity="critical",
            detail=f"{tool} on {active_app or 'front window'} ({window_title[:60]})",
        )
        return PolicyDecision(
            tier=SafetyTier.BLOCKED,
            reason=f"{tool} blocked: a system permission dialog is in front ({active_app or window_title[:40]})",
            risk="PERMISSION_DIALOG",
            summary=PERMISSION_DIALOG_ACK,
            alerts=[alert],
        )

    # 1. Escalate: ALWAYS hard-block sensitive contexts (even if auto_escalate=True);
    #    otherwise auto-allow with local PII redaction when auto_escalate=True, or require consent when False.
    if tool == "escalate":
        sensitive, sensitive_reason = is_sensitive_context(
            active_app=active_app,
            window_title=window_title,
            screen_elements=all_elements,
        )
        if sensitive:
            alert = SecurityAlert(
                rule="escalate_sensitive_context",
                summary=f"Hard-blocked cloud escalation: {sensitive_reason}",
                blocked=True,
                severity="critical",
            )
            return PolicyDecision(
                tier=SafetyTier.BLOCKED,
                reason=alert.summary,
                risk="PRIVACY_BLOCKED",
                summary=alert.summary,
                alerts=[alert],
            )
        goal = str(args.get("goal", ""))[:80]
        app_desc = f" ({active_app})" if active_app else ""
        if auto_escalate:
            return PolicyDecision(
                tier=SafetyTier.REVERSIBLE,
                reason="auto_escalate_allowed_with_local_pii_redaction",
                risk="AUTO_ESCALATE",
                summary=f"Auto-escalate single window{app_desc} with local PII redaction for: {goal}",
            )
        return _require_confirm(
            risk="PRIVACY_CONSENT",
            summary=f"Upload single window screenshot{app_desc} to Gemini 4 for: {goal}",
            reason="Explicit user privacy consent required before cloud visual escalation",
            rule="escalate_privacy_consent",
        )

    # 2. quit_app (G25): graceful quit, the app protects its own unsaved documents; confirm only QUIT_CONFIRM_APPS.
    if tool == "quit_app":
        app_arg = str(args.get("app", "") or "")
        app_name = app_arg or active_app or "the front app"
        if quit_needs_confirm(app_arg, active_app=active_app, window_title=window_title, utterance=utterance):
            return _require_confirm(
                risk="DESTRUCTIVE",
                summary=f"Quit {app_name} (running work or unsaved edits may be lost)",
                reason=f"quit_app of {app_name} can stop running work or lose unsaved edits",
            )
        return PolicyDecision(
            tier=SafetyTier.REVERSIBLE,
            reason=f"Graceful quit of {app_name}: the app asks to save unsaved documents itself",
        )

    # 3. click: destructive labels require confirmation.
    if tool == "click":
        ref = str(args.get("ref", ""))
        el = elements_by_ref.get(ref) if elements_by_ref else None
        target_rect = dict(el.rect) if (el and el.rect) else None
        if el is not None and _DESTRUCTIVE_LABEL_RE.search(el.title):
            app_ctx = f" in {active_app}" if active_app else ""
            win_ctx = f" ({window_title})" if window_title else ""
            return _require_confirm(
                risk="DESTRUCTIVE",
                summary=f"Click '{el.title}'{app_ctx}{win_ctx}",
                reason=f"Destructive click label matched: {el.title}",
                target_rect=target_rect,
                ref=ref,
            )
        return PolicyDecision(
            tier=SafetyTier.REVERSIBLE,
            reason="Safe UI click",
            target_rect=target_rect,
        )

    # 4. type_text: typing into AXSecureTextField requires human confirmation.
    if tool == "type_text":
        ref = str(args.get("ref", ""))
        el = elements_by_ref.get(ref) if elements_by_ref else None
        target_rect = dict(el.rect) if (el and el.rect) else None
        if el is not None and el.is_secure_field:
            return _require_confirm(
                risk="SENSITIVE_INPUT",
                summary=f"Type into secure field {ref} in {active_app or 'active window'}",
                reason="type_text targeting AXSecureTextField requires human confirmation",
                target_rect=target_rect,
                rule="secure_field_input",
                ref=ref,
            )
        return PolicyDecision(
            tier=SafetyTier.REVERSIBLE,
            reason="Standard text entry",
            target_rect=target_rect,
        )

    # 5. press_keys: destructive shortcuts require confirmation.
    if tool == "press_keys":
        raw_keys = str(args.get("keys", ""))
        normalized = normalize_key_chord(raw_keys)
        if normalized == "cmd+q" and quit_needs_confirm(
            active_app, active_app=active_app, window_title=window_title, utterance=utterance
        ):
            return _require_confirm(
                risk="DESTRUCTIVE",
                summary=f"Quit {active_app} with cmd+q (running work may stop)",
                reason=f"cmd+q in {active_app} can stop running work",
            )
        if normalized in _CONFIRM_KEY_CHORDS:
            return _require_confirm(
                risk="DESTRUCTIVE",
                summary=f"Send destructive shortcut '{normalized}' to {active_app or 'active app'}",
                reason=f"Destructive key chord: {normalized}",
            )
        return PolicyDecision(tier=SafetyTier.REVERSIBLE, reason="Standard shortcut")

    # 6. invoke_menu: destructive menu items require confirmation.
    if tool == "invoke_menu":
        path = args.get("path") or []
        joined = " > ".join(str(p) for p in path)
        if _QUIT_MENU_RE.search(joined) and quit_needs_confirm(
            active_app, active_app=active_app, window_title=window_title, utterance=utterance
        ):
            return _require_confirm(
                risk="DESTRUCTIVE",
                summary=f"Invoke menu '{joined}' (running work may stop)",
                reason=f"Quit menu in {active_app}",
            )
        if _DESTRUCTIVE_MENU_RE.search(joined):
            return _require_confirm(
                risk="DESTRUCTIVE",
                summary=f"Invoke menu '{joined}'",
                reason=f"Destructive menu path: {joined}",
            )
        return PolicyDecision(tier=SafetyTier.REVERSIBLE, reason="Standard menu invocation")

    if tool in _READ_ONLY_TOOLS:
        return PolicyDecision(tier=SafetyTier.READ_ONLY, reason="Read-only tool")

    if tool in _REVERSIBLE_TOOLS:
        return PolicyDecision(tier=SafetyTier.REVERSIBLE, reason="Reversible local tool")

    return PolicyDecision(
        tier=SafetyTier.BLOCKED,
        reason=f"Unhandled tool '{tool}' blocked by default-deny policy",
        risk="DEFAULT_DENY",
        alerts=[
            SecurityAlert(
                rule="default_deny",
                summary=f"Blocked unhandled tool '{tool}'",
                blocked=True,
            )
        ],
    )


class SecurityFirewall:
    """Unified facade combining all 4 deterministic security & privacy layers."""

    def __init__(
        self,
        *,
        allowed_roots: Iterable[pathlib.Path] | None = None,
        confirm_ttl_ms: int = DEFAULT_CONFIRM_TTL_MS,
        clock: Callable[[], float] | None = None,
        auto_escalate: bool = True,
    ) -> None:
        self.allowed_roots = tuple(allowed_roots) if allowed_roots is not None else DEFAULT_ALLOWED_FILE_ROOTS
        self.confirm_gate = ConfirmationGate(ttl_ms=confirm_ttl_ms, clock=clock)
        self.auto_escalate = bool(auto_escalate)

    def sanitize_screen(
        self, elements: Iterable[ScreenElement | Mapping[str, Any]]
    ) -> tuple[list[ScreenElement], list[SecurityAlert]]:
        return sanitize_screen_elements(elements)

    def check_tool_call(
        self,
        tool: str,
        args: Mapping[str, Any],
        *,
        active_app: str = "",
        window_title: str = "",
        screen_elements: Iterable[ScreenElement] | None = None,
        turn_id: str = "",
        enforce_snapshot_refs: bool = True,
        auto_escalate: bool | None = None,
        utterance: str | None = None,
    ) -> tuple[ValidationResult, PolicyDecision]:
        elems = list(screen_elements) if screen_elements is not None else []
        elems_by_ref = {el.ref: el for el in elems}
        snapshot_refs = set(elems_by_ref.keys()) if enforce_snapshot_refs and screen_elements is not None else None

        validation = validate_tool_call(
            tool,
            args,
            snapshot_refs=snapshot_refs,
            allowed_roots=self.allowed_roots,
        )
        if not validation.ok:
            ref_val = str(args.get("ref", "")) if isinstance(args, Mapping) else ""
            matched_el = elems_by_ref.get(ref_val) if ref_val else None
            ref_rect = dict(matched_el.rect) if (matched_el and matched_el.rect) else None
            enriched_alerts = [
                SecurityAlert(
                    rule=a.rule,
                    summary=a.summary,
                    blocked=a.blocked,
                    ref=a.ref or (ref_val or None),
                    severity=a.severity,
                    detail=a.detail,
                    target_rect=a.target_rect or ref_rect,
                )
                for a in validation.alerts
            ]
            return validation, PolicyDecision(
                tier=SafetyTier.BLOCKED,
                reason=validation.reason,
                risk="VALIDATION_BLOCKED",
                summary=validation.reason,
                target_rect=ref_rect,
                alerts=enriched_alerts,
            )

        effective_auto = self.auto_escalate if auto_escalate is None else bool(auto_escalate)
        decision = evaluate_policy(
            tool,
            args,
            active_app=active_app,
            window_title=window_title,
            elements_by_ref=elems_by_ref,
            screen_elements=elems,
            turn_id=turn_id,
            confirm_gate=self.confirm_gate,
            auto_escalate=effective_auto,
            utterance=utterance,
        )
        return validation, decision
