"""Ghost OS-inspired Deterministic Local Workflow Recipes Engine for Bip.

"Figure out a workflow once, run it deterministically forever."

Provides sub-millisecond, zero-hallucination local workflow matching and
execution plans built strictly on Bip's frozen 21-tool schema
(`core.tools_schema.TOOL_NAMES`) and Layer-2 security validator
(`core.security.validate_tool_call`).

Key components:
1. `RecipeStep`, `Recipe`, `RecipeMatch`: Strongly validated, immutable
   dataclasses with JSON serialization (`to_dict` / `from_dict`).
2. `build_gmail_compose_url`: RFC 3986 percent-encoded Gmail compose URL
   builder with strict email and scheme validation (blocks `javascript:`,
   control characters, and invalid addresses).
3. Built-in deterministic macOS recipes:
   - `stage-showtime`
   - `gmail-compose`
   - `gmail-inbox`
   - `spotify-play`
   - `focus-mode`
   - `coding-workspace`
   - `meeting-prep`
4. `RecipeRegistry`: Thread-safe recipe store loading built-ins plus custom
   JSON recipes from `~/Library/Caches/Bip/recipes/*.json` with safe path
   validation (`..` rejected), atomic `0o600` writes, strict slug enforcement
   (`^[a-z0-9][a-z0-9_-]{0,47}$`), and graceful skipping of corrupt files.
"""

from __future__ import annotations

import json
import os
import pathlib
import re
import tempfile
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote, urlparse

from core.security import strip_invisible_and_control, validate_tool_call
from core.tools_schema import TOOL_NAMES, TOOLS

__all__ = [
    "BUILTIN_RECIPE_NAMES",
    "DEFAULT_RECIPES_DIR",
    "MAX_RECIPE_STEPS",
    "RECIPES_DIR_ENV",
    "RECIPE_SLUG_RE",
    "SCHEMA_VERSION",
    "Recipe",
    "RecipeMatch",
    "RecipeRegistry",
    "RecipeStep",
    "build_gmail_compose_url",
    "default_builtin_recipes",
    "detect_default_editor",
    "is_valid_email",
    "validate_recipe_name",
]

DEFAULT_RECIPES_DIR = pathlib.Path("~/Library/Caches/Bip/recipes")
RECIPES_DIR_ENV = "BIP_RECIPES_DIR"
SCHEMA_VERSION = 1

RECIPE_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,47}$")
MAX_RECIPE_STEPS = 12
MAX_RECIPE_TRIGGERS = 32
MAX_RECIPE_FILE_BYTES = 64 * 1024
MAX_UTTERANCE_CHARS = 2048
MAX_EMAIL_LEN = 254
MAX_SUBJECT_LEN = 250
MAX_BODY_LEN = 4000

BUILTIN_RECIPE_NAMES: frozenset[str] = frozenset(
    {
        "stage-showtime",
        "gmail-compose",
        "gmail-inbox",
        "spotify-play",
        "focus-mode",
        "coding-workspace",
        "meeting-prep",
    }
)

_TOOL_SPEC_BY_NAME: dict[str, dict[str, Any]] = {
    t["function"]["name"]: t["function"]["parameters"] for t in TOOLS
}

_PLACEHOLDER_RE = re.compile(r"\{([a-zA-Z][a-zA-Z0-9_.-]{0,31})\}")
_WHITESPACE_RE = re.compile(r"\s+")
_TRAILING_PUNCT_RE = re.compile(r"[.!?,\s]+$")
_LEADING_WRAPPER_RE = re.compile(
    r"^(?:(?:hey\s+bip|bip|ok\s+bip|okay\s+bip)[\s,.:;-]+)*"
    r"(?:(?:please|kindly)[\s,]+)*"
    r"(?:(?:can|could|would|will)\s+you\s+)?"
    r"(?:(?:please|kindly)\s+)?"
    r"(?:go\s+ahead\s+and\s+)?",
    re.IGNORECASE,
)
_TRAILING_PLEASE_RE = re.compile(r"(?:[\s,]+(?:please|thanks|thank\s+you))+$", re.IGNORECASE)

# Strict RFC-style email regex (ASCII practical subset, rejects spaces/schemes/control chars).
_EMAIL_RE = re.compile(
    r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@"
    r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$"
)
_UNSAFE_SCHEME_RE = re.compile(r"(?:javascript|vbscript|data|file|about)\s*:", re.IGNORECASE)

# ---------------------------------------------------------------------------
# Canonical App & Preference Resolution Helpers
# ---------------------------------------------------------------------------

_EDITOR_PREF_KEYS: tuple[str, ...] = (
    "editor",
    "code_editor",
    "code editor",
    "ide",
    "coding",
    "preferred_editor",
)
_MAIL_PREF_KEYS: tuple[str, ...] = ("email", "mail", "mail_client", "email_client")

_EDITOR_ALIASES: dict[str, str] = {
    "vscode": "Visual Studio Code",
    "vs code": "Visual Studio Code",
    "visual studio code": "Visual Studio Code",
    "code": "Visual Studio Code",
    "cursor": "Cursor",
    "terminal": "Terminal",
    "apple terminal": "Terminal",
    "iterm": "iTerm",
    "iterm2": "iTerm",
    "zed": "Zed",
    "xcode": "Xcode",
    "pycharm": "PyCharm",
    "sublime": "Sublime Text",
    "sublime text": "Sublime Text",
    "webstorm": "WebStorm",
    "intellij": "IntelliJ IDEA",
    "intellij idea": "IntelliJ IDEA",
    "vim": "Terminal",
    "neovim": "Terminal",
    "nvim": "Terminal",
}

_NON_GMAIL_CLIENTS: frozenset[str] = frozenset(
    {
        "mail",
        "apple mail",
        "spark",
        "outlook",
        "microsoft outlook",
        "thunderbird",
        "airmail",
        "mimestream",
        "hey",
        "fastmail",
        "proton mail",
        "protonmail",
    }
)

# ---------------------------------------------------------------------------
# Precompiled Built-in Intent Patterns (Conservative, Linear-Time, <1 ms)
# ---------------------------------------------------------------------------

_APPLE_MAIL_MENTION_RE = re.compile(
    r"\b(?:apple\s+mail|mail\s+app|(?:in|with|via|using|on)\s+mail)\b",
    re.IGNORECASE,
)

# 0. stage-showtime: Stage Pitch Command #1 (DND + Keynote left + Notes right + 4:30 Pitch timer).
_STAGE_ON_IN_FIVE_RE = re.compile(
    r"^i(?:['’]m|\s+am)\s+on\s+in\s+(?:five|5)\b",
    re.IGNORECASE,
)
_STAGE_MODE_RE = re.compile(
    r"^(?:(?:start|enable|activate|enter|turn\s+on|begin|launch|go\s+to)\s+(?:my\s+|the\s+)?)?"
    r"(?:stage\s+(?:mode|showtime|setup|prep)|showtime(?:\s+mode)?)$",
    re.IGNORECASE,
)
_STAGE_DND_WORD_RE = re.compile(r"\bdnd\b", re.IGNORECASE)
_STAGE_DND_OFF_RE = re.compile(
    r"\b(?:turn\s+off|disable|deactivate|stop|exit|leave)\s+(?:do\s+not\s+disturb|dnd)\b",
    re.IGNORECASE,
)

