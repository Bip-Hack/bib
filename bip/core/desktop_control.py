"""Deterministic Everyday macOS Desktop Control, Episodic Context & Smart Scroll for Bip.

Provides four local-first, Aikido-SAST-clean subsystems:

1. `EpisodicContext`: Thread-safe persistent local JSON ledger
   (`~/Library/Caches/Bip/episodic_context.json` by default; `BIP_EPISODIC_PATH`
   override; atomic `0o600` writes in `0o700` dir) tracking deleted files,
   closed/trashed apps (including manual user closures via `sync_running_apps`),
   created files, web searches, closed tabs, scroll continuity, and a bounded
   25-entry undo stack, plus `inspect_trash()` and prompt-injection-safe
   `build_compact_summary()`.
2. Safe macOS Trash & App Recovery Helpers: `move_to_trash`, `recover_from_trash`,
   and `reopen_last_app` — zero `rm -rf`, `shell=False` only, collision-safe moves,
   strict path validation, and seamless Finder-deleted fallback discovery.
3. Universal Smooth Window-Targeted Scroll (`perform_smart_scroll`): CoreGraphics
   `ctypes`-powered (injectable `ScrollDriver` for tests) window-bounds targeting
   (main pane vs sidebar/chats) with ease-out chunked `.pixel` scroll ticks and
   `top`/`bottom` edge jumps across Telegram, WhatsApp, Chrome, Safari, Finder,
   Notes, and VS Code.
4. Deterministic Everyday Voice Intent Detector & Executor (`DesktopIntent`,
   `detect_desktop_intent`, `execute_desktop_intent`) covering `open_folder`,
   `take_screenshot`, `recover_trash`, `reopen_app`, `play_web_result`,
   `smart_scroll`, `browser_nav`, `undo_last`, `what_did_you_do`, and
   confirmation-gated `delete_file_confirm` (never auto-deletes).
"""

from __future__ import annotations

import asyncio
import ctypes
import datetime
import difflib
import inspect
import json
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import threading
import time
import unicodedata
import urllib.parse
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from core import chrome_profile as _chrome_profile
from core.security import (
    detect_prompt_injection,
    strip_invisible_and_control,
)

__all__ = [
    "BROWSER_APP_NAMES",
    "DEFAULT_EPISODIC_PATH",
    "DESKTOP_ACTIONS",
    "EPISODIC_PATH_ENV",
    "HACKATHON_SUBMIT_URL",
    "KNOWN_WEB_SERVICES",
    "MAX_UNDO_STACK",
    "PENDING_TRASH_CHOICES_TTL_SEC",
    "RECENT_SEARCH_TTL_SEC",
    "TRASHED_APP_REOPEN_TTL_SEC",
    "UNDO_LEDGER_MAX_AGE_SEC",
    "CoreGraphicsScrollDriver",
    "DesktopIntent",
    "EpisodicContext",
    "ScrollDriver",
    "TrashItem",
    "detect_desktop_intent",
    "detect_real_frontmost_app",
    "execute_desktop_intent",
    "list_running_user_apps",
    "move_to_trash",
    "perform_smart_scroll",
    "recover_from_trash",
    "reopen_last_app",
    "type_text_direct",
    "validate_episodic_path",
]

# ---------------------------------------------------------------------------
# Type Aliases & Protocols
# ---------------------------------------------------------------------------

SubprocessResult = tuple[int, str, str]
CommandRunner = Callable[..., SubprocessResult | subprocess.CompletedProcess[str]]
ExecuteToolFn = Callable[[str, dict[str, Any]], Awaitable[Any] | Any]
CdpClickFn = Callable[[str, int], Awaitable[dict[str, Any] | None] | dict[str, Any] | None]
YoutubeSearchFn = Callable[[str], Awaitable[Sequence[str]] | Sequence[str]]


class ScrollDriver(Protocol):
    """Abstract low-level pointer/scroll driver (CoreGraphics in prod, mock in tests)."""

    def get_front_window_frame(self) -> tuple[float, float, float, float] | None: ...

    def get_main_display_bounds(self) -> tuple[float, float, float, float]: ...

    def get_cursor_position(self) -> tuple[float, float] | None: ...

    def move_cursor(self, x: float, y: float) -> None: ...

    def post_scroll_wheel(self, dy_px: int, dx_px: int) -> None: ...


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

DEFAULT_EPISODIC_PATH = pathlib.Path("~/Library/Caches/Bip/episodic_context.json")
EPISODIC_PATH_ENV = "BIP_EPISODIC_PATH"
SCHEMA_VERSION = 1

MAX_DELETED_FILES = 50
MAX_CLOSED_APPS = 50
MAX_CREATED_FILES = 50
MAX_SEARCHES = 30
MAX_CLOSED_TABS = 30
MAX_UNDO_STACK = 25
MAX_RECENT_ACTIONS = 25
MAX_TRASH_SCAN_ENTRIES = 2000
MAX_SEARCH_SCAN_ENTRIES = 2000
MAX_UTTERANCE_CHARS = 512

RECENT_SEARCH_TTL_SEC = 600.0  # 10 minutes
PENDING_TRASH_CHOICES_TTL_SEC = 120.0  # 2 minutes
TRASHED_APP_REOPEN_TTL_SEC = 86_400.0  # 24 hours
UNDO_LEDGER_MAX_AGE_SEC = 60.0  # 1 minute (G35)
DEFAULT_SUBPROCESS_TIMEOUT_SEC = 4.0
DEFAULT_YOUTUBE_FETCH_TIMEOUT_SEC = 4.0
MAX_YOUTUBE_HTML_BYTES = 512 * 1024

HACKATHON_SUBMIT_URL = (
    "https://hackathons.techeurope.io/events/"
    "big-berlin-hack-350-builders-from-all-over-europe"
)

KNOWN_WEB_SERVICES: dict[str, tuple[str, str]] = {
    "linkedin": ("LinkedIn", "https://www.linkedin.com"),
    "github": ("GitHub", "https://github.com"),
    "gmail": ("Gmail", "https://mail.google.com"),
    "youtube": ("YouTube", "https://www.youtube.com"),
    "google": ("Google", "https://www.google.com"),
    "google maps": ("Google Maps", "https://maps.google.com"),
    "google docs": ("Google Docs", "https://docs.google.com"),
    "google drive": ("Google Drive", "https://drive.google.com"),
    "google calendar": ("Google Calendar", "https://calendar.google.com"),
    "notion": ("Notion", "https://www.notion.so"),
    "chatgpt": ("ChatGPT", "https://chatgpt.com"),
    "claude": ("Claude", "https://claude.ai"),
    "figma": ("Figma", "https://www.figma.com"),
    "linear": ("Linear", "https://linear.app"),
    "reddit": ("Reddit", "https://www.reddit.com"),
    "twitter": ("X", "https://x.com"),
    "x": ("X", "https://x.com"),
    "instagram": ("Instagram", "https://www.instagram.com"),
    "netflix": ("Netflix", "https://www.netflix.com"),
    "amazon": ("Amazon", "https://www.amazon.com"),
    "wikipedia": ("Wikipedia", "https://www.wikipedia.org"),
    "whatsapp web": ("WhatsApp Web", "https://web.whatsapp.com"),
    "telegram web": ("Telegram Web", "https://web.telegram.org"),
    "stack overflow": ("Stack Overflow", "https://stackoverflow.com"),
    "stackoverflow": ("Stack Overflow", "https://stackoverflow.com"),
    "hacker news": ("Hacker News", "https://news.ycombinator.com"),
    "hackernews": ("Hacker News", "https://news.ycombinator.com"),
}

_KNOWN_URL_SHORTCUTS: dict[str, tuple[str, str]] = {
    "hackathon website": ("Big Berlin Hack", HACKATHON_SUBMIT_URL),
    "hackathon site": ("Big Berlin Hack", HACKATHON_SUBMIT_URL),
    "hackathon page": ("Big Berlin Hack", HACKATHON_SUBMIT_URL),
    "big berlin hack": ("Big Berlin Hack", HACKATHON_SUBMIT_URL),
    "big berlin hack website": ("Big Berlin Hack", HACKATHON_SUBMIT_URL),
    "big berlin hack page": ("Big Berlin Hack", HACKATHON_SUBMIT_URL),
    "submission portal": ("Big Berlin Hack submission portal", HACKATHON_SUBMIT_URL),
    "hackathon submission portal": ("Big Berlin Hack submission portal", HACKATHON_SUBMIT_URL),
    "submit portal": ("Big Berlin Hack submission portal", HACKATHON_SUBMIT_URL),
}

_NATIVE_APP_GUARD_NAMES: frozenset[str] = frozenset(
    {
        "activity monitor",
        "apple maps",
        "apple music",
        "apple notes",
        "apple photos",
        "arc",
        "books",
        "brave",
        "brave browser",
        "calculator",
        "calendar",
        "chrome",
        "clock",
        "cursor",
        "discord",
        "facetime",
        "finder",
        "firefox",
        "freeform",
        "google chrome",
        "imessage",
        "iterm",
        "iterm2",
        "keynote",
        "line",
        "mail",
        "maps",
        "messages",
        "music",
        "notes",
        "numbers",
        "obsidian",
        "pages",
        "photo booth",
        "photobooth",
        "photos",
        "podcasts",
        "preview",
        "reminders",
        "safari",
        "settings",
        "slack",
        "spotify",
        "stocks",
        "system preferences",
        "system settings",
        "telegram",
        "terminal",
        "textedit",
        "vs code",
        "vscode",
        "visual studio code",
        "warp",
        "weather",
        "whatsapp",
        "xcode",
        "zoom",
    }
)

_MESSAGING_APP_SPECS: dict[str, tuple[str, str]] = {
    "telegram": ("Telegram", "cmd+k"),
    "slack": ("Slack", "cmd+k"),
    "whatsapp": ("WhatsApp", "cmd+f"),
    "messages": ("Messages", "cmd+n"),
    "imessage": ("Messages", "cmd+n"),
}

DESKTOP_ACTIONS: frozenset[str] = frozenset(
    {
        "open_folder",
        "settings_pane",
        "open_web_site",
        "draft_message",
        "take_screenshot",
        "recover_trash",
        "reopen_app",
        "play_web_result",
        "web_media",
        "smart_scroll",
        "browser_nav",
        "switch_back_app",
        "shortcut_action",
        "relative_volume",
        "direct_type",
        "undo_last",
        "what_did_you_do",
        "local_datetime",
        "delete_file_confirm",
    }
)

BROWSER_APP_NAMES: frozenset[str] = frozenset(
    {
        "google chrome",
        "chrome",
        "safari",
        "arc",
        "firefox",
        "brave",
        "brave browser",
        "microsoft edge",
        "edge",
        "zen",
        "zen browser",
        "opera",
        "vivaldi",
        "orion",
        "chromium",
    }
)

_IGNORED_WINDOW_OWNERS: frozenset[str] = frozenset(
    {
        "bipoverlay",
        "bipnative",
        "biplauncher",
        "bip",
        "dock",
        "window server",
        "windowserver",
        "control center",
        "controlcenter",
        "notification center",
        "notificationcenter",
        "spotlight",
        "systemuiserver",
        "loginwindow",
        "wallpaper",
        "universalaccessauthwarn",
        "screencaptureui",
    }
)

_IGNORED_RUNNING_APPS: frozenset[str] = _IGNORED_WINDOW_OWNERS | frozenset(
    {
        "finder",
        "python",
        "python3",
        "electron",
    }
)

_APP_NAME_SAFE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._+-]{0,80}$")
_PROMPT_TAG_RE = re.compile(
    r"(?:<\|im_(?:start|end)\|>|\[/?(?:screen|context|command|memory|episodic)\]|"
    r"</?\s*(?:screen|context|command|tool_call)\s*>)",
    re.IGNORECASE,
)
_WHITESPACE_RE = re.compile(r"\s+")
_YT_VIDEO_ID_JSON_RE = re.compile(r'"videoId"\s*:\s*"([A-Za-z0-9_-]{11})"')
_YT_VIDEO_ID_HREF_RE = re.compile(r"/watch\?v=([A-Za-z0-9_-]{11})")
_YT_WATCH_URL_RE = re.compile(r"^https://www\.youtube\.com/watch\?v=[A-Za-z0-9_-]{11}$")

# ---------------------------------------------------------------------------
# Static Constant AppleScripts (ZERO string interpolation; allowlist-verified)
# ---------------------------------------------------------------------------

_CHROME_SCROLL_TOP_AS = (
    "on run argv\n"
    '    tell application "Google Chrome"\n'
    '        execute active tab of front window javascript '
    '"window.scrollTo({top: 0, behavior: \'smooth\'}); \'ok\'"\n'
    "    end tell\n"
    "end run"
)

_CHROME_SCROLL_BOTTOM_AS = (
    "on run argv\n"
    '    tell application "Google Chrome"\n'
    '        execute active tab of front window javascript '
    '"window.scrollTo({top: Math.max(document.body.scrollHeight, '
    "document.documentElement.scrollHeight), behavior: 'smooth'}); 'ok'\"\n"
    "    end tell\n"
    "end run"
)

_KEY_CMD_UP_AS = (
    "on run argv\n"
    '    tell application "System Events"\n'
    "        key code 126 using command down\n"
    "    end tell\n"
    "end run"
)

_KEY_CMD_DOWN_AS = (
    "on run argv\n"
    '    tell application "System Events"\n'
    "        key code 125 using command down\n"
    "    end tell\n"
    "end run"
)

_CHROME_CLICK_YT_1_AS = (
    "on run argv\n"
    '    tell application "Google Chrome"\n'
    '        return execute active tab of front window javascript '
    '"(() => { const els = Array.from(document.querySelectorAll(\'a#video-title\'))'
    ".filter(e => e.href && e.href.includes('/watch?v=')); "
    "const t = els[0]; if (!t) return ''; t.click(); return t.href; })()\"\n"
    "    end tell\n"
    "end run"
)

_CHROME_CLICK_YT_2_AS = (
    "on run argv\n"
    '    tell application "Google Chrome"\n'
    '        return execute active tab of front window javascript '
    '"(() => { const els = Array.from(document.querySelectorAll(\'a#video-title\'))'
    ".filter(e => e.href && e.href.includes('/watch?v=')); "
    "const t = els[1]; if (!t) return ''; t.click(); return t.href; })()\"\n"
    "    end tell\n"
    "end run"
)

_CHROME_CLICK_YT_3_AS = (
    "on run argv\n"
    '    tell application "Google Chrome"\n'
    '        return execute active tab of front window javascript '
    '"(() => { const els = Array.from(document.querySelectorAll(\'a#video-title\'))'
    ".filter(e => e.href && e.href.includes('/watch?v=')); "
    "const t = els[2]; if (!t) return ''; t.click(); return t.href; })()\"\n"
    "    end tell\n"
    "end run"
)

_CHROME_CLICK_YT_4_AS = (
    "on run argv\n"
    '    tell application "Google Chrome"\n'
    '        return execute active tab of front window javascript '
    '"(() => { const els = Array.from(document.querySelectorAll(\'a#video-title\'))'
    ".filter(e => e.href && e.href.includes('/watch?v=')); "
    "const t = els[3]; if (!t) return ''; t.click(); return t.href; })()\"\n"
    "    end tell\n"
    "end run"
)

_CHROME_CLICK_YT_5_AS = (
    "on run argv\n"
    '    tell application "Google Chrome"\n'
    '        return execute active tab of front window javascript '
    '"(() => { const els = Array.from(document.querySelectorAll(\'a#video-title\'))'
    ".filter(e => e.href && e.href.includes('/watch?v=')); "
    "const t = els[4]; if (!t) return ''; t.click(); return t.href; })()\"\n"
    "    end tell\n"
    "end run"
)

_CHROME_CLICK_GOOGLE_1_AS = (
    "on run argv\n"
    '    tell application "Google Chrome"\n'
    '        return execute active tab of front window javascript '
    '"(() => { const hs = Array.from(document.querySelectorAll(\'#search a h3\'))'
    ".map(h => h.closest('a')).filter(a => a && a.href && a.href.startsWith('http')); "
    "const t = hs[0]; if (!t) return ''; t.click(); return t.href; })()\"\n"
    "    end tell\n"
    "end run"
)

_CHROME_CLICK_GOOGLE_2_AS = (
    "on run argv\n"
    '    tell application "Google Chrome"\n'
    '        return execute active tab of front window javascript '
    '"(() => { const hs = Array.from(document.querySelectorAll(\'#search a h3\'))'
    ".map(h => h.closest('a')).filter(a => a && a.href && a.href.startsWith('http')); "
    "const t = hs[1]; if (!t) return ''; t.click(); return t.href; })()\"\n"
    "    end tell\n"
    "end run"
)

_CHROME_CLICK_GOOGLE_3_AS = (
    "on run argv\n"
    '    tell application "Google Chrome"\n'
    '        return execute active tab of front window javascript '
    '"(() => { const hs = Array.from(document.querySelectorAll(\'#search a h3\'))'
    ".map(h => h.closest('a')).filter(a => a && a.href && a.href.startsWith('http')); "
    "const t = hs[2]; if (!t) return ''; t.click(); return t.href; })()\"\n"
    "    end tell\n"
    "end run"
)

_CHROME_CLICK_GOOGLE_4_AS = (
    "on run argv\n"
    '    tell application "Google Chrome"\n'
    '        return execute active tab of front window javascript '
    '"(() => { const hs = Array.from(document.querySelectorAll(\'#search a h3\'))'
    ".map(h => h.closest('a')).filter(a => a && a.href && a.href.startsWith('http')); "
    "const t = hs[3]; if (!t) return ''; t.click(); return t.href; })()\"\n"
    "    end tell\n"
    "end run"
)

_CHROME_CLICK_GOOGLE_5_AS = (
    "on run argv\n"
    '    tell application "Google Chrome"\n'
    '        return execute active tab of front window javascript '
    '"(() => { const hs = Array.from(document.querySelectorAll(\'#search a h3\'))'
    ".map(h => h.closest('a')).filter(a => a && a.href && a.href.startsWith('http')); "
    "const t = hs[4]; if (!t) return ''; t.click(); return t.href; })()\"\n"
    "    end tell\n"
    "end run"
)

_CHROME_CLICK_YT_BY_INDEX: dict[int, str] = {
    1: _CHROME_CLICK_YT_1_AS,
    2: _CHROME_CLICK_YT_2_AS,
    3: _CHROME_CLICK_YT_3_AS,
    4: _CHROME_CLICK_YT_4_AS,
    5: _CHROME_CLICK_YT_5_AS,
}

_CHROME_CLICK_GOOGLE_BY_INDEX: dict[int, str] = {
    1: _CHROME_CLICK_GOOGLE_1_AS,
    2: _CHROME_CLICK_GOOGLE_2_AS,
    3: _CHROME_CLICK_GOOGLE_3_AS,
    4: _CHROME_CLICK_GOOGLE_4_AS,
    5: _CHROME_CLICK_GOOGLE_5_AS,
}

_VOLUME_GET_AS = (
    '((output volume of (get volume settings)) as text) & "," & '
    '((output muted of (get volume settings)) as text)'
)

_VOLUME_SET_AS = (
    "on run argv\n"
    "    set volVal to (item 1 of argv) as integer\n"
    '    set muteFlag to (item 2 of argv) is "true"\n'
    "    set volume output volume volVal\n"
    "    set volume output muted muteFlag\n"
    "end run"
)

_HIDE_APP_AS = (
    "on run argv\n"
    "    set appName to item 1 of argv\n"
    '    tell application "System Events"\n'
    "        set visible of process appName to false\n"
    "    end tell\n"
    "end run"
)

# Front app name + its front window title (System Settings pane verification).
_FRONT_WINDOW_AS = (
    'tell application "System Events"\n'
    "    set p to first application process whose frontmost is true\n"
    "    set t to \"\"\n"
    "    try\n"
    "        set t to name of front window of p\n"
    "    end try\n"
    "    return (name of p) & linefeed & t\n"
    "end tell"
)

_ALLOWED_OSASCRIPT_SOURCES: frozenset[str] = frozenset(
    {
        _CHROME_SCROLL_TOP_AS,
        _CHROME_SCROLL_BOTTOM_AS,
        _KEY_CMD_UP_AS,
        _KEY_CMD_DOWN_AS,
        _VOLUME_GET_AS,
        _VOLUME_SET_AS,
        _HIDE_APP_AS,
        _FRONT_WINDOW_AS,
        *_CHROME_CLICK_YT_BY_INDEX.values(),
        *_CHROME_CLICK_GOOGLE_BY_INDEX.values(),
        _chrome_profile.ACTIVATE_PID_AS,
    }
)

# ---------------------------------------------------------------------------
# Sanitization & Path Validation Helpers
# ---------------------------------------------------------------------------


def _sanitize_summary_piece(text: str, max_len: int = 64) -> str:
    """Clean control/bidi/prompt tags and quarantine prompt-injection phrases."""
    if not isinstance(text, str):
        return ""
    cleaned = strip_invisible_and_control(text)
    cleaned = _PROMPT_TAG_RE.sub(" ", cleaned)
    cleaned = _WHITESPACE_RE.sub(" ", cleaned).strip()
    if not cleaned:
        return ""
    if detect_prompt_injection(cleaned):
        return "[REDACTED]"
    cleaned = cleaned.replace('"', "'")
    if len(cleaned) > max_len:
        cleaned = cleaned[:max_len].rstrip()
    return cleaned


def _is_within_root(resolved_path: pathlib.Path, root: pathlib.Path) -> bool:
    try:
        resolved_root = root.expanduser().resolve()
    except OSError:
        return False
    try:
        return (
            resolved_path.is_relative_to(resolved_root)
            and os.path.commonpath([str(resolved_root), str(resolved_path)]) == str(resolved_root)
        )
    except ValueError:
        return False


def _default_user_and_temp_roots() -> tuple[pathlib.Path, ...]:
    roots: list[pathlib.Path] = []
    seen: set[str] = set()
    for candidate in (pathlib.Path.home(), pathlib.Path(tempfile.gettempdir())):
        try:
            resolved = candidate.expanduser().resolve()
        except OSError:
            resolved = candidate.expanduser()
        key = str(resolved)
        if key not in seen:
            seen.add(key)
            roots.append(resolved)
    return tuple(roots)


def _default_managed_roots(*, allow_applications: bool = True) -> tuple[pathlib.Path, ...]:
    candidates: list[pathlib.Path] = [
        pathlib.Path.home(),
        pathlib.Path(tempfile.gettempdir()),
    ]
    if allow_applications:
        candidates.append(pathlib.Path("/Applications"))
    roots: list[pathlib.Path] = []
    seen: set[str] = set()
    for candidate in candidates:
        try:
            resolved = candidate.expanduser().resolve()
        except OSError:
            resolved = candidate.expanduser()
        key = str(resolved)
        if key not in seen:
            seen.add(key)
            roots.append(resolved)
    return tuple(roots)


def _validate_raw_path_string(raw_str: str, label: str) -> pathlib.Path:
    if not isinstance(raw_str, str) or not raw_str.strip():
        raise ValueError(f"{label} must be a non-empty path")
    if "\x00" in raw_str or "\n" in raw_str or "\r" in raw_str:
        raise ValueError(f"{label} contains forbidden control or NUL characters")
    raw_path = pathlib.Path(raw_str)
    if ".." in raw_path.parts:
        raise ValueError(f"Path traversal ('..') rejected in {label}: {raw_str!r}")
    return raw_path


def validate_episodic_path(
    path: str | pathlib.Path | None = None,
    *,
    allowed_roots: Sequence[pathlib.Path] | None = None,
) -> pathlib.Path:
    """Validate and canonicalize the episodic context ledger JSON file path."""
    if path is None:
        env_raw = os.environ.get(EPISODIC_PATH_ENV, "").strip()
        raw_input: str | pathlib.Path = env_raw if env_raw else DEFAULT_EPISODIC_PATH
    else:
        raw_input = path

    raw_path = _validate_raw_path_string(os.fspath(raw_input), "Episodic path")
    resolved = raw_path.expanduser().resolve()
    if resolved.exists() and resolved.is_dir():
        raise ValueError(f"Episodic path must be a file, not a directory: {resolved}")

    roots = tuple(allowed_roots) if allowed_roots is not None else _default_user_and_temp_roots()
    if not any(_is_within_root(resolved, root) for root in roots):
        raise ValueError(f"Episodic path outside allowed roots: {resolved}")
    return resolved


def _validate_trash_dir(
    trash_dir: str | pathlib.Path | None = None,
    *,
    allowed_roots: Sequence[pathlib.Path] | None = None,
) -> pathlib.Path:
    raw_input: str | pathlib.Path = (
        pathlib.Path.home() / ".Trash" if trash_dir is None else trash_dir
    )
    raw_path = _validate_raw_path_string(os.fspath(raw_input), "Trash directory")
    expanded = raw_path.expanduser()
    if expanded.is_symlink():
        raise ValueError(f"Refusing symlinked Trash directory: {expanded}")
    resolved = expanded.resolve()
    roots = tuple(allowed_roots) if allowed_roots is not None else _default_user_and_temp_roots()
    if not any(_is_within_root(resolved, root) for root in roots):
        raise ValueError(f"Trash directory outside allowed roots: {resolved}")
    return resolved


def _protected_root_dirs() -> frozenset[pathlib.Path]:
    home = pathlib.Path.home().resolve()
    protected: list[pathlib.Path] = [
        pathlib.Path("/"),
        home,
        home / "Desktop",
        home / "Documents",
        home / "Downloads",
        home / "Pictures",
        home / "Movies",
        home / "Music",
        home / "Library",
        home / ".Trash",
        pathlib.Path("/Applications"),
    ]
    out: set[pathlib.Path] = set()
    for p in protected:
        try:
            out.add(p.resolve())
        except OSError:
            out.add(p)
    return frozenset(out)


def _validate_managed_path(
    path: str | pathlib.Path,
    *,
    allowed_roots: Sequence[pathlib.Path] | None = None,
    allow_applications: bool = True,
    must_exist: bool = True,
    forbid_protected_roots: bool = False,
) -> pathlib.Path:
    """Validate a file, directory, or `.app` bundle path strictly inside allowed roots."""
    raw_path = _validate_raw_path_string(os.fspath(path), "Target path")
    expanded = raw_path.expanduser()

    if must_exist and not expanded.exists() and not expanded.is_symlink():
        raise ValueError(f"Target path does not exist: {expanded}")

    try:
        resolved = expanded.resolve(strict=must_exist)
    except OSError as exc:
        raise ValueError(f"Cannot resolve target path: {expanded}") from exc

    roots = (
        tuple(allowed_roots)
        if allowed_roots is not None
        else _default_managed_roots(allow_applications=allow_applications)
    )
    if not any(_is_within_root(resolved, root) for root in roots):
        raise ValueError(f"Target path escapes allowed roots: {resolved}")

    # Also check parent of unfollowed symlink stays inside allowed roots
    if expanded.is_symlink():
        parent_resolved = expanded.parent.resolve()
        if not any(_is_within_root(parent_resolved, root) for root in roots):
            raise ValueError(f"Symlink parent escapes allowed roots: {expanded}")

    if forbid_protected_roots and resolved in _protected_root_dirs():
        raise ValueError(f"Refusing operation on protected directory: {resolved}")

    return resolved


# ---------------------------------------------------------------------------
# Subprocess Execution Helpers (Zero Shell, Static Binaries)
# ---------------------------------------------------------------------------


def _invoke_runner(
    runner: CommandRunner,
    argv: tuple[str, ...],
    timeout: float,
) -> SubprocessResult:
    try:
        sig = inspect.signature(runner)
        positional = [
            p
            for p in sig.parameters.values()
            if p.kind
            in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        ]
        has_varargs = any(
            p.kind == inspect.Parameter.VAR_POSITIONAL for p in sig.parameters.values()
        )
        has_timeout_kw = "timeout" in sig.parameters or any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
        )
        if has_varargs or len(positional) >= 2:
            res = runner(argv, timeout)
        elif has_timeout_kw:
            res = runner(argv, timeout=timeout)
        else:
            res = runner(argv)
    except (TypeError, ValueError):
        res = runner(argv)

    if isinstance(res, subprocess.CompletedProcess):
        return (int(res.returncode), str(res.stdout or "").strip(), str(res.stderr or "").strip())
    if hasattr(res, "returncode") and hasattr(res, "stdout") and hasattr(res, "stderr"):
        return (
            int(res.returncode),
            str(res.stdout or "").strip(),
            str(res.stderr or "").strip(),
        )
    rc, out, err = res
    return (int(rc), str(out or "").strip(), str(err or "").strip())


_ALLOWED_STATIC_BINARIES: frozenset[str] = frozenset(
    {
        "/usr/bin/lsappinfo",
        "/usr/bin/open",
        "/usr/bin/osascript",
        "/usr/bin/pbcopy",
        "/usr/bin/pbpaste",
        "/usr/sbin/screencapture",
    }
)
_LSAPPINFO_ASN_RE = re.compile(r"^ASN:0x[0-9A-Fa-f]+-0x[0-9A-Fa-f]+:?$")
_LSAPPINFO_DISPLAY_NAME_RE = re.compile(r'"(?:LSDisplayName|name)"\s*=\s*"([^"]+)"')
_LSAPPINFO_VISIBLE_ENTRY_RE = re.compile(r'ASN:0x[0-9A-Fa-f]+-0x[0-9A-Fa-f]+-"([^"]+)"')


