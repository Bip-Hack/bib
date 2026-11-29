"""Universal Camera -> Photo -> Preview Edit -> Wallpaper Set & Restore Engine for Bip.

Provides a deterministic, Aikido-SAST-clean macOS workflow covering:
  1. Natural-language intent detection (`CameraWallpaperIntent`,
     `detect_camera_wallpaper_intent`) across six actions:
       - `open_camera`       -> launches Photo Booth
       - `take_photo`        -> fronts Photo Booth, presses its cmd+t (File > Take Photo), succeeds only
                                when a NEW file appears in its library (one CGEvent shutter click retry)
       - `open_photo`        -> resolves latest/last photo and opens it cleanly in Preview
       - `edit_photo`        -> Preview keystroke edits (zoom, rotate, save, fit to screen, actual
                                size) only while Preview is front; crop writes a sips-cropped COPY
                                (`<name> cropped.<ext>` in ~/Pictures/Bip), verified by pixel size
       - `set_wallpaper`     -> validates photo, backs up current desktop wallpaper(s) once
                                (`~/.config/bip/previous_wallpaper.json`, 0o600), sets desktop
       - `restore_wallpaper` -> validates and restores saved original desktop wallpaper(s)
  2. Native macOS Wallpaper & Photo Engine (`validate_image_path`, `WallpaperManager`):
       - Zero shell invocation (`shell=False` only), zero AppleScript string interpolation
         (static constant `on run argv` scripts via `/usr/bin/osascript -- <arg>`).
       - Strict path validation rejecting NUL bytes, `..` traversal, non-regular files,
         escaping symlinks, and disallowed extensions.
       - Atomic `0o600` state files in `0o700` state directory (`~/.config/bip`).
  3. Async Executor (`execute_camera_wallpaper_intent`) orchestrating Bip tools
     (`open_app`, `press_keys`, `click`, `open_file`) alongside `WallpaperManager`.
"""

from __future__ import annotations

import asyncio
import ctypes
import inspect
import json
import os
import pathlib
import re
import secrets
import shutil
import stat
import subprocess
import tempfile
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from core.security import sanitize_screen_elements, strip_invisible_and_control

__all__ = [
    "ALLOWED_IMAGE_EXTENSIONS",
    "CAMERA_WALLPAPER_ACTIONS",
    "DEFAULT_OSASCRIPT_TIMEOUT_SEC",
    "DEFAULT_OPEN_TIMEOUT_SEC",
    "EDIT_SUB_ACTIONS",
    "CameraWallpaperIntent",
    "WallpaperManager",
    "default_allowed_image_roots",
    "default_bip_photos_dir",
    "default_photo_search_dirs",
    "detect_camera_wallpaper_intent",
    "execute_camera_wallpaper_intent",
    "extract_photo_from_photo_booth",
    "find_shutter_button_ref",
    "validate_image_path",
]

# ---------------------------------------------------------------------------
# Type Aliases
# ---------------------------------------------------------------------------

SubprocessResult = tuple[int, str, str]
CommandRunner = Callable[..., SubprocessResult | subprocess.CompletedProcess[str]]
ExecuteToolFn = Callable[[str, dict[str, Any]], Awaitable[Any] | Any]
RefreshScreenFn = Callable[[], Awaitable[Any] | Any]
SleepFn = Callable[[float], Awaitable[None]]
CaptureWindowFn = Callable[
    [],
    Awaitable[bytes | pathlib.Path | Mapping[str, Any] | None]
    | bytes
    | pathlib.Path
    | Mapping[str, Any]
    | None,
]

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

CAMERA_WALLPAPER_ACTIONS: frozenset[str] = frozenset(
    {
        "open_camera",
        "take_photo",
        "open_photo",
        "edit_photo",
        "set_wallpaper",
        "restore_wallpaper",
    }
)

EDIT_SUB_ACTIONS: frozenset[str] = frozenset(
    {
        "zoom_in",
        "zoom_out",
        "rotate_right",
        "rotate_left",
        "crop",
        "save",
        "fit_to_screen",
        "actual_size",
    }
)

ALLOWED_IMAGE_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".jpg",
        ".jpeg",
        ".png",
        ".heic",
        ".heif",
        ".tiff",
        ".tif",
        ".webp",
        ".bmp",
    }
)

_SYSTEM_DESKTOP_PICTURE_ROOTS: tuple[pathlib.Path, ...] = (
    pathlib.Path("/System/Library/Desktop Pictures"),
    pathlib.Path("/Library/Desktop Pictures"),
)

_SYSTEM_STATIC_WALLPAPER_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".heic",
        ".jpg",
        ".jpeg",
        ".png",
    }
)

_SYSTEM_DESKTOP_EXTRA_EXTENSIONS: frozenset[str] = frozenset({".madesktop"})

DEFAULT_OSASCRIPT_TIMEOUT_SEC = 5.0
DEFAULT_OPEN_TIMEOUT_SEC = 3.0
DEFAULT_SPOTLIGHT_TIMEOUT_SEC = 3.0
DEFAULT_SIPS_TIMEOUT_SEC = 5.0
MAX_UTTERANCE_CHARS = 512
MAX_SCAN_ENTRIES_PER_DIR = 2000
MAX_SCAN_DEPTH = 2
MAX_POLL_ITERATIONS = 30

_SKIP_SCAN_DIR_NAMES: frozenset[str] = frozenset(
    {
        ".git",
        ".venv",
        "node_modules",
        "__pycache__",
        "photo booth library",
    }
)
_SKIP_SCAN_DIR_SUFFIXES: tuple[str, ...] = (
    ".photoslibrary",
    ".photoboothlibrary",
)

# Spoken acknowledgments
ACK_OPEN_CAMERA = "Opening Photo Booth!"
ACK_TAKE_PHOTO = "Alright Berlin, say cheese!"
ACK_OPEN_PHOTO = "Opening your photo in Preview!"
ACK_SET_WALLPAPER = "Boom — you're all on my desktop now!"
ACK_RESTORE_WALLPAPER = "Back to normal — your old wallpaper's safe!"

_EDIT_SPECS: dict[str, tuple[tuple[str, ...], str]] = {
    "zoom_in": (("cmd+=", "cmd+="), "Zooming right in!"),
    "zoom_out": (("cmd+-", "cmd+-"), "Zooming out!"),
    "rotate_right": (("cmd+r",), "Rotated it for you!"),
    "rotate_left": (("cmd+l",), "Rotated left!"),
    "crop": (("cmd+k",), "Cropped and looking sharp!"),
    "save": (("cmd+s",), "Saved!"),
    "fit_to_screen": (("cmd+9",), "Fit to screen!"),
    "actual_size": (("cmd+0",), "Back to actual size!"),
}

# ---------------------------------------------------------------------------
# Static Constant AppleScripts (ZERO string interpolation; argv-only)
# ---------------------------------------------------------------------------

_GET_WALLPAPERS_AS = (
    "on run argv\n"
    '    tell application "System Events"\n'
    "        set outLines to {}\n"
    "        repeat with d in desktops\n"
    "            set p to picture of d\n"
    "            try\n"
    "                set pPath to POSIX path of (p as alias)\n"
    "            on error\n"
    "                set pPath to (p as text)\n"
    "            end try\n"
    "            set end of outLines to pPath\n"
    "        end repeat\n"
    "        set AppleScript's text item delimiters to linefeed\n"
    "        return outLines as text\n"
    "    end tell\n"
    "end run"
)

_SET_WALLPAPER_AS = (
    "on run argv\n"
    "    set imgPath to item 1 of argv\n"
    '    tell application "System Events"\n'
    "        repeat with d in desktops\n"
    "            set picture of d to POSIX file imgPath\n"
    "        end repeat\n"
    "    end tell\n"
    "end run"
)

_SET_DESKTOP_WALLPAPER_AS = (
    "on run argv\n"
    "    set deskIdx to (item 1 of argv) as integer\n"
    "    set imgPath to item 2 of argv\n"
    '    tell application "System Events"\n'
    "        if deskIdx <= (count of desktops) then\n"
    "            set picture of (desktop deskIdx) to POSIX file imgPath\n"
    "        end if\n"
    "    end tell\n"
    "end run"
)

_SAVE_CLIPBOARD_PNG_AS = (
    "on run argv\n"
    "    set outPath to item 1 of argv\n"
    "    try\n"
    "        set imgData to the clipboard as «class PNGf»\n"
    '        set fmt to "png"\n'
    "    on error\n"
    "        try\n"
    "            set imgData to the clipboard as TIFF picture\n"
    '            set fmt to "tiff"\n'
    "        on error errMsg\n"
    '            error "No image on clipboard: " & errMsg\n'
    "        end try\n"
    "    end try\n"
    "    set fh to open for access (POSIX file outPath) with write permission\n"
    "    try\n"
    "        set eof fh to 0\n"
    "        write imgData to fh\n"
    "        close access fh\n"
    "    on error errMsg\n"
    "        try\n"
    "            close access fh\n"
    "        end try\n"
    "        error errMsg\n"
    "    end try\n"
    "    return fmt\n"
    "end run"
)

_ALLOWED_OSASCRIPT_SOURCES: frozenset[str] = frozenset(
    {
        _GET_WALLPAPERS_AS,
        _SET_WALLPAPER_AS,
        _SET_DESKTOP_WALLPAPER_AS,
        _SAVE_CLIPBOARD_PNG_AS,
    }
)

# ---------------------------------------------------------------------------
# Utterance Normalization & Intent Detection Regexes
# ---------------------------------------------------------------------------

_WHITESPACE_RE = re.compile(r"\s+")
_LEADING_WAKE_RE = re.compile(
    r"^(?:(?:hey\s+bip|ok(?:ay)?\s+bip|yo\s+bip|bip)[\s,.:;!-]+)*"
    r"(?:(?:please|kindly)[\s,]+)*"
    r"(?:(?:can|could|would|will)\s+you\s+)?"
    r"(?:(?:please|kindly)[\s,]+)*"
    r"(?:go\s+ahead\s+and\s+)?",
    re.IGNORECASE,
)
_TRAILING_PUNCT_RE = re.compile(r"[.!?,;:\s]+$")
_TRAILING_POLITE_RE = re.compile(
    r"(?:[\s,]+(?:please|thanks|thank\s+you|now|for\s+me))+$",
    re.IGNORECASE,
)

# Restore wallpaper (checked before set_wallpaper so "put my wallpaper back" never collides)
_RESTORE_WALLPAPER_RE = re.compile(
    r"(?:"
    r"\b(?:put|change|switch|set|bring|turn)\s+(?:my\s+|the\s+)?(?:desktop\s+)?(?:wallpaper|background)\s+back\b"
    r"|\b(?:restore|revert|reset|undo)\s+(?:my\s+|the\s+|to\s+(?:my\s+|the\s+)?)?"
    r"(?:old\s+|previous\s+|original\s+)?(?:desktop\s+)?(?:wallpaper|background)\b"
    r"|\b(?:old|previous|original)\s+(?:desktop\s+)?wallpaper\s+back\b"
    r"|\b(?:go|switch|change)\s+back\s+to\s+(?:my\s+|the\s+)?(?:old|previous|original)\s+(?:desktop\s+)?(?:wallpaper|background)\b"
    r"|\brestore\s+wallpaper\b"
    r")",
    re.IGNORECASE,
)

# Set wallpaper
_SET_WALLPAPER_RE = re.compile(
    r"(?:"
    r"\b(?:use|set|make|put)\s+(?:(?:it|this|that|the\s+photo|this\s+photo|that\s+photo|"
    r"the\s+picture|this\s+picture|that\s+picture|the\s+image|this\s+image|my\s+photo|my\s+picture)\s+)?"
    r"(?:as\s+)?(?:my\s+|the\s+|a\s+|an\s+)?(?:new\s+)?(?:desktop\s+)?(?:wallpaper|background)\b"
    r"|\bput\s+(?:it|this|that|the\s+photo|this\s+photo|that\s+photo|the\s+picture|this\s+picture|that\s+picture|the\s+image)\s+"
    r"(?:on|onto|as)\s+(?:my\s+|the\s+)?desktop(?:\s+(?:wallpaper|background))?\b"
    r"|\bset\s+(?:as\s+)?(?:my\s+|the\s+)?desktop\s+(?:wallpaper|background)\b"
    r"|\b(?:change|switch|update|set|pick|choose|give\s+me)\s+(?:to\s+)?(?:a\s+|my\s+|the\s+)?"
    r"(?:(?:next|random|another|different|new)\s+)?(?:desktop\s+)?(?:wallpaper|background)"
    r"(?:\s+to\s+(?:it|this|that|this\s+photo|this\s+picture|the\s+photo|the\s+picture|"
    r"a\s+(?:new|random|different)\s+(?:one|photo|picture|image|wallpaper)))?\b"
    r"|\b(?:next|random|another|different)\s+(?:desktop\s+)?(?:wallpaper|background)\b"
    r")",
    re.IGNORECASE,
)

_SET_WALLPAPER_RANDOM_RE = re.compile(
    r"\brandom\b",
    re.IGNORECASE,
)
_SET_WALLPAPER_NEXT_RE = re.compile(
    r"\b(?:next|another|different|new)\s+(?:desktop\s+)?(?:wallpaper|background|one)\b"
    r"|\b(?:next|another|different)\s+(?:desktop\s+)?(?:wallpaper|background)\b",
    re.IGNORECASE,
)
_SET_WALLPAPER_PHOTO_REF_RE = re.compile(
    r"\b(?:use|put|set\s+(?:it|this|that|the\s+photo|this\s+photo|the\s+picture|this\s+picture|the\s+image)|"
    r"make\s+(?:it|this|that)|to\s+(?:it|this|that|this\s+photo|this\s+picture|the\s+photo|the\s+picture))\b",
    re.IGNORECASE,
)
_SET_WALLPAPER_CHANGE_RE = re.compile(
    r"\b(?:change|switch|update)\s+(?:my\s+|the\s+)?(?:desktop\s+)?(?:wallpaper|background)\b",
    re.IGNORECASE,
)

# Take photo
_PHOTO_NOUN = (
    r"(?:pictures?|pics?|pitcures?|picutres?|pictuers?|pictur|photos?|fotos?|phots?|photoo|"
    r"photograph|selfies?|selfy|snapshot|shot)"
)
_TAKE_PHOTO_RE = re.compile(
    r"(?:"
    r"\b(?:take|takes|snap|capture|shoot|click)\s+(?:me\s+|us\s+)?"
    r"(?:a\s+|an\s+|the\s+|another\s+|one\s+|new\s+)?(?:quick\s+|new\s+|nice\s+|little\s+)?"
    + _PHOTO_NOUN
    + r"\b"
    r"|\bmake\s+(?:me\s+|us\s+)?(?:a\s+|an\s+|another\s+|one\s+|new\s+)?"
    r"(?:quick\s+|new\s+|nice\s+|little\s+)?"
    + _PHOTO_NOUN
    + r"\b"
    r"(?!\s+(?:a\s+(?:bit|little)\s+)?(?:bigger|larger|smaller)\b)"
    r"|\bsay\s+cheese\b"
    r")",
    re.IGNORECASE,
)