# 1. gmail-compose: requires an explicit email address with '@' to avoid hijacking
#    natural commands like "email Mom about dinner" (no address).
_GMAIL_COMPOSE_RE = re.compile(
    r"^(?:(?:compose|write|draft|send|start|new)\s+(?:an?\s+)?(?:g?mail|e-?mail)(?:\s+message)?\s+to|"
    r"(?:g?mail|e-?mail)(?:\s+to)?)\s+"
    r"(?P<to>\S+@\S+?)"
    r"(?:"
    r"[\s,]+(?:about|regarding|re:|(?:with\s+)?subject(?:\s+is)?|titled)\s+(?P<subject_first>.+?)"
    r"(?:[\s,]+(?:(?:and\s+)?(?:saying|say)|(?:and\s+)?with\s+(?:the\s+)?(?:body|message)|"
    r"(?:and\s+)?(?:body|message)(?:\s+is)?)\s+(?P<body_after_subject>.+))?"
    r"|"
    r"[\s,]+(?:(?:and\s+)?(?:saying|say)|with\s+(?:the\s+)?(?:body|message)|"
    r"(?:body|message)(?:\s+is)?)\s+(?P<body_only>.+)"
    r")?$",
    re.IGNORECASE,
)

# 2. gmail-inbox: explicit Gmail or generic email inbox (guarded against Apple Mail),
#    optionally signaling a read-last-email follow-up for the multi-step agent loop.
_GMAIL_READ_LAST_CLAUSE = (
    r"(?:[\s,]+and|\s*,)\s+"
    r"(?:read|check|show(?:\s+me)?|open|summarize|tell\s+me(?:\s+about)?)\s+"
    r"(?:my\s+|the\s+)?(?:last|latest|newest|most\s+recent|recent|top|first|unread)\s+"
    r"(?:e-?mail|mail|message|gmail)"
)
_GMAIL_EXPLICIT_INBOX_RE = re.compile(
    r"^(?:(?:open|check|launch|show(?:\s+me)?|go\s+to|pull\s+up|bring\s+up)\s+(?:my\s+)?gmail(?:\s+inbox)?|"
    r"gmail\s+inbox)"
    r"(?:\s+(?:in|on)\s+(?:google\s+)?chrome)?"
    r"(?P<read_last>" + _GMAIL_READ_LAST_CLAUSE + r")?$",
    re.IGNORECASE,
)
_GMAIL_DIRECT_READ_LAST_RE = re.compile(
    r"^(?:read|check|show(?:\s+me)?|summarize)\s+"
    r"(?:my\s+|the\s+)?(?:last|latest|newest|most\s+recent|recent|top|first|unread)\s+"
    r"(?:gmail(?:\s+(?:e-?mail|mail|message))?|"
    r"(?:e-?mail|mail|message)\s+(?:in|on)\s+gmail)$",
    re.IGNORECASE,
)
_EMAIL_INBOX_RE = re.compile(
    r"^(?:open|check|show(?:\s+me)?|go\s+to)\s+(?:my\s+)?e-?mail(?:\s+inbox)?"
    r"(?:\s+(?:in|on)\s+(?P<target>google\s+chrome|chrome|gmail|browser))?"
    r"(?P<read_last>" + _GMAIL_READ_LAST_CLAUSE + r")?$",
    re.IGNORECASE,
)

# 3. spotify-play: guarantees both open_app("Spotify") + media_control("play").
_SPOTIFY_NON_PLAY_RE = re.compile(
    r"\b(?:pause|stop|skip|next|previous|quit|close|mute|apple\s+music)\b",
    re.IGNORECASE,
)
_SPOTIFY_PLAY_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"^(?:open|launch|start)\s+spotify(?:[\s,]+and|\s*,)\s+"
        r"(?:play|start\s+playing|put\s+on|resume)(?:\s+.{1,120})?$",
        re.IGNORECASE,
    ),
    re.compile(
        r"^(?:play|start\s+playing|put\s+on)"
        r"(?:\s+[a-z0-9][a-z0-9\s'&.,/-]{0,60})?"
        r"\s+(?:on|in)\s+spotify$",
        re.IGNORECASE,
    ),
    re.compile(
        r"^(?:start|play|resume)\s+(?:(?:some\s+)?music\s+(?:on|in)\s+)?spotify$",
        re.IGNORECASE,
    ),
)

# 4. focus-mode: dark mode on + mute + 25-minute Focus timer.
_FOCUS_MODE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"^(?:(?:start|enable|activate|enter|turn\s+on|begin)\s+(?:a\s+|my\s+)?)?"
        r"(?:focus\s+mode|deep\s+work\s+mode)$",
        re.IGNORECASE,
    ),
    re.compile(
        r"^(?:(?:start|begin|launch)\s+(?:a\s+|my\s+)?pomodoro(?:\s+(?:timer|session|mode))?|"
        r"pomodoro\s+(?:mode|timer))$",
        re.IGNORECASE,
    ),
    re.compile(
        r"^(?:start|enter|begin)\s+(?:a\s+)?deep\s+work(?:\s+session)?$",
        re.IGNORECASE,
    ),
)

# 5. coding-workspace: preferred editor left half + Google Chrome right half.
_CODING_WORKSPACE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"^(?:(?:open|start|launch|enable|activate|set\s+up|setup)\s+(?:my\s+|the\s+)?)?"
        r"(?:coding\s+(?:setup|workspace|mode)|"
        r"work\s+(?:setup|workspace)|"
        r"(?:dev|developer)\s+(?:setup|workspace))$",
        re.IGNORECASE,
    ),
)

# 6. meeting-prep: Calendar + 50% volume.
_MEETING_PREP_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"^(?:(?:start|enable|activate|enter|turn\s+on)\s+(?:my\s+)?)?meeting\s+mode$",
        re.IGNORECASE,
    ),
    re.compile(
        r"^(?:(?:prep|prepare|get\s+ready)\s+for\s+(?:a\s+|my\s+|the\s+)?meeting|"
        r"(?:start\s+)?meeting\s+prep)$",
        re.IGNORECASE,
    ),
)


# ---------------------------------------------------------------------------
# Validation & Sanitization Utilities
# ---------------------------------------------------------------------------


def validate_recipe_name(name: str) -> str:
    """Validate and return a strict recipe slug matching `^[a-z0-9][a-z0-9_-]{0,47}$`."""
    if not isinstance(name, str) or not RECIPE_SLUG_RE.fullmatch(name):
        raise ValueError(
            f"Invalid recipe name {name!r}: must match {RECIPE_SLUG_RE.pattern}"
        )
    return name


def _sanitize_inline(text: str, *, max_len: int = 240) -> str:
    """Strip invisible/control characters and normalize whitespace."""
    if not isinstance(text, str):
        return ""
    cleaned = strip_invisible_and_control(text)
    cleaned = _WHITESPACE_RE.sub(" ", cleaned).strip()
    if len(cleaned) > max_len:
        cleaned = cleaned[:max_len].rstrip()
    return cleaned


