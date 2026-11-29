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
import importlib.util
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
from tavily_search import (  # noqa: E402
    TavilyResearchClient,
    is_factual_research_question,
    scrub_query_pii,
)
from telemetry import TelemetryStore  # noqa: E402
from voice import HybridVoiceDaemon  # noqa: E402
from vonage_2fa import Vonage2FAGate  # noqa: E402

# chDB has no Windows wheels; these tests assert chDB-specific labels and SQL.
requires_chdb = pytest.mark.skipif(
    sys.platform == "win32" and importlib.util.find_spec("chdb") is None,
    reason="chdb is not installable on Windows (SQLite fallback is used instead)",
)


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


@requires_chdb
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
            assert body["brand"] == "Bib"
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


@requires_chdb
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

            v_speak = client.post("/api/voice/speak", json={"text": "Bib ready.", "play": False})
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


# ---------------------------------------------------------------------------
# 5. ClickHouse chDB Local Action Memory & Analytics Tests
# ---------------------------------------------------------------------------


@requires_chdb
def test_chdb_action_memory_minutes_saved_and_top_apps(tmp_path: Path) -> None:
    store = TelemetryStore(db_dir=tmp_path / "chdb_memory", database="plov_test_memory")
    try:
        assert store.backend == "chdb"
        store.log_action(
            app_name="Figma",
            prompt="Highlight Export PNG",
            action="point",
            target_id=4,
            ax_ms=32.0,
            llm_ms=170.0,
            total_ms=202.0,
            model_mode="distil",
            success=True,
            bytes_sent_cloud=0,
        )
        store.log_action(
            app_name="Figma",
            prompt="Walk me through auto layout",
            action="teach",
            target_id=8,
            ax_ms=40.0,
            llm_ms=260.0,
            total_ms=300.0,
            model_mode="distil",
            success=True,
            bytes_sent_cloud=0,
        )
        store.log_action(
            app_name="Safari",
            prompt="Click Downloads",
            action="click",
            target_id=2,
            ax_ms=28.0,
            llm_ms=152.0,
            total_ms=180.0,
            model_mode="distil",
            success=True,
            bytes_sent_cloud=0,
        )

        stats = store.get_stats()
        assert stats["actions_today"] == 3
        # point(15s) + teach(45s) + click(18s) = 78s -> 1.3 min
        assert stats["seconds_saved_today"] == 78
        assert stats["minutes_saved_today"] == pytest.approx(1.3, abs=0.05)
        assert "1.3 min today" in stats["saved_summary"]
        assert stats["offline_actions"] == 3
        assert stats["online_actions"] == 0
        assert stats["top_apps"][0]["app_name"] == "Figma"
        assert stats["top_apps"][0]["actions"] == 2
        assert stats["top_apps"][1]["app_name"] == "Safari"
        assert stats["top_apps"][1]["actions"] == 1

        # Self-memory Q&A answered directly from local chDB
        saved_ans = store.answer_memory_question("How much time did Bib save me today?")
        assert saved_ans is not None
        assert "1.3 min today" in saved_ans
        assert "Figma" in saved_ans

        apps_ans = store.answer_memory_question("Which apps do I need help with most in Bib?")
        assert apps_ans is not None
        assert "Figma (2×)" in apps_ans

        recent_ans = store.answer_memory_question("Show my recent actions")
        assert recent_ans is not None
        assert "Figma" in recent_ans or "Safari" in recent_ans

        # Non-memory desktop commands return None
        assert store.answer_memory_question("Click Export PNG") is None
        assert store.answer_memory_question("What is the capital of Germany?") is None
    finally:
        store.close()


