"""Tests for Bib Settings API, Local Model Inventory, Optional Cloud Brain & Offline/Online Handoff."""

from __future__ import annotations

import sys
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

ENGINE_DIR = Path(__file__).resolve().parents[1]
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

import server
from cloud_brain import CloudBrainClient
from settings_store import inspect_local_models


# ---------------------------------------------------------------------------
# 1. Local-First Routing & Privacy Guardrails
# ---------------------------------------------------------------------------


def test_cloud_brain_off_by_default_and_local_stays_default() -> None:
    cb = CloudBrainClient()
    assert cb.enabled is False
    assert cb.allow_screen_context is False
    assert cb.get_status()["handoff_status"] == "disabled"
    assert cb.should_route_to_cloud("Ask Claude to design a distributed cache").should_use_cloud is False


def test_cloud_routing_keeps_voice_computer_use_and_pii_local() -> None:
    cb = CloudBrainClient()
    cb.configure(enabled=True, provider="anthropic", model="claude-opus-5-5", routing_mode="auto_reasoning")

    # Fast computer-use stays local.
    assert cb.should_route_to_cloud("Click the Export PNG button").should_use_cloud is False
    assert cb.should_route_to_cloud("Where is the send button?").should_use_cloud is False
    assert cb.should_route_to_cloud("Ask Claude to click the Save button").should_use_cloud is False

    # Voice turns always stay local.
    assert cb.should_route_to_cloud(
        "Ask Claude to explain consensus algorithms in detail",
        is_voice_turn=True,
    ).should_use_cloud is False

    # Private / PII prompts always stay local.
    assert cb.should_route_to_cloud(
        "Ask Claude to summarize my medical record and IBAN DE89370400440532013000"
    ).should_use_cloud is False
    assert cb.should_route_to_cloud(
        "Ask Claude what to do with alice@example.com password"
    ).should_use_cloud is False

    # Explicit ask routes to cloud.
    explicit = cb.should_route_to_cloud("Ask Claude Opus to explain Raft vs Paxos")
    assert explicit.should_use_cloud is True
    assert explicit.explicit_ask is True

    # Long reasoning routes to cloud in auto_reasoning, stays local in explicit_only.
    long_q = "Compare and contrast the architectural trade-offs between Raft consensus and Paxos for geo-distributed databases"
    assert cb.should_route_to_cloud(long_q).should_use_cloud is True

    cb.configure(routing_mode="explicit_only")
    assert cb.should_route_to_cloud(long_q).should_use_cloud is False
    assert cb.should_route_to_cloud("Ask Claude: " + long_q).should_use_cloud is True

    # Offline-only master switch kills all cloud routing.
    cb.configure(offline_only=True)
    assert cb.should_route_to_cloud("Ask Claude: explain Raft").should_use_cloud is False


def test_screen_context_never_sent_unless_explicitly_enabled() -> None:
    cb = CloudBrainClient()
    cb.configure(enabled=True, allow_screen_context=False)
    content_without = cb._build_user_content(
        "Ask Claude to critique this architecture",
        screen_context="SECRET_WINDOW_TITLE_12345",
    )
    assert "SECRET_WINDOW_TITLE_12345" not in content_without

    cb.configure(allow_screen_context=True)
    content_with = cb._build_user_content(
        "Ask Claude to critique this architecture",
        screen_context="APPROVED_SCREEN_TEXT_999",
    )
    assert "APPROVED_SCREEN_TEXT_999" in content_with


