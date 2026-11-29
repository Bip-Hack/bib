"""Offline short-form video reel & animated caption engine skill (`make_reel`).

Pipeline (100% local on macOS, zero cloud APIs at runtime, zero AI-generated audio):
  1. Discover source video clips (explicit dir, $BIP_REEL_FOOTAGE_DIR, Google Drive / iCloud).
  2. Probe clips with ffprobe and score visual/audio activity to pick the strongest moments.
  3. Detect musical beats from an optional licensed local audio file (numpy onset flux)
     or build a rhythmic scene-cut grid to hit the exact requested duration.
  4. Cut & stitch the master timeline with ffmpeg, extracting clean dialogue audio first.
  5. Transcribe word-level timestamps offline via local `whisper-cli` (Metal accelerated)
     with clean scene-beat fallback when clips contain no spoken words.
  6. Render Acuity-style bold animated word-by-word captions (big white condensed caps,
     highlighted active/key word with spring pop, thick stroke + shadow, strict safe zones)
     via the compiled CoreGraphics helper `plov-caption` (`engine/caption_renderer.swift`).
  7. Mix optional licensed local music bed (ducked cleanly under dialogue) and export
     QuickTime-ready 9:16 (1080x1920) and 16:9 (1920x1080) MP4 reels + SRT/JSON sidecars.
  8. Open the result in QuickTime Player and reveal the folder in Finder.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import zlib
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable

import numpy as np

ENGINE_DIR = Path(__file__).resolve().parent
CAPTION_SWIFT_SRC = ENGINE_DIR / "caption_renderer.swift"
CAPTION_BIN_PATH = ENGINE_DIR / "bin" / "plov-caption"

VIDEO_EXTENSIONS = {".mp4", ".mov", ".m4v", ".mkv", ".webm"}
AUDIO_EXTENSIONS = {".mp3", ".m4a", ".wav", ".ogg", ".flac", ".aac", ".aif", ".aiff"}

ProgressCallback = Callable[[float, str, str], Awaitable[None] | None]

# ---------------------------------------------------------------------------
# Natural-language intent & parameter parsing (English)
# ---------------------------------------------------------------------------

_REEL_EXPLICIT_RE = re.compile(
    r"\b(?:"
    r"reel|reels|short[\s-]?form|montage|highlight(?:s)?\s+(?:video|reel|clip)|"
    r"vacation\s+(?:cut|reel|video|edit)|miami\s+(?:trip|reel|video|vacation|cut)|"
    r"make[\s_-]?reel|"
    r"acuity\s+clips?|word[\s-]?by[\s-]?word\s+captions?"
    r")\b",
    re.IGNORECASE,
)

_REEL_ACTION_COMBO_RE = re.compile(
    r"(?:\b(?:cut|edit|trim|stitch|compile|turn|make)\b"
    r".{0,60}"
    r"\b(?:trip|vacation|clips?|footage|video|reel|captions?|subtitles?|shorter|\d+\s*(?:s|sec|secs|second|seconds))\b)"
    r"|(?:\b(?:add|put|burn|render)\b.{0,30}\b(?:captions?|subtitles?)\b)"
    r"|(?:\b(?:make\s+it\s+shorter|trim\s+(?:it|this|the\s+reel)|cut\s+it\s+down\s+to\s+\d+\s*(?:s|sec|seconds))\b)",
    re.IGNORECASE,
)

# Guard against normal clipboard/text editing commands ("cut and paste this sentence")
_TEXT_EDIT_EXCLUSION_RE = re.compile(
    r"\b(?:cut\s+and\s+paste|copy\s+and\s+paste|clipboard|paste\s+it|word\s+document|text\s+file|email|mail)\b",
    re.IGNORECASE,
)

_DURATION_RE = re.compile(
    r"\b(\d{1,3})\s*[-]?\s*(?:s\b|sec(?:ond)?s?\b)",
    re.IGNORECASE,
)

_NO_CAPTIONS_RE = re.compile(
    r"\b(?:no|without|skip|disable)\s+(?:captions?|subtitles?)\b",
    re.IGNORECASE,
)

_SHORTER_RE = re.compile(
    r"\b(?:shorter|trim|tighter|faster|snappier)\b",
    re.IGNORECASE,
)


def is_reel_prompt(prompt: str) -> bool:
    """Return True when a voice or typed prompt asks BIP to run the `make_reel` skill."""
    text = (prompt or "").strip()
    if not text:
        return False
    if _TEXT_EDIT_EXCLUSION_RE.search(text) and not _REEL_EXPLICIT_RE.search(text):
        return False
    if _REEL_EXPLICIT_RE.search(text):
        return True
    return bool(_REEL_ACTION_COMBO_RE.search(text))


@dataclass(frozen=True)
class ParsedReelIntent:
    target_duration: float = 30.0
    captions: bool = True
    aspects: tuple[str, ...] = ("9:16", "16:9")
    topic: str = "Miami Trip"
    shorter_requested: bool = False


def parse_reel_prompt(prompt: str, *, default_duration: float = 30.0) -> ParsedReelIntent:
    """Extract duration, caption flag, aspect ratios, and topic from an EN/DE prompt."""
    text = (prompt or "").strip()
    duration = default_duration
    shorter = False

    dur_match = _DURATION_RE.search(text)
    if dur_match:
        parsed_sec = float(dur_match.group(1))
        duration = max(5.0, min(180.0, parsed_sec))
    elif _SHORTER_RE.search(text):
        duration = 15.0
        shorter = True

    captions = not bool(_NO_CAPTIONS_RE.search(text))

    has_9x16 = bool(re.search(r"\b(?:9[:x]16|vertical|portrait|shorts|tiktok)\b", text, re.IGNORECASE))
    has_16x9 = bool(re.search(r"\b(?:16[:x]9|horizontal|landscape|widescreen|youtube)\b", text, re.IGNORECASE))
    only_hint = bool(re.search(r"\b(?:only|just)\b", text, re.IGNORECASE))
    if only_hint and has_9x16 and not has_16x9:
        aspects: tuple[str, ...] = ("9:16",)
    elif only_hint and has_16x9 and not has_9x16:
        aspects = ("16:9",)
    else:
        aspects = ("9:16", "16:9")

    low = text.lower()
    if "miami" in low:
        topic = "Miami Trip"
    elif "vacation" in low or "holiday" in low:
        topic = "Vacation Trip"
    else:
        topic = "Trip Reel"

    return ParsedReelIntent(
        target_duration=duration,
        captions=captions,
        aspects=aspects,
        topic=topic,
        shorter_requested=shorter,
    )


# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------

@dataclass
class ClipInfo:
    path: Path
    duration: float
    width: int
    height: int
    fps: float
    has_audio: bool
    scene_times: list[float] = field(default_factory=list)
    activity_score: float = 1.0
    best_start: float = 0.0
    label: str = ""
    high_energy: bool = False


@dataclass
class CutSegment:
    clip_path: Path
    clip_label: str
    src_start: float
    duration: float
    timeline_start: float
    timeline_end: float
    high_energy: bool = False


@dataclass
class WordTimestamp:
    text: str
    start: float
    end: float
    confidence: float = 1.0
    keyword: bool = False


@dataclass
class CaptionChunk:
    start: float
    end: float
    words: list[WordTimestamp]


@dataclass
class ReelRequest:
    source_dir: str | None = None
    output_dir: str | None = None
    target_duration: float = 30.0
    captions: bool = True
    caption_style: str = "acuity"
    music_path: str | None = None
    aspects: tuple[str, ...] = ("9:16", "16:9")
    open_result: bool = True
    language: str = "en"
    title: str = "Miami Trip"
    prompt: str = ""
    dry_run: bool = False
    use_whisper: bool = True
    music_volume: float | None = None
    generate_gif: bool = False


@dataclass
class ReelResult:
    ok: bool
    source_dir: str
    output_dir: str
    target_duration: float
    actual_duration: float
    clips_found: int
    clips_used: int
    cuts: list[dict[str, Any]]
    beats_detected: int
    estimated_bpm: float | None
    music_used: str | None
    captions_enabled: bool
    caption_source: str
    words_count: int
    chunks_count: int
    outputs: dict[str, str]
    srt_path: str | None
    captions_json_path: str | None
    gif_path: str | None
    opened_in_quicktime: bool
    revealed_in_finder: bool
    elapsed_sec: float
    speech: str
    dry_run: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# ---------------------------------------------------------------------------
# Path & binary discovery (zero hardcoded usernames/emails)
# ---------------------------------------------------------------------------

def discover_footage_dir(explicit: str | None = None, *, topic_hint: str = "miami") -> Path | None:
    """Locate vacation footage across env vars, Google Drive, iCloud Drive, and Movies."""
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit).expanduser())
    env_dir = os.environ.get("BIP_REEL_FOOTAGE_DIR", "").strip()
    if env_dir:
        candidates.append(Path(env_dir).expanduser())

    home = Path.home()
    # Dynamic Google Drive discovery (supports localized 'My Drive' / 'Meine Ablage')
    cloud_root = home / "Library" / "CloudStorage"
    if cloud_root.is_dir():
        for drive in sorted(cloud_root.glob("GoogleDrive-*")):
            for sub in (
                "My Drive/Fotos & Videos/BIP-Miami-Trip",
                "Meine Ablage/Fotos & Videos/BIP-Miami-Trip",
                "My Drive/BIP-Miami-Trip",
                "Meine Ablage/BIP-Miami-Trip",
            ):
                candidates.append(drive / sub)

    # iCloud Drive
    icloud = home / "Library" / "Mobile Documents" / "com~apple~CloudDocs"
    candidates.extend([
        icloud / "BIP-Miami-Trip",
        icloud / "Fotos" / "BIP-Miami-Trip",
        home / "Movies" / "BIP-Miami-Trip",
        home / "Movies" / "Miami",
        home / "Desktop" / "BIP-Miami-Trip",
        home / "Desktop" / "Miami",
    ])

    for path in candidates:
        if path.is_dir() and list_video_clips(path):
            return path.resolve()
    return None


def list_video_clips(directory: Path) -> list[Path]:
    """Return sorted video clip paths inside `directory` (excluding hidden/export files)."""
    if not directory.is_dir():
        return []
    clips = [
        p
        for p in sorted(directory.iterdir())
        if p.is_file()
        and not p.name.startswith(".")
        and p.suffix.lower() in VIDEO_EXTENSIONS
        and "_reel_" not in p.stem.lower()
    ]
    return clips


def discover_local_music(explicit: str | None = None, source_dir: Path | None = None) -> Path | None:
    """Locate a real local licensed music file (never synthesizes AI audio)."""
    candidates: list[Path] = []
    if explicit:
        p = Path(explicit).expanduser()
        if p.is_file():
            return p.resolve()
    env_music = os.environ.get("BIP_REEL_MUSIC_PATH", "").strip()
    if env_music:
        p = Path(env_music).expanduser()
        if p.is_file():
            return p.resolve()
    if source_dir and source_dir.is_dir():
        for sub in (source_dir / "music", source_dir):
            if sub.is_dir():
                for f in sorted(sub.iterdir()):
                    if f.is_file() and not f.name.startswith(".") and f.suffix.lower() in AUDIO_EXTENSIONS:
                        candidates.append(f)
    return candidates[0].resolve() if candidates else None


def find_whisper_binary() -> str | None:
    for candidate in (
        os.environ.get("PLOV_WHISPER_BIN", "").strip(),
        shutil.which("whisper-cli") or "",
        "/opt/homebrew/bin/whisper-cli",
        "/usr/local/bin/whisper-cli",
    ):
        if candidate and Path(candidate).is_file():
            return candidate
    return None


def find_whisper_model() -> Path | None:
    env_model = os.environ.get("PLOV_WHISPER_MODEL", "").strip()
    if env_model and Path(env_model).expanduser().is_file():
        return Path(env_model).expanduser()
    cache_dir = Path.home() / ".cache" / "whisper.cpp"
    preferred = [
        cache_dir / "ggml-large-v3-turbo.bin",
        cache_dir / "ggml-base.en.bin",
        cache_dir / "ggml-base.bin",
        cache_dir / "ggml-small.bin",
        cache_dir / "ggml-tiny.bin",
    ]
    for p in preferred:
        if p.is_file():
            return p
    if cache_dir.is_dir():
        bins = sorted(cache_dir.glob("ggml-*.bin"))
        if bins:
            return bins[0]
    return None


def ensure_caption_binary() -> Path | None:
    """Compile `engine/caption_renderer.swift` into `engine/bin/plov-caption` on demand."""
    if sys.platform != "darwin":
        return None
    if not CAPTION_SWIFT_SRC.is_file():
        return None
    if CAPTION_BIN_PATH.is_file() and CAPTION_BIN_PATH.stat().st_mtime >= CAPTION_SWIFT_SRC.stat().st_mtime:
        return CAPTION_BIN_PATH
    swiftc = shutil.which("swiftc")
    if not swiftc:
        return None
    CAPTION_BIN_PATH.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [swiftc, "-O", str(CAPTION_SWIFT_SRC), "-o", str(CAPTION_BIN_PATH)],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode == 0 and CAPTION_BIN_PATH.is_file():
        return CAPTION_BIN_PATH
    return None


# ---------------------------------------------------------------------------
# Clip probing, scene detection & moment scoring
# ---------------------------------------------------------------------------

_HIGH_ENERGY_STEM_RE = re.compile(
    r"(?:chase|swerve|jet[\s_-]?ski|action|night|neon|drift|toast|party|convertible)",
    re.IGNORECASE,
)


def _human_clip_label(path: Path) -> str:
    stem = re.sub(r"^\d+[\s_-]*", "", path.stem)
    stem = re.sub(r"[_-]+", " ", stem).strip()
    return stem.title() if stem else "Miami"


def probe_clip(path: Path) -> ClipInfo:
    """Probe a single video file with ffprobe."""
    proc = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    meta = json.loads(proc.stdout)
    fmt_dur = float(meta.get("format", {}).get("duration") or 0.0)
    width, height, fps = 1280, 720, 24.0
    has_audio = False
    for stream in meta.get("streams", []):
        ctype = stream.get("codec_type")
        if ctype == "video":
            width = int(stream.get("width") or width)
            height = int(stream.get("height") or height)
            rate = str(stream.get("r_frame_rate") or "24/1")
            if "/" in rate:
                num, den = rate.split("/", 1)
                if float(den) > 0:
                    fps = float(num) / float(den)
            elif rate:
                fps = float(rate)
            if fmt_dur <= 0 and stream.get("duration"):
                fmt_dur = float(stream["duration"])
        elif ctype == "audio":
            has_audio = True

    label = _human_clip_label(path)
    return ClipInfo(
        path=path,
        duration=max(0.1, fmt_dur),
        width=width,
        height=height,
        fps=max(1.0, min(120.0, fps)),
        has_audio=has_audio,
        label=label,
        high_energy=bool(_HIGH_ENERGY_STEM_RE.search(path.stem)),
    )


def analyze_clip_moments(clip: ClipInfo) -> ClipInfo:
    """Score visual scene motion (`scdet`) and audio energy to pick the punchiest start offset."""
    scene_times: list[float] = []
    # Fast low-res scene detection pass
    proc = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "info",
            "-i",
            str(clip.path),
            "-vf",
            "scale=320:-1,scdet=t=10",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    scores: list[float] = []
    for line in proc.stderr.splitlines():
        if "lavfi.scd.score:" in line or "scd.score:" in line:
            m_score = re.search(r"score:\s*([0-9.]+)", line)
            m_time = re.search(r"time:\s*([0-9.]+)", line)
            if m_score:
                val = float(m_score.group(1))
                scores.append(val)
                if m_time and val >= 10.0:
                    scene_times.append(float(m_time.group(1)))

    visual_energy = float(np.mean(scores)) if scores else 6.0

    # Audio speech/action RMS envelope to locate dialogue peak cleanly
    best_start = 0.0
    audio_energy = 0.0
    if clip.has_audio and clip.duration > 1.2:
        raw = subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-i",
                str(clip.path),
                "-ac",
                "1",
                "-ar",
                "8000",
                "-f",
                "f32le",
                "pipe:1",
            ],
            capture_output=True,
            check=False,
        ).stdout
        if len(raw) >= 4 * 800:
            samples = np.frombuffer(raw, dtype=np.float32)
            hop = 800  # 0.1s frames
            n_frames = len(samples) // hop
            if n_frames >= 10:
                rms = np.sqrt(np.mean(samples[: n_frames * hop].reshape(n_frames, hop) ** 2, axis=1) + 1e-12)
                audio_energy = float(np.percentile(rms, 85))
                # Find the loudest 2.2s window inside the clip (captures full spoken remarks!)
                win_frames = min(n_frames, 22)
                kernel = np.ones(win_frames, dtype=np.float32) / float(win_frames)
                smooth = np.convolve(rms, kernel, mode="valid")
                if len(smooth) > 0:
                    peak_idx = int(np.argmax(smooth))
                    # Lead in 0.25s before peak so the first spoken word isn't clipped
                    best_start = max(0.0, peak_idx * 0.1 - 0.25)

    clip.scene_times = scene_times
    clip.activity_score = round(visual_energy * 0.1 + audio_energy * 20.0 + (1.5 if clip.high_energy else 0.0), 3)
    clip.best_start = round(min(best_start, max(0.0, clip.duration - 1.5)), 3)
    return clip


# ---------------------------------------------------------------------------
# Musical beat detection (pure numpy on ffmpeg-decoded PCM)
# ---------------------------------------------------------------------------

def detect_audio_beats(audio_path: Path, max_duration: float = 45.0) -> tuple[list[float], float | None]:
    """Detect musical beat timestamps and estimated BPM from a local audio file."""
    proc = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-t",
            f"{max_duration:.2f}",
            "-i",
            str(audio_path),
            "-ac",
            "1",
            "-ar",
            "22050",
            "-f",
            "f32le",
            "pipe:1",
        ],
        capture_output=True,
        check=False,
    )
    raw = proc.stdout
    sr = 22050
    hop = 512  # ~23.2 ms per frame
    if len(raw) < 4 * hop * 8:
        return [], None

    samples = np.frombuffer(raw, dtype=np.float32)
    n_frames = len(samples) // hop
    frames = samples[: n_frames * hop].reshape(n_frames, hop)

    # Low-mid percussive band via Hann-windowed FFT flux (emphasizes kick + snare hits)
    window = np.hanning(hop).astype(np.float32)
    spec = np.abs(np.fft.rfft(frames * window, axis=1))
    # Focus bins roughly 40 Hz .. 4000 Hz
    low_bin = max(1, int(40 * hop / sr))
    high_bin = min(spec.shape[1], int(4000 * hop / sr))
    band = np.log1p(spec[:, low_bin:high_bin] * 10.0)
    flux = np.maximum(0.0, np.diff(band, axis=0)).sum(axis=1)
    if len(flux) < 8:
        return [], None

    # Normalize & pick local peaks above adaptive local mean
    flux = flux / (float(np.max(flux)) + 1e-9)
    win = 16
    pad = np.pad(flux, (win // 2, win // 2), mode="edge")
    local_mean = np.convolve(pad, np.ones(win) / win, mode="valid")[: len(flux)]
    threshold = local_mean + 0.12

    min_gap_frames = int(0.32 * sr / hop)  # cap at ~187 BPM max
    peaks: list[int] = []
    last_idx = -min_gap_frames
    for i in range(1, len(flux) - 1):
        if flux[i] > threshold[i] and flux[i] >= flux[i - 1] and flux[i] >= flux[i + 1]:
            if i - last_idx >= min_gap_frames:
                peaks.append(i)
                last_idx = i

    beat_times = [round((idx + 1) * hop / sr, 3) for idx in peaks]
    bpm: float | None = None
    if len(beat_times) >= 4:
        intervals = np.diff(beat_times)
        plausible = intervals[(intervals >= 0.33) & (intervals <= 0.90)]
        if len(plausible) >= 2:
            median_ibi = float(np.median(plausible))
            bpm = round(60.0 / median_ibi, 1)
            # Normalize octave into dance/synthwave 90..155 BPM range
            while bpm < 88.0:
                bpm *= 2.0
            while bpm > 165.0:
                bpm /= 2.0
            bpm = round(bpm, 1)

    return beat_times, bpm


def plan_cut_timeline(
    clips: list[ClipInfo],
    *,
    target_duration: float,
    beat_times: list[float] | None = None,
    estimated_bpm: float | None = None,
) -> list[CutSegment]:
    """Select the best moments and snap cut points to beats / scene rhythm to hit `target_duration`."""
    if not clips:
        raise ValueError("No video clips provided for reel assembly")

    # Decide how many clips fit cleanly (aim for 1.8s - 3.6s average shot length)
    min_shot = 1.4 if target_duration <= 15.0 else 1.8
    max_clips = max(1, min(len(clips), int(math.floor(target_duration / min_shot))))

    if len(clips) > max_clips:
        # Keep top-scoring clips while preserving their original chronological/narrative order
        ranked_indices = sorted(
            range(len(clips)),
            key=lambda idx: (clips[idx].activity_score, clips[idx].duration),
            reverse=True,
        )[:max_clips]
        selected = [clips[i] for i in sorted(ranked_indices)]
    else:
        selected = list(clips)

    # Weight duration slightly shorter on high-energy action cuts for snappy montage pacing
    weights: list[float] = []
    for clip in selected:
        w = 0.85 if clip.high_energy else 1.05
        weights.append(w)
    weight_sum = sum(weights)

    desired_durs = [target_duration * (w / weight_sum) for w in weights]
    # Clamp each desired duration to what the clip can actually supply
    raw_durs = [max(0.5, min(clip.duration, d)) for clip, d in zip(selected, desired_durs)]

    # If clips are shorter than target_duration, allow clean wrap-around reuse of top moments
    total_avail = sum(raw_durs)
    if total_avail < target_duration - 0.25:
        extra_clips = list(selected)
        idx = 0
        while sum(raw_durs) < target_duration - 0.15 and idx < 24:
            extra = extra_clips[idx % len(extra_clips)]
            rem = target_duration - sum(raw_durs)
            selected.append(extra)
            raw_durs.append(max(0.5, min(extra.duration, rem)))
            idx += 1

    # Rescale proportionally to hit exact target_duration without exceeding any clip's length
    for _ in range(4):
        current_total = sum(raw_durs)
        if abs(current_total - target_duration) < 0.03:
            break
        diff = target_duration - current_total
        if diff > 0:
            headroom = [max(0.0, c.duration - d) for c, d in zip(selected, raw_durs)]
            total_hr = sum(headroom)
            if total_hr <= 0.01:
                break
            raw_durs = [d + diff * (hr / total_hr) for d, hr in zip(raw_durs, headroom)]
        else:
            scale = target_duration / max(0.01, current_total)
            raw_durs = [max(0.4, d * scale) for d in raw_durs]

    # Snap intermediate cut boundaries to nearest musical beat within ±0.32s tolerance
    beats = sorted(beat_times or [])
    if not beats and estimated_bpm and estimated_bpm > 0:
        ibi = 60.0 / estimated_bpm
        t = ibi
        while t < target_duration:
            beats.append(round(t, 3))
            t += ibi

    boundaries = [0.0]
    acc = 0.0
    for i, dur in enumerate(raw_durs[:-1]):
        acc += dur
        snapped = acc
        if beats:
            nearest = min(beats, key=lambda b: abs(b - acc))
            if abs(nearest - acc) <= 0.35:
                prev_b = boundaries[-1]
                next_dur = nearest - prev_b
                if 0.65 <= next_dur <= selected[i].duration:
                    snapped = nearest
        boundaries.append(round(snapped, 3))
    boundaries.append(round(target_duration, 3))

    segments: list[CutSegment] = []
    for i, clip in enumerate(selected):
        t_start = boundaries[i]
        t_end = boundaries[i + 1]
        seg_dur = round(max(0.35, min(clip.duration, t_end - t_start)), 3)
        # Keep best_start inside valid clip range
        max_src_start = max(0.0, clip.duration - seg_dur)
        src_start = round(min(clip.best_start, max_src_start), 3)
        segments.append(
            CutSegment(
                clip_path=clip.path,
                clip_label=clip.label,
                src_start=src_start,
                duration=seg_dur,
                timeline_start=round(t_start, 3),
                timeline_end=round(t_start + seg_dur, 3),
                high_energy=clip.high_energy,
            )
        )

    # Normalize timeline_start/end monotonically
    cursor = 0.0
    for seg in segments:
        seg.timeline_start = round(cursor, 3)
        cursor += seg.duration
        seg.timeline_end = round(cursor, 3)

    return segments


# ---------------------------------------------------------------------------
# Local Whisper word-level transcription & Acuity Clips caption chunking
# ---------------------------------------------------------------------------

_WHISPER_ARTIFACT_RE = re.compile(r"^\[.*\]$|^\(.*\)$|^[♪♫\s.,!?;:\-–—]+$")
_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "in", "is", "it",
    "of", "on", "or", "so", "the", "this", "that", "to", "up", "we", "you", "your",
    "i", "i'm", "it's",
}
_POWER_KEYWORDS = {
    "miami", "neon", "sunset", "best", "perfect", "night", "nights", "beach", "pool",
    "ocean", "drive", "vacation", "trip", "cheers", "never", "leaving", "different",
    "step", "behind", "lost", "go", "ever", "paradise", "summer",
}


def _clean_whisper_token(raw: str) -> str:
    text = raw.strip()
    if not text or _WHISPER_ARTIFACT_RE.match(text):
        return ""
    # Strip leading stray punctuation while preserving trailing ! ? '
    text = re.sub(r"^[\"“”‘’.,;:()\[\]]+", "", text)
    text = re.sub(r"[\"“”()\[\]]+$", "", text)
    return text.strip()


def transcribe_word_timestamps(
    wav_path: Path,
    *,
    language: str | None = None,
    whisper_bin: str | None = None,
    whisper_model: Path | None = None,
) -> list[WordTimestamp]:
    """Run local `whisper-cli` and parse word-level millisecond timestamps."""
    w_bin = whisper_bin or find_whisper_binary()
    w_model = whisper_model or find_whisper_model()
    if not w_bin or not w_model or not wav_path.is_file():
        return []

    out_prefix = wav_path.with_suffix("")
    cmd = [
        w_bin,
        "-m",
        str(w_model),
        "-f",
        str(wav_path),
        "-ojf",
        "-ml",
        "1",
        "-sow",
        "-of",
        str(out_prefix),
        "-np",
    ]
    if language:
        cmd.extend(["-l", "en"])

    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    json_file = Path(f"{out_prefix}.json")
    if proc.returncode != 0 or not json_file.is_file():
        return []

    data = json.loads(json_file.read_text(encoding="utf-8"))
    words: list[WordTimestamp] = []
    for seg in data.get("transcription", []):
        raw_text = str(seg.get("text") or "")
        offsets = seg.get("offsets") or {}
        t_from = float(offsets.get("from", 0)) / 1000.0
        t_to = float(offsets.get("to", t_from * 1000.0)) / 1000.0
        tokens = seg.get("tokens") or []
        probs = [float(tok.get("p", 1.0)) for tok in tokens if isinstance(tok, dict) and "p" in tok]
        conf = float(np.mean(probs)) if probs else 1.0

        # Split multi-word segments gracefully if Whisper emitted more than one word
        parts = [_clean_whisper_token(p) for p in raw_text.split()]
        parts = [p for p in parts if p]
        if not parts:
            continue
        span = max(0.14 * len(parts), t_to - t_from)
        per = span / len(parts)
        for idx, part in enumerate(parts):
            ws = round(t_from + idx * per, 3)
            we = round(max(ws + 0.12, t_from + (idx + 1) * per), 3)
            words.append(WordTimestamp(text=part, start=ws, end=we, confidence=round(conf, 3)))

    # Enforce monotonic non-overlapping timestamps
    for i in range(1, len(words)):
        if words[i].start < words[i - 1].end:
            words[i - 1].end = round(max(words[i - 1].start + 0.08, words[i].start), 3)
            if words[i].start < words[i - 1].end:
                words[i].start = words[i - 1].end
        if words[i].end <= words[i].start + 0.08:
            words[i].end = round(words[i].start + 0.14, 3)

    return words


def build_scene_fallback_words(segments: list[CutSegment], *, title: str = "Miami Trip") -> list[WordTimestamp]:
    """Generate rhythmic word-level captions from cut labels when source clips are silent."""
    words: list[WordTimestamp] = []
    for idx, seg in enumerate(segments):
        phrase = f"{title}!" if idx == 0 and seg.clip_label.lower() in {"clip", "clip 0", "clip 1"} else seg.clip_label
        tokens = [t for t in re.split(r"\s+", phrase.strip()) if t][:4]
        if not tokens:
            tokens = ["MIAMI", "VIBES"]
        usable = max(0.6, seg.duration - 0.35)
        start = seg.timeline_start + 0.15
        per = usable / len(tokens)
        for j, tok in enumerate(tokens):
            ws = round(start + j * per, 3)
            we = round(min(seg.timeline_end - 0.05, ws + max(0.18, per * 0.94)), 3)
            words.append(WordTimestamp(text=tok, start=ws, end=we, confidence=1.0))
    return words


def group_words_into_chunks(
    words: list[WordTimestamp],
    *,
    max_words_per_chunk: int = 3,
    max_chars_per_chunk: int = 20,
    max_gap_sec: float = 0.65,
    cut_boundaries: list[float] | None = None,
) -> list[CaptionChunk]:
    """Group word timestamps into snappy Acuity-style 2-4 word chunks and tag keywords.

    When `cut_boundaries` are supplied, chunks flush cleanly across scene cuts so a sentence
    from one clip never bleeds visually into the next shot.
    """
    if not words:
        return []

    cuts = sorted(cut_boundaries or [])

    def crosses_cut(t1: float, t2: float) -> bool:
        for b in cuts:
            if t1 - 0.08 < b < t2 + 0.08:
                return True
        return False

    chunks: list[CaptionChunk] = []
    buf: list[WordTimestamp] = []

    def flush() -> None:
        if not buf:
            return
        # Tag at least one high-impact keyword per chunk for vibrant highlight color
        tagged_any = False
        for w in buf:
            norm = re.sub(r"[^a-zA-Z]", "", w.text).lower()
            if norm in _POWER_KEYWORDS or w.text.endswith(("!", "?")):
                w.keyword = True
                tagged_any = True
        if not tagged_any:
            candidates = [
                w for w in buf if re.sub(r"[^a-zA-Z]", "", w.text).lower() not in _STOPWORDS
            ] or buf
            best = max(candidates, key=lambda w: len(w.text))
            best.keyword = True

        chunks.append(CaptionChunk(start=buf[0].start, end=buf[-1].end, words=list(buf)))
        buf.clear()

    for w in words:
        if buf:
            gap = w.start - buf[-1].end
            cur_chars = sum(len(x.text) for x in buf) + len(buf) + len(w.text)
            prev_ends_sentence = buf[-1].text.endswith((".", "!", "?"))
            if (
                len(buf) >= max_words_per_chunk
                or cur_chars > max_chars_per_chunk
                or gap > max_gap_sec
                or prev_ends_sentence
                or crosses_cut(buf[-1].end, w.start)
            ):
                flush()
        buf.append(w)
    flush()
    return chunks


def format_srt_timestamp(seconds: float) -> str:
    ms_total = max(0, int(round(seconds * 1000.0)))
    hrs, rem = divmod(ms_total, 3_600_000)
    mins, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hrs:02d}:{mins:02d}:{secs:02d},{ms:03d}"


def write_srt(chunks: list[CaptionChunk], path: Path) -> None:
    lines: list[str] = []
    for idx, ch in enumerate(chunks, start=1):
        lines.append(str(idx))
        lines.append(f"{format_srt_timestamp(ch.start)} --> {format_srt_timestamp(ch.end)}")
        lines.append(" ".join(w.text for w in ch.words))
        lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


# ---------------------------------------------------------------------------
# Animated caption overlay rendering (CoreGraphics Swift helper + fallback)
# ---------------------------------------------------------------------------

def _write_minimal_rgba_png(path: Path, width: int, height: int, rgba_pixel: tuple[int, int, int, int] = (0, 0, 0, 0)) -> None:
    """Zero-dependency pure-Python PNG writer (used only if Swift CoreGraphics helper is absent)."""
    r, g, b, a = rgba_pixel
    row = bytes([0]) + bytes([r, g, b, a]) * width
    raw = row * height
    compressed = zlib.compress(raw, level=6)

    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack("!I", len(data)) + tag + data + struct.pack("!I", crc)

    ihdr = struct.pack("!IIBBBBB", width, height, 8, 6, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", compressed) + chunk(b"IEND", b"")
    path.write_bytes(png)


def build_caption_overlay_track(
    chunks: list[CaptionChunk],
    *,
    total_duration: float,
    video_width: int,
    video_height: int,
    work_dir: Path,
    aspect_tag: str,
) -> tuple[Path, int]:
    """Render animated word-by-word caption PNG frames & return `(concat_list_path, overlay_y)`."""
    is_vertical = video_height > video_width
    band_w = video_width
    band_h = 340 if is_vertical else 260
    font_size = 86.0 if is_vertical else 82.0
    safe_margin_x = round(video_width * (0.10 if is_vertical else 0.11), 1)
    # Safe zones:
    # 9:16 (1080x1920): sits at y=1220..1560 (clears bottom 360px TikTok/IG chrome + top 280px)
    # 16:9 (1920x1080): sits at y=750..1010 (clean lower-third above bottom 70px margin)
    overlay_y = 1220 if is_vertical else 750

    frames_dir = work_dir / f"caption_frames_{aspect_tag}"
    frames_dir.mkdir(parents=True, exist_ok=True)

    frames_spec: list[dict[str, Any]] = [{"file": "blank.png", "scale": 1.0, "words": []}]
    timeline_entries: list[tuple[str, float]] = []

    cursor = 0.0
    frame_idx = 0

    for chunk in chunks:
        for w_idx, word in enumerate(chunk.words):
            w_start = max(cursor, word.start)
            w_end = min(total_duration, max(w_start + 0.08, word.end))
            if w_start > cursor + 0.01:
                timeline_entries.append(("blank.png", round(w_start - cursor, 4)))
                cursor = w_start

            dur = max(0.06, w_end - cursor)
            word_payload = [
                {"text": cw.text, "active": (ci == w_idx), "keyword": cw.keyword}
                for ci, cw in enumerate(chunk.words)
            ]

            # 3-phase spring pop animation on active word (0.93 -> 1.12 -> 1.04)
            if dur >= 0.14:
                phases = [(0.033, 0.93), (0.042, 1.12), (dur - 0.075, 1.04)]
            elif dur >= 0.08:
                phases = [(0.033, 1.11), (dur - 0.033, 1.04)]
            else:
                phases = [(dur, 1.06)]

            for p_dur, scale in phases:
                if p_dur <= 0.004:
                    continue
                frame_idx += 1
                fname = f"f_{frame_idx:04d}.png"
                frames_spec.append({"file": fname, "scale": scale, "words": word_payload})
                timeline_entries.append((fname, round(p_dur, 4)))
            cursor = w_end

    if cursor < total_duration:
        timeline_entries.append(("blank.png", round(max(0.04, total_duration - cursor), 4)))
    if not timeline_entries:
        timeline_entries.append(("blank.png", round(max(0.1, total_duration), 4)))

    spec_payload = {
        "width": band_w,
        "height": band_h,
        "font_size": font_size,
        "safe_margin_x": safe_margin_x,
        "highlight_hex": "#FFE600",
        "accent_hex": "#00F0FF",
        "pill_hex": "#0B0C16CC",
        "out_dir": str(frames_dir),
        "frames": frames_spec,
    }

    caption_bin = ensure_caption_binary()
    rendered_native = False
    if caption_bin is not None:
        spec_file = work_dir / f"caption_spec_{aspect_tag}.json"
        spec_file.write_text(json.dumps(spec_payload), encoding="utf-8")
        proc = subprocess.run(
            [str(caption_bin), "--spec", str(spec_file)],
            capture_output=True,
            text=True,
            check=False,
        )
        rendered_native = proc.returncode == 0 and (frames_dir / "blank.png").is_file()

    if not rendered_native:
        # Fallback transparent PNGs so pipeline completes even without swiftc
        _write_minimal_rgba_png(frames_dir / "blank.png", band_w, band_h, (0, 0, 0, 0))
        for item in frames_spec[1:]:
            _write_minimal_rgba_png(frames_dir / item["file"], band_w, band_h, (0, 0, 0, 0))

    concat_path = work_dir / f"captions_{aspect_tag}.ffconcat"
    lines = ["ffconcat version 1.0"]
    for fname, dur in timeline_entries:
        fpath = (frames_dir / fname).resolve()
        lines.append(f"file '{fpath}'")
        lines.append(f"duration {dur:.4f}")
    # Repeat final image per ffmpeg concat demuxer spec
    last_fpath = (frames_dir / timeline_entries[-1][0]).resolve()
    lines.append(f"file '{last_fpath}'")
    concat_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return concat_path, overlay_y


# ---------------------------------------------------------------------------
# FFmpeg timeline assembly, dual-aspect export, GIF preview & QuickTime launch
# ---------------------------------------------------------------------------

def _run_ffmpeg(args: list[str]) -> None:
    proc = subprocess.run(["ffmpeg", "-y", "-v", "error", *args], capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg failed ({proc.returncode}): {proc.stderr.strip()[:500]}")


def assemble_master_timeline(
    segments: list[CutSegment],
    *,
    work_dir: Path,
    fps: int = 30,
) -> tuple[Path, Path, float]:
    """Cut each segment cleanly and assemble a normalized 1920x1080 master video + speech WAV."""
    seg_dir = work_dir / "segments"
    seg_dir.mkdir(parents=True, exist_ok=True)
    seg_files: list[Path] = []

    for idx, seg in enumerate(segments):
        out_seg = seg_dir / f"seg_{idx:03d}.mp4"
        clip_info = probe_clip(seg.clip_path)
        vf = (
            f"fps={fps},"
            "scale=1920:1080:force_original_aspect_ratio=increase,"
            "crop=1920:1080,"
            "eq=contrast=1.05:saturation=1.14:brightness=0.01,"
            "setsar=1"
        )
        if clip_info.has_audio:
            _run_ffmpeg([
                "-ss", f"{seg.src_start:.3f}",
                "-t", f"{seg.duration:.3f}",
                "-i", str(seg.clip_path),
                "-vf", vf,
                "-af", f"aresample=48000,aformat=channel_layouts=stereo,afade=t=in:d=0.04,afade=t=out:st={max(0.0, seg.duration - 0.05):.3f}:d=0.05",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
                "-shortest",
                str(out_seg),
            ])
        else:
            _run_ffmpeg([
                "-ss", f"{seg.src_start:.3f}",
                "-t", f"{seg.duration:.3f}",
                "-i", str(seg.clip_path),
                "-f", "lavfi", "-t", f"{seg.duration:.3f}", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",
                "-map", "0:v:0", "-map", "1:a:0",
                "-vf", vf,
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
                "-shortest",
                str(out_seg),
            ])
        seg_files.append(out_seg)

    concat_list = work_dir / "master_concat.txt"
    concat_list.write_text(
        "\n".join(f"file '{p.resolve()}'" for p in seg_files) + "\n",
        encoding="utf-8",
    )
    master_mp4 = work_dir / "master_16x9.mp4"
    _run_ffmpeg([
        "-f", "concat", "-safe", "0", "-i", str(concat_list),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
        "-movflags", "+faststart",
        str(master_mp4),
    ])

    speech_wav = work_dir / "master_speech_16k.wav"
    _run_ffmpeg([
        "-i", str(master_mp4),
        "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le",
        str(speech_wav),
    ])

    actual_dur = probe_clip(master_mp4).duration
    return master_mp4, speech_wav, round(actual_dur, 3)


def export_aspect_reel(
    master_mp4: Path,
    *,
    output_mp4: Path,
    aspect: str,
    total_duration: float,
    chunks: list[CaptionChunk],
    captions_enabled: bool,
    music_path: Path | None,
    has_speech: bool,
    music_volume: float | None,
    work_dir: Path,
) -> Path:
    """Export a single aspect ratio (`9:16` or `16:9`) with animated captions & optional music bed."""
    if aspect == "9:16":
        out_w, out_h = 1080, 1920
        base_vf = "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1"
        tag = "9x16"
    else:
        out_w, out_h = 1920, 1080
        base_vf = "scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,setsar=1"
        tag = "16x9"

    inputs: list[str] = ["-i", str(master_mp4)]
    filter_parts: list[str] = [f"[0:v]{base_vf}[vbase]"]
    v_label = "[vbase]"

    next_input_idx = 1
    if captions_enabled and chunks:
        concat_captions, overlay_y = build_caption_overlay_track(
            chunks,
            total_duration=total_duration,
            video_width=out_w,
            video_height=out_h,
            work_dir=work_dir,
            aspect_tag=tag,
        )
        inputs.extend(["-f", "concat", "-safe", "0", "-i", str(concat_captions)])
        cap_idx = next_input_idx
        next_input_idx += 1
        filter_parts.append(f"{v_label}[{cap_idx}:v]overlay=0:{overlay_y}:eof_action=pass[vcap]")
        v_label = "[vcap]"

    # Subtle fade-in / fade-out polish on video
    fade_out_start = max(0.2, total_duration - 0.45)
    filter_parts.append(f"{v_label}fade=t=in:st=0:d=0.25,fade=t=out:st={fade_out_start:.3f}:d=0.45[vout]")

    # Audio mixing: real clip audio + optional licensed local music bed (strictly NO AI audio)
    a_fade_out = max(0.3, total_duration - 1.1)
    if music_path and music_path.is_file():
        # Skip quiet intro of a full song slightly (start at 8s if song is > 60s)
        music_dur = probe_clip(music_path).duration
        music_offset = 12.0 if music_dur > total_duration + 25.0 else 0.0
        inputs.extend(["-ss", f"{music_offset:.2f}", "-t", f"{total_duration:.3f}", "-i", str(music_path)])
        m_idx = next_input_idx
        next_input_idx += 1
        m_vol = music_volume if music_volume is not None else (0.28 if has_speech else 0.62)
        clip_vol = 1.05 if has_speech else 0.55
        filter_parts.append(
            f"[0:a]aresample=48000,aformat=channel_layouts=stereo,volume={clip_vol:.2f}[aclip];"
            f"[{m_idx}:a]aresample=48000,aformat=channel_layouts=stereo,"
            f"afade=t=in:st=0:d=0.5,afade=t=out:st={a_fade_out:.3f}:d=1.1,volume={m_vol:.2f}[amusic];"
            "[aclip][amusic]amix=inputs=2:duration=first:dropout_transition=2:normalize=0,"
            "alimiter=limit=0.95[aout]"
        )
    else:
        filter_parts.append(
            f"[0:a]aresample=48000,aformat=channel_layouts=stereo,"
            f"afade=t=in:st=0:d=0.15,afade=t=out:st={a_fade_out:.3f}:d=0.6[aout]"
        )

    output_mp4.parent.mkdir(parents=True, exist_ok=True)
    _run_ffmpeg([
        *inputs,
        "-filter_complex", ";".join(filter_parts),
        "-map", "[vout]",
        "-map", "[aout]",
        "-t", f"{total_duration:.3f}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
        "-movflags", "+faststart",
        str(output_mp4),
    ])
    return output_mp4


def render_preview_gif(
    video_path: Path,
    gif_path: Path,
    *,
    width: int = 360,
    fps: int = 12,
    max_duration: float | None = None,
) -> Path:
    """Create a crisp palette-optimized preview GIF suitable for PR/docs showcase."""
    gif_path.parent.mkdir(parents=True, exist_ok=True)
    time_args = ["-t", f"{max_duration:.2f}"] if max_duration else []
    vf = (
        f"fps={fps},scale={width}:-1:flags=lanczos,"
        "split[s0][s1];[s0]palettegen=max_colors=128:stats_mode=diff[p];"
        "[s1][p]paletteuse=dither=bayer:bayer_scale=3"
    )
    _run_ffmpeg([*time_args, "-i", str(video_path), "-vf", vf, str(gif_path)])
    return gif_path


def open_reel_in_quicktime_and_finder(primary_video: Path) -> tuple[bool, bool]:
    """Open the finished reel in QuickTime Player and reveal it in Finder on macOS."""
    if sys.platform != "darwin" or not primary_video.is_file():
        return False, False
    qt = subprocess.run(["open", "-a", "QuickTime Player", str(primary_video)], check=False)
    finder = subprocess.run(["open", "-R", str(primary_video)], check=False)
    return qt.returncode == 0, finder.returncode == 0


# ---------------------------------------------------------------------------
# Main async orchestrator
# ---------------------------------------------------------------------------

async def _emit_progress(cb: ProgressCallback | None, progress: float, stage: str, detail: str) -> None:
    if cb is None:
        return
    res = cb(max(0.0, min(1.0, float(progress))), stage, detail)
    if inspect.isawaitable(res):
        await res


def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", (text or "reel").lower()).strip("_")
    return slug or "reel"


async def run_make_reel(
    req: ReelRequest,
    *,
    progress_cb: ProgressCallback | None = None,
) -> ReelResult:
    """Execute the complete offline `make_reel` skill pipeline."""
    t0 = time.perf_counter()

    await _emit_progress(progress_cb, 0.05, "Finding clips", "Scanning footage folder")
    src_dir = discover_footage_dir(req.source_dir, topic_hint=req.title)
    if src_dir is None:
        raise FileNotFoundError(
            "No video clips found. Set BIP_REEL_FOOTAGE_DIR or place clips in Google Drive / iCloud 'BIP-Miami-Trip'."
        )

    clip_paths = list_video_clips(src_dir)
    if not clip_paths:
        raise FileNotFoundError(f"No video files found in {src_dir}")

    # Probe & analyze best visual/audio moments
    await _emit_progress(progress_cb, 0.14, "Analyzing clips", f"Scoring {len(clip_paths)} clips")
    clips: list[ClipInfo] = []
    for idx, cp in enumerate(clip_paths):
        info = await asyncio.to_thread(probe_clip, cp)
        info = await asyncio.to_thread(analyze_clip_moments, info)
        clips.append(info)
        frac = 0.14 + 0.14 * ((idx + 1) / len(clip_paths))
        await _emit_progress(progress_cb, frac, "Analyzing clips", f"Scored {idx + 1}/{len(clip_paths)}: {info.label}")

    # Optional real local music bed & beat detection (no AI audio)
    music_file = discover_local_music(req.music_path, src_dir)
    beat_times: list[float] = []
    bpm: float | None = None
    if music_file is not None:
        await _emit_progress(progress_cb, 0.32, "Finding beats", f"Detecting beats in {music_file.name}")
        beat_times, bpm = await asyncio.to_thread(detect_audio_beats, music_file, req.target_duration + 20.0)
    else:
        await _emit_progress(progress_cb, 0.32, "Planning cuts", "Building scene-change rhythm")

    segments = plan_cut_timeline(
        clips,
        target_duration=req.target_duration,
        beat_times=beat_times,
        estimated_bpm=bpm,
    )

    slug = _slugify(req.title)
    if req.output_dir:
        out_dir = Path(req.output_dir).expanduser().resolve()
    else:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        out_dir = (Path.home() / "Movies" / "BIP Reels" / f"{stamp}_{slug}").resolve()

    if req.dry_run:
        elapsed = round(time.perf_counter() - t0, 2)
        await _emit_progress(progress_cb, 1.0, "Plan ready", f"Planned {len(segments)} cuts ({req.target_duration:.0f}s)")
        return ReelResult(
            ok=True,
            source_dir=str(src_dir),
            output_dir=str(out_dir),
            target_duration=req.target_duration,
            actual_duration=round(sum(s.duration for s in segments), 3),
            clips_found=len(clips),
            clips_used=len(segments),
            cuts=[
                {
                    "clip": s.clip_path.name,
                    "label": s.clip_label,
                    "src_start": s.src_start,
                    "duration": s.duration,
                    "timeline_start": s.timeline_start,
                    "timeline_end": s.timeline_end,
                    "high_energy": s.high_energy,
                }
                for s in segments
            ],
            beats_detected=len(beat_times),
            estimated_bpm=bpm,
            music_used=str(music_file) if music_file else None,
            captions_enabled=req.captions,
            caption_source="dry_run",
            words_count=0,
            chunks_count=0,
            outputs={},
            srt_path=None,
            captions_json_path=None,
            gif_path=None,
            opened_in_quicktime=False,
            revealed_in_finder=False,
            elapsed_sec=elapsed,
            speech=f"Dry run ready: {len(segments)} cuts planned for a {int(round(req.target_duration))}-second {req.title} reel.",
            dry_run=True,
        )

    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="bip_reel_") as tmp:
        work_dir = Path(tmp)

        await _emit_progress(progress_cb, 0.45, "Cutting on beat", f"Stitching {len(segments)} clips with ffmpeg")
        master_mp4, speech_wav, actual_duration = await asyncio.to_thread(
            assemble_master_timeline,
            segments,
            work_dir=work_dir,
        )

        # Word-level captions via local Whisper
        words: list[WordTimestamp] = []
        caption_source = "disabled"
        has_speech = False
        if req.captions:
            await _emit_progress(progress_cb, 0.64, "Whisper captions", "Extracting word timestamps locally")
            if req.use_whisper:
                words = await asyncio.to_thread(
                    transcribe_word_timestamps,
                    speech_wav,
                    language=req.language,
                )
            if words:
                caption_source = "whisper_local"
                has_speech = True
            else:
                words = build_scene_fallback_words(segments, title=req.title)
                caption_source = "scene_beats_fallback"

        cut_boundaries = [s.timeline_end for s in segments[:-1]]
        chunks = group_words_into_chunks(words, cut_boundaries=cut_boundaries) if req.captions else []
        srt_path: Path | None = None
        captions_json_path: Path | None = None
        if req.captions and chunks:
            srt_path = out_dir / f"{slug}_captions.srt"
            write_srt(chunks, srt_path)
            captions_json_path = out_dir / f"{slug}_captions.json"
            captions_json_path.write_text(
                json.dumps(
                    {
                        "source": caption_source,
                        "words": [asdict(w) for w in words],
                        "chunks": [
                            {
                                "start": c.start,
                                "end": c.end,
                                "text": " ".join(w.text for w in c.words),
                                "words": [asdict(w) for w in c.words],
                            }
                            for c in chunks
                        ],
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )

        outputs: dict[str, str] = {}
        aspects = req.aspects or ("9:16", "16:9")
        for idx, aspect in enumerate(aspects):
            tag = "9x16" if aspect == "9:16" else "16x9"
            out_file = out_dir / f"{slug}_reel_{tag}.mp4"
            prog = 0.76 + 0.18 * (idx / max(1, len(aspects)))
            await _emit_progress(progress_cb, prog, f"Exporting {aspect}", f"Rendering {aspect} with animated captions")
            await asyncio.to_thread(
                export_aspect_reel,
                master_mp4,
                output_mp4=out_file,
                aspect=aspect,
                total_duration=actual_duration,
                chunks=chunks,
                captions_enabled=req.captions,
                music_path=music_file,
                has_speech=has_speech,
                music_volume=req.music_volume,
                work_dir=work_dir,
            )
            outputs[aspect] = str(out_file)

        gif_path: Path | None = None
        if req.generate_gif:
            primary_for_gif = Path(outputs.get("9:16") or next(iter(outputs.values())))
            gif_path = out_dir / f"{slug}_preview.gif"
            await _emit_progress(progress_cb, 0.95, "Rendering GIF", "Generating preview GIF")
            await asyncio.to_thread(render_preview_gif, primary_for_gif, gif_path)

    primary_out = Path(outputs.get("9:16") or next(iter(outputs.values())))
    opened_qt, revealed_finder = (False, False)
    if req.open_result:
        await _emit_progress(progress_cb, 0.98, "Opening reel", "Launching QuickTime & Finder")
        opened_qt, revealed_finder = await asyncio.to_thread(open_reel_in_quicktime_and_finder, primary_out)

    elapsed = round(time.perf_counter() - t0, 2)
    await _emit_progress(progress_cb, 1.0, "Reel ready", f"Exported {', '.join(outputs.keys())}")

    ratios_label = " and ".join(outputs.keys())
    cap_phrase = f" with {len(words)} animated caption words" if req.captions and words else ""
    speech = (
        f"Your {int(round(actual_duration))}-second {req.title} reel is ready{cap_phrase}, "
        f"exported in {ratios_label}."
    )
    if opened_qt:
        speech += " Opened in QuickTime."

    return ReelResult(
        ok=True,
        source_dir=str(src_dir),
        output_dir=str(out_dir),
        target_duration=req.target_duration,
        actual_duration=actual_duration,
        clips_found=len(clips),
        clips_used=len(segments),
        cuts=[
            {
                "clip": s.clip_path.name,
                "label": s.clip_label,
                "src_start": s.src_start,
                "duration": s.duration,
                "timeline_start": s.timeline_start,
                "timeline_end": s.timeline_end,
                "high_energy": s.high_energy,
            }
            for s in segments
        ],
        beats_detected=len(beat_times),
        estimated_bpm=bpm,
        music_used=str(music_file) if music_file else None,
        captions_enabled=req.captions,
        caption_source=caption_source,
        words_count=len(words),
        chunks_count=len(chunks),
        outputs=outputs,
        srt_path=str(srt_path) if srt_path else None,
        captions_json_path=str(captions_json_path) if captions_json_path else None,
        gif_path=str(gif_path) if gif_path else None,
        opened_in_quicktime=opened_qt,
        revealed_in_finder=revealed_finder,
        elapsed_sec=elapsed,
        speech=speech,
        dry_run=False,
    )
