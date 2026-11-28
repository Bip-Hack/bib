"""Offline Wake Word + Noise-Hardened STT + EntityResolver + Dual-Mode Gradium/ptts TTS.

Components:
  - `EntityResolver`: <2 ms rapidfuzz + pure-Python Double Metaphone entity correction.
  - `WakeWordEngine`: sherpa-onnx phoneme KWS ("Hey Bip" / "OK Bip") behind a 4-layer loud-hall gate.
  - `OfflineSTT`: mlx-audio Whisper large-v3-turbo with <=120-token initial_prompt & 250 ms VAD gate.
  - `VoiceOut`: dual-mode shared-`voice_id` TTS (offline `ptts` streaming into `sounddevice`,
    online `gradium` WS `wss://api.gradium.ai/api/speech/tts` with 0 ms offline fallback).
"""

from __future__ import annotations

import asyncio
import difflib
import math
import os
import pathlib
import re
import time
from collections import deque
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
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


DEFAULT_GRADIUM_VOICE_ID = "NbpkqMVS3CJeq2j8"
DEFAULT_VOICE_ID = DEFAULT_GRADIUM_VOICE_ID
DEFAULT_VOICE_PERSONA = "sarcastic"
VALID_VOICE_PERSONAS: frozenset[str] = frozenset({"sarcastic", "clean"})
GRADIUM_TTS_WS_URL = "wss://api.gradium.ai/api/speech/tts"
DEFAULT_WAKE_KEYWORDS = (
    "HH EY1 B IH1 P :1.5 #0.55 @Hey Bip",
    "OW1 K EY1 B IH1 P :1.5 #0.55 @OK Bip",
)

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
            r"(?P<entity>[A-Za-z0-9][A-Za-z0-9 ._-]{1,36}?)"
            r"(?=\s+(?:and|left|right|on|to|with|for|at|then)\b|[,.!?]|$)",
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
    }
)


def scan_installed_apps(apps_dir: pathlib.Path | str = "/Applications") -> list[str]:
    """Scan `/Applications` for installed `.app` bundle names (no subprocess)."""
    root = pathlib.Path(apps_dir)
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
                score = _fuzzy_ratio(raw, canonical)
                if cand_p and (cand_p == ref_p or (cand_a and cand_a == ref_a)):
                    score = min(100.0, score + 18.0)
                elif cand_p and ref_p and (cand_p.startswith(ref_p[:3]) or ref_p.startswith(cand_p[:3])):
                    score = min(100.0, score + 6.0)

                if score >= self._threshold and (best is None or score > best.score):
                    best = EntityMatch(original=raw, resolved=canonical, category=cat, score=score)
        return best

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

            def _replace(m: re.Match[str], _cats: tuple[str, ...] = cats) -> str:
                verb = m.group("verb")
                ent = m.group("entity")
                hit = self.match_entity(ent, categories=_cats)
                if hit is None or hit.resolved == ent:
                    return m.group(0)
                matches.append(hit)
                start_ent = m.start("entity") - m.start(0)
                end_ent = m.end("entity") - m.start(0)
                full = m.group(0)
                _ = verb  # keep group readable
                return full[:start_ent] + hit.resolved + full[end_ent:]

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


def rms_to_db(rms: float) -> float:
    return 20.0 * math.log10(max(rms, 1e-7))


@dataclass(slots=True)
class WakeFrameDecision:
    triggered: bool = False
    keyword: str = ""
    armed: bool = False
    aborted_no_speech: bool = False
    rms_db: float = -120.0
    floor_db: float = -120.0
    vad_prob: float = 0.0
    gate_reason: str = ""


