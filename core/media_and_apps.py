"""macOS App, Window & Media Action Reliability Layer for Bip.

Solves four classes of live macOS reliability failures observed on MBP:
  1. Apple-Music-proof Spotify control (`SpotifyController`) with static allowlisted
     `osascript` commands, fast bounded timeout (1.2 s), TCC Automation-blocked
     detection (`-1743`, `errAEEventNotPermitted`, timeout `rc=124`) + 60 s backoff,
     and safe `open -a Spotify` + keyboard-shortcut fallback (`space`, `cmd+right`,
     `cmd+left`) that NEVER falls through to HID media keys / Apple Music.
  2. XPC-helper-proof app reopen guard (`is_background_helper_detail`,
     `is_suspicious_helper_activation`, `reopen_app_window`, `reopen_regular_app`)
     that detects XPC/helper activations (e.g. `LinkedNotesUIService`) and reopens
     a visible window via validated static-flag `/usr/bin/open -a <CanonicalApp>`.
  3. Pronoun & window-target resolver (`resolve_window_target_app`) so follow-ups
     like "put it on the screen" resolve to the most recent real user app when
     `front_app` is empty or a helper/harness process (`LinkedNotesUIService`,
     `Terminal`, `BipOverlay`, `BipNative`).
  4. Compound dual-window split parser (`detect_dual_window_split`) for natural
     multi-window commands like "put Chrome on the left and Notes on the right".
"""

from __future__ import annotations

import asyncio
import inspect
import re
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any

from core import chrome_profile as _chrome_profile

# ---------------------------------------------------------------------------
# Type Aliases
# ---------------------------------------------------------------------------

SubprocessResult = tuple[int, str, str]
SubprocessRunner = Callable[..., Awaitable[SubprocessResult] | SubprocessResult]
PressKeysFn = Callable[
    [str], Awaitable[dict[str, Any] | bool | None] | dict[str, Any] | bool | None
]
SleepFn = Callable[[float], Awaitable[None]]
ClockFn = Callable[[], float]

# ---------------------------------------------------------------------------
# Constants: Spotify Static Allowlist & Shortcuts (zero string interpolation)
# ---------------------------------------------------------------------------

SPOTIFY_OPEN_ARGV: tuple[str, ...] = ("/usr/bin/open", "-a", "Spotify")

SPOTIFY_OSASCRIPT_COMMANDS: dict[str, tuple[str, ...]] = {
    "play": ("/usr/bin/osascript", "-e", 'tell application "Spotify" to play'),
    "pause": ("/usr/bin/osascript", "-e", 'tell application "Spotify" to pause'),
    "play_pause": ("/usr/bin/osascript", "-e", 'tell application "Spotify" to playpause'),
    "toggle": ("/usr/bin/osascript", "-e", 'tell application "Spotify" to playpause'),
    "stop": ("/usr/bin/osascript", "-e", 'tell application "Spotify" to pause'),
    "next": ("/usr/bin/osascript", "-e", 'tell application "Spotify" to next track'),
    "previous": ("/usr/bin/osascript", "-e", 'tell application "Spotify" to previous track'),
}

ALLOWED_SPOTIFY_OSASCRIPT_COMMANDS: frozenset[tuple[str, ...]] = frozenset(
    SPOTIFY_OSASCRIPT_COMMANDS.values()
)

SPOTIFY_KEYBOARD_SHORTCUTS: dict[str, str] = {
    "play": "space",
    "pause": "space",
    "play_pause": "space",
    "toggle": "space",
    "stop": "space",
    "next": "cmd+right",
    "previous": "cmd+left",
}

SPOTIFY_BADGE_LABELS: dict[str, str] = {
    "play": "Spotify: Play",
    "pause": "Spotify: Pause",
    "play_pause": "Spotify: Play/Pause",
    "next": "Spotify: Next Track",
    "previous": "Spotify: Previous Track",
}

SPOTIFY_AUTOMATION_HINT = (
    "Grant Automation permission for Spotify in System Settings > Privacy & Security > Automation "
    "for silent background playback control."
)

DEFAULT_OSASCRIPT_TIMEOUT_SEC = 1.2
DEFAULT_OPEN_TIMEOUT_SEC = 2.0
DEFAULT_KEYBOARD_SETTLE_SEC = 0.35
DEFAULT_AUTOMATION_BACKOFF_SEC = 60.0

_SPOTIFY_PLAY_INTENT_RE = re.compile(
    r"\b(?:play|resume|start|unpause|abspielen|weiter|fortsetzen|spiel\w*)\b",
    re.IGNORECASE,
)
_SPOTIFY_PAUSE_INTENT_RE = re.compile(
    r"\b(?:pause|stop|halt|stopp|pausier\w*|anhalten)\b",
    re.IGNORECASE,
)
_EXPLICIT_APPLE_MUSIC_RE = re.compile(
    r"(?:\bapple\s+music\b|\b(?:open|in|on|using|via)\s+music\b)",
    re.IGNORECASE,
)

# ---------------------------------------------------------------------------
# Constants: App Name Validation, Canonicalization & Helper Detection
# ---------------------------------------------------------------------------

