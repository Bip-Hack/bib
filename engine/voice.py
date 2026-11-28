"""Gradium Hybrid Voice Daemon (Offline Phonon `ptts` + Online Gradium Realtime WS API).

- Offline mode (default in Airplane Mode): preloads local Gradium Phonon (`ptts`,
  `gradium/phonon-31m-en`, Apache 2.0) in-process so warm synthesis runs locally
  with zero internet and plays via macOS `afplay` or returns WAV bytes.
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

VoiceMode = Literal["auto", "offline_phonon", "online_gradium"]

GRADIUM_TTS_WS_URL = os.environ.get("GRADIUM_TTS_WS_URL", "wss://api.gradium.ai/api/speech/tts")
GRADIUM_ASR_WS_URL = os.environ.get("GRADIUM_ASR_WS_URL", "wss://api.gradium.ai/api/speech/asr")
DEFAULT_GRADIUM_VOICE_ID = os.environ.get("GRADIUM_VOICE_ID", "YTpq7expH9539ERJ")
DEFAULT_GRADIUM_MODEL = os.environ.get("GRADIUM_TTS_MODEL", "default")
DEFAULT_PHONON_MODEL = "gradium/phonon-31m-en"
DEFAULT_SAMPLE_RATE = 24000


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
        self._phonon_error: str | None = None
        self._last_provider: str = "offline_phonon"
        self._last_latency_ms: float | None = None
        self._bg_tasks: set[asyncio.Task[Any]] = set()
        self._active_proc: asyncio.subprocess.Process | None = None
        self._speaking: bool = False
        self._on_speaking_change = on_speaking_change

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
        return sys.platform == "darwin" and shutil.which("say") is not None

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

    def stop_playback(self) -> None:
        """Stop any currently playing macOS TTS audio subprocess immediately."""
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

    def get_status(self) -> dict[str, Any]:
        if self.mode == "offline_phonon":
            active = "offline_phonon"
        elif self.mode == "online_gradium":
            active = "online_gradium" if self.online_configured else "offline_phonon"
        else:
            active = "online_gradium" if self.online_configured else "offline_phonon"

        return {
            "mode": self.mode,
            "enabled": self.enabled,
            "voice_enabled": self.enabled,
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
        waveform = model.synth(text)
        return _float32_pcm_to_wav_bytes(waveform, sample_rate=sample_rate)

    # ------------------------------------------------------------------
    # Online Gradium Realtime Voice API (TTS & ASR)
    # ------------------------------------------------------------------

    async def _synth_gradium_realtime(
        self,
        text: str,
        *,
        timeout_sec: float = 8.0,
    ) -> bytes:
        api_key = self.api_key
        if not api_key:
            raise RuntimeError("gradium_api_key_unconfigured")
        if websockets is None:
            raise RuntimeError("websockets_package_unavailable")

        voice_id = os.environ.get("GRADIUM_VOICE_ID", DEFAULT_GRADIUM_VOICE_ID)
        model_name = os.environ.get("GRADIUM_TTS_MODEL", DEFAULT_GRADIUM_MODEL)

        async with websockets.connect(
            GRADIUM_TTS_WS_URL,
            additional_headers={"x-api-key": api_key},
            open_timeout=min(timeout_sec, 4.0),
            close_timeout=2.0,
        ) as ws:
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
            ready_msg = json.loads(ready_raw) if isinstance(ready_raw, str) else {}
            if ready_msg.get("type") == "error":
                raise RuntimeError(f"gradium_error: {ready_msg.get('message', ready_msg)}")

            await ws.send(json.dumps({"type": "text", "text": text}))
            await ws.send(json.dumps({"type": "end_of_stream"}))

            chunks: list[bytes] = []
            while True:
                raw_frame = await asyncio.wait_for(ws.recv(), timeout=timeout_sec)
                if isinstance(raw_frame, bytes):
                    chunks.append(raw_frame)
                    continue
                msg = json.loads(raw_frame)
                msg_type = msg.get("type")
                if msg_type == "audio" and msg.get("audio"):
                    chunks.append(base64.b64decode(msg["audio"]))
                elif msg_type == "end_of_stream":
                    break
                elif msg_type == "error":
                    raise RuntimeError(f"gradium_stream_error: {msg.get('message', msg)}")

        audio_bytes = b"".join(chunks)
        if not audio_bytes:
            raise RuntimeError("gradium_empty_audio")
        if _is_wav_bytes(audio_bytes):
            return audio_bytes
        return _pcm16_to_wav_bytes(audio_bytes, sample_rate=DEFAULT_SAMPLE_RATE)

    async def transcribe_gradium_asr(
        self,
        audio_pcm_bytes: bytes,
        *,
        sample_rate: int = 24000,
        timeout_sec: float = 10.0,
    ) -> dict[str, Any]:
        """Transcribe audio via Gradium Realtime ASR WebSocket (`wss://api.gradium.ai/api/speech/asr`)."""
        api_key = self.api_key
        if not api_key or websockets is None:
            return {
                "ok": False,
                "provider": "gradium_realtime_asr",
                "offline": True,
                "text": "",
                "error": "gradium_api_key_unconfigured",
            }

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
                            "input_format": "pcm",
                            "sample_rate": sample_rate,
                        }
                    )
                )
                await asyncio.wait_for(ws.recv(), timeout=timeout_sec)

                chunk_size = 3840
                for idx in range(0, len(audio_pcm_bytes), chunk_size):
                    chunk = audio_pcm_bytes[idx : idx + chunk_size]
                    await ws.send(
                        json.dumps({"type": "audio", "audio": base64.b64encode(chunk).decode("ascii")})
                    )
                await ws.send(json.dumps({"type": "end_of_stream"}))

                pieces: list[str] = []
                while True:
                    raw_frame = await asyncio.wait_for(ws.recv(), timeout=timeout_sec)
                    if isinstance(raw_frame, bytes):
                        continue
                    msg = json.loads(raw_frame)
                    msg_type = msg.get("type")
                    if msg_type == "text" and msg.get("text"):
                        pieces.append(str(msg["text"]))
                    elif msg_type == "end_of_stream":
                        break
                    elif msg_type == "error":
                        raise RuntimeError(str(msg.get("message", msg)))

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

    async def _play_wav_bytes(self, wav_bytes: bytes) -> bool:
        if not wav_bytes or sys.platform != "darwin":
            return False
        afplay_bin = shutil.which("afplay")
        if not afplay_bin:
            return False

        self.stop_playback()
        tmp_path: str | None = None
        proc: asyncio.subprocess.Process | None = None
        try:
            with tempfile.NamedTemporaryFile(prefix="plov-tts-", suffix=".wav", delete=False) as tf:
                tf.write(wav_bytes)
                tmp_path = tf.name
            self._set_speaking(True)
            proc = await asyncio.create_subprocess_exec(
                afplay_bin,
                tmp_path,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            self._active_proc = proc
            await asyncio.wait_for(proc.wait(), timeout=20.0)
            return proc.returncode == 0
        except Exception:
            if proc is not None and proc.returncode is None:
                try:
                    proc.terminate()
                except Exception:
                    pass
            return False
        finally:
            if self._active_proc is proc:
                self._active_proc = None
                self._set_speaking(False)
            if tmp_path:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass

    async def _play_macos_say(self, text: str) -> bool:
        """Reliable macOS native TTS fallback via `/usr/bin/say` when Phonon or afplay is unavailable."""
        if not text or sys.platform != "darwin":
            return False
        say_bin = shutil.which("say")
        if not say_bin:
            return False

        self.stop_playback()
        proc: asyncio.subprocess.Process | None = None
        try:
            self._set_speaking(True)
            proc = await asyncio.create_subprocess_exec(
                say_bin,
                text,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            self._active_proc = proc
            await asyncio.wait_for(proc.wait(), timeout=20.0)
            return proc.returncode == 0
        except Exception:
            if proc is not None and proc.returncode is None:
                try:
                    proc.terminate()
                except Exception:
                    pass
            return False
        finally:
            if self._active_proc is proc:
                self._active_proc = None
                self._set_speaking(False)

    async def speak(
        self,
        text: str,
        *,
        play: bool = True,
        return_audio: bool = False,
    ) -> dict[str, Any]:
        """Synthesize speech using configured hybrid routing and play via afplay (with macOS `say` fallback)."""
        cleaned = (text or "").strip()
        if not cleaned:
            return {
                "ok": True,
                "provider": "none",
                "latency_ms": 0.0,
                "offline": True,
                "mode": self.mode,
                "played": False,
                "audio_bytes_len": 0,
            }

        t0 = time.perf_counter()
        provider = "offline_phonon"
        offline = True
        fallback_reason: str | None = None
        wav_bytes = b""

        try_online = self.online_configured and (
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
        if play:
            if provider != "offline_fallback":
                played = await self._play_wav_bytes(wav_bytes)
            if not played and self.macos_say_available:
                played = await self._play_macos_say(cleaned)
                if played and provider == "offline_fallback":
                    provider = "macos_say"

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
            "audio_bytes_len": len(wav_bytes),
        }
        if fallback_reason:
            result["fallback_reason"] = fallback_reason
        if return_audio:
            result["audio_wav_b64"] = base64.b64encode(wav_bytes).decode("ascii")
        return result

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
