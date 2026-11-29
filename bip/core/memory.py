"""Fast, local-first Agentic Memory & Harness Intelligence for Bip.

Provides five sub-2 ms, zero-network capabilities tailored for a local 2B MLX
voice agent:

1. `AgentMemory`: Persistent local JSON store (`~/Library/Caches/Bip/memory.json`
   by default; atomic temp-file + `os.replace`, `0o600` permissions, graceful
   corruption recovery) holding preferences, bounded LRU facts, app usage stats,
   ASR aliases, and an in-memory rolling window of the last 10 `TurnOutcome`s.
2. `build_memory_context`: Token-efficient (`<= 240` chars default) context
   snippet surfacing only utterance-relevant preferences, matching facts,
   aliases, and immediate failure details (`last_err=...`).
3. `extract_memory_command`: Natural spoken memory command detector
   (`remember that...`, `always use ... for ...`, `what do you remember...`,
   `forget ...`) with strict guards against intercepting reminders or notes.
4. `is_incomplete_utterance`: Mid-sentence VAD cutoff / filler guard preventing
   hallucinated tool calls on fragments like `"Can you please"` or `"Okay, okay"`
   while passing real short commands (`"yes"`, `"play"`, `"scroll down"`, etc.).
5. `suggest_recovery`: Deterministic <1 ms recovery rules for misrouted
   `invoke_menu` -> `open_app`, `arrange_window` missing-window launches, and
   Spotify media-control preference routing.
"""

from __future__ import annotations

import difflib
import json
import os
import pathlib
import re
import tempfile
import threading
import time
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

try:
    from rapidfuzz import fuzz as _rf_fuzz  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - optional fallback
    _rf_fuzz = None


DEFAULT_MEMORY_PATH = pathlib.Path("~/Library/Caches/Bip/memory.json")
MEMORY_PATH_ENV = "BIP_MEMORY_PATH"

MAX_FACTS = 64
MAX_APP_USAGE = 128
MAX_ALIASES = 128
MAX_RECENT_OUTCOMES = 10
DEFAULT_CONTEXT_MAX_CHARS = 240
LAST_ERROR_TTL_SEC = 180.0
RECENT_TURN_TTL_SEC = 300.0
SCHEMA_VERSION = 1

# ---------------------------------------------------------------------------
# Sanitization & Tokenization Helpers
# ---------------------------------------------------------------------------

_INVISIBLE_BIDI_RE = re.compile(
    r"[\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff\u00ad\u034f\u061c\u180e]"
)
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_PROMPT_TAG_RE = re.compile(
    r"(?:<\|im_(?:start|end)\|>|\[/?(?:screen|context|command|memory)\]|</?\s*(?:screen|context|command|tool_call)\s*>)",
    re.IGNORECASE,
)
_WHITESPACE_RE = re.compile(r"\s+")
_TOKEN_RE = re.compile(r"[a-z0-9]+")

_STOPWORDS: frozenset[str] = frozenset(
    {
        "a",
        "about",
        "am",
        "an",
        "and",
        "any",
        "are",
        "as",
        "at",
        "be",
        "by",
        "can",
        "could",
        "do",
        "does",
        "for",
        "from",
        "had",
        "has",
        "have",
        "hey",
        "hi",
        "i",
        "in",
        "is",
        "it",
        "its",
        "just",
        "know",
        "me",
        "my",
        "of",
        "on",
        "or",
        "our",
        "please",
        "remember",
        "should",
        "so",
        "tell",
        "that",
        "the",
        "their",
        "them",
        "there",
        "these",
        "they",
        "this",
        "to",
        "us",
        "was",
        "we",
        "were",
        "what",
        "whats",
        "when",
        "where",
        "which",
        "who",
        "will",
        "with",
        "would",
        "you",
        "your",
    }
)


def _sanitize_text(text: str, max_len: int = 240) -> str:
    """Clean control/bidi/prompt-tag sequences and collapse whitespace."""
    if not isinstance(text, str):
        return ""
    cleaned = _INVISIBLE_BIDI_RE.sub("", text)
    cleaned = _CONTROL_CHARS_RE.sub(" ", cleaned)
    cleaned = _PROMPT_TAG_RE.sub(" ", cleaned)
    cleaned = _WHITESPACE_RE.sub(" ", cleaned).strip()
    if len(cleaned) > max_len:
        cleaned = cleaned[:max_len].rstrip()
    return cleaned


def _sanitize_ctx_value(text: str, max_len: int = 120) -> str:
    """Sanitize a value embedded inside double-quoted [context] key=value slots."""
    return _sanitize_text(text, max_len=max_len).replace('"', "'")


def _tokenize(text: str, *, drop_stopwords: bool = True) -> list[str]:
    tokens = _TOKEN_RE.findall(text.lower())
    if not drop_stopwords:
        return tokens
    return [t for t in tokens if len(t) >= 2 and t not in _STOPWORDS]


def _extract_tags(text: str, extra: Sequence[str] = ()) -> tuple[str, ...]:
    seen: list[str] = []
    seen_set: set[str] = set()
    for raw in list(extra) + _tokenize(text, drop_stopwords=True):
        tag = _sanitize_text(raw, max_len=32).lower()
        if tag and tag not in seen_set:
            seen_set.add(tag)
            seen.append(tag)
        if len(seen) >= 12:
            break
    return tuple(seen)


# ---------------------------------------------------------------------------
# Safe Path Validation
# ---------------------------------------------------------------------------


def validate_memory_path(
    path: str | pathlib.Path | None = None,
    *,
    allowed_roots: Sequence[pathlib.Path] | None = None,
) -> pathlib.Path:
    """Validate and canonicalize a memory store path.

    Rejects empty strings, null bytes, any `..` traversal component, existing
    directories, and paths escaping allowed user/temp roots.
    """
    if path is None:
        env_raw = os.environ.get(MEMORY_PATH_ENV, "").strip()
        raw_input: str | pathlib.Path = env_raw if env_raw else DEFAULT_MEMORY_PATH
    else:
        raw_input = path

    raw_str = os.fspath(raw_input)
    if not isinstance(raw_str, str) or not raw_str.strip():
        raise ValueError("Memory path must be a non-empty string or Path")
    if "\x00" in raw_str:
        raise ValueError("Null byte not allowed in memory path")

    raw_path = pathlib.Path(raw_str)
    if ".." in raw_path.parts:
        raise ValueError(f"Path traversal ('..') not allowed in memory path: {raw_str}")

    resolved = raw_path.expanduser().resolve()
    if resolved.exists() and resolved.is_dir():
        raise ValueError(f"Memory path must be a file, not a directory: {resolved}")

    roots = (
        tuple(allowed_roots)
        if allowed_roots is not None
        else (
            pathlib.Path.home(),
            pathlib.Path(tempfile.gettempdir()),
        )
    )
    resolved_real = os.path.realpath(str(resolved))
    contained = False
    for root in roots:
        try:
            root_resolved = root.expanduser().resolve()
            root_real = os.path.realpath(str(root_resolved))
            if (
                resolved.is_relative_to(root_resolved)
                and os.path.commonpath([root_real, resolved_real]) == root_real
            ):
                contained = True
                break
        except (OSError, ValueError):
            continue

    if not contained:
        raise ValueError(f"Memory path outside allowed roots: {resolved}")
    return resolved


# ---------------------------------------------------------------------------
# Domain Preference Catalog & App Canonicalization
# ---------------------------------------------------------------------------

_CANONICAL_APP_CASING: dict[str, str] = {
    "spotify": "Spotify",
    "apple music": "Music",
    "music": "Music",
    "chrome": "Chrome",
    "google chrome": "Google Chrome",
    "safari": "Safari",
    "arc": "Arc",
    "firefox": "Firefox",
    "brave": "Brave Browser",
    "brave browser": "Brave Browser",
    "edge": "Microsoft Edge",
    "microsoft edge": "Microsoft Edge",
    "cursor": "Cursor",
    "vscode": "Visual Studio Code",
    "vs code": "Visual Studio Code",
    "visual studio code": "Visual Studio Code",
    "code": "Visual Studio Code",
    "zed": "Zed",
    "xcode": "Xcode",
    "pycharm": "PyCharm",
    "sublime": "Sublime Text",
    "sublime text": "Sublime Text",
    "notes": "Notes",
    "apple notes": "Notes",
    "obsidian": "Obsidian",
    "notion": "Notion",
    "bear": "Bear",
    "calendar": "Calendar",
    "apple calendar": "Calendar",
    "fantastical": "Fantastical",
    "mail": "Mail",
    "apple mail": "Mail",
    "spark": "Spark",
    "superhuman": "Superhuman",
    "terminal": "Terminal",
    "iterm": "iTerm",
    "iterm2": "iTerm",
    "warp": "Warp",
    "ghostty": "Ghostty",
    "slack": "Slack",
    "discord": "Discord",
    "messages": "Messages",
    "whatsapp": "WhatsApp",
    "telegram": "Telegram",
    "finder": "Finder",
    "figma": "Figma",
    "linear": "Linear",
    "preview": "Preview",
    "reminders": "Reminders",
    "system settings": "System Settings",
    "calculator": "Calculator",
}