APP_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._+-]{0,63}$")

APP_ALIASES: dict[str, str] = {
    "chrome": "Google Chrome",
    "google chrome": "Google Chrome",
    "safari": "Safari",
    "arc": "Arc",
    "firefox": "Firefox",
    "brave": "Brave Browser",
    "brave browser": "Brave Browser",
    "notes": "Notes",
    "apple notes": "Notes",
    "spotify": "Spotify",
    "music": "Music",
    "apple music": "Music",
    "slack": "Slack",
    "vscode": "Visual Studio Code",
    "vs code": "Visual Studio Code",
    "code": "Visual Studio Code",
    "visual studio code": "Visual Studio Code",
    "cursor": "Cursor",
    "figma": "Figma",
    "terminal": "Terminal",
    "iterm": "iTerm",
    "iterm2": "iTerm",
    "warp": "Warp",
    "finder": "Finder",
    "calendar": "Calendar",
    "apple calendar": "Calendar",
    "reminders": "Reminders",
    "apple reminders": "Reminders",
    "mail": "Mail",
    "apple mail": "Mail",
    "messages": "Messages",
    "imessage": "Messages",
    "linear": "Linear",
    "notion": "Notion",
    "obsidian": "Obsidian",
    "zoom": "Zoom",
    "discord": "Discord",
    "telegram": "Telegram",
    "whatsapp": "WhatsApp",
    "preview": "Preview",
    "photos": "Photos",
    "calculator": "Calculator",
    "keynote": "Keynote",
    "pages": "Pages",
    "numbers": "Numbers",
    "activity monitor": "Activity Monitor",
    "settings": "System Settings",
    "system settings": "System Settings",
    "system preferences": "System Settings",
}

_HELPER_TOKEN_RE = re.compile(
    r"(?:UIService|ViewService|XPCService|XPC|Helper|Agent|Daemon|Extension)",
    re.IGNORECASE,
)

_DETAIL_PREFIX_RE = re.compile(
    r"^\s*(?:activated|opened|focused|launched|reopened|switched\s+to|frontmost)\s+",
    re.IGNORECASE,
)

_ZERO_WINDOW_RE = re.compile(
    r"\b(?:0\s+windows?|no\s+visible\s+windows?|no\s+windows?)\b",
    re.IGNORECASE,
)

_HARNESS_OVERLAY_APPS: frozenset[str] = frozenset(
    {
        "bipoverlay",
        "bipnative",
        "biplauncher",
        "bip",
        "notificationcenter",
        "controlcenter",
        "windowserver",
        "loginwindow",
        "dock",
        "spotlight",
    }
)

_RUNNER_SHELL_APPS: frozenset[str] = frozenset(
    {
        "terminal",
        "iterm",
        "iterm2",
        "python",
        "python3",
    }
)

_PRONOUN_REF_RE = re.compile(
    r"\b(?:it|that|this|the\s+window|that\s+window|this\s+window|the\s+app|that\s+app|this\s+app)\b",
    re.IGNORECASE,
)

_PRONOUN_ARG_VALUES: frozenset[str] = frozenset(
    {
        "it",
        "that",
        "this",
        "window",
        "the window",
        "that window",
        "this window",
        "the app",
        "that app",
    }
)

# Dual-window split parsing regexes
_DUAL_SPLIT_SIDE_CLAUSE_RE = re.compile(
    r"^(?P<app>.+?)\s+(?:(?:on|to|in|at)\s+(?:the\s+)?)?"
    r"(?P<side>left|right)(?:\s+(?:half|side|screen))?$",
    re.IGNORECASE,
)
_DUAL_SPLIT_SIDE_BY_SIDE_RE = re.compile(
    r"^(?:(?:please\s+)?(?:put|place|split|tile|arrange|snap|show|open)\s+)?"
    r"(?:(?:the\s+)?screen\s+(?:with|between)\s+|screen\s+)?"
    r"(?P<first>.+?)\s+(?:and|&)\s+(?P<second>.+?)\s+"
    r"(?:side\s+by\s+side|next\s+to\s+each\s+other|split(?:\s+screen)?)$",
    re.IGNORECASE,
)
_DUAL_SPLIT_PREFIX_SPLIT_RE = re.compile(
    r"^(?:please\s+)?split(?:\s+screen)?(?:\s+between)?\s+"
    r"(?P<first>.+?)\s+(?:and|&)\s+(?P<second>.+?)$",
    re.IGNORECASE,
)
_LEADING_WINDOW_VERBS_RE = re.compile(
    r"^(?:(?:please|can\s+you|could\s+you)\s+)*"
    r"(?:(?:put|place|move|snap|tile|arrange|position|open|show|stick|keep|set|send)\s+)+",
    re.IGNORECASE,
)
_LEADING_DETERMINER_RE = re.compile(r"^(?:the|my)\s+", re.IGNORECASE)
_TRAILING_POLITE_RE = re.compile(r"(?:,?\s*please)+$", re.IGNORECASE)
_TRAILING_WINDOW_NOUN_RE = re.compile(r"\s+(?:window|app)$", re.IGNORECASE)
_NON_APP_STOPWORDS: frozenset[str] = frozenset(
    {
        "a",
        "an",
        "and",
        "at",
        "back",
        "down",
        "go",
        "half",
        "here",
        "in",
        "it",
        "left",
        "look",
        "move",
        "my",
        "now",
        "on",
        "open",
        "or",
        "put",
        "right",
        "screen",
        "side",
        "snap",
        "split",
        "that",
        "the",
        "then",
        "there",
        "this",
        "to",
        "turn",
        "up",
        "window",
    }
)


