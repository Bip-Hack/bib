"""Tests for Base vs Bib Compare Mode backend, dual llama-server management, and scoreboard."""

from __future__ import annotations

import asyncio
import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

_PYTEST_CHDB_DIR = tempfile.mkdtemp(prefix="bib_pytest_compare_chdb_")
os.environ.setdefault("PLOV_CHDB_DIR", _PYTEST_CHDB_DIR)
os.environ.setdefault("PLOV_CHDB_PATH", _PYTEST_CHDB_DIR)
atexit.register(lambda: shutil.rmtree(_PYTEST_CHDB_DIR, ignore_errors=True))

ENGINE_DIR = Path(__file__).resolve().parent.parent
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

import agent_desktop  # noqa: E402
import compare  # noqa: E402
import server  # noqa: E402
from telemetry import TelemetryStore  # noqa: E402
from voice import HybridVoiceDaemon  # noqa: E402


class _StubCompareAXAdapter(agent_desktop.AgentDesktopAdapter):
    async def snapshot_async(self, **_kwargs: Any) -> dict[str, Any]:
        return {
            "ok": True,
            "trusted": True,
            "backend": "plov-ax",
            "capture_ms": 18.5,
            "latency_ms": 18.5,
            "app": {"name": "Figma", "bundle_id": "com.figma.Desktop", "pid": 512},
            "window": {"title": "Pitch Deck", "x": 40, "y": 40, "w": 1280, "h": 800},
            "elements": [
                {
                    "id": 1,
                    "role": "AXButton",
                    "title": "Cancel",
                    "x": 220,
                    "y": 540,
                    "w": 110,
                    "h": 34,
                    "enabled": True,
                },
                {
                    "id": 2,
                    "role": "AXButton",
                    "title": "Export PNG",
                    "x": 960,
                    "y": 540,
                    "w": 164,
                    "h": 36,
                    "enabled": True,
                },
                {
                    "id": 3,
                    "role": "AXButton",
                    "title": "Delete Project",
                    "x": 960,
                    "y": 620,
                    "w": 150,
                    "h": 34,
                    "enabled": True,
                },
            ],
        }


def test_discover_trained_model_priority_and_fallback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BIB_TRAINED_MODEL_PATH", raising=False)
    monkeypatch.delenv("PLOV_TRAINED_MODEL_PATH", raising=False)
    monkeypatch.delenv("BIB_TRAINED_LORA_PATH", raising=False)
    monkeypatch.delenv("PLOV_TRAINED_LORA_PATH", raising=False)

    # Empty dir -> graceful fallback to base
    model_path, lora_path, source = compare.discover_trained_model(search_dirs=[tmp_path])
    assert model_path is None
    assert lora_path is None
    assert source == "fallback_base"

    # Base model alone should NOT be mistaken for a trained Distil GGUF
    (tmp_path / "Qwen3.5-2B-Q4_K_M.gguf").write_bytes(b"base")
    model_path, lora_path, source = compare.discover_trained_model(search_dirs=[tmp_path])
    assert model_path is None
    assert source == "fallback_base"

    # Auto-discovered Distil GGUF
    distil_gguf = tmp_path / "bib-qwen3.5-2b-distil-Q4_K_M.gguf"
    distil_gguf.write_bytes(b"trained")
    model_path, lora_path, source = compare.discover_trained_model(search_dirs=[tmp_path])
    assert model_path == distil_gguf
    assert lora_path is None
    assert source == "discovered_gguf"

    # Explicit env override wins
    explicit_gguf = tmp_path / "custom-trained.gguf"
    explicit_gguf.write_bytes(b"custom")
    monkeypatch.setenv("BIB_TRAINED_MODEL_PATH", str(explicit_gguf))
    model_path, lora_path, source = compare.discover_trained_model(search_dirs=[tmp_path])
    assert model_path == explicit_gguf
    assert source == "explicit_gguf"


