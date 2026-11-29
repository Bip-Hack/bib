"""Windows voice backends for the engine: WAV playback, SAPI last resort, local STT.

Bib's voice on Windows is Gradium, as on the Mac: Gradium Realtime (cloud, the default
when GRADIUM_API_KEY is set) and Gradium Phonon (`ptts`, offline, when installed).
`voice.py` routes between them; this module only plays their WAV through winsound.
The built-in SAPI voice is a last-resort fallback, used and logged only when neither
Gradium voice is available. Speech-to-text runs locally with faster-whisper (CPU int8
by default). Only `voice.py` imports this module, and only on win32.
"""

from __future__ import annotations

import importlib.util
import io
import os
import tempfile
import threading
import time
import wave
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

import numpy as np

# Most natural first; Windows 11 "Natural" voices win when they are exposed to SAPI.
VOICE_PREFERENCE = ("natural", "aria", "jenny", "guy", "mark", "zira", "david")
ONECORE_VOICES_KEY = r"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Speech_OneCore\Voices"
SVSF_ASYNC = 1
SVSF_PURGE_BEFORE_SPEAK = 2

_thread_state = threading.local()
# One audio thread: utterances play strictly in order and share one warm SpVoice.
AUDIO_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="bib-audio")
_whisper_lock = threading.Lock()
_whisper_model: Any = None
_whisper_info: dict[str, str] = {}
_sapi_fallback_logged = False


def sapi_available() -> bool:
    return importlib.util.find_spec("comtypes") is not None


def faster_whisper_available() -> bool:
    return importlib.util.find_spec("faster_whisper") is not None


def voice_score(description: str, override: str = "") -> int:
    """Lower is better. An explicit BIB_WIN_VOICE substring always wins."""
    lower = description.lower()
    if override and override.lower() in lower:
        return -1
    for rank, keyword in enumerate(VOICE_PREFERENCE):
        if keyword in lower:
            return rank
    return len(VOICE_PREFERENCE)


def _thread_voice() -> Any:
    """One SpVoice per worker thread (COM objects are apartment bound)."""
    voice = getattr(_thread_state, "voice", None)
    if voice is not None:
        return voice
    import comtypes
    import comtypes.client

    try:
        comtypes.CoInitialize()
    except OSError:
        pass
    voice = comtypes.client.CreateObject("SAPI.SpVoice")
    tokens = list(voice.GetVoices())
    try:
        category = comtypes.client.CreateObject("SAPI.SpObjectTokenCategory")
        category.SetId(ONECORE_VOICES_KEY, False)
        tokens += list(category.EnumerateTokens())
    except Exception:
        pass  # OneCore voices are optional
    override = os.environ.get("BIB_WIN_VOICE", "").strip()
    if tokens:
        best = min(tokens, key=lambda token: voice_score(token.GetDescription(), override))
        try:
            voice.Voice = best
        except Exception:
            pass
    voice.Rate = int(os.environ.get("BIB_WIN_VOICE_RATE", "1"))
    _thread_state.voice = voice
    return voice


def speak_blocking(text: str, is_cancelled: Callable[[], bool]) -> bool:
    """Speak `text` with SAPI; returns False if cancelled (barge-in purges the queue)."""
    global _sapi_fallback_logged
    if not _sapi_fallback_logged:
        _sapi_fallback_logged = True
        print("[bib-voice] Gradium voice unavailable (no GRADIUM_API_KEY / offline, Phonon not installed): "
              "using Windows SAPI as the last-resort fallback voice")
    voice = _thread_voice()
    voice.Speak(text, SVSF_ASYNC | SVSF_PURGE_BEFORE_SPEAK)
    while not voice.WaitUntilDone(25):
        if is_cancelled():
            voice.Speak("", SVSF_ASYNC | SVSF_PURGE_BEFORE_SPEAK)
            return False
    return True


def normalize_wav(wav_bytes: bytes) -> tuple[bytes, float]:
    """Rewrite the header from the real payload; returns (wav, seconds).

    Gradium Realtime streams WAV with an "unknown length" header (data size
    0xFFFFFFFF), which would make playback wait for hours."""
    with wave.open(io.BytesIO(wav_bytes), "rb") as src:
        params = src.getparams()
        frames = src.readframes(MAX_AUDIO_SEC * 10 * params.framerate)  # reads what is really there
    frame_size = params.nchannels * params.sampwidth or 1
    frames = frames[: len(frames) - len(frames) % frame_size]
    out = io.BytesIO()
    with wave.open(out, "wb") as dst:
        dst.setnchannels(params.nchannels)
        dst.setsampwidth(params.sampwidth)
        dst.setframerate(params.framerate)
        dst.writeframes(frames)
    return out.getvalue(), len(frames) / float(frame_size * (params.framerate or 1))


