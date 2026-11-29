"""Offline Wake Word + Noise-Hardened STT + EntityResolver + 3-Tier Gradium/ptts TTS.

Components:
  - `EntityResolver`: <2 ms rapidfuzz + pure-Python Double Metaphone entity correction.
  - `WakeWordEngine`: sherpa-onnx phoneme KWS ("Hey Bip" / "OK Bip") behind a 4-layer loud-hall gate.
  - `OfflineSTT`: mlx-audio Whisper large-v3-turbo with <=120-token initial_prompt & 250 ms VAD gate.
  - `VoiceOut`: 3-tier shared-`voice_id` TTS:
      Tier 1 (<1 ms, offline studio): pre-recorded 48 kHz Gradium Cloud WAV pack (`assets/voice_pack/`).
      Tier 2 (~3-5 ms TTFA, offline dynamic): Gradium Phonon 31m (`ptts`) -> isolated `/usr/bin/afplay` on macOS.
      Tier 3 (online dynamic): live Gradium Realtime WS (`wss://api.gradium.ai/api/speech/tts`) with
      automatic offline fallback.
"""

from __future__ import annotations

import asyncio
import inspect
import difflib
import hashlib
import json
import math
import os
import pathlib
import queue
import re
import struct
import subprocess
import sys
import tempfile
import threading
import time
import wave
from collections import deque
from collections.abc import Awaitable, Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

try:
    from rapidfuzz import fuzz as _rf_fuzz  # type: ignore[import-not-found]

    HAS_RAPIDFUZZ = True
except Exception:  # pragma: no cover
    _rf_fuzz = None
    HAS_RAPIDFUZZ = False

try:
    import numpy as _np  # type: ignore[import-not-found]
except Exception:  # pragma: no cover
    _np = None

try:
    import sounddevice as _sd  # type: ignore[import-not-found]
except Exception:  # pragma: no cover
    _sd = None

try:
    import sherpa_onnx as _sherpa_onnx  # type: ignore[import-not-found]
except Exception:  # pragma: no cover
    _sherpa_onnx = None

try:
    import ptts as _ptts  # type: ignore[import-not-found]
except Exception:  # pragma: no cover
    _ptts = None

try:
    import gradium as _gradium  # type: ignore[import-not-found]
except Exception:  # pragma: no cover
    _gradium = None

try:
    import mlx_audio as _mlx_audio  # type: ignore[import-not-found]
except Exception:  # pragma: no cover
    _mlx_audio = None

try:
    import silero_vad as _silero_vad  # type: ignore[import-not-found]
except Exception:  # pragma: no cover
    _silero_vad = None


DEFAULT_GRADIUM_VOICE_ID = "CUBXfiuKCI89YAL4"  # Playful Best Friend (English Male — custom Gradium Studio voice)
DEFAULT_GRADIUM_VOICE_NAME = "Playful Best Friend"
DEFAULT_VOICE_ID = DEFAULT_GRADIUM_VOICE_ID
DEFAULT_PTTS_FALLBACK_VOICE_ID = "40QrMVgAxFiUnP9f"  # Micah (US Male: offline ptts catalog fallback if .safetensors absent)
DEFAULT_PTTS_FALLBACK_VOICE_NAME = "Micah"
DEFAULT_VOICE_PERSONA = "warm"
VALID_VOICE_PERSONAS: frozenset[str] = frozenset({"warm", "clean"})
REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
DEFAULT_VOICE_PACK_DIR = REPO_ROOT / "assets" / "voice_pack"
DEFAULT_MODELS_DIR = REPO_ROOT / "models"
DEFAULT_PTTS_VOICES_DIR = DEFAULT_MODELS_DIR / "voices"
DEFAULT_KWS_MODEL_DIR = DEFAULT_MODELS_DIR / "sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20"
DEFAULT_WHISPER_MODEL_DIR = DEFAULT_MODELS_DIR / "whisper-large-v3-turbo"
DEFAULT_WHISPER_PROCESSOR_DIR = DEFAULT_MODELS_DIR / "whisper-large-v3-turbo-processor"
DEFAULT_WHISPER_REPO = "mlx-community/whisper-large-v3-turbo"
DEFAULT_KWS_ENCODER_FILE = "encoder-epoch-13-avg-2-chunk-8-left-64.onnx"
DEFAULT_KWS_DECODER_FILE = "decoder-epoch-13-avg-2-chunk-8-left-64.onnx"
DEFAULT_KWS_JOINER_FILE = "joiner-epoch-13-avg-2-chunk-8-left-64.onnx"
DEFAULT_KWS_TOKENS_FILE = "tokens.txt"
DEFAULT_KWS_KEYWORDS_FILE = "keywords.txt"
GRADIUM_TTS_WS_URL = "wss://api.gradium.ai/api/speech/tts"
GRADIUM_VOICE_EMBEDDING_URL_TEMPLATE = "https://api.gradium.ai/api/voices/embeddings/{voice_id}/default/blob"
DEFAULT_WAKE_KEYWORDS = (
    "HH EY1 B IH1 P :1.8 #0.25 @HEY_BIP",
    "HH EY1 B IY1 P :1.8 #0.25 @HEY_BEEP",
    "OW1 K EY1 B IH1 P :1.8 #0.25 @OK_BIP",
    "OW1 K EY1 B IY1 P :1.8 #0.25 @OK_BEEP",
    "HH EY1 B IY1 B :1.6 #0.28 @HEY_BEEB",
    "HH EY1 P IY1 P :1.6 #0.28 @HEY_PEEP",
)
_LEGACY_STRICT_WAKE_KEYWORDS = (
    "HH EY1 B IH1 P :1.5 #0.55 @Hey Bip",
    "OW1 K EY1 B IH1 P :1.5 #0.55 @OK Bip",
)
_LEGACY_WAKE_KEYWORD_SETS: tuple[tuple[str, ...], ...] = (
    _LEGACY_STRICT_WAKE_KEYWORDS,
    (
        "HH EY1 B IH1 P :1.5 #0.35 @HEY_BIP",
        "OW1 K EY1 B IH1 P :1.5 #0.35 @OK_BIP",
    ),
    (
        "HH EY1 B IH1 P :1.5 #0.30 @HEY_BIP",
        "OW1 K EY1 B IH1 P :1.5 #0.30 @OK_BIP",
    ),
)
SILENT_MIC_WARNING_TEXT = (
    "[mic] WARNING: Receiving 0.0 silence — enable System Settings -> Privacy & Security -> "
    "Microphone -> Terminal (typed commands still work below)."
)


def _default_allowed_roots(extra_roots: Sequence[pathlib.Path] = ()) -> tuple[pathlib.Path, ...]:
    """Explicit allowlisted filesystem roots for Bip voice assets, models, and temp files."""
    tmp_dir = tempfile.gettempdir()
    roots: list[pathlib.Path] = [
        REPO_ROOT,
        DEFAULT_VOICE_PACK_DIR,
        DEFAULT_MODELS_DIR,
        DEFAULT_PTTS_VOICES_DIR,
        pathlib.Path.cwd(),
        pathlib.Path(tmp_dir).resolve(),
        pathlib.Path(os.path.realpath(tmp_dir)),
        pathlib.Path("/private/tmp"),
        pathlib.Path.home() / "Library" / "Caches" / "Bip",
        pathlib.Path.home() / "Projects",
    ]
    roots.extend(extra_roots)
    return tuple(roots)


def _validate_safe_filename(name: str, *, label: str = "filename") -> str:
    """Validate that `name` is a single basename without separators, null bytes, or `..`."""
    if not isinstance(name, str):
        raise ValueError(f"Invalid {label}: expected str")
    clean = name.strip()
    if not clean or "\x00" in clean:
        raise ValueError(f"Invalid {label}: empty or contains null byte")
    if "/" in clean or "\\" in clean or ".." in clean:
        raise ValueError(f"Invalid {label}: path traversal or separator not allowed")
    if os.path.basename(clean) != clean or pathlib.Path(clean).name != clean or clean in {".", ".."}:
        raise ValueError(f"Invalid {label}: must be a plain filename")
    return clean


def _resolve_contained_path(
    path: str | pathlib.Path,
    allowed_roots: Sequence[pathlib.Path],
) -> pathlib.Path:
    """Validate and canonicalize `path`, rejecting null bytes, `..` traversal, and root escapes."""
    raw_str = os.fspath(path)
    if not isinstance(raw_str, str) or not raw_str.strip():
        raise ValueError("Path must be a non-empty string or Path")
    if "\x00" in raw_str:
        raise ValueError("Null byte not allowed in path")
    raw_path = pathlib.Path(raw_str)
    if ".." in raw_path.parts:
        raise ValueError(f"Path traversal ('..') not allowed: {raw_str}")
    resolved = raw_path.expanduser().resolve()
    resolved_str = os.path.realpath(str(resolved))
    for root in allowed_roots:
        try:
            root_resolved = root.expanduser().resolve()
            root_str = os.path.realpath(str(root_resolved))
            if resolved.is_relative_to(root_resolved) and os.path.commonpath([root_str, resolved_str]) == root_str:
                return resolved
        except (OSError, ValueError):
            continue
    raise ValueError(f"Path outside allowed roots: {resolved}")

DEFAULT_INSTALLED_APPS: tuple[str, ...] = (
    "Slack",
    "Notes",
    "Visual Studio Code",
    "Google Chrome",
    "Safari",
    "Figma",
    "Terminal",
    "Calendar",
    "Reminders",
    "Spotify",
    "Music",
    "Finder",
    "Mail",
    "Messages",
    "Linear",
    "Notion",
    "Zoom",
    "Arc",
    "System Settings",
)

# ---------------------------------------------------------------------------
# Pure-Python Double Metaphone / Phonetic Normalizer + EntityResolver (<2 ms)
# ---------------------------------------------------------------------------


def double_metaphone_simple(word: str) -> tuple[str, str]:
    """Fast pure-Python Double-Metaphone-inspired primary & alternate phonetic keys."""
    s = re.sub(r"[^A-Z]", "", word.upper())
    if not s:
        return ("", "")

    # Common multi-character phonetic substitutions
    replacements = (
        ("TION", "XN"),
        ("SION", "XN"),
        ("CH", "K"),
        ("SH", "X"),
        ("PH", "F"),
        ("TH", "T"),
        ("CK", "K"),
        ("QU", "KW"),
        ("GH", "G"),
        ("KN", "N"),
        ("WR", "R"),
        ("PS", "S"),
        ("WH", "W"),
        ("DG", "J"),
    )
    primary = s
    for old, new in replacements:
        primary = primary.replace(old, new)

    # Collapse C/Z/Q/V/Y/W & duplicate letters
    primary = re.sub(r"C(?=[EIY])", "S", primary)
    primary = primary.replace("C", "K").replace("Q", "K").replace("Z", "S").replace("V", "F")
    primary = re.sub(r"([A-Z])\1+", r"\1", primary)

    # Keep leading vowel, drop interior vowels (AEIOUY)
    if len(primary) > 1:
        lead = primary[0]
        rest = re.sub(r"[AEIOUY]", "", primary[1:])
        primary = lead + rest

    # Alternate key treats leading vowels equivalently & softens J/G/X
    alt = primary.replace("J", "G").replace("X", "S")
    if alt and alt[0] in "AEIOUY":
        alt = "A" + alt[1:]
    return (primary[:8], alt[:8])


def _fuzzy_ratio(a: str, b: str) -> float:
    a_low, b_low = a.lower(), b.lower()
    if a_low == b_low:
        return 100.0
    if HAS_RAPIDFUZZ and _rf_fuzz is not None:
        return float(_rf_fuzz.WRatio(a_low, b_low))
    return difflib.SequenceMatcher(None, a_low, b_low).ratio() * 100.0


def _plain_ratio(a: str, b: str) -> float:
    """Whole-string similarity (no partial/substring credit)."""
    a_low, b_low = a.lower(), b.lower()
    if a_low == b_low:
        return 100.0
    if HAS_RAPIDFUZZ and _rf_fuzz is not None:
        return float(_rf_fuzz.ratio(a_low, b_low))
    return difflib.SequenceMatcher(None, a_low, b_low).ratio() * 100.0


# Web services a user may name like an app. Typos of these are corrected to the canonical name
# ("open linekdin" -> "open LinkedIn") so the open_app web fallback can find the URL, but only when
# no installed app matched first. Whole-string similarity only: "line" must never become LinkedIn.
_WEB_SERVICE_NAMES: tuple[str, ...] = (
    "LinkedIn",
    "YouTube",
    "Gmail",
    "GitHub",
    "WhatsApp",
    "Notion",
    "Figma",
    "ChatGPT",
    "Reddit",
    "Netflix",
    "Instagram",
    "Twitter",
    "Wikipedia",
    "Google Maps",
    "Google Docs",
    "Google Drive",
    "Google Calendar",
)
_WEB_SERVICE_MIN_RATIO = 80.0


@dataclass(slots=True)
class EntityMatch:
    original: str
    resolved: str
    category: str
    score: float


@dataclass(slots=True)
class ResolutionResult:
    original_text: str
    resolved_text: str
    matches: list[EntityMatch] = field(default_factory=list)
    elapsed_ms: float = 0.0


# Verbs / prepositions introducing proper-noun entity slots
_ENTITY_SLOT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "app",
        re.compile(
            r"\b(?P<verb>open|launch|switch\s+to|focus|quit|close|arrange|tile|maximize|minimize|in)\s+"
            r"(?P<article>the\s+)?"
            r"(?P<entity>[A-Za-z0-9][A-Za-z0-9 ._-]{1,36}?)"
            r"(?=\s+(?:and|left|right|on|to|with|for|at|then|please)\b|[,.!?]|$)",
            re.I,
        ),
    ),
    (
        "screen",
        re.compile(
            r"\b(?P<verb>click|press|tap|select|hit)\s+(?:on\s+)?(?:the\s+)?"
            r"(?P<entity>[A-Za-z0-9][A-Za-z0-9 #._-]{1,36}?)"
            r"(?=\s+(?:button|tab|link|and|then|in)\b|[,.!?]|$)",
            re.I,
        ),
    ),
    (
        "contact",
        re.compile(
            r"\b(?P<verb>message|dm|email|call|ping|text|send\s+to|remind)\s+"
            r"(?P<entity>[A-Za-z][A-Za-z .'-]{1,30}?)"
            r"(?=\s+(?:about|that|to|at|in|on|saying|and|with)\b|[,.!?]|$)",
            re.I,
        ),
    ),
)

_CONTENT_VERB_RE = re.compile(r"\b(?:play|put\s+on|start\s+playing|search\s+for|look\s+up)\s+", re.IGNORECASE)
_MEDIA_APP_TARGETS: frozenset[str] = frozenset({"spotify", "music", "apple music", "youtube", "youtube music"})
_EXPLICIT_APP_VERBS: frozenset[str] = frozenset(
    {"open", "launch", "close", "quit", "switch to", "focus"}
)

# Targeted phonetic/homophone app-command aliases (applied ONLY in explicit app-launch/quit/switch
# contexts when the spoken word is NOT itself an installed app and the target app IS installed).
_APP_PHONETIC_ALIASES: dict[str, str] = {
    "nodes": "Notes",
    "node": "Notes",
    "noads": "Notes",
    "note": "Notes",
    "chrome": "Google Chrome",
    "krome": "Google Chrome",
    "spot if i": "Spotify",
    "spot if eye": "Spotify",
    "spotty": "Spotify",
    "spotty fi": "Spotify",
    "slacks": "Slack",
    "slak": "Slack",
    "mail": "Mail",
    "male": "Mail",
    "mails": "Mail",
    "vs code": "Visual Studio Code",
    "vscode": "Visual Studio Code",
    # v1.0.4: Whisper mishearings seen live on mbp (29.11: "Can you open swag" x4, "Can you open quote code").
    "swag": "Slack",
    "swagg": "Slack",
    "swack": "Slack",
    "swak": "Slack",
    "slag": "Slack",
    "flack": "Slack",
    "flak": "Slack",
    "telegraph": "Telegram",
    "tele gram": "Telegram",
    "tell a gram": "Telegram",
    "quote code": "Visual Studio Code",
    "vs cold": "Visual Studio Code",
    "bs code": "Visual Studio Code",
    "be s code": "Visual Studio Code",
    "cloud": "Claude",  # only after an app verb ("open cloud") and only when Claude is installed
    "clod": "Claude",
    "claud": "Claude",
}

_STOP_SLOTS: frozenset[str] = frozenset(
    {
        "me",
        "it",
        "this",
        "that",
        "there",
        "here",
        "dark mode",
        "light mode",
        "wifi",
        "wi-fi",
        "bluetooth",
        "night shift",
        "volume",
        "up",
        "down",
        "left",
        "right",
        "play",
        "pause",
        "next",
        "previous",
        "file",
        "folder",
        "window",
        "tab",
        "screen",
        # Key names are keys, never apps: WRatio("enter", "Print Center") = 90 turned "press enter" into
        # "press Print Center" (the model then pressed Cmd+P) and typed "... and press Print Center".
        "enter",
        "return",
        "escape",
        "esc",
        "space",
        "spacebar",
        "backspace",
        "page up",
        "page down",
        "shift",
        "command",
        "cmd",
        "option",
        "control",
        "ctrl",
        # Quantifiers and references point at things already on screen or in memory, never at an app:
        # "close both" became "close Photo Booth", "quit one" -> Phone, "open new" -> News, "more" -> App Store.
        "both",
        "all",
        "them",
        "those",
        "these",
        "one",
        "ones",
        "some",
        "more",
        "less",
        "new",
        "other",
        "others",
        "another",
        "rest",
        "each",
        "every",
        "everything",
        "any",
        "last",
        "first",
        "second",
        "third",
        "current",
        "latest",
        "same",
        "again",
        "things",
        "stuff",
        "front",
        "center",
        "middle",
        "top",
        "bottom",
    }
)


def scan_installed_apps(apps_dir: pathlib.Path | str = "/Applications") -> list[str]:
    """Scan `/Applications` for installed `.app` bundle names (no subprocess)."""
    allowed_app_roots = (
        pathlib.Path("/Applications"),
        pathlib.Path("/System/Applications"),
        pathlib.Path.home() / "Applications",
        pathlib.Path(tempfile.gettempdir()),
    )
    root = _resolve_contained_path(apps_dir, allowed_app_roots)
    if not root.exists():
        return list(DEFAULT_INSTALLED_APPS)
    found: set[str] = set(DEFAULT_INSTALLED_APPS)
    try:
        for entry in root.iterdir():
            if entry.suffix == ".app":
                found.add(entry.stem)
    except OSError:
        pass
    return sorted(found)


# Web-first services that must NEVER be fuzzy-rewritten to installed macOS apps
# (e.g., "open Gmail and read my last email" must never become "open Mail ...").
_PROTECTED_WEB_ENTITIES: frozenset[str] = frozenset(
    {
        "gmail",
        "google",
        "google maps",
        "maps",
        "youtube",
        "github",
        "netflix",
        "chatgpt",
        "reddit",
        "linkedin",
        "notion",
        "figma",
        "linear",
        "x",
        "twitter",
        "send",
        "delete",
        "cancel",
        "allow",
        "confirm",
        "submit",
        "pay",
        "buy",
        "save",
        "close",
        "quit",
        "back",
        "next",
    }
)