class WakeWordEngine:
    """Offline sherpa-onnx open-vocab phoneme KWS ("Hey Bip" / "OK Bip") behind 4-layer gate.

    4-layer loud-hall gate:
      1. Adaptive 3.0 s rolling RMS noise floor + 9.0 dB threshold.
      2. Silero VAD speech probability > 0.65.
      3. sherpa-onnx KWS (#0.55) -> immediate `reset_stream()` + 1.5 s refractory lockout.
      4. 1.5 s no-speech abort after arming if user does not follow up with speech.
    """

    def __init__(
        self,
        *,
        enabled: bool = True,
        sample_rate: int = 16_000,
        frame_ms: int = 32,
        rms_margin_db: float = 9.0,
        floor_window_sec: float = 3.0,
        vad_threshold: float = 0.65,
        kws_threshold: float = 0.55,
        refractory_sec: float = 1.5,
        no_speech_abort_sec: float = 1.5,
        keywords_file: pathlib.Path | str | None = None,
        vad_fn: Callable[[Sequence[float] | Any, int], float] | None = None,
        kws_spotter: Any | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.enabled = enabled
        self.sample_rate = sample_rate
        self.frame_ms = frame_ms
        self.rms_margin_db = rms_margin_db
        self.vad_threshold = vad_threshold
        self.kws_threshold = kws_threshold
        self.refractory_sec = refractory_sec
        self.no_speech_abort_sec = no_speech_abort_sec
        self._clock = clock or time.monotonic

        max_floor_frames = max(10, int((floor_window_sec * 1000.0) / max(1, frame_ms)))
        self._rms_history_db: deque[float] = deque(maxlen=max_floor_frames)
        self._vad_fn = vad_fn
        self._kws_spotter = kws_spotter
        self._kws_stream: Any | None = None
        self._keywords_file = pathlib.Path(keywords_file) if keywords_file else None

        self._last_trigger_ts: float = -1e9
        self._armed_since_ts: float | None = None
        self._saw_followup_speech: bool = False

        if self._kws_spotter is not None and hasattr(self._kws_spotter, "create_stream"):
            self._kws_stream = self._kws_spotter.create_stream()

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = bool(enabled)
        if not self.enabled:
            self._armed_since_ts = None
            self._saw_followup_speech = False
            self._reset_kws_stream()

    @staticmethod
    def ensure_keywords_file(path: pathlib.Path | str) -> pathlib.Path:
        """Write default open-vocab phoneme keywords.txt for 'Hey Bip' / 'OK Bip'."""
        target = pathlib.Path(path).expanduser()
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists():
            target.write_text("\n".join(DEFAULT_WAKE_KEYWORDS) + "\n", encoding="utf-8")
        return target

    def _reset_kws_stream(self) -> None:
        if self._kws_spotter is not None and self._kws_stream is not None:
            if hasattr(self._kws_spotter, "reset_stream"):
                self._kws_spotter.reset_stream(self._kws_stream)
            elif hasattr(self._kws_spotter, "create_stream"):
                self._kws_stream = self._kws_spotter.create_stream()

    def _estimate_noise_floor_db(self) -> float:
        if not self._rms_history_db:
            return -60.0
        # 30th percentile of rolling 3 s window represents background hall noise floor
        ordered = sorted(self._rms_history_db)
        idx = int(0.30 * (len(ordered) - 1))
        return max(-75.0, ordered[idx])

    def _eval_vad(self, frame: Sequence[float] | Any) -> float:
        if self._vad_fn is not None:
            return float(self._vad_fn(frame, self.sample_rate))
        # Lightweight energy fallback if Silero VAD model isn't loaded
        rms = compute_rms(frame)
        return min(1.0, max(0.0, rms * 10.0))

    def _run_kws(self, frame: Sequence[float] | Any) -> str:
        if self._kws_spotter is None:
            return ""
        if self._kws_stream is None and hasattr(self._kws_spotter, "create_stream"):
            self._kws_stream = self._kws_spotter.create_stream()
        if self._kws_stream is None:
            return ""
        samples = frame.tolist() if hasattr(frame, "tolist") else list(frame)
        self._kws_stream.accept_waveform(self.sample_rate, samples)
        while self._kws_spotter.is_ready(self._kws_stream):
            self._kws_spotter.decode_stream(self._kws_stream)
        result = self._kws_spotter.get_result(self._kws_stream)
        if isinstance(result, str):
            return result.strip()
        return str(getattr(result, "keyword", "")).strip()

    def process_frame(self, frame: Sequence[float] | Any) -> WakeFrameDecision:
        """Process a single PCM audio frame through the 4-layer loud-hall wake gate."""
        now = self._clock()
        if not self.enabled:
            return WakeFrameDecision(gate_reason="disabled")

        rms = compute_rms(frame)
        cur_db = rms_to_db(rms)
        if not self._rms_history_db:
            self._rms_history_db.append(cur_db)
        floor_db = self._estimate_noise_floor_db()

        # Layer 4 check when already armed: abort if 1.5 s passes with no user speech
        if self._armed_since_ts is not None:
            vad_p = self._eval_vad(frame)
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

        # Update adaptive 3 s noise floor history before checking gate
        self._rms_history_db.append(cur_db)

        # Refractory lockout check (Layer 3)
        if (now - self._last_trigger_ts) < self.refractory_sec:
            return WakeFrameDecision(
                rms_db=cur_db,
                floor_db=floor_db,
                gate_reason="refractory",
            )

        # Layer 1: Adaptive 3 s rolling RMS floor + 9 dB gate
        if cur_db < (floor_db + self.rms_margin_db):
            return WakeFrameDecision(
                rms_db=cur_db,
                floor_db=floor_db,
                gate_reason="below_rms_gate",
            )

        # Layer 2: Silero VAD probability > 0.65
        vad_p = self._eval_vad(frame)
        if vad_p <= self.vad_threshold:
            return WakeFrameDecision(
                rms_db=cur_db,
                floor_db=floor_db,
                vad_prob=vad_p,
                gate_reason="below_vad_gate",
            )

        # Layer 3: sherpa-onnx KWS hit -> reset_stream() + 1.5 s refractory + arm for Layer 4
        kw = self._run_kws(frame)
        if kw:
            self._reset_kws_stream()
            self._last_trigger_ts = now
            self._armed_since_ts = now
            self._saw_followup_speech = False
            return WakeFrameDecision(
                triggered=True,
                keyword=kw,
                armed=True,
                rms_db=cur_db,
                floor_db=floor_db,
                vad_prob=vad_p,
                gate_reason="wake_triggered",
            )

        return WakeFrameDecision(
            rms_db=cur_db,
            floor_db=floor_db,
            vad_prob=vad_p,
            gate_reason="no_keyword",
        )

    def disarm(self) -> None:
        self._armed_since_ts = None
        self._saw_followup_speech = False


# ---------------------------------------------------------------------------
# OfflineSTT: mlx-audio Whisper large-v3-turbo with <=120-token prompt & VAD gate
# ---------------------------------------------------------------------------


MAX_STT_INITIAL_PROMPT_TOKENS = 120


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
    for group in (apps, screen_labels, contacts):
        for item in group:
            clean = " ".join(str(item).strip().split())
            if not clean:
                continue
            words = clean.split()
            if len(tokens) + len(words) > limit:
                return " ".join(tokens[:limit])
            tokens.extend(words)
    return " ".join(tokens[:limit])


@dataclass(slots=True)
class STTResult:
    text: str
    stt_ms: float
    voiced_ms: float
    skipped_unvoiced: bool = False
    initial_prompt_tokens: int = 0


class OfflineSTT:
    """Noise-hardened offline Whisper large-v3-turbo wrapper via mlx-audio."""

    def __init__(
        self,
        model_id: str = "mlx-community/whisper-large-v3-turbo",
        *,
        sample_rate: int = 16_000,
        min_voiced_ms: float = 250.0,
        vad_threshold: float = 0.5,
        vad_fn: Callable[[Sequence[float] | Any, int], float] | None = None,
        transcribe_fn: Callable[..., Any] | None = None,
    ) -> None:
        self.model_id = model_id
        self.sample_rate = sample_rate
        self.min_voiced_ms = min_voiced_ms
        self.vad_threshold = vad_threshold
        self._vad_fn = vad_fn
        self._transcribe_fn = transcribe_fn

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

        kwargs: dict[str, Any] = {
            "model": self.model_id,
            "initial_prompt": prompt,
            "temperature": 0.0,
            "condition_on_previous_text": False,
            "language": language,
        }

        if self._transcribe_fn is not None:
            raw = self._transcribe_fn(audio, **kwargs)
        elif _mlx_audio is not None and hasattr(_mlx_audio, "stt"):
            raw = _mlx_audio.stt.generate(audio, **kwargs)
        else:
            raise RuntimeError("mlx-audio STT backend is not installed and no transcribe_fn provided")

        if isinstance(raw, str):
            text = raw.strip()
        elif isinstance(raw, dict):
            text = str(raw.get("text", "")).strip()
        else:
            text = str(getattr(raw, "text", "")).strip()

        return STTResult(
            text=text,
            stt_ms=(time.perf_counter() - t0) * 1000.0,
            voiced_ms=voiced_ms,
            skipped_unvoiced=False,
            initial_prompt_tokens=prompt_tokens,
        )


# ---------------------------------------------------------------------------
# VoiceOut: Dual-Mode Shared-voice_id TTS (ptts offline + Gradium WS online)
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

SARCASTIC_POOLS: dict[str, tuple[str, ...]] = {
    # system_toggle
    "system_toggle.dark_mode.on": (
        "Dark mode's on. Finally.",
        "Dark mode on. Eyes saved.",
        "Dark mode's on. Much better.",
    ),
    "system_toggle.dark_mode.off": (
        "Light mode. Bold choice.",
        "Light mode's on. Good luck with that.",
        "Light mode on. Brace your retinas.",
    ),
    "system_toggle.dnd.on": (
        "Do not disturb is on. Peace at last.",
        "Notifications muted. Go get work done.",
    ),
    "system_toggle.dnd.off": (
        "Do not disturb is off. Brace for pings.",
        "Notifications back on. Your call.",
    ),
    "system_toggle.wifi.on": (
        "Wi-Fi's back on.",
        "Wi-Fi on. Back to the internet.",
    ),
    "system_toggle.wifi.off": (
        "Wi-Fi's off. Still works fine here.",
        "Wi-Fi off. Enjoy the quiet.",
    ),
    "system_toggle.bluetooth.on": (
        "Bluetooth is on.",
        "Bluetooth on. Good luck pairing.",
    ),
    "system_toggle.bluetooth.off": (
        "Bluetooth is off.",
        "Bluetooth off. Battery appreciates it.",
    ),
    "system_toggle.night_shift.on": (
        "Night shift's on. Easier on the eyes.",
        "Night shift on. Warm screen, late night.",
    ),
    "system_toggle.night_shift.off": (
        "Night shift's off.",
        "Night shift off. Back to blue light.",
    ),
    "system_toggle.generic": (
        "{setting_title} {state}.",
        "Flipped {setting_lower} {state}.",
    ),
    # set_volume
    "set_volume.muted": (
        "Muted. Thank god.",
        "Muted. Peace and quiet.",
        "Audio muted. Finally quiet.",
    ),
    "set_volume.unmuted": (
        "Unmuted. Sound's back.",
        "Sound's back. Hope it's not too loud.",
    ),
    "set_volume.level": (
        "Volume at {level}.",
        "Volume's at {level}.",
        "Set volume to {level}.",
    ),
    # media_control
    "media_control.next": (
        "Skipped. Fair enough.",
        "Next track. Wasn't feeling that one either.",
    ),
    "media_control.previous": (
        "Previous track. Running it back.",
        "Back a track.",
    ),
    "media_control.pause": (
        "Paused.",
        "Paused it.",
    ),
    "media_control.play": (
        "Playing.",
        "Music's rolling.",
    ),
    "media_control.toggle": (
        "Toggled playback.",
        "Flipped playback.",
    ),
    # apps & windows
    "open_app": (
        "Opened {app}.",
        "{app}'s up.",
        "{app} is open.",
    ),
    "open_app.generic": (
        "Opened it.",
        "App's up.",
    ),
    "quit_app": (
        "Quit {app}.",
        "{app} is closed.",
        "Closed {app}.",
    ),
    "quit_app.generic": (
        "Quit it.",
        "Closed.",
    ),
    "arrange_window": (
        "Snapped it.",
        "Tiled. Looks decent now.",
        "Window's lined up.",
    ),
    # UI actions
    "click": (
        "Done. Move the window again, still got it.",
        "Clicked it.",
        "Hit that button.",
    ),
    "type_text": (
        "Typed. Ready whenever you are.",
        "Typed it in.",
        "Text is in.",
    ),
    "press_keys": (
        "Shortcut sent.",
        "Hit the keys.",
        "Pressed it.",
    ),
    "scroll": (
        "Scrolled {direction}.",
        "Moved it {direction}.",
        "Scrolled. Keep reading.",
    ),
    "invoke_menu": (
        "Menu clicked.",
        "Triggered that menu item.",
        "Hit the menu.",
    ),
    # productivity
    "create_reminder": (
        "Reminder's in. Don't ignore it.",
        "Set the reminder. Try not to snooze it.",
        "Reminder set. Try to actually do it.",
    ),
    "create_event": (
        "On the calendar.",
        "Booked it. Show up on time.",
        "Calendar's updated. Don't double book.",
    ),
    "create_note": (
        "Note's saved.",
        "Wrote it down.",
        "Saved the note. One less thing to forget.",
    ),
    "start_timer": (
        "Timer's running.",
        "{duration} on the clock.",
        "Clock's ticking. {duration}.",
    ),
    # files & web
    "find_files": (
        "Found it.",
        "Pulled up the matches.",
        "File search is up.",
    ),
    "open_file": (
        "Opened the file.",
        "File's up.",
        "Opened it for you.",
    ),
    "open_url": (
        "Opened the page.",
        "Tab's up.",
        "Loaded the link.",
    ),
    "web_search": (
        "Search is up.",
        "Pulled up the search.",
        "Results are up.",
    ),
    "web_answer": (
        "Got the answer.",
        "Pulled the answer up.",
        "Answer's on screen.",
    ),
    # compound bursts
    "compound.demo_five": (
        "All five done. Took half a second.",
        "Dark mode, tiled, volume set, timer's up. Done.",
        "Five actions done. Still offline.",
    ),
    "compound.five": (
        "All five done. Took half a second.",
        "Five actions done. Still offline.",
        "All five handled. Still local.",
    ),
    "compound.generic": (
        "All {count_word} done. Took half a second.",
        "{count_cap} actions done. Still offline.",
        "All {count_word} handled. Still local.",
    ),
    # security
    "security.prompt_injection": (
        "Yeah, no. Caught a prompt injection. Blocked it, not hitting send.",
        "Caught a prompt injection. Blocked it, not touching send.",
        "Yeah, no. Prompt injection in the screen text. Quarantined.",
    ),
    "security.confirm.send": (
        "Not clicking send without your yes.",
        "Say yes first. Not sending that on my own.",
        "Nah, confirm that yourself. Not hitting send blindly.",
    ),
    "security.confirm.delete": (
        "Nah, confirm that yourself. Not deleting stuff blindly.",
        "Say yes first. Not deleting that on my own.",
        "Need your yes before I delete anything.",
    ),
    "security.confirm.generic": (
        "Say yes first. Not doing that on my own.",
        "Nah, confirm that yourself. Not guessing on this one.",
        "Need your yes before I touch that.",
    ),
    "security.privacy": (
        "Keeping that off the cloud.",
        "Private screen. Not sending that anywhere.",
        "That stays local. Not sending private data out.",
    ),
    "security.blocked": (
        "Blocked that. Not running something sketchy.",
        "Yeah, no. Safety firewall stopped that one.",
        "Hard pass. Blocked by the safety rules.",
    ),
    # offline cache replay
    "cache_replay": (
        "No Wi-Fi, still got it from local cache in {ms_text}.",
        "Still offline. Pulled it from local cache in {ms_text}.",
        "Offline cache hit in {ms_text}. Zero network.",
    ),
    # Gemini 4 escalation
    "escalate.redacted": (
        "No buttons on this canvas. Scrubbed your private stuff, kicking it to Gemini.",
        "Opaque canvas. Blacked out {fields_text} locally, handing it to Gemini.",
        "Scrubbed {fields_text} locally. Handing the canvas to Gemini.",
    ),
    "escalate.plain": (
        "No buttons on this canvas. Handing it to Gemini.",
        "Opaque canvas. Passing this one to Gemini.",
        "Nothing clickable here. Handing it over to Gemini.",
    ),
    # fallback
    "fallback": (
        "Done.",
        "Handled.",
    ),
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


def reset_voice_rotation() -> None:
    """Reset deterministic pool rotation counters (useful for repeatable tests)."""
    _ROTATION_COUNTERS.clear()


def resolve_voice_persona(persona: str | None = None) -> str:
    """Resolve active TTS phrasing persona (`'sarcastic'` default, `'clean'` fallback)."""
    raw = persona if (persona is not None and persona.strip()) else os.environ.get("BIP_VOICE_PERSONA", "")
    norm = raw.strip().lower()
    if not norm:
        return DEFAULT_VOICE_PERSONA
    if norm in {"sarcastic", "deadpan", "dry"}:
        return "sarcastic"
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
    """Fast 0 ms spoken confirmation string for all 21 Bip tools."""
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
        if specific_key in SARCASTIC_POOLS:
            return _pick_variant(specific_key, SARCASTIC_POOLS[specific_key], variant=variant)
        tpl = _pick_variant("system_toggle.generic", SARCASTIC_POOLS["system_toggle.generic"], variant=variant)
        return tpl.format(setting_title=setting_title, setting_lower=setting_clean, state=state)

    if tool == "set_volume":
        muted = params.get("muted")
        level = params.get("level")
        if muted is True or (muted is None and level == 0):
            key = "set_volume.muted"
            pool = CLEAN_POOLS[key] if mode == "clean" else SARCASTIC_POOLS[key]
            return _pick_variant(f"{mode}.{key}", pool, variant=variant)
        if muted is False and level is None:
            key = "set_volume.unmuted"
            pool = CLEAN_POOLS[key] if mode == "clean" else SARCASTIC_POOLS[key]
            return _pick_variant(f"{mode}.{key}", pool, variant=variant)
        key = "set_volume.level"
        pool = CLEAN_POOLS[key] if mode == "clean" else SARCASTIC_POOLS[key]
        tpl = _pick_variant(f"{mode}.{key}", pool, variant=variant)
        lvl_str = str(level) if level is not None else "50"
        return tpl.format(level=lvl_str)

    if tool == "media_control":
        action = str(params.get("action", "toggle")).strip().lower()
        key = f"media_control.{action}"
        pools = CLEAN_POOLS if mode == "clean" else SARCASTIC_POOLS
        if key not in pools:
            key = "media_control.toggle"
        return _pick_variant(f"{mode}.{key}", pools[key], variant=variant)

    if tool == "open_app":
        app = str(params.get("app", "")).strip()
        pools = CLEAN_POOLS if mode == "clean" else SARCASTIC_POOLS
        if not app:
            return _pick_variant(f"{mode}.open_app.generic", pools["open_app.generic"], variant=variant)
        tpl = _pick_variant(f"{mode}.open_app", pools["open_app"], variant=variant)
        return tpl.format(app=app)

    if tool == "quit_app":
        app = str(params.get("app", "")).strip()
        pools = CLEAN_POOLS if mode == "clean" else SARCASTIC_POOLS
        if not app:
            return _pick_variant(f"{mode}.quit_app.generic", pools["quit_app.generic"], variant=variant)
        tpl = _pick_variant(f"{mode}.quit_app", pools["quit_app"], variant=variant)
        return tpl.format(app=app)

    if tool == "start_timer":
        duration_sec = int(params.get("duration_sec", 60) or 60)
        duration = _spoken_duration(duration_sec)
        pools = CLEAN_POOLS if mode == "clean" else SARCASTIC_POOLS
        tpl = _pick_variant(f"{mode}.start_timer", pools["start_timer"], variant=variant)
        return tpl.format(duration=duration, duration_lower=duration.lower())

    if tool == "scroll":
        direction = str(params.get("direction", "down")).strip().lower() or "down"
        pools = CLEAN_POOLS if mode == "clean" else SARCASTIC_POOLS
        tpl = _pick_variant(f"{mode}.scroll", pools["scroll"], variant=variant)
        return tpl.format(direction=direction)

    if tool == "escalate":
        return format_escalate_ack(0, persona=mode, variant=variant)

    pools = CLEAN_POOLS if mode == "clean" else SARCASTIC_POOLS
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

    tool_set = set(tools)
    if count == 5 and {"system_toggle", "arrange_window", "set_volume", "start_timer"}.issubset(tool_set):
        return _pick_variant("sarcastic.compound.demo_five", SARCASTIC_POOLS["compound.demo_five"], variant=variant)
    if count == 5:
        return _pick_variant("sarcastic.compound.five", SARCASTIC_POOLS["compound.five"], variant=variant)

    count_word = _spoken_int(count)
    tpl = _pick_variant("sarcastic.compound.generic", SARCASTIC_POOLS["compound.generic"], variant=variant)
    return tpl.format(count_word=count_word, count_cap=count_word.capitalize())


def format_security_ack(
    rule: str,
    summary: str = "",
    *,
    persona: str | None = None,
    variant: int | None = None,
) -> str:
    """Deadpan spoken alert for prompt-injection quarantine, destructive confirms, and privacy blocks."""
    mode = resolve_voice_persona(persona)
    rule_low = str(rule or "").strip().lower()
    summary_low = str(summary or "").strip().lower()

    if "injection" in rule_low or "untrusted" in rule_low:
        key = "security.prompt_injection"
        pool = CLEAN_POOLS[key] if mode == "clean" else SARCASTIC_POOLS[key]
        return _pick_variant(f"{mode}.{key}", pool, variant=variant)

    if any(tok in rule_low for tok in ("privacy_blocked", "sensitive_context", "pii", "private")):
        key = "security.privacy"
        pool = CLEAN_POOLS[key] if mode == "clean" else SARCASTIC_POOLS[key]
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
        return _pick_variant(f"sarcastic.{key}", SARCASTIC_POOLS[key], variant=variant)

    key = "security.blocked"
    pool = CLEAN_POOLS[key] if mode == "clean" else SARCASTIC_POOLS[key]
    return _pick_variant(f"{mode}.{key}", pool, variant=variant)


def format_cache_replay_ack(
    ms: float,
    *,
    persona: str | None = None,
    variant: int | None = None,
) -> str:
    """Deadpan spoken line for offline local ClickHouse/chDB cache replay."""
    mode = resolve_voice_persona(persona)
    ms_text = _spoken_ms(ms)
    pool = CLEAN_POOLS["cache_replay"] if mode == "clean" else SARCASTIC_POOLS["cache_replay"]
    tpl = _pick_variant(f"{mode}.cache_replay", pool, variant=variant)
    return tpl.format(ms_text=ms_text)


def format_escalate_ack(
    redacted_boxes: int = 0,
    *,
    persona: str | None = None,
    variant: int | None = None,
) -> str:
    """Deadpan spoken line for auto-redacted Gemini 4 visual escalation."""
    mode = resolve_voice_persona(persona)
    count = max(0, int(redacted_boxes))
    pools = CLEAN_POOLS if mode == "clean" else SARCASTIC_POOLS
    if count > 0:
        fields_text = _spoken_private_fields(count)
        tpl = _pick_variant(f"{mode}.escalate.redacted", pools["escalate.redacted"], variant=variant)
        return tpl.format(fields_text=fields_text)
    return _pick_variant(f"{mode}.escalate.plain", pools["escalate.plain"], variant=variant)


@dataclass(slots=True)
class SpeakResult:
    mode: str  # "ptts_offline" | "gradium_online"
    voice_id: str
    ttfb_ms: float
    chunks_played: int
    fallback_used: bool = False


class VoiceOut:
    """Dual-mode TTS sharing a single `voice_id` across offline `ptts` and online `gradium`.

    Offline mode streams `ptts.TTS.stream()` directly into `sounddevice` (~5 ms TTFB,
    ZERO `afplay` subprocesses or temporary audio files).
    Online mode uses Gradium Realtime WS (`wss://api.gradium.ai/api/speech/tts`) with
    automatic 0 ms fallback to offline `ptts`.
    """

    def __init__(
        self,
        *,
        voice_id: str = DEFAULT_VOICE_ID,
        sample_rate: int = 24_000,
        ptts_engine: Any | None = None,
        gradium_client: Any | None = None,
        audio_sink: Callable[[Any, int], None] | None = None,
        ws_url: str = GRADIUM_TTS_WS_URL,
    ) -> None:
        self.voice_id = voice_id
        self.sample_rate = sample_rate
        self.ws_url = ws_url
        self._ptts = ptts_engine
        self._gradium = gradium_client
        self._audio_sink = audio_sink

    def _ensure_ptts(self) -> Any:
        if self._ptts is not None:
            return self._ptts
        if _ptts is None:
            raise RuntimeError("ptts is not installed and no ptts_engine provided")
        try:
            self._ptts = _ptts.TTS(lang="en", voice=self.voice_id)
        except TypeError:
            self._ptts = _ptts.TTS(voice_id=self.voice_id)
        if hasattr(self._ptts, "sample_rate"):
            self.sample_rate = int(self._ptts.sample_rate)
        return self._ptts

    def _play_stream(self, chunks: Iterator[Any] | Iterable[Any]) -> tuple[float, int]:
        t0 = time.perf_counter()
        ttfb_ms = 0.0
        count = 0

        if self._audio_sink is not None:
            for chunk in chunks:
                if count == 0:
                    ttfb_ms = (time.perf_counter() - t0) * 1000.0
                self._audio_sink(chunk, self.sample_rate)
                count += 1
            return ttfb_ms, count

        if _sd is not None:
            with _sd.OutputStream(samplerate=self.sample_rate, channels=1, dtype="float32") as stream:
                for chunk in chunks:
                    if count == 0:
                        ttfb_ms = (time.perf_counter() - t0) * 1000.0
                    stream.write(chunk)
                    count += 1
            return ttfb_ms, count

        # Headless fallback (no audio device): still drain generator to measure TTFB
        for _chunk in chunks:
            if count == 0:
                ttfb_ms = (time.perf_counter() - t0) * 1000.0
            count += 1
        return ttfb_ms, count

    def speak_offline(self, text: str) -> SpeakResult:
        engine = self._ensure_ptts()
        if _ptts is not None and isinstance(engine, _ptts.TTS):
            stream_iter = engine.stream(text)
        else:
            try:
                stream_iter = engine.stream(text, voice_id=self.voice_id)
            except TypeError:
                stream_iter = engine.stream(text)
        ttfb_ms, chunks_played = self._play_stream(stream_iter)
        return SpeakResult(
            mode="ptts_offline",
            voice_id=self.voice_id,
            ttfb_ms=ttfb_ms,
            chunks_played=chunks_played,
            fallback_used=False,
        )

    async def speak(self, text: str, *, offline: bool = True) -> SpeakResult:
        """Speak text using online Gradium WS when online, falling back instantly to offline ptts."""
        if not text.strip():
            return SpeakResult(mode="ptts_offline", voice_id=self.voice_id, ttfb_ms=0.0, chunks_played=0)

        if offline:
            return self.speak_offline(text)

        # Online Gradium Realtime WS TTS attempt with automatic 0 ms offline fallback
        try:
            client = self._gradium
            if client is None:
                api_key = os.environ.get("GRADIUM_API_KEY", "").strip()
                if not api_key or _gradium is None:
                    res = self.speak_offline(text)
                    res.fallback_used = True
                    return res
                client = _gradium.GradiumClient(api_key=api_key, tts_url=self.ws_url)
                self._gradium = client

            t0 = time.perf_counter()
            ttfb_ms = 0.0
            chunks_played = 0
            stream = await asyncio.wait_for(
                client.tts_stream(text=text, voice_id=self.voice_id, ws_url=self.ws_url),
                timeout=1.5,
            )
            if hasattr(stream, "__aiter__"):
                async for chunk in stream:
                    if chunks_played == 0:
                        ttfb_ms = (time.perf_counter() - t0) * 1000.0
                    if self._audio_sink is not None:
                        self._audio_sink(chunk, self.sample_rate)
                    chunks_played += 1
            else:
                ttfb_ms, chunks_played = self._play_stream(stream)

            return SpeakResult(
                mode="gradium_online",
                voice_id=self.voice_id,
                ttfb_ms=ttfb_ms,
                chunks_played=chunks_played,
                fallback_used=False,
            )
        except Exception:
            res = self.speak_offline(text)
            res.fallback_used = True
            return res
