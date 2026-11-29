"""Unit tests for the `/usr/bin/say` fallback bug fix, dynamic long-audio afplay timeout,
incremental first-sentence chunker, streaming voice turn endpoint, and barge-in cancellation.
"""

from __future__ import annotations

import asyncio
import atexit
import base64
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient

_PYTEST_CHDB_DIR = tempfile.mkdtemp(prefix="plov_pytest_voice_stream_chdb_")
os.environ.setdefault("PLOV_CHDB_DIR", _PYTEST_CHDB_DIR)
os.environ.setdefault("PLOV_CHDB_PATH", _PYTEST_CHDB_DIR)
atexit.register(lambda: shutil.rmtree(_PYTEST_CHDB_DIR, ignore_errors=True))

ENGINE_DIR = Path(__file__).resolve().parent.parent
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

import server  # noqa: E402
from telemetry import TelemetryStore  # noqa: E402
from voice import (  # noqa: E402
    HybridVoiceDaemon,
    SentenceChunker,
    _compute_playback_timeout,
    _float32_pcm_to_wav_bytes,
    _wav_duration_seconds,
)


class _FakePhonon:
    sample_rate = 24000

    def __init__(self) -> None:
        self.calls: list[str] = []

    def synth(self, text: str) -> np.ndarray:
        self.calls.append(text)
        t = np.linspace(0.0, 0.04, 960, dtype=np.float32)
        return 0.1 * np.sin(2.0 * np.pi * 440.0 * t)


class _FakeInterruptibleProc:
    """Simulates a macOS `afplay` subprocess that exits with -15 when terminated."""

    def __init__(self, *, exit_code_on_finish: int = 0) -> None:
        self.returncode: int | None = None
        self.terminated: bool = False
        self._exit_code_on_finish = exit_code_on_finish
        self._done = asyncio.Event()

    def terminate(self) -> None:
        self.terminated = True
        if self.returncode is None:
            self.returncode = -15
        self._done.set()

    def finish(self) -> None:
        if self.returncode is None:
            self.returncode = self._exit_code_on_finish
        self._done.set()

    async def wait(self) -> int:
        await self._done.wait()
        assert self.returncode is not None
        return self.returncode