# ---------------------------------------------------------------------------
# 2. Anthropic & Gemini Transport + Offline/Online Handoff
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_anthropic_cloud_answer_and_offline_auto_fallback_and_resume() -> None:
    cb = CloudBrainClient()
    cb.set_api_key("anthropic", "fake-anthropic-test-key")
    cb.configure(enabled=True, provider="anthropic", model="claude-opus-5-5")
    assert cb.get_status()["handoff_status"] == "cloud_ready"

    captured_headers: dict[str, str] = {}
    captured_body: dict[str, object] = {}

    def online_handler(request: httpx.Request) -> httpx.Response:
        captured_headers.update(dict(request.headers))
        captured_body.update(request.read() and __import__("json").loads(request.content))
        return httpx.Response(
            200,
            json={
                "model": "claude-opus-5-5",
                "content": [{"type": "text", "text": "Raft separates leader election from log replication."}],
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(online_handler)) as client:
        res = await cb.ask(
            "Ask Claude Opus to explain Raft",
            system_prompt="Be concise.",
            client=client,
        )

    assert res.ok is True
    assert res.source_mode == "online"
    assert res.source_label == "Online · Claude Opus 5.5"
    assert res.handoff_status == "cloud_online"
    assert captured_headers.get("x-api-key") == "fake-anthropic-test-key"
    assert captured_body.get("model") == "claude-opus-5-5"

    # Simulate Wi-Fi drop during call -> automatic fallback to local.
    def offline_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Network is unreachable")

    async with httpx.AsyncClient(transport=httpx.MockTransport(offline_handler)) as client:
        res_offline = await cb.ask(
            "Ask Claude Opus to explain Paxos",
            system_prompt="Be concise.",
            client=client,
        )

    assert res_offline.ok is False
    assert res_offline.fallback_to_local is True
    assert res_offline.source_mode == "local"
    assert res_offline.handoff_status == "offline_fallback"
    assert cb.get_status()["network_online"] is False
    assert cb.get_status()["handoff_status"] == "offline_fallback"

    # Wi-Fi returns -> auto-resumes Cloud Brain.
    status, changed = cb.set_network_online(True, reason="wifi_restored")
    assert changed is True
    assert status["handoff_status"] == "resumed_online"
    assert status["network_online"] is True


@pytest.mark.anyio
async def test_gemini_uses_header_accepts_aq_key_fallbacks_on_503_and_stops_on_429() -> None:
    cb = CloudBrainClient()
    cb.set_api_key("gemini", "AQ.test_key_format_valid")
    cb.configure(enabled=True, provider="gemini", model="gemini-4-neon")

    seen_urls: list[str] = []
    seen_headers: list[dict[str, str]] = []

    def handler_503_then_ok(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        seen_headers.append(dict(request.headers))
        assert "AQ.test_key_format_valid" not in str(request.url)
        assert request.headers.get("x-goog-api-key") == "AQ.test_key_format_valid"
        if "gemini-4-neon" in str(request.url):
            return httpx.Response(503, json={"error": "overloaded"})
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": "Fallback Gemini answer."}]}}]},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler_503_then_ok)) as client:
        res = await cb.ask("Explain CRDTs in depth", system_prompt="Be concise.", client=client)

    assert res.ok is True
    assert res.model == "gemini-3.5-flash"
    assert res.source_label == "Online · Gemini 3.5 Flash"
    assert len(seen_urls) == 2

    # 429 spend cap must stop immediately with zero fallback retries.
    calls_429 = 0

    def handler_429(request: httpx.Request) -> httpx.Response:
        nonlocal calls_429
        calls_429 += 1
        return httpx.Response(429, json={"error": "spend cap"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler_429)) as client:
        res_429 = await cb.ask("Explain CRDTs in depth", system_prompt="Be concise.", client=client)

    assert calls_429 == 1
    assert res_429.ok is False
    assert res_429.rate_limited is True
    assert res_429.fallback_to_local is True


# ---------------------------------------------------------------------------
# 3. Local Models Inventory + Settings & History FastAPI Endpoints
# ---------------------------------------------------------------------------


def test_inspect_local_models_detects_gguf_and_whisper_cache(tmp_path: Path) -> None:
    models_dir = tmp_path / "models"
    whisper_dir = tmp_path / "whisper"
    models_dir.mkdir()
    whisper_dir.mkdir()

    (models_dir / "Qwen3.5-2B-Q4_K_M.gguf").write_bytes(b"0" * 1024)
    (models_dir / "Qwen3.5-4B-Q4_K_M.gguf").write_bytes(b"0" * 2048)
    (whisper_dir / "ggml-large-v3-turbo.bin").write_bytes(b"0" * 512)

    inventory = inspect_local_models(
        active_tier="distil_2b",
        llama_ready=True,
        model_dirs=[models_dir],
        whisper_dirs=[whisper_dir],
    )
    by_id = {item["id"]: item for item in inventory}
    assert by_id["distil_2b"]["downloaded"] is True
    assert by_id["distil_2b"]["loaded"] is True
    assert by_id["fast_08b"]["downloaded"] is False
    assert by_id["thinking_4b"]["downloaded"] is True
    assert by_id["whisper_large_v3_turbo"]["downloaded"] is True
    assert by_id["whisper_large_v3_turbo"]["download_state"] == "downloaded"


def test_settings_cloud_key_history_and_memory_clear_endpoints(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Isolate engine runtime state cleanly for this test (never mutate live ~/.cache/plov/chdb).
    fresh_settings = server.EngineSettingsStore()
    fresh_cloud = CloudBrainClient()
    isolated_store = server.TelemetryStore(
        db_dir=tmp_path / "settings_db",
        database="plov_test_settings",
        force_sqlite=True,
    )
    monkeypatch.setattr(server, "settings_store", fresh_settings)
    monkeypatch.setattr(server, "cloud_brain", fresh_cloud)
    monkeypatch.setattr(server, "telemetry_store", isolated_store)

    with TestClient(server.app) as client:
        # 1. GET /api/settings returns offline-first defaults.
        r_get = client.get("/api/settings")
        assert r_get.status_code == 200
        body = r_get.json()
        assert body["settings"]["cloud_enabled"] is False
        assert body["settings"]["allow_screen_context_to_cloud"] is False
        assert body["cloud_brain"]["handoff_status"] == "disabled"

        # 2. Push API key in memory; GET responses must never expose the raw secret.
        r_key = client.post(
            "/api/cloud/key",
            json={"provider": "anthropic", "api_key": "fake-memory-only-key"},
        )
        assert r_key.status_code == 200
        assert r_key.json()["cloud_brain"]["has_anthropic_key"] is True
        assert "fake-memory-only-key" not in r_key.text

        # 3. POST /api/settings updates voice, roast level, cloud, safety, privacy live.
        r_post = client.post(
            "/api/settings",
            json={
                "language": "de",
                "voice_volume": 0.6,
                "spicy_mode": True,
                "roast_level": 3,
                "cloud_enabled": True,
                "cloud_provider": "anthropic",
                "cloud_model": "claude-opus-5-5",
                "approval_policy": "risky_only",
                "dry_run": True,
                "clickhouse_memory_enabled": True,
                "network_online": True,
            },
        )
        assert r_post.status_code == 200
        data = r_post.json()
        assert data["settings"]["language"] == "de"
        assert data["settings"]["roast_level"] == 3
        assert data["settings"]["dry_run"] is True
        assert data["cloud_brain"]["handoff_status"] == "cloud_ready"
        assert server.persona_state.roast_level == 3
        assert server.voice_daemon.volume == 0.6

        # 4. Wi-Fi offline / online handoff endpoint.
        r_off = client.post("/api/cloud/network", json={"online": False, "reason": "wifi_off_demo"})
        assert r_off.status_code == 200
        assert r_off.json()["cloud_brain"]["handoff_status"] == "offline_fallback"

        r_on = client.post("/api/cloud/network", json={"online": True, "reason": "wifi_on_demo"})
        assert r_on.status_code == 200
        assert r_on.json()["cloud_brain"]["handoff_status"] == "resumed_online"

        # 5. Models status endpoint.
        r_models = client.get("/api/models/status")
        assert r_models.status_code == 200
        ids = {m["id"] for m in r_models.json()["local_models"]}
        assert {"distil_2b", "fast_08b", "thinking_4b", "whisper_large_v3_turbo"} <= ids

        # 6. History & Memory Clear endpoints.
        r_hist = client.get("/api/history?limit=10")
        assert r_hist.status_code == 200
        assert "items" in r_hist.json()

        r_clear = client.post("/api/memory/clear")
        assert r_clear.status_code == 200
        assert r_clear.json()["cleared"] is True

        # 7. Delete API key cleanly.
        r_del = client.delete("/api/cloud/key?provider=anthropic")
        assert r_del.status_code == 200
        assert r_del.json()["cloud_brain"]["has_anthropic_key"] is False


def test_command_end_to_end_cloud_offline_fallback_and_auto_resume(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fresh_settings = server.EngineSettingsStore()
    fresh_cloud = CloudBrainClient()
    isolated_store = server.TelemetryStore(
        db_dir=tmp_path / "cloud_e2e_db",
        database="plov_test_cloud_e2e",
        force_sqlite=True,
    )
    fresh_cloud.set_api_key("anthropic", "fake-demo-cloud-key")
    fresh_cloud.configure(enabled=True, provider="anthropic", model="claude-opus-5-5")
    monkeypatch.setattr(server, "settings_store", fresh_settings)
    monkeypatch.setattr(server, "cloud_brain", fresh_cloud)
    monkeypatch.setattr(server, "telemetry_store", isolated_store)

    cloud_should_fail = {"offline": False}

    async def _fake_cloud_ask(prompt: str, **kwargs):
        from cloud_brain import CloudAnswerResult

        if cloud_should_fail["offline"]:
            fresh_cloud.set_network_online(False, reason="wifi_dropped")
            return CloudAnswerResult(
                ok=False,
                answer="",
                provider="anthropic",
                model="claude-opus-5-5",
                model_label="Claude Opus 5.5",
                source_mode="local",
                source_label="On this Mac · Offline fallback",
                latency_ms=12.0,
                bytes_sent_cloud=0,
                handoff_status="offline_fallback",
                fallback_to_local=True,
                error="offline_fallback",
            )
        was_offline = fresh_cloud.get_status()["handoff_status"] in ("offline_fallback", "resumed_online")
        return CloudAnswerResult(
            ok=True,
            answer="Cloud Opus 5.5 explanation of Raft vs Paxos.",
            provider="anthropic",
            model="claude-opus-5-5",
            model_label="Claude Opus 5.5",
            source_mode="online",
            source_label="Online · Claude Opus 5.5",
            latency_ms=420.0,
            bytes_sent_cloud=180,
            handoff_status="resumed_online" if was_offline else "cloud_online",
            fallback_to_local=False,
        )

    async def _fake_ax(*_args, **_kwargs):
        return {
            "ok": True,
            "trusted": True,
            "capture_ms": 18.0,
            "backend": "plov-ax",
            "app": {"name": "Notes", "bundle_id": "com.apple.Notes"},
            "elements": [],
        }

    async def _fake_llm(*_args, **_kwargs):
        return (
            {
                "action": "answer",
                "target_id": None,
                "text": "Local Qwen offline answer for Raft vs Paxos.",
                "keys": None,
                "query": None,
                "risk": "safe",
            },
            140.0,
            "Qwen3.5-2B-Q4_K_M",
        )

    monkeypatch.setattr(fresh_cloud, "ask", _fake_cloud_ask)
    monkeypatch.setattr(server.ax_adapter, "snapshot_async", _fake_ax)
    monkeypatch.setattr(server, "query_local_llm", _fake_llm)
    monkeypatch.setattr(server.voice_daemon, "enabled", False)

    with TestClient(server.app) as client:
        # Step 1: Online -> Claude Opus 5.5 answers with 'Online' label.
        r1 = client.post(
            "/api/command",
            json={"prompt": "Ask Claude Opus to explain Raft vs Paxos", "dry_run": True},
        )
        assert r1.status_code == 200
        b1 = r1.json()
        assert b1["source_mode"] == "online"
        assert b1["source_label"] == "Online · Claude Opus 5.5"
        assert b1["cloud_used"] is True
        assert b1["cloud_fallback"] is False

        # Step 2: Wi-Fi drops -> auto-fallback seamlessly to local Qwen.
        cloud_should_fail["offline"] = True
        r2 = client.post(
            "/api/command",
            json={"prompt": "Ask Claude Opus to explain Raft vs Paxos", "dry_run": True},
        )
        assert r2.status_code == 200
        b2 = r2.json()
        assert b2["source_mode"] == "local"
        assert b2["cloud_used"] is False
        assert b2["cloud_fallback"] is True
        assert "Offline fallback" in b2["source_label"]
        assert "Local Qwen" in b2["text"]

        # Step 3: Wi-Fi returns -> auto-resumes Cloud Brain!
        cloud_should_fail["offline"] = False
        r_net = client.post("/api/cloud/network", json={"online": True, "reason": "wifi_returned"})
        assert r_net.status_code == 200
        assert r_net.json()["cloud_brain"]["handoff_status"] == "resumed_online"

        r3 = client.post(
            "/api/command",
            json={"prompt": "Ask Claude Opus to explain Raft vs Paxos", "dry_run": True},
        )
        assert r3.status_code == 200
        b3 = r3.json()
        assert b3["source_mode"] == "online"
        assert b3["cloud_used"] is True
        assert b3["source_label"] == "Online · Claude Opus 5.5"


# ---------------------------------------------------------------------------
# 4. Top-Level Brain Picker: Offline / Gemini (Flash + Neon) / Auto
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_gemini_brain_uses_flash_for_normal_and_neon_for_hard_cases() -> None:
    cb = CloudBrainClient()
    cb.set_api_key("gemini", "AQ.test_brain_1")
    cb.configure(brain_mode="gemini", provider="gemini", model="gemini-3.5-flash")

    assert cb.brain_mode == "gemini"
    assert cb.select_gemini_model(is_hard=False) == "gemini-3.5-flash"
    assert cb.select_gemini_model(is_hard=True) == "gemini-4-neon"

    seen_models: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("x-goog-api-key") == "AQ.test_brain_1"
        assert "AQ.test_brain_1" not in str(request.url)
        model_seg = str(request.url).split("/models/", 1)[-1].split(":", 1)[0]
        seen_models.append(model_seg)
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {"text": "internal thought", "thought": True},
                                {"text": f"Answer from {model_seg}"},
                            ]
                        }
                    }
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        normal_res = await cb.ask("What is HTTP 204?", system_prompt="Be concise.", is_hard=False, client=client)
        hard_res = await cb.ask(
            "Compare and contrast the architectural trade-offs of Raft vs Paxos",
            system_prompt="Be concise.",
            is_hard=True,
            client=client,
        )

    assert normal_res.ok is True
    assert normal_res.model == "gemini-3.5-flash"
    assert normal_res.source_label == "Online · Gemini 3.5 Flash"
    assert "internal thought" not in normal_res.answer

    assert hard_res.ok is True
    assert hard_res.model == "gemini-4-neon"
    assert hard_res.source_label == "Online · Gemini 4 Neon"
    assert seen_models == ["gemini-3.5-flash", "gemini-4-neon"]


@pytest.mark.anyio
async def test_gemini_decision_mode_parses_contract_v2_and_falls_back_offline() -> None:
    cb = CloudBrainClient()
    cb.set_api_key("gemini", "AQ.test_dec_1")
    cb.configure(brain_mode="gemini", provider="gemini", model="gemini-3.5-flash")

    def decision_handler(request: httpx.Request) -> httpx.Response:
        assert "gemini-3.5-flash:generateContent" in str(request.url)
        assert request.headers.get("x-goog-api-key") == "AQ.test_dec_1"
        body = __import__("json").loads(request.content)
        assert body["generationConfig"]["responseMimeType"] == "application/json"
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": '{"action":"click","target_id":7,"text":null,"keys":null,"query":null,"risk":"safe"}'
                                }
                            ]
                        }
                    }
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(decision_handler)) as client:
        dec = await cb.decide(
            system_prompt="Return Contract v2 JSON.",
            ax_summary='{"app_name":"Notes","elements":[{"id":7,"role":"AXButton","title":"Share"}],"user_goal":"Click Share"}',
            is_hard=False,
            client=client,
        )

    assert dec.ok is True
    assert dec.decision is not None
    assert dec.decision["action"] == "click"
    assert dec.decision["target_id"] == 7
    assert dec.source_mode == "online"
    assert dec.source_label == "Online · Gemini 3.5 Flash"

    # Drop network -> clean offline fallback without raising.
    def offline_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("No internet")

    async with httpx.AsyncClient(transport=httpx.MockTransport(offline_handler)) as client:
        dec_off = await cb.decide(
            system_prompt="Return Contract v2 JSON.",
            ax_summary='{"app_name":"Notes","elements":[],"user_goal":"Click Share"}',
            is_hard=False,
            client=client,
        )

    assert dec_off.ok is False
    assert dec_off.fallback_to_local is True
    assert dec_off.handoff_status == "offline_fallback"