def _sanitize_multiline(text: str, *, max_len: int = MAX_BODY_LEN) -> str:
    """Sanitize multiline body text while preserving clean newlines."""
    if not isinstance(text, str):
        return ""
    # Normalize CRLF/CR to LF before stripping other control chars.
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    parts = [strip_invisible_and_control(line).strip() for line in normalized.split("\n")]
    cleaned = "\n".join(parts).strip()
    if len(cleaned) > max_len:
        cleaned = cleaned[:max_len].rstrip()
    return cleaned


def is_valid_email(address: str) -> bool:
    """Validate an email address strictly (no schemes, no spaces, no control chars)."""
    if not isinstance(address, str):
        return False
    candidate = address.strip()
    if not candidate or len(candidate) > MAX_EMAIL_LEN:
        return False
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in candidate):
        return False
    if _UNSAFE_SCHEME_RE.search(candidate) or "://" in candidate:
        return False
    if ".." in candidate:
        return False
    return bool(_EMAIL_RE.fullmatch(candidate))


def build_gmail_compose_url(to: str, subject: str = "", body: str = "") -> str:
    """Build an RFC 3986 percent-encoded Gmail compose URL with strict validation.

    Uses Ghost OS's deterministic Gmail compose endpoint:
    `https://mail.google.com/mail/?view=cm&fs=1&to=...&su=...&body=...`
    """
    raw_to = to.strip() if isinstance(to, str) else ""
    if not is_valid_email(raw_to):
        raise ValueError(f"Invalid email address for Gmail compose: {raw_to!r}")

    clean_subject = _sanitize_inline(subject, max_len=MAX_SUBJECT_LEN)
    clean_body = _sanitize_multiline(body, max_len=MAX_BODY_LEN)

    params: list[tuple[str, str]] = [
        ("view", "cm"),
        ("fs", "1"),
        ("to", raw_to),
    ]
    if clean_subject:
        params.append(("su", clean_subject))
    if clean_body:
        params.append(("body", clean_body))

    # Strict RFC 3986 percent-encoding (spaces -> %20, all reserved chars encoded).
    encoded = "&".join(f"{k}={quote(v, safe='')}" for k, v in params)
    url = f"https://mail.google.com/mail/?{encoded}"

    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.netloc != "mail.google.com":
        raise ValueError("Generated Gmail URL failed host/scheme verification")
    return url


def _is_placeholder_string(value: Any) -> bool:
    return isinstance(value, str) and bool(_PLACEHOLDER_RE.search(value))


def _validate_step_template(tool: str, args_template: Mapping[str, Any]) -> None:
    """Validate that a recipe step uses a frozen Bip tool and allowed argument keys/types."""
    if not isinstance(tool, str) or tool not in TOOL_NAMES:
        raise ValueError(f"Unknown or forbidden recipe tool {tool!r}; must be in TOOL_NAMES")
    if not isinstance(args_template, Mapping):
        raise TypeError(f"Recipe step args_template for {tool!r} must be a mapping")

    spec = _TOOL_SPEC_BY_NAME[tool]
    props: dict[str, Any] = spec.get("properties", {})
    required: list[str] = spec.get("required", [])

    for req in required:
        if req not in args_template or args_template[req] is None:
            raise ValueError(f"Recipe step {tool!r} missing required argument {req!r}")

    for key, value in args_template.items():
        if key not in props:
            raise ValueError(f"Recipe step {tool!r} has unexpected argument {key!r}")
        if _is_placeholder_string(value):
            continue
        prop = props[key]
        expected_type = prop.get("type")
        if expected_type == "string" and not isinstance(value, str):
            raise ValueError(f"Recipe step {tool!r} argument {key!r} must be string")
        if expected_type == "integer" and (not isinstance(value, int) or isinstance(value, bool)):
            raise ValueError(f"Recipe step {tool!r} argument {key!r} must be integer")
        if expected_type == "boolean" and not isinstance(value, bool):
            raise ValueError(f"Recipe step {tool!r} argument {key!r} must be boolean")
        if expected_type == "array" and not isinstance(value, list):
            raise ValueError(f"Recipe step {tool!r} argument {key!r} must be array")
        if "enum" in prop and value not in prop["enum"]:
            raise ValueError(
                f"Recipe step {tool!r} argument {key!r} value {value!r} not in {prop['enum']}"
            )
        if expected_type == "integer":
            if "minimum" in prop and value < prop["minimum"]:
                raise ValueError(f"Recipe step {tool!r} argument {key!r} below minimum")
            if "maximum" in prop and value > prop["maximum"]:
                raise ValueError(f"Recipe step {tool!r} argument {key!r} above maximum")

    if tool == "set_volume" and "level" not in args_template and "muted" not in args_template:
        raise ValueError("Recipe step 'set_volume' requires either 'level' or 'muted'")


def detect_default_editor(applications_dir: pathlib.Path | None = None) -> str:
    """Detect an installed preferred editor on macOS (VS Code -> Cursor -> Terminal)."""
    app_root = applications_dir if applications_dir is not None else pathlib.Path("/Applications")
    for app_name in ("Visual Studio Code", "Cursor"):
        try:
            if (app_root / f"{app_name}.app").exists():
                return app_name
        except OSError:
            continue
    return "Terminal"


def _resolve_editor_from_preferences(
    preferences: Mapping[str, str] | None,
    default_editor: str,
) -> str:
    if preferences:
        lowered = {str(k).strip().lower(): str(v).strip() for k, v in preferences.items() if v}
        for key in _EDITOR_PREF_KEYS:
            raw = lowered.get(key)
            if raw:
                clean = _sanitize_inline(raw, max_len=64)
                if clean:
                    return _EDITOR_ALIASES.get(clean.lower(), clean)
    return default_editor


def _prefers_non_gmail_mail_client(preferences: Mapping[str, str] | None) -> bool:
    if not preferences:
        return False
    lowered = {str(k).strip().lower(): str(v).strip().lower() for k, v in preferences.items() if v}
    for key in _MAIL_PREF_KEYS:
        val = lowered.get(key)
        if not val:
            continue
        if "gmail" in val or "chrome" in val:
            return False
        if val in _NON_GMAIL_CLIENTS:
            return True
    return False


def _validate_safe_dir_path(raw_dir: str | pathlib.Path) -> pathlib.Path:
    """Reject empty paths, null bytes, and '..' traversal segments in a directory path."""
    raw_str = os.fspath(raw_dir)
    if not raw_str or "\x00" in raw_str:
        raise ValueError("Invalid empty or null-byte recipes directory path")
    candidate = pathlib.Path(raw_str)
    if ".." in candidate.parts:
        raise ValueError(f"Path traversal segment '..' rejected: {raw_str}")
    return candidate.expanduser().resolve()


def _safe_recipe_file_path(recipes_dir: pathlib.Path, name: str) -> pathlib.Path:
    """Build and verify a recipe JSON file path strictly inside `recipes_dir`."""
    slug = validate_recipe_name(name)
    if "/" in slug or "\\" in slug or "\x00" in slug or ".." in slug:
        raise ValueError(f"Unsafe recipe filename slug: {slug!r}")
    base = recipes_dir.resolve()
    target = (base / f"{slug}.json").resolve()
    if not (
        target.is_relative_to(base)
        and os.path.commonpath([str(base), str(target)]) == str(base)
        and target.parent == base
    ):
        raise ValueError(f"Recipe path escapes recipes directory: {target}")
    return target