# Maps lowercase app name -> inferred preference domain key
_APP_TO_PREF_DOMAIN: dict[str, str] = {
    "spotify": "music_app",
    "music": "music_app",
    "apple music": "music_app",
    "google chrome": "browser",
    "chrome": "browser",
    "safari": "browser",
    "arc": "browser",
    "firefox": "browser",
    "brave browser": "browser",
    "brave": "browser",
    "microsoft edge": "browser",
    "cursor": "editor",
    "visual studio code": "editor",
    "vscode": "editor",
    "zed": "editor",
    "xcode": "editor",
    "pycharm": "editor",
    "sublime text": "editor",
    "notes": "notes_app",
    "obsidian": "notes_app",
    "notion": "notes_app",
    "bear": "notes_app",
    "calendar": "calendar_app",
    "fantastical": "calendar_app",
    "mail": "email_app",
    "spark": "email_app",
    "superhuman": "email_app",
    "terminal": "terminal_app",
    "iterm": "terminal_app",
    "warp": "terminal_app",
    "ghostty": "terminal_app",
    "slack": "chat_app",
    "discord": "chat_app",
    "messages": "chat_app",
    "whatsapp": "chat_app",
    "telegram": "chat_app",
}

# Spoken domain phrases -> normalized preference key
_SPOKEN_DOMAIN_TO_PREF_KEY: dict[str, str] = {
    "music": "music_app",
    "music app": "music_app",
    "music player": "music_app",
    "songs": "music_app",
    "song": "music_app",
    "audio": "music_app",
    "playlists": "music_app",
    "playlist": "music_app",
    "browser": "browser",
    "web browser": "browser",
    "web": "browser",
    "links": "browser",
    "link": "browser",
    "browsing": "browser",
    "websites": "browser",
    "editor": "editor",
    "code editor": "editor",
    "ide": "editor",
    "coding": "editor",
    "code": "editor",
    "editing": "editor",
    "programming": "editor",
    "notes": "notes_app",
    "notes app": "notes_app",
    "note app": "notes_app",
    "note taking": "notes_app",
    "calendar": "calendar_app",
    "calendar app": "calendar_app",
    "email app": "email_app",
    "mail app": "email_app",
    "mail": "email_app",
    "email": "email_app",
    "emails": "email_app",
    "terminal": "terminal_app",
    "terminal app": "terminal_app",
    "shell": "terminal_app",
    "chat": "chat_app",
    "chat app": "chat_app",
    "messaging": "chat_app",
    "messaging app": "chat_app",
}

# Compact label used inside [context] prefs="..."
_PREF_KEY_SHORT_LABEL: dict[str, str] = {
    "music_app": "music",
    "browser": "browser",
    "editor": "editor",
    "notes_app": "notes",
    "calendar_app": "calendar",
    "email_app": "email",
    "terminal_app": "terminal",
    "chat_app": "chat",
}

# Utterance tokens that activate a preference in build_memory_context
_PREF_TRIGGER_TOKENS: dict[str, frozenset[str]] = {
    "music_app": frozenset(
        {
            "music",
            "play",
            "pause",
            "resume",
            "song",
            "songs",
            "track",
            "tracks",
            "playlist",
            "album",
            "artist",
            "spotify",
            "listen",
            "audio",
            "skip",
            "next",
            "previous",
            "tune",
        }
    ),
    "browser": frozenset(
        {
            "browser",
            "web",
            "url",
            "link",
            "links",
            "website",
            "site",
            "tab",
            "tabs",
            "search",
            "google",
            "youtube",
            "chrome",
            "safari",
            "arc",
            "firefox",
            "http",
            "https",
        }
    ),
    "editor": frozenset(
        {
            "editor",
            "code",
            "coding",
            "ide",
            "project",
            "repo",
            "script",
            "cursor",
            "vscode",
            "xcode",
            "zed",
            "file",
            "develop",
        }
    ),
    "notes_app": frozenset({"note", "notes", "jot", "memo", "obsidian", "notion"}),
    "calendar_app": frozenset({"calendar", "event", "meeting", "schedule", "appointment"}),
    "email_app": frozenset({"email", "emails", "mail", "inbox", "gmail", "outlook"}),
    "terminal_app": frozenset({"terminal", "shell", "console", "bash", "zsh", "cli", "iterm"}),
    "chat_app": frozenset({"chat", "message", "messages", "slack", "discord", "dm", "text"}),
}

_ANAPHORA_TOKENS: frozenset[str] = frozenset(
    {"it", "that", "again", "there", "same", "last", "back", "other", "retry", "fix"}
)


def _normalize_app_or_value(raw: str) -> str:
    clean = _sanitize_text(raw, max_len=80).strip(" .,!?;:\"'")
    if not clean:
        return ""
    low = clean.lower()
    if low in _CANONICAL_APP_CASING:
        return _CANONICAL_APP_CASING[low]
    return clean


def _normalize_pref_domain(raw_domain: str) -> str:
    clean = _sanitize_text(raw_domain, max_len=48).lower().strip(" .,!?;:\"'")
    clean = re.sub(r"^(?:the|my|a|an)\s+", "", clean)
    if clean in _SPOKEN_DOMAIN_TO_PREF_KEY:
        return _SPOKEN_DOMAIN_TO_PREF_KEY[clean]
    slug = re.sub(r"[^a-z0-9]+", "_", clean).strip("_")
    return slug[:32]


# ---------------------------------------------------------------------------
# Data Models
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class MemoryFact:
    """Explicit user-saved fact with timestamps and keyword tags."""

    id: str
    text: str
    tags: tuple[str, ...] = ()
    created_at: float = 0.0
    last_accessed_at: float = 0.0
    access_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "text": self.text,
            "tags": list(self.tags),
            "created_at": self.created_at,
            "last_accessed_at": self.last_accessed_at,
            "access_count": self.access_count,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> MemoryFact | None:
        if not isinstance(data, Mapping):
            return None
        text = _sanitize_text(str(data.get("text", "")), max_len=240)
        if not text:
            return None
        fact_id = _sanitize_text(str(data.get("id", "")), max_len=40) or f"f_{abs(hash(text)) % 10**8:08x}"
        raw_tags = data.get("tags", ())
        tags: tuple[str, ...] = ()
        if isinstance(raw_tags, (list, tuple)):
            tags = tuple(
                t
                for t in (_sanitize_text(str(x), max_len=32).lower() for x in raw_tags)
                if t
            )[:12]
        if not tags:
            tags = _extract_tags(text)
        try:
            created_at = float(data.get("created_at", 0.0))
        except (TypeError, ValueError):
            created_at = 0.0
        try:
            last_accessed_at = float(data.get("last_accessed_at", created_at))
        except (TypeError, ValueError):
            last_accessed_at = created_at
        try:
            access_count = max(0, int(data.get("access_count", 0)))
        except (TypeError, ValueError):
            access_count = 0
        return cls(
            id=fact_id,
            text=text,
            tags=tags,
            created_at=created_at,
            last_accessed_at=last_accessed_at,
            access_count=access_count,
        )


@dataclass(slots=True)
class AppUsageStat:
    """Observed application launch / usage frequency and recency."""

    app: str
    count: int = 0
    last_used_ts: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "app": self.app,
            "count": self.count,
            "last_used_ts": self.last_used_ts,
        }

    @classmethod
    def from_dict(cls, key: str, data: Mapping[str, Any]) -> AppUsageStat | None:
        if not isinstance(data, Mapping):
            return None
        app = _sanitize_text(str(data.get("app", key)), max_len=80)
        if not app:
            return None
        try:
            count = max(0, int(data.get("count", 0)))
        except (TypeError, ValueError):
            count = 0
        try:
            last_used_ts = float(data.get("last_used_ts", 0.0))
        except (TypeError, ValueError):
            last_used_ts = 0.0
        return cls(app=app, count=count, last_used_ts=last_used_ts)


@dataclass(slots=True)
class TurnOutcome:
    """In-memory outcome record for one completed or failed voice turn."""

    utterance: str
    tools: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    ok: bool = True
    error_detail: str = ""
    apps: list[str] = field(default_factory=list)
    timestamp: float = 0.0
    failed_tool: str = ""


class MemoryActionKind(StrEnum):
    SAVE_PREFERENCE = "save_preference"
    SAVE_FACT = "save_fact"
    QUERY = "query"
    FORGET = "forget"
    LIST_ALL = "list_all"


@dataclass(slots=True)
class MemoryAction:
    """Parsed explicit user memory command."""

    kind: MemoryActionKind
    raw_utterance: str
    key: str = ""
    value: str = ""
    query: str = ""
    tags: tuple[str, ...] = ()
    confirmation: str = ""


@dataclass(slots=True)
class MemoryCommandResult:
    """Result of applying a `MemoryAction` against an `AgentMemory` store."""

    action: MemoryAction
    handled: bool
    reply: str
    affected_count: int = 0
    matched_facts: list[MemoryFact] = field(default_factory=list)
    matched_preferences: dict[str, str] = field(default_factory=dict)


