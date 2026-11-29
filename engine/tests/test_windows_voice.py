"""Windows voice path, mocked so it runs without a mic, speaker or network.

Covers backend selection (whisper.cpp discovery, live playback gate), the streamed WAV
parser, first-chunk playback and barge-in in `voice_windows.LiveAudio`, and a full
`speak()` through the streaming session with a fake Gradium stream.
"""

from __future__ import annotations

import asyncio
import io
import shutil
import struct
import sys
import time
import wave
from typing import Any

import pytest

try:
    from engine import voice, voice_windows
except ImportError:  # run from engine/
    import voice  # type: ignore[no-redef]
    import voice_windows  # type: ignore[no-redef]


def _streamed_wav(seconds: float = 0.2, rate: int = 48000) -> bytes:
    """A Gradium-style WAV: header with an "unknown" 0xFFFFFFFF data size, then PCM."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x01\x00" * int(seconds * rate))
    data = bytearray(buf.getvalue())
    data[40:44] = struct.pack("<I", 0xFFFFFFFF)
    return bytes(data)


class _FakeStream:
    latency = 0.01

    def __init__(self) -> None:
        self.written = 0
        self.aborted = False
        self.closed = False

    def write(self, data: bytes) -> None:
        self.written += len(data)
        time.sleep(0.001)

    def abort(self) -> None:
        self.aborted = True

    def close(self) -> None:
        self.closed = True


@pytest.fixture
def fake_stream(monkeypatch: pytest.MonkeyPatch) -> list[_FakeStream]:
    streams: list[_FakeStream] = []

    def _open(_rate: int, _channels: int, _width: int) -> _FakeStream:
        streams.append(_FakeStream())
        return streams[-1]

    monkeypatch.setattr(voice_windows.LiveAudio, "_open_stream", staticmethod(_open))
    return streams


def test_parse_wav_header_waits_for_full_header_and_ignores_unknown_size() -> None:
    wav = _streamed_wav()
    assert voice_windows.parse_wav_header(wav[:30]) is None
    assert voice_windows.parse_wav_header(wav[:44]) == (48000, 1, 2, 44)
    with pytest.raises(ValueError):
        voice_windows.parse_wav_header(b"OggS" + b"\x00" * 40)


def test_live_audio_plays_from_first_chunk_in_order(fake_stream: list[_FakeStream]) -> None:
    wav = _streamed_wav(0.2)
    live = voice_windows.LiveAudio()
    for off in range(0, len(wav), 1000):  # header split across chunks, like the socket does
        live.feed(wav[off:off + 1000], "online_gradium")
    live.close()
    first: list[float] = []
    assert live.play_blocking(lambda: False, on_first_audio=lambda: first.append(1.0)) is True
    assert first == [1.0]
    assert fake_stream[0].written == len(wav) - 44
    assert live.provider == "online_gradium" and live.first_chunk_ms is not None
    assert voice_windows.ms_since_audio() < 1000


def test_live_audio_barge_in_aborts_mid_sentence(fake_stream: list[_FakeStream]) -> None:
    live = voice_windows.LiveAudio()
    live.feed(_streamed_wav(2.0), "online_gradium")
    live.close()
    writes = {"n": 0}

    def _cancelled() -> bool:
        writes["n"] += 1
        return writes["n"] > 5  # user pressed push-to-talk after ~5 slices (100 ms)

    assert live.play_blocking(_cancelled) is False
    assert fake_stream[0].aborted and fake_stream[0].closed
    assert fake_stream[0].written < len(_streamed_wav(2.0)) // 4


def test_live_audio_without_audio_reports_failure(fake_stream: list[_FakeStream]) -> None:
    live = voice_windows.LiveAudio()
    live.close()
    assert live.play_blocking(lambda: False) is False
    assert fake_stream == []


def test_whisper_cpp_discovery_on_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.delenv("PLOV_WHISPER_SERVER_BIN", raising=False)
    monkeypatch.setattr(shutil, "which", lambda _name: None)
    monkeypatch.setattr(
        voice_windows, "find_whisper_cpp_binary", lambda name: rf"C:\cache\plov-bin\whisper\Release\{name}.exe"
    )
    assert voice.discover_whisper_server().endswith("whisper-server.exe")
    assert voice.discover_whisper_cli()[0].endswith("whisper-cli.exe")


def test_live_playback_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    daemon = voice.HybridVoiceDaemon(mode="offline_phonon", enabled=True)
    monkeypatch.setattr(sys, "platform", "win32")
    assert daemon.live_playback is True
    monkeypatch.setattr(daemon, "_play_wav_bytes", lambda *a, **k: None)
    assert daemon.live_playback is False  # tests / custom sinks keep the whole-WAV path
    monkeypatch.setattr(sys, "platform", "darwin")
    assert voice.HybridVoiceDaemon(mode="offline_phonon").live_playback is False


def _gradium_daemon(monkeypatch: pytest.MonkeyPatch, seconds: float) -> voice.HybridVoiceDaemon:
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("GRADIUM_API_KEY", "test-key-not-real")
    daemon = voice.HybridVoiceDaemon(mode="auto", enabled=True)

    async def _fake_gradium(text: str, *, timeout_sec: float = 8.0, on_audio: Any = None) -> bytes:
        wav = _streamed_wav(seconds)
        for off in range(0, len(wav), 4800):
            if on_audio is not None:
                on_audio(wav[off:off + 4800])
            await asyncio.sleep(0.002)  # frames trickle in like the WebSocket
        return wav

    monkeypatch.setattr(daemon, "_synth_gradium_realtime", _fake_gradium)
    return daemon


@pytest.mark.anyio
async def test_speak_streams_gradium_and_reports_first_audio(
    monkeypatch: pytest.MonkeyPatch, fake_stream: list[_FakeStream]
) -> None:
    daemon = _gradium_daemon(monkeypatch, 0.1)
    res = await daemon.speak("Sure, the Downloads folder is right here. It is on the left.", play=True)
    assert res["provider"] == "online_gradium"
    assert res["played"] is True and res["cancelled"] is False
    assert res["first_audio_ms"] is not None and res["first_audio_ms"] < res["latency_ms"]
    assert len(fake_stream) >= 1 and all(s.closed for s in fake_stream)
    assert daemon.speaking is False


@pytest.mark.anyio
async def test_stop_playback_barges_in_on_streaming_speech(
    monkeypatch: pytest.MonkeyPatch, fake_stream: list[_FakeStream]
) -> None:
    daemon = _gradium_daemon(monkeypatch, 3.0)
    task = asyncio.ensure_future(daemon.speak("This is a long answer you will interrupt.", play=True))
    for _ in range(500):  # up to 2.5 s: a cold first run spends over 1 s warming the audio thread
        if fake_stream and fake_stream[0].written:
            break
        await asyncio.sleep(0.005)
    t0 = time.perf_counter()
    daemon.stop_playback()
    res = await asyncio.wait_for(task, timeout=2.0)
    assert res["cancelled"] is True
    for _ in range(100):  # the audio thread notices within one 20 ms slice
        if fake_stream[0].aborted:
            break
        await asyncio.sleep(0.005)
    assert fake_stream[0].aborted
    assert time.perf_counter() - t0 < 0.5
