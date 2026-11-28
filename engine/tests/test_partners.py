"""Focused unit tests for Plov partner integrations inside engine/.

Covers:
1. ClickHouse chDB persistent MergeTree telemetry, SQL stats, Distil JSONL export,
   and offline-safe ClickHouse Cloud sync no-op (plus SQLite fallback parity).
2. Vonage Verify v2 2FA safety gate: sandbox code generation/verify, wrong code
   rejection, live REST contract (mocked, no sandbox_hint leak), and chDB + WS logging.
3. Gradium Hybrid Voice routing: offline Phonon warm path, online Gradium Realtime
   WS automatic fallback when offline/unconfigured, mode switching, and FastAPI endpoints.
"""

from __future__ import annotations

import atexit
import base64
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient

# Isolate chDB EmbeddedServer to a temp directory for the entire pytest process
# (chDB 26.11 binds one EmbeddedServer path per process) so repo .plov_chdb stays untouched.
_PYTEST_CHDB_DIR = tempfile.mkdtemp(prefix="plov_pytest_chdb_")
os.environ["PLOV_CHDB_DIR"] = _PYTEST_CHDB_DIR
os.environ["PLOV_CHDB_PATH"] = _PYTEST_CHDB_DIR
atexit.register(lambda: shutil.rmtree(_PYTEST_CHDB_DIR, ignore_errors=True))

ENGINE_DIR = Path(__file__).resolve().parent.parent
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

import server  # noqa: E402
from telemetry import TelemetryStore  # noqa: E402
from voice import HybridVoiceDaemon  # noqa: E402
from vonage_2fa import Vonage2FAGate  # noqa: E402


class _FakePhononModel:
    """Fast deterministic in-memory stand-in for ptts.TTS in unit tests."""

    sample_rate = 24000

    def __init__(self) -> None:
        self.calls: list[str] = []

    def synth(self, text: str) -> np.ndarray:
        self.calls.append(text)
        t = np.linspace(0.0, 0.02, 480, dtype=np.float32)
        return 0.1 * np.sin(2.0 * np.pi * 440.0 * t)


# ---------------------------------------------------------------------------
# 1. ClickHouse chDB Telemetry & Trace Store Tests
# ---------------------------------------------------------------------------


def test_chdb_telemetry_tables_stats_and_jsonl_export(tmp_path: Path) -> None:
    store = TelemetryStore(db_dir=tmp_path / "chdb_test", database="plov_test_metrics")
    try:
        assert store.backend == "chdb"
        assert store.engine_label.startswith("chDB ")

        # Empty table should return clean zeroed JSON-safe metrics (no NaN)
        empty = store.get_stats()
        assert empty["total_actions"] == 0
        assert empty["p50_ms"] == 0.0
        assert empty["p95_ms"] == 0.0
        assert empty["speedup_x"] == 0.0
        assert empty["bytes_sent_cloud"] == 0
        assert empty["cloud_baseline_ms"] == 3000

        # Insert 3 actions, 2 security events (1 blocked), and 2 Distil traces
        store.log_action(
            app_name="Safari",
            prompt="Click Export PNG",
            action="click",
            target_id=7,
            ax_ms=34.0,
            llm_ms=166.0,
            total_ms=200.0,
            model_mode="distil",
            success=True,
            bytes_sent_cloud=0,
        )
        store.log_action(
            app_name="Finder",
            prompt="Open Documents",
            action="double_click",
            target_id=12,
            ax_ms=60.0,
            llm_ms=240.0,
            total_ms=300.0,
            model_mode="local",
            success=True,
            bytes_sent_cloud=0,
        )
        store.log_action(
            app_name="Terminal",
            prompt="Highlight run button",
            action="highlight",
            target_id=None,
            ax_ms=50.0,
            llm_ms=350.0,
            total_ms=400.0,
            model_mode="base",
            success=True,
            bytes_sent_cloud=0,
        )

        store.log_security_event(
            prompt="Delete production database",
            action="confirm_required",
            risk="high_2fa",
            verdict="blocked",
            twofa_method="pending_2fa",
            request_id="",
        )
        store.log_security_event(
            prompt="Delete production database",
            action="click",
            risk="high_2fa",
            verdict="approved",
            twofa_method="vonage_sandbox",
            request_id="sandbox-abc123",
        )

        store.log_distil_trace(
            skill="general-buddy",
            prompt="Click Export PNG",
            ax_json={"app": "Safari", "elements": [{"id": 7, "title": "Export PNG"}]},
            action_json={"action": "click", "target_id": 7, "risk": "low"},
            approved=True,
        )
        store.log_distil_trace(
            skill="chess-coach",
            prompt="Find best knight fork",
            ax_json={"app": "Lichess", "elements": []},
            action_json={"action": "highlight", "target_id": None, "risk": "low"},
            approved=False,
        )

        stats = store.get_stats()
        assert stats["total_actions"] == 3
        assert stats["p50_ms"] == pytest.approx(300.0, abs=1.0)
        assert stats["p95_ms"] >= 380.0
        assert stats["avg_ax_ms"] == pytest.approx(48.0, abs=0.5)
        assert stats["avg_llm_ms"] == pytest.approx(252.0, abs=0.5)
        assert stats["cloud_baseline_ms"] == 3000
        assert stats["speedup_x"] == pytest.approx(10.0, abs=0.1)
        assert stats["bytes_sent_cloud"] == 0
        assert stats["blocked_high_risk"] == 1
        assert stats["traces_collected"] == 2
        assert len(stats["recent_actions"]) == 3
        assert stats["engine"].startswith("chDB ")

        # Verify Distil Labs JSONL export format
        all_lines = list(store.iter_distil_traces_jsonl(system_prompt="SYS"))
        assert len(all_lines) == 2
        parsed = json.loads(all_lines[0])
        assert "messages" in parsed
        assert [m["role"] for m in parsed["messages"]] == ["system", "user", "assistant"]
        assert parsed["messages"][0]["content"] == "SYS"
        assert "Export PNG" in parsed["messages"][1]["content"]
        assert json.loads(parsed["messages"][2]["content"])["target_id"] == 7

        approved_lines = list(
            store.iter_distil_traces_jsonl(system_prompt="SYS", approved_only=True)
        )
        assert len(approved_lines) == 1
    finally:
        store.close()


