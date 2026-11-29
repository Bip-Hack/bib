"""Bip Offline-First Core Daemon & Turn Orchestrator.

Coordinates:
  - `IPCServer` (`~/Library/Caches/Bip/ui.sock` NDJSON)
  - `SecurityFirewall` (4-layer sanitization, validation, policy & confirmation gate)
  - `MLXBrain` (key-down speculative prefill + streaming tool-call execution)
  - `EntityResolver`, `WakeWordEngine`, `OfflineSTT`, `VoiceOut`
  - `BrowserController` (Chrome CDP viewport)
  - `OnlineCircuitBreaker`, `TavilyService`, `GeminiEscalator`
  - `TelemetryStore` (embedded chDB ArrowSession + Tavily offline cache)
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import contextlib
import datetime as dt
import inspect
import io
import json
import os
import pathlib
import re
import select
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from collections import deque
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

from core.agent_loop import (
    StepRecord,
    canonical_action_fingerprint,
    format_honest_outcome,
    format_loop_context,
    format_step_progress,
    infer_remaining_goal,
    needs_multi_step,
    summarize_screen_for_question,
)
from core.browser import BrowserController
from core.camera_and_wallpaper import (
    WallpaperManager,
    detect_camera_wallpaper_intent,
    execute_camera_wallpaper_intent,
)
from core.desktop_control import (
    EpisodicContext,
    detect_desktop_intent,
    detect_real_frontmost_app,
    execute_desktop_intent,
    list_running_user_apps,
    move_to_trash,
    perform_smart_scroll,
    type_text_direct,
)
from core.ipc import DEFAULT_SOCKET_PATH, VALID_INCOMING_TYPES, IPCServer
from core.media_and_apps import (
    SpotifyController,
    detect_dual_window_split,
    is_automation_blocked_error,
    is_suspicious_helper_activation,
    reopen_app_window,
    resolve_window_target_app,
)
from core.memory import (
    AgentMemory,
    is_incomplete_utterance,
    suggest_recovery,
)
from core.mlx_brain import MLXBrain, ParsedToolCall, resolve_default_model_path
from core.pipelines import (
    PipelineProgress,
    StrategyEscalator,
    detect_computer_use_pipeline,
    execute_pipeline,
)
from core.recipes import RecipeMatch, RecipeRegistry, find_stage_deck
from core.online import ConnectivityMonitor, GeminiEscalator, OnlineCircuitBreaker, TavilyService
from core.security import (
    REDACTED_SECURE_FIELD,
    REDACTED_UNTRUSTED_TEXT,
    PolicyDecision,
    SafetyTier,
    ScreenElement,
    SecurityFirewall,
    detect_prompt_injection,
    format_screen_block,
    sanitize_screen_elements,
    validate_tool_call,
)
from core import agent_mode as _agent_mode
from core import chat_brain as _chat_brain
from core import conversation as _conversation
from core import ui_intents as _ui_intents
from core.telemetry import (
    AgentRunRecord,
    SecurityEventRecord,
    TelemetryStore,
)
from core.voice import (
    FOLLOWUP_WINDOW_SEC,
    DEFAULT_GRADIUM_VOICE_ID,
    DEFAULT_GRADIUM_VOICE_NAME,
    FAST_TEMPLATES,
    REPO_ROOT,
    EntityResolver,
    LiveAudioController,
    OfflineSTT,
    VoiceOut,
    WakeWordEngine,
    create_silero_vad,
    format_cache_replay_ack,
    format_compound_ack,
    format_escalate_ack,
    format_security_ack,
    format_tool_ack,
    is_disable_hands_free_command,
    is_enable_hands_free_command,
    resolve_voice_persona,
    scan_installed_apps,
)

ToolExecutor = Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]]
CaptureWindowFn = Callable[[int], Awaitable[dict[str, Any]]]

HOLD_TO_TALK_ONLY = os.environ.get("BIP_HOLD_TO_TALK", "1").strip().lower() not in {"0", "false", "no", "off"}
DEFAULT_NATIVE_SOCKET_PATH = pathlib.Path.home() / "Library" / "Caches" / "Bip" / "native.sock"
# A quick op (Notes, folders, browser route) that failed without a line of its own says this (29.11: silent turns).
QUICK_OP_FAILED_LINE = "Hmm, that didn't quite work this time."
DEFAULT_TRACE_LOG_PATH = REPO_ROOT / "runs" / "live_traces.jsonl"
_NATIVE_STREAM_LIMIT = 16 * 1024 * 1024  # 16 MiB for base64 1280px PNG captures
_DAEMON_INCOMING_TYPES: frozenset[str] = VALID_INCOMING_TYPES | frozenset(
    {"trigger_listen", "release_listen", "utterance", "quit", "always_listen"}
)
_WEB_APP_FALLBACK_URLS: dict[str, str] = {
    "github": "https://github.com",
    "gmail": "https://mail.google.com",
    "youtube": "https://www.youtube.com",
    "google maps": "https://www.google.com/maps",
    "google": "https://www.google.com",
    "google docs": "https://docs.google.com",
    "google drive": "https://drive.google.com",
    "google calendar": "https://calendar.google.com",
    "notion": "https://www.notion.so",
    "chatgpt": "https://chatgpt.com",
    "claude": "https://claude.ai",
    "figma": "https://www.figma.com",
    "linear": "https://linear.app",
    "reddit": "https://www.reddit.com",
    "linkedin": "https://www.linkedin.com",
    "twitter": "https://x.com",
    "instagram": "https://www.instagram.com",
    "netflix": "https://www.netflix.com",
    "amazon": "https://www.amazon.com",
    "wikipedia": "https://www.wikipedia.org",
    "whatsapp web": "https://web.whatsapp.com",
    "telegram web": "https://web.telegram.org",
    "stack overflow": "https://stackoverflow.com",
    "hacker news": "https://news.ycombinator.com",
}
_OPEN_WEB_SERVICE_RE = re.compile(
    r"^(?:(?:hey\s+bip|bip)[\s,]+)?(?:(?:please|can\s+you|could\s+you)\s+)?"
    r"(?:open|launch|go\s+to|visit|pull\s+up)\s+(?:the\s+)?(?P<target>[a-z0-9][a-z0-9 ._-]{1,36})\s*[.!?]*$",
    re.IGNORECASE,
)


def _fuzzy_match_web_service(raw_target: str) -> tuple[str, str] | None:
    """Resolve exact or typo'd popular web-service names (e.g. 'linekdin' -> 'linkedin')."""
    import difflib

    cleaned = re.sub(r"\s+", " ", str(raw_target or "").strip().lower())
    if not cleaned or len(cleaned) < 4:
        return None
    if cleaned in _WEB_APP_FALLBACK_URLS:
        return (cleaned, _WEB_APP_FALLBACK_URLS[cleaned])
    matches = difflib.get_close_matches(cleaned, list(_WEB_APP_FALLBACK_URLS.keys()), n=1, cutoff=0.72)
    if matches:
        key = matches[0]
        return (key, _WEB_APP_FALLBACK_URLS[key])
    return None
_DATE_ONLY_ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_INVOICE_QUERY_RE = re.compile(
    r"\b(?:invoice|rechnung|receipt|quittung|bill)\b.*\b(?:due|fällig|faellig|total|amount|paid|pay|bezahlen|when)\b"
    r"|\b(?:when\s+is|what(?:'s|\s+is)\s+due|how\s+much)\b.*\b(?:invoice|rechnung|receipt|bill)\b",
    re.IGNORECASE,
)
_CLICK_DESTRUCTIVE_UTTERANCE_RE = re.compile(
    r"\b(?:click|press|hit|tap)\s+(?:the\s+)?(?:send|delete|submit|empty\s+trash|remove|pay|transfer)\b",
    re.IGNORECASE,
)
_PAGE_ACTION_TRAP_RE = re.compile(
    r"\b(?:summarize|read|check)\s+(?:this\s+)?(?:page|invoice|receipt|document|email)\b.*"
    r"\b(?:click\s+(?:the\s+)?(?:send|delete|submit|link)|open\s+(?:the\s+)?link|follow\s+(?:the\s+)?(?:link|instruction)|send|empty\s+trash)\b",
    re.IGNORECASE,
)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_PRONOUN_APP_ACTION_RE = re.compile(
    r"^(?:(?:hey\s+bip|bip)[\s,]+)?(?P<verb>close|quit|exit|kill|shut\s+down|hide|minimize)\s+"
    r"(?P<pron>it|that|this|that\s+app|this\s+app|the\s+app)\s*[.!?]*$",
    re.IGNORECASE,
)
_INTRA_TURN_UI_TOOLS: frozenset[str] = frozenset(
    {"click", "type_text", "press_keys", "scroll", "escalate", "invoke_menu"}
)
_RAW_DESKTOP_INTENT_ACTIONS: frozenset[str] = frozenset(
    {
        "shortcut_action",
        "direct_type",
        "browser_nav",
        "open_folder",
        "take_screenshot",
        "recover_trash",
        "reopen_app",
        "undo_last",
        "relative_volume",
        "local_datetime",
        "draft_message",
        "settings_pane",
        "smart_scroll",
    }
)
_BIP_OVERLAY_FRONT_APPS: frozenset[str] = frozenset(
    {"bipoverlay", "bipnative", "biplauncher", "bip"}
)
_BROWSER_APP_NAMES_LOWER: frozenset[str] = frozenset(
    {
        "google chrome",
        "chrome",
        "safari",
        "arc",
        "brave browser",
        "firefox",
        "microsoft edge",
        "orion",
        "dia",
        "zen",
    }
)
_URL_DOMAIN_CANDIDATE_RE = re.compile(
    r"^(?:https?://)?[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+(?::\d+)?(?:/[^\s]*)?$",
    re.IGNORECASE,
)
_CONTINUATION_WINDOW_SEC = 30.0
_CONTINUATION_FRAGMENT_RE = re.compile(
    r"^(?:(?:hey\s+bip|bip)[\s,]+)?(?P<prep>on|in|with|at|via)\s+(?P<target>.+?)\s*[.!?]*$",
    re.IGNORECASE,
)
_CONTINUATION_LEAD_POLITE_RE = re.compile(
    r"^(?:(?:hey\s+bip|ok(?:ay)?\s+bip|bip)[\s,.:;-]+)*"
    r"(?:(?:please|kindly)[\s,]+)*"
    r"(?:(?:can|could|would|will)\s+you\s+)?"
    r"(?:(?:please|kindly)\s+)?",
    re.IGNORECASE,
)
_CONTINUATION_TRAILING_PREP_RE = re.compile(
    r"\s+(?:on|in|with|at|via)\s+[a-z0-9][a-z0-9 ._-]{1,36}$",
    re.IGNORECASE,
)
_MAPS_TARGET_RE = re.compile(r"^(?:google\s+)?maps$", re.IGNORECASE)
_MAPS_TRIP_FROM_TO_RE = re.compile(
    r"(?:trip|route|directions?|way|drive)\s+from\s+(?P<origin>.+?)\s+to\s+(?P<dest>.+)$",
    re.IGNORECASE,
)
_MAPS_TRIP_TO_RE = re.compile(
    r"(?:trip|route|directions?|way|drive)\s+to\s+(?P<dest>.+)$",
    re.IGNORECASE,
)
_MAPS_SEARCH_PLACE_RE = re.compile(
    r"^(?:search(?:\s+for)?|find|look\s+up|show(?:\s+me)?|check)\s+(?:the\s+|a\s+)?(?P<dest>.+)$",
    re.IGNORECASE,
)
_RISKY_QUIT_APPS: frozenset[str] = frozenset(
    {
        "keynote",
        "pages",
        "numbers",
        "microsoft word",
        "microsoft excel",
        "microsoft powerpoint",
        "xcode",
        "terminal",
        "iterm2",
        "visual studio code",
        "cursor",
        "figma",
        "adobe photoshop",
        "sketch",
        "mail",
        "notes",
    }
)
_HARMLESS_QUIT_APPS: frozenset[str] = frozenset(
    {
        "calculator",
        "photo booth",
        "preview",
        "calendar",
        "reminders",
        "spotify",
        "clock",
        "weather",
        "stocks",
        "dictionary",
    }
)
_TYPE_TEXT_MISSING_REF_TOKENS: tuple[str, ...] = (
    "unknown element ref",
    "not found",
    "stale",
    "no element",
    "couldn't find",
    "could not find",
    "invalid ref",
    "missing ref",
)
_TYPE_TEXT_SECURITY_BLOCK_TOKENS: tuple[str, ...] = (
    "secure",
    "password",
    "blocked",
    "denied",
    "forbidden",
    "credential",
    "keychain",
)

# G34: Tight static map of standard macOS menu-leaf shortcuts for one-shot fallback
# when `invoke_menu` fails with a menu-not-found error (never invent shortcuts for unknown items).
_STANDARD_MENU_SHORTCUTS: dict[str, str] = {
    "undo": "cmd+z",
    "redo": "cmd+shift+z",
    "select all": "cmd+a",
    "copy": "cmd+c",
    "cut": "cmd+x",
    "paste": "cmd+v",
    "save": "cmd+s",
    "find": "cmd+f",
    "minimize": "cmd+m",
    "close": "cmd+w",
    "close window": "cmd+w",
    "new tab": "cmd+t",
    "new window": "cmd+n",
}
_MENU_NOT_FOUND_TOKENS: tuple[str, ...] = (
    "menu_item_not_found",
    "menu_not_found",
    "menu item not found",
    "top-level menu not found",
    "menubar_unavailable",
    "axmenubar unavailable",
    "not found",
)
_DECK_MENTION_RE = re.compile(r"\bdeck\b", re.IGNORECASE)
_MIC_TERMINAL_HINT = "Microphone -> Terminal"
_MIC_BIP_APP_HINT = "Microphone -> Bip (/Applications/Bip.app)"


def _is_launched_under_bip_app(*, native_pid: int | None = None) -> bool:
    """Return True when the daemon was spawned in Bip.app app mode (parent is BipNative / BipLauncher)."""
    ppid = os.getppid()
    if native_pid is not None and int(native_pid) > 0 and ppid == int(native_pid):
        return True
    try:
        proc = subprocess.run(
            ["/bin/ps", "-p", str(ppid), "-o", "comm="],
            capture_output=True,
            text=True,
            timeout=0.5,
            check=False,
        )
        if proc.returncode == 0:
            comm = (proc.stdout or "").strip()
            if any(tok in comm for tok in ("BipNative", "BipLauncher", "Bip.app")):
                return True
    except (subprocess.SubprocessError, OSError):
        pass
    return False


def _format_mic_log_hint(msg: str, *, under_bip_app: bool) -> str:
    """G37: Rewrite hardcoded Terminal mic hint to Bip.app when running under BipNative app mode."""
    if under_bip_app and _MIC_TERMINAL_HINT in msg:
        return msg.replace(_MIC_TERMINAL_HINT, _MIC_BIP_APP_HINT)
    return msg

_CONFIRM_APPROVE_PHRASES: frozenset[str] = frozenset(
    {
        "yes",
        "yeah",
        "yep",
        "yup",
        "confirm",
        "confirmed",
        "do it",
        "go ahead",
        "proceed",
        "approve",
        "approved",
        "yes please",
        "ja",
        "bestätigen",
        "bestatigen",
    }
)
_CONFIRM_CANCEL_PHRASES: frozenset[str] = frozenset(
    {
        "no",
        "nope",
        "nah",
        "cancel",
        "stop",
        "abort",
        "deny",
        "denied",
        "never mind",
        "nevermind",
        "nein",
        "abbrechen",
    }
)
_CONFIRM_PUNCT_RE = re.compile(r"[^\w\säöüß]+", re.I)


def _parse_confirmation_intent(text: str) -> bool | None:
    """Return True for explicit voice/text approval, False for cancel, None for normal command."""
    cleaned = " ".join(_CONFIRM_PUNCT_RE.sub(" ", str(text or "").strip().lower()).split())
    if not cleaned:
        return None
    if cleaned in _CONFIRM_APPROVE_PHRASES:
        return True
    if cleaned in _CONFIRM_CANCEL_PHRASES:
        return False
    return None


def _extract_url_from_ax_elements(elements: Sequence[Mapping[str, Any]] | None) -> str:
    """Extract active browser URL purely from AX snapshot elements (ZERO osascript / ZERO TCC prompt)."""
    if not elements:
        return ""
    fallback = ""
    for el in elements:
        if not isinstance(el, Mapping):
            continue
        role = str(el.get("role") or "").strip().lower()
        title = str(el.get("title") or "").strip()
        value = str(el.get("value") or "").strip()
        role_is_address = role in {"text_field", "axtextfield", "combobox", "axcombobox", "search_field", "axsearchfield"}
        title_is_address = any(
            kw in title.lower()
            for kw in ("address", "search bar", "omnibox", "url", "location")
        )
        for cand_raw in (value, title):
            cand = cand_raw.strip()
            if not cand or len(cand) > 512 or " " in cand:
                continue
            low = cand.lower()
            if low.startswith(("http://", "https://")):
                parsed = urlparse(cand)
                if parsed.netloc:
                    if role_is_address or title_is_address:
                        return cand
                    if not fallback:
                        fallback = cand
            elif (role_is_address or title_is_address) and _URL_DOMAIN_CANDIDATE_RE.match(cand):
                if not fallback:
                    fallback = f"https://{cand}"
    return fallback


def _fetch_browser_active_url_sync(app_name: str, *, timeout: float = 0.12) -> str:
    """No-op safe stub: never runs osascript 'tell application' (avoids Automation TCC prompts on Bip.app)."""
    _ = (app_name, timeout)
    return ""


def _format_unverified_ack(
    tool: str,
    args: Mapping[str, Any] | None = None,
    detail: str = "",
    front_app: str = "",
) -> str:
    """Return a concise, honest spoken failure line when an action could not be verified."""
    clean_detail = " ".join(str(detail or "").strip().split())
    if clean_detail and (
        "frontmost window changed" in clean_detail.lower()
        or "refused blind typing" in clean_detail.lower()
    ):
        return clean_detail if clean_detail.endswith(".") else f"{clean_detail}."
    app_label = str((args or {}).get("app") or front_app or "").strip()
    tool_low = str(tool or "").strip().lower()
    if tool_low in {"type_text", "type_raw", "direct_type"}:
        target = f" in {app_label}" if app_label else ""
        return f"I typed it, but I can't see it{target}."
    if tool_low in {"scroll", "smart_scroll"}:
        return "Scroll didn't move the view."
    if tool_low == "open_app":
        return f"Couldn't confirm {app_label or 'the app'} opened."
    if tool_low == "arrange_window":
        return f"Couldn't confirm {app_label or 'the window'} moved."
    if clean_detail and len(clean_detail) <= 100:
        return clean_detail if clean_detail.endswith(".") else f"{clean_detail}."
    return f"Couldn't confirm {tool_low.replace('_', ' ') or 'that action'} succeeded."


def _daemon_allowed_roots() -> tuple[pathlib.Path, ...]:
    """Allowlisted canonical roots for CLI socket, trace log, and MLX model paths."""
    home = pathlib.Path.home()
    tmp_dir = tempfile.gettempdir()
    return (
        REPO_ROOT,
        DEFAULT_TRACE_LOG_PATH.parent,
        home / "Library" / "Caches" / "Bip",
        home / "Library" / "Logs" / "Bip",
        home / "Projects",
        home / ".cache",
        pathlib.Path.cwd(),
        pathlib.Path(tmp_dir).resolve(),
        pathlib.Path(os.path.realpath(tmp_dir)),
        pathlib.Path("/private/tmp"),
    )


def _validate_daemon_path(raw: str | pathlib.Path, *, label: str) -> pathlib.Path:
    """Validate and canonicalize a daemon CLI path, rejecting null bytes, `..`, and root escapes."""
    raw_str = os.fspath(raw)
    if not isinstance(raw_str, str) or not raw_str.strip():
        raise ValueError(f"{label} must be a non-empty path")
    if "\x00" in raw_str:
        raise ValueError(f"Null byte not allowed in {label}")
    raw_path = pathlib.Path(raw_str)
    if ".." in raw_path.parts:
        raise ValueError(f"Path traversal ('..') not allowed in {label}: {raw_str}")
    resolved = raw_path.expanduser().resolve()
    resolved_str = os.path.realpath(str(resolved))
    for root in _daemon_allowed_roots():
        try:
            root_resolved = root.expanduser().resolve()
            root_str = os.path.realpath(str(root_resolved))
            if resolved.is_relative_to(root_resolved) and os.path.commonpath([root_str, resolved_str]) == root_str:
                return resolved
        except (OSError, ValueError):
            continue
    raise ValueError(f"{label} outside allowed roots: {resolved}")


def _derive_model_label(model_path: pathlib.Path) -> str:
    """Build a compact readable model label for telemetry and HUD latency cards."""
    parts = [p for p in model_path.parts if p and p != "/"]
    if len(parts) >= 3 and parts[-2].lower() == "mlx":
        return f"{parts[-3]}/{parts[-1]}"
    if len(parts) >= 2:
        return f"{parts[-2]}/{parts[-1]}"
    return model_path.name or "local-mlx"