@dataclass(slots=True)
class ToolCallSuggestion:
    """One concrete deterministic tool invocation in a recovery plan."""

    tool: str
    args: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class RecoverySuggestion:
    """Actionable deterministic recovery plan for a failed tool call."""

    reason: str
    steps: list[ToolCallSuggestion] = field(default_factory=list)
    hint: str = ""
    prefer_spotify: bool = False
    learned_alias: tuple[str, str] | None = None


# ---------------------------------------------------------------------------
# Goal 1 & 2: Persistent Local Memory Store + Smart Context Builder
# ---------------------------------------------------------------------------


class AgentMemory:
    """Persistent local memory store + sub-2 ms context builder for Bip."""

    def __init__(
        self,
        path: str | pathlib.Path | None = None,
        *,
        max_facts: int = MAX_FACTS,
        max_recent_outcomes: int = MAX_RECENT_OUTCOMES,
        auto_save: bool = True,
        clock: Callable[[], float] = time.time,
        allowed_roots: Sequence[pathlib.Path] | None = None,
    ) -> None:
        self.path: pathlib.Path = validate_memory_path(path, allowed_roots=allowed_roots)
        self._max_facts = max(1, int(max_facts))
        self._auto_save = bool(auto_save)
        self._clock = clock
        self._lock = threading.RLock()

        self.preferences: dict[str, str] = {}
        self._explicit_preferences: set[str] = set()
        self.facts: list[MemoryFact] = []
        self.app_usage: dict[str, AppUsageStat] = {}
        self.aliases: dict[str, str] = {}
        self.recent_outcomes: deque[TurnOutcome] = deque(maxlen=max(1, int(max_recent_outcomes)))

        self._fact_seq: int = 0
        self.recovered_from_corruption: bool = False

        self.load()

    # ------------------------------------------------------------------
    # Persistence (atomic write, 0o600 perms, corruption recovery)
    # ------------------------------------------------------------------

    def load(self) -> bool:
        """Load persisted memory from disk. Recovers gracefully if missing/corrupt."""
        with self._lock:
            self.recovered_from_corruption = False
            if not self.path.exists():
                return False
            try:
                raw_text = self.path.read_text(encoding="utf-8")
            except OSError:
                self.recovered_from_corruption = True
                return False

            if not raw_text.strip():
                self.recovered_from_corruption = True
                return False

            try:
                payload = json.loads(raw_text)
            except (json.JSONDecodeError, ValueError):
                self.recovered_from_corruption = True
                self._reset_persistent_state()
                return False

            if not isinstance(payload, dict):
                self.recovered_from_corruption = True
                self._reset_persistent_state()
                return False

            self._reset_persistent_state()

            raw_prefs = payload.get("preferences")
            if isinstance(raw_prefs, dict):
                for k, v in raw_prefs.items():
                    nk = _normalize_pref_domain(str(k))
                    nv = _sanitize_text(str(v), max_len=80)
                    if nk and nv:
                        self.preferences[nk] = nv
            elif raw_prefs is not None:
                self.recovered_from_corruption = True

            raw_exp = payload.get("explicit_preferences")
            if isinstance(raw_exp, list):
                for item in raw_exp:
                    nk = _normalize_pref_domain(str(item))
                    if nk and nk in self.preferences:
                        self._explicit_preferences.add(nk)

            raw_facts = payload.get("facts")
            if isinstance(raw_facts, list):
                for item in raw_facts:
                    fact = MemoryFact.from_dict(item) if isinstance(item, Mapping) else None
                    if fact is not None:
                        self.facts.append(fact)
                    else:
                        self.recovered_from_corruption = True
                self._evict_facts_if_needed()
            elif raw_facts is not None:
                self.recovered_from_corruption = True

            raw_usage = payload.get("app_usage")
            if isinstance(raw_usage, dict):
                for k, v in raw_usage.items():
                    stat = AppUsageStat.from_dict(str(k), v) if isinstance(v, Mapping) else None
                    if stat is not None:
                        self.app_usage[stat.app] = stat
                    else:
                        self.recovered_from_corruption = True
                self._evict_app_usage_if_needed()
            elif raw_usage is not None:
                self.recovered_from_corruption = True

            raw_aliases = payload.get("aliases")
            if isinstance(raw_aliases, dict):
                for k, v in raw_aliases.items():
                    nk = _sanitize_text(str(k), max_len=64).lower()
                    nv = _sanitize_text(str(v), max_len=80)
                    if nk and nv:
                        self.aliases[nk] = nv
                self._evict_aliases_if_needed()
            elif raw_aliases is not None:
                self.recovered_from_corruption = True

            self._fact_seq = len(self.facts)
            return True

    def _reset_persistent_state(self) -> None:
        self.preferences.clear()
        self._explicit_preferences.clear()
        self.facts.clear()
        self.app_usage.clear()
        self.aliases.clear()
        self._fact_seq = 0

    def save(self) -> None:
        """Atomically persist memory store to disk with `0o600` permissions."""
        with self._lock:
            payload = {
                "schema_version": SCHEMA_VERSION,
                "updated_at": round(self._clock(), 3),
                "preferences": dict(self.preferences),
                "explicit_preferences": sorted(self._explicit_preferences),
                "facts": [f.to_dict() for f in self.facts],
                "app_usage": {k: v.to_dict() for k, v in self.app_usage.items()},
                "aliases": dict(self.aliases),
            }
            serialized = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"

            parent = self.path.parent
            os.makedirs(parent, mode=0o700, exist_ok=True)

            tmp_name: str | None = None
            try:
                with tempfile.NamedTemporaryFile(
                    mode="w",
                    encoding="utf-8",
                    dir=str(parent),
                    prefix=".memory.",
                    suffix=".tmp",
                    delete=False,
                ) as tmp_file:
                    tmp_name = tmp_file.name
                    os.chmod(tmp_name, 0o600)
                    tmp_file.write(serialized)
                    tmp_file.flush()
                    os.fsync(tmp_file.fileno())
                os.replace(tmp_name, str(self.path))
                os.chmod(self.path, 0o600)
                tmp_name = None
            finally:
                if tmp_name is not None:
                    try:
                        os.unlink(tmp_name)
                    except OSError:
                        pass

    def _maybe_save(self) -> None:
        if self._auto_save:
            self.save()

    # ------------------------------------------------------------------
    # Preferences
    # ------------------------------------------------------------------

    def set_preference(self, key: str, value: str, *, explicit: bool = True) -> bool:
        """Set a user preference. Explicit prefs are protected from auto-overwrites."""
        nk = _normalize_pref_domain(key)
        nv = _normalize_app_or_value(value)
        if not nk or not nv:
            return False
        with self._lock:
            if not explicit and nk in self._explicit_preferences:
                return False
            self.preferences[nk] = nv
            if explicit:
                self._explicit_preferences.add(nk)
            self._maybe_save()
            return True

    def get_preference(self, key: str, default: str = "") -> str:
        nk = _normalize_pref_domain(key)
        with self._lock:
            return self.preferences.get(nk, default)

    def remove_preference(self, key: str) -> bool:
        nk = _normalize_pref_domain(key)
        with self._lock:
            removed = nk in self.preferences
            self.preferences.pop(nk, None)
            self._explicit_preferences.discard(nk)
            if removed:
                self._maybe_save()
            return removed

    # ------------------------------------------------------------------
    # Facts (bounded LRU + <1 ms keyword/token overlap search)
    # ------------------------------------------------------------------

    def _evict_facts_if_needed(self) -> None:
        while len(self.facts) > self._max_facts:
            # Evict least-recently-accessed (oldest last_accessed_at, then created_at)
            lru_idx = min(
                range(len(self.facts)),
                key=lambda i: (self.facts[i].last_accessed_at, self.facts[i].created_at),
            )
            self.facts.pop(lru_idx)

    def add_fact(self, text: str, *, tags: Sequence[str] = ()) -> MemoryFact | None:
        """Add or refresh a user fact, enforcing bounded LRU capacity."""
        clean = _sanitize_text(text, max_len=240).strip()
        if not clean:
            return None
        now = self._clock()
        new_tags = _extract_tags(clean, extra=tags)
        norm_new = clean.lower()

        with self._lock:
            for existing in self.facts:
                if existing.text.lower() == norm_new:
                    existing.last_accessed_at = now
                    existing.access_count += 1
                    merged_tags = _extract_tags(existing.text, extra=list(existing.tags) + list(new_tags))
                    existing.tags = merged_tags
                    self._maybe_save()
                    return existing

            self._fact_seq += 1
            fact = MemoryFact(
                id=f"f_{int(now)}_{self._fact_seq}",
                text=clean,
                tags=new_tags,
                created_at=now,
                last_accessed_at=now,
                access_count=1,
            )
            self.facts.append(fact)
            self._evict_facts_if_needed()
            self._maybe_save()
            return fact

    def search_facts(
        self,
        query: str,
        *,
        limit: int = 3,
        min_score: float = 0.5,
        touch: bool = False,
    ) -> list[MemoryFact]:
        """Sub-millisecond keyword/token overlap search over bounded facts."""
        clean_query = _sanitize_text(query, max_len=200)
        if not clean_query or limit <= 0:
            return []
        q_tokens = _tokenize(clean_query, drop_stopwords=True)
        if not q_tokens:
            q_tokens = _tokenize(clean_query, drop_stopwords=False)
        if not q_tokens:
            return []
        q_set = set(q_tokens)
        q_low = clean_query.lower()

        scored: list[tuple[float, float, MemoryFact]] = []
        with self._lock:
            for fact in self.facts:
                f_tokens = set(_tokenize(fact.text, drop_stopwords=True))
                tag_set = set(fact.tags)
                combined = f_tokens | tag_set

                exact_hits = len(q_set & combined)
                tag_hits = len(q_set & tag_set)
                prefix_hits = 0
                if exact_hits == 0:
                    for qt in q_set:
                        if len(qt) >= 3 and any(ft.startswith(qt) or qt.startswith(ft) for ft in combined if len(ft) >= 3):
                            prefix_hits += 1

                phrase_bonus = 1.5 if len(q_low) >= 4 and q_low in fact.text.lower() else 0.0
                score = exact_hits * 1.0 + tag_hits * 0.35 + prefix_hits * 0.55 + phrase_bonus
                if score >= min_score:
                    scored.append((score, fact.last_accessed_at, fact))

            scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
            results = [item[2] for item in scored[:limit]]

            if touch and results:
                now = self._clock()
                for fact in results:
                    fact.last_accessed_at = now
                    fact.access_count += 1
                self._maybe_save()

        return results

    def forget_facts(self, query: str) -> list[MemoryFact]:
        """Delete facts matching `query` (or all facts when query is 'all'/'everything')."""
        clean = _sanitize_text(query, max_len=200).strip().lower()
        if not clean:
            return []
        with self._lock:
            if clean in {"all", "everything", "my memory", "memory"}:
                removed = list(self.facts)
                self.facts.clear()
                if removed:
                    self._maybe_save()
                return removed

            matches = self.search_facts(clean, limit=len(self.facts), min_score=0.8, touch=False)
            if not matches:
                return []
            match_ids = {f.id for f in matches}
            self.facts = [f for f in self.facts if f.id not in match_ids]
            self._maybe_save()
            return matches

    # ------------------------------------------------------------------
    # App Usage & Aliases
    # ------------------------------------------------------------------

    def _evict_app_usage_if_needed(self) -> None:
        if len(self.app_usage) <= MAX_APP_USAGE:
            return
        ordered = sorted(
            self.app_usage.values(),
            key=lambda s: (s.count, s.last_used_ts),
            reverse=True,
        )[:MAX_APP_USAGE]
        self.app_usage = {s.app: s for s in ordered}

    def _evict_aliases_if_needed(self) -> None:
        while len(self.aliases) > MAX_ALIASES:
            oldest_key = next(iter(self.aliases))
            self.aliases.pop(oldest_key, None)

    def record_app_use(self, app: str, *, timestamp: float | None = None, learn_pref: bool = True) -> AppUsageStat | None:
        """Increment usage counter for an app and optionally auto-learn domain pref."""
        clean_app = _normalize_app_or_value(app)
        if not clean_app or clean_app.lower() == "unknown":
            return None
        now = self._clock() if timestamp is None else float(timestamp)
        with self._lock:
            stat = self.app_usage.get(clean_app)
            if stat is None:
                stat = AppUsageStat(app=clean_app, count=1, last_used_ts=now)
                self.app_usage[clean_app] = stat
            else:
                stat.count += 1
                stat.last_used_ts = max(stat.last_used_ts, now)

            if learn_pref:
                domain = _APP_TO_PREF_DOMAIN.get(clean_app.lower())
                if domain and domain not in self._explicit_preferences:
                    current_pref = self.preferences.get(domain)
                    if not current_pref:
                        self.preferences[domain] = clean_app
                    elif current_pref != clean_app:
                        prev_stat = self.app_usage.get(current_pref)
                        prev_count = prev_stat.count if prev_stat is not None else 0
                        if stat.count > prev_count:
                            self.preferences[domain] = clean_app

            self._evict_app_usage_if_needed()
            self._maybe_save()
            return stat

    def top_apps(self, limit: int = 5) -> list[AppUsageStat]:
        with self._lock:
            ordered = sorted(
                self.app_usage.values(),
                key=lambda s: (s.count, s.last_used_ts),
                reverse=True,
            )
            return ordered[: max(0, limit)]

    def add_alias(self, spoken: str, canonical: str) -> bool:
        """Record a spoken/ASR alias correction, e.g. 'nodes' -> 'Notes'."""
        key = _sanitize_text(spoken, max_len=64).lower()
        val = _normalize_app_or_value(canonical)
        if not key or not val or key == val.lower():
            return False
        with self._lock:
            self.aliases[key] = val
            self._evict_aliases_if_needed()
            self._maybe_save()
            return True

    def resolve_alias(self, token: str) -> str | None:
        key = _sanitize_text(token, max_len=64).lower()
        if not key:
            return None
        with self._lock:
            return self.aliases.get(key)

    def remove_alias(self, spoken: str) -> bool:
        key = _sanitize_text(spoken, max_len=64).lower()
        with self._lock:
            if key in self.aliases:
                del self.aliases[key]
                self._maybe_save()
                return True
            return False

    # ------------------------------------------------------------------
    # Rolling 10-Turn Outcome Awareness (in-memory)
    # ------------------------------------------------------------------

    def record_turn(
        self,
        utterance: str,
        *,
        tools: Sequence[tuple[str, Mapping[str, Any]]] = (),
        ok: bool = True,
        error_detail: str = "",
        apps: Sequence[str] = (),
        failed_tool: str = "",
        timestamp: float | None = None,
    ) -> TurnOutcome:
        """Record a turn outcome into the 10-turn rolling window and learn app usage."""
        now = self._clock() if timestamp is None else float(timestamp)
        clean_utt = _sanitize_text(utterance, max_len=240)
        clean_err = _sanitize_text(error_detail, max_len=160)
        tools_copy: list[tuple[str, dict[str, Any]]] = [
            (str(name), dict(args) if isinstance(args, Mapping) else {})
            for name, args in tools
        ]
        inferred_failed_tool = _sanitize_text(failed_tool, max_len=48)
        if not ok and not inferred_failed_tool and tools_copy:
            inferred_failed_tool = tools_copy[-1][0]

        app_list: list[str] = []
        seen_apps: set[str] = set()

        def _collect_app(candidate: str) -> None:
            norm = _normalize_app_or_value(candidate)
            if norm and norm.lower() != "unknown" and norm.lower() not in seen_apps:
                seen_apps.add(norm.lower())
                app_list.append(norm)

        for a in apps:
            _collect_app(a)

        learned_apps: list[str] = []
        for t_name, t_args in tools_copy:
            app_arg = t_args.get("app")
            if isinstance(app_arg, str) and app_arg.strip():
                _collect_app(app_arg)
                if ok and t_name != "quit_app":
                    learned_apps.append(app_arg)

        outcome = TurnOutcome(
            utterance=clean_utt,
            tools=tools_copy,
            ok=bool(ok),
            error_detail=clean_err,
            apps=app_list,
            timestamp=now,
            failed_tool=inferred_failed_tool,
        )
        with self._lock:
            self.recent_outcomes.append(outcome)
            if ok:
                # Batch update usage stats with a single save at the end.
                prev_auto = self._auto_save
                self._auto_save = False
                changed = False
                try:
                    for app_name in learned_apps:
                        if self.record_app_use(app_name, timestamp=now, learn_pref=True) is not None:
                            changed = True
                finally:
                    self._auto_save = prev_auto
                if changed:
                    self._maybe_save()
        return outcome

    def last_outcome(self) -> TurnOutcome | None:
        with self._lock:
            return self.recent_outcomes[-1] if self.recent_outcomes else None

    # ------------------------------------------------------------------
    # Applying Explicit Memory Commands
    # ------------------------------------------------------------------

    def execute_memory_action(self, action: MemoryAction) -> MemoryCommandResult:
        """Apply a parsed `MemoryAction` locally in <1 ms and return a spoken reply."""
        if action.kind == MemoryActionKind.SAVE_PREFERENCE:
            ok = self.set_preference(action.key, action.value, explicit=True)
            short_domain = _PREF_KEY_SHORT_LABEL.get(action.key, action.key.replace("_", " "))
            reply = (
                action.confirmation
                or (f"Got it, I'll use {action.value} for {short_domain}." if ok else "I couldn't save that preference.")
            )
            return MemoryCommandResult(
                action=action,
                handled=ok,
                reply=reply,
                affected_count=1 if ok else 0,
                matched_preferences={action.key: action.value} if ok else {},
            )

        if action.kind == MemoryActionKind.SAVE_FACT:
            fact = self.add_fact(action.value, tags=action.tags)
            reply = action.confirmation or (
                f"Got it, I'll remember: {fact.text}." if fact is not None else "I didn't catch what to remember."
            )
            return MemoryCommandResult(
                action=action,
                handled=fact is not None,
                reply=reply,
                affected_count=1 if fact is not None else 0,
                matched_facts=[fact] if fact is not None else [],
            )

        if action.kind == MemoryActionKind.LIST_ALL:
            with self._lock:
                prefs = dict(self.preferences)
                facts = list(self.facts[-5:])
            parts: list[str] = []
            if prefs:
                pref_bits = [
                    f"{_PREF_KEY_SHORT_LABEL.get(k, k.replace('_', ' '))}: {v}"
                    for k, v in list(prefs.items())[:4]
                ]
                parts.append("Preferences: " + ", ".join(pref_bits))
            if facts:
                parts.append("Facts: " + "; ".join(f.text for f in facts[-3:]))
            reply = ". ".join(parts) + "." if parts else "I don't have any saved memories yet."
            return MemoryCommandResult(
                action=action,
                handled=True,
                reply=reply,
                affected_count=len(prefs) + len(facts),
                matched_facts=facts,
                matched_preferences=prefs,
            )

        if action.kind == MemoryActionKind.QUERY:
            matched_prefs: dict[str, str] = {}
            q_low = action.query.lower()
            q_tokens = set(_tokenize(action.query, drop_stopwords=True))
            with self._lock:
                pref_key_hint = _normalize_pref_domain(action.key or action.query)
                if pref_key_hint in self.preferences:
                    matched_prefs[pref_key_hint] = self.preferences[pref_key_hint]
                for pk, pv in self.preferences.items():
                    short = _PREF_KEY_SHORT_LABEL.get(pk, pk)
                    triggers = _PREF_TRIGGER_TOKENS.get(pk, frozenset())
                    if (
                        pk in q_low
                        or short in q_low
                        or pv.lower() in q_low
                        or (q_tokens & triggers)
                        or (q_tokens & set(_tokenize(pv, drop_stopwords=False)))
                    ):
                        matched_prefs[pk] = pv
            matched_facts = self.search_facts(action.query, limit=3, min_score=0.5, touch=True)

            pieces: list[str] = []
            for pk, pv in list(matched_prefs.items())[:3]:
                short = _PREF_KEY_SHORT_LABEL.get(pk, pk.replace("_", " "))
                pieces.append(f"your {short} preference is {pv}")
            for f in matched_facts[:3]:
                pieces.append(f.text)

            if pieces:
                reply = "I remember: " + "; ".join(pieces) + "."
            else:
                reply = f"I don't have anything saved about {action.query}."
            return MemoryCommandResult(
                action=action,
                handled=True,
                reply=reply,
                affected_count=len(matched_prefs) + len(matched_facts),
                matched_facts=matched_facts,
                matched_preferences=matched_prefs,
            )

        if action.kind == MemoryActionKind.FORGET:
            q_low = action.query.lower().strip()
            removed_prefs: dict[str, str] = {}
            if q_low in {"all", "everything", "my memory", "memory"}:
                with self._lock:
                    removed_prefs = dict(self.preferences)
                    self.preferences.clear()
                    self._explicit_preferences.clear()
                    removed_facts = list(self.facts)
                    self.facts.clear()
                    self._maybe_save()
                total = len(removed_prefs) + len(removed_facts)
                reply = "Done, I cleared my saved memory." if total else "Your memory is already empty."
                return MemoryCommandResult(
                    action=action,
                    handled=True,
                    reply=reply,
                    affected_count=total,
                    matched_facts=removed_facts,
                    matched_preferences=removed_prefs,
                )

            # Check matching preferences first
            q_tokens = set(_tokenize(action.query, drop_stopwords=True))
            pref_keys_to_drop: list[str] = []
            with self._lock:
                for pk, pv in self.preferences.items():
                    short = _PREF_KEY_SHORT_LABEL.get(pk, pk)
                    triggers = _PREF_TRIGGER_TOKENS.get(pk, frozenset())
                    if (
                        pk == _normalize_pref_domain(q_low)
                        or short in q_low
                        or pv.lower() in q_low
                        or (q_tokens & triggers)
                    ):
                        pref_keys_to_drop.append(pk)
                for pk in pref_keys_to_drop:
                    removed_prefs[pk] = self.preferences.pop(pk)
                    self._explicit_preferences.discard(pk)
                if pref_keys_to_drop:
                    self._maybe_save()

            removed_facts = self.forget_facts(action.query)
            total = len(removed_prefs) + len(removed_facts)
            if total > 0:
                reply = f"Done, I forgot {total} saved item{'s' if total != 1 else ''} about {action.query}."
            else:
                reply = f"I didn't have anything saved about {action.query}."
            return MemoryCommandResult(
                action=action,
                handled=True,
                reply=reply,
                affected_count=total,
                matched_facts=removed_facts,
                matched_preferences=removed_prefs,
            )

        return MemoryCommandResult(action=action, handled=False, reply="")

    def try_handle_memory_command(self, utterance: str) -> MemoryCommandResult | None:
        """Detect and immediately apply an explicit memory command, or return None."""
        action = extract_memory_command(utterance)
        if action is None:
            return None
        return self.execute_memory_action(action)

    # ------------------------------------------------------------------
    # Goal 2: Smart Context Builder (<= max_chars, <1 ms, zero I/O)
    # ------------------------------------------------------------------

    def build_memory_context(
        self,
        utterance: str,
        front_app: str = "",
        max_chars: int = DEFAULT_CONTEXT_MAX_CHARS,
    ) -> str:
        """Build a compact, token-efficient memory snippet for the 2B MLX prompt.

        Includes ONLY signals relevant to `utterance` / `front_app` (plus the
        immediately preceding error if it failed), strictly bounded to `max_chars`.
        """
        budget = max(0, int(max_chars))
        if budget < 12:
            return ""

        clean_utt = _sanitize_text(utterance, max_len=240)
        utt_low = clean_utt.lower()
        utt_tokens = set(_tokenize(clean_utt, drop_stopwords=True))
        all_utt_tokens = set(_tokenize(clean_utt, drop_stopwords=False))
        now = self._clock()

        segments: list[str] = []

        with self._lock:
            # 1. Immediate failure context so Bip can recover on the next turn.
            if self.recent_outcomes:
                last = self.recent_outcomes[-1]
                if not last.ok and (now - last.timestamp) <= LAST_ERROR_TTL_SEC:
                    tool_label = _sanitize_ctx_value(last.failed_tool or "tool", max_len=28)
                    err_label = _sanitize_ctx_value(last.error_detail or "failed", max_len=84)
                    segments.append(f'last_err="{tool_label}:{err_label}"')

            # 2. Only preferences relevant to this utterance (or active domain).
            matched_prefs: list[str] = []
            for pk, pv in self.preferences.items():
                short = _PREF_KEY_SHORT_LABEL.get(pk, pk)
                triggers = _PREF_TRIGGER_TOKENS.get(pk, frozenset())
                key_words = set(_tokenize(pk.replace("_", " "), drop_stopwords=False))
                val_words = set(_tokenize(pv, drop_stopwords=True))
                relevant = bool(
                    (all_utt_tokens & triggers)
                    or (utt_tokens & key_words)
                    or (utt_tokens & val_words)
                )
                if relevant:
                    matched_prefs.append(f"{short}={_sanitize_ctx_value(pv, max_len=32)}")
            if matched_prefs:
                segments.append(f'prefs="{",".join(matched_prefs[:3])}"')

            # 3. Matching learned aliases present in the utterance.
            matched_aliases: list[str] = []
            for spoken, canonical in self.aliases.items():
                if spoken in all_utt_tokens or (len(spoken) >= 4 and spoken in utt_low):
                    matched_aliases.append(
                        f"{_sanitize_ctx_value(spoken, max_len=24)}->{_sanitize_ctx_value(canonical, max_len=28)}"
                    )
                    if len(matched_aliases) >= 2:
                        break
            if matched_aliases:
                segments.append(f'alias="{",".join(matched_aliases)}"')

            # 4. Matching saved user facts (read-only search, no disk write).
            fact_hits = self.search_facts(clean_utt, limit=2, min_score=1.0, touch=False)
            if fact_hits:
                fact_strs = [_sanitize_ctx_value(f.text, max_len=72) for f in fact_hits]
                segments.append(f'facts="{"; ".join(fact_strs)}"')

            # 5. Compact last-turn context if the utterance is anaphoric / follow-up.
            if self.recent_outcomes and (all_utt_tokens & _ANAPHORA_TOKENS):
                last = self.recent_outcomes[-1]
                if last.ok and (now - last.timestamp) <= RECENT_TURN_TTL_SEC:
                    tool_desc = ",".join(t for t, _ in last.tools[:2])
                    last_utt = _sanitize_ctx_value(last.utterance, max_len=36)
                    if tool_desc:
                        segments.append(f'last="{last_utt}->{tool_desc}"')
                    elif last_utt:
                        segments.append(f'last="{last_utt}"')

            # 6. If front_app is unknown and utterance asks to open/switch without target,
            # no extra clutter; keep prompt lean.
            _ = front_app  # reserved for future per-app context hooks

        return _pack_segments(segments, budget)