def _normalize_utterance(utterance: str) -> tuple[str, str]:
    """Return (case_preserved_clean, lowercase_clean) with wake/politeness wrappers removed."""
    if not isinstance(utterance, str):
        return "", ""
    if len(utterance) > MAX_UTTERANCE_CHARS:
        return "", ""
    cleaned = _sanitize_inline(utterance, max_len=MAX_UTTERANCE_CHARS)
    if not cleaned:
        return "", ""
    stripped = _LEADING_WRAPPER_RE.sub("", cleaned).strip()
    stripped = _TRAILING_PUNCT_RE.sub("", stripped).strip()
    # Preserve trailing politeness words inside dictated email bodies (utterances with '@').
    if "@" not in stripped:
        stripped = _TRAILING_PLEASE_RE.sub("", stripped).strip()
        stripped = _TRAILING_PUNCT_RE.sub("", stripped).strip()
    if not stripped:
        return "", ""
    return stripped, stripped.lower()


# ---------------------------------------------------------------------------
# Recipe Schema Dataclasses
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class RecipeStep:
    """Single deterministic tool invocation inside a workflow recipe."""

    tool: str
    args_template: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.args_template, Mapping):
            raise TypeError("args_template must be a mapping")
        copied = dict(self.args_template)
        _validate_step_template(self.tool, copied)
        object.__setattr__(self, "args_template", copied)

    @property
    def args(self) -> dict[str, Any]:
        """Convenience alias for `args_template`."""
        return self.args_template

    def as_tuple(self) -> tuple[str, dict[str, Any]]:
        return (self.tool, dict(self.args_template))

    def to_dict(self) -> dict[str, Any]:
        return {
            "tool": self.tool,
            "args_template": dict(self.args_template),
        }

    @classmethod
    def from_dict(cls, raw: Any) -> RecipeStep:
        if isinstance(raw, RecipeStep):
            return raw
        if isinstance(raw, (list, tuple)) and len(raw) == 2:
            tool, args = raw[0], raw[1]
            if not isinstance(tool, str) or not isinstance(args, Mapping):
                raise ValueError("Tuple step must be (tool: str, args: mapping)")
            return cls(tool=tool, args_template=dict(args))
        if not isinstance(raw, Mapping):
            raise TypeError("Recipe step must be a mapping or (tool, args) pair")
        tool = raw.get("tool")
        if not isinstance(tool, str):
            raise TypeError("Recipe step missing string 'tool'")
        args = raw.get("args_template")
        if args is None:
            args = raw.get("args", {})
        if not isinstance(args, Mapping):
            raise TypeError(f"Recipe step {tool!r} args must be a mapping")
        return cls(tool=tool, args_template=dict(args))


@dataclass(frozen=True, slots=True)
class Recipe:
    """Deterministic multi-step local workflow definition."""

    name: str
    description: str
    triggers: tuple[str, ...]
    steps: tuple[RecipeStep, ...]
    spoken_ack: str = ""
    builtin: bool = False

    def __post_init__(self) -> None:
        slug = validate_recipe_name(self.name)
        desc = _sanitize_inline(self.description, max_len=240)
        if not desc:
            raise ValueError(f"Recipe {slug!r} must have a non-empty description")

        if not isinstance(self.triggers, Sequence) or isinstance(self.triggers, (str, bytes)):
            raise TypeError(f"Recipe {slug!r} triggers must be a sequence of strings")
        norm_triggers: list[str] = []
        for trig in self.triggers:
            clean_trig = _sanitize_inline(str(trig), max_len=160)
            if clean_trig:
                norm_triggers.append(clean_trig)
        if not norm_triggers:
            raise ValueError(f"Recipe {slug!r} must have at least one non-empty trigger")
        if len(norm_triggers) > MAX_RECIPE_TRIGGERS:
            raise ValueError(
                f"Recipe {slug!r} exceeds maximum {MAX_RECIPE_TRIGGERS} triggers"
            )

        if not isinstance(self.steps, Sequence) or isinstance(self.steps, (str, bytes)):
            raise TypeError(f"Recipe {slug!r} steps must be a sequence of RecipeStep")
        norm_steps: list[RecipeStep] = []
        for step in self.steps:
            norm_steps.append(RecipeStep.from_dict(step))
        if not norm_steps:
            raise ValueError(f"Recipe {slug!r} must have at least one step")
        if len(norm_steps) > MAX_RECIPE_STEPS:
            raise ValueError(f"Recipe {slug!r} exceeds maximum {MAX_RECIPE_STEPS} steps")

        ack = _sanitize_inline(self.spoken_ack, max_len=200) if self.spoken_ack else ""

        object.__setattr__(self, "name", slug)
        object.__setattr__(self, "description", desc)
        object.__setattr__(self, "triggers", tuple(norm_triggers))
        object.__setattr__(self, "steps", tuple(norm_steps))
        object.__setattr__(self, "spoken_ack", ack)
        object.__setattr__(self, "builtin", bool(self.builtin))

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "name": self.name,
            "description": self.description,
            "triggers": list(self.triggers),
            "steps": [step.to_dict() for step in self.steps],
            "spoken_ack": self.spoken_ack,
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any], *, builtin: bool = False) -> Recipe:
        if not isinstance(raw, Mapping):
            raise TypeError("Recipe JSON payload must be an object")
        name = raw.get("name")
        description = raw.get("description")
        triggers = raw.get("triggers")
        steps = raw.get("steps")
        spoken_ack = raw.get("spoken_ack", "")
        if not isinstance(name, str) or not isinstance(description, str):
            raise TypeError("Recipe requires string 'name' and 'description'")
        if not isinstance(spoken_ack, str):
            raise TypeError("Recipe 'spoken_ack' must be a string")
        return cls(
            name=name,
            description=description,
            triggers=triggers,  # type: ignore[arg-type]
            steps=steps,  # type: ignore[arg-type]
            spoken_ack=spoken_ack,
            builtin=builtin,
        )


_TOGGLE_NAMES: dict[str, str] = {
    "dnd": "Do Not Disturb",
    "dark_mode": "Dark Mode",
    "wifi": "Wi-Fi",
    "bluetooth": "Bluetooth",
    "night_shift": "Night Shift",
}
_LAYOUT_PHRASES: dict[str, str] = {
    "left_half": "on the left",
    "right_half": "on the right",
    "top_half": "on the top",
    "bottom_half": "on the bottom",
    "maximize": "full screen",
    "center": "centered",
    "next_display": "on the other display",
}


