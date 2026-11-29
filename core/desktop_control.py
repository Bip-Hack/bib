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
import urllib.parse
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from core.security import (
    detect_prompt_injection,
    strip_invisible_and_control,
)

__all__ = [
    "BROWSER_APP_NAMES",
    "DEFAULT_EPISODIC_PATH",
    "DESKTOP_ACTIONS",
    "EPISODIC_PATH_ENV",
    "MAX_UNDO_STACK",
    "RECENT_SEARCH_TTL_SEC",
    "TRASHED_APP_REOPEN_TTL_SEC",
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
TRASHED_APP_REOPEN_TTL_SEC = 86_400.0  # 24 hours
DEFAULT_SUBPROCESS_TIMEOUT_SEC = 4.0
DEFAULT_YOUTUBE_FETCH_TIMEOUT_SEC = 4.0
MAX_YOUTUBE_HTML_BYTES = 512 * 1024

DESKTOP_ACTIONS: frozenset[str] = frozenset(
    {
        "open_folder",
        "take_screenshot",
        "recover_trash",
        "reopen_app",
        "play_web_result",
        "web_media",
        "smart_scroll",
        "browser_nav",
        "undo_last",
        "what_did_you_do",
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

_ALLOWED_OSASCRIPT_SOURCES: frozenset[str] = frozenset(
    {
        _CHROME_SCROLL_TOP_AS,
        _CHROME_SCROLL_BOTTOM_AS,
        _KEY_CMD_UP_AS,
        _KEY_CMD_DOWN_AS,
        *_CHROME_CLICK_YT_BY_INDEX.values(),
        *_CHROME_CLICK_GOOGLE_BY_INDEX.values(),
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
        elif binary == "/usr/sbin/screencapture" and len(argv) == 3 and argv[1] == "-x":
            proc = subprocess.run(
                ["/usr/sbin/screencapture", "-x", argv[2]],
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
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
    *,
    runner: CommandRunner | None = None,
    timeout: float = DEFAULT_SUBPROCESS_TIMEOUT_SEC,
) -> SubprocessResult:
    if script not in _ALLOWED_OSASCRIPT_SOURCES:
        raise ValueError("Refused non-allowlisted AppleScript source")
    return _run_cmd(("/usr/bin/osascript", "-e", script), runner=runner, timeout=timeout)


# ---------------------------------------------------------------------------
# 1. EpisodicContext & TrashItem
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class TrashItem:
    """Structured metadata for an item currently sitting in `~/.Trash`."""

    name: str
    trash_path: str
    is_app: bool
    mtime: float
    ctime: float
    original_path_hint: str = ""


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
            self._data = state

    def _save(self) -> None:
        with self._lock:
            parent = self._path.parent
            if parent.is_symlink():
                raise ValueError(f"Refusing symlinked episodic directory: {parent}")
            parent.mkdir(parents=True, exist_ok=True)
            os.chmod(parent, 0o700)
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

    # --- Recording Methods ---

    def record_deleted_file(
        self,
        original_path: str | pathlib.Path,
        trash_path: str | pathlib.Path,
        source: str = "bip",
    ) -> dict[str, Any]:
        """Record a deleted/trashed file with its exact original and Trash paths."""
        orig_str = str(original_path)
        trash_str = str(trash_path)
        name = pathlib.Path(orig_str).name or pathlib.Path(trash_str).name
        entry: dict[str, Any] = {
            "original_path": orig_str,
            "trash_path": trash_str,
            "name": name,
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
    ) -> dict[str, Any]:
        """Push an action onto the bounded 25-entry undo stack and recent log."""
        entry: dict[str, Any] = {
            "kind": str(kind or "action"),
            "summary": strip_invisible_and_control(str(summary or "")).strip(),
            "undo_payload": dict(undo_payload) if undo_payload else {},
            "ts": self._now(),
        }
        with self._lock:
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
        """Mark a restored trash path so future recoveries don't match stale records."""
        target_str = str(trash_path)
        try:
            target_resolved = str(pathlib.Path(target_str).resolve())
        except OSError:
            target_resolved = target_str
        with self._lock:
            changed = False
            for item in self._data["deleted_files"]:
                tp = str(item.get("trash_path", ""))
                if tp in {target_str, target_resolved}:
                    item["restored"] = True
                    changed = True
            for item in self._data["closed_apps"]:
                tp = str(item.get("trash_path", ""))
                if tp in {target_str, target_resolved}:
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

        # Build lookup maps from ledger (newest entry wins)
        hint_by_trash_path: dict[str, str] = {}
        hint_by_name: dict[str, str] = {}
        with self._lock:
            for rec in self._data["deleted_files"]:
                orig = str(rec.get("original_path") or "").strip()
                tp = str(rec.get("trash_path") or "").strip()
                nm = str(rec.get("name") or "").strip()
                if orig and tp:
                    hint_by_trash_path[tp] = orig
                    try:
                        hint_by_trash_path[str(pathlib.Path(tp).resolve())] = orig
                    except OSError:
                        pass
                if orig and nm:
                    hint_by_name[nm.lower()] = orig
            for rec in self._data["closed_apps"]:
                if not rec.get("was_trashed"):
                    continue
                orig = str(rec.get("app_path") or "").strip()
                tp = str(rec.get("trash_path") or "").strip()
                app_name = str(rec.get("app_name") or "").strip()
                if orig and tp:
                    hint_by_trash_path[tp] = orig
                    try:
                        hint_by_trash_path[str(pathlib.Path(tp).resolve())] = orig
                    except OSError:
                        pass
                if orig and app_name:
                    hint_by_name[f"{app_name.lower()}.app"] = orig

        items: list[TrashItem] = []
        seen = 0
        try:
            with os.scandir(resolved_trash) as it:
                for entry in it:
                    seen += 1
                    if seen > MAX_TRASH_SCAN_ENTRIES:
                        break
                    name = entry.name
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
                    hint = hint_by_trash_path.get(entry_path) or hint_by_name.get(name.lower(), "")
                    items.append(
                        TrashItem(
                            name=name,
                            trash_path=entry_path,
                            is_app=is_app,
                            mtime=float(st.st_mtime),
                            ctime=float(st.st_ctime),
                            original_path_hint=hint,
                        )
                    )
        except OSError:
            return []

        # Sort newest-first: group ctime into 2s buckets so real Trash moves (updated ctime)
        # outrank older moves, while same-second synthetic mtime ordering works deterministically.
        items.sort(
            key=lambda it: (int(it.ctime // 2), it.mtime, it.ctime, it.name),
            reverse=True,
        )
        return items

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

    is_app = src.name.lower().endswith(".app")
    episodic.record_deleted_file(str(src), str(dst), source="bip")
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
                "name": src.name,
            },
        )

    return {
        "ok": True,
        "name": src.name,
        "original_path": str(src),
        "trash_path": str(dst),
        "is_app": is_app,
    }


def _match_trash_item_by_name(items: Sequence[TrashItem], target_name: str) -> TrashItem | None:
    needle = strip_invisible_and_control(target_name).strip().lower()
    if not needle:
        return items[0] if items else None
    # 1. Exact name or stem match
    for item in items:
        low = item.name.lower()
        stem = pathlib.Path(item.name).stem.lower()
        if low == needle or stem == needle:
            return item
    # 2. Substring match
    for item in items:
        if needle in item.name.lower():
            return item
    return None


def _select_trash_candidate(
    episodic: EpisodicContext,
    resolved_trash: pathlib.Path,
    *,
    target_name: str = "",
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

    if target_name:
        return _match_trash_item_by_name(trash_items, target_name)

    by_path: dict[str, TrashItem] = {}
    for item in trash_items:
        by_path[item.trash_path] = item
        try:
            by_path[str(pathlib.Path(item.trash_path).resolve())] = item
        except OSError:
            pass

    # Prefer newest matching item from EpisodicContext ledger that is still in Trash
    if only_apps:
        for rec in reversed(episodic.closed_apps):
            if rec.get("restored") or not rec.get("was_trashed"):
                continue
            tp = str(rec.get("trash_path") or "").strip()
            if tp in by_path:
                return by_path[tp]
    for rec in reversed(episodic.deleted_files):
        if rec.get("restored"):
            continue
        tp = str(rec.get("trash_path") or "").strip()
        if tp in by_path:
            candidate = by_path[tp]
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
    only_apps: bool = False,
    open_trash_first: bool = False,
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

    item = _select_trash_candidate(
        episodic,
        resolved_trash,
        target_name=target_name,
        only_apps=only_apps,
        allowed_roots=allowed_roots,
    )
    if item is None:
        return {
            "ok": False,
            "opened_trash": opened_trash,
            "error": (
                f"No matching item '{target_name}' found in Trash"
                if target_name
                else "Trash has no matching item to recover"
            ),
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
    episodic.record_action(
        "recover_trash",
        f"Restored {item.name} to {dst.parent}",
        {
            "name": item.name,
            "restored_path": str(dst),
            "from_trash": str(src),
            "is_app": item.is_app,
        },
    )
    return {
        "ok": True,
        "name": item.name,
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

    # Handle edge jumps ("top" / "bottom")
    if norm_edge in {"top", "bottom"}:
        if _is_chrome_like_app(front_app):
            script = _CHROME_SCROLL_TOP_AS if norm_edge == "top" else _CHROME_SCROLL_BOTTOM_AS
            rc, _out, _err = _run_static_osascript(script, runner=runner)
            if rc == 0:
                return {
                    "ok": True,
                    "direction": norm_dir,
                    "edge": norm_edge,
                    "region": norm_region,
                    "amount": clamped_amount,
                    "steps": 1,
                    "total_px": 0,
                    "method": "chrome_js",
                }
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
        key_script = _KEY_CMD_UP_AS if norm_edge == "top" else _KEY_CMD_DOWN_AS
        rc, _out, err = _run_static_osascript(key_script, runner=runner)
        return {
            "ok": rc == 0,
            "direction": norm_dir,
            "edge": norm_edge,
            "region": norm_region,
            "amount": clamped_amount,
            "keys": chord,
            "steps": 1,
            "total_px": 0,
            "method": "key_chord",
            "error": err if rc != 0 else "",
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
        rx = 0.80
        pane_x_min, pane_x_max = wx + ww * 0.62, wx + ww * 0.96
    else:
        rx = 0.58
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
    r"\b(?:restore|recover)\s+(?P<name>[A-Za-z0-9 ._+-]{1,80}?)\s+from\s+(?:the\s+|my\s+)?(?:trash|trash\s*can|bin)\b",
    re.IGNORECASE,
)
_RECOVER_AFTER_VERB_NAME_RE = re.compile(
    r"\b(?:recover|restore|untrash)\s+(?P<name>[A-Za-z0-9._+-]{2,80})$",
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
        "last file",
        "the last file",
        "the last deleted file",
        "last deleted file",
        "item",
        "everything",
    }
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
    r"\bscroll\b(?:\s+(?:the\s+)?(?P<pre_region>sidebar|side\s+bar|chats?|channels?|left\s+(?:pane|side)|right\s+(?:pane|side)))?"
    r"(?:\s+(?P<pre_mod>way|a\s+lot|a\s+bit|a\s+little|slightly|further))?"
    r"\s+(?P<dir>up|down|left|right)\b"
    r"(?:\s+(?:on\s+|in\s+)?(?:the\s+)?(?P<post_region>sidebar|side\s+bar|chats?|channels?|left\s+(?:pane|side)|right\s+(?:pane|side)))?"
    r"(?:\s+(?P<post_mod>a\s+lot|way\s+more|a\s+bit|a\s+little|slightly|more|further|far))?",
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
    ("next_tab", re.compile(r"^(?:go\s+to\s+|switch\s+to\s+)?next\s+tab$", re.IGNORECASE), False),
    ("prev_tab", re.compile(
        r"^(?:go\s+to\s+|switch\s+to\s+)?(?:previous|prev|last)\s+tab$",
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


def _normalize_utterance(utterance: str) -> str:
    if not isinstance(utterance, str):
        return ""
    cleaned = strip_invisible_and_control(utterance)[:MAX_UTTERANCE_CHARS]
    cleaned = _WHITESPACE_RE.sub(" ", cleaned).strip()
    cleaned = _TRAILING_PUNCT_RE.sub("", cleaned).strip()
    cleaned = _LEADING_WRAPPER_RE.sub("", cleaned).strip()
    cleaned = _TRAILING_POLITE_RE.sub("", cleaned).strip()
    cleaned = _TRAILING_PUNCT_RE.sub("", cleaned).strip()
    return cleaned.lower()


def _is_browser_front(front_app: str) -> bool:
    return str(front_app or "").strip().lower() in BROWSER_APP_NAMES


def _url_site_kind(url: str) -> str:
    low = str(url or "").strip().lower()
    if "youtube.com" in low or "youtu.be" in low:
        return "youtube"
    if "google." in low and ("/search" in low or "q=" in low):
        return "google"
    return ""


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
    if any(tok in low for tok in ("sidebar", "side bar", "chat", "channel", "left")):
        return "sidebar"
    if "right" in low:
        return "right"
    return "main"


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
    normalized = _normalize_utterance(utterance)
    if not normalized:
        return None

    # 0. Never collide with camera_and_wallpaper intents
    if _CAMERA_WALLPAPER_GUARD_RE.search(normalized):
        return None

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
        named_match = _RECOVER_NAMED_FROM_TRASH_RE.search(normalized) or (
            _RECOVER_AFTER_VERB_NAME_RE.search(normalized)
        )
        target_name = named_match.group("name").strip() if named_match else ""
        if target_name.lower() in _GENERIC_RECOVER_NOUNS:
            target_name = ""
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
        target_name = ""
        named_match = _RECOVER_NAMED_FROM_TRASH_RE.search(normalized)
        if named_match:
            target_name = named_match.group("name").strip()
        elif rec_match.groupdict().get("untrash_target"):
            target_name = str(rec_match.group("untrash_target")).strip()
        if target_name.lower() in _GENERIC_RECOVER_NOUNS:
            target_name = ""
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
            query = str((recent_search or {}).get("query") or "")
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
        res = recover_from_trash(
            episodic,
            target_name=str(intent.params.get("target_name") or ""),
            only_apps=bool(intent.params.get("only_apps", False)),
            open_trash_first=bool(intent.params.get("open_trash_first", False)),
            trash_dir=trash_dir,
            fallback_restore_dir=fallback_restore_dir,
            allowed_roots=allowed_roots,
            runner=runner,
        )
        ok = bool(res.get("ok"))
        name = str(res.get("name") or "file")
        return {
            "ok": ok,
            "action": action,
            "sub_action": intent.sub_action,
            "confirm_required": False,
            "spoken_ack": (
                f"Recovered {name} from Trash."
                if ok
                else str(res.get("error") or "Nothing to recover from Trash.")
            ),
            "detail": str(res.get("restored_path") or res.get("error") or ""),
            "tools": tool_log,
            **res,
        }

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

    # 5. play_web_result (YouTube / Google — NEVER Spotify!)
    if action == "play_web_result":
        index = max(1, min(5, int(intent.params.get("index", 1))))
        site = str(intent.params.get("site") or _url_site_kind(active_url) or "youtube").lower()
        query = str(
            intent.params.get("query") or (episodic.last_search or {}).get("query") or ""
        ).strip()

        # 5a. Optional CDP direct click if wired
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

        # 5b. Chrome static AppleScript JS click (zero interpolation)
        script_map = (
            _CHROME_CLICK_YT_BY_INDEX if site == "youtube" else _CHROME_CLICK_GOOGLE_BY_INDEX
        )
        script = script_map.get(index)
        if script is not None and (_is_chrome_like_app(front_app) or not front_app):
            rc, out, _err = _run_static_osascript(script, runner=runner)
            if rc == 0 and out.startswith(("http://", "https://")):
                episodic.record_action(
                    "play_web_result",
                    f"Opened {site} result {index}",
                    {"url": out, "site": site, "index": index},
                )
                return {
                    "ok": True,
                    "action": action,
                    "sub_action": site,
                    "index": index,
                    "site": site,
                    "url": out,
                    "method": "chrome_applescript_js",
                    "confirm_required": False,
                    "spoken_ack": f"Playing result {index}!",
                    "detail": out,
                    "tools": tool_log,
                }

        # 5c. Direct YouTube search HTML parse fallback -> open_url (works even when Chrome JS AE is off!)
        if site == "youtube" and query:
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
            "action": action,
            "sub_action": site,
            "index": index,
            "site": site,
            "url": "",
            "method": "none",
            "confirm_required": False,
            "spoken_ack": f"Could not find result {index} to open.",
            "detail": "No clickable result found via CDP, Chrome JS, or YouTube fallback",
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

    # 6. smart_scroll
    if action == "smart_scroll":
        direction = str(intent.params.get("direction") or "down")
        edge = str(intent.params.get("edge") or "")
        amount = int(intent.params.get("amount", 3))
        region = str(intent.params.get("region") or "main")

        press_sync: Callable[[str], Any] | None = None
        if (
            execute_tool_fn is not None
            and edge in {"top", "bottom"}
            and not _is_chrome_like_app(front_app)
        ):
            chord = "cmd+up" if edge == "top" else "cmd+down"
            ok, detail, _ = await _call_tool(
                execute_tool_fn, "press_keys", {"keys": chord}, tool_log
            )
            episodic.record_scroll_state(direction, region)
            return {
                "ok": ok,
                "action": action,
                "sub_action": intent.sub_action,
                "confirm_required": False,
                "spoken_ack": intent.spoken_ack if ok else "Could not scroll.",
                "detail": detail or f"Scrolled to {edge}",
                "scroll": {
                    "ok": ok,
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

    # 8. undo_last
    if action == "undo_last":
        entry = episodic.pop_undo()
        if entry is not None:
            kind = str(entry.get("kind") or "")
            payload = entry.get("undo_payload") or {}
            if kind in {"delete_file", "trash_app"}:
                rec = recover_from_trash(
                    episodic,
                    target_name=str(payload.get("name") or ""),
                    only_apps=(kind == "trash_app"),
                    trash_dir=trash_dir,
                    fallback_restore_dir=fallback_restore_dir,
                    allowed_roots=allowed_roots,
                    runner=runner,
                )
                ok = bool(rec.get("ok"))
                if ok and kind == "trash_app" and rec.get("restored_path"):
                    _run_cmd(("/usr/bin/open", "-a", str(rec["restored_path"])), runner=runner)
                return {
                    "ok": ok,
                    "action": action,
                    "sub_action": kind,
                    "undone_kind": kind,
                    "fallback_cmd_z": False,
                    "confirm_required": False,
                    "spoken_ack": (
                        f"Restored {rec.get('name', 'file')}."
                        if ok
                        else str(rec.get("error") or "Could not undo deletion.")
                    ),
                    "detail": str(rec.get("restored_path") or rec.get("error") or ""),
                    "tools": tool_log,
                    **rec,
                }
            if kind in {"close_app", "quit_app"}:
                app_name = str(payload.get("app_name") or "").strip()
                if app_name and _APP_NAME_SAFE_RE.fullmatch(app_name):
                    rc, _out, err = _run_cmd(("/usr/bin/open", "-a", app_name), runner=runner)
                    ok = rc == 0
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