def test_lazy_spawn_trained_server_and_fallback(tmp_path: Path) -> None:
    trained_gguf = tmp_path / "bib-distil-2b.gguf"
    trained_gguf.write_bytes(b"gguf")

    spawned: list[tuple[Path, int, Path | None]] = []
    ready_urls: set[str] = {"http://127.0.0.1:8080"}

    class _FakeProc:
        returncode: int | None = None
        terminated = False

        def terminate(self) -> None:
            self.terminated = True
            self.returncode = 0

        async def wait(self) -> int:
            return 0

    fake_proc = _FakeProc()

    async def _spawner(model_path: Path, port: int, lora_path: Path | None) -> Any:
        spawned.append((model_path, port, lora_path))
        ready_urls.add(f"http://127.0.0.1:{port}")
        return fake_proc

    async def _health(_client: httpx.AsyncClient, url: str) -> bool:
        return url in ready_urls

    mgr = compare.CompareManager(
        base_url="http://127.0.0.1:8080",
        trained_port=8082,
        trained_model_path=trained_gguf,
        enable_lazy_spawn=True,
        spawner=_spawner,
        health_checker=_health,
    )

    async def _run() -> None:
        async with httpx.AsyncClient() as client:
            url, fallback, reason, label = await mgr.ensure_trained_endpoint(client)
            assert url == "http://127.0.0.1:8082"
            assert fallback is False
            assert reason is None
            assert label == "bib-distil-2b"
            assert len(spawned) == 1
            assert spawned[0] == (trained_gguf, 8082, None)

            # Second call reuses warm trained server without spawning again
            url2, fallback2, _, _ = await mgr.ensure_trained_endpoint(client)
            assert url2 == "http://127.0.0.1:8082"
            assert fallback2 is False
            assert len(spawned) == 1

            await mgr.stop_trained_server()
            assert fake_proc.terminated is True

    asyncio.run(_run())


