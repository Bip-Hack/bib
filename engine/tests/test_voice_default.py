"""Unit tests verifying voice_enabled default ON, env override, TTS dispatch,
runtime /api/voice/toggle + WS sync, and reliable macOS playback fallback.
"""

from __future__ import annotations

import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient

_PYTEST_CHDB_DIR = tempfile.mkdtemp(prefix="plov_pytest_voice_default_chdb_")
os.environ.setdefault("PLOV_CHDB_DIR", _PYTEST_CHDB_DIR)
os.environ.setdefault("PLOV_CHDB_PATH", _PYTEST_CHDB_DIR)
atexit.register(lambda: shutil.rmtree(_PYTEST_CHDB_DIR, ignore_errors=True))

ENGINE_DIR = Path(__file__).resolve().parent.parent
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

import agent_desktop  # noqa: E402
import server  # noqa: E402
from telemetry import TelemetryStore  # noqa: E402
from voice import HybridVoiceDaemon  # noqa: E402
from vonage_2fa import Vonage2FAGate  # noqa: E402


class _FakePhonon:
    sample_rate = 24000

    def __init__(self) -> None:
        self.calls: list[str] = []

    def synth(self, text: str) -> np.ndarray:
        self.calls.append(text)
        t = np.linspace(0.0, 0.02, 480, dtype=np.float32)
        return 0.1 * np.sin(2.0 * np.pi * 440.0 * t)


class _StubAXAdapter(agent_desktop.AgentDesktopAdapter):
    async def snapshot_async(self, **_kwargs: Any) -> dict[str, Any]:
        return {
            "ok": True,
            "trusted": True,
            "backend": "plov-ax",
            "capture_ms": 14.0,
            "latency_ms": 14.0,
            "app": {"name": "Finder", "bundle_id": "com.apple.finder", "pid": 321},
            "window": {"title": "Desktop", "x": 40, "y": 40, "w": 900, "h": 600},
            "elements": [
                {
                    "id": 2,
                    "role": "AXButton",
                    "title": "Search",
                    "x": 640,
                    "y": 80,
                    "w": 120,
                    "h": 28,
                    "enabled": True,
                }
            ],
        }

    async def execute_async(
        self, action: dict[str, Any], *, confirmed: bool = False, timeout_sec: float = 8.0
    ) -> dict[str, Any]:
        return {
            "ok": True,
            "blocked": False,
            "action": action["action"],
            "backend": "plov-ax",
            "delivery": "ax_press",
            "duration_ms": 6.5,
        }