def describe_step(tool: str, args: Mapping[str, Any]) -> str:
    """Short spoken phrase for one recipe step ("Keynote on the left", "4:30 Pitch timer")."""
    a = dict(args or {})
    if tool == "system_toggle":
        name = _TOGGLE_NAMES.get(str(a.get("setting", "")), str(a.get("setting", "setting")).replace("_", " "))
        return f"{name} {a.get('state', '')}".strip()
    if tool == "open_app":
        return f"{a.get('app', 'app')} open"
    if tool == "open_file":
        return f"{pathlib.Path(str(a.get('path', 'file'))).stem} open"
    if tool == "arrange_window":
        where = _LAYOUT_PHRASES.get(str(a.get("layout", "")), str(a.get("layout", "")).replace("_", " "))
        return f"{a.get('app') or 'window'} {where}".strip()
    if tool == "start_timer":
        try:
            mins, secs = divmod(int(a.get("duration_sec", 0)), 60)
        except (TypeError, ValueError):
            mins, secs = 0, 0
        label = str(a.get("label") or "").strip()
        return f"{mins}:{secs:02d} {label + ' ' if label else ''}timer"
    return tool.replace("_", " ")


@dataclass(frozen=True, slots=True)
class RecipeMatch:
    """Resolved deterministic workflow ready for direct tool execution."""

    recipe: Recipe
    steps: tuple[RecipeStep, ...]
    matched_trigger: str
    variables: dict[str, str] = field(default_factory=dict)
    spoken_ack: str = ""
    elapsed_ms: float = 0.0

    @property
    def recipe_name(self) -> str:
        return self.recipe.name

    def as_tool_calls(self) -> list[dict[str, Any]]:
        """Return concrete tool-call dicts `[{'tool': ..., 'args': {...}}, ...]`."""
        return [{"tool": s.tool, "args": dict(s.args_template)} for s in self.steps]

    def outcome_ack(self, outcomes: Sequence[tuple[str, Mapping[str, Any], bool]]) -> str:
        """Spoken ack built from what actually happened, never from the plan.

        `outcomes` = (tool, args, ok) per executed step. Every step ran and succeeded -> the recipe's own ack.
        Otherwise name what worked, what failed and what never ran, so Bip never says "tiled" over a failure.
        """
        if outcomes and len(outcomes) >= len(self.steps) and all(ok for _, _, ok in outcomes):
            return self.spoken_ack or "Done."
        done = [describe_step(t, a) for t, a, ok in outcomes if ok]
        failed = [describe_step(t, a) for t, a, ok in outcomes if not ok]
        skipped = [describe_step(s.tool, s.args_template) for s in self.steps[len(outcomes):]]
        parts: list[str] = []
        if done:
            parts.append("Done: " + ", ".join(done) + ".")
        if failed:
            parts.append("Didn't work: " + ", ".join(failed) + ".")
        if skipped:
            parts.append("Not run: " + ", ".join(skipped) + ".")
        return " ".join(parts) or "Nothing ran."


# ---------------------------------------------------------------------------
# Template Rendering & Safe Custom Trigger Compilation
# ---------------------------------------------------------------------------


def _render_template_string(template: str, variables: Mapping[str, str]) -> str:
    def _replace(match: re.Match[str]) -> str:
        key = match.group(1)
        if key not in variables:
            raise KeyError(key)
        return variables[key]

    return _PLACEHOLDER_RE.sub(_replace, template)


def _render_args_template(
    tool: str,
    args_template: Mapping[str, Any],
    variables: Mapping[str, str],
) -> dict[str, Any]:
    spec = _TOOL_SPEC_BY_NAME[tool]
    props: dict[str, Any] = spec.get("properties", {})
    rendered: dict[str, Any] = {}

    for key, value in args_template.items():
        if isinstance(value, str) and _PLACEHOLDER_RE.search(value):
            substituted = _render_template_string(value, variables)
            expected_type = props.get(key, {}).get("type")
            if expected_type == "integer":
                rendered[key] = int(substituted.strip())
            elif expected_type == "boolean":
                low = substituted.strip().lower()
                if low in {"true", "1", "yes", "on"}:
                    rendered[key] = True
                elif low in {"false", "0", "no", "off"}:
                    rendered[key] = False
                else:
                    raise ValueError(f"Cannot coerce {substituted!r} to boolean for {key!r}")
            else:
                rendered[key] = substituted
        elif isinstance(value, list):
            out_list: list[Any] = []
            for item in value:
                if isinstance(item, str) and _PLACEHOLDER_RE.search(item):
                    out_list.append(_render_template_string(item, variables))
                else:
                    out_list.append(item)
            rendered[key] = out_list
        else:
            rendered[key] = value
    return rendered


MAX_TRIGGER_PLACEHOLDERS = 4


def _compile_custom_trigger(trigger: str) -> tuple[str, re.Pattern[str]]:
    """Compile a custom trigger phrase (with optional `{var}` slots) into a linear regex."""
    norm = _TRAILING_PUNCT_RE.sub("", _sanitize_inline(trigger, max_len=160)).strip()
    if not norm:
        raise ValueError("Trigger cannot be empty")

    placeholders = list(_PLACEHOLDER_RE.finditer(norm))
    if len(placeholders) > MAX_TRIGGER_PLACEHOLDERS:
        raise ValueError(
            f"Custom trigger exceeds maximum placeholder slots ({MAX_TRIGGER_PLACEHOLDERS})"
        )

    pieces: list[str] = ["^"]
    seen_vars: set[str] = set()
    pos = 0
    for match in placeholders:
        literal = norm[pos : match.start()]
        if literal:
            pieces.append(re.escape(literal))
        var_name = match.group(1)
        if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]{0,31}", var_name):
            raise ValueError(f"Unsupported placeholder variable name: {var_name!r}")
        if var_name in seen_vars:
            raise ValueError(f"Duplicate placeholder {var_name!r} in trigger {trigger!r}")
        seen_vars.add(var_name)
        # Non-greedy bounded capture prevents catastrophic backtracking while
        # allowing dots (domains, emails, versions) inside captured slots.
        pieces.append(f"(?P<{var_name}>[^\\r\\n]{{1,160}}?)")
        pos = match.end()

    tail = norm[pos:]
    if tail:
        pieces.append(re.escape(tail))
    pieces.append("$")
    return norm, re.compile("".join(pieces), re.IGNORECASE)


def _render_and_validate_steps(
    recipe: Recipe,
    variables: Mapping[str, str],
) -> tuple[RecipeStep, ...] | None:
    """Render all recipe steps with `variables` and verify every step via Layer-2 security."""
    rendered_steps: list[RecipeStep] = []
    for step in recipe.steps:
        try:
            rendered_args = _render_args_template(step.tool, step.args_template, variables)
            concrete = RecipeStep(tool=step.tool, args_template=rendered_args)
        except (KeyError, ValueError, TypeError):
            return None
        validation = validate_tool_call(concrete.tool, concrete.args_template)
        if not validation.ok:
            return None
        rendered_steps.append(concrete)
    return tuple(rendered_steps)


def _render_spoken_ack(template: str, variables: Mapping[str, str]) -> str:
    if not template:
        return ""
    if not _PLACEHOLDER_RE.search(template):
        return template
    try:
        return _sanitize_inline(_render_template_string(template, variables), max_len=200)
    except KeyError:
        return template


# ---------------------------------------------------------------------------
# Built-in High-Value macOS Workflow Recipes
# ---------------------------------------------------------------------------