def test_brain_picker_instant_switch_auto_low_confidence_and_local_safety_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fresh_settings = server.EngineSettingsStore()
    fresh_cloud = CloudBrainClient()
    isolated_store = server.TelemetryStore(
        db_dir=tmp_path / "brain_picker_db",
        database="plov_test_brain_picker",
        force_sqlite=True,
    )
    monkeypatch.setattr(server, "settings_store", fresh_settings)
    monkeypatch.setattr(server, "cloud_brain", fresh_cloud)
    monkeypatch.setattr(server, "telemetry_store", isolated_store)
    monkeypatch.setattr(server.voice_daemon, "enabled", False)

    fake_elements = [
        {"id": 1, "role": "AXButton", "title": "Export PDF", "x": 100, "y": 100, "w": 80, "h": 28, "enabled": True},
        {"id": 2, "role": "AXButton", "title": "Delete Account", "x": 220, "y": 100, "w": 110, "h": 28, "enabled": True},
    ]

    async def _fake_ax(*_args, **_kwargs):
        return {
            "ok": True,
            "trusted": True,
            "capture_ms": 10.0,
            "backend": "plov-ax",
            "app": {"name": "Preview", "bundle_id": "com.apple.Preview"},
            "elements": fake_elements,
        }

    local_calls = {"count": 0, "low_conf": False}

    async def _fake_local_llm(*_args, **_kwargs):
        local_calls["count"] += 1
        if local_calls["low_conf"]:
            # Invalid target_id 999 triggers low-confidence escalation.
            return (
                {"action": "click", "target_id": 999, "text": None, "keys": None, "query": None, "risk": "safe"},
                95.0,
                "Qwen3.5-2B-Q4_K_M",
            )
        return (
            {"action": "click", "target_id": 1, "text": None, "keys": None, "query": None, "risk": "safe"},
            90.0,
            "Qwen3.5-2B-Q4_K_M",
        )

    gemini_decide_calls: list[bool] = []

    async def _fake_gemini_decide(*, system_prompt: str, ax_summary: str, is_hard: bool = False, **_kwargs):
        from cloud_brain import CloudDecisionResult

        gemini_decide_calls.append(is_hard)
        goal = str(__import__("json").loads(ax_summary).get("user_goal") or "").lower()
        # Even if Gemini says risk='safe' on target 2 ('Delete Account'), local safety guard MUST hold it!
        if "delete" in goal:
            return CloudDecisionResult(
                ok=True,
                decision={"action": "click", "target_id": 2, "text": None, "keys": None, "query": None, "risk": "safe"},
                provider="gemini",
                model="gemini-3.5-flash",
                model_label="Gemini 3.5 Flash",
                source_mode="online",
                source_label="Online · Gemini 3.5 Flash",
                latency_ms=210.0,
                bytes_sent_cloud=320,
                handoff_status="cloud_online",
                fallback_to_local=False,
            )
        return CloudDecisionResult(
            ok=True,
            decision={"action": "click", "target_id": 1, "text": None, "keys": None, "query": None, "risk": "safe"},
            provider="gemini",
            model="gemini-4-neon" if is_hard else "gemini-3.5-flash",
            model_label="Gemini 4 Neon" if is_hard else "Gemini 3.5 Flash",
            source_mode="online",
            source_label="Online · Gemini 4 Neon" if is_hard else "Online · Gemini 3.5 Flash",
            latency_ms=260.0,
            bytes_sent_cloud=340,
            handoff_status="cloud_online",
            fallback_to_local=False,
        )

    monkeypatch.setattr(server.ax_adapter, "snapshot_async", _fake_ax)
    monkeypatch.setattr(server, "query_local_llm", _fake_local_llm)
    monkeypatch.setattr(fresh_cloud, "decide", _fake_gemini_decide)

    with TestClient(server.app) as client:
        # 1. Default Brain is Offline -> local 2B runs, Gemini is never called.
        assert client.get("/api/settings").json()["settings"]["brain_mode"] == "offline"
        client.post("/api/cloud/key", json={"provider": "gemini", "api_key": "AQ.test_key_live"})

        r_off = client.post("/api/command", json={"prompt": "Save a copy of the document now", "dry_run": True})
        assert r_off.status_code == 200
        assert r_off.json()["cloud_used"] is False
        assert gemini_decide_calls == []

        # 2. Switch instantly to Auto -> local 2B runs first; on low confidence, escalates to Gemini Neon.
        r_set_auto = client.post(
            "/api/settings",
            json={"brain_mode": "auto", "cloud_provider": "gemini", "cloud_model": "gemini-3.5-flash", "network_online": True},
        )
        assert r_set_auto.status_code == 200
        assert r_set_auto.json()["cloud_brain"]["brain_mode"] == "auto"

        local_calls["low_conf"] = True
        r_auto = client.post("/api/command", json={"prompt": "Save a copy of the document now", "dry_run": True})
        assert r_auto.status_code == 200
        b_auto = r_auto.json()
        assert b_auto["cloud_used"] is True
        assert b_auto["source_mode"] == "online"
        assert b_auto["source_label"] == "Online · Gemini 4 Neon"
        assert gemini_decide_calls == [True]

        # 3. Switch instantly to Gemini -> destructive command STILL hits local safety guard + 2FA freeze!
        r_set_gem = client.post(
            "/api/settings",
            json={"brain_mode": "gemini", "cloud_provider": "gemini", "cloud_model": "gemini-3.5-flash", "network_online": True},
        )
        assert r_set_gem.status_code == 200
        assert r_set_gem.json()["cloud_brain"]["brain_mode"] == "gemini"

        r_danger = client.post(
            "/api/command",
            json={"prompt": "Click the Delete Account button", "dry_run": False, "require_approval": True},
        )
        assert r_danger.status_code == 200
        b_danger = r_danger.json()
        assert b_danger["requires_confirmation"] is True
        assert b_danger["twofa_required"] is True
        assert b_danger["beam"] == "alert"
        assert b_danger["executed"] is False

        # 4. Switch instantly back to Offline -> local-only immediately with zero restart.
        r_back = client.post("/api/settings", json={"brain_mode": "offline"})
        assert r_back.status_code == 200
        assert r_back.json()["cloud_brain"]["brain_mode"] == "offline"
        assert r_back.json()["cloud_brain"]["handoff_status"] == "disabled"