def test_default_voice_enabled_on_in_health_and_disabled_by_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # (a) Unset PLOV_VOICE_ENABLED defaults to ON (True)
    monkeypatch.delenv("PLOV_VOICE_ENABLED", raising=False)
    monkeypatch.delenv("GRADIUM_API_KEY", raising=False)
    monkeypatch.delenv("PLOV_VOICE_MODE", raising=False)  # a local .env may set it

    default_daemon = HybridVoiceDaemon(phonon_factory=lambda: _FakePhonon())
    assert default_daemon.enabled is True
    assert default_daemon.get_status()["enabled"] is True
    assert default_daemon.get_status()["voice_enabled"] is True
    assert default_daemon.get_status()["active_provider"] == "offline_phonon"

    test_store = TelemetryStore(db_dir=tmp_path / "voice_health_chdb", database="plov_test_voice_health")
    monkeypatch.setattr(server, "telemetry_store", test_store)
    monkeypatch.setattr(server, "voice_daemon", default_daemon)

    async def _fake_status(_args: list[str], timeout_sec: float = 5.0) -> tuple[int, dict[str, Any]]:
        return 0, {"ok": True, "trusted": True, "app": {"name": "Finder", "pid": 321}}

    monkeypatch.setattr(server, "run_ax_command", _fake_status)

    try:
        with TestClient(server.app) as client:
            health = client.get("/api/health")
            assert health.status_code == 200
            body = health.json()
            assert body["voice_enabled"] is True
            assert body["voice_mode"] == "offline_phonon"
            assert body["voice_provider"] == "offline_phonon"
            assert body["voice_online_configured"] is False
            assert body["voice_offline_ready"] is True
            assert body["voice_speaking"] is False

            # Attempting to force online_gradium without GRADIUM_API_KEY stays safely on offline_phonon
            mode_resp = client.post("/api/voice/mode", json={"mode": "online_gradium", "enabled": True})
            assert mode_resp.status_code == 200
            assert mode_resp.json()["mode"] == "offline_phonon"
            assert mode_resp.json()["active_provider"] == "offline_phonon"
            assert mode_resp.json()["enabled"] is True
    finally:
        test_store.close()

    # (b) PLOV_VOICE_ENABLED=0 cleanly disables voice
    for falsy in ("0", "false", "FALSE", "off", "no"):
        monkeypatch.setenv("PLOV_VOICE_ENABLED", falsy)
        disabled_daemon = HybridVoiceDaemon(phonon_factory=lambda: _FakePhonon())
        assert disabled_daemon.enabled is False
        assert disabled_daemon.get_status()["voice_enabled"] is False

    monkeypatch.setenv("PLOV_VOICE_ENABLED", "0")
    disabled_daemon = HybridVoiceDaemon(phonon_factory=lambda: _FakePhonon())
    test_store_off = TelemetryStore(db_dir=tmp_path / "voice_off_chdb", database="plov_test_voice_off")
    monkeypatch.setattr(server, "telemetry_store", test_store_off)
    monkeypatch.setattr(server, "voice_daemon", disabled_daemon)
    try:
        with TestClient(server.app) as client:
            health_off = client.get("/api/health")
            assert health_off.status_code == 200
            assert health_off.json()["voice_enabled"] is False
    finally:
        test_store_off.close()