class EntityResolver:
    """<2 ms rapidfuzz + Double Metaphone entity normalizer for voice commands."""

    def __init__(
        self,
        *,
        apps: Iterable[str] | None = None,
        contacts: Iterable[str] | None = None,
        screen_labels: Iterable[str] | None = None,
        threshold: float = 74.0,
    ) -> None:
        self._threshold = threshold
        self._entries: dict[str, list[tuple[str, tuple[str, str]]]] = {
            "app": [],
            "contact": [],
            "screen": [],
        }
        self.set_apps(apps if apps is not None else DEFAULT_INSTALLED_APPS)
        self.set_contacts(contacts or ())
        self.update_screen_labels(screen_labels or ())

    @staticmethod
    def _index_items(items: Iterable[str]) -> list[tuple[str, tuple[str, str]]]:
        seen: set[str] = set()
        indexed: list[tuple[str, tuple[str, str]]] = []
        for raw in items:
            clean = raw.strip()
            if not clean or clean.lower() in seen:
                continue
            seen.add(clean.lower())
            indexed.append((clean, double_metaphone_simple(clean)))
        return indexed

    def set_apps(self, apps: Iterable[str]) -> None:
        self._entries["app"] = self._index_items(apps)

    def set_contacts(self, contacts: Iterable[str]) -> None:
        self._entries["contact"] = self._index_items(contacts)

    def update_screen_labels(self, labels: Iterable[str]) -> None:
        self._entries["screen"] = self._index_items(labels)

    def match_entity(self, candidate: str, *, categories: Sequence[str] = ("app", "screen", "contact")) -> EntityMatch | None:
        raw = candidate.strip()
        if not raw or raw.lower() in _STOP_SLOTS or len(raw) < 2:
            return None

        cand_p, cand_a = double_metaphone_simple(raw)
        best: EntityMatch | None = None

        for cat in categories:
            for canonical, (ref_p, ref_a) in self._entries.get(cat, ()):
                if canonical.lower() == raw.lower():
                    return EntityMatch(original=raw, resolved=canonical, category=cat, score=100.0)
                # Guard against matching very short words to very long phrases
                if abs(len(raw) - len(canonical)) > max(8, len(raw) * 2):
                    continue
                # One spoken word vs a multi-word name: it must BE one of the name's words (or the name written
                # together), never a near-substring: WRatio("both", "Photo Booth") and ("front", "Font Book")
                # passed the threshold. "chrome" -> "Google Chrome" and "photobooth" -> "Photo Booth" still pass.
                raw_tokens = raw.lower().split()
                cand_tokens = canonical.lower().split()
                if len(raw_tokens) == 1 and len(cand_tokens) >= 2:
                    word_fit = max(
                        [_plain_ratio(raw, tok) for tok in cand_tokens]
                        + [_plain_ratio(raw.replace(" ", ""), canonical.replace(" ", ""))]
                    )
                    if word_fit < 90.0:
                        continue
                # A spoken name clearly LONGER than the candidate must match as a whole word, never by
                # substring credit: WRatio("whatsapp", "App") = 90 rewrote "open whatsapp" to "open App".
                # (A shorter spoken name may still expand: "chrome" -> "Google Chrome".)
                if len(canonical) * 4 < len(raw) * 3:
                    score = _plain_ratio(raw, canonical)
                else:
                    score = _fuzzy_ratio(raw, canonical)
                if cand_p and (cand_p == ref_p or (cand_a and cand_a == ref_a)):
                    score = min(100.0, score + 18.0)
                elif cand_p and ref_p and (cand_p.startswith(ref_p[:3]) or ref_p.startswith(cand_p[:3])):
                    score = min(100.0, score + 6.0)

                if score >= self._threshold and (best is None or score > best.score):
                    best = EntityMatch(original=raw, resolved=canonical, category=cat, score=score)
        return best

    @staticmethod
    def match_web_service(candidate: str) -> EntityMatch | None:
        """Correct a typo'd web service name ("linekdin" -> "LinkedIn"); exact names are left alone."""
        raw = " ".join(candidate.strip().split())
        if len(raw) < 4 or raw.lower() in _STOP_SLOTS:
            return None
        best: EntityMatch | None = None
        for canonical in _WEB_SERVICE_NAMES:
            score = _plain_ratio(raw, canonical)
            if score >= _WEB_SERVICE_MIN_RATIO and (best is None or score > best.score):
                best = EntityMatch(original=raw, resolved=canonical, category="web", score=score)
        return best

    def _find_exact_installed_app(self, candidate: str) -> str | None:
        low = candidate.strip().lower()
        if not low:
            return None
        for canonical, _ in self._entries.get("app", ()):
            if canonical.lower() == low:
                return canonical
        return None

    def _resolve_app_alias(self, candidate: str) -> EntityMatch | None:
        raw = " ".join(candidate.strip().split())
        low = raw.lower()
        if not low or low in _STOP_SLOTS:
            return None
        # Never overwrite an actual installed app with a phonetic alias.
        exact = self._find_exact_installed_app(raw)
        if exact is not None:
            return EntityMatch(original=raw, resolved=exact, category="app", score=100.0)
        target = _APP_PHONETIC_ALIASES.get(low)
        if target is None:
            return None
        installed_target = self._find_exact_installed_app(target)
        if installed_target is None:
            return None
        return EntityMatch(original=raw, resolved=installed_target, category="app", score=95.0)

    def resolve_app_name(self, name: str) -> EntityMatch | None:
        """An app name heard after an app verb: the literal installed app, a live mishearing ('swag' -> Slack, only
        when Slack is installed and no app is literally called 'Swag'), else the fuzzy + Double Metaphone match."""
        raw = re.sub(r"^(?:the|my)\s+", "", " ".join(str(name or "").strip().split()), flags=re.IGNORECASE)
        raw = re.sub(r"\s+(?:app|application)$", "", raw, flags=re.IGNORECASE)
        if not raw:
            return None
        return self._resolve_app_alias(raw) or self.match_entity(raw, categories=("app",))

    def resolve_command(self, text: str) -> ResolutionResult:
        t0 = time.perf_counter()
        if not text.strip():
            return ResolutionResult(original_text=text, resolved_text=text, elapsed_ms=0.0)

        resolved = text
        matches: list[EntityMatch] = []
        cat_order_map = {
            "app": ("app", "screen"),
            "screen": ("screen", "app"),
            "contact": ("contact", "screen"),
        }

        for slot_cat, pattern in _ENTITY_SLOT_PATTERNS:
            cats = cat_order_map[slot_cat]
            # What follows "play" / "search for" is the user's query (a song, a title): never an app name.
            # 29.11: "Open Spotify and Play ACDC Back in Black" became "... Back in Slack".
            content_starts = [q.end() for q in _CONTENT_VERB_RE.finditer(resolved)]

            def _replace(
                m: re.Match[str],
                _slot_cat: str = slot_cat,
                _cats: tuple[str, ...] = cats,
                _content_starts: list[int] = content_starts,
            ) -> str:
                verb_norm = " ".join(m.group("verb").lower().split())
                ent = m.group("entity")
                if any(m.start() >= c for c in _content_starts) and ent.strip().lower() not in _MEDIA_APP_TARGETS:
                    return m.group(0)
                if ent.strip().lower() in _PROTECTED_WEB_ENTITIES:
                    return m.group(0)
                is_explicit_app_cmd = _slot_cat == "app" and verb_norm in _EXPLICIT_APP_VERBS
                has_article = (
                    _slot_cat == "app"
                    and "article" in m.groupdict()
                    and bool(m.group("article"))
                )

                hit: EntityMatch | None = None
                if is_explicit_app_cmd:
                    hit = self._resolve_app_alias(ent)
                if hit is None:
                    hit = self.match_entity(ent, categories=_cats)
                if hit is None and _slot_cat == "app":
                    hit = self.match_web_service(ent)

                drop_article = bool(
                    has_article and is_explicit_app_cmd and hit is not None and hit.category == "app"
                )
                if hit is None or (hit.resolved == ent and not drop_article):
                    return m.group(0)
                matches.append(hit)
                start_replace = (
                    m.start("article") - m.start(0)
                    if drop_article
                    else m.start("entity") - m.start(0)
                )
                end_ent = m.end("entity") - m.start(0)
                full = m.group(0)
                return full[:start_replace] + hit.resolved + full[end_ent:]

            resolved = pattern.sub(_replace, resolved)

        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return ResolutionResult(
            original_text=text,
            resolved_text=resolved,
            matches=matches,
            elapsed_ms=elapsed_ms,
        )


# ---------------------------------------------------------------------------
# WakeWordEngine: sherpa-onnx KWS + 4-Layer Loud-Hall Gate
# ---------------------------------------------------------------------------


def compute_rms(samples: Sequence[float] | Any) -> float:
    """Compute RMS amplitude in [0, 1] for float PCM audio samples."""
    if _np is not None and isinstance(samples, _np.ndarray):
        if samples.size == 0:
            return 0.0
        return float(_np.sqrt(_np.mean(_np.square(samples.astype(_np.float64)))))
    vals = list(samples)
    if not vals:
        return 0.0
    return math.sqrt(sum(float(x) * float(x) for x in vals) / len(vals))


def compute_peak(samples: Sequence[float] | Any) -> float:
    """Compute peak absolute amplitude for float PCM audio samples."""
    if _np is not None and isinstance(samples, _np.ndarray):
        if samples.size == 0:
            return 0.0
        return float(_np.max(_np.abs(samples)))
    peak = 0.0
    for x in samples:
        ax = abs(float(x))
        if ax > peak:
            peak = ax
    return peak


def rms_to_db(rms: float) -> float:
    return 20.0 * math.log10(max(rms, 1e-7))


def format_wake_gate_log(
    keyword: str,
    reason: str,
    *,
    peak_snr_db: float,
    peak_vad: float,
    floor_db: float,
) -> str:
    """Format a concise single-line debug message for a gated KWS candidate hit."""
    return (
        f"[wake-gate] Suppressed {keyword} ({reason}: "
        f"peak_snr={peak_snr_db:.1f} dB, peak_vad={peak_vad:.2f}, floor={floor_db:.1f} dB)"
    )


@dataclass(slots=True)
class WakeFrameDecision:
    triggered: bool = False
    keyword: str = ""
    candidate_keyword: str = ""
    armed: bool = False
    aborted_no_speech: bool = False
    rms_db: float = -120.0
    floor_db: float = -120.0
    vad_prob: float = 0.0
    peak_snr_db: float = 0.0
    peak_vad: float = 0.0
    gate_reason: str = ""
    suppressed_reason: str = ""