# Open camera / Photo Booth
_OPEN_CAMERA_RE = re.compile(
    r"(?:"
    r"\b(?:open|launch|start|show|activate)\s+(?:the\s+|my\s+)?(?:camera|photo\s*booth)\b"
    r"|\b(?:turn|switch)\s+on\s+(?:the\s+|my\s+)?camera\b"
    r"|\b(?:turn|switch)\s+(?:the\s+|my\s+)?camera\s+on\b"
    r")",
    re.IGNORECASE,
)

# Open last/captured photo or screenshot in Preview
_OPEN_PHOTO_RE = re.compile(
    r"(?:"
    r"\b(?:open|show(?:\s+me)?|view|display|preview)\s+"
    r"(?:this|that|the|my)\s+(?:last\s+|latest\s+|newest\s+|recent\s+|captured\s+)?"
    r"(?:picture|photo|photograph|pic|image|selfie|screenshot)\b"
    r"|\b(?:open|show(?:\s+me)?|view|display|preview)\s+(?:last|latest|newest|recent)\s+"
    r"(?:picture|photo|photograph|pic|image|selfie|screenshot)\b"
    r"|\bopen\s+(?:it|this|that)\s+in\s+preview\b"
    r")",
    re.IGNORECASE,
)

_OPEN_IT_RE = re.compile(
    r"^(?:(?:can|could)\s+you\s+|please\s+|now\s+|and\s+)*(?:open|show(?:\s+me)?)\s+(?:it|this|that)$",
    re.IGNORECASE,
)

# Guard against hijacking window management or other apps during edit_photo
_WINDOW_GUARD_RE = re.compile(
    r"\b(?:window|windows|pane|tab|tabs|font|text|volume|brightness|dock|sidebar)\b",
    re.IGNORECASE,
)

_OTHER_APP_GUARD_RE = re.compile(
    r"\b(?:"
    r"google\s+chrome|chrome|safari|arc|firefox|brave(?:\s+browser)?|"
    r"apple\s+notes|notes|spotify|apple\s+music|music|slack|"
    r"visual\s+studio\s+code|vs\s*code|vscode|cursor|figma|"
    r"terminal|iterm2?|warp|finder|calendar|reminders|mail|"
    r"messages|imessage|linear|notion|obsidian|discord|telegram|"
    r"whatsapp|photos|calculator|keynote|pages|numbers|"
    r"activity\s+monitor|system\s+settings|system\s+preferences|settings|"
    r"photo\s*booth|photobooth"
    r")\b",
    re.IGNORECASE,
)

# Treat "zoom" as the Zoom videoconferencing app when NOT used as zoom in / zoom out
_ZOOM_APP_GUARD_RE = re.compile(
    r"(?:\bmake\s+zoom\s+(?:bigger|smaller|larger)\b|\b(?:in|on)\s+zoom\b|\bzoom\s+app\b)",
    re.IGNORECASE,
)

# Non-image nouns that should not trigger bare "save"
_NON_PHOTO_SAVE_GUARD_RE = re.compile(
    r"\b(?:reminder|event|note|bookmark|password|contact|draft|email|message|code|script)\b",
    re.IGNORECASE,
)

_EXPLICIT_EDIT_CONTEXT_RE = re.compile(
    r"\b(?:picture|photo|photograph|pic|image|preview|zoom|crop|rotate|save|fit\s+to\s+screen|actual\s+size)\b",
    re.IGNORECASE,
)

# Specific edit_photo patterns
_EDIT_FIT_TO_SCREEN_RE = re.compile(
    r"\b(?:fit(?:\s+(?:it|this|that|the\s+(?:photo|picture|image)))?\s+to\s+(?:the\s+)?screen|zoom\s+to\s+fit)\b",
    re.IGNORECASE,
)
_EDIT_ACTUAL_SIZE_RE = re.compile(
    r"\b(?:actual\s+size|original\s+size|reset\s+zoom|100\s*%|full\s+size)\b",
    re.IGNORECASE,
)
_EDIT_ZOOM_IN_RE = re.compile(
    r"(?:"
    r"\bzoom\s+in\b"
    r"|\bmake\s+(?:it|this|that|the\s+(?:photo|picture|image)|this\s+(?:photo|picture|image)|that\s+(?:photo|picture|image))\s+(?:a\s+(?:bit|little)\s+)?(?:bigger|larger)\b"
    r"|^(?:a\s+(?:bit|little)\s+)?(?:bigger|larger)$"
    r"|\b(?:enlarge|magnify)\s+(?:it|this|that|the\s+(?:photo|picture|image)|this\s+(?:photo|picture|image))\b"
    r")",
    re.IGNORECASE,
)
_EDIT_ZOOM_OUT_RE = re.compile(
    r"(?:"
    r"\bzoom\s+out\b"
    r"|\bmake\s+(?:it|this|that|the\s+(?:photo|picture|image)|this\s+(?:photo|picture|image)|that\s+(?:photo|picture|image))\s+(?:a\s+(?:bit|little)\s+)?smaller\b"
    r"|^(?:a\s+(?:bit|little)\s+)?smaller$"
    r"|\bshrink\s+(?:it|this|that|the\s+(?:photo|picture|image)|this\s+(?:photo|picture|image))\b"
    r")",
    re.IGNORECASE,
)
_EDIT_ROTATE_LEFT_RE = re.compile(
    r"(?:"
    r"\b(?:rotate|turn)\s+(?:(?:it|this|that|the\s+(?:photo|picture|image)|this\s+(?:photo|picture|image))\s+)?(?:left|counter[\s-]?clockwise)\b"
    r"|\b(?:rotate|turn)\s+(?:left|counter[\s-]?clockwise)\b"
    r")",
    re.IGNORECASE,
)
_EDIT_ROTATE_RIGHT_RE = re.compile(
    r"(?:"
    r"\b(?:rotate|turn)\s+(?:(?:it|this|that|the\s+(?:photo|picture|image)|this\s+(?:photo|picture|image))\s+)?(?:right|clockwise)\b"
    r"|\b(?:rotate|turn)\s+(?:right|clockwise)\b"
    r"|\brotate\s+(?:it|this|that|the\s+(?:photo|picture|image)|this\s+(?:photo|picture|image)|that\s+(?:photo|picture|image))\b"
    r"|^rotate$"
    r")",
    re.IGNORECASE,
)
_EDIT_CROP_RE = re.compile(
    r"(?:"
    r"\bcrop\s+(?:it|this|that|the\s+(?:photo|picture|image)|this\s+(?:photo|picture|image)|that\s+(?:photo|picture|image))\b"
    r"|\bcrop\s+(?:(?:it|this|that|the\s+(?:photo|picture|image))\s+)?"
    r"(?:a\s+(?:bit|little)|tighter|slightly|to\s+|into\s+|(?:the\s+)?(?:left|right|top|bottom|upper|lower)\s+half|square)"
    r"|^crop$"
    r")",
    re.IGNORECASE,
)
_EDIT_SAVE_RE = re.compile(
    r"(?:"
    r"\bsave\s+(?:it|this|that|changes|the\s+(?:photo|picture|image|file)|this\s+(?:photo|picture|image|file)|that\s+(?:photo|picture|image|file)|(?:photo|picture|image))\b"
    r"|^save$"
    r")",
    re.IGNORECASE,
)

# Photo Booth shutter button AX matching
_REF_PATTERN = re.compile(r"^e[1-9][0-9]*$")
_SHUTTER_LABEL_RE = re.compile(
    r"\b(?:take\s+(?:photo|picture|a\s+photo|a\s+picture)|shutter|capture\s+(?:photo|picture)|camera\s+shutter|snap)\b",
    re.IGNORECASE,
)
_SHUTTER_EXCLUDE_RE = re.compile(
    r"\b(?:video|movie|record|effects?|four|4-up|delete|trash|close|quit|share|export|cancel)\b",
    re.IGNORECASE,
)


# ---------------------------------------------------------------------------
# Intent Dataclass & Detector
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CameraWallpaperIntent:
    """Normalized intent for camera, Preview editing, and desktop wallpaper workflows."""

    action: str
    sub_action: str = ""
    spoken_ack: str = ""
    keys: tuple[str, ...] = ()
    target_app: str = ""
    raw_utterance: str = ""
    normalized_utterance: str = ""


def _normalize_utterance(utterance: str) -> str:
    if not isinstance(utterance, str):
        return ""
    cleaned = strip_invisible_and_control(utterance)[:MAX_UTTERANCE_CHARS]
    cleaned = _WHITESPACE_RE.sub(" ", cleaned).strip()
    cleaned = _TRAILING_PUNCT_RE.sub("", cleaned).strip()
    cleaned = _LEADING_WAKE_RE.sub("", cleaned).strip()
    cleaned = _TRAILING_POLITE_RE.sub("", cleaned).strip()
    cleaned = _TRAILING_PUNCT_RE.sub("", cleaned).strip()
    return cleaned.lower()


def _is_preview_front(front_app: str) -> bool:
    return str(front_app or "").strip().lower() == "preview"


def _is_photo_booth_front(front_app: str) -> bool:
    norm = str(front_app or "").strip().lower().replace(" ", "")
    return norm == "photobooth"


def _detect_edit_photo_sub_action(
    normalized: str,
    *,
    front_app: str,
    last_photo_path: str,
) -> str | None:
    if not normalized:
        return None
    if _WINDOW_GUARD_RE.search(normalized):
        return None
    if _OTHER_APP_GUARD_RE.search(normalized):
        return None
    if _ZOOM_APP_GUARD_RE.search(normalized):
        return None

    is_preview = _is_preview_front(front_app)
    has_last_photo = bool(str(last_photo_path or "").strip())
    has_explicit_kw = bool(_EXPLICIT_EDIT_CONTEXT_RE.search(normalized))
    has_edit_context = is_preview or has_last_photo or has_explicit_kw

    if _EDIT_FIT_TO_SCREEN_RE.search(normalized):
        return "fit_to_screen"
    if _EDIT_ACTUAL_SIZE_RE.search(normalized):
        return "actual_size"

    if _EDIT_ROTATE_LEFT_RE.search(normalized):
        if has_edit_context or "turn" in normalized:
            return "rotate_left"
    if _EDIT_ROTATE_RIGHT_RE.search(normalized):
        if has_edit_context or "turn" in normalized:
            return "rotate_right"

    if _EDIT_CROP_RE.search(normalized):
        return "crop"

    if _EDIT_SAVE_RE.search(normalized):
        if _NON_PHOTO_SAVE_GUARD_RE.search(normalized):
            return None
        if normalized == "save" and not (is_preview or has_last_photo):
            return None
        return "save"

    if _EDIT_ZOOM_IN_RE.search(normalized):
        if has_edit_context:
            return "zoom_in"
    if _EDIT_ZOOM_OUT_RE.search(normalized):
        if has_edit_context:
            return "zoom_out"

    return None


def detect_camera_wallpaper_intent(
    utterance: str,
    *,
    front_app: str = "",
    last_photo_path: str = "",
) -> CameraWallpaperIntent | None:
    """Detect camera, Preview edit, or wallpaper intent from a spoken utterance."""
    if not isinstance(utterance, str) or not utterance.strip():
        return None

    normalized = _normalize_utterance(utterance)
    if not normalized:
        return None

    # 1. Restore wallpaper (must precede set_wallpaper)
    if _RESTORE_WALLPAPER_RE.search(normalized):
        return CameraWallpaperIntent(
            action="restore_wallpaper",
            spoken_ack=ACK_RESTORE_WALLPAPER,
            raw_utterance=utterance,
            normalized_utterance=normalized,
        )

    # 2. Set wallpaper
    if _SET_WALLPAPER_RE.search(normalized):
        if _SET_WALLPAPER_RANDOM_RE.search(normalized):
            wp_sub_action = "random_wallpaper"
        elif _SET_WALLPAPER_NEXT_RE.search(normalized):
            wp_sub_action = "next_wallpaper"
        elif _SET_WALLPAPER_CHANGE_RE.search(normalized) and not _SET_WALLPAPER_PHOTO_REF_RE.search(
            normalized
        ):
            wp_sub_action = "change_wallpaper"
        else:
            wp_sub_action = "photo"
        return CameraWallpaperIntent(
            action="set_wallpaper",
            sub_action=wp_sub_action,
            spoken_ack=ACK_SET_WALLPAPER,
            raw_utterance=utterance,
            normalized_utterance=normalized,
        )

    # 3. Take photo
    if _TAKE_PHOTO_RE.search(normalized) or (
        normalized == "cheese" and _is_photo_booth_front(front_app)
    ):
        return CameraWallpaperIntent(
            action="take_photo",
            spoken_ack=ACK_TAKE_PHOTO,
            target_app="Photo Booth",
            raw_utterance=utterance,
            normalized_utterance=normalized,
        )

    # 4. Open camera / Photo Booth (must precede open_photo)
    if _OPEN_CAMERA_RE.search(normalized):
        return CameraWallpaperIntent(
            action="open_camera",
            spoken_ack=ACK_OPEN_CAMERA,
            target_app="Photo Booth",
            raw_utterance=utterance,
            normalized_utterance=normalized,
        )

    # 5. Open last / captured photo in Preview ("open it" only while the photo apps are front)
    if _OPEN_PHOTO_RE.search(normalized) or (
        _OPEN_IT_RE.search(normalized)
        and (_is_photo_booth_front(front_app) or _is_preview_front(front_app))
    ):
        return CameraWallpaperIntent(
            action="open_photo",
            spoken_ack=ACK_OPEN_PHOTO,
            target_app="Preview",
            raw_utterance=utterance,
            normalized_utterance=normalized,
        )

    # 6. Universal Preview / image edit shortcuts
    sub_action = _detect_edit_photo_sub_action(
        normalized,
        front_app=front_app,
        last_photo_path=last_photo_path,
    )
    if sub_action is not None:
        keys, spoken_ack = _EDIT_SPECS[sub_action]
        return CameraWallpaperIntent(
            action="edit_photo",
            sub_action=sub_action,
            spoken_ack=spoken_ack,
            keys=keys,
            target_app="Preview",
            raw_utterance=utterance,
            normalized_utterance=normalized,
        )

    return None


# ---------------------------------------------------------------------------
# Path Validation (Aikido-SAST-Clean)
# ---------------------------------------------------------------------------


def default_allowed_image_roots() -> tuple[pathlib.Path, ...]:
    """Return canonical allowed root directories for image & wallpaper paths."""
    raw_roots = [
        pathlib.Path.home(),
        *_SYSTEM_DESKTOP_PICTURE_ROOTS,
        pathlib.Path(tempfile.gettempdir()),
    ]
    resolved_roots: list[pathlib.Path] = []
    seen: set[str] = set()
    for root in raw_roots:
        try:
            canon = root.expanduser().resolve()
        except OSError:
            canon = root.expanduser()
        key = str(canon)
        if key not in seen:
            seen.add(key)
            resolved_roots.append(canon)
    return tuple(resolved_roots)