def default_builtin_recipes() -> tuple[Recipe, ...]:
    """Return Bip's 7 built-in deterministic macOS computer-use recipes."""
    return (
        Recipe(
            name="stage-showtime",
            description=(
                "Stage pitch setup: enable Do Not Disturb, tile Keynote left and Notes right, "
                "and start a 4:30 Pitch timer."
            ),
            triggers=(
                "i'm on in five",
                "stage mode",
                "do not disturb, open the deck, keynote left, notes right, 4:30 timer",
            ),
            steps=(
                RecipeStep("system_toggle", {"setting": "dnd", "state": "on"}),
                RecipeStep("open_app", {"app": "Keynote"}),
                RecipeStep("arrange_window", {"app": "Keynote", "layout": "left_half"}),
                RecipeStep("open_app", {"app": "Notes"}),
                RecipeStep("arrange_window", {"app": "Notes", "layout": "right_half"}),
                RecipeStep("start_timer", {"duration_sec": 270, "label": "Pitch"}),
            ),
            spoken_ack="Stage mode ready: Do Not Disturb on, Keynote and Notes tiled, 4:30 pitch timer started.",
            builtin=True,
        ),
        Recipe(
            name="gmail-compose",
            description="Open a pre-filled Gmail compose window with RFC 3986 encoded recipient, subject, and body.",
            triggers=(
                "email {to} about {subject} saying {body}",
                "compose email to {to} about {subject} saying {body}",
                "send email to {to} about {subject} saying {body}",
            ),
            steps=(RecipeStep("open_url", {"url": "{gmail_url}"}),),
            spoken_ack="Opening Gmail compose to {to}.",
            builtin=True,
        ),
        Recipe(
            name="gmail-inbox",
            description="Open Gmail inbox directly in the browser without hijacking Apple Mail.",
            triggers=(
                "open gmail",
                "check my gmail",
                "open my email",
                "open gmail and read my last mail",
            ),
            steps=(
                RecipeStep("open_url", {"url": "https://mail.google.com/mail/u/0/#inbox"}),
            ),
            spoken_ack="Opening Gmail inbox.",
            builtin=True,
        ),
        Recipe(
            name="spotify-play",
            description="Launch Spotify and start media playback in two guaranteed steps.",
            triggers=(
                "open spotify and play",
                "open spotify and play lo-fi",
                "play music on spotify",
                "play something chill on spotify",
                "start spotify",
            ),
            steps=(
                RecipeStep("open_app", {"app": "Spotify"}),
                RecipeStep("media_control", {"action": "play"}),
            ),
            spoken_ack="Opening Spotify and playing music.",
            builtin=True,
        ),
        Recipe(
            name="focus-mode",
            description="Enable dark mode, mute audio, and start a 25-minute Focus Pomodoro timer.",
            triggers=(
                "focus mode",
                "deep work mode",
                "start pomodoro",
            ),
            steps=(
                RecipeStep("system_toggle", {"setting": "dark_mode", "state": "on"}),
                RecipeStep("set_volume", {"muted": True}),
                RecipeStep("start_timer", {"duration_sec": 1500, "label": "Focus"}),
            ),
            spoken_ack="Starting focus mode with a 25-minute timer.",
            builtin=True,
        ),
        Recipe(
            name="coding-workspace",
            description="Tile preferred code editor on the left half and Google Chrome on the right half.",
            triggers=(
                "coding setup",
                "work setup",
                "dev workspace",
            ),
            steps=(
                RecipeStep("open_app", {"app": "{editor}"}),
                RecipeStep("arrange_window", {"layout": "left_half", "app": "{editor}"}),
                RecipeStep("open_app", {"app": "Google Chrome"}),
                RecipeStep("arrange_window", {"layout": "right_half", "app": "Google Chrome"}),
            ),
            spoken_ack="Setting up coding workspace with {editor} and Google Chrome.",
            builtin=True,
        ),
        Recipe(
            name="meeting-prep",
            description="Open Calendar and set output volume to 50 percent before a meeting.",
            triggers=(
                "meeting mode",
                "prep for meeting",
            ),
            steps=(
                RecipeStep("open_app", {"app": "Calendar"}),
                RecipeStep("set_volume", {"level": 50}),
            ),
            spoken_ack="Preparing for your meeting: Calendar open, volume at 50 percent.",
            builtin=True,
        ),
    )


# ---------------------------------------------------------------------------
# Built-in Matchers (Conservative & Sub-1 ms)
# ---------------------------------------------------------------------------


DECK_PATH_ENV = "BIP_DECK_PATH"
DEFAULT_DECK_DIRS: tuple[pathlib.Path, ...] = (pathlib.Path("~/Documents/BipDemo"),)
_DECK_SUFFIX = ".key"


def find_stage_deck(
    preferences: Mapping[str, str] | None,
    search_dirs: Sequence[str | os.PathLike[str]] = DEFAULT_DECK_DIRS,
) -> str | None:
    """The Keynote deck "open the deck" means: preference `deck_path`, then $BIP_DECK_PATH, then the newest
    `.key` (file or package) directly inside `search_dirs`. Cheap (one scandir per dir); None when unknown."""
    for raw in ((preferences or {}).get("deck_path"), os.environ.get(DECK_PATH_ENV)):
        if raw:
            cand = pathlib.Path(str(raw)).expanduser()
            if cand.suffix.lower() == _DECK_SUFFIX and cand.exists():
                return str(cand.resolve())
    newest: tuple[float, str] | None = None
    for d in search_dirs:
        try:
            entries = os.scandir(pathlib.Path(d).expanduser())
        except OSError:
            continue
        with entries:
            for e in entries:
                if e.name.startswith(".") or not e.name.lower().endswith(_DECK_SUFFIX):
                    continue
                try:
                    mtime = e.stat().st_mtime
                except OSError:
                    continue
                if newest is None or mtime > newest[0]:
                    newest = (mtime, str(pathlib.Path(e.path).resolve()))
    return newest[1] if newest else None


def _with_stage_deck(
    steps: tuple[RecipeStep, ...],
    preferences: Mapping[str, str] | None,
    search_dirs: Sequence[str | os.PathLike[str]],
) -> tuple[RecipeStep, ...]:
    """Swap `open_app Keynote` for `open_file <deck>` so the window Bip tiles is the deck, not Keynote's chooser."""
    deck = find_stage_deck(preferences, search_dirs)
    if not deck or not validate_tool_call("open_file", {"path": deck}).ok:
        return steps
    out = list(steps)
    for i, st in enumerate(out):
        if st.tool == "open_app" and str(st.args_template.get("app", "")).lower() == "keynote":
            out[i] = RecipeStep("open_file", {"path": deck})
            break
    return tuple(out)


def _match_stage_showtime(
    _clean: str,
    low: str,
    _preferences: Mapping[str, str] | None,
    _default_editor: str,
) -> tuple[str, dict[str, str]] | None:
    if "on in " in low and _STAGE_ON_IN_FIVE_RE.match(low):
        return ("stage-showtime", {})
    if ("stage" in low or "showtime" in low) and _STAGE_MODE_RE.match(low):
        return ("stage-showtime", {})
    if "keynote" in low and "notes" in low:
        if _STAGE_DND_OFF_RE.search(low):
            return None
        has_dnd = "do not disturb" in low or bool(_STAGE_DND_WORD_RE.search(low))
        has_deck = "deck" in low or "slides" in low or "presentation" in low
        has_timer = (
            "timer" in low
            or "4:30" in low
            or "four-and-a-half" in low
            or "four and a half" in low
            or "4.5" in low
        )
        if (has_dnd and (has_deck or has_timer)) or (has_deck and has_timer):
            return ("stage-showtime", {})
    return None