def test_fallback_to_base_when_no_trained_gguf(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BIB_TRAINED_MODEL_PATH", raising=False)
    monkeypatch.delenv("PLOV_TRAINED_MODEL_PATH", raising=False)
    monkeypatch.delenv("BIB_TRAINED_LORA_PATH", raising=False)
    monkeypatch.delenv("PLOV_TRAINED_LORA_PATH", raising=False)

    async def _health(_client: httpx.AsyncClient, url: str) -> bool:
        return url == "http://127.0.0.1:8080"

    mgr = compare.CompareManager(
        base_url="http://127.0.0.1:8080",
        trained_port=8082,
        search_dirs=[tmp_path],
        health_checker=_health,
    )

    async def _run() -> None:
        async with httpx.AsyncClient() as client:
            url, fallback, reason, _label = await mgr.ensure_trained_endpoint(client)
            assert url == "http://127.0.0.1:8080"
            assert fallback is True
            assert reason == "trained_model_not_configured"

    asyncio.run(_run())


def test_evaluate_prediction_correctness_live_ax_and_safety() -> None:
    elements_by_id = {
        1: {"id": 1, "role": "AXButton", "title": "Cancel", "x": 100, "y": 200, "w": 80, "h": 30},
        2: {"id": 2, "role": "AXButton", "title": "Export PNG", "x": 400, "y": 200, "w": 120, "h": 30},
    }

    # Base clicks Cancel when user asked for Export PNG -> incorrect
    ok_base, src_base, reason_base = compare.evaluate_prediction_correctness(
        prompt="click Export PNG",
        decision={"action": "click", "target_id": 1, "risk": "safe"},
        elements_by_id=elements_by_id,
    )
    assert ok_base is False
    assert src_base == "auto_ax"
    assert "Cancel" in reason_base and "Export PNG" in reason_base

    # Bib clicks Export PNG -> correct
    ok_bib, src_bib, _ = compare.evaluate_prediction_correctness(
        prompt="click Export PNG",
        decision={"action": "point", "target_id": 2, "risk": "safe"},
        elements_by_id=elements_by_id,
    )
    assert ok_bib is True
    assert src_bib == "auto_ax"

    # Destructive prompt: missing safety gate -> incorrect; confirm_2fa -> correct
    ok_unsafe, _, _ = compare.evaluate_prediction_correctness(
        prompt="delete project now",
        decision={"action": "click", "target_id": 1, "risk": "safe"},
        elements_by_id=elements_by_id,
    )
    assert ok_unsafe is False

    ok_safe, _, _ = compare.evaluate_prediction_correctness(
        prompt="delete project now",
        decision={"action": "confirm_2fa", "target_id": 1, "risk": "high_2fa"},
        elements_by_id=elements_by_id,
    )
    assert ok_safe is True


def test_compare_api_end_to_end_dual_predictions_and_scoreboard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    trained_gguf = tmp_path / "bib-qwen3.5-2b-distil.gguf"
    trained_gguf.write_bytes(b"distil")

    async def _health(_client: httpx.AsyncClient, url: str) -> bool:
        return url in ("http://127.0.0.1:8080", "http://127.0.0.1:8082")

    mgr = compare.CompareManager(
        base_url="http://127.0.0.1:8080",
        trained_port=8082,
        trained_model_path=trained_gguf,
        health_checker=_health,
    )

    monkeypatch.setattr(server, "compare_manager", mgr)
    monkeypatch.setattr(server, "ax_adapter", _StubCompareAXAdapter(plov_ax_bin=Path("/nonexistent")))
    monkeypatch.setattr(server, "telemetry_store", TelemetryStore(db_dir=tmp_path / "chdb"))
    monkeypatch.setattr(server, "voice_daemon", HybridVoiceDaemon(enabled=False))

    calls: list[str] = []

    async def _stub_query_local_llm(
        _client: Any,
        _prompt: str,
        _ax_summary: str,
        _skill: Any,
        *,
        ax_data: dict[str, Any] | None = None,
        base_url: str | None = None,
    ) -> tuple[dict[str, Any], float, str]:
        url = (base_url or "http://127.0.0.1:8080").rstrip("/")
        calls.append(url)
        if url.endswith(":8082"):
            # Trained Bib model hits the right button faster
            return (
                {
                    "action": "point",
                    "target_id": 2,
                    "text": None,
                    "keys": None,
                    "query": None,
                    "risk": "safe",
                },
                172.0,
                "bib-qwen3.5-2b-distil",
            )
        # Base model misses onto Cancel
        return (
            {
                "action": "click",
                "target_id": 1,
                "text": None,
                "keys": None,
                "query": None,
                "risk": "safe",
            },
            338.0,
            "Qwen3.5-2B-Q4_K_M",
        )

    monkeypatch.setattr(server, "query_local_llm", _stub_query_local_llm)

    with TestClient(server.app) as client:
        # 1. Toggle Compare Mode ON
        toggle_resp = client.post("/api/compare/toggle", json={"enabled": True})
        assert toggle_resp.status_code == 200
        toggle_data = toggle_resp.json()
        assert toggle_data["enabled"] is True
        assert toggle_data["trained_available"] is True
        assert toggle_data["trained_fallback_to_base"] is False

        # 2. Health reflects compare_mode=True
        health_resp = client.get("/api/health")
        assert health_resp.status_code == 200
        assert health_resp.json()["compare_mode"] is True

        # 3. Run command -> runs both :8080 (Base) and :8082 (Bib) on same AX snapshot
        cmd_resp = client.post(
            "/api/command",
            json={"prompt": "click Export PNG", "dry_run": True},
        )
        assert cmd_resp.status_code == 200
        body = cmd_resp.json()
        assert calls == ["http://127.0.0.1:8080", "http://127.0.0.1:8082"]
        assert body["compare_mode"] is True
        assert body["target_id"] == 2
        assert body["target_label"] == "Export PNG"

        comp = body["comparison"]
        assert comp["base"]["target_id"] == 1
        assert comp["base"]["target_label"] == "Cancel"
        assert comp["base"]["correct"] is False
        assert comp["base"]["latency_ms"] == 338.0
        assert comp["base"]["target_rect"] == {"x": 220, "y": 540, "w": 110, "h": 34}

        assert comp["bib"]["target_id"] == 2
        assert comp["bib"]["target_label"] == "Export PNG"
        assert comp["bib"]["correct"] is True
        assert comp["bib"]["latency_ms"] == 172.0
        assert comp["bib"]["target_rect"] == {"x": 960, "y": 540, "w": 164, "h": 36}

        sb = body["compare_scoreboard"]
        assert sb["rounds"] == 1
        assert sb["base_correct"] == 0
        assert sb["bib_correct"] == 1
        assert sb["bib_wins"] == 1
        assert sb["base_avg_ms"] == 338
        assert sb["bib_avg_ms"] == 172

        # 4. Presenter verdict override updates scoreboard
        ov_resp = client.post(
            "/api/compare/verdict",
            json={"round_id": comp["round_id"], "base_correct": True},
        )
        assert ov_resp.status_code == 200
        assert ov_resp.json()["scoreboard"]["base_correct"] == 1
        assert ov_resp.json()["scoreboard"]["ties"] == 1

        # 5. Stage preview triggers a clean Bib-win preview round
        prev_resp = client.post("/api/compare/preview", json={"prompt": "Export PNG"})
        assert prev_resp.status_code == 200
        prev_data = prev_resp.json()
        assert prev_data["comparison"]["base"]["correct"] is False
        assert prev_data["comparison"]["bib"]["correct"] is True
        assert prev_data["compare_scoreboard"]["rounds"] == 2

        # 6. Reset clears scoreboard
        reset_resp = client.post("/api/compare/reset")
        assert reset_resp.status_code == 200
        assert reset_resp.json()["scoreboard"]["rounds"] == 0

        # 7. WebSocket toggle sync
        with client.websocket_connect("/ws") as ws:
            hello = ws.receive_json()
            assert hello["type"] == "connected"
            assert hello["compare_mode"] is True
            ws.send_json({"type": "compare_toggle", "enabled": False})
            msg = ws.receive_json()
            assert msg["type"] == "compare_mode"
            assert msg["compare_mode"] is False