@pytest.mark.anyio
async def test_interrupt_stop_playback_never_calls_macos_say(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression test: interrupting an active Phonon utterance via stop_playback() must NEVER invoke /usr/bin/say."""
    monkeypatch.delenv("GRADIUM_API_KEY", raising=False)
    fake_phonon = _FakePhonon()
    daemon = HybridVoiceDaemon(mode="offline_phonon", enabled=True, phonon_factory=lambda: fake_phonon)

    say_calls: list[str] = []

    async def _forbid_say(text: str, **_kwargs: Any) -> Any:
        say_calls.append(text)
        raise AssertionError(f"/usr/bin/say must NEVER be called after Phonon interrupt (got: {text!r})")

    proc_started = asyncio.Event()
    active_proc = _FakeInterruptibleProc()

    async def _fake_create_subprocess_exec(*args: Any, **_kwargs: Any) -> _FakeInterruptibleProc:
        assert "afplay" in str(args[0])
        proc_started.set()
        return active_proc

    monkeypatch.setattr(daemon, "_play_macos_say", _forbid_say)
    monkeypatch.setattr(daemon, "_play_macos_say_outcome", _forbid_say)
    monkeypatch.setattr(HybridVoiceDaemon, "macos_say_available", property(lambda _self: True))
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(shutil, "which", lambda cmd: f"/usr/bin/{cmd}" if cmd in ("afplay", "say") else None)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", _fake_create_subprocess_exec)

    speak_task = asyncio.create_task(daemon.speak("Bib is explaining how local audio works.", play=True))
    await asyncio.wait_for(proc_started.wait(), timeout=2.0)

    # Simulate barge-in / user stop while afplay is mid-utterance.
    daemon.stop_playback()
    result = await asyncio.wait_for(speak_task, timeout=2.0)

    assert active_proc.terminated is True
    assert result["ok"] is True
    assert result["provider"] == "offline_phonon"
    assert result["played"] is False
    assert result["cancelled"] is True
    assert say_calls == []


@pytest.mark.anyio
async def test_barge_in_with_new_utterance_never_calls_macos_say(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Starting a second utterance while the first is playing cancels #1 cleanly with zero /usr/bin/say fallback."""
    monkeypatch.delenv("GRADIUM_API_KEY", raising=False)
    daemon = HybridVoiceDaemon(mode="offline_phonon", enabled=True, phonon_factory=lambda: _FakePhonon())

    say_calls: list[str] = []

    async def _forbid_say(text: str, **_kwargs: Any) -> Any:
        say_calls.append(text)
        return False

    procs: list[_FakeInterruptibleProc] = []
    first_started = asyncio.Event()
    second_started = asyncio.Event()

    async def _fake_create_subprocess_exec(*args: Any, **_kwargs: Any) -> _FakeInterruptibleProc:
        proc = _FakeInterruptibleProc()
        procs.append(proc)
        if len(procs) == 1:
            first_started.set()
        else:
            second_started.set()
            proc.finish()
        return proc

    monkeypatch.setattr(daemon, "_play_macos_say", _forbid_say)
    monkeypatch.setattr(daemon, "_play_macos_say_outcome", _forbid_say)
    monkeypatch.setattr(HybridVoiceDaemon, "macos_say_available", property(lambda _self: True))
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(shutil, "which", lambda cmd: f"/usr/bin/{cmd}" if cmd in ("afplay", "say") else None)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", _fake_create_subprocess_exec)

    first_task = asyncio.create_task(daemon.speak("First utterance that gets interrupted.", play=True))
    await asyncio.wait_for(first_started.wait(), timeout=2.0)

    second_result = await asyncio.wait_for(daemon.speak("Second fresh utterance.", play=True), timeout=2.0)
    first_result = await asyncio.wait_for(first_task, timeout=2.0)

    assert len(procs) == 2
    assert procs[0].terminated is True
    assert first_result["cancelled"] is True
    assert first_result["played"] is False
    assert second_result["played"] is True
    assert second_result["provider"] == "offline_phonon"
    assert say_calls == []


@pytest.mark.anyio
async def test_long_audio_has_no_20s_afplay_cutoff(monkeypatch: pytest.MonkeyPatch) -> None:
    """Long WAV utterances (>20s) receive a dynamic afplay timeout >= 120s and never cut off at 20s."""
    # Construct a 45-second silent WAV (8 kHz sample rate keeps memory tiny in unit test).
    wav_45s = _float32_pcm_to_wav_bytes(np.zeros(8000 * 45, dtype=np.float32), sample_rate=8000)
    assert _wav_duration_seconds(wav_45s) == pytest.approx(45.0, abs=0.1)
    assert _compute_playback_timeout(wav_45s) >= 120.0

    # Construct a 150-second WAV and verify timeout scales dynamically above duration + margin.
    wav_150s = _float32_pcm_to_wav_bytes(np.zeros(8000 * 150, dtype=np.float32), sample_rate=8000)
    assert _compute_playback_timeout(wav_150s) == pytest.approx(180.0, abs=0.5)

    daemon = HybridVoiceDaemon(mode="offline_phonon", enabled=True, phonon_factory=lambda: _FakePhonon())
    observed_timeouts: list[float | None] = []
    real_wait_for = asyncio.wait_for

    async def _spy_wait_for(awaitable: Any, timeout: float | None = None) -> Any:
        observed_timeouts.append(timeout)
        return await real_wait_for(awaitable, timeout=timeout)

    async def _fake_exec(*_args: Any, **_kwargs: Any) -> _FakeInterruptibleProc:
        proc = _FakeInterruptibleProc(exit_code_on_finish=0)
        proc.finish()
        return proc

    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(shutil, "which", lambda cmd: "/usr/bin/afplay" if cmd == "afplay" else None)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", _fake_exec)
    monkeypatch.setattr(asyncio, "wait_for", _spy_wait_for)

    outcome = await daemon._play_wav_bytes(wav_150s)
    assert outcome == "played"
    assert observed_timeouts and observed_timeouts[-1] is not None
    assert observed_timeouts[-1] >= 180.0


def test_sentence_chunker_splits_first_sentence_and_preserves_decimals() -> None:
    chunker = SentenceChunker()
    tokens = [
        "Hey",
        " there!",
        " Qwen3.5",
        " runs",
        " at",
        " 3.5",
        "x speed",
        " with Dr.",
        " Smith.",
        " Want",
        " more?",
        "\nSure thing",
    ]
    emitted: list[str] = []
    for tok in tokens:
        emitted.extend(chunker.feed(tok))
    emitted.extend(chunker.flush())

    assert emitted[0] == "Hey there!"
    assert emitted[1] == "Qwen3.5 runs at 3.5x speed with Dr. Smith."
    # Short sentences are held and merged so the voice never gets a two-word fragment alone.
    assert emitted[2] == "Want more? Sure thing"
    assert len(emitted) == 3


@pytest.mark.anyio
async def test_streaming_voice_turn_synthesizes_first_sentence_before_llm_finishes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """First sentence must dispatch to Phonon TTS immediately while later LLM tokens are still streaming."""
    monkeypatch.delenv("GRADIUM_API_KEY", raising=False)
    fake_phonon = _FakePhonon()
    daemon = HybridVoiceDaemon(mode="offline_phonon", enabled=True, phonon_factory=lambda: fake_phonon)
    test_store = TelemetryStore(db_dir=tmp_path / "stream_turn_chdb", database="plov_test_stream_turn")

    first_sentence_played = asyncio.Event()
    played_order: list[str] = []

    async def _fake_play_wav(
        wav_bytes: bytes,
        *,
        expected_gen: int | None = None,
        stop_existing: bool = True,
        on_started: Any = None,
    ) -> str:
        if on_started is not None:
            on_started()
        played_order.append(f"wav:{len(wav_bytes)}")
        first_sentence_played.set()
        return "played"

    monkeypatch.setattr(daemon, "_play_wav_bytes", _fake_play_wav)
    monkeypatch.setattr(server, "voice_daemon", daemon)
    monkeypatch.setattr(server, "telemetry_store", test_store)

    second_sentence_started_after_first_audio = False

    async def _fake_token_stream(*_args: Any, **_kwargs: Any):
        nonlocal second_sentence_started_after_first_audio
        for tok in ["Sure, ", "I am ", "Bib!"]:
            yield tok
            await asyncio.sleep(0.005)
        # Prove first sentence hits Phonon playback BEFORE the second sentence is even emitted.
        await asyncio.wait_for(first_sentence_played.wait(), timeout=2.0)
        second_sentence_started_after_first_audio = True
        for tok in [" Running ", "100% ", "offline."]:
            yield tok

    monkeypatch.setattr(server, "iter_local_voice_tokens", _fake_token_stream)

    try:
        with TestClient(server.app) as client:
            resp = client.post(
                "/api/voice/stream-turn",
                json={"prompt": "Who are you?", "stream": True, "play": True},
            )
            assert resp.status_code == 200
            assert "text/event-stream" in resp.headers.get("content-type", "")

            events = [
                json.loads(line[5:].strip())
                for line in resp.text.splitlines()
                if line.startswith("data:")
            ]
            event_types = [evt["type"] for evt in events]
            assert "start" in event_types
            assert "sentence" in event_types
            assert "done" in event_types

            done_evt = [evt for evt in events if evt["type"] == "done"][-1]
            assert done_evt["ok"] is True
            assert done_evt["sentences"] == ["Sure, I am Bib!", "Running 100% offline."]
            assert done_evt["first_audio_ms"] is not None
            assert done_evt["provider"] == "offline_phonon"
            assert second_sentence_started_after_first_audio is True
            assert fake_phonon.calls[0] == "Sure, I am Bib!"

            # /api/voice/stop cleanly interrupts playback
            stop_resp = client.post("/api/voice/stop")
            assert stop_resp.status_code == 200
            assert stop_resp.json()["stopped"] is True
    finally:
        test_store.close()


def test_voice_transcribe_endpoint_accepts_wav_and_json(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    daemon = HybridVoiceDaemon(mode="offline_phonon", enabled=True, phonon_factory=lambda: _FakePhonon())

    async def _fake_whisper(audio_bytes: bytes, *, language: str = "auto", timeout_sec: float = 15.0) -> dict[str, Any]:
        return {
            "ok": True,
            "provider": "whisper_cpp",
            "offline": True,
            "text": f"heard {len(audio_bytes)} bytes ({language})",
            "latency_ms": 42.0,
        }

    monkeypatch.setattr(daemon, "transcribe_local_whisper", _fake_whisper)
    monkeypatch.setattr(server, "voice_daemon", daemon)

    wav = _float32_pcm_to_wav_bytes(np.zeros(1600, dtype=np.float32), sample_rate=16000)
    with TestClient(server.app) as client:
        raw_resp = client.post("/api/voice/transcribe?language=en", content=wav, headers={"Content-Type": "audio/wav"})
        assert raw_resp.status_code == 200
        assert raw_resp.json()["ok"] is True
        assert raw_resp.json()["provider"] == "whisper_cpp"
        assert str(len(wav)) in raw_resp.json()["text"]

        json_resp = client.post(
            "/api/voice/transcribe",
            json={"audio_b64": base64.b64encode(wav).decode("ascii"), "sample_rate": 16000, "language": "en"},
        )
        assert json_resp.status_code == 200
        assert json_resp.json()["ok"] is True


def test_streamed_gradium_wav_gets_real_sizes() -> None:
    """Gradium streams WAV with 0xFFFFFFFF sizes; the returned WAV must report its real length."""
    import io
    import wave

    import voice as voice_module

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(48000)
        wf.writeframes(b"\x01\x00" * 4800)
    good = buf.getvalue()
    streamed = good[:4] + b"\xff\xff\xff\xff" + good[8:40] + b"\xff\xff\xff\xff" + good[44:]
    with wave.open(io.BytesIO(voice_module._rewrap_streamed_wav(streamed))) as wf:
        assert (wf.getframerate(), wf.getnframes()) == (48000, 4800)