def _pack_segments(segments: Sequence[str], max_chars: int) -> str:
    """Join `key="val"` segments strictly within `max_chars` without broken quotes."""
    if not segments or max_chars <= 0:
        return ""
    out: list[str] = []
    used = 0
    for seg in segments:
        sep = 1 if out else 0
        if used + sep + len(seg) <= max_chars:
            out.append(seg)
            used += sep + len(seg)
            continue
        remaining = max_chars - used - sep
        if remaining >= 16 and '="' in seg and seg.endswith('"'):
            prefix, val = seg.split('="', 1)
            inner = val[:-1]
            avail_inner = remaining - len(prefix) - 3  # '="' + '"'
            if avail_inner >= 6:
                trimmed = inner[: avail_inner - 3].rstrip() + "..."
                out.append(f'{prefix}="{trimmed}"')
                used += sep + len(out[-1])
        break
    return " ".join(out)


def build_memory_context(
    utterance: str,
    front_app: str = "",
    max_chars: int = DEFAULT_CONTEXT_MAX_CHARS,
    *,
    memory: AgentMemory | None = None,
) -> str:
    """Top-level convenience wrapper around `AgentMemory.build_memory_context`."""
    if memory is None:
        return ""
    return memory.build_memory_context(utterance, front_app=front_app, max_chars=max_chars)