def _match_gmail_compose(
    clean: str,
    low: str,
    _preferences: Mapping[str, str] | None,
    _default_editor: str,
) -> tuple[str, dict[str, str]] | None:
    if "@" not in clean:
        return None
    if _APPLE_MAIL_MENTION_RE.search(low):
        return None
    m = _GMAIL_COMPOSE_RE.match(clean)
    if m is None:
        return None
    raw_to = (m.group("to") or "").strip(".,;:<>\"'")
    if not is_valid_email(raw_to):
        return None
    subject = _sanitize_inline(
        (m.group("subject_first") or "").rstrip(",;: "),
        max_len=MAX_SUBJECT_LEN,
    )
    body = _sanitize_multiline(
        m.group("body_after_subject") or m.group("body_only") or "",
        max_len=MAX_BODY_LEN,
    )
    try:
        gmail_url = build_gmail_compose_url(raw_to, subject=subject, body=body)
    except ValueError:
        return None
    return (
        "gmail-compose",
        {
            "to": raw_to,
            "subject": subject,
            "body": body,
            "gmail_url": gmail_url,
        },
    )


def _match_gmail_inbox(
    _clean: str,
    low: str,
    preferences: Mapping[str, str] | None,
    _default_editor: str,
) -> tuple[str, dict[str, str]] | None:
    if "mail" not in low:
        return None
    if _APPLE_MAIL_MENTION_RE.search(low):
        return None
    m_gmail = _GMAIL_EXPLICIT_INBOX_RE.match(low)
    if m_gmail is not None:
        if m_gmail.group("read_last"):
            return ("open gmail and read last email", {"follow_up": "read_last_email"})
        return ("open gmail", {})
    if "gmail" in low and _GMAIL_DIRECT_READ_LAST_RE.match(low):
        return ("open gmail and read last email", {"follow_up": "read_last_email"})
    m = _EMAIL_INBOX_RE.match(low)
    if m is None:
        return None
    explicit_target = (m.group("target") or "").strip().lower()
    if not explicit_target and _prefers_non_gmail_mail_client(preferences):
        return None
    if m.group("read_last"):
        return ("open my email and read last email", {"follow_up": "read_last_email"})
    return ("open my email", {})


def _match_spotify_play(
    _clean: str,
    low: str,
    _preferences: Mapping[str, str] | None,
    _default_editor: str,
) -> tuple[str, dict[str, str]] | None:
    if "spotify" not in low:
        return None
    if _SPOTIFY_NON_PLAY_RE.search(low):
        return None
    for pat in _SPOTIFY_PLAY_PATTERNS:
        if pat.match(low):
            return ("spotify-play", {})
    return None


def _match_focus_mode(
    _clean: str,
    low: str,
    _preferences: Mapping[str, str] | None,
    _default_editor: str,
) -> tuple[str, dict[str, str]] | None:
    if "focus" not in low and "deep work" not in low and "pomodoro" not in low:
        return None
    for pat in _FOCUS_MODE_PATTERNS:
        if pat.match(low):
            return ("focus-mode", {})
    return None


def _match_coding_workspace(
    _clean: str,
    low: str,
    preferences: Mapping[str, str] | None,
    default_editor: str,
) -> tuple[str, dict[str, str]] | None:
    if "setup" not in low and "workspace" not in low and "coding mode" not in low:
        return None
    for pat in _CODING_WORKSPACE_PATTERNS:
        if pat.match(low):
            editor = _resolve_editor_from_preferences(preferences, default_editor)
            return ("coding-workspace", {"editor": editor})
    return None


def _match_meeting_prep(
    _clean: str,
    low: str,
    _preferences: Mapping[str, str] | None,
    _default_editor: str,
) -> tuple[str, dict[str, str]] | None:
    if "meeting" not in low:
        return None
    for pat in _MEETING_PREP_PATTERNS:
        if pat.match(low):
            return ("meeting-prep", {})
    return None


_BuiltinMatcher = Callable[
    [str, str, Mapping[str, str] | None, str],
    tuple[str, dict[str, str]] | None,
]

_BUILTIN_MATCHERS: tuple[tuple[str, _BuiltinMatcher], ...] = (
    ("stage-showtime", _match_stage_showtime),
    ("gmail-compose", _match_gmail_compose),
    ("gmail-inbox", _match_gmail_inbox),
    ("spotify-play", _match_spotify_play),
    ("focus-mode", _match_focus_mode),
    ("coding-workspace", _match_coding_workspace),
    ("meeting-prep", _match_meeting_prep),
)


# ---------------------------------------------------------------------------
# RecipeRegistry
# ---------------------------------------------------------------------------


