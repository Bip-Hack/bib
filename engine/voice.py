"""Gradium Hybrid Voice Daemon (Offline Phonon `ptts` + Online Gradium Realtime WS API).

- Offline mode (default in Airplane Mode): preloads local Gradium Phonon (`ptts`,
  `gradium/phonon-31m-en`, Apache 2.0) in-process so warm synthesis runs locally
  with zero internet and plays via macOS `afplay` or returns WAV bytes.
- Streaming sentence pipeline: as local LLM tokens stream in, `SentenceChunker`
  extracts the first sentence/clause and `StreamingSpeechSession` synthesizes
  and starts Phonon playback immediately while queuing subsequent sentences
  behind it (with instant barge-in cancellation via `stop_playback()`).
- Online mode (Gradium Side Challenge): connects over WebSocket to Gradium Realtime
  Voice API (`wss://api.gradium.ai/api/speech/tts` and `.../asr`) using
  `GRADIUM_API_KEY`, falling back automatically to offline Phonon whenever offline,
  unconfigured, or unreachable.
"""

from __future__ import annotations

import asyncio
import base64
import io
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import wave
from pathlib import Path
from typing import Any, Callable, Literal

import numpy as np

try:
    import ptts  # type: ignore[import-not-found]
except Exception:
    ptts = None

try:
    import websockets
except Exception:
    websockets = None  # type: ignore[assignment]

try:
    from .speech_text import normalize_for_speech
except ImportError:
    from speech_text import normalize_for_speech

VoiceMode = Literal["auto", "offline_phonon", "online_gradium"]
PlaybackOutcome = Literal["played", "cancelled", "failed"]


def _windows_voice() -> Any:
    """Windows backends (SAPI voice, winsound, faster-whisper), imported only on win32."""
    try:
        from . import voice_windows
    except ImportError:
        import voice_windows  # type: ignore[no-redef]
    return voice_windows

GRADIUM_TTS_WS_URL = os.environ.get("GRADIUM_TTS_WS_URL", "wss://api.gradium.ai/api/speech/tts")
GRADIUM_ASR_WS_URL = os.environ.get("GRADIUM_ASR_WS_URL", "wss://api.gradium.ai/api/speech/asr")
DEFAULT_GRADIUM_VOICE_ID = os.environ.get("GRADIUM_VOICE_ID", "YTpq7expH9539ERJ")
DEFAULT_GRADIUM_MODEL = os.environ.get("GRADIUM_TTS_MODEL", "default")
DEFAULT_PHONON_MODEL = "gradium/phonon-31m-en"
DEFAULT_SAMPLE_RATE = 24000
# Gradium TTS `pcm` output is 48 kHz 16-bit mono; `ready.sample_rate` confirms it per session.
GRADIUM_TTS_SAMPLE_RATE = 48000
# Raw 16-bit mono PCM rates Gradium ASR accepts (`pcm` = 24 kHz, others as `pcm_<rate>`).
GRADIUM_ASR_PCM_RATES = (8000, 16000, 22050, 24000, 44100, 48000)
MIN_AFPLAY_TIMEOUT_SEC = 120.0
AFPLAY_TIMEOUT_MARGIN_SEC = 30.0

_COMMON_ABBREVIATIONS = {
    "mr.",
    "mrs.",
    "ms.",
    "dr.",
    "prof.",
    "sr.",
    "jr.",
    "st.",
    "vs.",
    "etc.",
    "e.g.",
    "i.e.",
    "u.s.",
    "u.k.",
    "fig.",
    "no.",
    "approx.",
}


def _float32_pcm_to_wav_bytes(waveform: Any, sample_rate: int = DEFAULT_SAMPLE_RATE) -> bytes:
    """Convert a 1-D float32 waveform in [-1.0, 1.0] to mono 16-bit PCM WAV bytes."""
    arr = np.asarray(waveform, dtype=np.float32).reshape(-1)
    if arr.size == 0:
        pcm16 = np.zeros(0, dtype=np.int16)
    else:
        clipped = np.clip(arr, -1.0, 1.0)
        pcm16 = (clipped * 32767.0).astype("<i2")

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(int(sample_rate))
        wf.writeframes(pcm16.tobytes())
    return buf.getvalue()