# ---------------------------------------------------------------------------
# Goal 3: Explicit Memory Commands Detector
# ---------------------------------------------------------------------------

_WAKE_POLITE_PREFIX_RE = re.compile(
    r"^(?:(?:hey|hi|ok|okay|yo)\s+)?(?:bip[\s,]+)?(?:please\s+|can\s+you\s+(?:please\s+)?|could\s+you\s+(?:please\s+)?)*",
    re.IGNORECASE,
)

# Normal tool-command guards that must NEVER be captured as memory commands.
_NON_MEMORY_COMMAND_RE = re.compile(
    r"^(?:"
    r"remind\s+me\b|"
    r"set\s+a\s+reminder\b|"
    r"create\s+(?:a\s+)?(?:reminder|note|event)\b|"
    r"make\s+(?:a\s+)?(?:reminder|note|event)\b|"
    r"take\s+(?:a\s+)?note\b|"
    r"add\s+(?:a\s+)?(?:reminder|note|event)\b|"
    r"remember\s+to\s+\w+"
    r")",
    re.IGNORECASE,
)

_FORGET_CANCEL_RE = re.compile(
    r"^(?:forget\s+(?:it|that|about\s+it)|never\s*mind\s*,?\s*forget\s+it)$",
    re.IGNORECASE,
)