def default_bip_photos_dir() -> pathlib.Path:
    """Return Bip's own TCC-safe photos directory (`~/Pictures/Bip`)."""
    return pathlib.Path.home() / "Pictures" / "Bip"


def default_photo_search_dirs() -> tuple[pathlib.Path, ...]:
    """Return ordered directories to scan for newly captured or recent photos."""
    home = pathlib.Path.home()
    return (
        default_bip_photos_dir(),
        home / "Pictures" / "Photo Booth Library" / "Pictures",
        home / "Pictures" / "Screenshots",
        home / "Pictures",
        home / "Desktop",
        home / "Downloads",
    )


def _default_spotlight_photo_dirs() -> tuple[pathlib.Path, ...]:
    """Return strictly bounded user folders eligible for Spotlight image fallback."""
    home = pathlib.Path.home()
    return (
        home / "Pictures",
        home / "Desktop",
        home / "Downloads",
    )


def _should_skip_scan_subdir(name: str) -> bool:
    """Return True if a child directory should be skipped during bounded photo scan."""
    if not name or name.startswith("."):
        return True
    low = name.lower()
    if low in _SKIP_SCAN_DIR_NAMES:
        return True
    return low.endswith(_SKIP_SCAN_DIR_SUFFIXES)


def _is_screenshot_filename(name: str) -> bool:
    """Return True when a filename is a macOS screenshot (e.g. `Screenshot 2026-...png`)."""
    return pathlib.Path(str(name or "")).name.lower().startswith("screenshot")


def _is_dir_eperm(path: pathlib.Path) -> bool:
    """Return True if scanning `path` fails with macOS TCC `PermissionError`."""
    try:
        with os.scandir(path):
            return False
    except PermissionError:
        return True
    except OSError:
        return False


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


def validate_image_path(
    path: str | pathlib.Path,
    *,
    allowed_roots: Sequence[pathlib.Path] | None = None,
    allow_system_desktop_bundles: bool = False,
) -> pathlib.Path:
    """Validate an image file path strictly against traversal, symlink escapes, and extensions.

    Rejects:
      - empty paths, NUL bytes, CR/LF control chars
      - `..` path traversal segments
      - non-existent or non-regular files (directories, FIFOs, sockets, devices)
      - symlinks or paths resolving outside `allowed_roots`
      - extensions outside `ALLOWED_IMAGE_EXTENSIONS` (unless `allow_system_desktop_bundles`
        is True and the resolved file lives under macOS system Desktop Pictures directories)
    """
    raw_str = os.fspath(path)
    if not isinstance(raw_str, str) or not raw_str.strip():
        raise ValueError("Image path must be a non-empty string or Path")
    if "\x00" in raw_str or "\n" in raw_str or "\r" in raw_str:
        raise ValueError("Image path contains forbidden control or NUL characters")

    raw_path = pathlib.Path(raw_str)
    if ".." in raw_path.parts:
        raise ValueError(f"Path traversal segment '..' rejected: {raw_str!r}")

    try:
        expanded = raw_path.expanduser()
        resolved = expanded.resolve(strict=True)
    except OSError as exc:
        raise ValueError(f"Image path does not exist or cannot be resolved: {raw_str!r}") from exc

    try:
        st = resolved.stat()
    except OSError as exc:
        raise ValueError(f"Cannot stat image path: {resolved}") from exc

    if not stat.S_ISREG(st.st_mode):
        raise ValueError(f"Image path must be a regular file: {resolved}")

    roots = tuple(allowed_roots) if allowed_roots is not None else default_allowed_image_roots()
    if not any(_is_within_root(resolved, root) for root in roots):
        raise ValueError(f"Image path outside allowed roots: {resolved}")

    suffix = resolved.suffix.lower()
    if suffix not in ALLOWED_IMAGE_EXTENSIONS:
        in_system_desktop = allow_system_desktop_bundles and any(
            _is_within_root(resolved, sys_root) for sys_root in _SYSTEM_DESKTOP_PICTURE_ROOTS
        )
        if not (in_system_desktop and suffix in _SYSTEM_DESKTOP_EXTRA_EXTENSIONS):
            raise ValueError(f"Disallowed image extension {suffix!r} for path: {resolved}")

    return resolved


# ---------------------------------------------------------------------------
# Static Subprocess Execution (Zero Shell, Zero Interpolation)
# ---------------------------------------------------------------------------


