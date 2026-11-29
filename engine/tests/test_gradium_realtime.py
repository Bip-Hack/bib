"""Gradium Realtime TTS/ASR wire protocol against a fake websocket (no network).

Pins the fixes verified live against wss://api.gradium.ai on 2026-11-29:
- TTS asks for raw `pcm` and wraps it in a WAV header at `ready.sample_rate` (48 kHz),
  instead of passing through streamed WAV with placeholder RIFF/data sizes.
- ASR sends the required `json_config.language`, puts the sample rate in `input_format`
  (no `sample_rate` setup field), sends 80 ms chunks, and joins `text` messages.
- Any Gradium error falls back to offline Phonon.
"""

from __future__ import annotations

import asyncio
import base64
import io
import json
import sys
import wave
from pathlib import Path
from typing import Any, Callable

import numpy as np
import pytest

ENGINE_DIR = Path(__file__).resolve().parent.parent
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

import voice  # noqa: E402
from voice import HybridVoiceDaemon, _wav_duration_seconds  # noqa: E402

Responder = Callable[[dict[str, Any]], list[dict[str, Any]]]


class FakeGradiumSocket:
    """Replies to each client message with whatever the responder scripts."""

    def __init__(self, respond: Responder) -> None:
        self.sent: list[dict[str, Any]] = []
        self._inbox: asyncio.Queue[str] = asyncio.Queue()
        self._respond = respond

    async def send(self, raw: str) -> None:
        msg = json.loads(raw)
        self.sent.append(msg)
        for reply in self._respond(msg):
            self._inbox.put_nowait(json.dumps(reply))

    async def recv(self) -> str:
        return await self._inbox.get()

    def __await__(self):  # TTS awaits websockets.connect() directly (it keeps a spare socket)
        async def _self() -> FakeGradiumSocket:
            return self

        return _self().__await__()

    async def close(self) -> None:
        return None

    async def __aenter__(self) -> FakeGradiumSocket:
        return self

    async def __aexit__(self, *exc: object) -> bool:
        return False


class FakeWebsockets:
    def __init__(self, respond: Responder) -> None:
        self.respond = respond
        self.url = ""
        self.connect_kwargs: dict[str, Any] = {}
        self.socket: FakeGradiumSocket | None = None

    def connect(self, url: str, **kwargs: Any) -> FakeGradiumSocket:
        self.url = url
        self.connect_kwargs = kwargs
        self.socket = FakeGradiumSocket(self.respond)
        return self.socket


class FakePhonon:
    sample_rate = 24000

    def synth(self, text: str) -> np.ndarray:
        return np.zeros(2400, dtype=np.float32)


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


@pytest.fixture
def daemon(monkeypatch: pytest.MonkeyPatch) -> HybridVoiceDaemon:
    monkeypatch.setenv("GRADIUM_API_KEY", "test-key")
    return HybridVoiceDaemon(mode="auto", enabled=True, phonon_factory=FakePhonon)


