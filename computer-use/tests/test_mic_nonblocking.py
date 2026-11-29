"""v1.0.2: opening the microphone never blocks the daemon's event loop.

On mbp (08:41 --stage) the wake-word mic opened on the asyncio loop; while the macOS Microphone prompt was pending,
CoreAudio blocked Pa_OpenStream in semaphore_wait and Bip answered nothing (voice, typed, Command Bar). The open now
runs on a daemon thread with a timeout, the daemon keeps serving, and the mic comes up once the open returns.
"""

from __future__ import annotations

import asyncio
import pathlib
import tempfile
import threading
import time
from typing import Any

import pytest

from core.daemon import BipDaemon
from core.telemetry import TelemetryStore
from core.voice import LiveAudioController, OfflineSTT, WakeWordEngine


class _BlockingStream:
    """Fake sounddevice.InputStream whose constructor blocks like Pa_OpenStream on a pending TCC prompt."""

    opened: list[_BlockingStream] = []

    def __init__(self, release: threading.Event, block_sec: float, **kwargs: Any) -> None:
        release.wait(timeout=block_sec)  # up to 10 s, or until the "user" clicks Allow
        self.kwargs = kwargs
        self.started = False
        self.closed = False
        _BlockingStream.opened.append(self)

    def start(self) -> None:
        self.started = True

    def stop(self) -> None:
        self.started = False

    def close(self) -> None:
        self.closed = True


def _controller(factory: Any, logs: list[str], ready: list[bool], **kw: Any) -> LiveAudioController:
    async def _noop(_t: str, _ms: float) -> None:
        return None

    return LiveAudioController(
        wake_engine=WakeWordEngine(enabled=True, vad_fn=lambda _f, _sr: 0.0),
        stt=OfflineSTT(vad_fn=lambda _f, _sr: 0.0, transcribe_fn=lambda _a, **_k: {"text": ""}),
        on_transcript=_noop,
        on_log=logs.append,
        input_stream_factory=factory,
        on_mic_ready=lambda: ready.append(True),
        **kw,
    )


@pytest.mark.asyncio
async def test_text_turn_completes_while_the_mic_open_blocks_and_the_mic_comes_up_after() -> None:
    _BlockingStream.opened.clear()
    release = threading.Event()
    logs: list[str] = []
    ready: list[bool] = []
    ctrl = _controller(
        lambda **kw: _BlockingStream(release, 10.0, **kw), logs, ready, open_timeout_sec=0.2, retry_interval_sec=0.05
    )
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="bip-mic-"))
    telemetry = TelemetryStore(db_path=tmp / "t.db")
    daemon = BipDaemon(socket_path=tmp / "ui.sock", telemetry=telemetry, offline=True)

    t0 = time.perf_counter()
    started = await ctrl.start()  # returns after the open timeout, the open keeps blocking on its thread
    assert started is False and ctrl.mic_active is False
    assert time.perf_counter() - t0 < 1.0
    assert sum("waiting for permission" in line for line in logs) == 1

    # A text_command turn runs on the same loop while the open is still blocked.
    t1 = time.perf_counter()
    res = await asyncio.wait_for(daemon.handle_utterance("tell me a joke", refresh_context=False), timeout=5.0)
    assert res["turn_id"]
    assert time.perf_counter() - t1 < 1.0
    # The loop stays responsive through several open timeouts and logs "waiting" only once.
    beats = 0
    for _ in range(10):
        await asyncio.sleep(0.05)
        beats += 1
    assert beats == 10 and not ctrl.mic_active
    assert sum("waiting for permission" in line for line in logs) == 1
    assert len(_BlockingStream.opened) == 0  # never stacked a second open behind the blocked one

    release.set()  # the user clicks Allow
    for _ in range(100):
        if ctrl.mic_active:
            break
        await asyncio.sleep(0.02)
    assert ctrl.mic_active is True and ready == [True]
    assert len(_BlockingStream.opened) == 1 and _BlockingStream.opened[0].started
    await ctrl.stop()
    assert _BlockingStream.opened[0].closed


@pytest.mark.asyncio
async def test_a_failing_open_retries_in_the_background_until_it_opens() -> None:
    attempts = {"n": 0}
    logs: list[str] = []
    ready: list[bool] = []

    class _Stream:
        def start(self) -> None:
            return None

        def stop(self) -> None:
            return None

        def close(self) -> None:
            return None

    def factory(**_kw: Any) -> Any:
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise OSError("Microphone permission denied")
        return _Stream()

    ctrl = _controller(factory, logs, ready, open_timeout_sec=0.5, retry_interval_sec=0.02)
    assert await ctrl.start() is False
    for _ in range(200):
        if ctrl.mic_active:
            break
        await asyncio.sleep(0.01)
    assert ctrl.mic_active and ready == [True] and attempts["n"] == 3
    assert sum("waiting for permission" in line for line in logs) == 1
    await ctrl.stop()


@pytest.mark.asyncio
async def test_stop_cancels_the_background_retry() -> None:
    release = threading.Event()
    ctrl = _controller(lambda **kw: _BlockingStream(release, 10.0, **kw), [], [], open_timeout_sec=0.05)
    assert await ctrl.start() is False
    await ctrl.stop()
    release.set()
    await asyncio.sleep(0.1)
    assert ctrl.mic_active is False