def test_sqlite_memory_parity(tmp_path: Path) -> None:
    store = TelemetryStore(db_dir=tmp_path / "sqlite_mem", force_sqlite=True)
    try:
        store.log_action(
            app_name="Finder",
            prompt="Walk me through AirDrop",
            action="teach",
            target_id=1,
            ax_ms=25.0,
            llm_ms=175.0,
            total_ms=200.0,
            model_mode="local",
            success=True,
            bytes_sent_cloud=0,
        )
        store.log_action(
            app_name="Online Research",
            prompt="Population of Berlin",
            action="web_search",
            target_id=None,
            ax_ms=0.0,
            llm_ms=420.0,
            total_ms=420.0,
            model_mode="online_tavily",
            ax_backend="tavily",
            success=True,
            bytes_sent_cloud=128,
        )
        mem = store.get_memory_summary()
        assert mem["actions_today"] == 2
        assert mem["seconds_saved_today"] == 80  # 45 + 35
        assert mem["online_actions"] == 1
        assert mem["offline_actions"] == 1
        assert mem["bytes_sent_cloud"] == 128
        assert len(mem["top_apps"]) == 2
    finally:
        store.close()


# ---------------------------------------------------------------------------
# 6. Tavily Online-Only Research Mode Tests (Offline Stays Default)
# ---------------------------------------------------------------------------


def test_tavily_pii_scrub_and_factual_classifier() -> None:
    clean, redacted = scrub_query_pii(
        "Search the web for latest flights for alice@example.com from /Users/alice/docs +49 170 1234567"
    )
    assert "alice@example.com" not in clean
    assert "/Users/alice" not in clean
    assert "1234567" not in clean
    assert "email" in redacted
    assert "local_path" in redacted
    assert "phone" in redacted
    assert len(clean.split()) <= 12

    assert is_factual_research_question("What is the population of Berlin?") is True
    assert is_factual_research_question("Who won the 2014 World Cup?") is True
    assert is_factual_research_question("Search for Python 3.12 release date") is True
    assert is_factual_research_question("Click Export PNG") is False
    assert is_factual_research_question("Highlight the search bar on screen") is False
    assert is_factual_research_question("How much time did Bib save me today?") is False