class RecipeRegistry:
    """Thread-safe registry for built-in and custom persisted workflow recipes."""

    def __init__(
        self,
        recipes_dir: str | pathlib.Path | None = None,
        *,
        default_editor: str | None = None,
        auto_load: bool = True,
        deck_search_dirs: Sequence[str | os.PathLike[str]] | None = None,
    ) -> None:
        self._deck_dirs: tuple[str | os.PathLike[str], ...] = (
            tuple(deck_search_dirs) if deck_search_dirs is not None else DEFAULT_DECK_DIRS
        )
        raw_dir: str | pathlib.Path
        if recipes_dir is not None:
            raw_dir = recipes_dir
        else:
            env_dir = os.environ.get(RECIPES_DIR_ENV, "").strip()
            raw_dir = env_dir if env_dir else DEFAULT_RECIPES_DIR

        self.recipes_dir: pathlib.Path = _validate_safe_dir_path(raw_dir)
        self._default_editor: str = (
            _sanitize_inline(default_editor, max_len=64)
            if default_editor
            else detect_default_editor()
        )
        self._lock = threading.RLock()
        self._builtins: dict[str, Recipe] = {r.name: r for r in default_builtin_recipes()}
        self._custom: dict[str, Recipe] = {}
        self._custom_compiled: dict[str, tuple[tuple[str, re.Pattern[str]], ...]] = {}
        self.load_errors: list[str] = []

        if auto_load:
            self.reload()

    def reload(self) -> int:
        """Load all valid custom JSON recipes from `recipes_dir`, skipping corrupt files."""
        with self._lock:
            self._custom.clear()
            self._custom_compiled.clear()
            self.load_errors.clear()

            if not self.recipes_dir.exists() or not self.recipes_dir.is_dir():
                return 0

            base = self.recipes_dir.resolve()
            loaded = 0
            try:
                entries = sorted(base.iterdir(), key=lambda p: p.name)
            except OSError as exc:
                self.load_errors.append(f"Failed listing {base}: {exc}")
                return 0

            for entry in entries:
                if entry.suffix.lower() != ".json" or entry.name.startswith("."):
                    continue
                if not RECIPE_SLUG_RE.fullmatch(entry.stem):
                    self.load_errors.append(f"Skipped invalid recipe filename: {entry.name}")
                    continue
                try:
                    resolved = entry.resolve()
                    if not (
                        resolved.is_relative_to(base)
                        and os.path.commonpath([str(base), str(resolved)]) == str(base)
                        and resolved.parent == base
                    ):
                        self.load_errors.append(f"Skipped unsafe symlink/path: {entry.name}")
                        continue
                    if not resolved.is_file():
                        continue
                    size = resolved.stat().st_size
                    if size <= 0 or size > MAX_RECIPE_FILE_BYTES:
                        self.load_errors.append(
                            f"Skipped empty or oversized recipe file: {entry.name}"
                        )
                        continue
                    raw_text = resolved.read_text(encoding="utf-8")
                    payload = json.loads(raw_text)
                    recipe = Recipe.from_dict(payload, builtin=False)
                    if recipe.name != entry.stem:
                        self.load_errors.append(
                            f"Skipped mismatched recipe slug {recipe.name!r} in {entry.name}"
                        )
                        continue
                    compiled = tuple(_compile_custom_trigger(t) for t in recipe.triggers)
                except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
                    self.load_errors.append(f"Skipped corrupt recipe {entry.name}: {exc}")
                    continue

                self._custom[recipe.name] = recipe
                self._custom_compiled[recipe.name] = compiled
                loaded += 1
            return loaded

    def save_recipe(self, recipe: Recipe) -> pathlib.Path:
        """Atomically persist a validated custom recipe to `recipes_dir/<slug>.json`."""
        if not isinstance(recipe, Recipe):
            raise TypeError("save_recipe expects a Recipe instance")
        slug = validate_recipe_name(recipe.name)
        compiled = tuple(_compile_custom_trigger(t) for t in recipe.triggers)

        # Normalize saved copy with builtin=False.
        persisted = Recipe(
            name=slug,
            description=recipe.description,
            triggers=recipe.triggers,
            steps=recipe.steps,
            spoken_ack=recipe.spoken_ack,
            builtin=False,
        )

        with self._lock:
            target = _safe_recipe_file_path(self.recipes_dir, slug)
            os.makedirs(self.recipes_dir, mode=0o700, exist_ok=True)
            serialized = (
                json.dumps(persisted.to_dict(), ensure_ascii=False, indent=2, sort_keys=True) + "\n"
            )

            tmp_name: str | None = None
            try:
                with tempfile.NamedTemporaryFile(
                    mode="w",
                    encoding="utf-8",
                    dir=str(self.recipes_dir),
                    prefix=f".{slug}.",
                    suffix=".tmp",
                    delete=False,
                ) as tmp_file:
                    tmp_name = tmp_file.name
                    os.chmod(tmp_name, 0o600)
                    tmp_file.write(serialized)
                    tmp_file.flush()
                    os.fsync(tmp_file.fileno())
                os.replace(tmp_name, str(target))
                os.chmod(target, 0o600)
                tmp_name = None
            finally:
                if tmp_name is not None:
                    try:
                        os.unlink(tmp_name)
                    except OSError:
                        pass

            self._custom[slug] = persisted
            self._custom_compiled[slug] = compiled
            return target

    def delete_recipe(self, name: str) -> bool:
        """Delete a custom recipe by strict slug. Returns True if a custom recipe was removed."""
        slug = validate_recipe_name(name)
        with self._lock:
            target = _safe_recipe_file_path(self.recipes_dir, slug)
            removed = slug in self._custom
            self._custom.pop(slug, None)
            self._custom_compiled.pop(slug, None)
            if target.exists() and target.is_file():
                target.unlink()
                removed = True
            return removed

    def get_recipe(self, name: str) -> Recipe | None:
        """Return the active recipe by slug (custom overrides built-in), or None."""
        if not isinstance(name, str) or not RECIPE_SLUG_RE.fullmatch(name):
            return None
        with self._lock:
            if name in self._custom:
                return self._custom[name]
            return self._builtins.get(name)

    def list_recipes(self, *, include_builtins: bool = True) -> list[Recipe]:
        """Return active recipes sorted deterministically by slug."""
        with self._lock:
            merged: dict[str, Recipe] = {}
            if include_builtins:
                merged.update(self._builtins)
            merged.update(self._custom)
            return [merged[k] for k in sorted(merged)]

    def match(
        self,
        utterance: str,
        *,
        preferences: Mapping[str, str] | None = None,
    ) -> RecipeMatch | None:
        """Deterministically match an utterance to a workflow recipe in <1 ms.

        Custom recipes take precedence over built-in recipes. Every rendered step
        is validated against `core.security.validate_tool_call` before returning.
        """
        t0 = time.perf_counter()
        clean, low = _normalize_utterance(utterance)
        if not clean:
            return None

        with self._lock:
            # 1. Check custom recipes first (deterministic slug order).
            if self._custom:
                pref_vars = self._build_preference_vars(preferences)
                for slug in sorted(self._custom):
                    recipe = self._custom[slug]
                    compiled_list = self._custom_compiled.get(slug, ())
                    for trigger_text, pattern in compiled_list:
                        m = pattern.match(clean)
                        if m is None:
                            continue
                        variables = dict(pref_vars)
                        for k, v in m.groupdict().items():
                            if v is not None:
                                variables[k] = _sanitize_inline(v, max_len=240)
                        steps = _render_and_validate_steps(recipe, variables)
                        if steps is None:
                            continue
                        elapsed_ms = (time.perf_counter() - t0) * 1000.0
                        return RecipeMatch(
                            recipe=recipe,
                            steps=steps,
                            matched_trigger=trigger_text,
                            variables=variables,
                            spoken_ack=_render_spoken_ack(recipe.spoken_ack, variables),
                            elapsed_ms=elapsed_ms,
                        )

            # 2. Check built-in high-value recipes (skipping any overridden by custom).
            for name, matcher in _BUILTIN_MATCHERS:
                if name in self._custom:
                    continue
                result = matcher(clean, low, preferences, self._default_editor)
                if result is None:
                    continue
                matched_trigger, variables = result
                recipe = self._builtins[name]
                steps = _render_and_validate_steps(recipe, variables)
                if steps is None:
                    continue
                if name == "stage-showtime":
                    steps = _with_stage_deck(steps, preferences, self._deck_dirs)
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                return RecipeMatch(
                    recipe=recipe,
                    steps=steps,
                    matched_trigger=matched_trigger,
                    variables=variables,
                    spoken_ack=_render_spoken_ack(recipe.spoken_ack, variables),
                    elapsed_ms=elapsed_ms,
                )

        return None

    def _build_preference_vars(self, preferences: Mapping[str, str] | None) -> dict[str, str]:
        variables: dict[str, str] = {
            "editor": _resolve_editor_from_preferences(preferences, self._default_editor),
        }
        if preferences:
            for k, v in preferences.items():
                key_norm = re.sub(r"[^a-z0-9_]+", "_", str(k).strip().lower()).strip("_")
                val_clean = _sanitize_inline(str(v), max_len=120)
                if key_norm and val_clean:
                    variables[f"pref.{key_norm}"] = val_clean
                    if key_norm not in variables:
                        variables[key_norm] = val_clean
        return variables