def _run_static_osascript(
    script: str,
    *args: str,
    timeout: float = DEFAULT_OSASCRIPT_TIMEOUT_SEC,
) -> SubprocessResult:
    """Run strictly allowlisted static AppleScript via `/usr/bin/osascript` with fixed args."""
    if script not in _ALLOWED_OSASCRIPT_SOURCES:
        raise ValueError("Refused non-allowlisted AppleScript source")

    try:
        if len(args) == 0:
            proc = subprocess.run(
                ["/usr/bin/osascript", "-e", script],
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        elif len(args) == 1:
            proc = subprocess.run(
                ["/usr/bin/osascript", "-e", script, "--", args[0]],
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        elif len(args) == 2:
            proc = subprocess.run(
                ["/usr/bin/osascript", "-e", script, "--", args[0], args[1]],
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        else:
            raise ValueError(f"Unexpected AppleScript argument count: {len(args)}")
        return (
            int(proc.returncode),
            str(proc.stdout or "").strip(),
            str(proc.stderr or "").strip(),
        )
    except subprocess.TimeoutExpired:
        return (124, "", "osascript timed out")
    except OSError as exc:
        return (1, "", str(exc))


def _run_static_open_preview(
    safe_image_path: pathlib.Path,
    *,
    timeout: float = DEFAULT_OPEN_TIMEOUT_SEC,
) -> SubprocessResult:
    """Open a pre-validated image file in Preview via `/usr/bin/open -a Preview -- <path>`."""
    try:
        proc = subprocess.run(
            ["/usr/bin/open", "-a", "Preview", "--", str(safe_image_path)],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return (
            int(proc.returncode),
            str(proc.stdout or "").strip(),
            str(proc.stderr or "").strip(),
        )
    except subprocess.TimeoutExpired:
        return (124, "", "open Preview timed out")
    except OSError as exc:
        return (1, "", str(exc))


def _run_static_sips_to_png(
    src_path: pathlib.Path,
    dst_path: pathlib.Path,
    *,
    timeout: float = DEFAULT_SIPS_TIMEOUT_SEC,
) -> SubprocessResult:
    """Convert an image file to PNG using `/usr/bin/sips` (zero shell)."""
    try:
        proc = subprocess.run(
            [
                "/usr/bin/sips",
                "-s",
                "format",
                "png",
                str(src_path),
                "--out",
                str(dst_path),
            ],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return (
            int(proc.returncode),
            str(proc.stdout or "").strip(),
            str(proc.stderr or "").strip(),
        )
    except subprocess.TimeoutExpired:
        return (124, "", "sips timed out")
    except OSError as exc:
        return (1, "", str(exc))


def _run_static_mdfind_images(
    onlyin_dir: pathlib.Path,
    *,
    timeout: float = DEFAULT_SPOTLIGHT_TIMEOUT_SEC,
) -> SubprocessResult:
    """Query Spotlight for images strictly inside `onlyin_dir` (zero shell)."""
    try:
        proc = subprocess.run(
            [
                "/usr/bin/mdfind",
                "-onlyin",
                str(onlyin_dir),
                'kMDItemContentTypeTree == "public.image"',
            ],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return (
            int(proc.returncode),
            str(proc.stdout or "").strip(),
            str(proc.stderr or "").strip(),
        )
    except subprocess.TimeoutExpired:
        return (124, "", "mdfind timed out")
    except OSError as exc:
        return (1, "", str(exc))


def _run_static_pgrep_photo_booth(*, timeout: float = 2.0) -> SubprocessResult:
    """Check whether Photo Booth is running via `/usr/bin/pgrep -x` (zero shell)."""
    try:
        proc = subprocess.run(
            ["/usr/bin/pgrep", "-x", "Photo Booth"],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return (
            int(proc.returncode),
            str(proc.stdout or "").strip(),
            str(proc.stderr or "").strip(),
        )
    except subprocess.TimeoutExpired:
        return (124, "", "pgrep timed out")
    except OSError as exc:
        return (1, "", str(exc))


def _invoke_custom_runner(
    runner: CommandRunner,
    argv: tuple[str, ...],
    timeout: float,
) -> SubprocessResult:
    """Invoke an injected sync runner accepting `(argv, timeout)` or `(argv,)`."""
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
            int(getattr(res, "returncode")),
            str(getattr(res, "stdout") or "").strip(),
            str(getattr(res, "stderr") or "").strip(),
        )
    rc, out, err = res
    return (int(rc), str(out or "").strip(), str(err or "").strip())


# ---------------------------------------------------------------------------
# Native macOS Wallpaper & Photo Manager
# ---------------------------------------------------------------------------


class WallpaperManager:
    """Safe macOS wallpaper backup/set/restore and recent-photo state manager."""

    def __init__(
        self,
        state_dir: pathlib.Path | None = None,
        *,
        runner: CommandRunner | None = None,
        allowed_roots: Sequence[pathlib.Path] | None = None,
        timeout_sec: float = DEFAULT_OSASCRIPT_TIMEOUT_SEC,
    ) -> None:
        self._runner = runner
        self._timeout_sec = float(timeout_sec)
        self._state_dir = self._resolve_state_dir(state_dir)
        self._allowed_roots = (
            tuple(allowed_roots) if allowed_roots is not None else default_allowed_image_roots()
        )

    @property
    def uses_custom_runner(self) -> bool:
        return self._runner is not None

    @property
    def state_dir(self) -> pathlib.Path:
        return self._state_dir

    @property
    def backup_path(self) -> pathlib.Path:
        return self._state_dir / "previous_wallpaper.json"

    @property
    def last_photo_state_path(self) -> pathlib.Path:
        return self._state_dir / "last_photo.json"

    @property
    def allowed_roots(self) -> tuple[pathlib.Path, ...]:
        return self._allowed_roots

    @property
    def restore_allowed_roots(self) -> tuple[pathlib.Path, ...]:
        combined: list[pathlib.Path] = list(self._allowed_roots)
        for sys_root in _SYSTEM_DESKTOP_PICTURE_ROOTS:
            if sys_root not in combined:
                combined.append(sys_root)
        return tuple(combined)

    @staticmethod
    def _resolve_state_dir(state_dir: pathlib.Path | None) -> pathlib.Path:
        home_root = pathlib.Path.home().resolve()
        tmp_root = pathlib.Path(tempfile.gettempdir()).resolve()
        if state_dir is None:
            candidate = pathlib.Path.home() / ".config" / "bip"
            allowed_state_roots = (home_root,)
        else:
            raw_str = os.fspath(state_dir)
            if not raw_str or "\x00" in raw_str or "\n" in raw_str or "\r" in raw_str:
                raise ValueError("Invalid state_dir path")
            raw_path = pathlib.Path(raw_str)
            if ".." in raw_path.parts:
                raise ValueError(f"Path traversal rejected in state_dir: {raw_str!r}")
            candidate = raw_path.expanduser()
            allowed_state_roots = (home_root, tmp_root)

        resolved = candidate.resolve()
        if not any(_is_within_root(resolved, root) for root in allowed_state_roots):
            raise ValueError(f"state_dir must stay within $HOME or temp directory: {resolved}")
        return resolved

    def _ensure_state_dir(self) -> pathlib.Path:
        if self._state_dir.is_symlink():
            raise ValueError(f"Refusing symlinked state_dir: {self._state_dir}")
        self._state_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(self._state_dir, 0o700)  # nosemgrep: python.lang.security.audit.insecure-file-permissions.insecure-file-permissions - 0o700 owner-only private dir
        return self._state_dir

    def _write_json_atomic(self, target: pathlib.Path, payload: Mapping[str, Any]) -> None:
        self._ensure_state_dir()
        if target.is_symlink():
            raise ValueError(f"Refusing to write through symlink: {target}")
        if not _is_within_root(target.resolve(strict=False), self._state_dir):
            raise ValueError(f"State file escapes state_dir: {target}")

        encoded = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
        fd, tmp_name = tempfile.mkstemp(prefix=".bip-tmp-", dir=str(self._state_dir))
        tmp_path = pathlib.Path(tmp_name)
        try:
            os.chmod(tmp_path, 0o600)
            with os.fdopen(fd, "wb") as handle:
                handle.write(encoded)
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(tmp_path, 0o600)
            os.replace(tmp_path, target)
            os.chmod(target, 0o600)
        except Exception:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise

    def _read_json_file(self, target: pathlib.Path) -> dict[str, Any] | None:
        if not target.exists():
            return None
        if target.is_symlink():
            raise ValueError(f"Refusing symlinked state file: {target}")
        if not _is_within_root(target.resolve(strict=True), self._state_dir):
            raise ValueError(f"State file escapes state_dir: {target}")
        try:
            raw = target.read_text(encoding="utf-8")
            parsed = json.loads(raw)
        except (OSError, json.JSONDecodeError):
            return None
        return parsed if isinstance(parsed, dict) else None

    def _run_osascript(self, script: str, *args: str) -> SubprocessResult:
        if script not in _ALLOWED_OSASCRIPT_SOURCES:
            raise ValueError("Refused non-allowlisted AppleScript source")
        if self._runner is not None:
            argv: tuple[str, ...]
            if len(args) == 0:
                argv = ("/usr/bin/osascript", "-e", script)
            elif len(args) == 1:
                argv = ("/usr/bin/osascript", "-e", script, "--", args[0])
            elif len(args) == 2:
                argv = ("/usr/bin/osascript", "-e", script, "--", args[0], args[1])
            else:
                raise ValueError(f"Unexpected AppleScript argument count: {len(args)}")
            return _invoke_custom_runner(self._runner, argv, self._timeout_sec)
        return _run_static_osascript(script, *args, timeout=self._timeout_sec)

    def open_in_preview(self, image_path: str | pathlib.Path) -> dict[str, Any]:
        """Validate and open an image in Preview using static `/usr/bin/open -a Preview --`."""
        safe_path = validate_image_path(image_path, allowed_roots=self._allowed_roots)
        if self._runner is not None:
            argv = ("/usr/bin/open", "-a", "Preview", "--", str(safe_path))
            rc, out, err = _invoke_custom_runner(self._runner, argv, DEFAULT_OPEN_TIMEOUT_SEC)
        else:
            rc, out, err = _run_static_open_preview(safe_path, timeout=DEFAULT_OPEN_TIMEOUT_SEC)
        return {
            "ok": rc == 0,
            "path": str(safe_path),
            "stdout": out,
            "error": err if rc != 0 else "",
        }

    def get_current_wallpapers(self) -> list[str]:
        """Return POSIX paths of the current wallpaper for every macOS desktop."""
        rc, out, _err = self._run_osascript(_GET_WALLPAPERS_AS)
        if rc != 0 or not out:
            return []
        paths: list[str] = []
        for raw_line in out.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            # Also handle comma-separated fallback if a mock returns AppleScript list format
            if line.startswith("/"):
                paths.append(line)
        return paths

    def _load_active_backup(self) -> list[str] | None:
        data = self._read_json_file(self.backup_path)
        if not data:
            return None
        wallpapers = data.get("wallpapers")
        if not isinstance(wallpapers, list):
            return None
        cleaned = [
            str(item).strip()
            for item in wallpapers
            if isinstance(item, str) and item.strip()
        ]
        return cleaned if cleaned else None

    @property
    def _macos_wallpaper_index_plist(self) -> pathlib.Path:
        return (
            pathlib.Path.home()
            / "Library"
            / "Application Support"
            / "com.apple.wallpaper"
            / "Store"
            / "Index.plist"
        )

    @property
    def _index_plist_backup_path(self) -> pathlib.Path:
        return self._state_dir / "previous_wallpaper_index.plist"

    def _reload_wallpaper_agent(self) -> None:
        """Restart macOS WallpaperAgent so restored Index.plist takes effect immediately."""
        if self._runner is not None:
            return
        try:
            subprocess.run(
                ["/usr/bin/killall", "WallpaperAgent"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=3.0,
                check=False,
            )
        except Exception:
            pass

    def find_system_wallpaper(
        self,
        exclude_paths: Sequence[str | pathlib.Path] | None = None,
        *,
        mode: str = "next_wallpaper",
        system_dirs: Sequence[pathlib.Path] | None = None,
    ) -> pathlib.Path | None:
        """Find a valid static macOS Desktop Picture (.heic/.jpg/.png) different from current."""
        dirs = (
            tuple(system_dirs)
            if system_dirs is not None
            else _SYSTEM_DESKTOP_PICTURE_ROOTS
        )
        validation_roots = list(self.restore_allowed_roots)
        for d in dirs:
            try:
                rd = pathlib.Path(d).expanduser().resolve()
                if rd not in validation_roots:
                    validation_roots.append(rd)
            except OSError:
                continue

        excluded_resolved: set[str] = set()
        excluded_names: set[str] = set()
        for raw_ex in exclude_paths or ():
            ex_str = str(raw_ex or "").strip()
            if not ex_str:
                continue
            excluded_resolved.add(ex_str)
            excluded_names.add(pathlib.Path(ex_str).name.casefold())
            try:
                ex_res = str(pathlib.Path(ex_str).expanduser().resolve())
                excluded_resolved.add(ex_res)
                excluded_names.add(pathlib.Path(ex_res).name.casefold())
            except OSError:
                pass

        all_candidates: list[pathlib.Path] = []
        seen_paths: set[str] = set()
        for directory in dirs:
            try:
                root_path = pathlib.Path(directory).expanduser()
                if not root_path.exists() or not root_path.is_dir():
                    continue
            except (PermissionError, OSError):
                continue

            entries_seen = 0
            queue: list[tuple[pathlib.Path, int]] = [(root_path, 0)]
            while queue and entries_seen < MAX_SCAN_ENTRIES_PER_DIR:
                current_dir, depth = queue.pop(0)
                try:
                    with os.scandir(current_dir) as it:
                        for entry in it:
                            entries_seen += 1
                            if entries_seen > MAX_SCAN_ENTRIES_PER_DIR:
                                break
                            if entry.name.startswith("."):
                                continue
                            try:
                                is_subdir = entry.is_dir(follow_symlinks=False)
                            except (PermissionError, OSError):
                                continue
                            if is_subdir:
                                if depth < MAX_SCAN_DEPTH and not _should_skip_scan_subdir(
                                    entry.name
                                ):
                                    queue.append((pathlib.Path(entry.path), depth + 1))
                                continue

                            suffix = pathlib.Path(entry.name).suffix.lower()
                            if suffix not in _SYSTEM_STATIC_WALLPAPER_EXTENSIONS:
                                continue
                            try:
                                safe_file = validate_image_path(
                                    entry.path,
                                    allowed_roots=validation_roots,
                                )
                            except (ValueError, PermissionError, OSError):
                                continue
                            key = str(safe_file)
                            if key not in seen_paths:
                                seen_paths.add(key)
                                all_candidates.append(safe_file)
                except (PermissionError, OSError):
                    continue

        if not all_candidates:
            return None

        all_candidates.sort(key=lambda p: (p.name.casefold(), str(p)))

        def _is_excluded(p: pathlib.Path) -> bool:
            return str(p) in excluded_resolved or p.name.casefold() in excluded_names

        different = [p for p in all_candidates if not _is_excluded(p)]
        if not different:
            return None

        if mode == "random_wallpaper" and len(different) > 1:
            return secrets.choice(different)

        # Cycle cleanly to the next wallpaper after the current one in sorted order
        for idx, cand in enumerate(all_candidates):
            if _is_excluded(cand):
                for offset in range(1, len(all_candidates)):
                    nxt = all_candidates[(idx + offset) % len(all_candidates)]
                    if not _is_excluded(nxt):
                        return nxt
                break

        return different[0]

    def set_wallpaper(
        self,
        image_path: str | pathlib.Path,
        *,
        allow_system_desktop: bool = False,
    ) -> dict[str, Any]:
        """Validate `image_path`, preserve original wallpaper backup once, and apply wallpaper."""
        roots = self.restore_allowed_roots if allow_system_desktop else self._allowed_roots
        safe_path = validate_image_path(image_path, allowed_roots=roots)

        existing_data = self._read_json_file(self.backup_path)
        existing_backup = self._load_active_backup()
        backup_saved = False
        if existing_data is not None:
            previous_wallpapers = existing_backup or []
        else:
            previous_wallpapers = self.get_current_wallpapers()
            index_backup_str = ""
            was_system_default = False
            if self._runner is None:
                index_src = self._macos_wallpaper_index_plist
                if index_src.is_file() and not index_src.is_symlink():
                    try:
                        self._ensure_state_dir()
                        raw_plist = index_src.read_bytes()
                        fd, tmp_p = tempfile.mkstemp(prefix=".bip-wp-", dir=str(self._state_dir))
                        tmp_path = pathlib.Path(tmp_p)
                        try:
                            os.chmod(tmp_path, 0o600)
                            with os.fdopen(fd, "wb") as fh:
                                fh.write(raw_plist)
                                fh.flush()
                                os.fsync(fh.fileno())
                            os.chmod(tmp_path, 0o600)
                            os.replace(tmp_path, self._index_plist_backup_path)
                            os.chmod(self._index_plist_backup_path, 0o600)
                            index_backup_str = str(self._index_plist_backup_path)
                        except Exception:
                            tmp_path.unlink(missing_ok=True)
                    except OSError:
                        index_backup_str = ""
                elif not previous_wallpapers:
                    was_system_default = True

            if previous_wallpapers or index_backup_str or was_system_default:
                self._write_json_atomic(
                    self.backup_path,
                    {
                        "version": 2,
                        "saved_at": time.time(),
                        "wallpapers": previous_wallpapers,
                        "index_plist_backup": index_backup_str,
                        "was_system_default": was_system_default,
                    },
                )
                backup_saved = True

        rc, _out, err = self._run_osascript(_SET_WALLPAPER_AS, str(safe_path))
        if rc != 0:
            return {
                "ok": False,
                "image_path": str(safe_path),
                "backup_saved": backup_saved,
                "previous_wallpapers": list(previous_wallpapers),
                "error": err or f"osascript exited with code {rc}",
            }

        return {
            "ok": True,
            "image_path": str(safe_path),
            "backup_saved": backup_saved,
            "previous_wallpapers": list(previous_wallpapers),
        }

    def restore_wallpaper(self) -> dict[str, Any]:
        """Validate and restore original desktop wallpaper(s) from `previous_wallpaper.json`."""
        if not self.backup_path.exists():
            return {
                "ok": False,
                "restored": [],
                "error": "No saved wallpaper backup found",
            }

        raw_data = self._read_json_file(self.backup_path) or {}
        saved = self._load_active_backup()
        index_backup = str(raw_data.get("index_plist_backup") or "").strip()
        was_system_default = bool(raw_data.get("was_system_default", False))

        # 1. Exact macOS Sequoia/Tahoe Index.plist restore (preserves Aerial/Dynamic wallpapers!)
        if self._runner is None and index_backup:
            bp = pathlib.Path(index_backup)
            if (
                bp.is_file()
                and not bp.is_symlink()
                and _is_within_root(bp.resolve(strict=True), self._state_dir)
            ):
                try:
                    dst = self._macos_wallpaper_index_plist
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    dst.write_bytes(bp.read_bytes())
                    self._reload_wallpaper_agent()
                    bp.unlink(missing_ok=True)
                    self.backup_path.unlink(missing_ok=True)
                    return {"ok": True, "restored": [str(dst)]}
                except OSError:
                    pass

        # 2. macOS Tahoe built-in Aerial default restore when Index.plist did not exist prior
        if self._runner is None and was_system_default and not saved:
            try:
                self._macos_wallpaper_index_plist.unlink(missing_ok=True)
                self._reload_wallpaper_agent()
                self.backup_path.unlink(missing_ok=True)
                return {"ok": True, "restored": ["macOS System Default"]}
            except OSError as exc:
                return {"ok": False, "restored": [], "error": str(exc)}

        if not saved:
            return {
                "ok": False,
                "restored": [],
                "error": "Saved wallpaper backup is empty or invalid",
            }

        validated: list[pathlib.Path] = [
            validate_image_path(
                raw_item,
                allowed_roots=self.restore_allowed_roots,
                allow_system_desktop_bundles=True,
            )
            for raw_item in saved
        ]

        restored_paths: list[str] = []
        if len(validated) == 1 or len({str(p) for p in validated}) == 1:
            target_path = validated[0]
            rc, _out, err = self._run_osascript(_SET_WALLPAPER_AS, str(target_path))
            if rc != 0:
                return {
                    "ok": False,
                    "restored": [],
                    "error": err or f"osascript exited with code {rc}",
                }
            restored_paths = [str(p) for p in validated]
        else:
            for idx, target_path in enumerate(validated, start=1):
                rc, _out, err = self._run_osascript(
                    _SET_DESKTOP_WALLPAPER_AS,
                    str(idx),
                    str(target_path),
                )
                if rc != 0:
                    return {
                        "ok": False,
                        "restored": restored_paths,
                        "error": err or f"osascript exited with code {rc} on desktop {idx}",
                    }
                restored_paths.append(str(target_path))

        self.backup_path.unlink(missing_ok=True)
        return {
            "ok": True,
            "restored": restored_paths,
        }

    def save_last_photo(self, path: str | pathlib.Path) -> pathlib.Path:
        """Validate and persist the most recently captured/opened photo path (`0o600`)."""
        safe_path = validate_image_path(path, allowed_roots=self._allowed_roots)
        self._write_json_atomic(
            self.last_photo_state_path,
            {
                "version": 1,
                "path": str(safe_path),
                "saved_at": time.time(),
            },
        )
        return safe_path

    def load_last_photo(self) -> pathlib.Path | None:
        """Load and re-validate the last captured/opened photo path if it still exists."""
        try:
            data = self._read_json_file(self.last_photo_state_path)
        except ValueError:
            return None
        if not data:
            return None
        raw = data.get("path")
        if not isinstance(raw, str) or not raw.strip():
            return None
        try:
            return validate_image_path(raw, allowed_roots=self._allowed_roots)
        except ValueError:
            return None

    def _resolve_dest_dir(self, dest_dir: pathlib.Path | None) -> pathlib.Path:
        candidate_raw = default_bip_photos_dir() if dest_dir is None else pathlib.Path(dest_dir)
        raw_str = os.fspath(candidate_raw)
        if not raw_str or "\x00" in raw_str or "\n" in raw_str or "\r" in raw_str:
            raise ValueError("Invalid destination directory path")
        if ".." in candidate_raw.parts:
            raise ValueError(f"Path traversal rejected in dest_dir: {raw_str!r}")
        expanded = candidate_raw.expanduser()
        if expanded.is_symlink():
            raise ValueError(f"Refusing symlinked destination directory: {expanded}")
        resolved = expanded.resolve()
        if not any(_is_within_root(resolved, root) for root in self._allowed_roots):
            raise ValueError(f"Destination directory outside allowed roots: {resolved}")
        resolved.mkdir(parents=True, exist_ok=True)
        return resolved

    @staticmethod
    def _allocate_photo_path(resolved_dir: pathlib.Path, *, ext: str = ".png") -> pathlib.Path:
        suffix = ext.lower() if ext.startswith(".") else f".{ext.lower()}"
        if suffix not in ALLOWED_IMAGE_EXTENSIONS:
            raise ValueError(f"Disallowed image extension {suffix!r}")
        now = time.time()
        stamp = time.strftime("%Y%m%d_%H%M%S", time.localtime(now))
        millis = int((now % 1.0) * 1000)
        base = f"bip_photo_{stamp}_{millis:03d}"
        candidate = resolved_dir / f"{base}{suffix}"
        counter = 1
        while candidate.exists():
            candidate = resolved_dir / f"{base}_{counter}{suffix}"
            counter += 1
        return candidate

    def is_photo_booth_running(self) -> bool:
        """Return True if the Photo Booth process is currently running."""
        if self._runner is not None:
            try:
                rc, _out, _err = _invoke_custom_runner(
                    self._runner,
                    ("/usr/bin/pgrep", "-x", "Photo Booth"),
                    2.0,
                )
                return rc == 0
            except Exception:
                return False
        rc, _out, _err = _run_static_pgrep_photo_booth(timeout=2.0)
        return rc == 0

    def save_image_bytes(
        self,
        image_bytes: bytes,
        *,
        dest_dir: pathlib.Path | None = None,
        ext: str = ".png",
    ) -> pathlib.Path | None:
        """Atomically save raw image bytes to `dest_dir` (default `~/Pictures/Bip`)."""
        if not isinstance(image_bytes, (bytes, bytearray)) or len(image_bytes) == 0:
            return None
        resolved_dir = self._resolve_dest_dir(dest_dir)
        target_path = self._allocate_photo_path(resolved_dir, ext=ext)
        fd, tmp_name = tempfile.mkstemp(prefix=".bip-img-", dir=str(resolved_dir))
        tmp_path = pathlib.Path(tmp_name)
        try:
            os.chmod(tmp_path, 0o600)
            with os.fdopen(fd, "wb") as handle:
                handle.write(image_bytes)
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(tmp_path, 0o600)
            os.replace(tmp_path, target_path)
            os.chmod(target_path, 0o600)
        except Exception:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise
        return validate_image_path(target_path, allowed_roots=self._allowed_roots)

    def save_clipboard_image(
        self,
        dest_dir: pathlib.Path | None = None,
    ) -> pathlib.Path | None:
        """Save macOS clipboard PNG/TIFF image cleanly to `dest_dir` (`~/Pictures/Bip`)."""
        resolved_dir = self._resolve_dest_dir(dest_dir)
        target_path = self._allocate_photo_path(resolved_dir, ext=".png")

        rc, out, _err = self._run_osascript(_SAVE_CLIPBOARD_PNG_AS, str(target_path))
        if rc != 0:
            try:
                target_path.unlink(missing_ok=True)
            except OSError:
                pass
            return None

        try:
            if (
                not target_path.exists()
                or target_path.is_symlink()
                or not target_path.is_file()
                or target_path.stat().st_size == 0
            ):
                target_path.unlink(missing_ok=True)
                return None
        except OSError:
            return None

        if out.strip().lower() == "tiff":
            tiff_path = target_path.with_suffix(".tiff")
            try:
                os.replace(target_path, tiff_path)
                if self._runner is not None:
                    sips_rc, _sips_out, _sips_err = _invoke_custom_runner(
                        self._runner,
                        (
                            "/usr/bin/sips",
                            "-s",
                            "format",
                            "png",
                            str(tiff_path),
                            "--out",
                            str(target_path),
                        ),
                        DEFAULT_SIPS_TIMEOUT_SEC,
                    )
                else:
                    sips_rc, _sips_out, _sips_err = _run_static_sips_to_png(
                        tiff_path,
                        target_path,
                        timeout=DEFAULT_SIPS_TIMEOUT_SEC,
                    )
            finally:
                try:
                    tiff_path.unlink(missing_ok=True)
                except OSError:
                    pass

            if sips_rc != 0:
                try:
                    target_path.unlink(missing_ok=True)
                except OSError:
                    pass
                return None

            try:
                if (
                    not target_path.exists()
                    or target_path.is_symlink()
                    or not target_path.is_file()
                    or target_path.stat().st_size == 0
                ):
                    target_path.unlink(missing_ok=True)
                    return None
            except OSError:
                return None

        try:
            os.chmod(target_path, 0o600)
        except OSError:
            pass

        try:
            return validate_image_path(target_path, allowed_roots=self._allowed_roots)
        except ValueError:
            try:
                target_path.unlink(missing_ok=True)
            except OSError:
                pass
            return None

    def _find_newest_photo_via_spotlight(
        self,
        *,
        since_mtime: float = 0.0,
        spotlight_dirs: Sequence[pathlib.Path] | None = None,
        prefer_non_screenshots: bool = False,
        prefer_screenshots: bool = False,
    ) -> pathlib.Path | None:
        """Spotlight fallback strictly scoped to ~/Pictures, ~/Desktop, ~/Downloads."""
        dirs = (
            tuple(spotlight_dirs)
            if spotlight_dirs is not None
            else _default_spotlight_photo_dirs()
        )
        best_path: pathlib.Path | None = None
        best_mtime: float = float(since_mtime)
        best_non_ss_path: pathlib.Path | None = None
        best_non_ss_mtime: float = float(since_mtime)
        best_ss_path: pathlib.Path | None = None
        best_ss_mtime: float = float(since_mtime)

        for directory in dirs:
            try:
                dir_path = pathlib.Path(directory).expanduser()
                if not dir_path.exists() or not dir_path.is_dir():
                    continue
                resolved_dir = dir_path.resolve()
            except OSError:
                continue

            if self._runner is not None:
                rc, out, _err = _invoke_custom_runner(
                    self._runner,
                    (
                        "/usr/bin/mdfind",
                        "-onlyin",
                        str(resolved_dir),
                        'kMDItemContentTypeTree == "public.image"',
                    ),
                    DEFAULT_SPOTLIGHT_TIMEOUT_SEC,
                )
            else:
                rc, out, _err = _run_static_mdfind_images(
                    resolved_dir,
                    timeout=DEFAULT_SPOTLIGHT_TIMEOUT_SEC,
                )
            if rc != 0 or not out:
                continue

            seen = 0
            for raw_line in out.splitlines():
                seen += 1
                if seen > MAX_SCAN_ENTRIES_PER_DIR:
                    break
                candidate_str = raw_line.strip()
                if not candidate_str:
                    continue
                cand_path = pathlib.Path(candidate_str)
                try:
                    rel_parts = cand_path.relative_to(resolved_dir).parts
                except ValueError:
                    rel_parts = cand_path.parts
                if any(
                    _should_skip_scan_subdir(part) for part in rel_parts[:-1]
                ) or (rel_parts and rel_parts[-1].startswith(".")):
                    continue
                if cand_path.suffix.lower() not in ALLOWED_IMAGE_EXTENSIONS:
                    continue
                try:
                    safe_file = validate_image_path(
                        cand_path,
                        allowed_roots=self._allowed_roots,
                    )
                    if not _is_within_root(safe_file, resolved_dir):
                        continue
                    st = safe_file.stat()
                except (ValueError, OSError):
                    continue
                if since_mtime > 0.0 and st.st_mtime <= since_mtime:
                    continue
                if best_path is None or st.st_mtime > best_mtime:
                    best_path = safe_file
                    best_mtime = st.st_mtime
                if _is_screenshot_filename(safe_file.name):
                    if best_ss_path is None or st.st_mtime > best_ss_mtime:
                        best_ss_path = safe_file
                        best_ss_mtime = st.st_mtime
                else:
                    if best_non_ss_path is None or st.st_mtime > best_non_ss_mtime:
                        best_non_ss_path = safe_file
                        best_non_ss_mtime = st.st_mtime

        if prefer_non_screenshots and best_non_ss_path is not None:
            return best_non_ss_path
        if prefer_screenshots and best_ss_path is not None:
            return best_ss_path
        return best_path

    def find_newest_photo(
        self,
        *,
        search_dirs: Sequence[pathlib.Path] | None = None,
        since_mtime: float = 0.0,
        max_depth: int = MAX_SCAN_DEPTH,
        use_spotlight: bool = True,
        prefer_non_screenshots: bool = False,
        prefer_screenshots: bool = False,
    ) -> pathlib.Path | None:
        """Scan photo directories (bounded up to depth 2, TCC-safe) for newest allowed image."""
        dirs = tuple(search_dirs) if search_dirs is not None else default_photo_search_dirs()
        depth_limit = max(0, int(max_depth))
        best_path: pathlib.Path | None = None
        best_mtime: float = float(since_mtime)
        best_non_ss_path: pathlib.Path | None = None
        best_non_ss_mtime: float = float(since_mtime)
        best_ss_path: pathlib.Path | None = None
        best_ss_mtime: float = float(since_mtime)

        for directory in dirs:
            try:
                root_path = pathlib.Path(directory).expanduser()
                if not root_path.exists() or not root_path.is_dir():
                    continue
            except (PermissionError, OSError):
                continue

            entries_seen = 0
            queue: list[tuple[pathlib.Path, int]] = [(root_path, 0)]
            while queue and entries_seen < MAX_SCAN_ENTRIES_PER_DIR:
                current_dir, depth = queue.pop(0)
                try:
                    with os.scandir(current_dir) as it:
                        for entry in it:
                            entries_seen += 1
                            if entries_seen > MAX_SCAN_ENTRIES_PER_DIR:
                                break
                            if entry.name.startswith("."):
                                continue
                            try:
                                is_subdir = entry.is_dir(follow_symlinks=False)
                            except (PermissionError, OSError):
                                continue
                            if is_subdir:
                                if depth < depth_limit and not _should_skip_scan_subdir(
                                    entry.name
                                ):
                                    queue.append((pathlib.Path(entry.path), depth + 1))
                                continue

                            suffix = pathlib.Path(entry.name).suffix.lower()
                            if suffix not in ALLOWED_IMAGE_EXTENSIONS:
                                continue
                            try:
                                safe_file = validate_image_path(
                                    entry.path,
                                    allowed_roots=self._allowed_roots,
                                )
                                st = safe_file.stat()
                            except (ValueError, PermissionError, OSError):
                                continue
                            if since_mtime > 0.0 and st.st_mtime <= since_mtime:
                                continue
                            if best_path is None or st.st_mtime > best_mtime:
                                best_path = safe_file
                                best_mtime = st.st_mtime
                            if _is_screenshot_filename(safe_file.name):
                                if best_ss_path is None or st.st_mtime > best_ss_mtime:
                                    best_ss_path = safe_file
                                    best_ss_mtime = st.st_mtime
                            else:
                                if best_non_ss_path is None or st.st_mtime > best_non_ss_mtime:
                                    best_non_ss_path = safe_file
                                    best_non_ss_mtime = st.st_mtime
                except (PermissionError, OSError):
                    continue

        chosen: pathlib.Path | None
        if prefer_non_screenshots:
            chosen = best_non_ss_path
        elif prefer_screenshots:
            chosen = best_ss_path
        else:
            chosen = best_path

        if (
            chosen is None
            and use_spotlight
            and self._runner is None
            and search_dirs is None
        ):
            spot = self._find_newest_photo_via_spotlight(
                since_mtime=since_mtime,
                prefer_non_screenshots=prefer_non_screenshots,
                prefer_screenshots=prefer_screenshots,
            )
            if spot is not None:
                chosen = spot

        return chosen if chosen is not None else best_path


# ---------------------------------------------------------------------------
# AX Shutter Helper & Async Executor
# ---------------------------------------------------------------------------


def _extract_elements_and_app(snapshot: Any) -> tuple[str, list[Any]]:
    if snapshot is None:
        return "", []
    if isinstance(snapshot, Mapping):
        front_app = str(snapshot.get("front_app") or snapshot.get("active_app") or "")
        raw_elements = snapshot.get("elements")
        if raw_elements is None:
            raw_elements = snapshot.get("screen_elements") or ()
    else:
        front_app = str(
            getattr(snapshot, "front_app", "") or getattr(snapshot, "active_app", "") or ""
        )
        raw_elements = getattr(snapshot, "elements", None)
        if raw_elements is None:
            raw_elements = getattr(snapshot, "screen_elements", ()) or ()
    sanitized, _ = sanitize_screen_elements(raw_elements)
    return front_app.strip(), sanitized


def find_shutter_button_ref(snapshot: Any) -> str | None:
    """Find a visible Photo Booth shutter button ref (`eN`) in a sanitized AX snapshot."""
    _front_app, elements = _extract_elements_and_app(snapshot)
    for el in elements:
        ref = str(getattr(el, "ref", "") or "").strip()
        if not _REF_PATTERN.fullmatch(ref):
            continue
        role = str(getattr(el, "role", "") or "").strip().lower()
        title = str(getattr(el, "title", "") or "").strip()
        value = str(getattr(el, "value", "") or "").strip()
        combined = f"{title} {value}".strip()
        if not combined:
            continue
        if role and "button" not in role and role not in {"axbutton", "btn"}:
            continue
        if _SHUTTER_EXCLUDE_RE.search(combined):
            continue
        if _SHUTTER_LABEL_RE.search(combined):
            return ref
    return None


async def _call_tool(
    execute_tool_fn: ExecuteToolFn,
    tool: str,
    args: dict[str, Any],
    tool_log: list[dict[str, Any]],
) -> tuple[bool, str, Any]:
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


async def _call_refresh(refresh_screen_fn: RefreshScreenFn | None) -> Any:
    if refresh_screen_fn is None:
        return None
    try:
        res = refresh_screen_fn()
        if inspect.isawaitable(res):
            res = await res
        return res
    except Exception:
        return None


async def _run_manager_call(wm: WallpaperManager, fn: Callable[..., Any], *args: Any) -> Any:
    if wm.uses_custom_runner:
        return fn(*args)
    return await asyncio.to_thread(fn, *args)


def _resolve_bip_dest_dir(
    wm: WallpaperManager,
    photo_search_dirs: Sequence[pathlib.Path] | None,
) -> pathlib.Path | None:
    """Choose `~/Pictures/Bip` on live macOS or an allowed writable test dir in sandboxes."""
    bip_dir = default_bip_photos_dir()
    try:
        bip_resolved = bip_dir.expanduser().resolve()
        if any(_is_within_root(bip_resolved, root) for root in wm.allowed_roots):
            return bip_dir
    except OSError:
        pass
    if photo_search_dirs:
        for directory in photo_search_dirs:
            try:
                cand = pathlib.Path(directory).expanduser().resolve()
                if (
                    any(_is_within_root(cand, root) for root in wm.allowed_roots)
                    and not _is_dir_eperm(cand)
                ):
                    return cand
            except OSError:
                continue
    try:
        state_photos = (wm.state_dir / "photos").resolve()
        if any(_is_within_root(state_photos, root) for root in wm.allowed_roots):
            return state_photos
    except OSError:
        pass
    return None


def _persist_captured_payload(
    wm: WallpaperManager,
    payload: Any,
    *,
    dest_dir: pathlib.Path | None,
) -> pathlib.Path | None:
    """Persist bytes, path, or mapping returned by `capture_window_fn` to `dest_dir`."""
    if payload is None:
        return None
    if isinstance(payload, (bytes, bytearray)):
        try:
            return wm.save_image_bytes(bytes(payload), dest_dir=dest_dir, ext=".png")
        except (ValueError, OSError):
            return None
    if isinstance(payload, (pathlib.Path, str)):
        try:
            validated = validate_image_path(payload, allowed_roots=wm.allowed_roots)
        except ValueError:
            return None
        try:
            raw = validated.read_bytes()
            if raw:
                return wm.save_image_bytes(
                    raw,
                    dest_dir=dest_dir,
                    ext=validated.suffix.lower() or ".png",
                )
        except (ValueError, OSError):
            return validated
        return validated
    if isinstance(payload, Mapping):
        for key in ("png_bytes", "image_bytes", "bytes", "data"):
            val = payload.get(key)
            if isinstance(val, (bytes, bytearray)) and len(val) > 0:
                return _persist_captured_payload(wm, val, dest_dir=dest_dir)
        for key in ("path", "photo_path", "file_path"):
            val = payload.get(key)
            if isinstance(val, (pathlib.Path, str)) and str(val).strip():
                return _persist_captured_payload(wm, val, dest_dir=dest_dir)
    return None


async def extract_photo_from_photo_booth(
    *,
    execute_tool_fn: ExecuteToolFn,
    wallpaper_manager: WallpaperManager,
    tools: list[dict[str, Any]] | None = None,
    sleep_fn: SleepFn = asyncio.sleep,
    dest_dir: pathlib.Path | None = None,
    capture_window_fn: CaptureWindowFn | None = None,
    activate_photo_booth: bool = False,
) -> pathlib.Path | None:
    """Extract the selected Photo Booth photo via Cmd+C clipboard or window capture (TCC-proof)."""
    tool_log = tools if tools is not None else []

    if activate_photo_booth:
        open_ok, _open_detail, _ = await _call_tool(
            execute_tool_fn,
            "open_app",
            {"app": "Photo Booth"},
            tool_log,
        )
        if not open_ok:
            return None
        await sleep_fn(0.2)

    copy_ok, _copy_detail, _ = await _call_tool(
        execute_tool_fn,
        "press_keys",
        {"keys": "cmd+c"},
        tool_log,
    )
    if copy_ok:
        await sleep_fn(0.25)
        try:
            clipped = await _run_manager_call(
                wallpaper_manager,
                wallpaper_manager.save_clipboard_image,
                dest_dir,
            )
        except (ValueError, OSError):
            clipped = None
        tool_log.append(
            {
                "tool": "save_clipboard_image",
                "args": {"dest_dir": str(dest_dir) if dest_dir is not None else ""},
                "ok": clipped is not None,
                "detail": str(clipped) if clipped is not None else "No image on clipboard",
            }
        )
        if clipped is not None:
            return clipped

    if capture_window_fn is not None:
        try:
            raw_capture = capture_window_fn()
            if inspect.isawaitable(raw_capture):
                raw_capture = await raw_capture
        except Exception:
            raw_capture = None
        captured = _persist_captured_payload(
            wallpaper_manager,
            raw_capture,
            dest_dir=dest_dir,
        )
        tool_log.append(
            {
                "tool": "capture_window",
                "args": {},
                "ok": captured is not None,
                "detail": str(captured) if captured is not None else "Window capture returned empty",
            }
        )
        if captured is not None:
            return captured

    return None


# ---------------------------------------------------------------------------
# take_photo: shutter via Photo Booth's own shortcut, verified by a NEW file
# ---------------------------------------------------------------------------

PhotoDirSnapshot = dict[str, set[str]]


def default_photo_booth_pictures_dir() -> pathlib.Path:
    """Return Photo Booth's own capture folder."""
    return pathlib.Path.home() / "Pictures" / "Photo Booth Library" / "Pictures"


def _snapshot_photo_dirs(dirs: Sequence[pathlib.Path]) -> tuple[PhotoDirSnapshot, bool]:
    """Return {dir: image names} and whether EVERY directory could be listed.

    A directory Photo Booth has not created yet counts as readable (empty). Any other
    OSError (macOS TCC EPERM on `Photo Booth Library`) makes the file signal unusable.
    """
    snap: PhotoDirSnapshot = {}
    readable = True
    for directory in dirs:
        root = pathlib.Path(directory).expanduser()
        names: set[str] = set()
        try:
            with os.scandir(root) as it:
                for entry in it:
                    if entry.name.startswith("."):
                        continue
                    if pathlib.Path(entry.name).suffix.lower() in ALLOWED_IMAGE_EXTENSIONS:
                        names.add(entry.name)
        except FileNotFoundError:
            pass
        except OSError:
            readable = False
            continue
        snap[str(root)] = names
    return snap, readable


_THUMB_ROLES: frozenset[str] = frozenset({"aximage", "image", "axcell", "cell"})


def _photo_booth_thumbnails(snapshot: Any) -> list[Any]:
    _front, elements = _extract_elements_and_app(snapshot)
    return [
        el
        for el in elements
        if str(getattr(el, "role", "") or "").strip().lower() in _THUMB_ROLES
        and _REF_PATTERN.fullmatch(str(getattr(el, "ref", "") or ""))
    ]


def photo_booth_strip_fingerprint(snapshot: Any) -> tuple[int, str]:
    """Return (thumbnail count, identity of the newest thumbnail) of Photo Booth's strip."""
    thumbs = _photo_booth_thumbnails(snapshot)
    if not thumbs:
        return (0, "")
    last = thumbs[-1]
    rect = getattr(last, "rect", None)
    return (len(thumbs), f"{getattr(last, 'title', '')}|{rect!r}")


def _strip_grew(before: tuple[int, str], after: tuple[int, str]) -> bool:
    """A new photo shows as one more thumbnail, or a different newest one (full strip)."""
    if after[0] > before[0]:
        return True
    return after[0] > 0 and after[0] == before[0] and after[1] != before[1]


def _find_new_photo(
    baseline: PhotoDirSnapshot,
    dirs: Sequence[pathlib.Path],
    allowed_roots: Sequence[pathlib.Path],
) -> pathlib.Path | None:
    """Return the newest complete image that was not present in `baseline`."""
    best: pathlib.Path | None = None
    best_mtime = -1.0
    current, _ = _snapshot_photo_dirs(dirs)
    for root, names in current.items():
        for name in names - baseline.get(root, set()):
            cand = pathlib.Path(root) / name
            try:
                safe = validate_image_path(cand, allowed_roots=allowed_roots)
                st = safe.stat()
            except (ValueError, OSError):
                continue
            if st.st_size <= 0:
                continue
            if st.st_mtime > best_mtime:
                best, best_mtime = safe, st.st_mtime
    return best


def find_shutter_button_center(snapshot: Any) -> tuple[float, float] | None:
    """Return the global (x, y) centre of the Photo Booth shutter button, if its rect is known."""
    ref = find_shutter_button_ref(snapshot)
    if ref is None:
        return None
    _front, elements = _extract_elements_and_app(snapshot)
    for el in elements:
        if str(getattr(el, "ref", "") or "") != ref:
            continue
        rect = getattr(el, "rect", None)
        if not isinstance(rect, Mapping):
            return None
        try:
            x = float(rect.get("x", 0.0))
            y = float(rect.get("y", 0.0))
            w = float(rect.get("w", rect.get("width", 0.0)))
            h = float(rect.get("h", rect.get("height", 0.0)))
        except (TypeError, ValueError):
            return None
        if w <= 0.0 or h <= 0.0:
            return None
        return (x + w / 2.0, y + h / 2.0)
    return None


class _CGPointC(ctypes.Structure):
    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]


def post_cgevent_click(x: float, y: float) -> bool:
    """Post one real left-button mouse click at global (x, y) through CoreGraphics."""
    try:
        cg = ctypes.CDLL(
            "/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices"
        )
        cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    except OSError:
        return False
    cg.CGEventCreateMouseEvent.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint32,
        _CGPointC,
        ctypes.c_uint32,
    ]
    cg.CGEventCreateMouseEvent.restype = ctypes.c_void_p
    cg.CGEventPost.argtypes = [ctypes.c_uint32, ctypes.c_void_p]
    cg.CGEventPost.restype = None
    cf.CFRelease.argtypes = [ctypes.c_void_p]
    cf.CFRelease.restype = None
    pt = _CGPointC(float(x), float(y))
    left_down, left_up, button_left, hid_tap = 1, 2, 0, 0
    down = cg.CGEventCreateMouseEvent(None, left_down, pt, button_left)
    up = cg.CGEventCreateMouseEvent(None, left_up, pt, button_left)
    try:
        if not down or not up:
            return False
        cg.CGEventPost(hid_tap, down)
        time.sleep(0.03)
        cg.CGEventPost(hid_tap, up)
        return True
    finally:
        if down:
            cf.CFRelease(down)
        if up:
            cf.CFRelease(up)


async def _wait_for_new_photo(
    baseline: PhotoDirSnapshot,
    dirs: Sequence[pathlib.Path],
    wm: WallpaperManager,
    *,
    sleep_fn: SleepFn,
    max_wait: float,
    poll_interval: float,
) -> pathlib.Path | None:
    elapsed = 0.0
    polls = 0
    while True:
        found = _find_new_photo(baseline, dirs, wm.allowed_roots)
        if found is not None:
            return found
        if elapsed >= max_wait or polls >= MAX_POLL_ITERATIONS * 4:
            return None
        step = min(poll_interval, max_wait - elapsed)
        if step <= 0.0:
            return None
        await sleep_fn(step)
        elapsed += step
        polls += 1


async def _wait_photo_booth_front(
    refresh_screen_fn: RefreshScreenFn | None,
    sleep_fn: SleepFn,
    *,
    max_wait: float = 1.5,
    step: float = 0.1,
) -> tuple[bool, Any]:
    """Poll until Photo Booth is the frontmost app. Without a screen source, assume it is."""
    if refresh_screen_fn is None:
        await sleep_fn(0.3)
        return True, None
    waited = 0.0
    snapshot: Any = None
    while True:
        snapshot = await _call_refresh(refresh_screen_fn)
        front_app, _ = _extract_elements_and_app(snapshot)
        if _is_photo_booth_front(front_app):
            return True, snapshot
        if waited + 1e-9 >= max_wait:
            return False, snapshot
        await sleep_fn(step)
        waited += step


async def _execute_take_photo(
    intent: CameraWallpaperIntent,
    *,
    execute_tool_fn: ExecuteToolFn,
    wm: WallpaperManager,
    tools: list[dict[str, Any]],
    refresh_screen_fn: RefreshScreenFn | None,
    sleep_fn: SleepFn,
    photo_search_dirs: Sequence[pathlib.Path] | None,
    photo_wait_timeout_sec: float,
    photo_poll_interval_sec: float,
    pointer_click_fn: Callable[[float, float], bool] | None,
    capture_window_fn: CaptureWindowFn | None = None,
) -> dict[str, Any]:
    """Take a Photo Booth photo and succeed only when a NEW image file appears.

    1. Activate Photo Booth and wait until it is frontmost (its window is then key).
    2. Press Photo Booth's own shortcut cmd+t (File > Take Photo); menu fallback if the
       chord cannot be sent.
    3. Watch the capture folder for a new file (3 s countdown + margin, ~6 s cap). When the
       folder is not listable (TCC EPERM), watch the AX thumbnail strip instead and copy the
       new photo out (select newest thumbnail, cmd+c -> ~/Pictures/Bip, or window capture).
    4. No new file: one real CGEvent click at the shutter button's centre, watch again.
    5. Still nothing: honest failure (`ok: False`) with a raw `detail`.
    """
    action = "take_photo"
    watch_dirs = (
        tuple(pathlib.Path(d) for d in photo_search_dirs)
        if photo_search_dirs is not None
        else (default_photo_booth_pictures_dir(),)
    )
    baseline, readable = _snapshot_photo_dirs(watch_dirs)

    def _fail(spoken: str, detail: str) -> dict[str, Any]:
        return {
            "ok": False,
            "verified": False,
            "action": action,
            "spoken_ack": spoken,
            "photo_path": None,
            "detail": detail,
            "tools": tools,
        }

    open_ok, open_detail, _ = await _call_tool(
        execute_tool_fn, "open_app", {"app": "Photo Booth"}, tools
    )
    if not open_ok:
        return _fail(
            "Photo Booth is playing hard to get, couldn't open it.",
            open_detail or "open_app Photo Booth failed",
        )

    front_ok, snapshot = await _wait_photo_booth_front(refresh_screen_fn, sleep_fn)
    if not front_ok:
        await _call_tool(execute_tool_fn, "open_app", {"app": "Photo Booth"}, tools)
        front_ok, snapshot = await _wait_photo_booth_front(refresh_screen_fn, sleep_fn)
    if not front_ok:
        front_app, _ = _extract_elements_and_app(snapshot)
        return _fail(
            "Photo Booth wouldn't come to the front, so no photo.",
            f"Photo Booth not frontmost before shutter (front app: {front_app or 'unknown'})",
        )

    shutter_ok, shutter_detail, _ = await _call_tool(
        execute_tool_fn, "press_keys", {"keys": "cmd+t"}, tools
    )
    if not shutter_ok:
        shutter_ok, shutter_detail, _ = await _call_tool(
            execute_tool_fn, "invoke_menu", {"path": ["File", "Take Photo"]}, tools
        )
    if not shutter_ok:
        return _fail(
            "The shutter button ignored me, no photo this time.",
            shutter_detail or "cmd+t and File > Take Photo both failed",
        )

    max_wait = max(0.0, float(photo_wait_timeout_sec))
    poll = max(0.05, float(photo_poll_interval_sec))
    # File signal when the library is listable; else (TCC EPERM) the AX thumbnail strip.
    signal = "file" if readable else "ax_strip"
    if signal == "ax_strip" and refresh_screen_fn is None:
        return _fail(
            "I pressed the shutter but can't see the photo folder.",
            "Photo Booth Library/Pictures not readable (permission denied) and no screen "
            "source for the thumbnail strip; a new photo cannot be verified",
        )
    strip_before = photo_booth_strip_fingerprint(snapshot)

    async def _await_signal() -> pathlib.Path | bool | None:
        if signal == "file":
            return await _wait_for_new_photo(
                baseline, watch_dirs, wm, sleep_fn=sleep_fn, max_wait=max_wait, poll_interval=poll
            )
        elapsed = 0.0
        step = max(poll, 0.25)
        while True:
            snap_now = await _call_refresh(refresh_screen_fn)
            if _strip_grew(strip_before, photo_booth_strip_fingerprint(snap_now)):
                return True
            if elapsed >= max_wait:
                return None
            wait = min(step, max_wait - elapsed)
            if wait <= 0.0:
                return None
            await sleep_fn(wait)
            elapsed += wait

    got = await _await_signal()
    attempts = ["cmd+t"]

    if got is None:
        snap = await _call_refresh(refresh_screen_fn) if refresh_screen_fn is not None else snapshot
        center = find_shutter_button_center(snap)
        clicker = pointer_click_fn if pointer_click_fn is not None else post_cgevent_click
        if center is not None:
            try:
                clicked = bool(clicker(center[0], center[1]))
            except (OSError, RuntimeError, TypeError, ValueError):
                clicked = False
            tools.append(
                {
                    "tool": "cgevent_click",
                    "args": {"x": round(center[0], 1), "y": round(center[1], 1)},
                    "ok": clicked,
                    "detail": "Clicked shutter centre" if clicked else "CGEvent click failed",
                }
            )
            attempts.append("cgevent_click")
            if clicked:
                got = await _await_signal()
        else:
            attempts.append("no shutter rect for click retry")

    if got is None:
        where = (
            ", ".join(str(d) for d in watch_dirs)
            if signal == "file"
            else "Photo Booth thumbnail strip (library not readable)"
        )
        return _fail(
            "Photo Booth didn't snap, the camera seems shy today.",
            f"No new photo in {where} after {' + '.join(attempts)} (waited {max_wait:.1f}s each)",
        )

    if isinstance(got, pathlib.Path):
        captured = got
    else:
        # The strip proves a new photo exists; copy it out for "open it / crop it / wallpaper":
        # select the newest thumbnail, then cmd+c -> ~/Pictures/Bip (or a window capture).
        tools.append(
            {"tool": "photo_booth_strip", "args": {}, "ok": True, "detail": "New thumbnail appeared"}
        )
        snap_new = await _call_refresh(refresh_screen_fn)
        thumbs = _photo_booth_thumbnails(snap_new)
        if thumbs:
            await _call_tool(
                execute_tool_fn, "click", {"ref": str(getattr(thumbs[-1], "ref", ""))}, tools
            )
            await sleep_fn(0.2)
        captured = await extract_photo_from_photo_booth(
            execute_tool_fn=execute_tool_fn,
            wallpaper_manager=wm,
            tools=tools,
            sleep_fn=sleep_fn,
            dest_dir=_resolve_bip_dest_dir(wm, photo_search_dirs),
            capture_window_fn=capture_window_fn,
            activate_photo_booth=False,
        )
        if captured is None:
            return {
                "ok": True,
                "verified": True,
                "action": action,
                "spoken_ack": intent.spoken_ack or ACK_TAKE_PHOTO,
                "photo_path": None,
                "detail": "Photo taken (new thumbnail in Photo Booth) but no copy could be "
                "extracted for follow-ups (clipboard and window capture empty)",
                "tools": tools,
            }

    saved_path = wm.save_last_photo(captured)
    return {
        "ok": True,
        "verified": True,
        "action": action,
        "spoken_ack": intent.spoken_ack or ACK_TAKE_PHOTO,
        "photo_path": str(saved_path),
        "detail": f"Captured photo: {saved_path.name}",
        "tools": tools,
    }


# ---------------------------------------------------------------------------
# The current image: the latest artifact Bip made or opened, or the image in front Preview
# ---------------------------------------------------------------------------

_PREVIEW_TITLE_SUFFIX_RE = re.compile(
    r"\s*(?:[\u2014\u2013-]\s*)?(?:edited|locked|\(\d+%\)|\d+\s+of\s+\d+)\s*$", re.IGNORECASE
)


def _preview_title_file_name(title: str) -> str:
    name = str(title or "").strip()
    for _ in range(3):
        stripped = _PREVIEW_TITLE_SUFFIX_RE.sub("", name).strip()
        if stripped == name:
            break
        name = stripped
    return name if pathlib.Path(name).suffix.lower() in ALLOWED_IMAGE_EXTENSIONS else ""


def _current_image_lookup_dirs(photo_search_dirs: Sequence[pathlib.Path] | None) -> tuple[pathlib.Path, ...]:
    home = pathlib.Path.home()
    extra = tuple(pathlib.Path(d) for d in photo_search_dirs) if photo_search_dirs else ()
    return extra + (
        default_bip_photos_dir(),
        default_photo_booth_pictures_dir(),
        home / "Desktop",
        home / "Pictures",
        home / "Pictures" / "Screenshots",
        home / "Downloads",
    )


def resolve_current_image(
    wm: WallpaperManager,
    snapshot: Any = None,
    *,
    photo_search_dirs: Sequence[pathlib.Path] | None = None,
) -> pathlib.Path | None:
    """Return the image "it" means: front Preview's file when Preview is front, else last_photo.

    Preview's file is found by its window title (no Apple Events, so no Automation prompt):
    the last photo when the names match, else the first known folder holding that name.
    A Preview image that is found becomes the new current image.
    """
    last = wm.load_last_photo()
    front_app = ""
    title = ""
    if isinstance(snapshot, Mapping):
        front_app = str(snapshot.get("front_app") or "")
        title = str(snapshot.get("window_title") or "")
    if _is_preview_front(front_app):
        name = _preview_title_file_name(title)
        if name:
            if last is not None and last.name == name:
                return last
            for directory in _current_image_lookup_dirs(photo_search_dirs):
                cand = pathlib.Path(directory).expanduser() / name
                try:
                    safe = validate_image_path(cand, allowed_roots=wm.allowed_roots)
                except ValueError:
                    continue
                return wm.save_last_photo(safe)
    return last


_SAVE_DEST_RE = re.compile(
    r"\b(?:to|on|onto|in|into)\s+(?:the\s+|my\s+)?(desktop|downloads|documents|pictures)(?:\s+folder)?\b",
    re.IGNORECASE,
)


async def _execute_save(
    intent: CameraWallpaperIntent,
    *,
    execute_tool_fn: ExecuteToolFn,
    wm: WallpaperManager,
    tools: list[dict[str, Any]],
    refresh_screen_fn: RefreshScreenFn | None,
    photo_search_dirs: Sequence[pathlib.Path] | None,
    save_dest_root: pathlib.Path | None = None,
) -> dict[str, Any]:
    """Save "it": Bip's copies are already on disk, so confirm (or copy to a named folder).

    Preview's cmd+s is sent only for a document Preview marks as edited. Success needs the
    current file (or its copy) to exist; the current image stays as it was.
    """
    action = "edit_photo"
    snap = await _call_refresh(refresh_screen_fn) if refresh_screen_fn is not None else None
    current = resolve_current_image(wm, snap, photo_search_dirs=photo_search_dirs)
    if current is None:
        return {
            "ok": False,
            "verified": False,
            "action": action,
            "sub_action": "save",
            "spoken_ack": "There's no picture to save yet.",
            "photo_path": None,
            "detail": "No current image to save",
            "tools": tools,
        }

    front_app = str(snap.get("front_app") or "") if isinstance(snap, Mapping) else ""
    title = str(snap.get("window_title") or "") if isinstance(snap, Mapping) else ""
    if _is_preview_front(front_app) and "edited" in title.lower():
        await _call_tool(execute_tool_fn, "press_keys", {"keys": "cmd+s"}, tools)

    dest = _SAVE_DEST_RE.search(intent.normalized_utterance or "")
    if dest:
        root = save_dest_root if save_dest_root is not None else pathlib.Path.home()
        folder = root / dest.group(1).capitalize()
        target = folder / current.name
        n = 2
        while target.exists() and n < 1000:
            target = folder / f"{current.stem} {n}{current.suffix}"
            n += 1
        try:
            folder.mkdir(parents=True, exist_ok=True)
            await asyncio.to_thread(shutil.copy2, current, target)
            ok = target.is_file() and target.stat().st_size == current.stat().st_size
        except OSError as exc:
            ok = False
            err = str(exc)
        else:
            err = "" if ok else "copy is missing or truncated"
        tools.append({"tool": "copy_file", "args": {"to": str(target)}, "ok": ok, "detail": err})
        if not ok:
            return {
                "ok": False,
                "verified": False,
                "action": action,
                "sub_action": "save",
                "spoken_ack": f"I couldn't put it in {dest.group(1).lower()}, sorry.",
                "photo_path": str(current),
                "detail": f"Copy of {current.name} to {folder} failed: {err}",
                "tools": tools,
            }
        return {
            "ok": True,
            "verified": True,
            "action": action,
            "sub_action": "save",
            "spoken_ack": f"Saved to your {dest.group(1).lower()}!",
            "photo_path": str(current),
            "saved_copy": str(target),
            "detail": f"Copied {current.name} to {target}",
            "tools": tools,
        }

    if not current.is_file():
        return {
            "ok": False,
            "verified": False,
            "action": action,
            "sub_action": "save",
            "spoken_ack": "That picture seems to be gone.",
            "photo_path": None,
            "detail": f"Current image {current} no longer exists",
            "tools": tools,
        }
    return {
        "ok": True,
        "verified": True,
        "action": action,
        "sub_action": "save",
        "spoken_ack": "Saved!",
        "photo_path": str(current),
        "detail": f"Already saved: {current}",
        "tools": tools,
    }


# ---------------------------------------------------------------------------
# edit_photo crop: crop a COPY of the file with sips, verified by its pixel size
# ---------------------------------------------------------------------------

_CROP_HALF_RE = re.compile(r"\b(left|right|top|bottom|upper|lower)\s+half\b", re.IGNORECASE)
_CROP_TIGHTER_RE = re.compile(
    r"\b(?:a\s+(?:bit|little)|slightly|tighter|tight|closer|a\s+touch)\b", re.IGNORECASE
)
_CROP_WIDE_RE = re.compile(
    r"\b(?:16\s*[:x/ by]+\s*9|widescreen|wide\s*screen|landscape|cinematic)\b", re.IGNORECASE
)
_CROP_PORTRAIT_RE = re.compile(
    r"\b(?:portrait|vertical|3\s*[:x/ by]+\s*4|4\s*[:x/ by]+\s*5|9\s*[:x/ by]+\s*16)\b",
    re.IGNORECASE,
)


def detect_crop_mode(normalized: str) -> str:
    """Map a crop utterance to a mode: square (default), tighter, half_<side>, wide, portrait."""
    text = str(normalized or "").lower()
    half = _CROP_HALF_RE.search(text)
    if half:
        side = {"upper": "top", "lower": "bottom"}.get(half.group(1).lower(), half.group(1).lower())
        return f"half_{side}"
    if _CROP_WIDE_RE.search(text):
        return "wide"
    if _CROP_PORTRAIT_RE.search(text):
        return "portrait"
    if re.search(r"\bsquare\b", text):
        return "square"
    if _CROP_TIGHTER_RE.search(text):
        return "tighter"
    return "square"


def compute_crop_box(width: int, height: int, mode: str) -> tuple[int, int, int, int]:
    """Return (crop_w, crop_h, offset_x, offset_y) for `mode`, centred unless a half is asked."""
    w, h = int(width), int(height)
    if w <= 1 or h <= 1:
        raise ValueError(f"image too small to crop: {w}x{h}")

    def _ratio(rw: int, rh: int) -> tuple[int, int]:
        cw, ch = w, (w * rh) // rw
        if ch > h:
            ch, cw = h, (h * rw) // rh
        return max(1, cw), max(1, ch)

    if mode == "tighter":
        cw, ch = max(1, round(w * 0.8)), max(1, round(h * 0.8))
    elif mode == "half_left":
        return w // 2, h, 0, 0
    elif mode == "half_right":
        return w - w // 2, h, w // 2, 0
    elif mode == "half_top":
        return w, h // 2, 0, 0
    elif mode == "half_bottom":
        return w, h - h // 2, 0, h // 2
    elif mode == "wide":
        cw, ch = _ratio(16, 9)
    elif mode == "portrait":
        cw, ch = _ratio(3, 4)
    else:
        side = min(w, h)
        cw, ch = side, side
    if (cw, ch) == (w, h):
        # Already that shape: tighten instead so the change is always visible.
        cw, ch = max(1, round(w * 0.8)), max(1, round(h * 0.8))
    return cw, ch, (w - cw) // 2, (h - ch) // 2


_SIPS_DIM_RE = re.compile(r"pixel(Width|Height):\s*(\d+)")


def _sips_run(argv: Sequence[str], timeout: float = DEFAULT_SIPS_TIMEOUT_SEC) -> SubprocessResult:
    try:
        proc = subprocess.run(
            list(argv), capture_output=True, text=True, timeout=timeout, check=False
        )
        return (int(proc.returncode), str(proc.stdout or ""), str(proc.stderr or "").strip())
    except subprocess.TimeoutExpired:
        return (124, "", "sips timed out")
    except OSError as exc:
        return (1, "", str(exc))


def read_image_size(path: pathlib.Path) -> tuple[int, int] | None:
    """Return (width, height) of an image via `/usr/bin/sips -g` (zero shell)."""
    rc, out, _err = _sips_run(
        ["/usr/bin/sips", "-g", "pixelWidth", "-g", "pixelHeight", str(path)]
    )
    if rc != 0:
        return None
    dims = {k.lower(): int(v) for k, v in _SIPS_DIM_RE.findall(out)}
    if "width" not in dims or "height" not in dims:
        return None
    return dims["width"], dims["height"]


def _cropped_copy_path(src: pathlib.Path, dest_dir: pathlib.Path) -> pathlib.Path:
    stem = re.sub(r"(?: cropped(?: \d+)?)+$", "", src.stem)
    ext = src.suffix.lower() or ".png"
    cand = dest_dir / f"{stem} cropped{ext}"
    n = 2
    while cand.exists() and n < 1000:
        cand = dest_dir / f"{stem} cropped {n}{ext}"
        n += 1
    return cand


def crop_image_copy(
    src: pathlib.Path,
    dest_dir: pathlib.Path,
    mode: str,
) -> tuple[pathlib.Path, tuple[int, int], tuple[int, int]]:
    """Crop a COPY of `src` into `dest_dir`; return (copy, input size, output size).

    The original is never written. Raises ValueError with a raw reason on any failure,
    including an output whose pixel size is not the expected crop box.
    """
    in_size = read_image_size(src)
    if in_size is None:
        raise ValueError(f"cannot read pixel size of {src.name}")
    cw, ch, ox, oy = compute_crop_box(in_size[0], in_size[1], mode)
    dest_dir.mkdir(parents=True, exist_ok=True)
    out = _cropped_copy_path(src, dest_dir)
    if out.resolve() == src.resolve():
        raise ValueError("refusing to overwrite the original photo")
    rc, _out, err = _sips_run(
        [
            "/usr/bin/sips",
            "-c",
            str(ch),
            str(cw),
            "--cropOffset",
            str(oy),
            str(ox),
            str(src),
            "--out",
            str(out),
        ]
    )
    if rc != 0 or not out.is_file():
        raise ValueError(f"sips crop failed (rc={rc}): {err or 'no output file'}")
    out_size = read_image_size(out)
    if out_size is None:
        raise ValueError(f"cropped file {out.name} is unreadable")
    if out_size == in_size or abs(out_size[0] - cw) > 1 or abs(out_size[1] - ch) > 1:
        raise ValueError(
            f"crop not applied: {in_size[0]}x{in_size[1]} -> {out_size[0]}x{out_size[1]}, "
            f"expected {cw}x{ch}"
        )
    return out, in_size, out_size


async def _execute_crop(
    intent: CameraWallpaperIntent,
    *,
    execute_tool_fn: ExecuteToolFn,
    wm: WallpaperManager,
    tools: list[dict[str, Any]],
    refresh_screen_fn: RefreshScreenFn | None,
    sleep_fn: SleepFn,
    photo_search_dirs: Sequence[pathlib.Path] | None,
) -> dict[str, Any]:
    action = "edit_photo"
    mode = detect_crop_mode(intent.normalized_utterance or intent.raw_utterance)

    def _fail(spoken: str, detail: str) -> dict[str, Any]:
        return {
            "ok": False,
            "verified": False,
            "action": action,
            "sub_action": "crop",
            "spoken_ack": spoken,
            "photo_path": None,
            "detail": detail,
            "tools": tools,
        }

    pre_snap = await _call_refresh(refresh_screen_fn) if refresh_screen_fn is not None else None
    src = resolve_current_image(wm, pre_snap, photo_search_dirs=photo_search_dirs)
    if src is None:
        found = wm.find_newest_photo(search_dirs=photo_search_dirs, prefer_non_screenshots=True)
        if found is not None:
            src = found
    if src is None:
        return _fail("I don't have a photo to crop yet.", "No current photo to crop")

    dest_dir = _resolve_bip_dest_dir(wm, photo_search_dirs) or src.parent
    try:
        out, in_size, out_size = await asyncio.to_thread(crop_image_copy, src, dest_dir, mode)
    except (ValueError, OSError) as exc:
        tools.append({"tool": "sips_crop", "args": {"mode": mode}, "ok": False, "detail": str(exc)})
        return _fail("The crop didn't take, the photo stayed as it was.", str(exc))
    tools.append(
        {
            "tool": "sips_crop",
            "args": {"mode": mode, "src": src.name, "out": str(out)},
            "ok": True,
            "detail": f"{in_size[0]}x{in_size[1]} -> {out_size[0]}x{out_size[1]}",
        }
    )
    saved = wm.save_last_photo(out)

    # Replace the original's Preview window with the cropped copy when it is the front one.
    if refresh_screen_fn is not None:
        snap = await _call_refresh(refresh_screen_fn)
        front_app = ""
        title = ""
        if isinstance(snap, Mapping):
            front_app = str(snap.get("front_app") or "")
            title = str(snap.get("window_title") or "")
        if _is_preview_front(front_app) and src.stem and src.stem in title and "edited" not in title.lower():
            await _call_tool(execute_tool_fn, "press_keys", {"keys": "cmd+w"}, tools)
            await sleep_fn(0.15)

    open_res = await _run_manager_call(wm, wm.open_in_preview, saved)
    opened = bool(open_res.get("ok")) if isinstance(open_res, Mapping) else False
    tools.append(
        {
            "tool": "open_in_preview",
            "args": {"path": str(saved)},
            "ok": opened,
            "detail": str(open_res.get("error") or "") if isinstance(open_res, Mapping) else "",
        }
    )
    label = {
        "square": "a square",
        "tighter": "a tighter frame",
        "wide": "16:9",
        "portrait": "portrait",
    }.get(mode, mode.replace("half_", "the ") + " half")
    return {
        "ok": True,
        "verified": True,
        "action": action,
        "sub_action": "crop",
        "crop_mode": mode,
        "spoken_ack": f"Cropped to {label}!",
        "photo_path": str(saved),
        "detail": (
            f"Cropped copy {saved.name}: {in_size[0]}x{in_size[1]} -> "
            f"{out_size[0]}x{out_size[1]}" + ("" if opened else " (Preview did not open it)")
        ),
        "tools": tools,
    }


async def execute_camera_wallpaper_intent(
    intent: CameraWallpaperIntent,
    *,
    execute_tool_fn: ExecuteToolFn,
    wallpaper_manager: WallpaperManager | None = None,
    refresh_screen_fn: RefreshScreenFn | None = None,
    sleep_fn: SleepFn = asyncio.sleep,
    photo_search_dirs: Sequence[pathlib.Path] | None = None,
    system_wallpaper_dirs: Sequence[pathlib.Path] | None = None,
    photo_wait_timeout_sec: float = 6.0,
    photo_poll_interval_sec: float = 0.25,
    capture_window_fn: CaptureWindowFn | None = None,
    pointer_click_fn: Callable[[float, float], bool] | None = None,
    save_dest_root: pathlib.Path | None = None,
) -> dict[str, Any]:
    """Execute a `CameraWallpaperIntent` end-to-end using Bip tools and `WallpaperManager`."""
    wm = wallpaper_manager if wallpaper_manager is not None else WallpaperManager()
    tools: list[dict[str, Any]] = []
    action = intent.action

    if action == "open_camera":
        ok, detail, _ = await _call_tool(
            execute_tool_fn,
            "open_app",
            {"app": "Photo Booth"},
            tools,
        )
        return {
            "ok": ok,
            "action": action,
            "spoken_ack": intent.spoken_ack or ACK_OPEN_CAMERA,
            "photo_path": None,
            "detail": detail or ("Opened Photo Booth" if ok else "Failed to open Photo Booth"),
            "tools": tools,
        }

    if action == "take_photo":
        return await _execute_take_photo(
            intent,
            execute_tool_fn=execute_tool_fn,
            wm=wm,
            tools=tools,
            refresh_screen_fn=refresh_screen_fn,
            sleep_fn=sleep_fn,
            photo_search_dirs=photo_search_dirs,
            photo_wait_timeout_sec=photo_wait_timeout_sec,
            photo_poll_interval_sec=photo_poll_interval_sec,
            pointer_click_fn=pointer_click_fn,
            capture_window_fn=capture_window_fn,
        )

    if action == "open_photo":
        asked_screenshot = "screenshot" in intent.normalized_utterance
        last_photo = wm.load_last_photo()
        photo_path: pathlib.Path | None = None

        if not asked_screenshot:
            if last_photo is not None and not _is_screenshot_filename(last_photo.name):
                photo_path = last_photo
            else:
                found_photo = wm.find_newest_photo(
                    search_dirs=photo_search_dirs,
                    prefer_non_screenshots=True,
                )
                if found_photo is not None and not _is_screenshot_filename(found_photo.name):
                    photo_path = wm.save_last_photo(found_photo)
                elif last_photo is not None:
                    photo_path = last_photo
                elif found_photo is not None:
                    photo_path = wm.save_last_photo(found_photo)
        else:
            if last_photo is not None and _is_screenshot_filename(last_photo.name):
                photo_path = last_photo
            else:
                found_ss = wm.find_newest_photo(
                    search_dirs=photo_search_dirs,
                    prefer_screenshots=True,
                )
                if found_ss is not None and _is_screenshot_filename(found_ss.name):
                    photo_path = wm.save_last_photo(found_ss)
                elif last_photo is not None:
                    photo_path = last_photo
                elif found_ss is not None:
                    photo_path = wm.save_last_photo(found_ss)

        if photo_path is None:
            pb_front = False
            if refresh_screen_fn is not None:
                snap = await _call_refresh(refresh_screen_fn)
                front_app, _ = _extract_elements_and_app(snap)
                pb_front = _is_photo_booth_front(front_app)

            pb_running = pb_front
            if not pb_running and (
                photo_search_dirs is None
                or wm.uses_custom_runner
                or capture_window_fn is not None
            ):
                pb_running = await _run_manager_call(wm, wm.is_photo_booth_running)

            if pb_running:
                bip_dest_dir = _resolve_bip_dest_dir(wm, photo_search_dirs)
                extracted = await extract_photo_from_photo_booth(
                    execute_tool_fn=execute_tool_fn,
                    wallpaper_manager=wm,
                    tools=tools,
                    sleep_fn=sleep_fn,
                    dest_dir=bip_dest_dir,
                    capture_window_fn=capture_window_fn,
                    activate_photo_booth=not pb_front,
                )
                if extracted is not None:
                    photo_path = wm.save_last_photo(extracted)

        if photo_path is None:
            return {
                "ok": False,
                "action": action,
                "spoken_ack": "I couldn't find a recent photo to open.",
                "photo_path": None,
                "detail": "No recent photo found in session state or photo folders",
                "tools": tools,
            }

        open_ok, open_detail, _ = await _call_tool(
            execute_tool_fn,
            "open_file",
            {"path": str(photo_path)},
            tools,
        )

        need_preview_fallback = not open_ok
        if open_ok and refresh_screen_fn is not None:
            await sleep_fn(0.2)
            snap = await _call_refresh(refresh_screen_fn)
            front_app, _ = _extract_elements_and_app(snap)
            if front_app and not _is_preview_front(front_app):
                need_preview_fallback = True
        elif open_ok and open_detail:
            lowered_detail = open_detail.lower()
            if "photos" in lowered_detail and "preview" not in lowered_detail:
                need_preview_fallback = True

        if need_preview_fallback:
            preview_res = await _run_manager_call(wm, wm.open_in_preview, photo_path)
            preview_detail = str(
                preview_res.get("error") or f"Opened {photo_path.name} in Preview"
            )
            tools.append(
                {
                    "tool": "open_in_preview",
                    "args": {"path": str(photo_path)},
                    "ok": bool(preview_res.get("ok")),
                    "detail": preview_detail,
                }
            )
            open_ok = bool(preview_res.get("ok"))
            open_detail = (
                f"Opened {photo_path.name} in Preview"
                if open_ok
                else str(preview_res.get("error") or "Failed to open photo in Preview")
            )

        return {
            "ok": open_ok,
            "action": action,
            "spoken_ack": (intent.spoken_ack or ACK_OPEN_PHOTO)
            if open_ok
            else "I couldn't open the photo in Preview.",
            "photo_path": str(photo_path),
            "detail": open_detail or f"Opened {photo_path.name} in Preview",
            "tools": tools,
        }

    if action == "edit_photo":
        if intent.sub_action == "save":
            return await _execute_save(
                intent,
                execute_tool_fn=execute_tool_fn,
                wm=wm,
                tools=tools,
                refresh_screen_fn=refresh_screen_fn,
                photo_search_dirs=photo_search_dirs,
                save_dest_root=save_dest_root,
            )
        if intent.sub_action == "crop":
            return await _execute_crop(
                intent,
                execute_tool_fn=execute_tool_fn,
                wm=wm,
                tools=tools,
                refresh_screen_fn=refresh_screen_fn,
                sleep_fn=sleep_fn,
                photo_search_dirs=photo_search_dirs,
            )
        keys = intent.keys
        if not keys and intent.sub_action in _EDIT_SPECS:
            keys = _EDIT_SPECS[intent.sub_action][0]

        if not keys:
            return {
                "ok": False,
                "action": action,
                "spoken_ack": "I didn't catch which photo edit you wanted.",
                "photo_path": None,
                "detail": f"Unknown edit_photo sub_action: {intent.sub_action!r}",
                "tools": tools,
            }

        # Keystroke edits only act on Preview: check it is front before and after, so the
        # ack is never sent for chords that landed in another app.
        if refresh_screen_fn is not None:
            pre = await _call_refresh(refresh_screen_fn)
            pre_front, _ = _extract_elements_and_app(pre)
            if not _is_preview_front(pre_front):
                return {
                    "ok": False,
                    "verified": False,
                    "action": action,
                    "spoken_ack": "Open the photo first, then I can tweak it.",
                    "photo_path": None,
                    "detail": (
                        f"edit_photo {intent.sub_action}: Preview is not frontmost "
                        f"(front app: {pre_front or 'unknown'}); no keys sent"
                    ),
                    "tools": tools,
                }

        all_ok = True
        last_detail = ""
        for idx, chord in enumerate(keys):
            if idx > 0:
                await sleep_fn(0.08)
            ok, detail, _ = await _call_tool(
                execute_tool_fn,
                "press_keys",
                {"keys": chord},
                tools,
            )
            if not ok:
                all_ok = False
                last_detail = detail or f"press_keys failed for {chord}"
                break
            last_detail = detail or f"Sent {chord}"

        verified = all_ok
        if all_ok and refresh_screen_fn is not None:
            post = await _call_refresh(refresh_screen_fn)
            post_front, _ = _extract_elements_and_app(post)
            if not _is_preview_front(post_front):
                verified = False
                last_detail = f"Preview lost focus during {intent.sub_action}"
        last_photo = wm.load_last_photo()
        return {
            "ok": all_ok,
            "verified": verified,
            "action": action,
            "spoken_ack": intent.spoken_ack
            if all_ok
            else "I couldn't apply that edit.",
            "photo_path": str(last_photo) if last_photo is not None else None,
            "detail": last_detail or f"Executed {intent.sub_action}",
            "tools": tools,
        }

    if action == "set_wallpaper":
        sub = str(intent.sub_action or "photo")
        photo_path: pathlib.Path | None = None
        used_system_wallpaper = False

        if sub not in {"next_wallpaper", "random_wallpaper"}:
            wp_snap = await _call_refresh(refresh_screen_fn) if refresh_screen_fn is not None else None
            photo_path = resolve_current_image(wm, wp_snap, photo_search_dirs=photo_search_dirs)
            if photo_path is None:
                photo_path = wm.find_newest_photo(search_dirs=photo_search_dirs)
                if photo_path is not None:
                    photo_path = wm.save_last_photo(photo_path)

        if photo_path is None and sub in {
            "change_wallpaper",
            "next_wallpaper",
            "random_wallpaper",
        }:
            current_wallpapers = await _run_manager_call(wm, wm.get_current_wallpapers)
            tools.append(
                {
                    "tool": "get_current_wallpapers",
                    "args": {},
                    "ok": True,
                    "wallpapers": list(current_wallpapers),
                    "detail": (
                        f"Found {len(current_wallpapers)} current wallpaper(s)"
                        if current_wallpapers
                        else "No current wallpaper path reported"
                    ),
                }
            )
            photo_path = await _run_manager_call(
                wm,
                lambda: wm.find_system_wallpaper(
                    exclude_paths=current_wallpapers,
                    mode=sub,
                    system_dirs=system_wallpaper_dirs,
                ),
            )
            used_system_wallpaper = photo_path is not None
            tools.append(
                {
                    "tool": "find_system_wallpaper",
                    "args": {
                        "mode": sub,
                        "exclude_count": len(current_wallpapers),
                    },
                    "ok": photo_path is not None,
                    "detail": (
                        str(photo_path)
                        if photo_path is not None
                        else "No alternative system wallpaper found"
                    ),
                }
            )

        if photo_path is None:
            return {
                "ok": False,
                "action": action,
                "spoken_ack": "I couldn't find a photo to use as your wallpaper.",
                "photo_path": None,
                "detail": "No recent photo or system wallpaper available",
                "tools": tools,
            }

        try:
            result = await _run_manager_call(
                wm,
                lambda: wm.set_wallpaper(
                    photo_path,
                    allow_system_desktop=used_system_wallpaper,
                ),
            )
        except ValueError as exc:
            tools.append(
                {
                    "tool": "set_wallpaper",
                    "args": {"path": str(photo_path)},
                    "ok": False,
                    "detail": str(exc),
                }
            )
            return {
                "ok": False,
                "action": action,
                "spoken_ack": "I couldn't set that file as your wallpaper.",
                "photo_path": str(photo_path),
                "detail": str(exc),
                "tools": tools,
            }

        ok = bool(result.get("ok"))
        tools.append(
            {
                "tool": "set_wallpaper",
                "args": {"path": str(result.get("image_path") or photo_path)},
                "ok": ok,
                "backup_saved": bool(result.get("backup_saved")),
                "previous_wallpapers": list(result.get("previous_wallpapers") or []),
                "source": "system_desktop_pictures" if used_system_wallpaper else "user_photo",
                "detail": str(result.get("error") or f"Wallpaper set to {photo_path.name}"),
            }
        )
        return {
            "ok": ok,
            "action": action,
            "sub_action": sub,
            "spoken_ack": (intent.spoken_ack or ACK_SET_WALLPAPER)
            if ok
            else "I couldn't update your desktop wallpaper.",
            "photo_path": str(result.get("image_path") or photo_path),
            "detail": (
                f"Wallpaper set to {photo_path.name}"
                if ok
                else str(result.get("error") or "Failed to set wallpaper")
            ),
            "tools": tools,
        }

    if action == "restore_wallpaper":
        try:
            result = await _run_manager_call(wm, wm.restore_wallpaper)
        except ValueError as exc:
            tools.append(
                {
                    "tool": "restore_wallpaper",
                    "args": {},
                    "ok": False,
                    "detail": str(exc),
                }
            )
            return {
                "ok": False,
                "action": action,
                "spoken_ack": "I couldn't safely validate the saved wallpaper backup.",
                "photo_path": None,
                "detail": str(exc),
                "tools": tools,
            }

        ok = bool(result.get("ok"))
        restored = result.get("restored") or []
        restore_detail = str(
            result.get("error") or f"Restored {len(restored)} desktop wallpaper(s)"
        )
        tools.append(
            {
                "tool": "restore_wallpaper",
                "args": {},
                "ok": ok,
                "restored": list(restored),
                "detail": restore_detail,
            }
        )
        return {
            "ok": ok,
            "action": action,
            "spoken_ack": (intent.spoken_ack or ACK_RESTORE_WALLPAPER)
            if ok
            else "I don't have a saved wallpaper backup to restore.",
            "photo_path": str(restored[0]) if restored else None,
            "detail": (
                f"Restored {len(restored)} desktop wallpaper(s)"
                if ok
                else str(result.get("error") or "No saved wallpaper backup found")
            ),
            "tools": tools,
        }

    return {
        "ok": False,
        "action": action,
        "spoken_ack": "I don't recognize that camera or wallpaper action.",
        "photo_path": None,
        "detail": f"Unsupported action: {action!r}",
        "tools": tools,
    }