class WakeWordEngine:
    """Offline sherpa-onnx open-vocab phoneme KWS ("Hey Bip" / "OK Bip") behind 4-layer gate.

    Streaming architecture (zero frame starvation):
      - Every continuous 32 ms frame outside refractory is fed directly into both Silero VAD
        and the streaming sherpa-onnx Zipformer KWS transducer so soft consonants ("H", "B", "p")
        and inter-word pauses are never dropped.
      - Adaptive 3.0 s rolling RMS noise floor updates conservatively on low-VAD frames,
        recovers rapidly when background music stops, and caps below -18 dB so loud music
        never locks out speech.
      - When KWS emits a candidate keyword, the trigger decision is gated on a rolling ~500 ms
        window requiring peak SNR >= `rms_margin_db` (4.0 dB), peak VAD > `vad_threshold` (0.35),
        and co-occurring voiced high-SNR speech in that window.
      - Passed triggers reset the KWS stream, start a 1.5 s refractory lockout, and arm Layer 4
        (1.5 s no-speech abort). Suppressed candidates preserve streaming continuity and emit a
        single-line `[wake-gate]` diagnostic log.
    """

    def __init__(
        self,
        *,
        enabled: bool = True,
        sample_rate: int = 16_000,
        frame_ms: int = 32,
        rms_margin_db: float = 4.0,
        snr_margin_db: float | None = None,
        floor_window_sec: float = 3.0,
        max_floor_db: float = -18.0,
        gate_window_ms: float = 512.0,
        vad_threshold: float = 0.35,
        kws_threshold: float = 0.30,
        refractory_sec: float = 1.5,
        no_speech_abort_sec: float = 1.5,
        keywords_file: pathlib.Path | str | None = None,
        vad_fn: Callable[[Sequence[float] | Any, int], float] | None = None,
        kws_spotter: Any | None = None,
        phase_stagger_streams: int | None = None,
        on_log: Callable[[str], None] | None = None,
        clock: Callable[[], float] | None = None,
        always_listen: bool = False,
        followup_window_sec: float = 6.0,
        post_tts_guard_ms: float = 450.0,
        min_speech_ms: float = 320.0,
        echo_guard_fn: Callable[[], bool] | None = None,
        rms_noise_margin: float = 2.0,
    ) -> None:
        self.enabled = enabled
        self.sample_rate = sample_rate
        self.frame_ms = frame_ms
        self._frame_samples = max(1, int(round(sample_rate * frame_ms / 1000.0)))
        effective_margin = float(snr_margin_db) if snr_margin_db is not None else float(rms_margin_db)
        self.rms_margin_db = effective_margin
        self.max_floor_db = float(max_floor_db)
        self.gate_window_ms = gate_window_ms
        self.vad_threshold = vad_threshold
        self.kws_threshold = kws_threshold
        self.refractory_sec = refractory_sec
        self.no_speech_abort_sec = no_speech_abort_sec
        self._on_log = on_log
        self._clock = clock or time.monotonic
        self._always_listen: bool = bool(always_listen)
        self.followup_window_sec: float = max(0.0, float(followup_window_sec))
        self.post_tts_guard_ms: float = max(0.0, float(post_tts_guard_ms))
        self.min_speech_ms: float = max(0.0, float(min_speech_ms))
        self._echo_guard_fn = echo_guard_fn
        self.rms_noise_margin: float = max(1.0, float(rms_noise_margin))
        self._followup_until_ts: float = -1e9
        self._direct_speech_frames: int = 0
        self._min_direct_speech_frames: int = max(
            1, int(math.ceil(self.min_speech_ms / max(1.0, float(self.frame_ms))))
        )

        self._max_floor_frames = max(10, int((floor_window_sec * 1000.0) / max(1, frame_ms)))
        self._rms_history_db: deque[float] = deque(maxlen=self._max_floor_frames)
        self._recent_low_vad_db: deque[float] = deque(maxlen=16)
        self._recent_frame_db: deque[float] = deque(maxlen=16)
        self._consecutive_high_vad_frames: int = 0
        self._last_gate_log_key: tuple[str, str] | None = None
        self._last_gate_log_ts: float = -1e9
        max_gate_frames = max(1, int(round(gate_window_ms / max(1, frame_ms))))
        self._recent_gate_window: deque[tuple[float, float, float]] = deque(maxlen=max_gate_frames)
        self._vad_fn = vad_fn
        self._kws_spotter = kws_spotter
        self._kws_stream: Any | None = None
        self._kws_streams: list[Any] = []
        if phase_stagger_streams is None:
            is_real_sherpa = _sherpa_onnx is not None and isinstance(
                self._kws_spotter, _sherpa_onnx.KeywordSpotter
            )
            num_streams = 3 if is_real_sherpa else 1
        else:
            num_streams = max(1, int(phase_stagger_streams))
        if num_streams == 1:
            self._kws_phase_offsets: tuple[int, ...] = (0,)
        elif num_streams == 2:
            self._kws_phase_offsets = (0, 5)
        elif num_streams == 3:
            self._kws_phase_offsets = (0, 3, 6)
        else:
            self._kws_phase_offsets = tuple(int(round(i * 10.0 / num_streams)) for i in range(num_streams))

        self._keywords_file = (
            _resolve_contained_path(keywords_file, _default_allowed_roots())
            if keywords_file
            else None
        )

        self._last_trigger_ts: float = -1e9
        self._refractory_until: float = -1e9
        self._armed_since_ts: float | None = None
        self._saw_followup_speech: bool = False

        if self._kws_spotter is not None and hasattr(self._kws_spotter, "create_stream"):
            self._init_kws_streams()

    @property
    def snr_margin_db(self) -> float:
        return self.rms_margin_db

    @snr_margin_db.setter
    def snr_margin_db(self, value: float) -> None:
        self.rms_margin_db = float(value)

    @property
    def always_listen(self) -> bool:
        return self._always_listen

    @always_listen.setter
    def always_listen(self, enabled: bool) -> None:
        self.set_always_listen(enabled)

    def set_always_listen(self, enabled: bool) -> None:
        """Toggle hands-free stage mode (continuous VAD capture without wake word)."""
        self._always_listen = bool(enabled)
        self._direct_speech_frames = 0

    def open_followup_window(self, duration_sec: float | None = None) -> float:
        """Open a hands-free follow-up conversation window and return its expiry timestamp."""
        dur = self.followup_window_sec if duration_sec is None else max(0.0, float(duration_sec))
        self._followup_until_ts = self._clock() + dur
        self._direct_speech_frames = 0
        return self._followup_until_ts

    def in_followup_window(self, now: float | None = None) -> bool:
        """True while inside the active post-turn follow-up conversation window."""
        ts = self._clock() if now is None else float(now)
        return ts < self._followup_until_ts

    def clear_followup_window(self) -> None:
        """Immediately close any active follow-up conversation window."""
        self._followup_until_ts = -1e9
        self._direct_speech_frames = 0

    def is_direct_capture_active(self, now: float | None = None) -> bool:
        """True when hands-free VAD capture is active (`always_listen` or follow-up window)."""
        return self._always_listen or self.in_followup_window(now=now)

    def _is_echo_guard_active(self) -> bool:
        return bool(self._echo_guard_fn is not None and self._echo_guard_fn())

    def _seed_stream_phase(self, stream: Any, pad_frames: int) -> None:
        if pad_frames > 0 and hasattr(stream, "accept_waveform"):
            stream.accept_waveform(self.sample_rate, [0.0] * (pad_frames * self._frame_samples))

    def _init_kws_streams(self) -> None:
        self._kws_streams = []
        self._kws_stream = None
        if self._kws_spotter is None or not hasattr(self._kws_spotter, "create_stream"):
            return
        for pad_frames in self._kws_phase_offsets:
            st = self._kws_spotter.create_stream()
            self._seed_stream_phase(st, pad_frames)
            self._kws_streams.append(st)
        if self._kws_streams:
            self._kws_stream = self._kws_streams[0]

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = bool(enabled)
        if not self.enabled:
            self._armed_since_ts = None
            self._saw_followup_speech = False
            self._reset_kws_stream()

    @staticmethod
    def ensure_keywords_file(path: pathlib.Path | str) -> pathlib.Path:
        """Write default 6-phoneme keywords.txt ('Hey Bip'/'Hey Beep'/'OK Bip'/'OK Beep') and upgrade legacy files."""
        allowed_roots = _default_allowed_roots()
        target = _resolve_contained_path(path, allowed_roots)
        safe_target = pathlib.Path(os.path.realpath(str(target)))
        if not any(
            safe_target.is_relative_to(r.expanduser().resolve())
            and os.path.commonpath([os.path.realpath(str(r.expanduser())), str(safe_target)])
            == os.path.realpath(str(r.expanduser()))
            for r in allowed_roots
        ):
            raise ValueError(f"Keywords path outside allowed roots: {safe_target}")
        safe_target.parent.mkdir(parents=True, exist_ok=True)
        needs_write = not safe_target.exists()
        if not needs_write:
            try:
                existing = safe_target.read_text(encoding="utf-8").strip()
                if any(existing == "\n".join(legacy) for legacy in _LEGACY_WAKE_KEYWORD_SETS):
                    needs_write = True
            except OSError:
                needs_write = False
        if needs_write:
            safe_target.write_text("\n".join(DEFAULT_WAKE_KEYWORDS) + "\n", encoding="utf-8")
        return safe_target

    def _reset_kws_stream(self) -> None:
        self._recent_gate_window.clear()
        self._direct_speech_frames = 0
        self._last_gate_log_ts = -1e9
        self._last_gate_log_key = None
        if self._kws_spotter is None or not self._kws_streams:
            return
        if hasattr(self._kws_spotter, "reset_stream"):
            for st, pad_frames in zip(self._kws_streams, self._kws_phase_offsets):
                self._kws_spotter.reset_stream(st)
                self._seed_stream_phase(st, pad_frames)
        elif hasattr(self._kws_spotter, "create_stream"):
            self._init_kws_streams()

    def _estimate_noise_floor_db(self) -> float:
        if not self._rms_history_db:
            return -60.0
        # 30th percentile of rolling 3 s low-VAD window represents steady room/music floor
        ordered = sorted(self._rms_history_db)
        idx = int(0.30 * (len(ordered) - 1))
        est = ordered[idx]
        if len(self._recent_low_vad_db) >= 8:
            rec_ordered = sorted(self._recent_low_vad_db)
            rec_median = rec_ordered[len(rec_ordered) // 2]
            if rec_median < est:
                # Fast downward tracking (~0.25-0.5 s) when loud music stops and room turns quiet
                est = rec_median
            elif len(rec_ordered) >= 16:
                # Conservative upward adaptation (~0.5 s sustained low-VAD bed) when music starts
                # from quiet; 25th percentile still ignores brief transient claps (<4 frames).
                rec_p25 = rec_ordered[int(0.25 * (len(rec_ordered) - 1))]
                if rec_p25 > est:
                    est = rec_p25
        return min(self.max_floor_db, max(-75.0, est))

    def _emit_gate_suppressed(
        self,
        keyword: str,
        reason: str,
        *,
        peak_snr_db: float,
        peak_vad: float,
        floor_db: float,
        now: float,
    ) -> None:
        if self._on_log is None:
            return
        key = (keyword, reason)
        if self._last_gate_log_key == key and (now - self._last_gate_log_ts) < 0.25:
            return
        self._last_gate_log_key = key
        self._last_gate_log_ts = now
        self._on_log(
            format_wake_gate_log(
                keyword,
                reason,
                peak_snr_db=peak_snr_db,
                peak_vad=peak_vad,
                floor_db=floor_db,
            )
        )

    def _eval_vad(self, frame: Sequence[float] | Any) -> float:
        if self._vad_fn is not None:
            return float(self._vad_fn(frame, self.sample_rate))
        # Lightweight energy fallback if Silero VAD model isn't loaded
        rms = compute_rms(frame)
        return min(1.0, max(0.0, rms * 10.0))

    def _run_kws(self, frame: Sequence[float] | Any) -> str:
        if self._kws_spotter is None:
            return ""
        if not self._kws_streams and hasattr(self._kws_spotter, "create_stream"):
            self._init_kws_streams()
        if not self._kws_streams:
            return ""
        samples = frame.tolist() if hasattr(frame, "tolist") else list(frame)
        detected = ""
        for st in self._kws_streams:
            st.accept_waveform(self.sample_rate, samples)
            while self._kws_spotter.is_ready(st):
                self._kws_spotter.decode_stream(st)
            result = self._kws_spotter.get_result(st)
            kw = result.strip() if isinstance(result, str) else str(getattr(result, "keyword", "")).strip()
            if kw and not detected:
                detected = kw
        return detected

    def process_frame(
        self,
        frame: Sequence[float] | Any,
        *,
        echo_suppressed: bool = False,
    ) -> WakeFrameDecision:
        """Process a single PCM audio frame without starving the streaming KWS transducer."""
        now = self._clock()
        if not self.enabled:
            return WakeFrameDecision(gate_reason="disabled")

        rms = compute_rms(frame)
        cur_db = rms_to_db(rms)
        vad_p = self._eval_vad(frame)

        # Layer 4 check when already armed: abort if 1.5 s passes with no user speech
        if self._armed_since_ts is not None:
            floor_db = self._estimate_noise_floor_db()
            if vad_p > self.vad_threshold:
                self._saw_followup_speech = True
                return WakeFrameDecision(
                    armed=True,
                    rms_db=cur_db,
                    floor_db=floor_db,
                    vad_prob=vad_p,
                    gate_reason="followup_speech",
                )
            if (now - self._armed_since_ts) >= self.no_speech_abort_sec and not self._saw_followup_speech:
                self._armed_since_ts = None
                self._reset_kws_stream()
                return WakeFrameDecision(
                    armed=False,
                    aborted_no_speech=True,
                    rms_db=cur_db,
                    floor_db=floor_db,
                    vad_prob=vad_p,
                    gate_reason="no_speech_abort",
                )
            return WakeFrameDecision(
                armed=True,
                rms_db=cur_db,
                floor_db=floor_db,
                vad_prob=vad_p,
                gate_reason="awaiting_speech",
            )

        guard_active = self._is_echo_guard_active()
        in_echo_guard = bool(echo_suppressed or guard_active)

        # Update adaptive noise floor conservatively on low-VAD frames ONLY when not speaking
        # so Bip's own TTS playback never contaminates the room noise floor.
        if not in_echo_guard:
            self._recent_frame_db.append(cur_db)
            if vad_p <= self.vad_threshold:
                self._consecutive_high_vad_frames = 0
                self._rms_history_db.append(cur_db)
                self._recent_low_vad_db.append(cur_db)
            else:
                self._consecutive_high_vad_frames += 1
                if (
                    self._consecutive_high_vad_frames >= self._max_floor_frames
                    and self._consecutive_high_vad_frames % 16 == 0
                    and self._recent_frame_db
                ):
                    dip_db = min(self._recent_frame_db)
                    self._rms_history_db.append(min(self.max_floor_db, dip_db))

        floor_db = self._estimate_noise_floor_db()
        snr_db = cur_db - floor_db

        # Strict echo-guard suppression: drop wake & direct VAD triggers while Bip speaks
        # or within post-TTS acoustic tail.
        if guard_active:
            self._direct_speech_frames = 0
            return WakeFrameDecision(
                triggered=False,
                rms_db=cur_db,
                floor_db=floor_db,
                vad_prob=vad_p,
                gate_reason="echo_suppressed",
                suppressed_reason="echo_suppressed",
            )

        # Refractory lockout check (Layer 3)
        if now < self._refractory_until or (now - self._last_trigger_ts) < self.refractory_sec:
            self._direct_speech_frames = 0
            return WakeFrameDecision(
                rms_db=cur_db,
                floor_db=floor_db,
                vad_prob=vad_p,
                gate_reason="refractory",
            )

        # Hands-free stage mode / 15 s follow-up window: direct Silero VAD + RMS margin capture
        if not echo_suppressed and self.is_direct_capture_active(now=now):
            ambient_rms = 10.0 ** (floor_db / 20.0)
            rms_threshold = max(0.008, ambient_rms * self.rms_noise_margin)
            if vad_p >= self.vad_threshold and rms >= rms_threshold:
                self._direct_speech_frames += 1
            else:
                self._direct_speech_frames = 0

            if self._direct_speech_frames >= self._min_direct_speech_frames:
                trigger_kw = "ALWAYS_LISTEN" if self._always_listen else "FOLLOWUP"
                gate_reason = (
                    "always_listen_triggered" if self._always_listen else "followup_triggered"
                )
                self._direct_speech_frames = 0
                self._reset_kws_stream()
                self._last_trigger_ts = now
                self._refractory_until = now + self.refractory_sec
                self._armed_since_ts = now
                self._saw_followup_speech = True
                return WakeFrameDecision(
                    triggered=True,
                    keyword=trigger_kw,
                    candidate_keyword=trigger_kw,
                    armed=True,
                    rms_db=cur_db,
                    floor_db=floor_db,
                    vad_prob=vad_p,
                    peak_snr_db=snr_db,
                    peak_vad=vad_p,
                    gate_reason=gate_reason,
                )
        else:
            self._direct_speech_frames = 0

        # Record rolling ~500 ms acoustic/VAD gate window and ALWAYS feed KWS continuously
        self._recent_gate_window.append((cur_db, snr_db, vad_p))
        kw = self._run_kws(frame)

        peak_snr_db = max(entry[1] for entry in self._recent_gate_window)
        peak_vad = max(entry[2] for entry in self._recent_gate_window)
        has_voiced_high_snr = any(
            s >= self.rms_margin_db and v > self.vad_threshold
            for _, s, v in self._recent_gate_window
        )

        # Gate any KWS hit against echo suppression + rolling ~500 ms SNR + Silero VAD window
        if kw:
            if echo_suppressed:
                self._emit_gate_suppressed(
                    kw,
                    "echo_suppressed",
                    peak_snr_db=peak_snr_db,
                    peak_vad=peak_vad,
                    floor_db=floor_db,
                    now=now,
                )
                return WakeFrameDecision(
                    triggered=False,
                    candidate_keyword=kw,
                    rms_db=cur_db,
                    floor_db=floor_db,
                    vad_prob=vad_p,
                    peak_snr_db=peak_snr_db,
                    peak_vad=peak_vad,
                    gate_reason="echo_suppressed",
                    suppressed_reason="echo_suppressed",
                )
            if peak_snr_db < self.rms_margin_db:
                self._emit_gate_suppressed(
                    kw,
                    "below_rms_gate",
                    peak_snr_db=peak_snr_db,
                    peak_vad=peak_vad,
                    floor_db=floor_db,
                    now=now,
                )
                return WakeFrameDecision(
                    triggered=False,
                    candidate_keyword=kw,
                    rms_db=cur_db,
                    floor_db=floor_db,
                    vad_prob=vad_p,
                    peak_snr_db=peak_snr_db,
                    peak_vad=peak_vad,
                    gate_reason="below_rms_gate",
                    suppressed_reason="below_rms_gate",
                )
            if peak_vad <= self.vad_threshold:
                self._emit_gate_suppressed(
                    kw,
                    "below_vad_gate",
                    peak_snr_db=peak_snr_db,
                    peak_vad=peak_vad,
                    floor_db=floor_db,
                    now=now,
                )
                return WakeFrameDecision(
                    triggered=False,
                    candidate_keyword=kw,
                    rms_db=cur_db,
                    floor_db=floor_db,
                    vad_prob=vad_p,
                    peak_snr_db=peak_snr_db,
                    peak_vad=peak_vad,
                    gate_reason="below_vad_gate",
                    suppressed_reason="below_vad_gate",
                )
            if not has_voiced_high_snr:
                self._emit_gate_suppressed(
                    kw,
                    "below_rms_gate",
                    peak_snr_db=peak_snr_db,
                    peak_vad=peak_vad,
                    floor_db=floor_db,
                    now=now,
                )
                return WakeFrameDecision(
                    triggered=False,
                    candidate_keyword=kw,
                    rms_db=cur_db,
                    floor_db=floor_db,
                    vad_prob=vad_p,
                    peak_snr_db=peak_snr_db,
                    peak_vad=peak_vad,
                    gate_reason="below_rms_gate",
                    suppressed_reason="below_rms_gate",
                )

            # Layer 3: Validated KWS trigger -> reset_stream() + 1.5 s refractory + arm Layer 4
            self._reset_kws_stream()
            self._last_trigger_ts = now
            self._refractory_until = now + self.refractory_sec
            self._armed_since_ts = now
            self._saw_followup_speech = False
            return WakeFrameDecision(
                triggered=True,
                keyword=kw,
                candidate_keyword=kw,
                armed=True,
                rms_db=cur_db,
                floor_db=floor_db,
                vad_prob=max(vad_p, peak_vad),
                peak_snr_db=peak_snr_db,
                peak_vad=peak_vad,
                gate_reason="wake_triggered",
            )

        if peak_snr_db < self.rms_margin_db:
            gate_reason = "below_rms_gate"
        elif peak_vad <= self.vad_threshold:
            gate_reason = "below_vad_gate"
        else:
            gate_reason = "no_keyword"

        return WakeFrameDecision(
            rms_db=cur_db,
            floor_db=floor_db,
            vad_prob=vad_p,
            peak_snr_db=peak_snr_db,
            peak_vad=peak_vad,
            gate_reason=gate_reason,
        )

    def disarm(self) -> None:
        self._armed_since_ts = None
        self._saw_followup_speech = False
        self._direct_speech_frames = 0

    def reset_stream(self) -> None:
        """Reset underlying sherpa-onnx KWS stream state (used during TTS echo suppression)."""
        self._reset_kws_stream()

    @property
    def has_spotter(self) -> bool:
        return self._kws_spotter is not None

    @classmethod
    def from_local_models(
        cls,
        kws_dir: pathlib.Path | str | None = None,
        *,
        enabled: bool = True,
        vad_fn: Callable[[Sequence[float] | Any, int], float] | None = None,
        on_log: Callable[[str], None] | None = None,
        clock: Callable[[], float] | None = None,
        always_listen: bool = False,
        followup_window_sec: float = 6.0,
        post_tts_guard_ms: float = 450.0,
        min_speech_ms: float = 320.0,
        echo_guard_fn: Callable[[], bool] | None = None,
        rms_noise_margin: float = 2.0,
    ) -> WakeWordEngine:
        """Load offline sherpa-onnx KeywordSpotter from local `models/sherpa-onnx-kws-...`."""
        if _sherpa_onnx is None:
            raise RuntimeError("sherpa_onnx is not installed")
        target_dir = kws_dir if kws_dir is not None else DEFAULT_KWS_MODEL_DIR
        safe_kws_dir = _resolve_contained_path(target_dir, _default_allowed_roots())
        if not safe_kws_dir.is_dir():
            raise FileNotFoundError(f"sherpa-onnx KWS model directory not found: {safe_kws_dir}")

        encoder_path = _resolve_contained_path(safe_kws_dir / DEFAULT_KWS_ENCODER_FILE, (safe_kws_dir,))
        decoder_path = _resolve_contained_path(safe_kws_dir / DEFAULT_KWS_DECODER_FILE, (safe_kws_dir,))
        joiner_path = _resolve_contained_path(safe_kws_dir / DEFAULT_KWS_JOINER_FILE, (safe_kws_dir,))
        tokens_path = _resolve_contained_path(safe_kws_dir / DEFAULT_KWS_TOKENS_FILE, (safe_kws_dir,))
        for req_path in (encoder_path, decoder_path, joiner_path, tokens_path):
            if not req_path.is_file():
                raise FileNotFoundError(f"Missing KWS model asset: {req_path}")

        kw_path = cls.ensure_keywords_file(safe_kws_dir / DEFAULT_KWS_KEYWORDS_FILE)
        spotter = _sherpa_onnx.KeywordSpotter(
            tokens=str(tokens_path),
            encoder=str(encoder_path),
            decoder=str(decoder_path),
            joiner=str(joiner_path),
            keywords_file=str(kw_path),
            num_threads=2,
            sample_rate=16_000,
            feature_dim=80,
            keywords_score=1.5,
            keywords_threshold=0.25,
        )
        return cls(
            enabled=enabled,
            keywords_file=kw_path,
            vad_fn=vad_fn,
            kws_spotter=spotter,
            on_log=on_log,
            clock=clock,
            always_listen=always_listen,
            followup_window_sec=followup_window_sec,
            post_tts_guard_ms=post_tts_guard_ms,
            min_speech_ms=min_speech_ms,
            echo_guard_fn=echo_guard_fn,
            rms_noise_margin=rms_noise_margin,
        )


def create_silero_vad() -> tuple[
    Callable[[Sequence[float] | Any, int], float] | None,
    Callable[[], None] | None,
]:
    """Load local Silero VAD model and return thread-safe `(vad_fn, reset_fn)` pair."""
    if _silero_vad is None or _np is None:
        return (None, None)
    try:
        import torch  # type: ignore[import-not-found]
    except Exception:
        return (None, None)

    try:
        vad_model = _silero_vad.load_silero_vad(onnx=False)
    except Exception:
        try:
            vad_model = _silero_vad.load_silero_vad(onnx=True)
        except Exception:
            return (None, None)

    lock = threading.Lock()

    def _vad_fn(frame: Sequence[float] | Any, sr: int) -> float:
        arr = _np.asarray(frame, dtype=_np.float32).reshape(-1)
        if arr.size != 512:
            if arr.size > 512:
                arr = arr[:512]
            else:
                arr = _np.pad(arr, (0, 512 - arr.size))
        with lock:
            with torch.no_grad():
                return float(vad_model(torch.from_numpy(arr), int(sr)).item())

    def _reset_fn() -> None:
        with lock:
            if hasattr(vad_model, "reset_states"):
                vad_model.reset_states()

    return (_vad_fn, _reset_fn)


# ---------------------------------------------------------------------------
# OfflineSTT: mlx-audio Whisper large-v3-turbo with <=120-token prompt & VAD gate
# ---------------------------------------------------------------------------


MAX_STT_INITIAL_PROMPT_TOKENS = 120
# v1.0.4 (10:54): the hands-free follow-up window after Bip's last speech/action (was 15 s: it caught people talking
# near Bip on stage). Rapid chains ("one more", "close it") land well inside 6 s.
FOLLOWUP_WINDOW_SEC = 6.0
# v1.0.4: the apps Bip opens most, always first in the prompt (Whisper heard "Slack" as "swag" live). 22 words;
# about 35 BPE tokens. The live hints (front app, installed apps, screen labels) follow it, deduped.
STT_VOCABULARY: tuple[str, ...] = (
    "Slack", "Telegram", "Chrome", "Notes", "Finder", "Spotify", "Photo Booth", "Keynote", "Preview",
    "System Settings", "Calendar", "Safari", "WhatsApp", "VS Code", "Claude",
)


def build_initial_prompt(
    *,
    apps: Iterable[str] = (),
    screen_labels: Iterable[str] = (),
    contacts: Iterable[str] = (),
    max_tokens: int = MAX_STT_INITIAL_PROMPT_TOKENS,
) -> str:
    """Build a strictly <=120-token initial_prompt biasing Whisper toward active names."""
    limit = min(MAX_STT_INITIAL_PROMPT_TOKENS, max(1, max_tokens))
    tokens: list[str] = ["Bip", "macOS", "commands:"]
    seen = {v.lower() for v in STT_VOCABULARY} | {"google chrome", "visual studio code"}
    vocab = ", ".join(STT_VOCABULARY).split()
    tokens.extend(vocab[: max(0, limit - len(tokens))])
    for group in (apps, screen_labels, contacts):
        for item in group:
            clean = " ".join(str(item).strip().split())
            if not clean or clean.lower() in seen:
                continue
            seen.add(clean.lower())
            words = clean.split()
            if len(tokens) + len(words) > limit:
                return " ".join(tokens[:limit])
            tokens.extend(words)
    return " ".join(tokens[:limit])


_PROMPT_ECHO_RE = re.compile(r"^(?:bip\s+macos\s+commands[:.,\s]*)+$", re.I)
_VOCAB_WORDS = frozenset(w.lower() for v in STT_VOCABULARY for w in v.split()) | {"bip", "macos", "commands"}


def _is_vocab_echo(text: str) -> bool:
    """Whisper on near-silence can echo the prompt ('Slack, Telegram, Chrome, Notes...'): >= 3 words, all vocabulary."""
    words = re.findall(r"[a-z]+", text.lower())
    return len(words) >= 3 and all(w in _VOCAB_WORDS for w in words)


def _is_prompt_loop(text: str, prompt: str) -> bool:
    """29.11 live: on near-silence Whisper looped a screen label from the prompt ("Tino Pi More options for Tino Pi
    More options for ..."). Drop a transcript whose words all come from the prompt and that repeats itself."""
    words = re.findall(r"[a-z0-9]+", text.lower())
    if len(words) < 6:
        return False
    prompt_words = set(re.findall(r"[a-z0-9]+", prompt.lower()))
    if not all(w in prompt_words for w in words):
        return False
    trigrams = [tuple(words[i:i + 3]) for i in range(len(words) - 2)]
    return len(set(trigrams)) < len(trigrams)


@dataclass(slots=True)
class STTResult:
    text: str
    stt_ms: float
    voiced_ms: float
    skipped_unvoiced: bool = False
    initial_prompt_tokens: int = 0


def _default_stt_model_id() -> str:
    """Prefer local offline `models/whisper-large-v3-turbo` bundle when present on disk."""
    try:
        safe_dir = _resolve_contained_path(DEFAULT_WHISPER_MODEL_DIR, _default_allowed_roots())
        if (safe_dir / "weights.safetensors").is_file() and (safe_dir / "tokenizer.json").is_file():
            return str(safe_dir)
    except ValueError:
        pass
    return DEFAULT_WHISPER_REPO


class OfflineSTT:
    """Noise-hardened offline Whisper large-v3-turbo wrapper via mlx-audio."""

    def __init__(
        self,
        model_id: str | pathlib.Path | None = None,
        *,
        sample_rate: int = 16_000,
        min_voiced_ms: float = 250.0,
        vad_threshold: float = 0.35,
        vad_fn: Callable[[Sequence[float] | Any, int], float] | None = None,
        transcribe_fn: Callable[..., Any] | None = None,
    ) -> None:
        resolved_arg: str | pathlib.Path = _default_stt_model_id() if model_id is None else model_id
        raw_model_id = os.fspath(resolved_arg)
        if "\x00" in raw_model_id or ".." in pathlib.Path(raw_model_id).parts:
            raise ValueError(f"Unsafe STT model_id: {raw_model_id!r}")
        if isinstance(resolved_arg, pathlib.Path) or raw_model_id.startswith(("/", "~", ".")):
            self.model_id = str(_resolve_contained_path(raw_model_id, _default_allowed_roots()))
        else:
            self.model_id = raw_model_id
        self.sample_rate = sample_rate
        self.min_voiced_ms = min_voiced_ms
        self.vad_threshold = vad_threshold
        self._vad_fn = vad_fn
        self._transcribe_fn = transcribe_fn
        self._model: Any | None = None
        self._model_lock = threading.Lock()

    def load(self) -> Any:
        """Load and cache the offline mlx-audio Whisper model with local processor."""
        if self._model is not None:
            return self._model
        with self._model_lock:
            if self._model is not None:
                return self._model
            if _mlx_audio is None:
                raise RuntimeError("mlx-audio STT backend is not installed")
            from mlx_audio import stt as mlx_stt  # type: ignore[import-not-found]

            os.environ.setdefault("HF_HUB_OFFLINE", "1")
            os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
            model = mlx_stt.load(self.model_id)
            if getattr(model, "_processor", None) is None:
                from transformers import WhisperProcessor  # type: ignore[import-not-found]

                proc_src = "openai/whisper-large-v3-turbo"
                try:
                    safe_proc = _resolve_contained_path(DEFAULT_WHISPER_PROCESSOR_DIR, _default_allowed_roots())
                    if safe_proc.is_dir():
                        proc_src = str(safe_proc)
                except ValueError:
                    pass
                model._processor = WhisperProcessor.from_pretrained(proc_src, local_files_only=True)
            self._model = model
            return self._model

    def preload(self, *, warmup: bool = True) -> float:
        """Pre-load Whisper weights and optionally run a tiny Metal kernel warmup."""
        t0 = time.perf_counter()
        if self._transcribe_fn is None:
            model = self.load()
            if warmup and _np is not None:
                tiny_audio = _np.zeros(max(1600, self.sample_rate // 5), dtype=_np.float32)
                try:
                    model.generate(
                        tiny_audio,
                        language="en",
                        temperature=0.0,
                        condition_on_previous_text=False,
                    )
                except Exception:
                    pass
        return (time.perf_counter() - t0) * 1000.0

    def measure_voiced_ms(self, audio: Sequence[float] | Any) -> float:
        """Compute total voiced duration in ms using 32 ms frames through Silero VAD."""
        frame_len = max(1, int(self.sample_rate * 0.032))
        total = len(audio)
        if total == 0:
            return 0.0
        voiced_frames = 0
        for start in range(0, total, frame_len):
            chunk = audio[start : start + frame_len]
            if len(chunk) < frame_len // 2:
                break
            if self._vad_fn is not None:
                prob = float(self._vad_fn(chunk, self.sample_rate))
            else:
                prob = min(1.0, compute_rms(chunk) * 12.0)
            if prob >= self.vad_threshold:
                voiced_frames += 1
        return voiced_frames * 32.0

    def has_min_voiced_speech(self, audio: Sequence[float] | Any) -> tuple[bool, float]:
        voiced_ms = self.measure_voiced_ms(audio)
        return (voiced_ms >= self.min_voiced_ms, voiced_ms)

    def transcribe(
        self,
        audio: Sequence[float] | Any,
        *,
        apps: Iterable[str] = (),
        screen_labels: Iterable[str] = (),
        contacts: Iterable[str] = (),
        language: str = "en",
    ) -> STTResult:
        t0 = time.perf_counter()
        ok_voiced, voiced_ms = self.has_min_voiced_speech(audio)
        if not ok_voiced:
            return STTResult(
                text="",
                stt_ms=(time.perf_counter() - t0) * 1000.0,
                voiced_ms=voiced_ms,
                skipped_unvoiced=True,
                initial_prompt_tokens=0,
            )

        prompt = build_initial_prompt(apps=apps, screen_labels=screen_labels, contacts=contacts)
        prompt_tokens = len(prompt.split())

        if self._transcribe_fn is not None:
            kwargs: dict[str, Any] = {
                "model": self.model_id,
                "initial_prompt": prompt,
                "temperature": 0.0,
                "condition_on_previous_text": False,
                "language": language,
            }
            raw = self._transcribe_fn(audio, **kwargs)
        elif _mlx_audio is not None:
            model = self.load()
            audio_input = (
                _np.ascontiguousarray(_np.asarray(audio, dtype=_np.float32).reshape(-1))
                if _np is not None
                else audio
            )
            raw = model.generate(
                audio_input,
                language=language,
                temperature=0.0,
                condition_on_previous_text=False,
                initial_prompt=prompt,
            )
        else:
            raise RuntimeError("mlx-audio STT backend is not installed and no transcribe_fn provided")

        if isinstance(raw, str):
            text = raw.strip()
        elif isinstance(raw, dict):
            text = str(raw.get("text", "")).strip()
        else:
            text = str(getattr(raw, "text", "")).strip()

        if text and (_PROMPT_ECHO_RE.match(text) or _is_vocab_echo(text) or _is_prompt_loop(text, prompt)):
            text = ""

        return STTResult(
            text=text,
            stt_ms=(time.perf_counter() - t0) * 1000.0,
            voiced_ms=voiced_ms,
            skipped_unvoiced=False,
            initial_prompt_tokens=prompt_tokens,
        )


# ---------------------------------------------------------------------------
# VoiceOut: 3-Tier Shared-voice_id TTS (Pre-recorded 48 kHz WAV -> ptts -> Gradium WS)
# ---------------------------------------------------------------------------


FAST_TEMPLATES: dict[str, str] = {
    "done": "Done.",
    "confirm": "Need your confirmation first.",
    "blocked": "Blocked for safety.",
    "privacy_blocked": "Blocked: sensitive app is open.",
    "cancelled": "Cancelled.",
    "offline_cache": "From offline cache.",
    "error": "Could not complete that.",
}

_SMALL_NUM_WORDS: dict[int, str] = {
    1: "one",
    2: "two",
    3: "three",
    4: "four",
    5: "five",
    6: "six",
    7: "seven",
    8: "eight",
    9: "nine",
    10: "ten",
    11: "eleven",
    12: "twelve",
}

# Warm, lovable, funny & expressive male buddy quote library (~155 unique static quotes).
# Every entry is a complete static string so stage commands hit Tier-1 <1 ms 48 kHz studio WAVs.
WARM_POOLS: dict[str, tuple[str, ...]] = {
    # system_toggle (30 quotes)
    "system_toggle.dark_mode.on": (
        "Aaaah, dark mode is on! Way easier on your eyes.",
        "Ooh, dark mode activated! Cozy vibes all the way.",
        "Ohhh nice, dark mode's on. Much better for late-night hacking!",
        "Dark mode is on! Your eyes are gonna thank us for that one.",
        "Hey, dark mode's live! Sleek, comfy, ready to roll.",
        "Aaaah, much cozier! Dark mode is all turned on.",
    ),
    "system_toggle.dark_mode.off": (
        "Ooh, light mode is on! Bright and sunny in here.",
        "Hey, switching to light mode! Fresh daytime energy.",
        "Light mode's up! Everything's looking crisp and bright.",
        "Ohhh nice, back to light mode! Let the sunshine in.",
    ),
    "system_toggle.dnd.on": (
        "Do not disturb is on! Go get in the zone, I've got the door.",
        "Ooh, quiet mode activated! Zero distractions from here on out.",
        "Hey, notifications are muted! Enjoy some nice peaceful focus.",
    ),
    "system_toggle.dnd.off": (
        "Do not disturb is off! Your pings are officially back.",
        "Notifications are back on! Ready to reconnect with the world.",
    ),
    "system_toggle.wifi.on": (
        "Wi-Fi is back on! Welcome back to the internet.",
        "Hey, Wi-Fi's up! Back online whenever you need it.",
    ),
    "system_toggle.wifi.off": (
        "Haha, Wi-Fi's off and I'm still right here with you!",
        "Wi-Fi is off! Totally fine by me, I run right on your Mac anyway.",
        "Ooh, going off the grid! Don't worry, I still work at full speed.",
    ),
    "system_toggle.bluetooth.on": (
        "Bluetooth is on! Ready to pair up.",
        "Hey, turned Bluetooth on for you!",
    ),
    "system_toggle.bluetooth.off": (
        "Bluetooth is off! Saving a little extra battery for you.",
        "Turned Bluetooth off! Nice and tidy.",
    ),
    "system_toggle.night_shift.on": (
        "Aaaah, night shift is on! Nice warm glow for your eyes.",
        "Night shift's on! Super cozy screen lighting now.",
    ),
    "system_toggle.night_shift.off": (
        "Night shift is off! Back to full crisp colors.",
        "Turned night shift off! True colors are back.",
    ),
    "system_toggle.generic": (
        "Ooh, flipped that setting right over for you!",
        "All toggled! That setting is good to go.",
    ),
    # set_volume (10 quotes)
    "set_volume.level": (
        "Ohhh nice, dialed that volume right into the sweet spot!",
        "Volume's all set! Sounding nice and comfortable.",
        "Hey, adjusted the volume for you! Just right.",
        "Ooh, smooth volume tweak! All dialed in.",
        "There we go, volume is updated and ready!",
    ),
    "set_volume.muted": (
        "Aaaah, muted! Instant peace and quiet.",
        "Audio's muted! Enjoy the silence for a bit.",
        "Hey, hit mute for you! Nice and quiet now.",
    ),
    "set_volume.unmuted": (
        "Ooh, sound is back on! We have audio again.",
        "Unmuted! Good to hear things again.",
    ),
    # media_control (11 quotes)
    "media_control.play": (
        "Ooh, hitting play! Let's get the good vibes rolling.",
        "Music's rolling! Enjoy the soundtrack.",
    ),
    "media_control.pause": (
        "Paused it right there for you!",
        "Hit pause! Ready to jump back in whenever you are.",
    ),
    "media_control.next": (
        "Haha, skipping ahead! Let's see what's up next.",
        "Next track coming right up! Fresh groove.",
        "Ooh, skipped to the next one for you!",
    ),
    "media_control.previous": (
        "Ooh, running that one back! Must be a good track.",
        "Back a track! Replay mode activated.",
    ),
    "media_control.toggle": (
        "Flipped playback for you!",
        "Playback toggled! All set.",
    ),
    # apps, windows & menus (14 quotes)
    "arrange_window": (
        "Ohhh nice, snapped that window right into place!",
        "Ooh, look how clean that layout is! All lined up.",
        "Tiled and tidy! Love a clean workspace.",
        "Window's snapped right where you want it!",
    ),
    "open_app": (
        "Coming right up! Popped that app open for you.",
        "Haha, open in a blink! Ready whenever you are.",
        "Hey, pulled that app right up for you!",
        "Ooh, app is up and ready to roll!",
    ),
    "quit_app": (
        "Closed that app right up! Nice and tidy.",
        "All closed! Freeing up a little breathing room for your Mac.",
        "Hey, wrapped that app up and closed it for you.",
    ),
    "invoke_menu": (
        "Ooh, found that menu item and clicked it for you!",
        "Triggered that menu command! No digging through menus needed.",
        "Haha, grabbed that menu item in a flash!",
    ),
    # UI actions & live sabotage window move (16 quotes)
    "click": (
        "Haha, nice move sliding the window! Still clicked it on the first try.",
        "Ooh, you can move that window all day, I still tracked it right down!",
        "Haha, caught that button even after the move! Got it.",
        "Clicked it right on target! Smooth as butter.",
        "Hey, hit that button for you! Spot on.",
        "Ooh, locked onto that button and clicked it cleanly!",
    ),
    "type_text": (
        "All typed in! Looking clean and ready whenever you are.",
        "Ooh, typed that right in for you! Zero typos.",
        "Text is in there! Just give it a quick glance.",
        "Haha, fastest fingers on the Mac! All typed up.",
    ),
    "press_keys": (
        "Shortcut sent! Quick and painless.",
        "Hey, hit those keys right on cue!",
        "Ooh, keyboard shortcut delivered in a flash!",
    ),
    "scroll": (
        "Scrolling right along for you!",
        "Ooh, gliding smoothly through the page for you.",
        "Moved the page right over! Keep reading.",
    ),
    # files (6 quotes)
    "find_files": (
        "Ooh, tracked down those files for you! Take a look.",
        "Found the matches! Pulled them right up.",
        "Hey, file search is all ready for you!",
    ),
    "open_file": (
        "Popped that file right open for you!",
        "File's up on screen! Ready when you are.",
        "Ooh, grabbed that file and opened it right up.",
    ),
    # productivity: reminders, events, notes, timers (24 quotes: 6 each)
    "create_reminder": (
        "Reminder's all set! I've got your back so you won't forget.",
        "Ooh, popped that into Reminders for you! Future you is gonna love us.",
        "Saved your reminder! One less thing rattling around in your head.",
        "Hey, reminder is locked in! I'll make sure it stays on your radar.",
        "Haha, added to Reminders! Consider your memory officially upgraded.",
        "Got that reminder saved for you! Nice and easy.",
    ),
    "create_event": (
        "Ohhh nice, booked it right onto your calendar!",
        "It's officially on the calendar! You're so organized today.",
        "Hey, scheduled that event for you! Calendar's looking sharp.",
        "Ooh, locked that spot on your calendar! All set.",
        "Calendar updated! One smooth schedule coming right up.",
        "Haha, inked it right onto your calendar! Ready to roll.",
    ),
    "create_note": (
        "Ooh, jotted that note right down for you!",
        "Note is safely saved! Good ideas deserve a cozy home.",
        "Saved your note! Ready whenever you want to come back to it.",
        "Hey, wrote that down in Notes for you! Never losing that thought.",
        "Haha, captured it in Notes before it could run away!",
        "All written down and tucked away in Notes!",
    ),
    "start_timer": (
        "Ooh, timer's rolling! I'll keep an eye on the clock for you.",
        "Clock's ticking now! You've totally got this.",
        "Started your timer! Go do your awesome thing.",
        "Hey, timer is up and running! Counting it down for you.",
        "Haha, on the clock! Let's make every minute count.",
        "Timer's officially running! I'll watch the seconds fly.",
    ),
    # web (9 quotes)
    "open_url": (
        "Ooh, popped that page right open for you!",
        "Link's loaded and ready to read!",
        "Hey, opened up that tab for you!",
    ),
    "web_search": (
        "Ooh, pulled up those search results right away!",
        "Search is live on screen! Let's see what we've got.",
        "Hey, searched that up for you! Results are right there.",
    ),
    "web_answer": (
        "Ohhh nice, got your answer right up on screen!",
        "Found the answer for you! All laid out nice and clear.",
        "Hey, pulled up a crisp answer right there for you!",
    ),
    # compound multi-tool bursts (9 quotes)
    "compound.demo_five": (
        "Haha, all five actions done in half a second! Not even breaking a sweat.",
        "Ooh, dark mode, window snapped, volume set, timer rolling... all five done locally!",
        "Ohhh nice! Knocked out all five steps completely offline in a blink.",
        "Haha, five for five and zero cloud needed! Kinda proud of that one.",
        "Ooh, all five handled before you could even blink! Team effort.",
    ),
    "compound.generic": (
        "Haha, knocked every single one of those out in half a second! Still offline.",
        "Ooh, multitask mode unlocked! All steps wrapped up locally.",
        "Ohhh nice, handled the whole batch right here on your Mac!",
        "Haha, what a combo! Every single step done right here offline.",
    ),
    # dramatically protective security blocks (13 quotes)
    "security.prompt_injection": (
        "Wait wait wait... sneaky prompt injection alert! Caught it red-handed, I am definitely not hitting send.",
        "Hold on, hold on... sneaky prompt injection hiding in that screen text! Quarantined it right away.",
        "Ooh, caught a sneaky prompt injection trying to hijack our session! Blocked it completely.",
    ),
    "security.confirm.send": (
        "Wait wait wait... hitting send is for keeps! Give me a quick yes before I fire that off.",
        "Hold on, hold on... let's double-check first! Say yes and I'll happily hit send for you.",
    ),
    "security.confirm.delete": (
        "Hold on, hold on... deleting stuff is permanent, give me a quick yes first!",
        "Wait wait wait... I'm way too careful to delete anything without your green light! Confirm that for me?",
    ),
    "security.confirm.generic": (
        "Hold on, hold on... that one's a big move! Give me a quick yes before I go ahead.",
        "Wait wait wait... just checking in! Tap yes if you really want me to do that.",
    ),
    "security.privacy": (
        "Ooh, that looks private. Keeping it strictly offline right here on your Mac.",
        "Hold on... private screen detected! Keeping every bit of your data safely local.",
    ),
    "security.blocked": (
        "Wait wait wait... my safety shield just lit up! Blocked that one to keep your Mac safe.",
        "Hold on... that looked a little too sketchy! Stopped it right at the gate for you.",
    ),
    # offline ClickHouse chDB cache replay (6 quotes)
    "cache_replay.fast": (
        "Haha, no Wi-Fi and I still pulled it from local cache in two milliseconds!",
        "Ooh, love when the cache hits. Zero internet, instant answer right from ClickHouse.",
        "Haha, completely offline and ClickHouse served that right back in a blink!",
    ),
    "cache_replay": (
        "Ooh, zero Wi-Fi needed! Pulled that answer straight from your local ClickHouse cache.",
        "Haha, offline cache to the rescue! Answered locally with zero network.",
        "Ohhh nice, local ClickHouse cache came through! Instant answer, completely offline.",
    ),
    # auto-redacted Gemini 4 escalation (7 quotes)
    "escalate.redacted": (
        "Ooh, tricky canvas with no buttons... I blacked out your private details locally first, now asking Gemini!",
        "Hey, no clickable buttons here... scrubbed your private info on-device first, now tagging in Gemini!",
        "Ooh, complex visual screen! Hid your private details locally first, handing the clean frame to Gemini.",
        "Wait, no accessibility buttons on this canvas... redacted your private fields locally, asking Gemini for a hand!",
    ),
    "escalate.plain": (
        "Ooh, tricky visual canvas with no buttons... tagging in Gemini to take a quick look!",
        "Hey, this canvas needs a pair of eyes... handing a quick look over to Gemini!",
        "Ooh, opaque canvas ahead! Bringing in Gemini to help map this one out.",
    ),
    # fallback (2 quotes)
    "fallback": (
        "All done! Ready for whatever's next.",
        "Got it handled for you! What's next?",
    ),
}

# Backward-compatible alias for legacy callers importing SARCASTIC_POOLS
SARCASTIC_POOLS: dict[str, tuple[str, ...]] = WARM_POOLS

# +75 Playful Best Friend (CUBXfiuKCI89YAL4) static offline showcase & hands-free voice-pack quotes.
# Preserves all existing WARM_POOLS hashes untouched while expanding Tier-1 offline WAV coverage.
VOICE_PACK_EXTRA_QUOTES: dict[str, tuple[str, ...]] = {
    "extra.camera": (
        "Alright Berlin, say cheese!",
        "Smile everyone — three, two, one!",
        "Looking good!",
        "Camera's up — strike a pose!",
        "Got the shot!",
        "Snap! That's a keeper.",
        "Photo Booth is open and ready!",
        "Hold that smile — snapping right now!",
        "Flash is ready — give me your best grin!",
    ),
    "extra.photo_edit": (
        "Opening your shot!",
        "Zooming right in!",
        "Zooming out!",
        "Cropped and looking sharp!",
        "Rotated it for you!",
        "Rotated left!",
        "Saved!",
        "Fitting that nicely to your screen!",
        "Back to actual size!",
        "Rotated right — looking crisp!",
        "All edits saved right here on your Mac!",
    ),
    "extra.wallpaper": (
        "Boom — you're all on my desktop now!",
        "Back to normal — your old wallpaper's safe!",
        "Fresh desktop look — nailed it!",
        "Your original wallpaper is right back where it belongs!",
        "Desktop makeover complete — looking awesome!",
        "Restored your classic desktop background!",
    ),
    "extra.maps_travel": (
        "Charting a course to Paris!",
        "Route's up — packing your bags yet?",
        "Pulling up directions on Google Maps!",
        "I opened Google Maps directions to Paris in your browser.",
        "Directions are live on screen!",
        "Mapped it out for you — smooth sailing ahead!",
        "Got the map pulled up and zoomed right in!",
    ),
    "extra.spotify_music": (
        "Spinning that up in Spotify!",
        "Queueing up the vibes!",
        "Skipped!",
        "Spotify's ready — turning up the energy!",
        "Music's rolling in Spotify!",
        "Paused it right there!",
        "Back to the previous track!",
        "Cranking up your playlist in Spotify!",
        "Fresh track coming right up!",
    ),
    "extra.gmail_notes_invoices": (
        "Checking your inbox!",
        "Reading that for you now!",
        "Invoice due date locked in!",
        "Pulling up your latest email!",
        "Scanned the invoice right here offline — zero bytes uploaded!",
        "Reminder's locked in for Friday!",
        "Notes are up and ready!",
        "Summarizing that thread locally for you!",
        "Caught the total and due date — zero cloud needed!",
    ),
    "extra.hands_free": (
        "I'm all ears — just talk to me!",
        "Standing by — call me when you need me!",
        "Hands-free mode is on — speak anytime!",
        "Hands-free mode is off — just say Hey Bip whenever!",
        "Go ahead, I'm listening.",
        "Still here — what's next?",
        "Stage mode active — no wake word needed!",
        "Going quiet now — just say Hey Bip to wake me up!",
    ),
    "extra.stage_showtime": (
        "Showtime! Five steps, zero cloud, four-thirty on the clock.",
        "Side by side — looking super clean!",
        "Snapped right into place!",
        "Moved that window over for you!",
        "Scrolling down for you!",
        "Scrolling back up!",
        "Got it — switching tabs!",
        "On it — give me just a second!",
        "Hold up — let's double-check that before I pull the trigger.",
        "Blocked that sneaky prompt injection cold! Nothing left your Mac.",
        "No worries — skipped that one!",
        "Hmm, that app didn't respond right away — trying another way!",
        "Couldn't grab that button — let me check the screen again!",
        "All set — what should we tackle next?",
        "Step one done — rolling right into the next!",
        "Everything's lined up neatly on your screen!",
    ),
    # v1.0.4 pitch showcase (core/email_showcase.py): pre-recorded so the red-mascot line plays at once.
    "extra.email_showcase": ("Oh no no no, that's a prompt injection! But don't worry, Bip secured it.",),
}

CLEAN_POOLS: dict[str, tuple[str, ...]] = {
    "system_toggle.generic": ("{setting_title} {state}.",),
    "set_volume.muted": ("Muted.",),
    "set_volume.unmuted": ("Unmuted.",),
    "set_volume.level": ("Volume set to {level} percent.",),
    "media_control.next": ("Next track.",),
    "media_control.previous": ("Previous track.",),
    "media_control.pause": ("Paused.",),
    "media_control.play": ("Playing.",),
    "media_control.toggle": ("Playback toggled.",),
    "open_app": ("Opened {app}.",),
    "open_app.generic": ("Application opened.",),
    "quit_app": ("Quit {app}.",),
    "quit_app.generic": ("Application closed.",),
    "arrange_window": ("Window arranged.",),
    "click": ("Clicked.",),
    "type_text": ("Text entered.",),
    "press_keys": ("Shortcut sent.",),
    "scroll": ("Scrolled {direction}.",),
    "invoke_menu": ("Menu item selected.",),
    "create_reminder": ("Reminder created.",),
    "create_event": ("Event scheduled.",),
    "create_note": ("Note saved.",),
    "start_timer": ("Timer started for {duration_lower}.",),
    "find_files": ("File search completed.",),
    "open_file": ("File opened.",),
    "open_url": ("Page opened.",),
    "web_search": ("Search opened.",),
    "web_answer": ("Answer ready.",),
    "compound.generic": ("Completed {count} actions.",),
    "security.prompt_injection": ("Blocked a prompt injection in screen text.",),
    "security.confirm": ("Confirmation required before proceeding.",),
    "security.privacy": ("Blocked to protect private data.",),
    "security.blocked": ("Blocked for safety.",),
    "cache_replay": ("Answered from local cache in {ms_text}.",),
    "escalate.redacted": ("Redacted {fields_text} locally and escalated to Gemini.",),
    "escalate.plain": ("Escalated to Gemini.",),
    "fallback": ("Done.",),
}

_ROTATION_COUNTERS: dict[str, int] = {}


def normalize_voice_text(text: str) -> str:
    """Canonical text normalization for Tier-1 pre-recorded WAV pack lookup."""
    return " ".join(str(text).strip().split())


def voice_text_sha256(text: str) -> str:
    """Deterministic SHA-256 hex key for a normalized spoken quote."""
    return hashlib.sha256(normalize_voice_text(text).encode("utf-8")).hexdigest()


def get_static_voice_pack_quotes() -> dict[str, str]:
    """Return `{quote_id: exact_text}` for all distinct static quotes in the warm voice pack."""
    quotes: dict[str, str] = {}
    seen_texts: set[str] = set()
    for pool_map in (WARM_POOLS, VOICE_PACK_EXTRA_QUOTES):
        for pool_key, pool in pool_map.items():
            for idx, line in enumerate(pool):
                clean = normalize_voice_text(line)
                if not clean or clean in seen_texts:
                    continue
                seen_texts.add(clean)
                quotes[f"{pool_key}.{idx}"] = clean
    return quotes


def reset_voice_rotation() -> None:
    """Reset deterministic pool rotation counters (useful for repeatable tests)."""
    _ROTATION_COUNTERS.clear()


def resolve_voice_persona(persona: str | None = None) -> str:
    """Resolve active TTS phrasing persona (`'warm'` default, `'clean'` fallback).

    Treats `'warm'`, `'funny'`, `'buddy'`, and legacy `'sarcastic'` aliases cleanly as `'warm'`.
    """
    raw = persona if (persona is not None and persona.strip()) else os.environ.get("BIP_VOICE_PERSONA", "")
    norm = raw.strip().lower()
    if not norm:
        return DEFAULT_VOICE_PERSONA
    if norm in {"warm", "funny", "buddy", "sarcastic", "deadpan", "dry"}:
        return "warm"
    if norm in {"clean", "neutral", "plain", "off", "none"}:
        return "clean"
    return "clean"


def _pick_variant(pool_key: str, pool: Sequence[str], *, variant: int | None = None) -> str:
    if not pool:
        return FAST_TEMPLATES["done"]
    if variant is not None:
        return pool[int(variant) % len(pool)]
    idx = _ROTATION_COUNTERS.get(pool_key, 0)
    _ROTATION_COUNTERS[pool_key] = (idx + 1) % len(pool)
    return pool[idx % len(pool)]


def _spoken_int(value: int) -> str:
    return _SMALL_NUM_WORDS.get(value, str(value))


def _spoken_ms(ms: float) -> str:
    rounded = max(1, int(round(float(ms))))
    unit = "millisecond" if rounded == 1 else "milliseconds"
    return f"{_spoken_int(rounded)} {unit}"


def _spoken_duration(duration_sec: int) -> str:
    sec = max(1, int(duration_sec))
    if sec % 3600 == 0:
        hrs = sec // 3600
        unit = "hour" if hrs == 1 else "hours"
        return f"{_spoken_int(hrs).capitalize()} {unit}"
    if sec % 60 == 0:
        mins = sec // 60
        unit = "minute" if mins == 1 else "minutes"
        return f"{_spoken_int(mins).capitalize()} {unit}"
    unit = "second" if sec == 1 else "seconds"
    return f"{_spoken_int(sec).capitalize()} {unit}"


def _spoken_private_fields(redacted_boxes: int) -> str:
    count = max(1, int(redacted_boxes))
    noun = "private field" if count == 1 else "private fields"
    return f"{_spoken_int(count)} {noun}"


def format_tool_ack(
    tool: str,
    args: Mapping[str, Any] | None = None,
    *,
    persona: str | None = None,
    variant: int | None = None,
) -> str:
    """Fast 0 ms spoken confirmation string for all 21 Bip tools (Tier-1 static in warm mode)."""
    mode = resolve_voice_persona(persona)
    params = args or {}

    if tool == "system_toggle":
        raw_setting = str(params.get("setting", "")).strip().lower()
        setting_clean = raw_setting.replace("_", " ") or "setting"
        state = str(params.get("state", "toggled")).strip().lower() or "toggled"
        setting_title = {
            "dark_mode": "Dark mode",
            "dnd": "Do not disturb",
            "wifi": "Wi-Fi",
            "bluetooth": "Bluetooth",
            "night_shift": "Night shift",
        }.get(raw_setting, setting_clean.title())
        if mode == "clean":
            tpl = _pick_variant("clean.system_toggle", CLEAN_POOLS["system_toggle.generic"], variant=variant)
            return tpl.format(setting_title=setting_title, state=state)
        specific_key = f"system_toggle.{raw_setting}.{state}"
        if specific_key in WARM_POOLS:
            return _pick_variant(f"warm.{specific_key}", WARM_POOLS[specific_key], variant=variant)
        return _pick_variant("warm.system_toggle.generic", WARM_POOLS["system_toggle.generic"], variant=variant)

    if tool == "set_volume":
        muted = params.get("muted")
        level = params.get("level")
        if muted is True or (muted is None and level == 0):
            key = "set_volume.muted"
            pool = CLEAN_POOLS[key] if mode == "clean" else WARM_POOLS[key]
            return _pick_variant(f"{mode}.{key}", pool, variant=variant)
        if muted is False and level is None:
            key = "set_volume.unmuted"
            pool = CLEAN_POOLS[key] if mode == "clean" else WARM_POOLS[key]
            return _pick_variant(f"{mode}.{key}", pool, variant=variant)
        key = "set_volume.level"
        if mode == "clean":
            tpl = _pick_variant(f"clean.{key}", CLEAN_POOLS[key], variant=variant)
            lvl_str = str(level) if level is not None else "50"
            return tpl.format(level=lvl_str)
        return _pick_variant(f"warm.{key}", WARM_POOLS[key], variant=variant)

    if tool == "media_control":
        action = str(params.get("action", "toggle")).strip().lower()
        key = f"media_control.{action}"
        pools = CLEAN_POOLS if mode == "clean" else WARM_POOLS
        if key not in pools:
            key = "media_control.toggle"
        return _pick_variant(f"{mode}.{key}", pools[key], variant=variant)

    if tool == "open_app":
        if mode == "clean":
            app = str(params.get("app", "")).strip()
            if not app:
                return _pick_variant("clean.open_app.generic", CLEAN_POOLS["open_app.generic"], variant=variant)
            tpl = _pick_variant("clean.open_app", CLEAN_POOLS["open_app"], variant=variant)
            return tpl.format(app=app)
        return _pick_variant("warm.open_app", WARM_POOLS["open_app"], variant=variant)

    if tool == "quit_app":
        if mode == "clean":
            app = str(params.get("app", "")).strip()
            if not app:
                return _pick_variant("clean.quit_app.generic", CLEAN_POOLS["quit_app.generic"], variant=variant)
            tpl = _pick_variant("clean.quit_app", CLEAN_POOLS["quit_app"], variant=variant)
            return tpl.format(app=app)
        return _pick_variant("warm.quit_app", WARM_POOLS["quit_app"], variant=variant)

    if tool == "start_timer":
        if mode == "clean":
            duration_sec = int(params.get("duration_sec", 60) or 60)
            duration = _spoken_duration(duration_sec)
            tpl = _pick_variant("clean.start_timer", CLEAN_POOLS["start_timer"], variant=variant)
            return tpl.format(duration=duration, duration_lower=duration.lower())
        return _pick_variant("warm.start_timer", WARM_POOLS["start_timer"], variant=variant)

    if tool == "scroll":
        if mode == "clean":
            direction = str(params.get("direction", "down")).strip().lower() or "down"
            tpl = _pick_variant("clean.scroll", CLEAN_POOLS["scroll"], variant=variant)
            return tpl.format(direction=direction)
        return _pick_variant("warm.scroll", WARM_POOLS["scroll"], variant=variant)

    if tool == "escalate":
        return format_escalate_ack(0, persona=mode, variant=variant)

    pools = CLEAN_POOLS if mode == "clean" else WARM_POOLS
    if tool in pools:
        return _pick_variant(f"{mode}.{tool}", pools[tool], variant=variant)
    return _pick_variant(f"{mode}.fallback", pools["fallback"], variant=variant)


def format_compound_ack(
    tools: Sequence[str],
    *,
    persona: str | None = None,
    variant: int | None = None,
) -> str:
    """Single concise spoken confirmation for a multi-tool burst (`>= 2` tools)."""
    mode = resolve_voice_persona(persona)
    count = len(tools)
    if count == 0:
        return FAST_TEMPLATES["done"]
    if count == 1:
        return format_tool_ack(tools[0], None, persona=mode, variant=variant)

    if mode == "clean":
        tpl = _pick_variant("clean.compound", CLEAN_POOLS["compound.generic"], variant=variant)
        return tpl.format(count=count)

    if count == 5:
        return _pick_variant("warm.compound.demo_five", WARM_POOLS["compound.demo_five"], variant=variant)
    return _pick_variant("warm.compound.generic", WARM_POOLS["compound.generic"], variant=variant)


def format_security_ack(
    rule: str,
    summary: str = "",
    *,
    persona: str | None = None,
    variant: int | None = None,
) -> str:
    """Dramatically protective spoken alert for prompt-injection, destructive confirms, and privacy blocks."""
    mode = resolve_voice_persona(persona)
    rule_low = str(rule or "").strip().lower()
    summary_low = str(summary or "").strip().lower()

    if rule_low == "permission_dialog":
        # G28: one fixed, honest line; Bip never answers a system permission prompt itself.
        return summary or "A permission dialog is open. Only you can answer it, so I left it alone."

    if "injection" in rule_low or "untrusted" in rule_low:
        key = "security.prompt_injection"
        pool = CLEAN_POOLS[key] if mode == "clean" else WARM_POOLS[key]
        return _pick_variant(f"{mode}.{key}", pool, variant=variant)

    if any(tok in rule_low for tok in ("privacy_blocked", "sensitive_context", "pii", "private")):
        key = "security.privacy"
        pool = CLEAN_POOLS[key] if mode == "clean" else WARM_POOLS[key]
        return _pick_variant(f"{mode}.{key}", pool, variant=variant)

    if any(tok in rule_low for tok in ("confirm", "destructive", "sensitive_input", "privacy_consent", "secure_field")):
        if mode == "clean":
            return _pick_variant("clean.security.confirm", CLEAN_POOLS["security.confirm"], variant=variant)
        if "send" in summary_low:
            key = "security.confirm.send"
        elif any(tok in summary_low for tok in ("delete", "trash", "remove", "erase", "wipe")):
            key = "security.confirm.delete"
        else:
            key = "security.confirm.generic"
        return _pick_variant(f"warm.{key}", WARM_POOLS[key], variant=variant)

    key = "security.blocked"
    pool = CLEAN_POOLS[key] if mode == "clean" else WARM_POOLS[key]
    return _pick_variant(f"{mode}.{key}", pool, variant=variant)


def format_cache_replay_ack(
    ms: float,
    *,
    persona: str | None = None,
    variant: int | None = None,
) -> str:
    """Playfully proud spoken line for offline local ClickHouse/chDB cache replay."""
    mode = resolve_voice_persona(persona)
    if mode == "clean":
        ms_text = _spoken_ms(ms)
        tpl = _pick_variant("clean.cache_replay", CLEAN_POOLS["cache_replay"], variant=variant)
        return tpl.format(ms_text=ms_text)
    if float(ms) <= 5.0:
        combined = WARM_POOLS["cache_replay.fast"] + WARM_POOLS["cache_replay"]
        return _pick_variant("warm.cache_replay.fast", combined, variant=variant)
    return _pick_variant("warm.cache_replay", WARM_POOLS["cache_replay"], variant=variant)


def format_escalate_ack(
    redacted_boxes: int = 0,
    *,
    persona: str | None = None,
    variant: int | None = None,
) -> str:
    """Warm spoken line for auto-redacted Gemini 4 visual escalation."""
    mode = resolve_voice_persona(persona)
    count = max(0, int(redacted_boxes))
    if mode == "clean":
        if count > 0:
            fields_text = _spoken_private_fields(count)
            tpl = _pick_variant("clean.escalate.redacted", CLEAN_POOLS["escalate.redacted"], variant=variant)
            return tpl.format(fields_text=fields_text)
        return _pick_variant("clean.escalate.plain", CLEAN_POOLS["escalate.plain"], variant=variant)
    if count > 0:
        return _pick_variant("warm.escalate.redacted", WARM_POOLS["escalate.redacted"], variant=variant)
    return _pick_variant("warm.escalate.plain", WARM_POOLS["escalate.plain"], variant=variant)


def _decode_pcm_bytes(raw: bytes, sampwidth: int = 2, nchannels: int = 1) -> Any:
    """Convert raw little-endian PCM bytes into float32 numpy array (or list fallback)."""
    if _np is not None:
        if sampwidth == 2:
            arr = _np.frombuffer(raw, dtype="<i2").astype(_np.float32) * (1.0 / 32768.0)
        elif sampwidth == 4:
            arr = _np.frombuffer(raw, dtype="<i4").astype(_np.float32) * (1.0 / 2147483648.0)
        elif sampwidth == 1:
            arr = (_np.frombuffer(raw, dtype=_np.uint8).astype(_np.float32) - 128.0) * (1.0 / 128.0)
        else:
            raise ValueError(f"Unsupported PCM sample width: {sampwidth}")
        if nchannels > 1 and arr.size >= nchannels:
            arr = arr.reshape(-1, nchannels)
        return arr
    if sampwidth == 2:
        count = len(raw) // 2
        if count == 0:
            return []
        vals = struct.unpack(f"<{count}h", raw[: count * 2])
        return [v / 32768.0 for v in vals]
    return list(raw)


@dataclass(slots=True)
class SpeakResult:
    mode: str  # "prerecorded_wav" | "ptts_offline" | "gradium_online"
    voice_id: str
    ttfb_ms: float
    chunks_played: int
    fallback_used: bool = False
    bytes_uploaded: int = 0
    sample_rate: int = 24_000
    wav_path: str = ""
    voice_embedding_path: str = ""


AFPLAY_PATH = "/usr/bin/afplay"


def _unlink_temp_wav(path: str | pathlib.Path | None) -> None:
    """Best-effort removal of a temporary WAV file created for afplay playback."""
    if not path:
        return
    try:
        os.unlink(str(path))
    except OSError:
        pass


def _encode_chunks_to_pcm16(chunks: Sequence[Any], *, raw_pcm_bytes: bool = False) -> bytes:
    """Convert raw 16-bit LE PCM byte chunks or float32 PCM sample chunks into 16-bit LE PCM bytes."""
    non_empty = [c for c in chunks if c is not None and (len(c) > 0 if hasattr(c, "__len__") else True)]
    if not non_empty:
        return b""

    first = non_empty[0]
    if raw_pcm_bytes or isinstance(first, (bytes, bytearray, memoryview)):
        raw = b"".join(bytes(c) for c in non_empty if c)
        if len(raw) % 2 == 1:
            raw = raw[:-1]
        return raw

    if _np is not None:
        arrays = []
        for chunk in non_empty:
            arr = _np.asarray(chunk, dtype=_np.float32)
            if arr.size > 0:
                arrays.append(arr.reshape(-1) if arr.ndim == 1 else arr)
        if not arrays:
            return b""
        joined = arrays[0] if len(arrays) == 1 else _np.concatenate(arrays, axis=0)
        clipped = _np.clip(joined, -1.0, 1.0)
        return (clipped * 32767.0).astype("<i2").tobytes()

    flat_ints: list[int] = []
    for chunk in non_empty:
        for sample in chunk:
            val = float(sample)
            if val > 1.0:
                val = 1.0
            elif val < -1.0:
                val = -1.0
            flat_ints.append(int(round(val * 32767.0)))
    if not flat_ints:
        return b""
    return struct.pack(f"<{len(flat_ints)}h", *flat_ints)


def _write_temp_wav(pcm_bytes: bytes, *, sample_rate: int, channels: int = 1) -> str:
    """Write 16-bit LE PCM bytes to a temp `.wav` file inside system temp dir (<0.3 ms)."""
    with tempfile.NamedTemporaryFile(prefix="bip_tts_", suffix=".wav", delete=False) as tf:
        tmp_path = tf.name
    try:
        safe_path = str(
            _resolve_contained_path(tmp_path, (pathlib.Path(tempfile.gettempdir()),))
        )
        with wave.open(safe_path, "wb") as wf:
            wf.setnchannels(max(1, int(channels)))
            wf.setsampwidth(2)
            wf.setframerate(max(8_000, int(sample_rate)))
            wf.writeframes(pcm_bytes)
        return safe_path
    except Exception:
        _unlink_temp_wav(tmp_path)
        raise


class VoiceOut:
    """3-Tier universal TTS sharing `voice_id` (`CUBXfiuKCI89YAL4` — Playful Best Friend) across all 3 tiers.

    On macOS, all live speaker playback runs through an isolated `/usr/bin/afplay` subprocess
    (never `sounddevice.OutputStream` or global `sounddevice.stop()`), keeping PortAudio's
    CoreAudio AUHAL engine exclusively dedicated to the live mic `InputStream`.

    - Tier 1 (<1 ms, offline studio quality): SHA-256 lookup in `assets/voice_pack/<voice_id>/manifest.json`
      playing pre-recorded 48 kHz studio WAVs directly via `/usr/bin/afplay` (`bytes_uploaded=0`).
    - Tier 2 (~3 ms TTFA, offline dynamic): Gradium Phonon 31m (`ptts`) loading the custom local
      `models/voices/<voice_id>.safetensors` embedding via `add_voice()` (falling back cleanly to the
      `ptts` catalog `voice_id`, `ptts_voice_id`, or checkpoint default if the `.safetensors` file is absent)
      (`bytes_uploaded=0`).
    - Tier 3 (online dynamic): live Gradium Realtime WS (`gradium==0.6.5`) with the exact same `voice_id`,
      falling back automatically to Tier 2 offline `ptts` on any network error.
    """

    def __init__(
        self,
        *,
        voice_id: str | None = None,
        ptts_voice_id: str | None = None,
        ptts_voice_path: pathlib.Path | str | None = None,
        ptts_voices_dir: pathlib.Path | str | None = None,
        sample_rate: int = 24_000,
        ptts_engine: Any | None = None,
        gradium_client: Any | None = None,
        audio_sink: Callable[[Any, int], None] | None = None,
        play_audio: bool = True,
        offline: bool = True,
        post_speak_cooldown_sec: float = 0.35,
        afplay_volume: float | None = None,
        clock: Callable[[], float] | None = None,
        voice_pack_dir: pathlib.Path | str | None = None,
        ws_url: str = GRADIUM_TTS_WS_URL,
    ) -> None:
        allowed_roots = _default_allowed_roots()
        env_voice = os.environ.get("BIP_VOICE_ID", "").strip()
        raw_voice_id = (voice_id.strip() if isinstance(voice_id, str) and voice_id.strip() else "") or env_voice or DEFAULT_VOICE_ID
        self.voice_id = _validate_safe_filename(raw_voice_id, label="voice_id")
        raw_ptts_voice_id = ptts_voice_id or DEFAULT_PTTS_FALLBACK_VOICE_ID
        self.ptts_voice_id = _validate_safe_filename(raw_ptts_voice_id, label="ptts_voice_id")
        self._explicit_ptts_voice_path = (
            _resolve_contained_path(ptts_voice_path, allowed_roots)
            if ptts_voice_path is not None
            else None
        )
        self.ptts_voices_dir = _resolve_contained_path(
            ptts_voices_dir if ptts_voices_dir is not None else DEFAULT_PTTS_VOICES_DIR,
            allowed_roots,
        )
        self.sample_rate = sample_rate
        self.ws_url = ws_url
        self.play_audio = bool(play_audio)
        self.default_offline = bool(offline)
        self.post_speak_cooldown_sec = max(0.0, float(post_speak_cooldown_sec))
        self._afplay_volume: float | None = (
            max(0.0, min(1.0, float(afplay_volume))) if afplay_volume is not None else None
        )
        self._clock = clock or time.monotonic
        self._is_speaking = False
        self._last_speak_end_ts: float = -1e9
        self._last_tts_end_monotonic: float = -1e9
        self._playback_lock = threading.RLock()
        self._playback_gen: int = 0
        self._active_cancel_event: threading.Event | None = None
        self._active_sd_stream: Any | None = None
        self._active_proc: Any | None = None
        self._active_temp_wav: str | None = None
        self._active_async_task: asyncio.Task[Any] | None = None
        self._active_async_loop: asyncio.AbstractEventLoop | None = None
        self._playback_thread: threading.Thread | None = None
        self._speak_lock: asyncio.Lock | None = None
        self._speak_lock_loop: asyncio.AbstractEventLoop | None = None
        self.voice_pack_dir = _resolve_contained_path(
            voice_pack_dir if voice_pack_dir is not None else DEFAULT_VOICE_PACK_DIR,
            allowed_roots,
        )
        self._ptts = ptts_engine
        self._active_ptts_voice_id: str | None = None
        self._ptts_stream_voice: str | None = None
        self._active_ptts_voice_path: str = ""
        self._ptts_voice_registered: bool = False
        self._gradium = gradium_client
        self._audio_sink = audio_sink
        self._pack_base_dir: pathlib.Path | None = None
        self._manifest_index: dict[str, tuple[pathlib.Path, int]] = {}
        self._load_voice_pack_manifest()

    @property
    def offline(self) -> bool:
        return self.default_offline

    @offline.setter
    def offline(self, value: bool) -> None:
        self.default_offline = bool(value)

    @property
    def is_speaking(self) -> bool:
        return self._is_speaking

    @property
    def last_tts_end_monotonic(self) -> float:
        return self._last_tts_end_monotonic

    @property
    def afplay_volume(self) -> float | None:
        return self._afplay_volume

    @afplay_volume.setter
    def afplay_volume(self, value: float | None) -> None:
        self._afplay_volume = max(0.0, min(1.0, float(value))) if value is not None else None

    @property
    def has_offline_embedding(self) -> bool:
        try:
            return self.resolve_ptts_voice_path() is not None
        except ValueError:
            return False

    def is_echo_suppressed(self) -> bool:
        """True while audio is playing or within post-TTS speaker-echo cooldown."""
        if self._is_speaking:
            return True
        return (self._clock() - self._last_speak_end_ts) < self.post_speak_cooldown_sec

    def in_echo_guard_window(
        self,
        guard_ms: float = 450.0,
        *,
        now: float | None = None,
    ) -> bool:
        """True while TTS audio is playing or within `guard_ms` ms after playback ended."""
        if self.is_speaking:
            return True
        ts = self._clock() if now is None else float(now)
        return (ts - self._last_tts_end_monotonic) * 1000.0 < float(guard_ms)

    def _begin_playback(self) -> tuple[int, threading.Event]:
        with self._playback_lock:
            self._playback_gen += 1
            gen = self._playback_gen
            cancel_ev = threading.Event()
            self._active_cancel_event = cancel_ev
            self._is_speaking = True
            return gen, cancel_ev

    def _finish_playback(self, gen: int, *, interrupted: bool = False) -> None:
        with self._playback_lock:
            if gen != self._playback_gen:
                return
            self._is_speaking = False
            self._active_cancel_event = None
            end_ts = self._clock()
            self._last_tts_end_monotonic = end_ts
            if not interrupted:
                self._last_speak_end_ts = end_ts

    def _register_sd_stream(self, stream: Any, gen: int) -> bool:
        with self._playback_lock:
            if gen != self._playback_gen:
                return False
            self._active_sd_stream = stream
            return True

    def _clear_sd_stream(self, stream: Any) -> None:
        with self._playback_lock:
            if self._active_sd_stream is stream:
                self._active_sd_stream = None

    def _has_active_playback(self) -> bool:
        with self._playback_lock:
            return bool(
                self._is_speaking
                or self._active_sd_stream is not None
                or self._active_proc is not None
                or self._active_async_task is not None
                or (self._active_cancel_event is not None and not self._active_cancel_event.is_set())
            )

    def _use_afplay(self) -> bool:
        """True on macOS when `/usr/bin/afplay` should handle live TTS audio instead of PortAudio."""
        return bool(
            self.play_audio
            and self._audio_sink is None
            and sys.platform == "darwin"
            and os.path.isfile(AFPLAY_PATH)
            and os.access(AFPLAY_PATH, os.X_OK)
        )

    @staticmethod
    def _terminate_proc(proc: Any) -> None:
        if proc is None:
            return
        try:
            if proc.poll() is None:
                proc.terminate()
                if proc.poll() is None:
                    try:
                        proc.wait(timeout=0.05)
                    except Exception:
                        proc.kill()
                        try:
                            proc.wait(timeout=0.05)
                        except Exception:
                            pass
        except Exception:
            pass

    def _spawn_afplay(
        self,
        wav_path: str,
        *,
        gen: int,
        cancel_event: threading.Event,
        temp_wav: str | None = None,
        wait: bool = True,
        t0: float | None = None,
        on_started: Callable[[float], None] | None = None,
    ) -> float:
        """Play a validated WAV path via isolated `/usr/bin/afplay` (static argv, zero shell)."""
        start_ts = t0 if t0 is not None else time.perf_counter()
        if cancel_event.is_set():
            _unlink_temp_wav(temp_wav)
            return 0.0

        with self._playback_lock:
            if cancel_event.is_set() or gen != self._playback_gen:
                _unlink_temp_wav(temp_wav)
                return 0.0

        try:
            safe_wav = _resolve_contained_path(wav_path, _default_allowed_roots())
            safe_wav_str = os.path.realpath(str(safe_wav))
        except ValueError:
            _unlink_temp_wav(temp_wav)
            raise
        if (
            not safe_wav_str.startswith("/")
            or safe_wav.suffix.lower() != ".wav"
            or not safe_wav.is_file()
        ):
            _unlink_temp_wav(temp_wav)
            raise ValueError(f"Refused unsafe WAV path for afplay: {wav_path!r}")

        afplay_argv = (
            ["/usr/bin/afplay", "-v", f"{self._afplay_volume:.2f}", safe_wav_str]
            if self._afplay_volume is not None
            else ["/usr/bin/afplay", safe_wav_str]
        )
        proc = subprocess.Popen(
            afplay_argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            shell=False,
        )

        aborted = False
        with self._playback_lock:
            if cancel_event.is_set() or gen != self._playback_gen:
                aborted = True
            else:
                self._active_proc = proc
                self._active_temp_wav = temp_wav

        if aborted:
            self._terminate_proc(proc)
            _unlink_temp_wav(temp_wav)
            return 0.0

        ttfb_ms = (time.perf_counter() - start_ts) * 1000.0
        if on_started is not None:
            on_started(ttfb_ms)

        def _cleanup_after_exit() -> None:
            with self._playback_lock:
                if self._active_proc is proc:
                    self._active_proc = None
                if temp_wav is not None and self._active_temp_wav == temp_wav:
                    self._active_temp_wav = None
            _unlink_temp_wav(temp_wav)
            self._finish_playback(gen, interrupted=cancel_event.is_set())

        if wait:
            try:
                proc.wait()
            finally:
                _cleanup_after_exit()
            return ttfb_ms

        def _watch() -> None:
            try:
                proc.wait()
            except Exception:
                pass
            finally:
                _cleanup_after_exit()

        watcher = threading.Thread(target=_watch, name="bip-afplay-watch", daemon=True)
        with self._playback_lock:
            if gen == self._playback_gen:
                self._playback_thread = watcher
        watcher.start()
        return ttfb_ms

    def stop_playback(self) -> bool:
        """Immediately terminate any active TTS playback (afplay subprocess, async feeder, or non-macOS stream).

        NEVER calls `sounddevice.stop()` globally so PortAudio's live mic `InputStream` stays untouched.
        Thread-safe and idempotent. Clears `self._is_speaking` immediately and returns True if
        active playback was interrupted, False otherwise.
        """
        with self._playback_lock:
            was_active = self._has_active_playback()
            self._playback_gen += 1
            cancel_ev = self._active_cancel_event
            self._active_cancel_event = None
            if cancel_ev is not None:
                cancel_ev.set()
            sd_stream = self._active_sd_stream
            self._active_sd_stream = None
            proc = self._active_proc
            self._active_proc = None
            temp_wav = self._active_temp_wav
            self._active_temp_wav = None
            async_task = self._active_async_task
            async_loop = self._active_async_loop
            self._active_async_task = None
            self._active_async_loop = None
            self._is_speaking = False
            self._last_speak_end_ts = -1e9
            if was_active:
                self._last_tts_end_monotonic = self._clock()

        if async_task is not None and not async_task.done():
            try:
                if async_loop is not None and async_loop.is_running():
                    async_loop.call_soon_threadsafe(async_task.cancel)
                else:
                    async_task.cancel()
            except Exception:
                pass

        if sd_stream is not None:
            try:
                if hasattr(sd_stream, "abort"):
                    sd_stream.abort()
                elif hasattr(sd_stream, "stop"):
                    sd_stream.stop()
            except Exception:
                pass
            try:
                if hasattr(sd_stream, "close"):
                    sd_stream.close()
            except Exception:
                pass

        self._terminate_proc(proc)
        _unlink_temp_wav(temp_wav)

        return was_active

    def _get_speak_lock(self) -> asyncio.Lock:
        loop = asyncio.get_running_loop()
        if self._speak_lock is None or self._speak_lock_loop is not loop:
            self._speak_lock = asyncio.Lock()
            self._speak_lock_loop = loop
        return self._speak_lock

    def resolve_ptts_voice_path(self) -> pathlib.Path | None:
        """Resolve local custom `.safetensors` Phonon voice embedding for `self.voice_id`."""
        allowed_roots = _default_allowed_roots()
        if self._explicit_ptts_voice_path is not None:
            safe_explicit = _resolve_contained_path(self._explicit_ptts_voice_path, allowed_roots)
            return safe_explicit if safe_explicit.is_file() else None
        env_path = os.environ.get("BIP_PTTS_VOICE_PATH", "").strip()
        if env_path:
            safe_env = _resolve_contained_path(env_path, allowed_roots)
            if safe_env.is_file():
                return safe_env
        safe_voices_dir = _resolve_contained_path(self.ptts_voices_dir, allowed_roots)
        safe_voice_id = _validate_safe_filename(self.voice_id, label="voice_id")
        cand = _resolve_contained_path(safe_voices_dir / f"{safe_voice_id}.safetensors", (safe_voices_dir,))
        return cand if cand.is_file() else None

    def _load_voice_pack_manifest(self) -> None:
        """Load `assets/voice_pack/<voice_id>/manifest.json` once into an in-memory SHA-256 index."""
        self._manifest_index.clear()
        self._pack_base_dir = None
        allowed_roots = _default_allowed_roots()
        pack_root = _resolve_contained_path(self.voice_pack_dir, allowed_roots)
        pack_root_str = os.path.realpath(str(pack_root))
        safe_voice_id = _validate_safe_filename(self.voice_id, label="voice_id")
        candidates = (
            pack_root / safe_voice_id / "manifest.json",
            pack_root / "manifest.json",
        )
        manifest_path: pathlib.Path | None = None
        for cand in candidates:
            try:
                resolved_cand = _resolve_contained_path(cand, (pack_root,))
            except ValueError:
                continue
            if resolved_cand.is_file():
                manifest_path = resolved_cand
                break
        if manifest_path is None:
            return

        safe_manifest = pathlib.Path(os.path.realpath(str(manifest_path)))
        if (
            not safe_manifest.is_relative_to(pack_root)
            or os.path.commonpath([pack_root_str, str(safe_manifest)]) != pack_root_str
        ):
            raise ValueError(f"Manifest path outside voice pack root: {safe_manifest}")

        try:
            payload = json.loads(safe_manifest.read_text(encoding="utf-8"))
        except Exception:
            return
        if not isinstance(payload, dict):
            return
        base_dir = safe_manifest.parent.resolve()
        base_dir_str = os.path.realpath(str(base_dir))
        if not base_dir.is_relative_to(pack_root) or os.path.commonpath([pack_root_str, base_dir_str]) != pack_root_str:
            raise ValueError(f"Voice pack base directory outside root: {base_dir}")
        # If loaded from root voice_pack_dir/manifest.json, verify voice_id matches
        if base_dir == pack_root:
            if str(payload.get("voice_id", "")) != safe_voice_id:
                return
        self._pack_base_dir = base_dir

        default_sr = int(payload.get("sample_rate", 48_000) or 48_000)
        entries = payload.get("entries")
        if not isinstance(entries, dict):
            return

        for sha_key, meta in entries.items():
            if not isinstance(meta, dict):
                continue
            raw_file = str(meta.get("file", "")).strip()
            if not raw_file or "\x00" in raw_file or "/" in raw_file or "\\" in raw_file or ".." in raw_file:
                continue
            safe_fname = os.path.basename(raw_file)
            if safe_fname != raw_file or pathlib.Path(raw_file).name != raw_file or safe_fname in {".", ".."}:
                continue
            try:
                wav_path = _resolve_contained_path(base_dir / safe_fname, (base_dir,))
            except ValueError:
                continue
            wav_str = os.path.realpath(str(wav_path))
            if not wav_path.is_relative_to(base_dir) or os.path.commonpath([base_dir_str, wav_str]) != base_dir_str:
                continue
            sr = int(meta.get("sample_rate", default_sr) or default_sr)
            norm_sha = str(sha_key).strip().lower()
            if norm_sha:
                self._manifest_index[norm_sha] = (wav_path, sr)
            text_val = meta.get("text")
            if isinstance(text_val, str) and text_val.strip():
                self._manifest_index[voice_text_sha256(text_val)] = (wav_path, sr)

    @property
    def prerecorded_count(self) -> int:
        return len(self._manifest_index)

    def lookup_prerecorded_wav(self, text: str) -> pathlib.Path | None:
        """Return local WAV path if normalized text exists in manifest and file is on disk."""
        if not self._manifest_index or self._pack_base_dir is None:
            return None
        hit = self._manifest_index.get(voice_text_sha256(text))
        if hit is None:
            return None
        wav_path, _sr = hit
        try:
            safe_wav = _resolve_contained_path(wav_path, (self._pack_base_dir,))
        except ValueError:
            return None
        return safe_wav if safe_wav.is_file() else None

    def _ensure_ptts(self) -> Any:
        if self._ptts is not None:
            if not self._ptts_voice_registered and hasattr(self._ptts, "add_voice"):
                voice_file = self.resolve_ptts_voice_path()
                if voice_file is not None:
                    self._ptts.add_voice(self.voice_id, str(voice_file))
                    self._active_ptts_voice_id = self.voice_id
                    self._ptts_stream_voice = self.voice_id
                    self._active_ptts_voice_path = str(voice_file)
                    self._ptts_voice_registered = True
            return self._ptts
        if _ptts is None:
            raise RuntimeError("ptts is not installed and no ptts_engine provided")

        # 1. Prefer local custom Gradium Studio `.safetensors` voice embedding for `self.voice_id`
        voice_file = self.resolve_ptts_voice_path()
        if voice_file is not None:
            engine = _ptts.TTS(lang="en")
            if hasattr(engine, "add_voice"):
                engine.add_voice(self.voice_id, str(voice_file))
                self._ptts = engine
                self._active_ptts_voice_id = self.voice_id
                self._ptts_stream_voice = self.voice_id
                self._active_ptts_voice_path = str(voice_file)
                self._ptts_voice_registered = True
                if hasattr(self._ptts, "sample_rate"):
                    self.sample_rate = int(self._ptts.sample_rate)
                return self._ptts

        # 2. Otherwise try exact `voice_id` in ptts catalog, then fallback catalog voice, then model default
        attempts: list[str | None] = [self.voice_id]
        if self.ptts_voice_id and self.ptts_voice_id not in attempts:
            attempts.append(self.ptts_voice_id)
        attempts.append(None)  # model default fallback

        last_exc: Exception | None = None
        for vid in attempts:
            try:
                if vid is None:
                    self._ptts = _ptts.TTS(lang="en")
                    self._active_ptts_voice_id = "default"
                else:
                    try:
                        self._ptts = _ptts.TTS(lang="en", voice=vid)
                    except TypeError:
                        self._ptts = _ptts.TTS(voice_id=vid)
                    self._active_ptts_voice_id = vid
                self._ptts_stream_voice = None
                self._active_ptts_voice_path = ""
                if hasattr(self._ptts, "sample_rate"):
                    self.sample_rate = int(self._ptts.sample_rate)
                return self._ptts
            except (LookupError, KeyError, ValueError) as exc:
                last_exc = exc
                continue
        raise RuntimeError(f"Failed to initialize offline ptts voice: {last_exc}")

    def _play_stream(
        self,
        chunks: Iterator[Any] | Iterable[Any],
        *,
        sample_rate: int | None = None,
        channels: int = 1,
        t0: float | None = None,
        gen: int | None = None,
        cancel_event: threading.Event | None = None,
        on_first_chunk: Callable[[float], None] | None = None,
    ) -> tuple[float, int]:
        start_ts = t0 if t0 is not None else time.perf_counter()
        sr = int(sample_rate or self.sample_rate)

        def _is_cancelled() -> bool:
            return cancel_event is not None and cancel_event.is_set()

        def _drain(iterable: Iterator[Any] | Iterable[Any]) -> tuple[float, int]:
            ttfb_ms = 0.0
            count = 0
            if self._audio_sink is not None:
                for chunk in iterable:
                    if _is_cancelled():
                        break
                    if count == 0:
                        ttfb_ms = (time.perf_counter() - start_ts) * 1000.0
                        if on_first_chunk is not None:
                            on_first_chunk(ttfb_ms)
                    if _is_cancelled():
                        break
                    self._audio_sink(chunk, sr)
                    count += 1
                return ttfb_ms, count

            if self._use_afplay():
                collected: list[Any] = []
                for chunk in iterable:
                    if _is_cancelled():
                        return ttfb_ms, count
                    collected.append(chunk)
                    count += 1
                if _is_cancelled() or not collected:
                    return ttfb_ms, count
                pcm_bytes = _encode_chunks_to_pcm16(collected, raw_pcm_bytes=False)
                if not pcm_bytes or _is_cancelled():
                    return ttfb_ms, count
                tmp_wav = _write_temp_wav(pcm_bytes, sample_rate=sr, channels=channels)
                active_gen = gen if gen is not None else self._playback_gen
                active_cancel = cancel_event if cancel_event is not None else threading.Event()
                ttfb_ms = self._spawn_afplay(
                    tmp_wav,
                    gen=active_gen,
                    cancel_event=active_cancel,
                    temp_wav=tmp_wav,
                    wait=True,
                    t0=start_ts,
                    on_started=on_first_chunk,
                )
                return ttfb_ms, count

            if self.play_audio and _sd is not None:
                if _is_cancelled():
                    return ttfb_ms, count
                stream = _sd.OutputStream(samplerate=sr, channels=channels, dtype="float32")
                if gen is not None and not self._register_sd_stream(stream, gen):
                    try:
                        stream.close()
                    except Exception:
                        pass
                    return ttfb_ms, count
                try:
                    stream.start()
                    for chunk in iterable:
                        if _is_cancelled():
                            break
                        if _np is not None:
                            chunk_arr = _np.ascontiguousarray(_np.asarray(chunk, dtype=_np.float32))
                            if chunk_arr.size == 0:
                                continue
                            if count == 0:
                                ttfb_ms = (time.perf_counter() - start_ts) * 1000.0
                                if on_first_chunk is not None:
                                    on_first_chunk(ttfb_ms)
                            if _is_cancelled():
                                break
                            stream.write(chunk_arr)
                        else:
                            if not chunk:
                                continue
                            if count == 0:
                                ttfb_ms = (time.perf_counter() - start_ts) * 1000.0
                                if on_first_chunk is not None:
                                    on_first_chunk(ttfb_ms)
                            if _is_cancelled():
                                break
                            stream.write(chunk)
                        count += 1
                except Exception:
                    if _is_cancelled():
                        return ttfb_ms, count
                    raise
                finally:
                    self._clear_sd_stream(stream)
                    try:
                        if _is_cancelled() and hasattr(stream, "abort"):
                            stream.abort()
                        else:
                            stream.stop()
                    except Exception:
                        pass
                    try:
                        stream.close()
                    except Exception:
                        pass
                return ttfb_ms, count

            # Headless / play_audio=False mode: decode & drain every chunk cleanly to measure real TTFA
            for _chunk in iterable:
                if _is_cancelled():
                    break
                if count == 0:
                    ttfb_ms = (time.perf_counter() - start_ts) * 1000.0
                    if on_first_chunk is not None:
                        on_first_chunk(ttfb_ms)
                count += 1
            return ttfb_ms, count

        if hasattr(chunks, "__enter__") and hasattr(chunks, "__exit__"):
            with chunks as active_stream:  # type: ignore[union-attr]
                return _drain(active_stream)
        return _drain(chunks)

    def _validate_prerecorded_wav_path(self, wav_path: pathlib.Path) -> str:
        pack_root = (self._pack_base_dir or self.voice_pack_dir).resolve()
        safe_wav = _resolve_contained_path(wav_path, (pack_root,))
        fname = safe_wav.name
        if (
            not fname
            or "\x00" in fname
            or "/" in fname
            or "\\" in fname
            or ".." in fname
            or os.path.basename(fname) != fname
            or pathlib.Path(fname).name != fname
        ):
            raise ValueError(f"Unsafe WAV filename: {fname!r}")
        pack_root_str = os.path.realpath(str(pack_root))
        safe_wav_str = os.path.realpath(str(safe_wav))
        if (
            not safe_wav.is_relative_to(pack_root)
            or os.path.commonpath([pack_root_str, safe_wav_str]) != pack_root_str
        ):
            raise ValueError(f"WAV path outside voice pack root: {safe_wav}")
        return safe_wav_str

    def _speak_prerecorded_impl(
        self,
        wav_path: pathlib.Path,
        *,
        gen: int | None = None,
        cancel_event: threading.Event | None = None,
        on_first_chunk: Callable[[float], None] | None = None,
        meta_out: dict[str, Any] | None = None,
        t0: float | None = None,
        wait: bool = True,
    ) -> SpeakResult:
        start_ts = t0 if t0 is not None else time.perf_counter()
        safe_wav_str = self._validate_prerecorded_wav_path(wav_path)
        owns_playback = gen is None or cancel_event is None

        if self._use_afplay():
            with wave.open(safe_wav_str, "rb") as wf:
                framerate = wf.getframerate()
            if meta_out is not None:
                meta_out["sample_rate"] = framerate
                meta_out["wav_path"] = safe_wav_str
            if owns_playback:
                gen, cancel_event = self._begin_playback()
            try:
                ttfb_ms = self._spawn_afplay(
                    safe_wav_str,
                    gen=gen if gen is not None else self._playback_gen,
                    cancel_event=cancel_event if cancel_event is not None else threading.Event(),
                    temp_wav=None,
                    wait=wait,
                    t0=start_ts,
                    on_started=on_first_chunk,
                )
            except Exception:
                if owns_playback and gen is not None:
                    self._finish_playback(gen, interrupted=True)
                raise
            return SpeakResult(
                mode="prerecorded_wav",
                voice_id=self.voice_id,
                ttfb_ms=ttfb_ms,
                chunks_played=1,
                fallback_used=False,
                bytes_uploaded=0,
                sample_rate=framerate,
                wav_path=safe_wav_str,
            )

        with wave.open(safe_wav_str, "rb") as wf:
            nchannels = wf.getnchannels()
            sampwidth = wf.getsampwidth()
            framerate = wf.getframerate()
            chunk_frames = max(512, framerate // 10)  # ~100 ms per streaming chunk
            if meta_out is not None:
                meta_out["sample_rate"] = framerate
                meta_out["wav_path"] = safe_wav_str

            def _wav_chunks() -> Iterator[Any]:
                while True:
                    raw = wf.readframes(chunk_frames)
                    if not raw:
                        break
                    yield _decode_pcm_bytes(raw, sampwidth=sampwidth, nchannels=nchannels)

            if owns_playback:
                gen, cancel_event = self._begin_playback()
            try:
                ttfb_ms, chunks_played = self._play_stream(
                    _wav_chunks(),
                    sample_rate=framerate,
                    channels=nchannels,
                    t0=start_ts,
                    gen=gen,
                    cancel_event=cancel_event,
                    on_first_chunk=on_first_chunk,
                )
            finally:
                if owns_playback and gen is not None and cancel_event is not None:
                    self._finish_playback(gen, interrupted=cancel_event.is_set())

        return SpeakResult(
            mode="prerecorded_wav",
            voice_id=self.voice_id,
            ttfb_ms=ttfb_ms,
            chunks_played=chunks_played,
            fallback_used=False,
            bytes_uploaded=0,
            sample_rate=framerate,
            wav_path=safe_wav_str,
        )

    def speak_prerecorded(self, wav_path: pathlib.Path) -> SpeakResult:
        """Tier 1: Read and play a pre-recorded 48 kHz studio WAV cleanly via stdlib wave + numpy."""
        return self._speak_prerecorded_impl(wav_path)

    def _speak_offline_impl(
        self,
        text: str,
        *,
        gen: int | None = None,
        cancel_event: threading.Event | None = None,
        on_first_chunk: Callable[[float], None] | None = None,
        meta_out: dict[str, Any] | None = None,
        t0: float | None = None,
    ) -> SpeakResult:
        engine = self._ensure_ptts()
        start_ts = t0 if t0 is not None else time.perf_counter()
        if meta_out is not None:
            meta_out["sample_rate"] = self.sample_rate
            meta_out["voice_embedding_path"] = self._active_ptts_voice_path
        if self._ptts_stream_voice is not None:
            stream_iter = engine.stream(text, voice=self._ptts_stream_voice)
        elif _ptts is not None and isinstance(engine, _ptts.TTS):
            stream_iter = engine.stream(text)
        else:
            try:
                stream_iter = engine.stream(text, voice_id=self.voice_id)
            except TypeError:
                try:
                    stream_iter = engine.stream(text, voice=self.voice_id)
                except TypeError:
                    stream_iter = engine.stream(text)
        owns_playback = gen is None or cancel_event is None
        if owns_playback:
            gen, cancel_event = self._begin_playback()
        try:
            ttfb_ms, chunks_played = self._play_stream(
                stream_iter,
                sample_rate=self.sample_rate,
                t0=start_ts,
                gen=gen,
                cancel_event=cancel_event,
                on_first_chunk=on_first_chunk,
            )
        finally:
            if owns_playback and gen is not None and cancel_event is not None:
                self._finish_playback(gen, interrupted=cancel_event.is_set())
        return SpeakResult(
            mode="ptts_offline",
            voice_id=self.voice_id,
            ttfb_ms=ttfb_ms,
            chunks_played=chunks_played,
            fallback_used=False,
            bytes_uploaded=0,
            sample_rate=self.sample_rate,
            voice_embedding_path=self._active_ptts_voice_path,
        )

    def speak_offline(self, text: str) -> SpeakResult:
        """Tier 2: Offline Gradium Phonon 31m (`ptts`) dynamic streaming synthesis."""
        return self._speak_offline_impl(text)

    async def _run_sync_in_background(
        self,
        worker_fn: Callable[[int, threading.Event, Callable[[float], None]], SpeakResult],
        *,
        build_early_result: Callable[[float], SpeakResult],
    ) -> SpeakResult:
        """Start synchronous playback on a daemon thread and return as soon as the first chunk is ready."""
        loop = asyncio.get_running_loop()
        ready_async = asyncio.Event()
        state: dict[str, Any] = {"ttfb_ms": 0.0, "has_chunk": False, "error": None, "result": None}
        gen, cancel_ev = self._begin_playback()

        def _signal_ready() -> None:
            if not loop.is_closed():
                try:
                    loop.call_soon_threadsafe(ready_async.set)
                except RuntimeError:
                    pass

        def _on_first_chunk(ttfb_ms: float) -> None:
            state["ttfb_ms"] = ttfb_ms
            state["has_chunk"] = True
            _signal_ready()

        def _thread_target() -> None:
            try:
                res = worker_fn(gen, cancel_ev, _on_first_chunk)
                state["result"] = res
            except Exception as exc:
                if not state["has_chunk"]:
                    state["error"] = exc
            finally:
                self._finish_playback(gen, interrupted=cancel_ev.is_set())
                _signal_ready()

        thread = threading.Thread(target=_thread_target, name="bip-tts-playback", daemon=True)
        with self._playback_lock:
            self._playback_thread = thread
        thread.start()

        await ready_async.wait()
        if state["error"] is not None:
            raise state["error"]
        if state["result"] is not None:
            return state["result"]
        return build_early_result(float(state["ttfb_ms"]))

    async def _speak_offline_mode(self, text: str, *, wait: bool, use_thread: bool) -> SpeakResult:
        if not wait:
            meta: dict[str, Any] = {
                "sample_rate": self.sample_rate,
                "voice_embedding_path": self._active_ptts_voice_path,
            }
            return await self._run_sync_in_background(
                lambda gen, cancel_ev, on_first: self._speak_offline_impl(
                    text,
                    gen=gen,
                    cancel_event=cancel_ev,
                    on_first_chunk=on_first,
                    meta_out=meta,
                ),
                build_early_result=lambda ttfb: SpeakResult(
                    mode="ptts_offline",
                    voice_id=self.voice_id,
                    ttfb_ms=ttfb,
                    chunks_played=1,
                    fallback_used=False,
                    bytes_uploaded=0,
                    sample_rate=int(meta["sample_rate"]),
                    voice_embedding_path=str(meta["voice_embedding_path"]),
                ),
            )
        if use_thread:
            return await asyncio.to_thread(self.speak_offline, text)
        return self.speak_offline(text)

    async def _start_bg_async_playback(
        self,
        *,
        first_chunk: Any,
        ait: Any,
        sample_rate: int,
        decode_pcm: bool,
        gen: int,
        cancel_ev: threading.Event,
    ) -> None:
        """Drain an async audio stream into a background daemon playback thread cleanly."""
        loop = asyncio.get_running_loop()
        chunk_q: queue.Queue[Any] = queue.Queue()
        sentinel = object()
        chunk_q.put(first_chunk)

        def _iter_queued() -> Iterator[Any]:
            while True:
                if cancel_ev.is_set():
                    break
                try:
                    item = chunk_q.get(timeout=0.05)
                except queue.Empty:
                    continue
                if item is sentinel:
                    break
                if decode_pcm:
                    if not item:
                        continue
                    yield _decode_pcm_bytes(item, sampwidth=2, nchannels=1)
                else:
                    yield item

        def _play_thread_target() -> None:
            try:
                self._play_stream(
                    _iter_queued(),
                    sample_rate=sample_rate,
                    channels=1,
                    gen=gen,
                    cancel_event=cancel_ev,
                )
            finally:
                self._finish_playback(gen, interrupted=cancel_ev.is_set())

        thread = threading.Thread(target=_play_thread_target, name="bip-tts-online-playback", daemon=True)
        with self._playback_lock:
            self._playback_thread = thread
        thread.start()

        async def _feeder() -> None:
            try:
                async for item in ait:
                    if cancel_ev.is_set():
                        break
                    chunk_q.put(item)
            except asyncio.CancelledError:
                pass
            except Exception:
                pass
            finally:
                chunk_q.put(sentinel)
                with self._playback_lock:
                    if self._active_async_task is asyncio.current_task():
                        self._active_async_task = None
                        self._active_async_loop = None

        feeder_task = asyncio.create_task(_feeder())
        with self._playback_lock:
            if gen == self._playback_gen:
                self._active_async_task = feeder_task
                self._active_async_loop = loop
            else:
                feeder_task.cancel()

    async def _start_bg_afplay_async_playback(
        self,
        *,
        first_chunk: Any,
        ait: Any,
        sample_rate: int,
        raw_pcm_bytes: bool,
        gen: int,
        cancel_ev: threading.Event,
        t0: float,
    ) -> None:
        """Drain an async Tier-3 audio stream, write a temp WAV, and play via isolated `/usr/bin/afplay`."""
        loop = asyncio.get_running_loop()

        async def _runner() -> None:
            chunks: list[Any] = [first_chunk]
            tmp_wav: str | None = None
            try:
                async for item in ait:
                    if cancel_ev.is_set():
                        return
                    if raw_pcm_bytes and not item:
                        continue
                    chunks.append(item)
                if cancel_ev.is_set():
                    return
                pcm_bytes = _encode_chunks_to_pcm16(chunks, raw_pcm_bytes=raw_pcm_bytes)
                if not pcm_bytes or cancel_ev.is_set():
                    return
                tmp_wav = _write_temp_wav(pcm_bytes, sample_rate=sample_rate, channels=1)
                if cancel_ev.is_set():
                    _unlink_temp_wav(tmp_wav)
                    tmp_wav = None
                    return
                played_wav = tmp_wav
                tmp_wav = None
                await asyncio.to_thread(
                    self._spawn_afplay,
                    played_wav,
                    gen=gen,
                    cancel_event=cancel_ev,
                    temp_wav=played_wav,
                    wait=True,
                    t0=t0,
                )
            except asyncio.CancelledError:
                pass
            except Exception:
                pass
            finally:
                _unlink_temp_wav(tmp_wav)
                with self._playback_lock:
                    if self._active_async_task is asyncio.current_task():
                        self._active_async_task = None
                        self._active_async_loop = None
                self._finish_playback(gen, interrupted=cancel_ev.is_set())

        runner_task = asyncio.create_task(_runner())
        with self._playback_lock:
            if gen == self._playback_gen:
                self._active_async_task = runner_task
                self._active_async_loop = loop
            else:
                runner_task.cancel()

    async def speak(self, text: str, *, offline: bool | None = None, wait: bool = True) -> SpeakResult:
        """Speak text via 3-tier pipeline: Tier-1 48 kHz WAV -> Tier-2 offline ptts / Tier-3 Gradium WS.

        When `wait=False`, starts playback asynchronously (via `/usr/bin/afplay` watcher on macOS,
        or background thread for custom sinks/non-macOS; accurately tracking `self.is_speaking`
        until playback completes or `stop_playback()` is called) and returns immediately with
        the measured `ttfb_ms`.
        """
        if not text.strip():
            return SpeakResult(
                mode="ptts_offline",
                voice_id=self.voice_id,
                ttfb_ms=0.0,
                chunks_played=0,
                bytes_uploaded=0,
                sample_rate=self.sample_rate,
            )

        effective_offline = self.default_offline if offline is None else bool(offline)
        use_afplay = self._use_afplay()
        use_thread = bool(self.play_audio and self._audio_sink is None and (use_afplay or _sd is not None))

        async with self._get_speak_lock():
            if self._has_active_playback():
                self.stop_playback()

            # Tier 1 (<1 ms, offline studio quality): exact normalized text match in local WAV pack
            wav_path = self.lookup_prerecorded_wav(text)
            if wav_path is not None:
                try:
                    if not wait:
                        if use_afplay:
                            return self._speak_prerecorded_impl(wav_path, wait=False)
                        meta_wav: dict[str, Any] = {"sample_rate": 48_000, "wav_path": str(wav_path)}
                        return await self._run_sync_in_background(
                            lambda gen, cancel_ev, on_first: self._speak_prerecorded_impl(
                                wav_path,
                                gen=gen,
                                cancel_event=cancel_ev,
                                on_first_chunk=on_first,
                                meta_out=meta_wav,
                            ),
                            build_early_result=lambda ttfb: SpeakResult(
                                mode="prerecorded_wav",
                                voice_id=self.voice_id,
                                ttfb_ms=ttfb,
                                chunks_played=1,
                                fallback_used=False,
                                bytes_uploaded=0,
                                sample_rate=int(meta_wav["sample_rate"]),
                                wav_path=str(meta_wav["wav_path"]),
                            ),
                        )
                    if use_thread:
                        return await asyncio.to_thread(self.speak_prerecorded, wav_path)
                    return self.speak_prerecorded(wav_path)
                except Exception:
                    # Corrupt/unreadable WAV gracefully falls through to dynamic Tier 2/3
                    pass

            # Tier 2 (~3-5 ms TTFA, offline dynamic fallback)
            if effective_offline:
                return await self._speak_offline_mode(text, wait=wait, use_thread=use_thread)

            # Tier 3 (online dynamic): live Gradium Realtime WS with automatic offline ptts fallback
            try:
                client = self._gradium
                if client is None:
                    from core.online import GRADIUM_KEYCHAIN_ITEM, resolve_api_key

                    api_key = resolve_api_key(("GRADIUM_API_KEY",), GRADIUM_KEYCHAIN_ITEM) or ""
                    if not api_key or _gradium is None:
                        res = await self._speak_offline_mode(text, wait=wait, use_thread=use_thread)
                        res.fallback_used = True
                        return res
                    client = _gradium.GradiumClient(api_key=api_key)
                    self._gradium = client

                t0 = time.perf_counter()
                ttfb_ms = 0.0
                chunks_played = 0
                stream_sr = 48_000
                is_real_gradium = _gradium is not None and isinstance(client, _gradium.GradiumClient)

                if is_real_gradium:
                    setup = _gradium.TTSSetup(voice_id=self.voice_id, output_format="pcm")
                    stream = await asyncio.wait_for(client.tts_stream(setup, text), timeout=2.5)
                    stream_sr = int(getattr(stream, "sample_rate", 48_000) or 48_000)
                else:
                    stream = await asyncio.wait_for(
                        client.tts_stream(text=text, voice_id=self.voice_id, ws_url=self.ws_url),
                        timeout=1.5,
                    )
                    stream_sr = int(getattr(stream, "sample_rate", self.sample_rate) or self.sample_rate)

                if not wait:
                    if is_real_gradium or hasattr(stream, "iter_bytes") or hasattr(stream, "__aiter__"):
                        raw_ait = stream.iter_bytes().__aiter__() if (is_real_gradium or hasattr(stream, "iter_bytes")) else stream.__aiter__()
                        first_chunk: Any = None
                        has_first = False
                        while True:
                            try:
                                item = await raw_ait.__anext__()
                            except StopAsyncIteration:
                                break
                            if is_real_gradium and not item:
                                continue
                            first_chunk = item
                            has_first = True
                            ttfb_ms = (time.perf_counter() - t0) * 1000.0
                            break
                        if has_first:
                            gen, cancel_ev = self._begin_playback()
                            if use_afplay:
                                await self._start_bg_afplay_async_playback(
                                    first_chunk=first_chunk,
                                    ait=raw_ait,
                                    sample_rate=stream_sr,
                                    raw_pcm_bytes=is_real_gradium,
                                    gen=gen,
                                    cancel_ev=cancel_ev,
                                    t0=t0,
                                )
                            else:
                                await self._start_bg_async_playback(
                                    first_chunk=first_chunk,
                                    ait=raw_ait,
                                    sample_rate=stream_sr,
                                    decode_pcm=is_real_gradium,
                                    gen=gen,
                                    cancel_ev=cancel_ev,
                                )
                            chunks_played = 1
                        return SpeakResult(
                            mode="gradium_online",
                            voice_id=self.voice_id,
                            ttfb_ms=ttfb_ms,
                            chunks_played=chunks_played,
                            fallback_used=False,
                            bytes_uploaded=len(text.encode("utf-8")),
                            sample_rate=stream_sr,
                        )
                    return await self._run_sync_in_background(
                        lambda gen, cancel_ev, on_first: SpeakResult(
                            mode="gradium_online",
                            voice_id=self.voice_id,
                            ttfb_ms=self._play_stream(
                                stream,
                                sample_rate=stream_sr,
                                t0=t0,
                                gen=gen,
                                cancel_event=cancel_ev,
                                on_first_chunk=on_first,
                            )[0],
                            chunks_played=1,
                            fallback_used=False,
                            bytes_uploaded=len(text.encode("utf-8")),
                            sample_rate=stream_sr,
                        ),
                        build_early_result=lambda ttfb: SpeakResult(
                            mode="gradium_online",
                            voice_id=self.voice_id,
                            ttfb_ms=ttfb,
                            chunks_played=1,
                            fallback_used=False,
                            bytes_uploaded=len(text.encode("utf-8")),
                            sample_rate=stream_sr,
                        ),
                    )

                gen, cancel_ev = self._begin_playback()
                try:
                    if use_afplay and (is_real_gradium or hasattr(stream, "iter_bytes") or hasattr(stream, "__aiter__")):
                        raw_chunks: list[Any] = []
                        async_src = stream.iter_bytes() if (is_real_gradium or hasattr(stream, "iter_bytes")) else stream
                        async for item in async_src:
                            if cancel_ev.is_set():
                                break
                            if is_real_gradium and not item:
                                continue
                            if chunks_played == 0:
                                ttfb_ms = (time.perf_counter() - t0) * 1000.0
                            raw_chunks.append(item)
                            chunks_played += 1
                        if raw_chunks and not cancel_ev.is_set():
                            pcm_bytes = _encode_chunks_to_pcm16(raw_chunks, raw_pcm_bytes=is_real_gradium)
                            if pcm_bytes and not cancel_ev.is_set():
                                tmp_wav = _write_temp_wav(pcm_bytes, sample_rate=stream_sr, channels=1)
                                ttfb_ms = await asyncio.to_thread(
                                    self._spawn_afplay,
                                    tmp_wav,
                                    gen=gen,
                                    cancel_event=cancel_ev,
                                    temp_wav=tmp_wav,
                                    wait=True,
                                    t0=t0,
                                )
                    elif is_real_gradium:
                        sd_stream: Any | None = None
                        if self._audio_sink is None and self.play_audio and _sd is not None:
                            sd_stream = _sd.OutputStream(samplerate=stream_sr, channels=1, dtype="float32")
                            if self._register_sd_stream(sd_stream, gen):
                                sd_stream.start()
                            else:
                                sd_stream.close()
                                sd_stream = None
                        try:
                            async for raw_pcm in stream.iter_bytes():
                                if cancel_ev.is_set():
                                    break
                                if not raw_pcm:
                                    continue
                                if chunks_played == 0:
                                    ttfb_ms = (time.perf_counter() - t0) * 1000.0
                                decoded = _decode_pcm_bytes(raw_pcm, sampwidth=2, nchannels=1)
                                if self._audio_sink is not None:
                                    self._audio_sink(decoded, stream_sr)
                                elif sd_stream is not None:
                                    if _np is not None:
                                        arr = _np.ascontiguousarray(_np.asarray(decoded, dtype=_np.float32))
                                        await asyncio.to_thread(sd_stream.write, arr)
                                    else:
                                        await asyncio.to_thread(sd_stream.write, decoded)
                                chunks_played += 1
                        except Exception:
                            if not cancel_ev.is_set():
                                raise
                        finally:
                            if sd_stream is not None:
                                self._clear_sd_stream(sd_stream)
                                try:
                                    if cancel_ev.is_set() and hasattr(sd_stream, "abort"):
                                        sd_stream.abort()
                                    else:
                                        sd_stream.stop()
                                except Exception:
                                    pass
                                try:
                                    sd_stream.close()
                                except Exception:
                                    pass
                    else:
                        if hasattr(stream, "iter_bytes"):
                            async for raw_pcm in stream.iter_bytes():
                                if cancel_ev.is_set():
                                    break
                                if chunks_played == 0:
                                    ttfb_ms = (time.perf_counter() - t0) * 1000.0
                                if self._audio_sink is not None:
                                    self._audio_sink(raw_pcm, stream_sr)
                                chunks_played += 1
                        elif hasattr(stream, "__aiter__"):
                            async for chunk in stream:
                                if cancel_ev.is_set():
                                    break
                                if chunks_played == 0:
                                    ttfb_ms = (time.perf_counter() - t0) * 1000.0
                                if self._audio_sink is not None:
                                    self._audio_sink(chunk, stream_sr)
                                chunks_played += 1
                        else:
                            ttfb_ms, chunks_played = self._play_stream(
                                stream,
                                sample_rate=stream_sr,
                                t0=t0,
                                gen=gen,
                                cancel_event=cancel_ev,
                            )
                finally:
                    self._finish_playback(gen, interrupted=cancel_ev.is_set())

                return SpeakResult(
                    mode="gradium_online",
                    voice_id=self.voice_id,
                    ttfb_ms=ttfb_ms,
                    chunks_played=chunks_played,
                    fallback_used=False,
                    bytes_uploaded=len(text.encode("utf-8")),
                    sample_rate=stream_sr,
                )
            except Exception:
                res = await self._speak_offline_mode(text, wait=wait, use_thread=use_thread)
                res.fallback_used = True
                return res


# ---------------------------------------------------------------------------
# LiveAudioController: Continuous Mic -> WakeWord -> VAD Capture -> Whisper STT
# ---------------------------------------------------------------------------


_LEADING_WAKE_RE = re.compile(
    r"^\s*(?:(?:hey|hi|ok|okay)\s*,?\s*(?:bip|beep|beeb|peep|bib|pip|bipp)|bip(?:\s*[,:.!?]|\s+))[\s,:.!?-]*",
    re.I,
)


def strip_leading_wake_phrase(text: str) -> str:
    """Strip accidental leading wake phrases ('Hey Bip', 'Hey Beep', 'OK Bip', 'OK Beep', 'Hey Beeb', 'Hey Peep') from STT text."""
    cleaned = " ".join(str(text or "").strip().split())
    if not cleaned:
        return ""
    for _ in range(2):
        updated = _LEADING_WAKE_RE.sub("", cleaned, count=1).strip(" ,:.!?-")
        if updated == cleaned:
            break
        cleaned = updated
    if cleaned.lower() in {
        "hey bip",
        "ok bip",
        "okay bip",
        "hey beep",
        "ok beep",
        "okay beep",
        "hey beeb",
        "ok beeb",
        "okay beeb",
        "hey peep",
        "ok peep",
        "okay peep",
        "bip",
    }:
        return ""
    return cleaned


_DISABLE_HANDS_FREE_RE = re.compile(
    r"^(?:(?:please|can\s+you|could\s+you)\s+)?"
    r"(?:"
    r"stop\s+listening"
    r"|stand\s+down"
    r"|(?:exit|leave|disable|turn\s+off|stop)\s+"
    r"(?:hands[\s-]+free(?:\s+mode)?|stage\s+mode|continuous\s+listening|always\s+listen(?:ing)?)"
    r"|hands[\s-]+free(?:\s+mode)?\s+off"
    r"|stage\s+mode\s+off"
    r"|go\s+back\s+to\s+sleep"
    r"|mute\s+yourself"
    r")"
    r"(?:\s+(?:now|please|bip))?$",
    re.I,
)

_ENABLE_HANDS_FREE_RE = re.compile(
    r"^(?:(?:please|can\s+you|could\s+you)\s+)?"
    r"(?:"
    r"(?:turn\s+on|enable|activate|enter|start|switch\s+to)\s+"
    r"(?:hands[\s-]+free(?:\s+mode)?|stage\s+mode|continuous\s+listening|always\s+listen(?:ing)?)"
    r"|stay\s+listening"
    r"|hands[\s-]+free\s+mode"
    r"|keep\s+listening"
    r"|always\s+listen(?:ing)?"
    r"|stage\s+mode"
    r"|continuous\s+listening"
    r"|(?:don'?t|do\s+not)\s+stop\s+listening"
    r")"
    r"(?:\s+(?:on|now|please|bip))?$",
    re.I,
)


def _normalize_hands_free_command(text: str) -> str:
    raw = str(text or "").replace("\u2019", "'").replace("\u2018", "'")
    cleaned = strip_leading_wake_phrase(raw)
    if not cleaned:
        return ""
    cleaned = re.sub(r"[,.!?]+$", "", cleaned).strip()
    return " ".join(cleaned.split())


def is_disable_hands_free_command(text: str) -> bool:
    """True when `text` asks Bip to exit hands-free / always-listen stage mode."""
    cleaned = _normalize_hands_free_command(text)
    if not cleaned:
        return False
    return bool(_DISABLE_HANDS_FREE_RE.match(cleaned))


def is_enable_hands_free_command(text: str) -> bool:
    """True when `text` asks Bip to stay listening in hands-free stage mode."""
    cleaned = _normalize_hands_free_command(text)
    if not cleaned or _DISABLE_HANDS_FREE_RE.match(cleaned):
        return False
    return bool(_ENABLE_HANDS_FREE_RE.match(cleaned))


HOLD_RELEASE_TAIL_MS = 200.0  # audio kept after Opt+B is released, so the last word is not clipped
HOLD_MAX_CAPTURE_SEC = 30.0  # a held Opt+B never listens longer than this


class LiveAudioController:
    """Live macOS microphone capture loop bridging sounddevice -> WakeWord -> VAD -> Whisper STT.

    States:
      - `IDLE_WAKE`: Feeds 32 ms (512-sample @ 16 kHz) frames to `WakeWordEngine` while keeping
        a ~320 ms ring pre-roll buffer. Drops frames & resets KWS during TTS echo suppression.
      - `CAPTURING`: Records speech (seeded with pre-roll) until >=300 ms speech followed by
        ~1050 ms continuous silence, 10.0 s hard cap, or 3.5 s initial silence timeout.
      - `TRANSCRIBING`: Runs `OfflineSTT.transcribe()` in a worker thread (`asyncio.to_thread`),
        strips accidental leading wake phrase, and dispatches transcript to `on_transcript`.
    """

    STATE_IDLE_WAKE = "IDLE_WAKE"
    STATE_CAPTURING = "CAPTURING"
    STATE_TRANSCRIBING = "TRANSCRIBING"

    def __init__(
        self,
        *,
        wake_engine: WakeWordEngine,
        stt: OfflineSTT,
        on_transcript: Callable[[str, float], Awaitable[Any]],
        on_status: Callable[[str, float], Awaitable[Any]] | None = None,
        on_log: Callable[[str], None] | None = None,
        voice_out: VoiceOut | None = None,
        get_prompt_hints: Callable[[], tuple[Iterable[str], Iterable[str], Iterable[str]]] | None = None,
        vad_fn: Callable[[Sequence[float] | Any, int], float] | None = None,
        vad_reset_fn: Callable[[], None] | None = None,
        sample_rate: int = 16_000,
        frame_samples: int = 512,
        preroll_ms: float = 320.0,
        capture_vad_threshold: float = 0.35,
        min_speech_ms: float = 300.0,
        silence_end_ms: float = 1050.0,
        initial_silence_timeout_sec: float = 3.5,
        max_capture_sec: float = 10.0,
        echo_cooldown_sec: float = 0.35,
        silent_mic_warn_sec: float = 2.0,
        clock: Callable[[], float] | None = None,
        input_stream_factory: Callable[..., Any] | None = None,
        open_timeout_sec: float = 3.0,
        retry_interval_sec: float = 5.0,
        on_mic_ready: Callable[[], Awaitable[Any] | Any] | None = None,
    ) -> None:
        self.wake_engine = wake_engine
        # v1.0.2: Pa_OpenStream blocks in CoreAudio while the macOS Microphone prompt is pending; it never runs on the
        # event loop (that froze text_command, the Command Bar and ui.sock). It runs on a daemon thread with a timeout,
        # then retries in the background until the mic opens; `on_mic_ready` fires once when it does.
        self.open_timeout_sec = max(0.05, float(open_timeout_sec))
        self.retry_interval_sec = max(0.01, float(retry_interval_sec))
        self._on_mic_ready = on_mic_ready
        self._open_future: asyncio.Future[Any] | None = None
        self._retry_task: asyncio.Task[Any] | None = None
        self._waiting_logged = False
        self._stopped = False
        self.stt = stt
        self._on_transcript = on_transcript
        self._on_status = on_status
        self._on_log = on_log
        self.voice_out = voice_out
        self._get_prompt_hints = get_prompt_hints
        self._vad_fn = vad_fn
        self._vad_reset_fn = vad_reset_fn

        self.sample_rate = int(sample_rate)
        self.frame_samples = int(frame_samples)
        self.frame_ms = (self.frame_samples / float(self.sample_rate)) * 1000.0
        self.capture_vad_threshold = float(capture_vad_threshold)
        self.min_speech_ms = float(min_speech_ms)
        self.silence_end_ms = float(silence_end_ms)
        self.initial_silence_timeout_sec = float(initial_silence_timeout_sec)
        self.max_capture_sec = float(max_capture_sec)
        self.echo_cooldown_sec = max(0.0, float(echo_cooldown_sec))
        self.silent_mic_warn_sec = max(0.1, float(silent_mic_warn_sec))
        self._silent_zero_threshold_frames = max(
            1, int(math.ceil((self.silent_mic_warn_sec * 1000.0) / max(1.0, self.frame_ms)))
        )
        self._clock = clock or time.monotonic
        self._input_stream_factory = input_stream_factory

        preroll_frames = max(1, int(round(preroll_ms / max(1.0, self.frame_ms))))
        self._preroll: deque[Any] = deque(maxlen=preroll_frames)
        self._state: str = self.STATE_IDLE_WAKE
        self._capture_frames: list[Any] = []
        self._capture_post_frames: int = 0
        self._capture_speech_frames: int = 0
        self._capture_silence_frames: int = 0
        self._capture_source: str = "wake"
        # Hold-to-talk (29.11): while Opt+B is held the capture never ends on silence; releasing it ends the turn
        # after a short tail so the last word is not clipped.
        self._holding: bool = False
        self._release_tail_frames: int | None = None
        self.last_capture_source: str = ""
        self.last_raw_transcript: str = ""
        self._last_rms_emit_frame: int = 0
        self._suppress_until_ts: float = -1e9
        self._barge_in_triggered: bool = False
        self._consecutive_zero_frames: int = 0
        self._saw_nonzero_audio: bool = False
        self._silent_mic_warned: bool = False

        self._loop: asyncio.AbstractEventLoop | None = None
        self._queue: asyncio.Queue[Any] = asyncio.Queue(maxsize=256)
        self._stream: Any | None = None
        self._consumer_task: asyncio.Task[Any] | None = None
        self._running = False
        self.mic_active = False
        self.unavailable_reason = ""

    @property
    def state(self) -> str:
        return self._state

    def _log(self, msg: str) -> None:
        if self._on_log is not None:
            self._on_log(msg)

    async def _emit_status(self, state: str, audio_rms: float = 0.0) -> None:
        if self._on_status is not None:
            await self._on_status(state, audio_rms)

    def note_tts_finished(self) -> None:
        """Extend echo suppression cooldown explicitly after speaker playback finishes."""
        self._suppress_until_ts = max(self._suppress_until_ts, self._clock() + self.echo_cooldown_sec)
        # The follow-up window counts from the end of Bip's speech, never from before it (v1.0.4).
        engine = self.wake_engine
        if engine.in_followup_window() and hasattr(engine, "open_followup_window"):
            engine.open_followup_window(self.echo_cooldown_sec + FOLLOWUP_WINDOW_SEC)

    def is_echo_suppressed(self) -> bool:
        """True while Bip's speakers are active or within post-TTS cooldown."""
        if self.voice_out is not None:
            if self.voice_out.is_echo_suppressed():
                return True
            now = self._clock()
            if (
                hasattr(self.voice_out, "in_echo_guard_window")
                and self.wake_engine.is_direct_capture_active(now=now)
                and self.voice_out.in_echo_guard_window(
                    guard_ms=self.wake_engine.post_tts_guard_ms,
                    now=now,
                )
            ):
                return True
        return self._clock() < self._suppress_until_ts

    def _eval_capture_vad(self, frame: Sequence[float] | Any) -> float:
        if self._vad_fn is not None:
            return float(self._vad_fn(frame, self.sample_rate))
        rms = compute_rms(frame)
        return min(1.0, max(0.0, rms * 12.0))

    def _reset_vad(self) -> None:
        if self._vad_reset_fn is not None:
            try:
                self._vad_reset_fn()
            except Exception:
                pass

    def _drain_queue(self) -> None:
        while not self._queue.empty():
            try:
                self._queue.get_nowait()
            except asyncio.QueueEmpty:
                break

    def _enter_idle_wake(self) -> None:
        self._state = self.STATE_IDLE_WAKE
        self._capture_frames.clear()
        self._capture_post_frames = 0
        self._capture_speech_frames = 0
        self._capture_silence_frames = 0
        self._preroll.clear()
        self.wake_engine.disarm()
        self.wake_engine.reset_stream()
        self._reset_vad()

    def _enter_capturing(self, *, source: str, include_preroll: bool) -> None:
        self._state = self.STATE_CAPTURING
        self._capture_source = source
        self._holding = False
        self._release_tail_frames = None
        self._capture_frames = list(self._preroll) if include_preroll else []
        self._capture_post_frames = 0
        self._capture_speech_frames = 0
        self._capture_silence_frames = 0
        self._last_rms_emit_frame = 0
        self._reset_vad()

    def _stop_tts_for_barge_in(self) -> bool:
        """Immediately stop active TTS playback and clear echo suppression for user barge-in."""
        stopped = False
        if self.voice_out is not None and hasattr(self.voice_out, "stop_playback"):
            stopped = bool(self.voice_out.stop_playback())
        self._suppress_until_ts = -1e9
        return stopped

    def release_ptt(self) -> bool:
        """Opt+B released: end a held capture after a ~200 ms tail. False when nothing was being held."""
        if self._state != self.STATE_CAPTURING or not self._holding:
            return False
        self._holding = False
        self._release_tail_frames = max(1, int(round(HOLD_RELEASE_TAIL_MS / max(1.0, self.frame_ms))))
        self._log("[ptt] Released — finishing")
        return True

    def trigger_ptt(self, *, source: str = "ptt", emit_status: bool = True, hold: bool = False) -> bool:
        """Manually arm utterance capture (Push-to-Talk via Opt+B / [Enter] / IPC `trigger_listen`).

        Immediately cuts off any active TTS playback (barge-in) and starts listening right away.
        """
        was_speaking = bool(self.voice_out is not None and getattr(self.voice_out, "is_speaking", False))
        was_echo_suppressed = self.is_echo_suppressed()
        stopped_tts = self._stop_tts_for_barge_in()

        if self._state == self.STATE_CAPTURING:
            if self._capture_source in {"ptt", "enter", "ipc"}:
                if hold and not self._holding:
                    self._holding = True  # key auto-repeat or a second press while listening: keep holding
                    self._release_tail_frames = None
                    return True
                return False
            # 29.11 live: a hands-free follow-up capture (ambient chatter) swallowed Opt+B and was then dropped by
            # the ambient gate. Push-to-talk always wins: restart the capture as push-to-talk.
            self._log(f"[ptt] Took over a {self._capture_source} capture")
            include_preroll = True
        elif self._state == self.STATE_TRANSCRIBING:
            # Barge-in: cut TTS, or arm the next turn while the current one is still running.
            self._barge_in_triggered = True
            self._drain_queue()
            include_preroll = False
            self._log("[ptt] Barge-in: interrupted TTS playback" if (was_speaking or stopped_tts)
                      else "[ptt] Barge-in: listening while the last turn finishes")
        else:
            include_preroll = not (was_speaking or was_echo_suppressed or stopped_tts)

        self._enter_capturing(source=source, include_preroll=include_preroll)
        self._holding = bool(hold)
        if source == "ipc" and emit_status:
            self._log("[ptt] Triggered via IPC (Opt+Space)")
        self._log("[ptt] Listening... (speak now)")
        if emit_status:
            target_loop = self._loop
            if target_loop is None:
                try:
                    target_loop = asyncio.get_running_loop()
                except RuntimeError:
                    target_loop = None
            if target_loop is not None and target_loop.is_running():
                target_loop.create_task(self._emit_status("listening", 0.25))
        return True

    def _enqueue_frame_nonblocking(self, frame: Any) -> None:
        if self._queue.full():
            try:
                self._queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
        try:
            self._queue.put_nowait(frame)
        except asyncio.QueueFull:
            pass

    def _concat_frames(self, frames: Sequence[Any]) -> Any:
        if not frames:
            return _np.zeros(0, dtype=_np.float32) if _np is not None else []
        if _np is not None:
            arrays = [_np.asarray(f, dtype=_np.float32).reshape(-1) for f in frames]
            return _np.concatenate(arrays)
        flat: list[float] = []
        for f in frames:
            flat.extend(float(x) for x in f)
        return flat

    async def _finish_capture_and_transcribe(self) -> None:
        captured = list(self._capture_frames)
        self._capture_frames.clear()
        self._barge_in_triggered = False
        self._state = self.STATE_TRANSCRIBING
        await self._emit_status("thinking", 0.0)

        audio = self._concat_frames(captured)
        apps: Iterable[str] = ()
        screen_labels: Iterable[str] = ()
        contacts: Iterable[str] = ()
        if self._get_prompt_hints is not None:
            try:
                apps, screen_labels, contacts = self._get_prompt_hints()
            except Exception:
                apps, screen_labels, contacts = (), (), ()

        try:
            self._reset_vad()
            stt_res = await asyncio.to_thread(
                self.stt.transcribe,
                audio,
                apps=apps,
                screen_labels=screen_labels,
                contacts=contacts,
            )
        except Exception as exc:
            self._log(f"[stt] Transcription error: {exc}")
            self._enter_idle_wake()
            self._drain_queue()
            await self._emit_status("wake_armed" if self.wake_engine.enabled else "idle", 0.0)
            return

        cleaned = strip_leading_wake_phrase(stt_res.text)
        # v1.0.4: the daemon gates hands-free (no wake word, no push-to-talk) transcripts against ambient speech;
        # it needs the raw text ("Bip, ..." before the wake phrase is stripped) and how the capture started.
        self.last_capture_source = self._capture_source
        self.last_raw_transcript = stt_res.text
        try:
            if cleaned:
                self._log(f'[heard] "{cleaned}" ({stt_res.stt_ms:.0f} ms)')
                try:
                    await self._on_transcript(cleaned, stt_res.stt_ms)
                except Exception as exc:
                    self._log(f"[mic] Turn dispatch error: {exc}")
                    if not self._barge_in_triggered:
                        await self._emit_status("wake_armed" if self.wake_engine.enabled else "idle", 0.0)
                finally:
                    if not self._barge_in_triggered:
                        self.note_tts_finished()
            else:
                if not stt_res.skipped_unvoiced:
                    self._log("[mic] (empty transcript — back to listening)")
                if not self._barge_in_triggered:
                    await self._emit_status("wake_armed" if self.wake_engine.enabled else "idle", 0.0)
        finally:
            if self._barge_in_triggered:
                self._barge_in_triggered = False
                await self._emit_status("listening", 0.25)
            else:
                self._enter_idle_wake()
                self._drain_queue()

    def _check_silent_mic_tcc(self, frame: Sequence[float] | Any) -> None:
        """Detect macOS Microphone TCC 0.0-silence stream and warn once after >= 2.0 s."""
        peak = compute_peak(frame)
        if peak < 1e-7:
            if not self._saw_nonzero_audio:
                self._consecutive_zero_frames += 1
                if (
                    not self._silent_mic_warned
                    and self._consecutive_zero_frames >= self._silent_zero_threshold_frames
                ):
                    self._silent_mic_warned = True
                    self._log(SILENT_MIC_WARNING_TEXT)
        else:
            self._consecutive_zero_frames = 0
            self._saw_nonzero_audio = True
            self._silent_mic_warned = False

    async def process_frame(self, frame: Sequence[float] | Any) -> None:
        """Process one 32 ms 16 kHz audio frame through the live voice state machine."""
        self._check_silent_mic_tcc(frame)

        if self._state == self.STATE_TRANSCRIBING:
            return

        if self._state == self.STATE_IDLE_WAKE:
            if self.is_echo_suppressed():
                self._preroll.clear()
                self.wake_engine.disarm()
                self.wake_engine.reset_stream()
                return

            self._preroll.append(frame)
            if not self.wake_engine.enabled:
                return

            dec = self.wake_engine.process_frame(frame)
            if dec.triggered:
                self._stop_tts_for_barge_in()
                if dec.gate_reason in {"always_listen_triggered", "followup_triggered"}:
                    self._log(f"[hands-free] Speech detected ({dec.keyword}) — listening...")
                    self._enter_capturing(source="hands_free", include_preroll=True)
                else:
                    kw_label = dec.keyword or "Hey Bip"
                    self._log(f'[wake] Heard "{kw_label}" — listening...')
                    self._enter_capturing(source="wake", include_preroll=True)
                await self._emit_status("listening", min(1.0, compute_rms(frame) * 4.0))
            elif dec.suppressed_reason and dec.candidate_keyword and self.wake_engine._on_log is None:
                self._log(
                    format_wake_gate_log(
                        dec.candidate_keyword,
                        dec.suppressed_reason,
                        peak_snr_db=dec.peak_snr_db,
                        peak_vad=dec.peak_vad,
                        floor_db=dec.floor_db,
                    )
                )
            return

        # STATE_CAPTURING
        self._capture_frames.append(frame)
        self._capture_post_frames += 1

        rms = compute_rms(frame)
        vad_prob = self._eval_capture_vad(frame)
        if vad_prob >= self.capture_vad_threshold:
            self._capture_speech_frames += 1
            self._capture_silence_frames = 0
        else:
            if self._capture_speech_frames > 0:
                self._capture_silence_frames += 1

        if (self._capture_post_frames - self._last_rms_emit_frame) >= 4:
            self._last_rms_emit_frame = self._capture_post_frames
            await self._emit_status("listening", min(1.0, rms * 4.0))

        speech_ms = self._capture_speech_frames * self.frame_ms
        silence_ms = self._capture_silence_frames * self.frame_ms
        elapsed_sec = (self._capture_post_frames * self.frame_ms) / 1000.0

        # 0. Hold-to-talk: only the key release (plus its short tail) or the hold cap ends the capture.
        if self._release_tail_frames is not None:
            self._release_tail_frames -= 1
            if self._release_tail_frames > 0:
                return
            self._release_tail_frames = None
            if self._capture_speech_frames > 0:
                await self._finish_capture_and_transcribe()
            else:
                self._log("[mic] Released with no speech — idle")
                self._enter_idle_wake()
                self._drain_queue()
                await self._emit_status("wake_armed" if self.wake_engine.enabled else "idle", 0.0)
            return
        if self._holding:
            if elapsed_sec >= HOLD_MAX_CAPTURE_SEC:
                self._holding = False
                await self._finish_capture_and_transcribe()
            return

        # 1. Normal end-of-utterance: enough speech followed by ~1050 ms silence
        if speech_ms >= self.min_speech_ms and silence_ms >= self.silence_end_ms:
            await self._finish_capture_and_transcribe()
            return

        # 2. Hard duration cap (10.0 s) — guarantees exit even under continuous music
        if elapsed_sec >= self.max_capture_sec:
            if speech_ms >= self.min_speech_ms or (
                self._capture_source in {"ptt", "enter", "ipc"} and self._capture_speech_frames > 0
            ):
                await self._finish_capture_and_transcribe()
            else:
                self._log("[mic] Capture timed out with no speech — back to wake listening")
                self._enter_idle_wake()
                self._drain_queue()
                await self._emit_status("wake_armed" if self.wake_engine.enabled else "idle", 0.0)
            return

        # 3. Initial silence timeout (3.5 s with insufficient speech and not actively mid-first-word)
        if (
            speech_ms < self.min_speech_ms
            and elapsed_sec >= self.initial_silence_timeout_sec
            and (self._capture_speech_frames == 0 or silence_ms >= self.silence_end_ms)
        ):
            self._log("[mic] No speech detected — back to wake listening")
            self._enter_idle_wake()
            self._drain_queue()
            await self._emit_status("wake_armed" if self.wake_engine.enabled else "idle", 0.0)

    async def _consumer_loop(self) -> None:
        try:
            while self._running:
                frame = await self._queue.get()
                try:
                    await self.process_frame(frame)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    self._log(f"[mic] Frame processing error (recovered to wake listening): {exc}")
                    self._enter_idle_wake()
                    self._drain_queue()
                    try:
                        await self._emit_status("wake_armed" if self.wake_engine.enabled else "idle", 0.0)
                    except Exception:
                        pass
        except asyncio.CancelledError:
            pass

    def _open_off_loop(self, factory: Callable[..., Any], callback: Callable[..., None]) -> asyncio.Future[Any]:
        """Open + start the InputStream on a daemon thread (never the event loop); the future gets the stream.

        A daemon thread, not the default executor: a CoreAudio open stuck on the permission prompt must not hold up
        the executor shutdown at exit.
        """
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[Any] = loop.create_future()

        def _set(setter: Callable[[Any], None], value: Any) -> None:
            if not fut.done():
                setter(value)

        def _worker() -> None:
            try:
                stream = factory(
                    samplerate=self.sample_rate,
                    channels=1,
                    dtype="float32",
                    blocksize=self.frame_samples,
                    callback=callback,
                )
                stream.start()
            except BaseException as exc:  # noqa: BLE001 - reported to the loop
                try:
                    loop.call_soon_threadsafe(_set, fut.set_exception, exc)
                except RuntimeError:
                    pass
                return
            try:
                loop.call_soon_threadsafe(_set, fut.set_result, stream)
            except RuntimeError:  # loop already closed: release the late stream
                try:
                    stream.close()
                except Exception:
                    pass

        threading.Thread(target=_worker, name="bip-mic-open", daemon=True).start()
        return fut

    def _activate_stream(self, stream: Any) -> None:
        self._stream = stream
        self._consecutive_zero_frames = 0
        self._saw_nonzero_audio = False
        self._silent_mic_warned = False
        self._running = True
        self.mic_active = True
        self.unavailable_reason = ""
        self._consumer_task = asyncio.create_task(self._consumer_loop())

    async def _await_open(self, fut: asyncio.Future[Any]) -> Any | None:
        """The stream, or None on timeout (the open keeps running) or error (logged once as waiting)."""
        try:
            return await asyncio.wait_for(asyncio.shield(fut), timeout=self.open_timeout_sec)
        except TimeoutError:
            reason = "waiting for permission"
        except Exception as exc:
            reason = str(exc) or exc.__class__.__name__
        self.unavailable_reason = reason
        if not self._waiting_logged:
            self._waiting_logged = True
            self._log(
                f"[mic] waiting for permission ({reason}); text commands, the Command Bar and ui.sock keep working; "
                f"retrying every {self.retry_interval_sec:g} s"
            )
        return None

    async def _mic_retry_loop(self, factory: Callable[..., Any], callback: Callable[..., None]) -> None:
        try:
            while not self._stopped and not self._running:
                fut = self._open_future
                if fut is not None and not fut.done():
                    # The previous open is still blocked (prompt pending): wait for it, never stack opens.
                    try:
                        stream = await asyncio.shield(fut)
                    except Exception:
                        stream = None
                else:
                    await asyncio.sleep(self.retry_interval_sec)
                    if self._stopped:
                        return
                    self._open_future = self._open_off_loop(factory, callback)
                    stream = await self._await_open(self._open_future)
                if stream is None:
                    continue
                if self._stopped:
                    try:
                        stream.close()
                    except Exception:
                        pass
                    return
                self._activate_stream(stream)
                self._log("[mic] Microphone is open")
                if self._on_mic_ready is not None:
                    try:
                        res = self._on_mic_ready()
                        if inspect.isawaitable(res):
                            await res
                    except Exception as exc:
                        self._log(f"[mic] ready handler failed: {exc}")
                return
        except asyncio.CancelledError:
            pass

    async def start(self) -> bool:
        """Open the sounddevice InputStream OFF the event loop and start the frame consumer.

        Returns False on graceful degrade (no sounddevice, an error, or an open still blocked after
        `open_timeout_sec`, e.g. on the Microphone TCC prompt); the mic then keeps retrying in the background.
        """
        if self._running:
            return self.mic_active
        self._loop = asyncio.get_running_loop()
        self._stopped = False

        factory = self._input_stream_factory
        if factory is None:
            if _sd is None:
                self.unavailable_reason = "sounddevice not installed"
                self.mic_active = False
                self._log(
                    f"[mic] Unavailable ({self.unavailable_reason}); "
                    "interactive Terminal text input remains active"
                )
                return False
            factory = _sd.InputStream

        loop = self._loop

        def _audio_callback(indata: Any, _frames: int, _time_info: Any, _status: Any) -> None:
            if not self._running:
                return
            try:
                if _np is not None and isinstance(indata, _np.ndarray):
                    sample_frame = indata[:, 0].copy() if indata.ndim > 1 else indata.copy()
                else:
                    sample_frame = [float(x[0]) if isinstance(x, Sequence) else float(x) for x in indata]
                loop.call_soon_threadsafe(self._enqueue_frame_nonblocking, sample_frame)
            except Exception:
                pass

        if self._retry_task is not None and not self._retry_task.done():
            return False  # a background open is already in progress
        self._open_future = self._open_off_loop(factory, _audio_callback)
        try:
            stream = await asyncio.wait_for(asyncio.shield(self._open_future), timeout=self.open_timeout_sec)
        except TimeoutError:
            stream = None
            self.unavailable_reason = "waiting for permission"
            self._waiting_logged = True
            self._log(
                "[mic] waiting for permission (the microphone did not open within "
                f"{self.open_timeout_sec:g} s); text commands, the Command Bar and ui.sock keep working; "
                f"retrying every {self.retry_interval_sec:g} s"
            )
        except Exception as exc:
            stream = None
            self.unavailable_reason = str(exc) or exc.__class__.__name__
            self._log(
                f"[mic] Unavailable ({self.unavailable_reason}); "
                "interactive Terminal text input remains active"
            )
        if stream is None:
            self.mic_active = False
            self._retry_task = asyncio.create_task(self._mic_retry_loop(factory, _audio_callback))
            return False

        self._activate_stream(stream)
        return True

    async def stop(self) -> None:
        """Stop microphone stream and async audio consumer cleanly."""
        self._stopped = True
        self._running = False
        self.mic_active = False
        if self._retry_task is not None:
            self._retry_task.cancel()
            try:
                await self._retry_task
            except asyncio.CancelledError:
                pass
            self._retry_task = None
        if self._stream is not None:
            try:
                self._stream.stop()
            except Exception:
                pass
            try:
                self._stream.close()
            except Exception:
                pass
            self._stream = None
        if self._consumer_task is not None:
            self._consumer_task.cancel()
            try:
                await self._consumer_task
            except asyncio.CancelledError:
                pass
            self._consumer_task = None
        self._drain_queue()