def test_tts_streams_wav_and_returns_real_sizes(
    daemon: HybridVoiceDaemon, monkeypatch: pytest.MonkeyPatch
) -> None:
    pcm_a = np.arange(3840, dtype="<i2").tobytes()
    pcm_b = np.arange(1920, dtype="<i2").tobytes()
    header = io.BytesIO()
    with wave.open(header, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(48000)
        wf.writeframes(b"")
    # Gradium streams WAV with placeholder RIFF/data sizes, split across audio frames.
    head = bytearray(header.getvalue())
    head[4:8] = head[40:44] = bytes([0xFF] * 4)

    def respond(msg: dict[str, Any]) -> list[dict[str, Any]]:
        if msg["type"] == "setup":
            return [{"type": "ready", "request_id": "req_1", "sample_rate": 48000, "frame_size": 3840}]
        if msg["type"] == "end_of_stream":
            return [
                {"type": "audio", "audio": _b64(bytes(head) + pcm_a), "start_s": 0.0, "stop_s": 0.08},
                {"type": "text", "text": "Hello", "start_s": 0.0, "stop_s": 0.1},
                {"type": "audio", "audio": _b64(pcm_b), "start_s": 0.08, "stop_s": 0.12},
                {"type": "end_of_stream"},
            ]
        return []

    fake = FakeWebsockets(respond)
    monkeypatch.setattr(voice, "websockets", fake)

    wav_bytes = asyncio.run(daemon._synth_gradium_realtime("Hello."))

    assert fake.url == voice.GRADIUM_TTS_WS_URL
    assert fake.connect_kwargs["additional_headers"] == {"x-api-key": "test-key"}
    assert fake.socket is not None
    setup, text_msg, eos = fake.socket.sent
    # WAV, so the Windows live player can start on the first chunk from its header.
    assert setup["type"] == "setup" and setup["output_format"] == "wav"
    assert text_msg == {"type": "text", "text": "Hello."}
    assert eos == {"type": "end_of_stream"}

    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        assert wf.getframerate() == 48000
        assert wf.getnchannels() == 1 and wf.getsampwidth() == 2
        assert wf.readframes(wf.getnframes()) == pcm_a + pcm_b
    # Real header sizes, so duration and the playback timeout are correct (not ~44,739 s).
    assert int.from_bytes(wav_bytes[4:8], "little") == len(wav_bytes) - 8
    assert _wav_duration_seconds(wav_bytes) == pytest.approx(5760 / 48000)


def test_tts_error_falls_back_to_phonon(daemon: HybridVoiceDaemon, monkeypatch: pytest.MonkeyPatch) -> None:
    def respond(msg: dict[str, Any]) -> list[dict[str, Any]]:
        if msg["type"] == "setup":
            return [{"type": "error", "message": "Invalid or expired API key", "code": 1008}]
        return []

    monkeypatch.setattr(voice, "websockets", FakeWebsockets(respond))

    with pytest.raises(RuntimeError, match="Invalid or expired API key"):
        asyncio.run(daemon._synth_gradium_realtime("Hello."))

    for mode in ("auto", "online_gradium"):
        daemon.set_mode(mode)  # type: ignore[arg-type]
        res = asyncio.run(daemon.speak("Fallback check.", play=False))
        assert res["provider"] == "offline_phonon"
        assert "online_gradium_fallback: gradium_error" in res["fallback_reason"]


def _asr_responder(transcript: list[str]) -> Responder:
    def respond(msg: dict[str, Any]) -> list[dict[str, Any]]:
        if msg["type"] == "setup":
            return [{"type": "ready", "request_id": "req_2", "sample_rate": 24000, "delay_in_frames": 10}]
        if msg["type"] == "audio":
            return [{"type": "step", "vad": [{"horizon_s": 0.5, "inactivity_prob": 0.1}], "step_idx": 0}]
        if msg["type"] == "end_of_stream":
            replies: list[dict[str, Any]] = []
            for idx, piece in enumerate(transcript):
                replies.append({"type": "text", "text": piece, "start_s": float(idx), "stream_id": 0})
                replies.append({"type": "end_text", "stop_s": float(idx) + 0.5, "stream_id": 0})
            replies.append({"type": "end_of_stream"})
            return replies
        return []

    return respond


@pytest.mark.parametrize(
    ("sample_rate", "input_format"),
    [(24000, "pcm"), (16000, "pcm_16000"), (48000, "pcm_48000")],
)
def test_asr_setup_language_rate_and_chunks(
    daemon: HybridVoiceDaemon,
    monkeypatch: pytest.MonkeyPatch,
    sample_rate: int,
    input_format: str,
) -> None:
    fake = FakeWebsockets(_asr_responder(["open the settings", " window."]))
    monkeypatch.setattr(voice, "websockets", fake)
    chunk_bytes = sample_rate * 2 * 80 // 1000
    audio = bytes(chunk_bytes * 3 + 10)

    res = asyncio.run(daemon.transcribe_gradium_asr(audio, sample_rate=sample_rate))

    assert res["ok"] is True, res
    assert res["provider"] == "gradium_realtime_asr" and res["offline"] is False
    assert res["text"] == "open the settings window."
    assert fake.url == voice.GRADIUM_ASR_WS_URL
    assert fake.socket is not None
    sent = fake.socket.sent
    setup = sent[0]
    assert setup == {
        "type": "setup",
        "model_name": "default",
        "input_format": input_format,
        "json_config": {"language": "en"},
    }
    audio_msgs = [m for m in sent if m["type"] == "audio"]
    assert [len(base64.b64decode(m["audio"])) for m in audio_msgs] == [chunk_bytes] * 3 + [10]
    assert sent[-1] == {"type": "end_of_stream"}


def test_asr_auto_language_maps_to_any(daemon: HybridVoiceDaemon, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeWebsockets(_asr_responder(["hallo"]))
    monkeypatch.setattr(voice, "websockets", fake)

    res = asyncio.run(daemon.transcribe_gradium_asr(bytes(3840), language="auto"))

    assert res["ok"] is True
    assert fake.socket is not None
    assert fake.socket.sent[0]["json_config"] == {"language": "any"}


def test_asr_unsupported_rate_never_connects(daemon: HybridVoiceDaemon, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeWebsockets(_asr_responder([]))
    monkeypatch.setattr(voice, "websockets", fake)

    res = asyncio.run(daemon.transcribe_gradium_asr(bytes(100), sample_rate=11025))

    assert res["ok"] is False
    assert "unsupported_sample_rate" in res["error"]
    assert fake.socket is None


def test_asr_error_message_returns_not_ok(daemon: HybridVoiceDaemon, monkeypatch: pytest.MonkeyPatch) -> None:
    def respond(msg: dict[str, Any]) -> list[dict[str, Any]]:
        if msg["type"] == "setup":
            return [{"type": "ready", "request_id": "req_3"}]
        if msg["type"] == "end_of_stream":
            return [{"type": "error", "message": "Internal error", "code": 1011}]
        return []

    monkeypatch.setattr(voice, "websockets", FakeWebsockets(respond))

    res = asyncio.run(daemon.transcribe_gradium_asr(bytes(3840)))

    assert res["ok"] is False
    assert res["error"] == "Internal error"