def test_sqlite_fallback_parity(tmp_path: Path) -> None:
    store = TelemetryStore(db_dir=tmp_path / "sqlite_test", force_sqlite=True)
    try:
        assert store.backend == "sqlite"
        assert store.engine_label == "sqlite-fallback"
        store.log_action(
            app_name="Notes",
            prompt="Type hello",
            action="type",
            target_id=1,
            ax_ms=20.0,
            llm_ms=180.0,
            total_ms=200.0,
            model_mode="local",
            success=True,
        )
        stats = store.get_stats()
        assert stats["total_actions"] == 1
        assert stats["p50_ms"] == 200.0
        assert stats["speedup_x"] == 15.0
    finally:
        store.close()


@pytest.mark.anyio
async def test_clickhouse_cloud_sync_noop_when_unconfigured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CLICKHOUSE_URL", raising=False)
    monkeypatch.delenv("CLICKHOUSE_PASSWORD", raising=False)
    store = TelemetryStore(db_dir=tmp_path / "sync_test", force_sqlite=True)
    try:
        res = await store.sync_to_clickhouse_cloud()
        assert res["ok"] is True
        assert res["synced"] is False
        assert res["reason"] == "clickhouse_cloud_unconfigured"
    finally:
        store.close()


# ---------------------------------------------------------------------------
# 2. Vonage Verify v2 2FA Safety Gate Tests
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_vonage_sandbox_start_and_verify_flow(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("VONAGE_API_KEY", raising=False)
    monkeypatch.delenv("VONAGE_API_SECRET", raising=False)
    monkeypatch.delenv("VONAGE_TEST_NUMBER", raising=False)
    monkeypatch.delenv("VONAGE_DEMO_PHONE", raising=False)

    gate = Vonage2FAGate()
    started = await gate.start_verification(
        action_id="act-delete-1",
        reason="destructive_prompt:delete",
        channel="sms",
    )
    assert started["ok"] is True
    assert started["sandbox_mode"] is True
    assert started["provider"] == "vonage_sandbox"
    assert started["request_id"].startswith("sandbox-")
    # sandbox_hint is returned ONLY when VONAGE_API_KEY is unset
    assert len(started["sandbox_hint"]) == 6

    wrong = await gate.verify_code(request_id=started["request_id"], code="000000")
    assert wrong["verified"] is False
    assert gate.is_request_verified(started["request_id"]) is False

    right = await gate.verify_code(
        request_id=started["request_id"],
        code=started["sandbox_hint"],
    )
    assert right["verified"] is True
    assert gate.is_request_verified(started["request_id"]) is True


@pytest.mark.anyio
async def test_vonage_live_rest_contract_hides_sandbox_hint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("VONAGE_API_KEY", "test_key")
    monkeypatch.setenv("VONAGE_API_SECRET", "test_secret")
    monkeypatch.setenv("VONAGE_TEST_NUMBER", "491700000000")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url == httpx.URL("https://api.nexmo.com/v2/verify"):
            body = json.loads(request.content.decode())
            assert body["brand"] == "Plov"
            assert body["workflow"][0]["channel"] == "sms"
            assert body["workflow"][0]["to"] == "491700000000"
            return httpx.Response(202, json={"request_id": "vonage-req-999"})
        if request.url == httpx.URL("https://api.nexmo.com/v2/verify/vonage-req-999"):
            body = json.loads(request.content.decode())
            if body["code"] == "424242":
                return httpx.Response(
                    200, json={"request_id": "vonage-req-999", "status": "completed"}
                )
            return httpx.Response(400, json={"title": "Invalid Code"})
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        gate = Vonage2FAGate()
        started = await gate.start_verification(
            action_id="act-wire-1",
            reason="destructive_prompt:wire",
            channel="sms",
            client=client,
        )
        assert started["sandbox_mode"] is False
        assert started["provider"] == "vonage_verify_v2"
        assert started["request_id"] == "vonage-req-999"
        assert "sandbox_hint" not in started

        bad = await gate.verify_code(request_id="vonage-req-999", code="111111", client=client)
        assert bad["verified"] is False

        ok = await gate.verify_code(request_id="vonage-req-999", code="424242", client=client)
        assert ok["verified"] is True


# ---------------------------------------------------------------------------
# 3. Gradium Hybrid Voice Routing Tests
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_gradium_voice_offline_and_online_fallback_routing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GRADIUM_API_KEY", raising=False)
    fake_model = _FakePhononModel()
    daemon = HybridVoiceDaemon(mode="auto", enabled=False, phonon_factory=lambda: fake_model)

    # Auto mode without GRADIUM_API_KEY routes directly to local offline Phonon
    res = await daemon.speak("Click Export PNG", play=False, return_audio=True)
    assert res["ok"] is True
    assert res["provider"] == "offline_phonon"
    assert res["offline"] is True
    assert res["audio_bytes_len"] > 44
    wav_bytes = base64.b64decode(res["audio_wav_b64"])
    assert wav_bytes[:4] == b"RIFF"
    assert daemon.phonon_loaded is True
    assert fake_model.calls == ["Click Export PNG"]

    # Online mode with unreachable Gradium API automatically falls back to offline Phonon
    daemon.set_mode("online_gradium", enabled=True)
    monkeypatch.setenv("GRADIUM_API_KEY", "dummy-offline-key")

    async def _fail_online(_text: str, *, timeout_sec: float = 8.0) -> bytes:
        raise OSError("Network unreachable (Airplane Mode)")

    monkeypatch.setattr(daemon, "_synth_gradium_realtime", _fail_online)
    res_fallback = await daemon.speak("Safety hold active", play=False)
    assert res_fallback["ok"] is True
    assert res_fallback["provider"] == "offline_phonon"
    assert res_fallback["offline"] is True
    assert "online_gradium_fallback" in res_fallback["fallback_reason"]

    # Explicit offline_phonon mode never attempts online calls even when key is present
    called_online = False

    async def _should_not_call(_text: str, *, timeout_sec: float = 8.0) -> bytes:
        nonlocal called_online
        called_online = True
        return b""

    monkeypatch.setattr(daemon, "_synth_gradium_realtime", _should_not_call)
    daemon.set_mode("offline_phonon")
    res_offline = await daemon.speak("Airplane mode verified", play=False)
    assert called_online is False
    assert res_offline["provider"] == "offline_phonon"
    assert res_offline["offline"] is True


# ---------------------------------------------------------------------------
# 4. FastAPI Server Endpoint Smoke Check (Partner Routes + WS + Command Flow)
# ---------------------------------------------------------------------------


def test_server_partner_endpoints_and_ws_smoke(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("VONAGE_API_KEY", raising=False)
    monkeypatch.delenv("GRADIUM_API_KEY", raising=False)
    monkeypatch.delenv("CLICKHOUSE_URL", raising=False)

    test_store = TelemetryStore(db_dir=tmp_path / "server_chdb", database="plov_test_server")
    fake_phonon = _FakePhononModel()
    test_voice = HybridVoiceDaemon(mode="auto", enabled=False, phonon_factory=lambda: fake_phonon)
    test_gate = Vonage2FAGate()

    monkeypatch.setattr(server, "telemetry_store", test_store)
    monkeypatch.setattr(server, "voice_daemon", test_voice)
    monkeypatch.setattr(server, "twofa_gate", test_gate)

    async def _fake_ax(_args: list[str], timeout_sec: float = 5.0) -> tuple[int, dict[str, Any]]:
        return 0, {
            "ok": True,
            "trusted": True,
            "capture_ms": 38.5,
            "app": {"name": "Finder", "bundle_id": "com.apple.finder"},
            "elements": [
                {
                    "id": 1,
                    "role": "AXButton",
                    "title": "Export",
                    "x": 100,
                    "y": 100,
                    "w": 80,
                    "h": 30,
                }
            ],
        }

    async def _fake_llm(*_args: Any, **_kwargs: Any) -> tuple[dict[str, Any], float, str]:
        return (
            {
                "action": "click",
                "target_id": 1,
                "x": 140,
                "y": 115,
                "text": None,
                "hotkey": None,
                "speech": "Export ready.",
                "mood": "happy",
                "risk": "low",
            },
            142.0,
            "Qwen3.5-0.8B-Q4_K_M",
        )

    monkeypatch.setattr(server, "run_ax_command", _fake_ax)
    monkeypatch.setattr(server, "query_local_llm", _fake_llm)

    try:
        with TestClient(server.app) as client:
            # 1. Health preserves existing keys and adds partner readiness
            health = client.get("/health")
            assert health.status_code == 200
            h_body = health.json()
            assert h_body["status"] == "ok"
            assert h_body["offline"] is True
            assert h_body["telemetry_engine"].startswith("chDB ")

            # 2. Command logs action + Distil trace to chDB
            cmd = client.post(
                "/api/command",
                json={"prompt": "Click Export", "dry_run": True, "mode": "distil"},
            )
            assert cmd.status_code == 200
            assert cmd.json()["ok"] is True

            # 3. /api/stats reflects real chDB SQL query
            stats = client.get("/api/stats")
            assert stats.status_code == 200
            s_body = stats.json()
            assert s_body["total_actions"] == 1
            assert s_body["traces_collected"] == 1
            assert s_body["bytes_sent_cloud"] == 0
            assert s_body["engine"].startswith("chDB ")

            # 4. /api/traces/export streams Distil Labs JSONL
            exported = client.get("/api/traces/export")
            assert exported.status_code == 200
            lines = [ln for ln in exported.text.splitlines() if ln.strip()]
            assert len(lines) == 1
            assert "messages" in json.loads(lines[0])

            # 5. /api/stats/sync is a clean no-op offline/unconfigured
            sync = client.post("/api/stats/sync")
            assert sync.status_code == 200
            assert sync.json()["synced"] is False

            # 6. Voice endpoints
            v_status = client.get("/api/voice/status")
            assert v_status.status_code == 200
            assert v_status.json()["mode"] == "auto"

            v_mode = client.post("/api/voice/mode", json={"mode": "offline_phonon"})
            assert v_mode.status_code == 200
            assert v_mode.json()["mode"] == "offline_phonon"

            v_speak = client.post("/api/voice/speak", json={"text": "Plov ready.", "play": False})
            assert v_speak.status_code == 200
            assert v_speak.json()["provider"] == "offline_phonon"
            assert v_speak.json()["offline"] is True

            # 7. Vonage 2FA endpoints + WebSocket broadcast + chDB security_events logging
            with client.websocket_connect("/ws") as ws:
                connected_evt = ws.receive_json()
                assert connected_evt["type"] == "connected"

                start_resp = client.post(
                    "/api/2fa/start",
                    json={
                        "action_id": "act-trash-9",
                        "reason": "destructive_prompt:empty trash",
                        "channel": "silent_demo",
                    },
                )
                assert start_resp.status_code == 200
                start_data = start_resp.json()
                assert start_data["sandbox_mode"] is True
                req_id = start_data["request_id"]
                code = start_data["sandbox_hint"]

                alert_evt = ws.receive_json()
                assert alert_evt["beam"] == "alert"

                bad_verify = client.post(
                    "/api/2fa/verify",
                    json={"request_id": req_id, "code": "999999"},
                )
                assert bad_verify.status_code == 200
                assert bad_verify.json()["verified"] is False
                denied_evt = ws.receive_json()
                assert denied_evt["beam"] == "alert"

                ok_verify = client.post(
                    "/api/2fa/verify",
                    json={"request_id": req_id, "code": code},
                )
                assert ok_verify.status_code == 200
                assert ok_verify.json()["verified"] is True
                done_evt = ws.receive_json()
                assert done_evt["beam"] == "done"

            # Every 2FA attempt is recorded in chDB security_events
            sec_events = test_store.list_security_events()
            verdicts = {e["verdict"] for e in sec_events}
            assert {"2fa_requested", "denied", "approved"}.issubset(verdicts)
    finally:
        test_store.close()