def _pcm16_to_wav_bytes(pcm_bytes: bytes, sample_rate: int = DEFAULT_SAMPLE_RATE) -> bytes:
    """Wrap raw 16-bit mono PCM bytes in a WAV container."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(int(sample_rate))
        wf.writeframes(pcm_bytes)
    return buf.getvalue()


def _is_wav_bytes(data: bytes) -> bool:
    return len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WAVE"


def _rewrap_streamed_wav(data: bytes) -> bytes:
    """A streamed WAV with correct RIFF/data sizes; returned unchanged if the header is unreadable."""
    pos, fmt = 12, None
    while pos + 8 <= len(data):
        chunk_id, size = data[pos:pos + 4], int.from_bytes(data[pos + 4:pos + 8], "little")
        if chunk_id == b"data":
            if fmt is None:
                return data
            rate, channels, width = fmt
            buf = io.BytesIO()
            with wave.open(buf, "wb") as wf:
                wf.setnchannels(channels)
                wf.setsampwidth(width)
                wf.setframerate(rate)
                wf.writeframes(data[pos + 8:])
            return buf.getvalue()
        if chunk_id == b"fmt ":
            body = data[pos + 8:pos + 8 + size]
            fmt = (int.from_bytes(body[4:8], "little"), int.from_bytes(body[2:4], "little"),
                   int.from_bytes(body[14:16], "little") // 8)
        pos += 8 + size + (size & 1)
    return data


def _wav_duration_seconds(wav_bytes: bytes) -> float:
    """Return audio duration in seconds from WAV headers, falling back to PCM size estimate."""
    if not wav_bytes:
        return 0.0
    try:
        with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
            rate = wf.getframerate()
            frames = wf.getnframes()
            if rate > 0 and frames >= 0:
                return frames / float(rate)
    except Exception:
        pass
    # Fallback estimate for mono 16-bit PCM at DEFAULT_SAMPLE_RATE.
    pcm_len = max(0, len(wav_bytes) - 44)
    return pcm_len / float(DEFAULT_SAMPLE_RATE * 2)


def _compute_playback_timeout(wav_bytes: bytes) -> float:
    """Compute a generous afplay timeout so long utterances are never cut off at 20s."""
    duration = _wav_duration_seconds(wav_bytes)
    return max(MIN_AFPLAY_TIMEOUT_SEC, duration + AFPLAY_TIMEOUT_MARGIN_SEC)


def _parse_bool_env(name: str, default: bool) -> bool:
    """Parse boolean environment variable with explicit truthy/falsy values."""
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    val = raw.strip().lower()
    if val in ("0", "false", "no", "off", "disabled"):
        return False
    if val in ("1", "true", "yes", "on", "enabled"):
        return True
    return default


def _phonon_cache_present() -> bool:
    """Check whether gradium/phonon-31m-en weights are already cached locally."""
    hf_hub = Path(os.environ.get("HF_HUB_CACHE", str(Path.home() / ".cache" / "huggingface" / "hub")))
    if not hf_hub.is_dir():
        return False
    return any("phonon" in entry.name.lower() for entry in hf_hub.iterdir())


def _clean_display_text(text: str) -> str:
    """Strip light markdown so streamed sentences read cleanly in the UI."""
    cleaned = re.sub(r"`([^`]+)`", r"\1", text or "")
    cleaned = re.sub(r"\*\*([^*]+)\*\*", r"\1", cleaned)
    cleaned = re.sub(r"\*([^*]+)\*", r"\1", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _clean_text_for_tts(text: str) -> str:
    """Spoken form of `text`: numbers, units, shortcuts, URLs and paths in words (see speech_text)."""
    return normalize_for_speech(text or "")


_CLAUSE_BREAK_RE = re.compile(r"[,;:—–](?=\s)")
_RUN_ON_BREAK_RE = re.compile(r"\s(?=(?:and|but|so|because|which|then|while|or)\s)", re.IGNORECASE)


def _word_count(text: str) -> int:
    return len(text.split())


class SentenceChunker:
    """Incremental sentence/clause chunker for ultra-low-latency streaming TTS.

    - First chunk: goes out at the first sentence end (`.`, `!`, `?`, newline), or at
      the first clause break (`,` `;` `:` `—`) once it holds a few words, or before a
      conjunction when a run-on first sentence has no punctuation yet. Phonon starts
      speaking while the LLM is still generating. Every boundary needs the next
      character to be whitespace, so a word or number ("1,000", "3.5") is never cut.
    - Later chunks: whole sentences. A sentence shorter than `min_sentence_words` is
      held and merged into the next one, and a short tail at flush joins the held
      sentence, so the voice never gets a one- or two-word fragment on its own.
    """

    def __init__(
        self,
        *,
        first_clause_min_chars: int = 16,
        first_clause_min_words: int = 3,
        first_run_on_words: int = 10,
        min_sentence_words: int = 3,
    ) -> None:
        self._buf: str = ""
        self._pending: str = ""
        self._emitted_count: int = 0
        self._first_clause_min_chars = first_clause_min_chars
        self._first_clause_min_words = first_clause_min_words
        self._first_run_on_words = first_run_on_words
        self._min_sentence_words = min_sentence_words

    @property
    def emitted_count(self) -> int:
        return self._emitted_count

    def feed(self, delta: str) -> list[str]:
        if not delta:
            return []
        self._buf += delta
        emitted: list[str] = []

        while True:
            split_idx = self._find_split_index()
            if split_idx is None:
                break
            chunk = _clean_display_text(self._buf[:split_idx])
            self._buf = self._buf[split_idx:].lstrip()
            if chunk and (ready := self._accept(chunk)):
                emitted.append(ready)

        return emitted

    def flush(self) -> list[str]:
        tail = _clean_display_text(self._buf)
        self._buf = ""
        combined = " ".join(part for part in (self._pending, tail) if part)
        self._pending = ""
        if not combined:
            return []
        self._emitted_count += 1
        return [combined]

    def _accept(self, chunk: str) -> str | None:
        """Emit the first chunk at once; hold short later sentences to merge forward."""
        if self._emitted_count == 0 and not self._pending:
            self._emitted_count += 1
            return chunk
        combined = f"{self._pending} {chunk}" if self._pending else chunk
        if _word_count(combined) < self._min_sentence_words:
            self._pending = combined
            return None
        self._pending = ""
        self._emitted_count += 1
        return combined

    def _find_split_index(self) -> int | None:
        text = self._buf
        n = len(text)
        if n == 0:
            return None

        for idx, ch in enumerate(text):
            if ch == "\n":
                if text[:idx].strip():
                    return idx + 1
                continue

            if ch in ("!", "?"):
                # Include any trailing closing quote/paren right after ! or ?
                end = idx + 1
                while end < n and text[end] in ('"', "'", ")", "]"):
                    end += 1
                if text[:end].strip():
                    return end
                continue

            if ch == ".":
                # Avoid splitting on decimals (e.g. 3.5) or ellipsis mid-stream.
                if idx + 1 < n and text[idx + 1].isdigit():
                    continue
                if idx + 1 < n and text[idx + 1] == ".":
                    continue
                # Wait for following whitespace/quote/newline so decimals or abbreviations
                # split cleanly only once confirmed.
                end = idx + 1
                while end < n and text[end] in ('"', "'", ")", "]"):
                    end += 1
                if end < n and text[end].isspace():
                    prefix = text[: idx + 1].strip()
                    last_word = prefix.split()[-1].lower() if prefix.split() else ""
                    if last_word in _COMMON_ABBREVIATIONS:
                        continue
                    if prefix:
                        return end

        # First chunk only: break at an early clause so time-to-first-audio stays low.
        if self._emitted_count == 0 and not self._pending and n >= self._first_clause_min_chars:
            for match in _CLAUSE_BREAK_RE.finditer(text):
                candidate = text[: match.end()].strip()
                if (
                    len(candidate) >= self._first_clause_min_chars
                    and _word_count(candidate) >= self._first_clause_min_words
                ):
                    return match.end()
            # Run-on first sentence with no punctuation yet: split before a conjunction.
            if _word_count(text) >= self._first_run_on_words:
                for match in _RUN_ON_BREAK_RE.finditer(text):
                    if _word_count(text[: match.start()]) >= self._first_clause_min_words + 2:
                        return match.start()

        return None


def discover_whisper_server() -> str | None:
    """Locate local `whisper-server` binary for warm persistent offline STT."""
    env_bin = os.environ.get("PLOV_WHISPER_SERVER_BIN", "").strip()
    if env_bin and Path(env_bin).is_file():
        return env_bin
    if sys.platform == "win32":
        return shutil.which("whisper-server") or _windows_voice().find_whisper_cpp_binary("whisper-server")
    for candidate in ("whisper-server", "/opt/homebrew/bin/whisper-server", "/usr/local/bin/whisper-server"):
        found = (
            shutil.which(candidate)
            if "/" not in candidate
            else (candidate if os.access(candidate, os.X_OK) else None)
        )
        if found:
            return found
    return None


def _linux_voice() -> Any:
    """Linux backends (WAV player, espeak-ng, faster-whisper), imported only on Linux."""
    try:
        from . import voice_linux
    except ImportError:
        import voice_linux  # type: ignore[no-redef]
    return voice_linux


def discover_whisper_cli() -> tuple[str | None, Path | None]:
    """Locate local `whisper-cli` binary and cached GGML model for 100% offline STT."""
    env_bin = os.environ.get("PLOV_WHISPER_BIN", "").strip()
    whisper_bin: str | None = None
    if env_bin and Path(env_bin).is_file():
        whisper_bin = env_bin
    elif sys.platform == "win32":
        whisper_bin = shutil.which("whisper-cli") or _windows_voice().find_whisper_cpp_binary("whisper-cli")
    else:
        for candidate in ("whisper-cli", "/opt/homebrew/bin/whisper-cli", "/usr/local/bin/whisper-cli"):
            found = shutil.which(candidate) if "/" not in candidate else (candidate if os.access(candidate, os.X_OK) else None)
            if found:
                whisper_bin = found
                break

    env_model = os.environ.get("PLOV_WHISPER_MODEL", "").strip()
    if env_model:
        model_path = Path(env_model).expanduser()
        if model_path.is_file():
            return whisper_bin, model_path

    search_dirs = [
        Path.home() / ".cache" / "whisper.cpp",
        Path.home() / ".cache" / "whisper",
        Path.home() / ".cache" / "plov-models",
    ]
    found_models: list[Path] = []
    for directory in search_dirs:
        if directory.is_dir():
            found_models.extend(
                p for p in sorted(directory.glob("ggml-*.bin")) if p.is_file()
            )
    if not found_models:
        return whisper_bin, None

    def _whisper_priority(path: Path) -> tuple[int, str]:
        lower = path.name.lower()
        # Prefer fast English / small / turbo models for low latency.
        if "tiny.en" in lower or "base.en" in lower:
            return (0, lower)
        if "small.en" in lower or "tiny" in lower or "base" in lower:
            return (1, lower)
        if "turbo" in lower:
            return (2, lower)
        return (3, lower)

    found_models.sort(key=_whisper_priority)
    return whisper_bin, found_models[0]


class StreamingSpeechSession:
    """Pipelined sentence-by-sentence Phonon synthesis and ordered `afplay` playback.

    Each enqueued sentence starts synthesizing immediately in a worker thread while
    the previous sentence is playing. Calling `daemon.stop_playback()` bumps the
    playback generation and immediately cancels both active audio and queued chunks
    without ever falling back to `/usr/bin/say`.
    """

    def __init__(
        self,
        daemon: HybridVoiceDaemon,
        *,
        generation: int,
        play: bool = True,
        on_audio_start: Callable[[int, str, str, float], Any] | None = None,
    ) -> None:
        self._daemon = daemon
        self._generation = generation
        self._play = play
        self._on_audio_start = on_audio_start
        self._queue: asyncio.Queue[tuple[int, str, asyncio.Task[tuple[bytes, str, bool, float]]] | None] = (
            asyncio.Queue()
        )
        self._sentence_count: int = 0
        self._played_count: int = 0
        self._cancelled: bool = False
        self._first_audio_event = asyncio.Event()
        self.first_audio_provider: str | None = None
        self.first_audio_synth_ms: float | None = None
        self.first_audio_perf_ts: float | None = None
        self._live: dict[int, Any] = {}
        self._consumer_task: asyncio.Task[None] = asyncio.create_task(self._consume())

    @property
    def is_cancelled(self) -> bool:
        return self._cancelled or self._generation != self._daemon._playback_gen

    def enqueue(self, sentence: str) -> bool:
        cleaned = _clean_text_for_tts(sentence)
        if not cleaned or self.is_cancelled:
            return False
        idx = self._sentence_count
        self._sentence_count += 1
        live = None
        if self._play and self._daemon.live_playback:
            # Windows: the speaker starts on the first Gradium chunk instead of the whole sentence.
            live = _windows_voice().LiveAudio()
            self._live[idx] = live
        synth_task = asyncio.create_task(self._daemon._synthesize_with_routing(cleaned, live=live))
        # Callbacks get the written sentence for subtitles; only synthesis gets the spoken form.
        self._queue.put_nowait((idx, _clean_display_text(sentence), synth_task))
        return True

    def finish(self) -> None:
        self._queue.put_nowait(None)

    def cancel(self) -> None:
        self._cancelled = True
        self._first_audio_event.set()
        if not self._consumer_task.done():
            self._consumer_task.cancel()

    async def wait_first_audio(self, timeout: float = 5.0) -> bool:
        try:
            await asyncio.wait_for(self._first_audio_event.wait(), timeout=timeout)
            return self.first_audio_perf_ts is not None
        except asyncio.TimeoutError:
            return False

    async def wait_done(self) -> dict[str, Any]:
        try:
            await self._consumer_task
        except asyncio.CancelledError:
            self._cancelled = True
        return {
            "sentences_enqueued": self._sentence_count,
            "sentences_played": self._played_count,
            "cancelled": self.is_cancelled,
            "provider": self.first_audio_provider or self._daemon._last_provider,
            "first_audio_synth_ms": self.first_audio_synth_ms,
        }

    async def _play_live(self, idx: int, sentence: str, live: Any) -> PlaybackOutcome:
        """Windows: play `live` as its chunks arrive; first-audio timing fires on the first write."""
        loop = asyncio.get_running_loop()

        def _mark_started() -> None:
            provider = live.provider or self._daemon._last_provider
            synth_ms = float(live.first_chunk_ms or 0.0)
            if idx == 0 and self.first_audio_perf_ts is None:
                self.first_audio_provider = provider
                self.first_audio_synth_ms = synth_ms
                self.first_audio_perf_ts = time.perf_counter()
                self._first_audio_event.set()
            if self._on_audio_start is not None:
                self._on_audio_start(idx, sentence, provider, synth_ms)

        return await self._daemon._play_windows_outcome(
            lambda cancelled: live.play_blocking(
                cancelled, on_first_audio=lambda: loop.call_soon_threadsafe(_mark_started)
            ),
            expected_gen=self._generation,
            stop_existing=False,
        )

    async def _consume(self) -> None:
        try:
            while True:
                item = await self._queue.get()
                if item is None:
                    break
                idx, sentence, synth_task = item
                if self.is_cancelled:
                    synth_task.cancel()
                    continue

                live = self._live.pop(idx, None)
                if live is not None:
                    live_outcome = await self._play_live(idx, sentence, live)
                    if live_outcome == "cancelled":
                        synth_task.cancel()
                        self._cancelled = True
                        break
                    if live_outcome == "played":
                        await asyncio.gather(synth_task, return_exceptions=True)
                        self._played_count += 1
                        continue
                    # No audio streamed: fall through to the regular (SAPI last-resort) path.

                wav_bytes, provider, _offline, synth_ms = await synth_task
                if self.is_cancelled:
                    break

                if not self._play:
                    if idx == 0:
                        self.first_audio_provider = provider
                        self.first_audio_synth_ms = synth_ms
                        self.first_audio_perf_ts = time.perf_counter()
                        self._first_audio_event.set()
                        if self._on_audio_start is not None:
                            self._on_audio_start(idx, sentence, provider, synth_ms)
                    continue

                if provider != "offline_fallback":
                    def _mark_started(
                        _idx: int = idx,
                        _sentence: str = sentence,
                        _provider: str = provider,
                        _synth_ms: float = synth_ms,
                    ) -> None:
                        if _idx == 0 and self.first_audio_perf_ts is None:
                            self.first_audio_provider = _provider
                            self.first_audio_synth_ms = _synth_ms
                            self.first_audio_perf_ts = time.perf_counter()
                            self._first_audio_event.set()
                        if self._on_audio_start is not None:
                            self._on_audio_start(_idx, _sentence, _provider, _synth_ms)

                    outcome = await self._daemon._play_wav_bytes(
                        wav_bytes,
                        expected_gen=self._generation,
                        stop_existing=False,
                        on_started=_mark_started,
                    )
                    if outcome == "cancelled":
                        self._cancelled = True
                        break
                    if outcome == "played":
                        self._played_count += 1
                    # Never fall back to `/usr/bin/say` after Phonon synthesized audio.
                else:
                    # Only fall back to `/usr/bin/say` when Phonon synthesis itself is unavailable.
                    if self._daemon.macos_say_available and not self.is_cancelled:
                        if idx == 0 and self.first_audio_perf_ts is None:
                            self.first_audio_provider = "macos_say"
                            self.first_audio_synth_ms = synth_ms
                            self.first_audio_perf_ts = time.perf_counter()
                            self._first_audio_event.set()
                            if self._on_audio_start is not None:
                                self._on_audio_start(idx, sentence, "macos_say", synth_ms)
                        outcome = await self._daemon._play_macos_say_outcome(
                            sentence,
                            expected_gen=self._generation,
                            stop_existing=False,
                        )
                        if outcome == "cancelled":
                            self._cancelled = True
                            break
                        if outcome == "played":
                            self._played_count += 1
        except asyncio.CancelledError:
            self._cancelled = True
            raise
        finally:
            self._first_audio_event.set()
            # Cancel any unconsumed synthesis tasks if interrupted early.
            while not self._queue.empty():
                leftover = self._queue.get_nowait()
                if leftover is not None:
                    leftover[2].cancel()


class HybridVoiceDaemon:
    """Preloaded offline Gradium Phonon + online Gradium Realtime WebSocket client."""

    def __init__(
        self,
        *,
        mode: VoiceMode | None = None,
        enabled: bool | None = None,
        phonon_factory: Any | None = None,
        on_speaking_change: Callable[[bool], Any] | None = None,
    ) -> None:
        env_mode = os.environ.get("PLOV_VOICE_MODE", "").strip().lower()
        if mode in ("auto", "offline_phonon", "online_gradium"):
            resolved_mode: VoiceMode = mode
        elif env_mode in ("auto", "offline_phonon", "online_gradium"):
            resolved_mode = env_mode  # type: ignore[assignment]
        else:
            resolved_mode = "offline_phonon"

        self.mode: VoiceMode = resolved_mode
        if self.mode == "online_gradium" and not self.online_configured:
            # Never start locked into online_gradium without GRADIUM_API_KEY.
            self.mode = "offline_phonon"
        if enabled is None:
            self.enabled = _parse_bool_env("PLOV_VOICE_ENABLED", True)
        else:
            self.enabled = bool(enabled)

        self._phonon_factory = phonon_factory
        self._phonon_model: Any = None
        self._phonon_lock = threading.Lock()
        self._synth_lock = threading.Lock()
        self._phonon_error: str | None = None
        self._last_provider: str = "offline_phonon"
        self._last_latency_ms: float | None = None
        self._bg_tasks: set[asyncio.Task[Any]] = set()
        self._active_proc: asyncio.subprocess.Process | None = None
        self._active_stream_session: StreamingSpeechSession | None = None
        self._playback_gen: int = 0
        self._speaking: bool = False
        self._on_speaking_change = on_speaking_change
        self.volume: float = 0.85
        self.language: str = "en"
        self.offline_only: bool = False
        self._whisper_proc: asyncio.subprocess.Process | None = None
        self._whisper_lock: asyncio.Lock | None = None
        self._whisper_port: int = int(os.environ.get("PLOV_WHISPER_PORT", "8085") or 8085)
        self._whisper_url: str = f"http://127.0.0.1:{self._whisper_port}"
        self._gradium_spare: tuple[Any, float] | None = None

    @property
    def api_key(self) -> str:
        return os.environ.get("GRADIUM_API_KEY", "").strip()

    @property
    def online_configured(self) -> bool:
        return bool(self.api_key) and websockets is not None

    @property
    def phonon_available(self) -> bool:
        return self._phonon_factory is not None or ptts is not None

    @property
    def macos_say_available(self) -> bool:
        if sys.platform == "win32":
            return _windows_voice().sapi_available()  # SAPI is the Windows system voice
        if sys.platform.startswith("linux"):
            return shutil.which("espeak-ng") is not None or shutil.which("espeak") is not None
        return sys.platform == "darwin" and shutil.which("say") is not None

    @property
    def live_playback(self) -> bool:
        """Windows: stream audio to the speaker from its first chunk (`voice_windows.LiveAudio`).

        A replaced player on the instance (tests, custom sinks) keeps the whole-WAV path."""
        return sys.platform == "win32" and not ({"_play_wav_bytes", "_play_macos_say"} & set(vars(self)))

    @property
    def phonon_loaded(self) -> bool:
        return self._phonon_model is not None

    @property
    def speaking(self) -> bool:
        return self._speaking

    def _set_speaking(self, is_speaking: bool) -> None:
        if self._speaking == is_speaking:
            return
        self._speaking = is_speaking
        if self._on_speaking_change is not None:
            try:
                self._on_speaking_change(is_speaking)
            except Exception:
                pass

    def stop_playback(self) -> int:
        """Stop any currently playing TTS subprocess or streaming queue immediately.

        Increments `_playback_gen` so in-flight `afplay` termination is recognized
        as an intentional cancellation/barge-in and NEVER falls back to `/usr/bin/say`.
        """
        self._playback_gen += 1
        current_gen = self._playback_gen

        session = self._active_stream_session
        self._active_stream_session = None
        if session is not None:
            session.cancel()

        proc = self._active_proc
        self._active_proc = None
        if proc is not None and proc.returncode is None:
            try:
                proc.terminate()
            except ProcessLookupError:
                pass
            except Exception:
                pass
        self._set_speaking(False)
        return current_gen

    def begin_streaming_session(
        self,
        *,
        play: bool = True,
        on_audio_start: Callable[[int, str, str, float], Any] | None = None,
    ) -> StreamingSpeechSession:
        """Cancel any active playback (barge-in) and start a new streaming TTS queue."""
        gen = self.stop_playback() if play else self._playback_gen
        session = StreamingSpeechSession(
            self,
            generation=gen,
            play=play,
            on_audio_start=on_audio_start,
        )
        if play:
            self._active_stream_session = session
        return session

    def get_status(self) -> dict[str, Any]:
        if self.offline_only or self.mode == "offline_phonon":
            active = "offline_phonon"
        elif self.mode == "online_gradium":
            active = "online_gradium" if self.online_configured else "offline_phonon"
        else:
            active = "online_gradium" if self.online_configured else "offline_phonon"

        whisper_bin, whisper_model = discover_whisper_cli()
        extra: dict[str, Any] = {}
        if sys.platform == "win32":
            # Push-to-talk echo guard: the shell drops mic audio from this close to BIP's own voice.
            extra["ms_since_audio"] = _windows_voice().ms_since_audio()
        return extra | {
            "mode": "offline_phonon" if self.offline_only else self.mode,
            "enabled": self.enabled,
            "voice_enabled": self.enabled,
            "volume": round(max(0.0, min(1.0, self.volume)), 2),
            "language": self.language,
            "speaking": self._speaking,
            "active_provider": active,
            "last_provider": self._last_provider,
            "online_configured": self.online_configured,
            "phonon_available": self.phonon_available,
            "macos_say_available": self.macos_say_available,
            "offline_ready": self.phonon_available or self.macos_say_available,
            "phonon_loaded": self.phonon_loaded,
            "phonon_model": DEFAULT_PHONON_MODEL,
            "phonon_error": self._phonon_error,
            "whisper_local_ready": bool(whisper_bin and whisper_model)
            or (sys.platform == "win32" and _windows_voice().faster_whisper_available())
            or (sys.platform.startswith("linux") and _linux_voice().faster_whisper_available()),
            "ws_tts_url": GRADIUM_TTS_WS_URL,
            "ws_asr_url": GRADIUM_ASR_WS_URL,
            "last_latency_ms": self._last_latency_ms,
        }

    def set_mode(self, mode: VoiceMode, *, enabled: bool | None = None) -> dict[str, Any]:
        self.mode = mode
        if enabled is not None:
            self.enabled = bool(enabled)
            if not self.enabled:
                self.stop_playback()
        return self.get_status()

    def set_enabled(self, enabled: bool) -> dict[str, Any]:
        self.enabled = bool(enabled)
        if not self.enabled:
            self.stop_playback()
        return self.get_status()

    def toggle_enabled(self, enabled: bool | None = None) -> dict[str, Any]:
        next_enabled = (not self.enabled) if enabled is None else bool(enabled)
        return self.set_enabled(next_enabled)

    # ------------------------------------------------------------------
    # Offline Gradium Phonon (`ptts`)
    # ------------------------------------------------------------------

    def preload_phonon(self) -> bool:
        """Load the Phonon TTS model into memory once for fast warm local synthesis."""
        if self._phonon_model is not None:
            return True
        if not self.phonon_available:
            self._phonon_error = "ptts_not_installed"
            return False

        with self._phonon_lock:
            if self._phonon_model is not None:
                return True
            try:
                if self._phonon_factory is not None:
                    self._phonon_model = self._phonon_factory()
                else:
                    assert ptts is not None
                    self._phonon_model = ptts.TTS(lang="en")
                self._phonon_error = None
                return True
            except Exception as exc:
                self._phonon_error = str(exc)
                return False

    def maybe_preload_in_background(self) -> None:
        """Start non-blocking Phonon preload on server startup when enabled or cached."""
        pref = os.environ.get("PLOV_PHONON_PRELOAD", "auto").strip().lower()
        if pref in ("0", "false", "no", "off"):
            return
        if os.environ.get("PYTEST_CURRENT_TEST"):
            return
        if sys.platform == "win32":
            # Always-ready voice: warm whisper-server now so the first turn is as fast as the rest.
            _bin, model_path = discover_whisper_cli()
            if discover_whisper_server() and model_path is not None:
                try:
                    task = asyncio.get_running_loop().create_task(self._ensure_whisper_server(model_path))
                    self._bg_tasks.add(task)
                    task.add_done_callback(self._bg_tasks.discard)
                except RuntimeError:
                    pass  # no running loop (scripts); STT starts it lazily
            else:
                _windows_voice().preload_whisper_in_background()
        if sys.platform.startswith("linux"):
            _linux_voice().preload_whisper_in_background()
        if pref == "auto" and not _phonon_cache_present() and not self.enabled:
            # Avoid unexpected 55 MB download on cold startup unless cached or explicitly requested.
            return

        def _worker() -> None:
            self.preload_phonon()

        thread = threading.Thread(target=_worker, name="plov-phonon-preload", daemon=True)
        thread.start()

    def _synth_phonon_sync(self, text: str) -> bytes:
        if not self.preload_phonon():
            raise RuntimeError(self._phonon_error or "phonon_unavailable")
        model = self._phonon_model
        assert model is not None
        sample_rate = int(getattr(model, "sample_rate", DEFAULT_SAMPLE_RATE))
        with self._synth_lock:
            waveform = model.synth(text)
        return _float32_pcm_to_wav_bytes(waveform, sample_rate=sample_rate)

    async def _synthesize_with_routing(
        self, cleaned: str, *, live: Any | None = None
    ) -> tuple[bytes, str, bool, float]:
        """Synthesize `cleaned` text via configured provider, returning (wav, provider, offline, ms).

        With `live` (Windows), audio is also fed to it as it arrives so playback starts early."""
        t0 = time.perf_counter()
        provider = "offline_phonon"
        offline = True
        wav_bytes = b""

        try_online = (not self.offline_only) and self.online_configured and (
            self.mode == "online_gradium" or self.mode == "auto"
        )
        try:
            if try_online:
                try:
                    on_audio = (lambda chunk: live.feed(chunk, "online_gradium")) if live is not None else None
                    wav_bytes = await self._synth_gradium_realtime(cleaned, on_audio=on_audio)
                    provider = "online_gradium"
                    offline = False
                except Exception:
                    wav_bytes = b""
                    if live is not None and live.got_audio:
                        provider, offline = "online_gradium", False  # partial audio already playing

            if not wav_bytes and not (live is not None and live.got_audio):
                try:
                    wav_bytes = await asyncio.to_thread(self._synth_phonon_sync, cleaned)
                    provider = "offline_phonon"
                    offline = True
                    if live is not None:
                        live.feed(wav_bytes, provider)
                except Exception:
                    wav_bytes = _float32_pcm_to_wav_bytes(np.zeros(240, dtype=np.float32))
                    provider = "offline_fallback"
                    offline = True
        finally:
            if live is not None:
                live.close()

        synth_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        self._last_provider = provider
        self._last_latency_ms = synth_ms
        return wav_bytes, provider, offline, synth_ms

    # ------------------------------------------------------------------
    # Online Gradium Realtime Voice API (TTS & ASR) + Local Whisper STT
    # ------------------------------------------------------------------

    async def _open_gradium_tts(self, timeout_sec: float = 8.0) -> Any:
        """Connect to Gradium TTS and finish the setup handshake (~0.4-0.8 s from Berlin Wi-Fi)."""
        # `or`: an empty GRADIUM_VOICE_ID= line in .env must not select an empty voice.
        voice_id = os.environ.get("GRADIUM_VOICE_ID") or DEFAULT_GRADIUM_VOICE_ID or "YTpq7expH9539ERJ"
        model_name = os.environ.get("GRADIUM_TTS_MODEL") or DEFAULT_GRADIUM_MODEL or "default"
        ws = await websockets.connect(
            GRADIUM_TTS_WS_URL,
            additional_headers={"x-api-key": self.api_key},
            open_timeout=min(timeout_sec, 4.0),
            close_timeout=2.0,
        )
        try:
            await ws.send(
                json.dumps(
                    {
                        "type": "setup",
                        "model_name": model_name,
                        "voice_id": voice_id,
                        "output_format": "wav",
                    }
                )
            )
            ready_raw = await asyncio.wait_for(ws.recv(), timeout=timeout_sec)
            ready_msg = json.loads(ready_raw)
            if ready_msg.get("type") == "error":
                raise RuntimeError(f"gradium_error: {ready_msg.get('message', ready_msg)}")
        except BaseException:
            await ws.close()
            raise
        return ws

    GRADIUM_SPARE_MAX_AGE_SEC = 8.0

    def _take_gradium_spare(self) -> Any | None:
        """A pre-opened, set-up Gradium socket if a fresh one is waiting (Windows prewarm)."""
        spare, self._gradium_spare = self._gradium_spare, None
        if spare is None:
            return None
        ws, opened_at = spare
        if time.monotonic() - opened_at > self.GRADIUM_SPARE_MAX_AGE_SEC:
            asyncio.ensure_future(ws.close())
            return None
        return ws

    def prewarm_gradium_tts(self) -> None:
        """Open the next Gradium socket now (while Whisper transcribes) so TTS skips the handshake."""
        if (
            self.offline_only
            or not self.online_configured
            or self.mode not in ("auto", "online_gradium")
            or self._gradium_spare is not None
            or os.environ.get("PYTEST_CURRENT_TEST")
        ):
            return

        async def _open() -> None:
            try:
                ws = await self._open_gradium_tts()
            except Exception:
                return
            old, self._gradium_spare = self._gradium_spare, (ws, time.monotonic())
            if old is not None:
                await old[0].close()

        task = asyncio.ensure_future(_open())
        self._bg_tasks.add(task)
        task.add_done_callback(self._bg_tasks.discard)

    async def _synth_gradium_realtime(
        self,
        text: str,
        *,
        timeout_sec: float = 8.0,
        on_audio: Callable[[bytes], Any] | None = None,
    ) -> bytes:
        api_key = self.api_key
        if not api_key:
            raise RuntimeError("gradium_api_key_unconfigured")
        if websockets is None:
            raise RuntimeError("websockets_package_unavailable")

        ws = self._take_gradium_spare()
        if ws is None:
            ws = await self._open_gradium_tts(timeout_sec)
        try:
            await ws.send(json.dumps({"type": "text", "text": text}))
            await ws.send(json.dumps({"type": "end_of_stream"}))

            chunks: list[bytes] = []
            while True:
                raw_frame = await asyncio.wait_for(ws.recv(), timeout=timeout_sec)
                if isinstance(raw_frame, bytes):
                    chunk = raw_frame
                else:
                    msg = json.loads(raw_frame)
                    msg_type = msg.get("type")
                    if msg_type == "end_of_stream":
                        break
                    if msg_type == "error":
                        raise RuntimeError(f"gradium_stream_error: {msg.get('message', msg)}")
                    if msg_type != "audio" or not msg.get("audio"):
                        continue
                    chunk = base64.b64decode(msg["audio"])
                chunks.append(chunk)
                if on_audio is not None:
                    on_audio(chunk)
        finally:
            try:
                await ws.close()
            except Exception:
                pass

        audio_bytes = b"".join(chunks)
        if not audio_bytes:
            raise RuntimeError("gradium_empty_audio")
        if _is_wav_bytes(audio_bytes):
            # Streamed WAV carries placeholder RIFF/data sizes (Python `wave` reads ~44,739 s),
            # so re-wrap the samples in a header with the real length for afplay / pw-play / timeouts.
            return _rewrap_streamed_wav(audio_bytes)
        return _pcm16_to_wav_bytes(audio_bytes, sample_rate=GRADIUM_TTS_SAMPLE_RATE)

    async def _ensure_whisper_server(self, model_path: Path) -> str | None:
        """Lazy-start a persistent local whisper-server on 127.0.0.1 so STT takes ~150 ms instead of 6 s."""
        if os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("PLOV_DISABLE_WHISPER_SERVER") == "1":
            return None
        server_bin = discover_whisper_server()
        if not server_bin:
            return None

        import httpx  # local import keeps voice.py lightweight

        if self._whisper_lock is None:
            self._whisper_lock = asyncio.Lock()

        async with self._whisper_lock:
            if self._whisper_proc is not None and self._whisper_proc.returncode is None:
                return self._whisper_url
            # Reuse an already-healthy server on the configured loopback port if present.
            try:
                async with httpx.AsyncClient(timeout=0.5) as probe:
                    r = await probe.get(f"{self._whisper_url}/")
                    if r.status_code < 500:
                        return self._whisper_url
            except Exception:
                pass

            if sys.platform == "win32":
                # Popen, not asyncio: uvicorn's selector loop on Windows cannot spawn subprocesses.
                proc = _windows_voice().spawn_background(
                    [
                        server_bin, "-m", str(model_path), "--host", "127.0.0.1",
                        "--port", str(self._whisper_port), "-l", "auto", "-nt", "-sns",
                        "-t", os.environ.get("PLOV_WHISPER_THREADS", "6"),
                    ],
                    os.path.join(tempfile.gettempdir(), "plov-whisper-server.log"),
                )
                self._whisper_proc = proc  # type: ignore[assignment]
            else:
                log_path = Path("/tmp/plov-whisper-server.log")
                log_file = log_path.open("ab")
                try:
                    proc = await asyncio.create_subprocess_exec(
                        server_bin,
                        "-m",
                        str(model_path),
                        "--host",
                        "127.0.0.1",
                        "--port",
                        str(self._whisper_port),
                        "-l",
                        "auto",
                        "-nt",
                        "-sns",
                        stdout=log_file,
                        stderr=log_file,
                    )
                finally:
                    log_file.close()
                self._whisper_proc = proc

            deadline = time.monotonic() + 20.0
            async with httpx.AsyncClient(timeout=0.6) as probe:
                while time.monotonic() < deadline:
                    if proc.returncode is not None:
                        self._whisper_proc = None
                        return None
                    try:
                        r = await probe.get(f"{self._whisper_url}/")
                        if r.status_code < 500:
                            return self._whisper_url
                    except Exception:
                        pass
                    await asyncio.sleep(0.2)
            await self.stop_whisper_server()
            return None

    async def stop_whisper_server(self) -> None:
        proc = self._whisper_proc
        self._whisper_proc = None
        if proc is not None and proc.returncode is None:
            try:
                proc.terminate()
                await asyncio.wait_for(proc.wait(), timeout=3.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    async def transcribe_local_whisper(
        self,
        audio_bytes: bytes,
        *,
        language: str = "auto",
        timeout_sec: float = 15.0,
    ) -> dict[str, Any]:
        """Transcribe WAV/audio bytes 100% locally via persistent whisper-server (whisper-cli fallback)."""
        whisper_bin, model_path = discover_whisper_cli()
        if sys.platform == "win32":
            self.prewarm_gradium_tts()  # the reply follows this transcript within ~1 s
        if sys.platform == "win32" and not (whisper_bin and model_path) and audio_bytes:
            return await asyncio.to_thread(_windows_voice().transcribe_audio, audio_bytes, language)
        if sys.platform.startswith("linux") and not whisper_bin and audio_bytes:
            return await asyncio.to_thread(_linux_voice().transcribe_audio, audio_bytes, language)
        if not whisper_bin or not model_path:
            return {
                "ok": False,
                "provider": "whisper_cpp",
                "offline": True,
                "text": "",
                "error": "whisper_cli_or_model_unavailable",
            }
        if not audio_bytes:
            return {
                "ok": False,
                "provider": "whisper_cpp",
                "offline": True,
                "text": "",
                "error": "empty_audio",
            }

        t0 = time.perf_counter()
        # Fast path: warm persistent local whisper-server (avoids 6s cold model load per utterance).
        if _is_wav_bytes(audio_bytes):
            server_url = await self._ensure_whisper_server(model_path)
            if server_url:
                try:
                    import httpx

                    async with httpx.AsyncClient(timeout=timeout_sec) as client:
                        resp = await client.post(
                            f"{server_url}/inference",
                            files={"file": ("audio.wav", audio_bytes, "audio/wav")},
                            data={"response_format": "json", "language": language or "auto"},
                        )
                    if resp.status_code == 200:
                        payload = resp.json()
                        raw_text = str(payload.get("text") or "").strip()
                        cleaned_lines = [
                            ln.strip()
                            for ln in raw_text.splitlines()
                            if ln.strip() and not re.fullmatch(r"[\[(][^\])]+[\])]", ln.strip())
                        ]
                        transcript = " ".join(cleaned_lines).strip()
                        return {
                            "ok": True,
                            "provider": "whisper_server",
                            "offline": True,
                            "model": model_path.name,
                            "text": transcript,
                            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                        }
                except Exception:
                    pass

        tmp_path: str | None = None
        try:
            suffix = ".wav" if _is_wav_bytes(audio_bytes) else ".audio"
            with tempfile.NamedTemporaryFile(prefix="plov-stt-", suffix=suffix, delete=False) as tf:
                tf.write(audio_bytes)
                tmp_path = tf.name

            args = [
                whisper_bin,
                "-m",
                str(model_path),
                "-f",
                tmp_path,
                "--no-timestamps",
                "-nt",
                "-l",
                language or "auto",
            ]
            proc = await asyncio.create_subprocess_exec(
                *args,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout_bytes, stderr_bytes = await asyncio.wait_for(
                proc.communicate(),
                timeout=timeout_sec,
            )
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            if proc.returncode != 0:
                err_text = stderr_bytes.decode("utf-8", errors="replace").strip()
                return {
                    "ok": False,
                    "provider": "whisper_cpp",
                    "offline": True,
                    "text": "",
                    "error": err_text or f"whisper-cli exited with code {proc.returncode}",
                    "latency_ms": elapsed_ms,
                }

            raw_text = stdout_bytes.decode("utf-8", errors="replace").strip()
            # Filter out bracketed non-speech tokens such as [BLANK_AUDIO] or (music).
            cleaned_lines = [
                ln.strip()
                for ln in raw_text.splitlines()
                if ln.strip() and not re.fullmatch(r"[\[(][^\])]+[\])]", ln.strip())
            ]
            transcript = " ".join(cleaned_lines).strip()
            return {
                "ok": True,
                "provider": "whisper_cpp",
                "offline": True,
                "model": model_path.name,
                "text": transcript,
                "latency_ms": elapsed_ms,
            }
        except Exception as exc:
            return {
                "ok": False,
                "provider": "whisper_cpp",
                "offline": True,
                "text": "",
                "error": str(exc),
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            }
        finally:
            if tmp_path:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass

    async def transcribe_gradium_asr(
        self,
        audio_pcm_bytes: bytes,
        *,
        sample_rate: int = 24000,
        language: str = "en",
        timeout_sec: float = 10.0,
    ) -> dict[str, Any]:
        """Transcribe raw 16-bit mono PCM via Gradium Realtime ASR (`wss://api.gradium.ai/api/speech/asr`)."""
        api_key = self.api_key
        if not api_key or websockets is None:
            return {
                "ok": False,
                "provider": "gradium_realtime_asr",
                "offline": True,
                "text": "",
                "error": "gradium_api_key_unconfigured",
            }
        if sample_rate not in GRADIUM_ASR_PCM_RATES:
            return {
                "ok": False,
                "provider": "gradium_realtime_asr",
                "offline": True,
                "text": "",
                "error": f"gradium_unsupported_sample_rate: {sample_rate}",
            }

        # The sample rate travels in `input_format`; setup has no `sample_rate` field, and
        # `json_config.language` is required (without it the server drops the socket).
        input_format = "pcm" if sample_rate == 24000 else f"pcm_{sample_rate}"
        asr_language = "any" if language in ("", "auto") else language
        chunk_bytes = sample_rate * 2 * 80 // 1000  # 80 ms of 16-bit mono, as the docs recommend.

        t0 = time.perf_counter()
        try:
            async with websockets.connect(
                GRADIUM_ASR_WS_URL,
                additional_headers={"x-api-key": api_key},
                open_timeout=min(timeout_sec, 4.0),
                close_timeout=2.0,
            ) as ws:
                await ws.send(
                    json.dumps(
                        {
                            "type": "setup",
                            "model_name": "default",
                            "input_format": input_format,
                            "json_config": {"language": asr_language},
                        }
                    )
                )
                ready_msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=timeout_sec))
                if ready_msg.get("type") == "error":
                    raise RuntimeError(str(ready_msg.get("message", ready_msg)))
                if ready_msg.get("type") != "ready":
                    raise RuntimeError(f"gradium_unexpected_message: {ready_msg.get('type')}")

                async def _send_audio() -> None:
                    for idx in range(0, len(audio_pcm_bytes), chunk_bytes):
                        chunk = audio_pcm_bytes[idx : idx + chunk_bytes]
                        await ws.send(
                            json.dumps({"type": "audio", "audio": base64.b64encode(chunk).decode("ascii")})
                        )
                    await ws.send(json.dumps({"type": "end_of_stream"}))

                # Read while sending: the server streams a `step` (VAD) message every 80 ms.
                sender = asyncio.create_task(_send_audio())
                pieces: list[str] = []
                try:
                    while True:
                        msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=timeout_sec))
                        msg_type = msg.get("type")
                        if msg_type == "text" and str(msg.get("text", "")).strip():
                            pieces.append(str(msg["text"]).strip())
                        elif msg_type == "end_of_stream":
                            break
                        elif msg_type == "error":
                            raise RuntimeError(str(msg.get("message", msg)))
                        # `step`, `end_text`, `flushed` and `log` carry no transcript text.
                finally:
                    if not sender.done():
                        sender.cancel()
                await sender

            return {
                "ok": True,
                "provider": "gradium_realtime_asr",
                "offline": False,
                "text": " ".join(pieces).strip(),
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            }
        except Exception as exc:
            return {
                "ok": False,
                "provider": "gradium_realtime_asr",
                "offline": True,
                "text": "",
                "error": str(exc),
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            }

    # ------------------------------------------------------------------
    # Playback & Unified Speak Entrypoint
    # ------------------------------------------------------------------

    async def _play_wav_bytes(
        self,
        wav_bytes: bytes,
        *,
        expected_gen: int | None = None,
        stop_existing: bool = True,
        on_started: Callable[[], Any] | None = None,
    ) -> PlaybackOutcome:
        if sys.platform == "win32" and wav_bytes:
            return await self._play_windows_outcome(
                lambda cancelled: _windows_voice().play_wav_blocking(wav_bytes, cancelled),
                expected_gen=expected_gen,
                stop_existing=stop_existing,
                on_started=on_started,
            )
        if not wav_bytes:
            return "failed"
        clamped_vol = max(0.0, min(1.0, float(self.volume)))
        if sys.platform.startswith("linux"):
            # pw-play / paplay / aplay as a subprocess, so barge-in terminates it like afplay.
            wav_bytes = _linux_voice().normalize_wav(wav_bytes)
            player_argv = _linux_voice().wav_player_argv(clamped_vol)
        elif sys.platform == "darwin" and (afplay_bin := shutil.which("afplay")):
            player_argv = [afplay_bin, "-v", f"{clamped_vol:.2f}"]
        else:
            player_argv = None
        if not player_argv:
            return "failed"

        if stop_existing:
            my_gen = self.stop_playback()
        else:
            my_gen = expected_gen if expected_gen is not None else self._playback_gen
            if my_gen != self._playback_gen:
                return "cancelled"

        timeout_sec = _compute_playback_timeout(wav_bytes)
        tmp_path: str | None = None
        proc: asyncio.subprocess.Process | None = None
        try:
            with tempfile.NamedTemporaryFile(prefix="plov-tts-", suffix=".wav", delete=False) as tf:
                tf.write(wav_bytes)
                tmp_path = tf.name

            if my_gen != self._playback_gen:
                return "cancelled"

            self._set_speaking(True)
            proc = await asyncio.create_subprocess_exec(
                *player_argv,
                tmp_path,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            if my_gen != self._playback_gen:
                try:
                    proc.terminate()
                except Exception:
                    pass
                return "cancelled"

            self._active_proc = proc
            if on_started is not None:
                try:
                    on_started()
                except Exception:
                    pass

            await asyncio.wait_for(proc.wait(), timeout=timeout_sec)
            if my_gen != self._playback_gen:
                return "cancelled"
            return "played" if proc.returncode == 0 else "failed"
        except asyncio.CancelledError:
            if proc is not None and proc.returncode is None:
                try:
                    proc.terminate()
                except Exception:
                    pass
            return "cancelled"
        except Exception:
            if proc is not None and proc.returncode is None:
                try:
                    proc.terminate()
                except Exception:
                    pass
            if my_gen != self._playback_gen:
                return "cancelled"
            return "failed"
        finally:
            if self._active_proc is proc:
                self._active_proc = None
                self._set_speaking(False)
            if tmp_path:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass

    async def _play_macos_say_outcome(
        self,
        text: str,
        *,
        expected_gen: int | None = None,
        stop_existing: bool = True,
    ) -> PlaybackOutcome:
        """Last-resort macOS `/usr/bin/say` fallback used ONLY when Phonon synthesis is unavailable."""
        if sys.platform == "win32" and text:
            return await self._play_windows_outcome(
                lambda cancelled: _windows_voice().speak_blocking(text, cancelled),
                expected_gen=expected_gen,
                stop_existing=stop_existing,
            )
        if not text:
            return "failed"
        if sys.platform.startswith("linux"):
            say_bin = _linux_voice().espeak_bin()  # labelled last resort, logged once
        else:
            say_bin = shutil.which("say") if sys.platform == "darwin" else None
        if not say_bin:
            return "failed"

        if stop_existing:
            my_gen = self.stop_playback()
        else:
            my_gen = expected_gen if expected_gen is not None else self._playback_gen
            if my_gen != self._playback_gen:
                return "cancelled"

        proc: asyncio.subprocess.Process | None = None
        try:
            self._set_speaking(True)
            proc = await asyncio.create_subprocess_exec(
                say_bin,
                text,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            if my_gen != self._playback_gen:
                try:
                    proc.terminate()
                except Exception:
                    pass
                return "cancelled"
            self._active_proc = proc
            await asyncio.wait_for(proc.wait(), timeout=MIN_AFPLAY_TIMEOUT_SEC)
            if my_gen != self._playback_gen:
                return "cancelled"
            return "played" if proc.returncode == 0 else "failed"
        except asyncio.CancelledError:
            if proc is not None and proc.returncode is None:
                try:
                    proc.terminate()
                except Exception:
                    pass
            return "cancelled"
        except Exception:
            if proc is not None and proc.returncode is None:
                try:
                    proc.terminate()
                except Exception:
                    pass
            if my_gen != self._playback_gen:
                return "cancelled"
            return "failed"
        finally:
            if self._active_proc is proc:
                self._active_proc = None
                self._set_speaking(False)

    async def _play_windows_outcome(
        self,
        play_fn: Callable[[Callable[[], bool]], bool],
        *,
        expected_gen: int | None = None,
        stop_existing: bool = True,
        on_started: Callable[[], Any] | None = None,
    ) -> PlaybackOutcome:
        """Windows playback (SAPI voice or winsound WAV) with the same barge-in generations."""
        if stop_existing:
            my_gen = self.stop_playback()
        else:
            my_gen = expected_gen if expected_gen is not None else self._playback_gen
            if my_gen != self._playback_gen:
                return "cancelled"
        self._set_speaking(True)
        if on_started is not None:
            try:
                on_started()
            except Exception:
                pass
        try:
            finished = await asyncio.get_running_loop().run_in_executor(
                _windows_voice().AUDIO_EXECUTOR, play_fn, lambda: my_gen != self._playback_gen
            )
        except Exception:
            finished = False
        finally:
            if my_gen == self._playback_gen:
                self._set_speaking(False)
        if my_gen != self._playback_gen:
            return "cancelled"
        return "played" if finished else "failed"

    async def _play_macos_say(self, text: str) -> bool:
        """Compatibility wrapper around `_play_macos_say_outcome`."""
        return (await self._play_macos_say_outcome(text)) == "played"

    async def speak(
        self,
        text: str,
        *,
        play: bool = True,
        return_audio: bool = False,
    ) -> dict[str, Any]:
        """Synthesize speech using configured hybrid routing and play via afplay.

        Invariant: once Phonon (or online Gradium) synthesizes audio, playback
        cancellation/interruption (`stop_playback()`, barge-in, new utterance) or
        playback errors NEVER fall back to Apple's `/usr/bin/say`. Bib keeps one
        consistent Phonon voice. `/usr/bin/say` is only permitted if Phonon
        synthesis itself is genuinely unavailable (`offline_fallback`) and the
        utterance was not cancelled.
        """
        cleaned = _clean_text_for_tts(text or "")
        if not cleaned:
            return {
                "ok": True,
                "provider": "none",
                "latency_ms": 0.0,
                "offline": True,
                "mode": self.mode,
                "played": False,
                "cancelled": False,
                "audio_bytes_len": 0,
            }

        if play and not return_audio and self.live_playback:
            return await self._speak_streaming(text)

        my_gen = self.stop_playback() if play else self._playback_gen

        t0 = time.perf_counter()
        provider = "offline_phonon"
        offline = True
        fallback_reason: str | None = None
        wav_bytes = b""

        try_online = (not self.offline_only) and self.online_configured and (
            self.mode == "online_gradium" or self.mode == "auto"
        )

        if try_online:
            try:
                wav_bytes = await self._synth_gradium_realtime(cleaned)
                provider = "online_gradium"
                offline = False
            except Exception as exc:
                fallback_reason = f"online_gradium_fallback: {exc}"

        if not wav_bytes:
            try:
                wav_bytes = await asyncio.to_thread(self._synth_phonon_sync, cleaned)
                provider = "offline_phonon"
                offline = True
            except Exception as exc:
                reason = f"phonon_unavailable: {exc}"
                fallback_reason = f"{fallback_reason}; {reason}" if fallback_reason else reason
                # Clean silent WAV fallback so callers never crash in headless/offline tests.
                wav_bytes = _float32_pcm_to_wav_bytes(np.zeros(240, dtype=np.float32))
                provider = "offline_fallback"
                offline = True

        played = False
        cancelled = False
        if play:
            if my_gen != self._playback_gen:
                cancelled = True
            elif provider != "offline_fallback":
                outcome = await self._play_wav_bytes(
                    wav_bytes,
                    expected_gen=my_gen,
                    stop_existing=False,
                )
                played = outcome == "played"
                cancelled = outcome == "cancelled"
                # Strictly NO `/usr/bin/say` fallback once Phonon/Gradium synthesized audio.
            elif self.macos_say_available:
                # Only reachable when Phonon synthesis itself failed/is unavailable.
                played = await self._play_macos_say(cleaned)
                if played:
                    provider = "macos_say"
                elif my_gen != self._playback_gen:
                    cancelled = True

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        self._last_provider = provider
        self._last_latency_ms = latency_ms

        result: dict[str, Any] = {
            "ok": True,
            "provider": provider,
            "latency_ms": latency_ms,
            "offline": offline,
            "mode": self.mode,
            "played": played,
            "cancelled": cancelled,
            "audio_bytes_len": len(wav_bytes),
        }
        if fallback_reason:
            result["fallback_reason"] = fallback_reason
        if return_audio:
            result["audio_wav_b64"] = base64.b64encode(wav_bytes).decode("ascii")
        return result

    async def _speak_streaming(self, text: str) -> dict[str, Any]:
        """Windows `speak()`: sentence-chunked streaming session (first audio on the first chunk)."""
        t0 = time.perf_counter()
        session = self.begin_streaming_session(play=True)
        chunker = SentenceChunker()
        for sentence in chunker.feed(text) + chunker.flush():
            session.enqueue(sentence)
        session.finish()
        summary = await session.wait_done()
        provider = str(summary.get("provider") or self._last_provider)
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        self._last_provider = provider
        self._last_latency_ms = latency_ms
        first_audio_ms = (
            round((session.first_audio_perf_ts - t0) * 1000.0, 2) if session.first_audio_perf_ts else None
        )
        return {
            "ok": True,
            "provider": provider,
            "latency_ms": latency_ms,
            "first_audio_ms": first_audio_ms,
            "offline": provider != "online_gradium",
            "mode": self.mode,
            "played": summary["sentences_played"] > 0,
            "cancelled": bool(summary["cancelled"]),
            "audio_bytes_len": 0,
        }

    def speak_nonblocking(self, text: str, *, play: bool = True) -> asyncio.Task[Any] | None:
        """Fire-and-forget speech task for engine command completion/alerts."""
        cleaned = (text or "").strip()
        if not cleaned:
            return None
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return None

        async def _run() -> None:
            try:
                await self.speak(cleaned, play=play)
            except Exception as exc:
                print(f"[plov-voice] background speak failed: {exc}")

        task = loop.create_task(_run())
        self._bg_tasks.add(task)
        task.add_done_callback(self._bg_tasks.discard)
        return task