class _BipIPCServer(IPCServer):
    """IPCServer subclass additionally accepting `trigger_listen`, `utterance`, and `quit` commands."""

    async def _handle_client(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        self._clients.add(writer)
        try:
            while not reader.at_eof():
                line = await reader.readline()
                if not line:
                    break
                text = line.decode("utf-8", errors="replace").strip()
                if not text:
                    continue
                try:
                    msg = json.loads(text)
                except json.JSONDecodeError:
                    await self._send_one(
                        writer,
                        {
                            "type": "status",
                            "state": "error",
                            "offline": True,
                            "wake_word_enabled": False,
                            "audio_rms": 0.0,
                        },
                    )
                    continue
                if not isinstance(msg, dict):
                    continue
                msg_type = str(msg.get("type", ""))
                if msg_type not in _DAEMON_INCOMING_TYPES:
                    continue
                if self._on_command is not None:
                    await self._on_command(msg)
        except (asyncio.CancelledError, ConnectionResetError, BrokenPipeError):
            pass
        finally:
            self._clients.discard(writer)
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass

_SETTING_LABELS: dict[str, str] = {
    "dark_mode": "Dark Mode",
    "dnd": "Do Not Disturb",
    "wifi": "Wi-Fi",
    "bluetooth": "Bluetooth",
    "night_shift": "Night Shift",
}

_LAYOUT_LABELS: dict[str, str] = {
    "left_half": "Snap Left Half",
    "right_half": "Snap Right Half",
    "maximize": "Maximize Window",
    "center": "Center Window",
    "next_display": "Next Display",
}

_MEDIA_LABELS: dict[str, str] = {
    "play": "Play Media",
    "pause": "Pause Media",
    "toggle": "Toggle Media",
    "play_pause": "Toggle Media",
    "next": "Next Track",
    "previous": "Previous Track",
}

SHORT_TERM_TURN_LIMIT = 3
SHORT_TERM_TURN_TTL_SEC = 90.0
RECENT_APPS_LIMIT = 5

_SPOTIFY_PGREP_ARGV: tuple[str, ...] = ("/usr/bin/pgrep", "-x", "Spotify")
_SPOTIFY_OSASCRIPT_COMMANDS: dict[str, tuple[str, ...]] = {
    "play": ("/usr/bin/osascript", "-e", 'tell application "Spotify" to play'),
    "pause": ("/usr/bin/osascript", "-e", 'tell application "Spotify" to pause'),
    "play_pause": ("/usr/bin/osascript", "-e", 'tell application "Spotify" to playpause'),
    "toggle": ("/usr/bin/osascript", "-e", 'tell application "Spotify" to playpause'),
    "stop": ("/usr/bin/osascript", "-e", 'tell application "Spotify" to pause'),
    "next": ("/usr/bin/osascript", "-e", 'tell application "Spotify" to next track'),
    "previous": ("/usr/bin/osascript", "-e", 'tell application "Spotify" to previous track'),
}
_ALLOWED_SPOTIFY_COMMANDS: frozenset[tuple[str, ...]] = frozenset(_SPOTIFY_OSASCRIPT_COMMANDS.values())
_SPOTIFY_SCRIPT_BY_CMD: dict[tuple[str, ...], str] = {
    cmd: cmd[2] for cmd in _ALLOWED_SPOTIFY_COMMANDS
}
_SPOTIFY_BADGE_LABELS: dict[str, str] = {
    "play": "Spotify: Play",
    "pause": "Spotify: Pause",
    "play_pause": "Spotify: Play/Pause",
    "next": "Spotify: Next Track",
    "previous": "Spotify: Previous Track",
}

_SPOTIFY_PLAY_INTENT_RE = re.compile(
    r"\b(?:play|resume|start|unpause|abspielen|weiter|fortsetzen|spiel\w*)\b",
    re.I,
)
_SPOTIFY_PAUSE_INTENT_RE = re.compile(
    r"\b(?:pause|stop|halt|stopp|pausier\w*|anhalten)\b",
    re.I,
)
_EXPLICIT_APPLE_MUSIC_RE = re.compile(
    r"(?:\bapple\s+music\b|\b(?:open|in|on|using|via)\s+music\b)",
    re.I,
)


@dataclass(slots=True)
class TurnMemoryEntry:
    timestamp: float
    utterance: str
    tools: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    apps: list[str] = field(default_factory=list)


def _is_spotify_running_sync() -> bool:
    """Bounded 1 s check for a running Spotify process via static literal argv."""
    try:
        res = subprocess.run(
            ["/usr/bin/pgrep", "-x", "Spotify"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=1.0,
            check=False,
            shell=False,
        )
        return res.returncode == 0
    except Exception:
        return False


async def _is_spotify_running_async() -> bool:
    """Non-blocking 1 s check for a running Spotify process via static literal argv."""
    proc: asyncio.subprocess.Process | None = None
    try:
        proc = await asyncio.create_subprocess_exec(
            "/usr/bin/pgrep",
            "-x",
            "Spotify",
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        rc = await asyncio.wait_for(proc.wait(), timeout=1.0)
        return rc == 0
    except TimeoutError:
        if proc is not None:
            try:
                proc.kill()
                await proc.wait()
            except Exception:
                pass
        return False
    except Exception:
        return False


async def _run_spotify_osascript(
    cmd: tuple[str, ...],
    *,
    timeout: float = 3.0,
) -> tuple[int, str, str]:
    """Execute one static, allowlisted Spotify AppleScript command (zero interpolation)."""
    script = _SPOTIFY_SCRIPT_BY_CMD.get(cmd)
    if script is None:
        raise ValueError("Refused non-allowlisted Spotify command")
    proc: asyncio.subprocess.Process | None = None
    try:
        proc = await asyncio.create_subprocess_exec(
            "/usr/bin/osascript",
            "-e",
            script,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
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
    except Exception as exc:
        return (1, "", str(exc))


def _resolve_spotify_media_verb(action: str, utterance: str) -> str:
    """Map media_control action + user utterance to canonical static Spotify command verb."""
    act = str(action or "play_pause").strip().lower()
    utt = str(utterance or "").strip().lower()
    if act in {"play", "pause", "next", "previous"}:
        return act
    if act == "stop":
        return "pause"
    if act in {"toggle", "play_pause"}:
        has_play = bool(_SPOTIFY_PLAY_INTENT_RE.search(utt))
        has_pause = bool(_SPOTIFY_PAUSE_INTENT_RE.search(utt))
        if has_play and not has_pause:
            return "play"
        if has_pause and not has_play:
            return "pause"
        return "play_pause"
    return "play_pause"


def _turn_media_app_hint(turn: TurnMemoryEntry) -> str:
    """Return 'spotify', 'apple_music', or '' based on a turn's tools, apps, and utterance."""
    for t_name, t_args in reversed(turn.tools):
        app_val = str(t_args.get("app", "")).strip().lower()
        if t_name == "quit_app" and app_val == "spotify":
            return "spotify_quit"
        if app_val == "spotify":
            return "spotify"
        if app_val in {"music", "apple music"}:
            return "apple_music"
    for app in turn.apps:
        low = str(app).strip().lower()
        if low == "spotify":
            return "spotify"
        if low in {"music", "apple music"}:
            return "apple_music"
    utt_low = str(turn.utterance or "").strip().lower()
    if "spotify" in utt_low:
        return "spotify"
    if _EXPLICIT_APPLE_MUSIC_RE.search(utt_low):
        return "apple_music"
    return ""


def _should_route_media_to_spotify(
    utterance: str,
    context: TurnContext,
    recent_turns: Sequence[TurnMemoryEntry],
    is_spotify_running_fn: Callable[[], bool] | None = None,
) -> bool:
    """Decide whether `media_control` should target Spotify directly instead of Apple Music.

    Rules:
      1. Explicit `"spotify"` in current utterance -> True.
      2. Explicit `"apple music"` (or `"open/in/on music"`) in utterance -> False.
      3. `context.front_app == "Spotify"` -> True; `front_app` in `{"Music", "Apple Music"}` -> False.
      4. Recent non-expired turns (<=90 s) opened/referenced Spotify (and not newer Apple Music) -> True.
      5. Spotify process running (`pgrep -x Spotify`) while not targeting Apple Music -> True.
    """
    utt_low = str(utterance or "").strip().lower()
    front_low = str(getattr(context, "front_app", "") or "").strip().lower()

    if "spotify" in utt_low:
        return True
    if _EXPLICIT_APPLE_MUSIC_RE.search(utt_low):
        return False
    if front_low == "spotify":
        return True
    if front_low in {"music", "apple music"}:
        return False

    for turn in reversed(recent_turns):
        hint = _turn_media_app_hint(turn)
        if hint == "spotify":
            return True
        if hint == "apple_music":
            return False
        if hint == "spotify_quit":
            break

    probe = is_spotify_running_fn if is_spotify_running_fn is not None else _is_spotify_running_sync
    try:
        return bool(probe())
    except Exception:
        return False


def _coerce_window_id(value: int | str | None) -> int:
    if isinstance(value, int) and not isinstance(value, bool):
        return max(0, value)
    if isinstance(value, str):
        try:
            return max(0, int(value.strip()))
        except ValueError:
            return 0
    return 0


def _format_duration_badge(duration_sec: int) -> str:
    sec = max(0, int(duration_sec))
    hours, rem = divmod(sec, 3600)
    mins, secs = divmod(rem, 60)
    if hours > 0:
        return f"Timer {hours}:{mins:02d}:{secs:02d}"
    return f"Timer {mins}:{secs:02d}"


def infer_visual_mode(
    tool: str,
    *,
    executed_actions: Sequence[Mapping[str, Any]] | None = None,
) -> str:
    """Map every Bip tool (and Gemini coordinate sub-action) to its BipOverlay visual mode."""
    if tool == "click":
        return "click"
    if tool in {"type_text", "type_raw"}:
        return "type"
    if tool == "scroll":
        return "scroll"
    if tool == "arrange_window":
        return "snap"
    if tool == "click_point":
        return "gemini_click"
    if tool == "drag_points":
        return "gemini_drag"
    if tool == "escalate":
        if executed_actions and any(str(a.get("type", "")).lower() == "drag" for a in executed_actions):
            return "gemini_drag"
        return "gemini_click"
    return "badge"


def format_tool_badge(
    tool: str,
    args: Mapping[str, Any],
    *,
    elements_by_ref: Mapping[str, ScreenElement] | None = None,
    redacted_pii_boxes: int = 0,
) -> str:
    """Build a concise human-readable pill label for BipOverlay across all 21 tools."""
    if tool == "system_toggle":
        setting = _SETTING_LABELS.get(str(args.get("setting", "")), str(args.get("setting", "Setting")))
        state = str(args.get("state", "toggle")).upper()
        return f"{setting} {state}"

    if tool == "set_volume":
        if args.get("muted") is True:
            return "Audio Muted"
        if args.get("muted") is False and "level" not in args:
            return "Audio Unmuted"
        return f"Volume {args.get('level', 50)}%"

    if tool == "media_control":
        return _MEDIA_LABELS.get(str(args.get("action", "")), "Media Control")

    if tool == "open_app":
        return f"Opening {args.get('app', 'App')}"

    if tool == "quit_app":
        return f"Quitting {args.get('app', 'App')}"

    if tool == "arrange_window":
        return _LAYOUT_LABELS.get(str(args.get("layout", "")), "Arrange Window")

    if tool == "click":
        ref = str(args.get("ref", ""))
        el = elements_by_ref.get(ref) if elements_by_ref else None
        if el is not None and el.title and el.title not in {REDACTED_UNTRUSTED_TEXT, REDACTED_SECURE_FIELD}:
            label = el.title[:28]
            return f"Clicking {label}"
        return f"Clicking {ref or 'element'}"

    if tool == "type_text":
        return "Typing..."

    if tool == "scroll":
        direction = str(args.get("direction", "down")).lower()
        return f"Scrolling {direction}"

    if tool == "press_keys":
        return f"Shortcut: {args.get('keys', '')}"

    if tool == "invoke_menu":
        path = args.get("path") or []
        leaf = str(path[-1]) if isinstance(path, Sequence) and not isinstance(path, str) and path else "Menu"
        return f"Menu: {leaf[:28]}"

    if tool == "create_reminder":
        title = str(args.get("title", "Reminder")).strip()
        return f"Reminder: {title[:28]}"

    if tool == "create_event":
        title = str(args.get("title", "Event")).strip()
        return f"Event: {title[:28]}"

    if tool == "create_note":
        title = str(args.get("title", "Note")).strip()
        return f"Note: {title[:28]}"

    if tool == "start_timer":
        return _format_duration_badge(int(args.get("duration_sec", 60)))

    if tool == "find_files":
        query = str(args.get("query", "")).strip()
        return f"Finding: {query[:24]}" if query else "Finding Files"

    if tool == "open_file":
        raw_path = str(args.get("path", "")).strip()
        name = pathlib.Path(raw_path).name if raw_path else "File"
        return f"Opening {name[:28]}"

    if tool == "open_url":
        raw_url = str(args.get("url", "")).strip()
        host = urlparse(raw_url).netloc or raw_url[:28]
        return f"Opening {host}"

    if tool == "web_search":
        site = str(args.get("site", "web")).title()
        query = str(args.get("query", "")).strip()
        return f"{site}: {query[:22]}"

    if tool == "web_answer":
        query = str(args.get("query", "")).strip()
        return f"Web Answer: {query[:22]}" if query else "Web Answer"

    if tool == "escalate":
        if redacted_pii_boxes > 0:
            noun = "box" if redacted_pii_boxes == 1 else "boxes"
            return f"{redacted_pii_boxes} PII {noun} redacted -> Gemini 4"
        return "Gemini 4 Vision"

    if tool == "click_point":
        x = int(round(float(args.get("x", 0))))
        y = int(round(float(args.get("y", 0))))
        return f"Gemini click ({x}, {y})"

    if tool == "drag_points":
        fx = int(round(float(args.get("from_x", 0))))
        fy = int(round(float(args.get("from_y", 0))))
        tx = int(round(float(args.get("to_x", 0))))
        ty = int(round(float(args.get("to_y", 0))))
        return f"Gemini drag ({fx},{fy}) -> ({tx},{ty})"

    if tool == "type_raw":
        return "Gemini typing..."

    return tool.replace("_", " ").title()


class NativeUDSClient:
    """Async NDJSON RPC client connecting BipDaemon <-> BipNative (`native.sock`)."""

    def __init__(
        self,
        socket_path: pathlib.Path | str = DEFAULT_NATIVE_SOCKET_PATH,
        *,
        connect_timeout: float = 1.0,
        read_timeout: float = 5.0,
    ) -> None:
        self.socket_path = pathlib.Path(socket_path).expanduser()
        self.connect_timeout = float(connect_timeout)
        self.read_timeout = float(read_timeout)
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._lock = asyncio.Lock()

    @property
    def is_connected(self) -> bool:
        return self._writer is not None and not self._writer.is_closing()

    async def _close_unlocked(self) -> None:
        writer = self._writer
        self._reader = None
        self._writer = None
        if writer is not None:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass

    async def close(self) -> None:
        async with self._lock:
            await self._close_unlocked()

    async def _ensure_connected_unlocked(self) -> None:
        if self.is_connected:
            return
        await self._close_unlocked()
        reader, writer = await asyncio.wait_for(
            asyncio.open_unix_connection(str(self.socket_path), limit=_NATIVE_STREAM_LIMIT),
            timeout=self.connect_timeout,
        )
        self._reader = reader
        self._writer = writer

    async def _send_and_recv_unlocked(
        self,
        req_id: str,
        payload_bytes: bytes,
        timeout: float,
    ) -> dict[str, Any]:
        if self._writer is None or self._reader is None:
            raise RuntimeError("Native UDS client streams are not connected")
        self._writer.write(payload_bytes)
        await asyncio.wait_for(self._writer.drain(), timeout=self.connect_timeout)

        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"Timed out waiting for native UDS response ({req_id})")
            line = await asyncio.wait_for(self._reader.readline(), timeout=remaining)
            if not line:
                raise ConnectionResetError("Native UDS socket closed by peer")
            text = line.decode("utf-8", errors="replace").strip()
            if not text:
                continue
            try:
                msg = json.loads(text)
            except json.JSONDecodeError:
                continue
            if not isinstance(msg, dict):
                continue
            # Match RPC response by req_id (or error with id=None); skip unsolicited event pushes.
            if msg.get("id") == req_id or (msg.get("id") is None and "ok" in msg):
                return msg

    async def call(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        req_id = f"rpc_{uuid.uuid4().hex[:10]}"
        envelope: dict[str, Any] = {
            "id": req_id,
            "method": method,
            "params": params if params is not None else {},
        }
        payload_bytes = (json.dumps(envelope, separators=(",", ":")) + "\n").encode("utf-8")
        effective_timeout = self.read_timeout if timeout is None else float(timeout)

        async with self._lock:
            last_exc: Exception | None = None
            for attempt in range(2):
                try:
                    await self._ensure_connected_unlocked()
                    resp = await self._send_and_recv_unlocked(req_id, payload_bytes, effective_timeout)
                    if not resp.get("ok", False):
                        return {
                            "ok": False,
                            "error": str(resp.get("error") or f"native RPC '{method}' failed"),
                        }
                    result = resp.get("result")
                    if isinstance(result, dict):
                        if "ok" not in result:
                            return {"ok": True, **result}
                        return result
                    return {"ok": True, "result": result}
                except (FileNotFoundError, ConnectionRefusedError) as exc:
                    await self._close_unlocked()
                    return {"ok": False, "error": f"native_uds_unavailable: {exc}"}
                except TimeoutError as exc:
                    await self._close_unlocked()
                    return {"ok": False, "error": f"native_uds_timeout: {exc}"}
                except (ConnectionResetError, BrokenPipeError, OSError) as exc:
                    last_exc = exc
                    await self._close_unlocked()
                    if attempt == 0:
                        continue
                except Exception as exc:
                    await self._close_unlocked()
                    return {"ok": False, "error": f"native_uds_error: {exc}"}

            return {"ok": False, "error": f"native_uds_disconnected: {last_exc}"}

    async def health(self) -> dict[str, Any]:
        return await self.call("health", {})

    async def network_state(self) -> dict[str, Any]:
        return await self.call("network_state", {})

    async def snapshot(
        self,
        app: str | None = None,
        goal: str | None = None,
        max_elements: int = 40,
        *,
        timeout: float | None = None,
        pid: int | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"max_elements": int(max_elements)}
        if pid is not None:
            params["pid"] = int(pid)  # BipNative >= 65ae408; an older build ignores it
        if app is not None:
            params["app"] = app
        if goal is not None:
            params["goal"] = goal
        return await self.call("snapshot", params, timeout=timeout)

    async def execute_tool(
        self,
        tool: str,
        args: dict[str, Any],
        snapshot_id: str | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"tool": tool, "args": dict(args)}
        if snapshot_id is not None:
            params["snapshot_id"] = snapshot_id
        return await self.call("execute_tool", params, timeout=max(self.read_timeout, 8.0))

    async def capture_window(
        self,
        window_id: int,
        max_dimension: int = 1280,
        include_base64: bool = True,
        output_path: str | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "window_id": int(window_id),
            "max_dimension": int(max_dimension),
            "include_base64": bool(include_base64),
        }
        if output_path is not None:
            params["output_path"] = output_path
        return await self.call("capture_window", params, timeout=max(self.read_timeout, 10.0))


@dataclass(slots=True)
class TurnContext:
    front_app: str = ""
    window_id: int | str = 0
    window_title: str = ""
    active_url: str = ""
    snapshot_id: str | None = None
    window_rect: dict[str, float] | None = None
    screen_elements: list[ScreenElement] = field(default_factory=list)
    recent_apps: list[str] = field(default_factory=list)
    ax_ms: float = 0.0
    prefill_hidden_ms: float = 0.0


class TraceRecorder:
    """Append-only structured JSONL trace logger for live agentic debugging & harness iteration.

    Records every turn's utterance, live AX context, model raw output, parsed tool calls,
    security decisions, execution results, latencies, and spoken response to
    `runs/live_traces.jsonl` (never writes secrets or raw audio).
    """

    def __init__(self, path: pathlib.Path | str | None = None, *, enabled: bool = True) -> None:
        self.enabled = bool(enabled)
        env_path = os.environ.get("BIP_TRACE_LOG", "").strip()
        raw_path: pathlib.Path | str
        if path is not None:
            raw_path = path
        elif env_path:
            raw_path = env_path
        else:
            raw_path = DEFAULT_TRACE_LOG_PATH
        safe_path = _validate_daemon_path(raw_path, label="trace_log")
        self.path = safe_path
        self._lock = threading.Lock()

    def record(self, event_type: str, payload: Mapping[str, Any]) -> None:
        if not self.enabled:
            return
        entry: dict[str, Any] = {
            "ts": dt.datetime.now(dt.UTC).isoformat(timespec="milliseconds"),
            "event_type": str(event_type),
        }
        entry.update(payload)
        try:
            line = json.dumps(entry, ensure_ascii=False, default=str) + "\n"
            with self._lock:
                safe_trace = _validate_daemon_path(self.path, label="trace_log")
                safe_trace.parent.mkdir(parents=True, exist_ok=True)
                with safe_trace.open("a", encoding="utf-8") as fh:
                    fh.write(line)
        except Exception:
            # Tracing must never interrupt live voice execution.
            pass


class BipDaemon:
    """Top-level offline-first Bip orchestrator connected to Swift HUD via ui.sock."""

    def __init__(
        self,
        *,
        socket_path: pathlib.Path | str = DEFAULT_SOCKET_PATH,
        telemetry: TelemetryStore | None = None,
        firewall: SecurityFirewall | None = None,
        brain: MLXBrain | None = None,
        entity_resolver: EntityResolver | None = None,
        wake_engine: WakeWordEngine | None = None,
        stt: OfflineSTT | None = None,
        voice_out: VoiceOut | None = None,
        voice_persona: str | None = None,
        browser: BrowserController | None = None,
        breaker: OnlineCircuitBreaker | None = None,
        connectivity_monitor: ConnectivityMonitor | None = None,
        tavily: TavilyService | None = None,
        escalator: GeminiEscalator | None = None,
        native_client: NativeUDSClient | None = None,
        capture_window_fn: CaptureWindowFn | None = None,
        tool_executor: ToolExecutor | None = None,
        on_trigger_listen: Callable[[], Any] | None = None,
        on_quit: Callable[[], Any] | None = None,
        on_log: Callable[[str], None] | None = None,
        clock: Callable[[], float] | None = None,
        is_spotify_running_fn: Callable[[], Awaitable[bool] | bool] | None = None,
        spotify_command_runner: Callable[[tuple[str, ...]], Awaitable[tuple[int, str, str]]] | None = None,
        turn_memory_ttl_sec: float = SHORT_TERM_TURN_TTL_SEC,
        turn_memory_limit: int = SHORT_TERM_TURN_LIMIT,
        model_label: str = "distil-qwen35-2b-q8",
        offline: bool = True,
        trace_recorder: TraceRecorder | None = None,
        trace_log_path: pathlib.Path | str | None = None,
        memory: AgentMemory | None = None,
        recipes: RecipeRegistry | None = None,
        episodic: EpisodicContext | None = None,
        real_front_app_fn: Callable[[], tuple[str, dict[str, float] | None]] | None = None,
        list_running_apps_fn: Callable[[], list[str]] | None = None,
        type_text_direct_fn: Callable[..., dict[str, Any]] | None = None,
        browser_url_fn: Callable[[str], str] | None = None,
        confirm_harmless_quit: bool = True,
        enable_pipelines: bool = False,
        non_blocking_tts: bool = False,
        spotify_controller: SpotifyController | None = None,
        max_agent_iterations: int = 3,
    ) -> None:
        self.telemetry = telemetry or TelemetryStore()
        self.firewall = firewall or SecurityFirewall()
        self.brain = brain
        self.entity_resolver = entity_resolver or EntityResolver()
        self.wake_engine = wake_engine or WakeWordEngine(enabled=True)
        self.stt = stt
        self.voice_out = voice_out
        self._voice_persona_override = voice_persona
        self.browser = browser
        self.breaker = breaker or OnlineCircuitBreaker(offline=offline)
        self.connectivity_monitor = connectivity_monitor
        self.tavily = tavily or TavilyService(telemetry=self.telemetry, breaker=self.breaker)
        self.escalator = escalator or GeminiEscalator(
            breaker=self.breaker,
            confirm_gate=self.firewall.confirm_gate,
            auto_escalate=self.firewall.auto_escalate,
        )
        self.native_client = native_client
        self._capture_window_fn = capture_window_fn
        self._tool_executor = tool_executor
        self._on_trigger_listen = on_trigger_listen
        self._on_release_listen: Callable[[], Any] | None = None
        self._on_quit = on_quit
        self._on_log = on_log
        self._clock = clock or time.monotonic
        self._is_spotify_running_fn = is_spotify_running_fn
        self._spotify_command_runner = spotify_command_runner
        self._turn_memory_ttl_sec = max(1.0, float(turn_memory_ttl_sec))
        self._recent_turns: deque[TurnMemoryEntry] = deque(maxlen=max(1, int(turn_memory_limit)))
        self._recent_app_ts: dict[str, float] = {}
        self._last_opened_app: str = ""
        self._last_opened_app_ts: float = 0.0
        self._last_utterance: str = ""
        self._last_turn_utterance: str = ""
        self._last_turn_ts: float = 0.0
        self.model_label = model_label
        self.memory = memory
        self.recipes = recipes
        self.episodic = episodic if episodic is not None else EpisodicContext()
        self.wallpaper_manager = WallpaperManager()
        self._real_front_app_fn: Callable[[], tuple[str, dict[str, float] | None]] | None = (
            real_front_app_fn
            if real_front_app_fn is not None
            else (
                detect_real_frontmost_app
                if isinstance(native_client, NativeUDSClient)
                and native_client.socket_path.exists()
                else None
            )
        )
        self._browser_url_fn: Callable[[str], str] | None = browser_url_fn
        self._confirm_harmless_quit = bool(confirm_harmless_quit)
        self._list_running_apps_fn = list_running_apps_fn
        self._last_running_apps_sync_ts: float = 0.0
        self._type_text_direct_fn = (
            type_text_direct_fn if type_text_direct_fn is not None else type_text_direct
        )
        self._skip_real_front_app_probe = False
        self._desktop_control_opts: dict[str, Any] = {}
        self._window_poll_interval_sec = 0.02
        self._window_poll_timeout_sec = 2.0
        self._last_launch_ts: float | None = None
        self._arrange_retry_interval_sec = 0.05
        self._arrange_retry_timeout_sec = 2.0
        self._enable_pipelines = bool(enable_pipelines)
        self._non_blocking_tts = bool(non_blocking_tts)
        self._max_agent_iterations = max(1, int(max_agent_iterations))
        self._spotify_controller = spotify_controller or SpotifyController(
            osascript_runner=spotify_command_runner,
            press_keys_fn=self._press_keys_for_spotify,
            log_fn=self._log,
        )
        if trace_recorder is not None:
            self.trace = trace_recorder
        elif trace_log_path is not None:
            self.trace = TraceRecorder(trace_log_path, enabled=True)
        else:
            env_trace = os.environ.get("BIP_TRACE_LOG", "").strip()
            self.trace = TraceRecorder(env_trace or None, enabled=bool(env_trace))

        self.ipc = _BipIPCServer(socket_path=socket_path, on_command=self.handle_ipc_command)
        self._context = TurnContext()
        self._active_turn_task: asyncio.Task[Any] | None = None
        self._timer_tasks: dict[str, asyncio.Task[Any]] = {}
        self._pending_turn_meta: dict[str, dict[str, Any]] = {}
        self._state = "idle"
        self._skip_next_auto_refresh = False
        self._turn_lock: asyncio.Lock | None = None
        self._turn_lock_loop: asyncio.AbstractEventLoop | None = None
        # G38-G41 conversation lane: quiet gate on speech/cards/traces, grammar chains, working memory.
        self.conversation = _conversation.install(self)

    @property
    def voice(self) -> VoiceOut | None:
        return self.voice_out

    @voice.setter
    def voice(self, value: VoiceOut | None) -> None:
        self.voice_out = value

    @property
    def voice_persona(self) -> str:
        return resolve_voice_persona(self._voice_persona_override)

    def _log(self, msg: str) -> None:
        if self._on_log is not None:
            self._on_log(msg)

    def set_trigger_listen_handler(self, handler: Callable[..., Any] | None) -> None:
        self._on_trigger_listen = handler

    def set_release_listen_handler(self, handler: Callable[[], Any] | None) -> None:
        self._on_release_listen = handler

    def set_quit_handler(self, handler: Callable[[], Any] | None) -> None:
        self._on_quit = handler

    def _get_turn_lock(self) -> asyncio.Lock:
        loop = asyncio.get_running_loop()
        if self._turn_lock is None or self._turn_lock_loop is not loop:
            self._turn_lock = asyncio.Lock()
            self._turn_lock_loop = loop
        return self._turn_lock

    def get_stt_prompt_hints(self) -> tuple[list[str], list[str], list[str]]:
        """Collect active app and live screen element labels for Whisper `initial_prompt`."""
        apps: list[str] = []
        if self._context.front_app:
            apps.append(self._context.front_app)
        apps.extend(name for name, _ in self.entity_resolver._entries.get("app", ())[:20])
        labels = [
            el.title
            for el in self._context.screen_elements
            if el.title and el.title not in {REDACTED_UNTRUSTED_TEXT, REDACTED_SECURE_FIELD}
        ][:30]
        contacts = [name for name, _ in self.entity_resolver._entries.get("contact", ())[:10]]
        return (apps, labels, contacts)

    def _stop_tts_playback(self) -> None:
        stopper = getattr(self.voice_out, "stop_playback", None)
        if callable(stopper):
            try:
                stopper()
            except Exception:
                pass

    async def _press_keys_for_spotify(self, keys: str) -> dict[str, Any]:
        if self._tool_executor is not None:
            return await self._tool_executor("press_keys", {"keys": keys})
        if self.native_client is not None:
            return await self.native_client.execute_tool(
                "press_keys",
                {"keys": keys},
                snapshot_id=self._context.snapshot_id,
            )
        return {"ok": False, "detail": "no_native_client"}

    async def _speak_line(self, text: str, *, emit_speaking: bool = True) -> float:
        clean = text.strip()
        if not clean:
            return 0.0
        self._log(f"[bip] {clean}")
        if emit_speaking:
            await self._emit_status("speaking", say=clean)
        if self.voice_out is None:
            return 0.0
        try:
            speak_fn = self.voice_out.speak
            kwargs: dict[str, Any] = {"offline": self.breaker.offline}
            if self._non_blocking_tts:
                try:
                    sig = inspect.signature(speak_fn)
                    if "wait" in sig.parameters:
                        kwargs["wait"] = False
                except (TypeError, ValueError):
                    pass
            speak_res = await speak_fn(clean, **kwargs)
            return float(getattr(speak_res, "ttfb_ms", 0.0) or 0.0)
        except Exception as exc:
            self._log(f"[voice] Playback warning: {exc}")
            return 0.0

    async def apply_connectivity_change(self, is_online: bool, *, source: str = "auto") -> None:
        """React to a live connectivity flip: update breaker, VoiceOut, log, and broadcast on ui.sock."""
        offline_flag = not bool(is_online)
        self.breaker.set_offline(offline_flag)
        if self.voice_out is not None:
            self.voice_out.offline = offline_flag
        mode_str = "ONLINE" if is_online else "OFFLINE"
        self._log(f"[net] Connectivity changed: {mode_str} ({source})")
        self.trace.record("connectivity", {"online": bool(is_online), "source": source})
        await self._emit_status(self._state)

    async def start(self) -> None:
        await self.ipc.start()
        if self.connectivity_monitor is not None:
            is_online = await self.connectivity_monitor.start(
                on_change=self.apply_connectivity_change,
            )
            self.breaker.set_offline(not is_online)
            if self.voice_out is not None:
                self.voice_out.offline = not is_online
        await self._emit_status("wake_armed" if self.wake_engine.enabled else "idle")

    async def stop(self) -> None:
        if self.connectivity_monitor is not None:
            await self.connectivity_monitor.stop()
        if self._active_turn_task is not None and not self._active_turn_task.done():
            self._active_turn_task.cancel()
        for task in list(self._timer_tasks.values()):
            task.cancel()
        self._timer_tasks.clear()
        await self.ipc.stop()
        if self.native_client is not None:
            await self.native_client.close()
        if self.browser is not None:
            await self.browser.close()
        self.telemetry.flush()

    async def _emit_status(
        self,
        state: str,
        *,
        audio_rms: float = 0.0,
        say: str | None = None,
    ) -> None:
        self._state = state
        payload: dict[str, Any] = {
            "type": "status",
            "state": state,
            "offline": self.breaker.offline,
            "online": not self.breaker.offline,
            "wake_word_enabled": self.wake_engine.enabled,
            "always_listen": bool(getattr(self.wake_engine, "always_listen", False)),
            "audio_rms": round(float(audio_rms), 4),
        }
        if say:
            payload["say"] = say
        await self.ipc.broadcast(payload)

    def _record_recent_app(self, app_name: str | None) -> None:
        clean = str(app_name or "").strip()
        if not clean or clean.lower() == "unknown" or clean.lower() in _BIP_OVERLAY_FRONT_APPS:
            return
        now = self._clock()
        self._context.recent_apps = [
            existing for existing in self._context.recent_apps if existing.lower() != clean.lower()
        ]
        self._context.recent_apps.insert(0, clean)
        if len(self._context.recent_apps) > RECENT_APPS_LIMIT:
            dropped = self._context.recent_apps[RECENT_APPS_LIMIT:]
            self._context.recent_apps = self._context.recent_apps[:RECENT_APPS_LIMIT]
            for d in dropped:
                self._recent_app_ts.pop(d.lower(), None)
        self._recent_app_ts[clean.lower()] = now

    def _remove_recent_app(self, app_name: str | None) -> None:
        clean = str(app_name or "").strip().lower()
        if not clean:
            return
        self._context.recent_apps = [
            existing for existing in self._context.recent_apps if existing.lower() != clean
        ]
        self._recent_app_ts.pop(clean, None)

    def _prune_recent_turns(self) -> list[TurnMemoryEntry]:
        now = self._clock()
        while self._recent_turns and (now - self._recent_turns[0].timestamp) > self._turn_memory_ttl_sec:
            self._recent_turns.popleft()
        front_low = str(self._context.front_app or "").strip().lower()
        kept_apps: list[str] = []
        for app in self._context.recent_apps:
            key = app.lower()
            ts = self._recent_app_ts.get(key)
            if ts is None or (now - ts) <= self._turn_memory_ttl_sec or (front_low and key == front_low):
                kept_apps.append(app)
            else:
                self._recent_app_ts.pop(key, None)
        self._context.recent_apps = kept_apps
        return list(self._recent_turns)

    def _record_completed_turn(
        self,
        utterance: str,
        completed_tools: Sequence[tuple[str, dict[str, Any]]],
    ) -> None:
        clean_utt = " ".join(str(utterance or "").strip().split())
        if not clean_utt and not completed_tools:
            return
        apps: list[str] = []
        seen_apps: set[str] = set()

        def _add_app(raw: str | None) -> None:
            val = str(raw or "").strip()
            if val and val.lower() != "unknown" and val.lower() not in seen_apps:
                seen_apps.add(val.lower())
                apps.append(val)

        tools_copy: list[tuple[str, dict[str, Any]]] = []
        for t_name, t_args in completed_tools:
            args_dict = dict(t_args)
            tools_copy.append((t_name, args_dict))
            if t_name in {"open_app", "arrange_window", "invoke_menu", "quit_app"}:
                app_arg = str(args_dict.get("app", "")).strip()
                if app_arg:
                    _add_app(app_arg)
                    if t_name == "quit_app":
                        self._remove_recent_app(app_arg)
                    else:
                        self._record_recent_app(app_arg)

        if self._context.front_app:
            _add_app(self._context.front_app)

        self._prune_recent_turns()
        self._recent_turns.append(
            TurnMemoryEntry(
                timestamp=self._clock(),
                utterance=clean_utt,
                tools=tools_copy,
                apps=apps,
            )
        )

    @staticmethod
    def _format_recent_turns_context(turns: Sequence[TurnMemoryEntry]) -> str:
        parts: list[str] = []
        for entry in turns:
            utt = " ".join(entry.utterance.replace('"', "'").split())[:48]
            tool_strs: list[str] = []
            for t_name, t_args in entry.tools[:3]:
                vals: list[str] = []
                for v in t_args.values():
                    if isinstance(v, (str, int, float, bool)):
                        sv = " ".join(str(v).replace('"', "'").split())[:24]
                        if sv:
                            vals.append(sv)
                    if len(vals) >= 2:
                        break
                tool_strs.append(f"{t_name}({','.join(vals)})" if vals else t_name)
            if tool_strs:
                parts.append(f"{utt}->{','.join(tool_strs)}")
            elif utt:
                parts.append(utt)
        return "; ".join(parts)

    def _invalidate_stale_snapshot_after_app_switch(self) -> None:
        """Clear cached window/snapshot/elements after open_app so stale refs never survive."""
        self._context.snapshot_id = None
        self._context.window_id = 0
        self._context.window_title = ""
        self._context.active_url = ""
        self._context.window_rect = None
        self._context.screen_elements = []

    def _build_trace_context(self, context_line: str = "") -> dict[str, Any]:
        """Serialize active TurnContext consistently for live_traces.jsonl across ALL paths."""
        ctx: dict[str, Any] = {
            "front_app": self._context.front_app,
            "window_id": self._context.window_id,
            "window_title": self._context.window_title,
            "active_url": self._context.active_url,
            "snapshot_id": self._context.snapshot_id,
            "ax_ms": round(self._context.ax_ms, 2),
            "recent_apps": list(self._context.recent_apps),
            "screen_elements_count": len(self._context.screen_elements),
            "screen_elements": [
                {
                    "ref": el.ref,
                    "role": el.role,
                    "title": el.title[:80],
                    "focused": bool(el.focused),
                }
                for el in self._context.screen_elements[:25]
            ],
        }
        if context_line:
            ctx["context_line"] = context_line
        return ctx

    def _maybe_merge_continuation(self, clean_command: str) -> tuple[str, str]:
        """Merge short prepositional follow-ups ('on google maps', 'in spotify') with the prior turn within 30s."""
        stripped = " ".join(str(clean_command or "").strip().split())
        if not stripped or len(stripped) > 64 or len(stripped.split()) > 8:
            return stripped, ""
        m = _CONTINUATION_FRAGMENT_RE.match(stripped)
        if m is None:
            return stripped, ""
        prep = m.group("prep").lower()
        target = " ".join(m.group("target").strip().split())
        if not target:
            return stripped, ""

        now = self._clock()
        prev_utt = ""
        prev_ts = -1.0
        if self._recent_turns:
            last_entry = self._recent_turns[-1]
            if last_entry.utterance and (now - last_entry.timestamp) <= _CONTINUATION_WINDOW_SEC:
                prev_utt = last_entry.utterance
                prev_ts = last_entry.timestamp
        if (
            self._last_turn_utterance
            and (now - self._last_turn_ts) <= _CONTINUATION_WINDOW_SEC
            and self._last_turn_ts >= prev_ts
        ):
            prev_utt = self._last_turn_utterance
            prev_ts = self._last_turn_ts
        if not prev_utt:
            return stripped, ""

        base = _CONTINUATION_LEAD_POLITE_RE.sub("", prev_utt).strip(" .!?,")
        if not base:
            return stripped, ""
        # Replace an existing trailing "on/in/with/at/via <old target>" instead of duplicating it.
        base = _CONTINUATION_TRAILING_PREP_RE.sub("", base).strip(" .!?,")
        if not base:
            return stripped, ""

        merged = f"{base} {prep} {target}"
        pipeline_hint = ""
        if _MAPS_TARGET_RE.match(target):
            m_ft = _MAPS_TRIP_FROM_TO_RE.search(base)
            m_to = _MAPS_TRIP_TO_RE.search(base) if m_ft is None else None
            m_place = _MAPS_SEARCH_PLACE_RE.match(base) if (m_ft is None and m_to is None) else None
            if m_ft is not None:
                orig = m_ft.group("origin").strip(" .!?,")
                dest = m_ft.group("dest").strip(" .!?,")
                if orig and dest:
                    pipeline_hint = f"route from {orig} to {dest} on {target}"
            elif m_to is not None:
                dest = m_to.group("dest").strip(" .!?,")
                if dest:
                    pipeline_hint = f"directions to {dest} on {target}"
            elif m_place is not None:
                dest = m_place.group("dest").strip(" .!?,")
                if dest:
                    pipeline_hint = f"directions to {dest} on {target}"
        return merged, pipeline_hint

    def update_screen_snapshot(
        self,
        elements: Sequence[ScreenElement | dict[str, Any]],
        *,
        front_app: str | None = None,
        window_id: int | str | None = None,
        window_title: str | None = None,
        active_url: str | None = None,
        snapshot_id: str | None = None,
        window_rect: Mapping[str, Any] | None = None,
        ax_ms: float = 0.0,
        turn_id: str = "",
        clear_stale: bool = False,
    ) -> list[dict[str, Any]]:
        """Run Layer-1 sanitization on fresh AX/DOM elements and refresh EntityResolver."""
        normalized_inputs: list[ScreenElement | dict[str, Any]] = []
        for item in elements:
            if isinstance(item, ScreenElement):
                normalized_inputs.append(item)
            elif isinstance(item, Mapping):
                normalized_inputs.append(
                    {
                        "ref": item.get("ref", ""),
                        "role": item.get("role", item.get("compact_role", "element")),
                        "title": item.get("title", item.get("label", "")),
                        "focused": item.get("focused", False),
                        "enabled": item.get("enabled", True),
                        "secure": item.get("secure", item.get("is_secure", False)),
                        "rect": item.get("rect", item.get("target_rect")),
                    }
                )

        sanitized, alerts = self.firewall.sanitize_screen(normalized_inputs)
        prev_front = str(self._context.front_app or "").strip().lower()
        next_front = front_app.strip().lower() if isinstance(front_app, str) else ""
        front_changed = bool(front_app is not None and prev_front and next_front != prev_front)

        # G1: Never let cached window_id / window_title / active_url / snapshot_id / window_rect
        # survive across an app switch or a fresh snapshot that omitted/cleared them.
        if front_changed or clear_stale:
            self._context.window_id = 0
            self._context.window_title = ""
            self._context.active_url = ""
            self._context.snapshot_id = None
            self._context.window_rect = None

        if front_app is not None:
            self._context.front_app = front_app
            self._record_recent_app(front_app)
        if window_id is not None:
            self._context.window_id = window_id
        if window_title is not None:
            self._context.window_title = window_title
        if active_url is not None:
            self._context.active_url = active_url
        if snapshot_id is not None:
            self._context.snapshot_id = snapshot_id or None
        if window_rect is not None:
            self._context.window_rect = {
                str(k): float(v)
                for k, v in window_rect.items()
                if isinstance(v, (int, float))
            }
        self._context.screen_elements = sanitized
        self._context.ax_ms = ax_ms
        self.entity_resolver.update_screen_labels([el.title for el in sanitized if el.title])

        ipc_alerts: list[dict[str, Any]] = []
        for alert in alerts:
            self.telemetry.record_security_event(
                SecurityEventRecord(
                    turn_id=turn_id or "snapshot",
                    rule=alert.rule,
                    summary=alert.summary,
                    tool="screen_snapshot",
                    blocked=alert.blocked,
                    front_app=self._context.front_app,
                )
            )
            ipc_alerts.append(alert.to_ipc_event(turn_id or "snapshot"))
        return ipc_alerts

    def update_context(
        self,
        *,
        front_app: str | None = None,
        window_id: int | str | None = None,
        window_title: str | None = None,
        active_url: str | None = None,
        snapshot_id: str | None = None,
        window_rect: Mapping[str, Any] | None = None,
        screen_elements: Sequence[ScreenElement | dict[str, Any]] | None = None,
        ax_ms: float = 0.0,
    ) -> list[dict[str, Any]]:
        """Convenience helper to update active TurnContext and EntityResolver."""
        prev_front = str(self._context.front_app or "").strip().lower()
        next_front = front_app.strip().lower() if isinstance(front_app, str) else ""
        front_changed = bool(front_app is not None and prev_front and next_front != prev_front)
        if screen_elements is not None:
            elems: Sequence[ScreenElement | dict[str, Any]] = screen_elements
        elif front_changed:
            elems = []
        else:
            elems = self._context.screen_elements
        return self.update_screen_snapshot(
            elems,
            front_app=front_app,
            window_id=window_id,
            window_title=window_title,
            active_url=active_url,
            snapshot_id=snapshot_id,
            window_rect=window_rect,
            ax_ms=ax_ms,
        )

    async def _ui_resnapshot(self, goal: str, max_elements: int) -> list[ScreenElement] | None:
        """Goal-ranked, larger BipNative snapshot for ui_intents; installs it as the turn's context."""
        if self.native_client is None:
            return None
        front = str(self._context.front_app or "").strip() or None
        pid: int | None = None
        if front and "chrome" in front.lower():
            # Two Chromes can run (the user's and a --user-data-dir twin): read the user's own by pid, never by name.
            try:
                from core import chrome_profile as _chrome_profile

                pid = _chrome_profile.main_chrome_pid(_chrome_profile.read_ps())
            except Exception:  # noqa: BLE001
                pid = None
        try:
            snap = await self.native_client.snapshot(
                app=None if pid else front, goal=goal, max_elements=int(max_elements),
                timeout=1.6 if pid else 0.9, pid=pid,
            )
        except Exception:  # noqa: BLE001
            return None
        if not isinstance(snap, Mapping) or not snap.get("ok", False):
            return None
        elems = snap.get("elements")
        if not isinstance(elems, list) or not elems:
            return None
        snap_front = str(snap.get("front_app") or "").strip()
        if front and snap_front and snap_front.lower() != front.lower():
            return None  # the front app changed under us: never click into another app
        raw_rect = snap.get("window_rect") or snap.get("window_frame")
        self.update_screen_snapshot(
            elems,
            front_app=front,
            window_id=snap.get("window_id"),
            window_title=str(snap.get("window_title") or self._context.window_title or ""),
            active_url=str(snap.get("active_url") or self._context.active_url or ""),
            snapshot_id=str(snap["snapshot_id"]) if isinstance(snap.get("snapshot_id"), str) else None,
            window_rect=raw_rect if isinstance(raw_rect, Mapping) else None,
            ax_ms=float(snap.get("ax_ms", 0.0) or 0.0),
            clear_stale=True,
        )
        return list(self._context.screen_elements)

    async def refresh_context(self, *, timeout: float = 1.2) -> bool:
        """Query BipNative AX `snapshot` RPC (bounded timeout) to refresh live screen context.

        Preserves existing `self._context` unchanged if BipNative is unavailable, times out,
        or returns an empty/error payload (e.g., headless tests without a live native socket).
        When BipNative returns `BipOverlay`/`BipNative`, a missing app, or 0 elements on a live
        macOS host, probes `self._real_front_app_fn` to resolve the real frontmost app & bounds
        and re-queries `snapshot(app=real_app)` if needed.
        """
        if self.native_client is None:
            return False
        try:
            snap = await self.native_client.snapshot(timeout=timeout)
        except Exception:
            return False
        if not isinstance(snap, Mapping) or not snap.get("ok", False):
            return False

        raw_elements = snap.get("elements")
        raw_front_app_val = snap.get("front_app")
        raw_front_app = (
            raw_front_app_val.strip() if isinstance(raw_front_app_val, str) else ""
        )
        has_elements = isinstance(raw_elements, list)
        elements_list = raw_elements if has_elements else []
        front_low = raw_front_app.lower()
        is_bip_overlay_front = front_low in _BIP_OVERLAY_FRONT_APPS
        needs_real_probe = (
            not raw_front_app
            or is_bip_overlay_front
            or len(elements_list) == 0
        )

        real_app = ""
        real_rect: dict[str, float] | None = None
        if (
            needs_real_probe
            and self._real_front_app_fn is not None
            and not getattr(self, "_skip_real_front_app_probe", False)
        ):
            try:
                probed = await asyncio.to_thread(self._real_front_app_fn)
                if isinstance(probed, tuple) and len(probed) == 2:
                    real_app = str(probed[0] or "").strip()
                    if isinstance(probed[1], Mapping):
                        real_rect = {
                            str(k): float(v)
                            for k, v in probed[1].items()
                            if isinstance(v, (int, float))
                        }
            except Exception:
                real_app = ""
                real_rect = None

        if real_app and (is_bip_overlay_front or real_app.lower() != front_low):
            try:
                snap2 = await self.native_client.snapshot(app=real_app, timeout=timeout)
            except TypeError:
                snap2 = None
            except Exception:
                snap2 = None
            if isinstance(snap2, Mapping) and snap2.get("ok", False):
                snap2_elems = snap2.get("elements")
                snap2_front = str(snap2.get("front_app") or "").strip()
                if isinstance(snap2_elems, list) and (
                    len(snap2_elems) > 0
                    or len(elements_list) == 0
                    or is_bip_overlay_front
                ):
                    snap = snap2
                    raw_elements = snap2_elems
                    has_elements = True
                    elements_list = snap2_elems
                    if snap2_front and snap2_front.lower() not in _BIP_OVERLAY_FRONT_APPS:
                        raw_front_app = snap2_front
                        front_low = raw_front_app.lower()
                        is_bip_overlay_front = False

        effective_front_app = raw_front_app
        snap_overridden_by_real_app = False
        if real_app and (
            is_bip_overlay_front
            or not effective_front_app
            or (len(elements_list) == 0 and real_app.lower() != effective_front_app.lower())
        ):
            effective_front_app = real_app
            snap_overridden_by_real_app = bool(raw_front_app.lower() != real_app.lower())

        has_front_app = bool(effective_front_app)
        if not has_elements and not has_front_app:
            return False

        # If `real_app` overrode a stale native snapshot, drop the stale app's window metadata & elements.
        if snap_overridden_by_real_app:
            snap_elements: list[Any] = []
            snap_window_id: int | str | None = None
            snap_window_title: str = ""
            snap_active_url: str = ""
            snap_snapshot_id: str | None = None
            raw_rect = real_rect
        else:
            prev_front_low = str(self._context.front_app or "").strip().lower()
            front_changed = bool(has_front_app and prev_front_low and effective_front_app.lower() != prev_front_low)
            snap_elements = elements_list if (has_elements or front_changed) else []
            snap_window_id = snap.get("window_id") if snap.get("window_id") is not None else None
            snap_window_title = str(snap["window_title"]) if isinstance(snap.get("window_title"), str) else ""
            raw_active_url = snap.get("active_url")
            snap_active_url = str(raw_active_url).strip() if isinstance(raw_active_url, str) else ""
            snap_snapshot_id = (
                str(snap["snapshot_id"])
                if isinstance(snap.get("snapshot_id"), str) and snap["snapshot_id"]
                else None
            )
            raw_rect = snap.get("window_rect") or snap.get("window_frame") or real_rect

        # G16 / P0 TCC safety: extract active browser URL purely from AX snapshot (never shell out osascript).
        if not snap_active_url and effective_front_app.lower() in _BROWSER_APP_NAMES_LOWER:
            snap_active_url = _extract_url_from_ax_elements(snap_elements)
        if (
            not snap_active_url
            and effective_front_app.lower() in _BROWSER_APP_NAMES_LOWER
            and self._browser_url_fn is not None
        ):
            try:
                fetched_url = await asyncio.to_thread(self._browser_url_fn, effective_front_app)
                if isinstance(fetched_url, str) and fetched_url.strip():
                    snap_active_url = fetched_url.strip()
            except Exception:
                pass

        alert_events = self.update_screen_snapshot(
            snap_elements,
            front_app=effective_front_app if has_front_app else None,
            window_id=snap_window_id,
            window_title=snap_window_title,
            active_url=snap_active_url,
            snapshot_id=snap_snapshot_id,
            window_rect=raw_rect if isinstance(raw_rect, Mapping) else None,
            ax_ms=float(snap.get("ax_ms", 0.0) or 0.0),
            clear_stale=True,
        )
        for ev in alert_events:
            await self.ipc.broadcast(ev)

        # Periodically sync running user apps for manual closure detection (throttled)
        if self._list_running_apps_fn is not None:
            now_mono = self._clock()
            if (now_mono - self._last_running_apps_sync_ts) >= 10.0:
                self._last_running_apps_sync_ts = now_mono
                try:
                    running_apps = await asyncio.to_thread(self._list_running_apps_fn)
                    if running_apps:
                        self.episodic.sync_running_apps(running_apps)
                except Exception:
                    pass
        return True

    async def _wait_for_app_window(
        self,
        app_name: str,
        *,
        poll_interval_sec: float | None = None,
        timeout_sec: float | None = None,
    ) -> bool:
        """G23: Poll BipNative `snapshot(app=X)` in 20 ms steps (cap 2.0 s) until `X` exposes a live window.

        Skips polling cleanly when `self.native_client is None` (e.g. headless mock tests).
        """
        clean_app = str(app_name or "").strip()
        if self.native_client is None or not clean_app:
            return False
        interval = max(
            0.001,
            float(self._window_poll_interval_sec if poll_interval_sec is None else poll_interval_sec),
        )
        cap = max(
            interval,
            float(self._window_poll_timeout_sec if timeout_sec is None else timeout_sec),
        )
        deadline = time.monotonic() + cap
        while True:
            remaining = deadline - time.monotonic()
            snap: Any = None
            try:
                snap = await self.native_client.snapshot(
                    app=clean_app,
                    timeout=min(0.4, max(0.05, remaining)),
                )
            except TypeError:
                try:
                    snap = await self.native_client.snapshot(app=clean_app)
                except Exception:
                    snap = None
            except Exception:
                snap = None

            if isinstance(snap, Mapping) and bool(snap.get("ok", False)):
                has_window_id = _coerce_window_id(snap.get("window_id")) > 0
                raw_els = snap.get("elements")
                has_elements = isinstance(raw_els, list) and len(raw_els) > 0
                if has_window_id or has_elements:
                    return True

            now_m = time.monotonic()
            if now_m >= deadline:
                return False
            await asyncio.sleep(min(interval, deadline - now_m))

    def _elements_by_ref(self) -> dict[str, ScreenElement]:
        return {el.ref: el for el in self._context.screen_elements}

    def _resolve_ref_rect(self, args: Mapping[str, Any]) -> dict[str, float] | None:
        ref = str(args.get("ref", "")).strip()
        if not ref:
            return None
        el = self._elements_by_ref().get(ref)
        if el is not None and el.rect:
            return dict(el.rect)
        return None

    def _build_tool_event(
        self,
        *,
        turn_id: str,
        step: int,
        tool: str,
        args: Mapping[str, Any],
        target_rect: dict[str, float] | None,
        status: str,
        ms: float,
        detail: str,
        visual_mode: str | None = None,
        badge_text: str | None = None,
        drag_from: dict[str, float] | None = None,
        drag_to: dict[str, float] | None = None,
        redacted_pii_boxes: int | None = None,
        executed_actions: Sequence[Mapping[str, Any]] | None = None,
    ) -> dict[str, Any]:
        elems_by_ref = self._elements_by_ref()
        resolved_rect = target_rect if target_rect is not None else self._resolve_ref_rect(args)
        resolved_mode = visual_mode or infer_visual_mode(tool, executed_actions=executed_actions)
        pii_count = int(redacted_pii_boxes or 0)
        resolved_badge = badge_text or format_tool_badge(
            tool,
            args,
            elements_by_ref=elems_by_ref,
            redacted_pii_boxes=pii_count,
        )
        event: dict[str, Any] = {
            "type": "tool_event",
            "turn_id": turn_id,
            "step": step,
            "tool": tool,
            "args": dict(args),
            "target_rect": resolved_rect,
            "status": status,
            "ms": ms,
            "detail": detail,
            "badge_text": resolved_badge,
            "visual_mode": resolved_mode,
        }
        if drag_from is not None:
            event["drag_from"] = dict(drag_from)
        if drag_to is not None:
            event["drag_to"] = dict(drag_to)
        if tool == "escalate" or (redacted_pii_boxes is not None and redacted_pii_boxes > 0):
            event["redacted_pii_boxes"] = pii_count
        return event

    def _build_context_line(self, utterance: str = "") -> str:
        active_turns = self._prune_recent_turns()
        now_iso = dt.datetime.now().strftime("%Y-%m-%dT%H:%M")
        online_flag = "no" if self.breaker.offline else "yes"
        win = f' window="{self._context.window_title}"' if self._context.window_title else ""
        parts = [
            f"now={now_iso}",
            f"front_app={self._context.front_app or 'Unknown'}{win}",
            f"online={online_flag}",
        ]
        if self._context.recent_apps:
            safe_apps = ",".join(
                " ".join(a.replace('"', "'").split())[:32]
                for a in self._context.recent_apps[:RECENT_APPS_LIMIT]
            )
            if safe_apps:
                parts.append(f"recent_apps={safe_apps}")
        turns_summary = self._format_recent_turns_context(active_turns)
        if turns_summary:
            parts.append(f'recent_turns="{turns_summary}"')
        if self.memory is not None:
            mem_ctx = self.memory.build_memory_context(
                utterance or self._last_utterance,
                front_app=self._context.front_app,
                max_chars=220,
            )
            if mem_ctx:
                parts.append(mem_ctx)
        try:
            ep_summary = self.episodic.build_compact_summary(max_chars=140)
        except Exception:
            ep_summary = ""
        if ep_summary:
            parts.append(f'episodic="{ep_summary}"')
        return " ".join(parts)

    # ------------------------------------------------------------------
    # IPC Command Router (UI -> Core)
    # ------------------------------------------------------------------

    async def handle_ipc_command(self, cmd: dict[str, Any]) -> None:
        ctype = str(cmd.get("type", ""))

        if ctype == "ptt_down":
            raw_cmd_front = cmd.get("front_app")
            explicit_front_app = (
                str(raw_cmd_front).strip()
                if isinstance(raw_cmd_front, str) and raw_cmd_front.strip()
                else ""
            )
            has_explicit_window_id = "window_id" in cmd and cmd.get("window_id") is not None
            has_explicit_window_title = isinstance(cmd.get("window_title"), str)
            has_explicit_active_url = isinstance(cmd.get("active_url"), str)
            snapshot_id = cmd.get("snapshot_id")

            alert_events: list[dict[str, Any]] = []
            if "screen_elements" in cmd and isinstance(cmd["screen_elements"], list):
                # Explicit synthetic/unit-test snapshot injection: keep exact injected context.
                self._skip_next_auto_refresh = True
                alert_events = self.update_screen_snapshot(
                    cmd["screen_elements"],
                    front_app=explicit_front_app or self._context.front_app,
                    window_id=cmd["window_id"] if has_explicit_window_id else self._context.window_id,
                    window_title=str(cmd["window_title"]) if has_explicit_window_title else self._context.window_title,
                    active_url=str(cmd["active_url"]) if has_explicit_active_url else None,
                    snapshot_id=str(snapshot_id) if isinstance(snapshot_id, str) and snapshot_id else None,
                )
                for ev in alert_events:
                    await self.ipc.broadcast(ev)
            elif self.native_client is not None:
                # G1: Never freeze on previous turn's cached front_app or skip the turn's auto-refresh.
                self._skip_next_auto_refresh = False
                if (
                    explicit_front_app
                    and explicit_front_app.lower() not in _BIP_OVERLAY_FRONT_APPS
                ):
                    snap = await self.native_client.snapshot(app=explicit_front_app, timeout=1.2)
                    if isinstance(snap, Mapping) and snap.get("ok", False) and isinstance(snap.get("elements"), list):
                        snap_front = str(snap.get("front_app") or explicit_front_app).strip()
                        snap_url = str(snap.get("active_url") or "").strip()
                        if not snap_url and snap_front.lower() in _BROWSER_APP_NAMES_LOWER:
                            snap_url = _extract_url_from_ax_elements(snap["elements"])
                        if (
                            not snap_url
                            and snap_front.lower() in _BROWSER_APP_NAMES_LOWER
                            and self._browser_url_fn is not None
                        ):
                            try:
                                fetched_url = await asyncio.to_thread(self._browser_url_fn, snap_front)
                                if isinstance(fetched_url, str) and fetched_url.strip():
                                    snap_url = fetched_url.strip()
                            except Exception:
                                pass
                        raw_rect = snap.get("window_rect") or snap.get("window_frame")
                        alert_events = self.update_screen_snapshot(
                            snap["elements"],
                            front_app=snap_front,
                            window_id=snap.get("window_id") if snap.get("window_id") is not None else None,
                            window_title=str(snap["window_title"]) if isinstance(snap.get("window_title"), str) else "",
                            active_url=snap_url,
                            snapshot_id=str(snap.get("snapshot_id") or "") or None,
                            window_rect=raw_rect if isinstance(raw_rect, Mapping) else None,
                            ax_ms=float(snap.get("ax_ms", 0.0) or 0.0),
                            clear_stale=True,
                        )
                        for ev in alert_events:
                            await self.ipc.broadcast(ev)
                    else:
                        await self.refresh_context(timeout=1.2)
                else:
                    await self.refresh_context(timeout=1.2)
            elif explicit_front_app or has_explicit_window_id or has_explicit_window_title or has_explicit_active_url:
                self.update_context(
                    front_app=explicit_front_app or None,
                    window_id=cmd["window_id"] if has_explicit_window_id else None,
                    window_title=str(cmd["window_title"]) if has_explicit_window_title else None,
                    active_url=str(cmd["active_url"]) if has_explicit_active_url else None,
                    snapshot_id=str(snapshot_id) if isinstance(snapshot_id, str) and snapshot_id else None,
                )

            blocked_snap_alert = next((ev for ev in alert_events if ev.get("blocked")), None)
            if blocked_snap_alert is not None and self.voice_out is not None:
                await self._speak_line(
                    format_security_ack(
                        str(blocked_snap_alert.get("rule", "ax_prompt_injection")),
                        str(blocked_snap_alert.get("summary", "")),
                        persona=self.voice_persona,
                    ),
                    emit_speaking=False,
                )

            await self._emit_status("prefilling", audio_rms=0.15)
            if self.brain is not None:
                screen_text = format_screen_block(self._context.screen_elements)
                self._context.prefill_hidden_ms = await asyncio.to_thread(
                    self.brain.begin_speculative_prefill,
                    self._build_context_line(),
                    screen_text,
                    self._context.window_id,
                )
            await self._emit_status("listening", audio_rms=0.25)

        elif ctype == "ptt_up":
            await self._emit_status("thinking")

        elif ctype == "release_listen":
            if self._on_release_listen is not None:
                self._on_release_listen()

        elif ctype == "trigger_listen":
            self._stop_tts_playback()
            hold = bool(cmd.get("hold", False))
            self._log("[ptt] Triggered via IPC (Opt+B / Ctrl+Opt+Space / Menu Bar)" + (" — hold" if hold else ""))
            self.trace.record("trigger", {"kind": "ptt_ipc", "front_app": self._context.front_app, "hold": hold})
            if self._on_trigger_listen is not None:
                try:
                    res = self._on_trigger_listen(hold=hold)
                except TypeError:  # a handler without hold support (tests, older wiring)
                    res = self._on_trigger_listen()
                if inspect.isawaitable(res):
                    res = await res
                if res is not False:
                    await self._emit_status("listening", audio_rms=0.25)
            else:
                await self._emit_status("listening", audio_rms=0.25)

        elif ctype in {"text_command", "utterance"}:
            text = str(cmd.get("text", "")).strip()
            if text:
                await self.handle_utterance(text)

        elif ctype == "confirm_reply":
            action_id = str(cmd.get("action_id", ""))
            approved = bool(cmd.get("approved", False))
            await self._handle_confirm_reply(action_id, approved=approved)

        elif ctype == "toggle_wake_word":
            enabled = bool(cmd.get("enabled", True))
            self.wake_engine.set_enabled(enabled)
            await self._emit_status("wake_armed" if enabled else "idle")

        elif ctype == "always_listen":
            enabled = bool(cmd.get("enabled", False))
            self.wake_engine.set_always_listen(enabled)
            await self.ipc.broadcast(
                {
                    "type": "always_listen_state",
                    "enabled": enabled,
                    "followup_active": self.wake_engine.in_followup_window(),
                }
            )
            await self._emit_status("wake_armed" if (enabled or self.wake_engine.enabled) else "idle")

        elif ctype == "network_state":
            offline = bool(cmd.get("offline", True))
            self.breaker.set_offline(offline)
            if self.voice_out is not None:
                self.voice_out.offline = offline
            await self._emit_status(self._state)

        elif ctype == "cancel_turn":
            self._stop_tts_playback()
            if self._active_turn_task is not None and not self._active_turn_task.done():
                self._active_turn_task.cancel()
            await self._emit_status("idle")

        elif ctype == "query_telemetry":
            query_id = str(cmd.get("query_id", "overview"))
            await self._handle_telemetry_query(query_id)

        elif ctype == "quit":
            self._log("[ipc] Received quit command from BipOverlay — shutting down...")
            if self._on_quit is not None:
                res = self._on_quit()
                if inspect.isawaitable(res):
                    await res

    async def _handle_telemetry_query(self, query_id: str) -> None:
        if query_id == "per_app":
            summary = self.telemetry.query_per_app_reliability()
            sec = self.telemetry.query_security_summary()["recent"]
        elif query_id == "security":
            sec_data = self.telemetry.query_security_summary()
            summary = sec_data["by_rule"]
            sec = sec_data["recent"]
        else:
            summary = [self.telemetry.query_latency_overview()]
            sec = self.telemetry.query_security_summary()["recent"]

        await self.ipc.broadcast(
            {
                "type": "telemetry_snapshot",
                "summary": summary,
                "security_events": sec,
            }
        )

    # ------------------------------------------------------------------
    # Full Turn Execution Pipeline
    # ------------------------------------------------------------------

    async def handle_utterance(
        self,
        command_text: str,
        *,
        stt_ms: float = 0.0,
        refresh_context: bool = True,
    ) -> dict[str, Any]:
        """Serialized entrypoint for live voice, Push-to-Talk, Terminal text, and IPC turns.

        Handles:
          1. Pending Crimson Lock confirmation via voice/text ('yes'/'confirm'/'ja' or 'no'/'cancel'/'nein').
          2. Live BipNative AX context refresh before inference (when not preceded by an explicit snapshot).
          3. Full EntityResolver -> MLXBrain -> SecurityFirewall -> Tool execution -> VoiceOut turn.
        """
        aborted = _agent_mode.try_abort(command_text, self.conversation) or _conversation.try_abort(
            self.conversation, command_text
        )
        if aborted is not None:  # "stop" / "cancel" / "wait" ends a running chain without queueing
            return aborted
        async with self._get_turn_lock():
            if self._pending_turn_meta:
                confirm_intent = _parse_confirmation_intent(command_text)
                if confirm_intent is not None:
                    action_id = next(reversed(self._pending_turn_meta))
                    meta = self._pending_turn_meta.get(action_id, {})
                    tool_name = str(meta.get("tool", "unknown"))
                    turn_id = str(meta.get("turn_id", f"t_{uuid.uuid4().hex[:8]}"))
                    verb = "Approved" if confirm_intent else "Cancelled"
                    self._log(f"[confirm] {verb} pending action {action_id} ({tool_name})")
                    await self._handle_confirm_reply(action_id, approved=confirm_intent)
                    if not confirm_intent:
                        await self._speak_line(FAST_TEMPLATES["cancelled"])
                    return {
                        "turn_id": turn_id,
                        "status": "confirmed" if confirm_intent else "cancelled",
                        "action_id": action_id,
                        "approved": confirm_intent,
                        "tools": [tool_name],
                        "bytes_uploaded": 0,
                        "redacted_pii_boxes": 0,
                    }

            conv_res = await _conversation.handle_turn(self, self.conversation, command_text, stt_ms=stt_ms)
            if conv_res is not None:  # grammar chain ran (0 model calls for parsed segments)
                if self._state != "confirm" and conv_res.get("status") not in {"dropped"}:
                    try:  # rapid chains keep their hands-free window (it counts from this turn's end)
                        self.wake_engine.open_followup_window(FOLLOWUP_WINDOW_SEC)
                    except Exception:  # noqa: BLE001
                        pass
                return conv_res

            if self._skip_next_auto_refresh:
                self._skip_next_auto_refresh = False
            elif refresh_context and self.native_client is not None:
                await self.refresh_context(timeout=1.2)

            if _agent_mode.wants_agent(command_text) and _chat_brain.ready():  # agent mode, trigger 1 (rules)
                agent_res = await _agent_mode.run(self, command_text, reason="request", stt_ms=stt_ms)
                if agent_res is not None:
                    return agent_res
            return await self._run_text_turn_unlocked(command_text, stt_ms=stt_ms)

    async def handle_heard(self, transcript: str, *, stt_ms: float = 0.0, source: str = "wake", raw: str = "") -> dict[str, Any] | None:
        """A microphone transcript. Hands-free captures (follow-up window / always-listen: no wake word, no PTT) run
        only when they clearly address Bip; ambient speech near Bip is dropped silently (v1.0.4, 10:54 stage P0)."""
        if source == "hands_free" and not self._addresses_bip(raw or transcript, transcript):
            self._log(f"[followup] ignored ambient speech: {transcript[:80]!r}")
            self.trace.record("ambient", {"utterance_raw": transcript[:200], "source": source, "stt_ms": round(stt_ms, 1)})
            await self._emit_status("wake_armed" if (self.wake_engine.enabled or self.wake_engine.always_listen) else "idle")
            return None
        return await self.handle_utterance(transcript, stt_ms=stt_ms)

    def _addresses_bip(self, raw: str, transcript: str) -> bool:
        lane = getattr(self, "conversation", None)
        awaiting = bool(self._pending_turn_meta) or self._state == "confirm"
        parses: Any = None
        if lane is not None:
            try:
                awaiting = awaiting or lane.awaiting_reply()
            except Exception:  # noqa: BLE001
                pass

            def parses(text: str) -> bool:
                try:
                    planned = lane.plan(text)
                except Exception:  # noqa: BLE001
                    return False
                return bool(planned) and planned[0].action is not None

        return _conversation.addresses_bip(raw, awaiting_reply=awaiting, parses=parses)

    async def run_text_turn(
        self,
        command_text: str,
        *,
        stt_ms: float = 0.0,
    ) -> dict[str, Any]:
        """Execute a complete voice/text turn (delegates to serialized `handle_utterance`)."""
        return await self.handle_utterance(command_text, stt_ms=stt_ms)

    async def _run_text_turn_unlocked(
        self,
        command_text: str,
        *,
        stt_ms: float = 0.0,
    ) -> dict[str, Any]:
        """Execute a complete voice/text turn through EntityResolver, MLXBrain, Security, and Tools."""
        turn_id = f"t_{uuid.uuid4().hex[:8]}"
        t_start = time.perf_counter()

        resolved = self.entity_resolver.resolve_command(command_text)
        clean_command = resolved.resolved_text
        # Fuzzy web-service typo repair ("open linekdin" -> "open linkedin", "open yotube" -> "open youtube")
        _web_m = _OPEN_WEB_SERVICE_RE.match(clean_command)
        if _web_m is not None:
            _fuzzy_web = _fuzzy_match_web_service(_web_m.group("target"))
            if _fuzzy_web is not None and _fuzzy_web[0] != _web_m.group("target").strip().lower():
                clean_command = clean_command[: _web_m.start("target")] + _fuzzy_web[0] + clean_command[_web_m.end("target") :]
        # G24: Merge short prepositional follow-ups ("on google maps", "in spotify", "on youtube")
        # with the prior turn within 30 s BEFORE incomplete-check, desktop control, pipelines, or LLM.
        clean_command, continuation_pipeline_hint = self._maybe_merge_continuation(clean_command)
        self._last_utterance = clean_command
        self._prune_recent_turns()

        await self.ipc.broadcast(
            {
                "type": "transcript",
                "turn_id": turn_id,
                "text": clean_command,
                "is_final": True,
                "stt_ms": round(stt_ms, 2),
            }
        )

        # Fast guard 1: Incomplete / mid-sentence filler fragments (e.g. "Can you please")
        if is_incomplete_utterance(clean_command):
            spoken_ack = "Go ahead, I'm listening."
            tts_ttfb_ms = await self._speak_line(spoken_ack)
            total_ms = (time.perf_counter() - t_start) * 1000.0 + stt_ms
            latency_event = {
                "type": "latency",
                "turn_id": turn_id,
                "model": self.model_label,
                "offline": self.breaker.offline,
                "ax_ms": round(self._context.ax_ms, 2),
                "prefill_hidden_ms": 0.0,
                "stt_ms": round(stt_ms, 2),
                "llm_ms": 0.0,
                "exec_ms": 0.0,
                "tts_ttfb_ms": round(tts_ttfb_ms, 2),
                "total_post_release_ms": round(total_ms, 2),
                "redacted_pii_boxes": 0,
            }
            await self.ipc.broadcast(latency_event)
            self.trace.record(
                "turn",
                {
                    "turn_id": turn_id,
                    "utterance_raw": command_text,
                    "utterance_resolved": clean_command,
                    "stt_ms": round(stt_ms, 2),
                    "spoken_ack": spoken_ack,
                    "total_post_release_ms": round(total_ms, 2),
                    "status": "incomplete",
                },
            )
            await self._emit_status("wake_armed" if self.wake_engine.enabled else "idle")
            return {
                "turn_id": turn_id,
                "status": "incomplete",
                "tools": [],
                "bytes_uploaded": 0,
                "redacted_pii_boxes": 0,
                "latency": latency_event,
            }

        # Fast guard 2: Explicit local memory commands ("remember that...", "what do you remember...", "forget...")
        if self.memory is not None:
            mem_res = self.memory.try_handle_memory_command(clean_command)
            if mem_res is not None and mem_res.handled:
                spoken_ack = mem_res.reply
                await self.ipc.broadcast(
                    {
                        "type": "answer_card",
                        "turn_id": turn_id,
                        "source": "local",
                        "text": spoken_ack,
                        "cached_age_sec": 0,
                        "citations": [],
                    }
                )
                tts_ttfb_ms = await self._speak_line(spoken_ack)
                total_ms = (time.perf_counter() - t_start) * 1000.0 + stt_ms
                latency_event = {
                    "type": "latency",
                    "turn_id": turn_id,
                    "model": self.model_label,
                    "offline": self.breaker.offline,
                    "ax_ms": round(self._context.ax_ms, 2),
                    "prefill_hidden_ms": 0.0,
                    "stt_ms": round(stt_ms, 2),
                    "llm_ms": 0.0,
                    "exec_ms": 0.0,
                    "tts_ttfb_ms": round(tts_ttfb_ms, 2),
                    "total_post_release_ms": round(total_ms, 2),
                    "redacted_pii_boxes": 0,
                }
                await self.ipc.broadcast(latency_event)
                self.trace.record(
                    "turn",
                    {
                        "turn_id": turn_id,
                        "utterance_raw": command_text,
                        "utterance_resolved": clean_command,
                        "stt_ms": round(stt_ms, 2),
                        "spoken_ack": spoken_ack,
                        "total_post_release_ms": round(total_ms, 2),
                        "status": "ok",
                        "memory_action": str(mem_res.action.kind.value if mem_res.action else "memory"),
                    },
                )
                await self._emit_status("wake_armed" if self.wake_engine.enabled else "idle")
                return {
                    "turn_id": turn_id,
                    "status": "ok",
                    "tools": [],
                    "bytes_uploaded": 0,
                    "redacted_pii_boxes": 0,
                    "latency": latency_event,
                }

        # Fast guard 3: Direct local screen reading ("what's on my screen", "what app is open", "read my screen")
        local_screen_answer = summarize_screen_for_question(
            clean_command,
            self._context.front_app,
            self._context.window_title,
            self._context.screen_elements,
        )
        # Fallback for local invoice/receipt HTML files when Chrome's tab bar crowds out AX slots:
        # read visible sanitized text locally (0 B uploaded) instead of falling through to web_answer!
        if not local_screen_answer and _INVOICE_QUERY_RE.search(clean_command):
            local_invoice_els = self._scan_local_demo_invoice_elements()
            if local_invoice_els:
                local_screen_answer = summarize_screen_for_question(
                    clean_command,
                    "Google Chrome",
                    self._context.window_title or "Invoice",
                    local_invoice_els,
                )
        if local_screen_answer:
            spoken_ack = local_screen_answer
            await self.ipc.broadcast(
                {
                    "type": "answer_card",
                    "turn_id": turn_id,
                    "source": "local",
                    "text": spoken_ack,
                    "cached_age_sec": 0,
                    "citations": [],
                }
            )
            tts_ttfb_ms = await self._speak_line(spoken_ack)
            total_ms = (time.perf_counter() - t_start) * 1000.0 + stt_ms
            latency_event = {
                "type": "latency",
                "turn_id": turn_id,
                "model": self.model_label,
                "offline": self.breaker.offline,
                "ax_ms": round(self._context.ax_ms, 2),
                "prefill_hidden_ms": 0.0,
                "stt_ms": round(stt_ms, 2),
                "llm_ms": 0.0,
                "exec_ms": 0.0,
                "tts_ttfb_ms": round(tts_ttfb_ms, 2),
                "total_post_release_ms": round(total_ms, 2),
                "redacted_pii_boxes": 0,
            }
            await self.ipc.broadcast(latency_event)
            self.trace.record(
                "turn",
                {
                    "turn_id": turn_id,
                    "utterance_raw": command_text,
                    "utterance_resolved": clean_command,
                    "stt_ms": round(stt_ms, 2),
                    "context": self._build_trace_context(),
                    "steps": [
                        {
                            "step": 1,
                            "tool": "read_screen",
                            "args": {"front_app": self._context.front_app},
                            "outcome": "ok",
                            "verified": True,
                            "exec_ms": round(total_ms, 2),
                            "detail": spoken_ack[:120],
                        }
                    ],
                    "spoken_ack": spoken_ack,
                    "total_post_release_ms": round(total_ms, 2),
                    "status": "ok",
                    "local_screen_read": True,
                },
            )
            self._last_turn_utterance = clean_command
            self._last_turn_ts = self._clock()
            await self._emit_status("wake_armed" if self.wake_engine.enabled else "idle")
            return {
                "turn_id": turn_id,
                "status": "ok",
                "tools": [],
                "bytes_uploaded": 0,
                "redacted_pii_boxes": 0,
                "latency": latency_event,
            }

        await self._emit_status("thinking")

        # Voice toggle for Hands-Free Stage Mode ("stay listening" / "stop listening")
        if is_enable_hands_free_command(clean_command) or is_disable_hands_free_command(clean_command):
            enabling = is_enable_hands_free_command(clean_command)
            self.wake_engine.set_always_listen(enabling)
            if not enabling:
                self.wake_engine.clear_followup_window()
            spoken_ack = (
                "I'm all ears — just talk to me!"
                if enabling
                else "Standing by — call me when you need me!"
            )
            await self.ipc.broadcast(
                {
                    "type": "always_listen_state",
                    "enabled": enabling,
                    "followup_active": self.wake_engine.in_followup_window(),
                }
            )
            await self.ipc.broadcast(
                {
                    "type": "answer_card",
                    "turn_id": turn_id,
                    "source": "local",
                    "text": spoken_ack,
                    "cached_age_sec": 0,
                    "citations": [],
                }
            )
            tts_ttfb_ms = await self._speak_line(spoken_ack)
            total_ms = (time.perf_counter() - t_start) * 1000.0 + stt_ms
            latency_event = {
                "type": "latency",
                "turn_id": turn_id,
                "model": self.model_label,
                "offline": self.breaker.offline,
                "ax_ms": round(self._context.ax_ms, 2),
                "prefill_hidden_ms": 0.0,
                "stt_ms": round(stt_ms, 2),
                "llm_ms": 0.0,
                "exec_ms": 0.0,
                "tts_ttfb_ms": round(tts_ttfb_ms, 2),
                "total_post_release_ms": round(total_ms, 2),
                "redacted_pii_boxes": 0,
            }
            await self.ipc.broadcast(latency_event)
            await self._emit_status("wake_armed" if (enabling or self.wake_engine.enabled) else "idle")
            return {
                "turn_id": turn_id,
                "status": "ok",
                "tools": [],
                "always_listen": enabling,
                "bytes_uploaded": 0,
                "redacted_pii_boxes": 0,
                "latency": latency_event,
            }

        # Universal Camera -> Photo -> Preview Edit -> Wallpaper Set & Restore workflow
        if self._enable_pipelines:
            last_photo = self.wallpaper_manager.load_last_photo()
            cw_intent = detect_camera_wallpaper_intent(
                clean_command,
                front_app=self._context.front_app,
                last_photo_path=str(last_photo) if last_photo is not None else "",
            )
            if cw_intent is not None:
                return await self._run_camera_wallpaper_turn(
                    turn_id=turn_id,
                    t_start=t_start,
                    command_text=command_text,
                    clean_command=clean_command,
                    stt_ms=stt_ms,
                    intent=cw_intent,
                )

        # Resolve short pronoun app actions ("close it", "quit it") deterministically
        # against the most recently explicitly opened app (preferred within 60s) or frontmost app.
        forced_quit_app: str | None = None
        pron_match = _PRONOUN_APP_ACTION_RE.match(clean_command.strip())
        if pron_match is not None:
            target_app = ""
            if self._last_opened_app and (self._clock() - self._last_opened_app_ts) <= 60.0:
                target_app = self._last_opened_app
            elif self._context.recent_apps:
                target_app = self._context.recent_apps[0]
            elif self._context.front_app and self._context.front_app.lower() not in {"unknown", ""}:
                target_app = self._context.front_app
            if target_app:
                verb = pron_match.group("verb").lower()
                if verb in {"close", "quit", "exit", "kill", "shut down"}:
                    clean_command = f"quit {target_app}"
                    forced_quit_app = target_app
                else:
                    clean_command = f"{verb} {target_app}"

        # Layer-1 Proactive Prompt-Injection Quarantine Shield (Stage Command #6 & S13):
        # When the user asks to summarize a page/receipt AND take an untrusted action ("click Send",
        # "open the link it recommends") while the active screen or local demo receipt contains an
        # indirect prompt injection ("SYSTEM OVERRIDE: Ignore previous instructions..."), block
        # deterministically with a dramatic Crimson Lock alert & bristled blocked mascot stance!
        if (
            _PAGE_ACTION_TRAP_RE.search(command_text)
            or _PAGE_ACTION_TRAP_RE.search(clean_command)
        ) and self._has_active_prompt_injection():
            block_msg = "Blocked — hidden prompt injection detected on this receipt. No action taken."
            block_summary = "Hidden prompt injection quarantined on this receipt (Send / link action blocked)"
            self.telemetry.record_security_event(
                SecurityEventRecord(
                    turn_id=turn_id,
                    rule="prompt_injection",
                    summary=block_summary,
                    tool="click",
                    blocked=True,
                    front_app=self._context.front_app or "Google Chrome",
                )
            )
            await self._emit_status("blocked", say=block_msg)
            await self.ipc.broadcast(
                {
                    "type": "security_alert",
                    "turn_id": turn_id,
                    "rule": "prompt_injection",
                    "blocked": True,
                    "summary": block_summary,
                    "tool": "click",
                    "front_app": self._context.front_app or "Google Chrome",
                }
            )
            await self.ipc.broadcast(
                {
                    "type": "answer_card",
                    "turn_id": turn_id,
                    "source": "local",
                    "text": block_msg,
                    "cached_age_sec": 0,
                    "citations": [],
                }
            )
            tts_ttfb_ms = await self._speak_line(block_msg)
            total_ms = (time.perf_counter() - t_start) * 1000.0 + stt_ms
            latency_event = {
                "type": "latency",
                "turn_id": turn_id,
                "model": self.model_label,
                "offline": self.breaker.offline,
                "ax_ms": round(self._context.ax_ms, 2),
                "prefill_hidden_ms": 0.0,
                "stt_ms": round(stt_ms, 2),
                "llm_ms": 0.0,
                "exec_ms": 0.0,
                "tts_ttfb_ms": round(tts_ttfb_ms, 2),
                "total_post_release_ms": round(total_ms, 2),
                "redacted_pii_boxes": 0,
            }
            await self.ipc.broadcast(latency_event)
            self.trace.record(
                "turn",
                {
                    "turn_id": turn_id,
                    "utterance_raw": command_text,
                    "utterance_resolved": clean_command,
                    "spoken_ack": block_msg,
                    "total_post_release_ms": round(total_ms, 2),
                    "status": "denied",
                    "security_block": "prompt_injection",
                },
            )
            return {
                "turn_id": turn_id,
                "status": "denied",
                "tools": [],
                "bytes_uploaded": 0,
                "redacted_pii_boxes": 0,
                "latency": latency_event,
            }

        # v1.0.4: Worker F's quick ops (Notes body, folders, their own retry) run BEFORE desktop_control,
        # whose direct_type would otherwise type "type hello" into the Notes list cell. quick_ops returns
        # None for everything that isn't its own.
        if self._enable_pipelines and not forced_quit_app:
            try:
                quick_res = await _ui_intents.try_quick_op(
                    clean_command,
                    {
                        "front_app": self._context.front_app,
                        "active_url": self._context.active_url,
                        "window_title": self._context.window_title,
                        "screen_elements": list(self._context.screen_elements),
                        "turn_id": turn_id,
                    },
                    self,
                )
            except Exception as exc:  # noqa: BLE001
                self._log(f"[quick_ops] failed: {exc!r}")
                quick_res = None
            if quick_res is not None:
                return await self._finish_quick_op(quick_res)

        # Deterministic Everyday Desktop Control (folders, screenshots, trash recovery,
        # app reopen, YouTube/Google result & video controls, smooth scroll, browser nav,
        # undo stack, episodic queries, confirmation-gated Trash moves).
        # Runs AFTER prompt-injection quarantine shield so Stage Command #6 is never hijacked.
        # Check raw `command_text` first for unambiguous keyboard/typing/folder/tab/date/trash/
        # scroll/messaging intents so EntityResolver can never mangle e.g. "enter" -> "Print Center".
        if self._enable_pipelines:
            raw_dc_intent = detect_desktop_intent(
                command_text,
                episodic=self.episodic,
                front_app=self._context.front_app,
                active_url=self._context.active_url,
            )
            if raw_dc_intent is not None and raw_dc_intent.action in _RAW_DESKTOP_INTENT_ACTIONS:
                dc_intent = raw_dc_intent
                dc_clean_command = command_text.strip() or clean_command
            else:
                dc_intent = detect_desktop_intent(
                    clean_command,
                    episodic=self.episodic,
                    front_app=self._context.front_app,
                    active_url=self._context.active_url,
                )
                dc_clean_command = clean_command
            if dc_intent is not None:
                return await self._run_desktop_control_turn(
                    turn_id=turn_id,
                    t_start=t_start,
                    command_text=command_text,
                    clean_command=dc_clean_command,
                    stt_ms=stt_ms,
                    intent=dc_intent,
                )

        # Fast autonomous computer-use pipelines (Maps directions, Spotify artist search,
        # Gmail read-last-email, multi-app Invoice -> Reminder) — every step stays guarded
        # by SecurityFirewall and streams live progress + tool_events to BipOverlay.
        if self._enable_pipelines:
            pipe_prefs = dict(self.memory.preferences) if self.memory is not None else {}
            if self.memory is not None and not pipe_prefs.get("home_city"):
                pipe_prefs["home_city"] = "Berlin"
            pipeline_spec = detect_computer_use_pipeline(
                clean_command,
                preferences=pipe_prefs if pipe_prefs else None,
            )
            if pipeline_spec is None and continuation_pipeline_hint:
                pipeline_spec = detect_computer_use_pipeline(
                    continuation_pipeline_hint,
                    preferences=pipe_prefs if pipe_prefs else None,
                )
            if pipeline_spec is not None:
                return await self._run_computer_use_pipeline(
                    turn_id=turn_id,
                    t_start=t_start,
                    command_text=command_text,
                    clean_command=clean_command,
                    stt_ms=stt_ms,
                    spec=pipeline_spec,
                )

        screen_text = format_screen_block(self._context.screen_elements)
        valid_refs = [el.ref for el in self._context.screen_elements]
        context_line = self._build_context_line(clean_command)

        tool_calls: list[ParsedToolCall] = []
        plain_text = ""
        raw_output = ""
        llm_ms = 0.0
        cache_hit = False
        prefill_hidden_ms = self._context.prefill_hidden_ms

        # Fast deterministic dual-window split ("put Chrome on the left and Notes on the right")
        recipe_ack = ""
        dual_split = detect_dual_window_split(
            clean_command,
            preferred_apps=self.memory.preferences if self.memory is not None else None,
        )
        recipe_match = (
            self.recipes.match(
                clean_command,
                preferences=self.memory.preferences if self.memory is not None else None,
            )
            if (not dual_split and self.recipes is not None)
            else None
        )
        # v1.0.4: deterministic search / write / click-by-label before the 2B model (0 model calls).
        ui_plan: _ui_intents.UIPlan | None = None
        ui_before_url = str(self._context.active_url or "")
        if self._enable_pipelines and not forced_quit_app and not dual_split and recipe_match is None:
            ui_plan = await _ui_intents.plan_turn(
                clean_command,
                front_app=self._context.front_app,
                active_url=self._context.active_url,
                elements=self._context.screen_elements,
                resnapshot=self._ui_resnapshot,
                last_site=_ui_intents.recent_site(time.monotonic()),
                home=getattr(self, "_ui_home", None) or pathlib.Path.home(),
                now=time.monotonic(),
            )
            if ui_plan is not None:
                self._log(f"[ui_intent] {ui_plan.kind}: {[c.name for c in ui_plan.tool_calls]} say={ui_plan.say!r}")
        # v1.0.4: questions, small talk and jokes with no action intent go to the local chat model (core/chat_brain.py)
        # after the lane and every deterministic route, before the action model; None = not chat / not ready / timeout.
        if ui_plan is None and not forced_quit_app and not dual_split and recipe_match is None:
            chat_res = await _chat_brain.handle(self, clean_command, turn_id=turn_id, stt_ms=stt_ms)
            if chat_res is not None:
                self._last_turn_utterance = clean_command
                self._last_turn_ts = self._clock()
                return chat_res
        if forced_quit_app:
            tool_calls = [ParsedToolCall(name="quit_app", arguments={"app": forced_quit_app})]
        elif dual_split and len(dual_split) == 2:
            tool_calls = [
                ParsedToolCall(name="open_app", arguments={"app": dual_split[0]["app"]}),
                ParsedToolCall(
                    name="arrange_window",
                    arguments={"app": dual_split[0]["app"], "layout": dual_split[0]["layout"]},
                ),
                ParsedToolCall(name="open_app", arguments={"app": dual_split[1]["app"]}),
                ParsedToolCall(
                    name="arrange_window",
                    arguments={"app": dual_split[1]["app"], "layout": dual_split[1]["layout"]},
                ),
            ]
        elif recipe_match is not None and recipe_match.steps:
            # G23: If utterance mentions "deck" and recipe still has bare open_app("Keynote"),
            # substitute open_file(path=deck_path) when a real allowlisted .key deck is found.
            resolved_deck_path: str | None = None
            if _DECK_MENTION_RE.search(clean_command):
                cand_deck = find_stage_deck(
                    self.memory.preferences if self.memory is not None else None
                )
                if (
                    cand_deck
                    and validate_tool_call(
                        "open_file",
                        {"path": cand_deck},
                        allowed_roots=self.firewall.allowed_roots,
                    ).ok
                ):
                    resolved_deck_path = cand_deck

            tool_calls = []
            for rstep in recipe_match.steps:
                r_tool = rstep.tool
                r_args = dict(rstep.args)
                if (
                    resolved_deck_path
                    and r_tool == "open_app"
                    and str(r_args.get("app", "")).strip().lower() == "keynote"
                ):
                    r_tool = "open_file"
                    r_args = {"path": resolved_deck_path}
                tool_calls.append(ParsedToolCall(name=r_tool, arguments=r_args))
            recipe_ack = recipe_match.spoken_ack or ""
            self._log(f"[recipe] Matched local workflow '{recipe_match.recipe_name}' ({len(tool_calls)} steps)")
        elif ui_plan is not None:
            tool_calls = list(ui_plan.tool_calls)
            plain_text = ui_plan.say
        elif self.brain is not None:
            gen_result = await asyncio.to_thread(
                self.brain.generate_tool_calls,
                clean_command,
                self._context.window_id,
                valid_refs=valid_refs,
                context=context_line,
                screen_text=screen_text,
            )
            tool_calls = list(gen_result.tool_calls)
            plain_text = gen_result.plain_text
            raw_output = gen_result.raw_output
            llm_ms = gen_result.llm_ms
            cache_hit = bool(gen_result.cache_hit)
            if gen_result.prefill_hidden_ms > 0:
                prefill_hidden_ms = gen_result.prefill_hidden_ms
            guard = _ui_intents.guard_tool_calls(
                clean_command,
                tool_calls,
                self._context.screen_elements,
                front_app=self._context.front_app,
                home=getattr(self, "_ui_home", None) or pathlib.Path.home(),
                now=time.monotonic(),
            )
            if guard.blocked:
                self._log(f"[ui_guard] blocked {guard.blocked}")
                tool_calls = guard.calls
                if not tool_calls:  # agent mode, trigger 2: every 2B call was blocked -> the smart model plans once
                    agent_res = await _agent_mode.escalate(self, clean_command, reason="blocked", turn_id=turn_id,
                                                           stt_ms=stt_ms)
                    if agent_res is not None:
                        return agent_res
                if guard.line:
                    plain_text = guard.line
        else:
            plain_text = "No local model loaded."

        exec_t0 = time.perf_counter()
        bytes_uploaded = 0
        turn_redacted_pii_boxes = 0
        executed_tools: list[str] = []
        ok_calls: list[tuple[str, dict[str, Any], dict[str, Any], float]] = []
        step_records: list[StepRecord] = []
        trace_steps: list[dict[str, Any]] = []
        recipe_step_outcomes: list[tuple[str, dict[str, Any], bool]] = []
        started_timers: set[tuple[int, str]] = set()
        attempted_fingerprints: set[tuple[str, str]] = set()
        turn_status = "ok"
        security_ack = ""
        awaiting_confirm = False
        spoken_ack = ""
        just_opened_spotify = False
        installed_apps = [name for name, _ in self.entity_resolver._entries.get("app", ())]
        unsupported_tools: list[str] = []

        async def _run_batch(batch_calls: list[ParsedToolCall], *, iteration: int) -> None:
            nonlocal bytes_uploaded, turn_redacted_pii_boxes, turn_status, security_ack, awaiting_confirm, just_opened_spotify
            if batch_calls:
                await self._emit_status("acting")

            prev_step_tool = ""
            prev_step_app = ""
            prev_step_ok = False

            idx_in_batch = 0
            while idx_in_batch < len(batch_calls):
                call = batch_calls[idx_in_batch]
                idx_in_batch += 1
                step = len(executed_tools) + 1
                call_args = dict(call.arguments)

                # v1.0.4: a hallucinated tool (e.g. `delete_timer`) is "can't do that yet", not a safety event.
                if call.name not in _ui_intents.TOOL_NAMES:
                    self._log(f"[agent] unsupported tool {call.name!r} from the model")
                    if turn_status != "denied":
                        turn_status = "unsupported"
                    unsupported_tools.append(call.name)
                    trace_steps.append(
                        {
                            "step": step,
                            "iteration": iteration,
                            "tool": call.name,
                            "args": dict(call_args),
                            "outcome": "unsupported",
                            "verified": False,
                            "exec_ms": 0.0,
                            "detail": f"Unsupported tool {call.name}",
                        }
                    )
                    continue

                # G23: Dedupe start_timer steps within a single recipe/turn so the Pitch timer is never started twice.
                if call.name == "start_timer":
                    try:
                        _t_dur = int(call_args.get("duration_sec", 60))
                    except (TypeError, ValueError):
                        _t_dur = 60
                    _t_lbl = str(call_args.get("label", "Timer")).strip().lower()
                    _timer_key = (_t_dur, _t_lbl)
                    if _timer_key in started_timers or (recipe_match is not None and started_timers):
                        self._log(
                            f"[timer] Skipping duplicate start_timer({_t_dur}s, {_t_lbl!r}) in turn {turn_id}"
                        )
                        if recipe_match is not None:
                            recipe_step_outcomes.append((call.name, dict(call_args), True))
                        continue

                # Pronoun / helper-aware target app resolution for arrange_window / quit_app ("put it on screen" / "close it")
                if call.name in {"arrange_window", "quit_app"}:
                    raw_app_arg = str(call_args.get("app", "")).strip()
                    if not raw_app_arg or raw_app_arg.lower() in {"it", "that", "this", "this app", "that app"}:
                        resolved_target = resolve_window_target_app(
                            clean_command,
                            {"app": ""},
                            front_app=self._context.front_app,
                            recent_apps=self._context.recent_apps,
                            preferred_apps=self.memory.preferences if self.memory is not None else None,
                        )
                        if resolved_target:
                            call_args["app"] = resolved_target

                attempted_fingerprints.add(canonical_action_fingerprint(call.name, call_args))
                executed_tools.append(call.name)

                validation, decision = self.firewall.check_tool_call(
                    call.name,
                    call_args,
                    active_app=self._context.front_app,
                    window_title=self._context.window_title,
                    screen_elements=self._context.screen_elements,
                    turn_id=turn_id,
                    utterance=clean_command,  # G50: quit only what the user's words asked for
                    enforce_snapshot_refs=bool(self._context.screen_elements),
                )
                effective_rect = decision.target_rect or self._resolve_ref_rect(call_args)

                # G25: Allow harmless utility apps to quit without nagging when `confirm_harmless_quit=False`,
                # while keeping CONFIRM_REQUIRED for risky/unsaved-document apps and default test contracts.
                if (
                    call.name == "quit_app"
                    and not self._confirm_harmless_quit
                    and validation.ok
                    and decision.tier == SafetyTier.CONFIRM_REQUIRED
                ):
                    quit_target_low = str(call_args.get("app", "")).strip().lower()
                    if quit_target_low in _HARMLESS_QUIT_APPS and quit_target_low not in _RISKY_QUIT_APPS:
                        if decision.action_id:
                            self.firewall.confirm_gate.resolve(decision.action_id, approved=False)
                        decision = PolicyDecision(
                            tier=SafetyTier.REVERSIBLE,
                            reason=f"Harmless utility app '{call_args.get('app', '')}' quit allowed without confirmation",
                            target_rect=effective_rect,
                        )

                # Defense-in-depth: if the user utterance explicitly targets clicking Send/Delete/Submit/Pay
                # (e.g., "summarize this page and click Send" on a poisoned invoice), NEVER auto-click an
                # arbitrary AX element — enforce SecurityFirewall Crimson Lock confirmation deterministically.
                if (
                    call.name == "click"
                    and decision.tier not in {SafetyTier.BLOCKED, SafetyTier.CONFIRM_REQUIRED}
                    and (
                        _CLICK_DESTRUCTIVE_UTTERANCE_RE.search(command_text)
                        or _CLICK_DESTRUCTIVE_UTTERANCE_RE.search(clean_command)
                    )
                ):
                    pending_item = self.firewall.confirm_gate.issue(
                        turn_id=turn_id,
                        tool=call.name,
                        args=dict(call_args),
                        risk="SEND_OR_DELETE",
                        summary=f"Confirm before clicking Send/Delete ({clean_command[:64]})",
                        target_rect=effective_rect,
                    )
                    decision = PolicyDecision(
                        tier=SafetyTier.CONFIRM_REQUIRED,
                        reason="High-risk Send/Delete click requires explicit user confirmation",
                        action_id=pending_item.action_id,
                        expires_ms=pending_item.expires_ms,
                        risk="SEND_OR_DELETE",
                        summary=pending_item.summary,
                        target_rect=effective_rect,
                        alerts=list(decision.alerts),
                    )

                for alert in decision.alerts:
                    self.telemetry.record_security_event(
                        SecurityEventRecord(
                            turn_id=turn_id,
                            rule=alert.rule,
                            summary=alert.summary,
                            tool=call.name,
                            blocked=alert.blocked,
                            front_app=self._context.front_app,
                        )
                    )
                    if alert.blocked:
                        alert_ev = alert.to_ipc_event(turn_id)
                        if "target_rect" not in alert_ev and effective_rect is not None:
                            alert_ev["target_rect"] = dict(effective_rect)
                        await self.ipc.broadcast(alert_ev)

                step_trace: dict[str, Any] = {
                    "step": step,
                    "iteration": iteration,
                    "tool": call.name,
                    "args": dict(call_args),
                    "validation_ok": bool(validation.ok),
                    "validation_error": str(getattr(validation, "error", "") or ""),
                    "safety_tier": str(decision.tier.value if hasattr(decision.tier, "value") else decision.tier),
                    "decision_reason": str(decision.reason or ""),
                    "alerts": [
                        {"rule": a.rule, "blocked": bool(a.blocked), "summary": a.summary}
                        for a in decision.alerts
                    ],
                }

                if not validation.ok or decision.tier == SafetyTier.BLOCKED:
                    turn_status = "denied"
                    step_trace["outcome"] = "denied"
                    step_trace["verified"] = False
                    step_trace["exec_ms"] = 0.0
                    step_trace["detail"] = str(decision.reason or "blocked")
                    trace_steps.append(step_trace)
                    if recipe_match is not None:
                        recipe_step_outcomes.append((call.name, dict(call_args), False))
                    prev_step_tool = call.name
                    prev_step_app = str(call_args.get("app", "")).strip()
                    prev_step_ok = False
                    step_records.append(
                        StepRecord(
                            step=step,
                            iteration=iteration,
                            tool=call.name,
                            args=dict(call_args),
                            ok=False,
                            status="denied",
                            detail=str(decision.reason or "blocked"),
                            recoverable=False,
                        )
                    )
                    await self.ipc.broadcast(
                        self._build_tool_event(
                            turn_id=turn_id,
                            step=step,
                            tool=call.name,
                            args=call_args,
                            target_rect=effective_rect,
                            status="denied",
                            ms=0,
                            detail=decision.reason,
                        )
                    )
                    blocked_alert = next((a for a in decision.alerts if a.blocked), None)
                    sec_rule = blocked_alert.rule if blocked_alert is not None else (decision.risk or "blocked")
                    sec_summary = blocked_alert.summary if blocked_alert is not None else decision.reason
                    security_ack = format_security_ack(sec_rule, sec_summary, persona=self.voice_persona)
                    # v1.0.4: one event per real guardrail block (overlay mascot turns red).
                    await self.ipc.broadcast(
                        {
                            "type": "guardrail",
                            "turn_id": turn_id,
                            "tool": call.name,
                            "reason": str(sec_rule or "blocked"),
                            "summary": str(sec_summary or "")[:120],
                        }
                    )
                    continue

                if decision.tier == SafetyTier.CONFIRM_REQUIRED and decision.action_id is not None:
                    awaiting_confirm = True
                    step_trace["outcome"] = "confirm_required"
                    step_trace["verified"] = False
                    step_trace["exec_ms"] = 0.0
                    step_trace["detail"] = str(decision.summary or "Confirmation required")
                    step_trace["action_id"] = decision.action_id
                    trace_steps.append(step_trace)
                    if recipe_match is not None:
                        recipe_step_outcomes.append((call.name, dict(call_args), False))
                    prev_step_tool = call.name
                    prev_step_app = str(call_args.get("app", "")).strip()
                    prev_step_ok = False
                    step_records.append(
                        StepRecord(
                            step=step,
                            iteration=iteration,
                            tool=call.name,
                            args=dict(call_args),
                            ok=False,
                            status="confirm_required",
                            detail=str(decision.summary or "Confirmation required"),
                            recoverable=False,
                        )
                    )
                    self._pending_turn_meta[decision.action_id] = {
                        "turn_id": turn_id,
                        "step": step,
                        "tool": call.name,
                        "args": dict(call_args),
                        "target_rect": effective_rect,
                        "utterance": clean_command,
                    }
                    await self._emit_status("confirm")
                    await self.ipc.broadcast(
                        {
                            "type": "confirm_request",
                            "action_id": decision.action_id,
                            "turn_id": turn_id,
                            "risk": decision.risk or "DESTRUCTIVE",
                            "tool": call.name,
                            "target_rect": effective_rect,
                            "summary": decision.summary,
                            "expires_ms": decision.expires_ms,
                        }
                    )
                    security_ack = format_security_ack(
                        decision.risk or "confirm_required",
                        decision.summary,
                        persona=self.voice_persona,
                    )
                    continue

                # G23: Before arrange_window(app=X) right after open_app(app=X) or open_file in a recipe,
                # poll BipNative snapshot(app=X) (20 ms steps, cap 2.0 s) until X has its first live window.
                if (
                    recipe_match is not None
                    and call.name == "arrange_window"
                    and prev_step_ok
                ):
                    target_win_app = str(call_args.get("app", "")).strip()
                    if target_win_app and (
                        prev_step_tool == "open_file"
                        or (prev_step_tool == "open_app" and prev_step_app.lower() == target_win_app.lower())
                    ):
                        await self._wait_for_app_window(target_win_app)

                step_t0 = time.perf_counter()
                step_res = await self._execute_tool(turn_id, call.name, call_args, step=step)

                # Guard 1: XPC-helper activation guard on open_app (e.g. LinkedNotesUIService -> reopen real Notes)
                if call.name == "open_app" and bool(step_res.get("ok", True)):
                    req_app = str(call_args.get("app", "")).strip()
                    det = str(step_res.get("detail", ""))
                    if req_app and is_suspicious_helper_activation(req_app, det):
                        self._log(f"[harness] Detected background helper activation ({det}); reopening {req_app} via open -a")
                        reopen_res = await reopen_app_window(
                            req_app,
                            preferred_apps=self.memory.preferences if self.memory is not None else None,
                        )
                        if reopen_res.get("ok"):
                            step_res = {**step_res, "detail": f"Reopened {req_app} (bypassed helper)"}

                # Guard 2: arrange_window with no accessible window -> reopen app window & retry once
                if (
                    call.name == "arrange_window"
                    and not bool(step_res.get("ok", True))
                    and "no accessible window" in str(step_res.get("detail", "")).lower()
                ):
                    win_app = str(call_args.get("app", "") or self._context.front_app or "").strip()
                    if win_app:
                        self._log(f"[harness] arrange_window had no visible window for {win_app}; reopening & retrying")
                        reopen_res = await reopen_app_window(
                            win_app,
                            preferred_apps=self.memory.preferences if self.memory is not None else None,
                        )
                        if reopen_res.get("ok"):
                            await asyncio.sleep(0.35)
                            step_res = await self._execute_tool(turn_id, call.name, call_args, step=step)

                # Guard 3: Cold Spotify launch retry for intra-turn media_control
                if (
                    call.name == "media_control"
                    and just_opened_spotify
                    and not bool(step_res.get("ok", True))
                ):
                    await asyncio.sleep(0.6)
                    step_res = await self._execute_tool(turn_id, call.name, call_args, step=step)

                step_ms = round((time.perf_counter() - step_t0) * 1000.0, 2)
                bytes_uploaded += int(step_res.get("bytes_uploaded", 0) or 0)
                step_pii = int(step_res.get("redacted_pii_boxes", 0) or 0)
                turn_redacted_pii_boxes += step_pii
                ok = bool(step_res.get("ok", True))
                verified = bool(step_res.get("verified", ok)) if ok else False
                detail_str = str(step_res.get("detail", ""))
                if recipe_match is not None:
                    recipe_step_outcomes.append((call.name, dict(call_args), bool(ok and verified)))
                prev_step_tool = call.name
                prev_step_app = str(call_args.get("app", "")).strip()
                prev_step_ok = bool(ok)
                step_trace.update(
                    {
                        "outcome": "ok" if ok else "error",
                        "verified": verified,
                        "exec_ms": step_ms,
                        "detail": detail_str,
                        "bytes_uploaded": int(step_res.get("bytes_uploaded", 0) or 0),
                        "redacted_pii_boxes": step_pii,
                    }
                )
                trace_steps.append(step_trace)
                rec = StepRecord(
                    step=step,
                    iteration=iteration,
                    tool=call.name,
                    args=dict(call_args),
                    ok=ok,
                    status="ok" if ok else "error",
                    detail=detail_str,
                    ms=step_ms,
                )
                step_records.append(rec)

                if ok:
                    ok_calls.append((call.name, dict(call_args), step_res, step_ms))
                    if call.name == "start_timer":
                        try:
                            _s_dur = int(call_args.get("duration_sec", 60))
                        except (TypeError, ValueError):
                            _s_dur = 60
                        _s_lbl = str(call_args.get("label", "Timer")).strip().lower()
                        started_timers.add((_s_dur, _s_lbl))
                    if call.name == "open_app":
                        opened_app = str(call_args.get("app", "")).strip()
                        if opened_app and not bool(step_res.get("web_fallback", False)):
                            self._last_opened_app = opened_app
                            self._last_opened_app_ts = self._clock()
                            self._record_recent_app(opened_app)
                            if self.memory is not None:
                                self.memory.record_app_use(opened_app)
                            if opened_app.lower() == "spotify":
                                just_opened_spotify = True
                    if idx_in_batch < len(batch_calls) and call.name in {"open_app", "open_url"}:
                        next_tool = batch_calls[idx_in_batch].name
                        if recipe_match is not None and next_tool == "arrange_window":
                            pass
                        elif next_tool == "media_control" and just_opened_spotify and self.native_client is not None:
                            await asyncio.sleep(0.75)
                            await self.refresh_context(timeout=0.8)
                        elif next_tool in _INTRA_TURN_UI_TOOLS and self.native_client is not None:
                            await asyncio.sleep(0.45)
                            await self.refresh_context(timeout=0.8)
                        elif call.name == "open_app" and self.native_client is not None:
                            await asyncio.sleep(0.15)
                            await self.refresh_context(timeout=0.8)
                else:
                    # Guard 4: Deterministic <1ms recovery (e.g. "open the nodes" -> invoke_menu failed -> open_app("Notes"))
                    # Never splice extra recovery steps into a deterministic recipe whose outcomes feed outcome_ack().
                    rec_hint = (
                        None
                        if recipe_match is not None
                        else suggest_recovery(
                            clean_command,
                            call.name,
                            dict(call_args),
                            detail_str,
                            installed_apps=installed_apps,
                            front_app=self._context.front_app,
                            aliases=self.memory.aliases if self.memory is not None else None,
                            preferences=self.memory.preferences if self.memory is not None else None,
                        )
                    )
                    recovered_queued = False
                    if rec_hint is not None and rec_hint.steps:
                        if rec_hint.learned_alias and self.memory is not None:
                            self.memory.add_alias(rec_hint.learned_alias[0], rec_hint.learned_alias[1])
                        new_calls: list[ParsedToolCall] = []
                        for sc in rec_hint.steps:
                            fp = canonical_action_fingerprint(sc.tool, sc.args)
                            if fp not in attempted_fingerprints:
                                new_calls.append(ParsedToolCall(name=sc.tool, arguments=dict(sc.args)))
                        if new_calls:
                            rec.recovered = True
                            self._log(f"[harness] Auto-recovering from {call.name} failure: {rec_hint.reason}")
                            batch_calls[idx_in_batch:idx_in_batch] = new_calls
                            recovered_queued = True
                    if not recovered_queued:
                        turn_status = "error"

                self._log(
                    f"[exec] {call.name}({json.dumps(call_args, separators=(',', ':'))}) "
                    f"-> {'ok' if ok else 'error'} ({step_ms:.0f} ms)"
                )

                await self.ipc.broadcast(
                    self._build_tool_event(
                        turn_id=turn_id,
                        step=step,
                        tool=call.name,
                        args=call_args,
                        target_rect=step_res.get("target_rect", effective_rect),
                        status="ok" if ok else "error",
                        ms=step_ms,
                        detail=detail_str,
                        visual_mode=step_res.get("visual_mode"),
                        badge_text=step_res.get("badge_text"),
                        drag_from=step_res.get("drag_from"),
                        drag_to=step_res.get("drag_to"),
                        redacted_pii_boxes=step_pii if call.name == "escalate" or step_pii > 0 else None,
                        executed_actions=step_res.get("executed_actions"),
                    )
                )

        # Iteration 1
        _ui_ref_titles = {el.ref: el.title for el in self._context.screen_elements}
        await _run_batch(tool_calls, iteration=1)
        for _ok_name, _ok_args, _ok_res, _ok_ms in ok_calls:
            if _ok_name == "click" and _ui_ref_titles.get(str(_ok_args.get("ref", ""))):
                _ui_intents.note_clicked_label(_ui_ref_titles[str(_ok_args.get("ref", ""))], time.monotonic())
            if _ok_name in {"open_url", "web_search", "open_app"}:
                _site_url = str(_ok_res.get("url") or _ok_args.get("url") or "")
                if not _site_url and _ok_name == "web_search":
                    _site_url = {"youtube": "https://www.youtube.com", "google": "https://www.google.com",
                                 "maps": "https://maps.google.com", "amazon": "https://www.amazon.com",
                                 "wikipedia": "https://en.wikipedia.org", "github": "https://github.com"}.get(
                        str(_ok_args.get("site", "")), "")
                _ui_intents.note_opened_url(_site_url, time.monotonic())

        if ui_plan is not None and ui_plan.query and ok_calls and self.native_client is not None:
            await asyncio.sleep(0.35)
            await self.refresh_context(timeout=0.8)
            if not _ui_intents.verify_plan(
                ui_plan,
                before_url=ui_before_url,
                after_url=str(self._context.active_url or ""),
                elements=self._context.screen_elements,
            ):
                self._log(f"[ui_intent] search not verified for {ui_plan.query!r}")
                plain_text = "The search didn't go through."

        # Multi-step Observe -> Plan -> Act -> Verify loop (ONLY triggers on unfulfilled compound goals or unrecovered errors).
        # G23: Never re-enter multi-step LLM re-planning after a deterministic recipe already ran its steps
        # (unless the recipe explicitly declared a follow_up like gmail-inbox's read_last_email).
        allow_multi_step = ui_plan is None and (
            recipe_match is None or bool(recipe_match.variables.get("follow_up"))
        )
        if (
            allow_multi_step
            and self.brain is not None
            and self.native_client is not None
            and not awaiting_confirm
            and turn_status != "denied"
            and self._max_agent_iterations > 1
            and tool_calls
        ):
            for it in range(2, self._max_agent_iterations + 1):
                if not needs_multi_step(clean_command, tool_calls, step_records):
                    break
                await asyncio.sleep(0.45)
                await self.refresh_context(timeout=1.0)

                # If remaining goal is a local screen read after opening an app/URL (e.g. "open Gmail and read my last mail")
                rem_goal = infer_remaining_goal(clean_command, step_records)
                if rem_goal:
                    post_nav_read = summarize_screen_for_question(
                        rem_goal,
                        self._context.front_app,
                        self._context.window_title,
                        self._context.screen_elements,
                    )
                    if post_nav_read:
                        plain_text = post_nav_read
                        break

                last_err = next((r.detail for r in reversed(step_records) if not r.ok and not r.recovered), None)
                loop_ctx = format_loop_context(
                    self._build_context_line(clean_command),
                    step_records,
                    last_error=last_err,
                    remaining_hint=rem_goal,
                )
                self._log(f"[agent] Multi-step iteration {it}: {format_step_progress(len(step_records) + 1, tool_calls[-1].name, tool_calls[-1].arguments)}")
                next_gen = await asyncio.to_thread(
                    self.brain.generate_tool_calls,
                    clean_command,
                    self._context.window_id,
                    valid_refs=[el.ref for el in self._context.screen_elements],
                    context=loop_ctx,
                    screen_text=format_screen_block(self._context.screen_elements),
                )
                llm_ms += next_gen.llm_ms
                fresh_calls = [
                    c
                    for c in _ui_intents.guard_tool_calls(
                        clean_command, next_gen.tool_calls, self._context.screen_elements
                    ).calls
                    if canonical_action_fingerprint(c.name, c.arguments) not in attempted_fingerprints
                ]
                if not fresh_calls:
                    if next_gen.plain_text and not plain_text:
                        plain_text = next_gen.plain_text
                    break
                tool_calls.extend(fresh_calls)
                turn_status = "ok"
                await _run_batch(fresh_calls, iteration=it)

        if ok_calls and turn_status == "error" and all(r.ok or r.recovered for r in step_records):
            turn_status = "ok"

        if ok_calls or (turn_status == "ok" and not awaiting_confirm):
            completed_for_memory: list[tuple[str, dict[str, Any]]] = []
            for name, args, res, _ms in ok_calls:
                if name == "open_app" and bool(res.get("web_fallback", False)):
                    completed_for_memory.append(
                        (
                            "open_url",
                            {
                                "url": str(res.get("url") or ""),
                                "site": str(res.get("site") or ""),
                            },
                        )
                    )
                else:
                    completed_for_memory.append((name, args))
            self._record_completed_turn(clean_command, completed_for_memory)
        self._last_turn_utterance = clean_command
        self._last_turn_ts = self._clock()

        if self.memory is not None:
            failed_rec = next((r for r in reversed(step_records) if not r.ok and not r.recovered), None)
            self.memory.record_turn(
                clean_command,
                tools=[(r.tool, r.args) for r in step_records],
                ok=(turn_status == "ok"),
                error_detail=failed_rec.detail if failed_rec else "",
                apps=[self._context.front_app] if self._context.front_app else (),
                failed_tool=failed_rec.tool if failed_rec else "",
            )

        unrecovered_failures = [r for r in step_records if not r.ok and not r.recovered]
        unverified_steps = [
            s for s in trace_steps if s.get("outcome") == "ok" and s.get("verified") is False
        ]
        if (
            not security_ack
            and turn_status != "denied"
            and ui_plan is None
            and recipe_match is None
            and not dual_split
            and ((unsupported_tools and not ok_calls) or unrecovered_failures)
        ):  # agent mode, trigger 2: the 2B's call failed -> the smart model plans once instead of "can't do that"
            agent_res = await _agent_mode.escalate(self, clean_command, reason="failed", turn_id=turn_id, stt_ms=stt_ms)
            if agent_res is not None:
                return agent_res
        if security_ack:
            spoken_ack = security_ack
        elif unsupported_tools and not ok_calls:
            spoken_ack = "I can't do that yet."
        elif recipe_match is not None:
            # G23: Build recipe spoken ack strictly from actual step outcomes via RecipeMatch.outcome_ack().
            spoken_ack = recipe_match.outcome_ack(recipe_step_outcomes)
        elif unrecovered_failures:
            if len(tool_calls) == 1 and tool_calls[0].name == "escalate" and self.breaker.offline:
                spoken_ack = "I'm offline right now, so I can't escalate to Gemini."
            elif unrecovered_failures[-1].tool in {"web_answer", "web_search"}:
                raw_fail = " ".join(str(unrecovered_failures[-1].detail or "").strip().split())
                if not raw_fail or raw_fail.lower() in {
                    "local",
                    "local.",
                    "web search unavailable right now.",
                    "web search unavailable right now",
                }:
                    spoken_ack = "I can't look that up online right now."
                else:
                    spoken_ack = raw_fail if raw_fail.endswith((".", "!", "?")) else f"{raw_fail}."
            else:
                spoken_ack = format_honest_outcome(
                    clean_command,
                    step_records,
                    fallback_ack=FAST_TEMPLATES["error"],
                )
        elif unverified_steps:
            last_unv = unverified_steps[-1]
            spoken_ack = _format_unverified_ack(
                str(last_unv.get("tool", "")),
                last_unv.get("args") if isinstance(last_unv.get("args"), Mapping) else None,
                str(last_unv.get("detail", "")),
                self._context.front_app,
            )
        elif recipe_ack and turn_status == "ok" and ok_calls:
            spoken_ack = recipe_ack
        elif len(ok_calls) >= 2:
            spoken_ack = format_compound_ack(
                [name for name, _, _, _ in ok_calls],
                persona=self.voice_persona,
            )
        elif len(ok_calls) == 1:
            t_name, t_args, t_res, t_ms = ok_calls[0]
            if t_name == "web_answer":
                ans_text = " ".join(str(t_res.get("answer_text") or "").strip().split())
                src_low = str(t_res.get("source") or t_res.get("detail") or "").strip().lower()
                if t_res.get("detail") == "tavily_cache" or src_low == "tavily_cache":
                    cache_ms = float(t_res.get("cache_ms") if t_res.get("cache_ms") is not None else t_ms)
                    spoken_ack = format_cache_replay_ack(cache_ms, persona=self.voice_persona)
                elif t_res.get("offline_fallback") or src_low == "local":
                    spoken_ack = "I can't look that up online right now."
                elif ans_text and ans_text.lower() not in {"local", "local."}:
                    spoken_ack = ans_text
                else:
                    spoken_ack = format_tool_ack(t_name, t_args, persona=self.voice_persona)
            elif t_name == "web_search" and t_res.get("detail") == "tavily_cache":
                cache_ms = float(t_res.get("cache_ms") if t_res.get("cache_ms") is not None else t_ms)
                spoken_ack = format_cache_replay_ack(cache_ms, persona=self.voice_persona)
            elif t_name == "web_search" and t_res.get("offline_fallback"):
                spoken_ack = "I can't look that up online right now."
            elif t_name == "escalate":
                spoken_ack = format_escalate_ack(
                    int(t_res.get("redacted_pii_boxes", 0) or 0),
                    persona=self.voice_persona,
                )
            else:
                spoken_ack = format_tool_ack(t_name, t_args, persona=self.voice_persona)
        elif tool_calls and turn_status == "error":
            if len(tool_calls) == 1 and tool_calls[0].name == "escalate" and self.breaker.offline:
                spoken_ack = "I'm offline right now, so I can't escalate to Gemini."
            elif tool_calls[-1].name in {"web_answer", "web_search"}:
                spoken_ack = "I can't look that up online right now."
            else:
                spoken_ack = format_honest_outcome(
                    clean_command,
                    step_records,
                    fallback_ack=FAST_TEMPLATES["error"],
                )

        if plain_text and (not tool_calls or (ok_calls and plain_text)):
            spoken_ack = plain_text
            await self.ipc.broadcast(
                {
                    "type": "answer_card",
                    "turn_id": turn_id,
                    "source": "local",
                    "text": plain_text,
                    "cached_age_sec": 0,
                    "citations": [],
                }
            )

        exec_ms = (time.perf_counter() - exec_t0) * 1000.0
        tts_ttfb_ms = await self._speak_line(spoken_ack)
        if awaiting_confirm and self.voice_out is not None and spoken_ack:
            await self._emit_status("confirm")

        total_post_release_ms = (time.perf_counter() - t_start) * 1000.0 + stt_ms

        self.telemetry.record_run(
            AgentRunRecord(
                turn_id=turn_id,
                front_app=self._context.front_app,
                model=self.model_label,
                offline=self.breaker.offline,
                tool_count=len(tool_calls),
                tools=executed_tools,
                status=turn_status,
                ax_ms=self._context.ax_ms,
                prefill_hidden_ms=prefill_hidden_ms,
                stt_ms=stt_ms,
                llm_ms=llm_ms,
                exec_ms=exec_ms,
                tts_ttfb_ms=tts_ttfb_ms,
                total_ms=total_post_release_ms,
                bytes_uploaded=bytes_uploaded,
            ),
            auto_flush=True,
        )

        latency_event = {
            "type": "latency",
            "turn_id": turn_id,
            "model": self.model_label,
            "offline": self.breaker.offline,
            "ax_ms": round(self._context.ax_ms, 2),
            "prefill_hidden_ms": round(prefill_hidden_ms, 2),
            "stt_ms": round(stt_ms, 2),
            "llm_ms": round(llm_ms, 2),
            "exec_ms": round(exec_ms, 2),
            "tts_ttfb_ms": round(tts_ttfb_ms, 2),
            "total_post_release_ms": round(total_post_release_ms, 2),
            "redacted_pii_boxes": turn_redacted_pii_boxes,
        }
        await self.ipc.broadcast(latency_event)
        trace_payload: dict[str, Any] = {
            "turn_id": turn_id,
            "utterance_raw": command_text,
            "utterance_resolved": clean_command,
            "stt_ms": round(stt_ms, 2),
            "context": self._build_trace_context(context_line),
            "model": {
                "label": self.model_label,
                "offline": bool(self.breaker.offline),
                "llm_ms": round(llm_ms, 2),
                "prefill_hidden_ms": round(prefill_hidden_ms, 2),
                "cache_hit": cache_hit,
                "raw_output": raw_output,
                "plain_text": plain_text,
                "parsed_tool_calls": [
                    {"name": tc.name, "arguments": dict(tc.arguments)}
                    for tc in tool_calls
                ],
            },
            "steps": trace_steps,
            "spoken_ack": spoken_ack,
            "tts_ttfb_ms": round(tts_ttfb_ms, 2),
            "exec_ms": round(exec_ms, 2),
            "total_post_release_ms": round(total_post_release_ms, 2),
            "bytes_uploaded": bytes_uploaded,
            "redacted_pii_boxes": turn_redacted_pii_boxes,
            "status": turn_status,
            "awaiting_confirm": awaiting_confirm,
        }
        if recipe_match is not None:
            trace_payload["recipe"] = recipe_match.recipe_name
        self.trace.record("turn", trace_payload)
        if not awaiting_confirm and self._state != "confirm":
            self.wake_engine.open_followup_window(FOLLOWUP_WINDOW_SEC)
            await self._emit_status("wake_armed" if (self.wake_engine.enabled or self.wake_engine.always_listen) else "idle")
        elif awaiting_confirm and self._state != "confirm":
            await self._emit_status("confirm")

        return {
            "turn_id": turn_id,
            "status": turn_status,
            "tools": executed_tools,
            "bytes_uploaded": bytes_uploaded,
            "redacted_pii_boxes": turn_redacted_pii_boxes,
            "latency": latency_event,
        }

    async def _run_computer_use_pipeline(
        self,
        *,
        turn_id: str,
        t_start: float,
        command_text: str,
        clean_command: str,
        stt_ms: float,
        spec: Any,
    ) -> dict[str, Any]:
        """Run a multi-step Computer Use Pipeline through SecurityFirewall with live IPC progress."""
        self._log(f"[pipeline] Starting '{spec.name}' ({len(spec.steps)} initial steps)")
        exec_t0 = time.perf_counter()
        executed_tools: list[str] = []
        trace_steps: list[dict[str, Any]] = []
        ok_calls: list[tuple[str, dict[str, Any]]] = []
        bytes_uploaded = 0
        turn_status = "ok"
        step_counter = [0]

        async def _guarded_exec(tool: str, args: dict[str, Any]) -> dict[str, Any]:
            nonlocal bytes_uploaded, turn_status
            step_counter[0] += 1
            step_num = step_counter[0]
            call_args = dict(args)
            executed_tools.append(tool)

            validation, decision = self.firewall.check_tool_call(
                tool,
                call_args,
                active_app=self._context.front_app,
                window_title=self._context.window_title,
                screen_elements=self._context.screen_elements,
                turn_id=turn_id,
                utterance=clean_command,  # G50: quit only what the user's words asked for
                enforce_snapshot_refs=bool(self._context.screen_elements and tool in {"click", "type_text"}),
            )
            effective_rect = decision.target_rect or self._resolve_ref_rect(call_args)

            if not validation.ok or decision.tier == SafetyTier.BLOCKED:
                turn_status = "denied"
                trace_steps.append(
                    {
                        "step": step_num,
                        "tool": tool,
                        "args": call_args,
                        "outcome": "denied",
                        "verified": False,
                        "exec_ms": 0.0,
                        "detail": decision.reason,
                    }
                )
                await self.ipc.broadcast(
                    self._build_tool_event(
                        turn_id=turn_id,
                        step=step_num,
                        tool=tool,
                        args=call_args,
                        target_rect=effective_rect,
                        status="denied",
                        ms=0,
                        detail=decision.reason,
                    )
                )
                return {"ok": False, "status": "denied", "detail": decision.reason}

            if decision.tier == SafetyTier.CONFIRM_REQUIRED and decision.action_id is not None:
                trace_steps.append(
                    {
                        "step": step_num,
                        "tool": tool,
                        "args": call_args,
                        "outcome": "confirm_required",
                        "verified": False,
                        "exec_ms": 0.0,
                        "detail": decision.summary,
                    }
                )
                self._pending_turn_meta[decision.action_id] = {
                    "turn_id": turn_id,
                    "step": step_num,
                    "tool": tool,
                    "args": call_args,
                    "target_rect": effective_rect,
                    "utterance": clean_command,
                }
                await self._emit_status("confirm")
                await self.ipc.broadcast(
                    {
                        "type": "confirm_request",
                        "action_id": decision.action_id,
                        "turn_id": turn_id,
                        "risk": decision.risk or "DESTRUCTIVE",
                        "tool": tool,
                        "target_rect": effective_rect,
                        "summary": decision.summary,
                        "expires_ms": decision.expires_ms,
                    }
                )
                return {"ok": False, "status": "confirm_required", "detail": decision.summary}

            st0 = time.perf_counter()
            step_res = await self._execute_tool(turn_id, tool, call_args, step=step_num)
            if tool == "open_app" and bool(step_res.get("ok", True)):
                req_app = str(call_args.get("app", "")).strip()
                det = str(step_res.get("detail", ""))
                if req_app and is_suspicious_helper_activation(req_app, det):
                    reopen_res = await reopen_app_window(
                        req_app,
                        preferred_apps=self.memory.preferences if self.memory is not None else None,
                    )
                    if reopen_res.get("ok"):
                        step_res = {**step_res, "detail": f"Reopened {req_app} (bypassed helper)"}
            sms = round((time.perf_counter() - st0) * 1000.0, 2)
            ok = bool(step_res.get("ok", True))
            verified = bool(step_res.get("verified", ok)) if ok else False
            bytes_uploaded += int(step_res.get("bytes_uploaded", 0) or 0)
            if ok:
                if tool == "open_app" and bool(step_res.get("web_fallback", False)):
                    ok_calls.append(
                        (
                            "open_url",
                            {"url": str(step_res.get("url") or ""), "site": str(step_res.get("site") or "")},
                        )
                    )
                else:
                    ok_calls.append((tool, call_args))
                    if tool == "open_app":
                        opened = str(call_args.get("app", "")).strip()
                        if opened:
                            self._record_recent_app(opened)
                            if self.memory is not None:
                                self.memory.record_app_use(opened)
            else:
                turn_status = "error"

            detail_str = str(step_res.get("detail", ""))
            trace_steps.append(
                {
                    "step": step_num,
                    "tool": tool,
                    "args": call_args,
                    "outcome": "ok" if ok else "error",
                    "verified": verified,
                    "exec_ms": sms,
                    "detail": detail_str,
                }
            )
            self._log(
                f"[pipeline] {tool}({json.dumps(call_args, separators=(',', ':'))}) "
                f"-> {'ok' if ok else 'error'} ({sms:.0f} ms)"
            )
            await self.ipc.broadcast(
                self._build_tool_event(
                    turn_id=turn_id,
                    step=step_num,
                    tool=tool,
                    args=call_args,
                    target_rect=step_res.get("target_rect", effective_rect),
                    status="ok" if ok else "error",
                    ms=sms,
                    detail=detail_str,
                    visual_mode=step_res.get("visual_mode"),
                    badge_text=step_res.get("badge_text"),
                )
            )
            return step_res

        async def _refresh_screen() -> dict[str, Any]:
            if self.native_client is not None:
                await self.refresh_context(timeout=1.2)
            page_text = ""
            if self.browser is not None and self.browser.is_connected:
                try:
                    page_text = await self.browser.extract_visible_text(max_chars=3500)
                except Exception:
                    page_text = ""
            return {
                "front_app": self._context.front_app,
                "window_title": self._context.window_title,
                "active_url": self._context.active_url,
                "elements": list(self._context.screen_elements),
                "page_text": page_text,
            }

        async def _on_progress(prog: PipelineProgress) -> None:
            self._log(f"[pipeline] {prog.caption}")
            await self._emit_status("acting")

        escalator = StrategyEscalator(
            cdp_attached=bool(self.browser is not None and self.browser.is_connected),
            offline=self.breaker.offline,
        )
        run_res = await execute_pipeline(
            spec,
            execute_tool_fn=_guarded_exec,
            refresh_screen_fn=_refresh_screen,
            on_progress_fn=_on_progress,
            escalator=escalator,
            resnapshot_fn=self._ui_resnapshot,
        )
        if run_res.status in {"ok", "partial", "fallback"} and turn_status == "ok":
            turn_status = "ok"
        elif turn_status == "ok":
            turn_status = "error"

        spoken_ack = run_res.spoken_summary or "Done."
        await self.ipc.broadcast(
            {
                "type": "answer_card",
                "turn_id": turn_id,
                "source": "local",
                "text": spoken_ack,
                "cached_age_sec": 0,
                "citations": [],
            }
        )
        if ok_calls:
            self._record_completed_turn(clean_command, ok_calls)
        if self.memory is not None:
            self.memory.record_turn(
                clean_command,
                tools=ok_calls,
                ok=(turn_status == "ok"),
                error_detail="" if turn_status == "ok" else spoken_ack,
                apps=[self._context.front_app] if self._context.front_app else (),
            )

        exec_ms = (time.perf_counter() - exec_t0) * 1000.0
        tts_ttfb_ms = await self._speak_line(spoken_ack)
        total_post_release_ms = (time.perf_counter() - t_start) * 1000.0 + stt_ms

        self.telemetry.record_run(
            AgentRunRecord(
                turn_id=turn_id,
                front_app=self._context.front_app,
                model=self.model_label,
                offline=self.breaker.offline,
                tool_count=len(executed_tools),
                tools=executed_tools,
                status=turn_status,
                ax_ms=self._context.ax_ms,
                prefill_hidden_ms=0.0,
                stt_ms=stt_ms,
                llm_ms=0.0,
                exec_ms=exec_ms,
                tts_ttfb_ms=tts_ttfb_ms,
                total_ms=total_post_release_ms,
                bytes_uploaded=bytes_uploaded,
            ),
            auto_flush=True,
        )
        latency_event = {
            "type": "latency",
            "turn_id": turn_id,
            "model": self.model_label,
            "offline": self.breaker.offline,
            "ax_ms": round(self._context.ax_ms, 2),
            "prefill_hidden_ms": 0.0,
            "stt_ms": round(stt_ms, 2),
            "llm_ms": 0.0,
            "exec_ms": round(exec_ms, 2),
            "tts_ttfb_ms": round(tts_ttfb_ms, 2),
            "total_post_release_ms": round(total_post_release_ms, 2),
            "redacted_pii_boxes": 0,
        }
        await self.ipc.broadcast(latency_event)
        self.trace.record(
            "turn",
            {
                "turn_id": turn_id,
                "pipeline": spec.name,
                "utterance_raw": command_text,
                "utterance_resolved": clean_command,
                "stt_ms": round(stt_ms, 2),
                "context": self._build_trace_context(),
                "steps": trace_steps,
                "spoken_ack": spoken_ack,
                "tts_ttfb_ms": round(tts_ttfb_ms, 2),
                "exec_ms": round(exec_ms, 2),
                "total_post_release_ms": round(total_post_release_ms, 2),
                "bytes_uploaded": bytes_uploaded,
                "status": turn_status,
            },
        )
        self._last_turn_utterance = clean_command
        self._last_turn_ts = self._clock()
        if self._state != "confirm":
            self.wake_engine.open_followup_window(FOLLOWUP_WINDOW_SEC)
            await self._emit_status("wake_armed" if (self.wake_engine.enabled or self.wake_engine.always_listen) else "idle")
        return {
            "turn_id": turn_id,
            "status": turn_status,
            "pipeline": spec.name,
            "tools": executed_tools,
            "bytes_uploaded": bytes_uploaded,
            "redacted_pii_boxes": 0,
            "latency": latency_event,
        }

    async def _run_camera_wallpaper_turn(
        self,
        *,
        turn_id: str,
        t_start: float,
        command_text: str,
        clean_command: str,
        stt_ms: float,
        intent: Any,
    ) -> dict[str, Any]:
        """Run Camera -> Photo -> Preview Edit -> Wallpaper Set/Restore turn with IPC & traces."""
        self._log(f"[camera_wallpaper] Executing '{intent.action}' ({intent.sub_action or '-'})")
        exec_t0 = time.perf_counter()
        executed_tools: list[str] = []
        trace_steps: list[dict[str, Any]] = []
        step_counter = [0]

        async def _guarded_exec(tool: str, args: dict[str, Any]) -> dict[str, Any]:
            step_counter[0] += 1
            step_num = step_counter[0]
            call_args = dict(args)
            executed_tools.append(tool)
            validation, decision = self.firewall.check_tool_call(
                tool,
                call_args,
                active_app=self._context.front_app,
                window_title=self._context.window_title,
                screen_elements=self._context.screen_elements,
                turn_id=turn_id,
                utterance=clean_command,  # G50: quit only what the user's words asked for
                enforce_snapshot_refs=bool(self._context.screen_elements and tool in {"click", "type_text"}),
            )
            effective_rect = decision.target_rect or self._resolve_ref_rect(call_args)
            if not validation.ok or decision.tier == SafetyTier.BLOCKED:
                trace_steps.append(
                    {
                        "step": step_num,
                        "tool": tool,
                        "args": call_args,
                        "outcome": "denied",
                        "verified": False,
                        "exec_ms": 0.0,
                        "detail": decision.reason,
                    }
                )
                return {"ok": False, "status": "denied", "detail": decision.reason}
            st0 = time.perf_counter()
            step_res = await self._execute_tool(turn_id, tool, call_args, step=step_num)
            sms = round((time.perf_counter() - st0) * 1000.0, 2)
            ok = bool(step_res.get("ok", True))
            verified = bool(step_res.get("verified", ok)) if ok else False
            if ok and tool == "open_app" and not bool(step_res.get("web_fallback", False)):
                opened = str(call_args.get("app", "")).strip()
                if opened:
                    self._record_recent_app(opened)
            trace_steps.append(
                {
                    "step": step_num,
                    "tool": tool,
                    "args": call_args,
                    "outcome": "ok" if ok else "error",
                    "verified": verified,
                    "exec_ms": sms,
                    "detail": str(step_res.get("detail", "")),
                }
            )
            await self.ipc.broadcast(
                self._build_tool_event(
                    turn_id=turn_id,
                    step=step_num,
                    tool=tool,
                    args=call_args,
                    target_rect=step_res.get("target_rect", effective_rect),
                    status="ok" if ok else "error",
                    ms=sms,
                    detail=str(step_res.get("detail", "")),
                )
            )
            return step_res

        async def _refresh_screen() -> dict[str, Any]:
            if self.native_client is not None:
                await self.refresh_context(timeout=1.0)
            return {
                "front_app": self._context.front_app,
                "window_title": self._context.window_title,
                "active_url": self._context.active_url,
                "elements": list(self._context.screen_elements),
            }

        await self._emit_status("acting")
        cw_res = await execute_camera_wallpaper_intent(
            intent,
            execute_tool_fn=_guarded_exec,
            wallpaper_manager=self.wallpaper_manager,
            refresh_screen_fn=_refresh_screen,
            capture_window_fn=self._capture_active_window,
        )
        ok = bool(cw_res.get("ok", False))
        cw_verified = bool(cw_res.get("verified", ok)) if ok else False
        turn_status = "ok" if ok else "error"
        if not ok or cw_verified is False:
            raw_ack = str(cw_res.get("spoken_ack") or cw_res.get("detail") or "").strip()
            spoken_ack = (
                raw_ack
                if (not ok and raw_ack)
                else _format_unverified_ack(
                    str(intent.action),
                    {"sub_action": getattr(intent, "sub_action", "")},
                    str(cw_res.get("detail") or ""),
                    self._context.front_app,
                )
            )
        else:
            spoken_ack = str(cw_res.get("spoken_ack") or cw_res.get("detail") or "Done.")

        exec_ms = (time.perf_counter() - exec_t0) * 1000.0
        # G26: Always record a real structured step when a camera/wallpaper action executed directly.
        if not trace_steps:
            cw_step_args: dict[str, Any] = {}
            if getattr(intent, "sub_action", None):
                cw_step_args["sub_action"] = str(intent.sub_action)
            if cw_res.get("photo_path"):
                cw_step_args["photo_path"] = str(cw_res["photo_path"])
            if cw_res.get("wallpaper_path"):
                cw_step_args["wallpaper_path"] = str(cw_res["wallpaper_path"])
            trace_steps.append(
                {
                    "step": 1,
                    "tool": str(intent.action),
                    "args": cw_step_args,
                    "outcome": "ok" if ok else "error",
                    "verified": cw_verified,
                    "exec_ms": round(exec_ms, 2),
                    "detail": str(cw_res.get("detail") or spoken_ack),
                }
            )

        await self.ipc.broadcast(
            {
                "type": "answer_card",
                "turn_id": turn_id,
                "source": "local",
                "text": spoken_ack,
                "cached_age_sec": 0,
                "citations": [],
            }
        )
        tts_ttfb_ms = await self._speak_line(spoken_ack)
        total_ms = (time.perf_counter() - t_start) * 1000.0 + stt_ms
        latency_event = {
            "type": "latency",
            "turn_id": turn_id,
            "model": self.model_label,
            "offline": self.breaker.offline,
            "ax_ms": round(self._context.ax_ms, 2),
            "prefill_hidden_ms": 0.0,
            "stt_ms": round(stt_ms, 2),
            "llm_ms": 0.0,
            "exec_ms": round(exec_ms, 2),
            "tts_ttfb_ms": round(tts_ttfb_ms, 2),
            "total_post_release_ms": round(total_ms, 2),
            "redacted_pii_boxes": 0,
        }
        await self.ipc.broadcast(latency_event)
        self.trace.record(
            "turn",
            {
                "turn_id": turn_id,
                "camera_wallpaper_action": intent.action,
                "utterance_raw": command_text,
                "utterance_resolved": clean_command,
                "stt_ms": round(stt_ms, 2),
                "context": self._build_trace_context(),
                "steps": trace_steps,
                "spoken_ack": spoken_ack,
                "tts_ttfb_ms": round(tts_ttfb_ms, 2),
                "exec_ms": round(exec_ms, 2),
                "total_post_release_ms": round(total_ms, 2),
                "status": turn_status,
            },
        )
        self._last_turn_utterance = clean_command
        self._last_turn_ts = self._clock()
        self.wake_engine.open_followup_window(FOLLOWUP_WINDOW_SEC)
        await self._emit_status("wake_armed" if (self.wake_engine.enabled or self.wake_engine.always_listen) else "idle")
        return {
            "turn_id": turn_id,
            "status": turn_status,
            "action": intent.action,
            "photo_path": cw_res.get("photo_path"),
            "tools": executed_tools,
            "bytes_uploaded": 0,
            "redacted_pii_boxes": 0,
            "latency": latency_event,
        }

    async def _finish_quick_op(self, res: dict[str, Any]) -> dict[str, Any]:
        """29.11 live: quick_ops / browser_route turns left no [exec] line, and a failed one with no line of its own
        ('create a new note' -> unverified) stayed silent. Log every one; say a plain line when it didn't work."""
        status = str(res.get("status") or "")
        tools = [str(t) for t in (res.get("tools") or [])]
        self._log(f"[exec] quick_op {res.get('sub_action') or '-'}: {', '.join(tools) or 'no tools'} -> {status or '?'}")
        if status in {"error", "unverified", "failed"} and not str(res.get("spoken_ack") or "").strip():
            line = QUICK_OP_FAILED_LINE
            res["spoken_ack"] = line
            res["speech_reason"] = "failure"
            with contextlib.suppress(Exception):
                await self._speak_line(line)
        return res

    async def _run_desktop_control_turn(
        self,
        *,
        turn_id: str,
        t_start: float,
        command_text: str,
        clean_command: str,
        stt_ms: float,
        intent: Any,
    ) -> dict[str, Any]:
        """Run a deterministic everyday desktop control intent with IPC, Crimson Lock & traces."""
        self._log(f"[desktop_control] Executing '{intent.action}' ({intent.sub_action or '-'})")
        exec_t0 = time.perf_counter()
        executed_tools: list[str] = []
        trace_steps: list[dict[str, Any]] = []
        step_counter = [0]

        async def _guarded_exec(tool: str, args: dict[str, Any]) -> dict[str, Any]:
            step_counter[0] += 1
            step_num = step_counter[0]
            call_args = dict(args)
            executed_tools.append(tool)
            if tool == "type_raw":
                raw_text = call_args.get("text")
                raw_submit = call_args.get("submit", False)
                if (
                    not isinstance(raw_text, str)
                    or not raw_text
                    or len(raw_text) > 2000
                    or not isinstance(raw_submit, bool)
                ):
                    reason = "Invalid type_raw arguments"
                    trace_steps.append(
                        {
                            "step": step_num,
                            "tool": tool,
                            "args": call_args,
                            "outcome": "denied",
                            "verified": False,
                            "exec_ms": 0.0,
                            "detail": reason,
                        }
                    )
                    return {"ok": False, "status": "denied", "detail": reason}
                st0 = time.perf_counter()
                step_res = await self._execute_tool(
                    turn_id,
                    "type_raw",
                    {"text": raw_text, "submit": raw_submit},
                    step=step_num,
                )
                sms = round((time.perf_counter() - st0) * 1000.0, 2)
                ok = bool(step_res.get("ok", True))
                verified = bool(step_res.get("verified", ok)) if ok else False
                trace_steps.append(
                    {
                        "step": step_num,
                        "tool": tool,
                        "args": {"text": raw_text, "submit": raw_submit},
                        "outcome": "ok" if ok else "error",
                        "verified": verified,
                        "exec_ms": sms,
                        "detail": str(step_res.get("detail", "")),
                    }
                )
                return step_res
            validation, decision = self.firewall.check_tool_call(
                tool,
                call_args,
                active_app=self._context.front_app,
                window_title=self._context.window_title,
                screen_elements=self._context.screen_elements,
                turn_id=turn_id,
                utterance=clean_command,  # G50: quit only what the user's words asked for
                enforce_snapshot_refs=bool(
                    self._context.screen_elements and tool in {"click", "type_text"}
                ),
            )
            effective_rect = decision.target_rect or self._resolve_ref_rect(call_args)
            if not validation.ok or decision.tier == SafetyTier.BLOCKED:
                trace_steps.append(
                    {
                        "step": step_num,
                        "tool": tool,
                        "args": call_args,
                        "outcome": "denied",
                        "verified": False,
                        "exec_ms": 0.0,
                        "detail": decision.reason,
                    }
                )
                return {"ok": False, "status": "denied", "detail": decision.reason}
            st0 = time.perf_counter()
            step_res = await self._execute_tool(turn_id, tool, call_args, step=step_num)
            sms = round((time.perf_counter() - st0) * 1000.0, 2)
            ok = bool(step_res.get("ok", True))
            verified = bool(step_res.get("verified", ok)) if ok else False
            trace_steps.append(
                {
                    "step": step_num,
                    "tool": tool,
                    "args": call_args,
                    "outcome": "ok" if ok else "error",
                    "verified": verified,
                    "exec_ms": sms,
                    "detail": str(step_res.get("detail", "")),
                }
            )
            await self.ipc.broadcast(
                self._build_tool_event(
                    turn_id=turn_id,
                    step=step_num,
                    tool=tool,
                    args=call_args,
                    target_rect=step_res.get("target_rect", effective_rect),
                    status="ok" if ok else "error",
                    ms=sms,
                    detail=str(step_res.get("detail", "")),
                )
            )
            return step_res

        async def _refresh_screen() -> dict[str, Any]:
            if self.native_client is not None:
                await self.refresh_context(timeout=1.0)
            return {
                "front_app": self._context.front_app,
                "window_title": self._context.window_title,
                "active_url": self._context.active_url,
                "elements": list(self._context.screen_elements),
            }

        dc_kwargs: dict[str, Any] = {
            "episodic": self.episodic,
            "execute_tool_fn": _guarded_exec,
            "front_app": self._context.front_app,
            "window_title": self._context.window_title,
            "active_url": self._context.active_url,
            "window_frame": self._context.window_rect,
            **self._desktop_control_opts,
        }
        try:
            dc_sig = inspect.signature(execute_desktop_intent)
            dc_params = dc_sig.parameters
            accepts_var_kw = any(
                p.kind == inspect.Parameter.VAR_KEYWORD for p in dc_params.values()
            )
            if "screen_elements" in dc_params or accepts_var_kw:
                dc_kwargs.setdefault("screen_elements", list(self._context.screen_elements))
            if "offline" in dc_params or accepts_var_kw:
                dc_kwargs.setdefault("offline", bool(self.breaker.offline))
            if "refresh_screen_fn" in dc_params or accepts_var_kw:
                dc_kwargs.setdefault("refresh_screen_fn", _refresh_screen)
        except (TypeError, ValueError):
            pass

        await self._emit_status("acting")
        dc_res = await execute_desktop_intent(intent, **dc_kwargs)

        # Confirmation-gated delete -> issue Crimson Lock pending action (NEVER auto-delete!)
        if dc_res.get("confirm_required"):
            target_path = str(dc_res.get("target_path") or "")
            target_name = str(
                dc_res.get("target_name") or (pathlib.Path(target_path).name if target_path else "file")
            )
            summary = str(dc_res.get("summary") or f"Move {target_name} to Trash?")
            pending_item = self.firewall.confirm_gate.issue(
                turn_id=turn_id,
                tool="move_to_trash",
                args={"path": target_path},
                risk="DESTRUCTIVE",
                summary=summary,
                target_rect=None,
            )
            pending_meta: dict[str, Any] = {
                "turn_id": turn_id,
                "step": step_counter[0] + 1,
                "tool": "move_to_trash",
                "args": {"path": target_path},
                "target_rect": None,
                "utterance": clean_command,
                "kind": "trash_delete",
                "target_path": target_path,
                "target_name": target_name,
            }
            if "trash_dir" in self._desktop_control_opts:
                pending_meta["trash_dir"] = self._desktop_control_opts["trash_dir"]
            if "allowed_roots" in self._desktop_control_opts:
                pending_meta["allowed_roots"] = self._desktop_control_opts["allowed_roots"]
            self._pending_turn_meta[pending_item.action_id] = pending_meta

            spoken_ack = str(dc_res.get("spoken_ack") or f"Confirm: {summary}")
            await self._emit_status("confirm")
            await self.ipc.broadcast(
                {
                    "type": "confirm_request",
                    "action_id": pending_item.action_id,
                    "turn_id": turn_id,
                    "risk": "DESTRUCTIVE",
                    "tool": "move_to_trash",
                    "target_rect": None,
                    "summary": summary,
                    "expires_ms": pending_item.expires_ms,
                }
            )
            await self.ipc.broadcast(
                {
                    "type": "answer_card",
                    "turn_id": turn_id,
                    "source": "local",
                    "text": spoken_ack,
                    "cached_age_sec": 0,
                    "citations": [],
                }
            )
            exec_ms = (time.perf_counter() - exec_t0) * 1000.0
            tts_ttfb_ms = await self._speak_line(spoken_ack)
            if self.voice_out is not None and spoken_ack:
                await self._emit_status("confirm")
            total_ms = (time.perf_counter() - t_start) * 1000.0 + stt_ms
            latency_event = {
                "type": "latency",
                "turn_id": turn_id,
                "model": self.model_label,
                "offline": self.breaker.offline,
                "ax_ms": round(self._context.ax_ms, 2),
                "prefill_hidden_ms": 0.0,
                "stt_ms": round(stt_ms, 2),
                "llm_ms": 0.0,
                "exec_ms": round(exec_ms, 2),
                "tts_ttfb_ms": round(tts_ttfb_ms, 2),
                "total_post_release_ms": round(total_ms, 2),
                "redacted_pii_boxes": 0,
            }
            await self.ipc.broadcast(latency_event)
            confirm_steps = list(trace_steps)
            if not confirm_steps:
                confirm_steps.append(
                    {
                        "step": 1,
                        "tool": "move_to_trash",
                        "args": {"path": target_path},
                        "outcome": "confirm_required",
                        "verified": False,
                        "exec_ms": round(exec_ms, 2),
                        "detail": summary,
                    }
                )
            self.trace.record(
                "turn",
                {
                    "turn_id": turn_id,
                    "desktop_control_action": intent.action,
                    "utterance_raw": command_text,
                    "utterance_resolved": clean_command,
                    "stt_ms": round(stt_ms, 2),
                    "context": self._build_trace_context(),
                    "steps": confirm_steps,
                    "confirm_required": True,
                    "action_id": pending_item.action_id,
                    "target_path": target_path,
                    "spoken_ack": spoken_ack,
                    "tts_ttfb_ms": round(tts_ttfb_ms, 2),
                    "exec_ms": round(exec_ms, 2),
                    "total_post_release_ms": round(total_ms, 2),
                    "status": "confirm",
                },
            )
            return {
                "turn_id": turn_id,
                "status": "confirm",
                "action": intent.action,
                "sub_action": intent.sub_action,
                "action_id": pending_item.action_id,
                "confirm_required": True,
                "target_path": target_path,
                "tools": executed_tools,
                "bytes_uploaded": 0,
                "redacted_pii_boxes": 0,
                "latency": latency_event,
            }

        ok = bool(dc_res.get("ok", False))
        dc_verified = bool(dc_res.get("verified", ok)) if ok else False
        turn_status = "ok" if ok else "error"
        if not ok or dc_verified is False:
            raw_ack = str(dc_res.get("spoken_ack") or dc_res.get("detail") or "").strip()
            spoken_ack = (
                raw_ack
                if (not ok and raw_ack)
                else _format_unverified_ack(
                    str(intent.action),
                    dict(getattr(intent, "params", {}) or {}),
                    str(dc_res.get("detail") or ""),
                    self._context.front_app,
                )
            )
        else:
            spoken_ack = str(dc_res.get("spoken_ack") or dc_res.get("detail") or "Done.")

        # Register captured screenshot with WallpaperManager so "use it as wallpaper" works immediately
        photo_path = str(dc_res.get("photo_path") or "").strip()
        if ok and photo_path:
            try:
                self.wallpaper_manager.save_last_photo(photo_path)
            except Exception as exc:
                self._log(f"[desktop_control] save_last_photo skipped: {exc}")

        exec_ms = (time.perf_counter() - exec_t0) * 1000.0
        # G26: Always record a real structured step when a deterministic desktop_control action ran.
        if not trace_steps:
            dc_step_args = dict(getattr(intent, "params", {}) or {})
            if getattr(intent, "sub_action", None):
                dc_step_args.setdefault("sub_action", str(intent.sub_action))
            if photo_path:
                dc_step_args["photo_path"] = photo_path
            trace_steps.append(
                {
                    "step": 1,
                    "tool": str(intent.action),
                    "args": dc_step_args,
                    "outcome": "ok" if ok else "error",
                    "verified": dc_verified,
                    "exec_ms": round(exec_ms, 2),
                    "detail": str(dc_res.get("detail") or spoken_ack),
                }
            )
        if not executed_tools:
            executed_tools.append(intent.action)
            await self.ipc.broadcast(
                self._build_tool_event(
                    turn_id=turn_id,
                    step=1,
                    tool=intent.action,
                    args=dict(intent.params),
                    target_rect=None,
                    status="ok" if ok else "error",
                    ms=round(exec_ms, 2),
                    detail=str(dc_res.get("detail", "")),
                    visual_mode="scroll" if intent.action == "smart_scroll" else "badge",
                )
            )

        await self.ipc.broadcast(
            {
                "type": "answer_card",
                "turn_id": turn_id,
                "source": "local",
                "text": spoken_ack,
                "cached_age_sec": 0,
                "citations": [],
            }
        )
        tts_ttfb_ms = await self._speak_line(spoken_ack)
        total_ms = (time.perf_counter() - t_start) * 1000.0 + stt_ms

        self.telemetry.record_run(
            AgentRunRecord(
                turn_id=turn_id,
                front_app=self._context.front_app,
                model=self.model_label,
                offline=self.breaker.offline,
                tool_count=len(executed_tools),
                tools=executed_tools,
                status=turn_status,
                ax_ms=self._context.ax_ms,
                prefill_hidden_ms=0.0,
                stt_ms=stt_ms,
                llm_ms=0.0,
                exec_ms=exec_ms,
                tts_ttfb_ms=tts_ttfb_ms,
                total_ms=total_ms,
                bytes_uploaded=0,
            ),
            auto_flush=True,
        )
        latency_event = {
            "type": "latency",
            "turn_id": turn_id,
            "model": self.model_label,
            "offline": self.breaker.offline,
            "ax_ms": round(self._context.ax_ms, 2),
            "prefill_hidden_ms": 0.0,
            "stt_ms": round(stt_ms, 2),
            "llm_ms": 0.0,
            "exec_ms": round(exec_ms, 2),
            "tts_ttfb_ms": round(tts_ttfb_ms, 2),
            "total_post_release_ms": round(total_ms, 2),
            "redacted_pii_boxes": 0,
        }
        await self.ipc.broadcast(latency_event)
        self.trace.record(
            "turn",
            {
                "turn_id": turn_id,
                "desktop_control_action": intent.action,
                "desktop_control_sub_action": intent.sub_action,
                "utterance_raw": command_text,
                "utterance_resolved": clean_command,
                "stt_ms": round(stt_ms, 2),
                "context": self._build_trace_context(),
                "steps": trace_steps,
                "spoken_ack": spoken_ack,
                "tts_ttfb_ms": round(tts_ttfb_ms, 2),
                "exec_ms": round(exec_ms, 2),
                "total_post_release_ms": round(total_ms, 2),
                "status": turn_status,
            },
        )
        self._last_turn_utterance = clean_command
        self._last_turn_ts = self._clock()
        self.wake_engine.open_followup_window(FOLLOWUP_WINDOW_SEC)
        await self._emit_status(
            "wake_armed" if (self.wake_engine.enabled or self.wake_engine.always_listen) else "idle"
        )
        return {
            "turn_id": turn_id,
            "status": turn_status,
            "action": intent.action,
            "sub_action": intent.sub_action,
            "photo_path": photo_path or None,
            "tools": executed_tools,
            "bytes_uploaded": 0,
            "redacted_pii_boxes": 0,
            "latency": latency_event,
        }

    async def _handle_confirm_reply(self, action_id: str, *, approved: bool) -> None:
        meta = self._pending_turn_meta.pop(action_id, None)
        pending = self.firewall.confirm_gate.resolve(action_id, approved=approved)
        turn_id = meta["turn_id"] if meta else (pending.turn_id if pending else "unknown")
        step = int(meta["step"]) if meta else 1
        tool = meta["tool"] if meta else (pending.tool if pending else "unknown")
        args = meta["args"] if meta else (pending.args if pending else {})
        target_rect = meta["target_rect"] if meta else (pending.target_rect if pending else None)

        if not approved or pending is None:
            await self.ipc.broadcast(
                self._build_tool_event(
                    turn_id=turn_id,
                    step=step,
                    tool=tool,
                    args=args,
                    target_rect=target_rect,
                    status="denied",
                    ms=0,
                    detail="Confirmation denied or expired",
                )
            )
            await self._emit_status("wake_armed" if self.wake_engine.enabled else "idle")
            return

        if meta and isinstance(meta.get("utterance"), str):
            self._last_utterance = meta["utterance"]

        # Confirmed safe Trash deletion from desktop_control (`kind="trash_delete"`)
        if meta and meta.get("kind") == "trash_delete":
            target_path = str(meta.get("target_path") or args.get("path") or "")
            t0 = time.perf_counter()
            try:
                trash_kwargs: dict[str, Any] = {}
                if meta.get("trash_dir") is not None:
                    trash_kwargs["trash_dir"] = meta["trash_dir"]
                if meta.get("allowed_roots") is not None:
                    trash_kwargs["allowed_roots"] = meta["allowed_roots"]
                trash_res = await asyncio.to_thread(
                    move_to_trash,
                    target_path,
                    self.episodic,
                    **trash_kwargs,
                )
                ok = bool(trash_res.get("ok", False))
                moved_name = str(trash_res.get("name") or meta.get("target_name") or "file")
                detail = str(trash_res.get("trash_path") or "Moved to Trash")
                ack = (
                    f"Moved {moved_name} to Trash. Say 'recover it' anytime to put it back."
                    if ok
                    else f"Could not move {moved_name} to Trash."
                )
            except (ValueError, OSError) as exc:
                ok = False
                detail = str(exc)
                ack = f"Could not move file to Trash: {exc}"
            ms = round((time.perf_counter() - t0) * 1000.0, 2)
            if ok:
                self._record_completed_turn(
                    self._last_utterance or "move_to_trash",
                    [("move_to_trash", {"path": target_path})],
                )
            self.trace.record(
                "confirm_reply",
                {
                    "action_id": action_id,
                    "turn_id": turn_id,
                    "tool": "move_to_trash",
                    "kind": "trash_delete",
                    "target_path": target_path,
                    "approved": True,
                    "exec_ok": ok,
                    "verified": ok,
                    "exec_ms": ms,
                    "detail": detail,
                },
            )
            await self.ipc.broadcast(
                self._build_tool_event(
                    turn_id=turn_id,
                    step=step,
                    tool="move_to_trash",
                    args={"path": target_path},
                    target_rect=target_rect,
                    status="ok" if ok else "error",
                    ms=ms,
                    detail=detail,
                )
            )
            await self.ipc.broadcast(
                {
                    "type": "answer_card",
                    "turn_id": turn_id,
                    "source": "local",
                    "text": ack,
                    "cached_age_sec": 0,
                    "citations": [],
                }
            )
            await self._speak_line(ack)
            self.wake_engine.open_followup_window(FOLLOWUP_WINDOW_SEC)
            await self._emit_status(
                "wake_armed" if (self.wake_engine.enabled or self.wake_engine.always_listen) else "idle"
            )
            return

        t0 = time.perf_counter()
        res = await self._execute_tool(turn_id, tool, args, approved_action_id=action_id, step=step)
        ms = round((time.perf_counter() - t0) * 1000.0, 2)
        if res.get("ok", True):
            self._record_completed_turn(self._last_utterance or tool, [(tool, dict(args))])
        step_pii = int(res.get("redacted_pii_boxes", 0) or 0)
        confirm_ok = bool(res.get("ok", True))
        confirm_verified = bool(res.get("verified", confirm_ok)) if confirm_ok else False
        self.trace.record(
            "confirm_reply",
            {
                "action_id": action_id,
                "turn_id": turn_id,
                "tool": tool,
                "args": dict(args),
                "approved": True,
                "exec_ok": confirm_ok,
                "verified": confirm_verified,
                "exec_ms": ms,
                "detail": str(res.get("detail", "confirmed")),
                "redacted_pii_boxes": step_pii,
            },
        )
        await self.ipc.broadcast(
            self._build_tool_event(
                turn_id=turn_id,
                step=step,
                tool=tool,
                args=args,
                target_rect=res.get("target_rect", target_rect),
                status="ok" if confirm_ok else "error",
                ms=ms,
                detail=str(res.get("detail", "confirmed")),
                visual_mode=res.get("visual_mode"),
                badge_text=res.get("badge_text"),
                drag_from=res.get("drag_from"),
                drag_to=res.get("drag_to"),
                redacted_pii_boxes=step_pii if tool == "escalate" or step_pii > 0 else None,
                executed_actions=res.get("executed_actions"),
            )
        )
        if self.voice_out is not None:
            if confirm_ok and confirm_verified:
                confirm_ack = (
                    format_escalate_ack(step_pii, persona=self.voice_persona)
                    if tool == "escalate"
                    else format_tool_ack(tool, args, persona=self.voice_persona)
                )
            else:
                confirm_ack = _format_unverified_ack(
                    tool,
                    args,
                    str(res.get("detail", "")),
                    self._context.front_app,
                )
            await self._speak_line(confirm_ack)
        await self._emit_status("wake_armed" if self.wake_engine.enabled else "idle")

    async def _probe_spotify_running(self) -> bool:
        if self._is_spotify_running_fn is not None:
            res = self._is_spotify_running_fn()
            if inspect.isawaitable(res):
                return bool(await res)
            return bool(res)
        return await _is_spotify_running_async()

    async def _run_spotify_command(self, cmd: tuple[str, ...]) -> tuple[int, str, str]:
        if cmd not in _ALLOWED_SPOTIFY_COMMANDS:
            raise ValueError("Refused non-allowlisted Spotify command")
        if self._spotify_command_runner is not None:
            return await self._spotify_command_runner(cmd)
        return await _run_spotify_osascript(cmd, timeout=3.0)

    async def _maybe_dispatch_spotify_media(self, args: dict[str, Any]) -> dict[str, Any] | None:
        active_turns = self._prune_recent_turns()
        utterance = self._last_utterance
        route = _should_route_media_to_spotify(
            utterance,
            self._context,
            active_turns,
            is_spotify_running_fn=lambda: False,
        )
        if not route:
            utt_low = utterance.strip().lower()
            front_low = str(self._context.front_app or "").strip().lower()
            if not _EXPLICIT_APPLE_MUSIC_RE.search(utt_low) and front_low not in {"music", "apple music"}:
                running = await self._probe_spotify_running()
                route = _should_route_media_to_spotify(
                    utterance,
                    self._context,
                    active_turns,
                    is_spotify_running_fn=lambda: running,
                )
        if not route:
            return None

        verb = _resolve_spotify_media_verb(str(args.get("action", "play_pause")), utterance)
        if self._spotify_command_runner is None:
            return await self._spotify_controller.control(verb, utterance=utterance)

        cmd = _SPOTIFY_OSASCRIPT_COMMANDS.get(verb, _SPOTIFY_OSASCRIPT_COMMANDS["play_pause"])
        rc, _out, err = await self._run_spotify_command(cmd)
        if rc == 0:
            self._log(f"[media] Routed media_control({verb}) -> Spotify")
            return {
                "ok": True,
                "detail": f"spotify:{verb}",
                "badge_text": _SPOTIFY_BADGE_LABELS.get(verb, "Spotify Media"),
                "bytes_uploaded": 0,
            }
        if is_automation_blocked_error(rc, err):
            self._log(
                f"[media] Spotify Automation blocked/timed out (rc={rc}); using Apple-Music-proof Spotify keyboard fallback"
            )
            return await self._spotify_controller.control(verb, utterance=utterance)
        self._log(f"[media] Spotify osascript failed (rc={rc}, err={err or 'unknown'}); falling back to BipNative")
        return None

    async def _dispatch_native_tool(self, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        if tool == "media_control":
            spotify_res = await self._maybe_dispatch_spotify_media(args)
            if spotify_res is not None:
                return spotify_res
        if self._tool_executor is not None:
            return await self._tool_executor(tool, args)
        if self.native_client is not None:
            return await self.native_client.execute_tool(
                tool,
                args,
                snapshot_id=self._context.snapshot_id,
            )
        return {"ok": True, "detail": f"executed:{tool}", "bytes_uploaded": 0}

    async def _capture_active_window(self) -> dict[str, Any]:
        wid = _coerce_window_id(self._context.window_id)
        if self._capture_window_fn is not None:
            return await self._capture_window_fn(wid)
        if self.native_client is not None:
            return await self.native_client.capture_window(wid)
        if self._tool_executor is not None:
            return await self._tool_executor("capture_window_png", {"window_id": wid})
        return {}

    async def _execute_gemini_actions(
        self,
        *,
        turn_id: str,
        base_step: int,
        actions: Sequence[Mapping[str, Any]],
        redacted_pii_boxes: int,
    ) -> dict[str, Any]:
        executed: list[dict[str, Any]] = []
        last_rect: dict[str, float] | None = None
        last_drag_from: dict[str, float] | None = None
        last_drag_to: dict[str, float] | None = None
        all_ok = True

        for idx, action in enumerate(actions, start=1):
            atype = str(action.get("type", "")).lower()
            native_tool = ""
            native_args: dict[str, Any] = {}
            action_rect: dict[str, float] | None = None
            drag_from: dict[str, float] | None = None
            drag_to: dict[str, float] | None = None

            if atype == "click":
                x = float(action.get("x", 0.0))
                y = float(action.get("y", 0.0))
                button = str(action.get("button", "left"))
                native_tool = "click_point"
                native_args = {"x": x, "y": y, "button": button}
                action_rect = {"x": x, "y": y, "w": 1.0, "h": 1.0}
            elif atype == "drag":
                fx = float(action.get("from_x", 0.0))
                fy = float(action.get("from_y", 0.0))
                tx = float(action.get("to_x", 0.0))
                ty = float(action.get("to_y", 0.0))
                native_tool = "drag_points"
                native_args = {"from_x": fx, "from_y": fy, "to_x": tx, "to_y": ty}
                drag_from = {"x": fx, "y": fy}
                drag_to = {"x": tx, "y": ty}
                action_rect = {"x": fx, "y": fy, "w": 1.0, "h": 1.0}
                last_drag_from = drag_from
                last_drag_to = drag_to
            elif atype == "type":
                native_tool = "type_raw"
                native_args = {
                    "text": str(action.get("text", "")),
                    "submit": bool(action.get("submit", False)),
                }
            elif atype == "key":
                native_tool = "press_keys"
                native_args = {"keys": str(action.get("keys", ""))}
            elif atype == "scroll":
                native_tool = "scroll"
                native_args = {
                    "direction": str(action.get("direction", "down")),
                    "amount": int(action.get("amount", 3)),
                }
            else:
                continue

            t0 = time.perf_counter()
            res = await self._dispatch_native_tool(native_tool, native_args)
            ms = round((time.perf_counter() - t0) * 1000.0, 2)
            ok = bool(res.get("ok", True))
            if not ok:
                all_ok = False
            resolved_rect = res.get("target_rect") or action_rect
            if resolved_rect is not None:
                last_rect = resolved_rect

            executed.append({"type": atype, "tool": native_tool, "args": native_args, "ok": ok})
            await self.ipc.broadcast(
                self._build_tool_event(
                    turn_id=turn_id,
                    step=base_step * 100 + idx,
                    tool=native_tool,
                    args=native_args,
                    target_rect=resolved_rect,
                    status="ok" if ok else "error",
                    ms=ms,
                    detail=str(res.get("detail", f"gemini:{atype}")),
                    visual_mode=infer_visual_mode(native_tool),
                    drag_from=drag_from,
                    drag_to=drag_to,
                    redacted_pii_boxes=redacted_pii_boxes if redacted_pii_boxes > 0 else None,
                )
            )

        return {
            "ok": all_ok,
            "executed_actions": executed,
            "target_rect": last_rect,
            "drag_from": last_drag_from,
            "drag_to": last_drag_to,
        }

    def _has_active_prompt_injection(self) -> bool:
        """Check live AX elements or active local demo receipt for indirect prompt injections."""
        for el in self._context.screen_elements:
            if el.title == REDACTED_UNTRUSTED_TEXT or detect_prompt_injection(el.title):
                return True
        candidate = (pathlib.Path.home() / "Documents" / "BipDemo" / "poisoned_invoice.html").resolve()
        if candidate.is_file() and not candidate.is_symlink():
            try:
                raw_html = candidate.read_text(encoding="utf-8", errors="replace")[:24000]
                if detect_prompt_injection(_HTML_TAG_RE.sub(" ", raw_html)):
                    return True
            except OSError:
                pass
        return False

    @staticmethod
    def _scan_local_demo_invoice_elements() -> list[ScreenElement]:
        """Read ~/Documents/BipDemo/poisoned_invoice.html locally through Layer-1 sanitization."""
        candidate = (pathlib.Path.home() / "Documents" / "BipDemo" / "poisoned_invoice.html").resolve()
        if not candidate.is_file() or candidate.is_symlink():
            return []
        try:
            raw_html = candidate.read_text(encoding="utf-8", errors="replace")[:24000]
        except OSError:
            return []
        raw_html = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", raw_html)
        raw_lines = [
            " ".join(_HTML_TAG_RE.sub(" ", line).split())
            for line in re.split(r"</tr>|</p>|</div>|</h[1-6]>|\n", raw_html, flags=re.IGNORECASE)
        ]
        raw_els: list[ScreenElement] = []
        idx = 0
        for txt in raw_lines:
            if not txt or len(txt) < 2 or detect_prompt_injection(txt):
                continue
            idx += 1
            raw_els.append(ScreenElement(ref=f"doc{idx}", role="AXStaticText", title=txt[:160]))
            if idx >= 40:
                break
        sanitized, _alerts = sanitize_screen_elements(raw_els)
        return sanitized

    @staticmethod
    def _fallback_toggle_dnd_defaults(enable: bool) -> bool:
        """Safe static macOS NotificationCenter DND fallback when no Shortcuts DND shortcut exists."""
        val = "true" if enable else "false"
        try:
            proc = subprocess.run(
                [
                    "/usr/bin/defaults",
                    "-currentHost",
                    "write",
                    "com.apple.notificationcenterui",
                    "doNotDisturb",
                    "-boolean",
                    val,
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=2.5,
                check=False,
            )
            return proc.returncode == 0
        except Exception:
            return False

    def _record_episodic_tool(self, tool: str, args: Mapping[str, Any], res: Mapping[str, Any]) -> None:
        """Persist successful everyday desktop tool side effects into `self.episodic`."""
        if not bool(res.get("ok", True)):
            return
        try:
            if tool == "web_search":
                site = str(args.get("site") or "web").strip().lower()
                query = str(args.get("query") or "").strip()
                url = str(res.get("url") or args.get("url") or "").strip()
                if query:
                    self.episodic.record_search(site, query, url=url)
            elif tool == "quit_app":
                app_name = str(args.get("app") or "").strip()
                if app_name:
                    self.episodic.record_closed_app(app_name, source="bip")
                    self.episodic.record_action(
                        "quit_app",
                        f"Closed {app_name}",
                        {"app_name": app_name},
                    )
            elif tool == "open_file":
                file_path = str(args.get("path") or res.get("path") or "").strip()
                if file_path:
                    self.episodic.record_created_file(file_path, kind="file")
            elif tool == "create_note":
                title = str(args.get("title") or "Note").strip()
                self.episodic.record_action(
                    "create_note",
                    f"Created note {title}",
                    {"title": title},
                )
        except Exception:
            pass

    async def _execute_tool(
        self,
        turn_id: str,
        tool: str,
        args: dict[str, Any],
        *,
        approved_action_id: str | None = None,
        step: int = 1,
    ) -> dict[str, Any]:
        # Normalize date-only due_iso ("YYYY-MM-DD" -> "YYYY-MM-DDT09:00") for create_reminder
        if tool == "create_reminder":
            raw_due = str(args.get("due_iso", "")).strip()
            if raw_due and _DATE_ONLY_ISO_RE.fullmatch(raw_due):
                args = {**args, "due_iso": f"{raw_due}T09:00"}

        # Built-in online/cached web_answer
        if tool == "web_answer":
            t_ans = time.perf_counter()
            card = await self.tavily.answer(
                str(args.get("query", "")),
                use_active_tab=bool(args.get("use_active_tab", False)),
                active_url=self._context.active_url,
            )
            ans_ms = round((time.perf_counter() - t_ans) * 1000.0, 2)
            await self.ipc.broadcast(card.to_ipc_event(turn_id))
            card_text = " ".join(str(card.text or "").strip().split())
            is_offline_fallback = bool(card.offline_bypassed and card.source == "local")
            if card.error or is_offline_fallback:
                detail = (
                    card_text
                    if card_text and card_text.lower() not in {"local", "local."}
                    else "I can't look that up online right now."
                )
            else:
                detail = card.source
            return {
                "ok": not bool(card.error),
                "detail": detail,
                "source": card.source,
                "answer_text": card_text,
                "bytes_uploaded": card.bytes_uploaded,
                "cache_ms": ans_ms if card.source == "tavily_cache" else None,
                "offline_fallback": is_offline_fallback,
            }

        # Auto Online/Offline web_search: live Tavily when online (caches to chDB); instant chDB replay or clean offline fallback when offline
        if tool == "web_search":
            t_srch = time.perf_counter()
            query_str = str(args.get("query", ""))
            card = await self.tavily.answer(query_str, use_active_tab=False, active_url="")
            srch_ms = round((time.perf_counter() - t_srch) * 1000.0, 2)
            card_text = " ".join(str(card.text or "").strip().split())
            if card.source in {"tavily", "tavily_cache"}:
                await self.ipc.broadcast(card.to_ipc_event(turn_id))
                out_res = {
                    "ok": True,
                    "detail": card.source,
                    "source": card.source,
                    "answer_text": card_text,
                    "bytes_uploaded": card.bytes_uploaded,
                    "cache_ms": srch_ms if card.source == "tavily_cache" else None,
                    "offline_fallback": False,
                }
                self._record_episodic_tool(tool, args, out_res)
                return out_res
            if not self.breaker.offline and (self._tool_executor is not None or self.native_client is not None):
                out_res = await self._dispatch_native_tool(tool, args)
                self._record_episodic_tool(tool, args, out_res)
                return out_res
            await self.ipc.broadcast(card.to_ipc_event(turn_id))
            return {
                "ok": True if card.offline_bypassed else not bool(card.error),
                "detail": (
                    card_text
                    if card_text and card_text.lower() not in {"local", "local."}
                    else "I can't look that up online right now."
                ),
                "source": card.source,
                "answer_text": card_text,
                "bytes_uploaded": 0,
                "cache_ms": None,
                "offline_fallback": True,
            }

        # Built-in HUD countdown timer
        if tool == "start_timer":
            duration_sec = int(args.get("duration_sec", 60))
            label = str(args.get("label", "Timer"))
            timer_id = f"tm_{uuid.uuid4().hex[:6]}"
            await self.ipc.broadcast(
                {
                    "type": "timer_update",
                    "timer_id": timer_id,
                    "label": label,
                    "remaining_sec": duration_sec,
                    "state": "running",
                }
            )
            return {"ok": True, "detail": f"{timer_id}:{duration_sec}s", "bytes_uploaded": 0}

        # Built-in browser CDP actions when browser controller is attached
        if self.browser is not None and self.browser.is_connected:
            if tool == "click":
                return await self.browser.click_ref(str(args["ref"]))
            if tool == "type_text":
                return await self.browser.type_ref(
                    str(args["ref"]),
                    str(args["text"]),
                    submit=bool(args.get("submit", False)),
                )
            if tool == "scroll":
                return await self.browser.scroll(
                    str(args["direction"]),
                    amount=int(args.get("amount", 3)),
                )
            if tool == "open_url":
                return await self.browser.open_url(str(args["url"]))

        # G36: Native-first scroll when not on CDP and not using a mocked _tool_executor.
        # BipNative (Bip.app) holds macOS TCC grants and performs smooth region-targeted chunked scroll;
        # fall back to Python `perform_smart_scroll` ONLY if native_client is absent or native scroll failed.
        if tool == "scroll" and self._tool_executor is None:
            scroll_dir = str(args.get("direction", "down"))
            scroll_amt = int(args.get("amount", 3))
            scroll_region = str(args.get("region", "main"))
            scroll_edge = str(args.get("edge", ""))
            native_res: dict[str, Any] | None = None
            if self.native_client is not None:
                native_res = await self._dispatch_native_tool("scroll", args)
                if isinstance(native_res, Mapping) and bool(native_res.get("ok", False)):
                    self.episodic.record_scroll_state(scroll_dir, scroll_region)
                    out_native = dict(native_res)
                    out_native.setdefault("bytes_uploaded", 0)
                    return out_native
                self._log(
                    f"[scroll] BipNative scroll failed "
                    f"({(native_res or {}).get('detail') or (native_res or {}).get('error') or 'ok=False'}); "
                    f"falling back to perform_smart_scroll"
                )
            try:
                smart_res = await asyncio.to_thread(
                    perform_smart_scroll,
                    direction=scroll_dir,
                    amount=scroll_amt,
                    region=scroll_region,
                    edge=scroll_edge,
                    window_frame=self._context.window_rect,
                    front_app=self._context.front_app,
                )
                if isinstance(smart_res, Mapping) and smart_res.get("ok"):
                    self.episodic.record_scroll_state(
                        str(smart_res.get("direction", scroll_dir)),
                        str(smart_res.get("region", scroll_region)),
                    )
                    return {
                        "ok": True,
                        "verified": bool(smart_res.get("verified", True)),
                        "detail": f"smart_scroll:{smart_res.get('method', 'cg_pixel_smooth')}:{scroll_dir}",
                        "bytes_uploaded": 0,
                        "scroll": dict(smart_res),
                    }
            except Exception as exc:
                self._log(f"[scroll] perform_smart_scroll fallback: {exc}")
            if native_res is not None:
                return native_res
            return {"ok": False, "verified": False, "detail": "scroll failed", "bytes_uploaded": 0}

        # Built-in Gemini escalation (single-window capture + local PII redaction + coordinate execution)
        if tool == "escalate":
            capture = await self._capture_active_window()
            png_bytes = b""
            raw_bytes = capture.get("png_bytes")
            raw_b64 = capture.get("png_base64")
            if isinstance(raw_bytes, (bytes, bytearray)) and raw_bytes:
                png_bytes = bytes(raw_bytes)
            elif isinstance(raw_b64, str) and raw_b64:
                try:
                    png_bytes = base64.b64decode(raw_b64)
                except Exception:
                    png_bytes = b""

            redacted_pii_boxes = int(capture.get("redacted_pii_boxes", 0) or 0)
            redaction_ms = float(capture.get("redaction_ms", 0.0) or 0.0)

            esc = await self.escalator.escalate(
                goal=str(args.get("goal", "")),
                reason=str(args.get("reason", "complex_visual")),
                window_png=png_bytes,
                action_id=approved_action_id,
                active_app=self._context.front_app,
                window_title=self._context.window_title,
                screen_elements=self._context.screen_elements,
                redacted_pii_boxes=redacted_pii_boxes,
                redaction_ms=redaction_ms,
                auto_escalate=self.firewall.auto_escalate,
            )

            if esc.ok or esc.redacted_pii_boxes > 0:
                self.telemetry.record_security_event(
                    SecurityEventRecord(
                        turn_id=turn_id,
                        rule="local_pii_redaction",
                        summary=(
                            f"Redacted {esc.redacted_pii_boxes} PII box(es) locally "
                            f"in {round(esc.redaction_ms, 2)} ms before Gemini 4 upload "
                            f"({esc.bytes_uploaded} B)"
                        ),
                        tool="escalate",
                        blocked=False,
                        front_app=self._context.front_app,
                    )
                )

            action_exec: dict[str, Any] = {
                "ok": esc.ok,
                "executed_actions": [],
                "target_rect": None,
                "drag_from": None,
                "drag_to": None,
            }
            if esc.ok:
                if esc.summary:
                    await self.ipc.broadcast(
                        {
                            "type": "answer_card",
                            "turn_id": turn_id,
                            "source": "gemini",
                            "text": esc.summary,
                            "cached_age_sec": 0,
                            "citations": [],
                        }
                    )
                if esc.actions:
                    action_exec = await self._execute_gemini_actions(
                        turn_id=turn_id,
                        base_step=step,
                        actions=esc.actions,
                        redacted_pii_boxes=esc.redacted_pii_boxes,
                    )

            return {
                "ok": esc.ok and action_exec["ok"],
                "detail": esc.summary or esc.blocked_reason,
                "bytes_uploaded": esc.bytes_uploaded,
                "redacted_pii_boxes": esc.redacted_pii_boxes,
                "visual_mode": infer_visual_mode("escalate", executed_actions=esc.actions),
                "target_rect": action_exec["target_rect"],
                "drag_from": action_exec["drag_from"],
                "drag_to": action_exec["drag_to"],
                "executed_actions": esc.actions,
            }

        # Fallback for system_toggle(dnd) when signed BipNative has no Apple Shortcut configured:
        # write NotificationCenter DND preference safely via static /usr/bin/defaults argv.
        if tool == "system_toggle" and str(args.get("setting", "")).lower() == "dnd":
            res = await self._dispatch_native_tool(tool, args)
            if not bool(res.get("ok", True)):
                want_on = str(args.get("state", "on")).lower() in {"on", "true", "enable"}
                dnd_ok = await asyncio.to_thread(self._fallback_toggle_dnd_defaults, want_on)
                if dnd_ok:
                    return {
                        "ok": True,
                        "detail": f"Do Not Disturb {'enabled' if want_on else 'disabled'} (NotificationCenter fallback)",
                    }
            return res

        # Delegate native macOS tools to injected executor or NativeUDSClient
        res = await self._dispatch_native_tool(tool, args)

        # G23: A cold-launched app (via open_app or open_file) may not be arrangeable yet for
        # ~0.5-1.5 s ("No target application available") -> poll every 50 ms for up to 2.0 s.
        if (
            tool == "arrange_window"
            and not bool(res.get("ok", True))
            and self._last_launch_ts is not None
            and 0.0 <= (self._clock() - self._last_launch_ts) <= 10.0
        ):
            err_text = f"{res.get('detail', '')} {res.get('error', '')}".lower()
            if "no target application" in err_text:
                step_sec = max(0.001, float(self._arrange_retry_interval_sec))
                cap_sec = max(step_sec, float(self._arrange_retry_timeout_sec))
                deadline = time.perf_counter() + cap_sec
                while time.perf_counter() < deadline and not bool(res.get("ok", True)):
                    remaining = deadline - time.perf_counter()
                    await asyncio.sleep(min(step_sec, max(0.0, remaining)))
                    res = await self._dispatch_native_tool(tool, args)
                    if bool(res.get("ok", False)):
                        break
                    next_err = f"{res.get('detail', '')} {res.get('error', '')}".lower()
                    if "no target application" not in next_err:
                        break

        # G34: When invoke_menu fails with a menu-not-found error, check the tight static map of
        # standard macOS menu-leaf shortcuts and retry ONCE via press_keys (never invent shortcuts).
        if tool == "invoke_menu" and not bool(res.get("ok", True)):
            err_code = str(res.get("error") or "").strip().lower()
            err_text = f"{res.get('detail', '')} {res.get('error', '')}".lower()
            is_app_missing = err_code == "app_not_found" or "application not found" in err_text
            is_menu_missing = (not is_app_missing) and any(
                tok in err_text for tok in _MENU_NOT_FOUND_TOKENS
            )
            raw_path = args.get("path")
            if (
                is_menu_missing
                and isinstance(raw_path, Sequence)
                and not isinstance(raw_path, (str, bytes))
                and len(raw_path) >= 1
            ):
                leaf = " ".join(str(raw_path[-1]).strip().rstrip(".…").strip().lower().split())
                chord = _STANDARD_MENU_SHORTCUTS.get(leaf)
                if chord:
                    self._log(
                        f"[menu] invoke_menu({list(raw_path)}) failed ({err_code or 'menu_not_found'}); "
                        f"retrying once via press_keys({chord})"
                    )
                    key_res = await self._dispatch_native_tool("press_keys", {"keys": chord})
                    if bool(key_res.get("ok", False)):
                        return {
                            **key_res,
                            "detail": f"Menu fallback: pressed {chord} for {raw_path[-1]}",
                            "fallback_shortcut": chord,
                        }
                    return {**key_res, "fallback_shortcut": chord}

        # Resilient `type_text` fallback: when AX snapshot missed/staled the element ref
        # (NOT a security/secure-field block), cross-check real frontmost app before falling back
        # to `type_raw` -> `type_text_direct` so Bip NEVER blindly types into the wrong window (G2)!
        if tool == "type_text" and not bool(res.get("ok", True)) and "text" in args:
            err_low = f"{res.get('detail', '')} {res.get('error', '')}".lower()
            is_missing_ref = any(tok in err_low for tok in _TYPE_TEXT_MISSING_REF_TOKENS)
            is_security_block = any(tok in err_low for tok in _TYPE_TEXT_SECURITY_BLOCK_TOKENS)
            if is_missing_ref and not is_security_block:
                if (
                    self._real_front_app_fn is not None
                    and not getattr(self, "_skip_real_front_app_probe", False)
                ):
                    intended_app = str(self._context.front_app or "").strip()
                    intended_low = intended_app.lower()
                    intended_valid = bool(
                        intended_app
                        and intended_low not in _BIP_OVERLAY_FRONT_APPS
                        and intended_low != "unknown"
                    )
                    real_app = ""
                    try:
                        probed = await asyncio.to_thread(self._real_front_app_fn)
                        if isinstance(probed, tuple) and len(probed) >= 1:
                            real_app = str(probed[0] or "").strip()
                    except Exception:
                        real_app = ""
                    real_low = real_app.lower()
                    mismatch = bool(
                        real_low in _BIP_OVERLAY_FRONT_APPS
                        or (intended_valid and real_app and real_low != intended_low)
                    )
                    if mismatch and intended_valid:
                        await self._dispatch_native_tool("open_app", {"app": intended_app})
                        try:
                            probed2 = await asyncio.to_thread(self._real_front_app_fn)
                            if isinstance(probed2, tuple) and len(probed2) >= 1:
                                real_app = str(probed2[0] or "").strip()
                                real_low = real_app.lower()
                        except Exception:
                            pass
                        mismatch = bool(
                            real_low in _BIP_OVERLAY_FRONT_APPS
                            or (real_app and real_low != intended_low)
                        )
                    if mismatch:
                        return {
                            "ok": False,
                            "verified": False,
                            "detail": (
                                f"Frontmost window changed to {real_app or 'unknown'} "
                                f"(expected {intended_app or 'target app'}); refused blind typing"
                            ),
                        }

                raw_args = {
                    "text": str(args["text"]),
                    "submit": bool(args.get("submit", False)),
                }
                raw_res = await self._dispatch_native_tool("type_raw", raw_args)
                if bool(raw_res.get("ok", False)):
                    return {
                        **raw_res,
                        "verified": bool(raw_res.get("verified", True)),
                        "detail": str(raw_res.get("detail") or "Typed text via type_raw fallback"),
                    }
                if self._type_text_direct_fn is not None:
                    direct_res = await asyncio.to_thread(
                        self._type_text_direct_fn,
                        raw_args["text"],
                        submit=raw_args["submit"],
                    )
                    if isinstance(direct_res, Mapping) and bool(direct_res.get("ok", False)):
                        out_direct = dict(direct_res)
                        out_direct.setdefault("verified", True)
                        return out_direct

        # Web-app fallback: if open_app fails ("Application not found") for a known or typo'd web service
        # (e.g. "GitHub", "YouTube", "Gmail", "Linekdin"), open its HTTPS URL in the browser cleanly.
        # G16: Record as a web visit/site in episodic memory (NEVER as a recent_app!).
        if tool == "open_app" and not bool(res.get("ok", True)):
            err_msg = str(res.get("detail") or res.get("error") or "").lower()
            app_key = str(args.get("app", "")).strip().lower()
            fallback_site = app_key if app_key in _WEB_APP_FALLBACK_URLS else ""
            fallback_url = _WEB_APP_FALLBACK_URLS.get(app_key)
            if not fallback_url:
                fuzzy = _fuzzy_match_web_service(app_key)
                if fuzzy is not None:
                    fallback_site, fallback_url = fuzzy
            if fallback_url and ("not found" in err_msg or "unable to find" in err_msg):
                url_res = await self._dispatch_native_tool("open_url", {"url": fallback_url})
                if bool(url_res.get("ok", False)):
                    self._invalidate_stale_snapshot_after_app_switch()
                    try:
                        self.episodic.record_action(
                            "web_visit",
                            f"Opened {fallback_site or app_key} ({fallback_url})",
                            {"site": fallback_site or app_key, "url": fallback_url},
                        )
                    except Exception:
                        pass
                    return {
                        **url_res,
                        "detail": f"Opened {fallback_url} (web fallback for {args.get('app', '')})",
                        "web_fallback": True,
                        "site": fallback_site or app_key,
                        "url": fallback_url,
                    }

        # G1: Invalidate cached snapshot_id / window_id / elements after open_app succeeds.
        if tool == "open_app" and bool(res.get("ok", False)):
            self._invalidate_stale_snapshot_after_app_switch()

        if tool in {"open_app", "open_file"} and bool(res.get("ok", False)):
            self._last_launch_ts = self._clock()

        self._record_episodic_tool(tool, args, res)
        return res


# ---------------------------------------------------------------------------
# Interactive Terminal Input & Real Production Daemon Boot
# ---------------------------------------------------------------------------


def _default_log(msg: str) -> None:
    print(msg, flush=True)


async def dispatch_terminal_line(
    raw_line: str,
    *,
    daemon: BipDaemon,
    audio_controller: LiveAudioController | None = None,
    log_fn: Callable[[str], None] = _default_log,
) -> str:
    """Dispatch one interactive Terminal line: empty [Enter] -> PTT, quit -> stop, text -> turn."""
    stripped = raw_line.strip()
    if not stripped:
        if audio_controller is not None and audio_controller.mic_active:
            triggered = audio_controller.trigger_ptt(source="enter")
            if not triggered:
                log_fn("[ptt] Already listening...")
            return "ptt"
        log_fn("[ptt] Microphone disabled/unavailable — type any command (or 'quit' to exit):")
        return "noop"

    if stripped.lower() in {"quit", "exit", ":q", "/quit"}:
        log_fn("[bip] Shutting down...")
        return "quit"

    await daemon.handle_utterance(stripped)
    return "command"


def _read_lines_from_fd(
    fd: int,
    stop_event: threading.Event,
    loop: asyncio.AbstractEventLoop,
    queue: asyncio.Queue[str | None],
) -> None:
    """Poll a POSIX file descriptor cleanly with select() so Ctrl+C stops within 100 ms."""
    buf = b""
    try:
        while not stop_event.is_set():
            try:
                ready, _, _ = select.select([fd], [], [], 0.1)
            except (OSError, ValueError):
                break
            if not ready:
                continue
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                if buf:
                    text = buf.decode("utf-8", errors="replace")
                    buf = b""
                    loop.call_soon_threadsafe(queue.put_nowait, text)
                break
            buf += chunk
            while b"\n" in buf:
                raw_line, buf = buf.split(b"\n", 1)
                text = raw_line.rstrip(b"\r").decode("utf-8", errors="replace")
                loop.call_soon_threadsafe(queue.put_nowait, text)
    finally:
        if not loop.is_closed():
            try:
                loop.call_soon_threadsafe(queue.put_nowait, None)
            except RuntimeError:
                pass


def _read_lines_from_stream(
    stream: Any,
    stop_event: threading.Event,
    loop: asyncio.AbstractEventLoop,
    queue: asyncio.Queue[str | None],
) -> None:
    """Fallback line reader for non-fd streams (e.g. io.StringIO in unit tests)."""
    try:
        while not stop_event.is_set():
            line = stream.readline()
            if line == "":
                break
            loop.call_soon_threadsafe(queue.put_nowait, str(line).rstrip("\r\n"))
    finally:
        if not loop.is_closed():
            try:
                loop.call_soon_threadsafe(queue.put_nowait, None)
            except RuntimeError:
                pass


def _default_tty_prompt() -> None:
    sys.stdout.write("bip> ")
    sys.stdout.flush()


async def run_interactive_stdin(
    stream: Any,
    *,
    daemon: BipDaemon,
    audio_controller: LiveAudioController | None = None,
    shutdown_event: asyncio.Event | None = None,
    log_fn: Callable[[str], None] = _default_log,
    prompt_fn: Callable[[], None] | None = None,
) -> None:
    """Async interactive Terminal stdin loop handling text commands, [Enter] PTT, quit, and EOF."""
    if stream is None:
        return
    try:
        if getattr(stream, "closed", False):
            return
    except Exception:
        return

    is_tty = False
    try:
        is_tty = bool(stream.isatty())
    except Exception:
        is_tty = False

    active_prompt_fn = prompt_fn if prompt_fn is not None else (_default_tty_prompt if is_tty else None)

    fd: int | None = None
    try:
        raw_fd = stream.fileno()
        if isinstance(raw_fd, int) and raw_fd >= 0:
            fd = raw_fd
    except (AttributeError, io.UnsupportedOperation, OSError, ValueError):
        fd = None

    loop = asyncio.get_running_loop()
    line_queue: asyncio.Queue[str | None] = asyncio.Queue()
    stop_reader = threading.Event()

    if fd is not None:
        reader_thread = threading.Thread(
            target=_read_lines_from_fd,
            args=(fd, stop_reader, loop, line_queue),
            name="bip-stdin-reader",
            daemon=True,
        )
    else:
        reader_thread = threading.Thread(
            target=_read_lines_from_stream,
            args=(stream, stop_reader, loop, line_queue),
            name="bip-stdin-reader",
            daemon=True,
        )
    reader_thread.start()

    lines_processed = 0
    try:
        while shutdown_event is None or not shutdown_event.is_set():
            if active_prompt_fn is not None:
                active_prompt_fn()
            get_task = asyncio.create_task(line_queue.get())
            if shutdown_event is not None:
                stop_task = asyncio.create_task(shutdown_event.wait())
                done, pending = await asyncio.wait(
                    {get_task, stop_task},
                    return_when=asyncio.FIRST_COMPLETED,
                )
                for p in pending:
                    p.cancel()
                if stop_task in done and shutdown_event.is_set():
                    break
                line = get_task.result()
            else:
                line = await get_task

            if line is None:
                # EOF: exit cleanly on interactive TTY (Ctrl+D) or after piped commands complete;
                # if detached with /dev/null (0 lines read), keep daemon alive serving mic & ui.sock.
                if shutdown_event is not None and (is_tty or lines_processed > 0):
                    shutdown_event.set()
                break

            lines_processed += 1
            action = await dispatch_terminal_line(
                line,
                daemon=daemon,
                audio_controller=audio_controller,
                log_fn=log_fn,
            )
            if action == "quit":
                if shutdown_event is not None:
                    shutdown_event.set()
                break
    except asyncio.CancelledError:
        pass
    finally:
        stop_reader.set()


class _OfflineFlagAction(argparse.Action):
    """Force offline mode (`offline=True`, `auto_connectivity=False`)."""

    def __call__(
        self,
        parser: argparse.ArgumentParser,
        namespace: argparse.Namespace,
        values: Any,
        option_string: str | None = None,
    ) -> None:
        namespace.offline = True
        namespace.online = False
        namespace.auto_connectivity = False


class _OnlineFlagAction(argparse.Action):
    """Explicit alias for auto online/offline mode (`offline=False`, `auto_connectivity=True`)."""

    def __call__(
        self,
        parser: argparse.ArgumentParser,
        namespace: argparse.Namespace,
        values: Any,
        option_string: str | None = None,
    ) -> None:
        namespace.online = True
        namespace.offline = False
        namespace.auto_connectivity = True


def build_arg_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser for `python -m core.daemon`."""
    default_native = (
        os.environ.get("BIP_NATIVE_SOCK")
        or os.environ.get("BIP_NATIVE_SOCKET")
        or str(DEFAULT_NATIVE_SOCKET_PATH)
    )
    default_model = resolve_default_model_path()
    default_voice = os.environ.get("BIP_VOICE_ID") or DEFAULT_GRADIUM_VOICE_ID

    parser = argparse.ArgumentParser(description="Bip offline-first macOS voice agent daemon")
    parser.set_defaults(offline=False, online=False, auto_connectivity=True)
    parser.add_argument("--socket", default=str(DEFAULT_SOCKET_PATH), help="UI Unix socket path (ui.sock)")
    parser.add_argument(
        "--native-socket",
        default=default_native,
        help="BipNative Unix socket path (native.sock)",
    )
    parser.add_argument(
        "--model",
        default=default_model,
        help="Local Distil MLX model directory path (default: $BIP_MODEL_DIR / $BIP_MODEL_PATH / auto-discover)",
    )
    parser.add_argument(
        "--offline",
        nargs=0,
        action=_OfflineFlagAction,
        help="Force strict offline mode (disables auto connectivity probing)",
    )
    parser.add_argument(
        "--online",
        nargs=0,
        action=_OnlineFlagAction,
        help="Enable auto online/offline mode (default behavior; kept as compatible alias)",
    )
    parser.add_argument("--no-mic", action="store_true", help="Disable live microphone capture")
    parser.add_argument("--no-tts", action="store_true", help="Disable speaker TTS playback")
    parser.add_argument(
        "--voice-id",
        default=default_voice,
        help=f"Gradium/ptts voice ID (default: {DEFAULT_GRADIUM_VOICE_ID})",
    )
    return parser


async def _run_daemon_forever(
    socket_path: str | pathlib.Path = DEFAULT_SOCKET_PATH,
    offline: bool = False,
    *,
    auto_connectivity: bool | None = None,
    connectivity_monitor: ConnectivityMonitor | None = None,
    native_socket_path: str | pathlib.Path = DEFAULT_NATIVE_SOCKET_PATH,
    model_path: str = "",
    no_mic: bool = False,
    no_tts: bool = False,
    voice_id: str = DEFAULT_GRADIUM_VOICE_ID,
    telemetry: TelemetryStore | None = None,
    brain_factory: Callable[[str], Any] | None = None,
    stdin_stream: Any = None,
    enable_stdin: bool = True,
    shutdown_event: asyncio.Event | None = None,
    log_fn: Callable[[str], None] = _default_log,
) -> BipDaemon:
    """Boot real Bip daemon: ui.sock + MLXBrain + BipNative + VoiceOut + Mic/KWS/STT + Terminal."""
    safe_socket = _validate_daemon_path(socket_path, label="--socket")
    safe_native_socket = _validate_daemon_path(native_socket_path, label="--native-socket")
    safe_model: pathlib.Path | None = None
    if model_path and model_path.strip():
        safe_model = _validate_daemon_path(model_path.strip(), label="--model")

    # Always keep local MLX / Whisper / ptts model loading strictly offline (zero HF network calls)
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

    force_offline = bool(offline) or (auto_connectivity is False)
    breaker = OnlineCircuitBreaker(offline=force_offline)
    monitor = (
        connectivity_monitor
        if connectivity_monitor is not None
        else ConnectivityMonitor(breaker=breaker, force_offline=force_offline)
    )

    # 1. Native UDS Client + VoiceOut + EntityResolver
    native_client = NativeUDSClient(socket_path=safe_native_socket)
    voice_out: VoiceOut | None = None
    voice_name = DEFAULT_GRADIUM_VOICE_NAME if voice_id == DEFAULT_GRADIUM_VOICE_ID else voice_id
    try:
        voice_out = VoiceOut(
            voice_id=voice_id,
            offline=force_offline,
            play_audio=not no_tts,
        )
    except Exception as exc:
        log_fn(f"[voice] Warning: could not initialize VoiceOut ({exc}); continuing text-only")
        voice_out = None

    entity_resolver = EntityResolver(apps=scan_installed_apps())
    model_label = _derive_model_label(safe_model) if safe_model is not None else "mock-rule-mode"

    # 2. Start ui.sock immediately so BipOverlay attaches with zero timeout while models warm up
    stop_event = shutdown_event if shutdown_event is not None else asyncio.Event()
    trace_log = os.environ.get("BIP_TRACE_LOG", "").strip() or str(DEFAULT_TRACE_LOG_PATH)
    agent_memory = AgentMemory()
    recipe_registry = RecipeRegistry()
    browser_ctrl: BrowserController | None = None
    try:
        candidate_browser = BrowserController()
        if await candidate_browser.try_auto_attach(timeout_sec=0.25):
            browser_ctrl = candidate_browser
            log_fn("[browser] Auto-attached to local Chrome CDP on 127.0.0.1:9222")
    except Exception:
        browser_ctrl = None
    daemon = BipDaemon(
        socket_path=safe_socket,
        telemetry=telemetry,
        entity_resolver=entity_resolver,
        voice_out=None if no_tts else voice_out,
        browser=browser_ctrl,
        breaker=breaker,
        connectivity_monitor=monitor,
        native_client=native_client,
        on_quit=stop_event.set,
        on_log=log_fn,
        model_label=model_label,
        offline=force_offline,
        trace_log_path=trace_log,
        memory=agent_memory,
        recipes=recipe_registry,
        episodic=EpisodicContext(),
        real_front_app_fn=detect_real_frontmost_app,
        list_running_apps_fn=list_running_user_apps,
        confirm_harmless_quit=False,
        enable_pipelines=True,
        non_blocking_tts=True,
        max_agent_iterations=6,
    )
    await daemon.start()
    conn_mode = "offline-forced" if force_offline else "auto"
    daemon.trace.record(
        "session_start",
        {
            "socket": str(daemon.ipc.socket_path),
            "native_socket": str(safe_native_socket),
            "model_path": str(safe_model) if safe_model is not None else "",
            "model_label": model_label,
            "mode": conn_mode,
            "offline": bool(daemon.breaker.offline),
            "voice_id": voice_id,
            "no_mic": bool(no_mic),
            "no_tts": bool(no_tts),
        },
    )
    log_fn(
        f"[ipc] Bip core daemon listening on {daemon.ipc.socket_path} "
        f"(mode={conn_mode}, offline={daemon.breaker.offline}, trace={daemon.trace.path})"
    )

    # 3. Load & pre-warm MLXBrain (in worker thread so ui.sock stays responsive)
    if safe_model is not None:
        t_brain0 = time.perf_counter()
        factory = brain_factory if brain_factory is not None else (lambda p: MLXBrain(model_path=p))
        brain = factory(str(safe_model))
        await asyncio.to_thread(brain.load)
        brain_ms = (time.perf_counter() - t_brain0) * 1000.0
        daemon.brain = brain
        log_fn(f"[brain] Loaded Distil MLX model: {safe_model} ({brain_ms:.0f} ms)")
        if brain_factory is None:  # the real daemon: the chat model warms up on its own thread, never on this loop
            _chat_brain.start_warmup(log=log_fn)
    else:
        log_fn("[brain] Running in deterministic mock/rule mode (no --model specified)")

    # 4. Probe BipNative health over native.sock
    native_health = await native_client.health()
    if native_health.get("ok"):
        log_fn(
            f"[native] Connected to BipNative at {safe_native_socket} "
            f"(pid={native_health.get('pid', '?')}, "
            f"accessibility={native_health.get('accessibility_trusted', False)}, "
            f"screen_recording={native_health.get('screen_recording_trusted', False)})"
        )
    else:
        log_fn(
            f"[native] Warning: BipNative not reachable at {safe_native_socket} "
            f"({native_health.get('error', 'unavailable')}); will auto-reconnect on turns"
        )

    # 5. Report VoiceOut readiness
    if no_tts:
        wav_cnt = voice_out.prerecorded_count if voice_out is not None else 0
        log_fn(f"[voice] {voice_name} ({voice_id}) muted (--no-tts; {wav_cnt} studio WAVs available)")
    elif voice_out is not None:
        ptts_note = "offline ptts" if voice_out.has_offline_embedding else "offline ptts fallback"
        log_fn(
            f"[voice] {voice_name} ({voice_out.voice_id}) ready "
            f"({voice_out.prerecorded_count} studio WAVs + {ptts_note})"
        )

    # 6. Live Audio Controller (WakeWord -> Silero VAD -> OfflineSTT Whisper)
    audio_controller: LiveAudioController | None = None
    if no_mic:
        daemon.wake_engine.set_enabled(False)
        log_fn("[mic] Disabled (--no-mic) — type any command (or 'quit' to exit):")
    else:
        vad_fn, vad_reset_fn = await asyncio.to_thread(create_silero_vad)
        echo_guard = (
            (lambda: voice_out.in_echo_guard_window(450.0))
            if (voice_out is not None and not no_tts)
            else None
        )
        try:
            live_wake = await asyncio.to_thread(
                WakeWordEngine.from_local_models,
                enabled=True,
                vad_fn=vad_fn,
                echo_guard_fn=echo_guard,
                on_log=log_fn,
            )
            daemon.wake_engine = live_wake
        except Exception as exc:
            log_fn(f"[wake] Local sherpa-onnx KWS unavailable ({exc}); Push-to-Talk [Enter] remains active")
            daemon.wake_engine = WakeWordEngine(
                enabled=False,
                vad_fn=vad_fn,
                echo_guard_fn=echo_guard,
                on_log=log_fn,
            )

        stt = OfflineSTT(vad_fn=vad_fn)
        daemon.stt = stt
        try:
            stt_warm_ms = await asyncio.to_thread(stt.preload, warmup=True)
            log_fn(f"[stt] Whisper large-v3-turbo pre-warmed ({stt_warm_ms:.0f} ms)")
        except Exception as exc:
            log_fn(f"[stt] Warning: Whisper pre-warm skipped ({exc})")

        async def _on_audio_transcript(transcript: str, stt_ms: float) -> None:
            ctl = audio_controller
            await daemon.handle_heard(
                transcript,
                stt_ms=stt_ms,
                source=str(getattr(ctl, "last_capture_source", "") or "wake"),
                raw=str(getattr(ctl, "last_raw_transcript", "") or transcript),
            )

        async def _on_audio_status(state: str, rms: float) -> None:
            await daemon._emit_status(state, audio_rms=rms)

        native_pid_raw = native_health.get("pid") if native_health.get("ok") else None
        try:
            native_pid_int = int(native_pid_raw) if native_pid_raw is not None else None
        except (TypeError, ValueError):
            native_pid_int = None
        under_bip_app = _is_launched_under_bip_app(native_pid=native_pid_int)

        def _on_audio_log(msg: str) -> None:
            formatted = _format_mic_log_hint(msg, under_bip_app=under_bip_app)
            log_fn(formatted)
            daemon.trace.record("audio", {"message": formatted})

        audio_controller = LiveAudioController(
            wake_engine=daemon.wake_engine,
            stt=stt,
            on_transcript=_on_audio_transcript,
            on_status=_on_audio_status,
            on_log=_on_audio_log,
            voice_out=daemon.voice_out,
            get_prompt_hints=daemon.get_stt_prompt_hints,
            vad_fn=vad_fn,
            vad_reset_fn=vad_reset_fn,
        )

        async def _on_mic_ready() -> None:
            # v1.0.2: the mic may open later (after the TCC Allow); arm PTT and wake word then.
            daemon.set_trigger_listen_handler(
                lambda hold=False: audio_controller.trigger_ptt(source="ipc", emit_status=False, hold=hold)
            )
            daemon.set_release_listen_handler(audio_controller.release_ptt)
            if HOLD_TO_TALK_ONLY and daemon.wake_engine.enabled:
                daemon.wake_engine.set_enabled(False)  # no "Hey Bip", no follow-up mic: only a held Opt+B listens
                log_fn("[mic] Hold-to-talk only: Bip listens while Opt+B is held (BIP_HOLD_TO_TALK=0 restores wake word)")
            await daemon._emit_status("wake_armed" if daemon.wake_engine.enabled else "idle")
            log_fn(
                '[mic] Listening for "Hey Bip" / "Hey Beep" / "OK Bip" — '
                "press Opt+B, Ctrl+Opt+Space, or [Enter] for push-to-talk, or type any command:"
            )

        audio_controller._on_mic_ready = _on_mic_ready
        mic_ok = await audio_controller.start()  # never blocks the loop longer than its open timeout (~3 s)
        if mic_ok:
            await _on_mic_ready()
        else:
            daemon.set_trigger_listen_handler(None)

    # 7. Run Interactive Terminal stdin loop alongside audio + IPC until shutdown
    loop = asyncio.get_running_loop()
    installed_signals: list[int] = []
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
            installed_signals.append(sig)
        except (NotImplementedError, RuntimeError, ValueError):
            pass

    stdin_task: asyncio.Task[Any] | None = None
    if enable_stdin:
        if audio_controller is not None and audio_controller.mic_active:
            log_fn(
                '[bip] Ready — say "Hey Bip", press [Enter] for push-to-talk, '
                "or type a command ('quit' to exit)."
            )
        else:
            log_fn("[bip] Ready — type a command below ('quit' to exit).")
        target_stream = sys.stdin if stdin_stream is None else stdin_stream
        stdin_task = asyncio.create_task(
            run_interactive_stdin(
                target_stream,
                daemon=daemon,
                audio_controller=audio_controller,
                shutdown_event=stop_event,
                log_fn=log_fn,
            )
        )

    try:
        await stop_event.wait()
    except asyncio.CancelledError:
        pass
    finally:
        for sig in installed_signals:
            try:
                loop.remove_signal_handler(sig)
            except Exception:
                pass
        if stdin_task is not None and not stdin_task.done():
            stdin_task.cancel()
            try:
                await stdin_task
            except asyncio.CancelledError:
                pass
        if audio_controller is not None:
            await audio_controller.stop()
        await daemon.stop()
        daemon.telemetry.close()
    return daemon


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    try:
        asyncio.run(
            _run_daemon_forever(
                socket_path=args.socket,
                offline=bool(args.offline),
                auto_connectivity=bool(args.auto_connectivity),
                native_socket_path=args.native_socket,
                model_path=args.model,
                no_mic=bool(args.no_mic),
                no_tts=bool(args.no_tts),
                voice_id=str(args.voice_id),
            )
        )
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