def _run_cmd(
    argv: tuple[str, ...],
    *,
    runner: CommandRunner | None = None,
    timeout: float = DEFAULT_SUBPROCESS_TIMEOUT_SEC,
) -> SubprocessResult:
    if not argv or not argv[0].startswith("/"):
        raise ValueError(f"Subprocess binary must be an absolute path: {argv!r}")
    if argv[0] not in _ALLOWED_STATIC_BINARIES:
        raise ValueError(f"Subprocess binary not in static allowlist: {argv[0]!r}")
    if _chrome_profile.is_open_a_chrome(argv):
        return _run_chrome_open(argv, runner=runner, timeout=timeout)
    if runner is not None:
        return _invoke_runner(runner, argv, timeout)
    try:
        binary = argv[0]
        if binary == "/usr/bin/osascript" and len(argv) == 3 and argv[1] == "-e":
            if argv[2] not in _ALLOWED_OSASCRIPT_SOURCES:
                raise ValueError("Refused non-allowlisted AppleScript source")
            proc = subprocess.run(
                ["/usr/bin/osascript", "-e", argv[2]],
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        elif (
            binary == "/usr/bin/osascript"
            and len(argv) in {5, 6}
            and argv[1] == "-e"
            and argv[3] == "--"
        ):
            if argv[2] not in _ALLOWED_OSASCRIPT_SOURCES:
                raise ValueError("Refused non-allowlisted AppleScript source")
            script_args = list(argv[4:])
            for sarg in script_args:
                if "\x00" in sarg or "\n" in sarg or "\r" in sarg:
                    raise ValueError("Refused control characters in AppleScript argv")
            proc = subprocess.run(
                ["/usr/bin/osascript", "-e", argv[2], "--", *script_args],
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        elif binary == "/usr/sbin/screencapture" and len(argv) == 3 and argv[1] == "-x":
            proc = subprocess.run(
                ["/usr/sbin/screencapture", "-x", argv[2]],
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        elif binary == "/usr/bin/open" and _chrome_profile.is_profile_open_argv(argv):
            proc = subprocess.run(list(argv), capture_output=True, text=True, timeout=timeout, check=False)
        elif binary == "/usr/bin/open" and len(argv) == 3 and argv[1] == "--":
            proc = subprocess.run(
                ["/usr/bin/open", "--", argv[2]],
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        elif binary == "/usr/bin/open" and len(argv) == 3 and argv[1] == "-a":
            proc = subprocess.run(
                ["/usr/bin/open", "-a", argv[2]],
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        elif binary == "/usr/bin/open" and len(argv) == 5 and argv[1] == "-a" and argv[3] == "--":
            proc = subprocess.run(
                ["/usr/bin/open", "-a", argv[2], "--", argv[4]],
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        elif binary == "/usr/bin/lsappinfo" and argv == ("/usr/bin/lsappinfo", "front"):
            proc = subprocess.run(
                ["/usr/bin/lsappinfo", "front"],
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        elif binary == "/usr/bin/lsappinfo" and argv == ("/usr/bin/lsappinfo", "visibleProcessList"):
            proc = subprocess.run(
                ["/usr/bin/lsappinfo", "visibleProcessList"],
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        elif (
            binary == "/usr/bin/lsappinfo"
            and len(argv) == 5
            and argv[1] == "info"
            and argv[2] == "-only"
            and argv[3] == "name"
            and _LSAPPINFO_ASN_RE.fullmatch(argv[4])
        ):
            proc = subprocess.run(
                ["/usr/bin/lsappinfo", "info", "-only", "name", argv[4]],
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        else:
            raise ValueError(f"Unsupported static command shape: {argv!r}")
        return (
            int(proc.returncode),
            str(proc.stdout or "").strip(),
            str(proc.stderr or "").strip(),
        )
    except subprocess.TimeoutExpired:
        return (124, "", f"Command timed out: {argv[0]}")
    except OSError as exc:
        return (1, "", str(exc))


def _run_chrome_open(
    argv: tuple[str, ...],
    *,
    runner: CommandRunner | None,
    timeout: float,
) -> SubprocessResult:
    """`open -a "Google Chrome" [-- url]`: the MAIN Chrome by pid, or the personal-profile launcher (never Default,
    never a --user-data-dir Chrome). A running main Chrome with a window gets no extra window."""
    step = _chrome_profile.plan_chrome_open(argv, _chrome_profile.read_ps())
    rc, out, err = _run_cmd(step, runner=runner, timeout=timeout)
    if step[0] != "/usr/bin/osascript":
        return rc, out, err
    if rc == 0 and out.strip() not in {"", "0"}:
        return 0, "Activated Google Chrome", ""
    return _run_cmd(_chrome_profile.open_argv(None), runner=runner, timeout=timeout)


def _run_clipboard_cmd(
    argv: tuple[str, ...],
    *,
    input_bytes: bytes | None = None,
    runner: CommandRunner | None = None,
    timeout: float = 1.5,
) -> tuple[int, bytes, str]:
    """Run static `/usr/bin/pbpaste` or `/usr/bin/pbcopy` without shell or secret logging."""
    if argv not in {("/usr/bin/pbpaste",), ("/usr/bin/pbcopy",)}:
        raise ValueError(f"Unsupported clipboard command: {argv!r}")
    if runner is not None:
        try:
            sig = inspect.signature(runner)
            has_kwargs = any(
                p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
            )
            kwargs: dict[str, Any] = {}
            if input_bytes is not None and ("input" in sig.parameters or has_kwargs):
                kwargs["input"] = input_bytes
            if "timeout" in sig.parameters or has_kwargs:
                kwargs["timeout"] = timeout
            res = runner(argv, **kwargs)
        except (TypeError, ValueError):
            res = runner(argv)

        if isinstance(res, subprocess.CompletedProcess):
            raw_out = res.stdout
            out_b = raw_out if isinstance(raw_out, bytes) else str(raw_out or "").encode("utf-8")
            raw_err = res.stderr
            err_s = raw_err.decode("utf-8", "ignore") if isinstance(raw_err, bytes) else str(raw_err or "")
            return (int(res.returncode), out_b, err_s.strip())
        if hasattr(res, "returncode") and hasattr(res, "stdout") and hasattr(res, "stderr"):
            raw_out = res.stdout
            out_b = raw_out if isinstance(raw_out, bytes) else str(raw_out or "").encode("utf-8")
            raw_err = res.stderr
            err_s = raw_err.decode("utf-8", "ignore") if isinstance(raw_err, bytes) else str(raw_err or "")
            return (int(res.returncode), out_b, err_s.strip())
        rc, out_v, err_v = res
        out_b = out_v if isinstance(out_v, bytes) else str(out_v or "").encode("utf-8")
        err_s = err_v.decode("utf-8", "ignore") if isinstance(err_v, bytes) else str(err_v or "")
        return (int(rc), out_b, err_s.strip())

    try:
        if argv == ("/usr/bin/pbpaste",):
            proc = subprocess.run(
                ["/usr/bin/pbpaste"],
                capture_output=True,
                timeout=timeout,
                check=False,
            )
        else:
            proc = subprocess.run(
                ["/usr/bin/pbcopy"],
                input=input_bytes if input_bytes is not None else b"",
                capture_output=True,
                timeout=timeout,
                check=False,
            )
        return (
            int(proc.returncode),
            bytes(proc.stdout or b""),
            (proc.stderr or b"").decode("utf-8", "ignore").strip(),
        )
    except subprocess.TimeoutExpired:
        return (124, b"", f"Command timed out: {argv[0]}")
    except OSError as exc:
        return (1, b"", str(exc))


def _run_static_osascript(
    script: str,
    *args: str,
    runner: CommandRunner | None = None,
    timeout: float = DEFAULT_SUBPROCESS_TIMEOUT_SEC,
) -> SubprocessResult:
    if script not in _ALLOWED_OSASCRIPT_SOURCES:
        raise ValueError("Refused non-allowlisted AppleScript source")
    if _chrome_profile.CHROME_TELL in script and _chrome_profile.has_multiple_chromes(_chrome_profile.read_ps()):
        # Main + temp Chromes: an Apple Event by name may land in the wrong one; no action beats a wrong one.
        return (1, "", "More than one Chrome is running")
    if args:
        for arg in args:
            if "\x00" in arg or "\n" in arg or "\r" in arg:
                raise ValueError("Refused control characters in AppleScript argv")
        return _run_cmd(
            ("/usr/bin/osascript", "-e", script, "--", *args),
            runner=runner,
            timeout=timeout,
        )
    return _run_cmd(("/usr/bin/osascript", "-e", script), runner=runner, timeout=timeout)


# ---------------------------------------------------------------------------
# 1. EpisodicContext & TrashItem
# ---------------------------------------------------------------------------


def _norm_filename(name: str) -> str:
    """Normalize a filename with Unicode NFC + casefold for macOS NFD/NFC parity."""
    return unicodedata.normalize("NFC", strip_invisible_and_control(str(name or ""))).strip().casefold()


def _norm_path_key(path: str | pathlib.Path) -> str:
    """Canonical NFC string key for exact Trash path lookup across macOS NFD/NFC."""
    raw = str(path or "").strip()
    if not raw:
        return ""
    return unicodedata.normalize("NFC", raw)


@dataclass(frozen=True)
class TrashItem:
    """Structured metadata for an item currently sitting in `~/.Trash`."""

    name: str
    trash_path: str
    is_app: bool
    mtime: float
    ctime: float
    original_path_hint: str = ""
    inode: int | None = None


class EpisodicContext:
    """Thread-safe persistent episodic ledger for Bip's recent desktop actions."""

    def __init__(
        self,
        path: str | pathlib.Path | None = None,
        *,
        allowed_roots: Sequence[pathlib.Path] | None = None,
        clock_fn: Callable[[], float] | None = None,
    ) -> None:
        self._path = validate_episodic_path(path, allowed_roots=allowed_roots)
        self._clock = clock_fn or time.time
        self._lock = threading.RLock()
        self._data: dict[str, Any] = self._empty_state()
        self._load()

    @staticmethod
    def _empty_state() -> dict[str, Any]:
        return {
            "version": SCHEMA_VERSION,
            "deleted_files": [],
            "closed_apps": [],
            "created_files": [],
            "searches": [],
            "closed_tabs": [],
            "undo_stack": [],
            "recent_actions": [],
            "running_apps_snapshot": [],
            "last_scroll_direction": "down",
            "last_scroll_region": "main",
            "pending_trash_choices": [],
            "pending_trash_choices_ts": 0.0,
        }

    @property
    def path(self) -> pathlib.Path:
        return self._path

    def now(self) -> float:
        """Return current ledger clock timestamp in epoch seconds."""
        return float(self._clock())

    def _now(self) -> float:
        return self.now()

    def _load(self) -> None:
        with self._lock:
            if not self._path.exists():
                self._data = self._empty_state()
                return
            if self._path.is_symlink():
                self._data = self._empty_state()
                return
            try:
                raw = self._path.read_text(encoding="utf-8")
                parsed = json.loads(raw)
            except (OSError, json.JSONDecodeError):
                self._data = self._empty_state()
                return
            if not isinstance(parsed, dict):
                self._data = self._empty_state()
                return

            state = self._empty_state()
            for list_key in (
                "deleted_files",
                "closed_apps",
                "created_files",
                "searches",
                "closed_tabs",
                "undo_stack",
                "recent_actions",
                "pending_trash_choices",
            ):
                val = parsed.get(list_key)
                if isinstance(val, list):
                    state[list_key] = [item for item in val if isinstance(item, dict)]
            snap = parsed.get("running_apps_snapshot")
            if isinstance(snap, list):
                state["running_apps_snapshot"] = [str(s) for s in snap if isinstance(s, str)]
            last_dir = parsed.get("last_scroll_direction")
            if isinstance(last_dir, str) and last_dir in {"up", "down", "left", "right"}:
                state["last_scroll_direction"] = last_dir
            last_reg = parsed.get("last_scroll_region")
            if isinstance(last_reg, str) and last_reg in {"main", "sidebar", "left", "right"}:
                state["last_scroll_region"] = last_reg
            ptc_ts = parsed.get("pending_trash_choices_ts")
            if isinstance(ptc_ts, (int, float)) and not isinstance(ptc_ts, bool):
                state["pending_trash_choices_ts"] = float(ptc_ts)
            self._data = state

    def _save(self) -> None:
        with self._lock:
            parent = self._path.parent
            if parent.is_symlink():
                raise ValueError(f"Refusing symlinked episodic directory: {parent}")
            parent.mkdir(parents=True, exist_ok=True)
            os.chmod(parent, 0o700)  # nosemgrep: python.lang.security.audit.insecure-file-permissions.insecure-file-permissions - 0o700 owner-only private dir
            if self._path.is_symlink():
                raise ValueError(f"Refusing symlinked episodic ledger: {self._path}")

            encoded = (json.dumps(self._data, indent=2, sort_keys=True) + "\n").encode("utf-8")
            fd, tmp_name = tempfile.mkstemp(prefix=".bip-episodic-", dir=str(parent))
            tmp_path = pathlib.Path(tmp_name)
            try:
                os.chmod(tmp_path, 0o600)
                with os.fdopen(fd, "wb") as handle:
                    handle.write(encoded)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.chmod(tmp_path, 0o600)
                os.replace(tmp_path, self._path)
                os.chmod(self._path, 0o600)
            except Exception:
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass
                raise

    # --- Properties ---

    @property
    def deleted_files(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(item) for item in self._data["deleted_files"]]

    @property
    def closed_apps(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(item) for item in self._data["closed_apps"]]

    @property
    def created_files(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(item) for item in self._data["created_files"]]

    @property
    def searches(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(item) for item in self._data["searches"]]

    @property
    def last_search(self) -> dict[str, Any] | None:
        with self._lock:
            items = self._data["searches"]
            return dict(items[-1]) if items else None

    @property
    def closed_tabs(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(item) for item in self._data["closed_tabs"]]

    @property
    def undo_stack(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(item) for item in self._data["undo_stack"]]

    @property
    def recent_actions(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(item) for item in self._data["recent_actions"]]

    @property
    def last_scroll_direction(self) -> str:
        with self._lock:
            return str(self._data.get("last_scroll_direction", "down"))

    @property
    def last_scroll_region(self) -> str:
        with self._lock:
            return str(self._data.get("last_scroll_region", "main"))

    @property
    def pending_trash_choices(self) -> list[dict[str, Any]]:
        return self.get_active_pending_trash_choices()

    def get_active_pending_trash_choices(
        self,
        max_age_sec: float = PENDING_TRASH_CHOICES_TTL_SEC,
    ) -> list[dict[str, Any]]:
        with self._lock:
            choices = self._data.get("pending_trash_choices") or []
            if not choices:
                return []
            ts = float(self._data.get("pending_trash_choices_ts", 0.0) or 0.0)
            if ts > 0.0 and (self._now() - ts) > float(max_age_sec):
                return []
            return [dict(item) for item in choices]

    def set_pending_trash_choices(self, choices: Sequence[Mapping[str, Any]]) -> None:
        with self._lock:
            self._data["pending_trash_choices"] = [dict(item) for item in choices]
            self._data["pending_trash_choices_ts"] = self._now() if choices else 0.0
            self._save()

    def clear_pending_trash_choices(self) -> None:
        with self._lock:
            if (
                self._data.get("pending_trash_choices")
                or float(self._data.get("pending_trash_choices_ts", 0.0) or 0.0) != 0.0
            ):
                self._data["pending_trash_choices"] = []
                self._data["pending_trash_choices_ts"] = 0.0
                self._save()

    # --- Recording Methods ---

    def record_deleted_file(
        self,
        original_path: str | pathlib.Path,
        trash_path: str | pathlib.Path,
        source: str = "bip",
        *,
        inode: int | None = None,
    ) -> dict[str, Any]:
        """Record a deleted/trashed file with its exact original path, Trash path, and inode."""
        orig_str = str(original_path)
        trash_str = str(trash_path)
        name = pathlib.Path(orig_str).name or pathlib.Path(trash_str).name
        resolved_inode: int | None = int(inode) if inode is not None else None
        if resolved_inode is None:
            try:
                resolved_inode = int(os.lstat(trash_str).st_ino)
            except OSError:
                resolved_inode = None
        entry: dict[str, Any] = {
            "original_path": orig_str,
            "trash_path": trash_str,
            "name": name,
            "inode": resolved_inode,
            "is_app": name.lower().endswith(".app"),
            "source": str(source or "bip"),
            "ts": self._now(),
        }
        with self._lock:
            items = self._data["deleted_files"]
            items.append(entry)
            if len(items) > MAX_DELETED_FILES:
                del items[:-MAX_DELETED_FILES]
            self._save()
        return dict(entry)

    def record_closed_app(
        self,
        app_name: str,
        app_path: str = "",
        trash_path: str = "",
        was_trashed: bool = False,
        source: str = "bip",
    ) -> dict[str, Any]:
        """Record a quit, closed, or trashed macOS application."""
        clean_name = strip_invisible_and_control(str(app_name or "")).strip()
        if clean_name.lower().endswith(".app"):
            clean_name = clean_name[:-4]
        entry: dict[str, Any] = {
            "app_name": clean_name,
            "app_path": str(app_path or ""),
            "trash_path": str(trash_path or ""),
            "was_trashed": bool(was_trashed),
            "source": str(source or "bip"),
            "ts": self._now(),
        }
        with self._lock:
            items = self._data["closed_apps"]
            items.append(entry)
            if len(items) > MAX_CLOSED_APPS:
                del items[:-MAX_CLOSED_APPS]
            self._save()
        return dict(entry)

    def sync_running_apps(self, running_app_names: Sequence[str]) -> list[str]:
        """Diff running apps against previous snapshot; record manually closed apps."""
        normalized_current: dict[str, str] = {}
        for raw in running_app_names:
            clean = strip_invisible_and_control(str(raw or "")).strip()
            if not clean:
                continue
            low = clean.lower()
            if low in _IGNORED_RUNNING_APPS:
                continue
            normalized_current[low] = clean

        newly_closed: list[str] = []
        with self._lock:
            prev_list: list[str] = list(self._data.get("running_apps_snapshot", []))
            if prev_list:
                for prev_name in prev_list:
                    prev_low = prev_name.lower()
                    if prev_low in _IGNORED_RUNNING_APPS:
                        continue
                    if prev_low not in normalized_current:
                        newly_closed.append(prev_name)
                        self._data["closed_apps"].append(
                            {
                                "app_name": prev_name,
                                "app_path": "",
                                "trash_path": "",
                                "was_trashed": False,
                                "source": "user",
                                "ts": self._now(),
                            }
                        )
                if len(self._data["closed_apps"]) > MAX_CLOSED_APPS:
                    del self._data["closed_apps"][:-MAX_CLOSED_APPS]

            self._data["running_apps_snapshot"] = sorted(normalized_current.values())
            self._save()
        return newly_closed

    def record_created_file(
        self,
        path: str | pathlib.Path,
        kind: str = "file",
    ) -> dict[str, Any]:
        """Record a newly created file (screenshot, note, photo, document)."""
        path_str = str(path)
        entry: dict[str, Any] = {
            "path": path_str,
            "name": pathlib.Path(path_str).name,
            "kind": str(kind or "file"),
            "ts": self._now(),
        }
        with self._lock:
            items = self._data["created_files"]
            items.append(entry)
            if len(items) > MAX_CREATED_FILES:
                del items[:-MAX_CREATED_FILES]
            self._save()
        return dict(entry)

    def record_search(
        self,
        site: str,
        query: str,
        url: str = "",
    ) -> dict[str, Any]:
        """Record a recent web search (e.g. YouTube or Google)."""
        entry: dict[str, Any] = {
            "site": strip_invisible_and_control(str(site or "")).strip().lower(),
            "query": strip_invisible_and_control(str(query or "")).strip(),
            "url": strip_invisible_and_control(str(url or "")).strip(),
            "ts": self._now(),
        }
        with self._lock:
            items = self._data["searches"]
            items.append(entry)
            if len(items) > MAX_SEARCHES:
                del items[:-MAX_SEARCHES]
            self._save()
        return dict(entry)

    def record_closed_tab(
        self,
        url: str = "",
        title: str = "",
        browser: str = "Google Chrome",
    ) -> dict[str, Any]:
        """Record a closed browser tab."""
        entry: dict[str, Any] = {
            "url": strip_invisible_and_control(str(url or "")).strip(),
            "title": strip_invisible_and_control(str(title or "")).strip(),
            "browser": strip_invisible_and_control(str(browser or "Google Chrome")).strip(),
            "ts": self._now(),
        }
        with self._lock:
            items = self._data["closed_tabs"]
            items.append(entry)
            if len(items) > MAX_CLOSED_TABS:
                del items[:-MAX_CLOSED_TABS]
            self._save()
        return dict(entry)

    def record_action(
        self,
        kind: str,
        summary: str,
        undo_payload: Mapping[str, Any] | None = None,
        *,
        push_undo: bool = True,
    ) -> dict[str, Any]:
        """Push an action onto the bounded 25-entry undo stack and recent log."""
        entry: dict[str, Any] = {
            "kind": str(kind or "action"),
            "summary": strip_invisible_and_control(str(summary or "")).strip(),
            "undo_payload": dict(undo_payload) if undo_payload else {},
            "ts": self._now(),
        }
        with self._lock:
            if push_undo:
                stack = self._data["undo_stack"]
                stack.append(entry)
                if len(stack) > MAX_UNDO_STACK:
                    del stack[:-MAX_UNDO_STACK]

            recent = self._data["recent_actions"]
            recent.append(dict(entry))
            if len(recent) > MAX_RECENT_ACTIONS:
                del recent[:-MAX_RECENT_ACTIONS]
            self._save()
        return dict(entry)

    def record_scroll_state(self, direction: str, region: str) -> None:
        with self._lock:
            if direction in {"up", "down", "left", "right"}:
                self._data["last_scroll_direction"] = direction
            if region in {"main", "sidebar", "left", "right"}:
                self._data["last_scroll_region"] = region
            self._save()

    def peek_undo(self) -> dict[str, Any] | None:
        """Return the most recent undoable action without popping it, or `None` if empty."""
        with self._lock:
            stack = self._data["undo_stack"]
            if not stack:
                return None
            return dict(stack[-1])

    def pop_undo(self) -> dict[str, Any] | None:
        """Pop and return the most recent undoable action, or `None` if empty."""
        with self._lock:
            stack = self._data["undo_stack"]
            if not stack:
                return None
            item = stack.pop()
            self._save()
            return dict(item)

    def mark_trash_restored(self, trash_path: str | pathlib.Path) -> None:
        """Remove the exact restored entry from `deleted_files` and mark `closed_apps` restored."""
        target_str = str(trash_path)
        target_keys = {target_str, _norm_path_key(target_str)}
        try:
            target_resolved = str(pathlib.Path(target_str).resolve())
            target_keys.add(target_resolved)
            target_keys.add(_norm_path_key(target_resolved))
        except OSError:
            pass
        with self._lock:
            changed = False
            kept_deleted: list[dict[str, Any]] = []
            for item in self._data["deleted_files"]:
                tp = str(item.get("trash_path", ""))
                tp_keys = {tp, _norm_path_key(tp)}
                try:
                    tp_res = str(pathlib.Path(tp).resolve())
                    tp_keys.add(tp_res)
                    tp_keys.add(_norm_path_key(tp_res))
                except OSError:
                    pass
                if tp and (target_keys & tp_keys):
                    changed = True
                    continue
                kept_deleted.append(item)
            if changed:
                self._data["deleted_files"] = kept_deleted

            for item in self._data["closed_apps"]:
                tp = str(item.get("trash_path", ""))
                tp_keys = {tp, _norm_path_key(tp)}
                try:
                    tp_res = str(pathlib.Path(tp).resolve())
                    tp_keys.add(tp_res)
                    tp_keys.add(_norm_path_key(tp_res))
                except OSError:
                    pass
                if tp and (target_keys & tp_keys):
                    item["restored"] = True
                    changed = True
            if changed:
                self._save()

    def has_recent_search(
        self,
        site_or_max_age: str | float | None = None,
        *,
        site: str | None = None,
        max_age_sec: float = RECENT_SEARCH_TTL_SEC,
    ) -> bool:
        """Check whether a recent web search exists (optionally filtered by site)."""
        target_site: str | None = site.strip().lower() if isinstance(site, str) and site.strip() else None
        effective_max_age = float(max_age_sec)
        if isinstance(site_or_max_age, (int, float)) and not isinstance(site_or_max_age, bool):
            effective_max_age = float(site_or_max_age)
        elif isinstance(site_or_max_age, str) and site_or_max_age.strip():
            target_site = site_or_max_age.strip().lower()

        now = self._now()
        if target_site is None:
            latest = self.last_search
            if not latest:
                return False
            ts = float(latest.get("ts", 0.0) or 0.0)
            return (now - ts) <= effective_max_age

        with self._lock:
            for item in reversed(self._data["searches"]):
                if str(item.get("site", "")).strip().lower() == target_site:
                    ts = float(item.get("ts", 0.0) or 0.0)
                    return (now - ts) <= effective_max_age
        return False

    # --- Trash Inspection ---

    def inspect_trash(
        self,
        trash_dir: str | pathlib.Path | None = None,
        *,
        only_apps: bool = False,
        only_files: bool = False,
        allowed_roots: Sequence[pathlib.Path] | None = None,
    ) -> list[TrashItem]:
        """Scan `~/.Trash` newest-first, skipping dotfiles and joining ledger hints."""
        resolved_trash = _validate_trash_dir(trash_dir, allowed_roots=allowed_roots)
        if not resolved_trash.exists() or not resolved_trash.is_dir():
            return []

        # Build lookup maps from ledger (newest entry wins; exact trash_path NFC-normalized)
        hint_by_trash_path: dict[str, str] = {}
        order_by_trash_path: dict[str, int] = {}
        hint_by_name: dict[str, str] = {}
        with self._lock:
            for idx, rec in enumerate(self._data["deleted_files"], start=1):
                if rec.get("restored"):
                    continue
                orig = str(rec.get("original_path") or "").strip()
                tp = str(rec.get("trash_path") or "").strip()
                nm = str(rec.get("name") or "").strip()
                if tp:
                    tp_variants = {tp, _norm_path_key(tp)}
                    try:
                        tp_res = str(pathlib.Path(tp).resolve())
                        tp_variants.add(tp_res)
                        tp_variants.add(_norm_path_key(tp_res))
                    except OSError:
                        pass
                    for variant in tp_variants:
                        order_by_trash_path[variant] = idx
                        if orig:
                            hint_by_trash_path[variant] = orig
                if orig and nm:
                    hint_by_name[_norm_filename(nm)] = orig
            for rec in self._data["closed_apps"]:
                if not rec.get("was_trashed") or rec.get("restored"):
                    continue
                orig = str(rec.get("app_path") or "").strip()
                tp = str(rec.get("trash_path") or "").strip()
                app_name = str(rec.get("app_name") or "").strip()
                if orig and tp:
                    tp_variants = {tp, _norm_path_key(tp)}
                    try:
                        tp_res = str(pathlib.Path(tp).resolve())
                        tp_variants.add(tp_res)
                        tp_variants.add(_norm_path_key(tp_res))
                    except OSError:
                        pass
                    for variant in tp_variants:
                        hint_by_trash_path[variant] = orig
                if orig and app_name:
                    hint_by_name[_norm_filename(f"{app_name}.app")] = orig

        items: list[tuple[TrashItem, int]] = []
        seen = 0
        try:
            with os.scandir(resolved_trash) as it:
                for entry in it:
                    seen += 1
                    if seen > MAX_TRASH_SCAN_ENTRIES:
                        break
                    name = unicodedata.normalize("NFC", entry.name)
                    if name.startswith(".") or name == ".DS_Store":
                        continue
                    is_app = name.lower().endswith(".app")
                    if only_apps and not is_app:
                        continue
                    if only_files and is_app:
                        continue
                    try:
                        st = entry.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    entry_path = str(pathlib.Path(entry.path))
                    entry_nfc = _norm_path_key(entry_path)
                    hint = (
                        hint_by_trash_path.get(entry_path)
                        or hint_by_trash_path.get(entry_nfc)
                        or hint_by_name.get(_norm_filename(name), "")
                    )
                    ledger_order = order_by_trash_path.get(
                        entry_path,
                        order_by_trash_path.get(entry_nfc, 0),
                    )
                    items.append(
                        (
                            TrashItem(
                                name=name,
                                trash_path=entry_path,
                                is_app=is_app,
                                mtime=float(st.st_mtime),
                                ctime=float(st.st_ctime),
                                original_path_hint=hint,
                                inode=int(st.st_ino),
                            ),
                            ledger_order,
                        )
                    )
        except OSError:
            return []

        # Sort newest-first: group ctime into 2s buckets so real Trash moves (updated ctime)
        # outrank older moves, while mtime / ledger order break ties deterministically.
        items.sort(
            key=lambda pair: (
                int(pair[0].ctime // 2),
                pair[0].mtime,
                pair[0].ctime,
                pair[1],
                pair[0].name,
            ),
            reverse=True,
        )
        return [pair[0] for pair in items]

    # --- Context Summary ---

    def build_compact_summary(self, max_chars: int = 160) -> str:
        """Build a compact, prompt-injection-safe summary for `[context]` injection."""
        budget = max(0, int(max_chars))
        if budget == 0:
            return ""

        parts: list[str] = []
        with self._lock:
            if self._data["searches"]:
                s = self._data["searches"][-1]
                site = _sanitize_summary_piece(str(s.get("site", "")), max_len=16)
                query = _sanitize_summary_piece(str(s.get("query", "")), max_len=36)
                if site and query:
                    parts.append(f"search={site}:'{query}'")
            if self._data["deleted_files"]:
                d = self._data["deleted_files"][-1]
                if not d.get("restored"):
                    nm = _sanitize_summary_piece(str(d.get("name", "")), max_len=32)
                    if nm:
                        parts.append(f"trashed='{nm}'")
            if self._data["closed_apps"]:
                c = self._data["closed_apps"][-1]
                nm = _sanitize_summary_piece(str(c.get("app_name", "")), max_len=28)
                if nm:
                    tag = "trashed_app" if c.get("was_trashed") else "closed_app"
                    parts.append(f"{tag}='{nm}'")
            if self._data["created_files"]:
                f = self._data["created_files"][-1]
                nm = _sanitize_summary_piece(str(f.get("name", "")), max_len=32)
                if nm:
                    parts.append(f"created='{nm}'")
            if self._data["closed_tabs"]:
                t = self._data["closed_tabs"][-1]
                lbl = _sanitize_summary_piece(
                    str(t.get("title") or t.get("url") or ""),
                    max_len=28,
                )
                if lbl:
                    parts.append(f"closed_tab='{lbl}'")

        if not parts:
            return ""

        out_parts: list[str] = []
        total = 0
        for piece in parts:
            sep = 2 if out_parts else 0
            if total + sep + len(piece) <= budget:
                out_parts.append(piece)
                total += sep + len(piece)
            elif not out_parts:
                return piece[:budget].rstrip()
        return "; ".join(out_parts)


# ---------------------------------------------------------------------------
# 2. Safe macOS Trash & App Recovery Helpers
# ---------------------------------------------------------------------------


def _unique_destination(dest_dir: pathlib.Path, filename: str, *, label: str = "") -> pathlib.Path:
    """Return a collision-safe destination path inside `dest_dir`."""
    candidate = dest_dir / filename
    if not candidate.exists() and not candidate.is_symlink():
        return candidate

    p = pathlib.Path(filename)
    stem = p.stem
    suffix = p.suffix
    if label:
        first = dest_dir / f"{stem} ({label}){suffix}"
        if not first.exists() and not first.is_symlink():
            return first

    for idx in range(2, 1000):
        tag = f"{label} {idx}" if label else str(idx)
        alt = dest_dir / f"{stem} ({tag}){suffix}"
        if not alt.exists() and not alt.is_symlink():
            return alt

    stamp = int(time.time() * 1000)
    return dest_dir / f"{stem} ({stamp}){suffix}"


def move_to_trash(
    path: str | pathlib.Path,
    episodic: EpisodicContext,
    *,
    trash_dir: str | pathlib.Path | None = None,
    allowed_roots: Sequence[pathlib.Path] | None = None,
) -> dict[str, Any]:
    """Move a validated file/directory/`.app` under `$HOME` or `/Applications` into `~/.Trash`.

    Callers MUST obtain explicit user confirmation (e.g. Crimson Lock) before invoking
    this function. Never runs `rm -rf` or any shell command.
    """
    src = _validate_managed_path(
        path,
        allowed_roots=allowed_roots,
        allow_applications=True,
        must_exist=True,
        forbid_protected_roots=True,
    )
    resolved_trash = _validate_trash_dir(trash_dir, allowed_roots=allowed_roots)
    resolved_trash.mkdir(parents=True, exist_ok=True)

    if _is_within_root(src, resolved_trash):
        raise ValueError(f"Item is already inside Trash: {src}")

    dst = _unique_destination(resolved_trash, src.name)
    shutil.move(str(src), str(dst))
    inode: int | None = None
    try:
        inode = int(dst.lstat().st_ino)
    except OSError:
        inode = None

    is_app = src.name.lower().endswith(".app")
    episodic.record_deleted_file(str(src), str(dst), source="bip", inode=inode)
    if is_app:
        episodic.record_closed_app(
            app_name=src.stem,
            app_path=str(src),
            trash_path=str(dst),
            was_trashed=True,
            source="bip",
        )
        episodic.record_action(
            "trash_app",
            f"Moved {src.name} to Trash",
            {
                "app_name": src.stem,
                "original_path": str(src),
                "trash_path": str(dst),
                "inode": inode,
                "name": src.name,
            },
        )
    else:
        episodic.record_action(
            "delete_file",
            f"Moved {src.name} to Trash",
            {
                "original_path": str(src),
                "trash_path": str(dst),
                "inode": inode,
                "name": src.name,
            },
        )

    return {
        "ok": True,
        "name": src.name,
        "original_path": str(src),
        "trash_path": str(dst),
        "inode": inode,
        "is_app": is_app,
    }


def _match_trash_items(items: Sequence[TrashItem], target_name: str) -> list[TrashItem]:
    """Match Trash items against an explicit name using Unicode NFC + casefold.

    Exact full-name or stem matches take precedence; otherwise returns ALL
    partial/substring/token matches (in newest-first order) so ambiguous
    matches can trigger clarification instead of silently moving a file.
    """
    needle = _norm_filename(target_name)
    if not needle:
        return list(items[:1])

    # 1. Exact full filename or exact stem match (NFC + casefold)
    exact: list[TrashItem] = []
    for item in items:
        norm_name = _norm_filename(item.name)
        norm_stem = _norm_filename(pathlib.Path(item.name).stem)
        if norm_name == needle or norm_stem == needle:
            exact.append(item)
    if exact:
        return exact

    # 2. Partial / substring / multi-token match across all Trash items
    tokens = [tok for tok in needle.split() if tok]
    partial: list[TrashItem] = []
    for item in items:
        norm_name = _norm_filename(item.name)
        if needle in norm_name or (len(tokens) > 1 and all(tok in norm_name for tok in tokens)):
            partial.append(item)
    return partial


def _format_candidate_list(names: Sequence[str]) -> str:
    shown = list(names[:5])
    extra = len(names) - len(shown)
    if not shown:
        return ""
    if len(shown) == 1:
        return shown[0]
    if extra > 0:
        return f"{', '.join(shown)}, and {extra} more"
    if len(shown) == 2:
        return f"{shown[0]} and {shown[1]}"
    return f"{', '.join(shown[:-1])}, and {shown[-1]}"


def _lookup_exact_original_hint(
    episodic: EpisodicContext,
    trash_path: pathlib.Path,
) -> str:
    """Find original path strictly by exact trash_path (NFC-normalized), never basename."""
    target_keys = {str(trash_path), _norm_path_key(trash_path)}
    try:
        res = str(trash_path.resolve())
        target_keys.add(res)
        target_keys.add(_norm_path_key(res))
    except OSError:
        pass

    for rec in reversed(episodic.deleted_files):
        if rec.get("restored"):
            continue
        tp = str(rec.get("trash_path") or "").strip()
        if not tp:
            continue
        rec_keys = {tp, _norm_path_key(tp)}
        try:
            rec_res = str(pathlib.Path(tp).resolve())
            rec_keys.add(rec_res)
            rec_keys.add(_norm_path_key(rec_res))
        except OSError:
            pass
        if target_keys & rec_keys:
            orig = str(rec.get("original_path") or "").strip()
            if orig:
                return orig

    for rec in reversed(episodic.closed_apps):
        if rec.get("restored") or not rec.get("was_trashed"):
            continue
        tp = str(rec.get("trash_path") or "").strip()
        if not tp:
            continue
        rec_keys = {tp, _norm_path_key(tp)}
        try:
            rec_res = str(pathlib.Path(tp).resolve())
            rec_keys.add(rec_res)
            rec_keys.add(_norm_path_key(rec_res))
        except OSError:
            pass
        if target_keys & rec_keys:
            orig = str(rec.get("app_path") or "").strip()
            if orig:
                return orig

    return ""


def _resolve_exact_trash_item(
    episodic: EpisodicContext,
    resolved_trash: pathlib.Path,
    exact_trash_path: str | pathlib.Path,
    *,
    expected_original_path: str | pathlib.Path | None = None,
    expected_inode: int | None = None,
) -> tuple[TrashItem | None, str]:
    """Validate and resolve a single exact item inside `resolved_trash` (no basename fallback)."""
    raw_path = _validate_raw_path_string(os.fspath(exact_trash_path), "Exact trash path")
    candidate = raw_path.expanduser()
    try:
        parent_resolved = candidate.parent.resolve()
    except OSError:
        return None, f"Trash path parent does not exist: {candidate}"
    if not _is_within_root(parent_resolved, resolved_trash):
        raise ValueError(f"Exact trash path escapes Trash directory: {candidate}")

    actual_src: pathlib.Path | None = None
    if candidate.exists() or candidate.is_symlink():
        actual_src = candidate
    else:
        # Handle macOS NFD vs NFC encoding mismatch on the exact directory entry
        wanted_nfc = _norm_path_key(candidate.name)
        try:
            with os.scandir(parent_resolved) as it:
                for entry in it:
                    if _norm_path_key(entry.name) == wanted_nfc:
                        actual_src = pathlib.Path(entry.path)
                        break
        except OSError:
            actual_src = None

    if actual_src is None or (not actual_src.exists() and not actual_src.is_symlink()):
        return None, f"Trash item no longer exists: {candidate.name}"

    try:
        st = actual_src.lstat()
    except OSError as exc:
        return None, f"Cannot stat Trash item: {exc}"

    actual_inode = int(st.st_ino)
    if expected_inode is not None and actual_inode != int(expected_inode):
        return (
            None,
            f"Trash item inode mismatch for '{actual_src.name}'; refusing to restore wrong file.",
        )

    orig_hint = (
        str(expected_original_path).strip()
        if expected_original_path is not None and str(expected_original_path).strip()
        else _lookup_exact_original_hint(episodic, actual_src)
    )
    name = unicodedata.normalize("NFC", actual_src.name)
    return (
        TrashItem(
            name=name,
            trash_path=str(actual_src),
            is_app=name.lower().endswith(".app"),
            mtime=float(st.st_mtime),
            ctime=float(st.st_ctime),
            original_path_hint=orig_hint,
            inode=actual_inode,
        ),
        "",
    )


def _select_trash_candidate(
    episodic: EpisodicContext,
    resolved_trash: pathlib.Path,
    *,
    only_apps: bool = False,
    allowed_roots: Sequence[pathlib.Path] | None = None,
) -> TrashItem | None:
    trash_items = episodic.inspect_trash(
        trash_dir=resolved_trash,
        only_apps=only_apps,
        allowed_roots=allowed_roots,
    )
    if not trash_items:
        return None

    by_path: dict[str, TrashItem] = {}
    for item in trash_items:
        by_path[item.trash_path] = item
        by_path[_norm_path_key(item.trash_path)] = item
        try:
            res = str(pathlib.Path(item.trash_path).resolve())
            by_path[res] = item
            by_path[_norm_path_key(res)] = item
        except OSError:
            pass

    # Prefer newest matching item from EpisodicContext ledger that is still in Trash (LIFO)
    if only_apps:
        for rec in reversed(episodic.closed_apps):
            if rec.get("restored") or not rec.get("was_trashed"):
                continue
            tp = str(rec.get("trash_path") or "").strip()
            candidate = by_path.get(tp) or by_path.get(_norm_path_key(tp))
            if candidate is not None:
                return candidate
    for rec in reversed(episodic.deleted_files):
        if rec.get("restored"):
            continue
        tp = str(rec.get("trash_path") or "").strip()
        candidate = by_path.get(tp) or by_path.get(_norm_path_key(tp))
        if candidate is not None:
            if only_apps and not candidate.is_app:
                continue
            return candidate

    # Fallback: newest item physically present in ~/.Trash (covers user Finder deletions!)
    return trash_items[0]


def _resolve_restore_destination(
    item: TrashItem,
    *,
    fallback_restore_dir: str | pathlib.Path | None = None,
    allowed_roots: Sequence[pathlib.Path] | None = None,
) -> pathlib.Path:
    restore_roots = (
        tuple(allowed_roots)
        if allowed_roots is not None
        else _default_managed_roots(allow_applications=item.is_app)
    )

    if item.original_path_hint:
        try:
            raw_orig = _validate_raw_path_string(item.original_path_hint, "Original path hint")
            orig_expanded = raw_orig.expanduser()
            orig_parent = orig_expanded.parent.resolve()
            if (
                orig_parent.exists()
                and orig_parent.is_dir()
                and not orig_parent.is_symlink()
                and os.access(orig_parent, os.W_OK)
                and any(_is_within_root(orig_parent, r) for r in restore_roots)
            ):
                return _unique_destination(orig_parent, orig_expanded.name, label="restored")
        except (ValueError, OSError):
            pass

    if fallback_restore_dir is not None:
        raw_fb = _validate_raw_path_string(os.fspath(fallback_restore_dir), "Fallback restore dir")
        fb_dir = raw_fb.expanduser().resolve()
        if not any(_is_within_root(fb_dir, r) for r in restore_roots):
            raise ValueError(f"Fallback restore dir outside allowed roots: {fb_dir}")
        fb_dir.mkdir(parents=True, exist_ok=True)
        return _unique_destination(fb_dir, item.name, label="restored")

    if item.is_app:
        sys_apps = pathlib.Path("/Applications")
        if sys_apps.is_dir() and os.access(sys_apps, os.W_OK):
            return _unique_destination(sys_apps, item.name, label="restored")
        user_apps = pathlib.Path.home() / "Applications"
        user_apps.mkdir(parents=True, exist_ok=True)
        return _unique_destination(user_apps, item.name, label="restored")

    desktop = pathlib.Path.home() / "Desktop"
    desktop.mkdir(parents=True, exist_ok=True)
    return _unique_destination(desktop, item.name, label="restored")


def recover_from_trash(
    episodic: EpisodicContext,
    *,
    target_name: str = "",
    exact_trash_path: str | pathlib.Path | None = None,
    expected_original_path: str | pathlib.Path | None = None,
    expected_inode: int | None = None,
    only_apps: bool = False,
    open_trash_first: bool = False,
    record_undo: bool = True,
    trash_dir: str | pathlib.Path | None = None,
    fallback_restore_dir: str | pathlib.Path | None = None,
    allowed_roots: Sequence[pathlib.Path] | None = None,
    runner: CommandRunner | None = None,
) -> dict[str, Any]:
    """Recover a recently deleted file or `.app` bundle from `~/.Trash`."""
    resolved_trash = _validate_trash_dir(trash_dir, allowed_roots=allowed_roots)

    opened_trash = False
    if open_trash_first:
        rc, _out, _err = _run_cmd(
            ("/usr/bin/open", "--", str(resolved_trash)),
            runner=runner,
        )
        opened_trash = rc == 0

    item: TrashItem | None = None
    clean_target = strip_invisible_and_control(str(target_name or "")).strip()

    if exact_trash_path is not None and str(exact_trash_path).strip():
        item, err_msg = _resolve_exact_trash_item(
            episodic,
            resolved_trash,
            exact_trash_path,
            expected_original_path=expected_original_path,
            expected_inode=expected_inode,
        )
        if item is None:
            return {
                "ok": False,
                "opened_trash": opened_trash,
                "error": err_msg or "Exact Trash item not found",
            }
    elif clean_target:
        trash_items = episodic.inspect_trash(
            trash_dir=resolved_trash,
            only_apps=only_apps,
            allowed_roots=allowed_roots,
        )
        matches = _match_trash_items(trash_items, clean_target)
        if len(matches) == 0:
            return {
                "ok": False,
                "opened_trash": opened_trash,
                "spoken_ack": f"Couldn't find '{clean_target}' in Trash.",
                "error": f"Couldn't find '{clean_target}' in Trash.",
            }
        if len(matches) >= 2:
            pending_choices = [
                {
                    "name": m.name,
                    "trash_path": m.trash_path,
                    "original_path": m.original_path_hint,
                    "inode": m.inode,
                }
                for m in matches
            ]
            episodic.set_pending_trash_choices(pending_choices)
            candidate_names = [m.name for m in matches]
            listed = _format_candidate_list(candidate_names)
            return {
                "ok": False,
                "needs_clarification": True,
                "candidates": candidate_names,
                "opened_trash": opened_trash,
                "spoken_ack": (
                    f"I found {len(matches)} matching files in Trash: {listed}. "
                    "Which one should I restore?"
                ),
                "error": f"Multiple matching files in Trash: {', '.join(candidate_names)}",
            }
        item = matches[0]
    else:
        item = _select_trash_candidate(
            episodic,
            resolved_trash,
            only_apps=only_apps,
            allowed_roots=allowed_roots,
        )
        if item is None:
            return {
                "ok": False,
                "opened_trash": opened_trash,
                "error": "Trash has no matching item to recover",
            }

    src = pathlib.Path(item.trash_path)
    if not src.exists() and not src.is_symlink():
        return {
            "ok": False,
            "opened_trash": opened_trash,
            "error": f"Trash item no longer exists: {src}",
        }

    dst = _resolve_restore_destination(
        item,
        fallback_restore_dir=fallback_restore_dir,
        allowed_roots=allowed_roots,
    )
    shutil.move(str(src), str(dst))
    if not dst.exists() and not dst.is_symlink():
        return {
            "ok": False,
            "opened_trash": opened_trash,
            "error": f"Restored path verification failed: {dst}",
        }

    episodic.mark_trash_restored(src)
    episodic.clear_pending_trash_choices()
    restored_name = unicodedata.normalize("NFC", dst.name)
    episodic.record_action(
        "recover_trash",
        f"Restored {restored_name} to {dst.parent}",
        {
            "name": restored_name,
            "restored_path": str(dst),
            "from_trash": str(src),
            "is_app": item.is_app,
        },
        push_undo=record_undo,
    )
    return {
        "ok": True,
        "name": restored_name,
        "trash_path": str(src),
        "restored_path": str(dst),
        "is_app": item.is_app,
        "opened_trash": opened_trash,
        "from_ledger": bool(item.original_path_hint),
    }


def reopen_last_app(
    episodic: EpisodicContext,
    *,
    prefer_trashed: bool = False,
    trash_dir: str | pathlib.Path | None = None,
    fallback_restore_dir: str | pathlib.Path | None = None,
    allowed_roots: Sequence[pathlib.Path] | None = None,
    runner: CommandRunner | None = None,
) -> dict[str, Any]:
    """Reopen the most recently closed/quit app, restoring from Trash first if trashed."""
    resolved_trash = _validate_trash_dir(trash_dir, allowed_roots=allowed_roots)
    trashed_apps = episodic.inspect_trash(
        trash_dir=resolved_trash,
        only_apps=True,
        allowed_roots=allowed_roots,
    )
    now = episodic.now()
    recent_trashed_app = next(
        (
            it
            for it in trashed_apps
            if (now - max(it.ctime, it.mtime)) <= TRASHED_APP_REOPEN_TTL_SEC
        ),
        None,
    )

    closed_list = episodic.closed_apps
    latest_closed = closed_list[-1] if closed_list else None
    ledger_latest_was_trashed = bool(
        latest_closed and latest_closed.get("was_trashed") and not latest_closed.get("restored")
    )

    should_restore_trashed = bool(
        (prefer_trashed and trashed_apps)
        or (ledger_latest_was_trashed and trashed_apps)
        or (
            recent_trashed_app is not None
            and (
                latest_closed is None
                or max(recent_trashed_app.ctime, recent_trashed_app.mtime)
                > float(latest_closed.get("ts", 0.0) or 0.0)
            )
        )
    )

    if should_restore_trashed:
        rec = recover_from_trash(
            episodic,
            only_apps=True,
            trash_dir=resolved_trash,
            fallback_restore_dir=fallback_restore_dir,
            allowed_roots=allowed_roots,
            runner=runner,
        )
        if not rec.get("ok"):
            return {
                "ok": False,
                "restored_from_trash": False,
                "launched": False,
                "error": str(rec.get("error") or "Failed to restore app from Trash"),
            }
        restored_path = str(rec["restored_path"])
        app_name = pathlib.Path(restored_path).stem
        rc, _out, err = _run_cmd(("/usr/bin/open", "-a", restored_path), runner=runner)
        return {
            "ok": rc == 0,
            "app_name": app_name,
            "restored_from_trash": True,
            "restored_path": restored_path,
            "launched": rc == 0,
            "error": err if rc != 0 else "",
        }

    # Otherwise relaunch the most recently closed/quit app from ledger
    for entry in reversed(closed_list):
        app_name = strip_invisible_and_control(str(entry.get("app_name") or "")).strip()
        if not app_name or not _APP_NAME_SAFE_RE.fullmatch(app_name):
            continue
        rc, _out, err = _run_cmd(("/usr/bin/open", "-a", app_name), runner=runner)
        return {
            "ok": rc == 0,
            "app_name": app_name,
            "restored_from_trash": False,
            "restored_path": "",
            "launched": rc == 0,
            "error": err if rc != 0 else "",
        }

    return {
        "ok": False,
        "restored_from_trash": False,
        "launched": False,
        "error": "No recently closed or deleted app found",
    }


# ---------------------------------------------------------------------------
# 3. Universal Smooth Window-Targeted Scroll (CoreGraphics via ctypes)
# ---------------------------------------------------------------------------


class _CGPoint(ctypes.Structure):
    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]


class _CGSize(ctypes.Structure):
    _fields_ = [("width", ctypes.c_double), ("height", ctypes.c_double)]


class _CGRect(ctypes.Structure):
    _fields_ = [("origin", _CGPoint), ("size", _CGSize)]


class CoreGraphicsScrollDriver:
    """Lazy-loaded macOS CoreGraphics/CoreFoundation scroll & window-bounds driver."""

    _UTF8_ENCODING = 0x08000100
    _K_CF_NUMBER_SINT64 = 4
    _K_CG_WINDOW_LIST_ON_SCREEN_NO_DESKTOP = (1 << 0) | (1 << 4)
    _K_CG_SCROLL_UNIT_PIXEL = 0
    _K_CG_EVENT_MOUSE_MOVED = 5
    _K_CG_MOUSE_BUTTON_LEFT = 0
    _K_CG_HID_EVENT_TAP = 0
    _K_CG_FLAG_SHIFT = 1 << 17
    _K_CG_FLAG_CTRL = 1 << 18
    _K_CG_FLAG_ALT = 1 << 19
    _K_CG_FLAG_CMD = 1 << 20

    _KEYCODE_MAP: dict[str, int] = {
        "a": 0,
        "s": 1,
        "d": 2,
        "f": 3,
        "h": 4,
        "g": 5,
        "z": 6,
        "x": 7,
        "c": 8,
        "v": 9,
        "b": 11,
        "q": 12,
        "w": 13,
        "e": 14,
        "r": 15,
        "y": 16,
        "t": 17,
        "=": 24,
        "equal": 24,
        "plus": 24,
        "-": 27,
        "minus": 27,
        "0": 29,
        "]": 30,
        "o": 31,
        "u": 32,
        "[": 33,
        "i": 34,
        "p": 35,
        "return": 36,
        "enter": 36,
        "l": 37,
        "j": 38,
        "k": 40,
        "n": 45,
        "m": 46,
        "tab": 48,
        "space": 49,
        "`": 50,
        "grave": 50,
        "backspace": 51,
        "delete": 51,
        "escape": 53,
        "esc": 53,
        "left": 123,
        "right": 124,
        "down": 125,
        "up": 126,
    }

    def __init__(self) -> None:
        self._loaded = False
        self._cg: Any = None
        self._cf: Any = None

    def _ensure_loaded(self) -> bool:
        if self._loaded:
            return self._cg is not None and self._cf is not None
        self._loaded = True
        try:
            cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
            cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")

            cf.CFStringCreateWithCString.argtypes = [
                ctypes.c_void_p,
                ctypes.c_char_p,
                ctypes.c_uint32,
            ]
            cf.CFStringCreateWithCString.restype = ctypes.c_void_p
            cf.CFStringGetCString.argtypes = [
                ctypes.c_void_p,
                ctypes.c_char_p,
                ctypes.c_long,
                ctypes.c_uint32,
            ]
            cf.CFStringGetCString.restype = ctypes.c_bool
            cf.CFArrayGetCount.argtypes = [ctypes.c_void_p]
            cf.CFArrayGetCount.restype = ctypes.c_long
            cf.CFArrayGetValueAtIndex.argtypes = [ctypes.c_void_p, ctypes.c_long]
            cf.CFArrayGetValueAtIndex.restype = ctypes.c_void_p
            cf.CFDictionaryGetValue.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
            cf.CFDictionaryGetValue.restype = ctypes.c_void_p
            cf.CFNumberGetValue.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
            cf.CFNumberGetValue.restype = ctypes.c_bool
            cf.CFRelease.argtypes = [ctypes.c_void_p]
            cf.CFRelease.restype = None

            cg.CGMainDisplayID.argtypes = []
            cg.CGMainDisplayID.restype = ctypes.c_uint32
            cg.CGDisplayBounds.argtypes = [ctypes.c_uint32]
            cg.CGDisplayBounds.restype = _CGRect
            cg.CGWindowListCopyWindowInfo.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
            cg.CGWindowListCopyWindowInfo.restype = ctypes.c_void_p
            cg.CGRectMakeWithDictionaryRepresentation.argtypes = [
                ctypes.c_void_p,
                ctypes.POINTER(_CGRect),
            ]
            cg.CGRectMakeWithDictionaryRepresentation.restype = ctypes.c_bool

            cg.CGEventCreate.argtypes = [ctypes.c_void_p]
            cg.CGEventCreate.restype = ctypes.c_void_p
            cg.CGEventGetLocation.argtypes = [ctypes.c_void_p]
            cg.CGEventGetLocation.restype = _CGPoint
            cg.CGEventCreateMouseEvent.argtypes = [
                ctypes.c_void_p,
                ctypes.c_uint32,
                _CGPoint,
                ctypes.c_uint32,
            ]
            cg.CGEventCreateMouseEvent.restype = ctypes.c_void_p
            cg.CGEventCreateScrollWheelEvent2.argtypes = [
                ctypes.c_void_p,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.c_int32,
                ctypes.c_int32,
                ctypes.c_int32,
            ]
            cg.CGEventCreateScrollWheelEvent2.restype = ctypes.c_void_p
            cg.CGEventCreateKeyboardEvent.argtypes = [
                ctypes.c_void_p,
                ctypes.c_uint16,
                ctypes.c_bool,
            ]
            cg.CGEventCreateKeyboardEvent.restype = ctypes.c_void_p
            cg.CGEventSetFlags.argtypes = [ctypes.c_void_p, ctypes.c_uint64]
            cg.CGEventSetFlags.restype = None
            cg.CGEventPost.argtypes = [ctypes.c_uint32, ctypes.c_void_p]
            cg.CGEventPost.restype = None

            self._cg = cg
            self._cf = cf
            return True
        except OSError:
            self._cg = None
            self._cf = None
            return False

    def get_main_display_bounds(self) -> tuple[float, float, float, float]:
        if not self._ensure_loaded():
            return (0.0, 0.0, 1440.0, 900.0)
        b = self._cg.CGDisplayBounds(self._cg.CGMainDisplayID())
        w = float(b.size.width) or 1440.0
        h = float(b.size.height) or 900.0
        return (float(b.origin.x), float(b.origin.y), w, h)

    def get_front_window_info(self) -> tuple[str, tuple[float, float, float, float]] | None:
        """Return `(owner_name, (x, y, w, h))` for the topmost real on-screen user window."""
        if not self._ensure_loaded():
            return None
        cg = self._cg
        cf = self._cf
        k_owner = cf.CFStringCreateWithCString(None, b"kCGWindowOwnerName", self._UTF8_ENCODING)
        k_layer = cf.CFStringCreateWithCString(None, b"kCGWindowLayer", self._UTF8_ENCODING)
        k_bounds = cf.CFStringCreateWithCString(None, b"kCGWindowBounds", self._UTF8_ENCODING)
        arr = cg.CGWindowListCopyWindowInfo(self._K_CG_WINDOW_LIST_ON_SCREEN_NO_DESKTOP, 0)
        try:
            if not arr:
                return None
            count = int(cf.CFArrayGetCount(arr))
            buf = ctypes.create_string_buffer(256)
            for idx in range(min(count, 80)):
                win_dict = cf.CFArrayGetValueAtIndex(arr, idx)
                if not win_dict:
                    continue
                layer_val = cf.CFDictionaryGetValue(win_dict, k_layer)
                layer = ctypes.c_int64(0)
                if layer_val:
                    cf.CFNumberGetValue(layer_val, self._K_CF_NUMBER_SINT64, ctypes.byref(layer))
                if layer.value != 0:
                    continue
                owner_val = cf.CFDictionaryGetValue(win_dict, k_owner)
                owner = ""
                if owner_val and cf.CFStringGetCString(owner_val, buf, 256, self._UTF8_ENCODING):
                    owner = strip_invisible_and_control(buf.value.decode("utf-8", "ignore")).strip()
                if not owner or owner.lower() in _IGNORED_WINDOW_OWNERS:
                    continue
                bounds_val = cf.CFDictionaryGetValue(win_dict, k_bounds)
                rect = _CGRect()
                if (
                    bounds_val
                    and cg.CGRectMakeWithDictionaryRepresentation(bounds_val, ctypes.byref(rect))
                    and rect.size.width >= 100.0
                    and rect.size.height >= 100.0
                ):
                    return (
                        owner,
                        (
                            float(rect.origin.x),
                            float(rect.origin.y),
                            float(rect.size.width),
                            float(rect.size.height),
                        ),
                    )
            return None
        finally:
            if arr:
                cf.CFRelease(arr)
            for key in (k_owner, k_layer, k_bounds):
                if key:
                    cf.CFRelease(key)

    def get_front_window_frame(self) -> tuple[float, float, float, float] | None:
        info = self.get_front_window_info()
        return info[1] if info is not None else None

    def list_window_owners(self) -> list[str]:
        """Return unique on-screen layer-0 user app window owners in front-to-back order."""
        if not self._ensure_loaded():
            return []
        cg = self._cg
        cf = self._cf
        k_owner = cf.CFStringCreateWithCString(None, b"kCGWindowOwnerName", self._UTF8_ENCODING)
        k_layer = cf.CFStringCreateWithCString(None, b"kCGWindowLayer", self._UTF8_ENCODING)
        arr = cg.CGWindowListCopyWindowInfo(self._K_CG_WINDOW_LIST_ON_SCREEN_NO_DESKTOP, 0)
        owners: list[str] = []
        seen: set[str] = set()
        try:
            if not arr:
                return []
            count = int(cf.CFArrayGetCount(arr))
            buf = ctypes.create_string_buffer(256)
            for idx in range(min(count, 200)):
                win_dict = cf.CFArrayGetValueAtIndex(arr, idx)
                if not win_dict:
                    continue
                layer_val = cf.CFDictionaryGetValue(win_dict, k_layer)
                layer = ctypes.c_int64(0)
                if layer_val:
                    cf.CFNumberGetValue(layer_val, self._K_CF_NUMBER_SINT64, ctypes.byref(layer))
                if layer.value != 0:
                    continue
                owner_val = cf.CFDictionaryGetValue(win_dict, k_owner)
                if not owner_val:
                    continue
                if not cf.CFStringGetCString(owner_val, buf, 256, self._UTF8_ENCODING):
                    continue
                owner = strip_invisible_and_control(buf.value.decode("utf-8", "ignore")).strip()
                low = owner.lower()
                if not owner or low in _IGNORED_WINDOW_OWNERS or low in seen:
                    continue
                seen.add(low)
                owners.append(owner)
            return owners
        finally:
            if arr:
                cf.CFRelease(arr)
            for key in (k_owner, k_layer):
                if key:
                    cf.CFRelease(key)

    def post_key_chord(self, keys: str) -> bool:
        """Post a keyboard key or modifier+key chord via CoreGraphics `CGEvent`."""
        if not self._ensure_loaded():
            return False
        parts = [p.strip().lower() for p in str(keys or "").split("+") if p.strip()]
        if not parts:
            return False
        flags = 0
        key_token = parts[-1]
        for mod in parts[:-1]:
            if mod in {"cmd", "command", "meta"}:
                flags |= self._K_CG_FLAG_CMD
            elif mod in {"shift"}:
                flags |= self._K_CG_FLAG_SHIFT
            elif mod in {"ctrl", "control"}:
                flags |= self._K_CG_FLAG_CTRL
            elif mod in {"alt", "opt", "option"}:
                flags |= self._K_CG_FLAG_ALT
        keycode = self._KEYCODE_MAP.get(key_token)
        if keycode is None:
            return False
        down_evt = self._cg.CGEventCreateKeyboardEvent(None, keycode, True)
        up_evt = self._cg.CGEventCreateKeyboardEvent(None, keycode, False)
        if not down_evt or not up_evt:
            if down_evt:
                self._cf.CFRelease(down_evt)
            if up_evt:
                self._cf.CFRelease(up_evt)
            return False
        try:
            self._cg.CGEventSetFlags(down_evt, flags)
            self._cg.CGEventSetFlags(up_evt, flags)
            self._cg.CGEventPost(self._K_CG_HID_EVENT_TAP, down_evt)
            self._cg.CGEventPost(self._K_CG_HID_EVENT_TAP, up_evt)
            return True
        finally:
            self._cf.CFRelease(down_evt)
            self._cf.CFRelease(up_evt)

    def get_cursor_position(self) -> tuple[float, float] | None:
        if not self._ensure_loaded():
            return None
        evt = self._cg.CGEventCreate(None)
        if not evt:
            return None
        try:
            pt = self._cg.CGEventGetLocation(evt)
            return (float(pt.x), float(pt.y))
        finally:
            self._cf.CFRelease(evt)

    def move_cursor(self, x: float, y: float) -> None:
        if not self._ensure_loaded():
            return
        pt = _CGPoint(float(x), float(y))
        evt = self._cg.CGEventCreateMouseEvent(
            None,
            self._K_CG_EVENT_MOUSE_MOVED,
            pt,
            self._K_CG_MOUSE_BUTTON_LEFT,
        )
        if evt:
            try:
                self._cg.CGEventPost(self._K_CG_HID_EVENT_TAP, evt)
            finally:
                self._cf.CFRelease(evt)

    def post_scroll_wheel(self, dy_px: int, dx_px: int) -> None:
        if not self._ensure_loaded():
            return
        evt = self._cg.CGEventCreateScrollWheelEvent2(
            None,
            self._K_CG_SCROLL_UNIT_PIXEL,
            2,
            int(dy_px),
            int(dx_px),
            0,
        )
        if evt:
            try:
                self._cg.CGEventPost(self._K_CG_HID_EVENT_TAP, evt)
            finally:
                self._cf.CFRelease(evt)


def _parse_lsappinfo_name(raw_output: str) -> str:
    text = strip_invisible_and_control(str(raw_output or "")).strip()
    if not text:
        return ""
    m = _LSAPPINFO_DISPLAY_NAME_RE.search(text)
    if m:
        return strip_invisible_and_control(m.group(1)).strip()
    first_line = text.splitlines()[0].strip().strip('"')
    if first_line.startswith("ASN:"):
        return ""
    return first_line


def detect_real_frontmost_app(
    *,
    driver: CoreGraphicsScrollDriver | Any | None = None,
    runner: CommandRunner | None = None,
) -> tuple[str, dict[str, float] | None]:
    """Return `(app_name, window_rect)` for the topmost real on-screen user app window.

    Uses CoreGraphics `CGWindowListCopyWindowInfo` first, then falls back to
    `/usr/bin/lsappinfo front` (zero shell), strictly skipping BipOverlay, BipNative,
    Dock, Window Server, Control Center, SystemUIServer, and Notification Center.
    """
    try:
        if driver is not None or runner is None:
            cg_driver = driver if driver is not None else CoreGraphicsScrollDriver()
            info_fn = getattr(cg_driver, "get_front_window_info", None)
            if callable(info_fn):
                info = info_fn()
                if isinstance(info, tuple) and len(info) == 2:
                    owner = strip_invisible_and_control(str(info[0] or "")).strip()
                    frame = _normalize_window_frame(info[1])
                    if owner and owner.lower() not in _IGNORED_WINDOW_OWNERS:
                        rect = (
                            {"x": frame[0], "y": frame[1], "w": frame[2], "h": frame[3]}
                            if frame is not None
                            else None
                        )
                        return (owner, rect)
    except Exception:
        pass

    # Fallback: `/usr/bin/lsappinfo front` (+ `info -only name <ASN>`)
    try:
        rc, out, _err = _run_cmd(
            ("/usr/bin/lsappinfo", "front"),
            runner=runner,
            timeout=1.5,
        )
        if rc != 0 or not out:
            return ("", None)
        first_token = out.splitlines()[0].strip()
        app_name = ""
        if _LSAPPINFO_ASN_RE.fullmatch(first_token):
            rc2, out2, _err2 = _run_cmd(
                ("/usr/bin/lsappinfo", "info", "-only", "name", first_token),
                runner=runner,
                timeout=1.5,
            )
            if rc2 == 0 and out2:
                app_name = _parse_lsappinfo_name(out2)
        else:
            app_name = _parse_lsappinfo_name(out)
        if not app_name or app_name.lower() in _IGNORED_WINDOW_OWNERS:
            return ("", None)
        return (app_name, None)
    except Exception:
        return ("", None)


def list_running_user_apps(
    *,
    driver: CoreGraphicsScrollDriver | Any | None = None,
    runner: CommandRunner | None = None,
) -> list[str]:
    """Return currently running/visible user app names (safe on failure -> `[]`)."""
    apps: list[str] = []
    seen: set[str] = set()

    def _add(raw_name: str) -> None:
        clean = strip_invisible_and_control(str(raw_name or "")).strip()
        if not clean:
            return
        low = clean.lower()
        if low in _IGNORED_WINDOW_OWNERS or low in seen:
            return
        seen.add(low)
        apps.append(clean)

    # 1. CoreGraphics on-screen layer-0 window owners
    if driver is not None or runner is None:
        try:
            cg_driver = driver if driver is not None else CoreGraphicsScrollDriver()
            list_fn = getattr(cg_driver, "list_window_owners", None)
            if callable(list_fn):
                for owner in list_fn():
                    _add(owner)
        except Exception:
            pass

    # 2. `/usr/bin/lsappinfo visibleProcessList` (captures background/minimized GUI apps too)
    if runner is not None or (driver is None):
        try:
            rc, out, _err = _run_cmd(
                ("/usr/bin/lsappinfo", "visibleProcessList"),
                runner=runner,
                timeout=1.5,
            )
            if rc == 0 and out:
                matches = _LSAPPINFO_VISIBLE_ENTRY_RE.findall(out)
                if matches:
                    for raw in matches:
                        _add(raw.replace("_", " "))
                else:
                    for line in out.splitlines():
                        _add(line.strip().strip('"'))
        except Exception:
            pass

    return apps


def type_text_direct(
    text: str,
    *,
    submit: bool = False,
    press_keys_fn: Callable[[str], Any] | None = None,
    runner: CommandRunner | None = None,
    driver: CoreGraphicsScrollDriver | Any | None = None,
    sleep_fn: Callable[[float], None] | None = None,
) -> dict[str, Any]:
    """Type `text` into the currently focused macOS input via pbcopy + Cmd+V.

    Saves and restores the prior text clipboard without logging `text` or using a shell.
    """
    if not isinstance(text, str):
        return {
            "ok": False,
            "method": "pbcopy_paste",
            "chars": 0,
            "submitted": False,
            "clipboard_restored": False,
            "detail": "Text must be a string",
        }

    sleeper = sleep_fn or time.sleep
    cg_driver = driver if driver is not None else (None if press_keys_fn is not None else CoreGraphicsScrollDriver())

    def _send_keys(chord: str) -> bool:
        if press_keys_fn is not None:
            res = press_keys_fn(chord)
            if isinstance(res, Mapping):
                return bool(res.get("ok", True))
            if isinstance(res, bool):
                return res
            return True
        if cg_driver is not None:
            return bool(cg_driver.post_key_chord(chord))
        return False

    if not text:
        if submit:
            ok_sub = _send_keys("return")
            return {
                "ok": ok_sub,
                "method": "pbcopy_paste",
                "chars": 0,
                "submitted": ok_sub,
                "clipboard_restored": False,
                "detail": "Submitted via return key" if ok_sub else "Failed to send return key",
            }
        return {
            "ok": False,
            "method": "pbcopy_paste",
            "chars": 0,
            "submitted": False,
            "clipboard_restored": False,
            "detail": "Empty text",
        }

    # 1. Save current text clipboard
    prev_rc, prev_bytes, _prev_err = _run_clipboard_cmd(
        ("/usr/bin/pbpaste",),
        runner=runner,
        timeout=1.5,
    )
    has_prev_clipboard = prev_rc == 0

    # 2. Copy payload text to clipboard (never log payload)
    copy_rc, _copy_out, copy_err = _run_clipboard_cmd(
        ("/usr/bin/pbcopy",),
        input_bytes=text.encode("utf-8"),
        runner=runner,
        timeout=1.5,
    )
    if copy_rc != 0:
        return {
            "ok": False,
            "method": "pbcopy_paste",
            "chars": len(text),
            "submitted": False,
            "clipboard_restored": False,
            "detail": copy_err or "Clipboard copy failed",
        }

    paste_ok = False
    submitted = False
    restored = False
    try:
        paste_ok = _send_keys("cmd+v")
        if paste_ok and submit:
            sleeper(0.04)
            submitted = _send_keys("return")
    finally:
        if has_prev_clipboard:
            sleeper(0.09)
            rest_rc, _rest_out, _rest_err = _run_clipboard_cmd(
                ("/usr/bin/pbcopy",),
                input_bytes=prev_bytes,
                runner=runner,
                timeout=1.5,
            )
            restored = rest_rc == 0

    ok = paste_ok and (not submit or submitted)
    return {
        "ok": ok,
        "method": "pbcopy_paste",
        "chars": len(text),
        "submitted": submitted,
        "clipboard_restored": restored,
        "detail": (
            "Typed text via clipboard paste"
            if ok
            else ("Failed to paste text" if not paste_ok else "Pasted text but submit failed")
        ),
    }


def _normalize_window_frame(
    frame: Mapping[str, float] | tuple[float, float, float, float] | None,
) -> tuple[float, float, float, float] | None:
    if frame is None:
        return None
    if isinstance(frame, Mapping):
        try:
            x = float(frame.get("x", 0.0))
            y = float(frame.get("y", 0.0))
            w = float(frame.get("w", frame.get("width", 0.0)))
            h = float(frame.get("h", frame.get("height", 0.0)))
            if w > 10.0 and h > 10.0:
                return (x, y, w, h)
        except (TypeError, ValueError):
            return None
        return None
    if len(frame) == 4:
        x, y, w, h = (float(frame[0]), float(frame[1]), float(frame[2]), float(frame[3]))
        if w > 10.0 and h > 10.0:
            return (x, y, w, h)
    return None


def _ease_out_chunks(total_px: int, steps: int) -> list[int]:
    """Split `total_px` into `steps` positive integers following an ease-out curve."""
    steps = max(1, steps)
    total_px = max(steps, int(total_px))
    weights = [steps - idx for idx in range(steps)]
    weight_sum = sum(weights)
    raw = [max(1, round(total_px * w / weight_sum)) for w in weights]
    diff = total_px - sum(raw)
    idx = 0
    while diff != 0:
        if diff > 0:
            raw[idx % steps] += 1
            diff -= 1
        else:
            pos = (steps - 1) - (idx % steps)
            if raw[pos] > 1:
                raw[pos] -= 1
                diff += 1
        idx += 1
    return raw


def _is_chrome_like_app(front_app: str) -> bool:
    low = str(front_app or "").strip().lower()
    return low in {"google chrome", "chrome", "chromium"}


def _is_browser_app(front_app: str) -> bool:
    low = str(front_app or "").strip().lower()
    return low in {
        "google chrome",
        "chrome",
        "chromium",
        "safari",
        "arc",
        "brave browser",
        "firefox",
        "microsoft edge",
        "orion",
        "dia",
        "zen",
    }


def perform_smart_scroll(
    direction: str = "down",
    *,
    amount: int = 3,
    region: str = "main",
    edge: str = "",
    window_frame: Mapping[str, float] | tuple[float, float, float, float] | None = None,
    front_app: str = "",
    restore_cursor: bool = False,
    scroll_driver: ScrollDriver | None = None,
    runner: CommandRunner | None = None,
    press_keys_fn: Callable[[str], Any] | None = None,
    sleep_fn: Callable[[float], None] | None = None,
) -> dict[str, Any]:
    """Perform smooth, window-targeted scrolling across native & Electron/Chromium apps."""
    norm_dir = str(direction or "down").strip().lower()
    norm_edge = str(edge or "").strip().lower()
    if norm_dir in {"top", "bottom"}:
        norm_edge = norm_dir
        norm_dir = "up" if norm_edge == "top" else "down"
    if norm_dir not in {"up", "down", "left", "right"}:
        raise ValueError(f"Unsupported scroll direction: {direction!r}")

    norm_region = str(region or "main").strip().lower()
    if norm_region not in {"main", "sidebar", "left", "right"}:
        norm_region = "main"

    clamped_amount = max(1, min(10, int(amount)))
    driver = scroll_driver or CoreGraphicsScrollDriver()
    sleeper = sleep_fn or time.sleep

    # Handle edge jumps ("top" / "bottom") — ZERO osascript 'tell application' (avoids Automation TCC prompts)
    if norm_edge in {"top", "bottom"}:
        chord = "cmd+up" if norm_edge == "top" else "cmd+down"
        if press_keys_fn is not None:
            press_keys_fn(chord)
            return {
                "ok": True,
                "direction": norm_dir,
                "edge": norm_edge,
                "region": norm_region,
                "amount": clamped_amount,
                "keys": chord,
                "steps": 1,
                "total_px": 0,
                "method": "key_chord",
            }
        ok = False
        if hasattr(driver, "post_key_chord"):
            ok = bool(driver.post_key_chord(chord))  # type: ignore[union-attr]
        return {
            "ok": ok,
            "direction": norm_dir,
            "edge": norm_edge,
            "region": norm_region,
            "amount": clamped_amount,
            "keys": chord,
            "steps": 1,
            "total_px": 0,
            "method": "key_chord",
            "error": "" if ok else f"Failed to post key chord {chord}",
        }

    # Resolve target window bounds
    resolved_frame = (
        _normalize_window_frame(window_frame)
        or driver.get_front_window_frame()
        or driver.get_main_display_bounds()
    )
    wx, wy, ww, wh = resolved_frame

    if norm_region in {"sidebar", "left"}:
        rx = 0.18
        pane_x_min, pane_x_max = wx + ww * 0.04, wx + ww * 0.34
    elif norm_region == "right":
        rx = 0.78
        pane_x_min, pane_x_max = wx + ww * 0.62, wx + ww * 0.96
    else:
        rx = 0.50
        pane_x_min, pane_x_max = wx + ww * 0.30, wx + ww * 0.92

    ry = 0.50
    pane_y_min, pane_y_max = wy + wh * 0.12, wy + wh * 0.88
    tx = wx + ww * rx
    ty = wy + wh * ry

    orig_pos = driver.get_cursor_position()
    in_pane = (
        orig_pos is not None
        and pane_x_min <= orig_pos[0] <= pane_x_max
        and pane_y_min <= orig_pos[1] <= pane_y_max
    )
    moved_cursor = False
    if not in_pane:
        driver.move_cursor(tx, ty)
        moved_cursor = True
        sleeper(0.005)

    # Smooth ease-out pixel scroll chunks: amount=3 -> ~705px, amount=6 -> ~1410px
    total_px = clamped_amount * 235
    steps = 8 if clamped_amount <= 2 else (12 if clamped_amount >= 6 else 10)
    chunks = _ease_out_chunks(total_px, steps)

    ticks: list[tuple[int, int]] = []
    for idx, px in enumerate(chunks):
        if norm_dir == "down":
            dy, dx = -px, 0
        elif norm_dir == "up":
            dy, dx = px, 0
        elif norm_dir == "right":
            dy, dx = 0, -px
        else:  # left
            dy, dx = 0, px
        driver.post_scroll_wheel(dy, dx)
        ticks.append((dy, dx))
        if idx < len(chunks) - 1:
            sleeper(0.007)

    if restore_cursor and moved_cursor and orig_pos is not None:
        driver.move_cursor(orig_pos[0], orig_pos[1])

    return {
        "ok": True,
        "direction": norm_dir,
        "edge": "",
        "region": norm_region,
        "amount": clamped_amount,
        "target_point": {"x": round(tx, 1), "y": round(ty, 1)},
        "window_frame": {"x": wx, "y": wy, "w": ww, "h": wh},
        "moved_cursor": moved_cursor,
        "steps": len(ticks),
        "total_px": total_px,
        "method": "cg_pixel_smooth",
    }


# ---------------------------------------------------------------------------
# 4. Deterministic Everyday Voice Intent Detector & Executor
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class DesktopIntent:
    """Normalized everyday macOS desktop voice intent."""

    action: str
    sub_action: str = ""
    params: dict[str, Any] = field(default_factory=dict)
    spoken_ack: str = ""
    confirm_required: bool = False
    raw_utterance: str = ""
    normalized_utterance: str = ""


_LEADING_WRAPPER_RE = re.compile(
    r"^(?:(?:hey\s+bip|ok(?:ay)?\s+bip|yo\s+bip|bip)[\s,.:;!-]+)*"
    r"(?:(?:please|kindly)[\s,]+)*"
    r"(?:(?:can|could|would|will)\s+you\s+)?"
    r"(?:(?:please|kindly)[\s,]+)*"
    r"(?:go\s+ahead\s+and\s+)?",
    re.IGNORECASE,
)
_TRAILING_PUNCT_RE = re.compile(r"[.!?,;:\s]+$")
_TRAILING_POLITE_RE = re.compile(
    r"(?:[\s,]+(?:please|thanks|thank\s+you|for\s+me))+$",
    re.IGNORECASE,
)

# Guard against camera/wallpaper intents owned by `camera_and_wallpaper.py`
_CAMERA_WALLPAPER_GUARD_RE = re.compile(
    r"\b(?:wallpaper|desktop\s+background|photo\s*booth|selfie|"
    r"(?:take|snap|shoot)\s+(?:a\s+|an\s+|the\s+)?(?:photo|picture|photograph|pic))\b",
    re.IGNORECASE,
)

# --- what_did_you_do ---
_WHAT_TRASH_RE = re.compile(
    r"\b(?:what(?:'s|\s+is|\s+are)?\s+(?:in|inside)\s+(?:my\s+|the\s+)?(?:trash|trash\s*can|bin)|"
    r"(?:show|list|check)\s+(?:me\s+)?what(?:'s|\s+is)\s+in\s+(?:my\s+|the\s+)?(?:trash|trash\s*can))\b",
    re.IGNORECASE,
)
_WHAT_CLOSED_APP_RE = re.compile(
    r"\bwhat\s+(?:app|application)\s+did\s+(?:you|i)\s+(?:just\s+)?(?:close|quit|delete)\b",
    re.IGNORECASE,
)
_WHAT_LAST_FILE_RE = re.compile(
    r"\bwhat\s+(?:was\s+the\s+last\s+file|file\s+did\s+(?:you|i)\s+(?:just\s+)?(?:delete|create|open|save)|"
    r"was\s+the\s+file\s+(?:you|i)\s+(?:just\s+)?deleted)\b",
    re.IGNORECASE,
)
_WHAT_LAST_SEARCH_RE = re.compile(
    r"\bwhat\s+did\s+(?:you|i)\s+(?:just\s+)?search(?:\s+for)?\b",
    re.IGNORECASE,
)
_WHAT_DID_YOU_DO_RE = re.compile(
    r"\bwhat\s+did\s+you\s+(?:just\s+)?do\b",
    re.IGNORECASE,
)

# --- reopen_app ---
_REOPEN_TRASHED_APP_RE = re.compile(
    r"(?:"
    r"\b(?:reopen|re-open|open|restore|bring\s+back|recover)\s+"
    r"(?:the\s+|that\s+)?(?:last\s+)?(?:deleted|trashed|removed)\s+(?:app|application)\b"
    r"|\b(?:reopen|re-open|open|restore|bring\s+back|recover)\s+"
    r"(?:the\s+|that\s+)?(?:app|application)\s+(?:that\s+)?(?:you|i)\s+(?:just\s+)?(?:deleted|trashed|removed)\b"
    r")",
    re.IGNORECASE,
)
_REOPEN_CLOSED_APP_RE = re.compile(
    r"(?:"
    r"\b(?:reopen|re-open|open|bring\s+back|relaunch)\s+"
    r"(?:the\s+|that\s+)?(?:app|application)\s+(?:that\s+)?(?:you|i)\s+(?:just\s+)?(?:closed|quit|exited)\b"
    r"|\b(?:reopen|re-open|open|bring\s+back|relaunch)\s+"
    r"(?:the\s+)?last(?:\s+closed|\s+quit)?\s+(?:app|application)\b"
    r")",
    re.IGNORECASE,
)

# --- recover_trash ---
_RECOVER_GO_TO_TRASH_RE = re.compile(
    r"\b(?:go\s+to|open|check)\s+(?:the\s+|my\s+)?(?:trash|trash\s*can|bin)\b"
    r".*?\b(?:recover|restore|put\s+back|bring\s+back|untrash|get\s+back)\b",
    re.IGNORECASE,
)
_RECOVER_TRASH_RE = re.compile(
    r"(?:"
    r"\b(?:recover|restore|put\s+back|bring\s+back|get\s+back)\s+"
    r"(?:the\s+|that\s+|my\s+)?(?:last\s+)?(?:deleted\s+|trashed\s+)?(?:file|item|document|folder|thing)\b"
    r"(?:\s+(?:that\s+)?(?:you|i)\s+(?:just\s+)?(?:deleted|trashed|removed))?"
    r"|\b(?:recover|restore|put\s+back|bring\s+back)\s+(?:the\s+|that\s+)?(?:file|item|document|folder)?\s*"
    r"(?:that\s+)?(?:you|i)\s+(?:just\s+)?(?:deleted|trashed)\b"
    r"|\b(?:restore|recover)\s+(?:.+?\s+)?from\s+(?:the\s+|my\s+)?(?:trash|trash\s*can|bin)\b"
    r"|\buntrash(?:\s+(?P<untrash_target>.+))?\b"
    r")",
    re.IGNORECASE,
)
_RECOVER_NAMED_FROM_TRASH_RE = re.compile(
    r"\b(?:restore|recover|put\s+back|bring\s+back|get\s+back|untrash)\s+"
    r"(?P<name>[^\r\n/]{1,160}?)\s+from\s+(?:the\s+|my\s+)?(?:trash|trash\s*can|bin)\b",
    re.IGNORECASE,
)
_RECOVER_AFTER_VERB_NAME_RE = re.compile(
    r"\b(?:recover|restore|untrash)\s+(?P<name>[^\r\n/]{1,160})$",
    re.IGNORECASE,
)
_GENERIC_RECOVER_NOUNS: frozenset[str] = frozenset(
    {
        "it",
        "that",
        "this",
        "file",
        "the file",
        "my file",
        "a file",
        "last file",
        "the last file",
        "the last deleted file",
        "last deleted file",
        "the deleted file",
        "deleted file",
        "the file i deleted",
        "the file you deleted",
        "the file i just deleted",
        "the file you just deleted",
        "file i just deleted",
        "file you just deleted",
        "item",
        "the item",
        "the last item",
        "everything",
    }
)
_GENERIC_RECOVER_RE = re.compile(
    r"^(?:"
    r"it|that|this|everything"
    r"|(?:the\s+|that\s+|my\s+|a\s+)?(?:last\s+)?(?:deleted\s+|trashed\s+|removed\s+)?"
    r"(?:file|item|document|folder|thing)"
    r"(?:\s+(?:that\s+)?(?:you|i)\s+(?:just\s+)?(?:deleted|trashed|removed))?"
    r"|(?:what|the\s+one)\s+(?:you|i)\s+(?:just\s+)?(?:deleted|trashed|removed)"
    r")$",
    re.IGNORECASE,
)
_PENDING_CHOICE_ORDINAL_RE = re.compile(
    r"^(?:(?:restore|recover|pick|choose|select)\s+)?(?:the\s+)?"
    r"(?:(?P<ord>first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th|last)(?:\s+(?:one|file|item))?"
    r"|(?:number|option|#)\s*(?P<num>[1-9])|(?P<bare_num>[1-9]))$",
    re.IGNORECASE,
)
_PENDING_CHOICE_UNRELATED_PREFIX_RE = re.compile(
    r"^(?:open|go\s+to|scroll|take|make|capture|write|message|text|draft|"
    r"new\s+tab|close|reload|refresh|delete|what|undo|put\s+it\s+back|revert|reopen|page)\b",
    re.IGNORECASE,
)

# --- undo_last ---
_UNDO_LAST_RE = re.compile(
    r"^(?:undo(?:\s+(?:that|it|this|last|my\s+last\s+action|the\s+last\s+action))?|"
    r"put\s+it\s+back|revert\s+(?:that|it|last\s+action))$",
    re.IGNORECASE,
)

# --- take_screenshot ---
_TAKE_SCREENSHOT_RE = re.compile(
    r"(?:"
    r"\b(?:take|make|capture|grab|snap|save)\s+(?:a\s+|an\s+|the\s+)?screen\s*shot\b"
    r"|\bcapture\s+(?:my\s+|the\s+)?(?:screen|window)\b"
    r"|\bscreen\s*shot\s+(?:this(?:\s+window)?|the\s+screen|my\s+screen|now)\b"
    r"|^screen\s*shot$"
    r")",
    re.IGNORECASE,
)
_SCREENSHOT_OPEN_AFTER_RE = re.compile(
    r"\b(?:and\s+(?:open|show|view|preview)\s+(?:it|that|the\s+screen\s*shot))\b",
    re.IGNORECASE,
)
_SCREENSHOT_WINDOW_ONLY_RE = re.compile(r"\bthis\s+window\b", re.IGNORECASE)

# --- play_web_result ---
_ORDINALS: dict[str, int] = {
    "first": 1,
    "1st": 1,
    "1": 1,
    "top": 1,
    "one": 1,
    "second": 2,
    "2nd": 2,
    "2": 2,
    "third": 3,
    "3rd": 3,
    "3": 3,
    "fourth": 4,
    "4th": 4,
    "4": 4,
    "fifth": 5,
    "5th": 5,
    "5": 5,
}
_PLAY_WEB_RESULT_RE = re.compile(
    r"^(?:play|open|click|watch|select|start)\s+"
    r"(?:(?:the\s+)?(?P<ord>first|1st|top|second|2nd|third|3rd|fourth|4th|fifth|5th)\s+"
    r"(?P<noun>one|video|result|link|hit|item|clip)|"
    r"(?P<noun2>video|result|link)\s+(?:number\s+)?(?P<num>[1-5]))$",
    re.IGNORECASE,
)

# --- web_media (YouTube / web video player controls; NEVER hijacks Spotify) ---
_WEB_MEDIA_PATTERNS: tuple[tuple[str, str, str, re.Pattern[str], bool], ...] = (
    (
        "toggle_play",
        "k",
        "Toggled video playback.",
        re.compile(
            r"^(?:pause|play|resume|unpause|toggle)\s+(?:the\s+|this\s+)?video$",
            re.IGNORECASE,
        ),
        False,  # explicit "video" — never hijacks Spotify
    ),
    (
        "mute_video",
        "m",
        "Toggled video mute.",
        re.compile(
            r"^(?:mute|unmute)\s+(?:the\s+|this\s+)?video$",
            re.IGNORECASE,
        ),
        False,  # explicit "video" — never hijacks Spotify
    ),
    (
        "next_video",
        "shift+n",
        "Skipping to next video.",
        re.compile(
            r"^(?:(?:play|go\s+to|skip\s+to)\s+)?(?:the\s+)?next\s+video$",
            re.IGNORECASE,
        ),
        False,  # explicit "video" — never hijacks Spotify
    ),
    (
        "fullscreen",
        "f",
        "Toggled fullscreen.",
        re.compile(
            r"^(?:(?:enter|exit|leave|toggle|go)\s+)?full\s*screen(?:\s+(?:the\s+|this\s+)?video)?$",
            re.IGNORECASE,
        ),
        True,  # requires YouTube context unless "video" is present
    ),
    (
        "skip_forward",
        "l",
        "Skipping forward.",
        re.compile(
            r"^(?:skip\s+(?:forward|ahead)|fast\s+forward|jump\s+forward|forward\s+10\s+seconds?)(?:\s+(?:the\s+|this\s+)?video)?$",
            re.IGNORECASE,
        ),
        True,
    ),
    (
        "rewind",
        "j",
        "Rewinding.",
        re.compile(
            r"^(?:rewind(?:\s+10\s+seconds?)?|go\s+back\s+10\s+seconds?|skip\s+back|jump\s+back)(?:\s+(?:the\s+|this\s+)?video)?$",
            re.IGNORECASE,
        ),
        True,
    ),
    (
        "captions",
        "c",
        "Toggled captions.",
        re.compile(
            r"^(?:(?:turn\s+on|turn\s+off|toggle|enable|disable|show|hide)\s+)?(?:closed\s+)?(?:captions|subtitles)(?:\s+(?:on|off))?$",
            re.IGNORECASE,
        ),
        True,
    ),
)

# --- smart_scroll ---
_SCROLL_REGION_TOKEN = (
    r"sidebar|side\s+bar|chats?|channels?|dms?|direct\s+messages?|"
    r"threads?|messages?|left\s+(?:pane|side)|right\s+(?:pane|side)"
)
_SMART_SCROLL_EDGE_RE = re.compile(
    r"\b(?:scroll|go|jump)\s+(?:all\s+the\s+way\s+)?to\s+(?:the\s+)?(?P<edge>top|bottom)\b"
    r"|\bscroll\s+all\s+the\s+way\s+(?P<edge_dir>up|down)\b",
    re.IGNORECASE,
)
_SMART_SCROLL_MORE_RE = re.compile(
    r"^(?:scroll\s+(?:more|further|again)|keep\s+scrolling)$",
    re.IGNORECASE,
)
_SMART_SCROLL_PAGE_RE = re.compile(r"^page\s+(?P<dir>up|down)$", re.IGNORECASE)
_SMART_SCROLL_MAIN_RE = re.compile(
    rf"\bscroll\b(?:\s+(?:the\s+)?(?P<pre_region>{_SCROLL_REGION_TOKEN}))?"
    r"(?:\s+(?P<pre_mod>way|a\s+lot|a\s+bit|a\s+little|slightly|further))?"
    r"\s+(?P<dir>up|down|left|right)\b"
    rf"(?:\s+(?:on\s+|in\s+)?(?:the\s+)?(?P<post_region>{_SCROLL_REGION_TOKEN}))?"
    r"(?:\s+(?P<post_mod>a\s+lot|way\s+more|a\s+bit|a\s+little|slightly|more|further|far))?",
    re.IGNORECASE,
)
_SMART_SCROLL_REGION_ONLY_RE = re.compile(
    rf"^scroll\s+(?:the\s+)?(?P<region>{_SCROLL_REGION_TOKEN})"
    r"(?:\s+(?P<mod>a\s+lot|a\s+bit|a\s+little|more|further))?$",
    re.IGNORECASE,
)

# --- open_web_site (G10, G13) ---
_OPEN_WEB_IN_BROWSER_RE = re.compile(
    r"^(?:open|go\s+to|launch|visit)\s+(?:the\s+)?(?P<site>.+?)\s+"
    r"(?:in|on|with)\s+(?:the\s+)?(?P<browser>browser|web\s+browser|chrome|google\s+chrome|"
    r"safari|arc|firefox|brave(?:\s+browser)?)$",
    re.IGNORECASE,
)
_OPEN_WEB_BARE_RE = re.compile(
    r"^(?:open|go\s+to|visit)\s+(?:the\s+)?(?P<site>[A-Za-z0-9][A-Za-z0-9 ._-]{0,80})$",
    re.IGNORECASE,
)
_DOMAIN_LIKE_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z]{2,})+$")

# --- draft_message (G12) ---
_DRAFT_LEADING_APP_RE = re.compile(
    r"^(?:in|on)\s+(?P<app>telegram|slack|whatsapp|messages|imessage)[\s,]+(?P<rest>.+)$",
    re.IGNORECASE,
)
_DRAFT_TRAILING_APP_RE = re.compile(
    r"\s+(?:in|on)\s+(?P<app>telegram|slack|whatsapp|messages|imessage)$",
    re.IGNORECASE,
)
_DRAFT_EXPLICIT_RE = re.compile(
    r"^(?:write\s+to|message|draft\s+(?:a\s+)?message\s+to|text)\s+"
    r"(?P<contact>.+?)\s+(?:that|saying)\s+(?P<msg>.+)$",
    re.IGNORECASE,
)
_DRAFT_TEXT_SHORT_RE = re.compile(
    r"^text\s+(?P<contact>saved\s+messages|[A-Za-z][A-Za-z0-9._-]{1,30})\s+(?P<msg>.+)$",
    re.IGNORECASE,
)
_DRAFT_CONTACT_ONLY_RE = re.compile(
    r"^(?:write\s+to|message|draft\s+(?:a\s+)?message\s+to|text)\s+"
    r"(?P<contact>[A-Za-z][A-Za-z0-9 ._-]{0,40})$",
    re.IGNORECASE,
)
_DRAFT_LEADING_MY_RE = re.compile(r"^my\s+", re.IGNORECASE)
_KINSHIP_CONTACT_RE = re.compile(
    r"^my\s+(?P<rel>mom|mum|mother|dad|father|wife|husband|brother|sister|partner)$",
    re.IGNORECASE,
)

# --- browser_nav ---
_BROWSER_NAV_PATTERNS: tuple[tuple[str, re.Pattern[str], bool], ...] = (
    ("reopen_tab", re.compile(
        r"\b(?:reopen|re-open|restore|bring\s+back)\s+(?:the\s+|my\s+)?(?:last\s+)?(?:closed\s+)?tab"
        r"(?:\s+(?:that\s+)?(?:i|you)\s+(?:just\s+)?closed)?\b",
        re.IGNORECASE,
    ), False),
    ("new_tab", re.compile(r"^(?:open\s+(?:a\s+)?)?new\s+tab$", re.IGNORECASE), False),
    ("close_tab", re.compile(r"^close\s+(?:this\s+|the\s+|current\s+)?tab$", re.IGNORECASE), False),
    ("next_tab", re.compile(
        r"^(?:(?:go\s+to|switch\s+to)\s+)?(?:the\s+)?next\s+tab$",
        re.IGNORECASE,
    ), False),
    ("prev_tab", re.compile(
        r"^(?:(?:go\s+to|switch\s+to)\s+)?(?:the\s+)?(?:previous|prev|last)\s+tab$",
        re.IGNORECASE,
    ), False),
    ("reload", re.compile(
        r"^(?:reload|refresh)(?:\s+(?:this\s+|the\s+)?(?:page|tab|website|site))?$",
        re.IGNORECASE,
    ), False),
    ("copy_url", re.compile(
        r"^copy\s+(?:this\s+|the\s+|current\s+)?(?:url|link|address|page\s+url|page\s+link)$",
        re.IGNORECASE,
    ), False),
    ("back", re.compile(r"^go\s+back(?:\s+a\s+page)?$", re.IGNORECASE), True),
    ("forward", re.compile(r"^go\s+forward(?:\s+a\s+page)?$", re.IGNORECASE), True),
)

_BROWSER_NAV_KEYS: dict[str, str] = {
    "new_tab": "cmd+t",
    "close_tab": "cmd+w",
    "reopen_tab": "cmd+shift+t",
    "next_tab": "ctrl+tab",
    "prev_tab": "ctrl+shift+tab",
    "reload": "cmd+r",
    "back": "cmd+[",
    "forward": "cmd+]",
}

# --- relative_volume (G29) ---
_REL_VOL_LARGE_MOD_RE = re.compile(
    r"\b(?:a\s+lot|much|way(?:\s+(?:up|down))?)\b",
    re.IGNORECASE,
)
_REL_VOL_UP_RE = re.compile(
    r"^(?:"
    r"(?:make\s+(?:it|the\s+volume|the\s+sound|the\s+audio)\s+)?"
    r"(?:(?:a\s+bit|a\s+little|slightly|much|a\s+lot|way)\s+)?louder"
    r"|turn\s+(?:it|the\s+volume|volume|the\s+sound|the\s+audio)\s+"
    r"(?:way\s+)?up(?:\s+(?:a\s+bit|a\s+little|slightly|a\s+lot|way\s+up))?"
    r"|turn\s+up\s+(?:the\s+)?(?:volume|sound|audio)(?:\s+(?:a\s+bit|a\s+little|slightly|a\s+lot))?"
    r"|volume\s+(?:way\s+)?up(?:\s+(?:a\s+bit|a\s+little|slightly|a\s+lot))?"
    r"|(?:raise|increase|bump\s+up)\s+(?:the\s+)?(?:volume|sound|audio)"
    r"(?:\s+(?:a\s+bit|a\s+little|slightly|a\s+lot))?"
    r")$",
    re.IGNORECASE,
)
_REL_VOL_DOWN_RE = re.compile(
    r"^(?:"
    r"(?:make\s+(?:it|the\s+volume|the\s+sound|the\s+audio)\s+)?"
    r"(?:(?:a\s+bit|a\s+little|slightly|much|a\s+lot|way)\s+)?(?:quieter|softer)"
    r"|make\s+(?:it|the\s+volume|the\s+sound|the\s+audio)\s+"
    r"(?:(?:a\s+bit|a\s+little|slightly|much|a\s+lot|way)\s+)?lower"
    r"|turn\s+(?:it|the\s+volume|volume|the\s+sound|the\s+audio)\s+"
    r"(?:way\s+)?down(?:\s+(?:a\s+bit|a\s+little|slightly|a\s+lot|way\s+down))?"
    r"|turn\s+down\s+(?:the\s+)?(?:volume|sound|audio)(?:\s+(?:a\s+bit|a\s+little|slightly|a\s+lot))?"
    r"|volume\s+(?:way\s+)?down(?:\s+(?:a\s+bit|a\s+little|slightly|a\s+lot))?"
    r"|(?:lower|decrease)\s+(?:the\s+)?(?:volume|sound|audio)"
    r"(?:\s+(?:a\s+bit|a\s+little|slightly|a\s+lot))?"
    r")$",
    re.IGNORECASE,
)

# --- shortcut_action (G30: universal front-app-agnostic keyboard & window shortcuts) ---
_SHORTCUT_ACTION_PATTERNS: tuple[tuple[str, str, str, re.Pattern[str]], ...] = (
    # Edit shortcuts
    ("select_all", "cmd+a", "Selected all.", re.compile(r"^select\s+(?:all|everything)$", re.IGNORECASE)),
    ("copy", "cmd+c", "Copied.", re.compile(r"^copy(?:\s+(?:that|this|it))?$", re.IGNORECASE)),
    ("cut", "cmd+x", "Cut.", re.compile(r"^cut(?:\s+(?:that|this|it))?$", re.IGNORECASE)),
    ("paste", "cmd+v", "Pasted.", re.compile(r"^paste(?:\s+(?:it|that|this))?$", re.IGNORECASE)),
    (
        "save",
        "cmd+s",
        "Saved.",
        re.compile(
            r"^save(?:\s+(?:this|it|the\s+file|this\s+file|file|document|this\s+document))?$",
            re.IGNORECASE,
        ),
    ),
    (
        "find",
        "cmd+f",
        "Opened find.",
        re.compile(r"^find(?:\s+(?:on|in)\s+(?:this\s+|the\s+)?page)?$", re.IGNORECASE),
    ),
    ("redo", "cmd+shift+z", "Redid that.", re.compile(r"^redo(?:\s+(?:that|it|this))?$", re.IGNORECASE)),
    # Single keys (strictly anchored so "delete <file>" stays delete_file_confirm!)
    (
        "press_enter",
        "return",
        "Pressed enter.",
        re.compile(r"^(?:press|hit)\s+(?:enter|return)$", re.IGNORECASE),
    ),
    (
        "press_escape",
        "escape",
        "Pressed escape.",
        re.compile(r"^(?:(?:press|hit)\s+)?(?:escape|esc)$", re.IGNORECASE),
    ),
    ("press_tab", "tab", "Pressed tab.", re.compile(r"^(?:press|hit)\s+tab$", re.IGNORECASE)),
    (
        "press_space",
        "space",
        "Pressed space.",
        re.compile(r"^(?:press|hit)\s+space(?:\s*bar)?$", re.IGNORECASE),
    ),
    (
        "press_delete",
        "delete",
        "Pressed delete.",
        re.compile(r"^(?:(?:press|hit)\s+backspace|backspace|(?:press|hit)\s+delete)$", re.IGNORECASE),
    ),
    # Windows & system shortcuts
    (
        "minimize",
        "cmd+m",
        "Minimized window.",
        re.compile(r"^minimize(?:\s+(?:this\s+|the\s+)?window|\s+it)?$", re.IGNORECASE),
    ),
    (
        "fullscreen",
        "ctrl+cmd+f",
        "Toggled full screen.",
        re.compile(r"^(?:(?:enter|exit|leave|toggle)\s+)?full\s*screen$", re.IGNORECASE),
    ),
    (
        "next_window",
        "cmd+grave",
        "Switched window.",
        re.compile(
            r"^(?:(?:switch\s+to\s+(?:the\s+)?)?next\s+window|switch\s+window|other\s+window)$",
            re.IGNORECASE,
        ),
    ),
    (
        "prev_window",
        "cmd+shift+grave",
        "Switched to previous window.",
        re.compile(
            r"^(?:switch\s+to\s+(?:the\s+)?)?(?:previous|prev)\s+window$",
            re.IGNORECASE,
        ),
    ),
    (
        "new_window",
        "cmd+n",
        "Opened new window.",
        re.compile(r"^(?:open\s+(?:a\s+)?)?new\s+window$", re.IGNORECASE),
    ),
    (
        "close_window",
        "cmd+w",
        "Closed window.",
        re.compile(r"^close\s+(?:this\s+|the\s+|current\s+)?window$", re.IGNORECASE),
    ),
    (
        "lock_screen",
        "ctrl+cmd+q",
        "Locked screen.",
        re.compile(
            r"^lock\s+(?:(?:the\s+|my\s+)?screen|(?:my\s+|the\s+)?mac|(?:my\s+|the\s+)?computer)$",
            re.IGNORECASE,
        ),
    ),
    ("zoom_in", "cmd+=", "Zoomed in.", re.compile(r"^zoom\s+in$", re.IGNORECASE)),
    ("zoom_out", "cmd+-", "Zoomed out.", re.compile(r"^zoom\s+out$", re.IGNORECASE)),
    (
        "text_bigger",
        "cmd+=",
        "Made text bigger.",
        re.compile(
            r"^(?:"
            r"make\s+(?:the\s+|this\s+)?(?:text|font)(?:\s+size)?\s+"
            r"(?:(?:a\s+(?:bit|little)\s+)?(?:bigger|larger))"
            r"|(?:increase|enlarge)\s+(?:the\s+|this\s+)?(?:text|font)(?:\s+size)?"
            r"|(?:bigger|larger)\s+(?:text|font)(?:\s+size)?"
            r")$",
            re.IGNORECASE,
        ),
    ),
    (
        "text_smaller",
        "cmd+-",
        "Made text smaller.",
        re.compile(
            r"^(?:"
            r"make\s+(?:the\s+|this\s+)?(?:text|font)(?:\s+size)?\s+"
            r"(?:(?:a\s+(?:bit|little)\s+)?smaller)"
            r"|(?:decrease|reduce|shrink)\s+(?:the\s+|this\s+)?(?:text|font)(?:\s+size)?"
            r"|smaller\s+(?:text|font)(?:\s+size)?"
            r")$",
            re.IGNORECASE,
        ),
    ),
    (
        "reset_zoom",
        "cmd+0",
        "Reset zoom.",
        re.compile(r"^(?:reset\s+zoom|zoom\s+reset|actual\s+size)$", re.IGNORECASE),
    ),
)

_CLOSE_ALL_WINDOWS_RE = re.compile(
    r"^close\s+(?:all(?:\s+of)?(?:\s+the)?\s+(?:(?P<app1>[A-Za-z0-9][A-Za-z0-9 ._+-]{0,40})\s+)?windows|"
    r"every\s+(?:(?P<app2>[A-Za-z0-9][A-Za-z0-9 ._+-]{0,40})\s+)?window)$",
    re.IGNORECASE,
)
_CLOSE_ALL_WINDOW_GENERIC_WORDS: frozenset[str] = frozenset(
    {"open", "the", "my", "current", "these", "active", "visible"}
)

# --- local_datetime (N20 & L24: offline local date/day/time) ---
_LOCAL_DATE_RE = re.compile(
    r"^(?:"
    r"what(?:'s|\u2019s|\s+is)\s+(?:the\s+)?(?:current\s+)?(?:date|day)(?:\s+(?:today|is\s+it|of\s+the\s+week))?"
    r"|what(?:'s|\u2019s|\s+is)\s+today(?:'s|\u2019s)?\s+(?:date|day)"
    r"|what\s+(?:date|day)\s+is\s+(?:it|today)(?:\s+today)?"
    r"|tell\s+me\s+(?:the\s+|today(?:'s|\u2019s)?\s+)(?:date|day)(?:\s+today)?"
    r")$",
    re.IGNORECASE,
)
_LOCAL_TIME_RE = re.compile(
    r"^(?:"
    r"what\s+time\s+is\s+it(?:\s+(?:now|right\s+now))?"
    r"|what(?:'s|\u2019s|\s+is)\s+the\s+(?:current\s+)?time(?:\s+(?:now|right\s+now))?"
    r"|tell\s+me\s+the\s+(?:current\s+)?time"
    r")$",
    re.IGNORECASE,
)

# --- switch_back_app (R19: deterministic app switch-back) ---
_SWITCH_BACK_APP_RE = re.compile(
    r"^(?:go\s+back\s+to|switch\s+back\s+to|return\s+to|back\s+to)\s+"
    r"(?P<app>[a-z0-9][a-z0-9 ._-]{1,30})$",
    re.IGNORECASE,
)
_SWITCH_BACK_EXCLUDED: frozenset[str] = frozenset(
    {
        "downloads",
        "downloads folder",
        "trash",
        "the trash",
        "trashcan",
        "trash can",
        "bin",
        "recycle bin",
        "desktop",
        "desktop folder",
        "documents",
        "documents folder",
        "pictures",
        "pictures folder",
        "applications",
        "applications folder",
        "home",
        "home folder",
        "movies",
        "movies folder",
        "recents",
        "recent files",
        "files",
        "my files",
        "top",
        "the top",
        "bottom",
        "the bottom",
        "start",
        "the start",
        "beginning",
        "the beginning",
        "previous page",
        "the previous page",
        "last page",
        "the last page",
        "page",
        "the page",
        "previous tab",
        "the previous tab",
        "last tab",
        "the last tab",
        "previous window",
        "the previous window",
        "previous app",
        "the previous app",
        "normal",
        "default",
        "sleep",
        "work",
    }
)
_SWITCH_BACK_EXCLUDED_WORD_RE = re.compile(
    r"\b(?:page|tab|window|folder|wallpaper|background|top|bottom|beginning|start|"
    r"previous|last|old|original|downloads|trash|trashcan|desktop|documents|recents)\b",
    re.IGNORECASE,
)

_HIDE_CURRENT_APP_RE = re.compile(
    r"^hide\s+(?:this\s+app|the\s+app|app|this\s+window|the\s+window|window|it)$",
    re.IGNORECASE,
)
_HIDE_NAMED_APP_RE = re.compile(
    r"^hide\s+(?P<app>[A-Za-z0-9][A-Za-z0-9 ._+-]{0,60})$",
    re.IGNORECASE,
)
_HIDE_NON_APP_TARGETS: frozenset[str] = frozenset(
    {
        "captions",
        "subtitles",
        "closed captions",
        "sidebar",
        "toolbar",
        "dock",
        "menu bar",
        "menubar",
        "notifications",
        "all",
        "everything",
        "others",
        "other apps",
    }
)
_CANONICAL_APP_NAMES: dict[str, str] = {
    "arc": "Arc",
    "brave": "Brave Browser",
    "brave browser": "Brave Browser",
    "calculator": "Calculator",
    "calendar": "Calendar",
    "chrome": "Google Chrome",
    "cursor": "Cursor",
    "discord": "Discord",
    "facetime": "FaceTime",
    "finder": "Finder",
    "firefox": "Firefox",
    "google chrome": "Google Chrome",
    "imessage": "Messages",
    "iterm": "iTerm2",
    "iterm2": "iTerm2",
    "keynote": "Keynote",
    "mail": "Mail",
    "maps": "Maps",
    "messages": "Messages",
    "music": "Music",
    "notes": "Notes",
    "numbers": "Numbers",
    "obsidian": "Obsidian",
    "pages": "Pages",
    "photos": "Photos",
    "preview": "Preview",
    "reminders": "Reminders",
    "safari": "Safari",
    "slack": "Slack",
    "spotify": "Spotify",
    "telegram": "Telegram",
    "terminal": "Terminal",
    "textedit": "TextEdit",
    "visual studio code": "Visual Studio Code",
    "vs code": "Visual Studio Code",
    "vscode": "Visual Studio Code",
    "warp": "Warp",
    "whatsapp": "WhatsApp",
    "xcode": "Xcode",
    "zoom": "zoom.us",
}

# --- direct_type (G43: deterministic typing into focused field) ---
_DIRECT_TYPE_RE = re.compile(
    r"^(?:type|write|enter|dictate)"
    r"(?:\s+(?:a\s+)?(?P<nl>new\s+line|line))?"
    r"(?:\s+(?:saying|that\s+says|with\s+text)|\s*:)?"
    r"\s+(?P<text>.+)$",
    re.IGNORECASE,
)
_DIRECT_TYPE_SUBMIT_SUFFIX_RE = re.compile(
    r"(?:,?\s+and\s+(?:press|hit)\s+(?:enter|return)|,?\s+and\s+submit)\s*$",
    re.IGNORECASE,
)
_EDITABLE_TEXT_ROLES: frozenset[str] = frozenset(
    {
        "axtextfield",
        "axtextarea",
        "axsearchfield",
        "axcombobox",
        "textfield",
        "textarea",
        "searchfield",
        "combobox",
    }
)
_DIRECT_TYPE_MESSAGING_GUARD_RE = re.compile(
    r"^(?:"
    r"write\s+to\b"
    r"|write\s+(?!a\s+(?:new\s+)?line\b)(?!new\s+line\b)(?!line\b)"
    r"[a-z][a-z0-9._-]{0,30}\s+(?:that|saying)\b"
    r")",
    re.IGNORECASE,
)
_DIRECT_TYPE_ARTIFACT_GUARD_RE = re.compile(
    r"^write\s+(?:me\s+)?(?:(?:a|an|the|my|new)\s+)?"
    r"(?:note|notes|email|e-mail|mail|reminder|message|letter|memo|"
    r"document|doc|file|event|todo|to-do|task|reply)\b",
    re.IGNORECASE,
)
_DIRECT_TYPE_MODE_GUARD_RE = re.compile(
    r"^enter\s+(?:full\s*screen|fullscreen)\b",
    re.IGNORECASE,
)
# 29.11 live: "type Instagram in App Store" typed "Instagram in App Store" blind. A trailing "in/into <app>"
# names the app to bring forward first, only when <app> is a known or installed app ("type I live in Berlin" stays).
_DIRECT_TYPE_IN_APP_RE = re.compile(
    r"^(?P<body>.+?)\s+(?:in|into|inside)\s+(?:the\s+)?(?P<app>[A-Za-z][\w .&'+-]{0,40}?)(?:\s+app)?\s*[.!]?$",
    re.IGNORECASE,
)
# Roles that take keyboard text even when the AX snapshot shows no editable field (web content, Electron).
_TEXT_ACCEPTING_FOCUS_ROLES: frozenset[str] = frozenset({"axwebarea", "webarea"})
# A focused element of these roles swallows keystrokes (type-select in a sidebar, a list): never type blind into it.
_KEY_SWALLOWING_FOCUS_ROLES: frozenset[str] = frozenset(
    {"axoutline", "outline", "axlist", "list", "axtable", "table", "axrow", "row", "axcell", "cell",
     "axbutton", "button", "axcollection"}
)
DIRECT_TYPE_APP_SETTLE_SEC = 0.35


def _direct_type_app_installed(name: str) -> bool:
    for root in (pathlib.Path("/Applications"), pathlib.Path.home() / "Applications",
                 pathlib.Path("/System/Applications"), pathlib.Path("/System/Applications/Utilities")):
        if (root / f"{name}.app").exists():
            return True
    return False


direct_type_app_installed: Callable[[str], bool] = _direct_type_app_installed  # test seam


def _resolve_direct_type_app(raw: str) -> str | None:
    """'app store' -> 'App Store' when it names a known or installed app, else None."""
    clean = " ".join(strip_invisible_and_control(raw).strip().split())
    if not clean or len(clean) > 40:
        return None
    low = clean.lower()
    if low in _CANONICAL_APP_NAMES:
        return _CANONICAL_APP_NAMES[low]
    for cand in dict.fromkeys((clean, clean.title(), " ".join(w[:1].upper() + w[1:] for w in clean.split()))):
        if direct_type_app_installed(cand):
            return cand
    return None


def _direct_type_el(el: Any, key: str) -> Any:
    return el.get(key) if isinstance(el, Mapping) else getattr(el, key, None)


def pick_direct_type_target(screen_elements: Sequence[Any] | None) -> tuple[str | None, str]:
    """Where 'type X' goes: (ref, how). how: 'focused' | 'search_field' | 'only_field' | 'keyboard' | 'blocked' | 'none'.

    1. a focused editable field; 2. a focused web area / Electron content keeps the keyboard (type_raw);
    3. the app's one search field, else its one text field (App Store: focus sits on the sidebar outline);
    4. a focused list / outline / button with no field to target is 'blocked' (keys would be swallowed);
    5. nothing known -> 'none' (type_raw, unverified).
    """
    focused_ref = _find_focused_editable_ref(screen_elements)
    if focused_ref is not None:
        return focused_ref, "focused"
    if not screen_elements:
        return None, "keyboard"
    focused_roles: list[str] = []
    search: list[str] = []
    editable: list[str] = []
    for el in screen_elements:
        ref, role, title, enabled, focused = _extract_screen_el_fields(el)
        role_low = role.lower()
        if focused:
            focused_roles.append(role_low)
        if not enabled or not _AX_REF_RE.fullmatch(ref) or role_low not in _EDITABLE_TEXT_ROLES:
            continue
        if bool(_direct_type_el(el, "secure")) or bool(_direct_type_el(el, "is_secure")):
            continue
        label = " ".join(
            str(_direct_type_el(el, k) or "") for k in ("title", "label", "placeholder", "description")
        ) or title
        editable.append(ref)
        if _is_search_element(role, label):
            search.append(ref)
    if any(r in _TEXT_ACCEPTING_FOCUS_ROLES for r in focused_roles):
        return None, "keyboard"
    if len(search) == 1:
        return search[0], "search_field"
    if not search and len(editable) == 1:
        return editable[0], "only_field"
    if any(r in _KEY_SWALLOWING_FOCUS_ROLES for r in focused_roles):
        return None, "blocked"
    return None, "none"

# --- G9: AX content-link filtering for YouTube / Google search results ---
_AX_REF_RE = re.compile(r"^e[1-9][0-9]*$")
_WEB_NAV_CHROME_TITLES: frozenset[str] = frozenset(
    {
        "home",
        "shorts",
        "subscriptions",
        "you",
        "history",
        "sign in",
        "log in",
        "search",
        "skip navigation",
        "back",
        "forward",
        "reload",
        "refresh",
        "youtube",
        "youtube home",
        "google",
        "images",
        "videos",
        "news",
        "shopping",
        "maps",
        "more",
        "tools",
        "settings",
        "privacy",
        "terms",
        "about",
        "help",
        "feedback",
        "all",
        "filters",
        "filter",
        "watch later",
        "library",
        "liked videos",
        "trending",
        "music",
        "gaming",
        "live",
        "podcasts",
        "courses",
        "sports",
        "learning",
        "create",
        "notifications",
        "apps",
        "google apps",
        "gmail",
        "account",
        "menu",
        "guide",
        "close",
        "dismiss",
        "accept all",
        "reject all",
        "next",
        "previous",
    }
)
_WEB_DURATION_TITLE_RE = re.compile(r"^\d{1,2}(?::\d{2}){1,2}$")
_WEB_VIEWS_TITLE_RE = re.compile(r"^\d[\d.,]*[kmb]?\s+views?$", re.IGNORECASE)
_WEB_HANDLE_TITLE_RE = re.compile(r"^@[\w.-]+$")

# --- open_folder ---
_OPEN_FOLDER_RE = re.compile(
    r"^(?:open|go\s+to|show(?:\s+me)?)\s+(?:my\s+|the\s+)?"
    r"(?P<target>files|finder(?:\s+window)?|downloads(?:\s+folder)?|desktop(?:\s+folder)?|"
    r"documents(?:\s+folder)?|pictures(?:\s+folder)?|applications(?:\s+folder)?|"
    r"home(?:\s+folder)?|trash(?:\s*can)?|(?:recycle\s+)?bin|recents|recent\s+files|"
    r"movies(?:\s+folder)?|music(?:\s+folder)?)$",
    re.IGNORECASE,
)

# --- delete_file_confirm ---
_DELETE_FILE_RE = re.compile(
    r"^(?:"
    r"delete\s+(?:the\s+file\s+|file\s+)?(?P<del_target>.+?)"
    r"|(?:move|put|send)\s+(?:the\s+file\s+|file\s+)?(?P<move_target>.+?)\s+(?:to|in|into)\s+(?:the\s+)?(?:trash|trash\s*can|bin)"
    r"|trash\s+(?:the\s+file\s+|file\s+)?(?P<trash_target>.+?)"
    r")$",
    re.IGNORECASE,
)


def _clean_utterance_preserve_case(utterance: str) -> str:
    if not isinstance(utterance, str):
        return ""
    cleaned = unicodedata.normalize("NFC", strip_invisible_and_control(utterance)[:MAX_UTTERANCE_CHARS])
    cleaned = _WHITESPACE_RE.sub(" ", cleaned).strip()
    cleaned = _TRAILING_PUNCT_RE.sub("", cleaned).strip()
    cleaned = _LEADING_WRAPPER_RE.sub("", cleaned).strip()
    cleaned = _TRAILING_POLITE_RE.sub("", cleaned).strip()
    cleaned = _TRAILING_PUNCT_RE.sub("", cleaned).strip()
    return cleaned


def _normalize_utterance(utterance: str) -> str:
    return _clean_utterance_preserve_case(utterance).lower()


def _strip_surrounding_quotes(text: str) -> str:
    s = text.strip()
    pairs = {('"','"' ), ("'", "'"), ("`", "`"), ("\u201c", "\u201d"), ("\u2018", "\u2019")}
    while len(s) >= 2 and (s[0], s[-1]) in pairs:
        s = s[1:-1].strip()
    return s


def _extract_recover_target_name(
    raw_clean: str,
    *,
    allow_after_verb: bool = False,
    untrash_target: str = "",
) -> str:
    """Extract an explicit Unicode filename from a recover/restore utterance, or '' if generic."""
    cand = ""
    named_match = _RECOVER_NAMED_FROM_TRASH_RE.search(raw_clean)
    if named_match:
        cand = named_match.group("name").strip()
    elif allow_after_verb:
        after_match = _RECOVER_AFTER_VERB_NAME_RE.search(raw_clean)
        if after_match:
            cand = after_match.group("name").strip()
    elif untrash_target:
        cand = untrash_target.strip()

    cand = _strip_surrounding_quotes(cand)
    if not cand:
        return ""

    low = cand.lower()
    if low in _GENERIC_RECOVER_NOUNS or _GENERIC_RECOVER_RE.fullmatch(low):
        return ""

    # Strip leading "the file " / "file " wrapper before an explicit filename
    for prefix in ("the file ", "my file ", "file "):
        if low.startswith(prefix):
            rest = _strip_surrounding_quotes(cand[len(prefix):])
            if rest and rest.lower() not in _GENERIC_RECOVER_NOUNS and not _GENERIC_RECOVER_RE.fullmatch(rest.lower()):
                return rest

    return cand


def _resolve_pending_trash_choice(
    normalized: str,
    choices: Sequence[Mapping[str, Any]],
) -> dict[str, Any] | None:
    """Resolve a follow-up disambiguation utterance strictly against `pending_trash_choices`."""
    if not choices or not normalized:
        return None
    if _PENDING_CHOICE_UNRELATED_PREFIX_RE.search(normalized):
        return None

    ord_match = _PENDING_CHOICE_ORDINAL_RE.fullmatch(normalized)
    if ord_match:
        ord_tok = (ord_match.group("ord") or "").lower()
        num_tok = ord_match.group("num") or ord_match.group("bare_num") or ""
        idx: int | None = None
        if ord_tok == "last":
            idx = len(choices) - 1
        elif ord_tok in _ORDINALS:
            idx = _ORDINALS[ord_tok] - 1
        elif num_tok.isdigit():
            idx = int(num_tok) - 1
        if idx is not None and 0 <= idx < len(choices):
            return dict(choices[idx])
        return None

    # Strip short conversational wrappers ("the June one", "restore report-June.txt")
    stripped = re.sub(
        r"^(?:(?:restore|recover|pick|choose|select)\s+)?(?:the\s+)?",
        "",
        normalized,
        flags=re.IGNORECASE,
    )
    stripped = re.sub(r"\s+(?:one|file|item)$", "", stripped, flags=re.IGNORECASE).strip()
    stripped = _strip_surrounding_quotes(stripped)
    if not stripped or len(stripped.split()) > 6:
        return None

    needle = _norm_filename(stripped)
    if not needle:
        return None

    # 1. Exact NFC-casefold match on filename or stem
    exact = [
        dict(c)
        for c in choices
        if _norm_filename(str(c.get("name", ""))) == needle
        or _norm_filename(pathlib.Path(str(c.get("name", ""))).stem) == needle
    ]
    if len(exact) == 1:
        return exact[0]

    # 2. Unique substring / token match
    tokens = [tok for tok in needle.split() if tok]
    partial = [
        dict(c)
        for c in choices
        if needle in _norm_filename(str(c.get("name", "")))
        or (len(tokens) > 1 and all(tok in _norm_filename(str(c.get("name", ""))) for tok in tokens))
    ]
    if len(partial) == 1:
        return partial[0]

    return None


def _resolve_web_service(
    raw_site: str,
    *,
    explicit_browser: bool,
) -> tuple[str, str, str] | None:
    """Resolve a site name or known shortcut to `(site_key, display_name, url)`."""
    key = _WHITESPACE_RE.sub(" ", raw_site.strip().lower())
    if not key:
        return None

    # 1. Known URL shortcuts (G13)
    if key in _KNOWN_URL_SHORTCUTS:
        disp, url = _KNOWN_URL_SHORTCUTS[key]
        return (key, disp, url)

    # 2. Exact known web service match
    if key in KNOWN_WEB_SERVICES:
        if not explicit_browser and key in _NATIVE_APP_GUARD_NAMES:
            return None
        disp, url = KNOWN_WEB_SERVICES[key]
        return (key, disp, url)

    # 3. Direct domain when user explicitly asked to open in browser
    if explicit_browser and _DOMAIN_LIKE_RE.fullmatch(key):
        return (key, key, f"https://{key}")

    # 4. Fuzzy match against known web services
    if not explicit_browser:
        if key in _NATIVE_APP_GUARD_NAMES or len(key) < 5:
            return None
        fuzzy_pool = [k for k in KNOWN_WEB_SERVICES if len(k) >= 4]
        cutoff = 0.74
    else:
        fuzzy_pool = list(KNOWN_WEB_SERVICES.keys())
        cutoff = 0.72

    close = difflib.get_close_matches(key, fuzzy_pool, n=1, cutoff=cutoff)
    if close:
        matched_key = close[0]
        disp, url = KNOWN_WEB_SERVICES[matched_key]
        return (matched_key, disp, url)

    return None


def _detect_draft_message_intent(
    raw_clean: str,
    normalized: str,
    *,
    utterance: str,
    front_app: str,
) -> DesktopIntent | None:
    """Detect safe messaging draft intents for Telegram, Slack, WhatsApp, or Messages."""
    explicit_app = ""
    working = raw_clean

    lead_m = _DRAFT_LEADING_APP_RE.match(working)
    if lead_m:
        explicit_app = lead_m.group("app").strip().lower()
        working = lead_m.group("rest").strip()

    contact = ""
    message = ""
    match = _DRAFT_EXPLICIT_RE.match(working) or _DRAFT_TEXT_SHORT_RE.match(working)
    if match:
        contact = match.group("contact").strip()
        message = match.group("msg").strip()
        if not contact or not message:
            return None
    else:
        contact_only_m = _DRAFT_CONTACT_ONLY_RE.match(working)
        if not contact_only_m:
            return None
        contact = contact_only_m.group("contact").strip()
        message = ""
        if not contact:
            return None

    # Optional "in telegram" / "in slack" attached to contact or trailing end of message
    if not explicit_app:
        c_app = _DRAFT_TRAILING_APP_RE.search(contact)
        if c_app:
            explicit_app = c_app.group("app").strip().lower()
            contact = contact[: c_app.start()].strip()
    if not explicit_app and message:
        m_app = _DRAFT_TRAILING_APP_RE.search(message)
        if m_app:
            explicit_app = m_app.group("app").strip().lower()
            message = message[: m_app.start()].strip()

    if not contact:
        return None
    if match and not message:
        return None

    # Strip leading possessive "my " from contact ("my mom" -> "mom")
    kin_m = _KINSHIP_CONTACT_RE.fullmatch(contact)
    if kin_m:
        contact = kin_m.group("rel")
    elif _DRAFT_LEADING_MY_RE.match(contact):
        stripped_contact = _DRAFT_LEADING_MY_RE.sub("", contact).strip()
        if stripped_contact:
            contact = stripped_contact

    front_low = str(front_app or "").strip().lower()
    is_saved_messages = contact.lower() == "saved messages"

    if explicit_app and explicit_app in _MESSAGING_APP_SPECS:
        target_app, search_shortcut = _MESSAGING_APP_SPECS[explicit_app]
    elif is_saved_messages:
        target_app, search_shortcut = _MESSAGING_APP_SPECS["telegram"]
    elif front_low in _MESSAGING_APP_SPECS:
        target_app, search_shortcut = _MESSAGING_APP_SPECS[front_low]
    else:
        return None

    spoken_ack = (
        f"Draft ready for {contact} — want me to send it?"
        if message
        else f"What would you like to write to {contact}?"
    )

    return DesktopIntent(
        action="draft_message",
        sub_action=target_app.lower(),
        params={
            "app": target_app,
            "search_shortcut": search_shortcut,
            "contact": contact,
            "message": message,
            "explicit_app": bool(explicit_app or is_saved_messages),
        },
        spoken_ack=spoken_ack,
        confirm_required=False,
        raw_utterance=utterance,
        normalized_utterance=normalized,
    )


def _is_browser_front(front_app: str) -> bool:
    return str(front_app or "").strip().lower() in BROWSER_APP_NAMES


def _url_site_kind(url: str) -> str:
    low = str(url or "").strip().lower()
    if "youtube.com" in low or "youtu.be" in low:
        return "youtube"
    if "google." in low and ("/search" in low or "q=" in low):
        return "google"
    return ""


def _extract_search_query_from_url(url: str) -> str:
    """Extract `search_query=` or `q=` query param from a YouTube/Google search URL."""
    raw = str(url or "").strip()
    if not raw:
        return ""
    try:
        parsed = urllib.parse.urlparse(raw)
        qs = urllib.parse.parse_qs(parsed.query)
    except ValueError:
        return ""
    for key in ("search_query", "q"):
        vals = qs.get(key)
        if vals:
            q = strip_invisible_and_control(str(vals[0] or "")).strip()
            if q:
                return q
    return ""


def _parse_volume_settings_output(raw: str) -> tuple[int, bool] | None:
    """Parse macOS `get volume settings` output (`'40,true'`, `'40, ,, true'`, etc.)."""
    text = strip_invisible_and_control(str(raw or "")).strip()
    if not text:
        return None
    vol_m = re.search(r"\b(\d{1,3})\b", text)
    if not vol_m:
        return None
    vol = max(0, min(100, int(vol_m.group(1))))
    muted_m = re.search(r"\b(true|false)\b", text, re.IGNORECASE)
    muted = bool(muted_m and muted_m.group(1).lower() == "true")
    return (vol, muted)


def _detect_relative_volume_intent(
    normalized: str,
    *,
    utterance: str,
) -> DesktopIntent | None:
    """Detect deterministic relative volume adjustments (G29); never intercepts absolutes."""
    if not normalized or re.search(r"\d", normalized):
        return None
    if _REL_VOL_UP_RE.fullmatch(normalized):
        direction = "up"
    elif _REL_VOL_DOWN_RE.fullmatch(normalized):
        direction = "down"
    else:
        return None
    magnitude = 25 if _REL_VOL_LARGE_MOD_RE.search(normalized) else 10
    delta = magnitude if direction == "up" else -magnitude
    return DesktopIntent(
        action="relative_volume",
        sub_action=direction,
        params={"direction": direction, "delta": delta},
        spoken_ack="Adjusting volume.",
        confirm_required=False,
        raw_utterance=utterance,
        normalized_utterance=normalized,
    )


def _canonicalize_hide_app_name(raw_app: str) -> str:
    clean = strip_invisible_and_control(raw_app).strip()
    if not clean:
        return ""
    low = clean.lower()
    if low in _CANONICAL_APP_NAMES:
        return _CANONICAL_APP_NAMES[low]
    if clean == low:
        return clean.title()
    return clean


def _detect_local_datetime_intent(
    normalized: str,
    *,
    utterance: str,
) -> DesktopIntent | None:
    """Detect offline local date, day, or time questions (N20 & L24)."""
    if not normalized:
        return None
    if _LOCAL_DATE_RE.fullmatch(normalized):
        return DesktopIntent(
            action="local_datetime",
            sub_action="date",
            params={"kind": "date"},
            spoken_ack="",
            confirm_required=False,
            raw_utterance=utterance,
            normalized_utterance=normalized,
        )
    if _LOCAL_TIME_RE.fullmatch(normalized):
        return DesktopIntent(
            action="local_datetime",
            sub_action="time",
            params={"kind": "time"},
            spoken_ack="",
            confirm_required=False,
            raw_utterance=utterance,
            normalized_utterance=normalized,
        )
    return None


def _detect_switch_back_app_intent(
    raw_clean: str,
    normalized: str,
    *,
    utterance: str,
) -> DesktopIntent | None:
    """Detect deterministic app switch-back commands like 'Go back to Slack.' (R19)."""
    if not raw_clean or not normalized:
        return None
    m = _SWITCH_BACK_APP_RE.fullmatch(raw_clean)
    if not m:
        return None
    raw_app = m.group("app").strip()
    low_app = _WHITESPACE_RE.sub(" ", raw_app.lower()).strip()
    if not low_app:
        return None
    if low_app in _SWITCH_BACK_EXCLUDED or _SWITCH_BACK_EXCLUDED_WORD_RE.search(low_app):
        return None
    if low_app.startswith(("the ", "my ")):
        return None
    if low_app in KNOWN_WEB_SERVICES and low_app not in _CANONICAL_APP_NAMES:
        return None
    if not _APP_NAME_SAFE_RE.fullmatch(raw_app):
        return None
    canonical_app = _canonicalize_hide_app_name(raw_app)
    return DesktopIntent(
        action="switch_back_app",
        sub_action=canonical_app.lower(),
        params={"app": canonical_app},
        spoken_ack=f"Switched back to {canonical_app}.",
        confirm_required=False,
        raw_utterance=utterance,
        normalized_utterance=normalized,
    )


def _detect_shortcut_action_intent(
    raw_clean: str,
    normalized: str,
    *,
    utterance: str,
) -> DesktopIntent | None:
    """Detect universal front-app-agnostic keyboard & window shortcuts (G30)."""
    for sub_action, keys, ack, pattern in _SHORTCUT_ACTION_PATTERNS:
        if pattern.fullmatch(normalized):
            params: dict[str, Any] = {"keys": keys}
            if sub_action == "minimize":
                params["layout"] = "minimize"
            return DesktopIntent(
                action="shortcut_action",
                sub_action=sub_action,
                params=params,
                spoken_ack=ack,
                confirm_required=False,
                raw_utterance=utterance,
                normalized_utterance=normalized,
            )

    close_all_m = _CLOSE_ALL_WINDOWS_RE.fullmatch(raw_clean)
    if close_all_m:
        raw_target = str(close_all_m.group("app1") or close_all_m.group("app2") or "").strip()
        canonical_app = ""
        if raw_target and raw_target.lower() not in _CLOSE_ALL_WINDOW_GENERIC_WORDS:
            if not _APP_NAME_SAFE_RE.fullmatch(raw_target):
                return None
            canonical_app = _canonicalize_hide_app_name(raw_target)
        return DesktopIntent(
            action="shortcut_action",
            sub_action="close_all_windows",
            params={"keys": "cmd+alt+w", "app": canonical_app},
            spoken_ack=(
                f"Closed all {canonical_app} windows." if canonical_app else "Closed all windows."
            ),
            confirm_required=False,
            raw_utterance=utterance,
            normalized_utterance=normalized,
        )

    if _HIDE_CURRENT_APP_RE.fullmatch(normalized):
        return DesktopIntent(
            action="shortcut_action",
            sub_action="hide_app",
            params={"keys": "cmd+h", "app": ""},
            spoken_ack="Hid app.",
            confirm_required=False,
            raw_utterance=utterance,
            normalized_utterance=normalized,
        )

    hide_named_m = _HIDE_NAMED_APP_RE.fullmatch(raw_clean)
    if hide_named_m:
        raw_target = hide_named_m.group("app").strip()
        low_target = raw_target.lower()
        if low_target not in _HIDE_NON_APP_TARGETS and _APP_NAME_SAFE_RE.fullmatch(raw_target):
            canonical_app = _canonicalize_hide_app_name(raw_target)
            return DesktopIntent(
                action="shortcut_action",
                sub_action="hide_app",
                params={"keys": "cmd+h", "app": canonical_app},
                spoken_ack=f"Hid {canonical_app}.",
                confirm_required=False,
                raw_utterance=utterance,
                normalized_utterance=normalized,
            )

    return None


def _detect_direct_type_intent(
    raw_clean: str,
    normalized: str,
    *,
    utterance: str,
) -> DesktopIntent | None:
    """Detect deterministic typing into the focused field (G43) with strict non-collision guards."""
    if not raw_clean or not normalized:
        return None
    if _DIRECT_TYPE_MESSAGING_GUARD_RE.search(normalized):
        return None
    if _DIRECT_TYPE_ARTIFACT_GUARD_RE.search(normalized):
        return None
    if _DIRECT_TYPE_MODE_GUARD_RE.search(normalized):
        return None

    m = _DIRECT_TYPE_RE.fullmatch(raw_clean)
    if not m:
        return None

    nl_tok = str(m.group("nl") or "").strip().lower()
    raw_body = str(m.group("text") or "").strip()
    submit = False
    sub_m = _DIRECT_TYPE_SUBMIT_SUFFIX_RE.search(raw_body)
    if sub_m:
        candidate_body = raw_body[: sub_m.start()].strip()
        if candidate_body:
            raw_body = candidate_body
            submit = True

    target_app = ""
    app_m = _DIRECT_TYPE_IN_APP_RE.fullmatch(raw_body)
    if app_m:
        resolved_app = _resolve_direct_type_app(app_m.group("app"))
        if resolved_app:
            target_app = resolved_app
            raw_body = app_m.group("body").strip()

    raw_text = _strip_surrounding_quotes(raw_body)
    if not raw_text:
        return None

    prepend_newline = bool(nl_tok and "new" in nl_tok)
    final_text = f"\n{raw_text}" if prepend_newline else raw_text

    params: dict[str, Any] = {"text": final_text, "new_line": prepend_newline, "submit": submit}
    if target_app:
        params["app"] = target_app
    return DesktopIntent(
        action="direct_type",
        sub_action="new_line" if prepend_newline else "type",
        params=params,
        spoken_ack="Typed that in.",
        confirm_required=False,
        raw_utterance=utterance,
        normalized_utterance=normalized,
    )


def _extract_screen_el_fields(el: Any) -> tuple[str, str, str, bool, bool]:
    """Extract `(ref, role, title, enabled, focused)` from a ScreenElement or dict."""
    if isinstance(el, Mapping):
        ref = str(el.get("ref") or "").strip()
        role = str(el.get("role") or "").strip()
        raw_title = el.get("title") or el.get("label") or ""
        title = strip_invisible_and_control(str(raw_title)).strip()
        enabled = bool(el.get("enabled", True))
        focused = bool(el.get("focused", False))
        return (ref, role, title, enabled, focused)
    ref = str(getattr(el, "ref", "") or "").strip()
    role = str(getattr(el, "role", "") or "").strip()
    raw_title = getattr(el, "title", "") or getattr(el, "label", "") or ""
    title = strip_invisible_and_control(str(raw_title)).strip()
    enabled = bool(getattr(el, "enabled", True))
    focused = bool(getattr(el, "focused", False))
    return (ref, role, title, enabled, focused)


def _find_focused_editable_ref(screen_elements: Sequence[Any] | None) -> str | None:
    """Return the first valid `eN` ref for a focused editable text field/area/combo box."""
    if not screen_elements:
        return None
    for el in screen_elements:
        ref, role, _title, enabled, focused = _extract_screen_el_fields(el)
        if focused and enabled and _AX_REF_RE.fullmatch(ref) and role.lower() in _EDITABLE_TEXT_ROLES:
            return ref
    return None


def _is_search_element(role: str, title: str) -> bool:
    role_low = role.lower()
    if role_low in {"axsearchfield", "searchfield"}:
        return True
    if role_low in _EDITABLE_TEXT_ROLES:
        title_low = title.lower()
        return "search" in title_low or "find" in title_low
    return False


def _find_messaging_contact_ref(
    screen_elements: Sequence[Any] | None,
    contact: str,
) -> str | None:
    """Find a clickable chat/contact item matching `contact` in AX `screen_elements`."""
    if not screen_elements or not contact:
        return None
    needle = _DRAFT_LEADING_MY_RE.sub("", strip_invisible_and_control(contact).strip()).strip().lower()
    if not needle:
        return None

    skip_roles = _EDITABLE_TEXT_ROLES | {"axscrollarea", "scrollarea", "axsecuretextfield"}
    exact_ref: str | None = None
    leading_ref: str | None = None
    word_ref: str | None = None
    leading_re = re.compile(rf"^{re.escape(needle)}\b", re.IGNORECASE)
    word_re = re.compile(rf"\b{re.escape(needle)}\b", re.IGNORECASE)

    for el in screen_elements:
        ref, role, title, enabled, _focused = _extract_screen_el_fields(el)
        if not enabled or not _AX_REF_RE.fullmatch(ref) or not title:
            continue
        role_low = role.lower()
        if role_low in skip_roles or _is_search_element(role, title):
            continue
        cand_low = _WHITESPACE_RE.sub(" ", title.lower()).strip()
        if cand_low in {"send", "send now", "messages", "chats", "search"}:
            continue
        if cand_low == needle:
            exact_ref = ref
            break
        if leading_ref is None and leading_re.search(cand_low):
            leading_ref = ref
        elif word_ref is None and word_re.search(cand_low):
            word_ref = ref

    return exact_ref or leading_ref or word_ref


def _find_messaging_search_ref(screen_elements: Sequence[Any] | None) -> str | None:
    """Find a search input field in AX `screen_elements` (`AXSearchField` or Search/Find input)."""
    if not screen_elements:
        return None
    fallback_ref: str | None = None
    for el in screen_elements:
        ref, role, title, enabled, _focused = _extract_screen_el_fields(el)
        if not enabled or not _AX_REF_RE.fullmatch(ref):
            continue
        role_low = role.lower()
        if role_low in {"axsearchfield", "searchfield"}:
            return ref
        if fallback_ref is None and _is_search_element(role, title):
            fallback_ref = ref
    return fallback_ref


def _find_messaging_composer_ref(screen_elements: Sequence[Any] | None) -> str | None:
    """Find a message composer field in AX `screen_elements` (skipping search inputs)."""
    if not screen_elements:
        return None
    composer_keywords = ("message", "write", "reply", "chat", "compose")
    focused_ref: str | None = None
    titled_ref: str | None = None
    textarea_ref: str | None = None

    for el in screen_elements:
        ref, role, title, enabled, focused = _extract_screen_el_fields(el)
        if not enabled or not _AX_REF_RE.fullmatch(ref):
            continue
        role_low = role.lower()
        if role_low not in _EDITABLE_TEXT_ROLES or _is_search_element(role, title):
            continue
        if focused and focused_ref is None:
            focused_ref = ref
        title_low = title.lower()
        if titled_ref is None and any(tok in title_low for tok in composer_keywords):
            titled_ref = ref
        if textarea_ref is None and role_low in {"axtextarea", "textarea"}:
            textarea_ref = ref

    return focused_ref or titled_ref or textarea_ref


def _select_web_result_ax_candidates(
    screen_elements: Sequence[Any] | None,
    site: str,
) -> list[tuple[str, str]]:
    """Return ordered `(ref, title)` clickable web-result AX links skipping browser chrome/nav."""
    if not screen_elements:
        return []
    candidates: list[tuple[str, str]] = []
    seen_titles: set[str] = set()
    link_roles = {"axlink", "link"}

    for el in screen_elements:
        ref, role, title, enabled, _focused = _extract_screen_el_fields(el)
        if not enabled or not _AX_REF_RE.fullmatch(ref):
            continue
        if role.lower() not in link_roles:
            continue
        if len(title) < 4:
            continue
        low = _WHITESPACE_RE.sub(" ", title.lower()).strip()
        if low in _WEB_NAV_CHROME_TITLES:
            continue
        if _WEB_DURATION_TITLE_RE.fullmatch(low) or _WEB_VIEWS_TITLE_RE.fullmatch(low):
            continue
        if _WEB_HANDLE_TITLE_RE.fullmatch(low):
            continue
        if low in seen_titles:
            continue
        seen_titles.add(low)
        candidates.append((ref, title))
    return candidates


def _find_focused_element_ref(screen_elements: Sequence[Any] | None) -> str | None:
    """Return the first valid `eN` ref marked `focused=True` in `screen_elements`, if any."""
    if not screen_elements:
        return None
    for el in screen_elements:
        ref, _role, _title, enabled, focused = _extract_screen_el_fields(el)
        if focused and enabled and _AX_REF_RE.fullmatch(ref):
            return ref
    return None


def _is_undo_entry_eligible(
    entry: Mapping[str, Any],
    *,
    now: float,
    front_app: str,
) -> bool:
    """Check G35 time-window (<= 60s) and front-app scope for episodic ledger undo."""
    entry_ts = float(entry.get("ts", 0.0) or 0.0)
    if entry_ts > 0.0 and (now - entry_ts) > UNDO_LEDGER_MAX_AGE_SEC:
        return False

    kind = str(entry.get("kind") or "").strip().lower()
    payload = entry.get("undo_payload")
    payload_map = payload if isinstance(payload, Mapping) else {}

    # Trash-delete and app-reopen undos remain valid regardless of current front_app within 60s
    if kind in {"delete_file", "trash_app", "close_app", "quit_app"}:
        return True

    front_low = str(front_app or "").strip().lower()
    recorded_app = str(payload_map.get("browser") or payload_map.get("app") or "").strip().lower()

    if kind in {"close_tab", "browser_nav"}:
        if not front_low:
            return True
        if recorded_app:
            return front_low == recorded_app
        return _is_browser_front(front_app)

    if recorded_app:
        return not front_low or front_low == recorded_app
    return True


def _resolve_folder_key(target: str) -> tuple[str, pathlib.Path]:
    key = _WHITESPACE_RE.sub(" ", target.strip().lower()).replace(" folder", "").strip()
    home = pathlib.Path.home()
    mapping: dict[str, tuple[str, pathlib.Path]] = {
        "files": ("home", home),
        "finder": ("finder", home),
        "finder window": ("finder", home),
        "home": ("home", home),
        "downloads": ("downloads", home / "Downloads"),
        "desktop": ("desktop", home / "Desktop"),
        "documents": ("documents", home / "Documents"),
        "pictures": ("pictures", home / "Pictures"),
        "applications": ("applications", pathlib.Path("/Applications")),
        "trash": ("trash", home / ".Trash"),
        "trashcan": ("trash", home / ".Trash"),
        "trash can": ("trash", home / ".Trash"),
        "bin": ("trash", home / ".Trash"),
        "recycle bin": ("trash", home / ".Trash"),
        "movies": ("movies", home / "Movies"),
        "music": ("music", home / "Music"),
    }
    if key in {"recents", "recent files"}:
        canned = pathlib.Path(
            "/System/Library/CoreServices/Finder.app/Contents/Resources/"
            "MyLibraries/myDocuments.cannedSearch"
        )
        return ("recents", canned if canned.exists() else home)
    return mapping.get(key, ("home", home))


def _map_scroll_region(raw_region: str | None) -> str:
    if not raw_region:
        return "main"
    low = raw_region.strip().lower()
    if any(
        tok in low
        for tok in ("sidebar", "side bar", "chat", "channel", "dm", "direct message", "left")
    ):
        return "sidebar"
    if any(tok in low for tok in ("right", "thread")):
        return "right"
    return "main"


# ---------------------------------------------------------------------------
# System Settings panes (`settings_pane`): 0 model calls, pane URL + verified window title.
# IDs verified read-only on macOS 26.5.2 (ExtensionKit appex CFBundleIdentifier and
# System Settings.app Contents/Resources/Sidebar.plist; General lives in the app itself).
# ---------------------------------------------------------------------------

# (display name, pane id, spoken aliases, opens from anywhere without "settings")
SETTINGS_PANES: tuple[tuple[str, str, tuple[str, ...], bool], ...] = (
    ("Bluetooth", "com.apple.BluetoothSettings", ("bluetooth", "blue tooth"), True),
    ("Wi-Fi", "com.apple.wifi-settings-extension", ("wifi", "wi fi", "wireless"), True),
    ("VPN", "com.apple.NetworkExtensionSettingsUI.NESettingsUIExtension", ("vpn",), True),
    ("Network", "com.apple.Network-Settings.extension", ("network",), True),
    ("Battery", "com.apple.Battery-Settings.extension", ("battery", "energy saver"), True),
    ("Sound", "com.apple.Sound-Settings.extension", ("sound",), False),
    ("Displays", "com.apple.Displays-Settings.extension", ("displays", "display"), True),
    ("Notifications", "com.apple.Notifications-Settings.extension", ("notifications",), False),
    ("Focus", "com.apple.Focus-Settings.extension", ("focus",), False),
    ("Privacy & Security", "com.apple.settings.PrivacySecurity.extension",
     ("privacy and security", "privacy", "security and privacy"), True),
    ("Appearance", "com.apple.Appearance-Settings.extension", ("appearance",), False),
    ("Desktop & Dock", "com.apple.Desktop-Settings.extension", ("desktop and dock", "dock"), True),
    ("Wallpaper", "com.apple.Wallpaper-Settings.extension", ("wallpaper",), False),
    ("Keyboard", "com.apple.Keyboard-Settings.extension", ("keyboard",), False),
    ("Trackpad", "com.apple.Trackpad-Settings.extension", ("trackpad",), True),
    ("Mouse", "com.apple.Mouse-Settings.extension", ("mouse",), False),
    ("General", "com.apple.systempreferences.GeneralSettings", ("general",), False),
    ("Software Update", "com.apple.Software-Update-Settings.extension",
     ("software update", "software updates"), True),
    ("Storage", "com.apple.settings.Storage", ("storage",), False),
    ("Lock Screen", "com.apple.Lock-Screen-Settings.extension", ("lock screen",), False),
    ("Control Center", "com.apple.ControlCenter-Settings.extension",
     ("control center", "control centre"), True),
    ("Users & Groups", "com.apple.Users-Groups-Settings.extension",
     ("users and groups",), True),
    ("Screen Time", "com.apple.Screen-Time-Settings.extension", ("screen time",), True),
    ("Siri", "com.apple.Siri-Settings.extension", ("siri", "apple intelligence and siri"), False),
    ("Accessibility", "com.apple.Accessibility-Settings.extension", ("accessibility",), False),
    ("Login Items", "com.apple.LoginItems-Settings.extension",
     ("login items", "login items and extensions", "startup items"), True),
    ("Date & Time", "com.apple.Date-Time-Settings.extension", ("date and time", "date time"), True),
    ("Sharing", "com.apple.Sharing-Settings.extension", ("sharing",), False),
)
SETTINGS_PANE_URL_PREFIX = "x-apple.systempreferences:"
_SETTINGS_APP_NAMES = frozenset({"system settings", "system preferences", "settings"})
_PANE_ALIAS_TO_INDEX: dict[str, int] = {
    alias: idx for idx, (_name, _pid, aliases, _anywhere) in enumerate(SETTINGS_PANES) for alias in aliases
}
_PANE_ALIAS_ALT = "|".join(sorted((re.escape(a) for a in _PANE_ALIAS_TO_INDEX), key=len, reverse=True))
_PANE_VERB = r"(?:open|show(?:\s+me)?|go\s+to|switch\s+to|take\s+me\s+to|bring\s+up|navigate\s+to|jump\s+to|launch|pull\s+up)"
_PANE_SUFFIX = r"(?:settings|setting|preferences|prefs|pane|panel|page|section|tab)"
# "open (the|my) <pane> (settings)" / "<pane> settings" / "(go to) settings <pane>" / "<pane>" alone
_SETTINGS_PANE_RE = re.compile(
    rf"^(?:(?P<verb>{_PANE_VERB})\s+)?(?:the\s+|my\s+)?"
    rf"(?:(?P<pre>system\s+settings|settings|preferences)\s+(?:for\s+|to\s+)?(?:the\s+)?)?"
    rf"(?P<pane>{_PANE_ALIAS_ALT})"
    rf"(?:\s+(?P<suf>{_PANE_SUFFIX}))?"
    rf"(?:\s+(?:in|on)\s+(?:system\s+)?settings)?$"
)
_SETTINGS_TOGGLE_WORD_RE = re.compile(r"\b(?:on|off|enable|disable|toggle|turn|switch\s+(?:on|off)|connect|disconnect)\b")


def _settings_pane_text(normalized: str) -> str:
    s = normalized.replace("&", " and ").replace("-", " ").replace("\u2011", " ")
    s = re.sub(r"[^\w\s]", " ", s)
    return _WHITESPACE_RE.sub(" ", s).strip()


def match_settings_pane(normalized: str, *, front_app: str = "") -> tuple[str, str] | None:
    """Map a normalized utterance to (pane display name, pane id), or None.

    "open <pane> settings" works from anywhere; "open/go to/show <pane>" works from anywhere for the
    unambiguous panes (Bluetooth, Wi-Fi, VPN, ...) and for every pane while System Settings is front;
    a pane name alone ("bluetooth") works for the unambiguous panes. Toggles ("turn bluetooth off")
    never match: they stay on `system_toggle`.
    """
    s = _settings_pane_text(normalized)
    if not s or _SETTINGS_TOGGLE_WORD_RE.search(s):
        return None
    m = _SETTINGS_PANE_RE.match(s)
    if m is None:
        return None
    name, pane_id, _aliases, anywhere = SETTINGS_PANES[_PANE_ALIAS_TO_INDEX[m.group("pane")]]
    settings_front = front_app.strip().lower() in _SETTINGS_APP_NAMES
    explicit = bool(m.group("pre")) or (m.group("suf") or "").startswith(("setting", "pref", "pane", "panel"))
    if m.group("suf") and not explicit and not settings_front:
        return None  # "show the battery page" outside Settings: leave it to the other routes
    if explicit or settings_front:
        return name, pane_id
    verb = m.group("verb") or ""
    if anywhere and not re.match(r"(?:go|switch|jump|navigate)\b", verb):
        return name, pane_id  # "open bluetooth", "bluetooth"; "go to network" in a browser is not a pane
    return None


def settings_pane_url(pane_id: str) -> str:
    return f"{SETTINGS_PANE_URL_PREFIX}{pane_id}"


def _title_key(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", _settings_pane_text(text.lower()))


def settings_title_matches(pane_name: str, window_title: str) -> bool:
    """True when the System Settings window title shows this pane ("Wi‑Fi", "Login Items & Extensions")."""
    want, got = _title_key(pane_name), _title_key(window_title)
    return bool(want and got) and (want in got or got in want)




def detect_desktop_intent(
    utterance: str,
    *,
    episodic: EpisodicContext | None = None,
    front_app: str = "",
    active_url: str = "",
) -> DesktopIntent | None:
    """Detect a deterministic everyday macOS voice intent without hijacking other modules."""
    if not isinstance(utterance, str) or not utterance.strip():
        return None
    raw_clean = _clean_utterance_preserve_case(utterance)
    normalized = raw_clean.lower()
    if not normalized:
        return None

    # 0a. System Settings panes ("open bluetooth", "go to the VPN" in Settings): pane URL, 0 model calls.
    #     Before the wallpaper guard so "open wallpaper settings" reaches its pane.
    pane = match_settings_pane(normalized, front_app=front_app)
    if pane is not None:
        return DesktopIntent(
            action="settings_pane",
            sub_action=pane[1],
            params={"pane": pane[0], "pane_id": pane[1], "url": settings_pane_url(pane[1])},
            spoken_ack=f"Opening {pane[0]} settings.",
            raw_utterance=utterance,
            normalized_utterance=normalized,
        )

    # 0. Never collide with camera_and_wallpaper intents
    if _CAMERA_WALLPAPER_GUARD_RE.search(normalized):
        return None

    # 0b. Pending Trash disambiguation follow-up (G19, within 120s)
    if episodic is not None:
        pending_choices = episodic.get_active_pending_trash_choices(
            max_age_sec=PENDING_TRASH_CHOICES_TTL_SEC
        )
        if pending_choices:
            # Only consume a stand-alone refusal while this exact question is pending.
            if normalized in {"no", "nope", "nah", "neither", "cancel", "cancel that", "stop",
                              "abort", "never mind", "nevermind", "forget it", "nein", "abbrechen"}:
                return DesktopIntent(action="recover_trash", sub_action="cancel_choice",
                                     raw_utterance=utterance, normalized_utterance=normalized)
            chosen = _resolve_pending_trash_choice(normalized, pending_choices)
            if chosen is not None:
                return DesktopIntent(
                    action="recover_trash",
                    sub_action="disambiguate",
                    params={
                        "open_trash_first": False,
                        "target_name": str(chosen.get("name") or ""),
                        "exact_trash_path": str(chosen.get("trash_path") or ""),
                        "expected_original_path": str(chosen.get("original_path") or ""),
                        "expected_inode": chosen.get("inode"),
                        "only_apps": False,
                    },
                    spoken_ack=f"Restoring {chosen.get('name', 'file')} from Trash.",
                    raw_utterance=utterance,
                    normalized_utterance=normalized,
                )

    # 1. Read-only episodic status questions (`what_did_you_do`)
    if _WHAT_TRASH_RE.search(normalized):
        return DesktopIntent(
            action="what_did_you_do",
            sub_action="trash_contents",
            raw_utterance=utterance,
            normalized_utterance=normalized,
        )
    if _WHAT_CLOSED_APP_RE.search(normalized):
        return DesktopIntent(
            action="what_did_you_do",
            sub_action="last_closed_app",
            raw_utterance=utterance,
            normalized_utterance=normalized,
        )
    if _WHAT_LAST_FILE_RE.search(normalized):
        return DesktopIntent(
            action="what_did_you_do",
            sub_action="last_file",
            raw_utterance=utterance,
            normalized_utterance=normalized,
        )
    if _WHAT_LAST_SEARCH_RE.search(normalized):
        return DesktopIntent(
            action="what_did_you_do",
            sub_action="last_search",
            raw_utterance=utterance,
            normalized_utterance=normalized,
        )
    if _WHAT_DID_YOU_DO_RE.search(normalized):
        return DesktopIntent(
            action="what_did_you_do",
            sub_action="last_action",
            raw_utterance=utterance,
            normalized_utterance=normalized,
        )

    # 1b. Offline local date / day / time (`local_datetime`, N20 & L24)
    local_dt_intent = _detect_local_datetime_intent(normalized, utterance=utterance)
    if local_dt_intent is not None:
        return local_dt_intent

    # 2. Reopen recently deleted or closed app (`reopen_app`)
    if _REOPEN_TRASHED_APP_RE.search(normalized):
        return DesktopIntent(
            action="reopen_app",
            sub_action="trashed",
            params={"prefer_trashed": True},
            spoken_ack="Restoring and reopening that app.",
            raw_utterance=utterance,
            normalized_utterance=normalized,
        )
    if _REOPEN_CLOSED_APP_RE.search(normalized):
        return DesktopIntent(
            action="reopen_app",
            sub_action="closed",
            params={"prefer_trashed": False},
            spoken_ack="Reopening your last app.",
            raw_utterance=utterance,
            normalized_utterance=normalized,
        )

    # 3. Recover file/item from Trash (`recover_trash`)
    if _RECOVER_GO_TO_TRASH_RE.search(normalized):
        target_name = _extract_recover_target_name(raw_clean, allow_after_verb=True)
        return DesktopIntent(
            action="recover_trash",
            sub_action="open_and_recover",
            params={"open_trash_first": True, "target_name": target_name, "only_apps": False},
            spoken_ack="Opening Trash and recovering your file.",
            raw_utterance=utterance,
            normalized_utterance=normalized,
        )
    rec_match = _RECOVER_TRASH_RE.search(normalized)
    if rec_match:
        untrash_raw = ""
        if rec_match.groupdict().get("untrash_target"):
            m_untrash = re.search(r"\buntrash\s+(?P<t>.+)$", raw_clean, re.IGNORECASE)
            untrash_raw = m_untrash.group("t").strip() if m_untrash else str(rec_match.group("untrash_target")).strip()
        target_name = _extract_recover_target_name(raw_clean, untrash_target=untrash_raw)
        return DesktopIntent(
            action="recover_trash",
            sub_action="recover",
            params={"open_trash_first": False, "target_name": target_name, "only_apps": False},
            spoken_ack="Recovering that from Trash.",
            raw_utterance=utterance,
            normalized_utterance=normalized,
        )

    # 4. Undo last action (`undo_last`)
    if _UNDO_LAST_RE.fullmatch(normalized):
        return DesktopIntent(
            action="undo_last",
            spoken_ack="Undoing that.",
            raw_utterance=utterance,
            normalized_utterance=normalized,
        )

    # 5. Take screenshot (`take_screenshot`)
    if _TAKE_SCREENSHOT_RE.search(normalized):
        open_after = bool(_SCREENSHOT_OPEN_AFTER_RE.search(normalized))
        window_only = bool(_SCREENSHOT_WINDOW_ONLY_RE.search(normalized))
        return DesktopIntent(
            action="take_screenshot",
            sub_action="open_after" if open_after else "capture",
            params={"open_after": open_after, "window_only": window_only},
            spoken_ack="Captured your screenshot!",
            raw_utterance=utterance,
            normalized_utterance=normalized,
        )

    # 6. Play/open Nth web search result (`play_web_result`) — STRICTLY gated on web context
    web_match = _PLAY_WEB_RESULT_RE.fullmatch(normalized)
    if web_match:
        url_site = _url_site_kind(active_url)
        recent_search = (
            episodic.last_search
            if (episodic is not None and episodic.has_recent_search(RECENT_SEARCH_TTL_SEC))
            else None
        )
        if url_site or recent_search is not None:
            ord_token = (web_match.group("ord") or web_match.group("num") or "1").lower()
            index = _ORDINALS.get(ord_token, 1)
            site = url_site or str((recent_search or {}).get("site") or "youtube")
            query = str(
                (recent_search or {}).get("query") or _extract_search_query_from_url(active_url) or ""
            ).strip()
            return DesktopIntent(
                action="play_web_result",
                sub_action=site,
                params={"index": index, "site": site, "query": query},
                spoken_ack=f"Opening result {index}.",
                raw_utterance=utterance,
                normalized_utterance=normalized,
            )

    # 6b. YouTube & Web Media Voice Controls (`web_media`) — NEVER hijacks Spotify!
    has_youtube_context = (
        _url_site_kind(active_url) == "youtube"
        or (episodic is not None and episodic.has_recent_search("youtube", max_age_sec=RECENT_SEARCH_TTL_SEC))
    )
    mentions_video = "video" in normalized
    for sub_action, keys, ack, pattern, requires_yt_context in _WEB_MEDIA_PATTERNS:
        if pattern.fullmatch(normalized):
            if requires_yt_context and not (has_youtube_context or mentions_video):
                continue
            return DesktopIntent(
                action="web_media",
                sub_action=sub_action,
                params={"keys": keys},
                spoken_ack=ack,
                raw_utterance=utterance,
                normalized_utterance=normalized,
            )

    # 7. Universal smooth window-targeted scroll (`smart_scroll`)
    edge_match = _SMART_SCROLL_EDGE_RE.search(normalized)
    if edge_match:
        edge = (edge_match.group("edge") or "").lower()
        if not edge:
            edge = "top" if (edge_match.group("edge_dir") or "").lower() == "up" else "bottom"
        direction = "up" if edge == "top" else "down"
        return DesktopIntent(
            action="smart_scroll",
            sub_action=edge,
            params={"direction": direction, "edge": edge, "amount": 3, "region": "main"},
            spoken_ack=f"Scrolling to the {edge}.",
            raw_utterance=utterance,
            normalized_utterance=normalized,
        )
    if _SMART_SCROLL_MORE_RE.fullmatch(normalized):
        prev_dir = episodic.last_scroll_direction if episodic is not None else "down"
        prev_reg = episodic.last_scroll_region if episodic is not None else "main"
        return DesktopIntent(
            action="smart_scroll",
            sub_action="more",
            params={"direction": prev_dir, "edge": "", "amount": 4, "region": prev_reg},
            spoken_ack=f"Scrolling {prev_dir} more.",
            raw_utterance=utterance,
            normalized_utterance=normalized,
        )
    page_match = _SMART_SCROLL_PAGE_RE.fullmatch(normalized)
    if page_match:
        direction = page_match.group("dir").lower()
        return DesktopIntent(
            action="smart_scroll",
            sub_action="page",
            params={"direction": direction, "edge": "", "amount": 4, "region": "main"},
            spoken_ack=f"Paging {direction}.",
            raw_utterance=utterance,
            normalized_utterance=normalized,
        )
    scroll_match = _SMART_SCROLL_MAIN_RE.search(normalized)
    if scroll_match:
        direction = scroll_match.group("dir").lower()
        region = _map_scroll_region(
            scroll_match.group("pre_region") or scroll_match.group("post_region")
        )
        mod = (
            f"{scroll_match.group('pre_mod') or ''} {scroll_match.group('post_mod') or ''}"
        ).strip().lower()
        if any(tok in mod for tok in ("a lot", "way", "far")):
            amount = 6
        elif any(tok in mod for tok in ("a bit", "a little", "slightly")):
            amount = 2
        elif any(tok in mod for tok in ("more", "further")):
            amount = 4
        else:
            amount = 3
        return DesktopIntent(
            action="smart_scroll",
            sub_action=direction,
            params={"direction": direction, "edge": "", "amount": amount, "region": region},
            spoken_ack=f"Scrolling {direction}.",
            raw_utterance=utterance,
            normalized_utterance=normalized,
        )
    region_only_match = _SMART_SCROLL_REGION_ONLY_RE.fullmatch(normalized)
    if region_only_match:
        region = _map_scroll_region(region_only_match.group("region"))
        mod = str(region_only_match.group("mod") or "").strip().lower()
        amount = 6 if "a lot" in mod else (2 if "a bit" in mod or "a little" in mod else 3)
        return DesktopIntent(
            action="smart_scroll",
            sub_action="down",
            params={"direction": "down", "edge": "", "amount": amount, "region": region},
            spoken_ack="Scrolling down.",
            raw_utterance=utterance,
            normalized_utterance=normalized,
        )

    # 8. Browser navigation (`browser_nav`)
    browser_active = _is_browser_front(front_app) or bool(str(active_url or "").strip())
    for sub_action, pattern, needs_browser in _BROWSER_NAV_PATTERNS:
        if pattern.search(normalized):
            if needs_browser and not browser_active:
                continue
            return DesktopIntent(
                action="browser_nav",
                sub_action=sub_action,
                params={"keys": _BROWSER_NAV_KEYS.get(sub_action, "")},
                spoken_ack="Done.",
                raw_utterance=utterance,
                normalized_utterance=normalized,
            )

    # 8a. Deterministic app switch-back (`switch_back_app`, R19)
    switch_back_intent = _detect_switch_back_app_intent(
        raw_clean,
        normalized,
        utterance=utterance,
    )
    if switch_back_intent is not None:
        return switch_back_intent

    # 8b. Safe messaging draft flow (`draft_message`, G12 — NEVER auto-sends!)
    draft_intent = _detect_draft_message_intent(
        raw_clean,
        normalized,
        utterance=utterance,
        front_app=front_app,
    )
    if draft_intent is not None:
        return draft_intent

    # 8c. Deterministic relative volume control (`relative_volume`, G29)
    rel_vol_intent = _detect_relative_volume_intent(normalized, utterance=utterance)
    if rel_vol_intent is not None:
        return rel_vol_intent

    # 8d. Universal keyboard & window shortcuts (`shortcut_action`, G30 — front-app agnostic!)
    shortcut_intent = _detect_shortcut_action_intent(
        raw_clean,
        normalized,
        utterance=utterance,
    )
    if shortcut_intent is not None:
        return shortcut_intent

    # 8e. Deterministic typing into focused field (`direct_type`, G43)
    direct_type_intent = _detect_direct_type_intent(
        raw_clean,
        normalized,
        utterance=utterance,
    )
    if direct_type_intent is not None:
        return direct_type_intent

    # 9. Open common macOS folder (`open_folder`)
    folder_match = _OPEN_FOLDER_RE.fullmatch(normalized)
    if folder_match:
        folder_key, folder_path = _resolve_folder_key(folder_match.group("target"))
        return DesktopIntent(
            action="open_folder",
            sub_action=folder_key,
            params={"folder": folder_key, "path": str(folder_path)},
            spoken_ack=f"Opening {folder_key.capitalize()}.",
            raw_utterance=utterance,
            normalized_utterance=normalized,
        )

    # 9b. Open web service / fuzzy web site / known URL shortcut (`open_web_site`, G10 & G13)
    in_browser_match = _OPEN_WEB_IN_BROWSER_RE.fullmatch(normalized)
    if in_browser_match:
        resolved_web = _resolve_web_service(
            in_browser_match.group("site"),
            explicit_browser=True,
        )
        if resolved_web is not None:
            site_key, display_name, url = resolved_web
            raw_browser = in_browser_match.group("browser").strip().lower()
            browser_app = (
                "Google Chrome"
                if raw_browser in {"chrome", "google chrome"}
                else (
                    "Safari"
                    if raw_browser == "safari"
                    else (
                        "Arc"
                        if raw_browser == "arc"
                        else (
                            "Firefox"
                            if raw_browser == "firefox"
                            else ("Brave Browser" if raw_browser.startswith("brave") else "")
                        )
                    )
                )
            )
            return DesktopIntent(
                action="open_web_site",
                sub_action=site_key,
                params={
                    "site": site_key,
                    "display_name": display_name,
                    "url": url,
                    "browser_app": browser_app,
                },
                spoken_ack=f"Opening {display_name}.",
                raw_utterance=utterance,
                normalized_utterance=normalized,
            )

    bare_web_match = _OPEN_WEB_BARE_RE.fullmatch(normalized)
    if bare_web_match:
        resolved_web = _resolve_web_service(
            bare_web_match.group("site"),
            explicit_browser=False,
        )
        if resolved_web is not None:
            site_key, display_name, url = resolved_web
            return DesktopIntent(
                action="open_web_site",
                sub_action=site_key,
                params={
                    "site": site_key,
                    "display_name": display_name,
                    "url": url,
                    "browser_app": "",
                },
                spoken_ack=f"Opening {display_name}.",
                raw_utterance=utterance,
                normalized_utterance=normalized,
            )

    # 10. Confirmation-gated delete (`delete_file_confirm`) — NEVER auto-deletes!
    del_match = _DELETE_FILE_RE.fullmatch(normalized)
    if del_match:
        raw_target = (
            del_match.group("del_target")
            or del_match.group("move_target")
            or del_match.group("trash_target")
            or ""
        ).strip()
        if raw_target and raw_target not in {"trash", "the trash", "my trash"}:
            return DesktopIntent(
                action="delete_file_confirm",
                sub_action="trash",
                params={"target_name": raw_target},
                spoken_ack=f"Confirm moving {raw_target} to Trash?",
                confirm_required=True,
                raw_utterance=utterance,
                normalized_utterance=normalized,
            )

    return None


# ---------------------------------------------------------------------------
# Async Executor Helpers
# ---------------------------------------------------------------------------


async def _call_tool(
    execute_tool_fn: ExecuteToolFn | None,
    tool: str,
    args: dict[str, Any],
    tool_log: list[dict[str, Any]],
) -> tuple[bool, str, Any]:
    if execute_tool_fn is None:
        return False, "No execute_tool_fn provided", None
    res = execute_tool_fn(tool, args)
    if inspect.isawaitable(res):
        res = await res
    ok = True
    detail = ""
    if isinstance(res, Mapping):
        ok = bool(res.get("ok", True))
        detail = str(res.get("detail") or res.get("error") or res.get("message") or "")
    elif isinstance(res, bool):
        ok = res
    elif res is not None:
        ok = bool(getattr(res, "ok", True))
        detail = str(getattr(res, "detail", "") or getattr(res, "error", "") or "")
    tool_log.append({"tool": tool, "args": dict(args), "ok": ok, "detail": detail})
    return ok, detail, res


def _fetch_youtube_video_urls_sync(query: str) -> list[str]:
    """Fetch public YouTube search HTML over HTTPS and extract unique `/watch?v=` URLs."""
    clean_query = strip_invisible_and_control(query).strip()
    if not clean_query:
        return []
    encoded = urllib.parse.quote_plus(clean_query)
    search_url = f"https://www.youtube.com/results?search_query={encoded}"
    try:
        resp = httpx.get(
            search_url,
            headers={"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"},
            timeout=DEFAULT_YOUTUBE_FETCH_TIMEOUT_SEC,
            follow_redirects=True,
        )
        raw = resp.text[:MAX_YOUTUBE_HTML_BYTES]
    except (httpx.HTTPError, OSError, TimeoutError):
        return []

    seen: set[str] = set()
    urls: list[str] = []
    for pattern in (_YT_VIDEO_ID_JSON_RE, _YT_VIDEO_ID_HREF_RE):
        for vid in pattern.findall(raw):
            if vid not in seen:
                seen.add(vid)
                url = f"https://www.youtube.com/watch?v={vid}"
                if _YT_WATCH_URL_RE.fullmatch(url):
                    urls.append(url)
            if len(urls) >= 10:
                return urls
    return urls


def _find_delete_candidates(
    target_name: str,
    episodic: EpisodicContext,
    *,
    search_dirs: Sequence[pathlib.Path] | None = None,
    allowed_roots: Sequence[pathlib.Path] | None = None,
) -> list[pathlib.Path]:
    """Locate candidate file(s)/app(s) matching `target_name` strictly inside allowed roots."""
    clean = strip_invisible_and_control(target_name).strip()
    if not clean:
        return []
    if "\x00" in clean or "\n" in clean or "\r" in clean:
        raise ValueError("Forbidden control characters in delete target")
    if ".." in pathlib.Path(clean).parts:
        raise ValueError(f"Path traversal rejected in delete target: {clean!r}")

    low = clean.lower()
    # Special episodic references ("last screenshot", "my last file")
    if low in {"the last screenshot", "last screenshot", "my last screenshot"}:
        for rec in reversed(episodic.created_files):
            if rec.get("kind") == "screenshot":
                p = pathlib.Path(str(rec.get("path", "")))
                if p.exists():
                    return [_validate_managed_path(p, allowed_roots=allowed_roots)]
        return []
    if low in {"my last file", "the last file", "last file"}:
        for rec in reversed(episodic.created_files):
            p = pathlib.Path(str(rec.get("path", "")))
            if p.exists():
                return [_validate_managed_path(p, allowed_roots=allowed_roots)]
        return []

    # Direct path under allowed roots
    if "/" in clean or clean.startswith("~"):
        validated = _validate_managed_path(
            clean,
            allowed_roots=allowed_roots,
            allow_applications=True,
            must_exist=True,
            forbid_protected_roots=True,
        )
        return [validated]

    # Search user folders & /Applications
    home = pathlib.Path.home()
    dirs = (
        tuple(search_dirs)
        if search_dirs is not None
        else (
            home / "Desktop",
            home / "Downloads",
            home / "Documents",
            home / "Pictures",
            pathlib.Path("/Applications"),
        )
    )
    exact: list[pathlib.Path] = []
    partial: list[pathlib.Path] = []
    for d in dirs:
        try:
            d_path = pathlib.Path(d).expanduser().resolve()
            if not d_path.exists() or not d_path.is_dir():
                continue
            count = 0
            with os.scandir(d_path) as it:
                for entry in it:
                    count += 1
                    if count > MAX_SEARCH_SCAN_ENTRIES:
                        break
                    if entry.name.startswith("."):
                        continue
                    en_low = entry.name.lower()
                    en_stem = pathlib.Path(entry.name).stem.lower()
                    if en_low == low or en_stem == low:
                        try:
                            exact.append(
                                _validate_managed_path(
                                    entry.path,
                                    allowed_roots=allowed_roots,
                                    forbid_protected_roots=True,
                                )
                            )
                        except ValueError:
                            continue
                    elif low in en_low:
                        try:
                            partial.append(
                                _validate_managed_path(
                                    entry.path,
                                    allowed_roots=allowed_roots,
                                    forbid_protected_roots=True,
                                )
                            )
                        except ValueError:
                            continue
        except OSError:
            continue

    return exact if exact else partial[:5]


def _format_what_did_you_do(
    sub_action: str,
    episodic: EpisodicContext,
    *,
    trash_dir: str | pathlib.Path | None = None,
    allowed_roots: Sequence[pathlib.Path] | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    if sub_action == "trash_contents":
        items = episodic.inspect_trash(trash_dir=trash_dir, allowed_roots=allowed_roots)
        if not items:
            return "Your Trash is empty.", []
        names = [it.name for it in items[:5]]
        summary = ", ".join(names)
        extra = f" and {len(items) - 5} more" if len(items) > 5 else ""
        return (
            f"In your Trash: {summary}{extra}.",
            [{"name": it.name, "trash_path": it.trash_path, "is_app": it.is_app} for it in items[:5]],
        )

    if sub_action == "last_closed_app":
        closed = episodic.closed_apps
        if not closed:
            return "I don't have any recently closed apps recorded.", []
        last = closed[-1]
        verb = "moved to Trash" if last.get("was_trashed") else "closed"
        return f"The last app was {last['app_name']} ({verb}).", [last]

    if sub_action == "last_file":
        deleted = episodic.deleted_files
        created = episodic.created_files
        candidates: list[tuple[float, str, dict[str, Any]]] = []
        if deleted:
            d = deleted[-1]
            candidates.append((float(d.get("ts", 0.0)), f"Deleted {d['name']}.", d))
        if created:
            c = created[-1]
            candidates.append((float(c.get("ts", 0.0)), f"Created {c['name']}.", c))
        if not candidates:
            return "I don't have a recent file recorded yet.", []
        candidates.sort(key=lambda x: x[0], reverse=True)
        return candidates[0][1], [candidates[0][2]]

    if sub_action == "last_search":
        s = episodic.last_search
        if not s:
            return "No recent web searches recorded.", []
        return f"You searched {s['site']} for {s['query']}.", [s]

    # Default: `last_action`
    actions = episodic.recent_actions
    if actions:
        last = actions[-1]
        return f"Last I did: {last['summary']}.", [last]
    if episodic.deleted_files:
        d = episodic.deleted_files[-1]
        return f"Last deleted file: {d['name']}.", [d]
    if episodic.closed_apps:
        c = episodic.closed_apps[-1]
        return f"Last closed app: {c['app_name']}.", [c]
    if episodic.created_files:
        f = episodic.created_files[-1]
        return f"Last created file: {f['name']}.", [f]
    return "Nothing recent recorded yet.", []


async def _sleep_maybe_sync(
    seconds: float,
    sleep_fn: Callable[[float], Any] | None,
) -> None:
    if sleep_fn is not None:
        res = sleep_fn(seconds)
        if inspect.isawaitable(res):
            await res
        return
    await asyncio.sleep(seconds)


async def _async_type_text_direct(
    text: str,
    *,
    submit: bool,
    execute_tool_fn: ExecuteToolFn | None,
    runner: CommandRunner | None,
    driver: Any | None,
    sleep_fn: Callable[[float], Any] | None,
    tool_log: list[dict[str, Any]],
) -> dict[str, Any]:
    """Type `text` via `type_text_direct` (sync) or async `execute_tool_fn` + pbcopy/pbpaste."""
    if execute_tool_fn is None:
        sync_sleep = sleep_fn if (sleep_fn is not None and not inspect.iscoroutinefunction(sleep_fn)) else None
        return type_text_direct(
            text,
            submit=submit,
            runner=runner,
            driver=driver if hasattr(driver, "post_key_chord") else None,
            sleep_fn=sync_sleep,
        )

    if not text:
        return {
            "ok": False,
            "method": "pbcopy_paste",
            "chars": 0,
            "submitted": False,
            "clipboard_restored": False,
            "detail": "Empty text",
        }

    prev_rc, prev_bytes, _prev_err = _run_clipboard_cmd(
        ("/usr/bin/pbpaste",),
        runner=runner,
        timeout=1.5,
    )
    has_prev_clipboard = prev_rc == 0

    copy_rc, _copy_out, copy_err = _run_clipboard_cmd(
        ("/usr/bin/pbcopy",),
        input_bytes=text.encode("utf-8"),
        runner=runner,
        timeout=1.5,
    )
    if copy_rc != 0:
        return {
            "ok": False,
            "method": "pbcopy_paste",
            "chars": len(text),
            "submitted": False,
            "clipboard_restored": False,
            "detail": copy_err or "Clipboard copy failed",
        }

    paste_ok = False
    submitted = False
    restored = False
    try:
        paste_ok, _pdet, _ = await _call_tool(
            execute_tool_fn,
            "press_keys",
            {"keys": "cmd+v"},
            tool_log,
        )
        if paste_ok and submit:
            await _sleep_maybe_sync(0.04, sleep_fn)
            submitted, _sdet, _ = await _call_tool(
                execute_tool_fn,
                "press_keys",
                {"keys": "return"},
                tool_log,
            )
    finally:
        if has_prev_clipboard:
            await _sleep_maybe_sync(0.09, sleep_fn)
            rest_rc, _rest_out, _rest_err = _run_clipboard_cmd(
                ("/usr/bin/pbcopy",),
                input_bytes=prev_bytes,
                runner=runner,
                timeout=1.5,
            )
            restored = rest_rc == 0

    ok = paste_ok and (not submit or submitted)
    return {
        "ok": ok,
        "method": "pbcopy_paste",
        "chars": len(text),
        "submitted": submitted,
        "clipboard_restored": restored,
        "detail": (
            "Typed text via clipboard paste"
            if ok
            else ("Failed to paste text" if not paste_ok else "Pasted text but submit failed")
        ),
    }


SETTINGS_PANE_VERIFY_POLLS = 8
SETTINGS_PANE_VERIFY_POLL_SEC = 0.25


def read_front_window(runner: CommandRunner | None = None) -> tuple[str, str]:
    """(front app name, its front window title) through System Events; ("", "") when unreadable."""
    rc, out, _err = _run_static_osascript(_FRONT_WINDOW_AS, runner=runner, timeout=1.5)
    if rc != 0:
        return "", ""
    app, _sep, title = out.partition("\n")
    return app.strip(), title.strip()


def _execute_settings_pane(
    intent: DesktopIntent,
    *,
    episodic: EpisodicContext,
    runner: CommandRunner | None,
    sleep_fn: Callable[[float], None] | None,
    tool_log: list[dict[str, Any]],
) -> dict[str, Any]:
    pane = str(intent.params.get("pane") or "")
    pane_id = str(intent.params.get("pane_id") or intent.sub_action or "")
    known = {pid: name for name, pid, _a, _w in SETTINGS_PANES}
    base = {"action": "settings_pane", "sub_action": pane_id, "pane": pane, "confirm_required": False, "tools": tool_log}
    if pane_id not in known:
        return {**base, "ok": False, "verified": False, "spoken_ack": "I can't open that setting.",
                "detail": "unknown pane"}
    url = settings_pane_url(pane_id)
    rc, _out, err = _run_cmd(("/usr/bin/open", "--", url), runner=runner)
    tool_log.append({"tool": "open", "args": {"url": url}, "ok": rc == 0})
    if rc != 0:
        return {**base, "ok": False, "verified": False, "url": url,
                "spoken_ack": f"Couldn't open {pane} settings.",
                "detail": "timeout" if rc == 124 else (err or f"open exited {rc}")}
    sleep = sleep_fn or time.sleep
    front, title = "", ""
    for attempt in range(SETTINGS_PANE_VERIFY_POLLS):
        front, title = read_front_window(runner)
        if front.lower() in _SETTINGS_APP_NAMES and settings_title_matches(pane, title):
            episodic.record_action("settings_pane", f"Opened {pane} settings", {"pane_id": pane_id})
            return {**base, "ok": True, "verified": True, "url": url, "front_app": front, "window_title": title,
                    "spoken_ack": intent.spoken_ack, "detail": f"System Settings shows {title}"}
        if attempt + 1 < SETTINGS_PANE_VERIFY_POLLS:
            sleep(SETTINGS_PANE_VERIFY_POLL_SEC)
    # The URL was accepted but the pane did not show up as the front window title.
    return {**base, "ok": False, "verified": False, "url": url, "front_app": front, "window_title": title,
            "spoken_ack": f"Couldn't open {pane} settings.",
            "detail": f"after open: front={front or '?'} title={title or '?'}"}


async def execute_desktop_intent(
    intent: DesktopIntent,
    *,
    episodic: EpisodicContext,
    execute_tool_fn: ExecuteToolFn | None = None,
    runner: CommandRunner | None = None,
    scroll_driver: ScrollDriver | None = None,
    cdp_click_fn: CdpClickFn | None = None,
    youtube_search_fn: YoutubeSearchFn | None = None,
    front_app: str = "",
    window_title: str = "",
    active_url: str = "",
    window_frame: Mapping[str, float] | tuple[float, float, float, float] | None = None,
    screen_elements: Sequence[Any] | None = None,
    refresh_screen_fn: Callable[[], Awaitable[Any] | Any] | None = None,
    offline: bool = False,
    trash_dir: str | pathlib.Path | None = None,
    fallback_restore_dir: str | pathlib.Path | None = None,
    screenshot_dir: str | pathlib.Path | None = None,
    search_dirs: Sequence[pathlib.Path] | None = None,
    allowed_roots: Sequence[pathlib.Path] | None = None,
    sleep_fn: Callable[[float], None] | None = None,
) -> dict[str, Any]:
    """Execute a detected `DesktopIntent` safely and return structured telemetry."""
    tool_log: list[dict[str, Any]] = []
    action = intent.action

    # 0. settings_pane: open the System Settings pane by URL, then verify front app + window title
    if action == "settings_pane":
        return _execute_settings_pane(intent, episodic=episodic, runner=runner, sleep_fn=sleep_fn, tool_log=tool_log)

    # 1. open_folder
    if action == "open_folder":
        folder_key = str(intent.params.get("folder") or intent.sub_action or "home")
        raw_path = str(intent.params.get("path") or "")
        if not raw_path:
            folder_key, resolved_p = _resolve_folder_key(folder_key)
            raw_path = str(resolved_p)
        target_path = pathlib.Path(raw_path).expanduser()
        if "\x00" in raw_path or ".." in target_path.parts:
            return {
                "ok": False,
                "action": action,
                "sub_action": folder_key,
                "confirm_required": False,
                "spoken_ack": "Invalid folder path.",
                "detail": "Path traversal or NUL rejected",
                "tools": tool_log,
            }
        rc, _out, err = _run_cmd(("/usr/bin/open", "--", str(target_path)), runner=runner)
        ok = rc == 0
        if ok:
            episodic.record_action("open_folder", f"Opened {folder_key}", {"path": str(target_path)})
        return {
            "ok": ok,
            "action": action,
            "sub_action": folder_key,
            "folder": folder_key,
            "path": str(target_path),
            "confirm_required": False,
            "spoken_ack": intent.spoken_ack if ok else f"Could not open {folder_key}.",
            "detail": err if not ok else f"Opened {target_path}",
            "tools": tool_log,
        }

    # 1b. open_web_site (G10 & G13)
    if action == "open_web_site":
        url = str(intent.params.get("url") or "").strip()
        display_name = str(intent.params.get("display_name") or intent.sub_action or "website")
        browser_app = str(intent.params.get("browser_app") or "").strip()
        if not url.startswith(("https://", "http://")):
            return {
                "ok": False,
                "action": action,
                "sub_action": intent.sub_action,
                "url": "",
                "confirm_required": False,
                "spoken_ack": f"Could not open {display_name}.",
                "detail": f"Invalid URL: {url!r}",
                "tools": tool_log,
            }
        if execute_tool_fn is not None:
            ok, detail, _ = await _call_tool(execute_tool_fn, "open_url", {"url": url}, tool_log)
        elif browser_app and _APP_NAME_SAFE_RE.fullmatch(browser_app):
            rc, _out, detail = _run_cmd(
                ("/usr/bin/open", "-a", browser_app, "--", url),
                runner=runner,
            )
            ok = rc == 0
        else:
            rc, _out, detail = _run_cmd(("/usr/bin/open", "--", url), runner=runner)
            ok = rc == 0
        if ok:
            episodic.record_action(
                "open_web_site",
                f"Opened {display_name}",
                {"site": intent.sub_action, "url": url},
            )
        return {
            "ok": ok,
            "action": action,
            "sub_action": intent.sub_action,
            "site": intent.sub_action,
            "url": url,
            "confirm_required": False,
            "spoken_ack": intent.spoken_ack if ok else f"Could not open {display_name}.",
            "detail": detail or url,
            "tools": tool_log,
        }

    # 1c. draft_message (G12 — AX-first safe messaging draft flow; NEVER presses Enter to send!)
    if action == "draft_message":
        target_app = str(intent.params.get("app") or "Telegram").strip()
        search_shortcut = str(intent.params.get("search_shortcut") or "cmd+k").strip()
        contact = str(intent.params.get("contact") or "").strip()
        message = str(intent.params.get("message") or "").strip()

        if not contact or not _APP_NAME_SAFE_RE.fullmatch(target_app):
            return {
                "ok": False,
                "action": action,
                "sub_action": intent.sub_action,
                "confirm_required": False,
                "draft_ready": False,
                "sent": False,
                "spoken_ack": "Who would you like to write to?",
                "detail": "Missing contact",
                "tools": tool_log,
            }

        # Step 1: Activate target messaging app only if not already frontmost
        switched_app = False
        if front_app.strip().lower() != target_app.lower():
            if execute_tool_fn is not None:
                open_ok, open_detail, _ = await _call_tool(
                    execute_tool_fn,
                    "open_app",
                    {"app": target_app},
                    tool_log,
                )
            else:
                rc, _out, open_detail = _run_cmd(("/usr/bin/open", "-a", target_app), runner=runner)
                open_ok = rc == 0
            if not open_ok:
                return {
                    "ok": False,
                    "action": action,
                    "sub_action": target_app.lower(),
                    "app": target_app,
                    "contact": contact,
                    "confirm_required": False,
                    "draft_ready": False,
                    "sent": False,
                    "spoken_ack": f"Could not open {target_app}.",
                    "detail": open_detail or f"Failed to open {target_app}",
                    "tools": tool_log,
                }
            switched_app = True
            await _sleep_maybe_sync(0.25, sleep_fn)

        effective_elements: Sequence[Any] = () if switched_app else (screen_elements or ())
        if switched_app and refresh_screen_fn is not None:
            try:
                snap = refresh_screen_fn()
                if inspect.isawaitable(snap):
                    snap = await snap
                if isinstance(snap, Mapping):
                    refreshed = snap.get("elements") or snap.get("screen_elements")
                    if isinstance(refreshed, Sequence):
                        effective_elements = refreshed
                elif isinstance(snap, Sequence) and not isinstance(snap, (str, bytes)):
                    effective_elements = snap
            except Exception:
                pass

        # Step 2: Find & open `<contact>` chat (AX contact click -> AX search input -> shortcut + type_raw)
        contact_opened = False
        contact_method = "none"
        contact_ref = _find_messaging_contact_ref(effective_elements, contact)
        if contact_ref is not None and execute_tool_fn is not None:
            click_ok, _click_detail, _ = await _call_tool(
                execute_tool_fn,
                "click",
                {"ref": contact_ref},
                tool_log,
            )
            if click_ok:
                contact_opened = True
                contact_method = "ax_click"

        # Contact-only request (e.g. "write to saved messages"): click row if visible & ask what to write!
        if not message:
            ask_msg = f"What would you like to write to {contact}?"
            return {
                "ok": True,
                "verified": True,
                "action": action,
                "sub_action": target_app.lower(),
                "app": target_app,
                "contact": contact,
                "contact_method": contact_method,
                "message_chars": 0,
                "confirm_required": False,
                "draft_ready": False,
                "needs_message": True,
                "sent": False,
                "spoken_ack": ask_msg,
                "detail": ask_msg,
                "tools": tool_log,
            }

        if not contact_opened:
            search_ref = _find_messaging_search_ref(effective_elements)
            if search_ref is not None and execute_tool_fn is not None:
                s_ok, _s_detail, _ = await _call_tool(
                    execute_tool_fn,
                    "type_text",
                    {"ref": search_ref, "text": contact, "submit": True},
                    tool_log,
                )
                if s_ok:
                    contact_opened = True
                    contact_method = "ax_search"

        if not contact_opened:
            if execute_tool_fn is not None:
                search_ok, search_detail, _ = await _call_tool(
                    execute_tool_fn,
                    "press_keys",
                    {"keys": search_shortcut},
                    tool_log,
                )
            else:
                cg_driver = (
                    scroll_driver
                    if hasattr(scroll_driver, "post_key_chord")
                    else CoreGraphicsScrollDriver()
                )
                search_ok = bool(cg_driver.post_key_chord(search_shortcut))  # type: ignore[union-attr]
                search_detail = search_shortcut if search_ok else f"Failed to send {search_shortcut}"
            if not search_ok:
                return {
                    "ok": False,
                    "action": action,
                    "sub_action": target_app.lower(),
                    "app": target_app,
                    "contact": contact,
                    "confirm_required": False,
                    "draft_ready": False,
                    "sent": False,
                    "spoken_ack": f"Could not open contact search in {target_app}.",
                    "detail": search_detail,
                    "tools": tool_log,
                }
            await _sleep_maybe_sync(0.15, sleep_fn)

            if execute_tool_fn is not None:
                c_raw_ok, _c_raw_det, _ = await _call_tool(
                    execute_tool_fn,
                    "type_raw",
                    {"text": contact, "submit": True},
                    tool_log,
                )
                if c_raw_ok:
                    contact_opened = True
                    contact_method = "shortcut_type_raw"

            if not contact_opened:
                contact_res = await _async_type_text_direct(
                    contact,
                    submit=True,
                    execute_tool_fn=execute_tool_fn,
                    runner=runner,
                    driver=scroll_driver,
                    sleep_fn=sleep_fn,
                    tool_log=tool_log,
                )
                if not contact_res.get("ok"):
                    return {
                        "ok": False,
                        "action": action,
                        "sub_action": target_app.lower(),
                        "app": target_app,
                        "contact": contact,
                        "confirm_required": False,
                        "draft_ready": False,
                        "sent": False,
                        "spoken_ack": f"Could not select {contact} in {target_app}.",
                        "detail": str(contact_res.get("detail") or "Contact entry failed"),
                        "tools": tool_log,
                    }
                contact_opened = True
                contact_method = "shortcut_direct"

        await _sleep_maybe_sync(0.15, sleep_fn)

        if contact_opened and refresh_screen_fn is not None:
            try:
                snap = refresh_screen_fn()
                if inspect.isawaitable(snap):
                    snap = await snap
                if isinstance(snap, Mapping):
                    refreshed = snap.get("elements") or snap.get("screen_elements")
                    if isinstance(refreshed, Sequence):
                        effective_elements = refreshed
                elif isinstance(snap, Sequence) and not isinstance(snap, (str, bytes)):
                    effective_elements = snap
            except Exception:
                pass

        # Step 3: Draft `<message>` with submit=False — NEVER presses Enter / Send!!
        ok = False
        msg_detail = ""
        msg_method = "none"
        composer_ref = _find_messaging_composer_ref(effective_elements)
        if composer_ref is not None and execute_tool_fn is not None:
            ok, msg_detail, _ = await _call_tool(
                execute_tool_fn,
                "type_text",
                {"ref": composer_ref, "text": message, "submit": False},
                tool_log,
            )
            if ok:
                msg_method = "ax_composer"

        if not ok and execute_tool_fn is not None:
            ok, msg_detail, _ = await _call_tool(
                execute_tool_fn,
                "type_raw",
                {"text": message, "submit": False},
                tool_log,
            )
            if ok:
                msg_method = "type_raw"

        if not ok:
            msg_res = await _async_type_text_direct(
                message,
                submit=False,
                execute_tool_fn=execute_tool_fn,
                runner=runner,
                driver=scroll_driver,
                sleep_fn=sleep_fn,
                tool_log=tool_log,
            )
            ok = bool(msg_res.get("ok"))
            msg_detail = str(msg_res.get("detail") or "")
            if ok:
                msg_method = "type_text_direct"

        if ok:
            episodic.record_action(
                "draft_message",
                f"Drafted message for {contact} in {target_app}",
                {"app": target_app, "contact": contact},
            )
        return {
            "ok": ok,
            "verified": ok,
            "action": action,
            "sub_action": target_app.lower(),
            "app": target_app,
            "contact": contact,
            "contact_method": contact_method,
            "message_method": msg_method,
            "message_chars": len(message),
            "confirm_required": False,
            "draft_ready": ok,
            "sent": False,
            "spoken_ack": (
                f"Draft ready for {contact} — want me to send it?"
                if ok
                else f"Could not type draft for {contact}."
            ),
            "detail": (
                f"Draft ready for {contact} in {target_app} (not sent)"
                if ok
                else (msg_detail or "Draft typing failed")
            ),
            "tools": tool_log,
        }

    # 2. take_screenshot
    if action == "take_screenshot":
        base_dir = (
            pathlib.Path(screenshot_dir).expanduser().resolve()
            if screenshot_dir is not None
            else (pathlib.Path.home() / "Desktop").resolve()
        )
        roots = (
            tuple(allowed_roots)
            if allowed_roots is not None
            else _default_user_and_temp_roots()
        )
        if not any(_is_within_root(base_dir, r) for r in roots):
            return {
                "ok": False,
                "action": action,
                "sub_action": intent.sub_action,
                "confirm_required": False,
                "spoken_ack": "Invalid screenshot directory.",
                "detail": f"Directory outside allowed roots: {base_dir}",
                "tools": tool_log,
            }
        base_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.datetime.now().strftime("%Y-%m-%d at %H.%M.%S")
        out_path = _unique_destination(base_dir, f"Screenshot {stamp}.png")
        rc, _out, err = _run_cmd(
            ("/usr/sbin/screencapture", "-x", str(out_path)),
            runner=runner,
            timeout=6.0,
        )
        ok = rc == 0
        opened = False
        if ok:
            episodic.record_created_file(str(out_path), kind="screenshot")
            episodic.record_action(
                "take_screenshot",
                f"Saved screenshot {out_path.name}",
                {"path": str(out_path)},
            )
            if intent.params.get("open_after"):
                orc, _oout, _oerr = _run_cmd(
                    ("/usr/bin/open", "-a", "Preview", "--", str(out_path)),
                    runner=runner,
                )
                opened = orc == 0
        return {
            "ok": ok,
            "action": action,
            "sub_action": intent.sub_action,
            "photo_path": str(out_path) if ok else "",
            "path": str(out_path) if ok else "",
            "opened": opened,
            "confirm_required": False,
            "spoken_ack": (
                "Screenshot captured and opened!"
                if (ok and opened)
                else ("Screenshot saved to Desktop!" if ok else "Could not capture screenshot.")
            ),
            "detail": err if not ok else str(out_path),
            "tools": tool_log,
        }

    # 3. recover_trash
    if action == "recover_trash":
        if intent.sub_action == "cancel_choice":
            episodic.clear_pending_trash_choices()
            return {"ok": True, "verified": not episodic.get_active_pending_trash_choices(),
                    "action": action, "sub_action": intent.sub_action, "confirm_required": False,
                    "spoken_ack": "Left them in Trash.", "detail": "Restore choice cancelled", "tools": []}
        exact_tp = str(intent.params.get("exact_trash_path") or "").strip() or None
        expected_orig = str(intent.params.get("expected_original_path") or "").strip() or None
        expected_inode = intent.params.get("expected_inode")
        res = recover_from_trash(
            episodic,
            target_name="" if exact_tp else str(intent.params.get("target_name") or ""),
            exact_trash_path=exact_tp,
            expected_original_path=expected_orig,
            expected_inode=expected_inode,
            only_apps=bool(intent.params.get("only_apps", False)),
            open_trash_first=bool(intent.params.get("open_trash_first", False)),
            trash_dir=trash_dir,
            fallback_restore_dir=fallback_restore_dir,
            allowed_roots=allowed_roots,
            runner=runner,
        )
        ok = bool(res.get("ok"))
        name = str(res.get("name") or "file")
        spoken_ack = (
            f"Recovered {name} from Trash."
            if ok
            else str(res.get("spoken_ack") or res.get("error") or "Nothing to recover from Trash.")
        )
        out_payload: dict[str, Any] = {
            **res,
            "ok": ok,
            "action": action,
            "sub_action": intent.sub_action,
            "confirm_required": False,
            "spoken_ack": spoken_ack,
            "detail": str(res.get("restored_path") or res.get("error") or ""),
            "tools": tool_log,
        }
        return out_payload

    # 4. reopen_app
    if action == "reopen_app":
        res = reopen_last_app(
            episodic,
            prefer_trashed=bool(intent.params.get("prefer_trashed", False)),
            trash_dir=trash_dir,
            fallback_restore_dir=fallback_restore_dir,
            allowed_roots=allowed_roots,
            runner=runner,
        )
        ok = bool(res.get("ok"))
        app_name = str(res.get("app_name") or "app")
        if ok:
            ack = (
                f"Restored {app_name} from Trash and reopened it."
                if res.get("restored_from_trash")
                else f"Reopened {app_name}."
            )
            episodic.record_action("reopen_app", ack, {"app_name": app_name})
        else:
            ack = str(res.get("error") or "Could not find a recent app to reopen.")
        return {
            "ok": ok,
            "action": action,
            "sub_action": intent.sub_action,
            "confirm_required": False,
            "spoken_ack": ack,
            "detail": str(res.get("restored_path") or res.get("app_name") or res.get("error") or ""),
            "tools": tool_log,
            **res,
        }

    # 5. play_web_result (G9: AX click -> CDP -> HTTPS YouTube fallback; ZERO Chrome Apple-Event JS!)
    if action == "play_web_result":
        index = max(1, min(5, int(intent.params.get("index", 1))))
        site = str(intent.params.get("site") or _url_site_kind(active_url) or "youtube").lower()
        query = str(
            intent.params.get("query")
            or (episodic.last_search or {}).get("query")
            or _extract_search_query_from_url(active_url)
            or ""
        ).strip()

        # 5a. Step 1: Click Nth clickable content link from AX `screen_elements` (no Apple-Event JS!)
        ax_candidates = _select_web_result_ax_candidates(screen_elements, site)
        if len(ax_candidates) >= index and execute_tool_fn is not None:
            target_ref, target_title = ax_candidates[index - 1]
            ok, detail, _ = await _call_tool(
                execute_tool_fn,
                "click",
                {"ref": target_ref},
                tool_log,
            )
            if ok:
                episodic.record_action(
                    "play_web_result",
                    f"Clicked {site} result {index}: {target_title}",
                    {"ref": target_ref, "title": target_title, "site": site, "index": index},
                )
                return {
                    "ok": True,
                    "verified": True,
                    "action": action,
                    "sub_action": site,
                    "index": index,
                    "site": site,
                    "ref": target_ref,
                    "title": target_title,
                    "url": "",
                    "method": "ax_click",
                    "confirm_required": False,
                    "spoken_ack": f"Opening result {index}!",
                    "detail": detail or f"Clicked {target_ref} ({target_title})",
                    "tools": tool_log,
                }

        # 5b. Step 2: Optional CDP direct click if wired
        if cdp_click_fn is not None:
            cdp_res = cdp_click_fn(site, index)
            if inspect.isawaitable(cdp_res):
                cdp_res = await cdp_res
            if isinstance(cdp_res, Mapping) and cdp_res.get("ok"):
                opened_url = str(cdp_res.get("url") or "")
                episodic.record_action(
                    "play_web_result",
                    f"Opened {site} result {index}",
                    {"url": opened_url, "site": site, "index": index},
                )
                return {
                    "ok": True,
                    "verified": True,
                    "action": action,
                    "sub_action": site,
                    "index": index,
                    "site": site,
                    "url": opened_url,
                    "method": "cdp_click",
                    "confirm_required": False,
                    "spoken_ack": f"Playing result {index} on {site.capitalize()}!",
                    "detail": opened_url or f"Clicked {site} result {index}",
                    "tools": tool_log,
                }

        # 5c. Step 3: Direct YouTube search HTTPS fetch -> open_url (online only; zero Chrome JS AE!)
        if site == "youtube" and query and not offline:
            if youtube_search_fn is not None:
                raw_urls = youtube_search_fn(query)
                if inspect.isawaitable(raw_urls):
                    raw_urls = await raw_urls
                urls = [u for u in raw_urls if _YT_WATCH_URL_RE.fullmatch(str(u))]
            else:
                urls = await asyncio.to_thread(_fetch_youtube_video_urls_sync, query)

            if len(urls) >= index:
                watch_url = urls[index - 1]
                if execute_tool_fn is not None:
                    ok, detail, _ = await _call_tool(
                        execute_tool_fn, "open_url", {"url": watch_url}, tool_log
                    )
                else:
                    rc, _out, detail = _run_cmd(("/usr/bin/open", "--", watch_url), runner=runner)
                    ok = rc == 0
                if ok:
                    episodic.record_action(
                        "play_web_result",
                        f"Opened YouTube video {index} for '{query}'",
                        {"url": watch_url, "site": "youtube", "index": index},
                    )
                return {
                    "ok": ok,
                    "verified": ok,
                    "action": action,
                    "sub_action": "youtube",
                    "index": index,
                    "site": "youtube",
                    "url": watch_url,
                    "method": "youtube_html_fallback",
                    "confirm_required": False,
                    "spoken_ack": (
                        f"Playing YouTube video {index}!" if ok else "Could not open YouTube video."
                    ),
                    "detail": detail or watch_url,
                    "tools": tool_log,
                }

        return {
            "ok": False,
            "verified": False,
            "action": action,
            "sub_action": site,
            "index": index,
            "site": site,
            "url": "",
            "method": "none",
            "confirm_required": False,
            "spoken_ack": f"Could not find result {index} to open.",
            "detail": (
                "Offline and no clickable AX/CDP result found"
                if offline
                else "No clickable result found via AX elements, CDP, or YouTube HTTPS fallback"
            ),
            "tools": tool_log,
        }

    # 5b. web_media (YouTube / web video player controls)
    if action == "web_media":
        sub = intent.sub_action
        keys = str(intent.params.get("keys") or "")
        if not keys:
            return {
                "ok": False,
                "action": action,
                "sub_action": sub,
                "confirm_required": False,
                "spoken_ack": "Unsupported video control.",
                "detail": f"Missing keys for web_media sub_action: {sub}",
                "tools": tool_log,
            }
        if execute_tool_fn is not None:
            ok, detail, _ = await _call_tool(execute_tool_fn, "press_keys", {"keys": keys}, tool_log)
        else:
            cg_driver = scroll_driver if hasattr(scroll_driver, "post_key_chord") else CoreGraphicsScrollDriver()
            ok = bool(cg_driver.post_key_chord(keys))  # type: ignore[union-attr]
            detail = keys if ok else f"Failed to post key chord {keys}"
        return {
            "ok": ok,
            "action": action,
            "sub_action": sub,
            "keys": keys,
            "confirm_required": False,
            "spoken_ack": intent.spoken_ack if ok else "Could not control the video.",
            "detail": detail or keys,
            "tools": tool_log,
        }

    # 6. smart_scroll (G36: prefer BipNative `scroll` over Python CoreGraphics!)
    if action == "smart_scroll":
        direction = str(intent.params.get("direction") or "down")
        edge = str(intent.params.get("edge") or "")
        amount = int(intent.params.get("amount", 3))
        region = str(intent.params.get("region") or "main")

        press_sync: Callable[[str], Any] | None = None
        if execute_tool_fn is not None and edge in {"top", "bottom"}:
            chord = "cmd+up" if edge == "top" else "cmd+down"
            ok, detail, _ = await _call_tool(
                execute_tool_fn, "press_keys", {"keys": chord}, tool_log
            )
            if ok:
                episodic.record_scroll_state(direction, region)
                return {
                    "ok": True,
                    "verified": True,
                    "action": action,
                    "sub_action": intent.sub_action,
                    "confirm_required": False,
                    "spoken_ack": intent.spoken_ack,
                    "detail": detail or f"Scrolled to {edge}",
                    "scroll": {
                        "ok": True,
                        "direction": direction,
                        "edge": edge,
                        "region": region,
                        "amount": amount,
                        "keys": chord,
                        "steps": 1,
                        "total_px": 0,
                        "method": "key_chord",
                    },
                    "tools": tool_log,
                }

        if execute_tool_fn is not None and edge not in {"top", "bottom"}:
            # G61: Schema-strict native scroll args only (direction + amount 1..5; NEVER pass unknown 'region' to firewall)
            clamped_tool_amt = max(1, min(5, int(amount)))
            ok, detail, raw_res = await _call_tool(
                execute_tool_fn,
                "scroll",
                {"direction": direction, "amount": clamped_tool_amt},
                tool_log,
            )
            if ok:
                episodic.record_scroll_state(direction, region)
                verified = (
                    bool(raw_res.get("verified", True))
                    if isinstance(raw_res, Mapping)
                    else True
                )
                return {
                    "ok": True,
                    "verified": verified,
                    "action": action,
                    "sub_action": intent.sub_action,
                    "confirm_required": False,
                    "spoken_ack": intent.spoken_ack,
                    "detail": detail or f"native_scroll: {direction} ({region})",
                    "scroll": {
                        "ok": True,
                        "direction": direction,
                        "edge": "",
                        "region": region,
                        "amount": amount,
                        "method": "native_scroll",
                    },
                    "tools": tool_log,
                }

        scroll_res = perform_smart_scroll(
            direction=direction,
            amount=amount,
            region=region,
            edge=edge,
            window_frame=window_frame,
            front_app=front_app,
            scroll_driver=scroll_driver,
            runner=runner,
            press_keys_fn=press_sync,
            sleep_fn=sleep_fn,
        )
        ok = bool(scroll_res.get("ok"))
        if ok:
            episodic.record_scroll_state(direction, region)
        return {
            "ok": ok,
            "verified": ok,
            "action": action,
            "sub_action": intent.sub_action,
            "confirm_required": False,
            "spoken_ack": intent.spoken_ack if ok else "Could not scroll.",
            "detail": f"{scroll_res.get('method')}: {direction} ({region})",
            "scroll": scroll_res,
            "tools": tool_log,
        }

    # 7. browser_nav
    if action == "browser_nav":
        sub = intent.sub_action
        # G46 (P0 safety): Never send browser tab chords (cmd+t / cmd+w / cmd+shift+t / ctrl+tab)
        # into non-browser apps such as Finder, Terminal, Telegram, or Slack.
        _tab_subs = {"new_tab", "close_tab", "reopen_tab", "next_tab", "prev_tab"}
        _front_low = (front_app or "").strip().lower()
        if sub in _tab_subs and _front_low and not _is_browser_app(front_app):
            return {
                "ok": False,
                "verified": False,
                "action": action,
                "sub_action": sub,
                "confirm_required": False,
                "spoken_ack": "No browser tab open.",
                "detail": f"Refused browser tab action {sub!r} while front app is {front_app!r}",
                "tools": tool_log,
            }
        if sub == "copy_url":
            ok1, d1, _ = await _call_tool(execute_tool_fn, "press_keys", {"keys": "cmd+l"}, tool_log)
            ok2, d2, _ = await _call_tool(execute_tool_fn, "press_keys", {"keys": "cmd+c"}, tool_log)
            ok = ok1 and ok2
            return {
                "ok": ok,
                "action": action,
                "sub_action": sub,
                "url": active_url,
                "confirm_required": False,
                "spoken_ack": "Copied the URL!" if ok else "Could not copy the URL.",
                "detail": active_url or d2 or d1,
                "tools": tool_log,
            }

        keys = str(intent.params.get("keys") or _BROWSER_NAV_KEYS.get(sub) or "")
        if not keys:
            return {
                "ok": False,
                "action": action,
                "sub_action": sub,
                "confirm_required": False,
                "spoken_ack": "Unsupported browser action.",
                "detail": f"Unknown browser_nav sub_action: {sub}",
                "tools": tool_log,
            }
        ok, detail, _ = await _call_tool(execute_tool_fn, "press_keys", {"keys": keys}, tool_log)
        if ok and sub == "close_tab":
            episodic.record_closed_tab(
                url=active_url,
                title=window_title,
                browser=front_app or "Google Chrome",
            )
            episodic.record_action(
                "close_tab",
                f"Closed tab {window_title or active_url}".strip(),
                {"url": active_url, "title": window_title, "browser": front_app or "Google Chrome"},
            )
        return {
            "ok": ok,
            "action": action,
            "sub_action": sub,
            "keys": keys,
            "confirm_required": False,
            "spoken_ack": intent.spoken_ack if ok else "Browser action failed.",
            "detail": detail or keys,
            "tools": tool_log,
        }

    # 7b. shortcut_action (G30: universal keyboard & window shortcuts)
    if action == "shortcut_action":
        sub = intent.sub_action
        keys = str(intent.params.get("keys") or "")

        if sub == "minimize":
            ok = False
            detail = ""
            method = "arrange_window"
            if execute_tool_fn is not None:
                ok, detail, _ = await _call_tool(
                    execute_tool_fn,
                    "arrange_window",
                    {"layout": "minimize"},
                    tool_log,
                )
            if not ok:
                method = "press_keys"
                if execute_tool_fn is not None:
                    ok, detail, _ = await _call_tool(
                        execute_tool_fn,
                        "press_keys",
                        {"keys": "cmd+m"},
                        tool_log,
                    )
                else:
                    cg_driver = (
                        scroll_driver
                        if hasattr(scroll_driver, "post_key_chord")
                        else CoreGraphicsScrollDriver()
                    )
                    ok = bool(cg_driver.post_key_chord("cmd+m"))  # type: ignore[union-attr]
                    detail = "cmd+m" if ok else "Failed to post cmd+m"
            return {
                "ok": ok,
                "verified": ok,
                "action": action,
                "sub_action": sub,
                "keys": "cmd+m",
                "method": method,
                "confirm_required": False,
                "spoken_ack": intent.spoken_ack if ok else "Could not minimize window.",
                "detail": detail or method,
                "tools": tool_log,
            }

        if sub == "close_all_windows":
            target_app = str(intent.params.get("app") or "").strip()
            front_low = str(front_app or "").strip().lower()
            if target_app and target_app.lower() != front_low:
                if not _APP_NAME_SAFE_RE.fullmatch(target_app):
                    return {
                        "ok": False,
                        "verified": False,
                        "action": action,
                        "sub_action": sub,
                        "app": target_app,
                        "confirm_required": False,
                        "spoken_ack": "Invalid application name.",
                        "detail": f"Unsafe app name rejected: {target_app!r}",
                        "tools": tool_log,
                    }
                if execute_tool_fn is not None:
                    open_ok, open_detail, _ = await _call_tool(
                        execute_tool_fn,
                        "open_app",
                        {"app": target_app},
                        tool_log,
                    )
                else:
                    rc, _out, open_detail = _run_cmd(
                        ("/usr/bin/open", "-a", target_app),
                        runner=runner,
                    )
                    open_ok = rc == 0
                if not open_ok:
                    return {
                        "ok": False,
                        "verified": False,
                        "action": action,
                        "sub_action": sub,
                        "app": target_app,
                        "keys": "cmd+alt+w",
                        "confirm_required": False,
                        "spoken_ack": f"Could not switch to {target_app}.",
                        "detail": open_detail or f"Failed to activate {target_app}",
                        "tools": tool_log,
                    }
                await _sleep_maybe_sync(0.15, sleep_fn)

            if execute_tool_fn is not None:
                ok, detail, _ = await _call_tool(
                    execute_tool_fn,
                    "press_keys",
                    {"keys": "cmd+alt+w"},
                    tool_log,
                )
            else:
                cg_driver = (
                    scroll_driver
                    if hasattr(scroll_driver, "post_key_chord")
                    else CoreGraphicsScrollDriver()
                )
                ok = bool(cg_driver.post_key_chord("cmd+alt+w"))  # type: ignore[union-attr]
                detail = "cmd+alt+w" if ok else "Failed to post cmd+alt+w"
            return {
                "ok": ok,
                "verified": ok,
                "action": action,
                "sub_action": sub,
                "app": target_app or front_app,
                "keys": "cmd+alt+w",
                "method": "press_keys",
                "confirm_required": False,
                "spoken_ack": intent.spoken_ack if ok else "Could not close all windows.",
                "detail": detail or "cmd+alt+w",
                "tools": tool_log,
            }

        if sub == "hide_app":
            target_app = str(intent.params.get("app") or "").strip()
            front_low = str(front_app or "").strip().lower()
            if target_app and target_app.lower() != front_low:
                if not _APP_NAME_SAFE_RE.fullmatch(target_app):
                    return {
                        "ok": False,
                        "verified": False,
                        "action": action,
                        "sub_action": sub,
                        "app": target_app,
                        "confirm_required": False,
                        "spoken_ack": "Invalid application name.",
                        "detail": f"Unsafe app name rejected: {target_app!r}",
                        "tools": tool_log,
                    }
                if execute_tool_fn is not None and runner is None:
                    ok_open, d_open, _ = await _call_tool(
                        execute_tool_fn,
                        "open_app",
                        {"app": target_app},
                        tool_log,
                    )
                    ok_hide = False
                    d_hide = ""
                    if ok_open:
                        ok_hide, d_hide, _ = await _call_tool(
                            execute_tool_fn,
                            "press_keys",
                            {"keys": "cmd+h"},
                            tool_log,
                        )
                    ok = ok_open and ok_hide
                    return {
                        "ok": ok,
                        "verified": ok,
                        "action": action,
                        "sub_action": sub,
                        "app": target_app,
                        "method": "native_hide_shortcut",
                        "confirm_required": False,
                        "spoken_ack": f"Hid {target_app}." if ok else f"Could not hide {target_app}.",
                        "detail": (d_hide or d_open) if not ok else f"Hid {target_app}",
                        "tools": tool_log,
                    }
                if runner is None:
                    return {
                        "ok": False,
                        "verified": False,
                        "action": action,
                        "sub_action": sub,
                        "app": target_app,
                        "method": "native_hide_unavailable",
                        "confirm_required": False,
                        "spoken_ack": f"Could not hide {target_app}.",
                        "detail": "No native executor available for hide_app without Apple Events",
                        "tools": tool_log,
                    }
                rc, _out, err = _run_static_osascript(_HIDE_APP_AS, target_app, runner=runner)
                ok = rc == 0
                return {
                    "ok": ok,
                    "verified": ok,
                    "action": action,
                    "sub_action": sub,
                    "app": target_app,
                    "method": "applescript_hide_process",
                    "confirm_required": False,
                    "spoken_ack": f"Hid {target_app}." if ok else f"Could not hide {target_app}.",
                    "detail": err if not ok else f"Hid process {target_app}",
                    "tools": tool_log,
                }
            if execute_tool_fn is not None:
                ok, detail, _ = await _call_tool(
                    execute_tool_fn,
                    "press_keys",
                    {"keys": "cmd+h"},
                    tool_log,
                )
            else:
                cg_driver = (
                    scroll_driver
                    if hasattr(scroll_driver, "post_key_chord")
                    else CoreGraphicsScrollDriver()
                )
                ok = bool(cg_driver.post_key_chord("cmd+h"))  # type: ignore[union-attr]
                detail = "cmd+h" if ok else "Failed to post cmd+h"
            return {
                "ok": ok,
                "verified": ok,
                "action": action,
                "sub_action": sub,
                "app": target_app or front_app,
                "keys": "cmd+h",
                "method": "press_keys",
                "confirm_required": False,
                "spoken_ack": intent.spoken_ack if ok else "Could not hide app.",
                "detail": detail or "cmd+h",
                "tools": tool_log,
            }

        if not keys:
            return {
                "ok": False,
                "verified": False,
                "action": action,
                "sub_action": sub,
                "confirm_required": False,
                "spoken_ack": "Unsupported shortcut.",
                "detail": f"Missing keys for shortcut_action: {sub}",
                "tools": tool_log,
            }

        if execute_tool_fn is not None:
            ok, detail, _ = await _call_tool(
                execute_tool_fn,
                "press_keys",
                {"keys": keys},
                tool_log,
            )
            if not ok and "grave" in keys:
                alt_keys = keys.replace("grave", "`")
                ok, detail, _ = await _call_tool(
                    execute_tool_fn,
                    "press_keys",
                    {"keys": alt_keys},
                    tool_log,
                )
        else:
            cg_driver = (
                scroll_driver
                if hasattr(scroll_driver, "post_key_chord")
                else CoreGraphicsScrollDriver()
            )
            ok = bool(cg_driver.post_key_chord(keys))  # type: ignore[union-attr]
            detail = keys if ok else f"Failed to post key chord {keys}"

        return {
            "ok": ok,
            "verified": ok,
            "action": action,
            "sub_action": sub,
            "keys": keys,
            "confirm_required": False,
            "spoken_ack": intent.spoken_ack if ok else f"Could not run {sub.replace('_', ' ')}.",
            "detail": detail or keys,
            "tools": tool_log,
        }

    # 7c. relative_volume (G29: deterministic relative volume with mute preservation & readback)
    if action == "relative_volume":
        delta = int(intent.params.get("delta", 10))
        direction = str(intent.params.get("direction") or ("up" if delta >= 0 else "down"))

        rc_before, out_before, err_before = _run_static_osascript(_VOLUME_GET_AS, runner=runner)
        parsed_before = _parse_volume_settings_output(out_before) if rc_before == 0 else None
        if parsed_before is None:
            return {
                "ok": False,
                "verified": False,
                "action": action,
                "sub_action": direction,
                "delta": delta,
                "confirm_required": False,
                "spoken_ack": "Could not read current volume.",
                "detail": err_before or f"Unparseable volume settings: {out_before!r}",
                "tools": tool_log,
            }

        current_vol, was_muted = parsed_before
        new_vol = max(0, min(100, current_vol + delta))

        if execute_tool_fn is not None:
            ok, detail, _ = await _call_tool(
                execute_tool_fn,
                "set_volume",
                {"level": new_vol, "muted": was_muted},
                tool_log,
            )
        else:
            rc_set, _out_set, detail = _run_static_osascript(
                _VOLUME_SET_AS,
                str(new_vol),
                "true" if was_muted else "false",
                runner=runner,
            )
            ok = rc_set == 0

        rc_after, out_after, _err_after = _run_static_osascript(_VOLUME_GET_AS, runner=runner)
        parsed_after = _parse_volume_settings_output(out_after) if rc_after == 0 else None
        after_vol = parsed_after[0] if parsed_after is not None else None
        after_muted = parsed_after[1] if parsed_after is not None else None

        verified = bool(
            ok
            and after_vol is not None
            and abs(after_vol - new_vol) <= 2
            and (not was_muted or after_muted is True)
        )
        if ok and verified:
            ack = f"Volume set to {new_vol}%."
        elif ok:
            ack = f"Tried to set volume to {new_vol}%, but could not verify the change."
        else:
            ack = "Could not adjust the volume."

        return {
            "ok": ok,
            "verified": verified,
            "action": action,
            "sub_action": direction,
            "previous_volume": current_vol,
            "volume": new_vol,
            "readback_volume": after_vol,
            "muted": after_muted if after_muted is not None else was_muted,
            "delta": delta,
            "confirm_required": False,
            "spoken_ack": ack,
            "detail": detail or f"{current_vol}% -> {new_vol}% (muted={was_muted})",
            "tools": tool_log,
        }

    # 7d. direct_type (G2, G36 & G43: AX focused editable -> BipNative type_raw -> pbcopy fallback)
    if action == "direct_type":
        text = str(intent.params.get("text") or "")
        submit = bool(intent.params.get("submit", False))
        if not text:
            return {
                "ok": False,
                "verified": False,
                "action": action,
                "sub_action": intent.sub_action,
                "confirm_required": False,
                "spoken_ack": "Nothing to type.",
                "detail": "Empty text",
                "tools": tool_log,
            }

        ok = False
        verified = False
        detail = ""
        method = "type_text"
        target_how = "none"
        target_app = str(intent.params.get("app") or "").strip()
        elements: Sequence[Any] | None = screen_elements

        if execute_tool_fn is not None:
            # "type X in <app>": bring <app> forward first, then read its fresh snapshot.
            if target_app and target_app.lower() != str(front_app or "").strip().lower():
                app_ok, app_detail, _ = await _call_tool(execute_tool_fn, "open_app", {"app": target_app}, tool_log)
                if not app_ok:
                    return {
                        "ok": False, "verified": False, "action": action, "sub_action": intent.sub_action,
                        "method": "open_app", "confirm_required": False,
                        "spoken_ack": f"I couldn't bring {target_app} up to type there.",
                        "detail": app_detail or f"open_app {target_app} failed", "tools": tool_log,
                    }
                await _sleep_maybe_sync(DIRECT_TYPE_APP_SETTLE_SEC, sleep_fn)
                if refresh_screen_fn is not None:
                    fresh = refresh_screen_fn()
                    if inspect.isawaitable(fresh):
                        fresh = await fresh
                    if isinstance(fresh, Mapping):
                        elements = list(fresh.get("elements") or [])
                        front_app = str(fresh.get("front_app") or front_app)
            target_ref, target_how = pick_direct_type_target(elements)
            if target_how == "blocked":
                where = target_app or front_app or "here"
                return {
                    "ok": False, "verified": False, "action": action, "sub_action": intent.sub_action,
                    "method": "none", "confirm_required": False,
                    "spoken_ack": "I don't see a text box to type into here.",
                    "detail": f"No text field in {where}; keyboard focus is on a list, never typed blind",
                    "tools": tool_log,
                }
            if target_ref is not None:
                ok, detail, raw_res = await _call_tool(
                    execute_tool_fn,
                    "type_text",
                    {"ref": target_ref, "text": text, "submit": submit},
                    tool_log,
                )
                if ok:
                    data = raw_res.get("data") if isinstance(raw_res, Mapping) else None
                    verified = (
                        bool(raw_res.get("verified", (data or {}).get("verified", True)))
                        if isinstance(raw_res, Mapping)
                        else True
                    )

            if not ok:
                method = "type_raw"
                ok, detail, raw_res = await _call_tool(
                    execute_tool_fn,
                    "type_raw",
                    {"text": text, "submit": submit},
                    tool_log,
                )
                if ok:
                    # Keystrokes with no field to read back: verified only where AX can't see the field anyway
                    # (empty snapshot, focused web content); otherwise the turn says it couldn't confirm.
                    blind_default = target_how == "keyboard"
                    verified = (
                        bool(raw_res.get("verified", blind_default))
                        if isinstance(raw_res, Mapping)
                        else blind_default
                    )

        if not ok:
            method = "type_text_direct"
            direct_res = await _async_type_text_direct(
                text,
                submit=submit,
                execute_tool_fn=execute_tool_fn,
                runner=runner,
                driver=scroll_driver,
                sleep_fn=sleep_fn,
                tool_log=tool_log,
            )
            ok = bool(direct_res.get("ok"))
            verified = ok
            detail = str(direct_res.get("detail") or "")

        return {
            "ok": ok,
            "verified": verified,
            "action": action,
            "sub_action": intent.sub_action,
            "chars": len(text),
            "submit": submit,
            "method": method,
            "target": target_how,
            "app": target_app or front_app,
            "confirm_required": False,
            "spoken_ack": "Typed that in." if ok else "Could not type into the focused field.",
            "detail": detail or f"Typed {len(text)} chars via {method}",
            "tools": tool_log,
        }

    # 8. undo_last (G35: time-windowed <=60s & front-app-scoped episodic undo)
    if action == "undo_last":
        top_entry = episodic.peek_undo()
        entry: dict[str, Any] | None = None
        if top_entry is not None and _is_undo_entry_eligible(
            top_entry,
            now=episodic.now(),
            front_app=front_app,
        ):
            top_kind = str(top_entry.get("kind") or "")
            if top_kind in {"delete_file", "trash_app", "close_app", "quit_app", "close_tab"}:
                entry = top_entry

        if entry is not None:
            kind = str(entry.get("kind") or "")
            payload = entry.get("undo_payload") or {}
            if kind in {"delete_file", "trash_app"}:
                exact_tp = str(payload.get("trash_path") or "").strip() or None
                orig_p = str(payload.get("original_path") or "").strip() or None
                inode_val = payload.get("inode")
                rec = recover_from_trash(
                    episodic,
                    target_name="" if exact_tp else str(payload.get("name") or ""),
                    exact_trash_path=exact_tp,
                    expected_original_path=orig_p,
                    expected_inode=inode_val,
                    only_apps=(kind == "trash_app"),
                    record_undo=False,
                    trash_dir=trash_dir,
                    fallback_restore_dir=fallback_restore_dir,
                    allowed_roots=allowed_roots,
                    runner=runner,
                )
                ok = bool(rec.get("ok"))
                if ok:
                    episodic.pop_undo()
                if ok and kind == "trash_app" and rec.get("restored_path"):
                    _run_cmd(("/usr/bin/open", "-a", str(rec["restored_path"])), runner=runner)
                if ok and rec.get("restored_path"):
                    restored_p = pathlib.Path(str(rec["restored_path"]))
                    undo_ack = f"Restored {restored_p.name} to {restored_p.parent.name}."
                elif ok:
                    undo_ack = f"Restored {rec.get('name', 'file')}."
                else:
                    undo_ack = str(rec.get("spoken_ack") or rec.get("error") or "Could not undo deletion.")
                return {
                    **rec,
                    "ok": ok,
                    "action": action,
                    "sub_action": kind,
                    "undone_kind": kind,
                    "fallback_cmd_z": False,
                    "confirm_required": False,
                    "spoken_ack": undo_ack,
                    "detail": str(rec.get("restored_path") or rec.get("error") or ""),
                    "tools": tool_log,
                }
            if kind in {"close_app", "quit_app"}:
                app_name = str(payload.get("app_name") or "").strip()
                if app_name and _APP_NAME_SAFE_RE.fullmatch(app_name):
                    rc, _out, err = _run_cmd(("/usr/bin/open", "-a", app_name), runner=runner)
                    ok = rc == 0
                    if ok:
                        episodic.pop_undo()
                    return {
                        "ok": ok,
                        "action": action,
                        "sub_action": kind,
                        "undone_kind": kind,
                        "fallback_cmd_z": False,
                        "confirm_required": False,
                        "spoken_ack": f"Reopened {app_name}." if ok else f"Could not reopen {app_name}.",
                        "detail": err or app_name,
                        "tools": tool_log,
                    }
            if kind == "close_tab":
                ok, detail, _ = await _call_tool(
                    execute_tool_fn, "press_keys", {"keys": "cmd+shift+t"}, tool_log
                )
                if ok:
                    episodic.pop_undo()
                return {
                    "ok": ok,
                    "action": action,
                    "sub_action": kind,
                    "undone_kind": kind,
                    "fallback_cmd_z": False,
                    "confirm_required": False,
                    "spoken_ack": "Reopened your closed tab." if ok else "Could not reopen tab.",
                    "detail": detail or "cmd+shift+t",
                    "tools": tool_log,
                }

        # Fallback: standard Cmd+Z
        ok, detail, _ = await _call_tool(execute_tool_fn, "press_keys", {"keys": "cmd+z"}, tool_log)
        return {
            "ok": ok,
            "action": action,
            "sub_action": "cmd_z",
            "undone_kind": "cmd_z",
            "fallback_cmd_z": True,
            "confirm_required": False,
            "spoken_ack": "Undid that." if ok else "Could not send undo.",
            "detail": detail or "cmd+z",
            "tools": tool_log,
        }

    # 9. what_did_you_do
    if action == "what_did_you_do":
        answer, items = _format_what_did_you_do(
            intent.sub_action,
            episodic,
            trash_dir=trash_dir,
            allowed_roots=allowed_roots,
        )
        return {
            "ok": True,
            "action": action,
            "sub_action": intent.sub_action,
            "answer": answer,
            "items": items,
            "confirm_required": False,
            "spoken_ack": answer,
            "detail": answer,
            "tools": tool_log,
        }

    # 9b. local_datetime (N20 & L24: offline zero-tool local date/day/time)
    if action == "local_datetime":
        now_dt = datetime.datetime.now()
        kind = str(intent.params.get("kind") or intent.sub_action or "date")
        if kind == "time":
            hour_12 = now_dt.hour % 12 or 12
            ampm = "AM" if now_dt.hour < 12 else "PM"
            answer = f"It's {hour_12}:{now_dt.minute:02d} {ampm}."
        else:
            answer = f"Today is {now_dt.strftime('%A, %B')} {now_dt.day}, {now_dt.year}."
        return {
            "ok": True,
            "verified": True,
            "action": action,
            "sub_action": kind,
            "answer": answer,
            "confirm_required": False,
            "spoken_ack": answer,
            "detail": answer,
            "tools": tool_log,
        }

    # 9c. switch_back_app (R19: deterministic app switch-back via open_app)
    if action == "switch_back_app":
        target_app = str(intent.params.get("app") or "").strip()
        if not target_app or not _APP_NAME_SAFE_RE.fullmatch(target_app):
            return {
                "ok": False,
                "verified": False,
                "action": action,
                "sub_action": intent.sub_action,
                "app": target_app,
                "confirm_required": False,
                "spoken_ack": "Invalid application name.",
                "detail": f"Unsafe app name rejected: {target_app!r}",
                "tools": tool_log,
            }
        if execute_tool_fn is not None:
            ok, detail, _ = await _call_tool(
                execute_tool_fn,
                "open_app",
                {"app": target_app},
                tool_log,
            )
        else:
            rc, _out, detail = _run_cmd(("/usr/bin/open", "-a", target_app), runner=runner)
            ok = rc == 0
        return {
            "ok": ok,
            "verified": ok,
            "action": action,
            "sub_action": target_app.lower(),
            "app": target_app,
            "confirm_required": False,
            "spoken_ack": f"Switched back to {target_app}." if ok else f"Could not switch to {target_app}.",
            "detail": detail or target_app,
            "tools": tool_log,
        }

    # 10. delete_file_confirm (ALWAYS returns confirm_required=True; NEVER auto-deletes!)
    if action == "delete_file_confirm":
        target_name = str(intent.params.get("target_name") or "").strip()
        try:
            candidates = _find_delete_candidates(
                target_name,
                episodic,
                search_dirs=search_dirs,
                allowed_roots=allowed_roots,
            )
        except ValueError as exc:
            return {
                "ok": False,
                "action": action,
                "sub_action": "rejected",
                "target_name": target_name,
                "target_path": "",
                "candidates": [],
                "confirm_required": False,
                "deleted": False,
                "spoken_ack": "Blocked unsafe file path.",
                "detail": str(exc),
                "tools": tool_log,
            }

        if not candidates:
            return {
                "ok": False,
                "action": action,
                "sub_action": "not_found",
                "target_name": target_name,
                "target_path": "",
                "candidates": [],
                "confirm_required": False,
                "deleted": False,
                "spoken_ack": f"I couldn't find {target_name}.",
                "detail": f"No matching file found for {target_name!r}",
                "tools": tool_log,
            }

        primary = candidates[0]
        summary = f"Move {primary.name} to Trash?"
        return {
            "ok": True,
            "action": action,
            "sub_action": "trash",
            "confirm_required": True,
            "deleted": False,
            "risk": "destructive",
            "target_name": primary.name,
            "target_path": str(primary),
            "candidates": [str(p) for p in candidates],
            "summary": summary,
            "spoken_ack": f"Confirm: {summary}",
            "detail": str(primary),
            "tools": tool_log,
        }

    return {
        "ok": False,
        "action": action,
        "sub_action": intent.sub_action,
        "confirm_required": False,
        "spoken_ack": "Unsupported desktop action.",
        "detail": f"Unhandled action: {action}",
        "tools": tool_log,
    }
