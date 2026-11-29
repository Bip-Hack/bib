"""Linux voice backends for the engine: WAV playback, espeak-ng last resort, local STT.

BIP's voice on Linux is Gradium, as on the Mac: Gradium Realtime (cloud, the default
when GRADIUM_API_KEY is set) and Gradium Phonon (`ptts`, offline, when installed).
`voice.py` routes between them; this module only picks the player for their WAV
(`pw-play`, `paplay` or `aplay`, run as a subprocess so barge-in can terminate it).
`espeak-ng` is a labelled last resort, used and logged only when neither Gradium voice
is available. Speech-to-text runs locally with faster-whisper (CPU int8 by default).
Only `voice.py` imports this module, and only on Linux.
"""

from __future__ import annotations

import importlib.util
import io
import logging
import os
import shutil
import threading
import time
import wave
from typing import Any

log = logging.getLogger("bip.voice.linux")

MAX_AUDIO_SEC = 120
WHISPER_MODEL = os.environ.get("BIP_WHISPER_MODEL", "base.en")
_whisper_lock = threading.Lock()
_whisper_model: Any = None
_whisper_info: dict[str, str] = {}
_espeak_logged = False


def normalize_wav(wav_bytes: bytes) -> bytes:
    """Rewrite the header from the real payload.

    Gradium Realtime streams WAV with an "unknown length" header (data size
    0xFFFFFFFF); libsndfile-based players reject or misread it."""
    try:
        with wave.open(io.BytesIO(wav_bytes), "rb") as src:
            params = src.getparams()
            frames = src.readframes(MAX_AUDIO_SEC * params.framerate)
    except (wave.Error, EOFError):
        return wav_bytes  # not PCM WAV: let the player decide
    frame_size = params.nchannels * params.sampwidth or 1
    frames = frames[: len(frames) - len(frames) % frame_size]
    out = io.BytesIO()
    with wave.open(out, "wb") as dst:
        dst.setnchannels(params.nchannels)
        dst.setsampwidth(params.sampwidth)
        dst.setframerate(params.framerate)
        dst.writeframes(frames)
    return out.getvalue()


def wav_player_argv(volume: float) -> list[str] | None:
    """Player command (the WAV path is appended), PipeWire first, ALSA last."""
    volume = max(0.0, min(1.0, float(volume)))
    if bin_path := shutil.which("pw-play"):
        return [bin_path, f"--volume={volume:.2f}"]
    if bin_path := shutil.which("paplay"):
        return [bin_path, f"--volume={int(volume * 65536)}"]
    if bin_path := shutil.which("aplay"):
        return [bin_path, "-q"]
    return None


def espeak_bin() -> str | None:
    """espeak-ng, the last-resort voice; logged once so a robotic voice is never a mystery."""
    global _espeak_logged
    bin_path = shutil.which("espeak-ng") or shutil.which("espeak")
    if bin_path and not _espeak_logged:
        _espeak_logged = True
        log.warning("BIP voice: Gradium Realtime and Phonon unavailable, using espeak-ng (last resort)")
    return bin_path


def faster_whisper_available() -> bool:
    return importlib.util.find_spec("faster_whisper") is not None


def _load_whisper() -> Any:
    global _whisper_model
    with _whisper_lock:
        if _whisper_model is None:
            from faster_whisper import WhisperModel

            device = os.environ.get("BIP_WHISPER_DEVICE", "cpu")
            compute = "float16" if device == "cuda" else "int8"
            _whisper_model = WhisperModel(WHISPER_MODEL, device=device, compute_type=compute,
                                          cpu_threads=min(4, os.cpu_count() or 4))
            _whisper_info.update(model=WHISPER_MODEL, device=device)
        return _whisper_model


def preload_whisper_in_background() -> None:
    if not faster_whisper_available() or os.environ.get("BIP_WHISPER_PRELOAD", "1") == "0":
        return
    threading.Thread(target=lambda: _safe_preload(), name="bip-whisper-preload", daemon=True).start()


def _safe_preload() -> None:
    try:
        _load_whisper()
    except Exception as exc:  # model download failed offline: transcribe reports it later
        log.warning("faster-whisper preload failed: %s", exc)


def transcribe_audio(audio_bytes: bytes, language: str = "auto") -> dict[str, Any]:
    """Transcribe WAV bytes locally; same result keys as the whisper-cli path."""
    t0 = time.perf_counter()
    try:
        if not (audio_bytes[:4] == b"RIFF" and audio_bytes[8:12] == b"WAVE"):
            raise ValueError("only WAV audio is accepted on Linux")
        model = _load_whisper()
        lang = None if not language or language == "auto" else language[:2]
        if WHISPER_MODEL.endswith(".en"):
            lang = "en"
        segments, _info = model.transcribe(io.BytesIO(audio_bytes), language=lang, beam_size=1,
                                           vad_filter=True, condition_on_previous_text=False)
        text = " ".join(segment.text.strip() for segment in segments).strip()
        return {"ok": True, "provider": "faster_whisper", "offline": True,
                "model": _whisper_info.get("model", ""), "device": _whisper_info.get("device", ""),
                "text": text, "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2)}
    except Exception as exc:
        return {"ok": False, "provider": "faster_whisper", "offline": True, "text": "",
                "error": str(exc), "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2)}