# Preference patterns (checked both directly and inside "remember that ...")
_PREF_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    # "my favorite/preferred/default <domain> is <value>"
    (
        "domain_val",
        re.compile(
            r"^(?:that\s+)?my\s+(?:favorite|favourite|preferred|default|main|primary)\s+"
            r"(?P<domain>[a-z][a-z\s]{1,28}?)\s+is\s+(?P<value>.+)$",
            re.IGNORECASE,
        ),
    ),
    # "set my (default|preferred|favorite) <domain> to <value>"
    (
        "domain_val",
        re.compile(
            r"^set\s+my\s+(?:favorite|favourite|preferred|default|main)?\s*"
            r"(?P<domain>[a-z][a-z\s]{1,28}?)\s+to\s+(?P<value>.+)$",
            re.IGNORECASE,
        ),
    ),
    # "(always|from now on) use <value> (for|as my) <domain>"
    (
        "val_domain",
        re.compile(
            r"^(?:that\s+)?(?:i\s+)?(?:always\s+|from\s+now\s+on\s+)?(?:use|prefer)\s+"
            r"(?P<value>[a-z0-9][a-z0-9\s._-]{0,36}?)\s+(?:for|as\s+my(?:\s+default|\s+preferred)?)\s+"
            r"(?P<domain>[a-z][a-z\s]{1,28})$",
            re.IGNORECASE,
        ),
    ),
)

_REMEMBER_THAT_RE = re.compile(
    r"^(?:remember\s+that|save\s+(?:to|in)\s+memory(?:\s+that)?|keep\s+in\s+memory(?:\s+that)?)\s+(?P<body>.+)$",
    re.IGNORECASE,
)
_REMEMBER_MY_RE = re.compile(
    r"^remember\s+(?P<body>my\s+[a-z][a-z\s]{0,32}?\s+(?:is|are)\s+.+)$",
    re.IGNORECASE,
)
_REMEMBER_I_RE = re.compile(
    r"^remember\s+(?P<body>i(?:'m|\s+am|\s+prefer|\s+always|\s+use|\s+like|\s+work|\s+live|\s+have)\s+.+)$",
    re.IGNORECASE,
)

_LIST_MEMORY_RE = re.compile(
    r"^(?:"
    r"what\s+do\s+you\s+remember(?:\s+about\s+me)?|"
    r"what\s+have\s+you\s+remembered|"
    r"show\s+(?:me\s+)?my\s+(?:memory|memories|preferences)|"
    r"list\s+my\s+(?:memory|memories|preferences)"
    r")$",
    re.IGNORECASE,
)

_QUERY_MEMORY_RE = re.compile(
    r"^(?:"
    r"what\s+do\s+you\s+(?:remember|know)\s+about\s+(?P<q1>.+)|"
    r"do\s+you\s+remember\s+(?P<q2>.+)|"
    r"what(?:'s|\s+is)\s+my\s+(?:favorite|favourite|preferred|default)\s+(?P<q3>[a-z][a-z\s]{1,28})"
    r")$",
    re.IGNORECASE,
)

_FORGET_MEMORY_RE = re.compile(
    r"^(?:"
    r"forget\s+(?:that\s+|about\s+)?(?P<q1>.+)|"
    r"(?:don't|do\s+not|stop)\s+remember(?:ing)?\s+(?:that\s+|about\s+)?(?P<q2>.+)|"
    r"clear\s+(?:my\s+)?(?P<q3>memory|memories)"
    r")$",
    re.IGNORECASE,
)


def _try_parse_preference(body: str, raw_utterance: str, *, require_known_domain: bool) -> MemoryAction | None:
    clean_body = body.strip(" .,!?;:")
    for _mode, pat in _PREF_PATTERNS:
        m = pat.match(clean_body)
        if not m:
            continue
        raw_domain = m.group("domain").strip(" .,!?;:")
        raw_value = m.group("value").strip(" .,!?;:")
        if not raw_domain or not raw_value:
            continue
        domain_low = re.sub(r"^(?:the|my|a|an)\s+", "", raw_domain.lower())
        if require_known_domain and domain_low not in _SPOKEN_DOMAIN_TO_PREF_KEY:
            continue
        # Guard: if someone says "use Safari to open google.com", don't treat as pref
        if " to " in raw_domain.lower() or "http" in raw_value.lower():
            continue
        pref_key = _normalize_pref_domain(domain_low)
        pref_val = _normalize_app_or_value(raw_value)
        if not pref_key or not pref_val:
            continue
        short = _PREF_KEY_SHORT_LABEL.get(pref_key, pref_key.replace("_", " "))
        return MemoryAction(
            kind=MemoryActionKind.SAVE_PREFERENCE,
            raw_utterance=raw_utterance,
            key=pref_key,
            value=pref_val,
            tags=_extract_tags(f"{short} {pref_val}"),
            confirmation=f"Got it, I'll use {pref_val} for {short}.",
        )
    return None


def extract_memory_command(utterance: str) -> MemoryAction | None:
    """Detect explicit personal memory/preference commands in natural speech.

    Never intercepts normal tool actions such as `"remind me to buy milk at 5pm"`
    (`create_reminder`) or `"create a note..."` (`create_note`).
    """
    raw = _sanitize_text(utterance, max_len=240)
    if not raw:
        return None

    stripped = _WAKE_POLITE_PREFIX_RE.sub("", raw).strip(" .,!?;:")
    if not stripped:
        return None

    # Hard negative guards for normal macOS tools & dismissals.
    if _NON_MEMORY_COMMAND_RE.match(stripped):
        return None
    if _FORGET_CANCEL_RE.match(stripped):
        return None

    # 1. List all memories.
    if _LIST_MEMORY_RE.match(stripped):
        return MemoryAction(
            kind=MemoryActionKind.LIST_ALL,
            raw_utterance=raw,
        )

    # 2. Query specific topic / preference.
    qm = _QUERY_MEMORY_RE.match(stripped)
    if qm:
        query = (qm.group("q1") or qm.group("q2") or qm.group("q3") or "").strip(" .,!?;:")
        if query:
            key_hint = _normalize_pref_domain(qm.group("q3")) if qm.group("q3") else ""
            return MemoryAction(
                kind=MemoryActionKind.QUERY,
                raw_utterance=raw,
                key=key_hint,
                query=query,
            )

    # 3. Forget specific topic or clear memory.
    fm = _FORGET_MEMORY_RE.match(stripped)
    if fm:
        query = (fm.group("q1") or fm.group("q2") or fm.group("q3") or "").strip(" .,!?;:")
        if query and query.lower() not in {"it", "that", "this", "me"}:
            return MemoryAction(
                kind=MemoryActionKind.FORGET,
                raw_utterance=raw,
                query=query,
            )

    # 4. "remember that ..." / "remember my ..." / "remember I ..."
    for pat in (_REMEMBER_THAT_RE, _REMEMBER_MY_RE, _REMEMBER_I_RE):
        rm = pat.match(stripped)
        if not rm:
            continue
        body = rm.group("body").strip(" .,!?;:")
        if not body:
            return None
        # Check if the remembered body is actually an explicit preference.
        pref_action = _try_parse_preference(body, raw, require_known_domain=False)
        if pref_action is not None:
            return pref_action
        return MemoryAction(
            kind=MemoryActionKind.SAVE_FACT,
            raw_utterance=raw,
            value=body,
            tags=_extract_tags(body),
            confirmation=f"Got it, I'll remember: {body}.",
        )

    # 5. Direct preference declarations ("always use Chrome for links",
    # "use Spotify for music", "my preferred editor is Cursor").
    low = stripped.lower()
    explicit_pref_lead = low.startswith(
        ("always ", "from now on ", "my favorite ", "my favourite ", "my preferred ", "my default ", "set my ")
    )
    pref_action = _try_parse_preference(
        stripped,
        raw,
        require_known_domain=not explicit_pref_lead,
    )
    if pref_action is not None:
        return pref_action

    return None