def test_chat_and_action_responses_dispatch_tts_and_runtime_toggle_updates_health(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PLOV_VOICE_ENABLED", raising=False)
    monkeypatch.setenv("PLOV_AX_BACKEND", "plov-ax")

    test_store = TelemetryStore(db_dir=tmp_path / "voice_dispatch_chdb", database="plov_test_voice_dispatch")
    daemon = HybridVoiceDaemon(phonon_factory=lambda: _FakePhonon())
    assert daemon.enabled is True

    spoken_lines: list[tuple[str, bool]] = []

    def _spy_speak_nonblocking(text: str, *, play: bool = True) -> None:
        spoken_lines.append((text, play))
        return None

    monkeypatch.setattr(daemon, "speak_nonblocking", _spy_speak_nonblocking)

    async def _fake_llm(
        _client: Any, prompt: str, _summary: str, _skill: Any, **_kw: Any
    ) -> tuple[dict[str, Any], float, str]:
        if prompt.strip().lower() == "hey":
            return (
                {
                    "action": "answer",
                    "target_id": None,
                    "text": "Hey! Bib is listening locally on your Mac.",
                    "keys": None,
                    "query": None,
                    "risk": "safe",
                },
                180.0,
                "Qwen3.5-2B-Q4_K_M",
            )
        return (
            {
                "action": "point",
                "target_id": 2,
                "text": None,
                "keys": None,
                "query": None,
                "risk": "safe",
            },
            160.0,
            "Qwen3.5-2B-Q4_K_M",
        )

    async def _fake_status(_args: list[str], timeout_sec: float = 5.0) -> tuple[int, dict[str, Any]]:
        return 0, {"ok": True, "trusted": True, "app": {"name": "Finder", "pid": 321}}

    monkeypatch.setattr(server, "telemetry_store", test_store)
    monkeypatch.setattr(server, "voice_daemon", daemon)
    monkeypatch.setattr(server, "twofa_gate", Vonage2FAGate())
    monkeypatch.setattr(server, "ax_adapter", _StubAXAdapter())
    async def _fake_local_answer(_client: Any, _prompt: str, _ax: Any, _skill: Any = None, **_kw: Any) -> tuple[str, float]:
        return "Hey! Bib is listening locally on your Mac.", 90.0

    monkeypatch.setattr(server, "query_local_llm", _fake_llm)
    monkeypatch.setattr(server, "generate_local_answer", _fake_local_answer)
    monkeypatch.setattr(server, "run_ax_command", _fake_status)
    server.pending_actions.clear()

    try:
        with TestClient(server.app) as client:
            # (c) Plain chat "hey" dispatches TTS speech automatically when voice is enabled
            hey_resp = client.post("/api/command", json={"prompt": "hey", "dry_run": True})
            assert hey_resp.status_code == 200
            hey_body = hey_resp.json()
            assert hey_body["action"] == "answer"
            assert hey_body["speech"] == "Hey! Bib is listening locally on your Mac."
            assert spoken_lines[-1] == ("Hey! Bib is listening locally on your Mac.", True)

            # Action response ("where is Search?") also dispatches TTS speech
            act_resp = client.post(
                "/api/command",
                json={"prompt": "where is Search?", "require_approval": True, "pid": 321},
            )
            assert act_resp.status_code == 200
            act_body = act_resp.json()
            assert act_body["action"] == "point"
            assert "Search" in act_body["speech"]
            assert spoken_lines[-1] == (act_body["speech"], True)

            # (d) Runtime /api/voice/toggle flips voice_enabled and reflects in /api/health + WS
            with client.websocket_connect("/ws") as ws:
                hello = ws.receive_json()
                assert hello["type"] == "connected"
                assert hello["voice_enabled"] is True

                # Empty body flips True -> False
                t1 = client.post("/api/voice/toggle")
                assert t1.status_code == 200
                assert t1.json()["enabled"] is False
                assert t1.json()["voice_enabled"] is False
                assert client.get("/api/health").json()["voice_enabled"] is False

                ws_evt1 = ws.receive_json()
                assert ws_evt1["type"] == "voice"
                assert ws_evt1["voice_enabled"] is False

                # While muted, chat does NOT dispatch TTS speech
                count_before = len(spoken_lines)
                muted_resp = client.post("/api/command", json={"prompt": "hey", "dry_run": True})
                assert muted_resp.status_code == 200
                assert len(spoken_lines) == count_before

                # Explicit toggle back ON reflects immediately in /api/health + WS
                t2 = client.post("/api/voice/toggle", json={"enabled": True})
                assert t2.status_code == 200
                assert t2.json()["enabled"] is True
                assert client.get("/api/health").json()["voice_enabled"] is True

                # Drain command status/result frames until voice event arrives
                voice_evts = []
                for _ in range(5):
                    evt = ws.receive_json()
                    if evt.get("type") == "voice":
                        voice_evts.append(evt)
                        break
                assert voice_evts and voice_evts[-1]["voice_enabled"] is True
    finally:
        server.pending_actions.clear()
        test_store.close()


@pytest.mark.anyio
async def test_macos_say_fallback_when_phonon_or_afplay_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GRADIUM_API_KEY", raising=False)

    def _broken_phonon() -> Any:
        raise RuntimeError("phonon model weights missing offline")

    daemon = HybridVoiceDaemon(mode="offline_phonon", enabled=True, phonon_factory=_broken_phonon)

    said: list[str] = []

    async def _fake_say(text: str) -> bool:
        said.append(text)
        return True

    monkeypatch.setattr(daemon, "_play_macos_say", _fake_say)
    monkeypatch.setattr(
        HybridVoiceDaemon,
        "macos_say_available",
        property(lambda _self: True),
    )

    res = await daemon.speak("Hello from Bib!", play=True)
    assert res["ok"] is True
    assert res["played"] is True
    assert res["provider"] == "macos_say"
    assert said == ["Hello from Bib!"]