# ---------------------------------------------------------------------------
# Safe Async Subprocess Execution (static argv only, zero shell invocation)
# ---------------------------------------------------------------------------


_SPOTIFY_SCRIPT_BY_CMD: dict[tuple[str, ...], str] = {
    cmd: cmd[2] for cmd in ALLOWED_SPOTIFY_OSASCRIPT_COMMANDS
}


async def run_static_subprocess(
    argv: Sequence[str],
    timeout: float = DEFAULT_OPEN_TIMEOUT_SEC,
) -> SubprocessResult:
    """Execute strictly allowlisted macOS system binaries (literal path, zero shell, no *argv)."""
    cmd = tuple(argv)
    if not cmd:
        raise ValueError("Subprocess argv must be non-empty")
    proc: asyncio.subprocess.Process | None = None
    try:
        if cmd in _SPOTIFY_SCRIPT_BY_CMD:
            script = _SPOTIFY_SCRIPT_BY_CMD[cmd]
            proc = await asyncio.create_subprocess_exec(
                "/usr/bin/osascript",
                "-e",
                script,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        elif _chrome_profile.is_profile_open_argv(cmd) and len(cmd) == 5:
            proc = await asyncio.create_subprocess_exec(
                "/usr/bin/open", "-na", _chrome_profile.APP_NAME, "--args", cmd[4],
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            )
        elif _chrome_profile.is_profile_open_argv(cmd):
            proc = await asyncio.create_subprocess_exec(
                "/usr/bin/open", "-na", _chrome_profile.APP_NAME, "--args", cmd[4], cmd[5],
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            )
        elif (
            len(cmd) == 5
            and cmd[:4] == ("/usr/bin/osascript", "-e", _chrome_profile.ACTIVATE_PID_AS, "--")
            and cmd[4].isdigit()
        ):
            proc = await asyncio.create_subprocess_exec(
                "/usr/bin/osascript", "-e", _chrome_profile.ACTIVATE_PID_AS, "--", cmd[4],
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            )
        elif len(cmd) == 3 and cmd[0] == "/usr/bin/open" and cmd[1] == "-a":
            app_arg = str(cmd[2]).strip()
            if ".." in app_arg or not APP_NAME_RE.fullmatch(app_arg):
                raise ValueError(f"Rejected unsafe app name for /usr/bin/open: {app_arg!r}")
            proc = await asyncio.create_subprocess_exec(
                "/usr/bin/open",
                "-a",
                app_arg,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        else:
            raise ValueError(f"Refused non-allowlisted subprocess command: {cmd[0]!r}")
        out_b, err_b = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        rc = int(proc.returncode if proc.returncode is not None else 1)
        return (
            rc,
            out_b.decode("utf-8", errors="replace").strip(),
            err_b.decode("utf-8", errors="replace").strip(),
        )
    except TimeoutError:
        if proc is not None:
            try:
                proc.kill()
                await proc.wait()
            except Exception:
                pass
        return (124, "", "timeout")
    except ValueError:
        raise
    except Exception as exc:
        return (1, "", str(exc))


async def _invoke_runner(
    runner: SubprocessRunner,
    argv: tuple[str, ...],
    timeout: float,
) -> SubprocessResult:
    """Call an injected sync or async subprocess runner accepting `(argv, timeout)` or `(argv,)`."""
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
        res = runner(argv, timeout)

    if inspect.isawaitable(res):
        res = await res
    rc, out, err = res
    return (int(rc), str(out or ""), str(err or ""))


# ---------------------------------------------------------------------------
# 1. Apple-Music-Proof Spotify Controller
# ---------------------------------------------------------------------------


def normalize_spotify_verb(action: str, utterance: str = "") -> str:
    """Map a media_control action + utterance to a canonical Spotify verb."""
    act = str(action or "play_pause").strip().lower()
    utt = str(utterance or "").strip().lower()
    if act in {"play", "pause", "next", "previous"}:
        return act
    if act == "stop":
        return "pause"
    if act in {"toggle", "play_pause", ""}:
        has_play = bool(_SPOTIFY_PLAY_INTENT_RE.search(utt))
        has_pause = bool(_SPOTIFY_PAUSE_INTENT_RE.search(utt))
        if has_play and not has_pause:
            return "play"
        if has_pause and not has_play:
            return "pause"
        return "play_pause"
    return "play_pause"


def is_automation_blocked_error(rc: int, stderr: str = "") -> bool:
    """Return True when osascript indicates macOS TCC Automation denial or modal timeout."""
    if int(rc) == 124:
        return True
    low = str(stderr or "").lower()
    if not low:
        return False
    return (
        "-1743" in low
        or "erraeeventnotpermitted" in low
        or "not authorized to send apple events" in low
        or "not authorised to send apple events" in low
    )


def should_target_spotify(
    utterance: str,
    *,
    front_app: str = "",
    recent_apps: Sequence[str] = (),
    preferred_apps: Mapping[str, str] | None = None,
    spotify_running: bool = False,
) -> bool:
    """Decide whether a media command should target Spotify instead of Apple Music."""
    utt_low = str(utterance or "").strip().lower()
    front_low = str(front_app or "").strip().lower()

    if "spotify" in utt_low:
        return True
    if _EXPLICIT_APPLE_MUSIC_RE.search(utt_low):
        return False
    if front_low == "spotify":
        return True
    if front_low in {"music", "apple music"}:
        return False

    for app in recent_apps:
        low = str(app or "").strip().lower()
        if low == "spotify":
            return True
        if low in {"music", "apple music"}:
            return False

    if preferred_apps:
        pref_music = str(preferred_apps.get("music", "") or "").strip().lower()
        if pref_music == "spotify":
            return True
        if pref_music in {"music", "apple music"}:
            return False

    return bool(spotify_running)


class SpotifyController:
    """Apple-Music-proof async Spotify controller with TCC backoff and keyboard fallback.

    CRITICAL GUARANTEE: `control()` NEVER returns `None`, so callers never fall
    through to a generic macOS HID media key that launches Apple Music.
    """

    def __init__(
        self,
        *,
        osascript_runner: SubprocessRunner | None = None,
        open_runner: SubprocessRunner | None = None,
        press_keys_fn: PressKeysFn | None = None,
        sleep_fn: SleepFn | None = None,
        clock_fn: ClockFn | None = None,
        osascript_timeout: float = DEFAULT_OSASCRIPT_TIMEOUT_SEC,
        open_timeout: float = DEFAULT_OPEN_TIMEOUT_SEC,
        settle_sec: float = DEFAULT_KEYBOARD_SETTLE_SEC,
        automation_backoff_sec: float = DEFAULT_AUTOMATION_BACKOFF_SEC,
        log_fn: Callable[[str], None] | None = None,
    ) -> None:
        self._osascript_runner: SubprocessRunner = osascript_runner or run_static_subprocess
        self._open_runner: SubprocessRunner = open_runner or run_static_subprocess
        self._press_keys_fn: PressKeysFn | None = press_keys_fn
        self._sleep_fn: SleepFn = sleep_fn or asyncio.sleep
        self._clock: ClockFn = clock_fn or time.monotonic
        self._osascript_timeout: float = max(0.05, float(osascript_timeout))
        self._open_timeout: float = max(0.05, float(open_timeout))
        self._settle_sec: float = max(0.0, float(settle_sec))
        self._automation_backoff_sec: float = max(0.0, float(automation_backoff_sec))
        self._log_fn: Callable[[str], None] | None = log_fn

        self._automation_blocked: bool = False
        self._automation_blocked_until: float = 0.0
        self._last_automation_error: str = ""

    def _log(self, message: str) -> None:
        if self._log_fn is not None:
            self._log_fn(message)

    @property
    def automation_blocked(self) -> bool:
        """True while inside the Automation-blocked backoff window."""
        if not self._automation_blocked:
            return False
        if self._clock() >= self._automation_blocked_until:
            self._automation_blocked = False
            self._automation_blocked_until = 0.0
            return False
        return True

    @property
    def automation_blocked_remaining_sec(self) -> float:
        """Seconds remaining in the Automation-blocked backoff window (0.0 if inactive)."""
        if not self.automation_blocked:
            return 0.0
        return max(0.0, self._automation_blocked_until - self._clock())

    def reset_automation_backoff(self) -> None:
        """Clear cached Automation-blocked state (e.g. after user grants TCC permission)."""
        self._automation_blocked = False
        self._automation_blocked_until = 0.0
        self._last_automation_error = ""

    async def _run_allowlisted_osascript(self, verb: str) -> SubprocessResult:
        cmd = SPOTIFY_OSASCRIPT_COMMANDS.get(verb)
        if cmd is None or cmd not in ALLOWED_SPOTIFY_OSASCRIPT_COMMANDS:
            raise ValueError(f"Refused non-allowlisted Spotify verb: {verb!r}")
        return await _invoke_runner(self._osascript_runner, cmd, self._osascript_timeout)

    async def _dispatch_keyboard_fallback(
        self,
        verb: str,
        *,
        automation_blocked: bool,
        osascript_err: str = "",
    ) -> dict[str, Any]:
        badge = SPOTIFY_BADGE_LABELS.get(verb, "Spotify Media")
        shortcut = SPOTIFY_KEYBOARD_SHORTCUTS.get(verb, "space")

        open_rc, _open_out, open_err = await _invoke_runner(
            self._open_runner,
            SPOTIFY_OPEN_ARGV,
            self._open_timeout,
        )
        if open_rc != 0:
            self._log(
                f"[spotify] open -a Spotify failed (rc={open_rc}, err={open_err or 'unknown'})"
            )
            result: dict[str, Any] = {
                "ok": False,
                "detail": f"spotify_open_failed:{verb}",
                "method": "keyboard_fallback",
                "verb": verb,
                "badge_text": badge,
                "bytes_uploaded": 0,
                "automation_blocked": automation_blocked,
                "error": open_err or f"open -a Spotify failed (rc={open_rc})",
            }
            if automation_blocked:
                result["hint"] = SPOTIFY_AUTOMATION_HINT
            return result

        if self._settle_sec > 0.0:
            await self._sleep_fn(self._settle_sec)

        if self._press_keys_fn is None:
            result = {
                "ok": False,
                "detail": f"spotify_keyboard_unavailable:{verb}",
                "method": "keyboard_fallback",
                "verb": verb,
                "keys": shortcut,
                "badge_text": badge,
                "bytes_uploaded": 0,
                "automation_blocked": automation_blocked,
                "error": "No press_keys_fn configured for Spotify keyboard fallback",
            }
            if automation_blocked:
                result["hint"] = SPOTIFY_AUTOMATION_HINT
            return result

        try:
            key_res = self._press_keys_fn(shortcut)
            if inspect.isawaitable(key_res):
                key_res = await key_res
        except Exception as exc:
            self._log(f"[spotify] press_keys({shortcut!r}) raised: {exc}")
            result = {
                "ok": False,
                "detail": f"spotify_keyboard_failed:{verb}",
                "method": "keyboard_fallback",
                "verb": verb,
                "keys": shortcut,
                "badge_text": badge,
                "bytes_uploaded": 0,
                "automation_blocked": automation_blocked,
                "error": str(exc),
            }
            if automation_blocked:
                result["hint"] = SPOTIFY_AUTOMATION_HINT
            return result

        key_ok = True
        key_err = ""
        if isinstance(key_res, bool):
            key_ok = key_res
        elif isinstance(key_res, Mapping):
            key_ok = bool(key_res.get("ok", True))
            key_err = str(key_res.get("error") or key_res.get("detail") or "")

        if not key_ok:
            result = {
                "ok": False,
                "detail": f"spotify_keyboard_failed:{verb}",
                "method": "keyboard_fallback",
                "verb": verb,
                "keys": shortcut,
                "badge_text": badge,
                "bytes_uploaded": 0,
                "automation_blocked": automation_blocked,
                "error": key_err or f"press_keys({shortcut}) returned failure",
            }
            if automation_blocked:
                result["hint"] = SPOTIFY_AUTOMATION_HINT
            return result

        self._log(f"[spotify] Dispatched keyboard fallback ({shortcut}) for verb={verb}")
        result = {
            "ok": True,
            "detail": f"spotify_keyboard:{verb}",
            "method": "keyboard_fallback",
            "verb": verb,
            "keys": shortcut,
            "badge_text": badge,
            "bytes_uploaded": 0,
            "automation_blocked": automation_blocked,
        }
        if automation_blocked:
            result["hint"] = SPOTIFY_AUTOMATION_HINT
        if osascript_err:
            result["osascript_error"] = osascript_err
        return result

    async def control(self, action: str, *, utterance: str = "") -> dict[str, Any]:
        """Execute a Spotify media action with Automation backoff + safe keyboard fallback.

        Never returns `None` so callers cannot accidentally fall back to Apple Music.
        """
        verb = normalize_spotify_verb(action, utterance)
        badge = SPOTIFY_BADGE_LABELS.get(verb, "Spotify Media")

        if self.automation_blocked:
            remaining = self.automation_blocked_remaining_sec
            self._log(
                f"[spotify] Automation backoff active ({remaining:.1f}s left); "
                f"using keyboard fallback for {verb}"
            )
            return await self._dispatch_keyboard_fallback(
                verb,
                automation_blocked=True,
                osascript_err=self._last_automation_error,
            )

        rc, _out, err = await self._run_allowlisted_osascript(verb)
        if rc == 0:
            self._automation_blocked = False
            self._automation_blocked_until = 0.0
            self._last_automation_error = ""
            self._log(f"[spotify] Routed media_control({verb}) via osascript")
            return {
                "ok": True,
                "detail": f"spotify:{verb}",
                "method": "osascript",
                "verb": verb,
                "badge_text": badge,
                "bytes_uploaded": 0,
                "automation_blocked": False,
            }

        blocked = is_automation_blocked_error(rc, err)
        if blocked:
            self._automation_blocked = True
            self._automation_blocked_until = self._clock() + self._automation_backoff_sec
            self._last_automation_error = err or f"rc={rc}"
            self._log(
                f"[spotify] Automation blocked (rc={rc}, err={err or 'timeout'}); "
                f"backing off for {self._automation_backoff_sec:.0f}s and using keyboard fallback"
            )
        else:
            self._log(
                f"[spotify] osascript failed (rc={rc}, err={err or 'unknown'}); "
                "using Spotify keyboard fallback"
            )

        return await self._dispatch_keyboard_fallback(
            verb,
            automation_blocked=blocked,
            osascript_err=err or f"rc={rc}",
        )


# ---------------------------------------------------------------------------
# 2. XPC-Helper-Proof App Validation & Reopen Guard
# ---------------------------------------------------------------------------


def validate_app_name(app_name: str) -> str:
    """Strictly validate a macOS application name for safe `/usr/bin/open -a` argv use.

    Enforces `^[A-Za-z0-9][A-Za-z0-9 ._+-]{0,63}$`, rejecting empty strings, `..`, `/`, `\\`,
    leading `-` flags, and any control or shell metacharacters.
    """
    if not isinstance(app_name, str):
        raise ValueError("App name must be a string")
    cleaned = app_name.strip()
    if not cleaned:
        raise ValueError("App name must be non-empty")
    if "\x00" in cleaned or "/" in cleaned or "\\" in cleaned:
        raise ValueError(f"Illegal path separator or null byte in app name: {app_name!r}")
    if ".." in cleaned:
        raise ValueError(f"Path traversal sequence '..' not allowed in app name: {app_name!r}")
    if cleaned.startswith("-"):
        raise ValueError(f"App name must not start with '-': {app_name!r}")
    if not APP_NAME_RE.fullmatch(cleaned):
        raise ValueError(f"App name failed strict allowlist regex: {app_name!r}")
    return cleaned


def canonicalize_app_name(
    app_name: str,
    preferred_apps: Mapping[str, str] | None = None,
) -> str:
    """Validate and canonicalize an app name or alias using `preferred_apps` + built-in aliases."""
    validated = validate_app_name(app_name)
    low = " ".join(validated.lower().split())

    if preferred_apps:
        for key, target in preferred_apps.items():
            if str(key or "").strip().lower() == low and str(target or "").strip():
                return validate_app_name(str(target))

    if low in APP_ALIASES:
        return APP_ALIASES[low]

    return validated


def is_background_helper_name(name: str) -> bool:
    """Return True if a process/app name looks like a macOS XPC/helper/overlay service."""
    cleaned = str(name or "").strip()
    if not cleaned:
        return False
    low = cleaned.lower()
    if low in _HARNESS_OVERLAY_APPS:
        return True
    return bool(_HELPER_TOKEN_RE.search(cleaned))


def is_background_helper_detail(detail: str) -> bool:
    """Detect when a native activation detail refers to a background helper or XPC service."""
    text = str(detail or "").strip()
    if not text:
        return False
    target = _DETAIL_PREFIX_RE.sub("", text).strip()
    if is_background_helper_name(target):
        return True
    return bool(_HELPER_TOKEN_RE.search(text))


def is_suspicious_helper_activation(requested_app: str, detail: str) -> bool:
    """Detect when `detail` activated a helper/XPC service instead of the requested regular app.

    Catches live MBP bugs such as `open_app("Notes")` returning
    `detail="Activated LinkedNotesUIService"` or `open_app("Google Chrome")`
    returning `detail="Activated Google Chrome Helper (Renderer)"`.
    """
    req = str(requested_app or "").strip()
    det = str(detail or "").strip()
    if not det:
        return False

    if _ZERO_WINDOW_RE.search(det):
        return True

    target = _DETAIL_PREFIX_RE.sub("", det).strip()
    if not target:
        return False

    # If the user literally requested a name containing the same helper token, allow it.
    helper_match = _HELPER_TOKEN_RE.search(target)
    if helper_match is not None:
        return not (req and helper_match.group(0).lower() in req.lower())

    if target.lower() in _HARNESS_OVERLAY_APPS:
        return not (req and req.lower() == target.lower())

    return False


async def reopen_app_window(
    app_name: str,
    runner: SubprocessRunner | None = None,
    *,
    timeout: float = DEFAULT_OPEN_TIMEOUT_SEC,
    preferred_apps: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Send macOS `kAEReopenApplication` via `/usr/bin/open -a <CanonicalApp>` (no shell).

    Ensures apps like Notes, Spotify, Chrome, and Slack unminimize or create a
    visible window on screen even after a 0-window or XPC-helper activation.
    """
    canonical_app = canonicalize_app_name(app_name, preferred_apps=preferred_apps)
    argv: tuple[str, ...] = ("/usr/bin/open", "-a", canonical_app)
    exec_runner: SubprocessRunner = runner or run_static_subprocess
    if _chrome_profile.is_open_a_chrome(argv):
        # The user's Chrome: the main pid (never a --user-data-dir Chrome), or the personal-profile launcher.
        argv = _chrome_profile.plan_chrome_open(argv, _chrome_profile.read_ps())
        rc, out, err = await _invoke_runner(exec_runner, argv, max(0.05, float(timeout)))
        if argv[0] == "/usr/bin/osascript" and (rc != 0 or str(out).strip() in {"", "0"}):
            argv = _chrome_profile.open_argv(None)
            rc, _out, err = await _invoke_runner(exec_runner, argv, max(0.05, float(timeout)))
    else:
        rc, _out, err = await _invoke_runner(exec_runner, argv, max(0.05, float(timeout)))
    if rc == 0:
        return {
            "ok": True,
            "app": canonical_app,
            "detail": f"reopened:{canonical_app}",
            "argv": list(argv),
            "rc": 0,
            "bytes_uploaded": 0,
        }
    return {
        "ok": False,
        "app": canonical_app,
        "detail": f"reopen_failed:{canonical_app}",
        "error": err or f"open -a exited with rc={rc}",
        "argv": list(argv),
        "rc": rc,
        "bytes_uploaded": 0,
    }


# Alias matching module design terminology
reopen_regular_app = reopen_app_window


# ---------------------------------------------------------------------------
# 3. Pronoun & Window-Target Resolver
# ---------------------------------------------------------------------------


def _is_non_target_front_app(front_app: str, *, include_runner_shells: bool) -> bool:
    cleaned = str(front_app or "").strip()
    if not cleaned:
        return True
    if is_background_helper_name(cleaned):
        return True
    return bool(include_runner_shells and cleaned.lower() in _RUNNER_SHELL_APPS)


def _most_recent_real_app(
    recent_apps: Sequence[str],
    preferred_apps: Mapping[str, str] | None = None,
) -> str | None:
    for raw in recent_apps:
        candidate = str(raw or "").strip()
        if not candidate:
            continue
        if is_background_helper_name(candidate):
            continue
        if candidate.lower() in _RUNNER_SHELL_APPS:
            continue
        try:
            return canonicalize_app_name(candidate, preferred_apps=preferred_apps)
        except ValueError:
            continue
    return None


def _extract_explicit_app_from_utterance(
    utterance: str,
    preferred_apps: Mapping[str, str] | None = None,
) -> str | None:
    """Detect if the utterance explicitly names a known alias or preferred-app key."""
    utt_low = " ".join(str(utterance or "").strip().lower().split())
    if not utt_low:
        return None

    candidates: list[tuple[str, str]] = []
    if preferred_apps:
        for key, target in preferred_apps.items():
            k = str(key or "").strip().lower()
            t = str(target or "").strip()
            if k and t:
                candidates.append((k, t))
    for alias, canonical in APP_ALIASES.items():
        # Skip overly ambiguous 1-word aliases like "code" or "mail" unless matched cleanly
        candidates.append((alias, canonical))

    # Longest match first so "visual studio code" wins over "code", "google chrome" over "chrome"
    candidates.sort(key=lambda item: len(item[0]), reverse=True)
    for key, target in candidates:
        if re.search(rf"\b{re.escape(key)}\b", utt_low):
            try:
                return canonicalize_app_name(target, preferred_apps=preferred_apps)
            except ValueError:
                continue
    return None


def resolve_window_target_app(
    utterance: str,
    args: Mapping[str, Any] | None = None,
    front_app: str = "",
    recent_apps: Sequence[str] = (),
    preferred_apps: Mapping[str, str] | None = None,
) -> str | None:
    """Resolve which real user app a window-management command should target.

    Resolution order:
      1. Explicit non-pronoun `args["app"]`, canonicalized via `preferred_apps` + aliases.
      2. Explicit app name mentioned in `utterance` when the model omitted `args["app"]`.
      3. Pronoun reference (`it`, `that`, `this`, `the window`) when `front_app` is empty
         or a helper/harness app (`LinkedNotesUIService`, `Terminal`, `BipOverlay`, `BipNative`)
         -> most recent real user app in `recent_apps`.
      4. If `front_app` itself is an XPC/overlay helper -> most recent real app in `recent_apps`.
      5. Otherwise canonicalize `front_app` when it is a real user app, or return `None`.
    """
    arg_map = args if isinstance(args, Mapping) else {}
    raw_arg_app = str(arg_map.get("app", "") or "").strip()
    arg_is_pronoun = raw_arg_app.lower() in _PRONOUN_ARG_VALUES

    if raw_arg_app and not arg_is_pronoun:
        try:
            return canonicalize_app_name(raw_arg_app, preferred_apps=preferred_apps)
        except ValueError:
            return None

    has_pronoun = arg_is_pronoun or bool(_PRONOUN_REF_RE.search(str(utterance or "")))
    if not has_pronoun:
        explicit = _extract_explicit_app_from_utterance(utterance, preferred_apps=preferred_apps)
        if explicit is not None:
            return explicit

    if has_pronoun:
        if _is_non_target_front_app(front_app, include_runner_shells=True):
            return _most_recent_real_app(recent_apps, preferred_apps=preferred_apps)
        try:
            return canonicalize_app_name(front_app, preferred_apps=preferred_apps)
        except ValueError:
            return _most_recent_real_app(recent_apps, preferred_apps=preferred_apps)

    # Non-pronoun utterance with no explicit app: never target an XPC/overlay helper.
    if _is_non_target_front_app(front_app, include_runner_shells=False):
        return _most_recent_real_app(recent_apps, preferred_apps=preferred_apps)

    # Front app is Terminal/shell with no pronoun -> leave target unspecified (frontmost).
    if front_app.strip().lower() in _RUNNER_SHELL_APPS:
        return None

    try:
        return canonicalize_app_name(front_app, preferred_apps=preferred_apps)
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# 4. Compound Dual-Window Split Helper
# ---------------------------------------------------------------------------


def _clean_split_app_phrase(
    raw: str,
    preferred_apps: Mapping[str, str] | None = None,
) -> str | None:
    """Clean a candidate app phrase extracted from a dual-window split clause."""
    text = " ".join(str(raw or "").strip().strip(",.;:!?").split())
    text = _LEADING_WINDOW_VERBS_RE.sub("", text)
    text = _LEADING_DETERMINER_RE.sub("", text)
    text = _TRAILING_WINDOW_NOUN_RE.sub("", text).strip()
    if not text:
        return None

    low = text.lower()
    if low in _PRONOUN_ARG_VALUES or low in _NON_APP_STOPWORDS:
        return None

    words = low.split()
    if len(words) > 4:
        return None
    if all(w in _NON_APP_STOPWORDS for w in words):
        return None

    # Validate before canonicalizing so injection payloads are strictly rejected.
    try:
        canonical = canonicalize_app_name(text, preferred_apps=preferred_apps)
    except ValueError:
        return None

    if is_background_helper_name(canonical):
        return None
    return canonical


def detect_dual_window_split(
    utterance: str,
    preferred_apps: Mapping[str, str] | None = None,
) -> list[dict[str, Any]] | None:
    """Parse natural dual-window split commands into two `arrange_window` specs.

    Examples:
      - "put Chrome on the left and Notes on the right"
        -> [{"app": "Google Chrome", "layout": "left_half"},
            {"app": "Notes", "layout": "right_half"}]
      - "put Spotify left and Slack right"
        -> [{"app": "Spotify", "layout": "left_half"},
            {"app": "Slack", "layout": "right_half"}]
      - "put Notes on the right and Chrome on the left"
        -> [{"app": "Notes", "layout": "right_half"},
            {"app": "Google Chrome", "layout": "left_half"}]
      - "split Chrome and Notes side by side"
        -> [{"app": "Google Chrome", "layout": "left_half"},
            {"app": "Notes", "layout": "right_half"}]
    """
    cleaned = " ".join(str(utterance or "").strip().rstrip(".!?").split())
    cleaned = _TRAILING_POLITE_RE.sub("", cleaned).strip().rstrip(",.!?")
    if not cleaned:
        return None

    # Pattern A: "<app1> [on the] left and/, <app2> [on the] right" (either side order)
    clauses = re.split(
        r"\s*(?:,\s*and\s+|\s+and\s+|\s*&\s*|,\s*)\s*",
        cleaned,
        maxsplit=1,
        flags=re.IGNORECASE,
    )
    if len(clauses) == 2:
        m1 = _DUAL_SPLIT_SIDE_CLAUSE_RE.match(clauses[0].strip())
        m2 = _DUAL_SPLIT_SIDE_CLAUSE_RE.match(clauses[1].strip())
        if m1 and m2:
            side1 = m1.group("side").lower()
            side2 = m2.group("side").lower()
            if side1 != side2:
                app1 = _clean_split_app_phrase(m1.group("app"), preferred_apps=preferred_apps)
                app2 = _clean_split_app_phrase(m2.group("app"), preferred_apps=preferred_apps)
                if app1 and app2 and app1.lower() != app2.lower():
                    return [
                        {"app": app1, "layout": f"{side1}_half"},
                        {"app": app2, "layout": f"{side2}_half"},
                    ]

    # Pattern B: "put/split <app1> and <app2> side by side" / "split screen <app1> and <app2>"
    for pattern in (_DUAL_SPLIT_SIDE_BY_SIDE_RE, _DUAL_SPLIT_PREFIX_SPLIT_RE):
        match = pattern.match(cleaned)
        if match:
            app1 = _clean_split_app_phrase(match.group("first"), preferred_apps=preferred_apps)
            app2 = _clean_split_app_phrase(match.group("second"), preferred_apps=preferred_apps)
            if app1 and app2 and app1.lower() != app2.lower():
                return [
                    {"app": app1, "layout": "left_half"},
                    {"app": app2, "layout": "right_half"},
                ]

    return None


__all__ = [
    "ALLOWED_SPOTIFY_OSASCRIPT_COMMANDS",
    "APP_ALIASES",
    "APP_NAME_RE",
    "DEFAULT_AUTOMATION_BACKOFF_SEC",
    "DEFAULT_KEYBOARD_SETTLE_SEC",
    "DEFAULT_OPEN_TIMEOUT_SEC",
    "DEFAULT_OSASCRIPT_TIMEOUT_SEC",
    "SPOTIFY_AUTOMATION_HINT",
    "SPOTIFY_BADGE_LABELS",
    "SPOTIFY_KEYBOARD_SHORTCUTS",
    "SPOTIFY_OPEN_ARGV",
    "SPOTIFY_OSASCRIPT_COMMANDS",
    "SpotifyController",
    "canonicalize_app_name",
    "detect_dual_window_split",
    "is_automation_blocked_error",
    "is_background_helper_detail",
    "is_background_helper_name",
    "is_suspicious_helper_activation",
    "normalize_spotify_verb",
    "reopen_app_window",
    "reopen_regular_app",
    "resolve_window_target_app",
    "run_static_subprocess",
    "should_target_spotify",
    "validate_app_name",
]