# ---------------------------------------------------------------------------
# Goal 4: Incomplete / Filler Utterance Guard
# ---------------------------------------------------------------------------

# Real short commands that MUST NEVER be blocked.
_VALID_SHORT_COMMANDS: frozenset[str] = frozenset(
    {
        "yes",
        "no",
        "confirm",
        "approve",
        "deny",
        "cancel",
        "abort",
        "nevermind",
        "never mind",
        "play",
        "pause",
        "resume",
        "stop",
        "next",
        "previous",
        "prev",
        "skip",
        "back",
        "forward",
        "mute",
        "unmute",
        "louder",
        "quieter",
        "softer",
        "volume up",
        "volume down",
        "undo",
        "redo",
        "copy",
        "paste",
        "cut",
        "save",
        "refresh",
        "reload",
        "enter",
        "return",
        "escape",
        "tab",
        "submit",
        "close",
        "minimize",
        "maximize",
        "fullscreen",
        "center",
        "scroll up",
        "scroll down",
        "scroll left",
        "scroll right",
        "page up",
        "page down",
        "go back",
        "go forward",
        "go home",
        "zoom in",
        "zoom out",
        "dark mode",
        "light mode",
        "do not disturb",
        "dnd",
        "wifi",
        "bluetooth",
        "night shift",
        "help",
        "status",
        "how are you",
        "who are you",
        "what time is it",
        "thanks",
        "thank you",
    }
)

# Single-word fillers / hesitations / wake words (when nothing actionable follows).
_FILLER_TOKENS: frozenset[str] = frozenset(
    {
        "um",
        "umm",
        "uh",
        "uhh",
        "erm",
        "er",
        "hmm",
        "hm",
        "mm",
        "mhm",
        "ah",
        "ahh",
        "oh",
        "eh",
        "okay",
        "ok",
        "alright",
        "right",
        "well",
        "so",
        "like",
        "yeah",
        "yea",
        "yep",
        "yup",
        "hey",
        "hi",
        "hello",
        "yo",
        "bip",
        "please",
        "pls",
        "actually",
        "basically",
        "wait",
        "just",
    }
)

# Multi-word leading prefixes stripped iteratively before checking what remains.
_LEADING_PREFIX_PHRASES: tuple[tuple[str, ...], ...] = (
    ("can", "you", "please"),
    ("could", "you", "please"),
    ("would", "you", "please"),
    ("will", "you", "please"),
    ("please", "can", "you"),
    ("please", "could", "you"),
    ("can", "you"),
    ("could", "you"),
    ("would", "you"),
    ("will", "you"),
    ("can", "we"),
    ("could", "we"),
    ("i", "want", "you", "to"),
    ("i", "need", "you", "to"),
    ("i", "would", "like", "you", "to"),
    ("i", "would", "like", "to"),
    ("id", "like", "to"),
    ("i", "want", "to"),
    ("i", "need", "to"),
    ("go", "ahead", "and"),
    ("hold", "on"),
    ("one", "second"),
    ("just", "a", "second"),
    ("let", "me", "see"),
    ("lets", "see"),
    ("let", "me"),
    ("all", "right"),
    ("excuse", "me"),
    ("hey", "there"),
    ("uh", "huh"),
    ("for", "me"),
)

# Standalone incomplete modal/question stubs (only if NOTHING else follows).
_INCOMPLETE_STUBS: frozenset[tuple[str, ...]] = frozenset(
    {
        ("do", "you"),
        ("are", "you"),
        ("is", "there"),
        ("what", "about"),
        ("and",),
        ("the",),
        ("a",),
        ("an",),
        ("to",),
        ("for",),
        ("my",),
        ("you",),
        ("i",),
        ("we",),
    }
)

# Dangling transitive verb + determiner/preposition cutoffs with zero object.
_DANGLING_VERB_CUTOFFS: frozenset[tuple[str, ...]] = frozenset(
    {
        ("open",),
        ("open", "the"),
        ("open", "a"),
        ("open", "my"),
        ("launch",),
        ("launch", "the"),
        ("start", "the"),
        ("close", "the"),
        ("quit", "the"),
        ("click", "on"),
        ("click", "the"),
        ("click", "on", "the"),
        ("search", "for"),
        ("search", "for", "the"),
        ("find", "the"),
        ("find", "my"),
        ("put", "the"),
        ("move", "the"),
        ("type",),
        ("send", "a"),
        ("send", "the"),
    }
)

_APOSTROPHE_NORM_RE = re.compile(r"['\u2019]")
_WORD_ONLY_RE = re.compile(r"[a-z0-9]+")


def is_incomplete_utterance(text: str) -> bool:
    """Return True if `text` is a mid-sentence VAD cutoff or pure filler/polite prefix.

    Guarantees real short commands (`yes`, `no`, `play`, `pause`, `stop`, `mute`,
    `louder`, `quieter`, `scroll down`, `go back`, `undo`, `copy`, `paste`,
    `cancel`, `how are you`) return False.
    """
    if not isinstance(text, str):
        return True
    cleaned = _APOSTROPHE_NORM_RE.sub("", text.lower())
    tokens = _WORD_ONLY_RE.findall(cleaned)
    if not tokens:
        return True

    full_phrase = " ".join(tokens)
    if full_phrase in _VALID_SHORT_COMMANDS:
        return False

    # Iteratively strip leading single-word fillers and multi-word polite prefixes.
    idx = 0
    n = len(tokens)
    while idx < n:
        if tokens[idx] in _FILLER_TOKENS:
            idx += 1
            continue
        matched_phrase = False
        for phrase in _LEADING_PREFIX_PHRASES:
            plen = len(phrase)
            if idx + plen <= n and tuple(tokens[idx : idx + plen]) == phrase:
                idx += plen
                matched_phrase = True
                break
        if not matched_phrase:
            break

    rem = tuple(tokens[idx:])
    if not rem:
        return True

    rem_phrase = " ".join(rem)
    if rem_phrase in _VALID_SHORT_COMMANDS:
        return False

    # Strip trailing polite filler ("please", "for me") to see if only stub remains.
    while rem and rem[-1] in {"please", "pls", "um", "uh", "like"}:
        rem = rem[:-1]
    if not rem:
        return True

    return rem in _INCOMPLETE_STUBS or rem in _DANGLING_VERB_CUTOFFS


# ---------------------------------------------------------------------------
# Goal 5: Actionable Recovery Hints (<1 ms deterministic rules)
# ---------------------------------------------------------------------------

_OPEN_UTTERANCE_RE = re.compile(
    r"^(?:(?:hey|hi|ok|okay)\s+)?(?:bip[\s,]+)?(?:can\s+you\s+|could\s+you\s+|would\s+you\s+)?(?:please\s+)?"
    r"(?:open|launch|start|switch\s+to|go\s+to|show)\s+(?:up\s+)?(?:the\s+|my\s+|app\s+)?(?P<target>.+?)(?:\s+app)?$",
    re.IGNORECASE,
)
_NO_ACCESSIBLE_WINDOW_RE = re.compile(
    r"no\s+accessible\s+window\s+for\s+(?P<app>[A-Za-z0-9][A-Za-z0-9 ._+&-]{0,60})",
    re.IGNORECASE,
)
_SPOTIFY_MENTION_RE = re.compile(r"\bspotify\b", re.IGNORECASE)
_APPLE_MUSIC_MENTION_RE = re.compile(r"\bapple\s+music\b", re.IGNORECASE)

_MEDIA_ACTION_WORDS: tuple[tuple[str, str], ...] = (
    ("pause", "pause"),
    ("stop", "pause"),
    ("next", "next"),
    ("skip", "next"),
    ("previous", "previous"),
    ("back", "previous"),
    ("resume", "play"),
    ("play", "play"),
)

# Lightweight consonant-class phonetic skeleton so ASR confusions like
# "nodes" <-> "Notes" (d/t collapse) match cleanly in <0.05 ms.
_PHONETIC_MAP = str.maketrans(
    {
        "b": "P",
        "p": "P",
        "f": "F",
        "v": "F",
        "c": "K",
        "k": "K",
        "q": "K",
        "g": "K",
        "d": "T",
        "t": "T",
        "s": "S",
        "z": "S",
        "m": "M",
        "n": "N",
        "l": "L",
        "r": "R",
        "j": "J",
        "w": "",
        "h": "",
        "y": "",
        "a": "",
        "e": "",
        "i": "",
        "o": "",
        "u": "",
    }
)