def play_wav_blocking(wav_bytes: bytes, is_cancelled: Callable[[], bool]) -> bool:
    """Play WAV bytes through winsound; returns False if cancelled mid-utterance."""
    import winsound

    wav_bytes, duration = normalize_wav(wav_bytes)
    with tempfile.NamedTemporaryFile(prefix="bib-tts-", suffix=".wav", delete=False) as tf:
        tf.write(wav_bytes)
        path = tf.name
    try:
        winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
        deadline = time.monotonic() + duration + 0.15
        while time.monotonic() < deadline:
            if is_cancelled():
                winsound.PlaySound(None, 0)
                return False
            time.sleep(0.025)
        return True
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass  # still held by winsound for a moment; temp dir cleanup handles it


def _load_whisper() -> Any:
    global _whisper_model
    if _whisper_model is not None:
        return _whisper_model
    with _whisper_lock:
        if _whisper_model is not None:
            return _whisper_model
        from faster_whisper import WhisperModel

        name = os.environ.get("BIB_WHISPER_MODEL", "base.en")
        device_pref = os.environ.get("BIB_WHISPER_DEVICE", "auto").lower()
        attempts = [("cuda", "float16"), ("cpu", "int8")] if device_pref == "auto" else (
            [("cuda", "float16")] if device_pref == "cuda" else [("cpu", "int8")]
        )
        last_error: Exception | None = None
        for device, compute_type in attempts:
            try:
                # 4 threads keeps a hot laptop cool (~0.9 s per short utterance); 8 is ~2x faster.
                threads = max(1, int(os.environ.get("BIB_WHISPER_THREADS", "4")))
                model = WhisperModel(name, device=device, compute_type=compute_type, cpu_threads=threads)
                # Warm-up run: a missing cuBLAS/cuDNN only fails on the first encode.
                silence = np.zeros(16000, dtype=np.float32)
                list(model.transcribe(silence, beam_size=1)[0])
                _whisper_model = model
                _whisper_info.update({"model": name, "device": device, "compute_type": compute_type})
                return model
            except Exception as exc:
                last_error = exc
        raise RuntimeError(f"faster-whisper unavailable: {last_error}")


def preload_whisper_in_background() -> None:
    if not faster_whisper_available() or os.environ.get("PYTEST_CURRENT_TEST"):
        return

    def _worker() -> None:
        try:
            _load_whisper()
        except Exception as exc:
            print(f"[bib-voice] faster-whisper preload failed: {exc}")

    threading.Thread(target=_worker, name="bib-whisper-preload", daemon=True).start()


MAX_AUDIO_SEC = 60


def wav_to_float32_16k(audio_bytes: bytes) -> np.ndarray:
    """Decode PCM WAV to mono float32 at 16 kHz (avoids PyAV, whose API drifts)."""
    with wave.open(io.BytesIO(audio_bytes), "rb") as wav:
        channels, width, rate = wav.getnchannels(), wav.getsampwidth(), wav.getframerate()
        if not 8000 <= rate <= 96000 or not 1 <= channels <= 8:
            raise ValueError(f"unsupported WAV format ({rate} Hz, {channels} channels)")
        # Push-to-talk caps at 15 s; never decode or resample more than a minute.
        frames = wav.readframes(min(wav.getnframes(), MAX_AUDIO_SEC * rate))
    if width == 2:
        audio = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
    elif width == 4:
        audio = np.frombuffer(frames, dtype="<i4").astype(np.float32) / 2147483648.0
    elif width == 1:
        audio = (np.frombuffer(frames, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    else:
        raise ValueError(f"unsupported WAV sample width {width}")
    if channels > 1:
        audio = audio.reshape(-1, channels).mean(axis=1)
    if rate != 16000 and audio.size:
        target_len = int(round(audio.size * 16000 / rate))
        audio = np.interp(np.linspace(0, audio.size - 1, target_len), np.arange(audio.size), audio)
    return audio.astype(np.float32)


def transcribe_audio(audio_bytes: bytes, language: str = "auto") -> dict[str, Any]:
    """Transcribe WAV (or any PyAV-decodable) bytes locally; same result keys as whisper-cli."""
    t0 = time.perf_counter()
    try:
        model = _load_whisper()
        lang = None if not language or language == "auto" else language[:2]
        if _whisper_info.get("model", "").endswith(".en"):
            lang = "en"
        if not (audio_bytes[:4] == b"RIFF" and audio_bytes[8:12] == b"WAVE"):
            raise ValueError("only PCM WAV audio is accepted on Windows")
        segments, _info = model.transcribe(
            wav_to_float32_16k(audio_bytes),
            language=lang,
            beam_size=1,
            vad_filter=True,
            condition_on_previous_text=False,
        )
        text = " ".join(segment.text.strip() for segment in segments).strip()
        return {
            "ok": True,
            "provider": "faster_whisper",
            "offline": True,
            "model": _whisper_info.get("model", ""),
            "device": _whisper_info.get("device", ""),
            "text": text,
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        }
    except Exception as exc:
        return {
            "ok": False,
            "provider": "faster_whisper",
            "offline": True,
            "text": "",
            "error": str(exc),
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        }