@pytest.mark.anyio
async def test_tavily_client_offline_default_and_mocked_online(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("PLOV_ONLINE_RESEARCH", raising=False)
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)

    client_obj = TavilyResearchClient()
    # Offline MUST stay default
    assert client_obj.online_enabled is False
    assert client_obj.is_configured is False

    # Unconfigured returns structured offline response with zero bytes
    unconf = await client_obj.search("What is the capital of Germany?")
    assert unconf["ok"] is False
    assert unconf["bytes_sent_cloud"] == 0
    assert unconf["reason"] == "tavily_api_key_unconfigured"

    # Mocked live Tavily call when TAVILY_API_KEY is present
    monkeypatch.setenv("TAVILY_API_KEY", "tvly-test-dummy-key")
    assert client_obj.is_configured is True

    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://api.tavily.com/search"
        assert request.headers["authorization"] == "Bearer tvly-test-dummy-key"
        body = json.loads(request.content.decode())
        assert body["query"] == "What is the population of Berlin"
        assert body["include_answer"] is True
        return httpx.Response(
            200,
            json={
                "query": body["query"],
                "answer": "Berlin has a population of approximately 3.8 million residents.",
                "results": [
                    {
                        "title": "Berlin Demographics",
                        "url": "https://www.berlin.de/en/facts/",
                        "content": "Berlin is Germany's capital with around 3.8 million people.",
                    }
                ],
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as mock_http:
        res = await client_obj.search("What is the population of Berlin?", client=mock_http)
        assert res["ok"] is True
        assert res["online"] is True
        assert res["source_mode"] == "online"
        assert res["source_label"] == "Online · Tavily"
        assert res["bytes_sent_cloud"] > 0
        assert "3.8 million" in res["answer"]
        assert res["sources"][0]["domain"] == "berlin.de"


@requires_chdb
def test_server_tavily_opt_in_and_chdb_memory_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TAVILY_API_KEY", "tvly-test-server-key")
    # Keep this test on the Tavily-only label and never reach the paid Gemini API from a dev .env.
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    test_store = TelemetryStore(db_dir=tmp_path / "server_tavily_chdb", database="plov_test_tavily")
    test_tavily = TavilyResearchClient(online_enabled=False)
    fake_phonon = _FakePhononModel()
    test_voice = HybridVoiceDaemon(mode="auto", enabled=False, phonon_factory=lambda: fake_phonon)

    monkeypatch.setattr(server, "telemetry_store", test_store)
    monkeypatch.setattr(server, "tavily_client", test_tavily)
    monkeypatch.setattr(server, "voice_daemon", test_voice)

    tavily_calls: list[str] = []

    async def _fake_tavily_search(
        raw_query: str,
        *,
        client: Any = None,
        max_results: int = 4,
        time_range: str | None = None,
    ) -> dict[str, Any]:
        tavily_calls.append(raw_query)
        return {
            "ok": True,
            "online": True,
            "source_mode": "online",
            "source_label": "Online · Tavily",
            "provider": "tavily",
            "query": raw_query,
            "answer": "ClickHouse chDB is an embedded OLAP SQL engine powered by ClickHouse.",
            "sources": [
                {
                    "title": "ClickHouse chDB Docs",
                    "url": "https://clickhouse.com/docs/chdb",
                    "domain": "clickhouse.com",
                    "snippet": "Embedded ClickHouse engine for Python.",
                }
            ],
            "bytes_sent_cloud": 114,
            "latency_ms": 210.0,
            "pii_redacted": [],
        }

    async def _fake_ax(_args: list[str], timeout_sec: float = 5.0) -> tuple[int, dict[str, Any]]:
        return 0, {
            "ok": True,
            "trusted": True,
            "capture_ms": 22.0,
            "app": {"name": "Safari", "bundle_id": "com.apple.Safari"},
            "elements": [],
        }

    async def _fake_llm(*_args: Any, **_kwargs: Any) -> tuple[dict[str, Any], float, str]:
        return (
            {
                "action": "answer",
                "target_id": None,
                "text": "Answered locally on Mac.",
                "keys": None,
                "query": None,
                "risk": "safe",
            },
            120.0,
            "Qwen3.5-2B-Q4_K_M",
        )

    monkeypatch.setattr(test_tavily, "search", _fake_tavily_search)
    monkeypatch.setattr(server, "run_ax_command", _fake_ax)
    monkeypatch.setattr(server, "query_local_llm", _fake_llm)

    try:
        with TestClient(server.app) as client:
            # 1. Default mode is OFFLINE: factual question does NOT call Tavily
            status_off = client.get("/api/research/status").json()
            assert status_off["enabled"] is False
            assert status_off["default_mode"] == "offline"

            offline_cmd = client.post(
                "/api/command",
                json={"prompt": "What is ClickHouse chDB?", "dry_run": True},
            )
            assert offline_cmd.status_code == 200
            off_body = offline_cmd.json()
            assert off_body["source_mode"] == "offline"
            assert off_body["online_search"] is False
            assert off_body["bytes_sent_cloud"] == 0
            assert tavily_calls == []

            # 2. Enable Online Research mode -> factual question searches Tavily and labels ONLINE
            mode_on = client.post("/api/research/mode", json={"enabled": True})
            assert mode_on.status_code == 200
            assert mode_on.json()["enabled"] is True

            online_cmd = client.post(
                "/api/command",
                json={"prompt": "What is ClickHouse chDB?", "dry_run": True},
            )
            assert online_cmd.status_code == 200
            on_body = online_cmd.json()
            assert on_body["source_mode"] == "online"
            assert on_body["source_label"] == "Online · Tavily"
            assert on_body["online_search"] is True
            assert on_body["bytes_sent_cloud"] == 114
            assert len(on_body["search_sources"]) == 1
            assert len(tavily_calls) == 1

            # 3. ClickHouse /api/memory and self-memory Q&A reflect both actions
            mem = client.get("/api/memory").json()
            assert mem["total_actions"] == 2
            assert mem["online_actions"] == 1
            assert mem["offline_actions"] == 1
            assert mem["bytes_sent_cloud"] == 114

            mem_cmd = client.post(
                "/api/command",
                json={"prompt": "How much time did Bib save me today?"},
            )
            assert mem_cmd.status_code == 200
            mem_body = mem_cmd.json()
            assert mem_body["action"] == "memory"
            assert mem_body["source_mode"] == "offline"
            assert "chDB" in mem_body["source_label"]
            assert "Bib saved you" in mem_body["speech"]
    finally:
        test_store.close()