def _phonetic_skeleton(text: str) -> str:
    letters = "".join(ch for ch in text.lower() if ch.isalpha())
    if not letters:
        return ""
    mapped = letters.translate(_PHONETIC_MAP)
    # Collapse consecutive duplicate consonant codes.
    out: list[str] = []
    for ch in mapped:
        if not out or out[-1] != ch:
            out.append(ch)
    return "".join(out)


def _fuzzy_score(a: str, b: str) -> float:
    al, bl = a.lower(), b.lower()
    if al == bl:
        return 100.0
    if _rf_fuzz is not None:
        return float(_rf_fuzz.ratio(al, bl))
    return difflib.SequenceMatcher(None, al, bl).ratio() * 100.0


def _fuzzy_match_app(
    candidate: str,
    installed_apps: Sequence[str],
    *,
    aliases: Mapping[str, str] | None = None,
    threshold: float = 72.0,
) -> str | None:
    """Fuzzy + phonetic match `candidate` against `aliases` and `installed_apps`."""
    raw = _sanitize_text(candidate, max_len=64).strip(" .,!?;:\"'")
    if not raw or len(raw) < 2:
        return None
    raw_low = raw.lower()

    # 1. Exact alias lookup first (verify in installed_apps if non-empty).
    if aliases:
        alias_target = aliases.get(raw_low)
        if alias_target:
            if not installed_apps:
                return alias_target
            for app in installed_apps:
                if app.lower() == alias_target.lower():
                    return app
            return alias_target

    if not installed_apps:
        return None

    # 2. Exact case-insensitive match or canonical alias match.
    canonical_hint = _CANONICAL_APP_CASING.get(raw_low)
    for app in installed_apps:
        al = app.lower()
        if al == raw_low or (canonical_hint and al == canonical_hint.lower()):
            return app

    # 3. Fuzzy + phonetic skeleton scoring.
    cand_skel = _phonetic_skeleton(raw)
    best_app: str | None = None
    best_score = 0.0
    for app in installed_apps:
        app_clean = app.strip()
        if not app_clean:
            continue
        # Compare against full app name and individual words (e.g. "Chrome" in "Google Chrome").
        score = _fuzzy_score(raw, app_clean)
        for part in app_clean.split():
            if len(part) >= 3:
                part_score = _fuzzy_score(raw, part)
                if part_score > score:
                    score = part_score - 2.0

        app_skel = _phonetic_skeleton(app_clean)
        if cand_skel and app_skel and cand_skel == app_skel:
            score = min(100.0, score + 18.0)
        elif cand_skel and app_skel and len(cand_skel) >= 3 and (
            cand_skel.startswith(app_skel[:3]) or app_skel.startswith(cand_skel[:3])
        ):
            score = min(100.0, score + 6.0)

        if score >= threshold and score > best_score:
            best_score = score
            best_app = app_clean

    return best_app


def _infer_media_action(utterance: str, args: Mapping[str, Any]) -> str:
    raw_action = args.get("action")
    if isinstance(raw_action, str) and raw_action in {"play", "pause", "toggle", "next", "previous"}:
        return raw_action
    low = utterance.lower()
    for word, action in _MEDIA_ACTION_WORDS:
        if re.search(rf"\b{word}\b", low):
            return action
    return "play"


def suggest_recovery(
    utterance: str,
    failed_tool: str,
    args: dict[str, Any],
    error_detail: str,
    installed_apps: Sequence[str] = (),
    *,
    front_app: str = "",
    aliases: Mapping[str, str] | None = None,
    preferences: Mapping[str, str] | None = None,
) -> RecoverySuggestion | None:
    """Deterministic <1 ms recovery rules for common real-world tool failures."""
    clean_utt = _sanitize_text(utterance, max_len=240)
    clean_err = _sanitize_text(error_detail, max_len=200)
    err_low = clean_err.lower()
    tool_low = (failed_tool or "").strip().lower()
    safe_args = dict(args) if isinstance(args, Mapping) else {}
    front_low = (front_app or "").strip().lower()

    # Rule 1: invoke_menu failed ("Top-level menu not found") on an open/launch/start command.
    if tool_low == "invoke_menu" and (
        "top-level menu not found" in err_low or "menu not found" in err_low
    ):
        m = _OPEN_UTTERANCE_RE.match(clean_utt)
        if m:
            raw_target = m.group("target").strip(" .,!?;:\"'")
            matched = _fuzzy_match_app(raw_target, installed_apps, aliases=aliases)
            if matched:
                learned = (
                    (raw_target.lower(), matched)
                    if raw_target.lower() != matched.lower()
                    else None
                )
                return RecoverySuggestion(
                    reason="invoke_menu_misrouted_open_app",
                    steps=[ToolCallSuggestion(tool="open_app", args={"app": matched})],
                    hint=f'Menu lookup failed; open "{matched}" via open_app instead.',
                    learned_alias=learned,
                )

    # Rule 2: arrange_window failed ("No accessible window for <App>").
    if tool_low == "arrange_window":
        wm = _NO_ACCESSIBLE_WINDOW_RE.search(clean_err)
        app_name = ""
        if wm:
            app_name = wm.group("app").strip(" .,!?;:\"'")
        elif "no accessible window" in err_low and isinstance(safe_args.get("app"), str):
            app_name = safe_args["app"].strip()

        if app_name:
            resolved_app = _fuzzy_match_app(app_name, installed_apps, aliases=aliases) or app_name
            arrange_args = dict(safe_args)
            arrange_args["app"] = resolved_app
            arrange_args.setdefault("layout", "maximize")
            prefer_spotify = (
                resolved_app.lower() == "spotify"
                or (bool(_SPOTIFY_MENTION_RE.search(clean_utt)) and front_low != "spotify")
            )
            return RecoverySuggestion(
                reason="arrange_window_no_window",
                steps=[
                    ToolCallSuggestion(tool="open_app", args={"app": resolved_app}),
                    ToolCallSuggestion(tool="arrange_window", args=arrange_args),
                ],
                hint=f'No accessible window for {resolved_app}; launch it first then arrange.',
                prefer_spotify=prefer_spotify,
            )

    # Rule 3: media_control failed OR user explicitly mentions Spotify while front app != Spotify.
    mentions_spotify = bool(_SPOTIFY_MENTION_RE.search(clean_utt))
    mentions_apple_music = bool(_APPLE_MUSIC_MENTION_RE.search(clean_utt))
    pref_music = (preferences or {}).get("music_app", "").lower() if preferences else ""

    if tool_low == "media_control" and not mentions_apple_music:
        action = _infer_media_action(clean_utt, safe_args)
        use_spotify = (
            mentions_spotify
            or "spotify" in err_low
            or "spotify" in pref_music
            or any(a.lower() == "spotify" for a in installed_apps)
            or bool(clean_err)
        )
        if use_spotify:
            return RecoverySuggestion(
                reason="media_control_prefer_spotify",
                steps=[
                    ToolCallSuggestion(tool="open_app", args={"app": "Spotify"}),
                    ToolCallSuggestion(tool="media_control", args={"action": action}),
                ],
                hint="Routing media control through Spotify.",
                prefer_spotify=True,
            )

    if mentions_spotify and front_low != "spotify":
        steps = [ToolCallSuggestion(tool="open_app", args={"app": "Spotify"})]
        if any(re.search(rf"\b{w}\b", clean_utt.lower()) for w, _ in _MEDIA_ACTION_WORDS):
            steps.append(
                ToolCallSuggestion(
                    tool="media_control",
                    args={"action": _infer_media_action(clean_utt, safe_args)},
                )
            )
        return RecoverySuggestion(
            reason="explicit_spotify_not_frontmost",
            steps=steps,
            hint="User requested Spotify while another app is frontmost; prefer Spotify.",
            prefer_spotify=True,
        )

    # Rule 4: open_app failed due to ASR typo — fuzzy-match against installed apps/aliases.
    if tool_low == "open_app" and ("not found" in err_low or "unable to find" in err_low or "no application" in err_low):
        raw_app = str(safe_args.get("app", "")).strip()
        if raw_app:
            matched = _fuzzy_match_app(raw_app, installed_apps, aliases=aliases)
            if matched and matched.lower() != raw_app.lower():
                return RecoverySuggestion(
                    reason="open_app_fuzzy_alias",
                    steps=[ToolCallSuggestion(tool="open_app", args={"app": matched})],
                    hint=f'App "{raw_app}" not found; matched installed app "{matched}".',
                    learned_alias=(raw_app.lower(), matched),
                )

    return None


__all__ = [
    "DEFAULT_CONTEXT_MAX_CHARS",
    "DEFAULT_MEMORY_PATH",
    "MAX_FACTS",
    "MAX_RECENT_OUTCOMES",
    "MEMORY_PATH_ENV",
    "AgentMemory",
    "AppUsageStat",
    "MemoryAction",
    "MemoryActionKind",
    "MemoryCommandResult",
    "MemoryFact",
    "RecoverySuggestion",
    "ToolCallSuggestion",
    "TurnOutcome",
    "build_memory_context",
    "extract_memory_command",
    "is_incomplete_utterance",
    "suggest_recovery",
    "validate_memory_path",
]
