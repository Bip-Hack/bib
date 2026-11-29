"""Unit tests for the local base Qwen3.5-2B Mac prototype loop:
Contract v2 pruner/serializer, 2B-first discovery, point -> approval card -> AXPress flow.
"""

from __future__ import annotations

import atexit
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

_PYTEST_CHDB_DIR = tempfile.mkdtemp(prefix="plov_pytest_proto_chdb_")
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


def test_discover_local_model_prefers_2b_over_4b_and_08b(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PLOV_MODEL_PATH", raising=False)
    monkeypatch.setenv("PLOV_MODEL_DIR", str(tmp_path))

    m08 = tmp_path / "Qwen3.5-0.8B-Q4_K_M.gguf"
    m4 = tmp_path / "Qwen3.5-4B-Q4_K_M.gguf"
    m2 = tmp_path / "Qwen3.5-2B-Q4_K_M.gguf"
    m08.write_bytes(b"gguf-08")
    m4.write_bytes(b"gguf-4b")
    m2.write_bytes(b"gguf-2b")

    assert server.discover_local_model(tmp_path) == m2
    meta = server.parse_model_metadata(m2)
    assert meta["model_tier"] == "2B"
    assert meta["model_quant"] == "Q4_K_M"
    assert meta["model_file"] == "Qwen3.5-2B-Q4_K_M.gguf"


def test_contract_v2_pruner_and_serializer_enforces_invariants() -> None:
    raw_elements: list[dict[str, Any]] = [
        {"id": 1, "role": "AXSecureTextField", "title": "super-secret-password", "x": 10, "y": 10, "w": 120, "h": 24, "enabled": True},
        {"id": 2, "role": "AXButton", "title": "", "x": 10, "y": 40, "w": 80, "h": 24, "enabled": False},
        {"id": 3, "role": "AXButton", "title": "Zero Size", "x": 10, "y": 70, "w": 0, "h": 24, "enabled": True},
        {"id": 4, "role": "AXButton", "title": "A" * 160, "x": 10, "y": 100, "w": 100, "h": 28, "enabled": True},
    ] + [
        {"id": 10 + i, "role": "AXButton", "title": f"Item {i}", "x": 10, "y": 140 + i * 20, "w": 90, "h": 20, "enabled": True}
        for i in range(80)
    ]

    ax_data = {
        "app": {"name": "Finder", "pid": 123},
        "window": {"title": "Workspace", "x": 0, "y": 25, "w": 1200, "h": 800},
        "elements": raw_elements,
    }
    serialized = server.serialize_screen_contract_v2(
        ax_data, user_goal="Open Downloads", skill_id="general-buddy"
    )
    assert "\n" not in serialized
    parsed = json.loads(serialized)

    # Exact screen-before-question order
    keys = list(parsed.keys())
    assert keys.index("elements") < keys.index("user_goal")
    assert len(parsed["elements"]) == 60

    # Secure field redacted, unnamed-disabled & zero-size dropped, title capped at 120, no coordinates
    first = parsed["elements"][0]
    assert first == {"id": 1, "role": "AXSecureTextField", "title": "Password"}
    second = parsed["elements"][1]
    assert second["id"] == 4
    assert len(second["title"]) == 120
    assert set(second.keys()) == {"id", "role", "title"}


def test_point_then_approval_card_then_ax_press_and_cancel_flow(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PLOV_AX_BACKEND", "plov-ax")
    test_store = TelemetryStore(db_dir=tmp_path / "proto_chdb", database="plov_test_proto")
    test_voice = HybridVoiceDaemon(mode="auto", enabled=False)
    test_gate = Vonage2FAGate()
    executed_specs: list[dict[str, Any]] = []

    class _StubPlovAXAdapter(agent_desktop.AgentDesktopAdapter):
        async def snapshot_async(self, **_kwargs: Any) -> dict[str, Any]:
            return {
                "ok": True,
                "trusted": True,
                "backend": "plov-ax",
                "capture_ms": 22.4,
                "latency_ms": 22.4,
                "app": {"name": "Finder", "bundle_id": "com.apple.finder", "pid": 555},
                "window": {"title": "Home", "x": 40, "y": 50, "w": 900, "h": 600},
                "elements": [
                    {
                        "id": 7,
                        "role": "AXOutlineRow",
                        "title": "Downloads",
                        "x": 60,
                        "y": 140,
                        "w": 160,
                        "h": 28,
                        "enabled": True,
                    },
                    {
                        "id": 9,
                        "role": "AXButton",
                        "title": "Empty Trash",
                        "x": 760,
                        "y": 80,
                        "w": 110,
                        "h": 28,
                        "enabled": True,
                    },
                ],
            }

        async def execute_async(
            self, action: dict[str, Any], *, confirmed: bool = False, timeout_sec: float = 8.0
        ) -> dict[str, Any]:
            executed_specs.append({"action": action, "confirmed": confirmed})
            return {
                "ok": True,
                "blocked": False,
                "action": action["action"],
                "backend": "plov-ax",
                "delivery": "ax_press",
                "duration_ms": 9.3,
            }

    async def _fake_status(_args: list[str], timeout_sec: float = 5.0) -> tuple[int, dict[str, Any]]:
        return 0, {"ok": True, "trusted": True, "app": {"name": "Finder", "pid": 555}}

    async def _fake_contract_v2_llm(
        _client: Any, prompt: str, _summary: str, _skill: Any, **_kw: Any
    ) -> tuple[dict[str, Any], float, str]:
        if "trash" in prompt.lower():
            return (
                {
                    "action": "confirm_2fa",
                    "target_id": 9,
                    "text": None,
                    "keys": None,
                    "query": None,
                    "risk": "high_2fa",
                },
                265.0,
                "Qwen3.5-2B-Q4_K_M",
            )
        return (
            {
                "action": "click",
                "target_id": 7,
                "text": None,
                "keys": None,
                "query": None,
                "risk": "safe",
            },
            245.0,
            "Qwen3.5-2B-Q4_K_M",
        )

    monkeypatch.setattr(server, "telemetry_store", test_store)
    monkeypatch.setattr(server, "voice_daemon", test_voice)
    monkeypatch.setattr(server, "twofa_gate", test_gate)
    monkeypatch.setattr(server, "ax_adapter", _StubPlovAXAdapter())
    monkeypatch.setattr(server, "run_ax_command", _fake_status)
    monkeypatch.setattr(server, "query_local_llm", _fake_contract_v2_llm)
    server.pending_actions.clear()

    try:
        with TestClient(server.app) as client:
            # 1. Safe action with require_approval=True points first and waits for approval card
            cmd_resp = client.post(
                "/api/command",
                json={"prompt": "Open Downloads", "require_approval": True, "pid": 555},
            )
            assert cmd_resp.status_code == 200
            cmd = cmd_resp.json()
            assert cmd["requires_approval"] is True
            assert cmd["executed"] is False
            assert cmd["beam"] == "active"
            assert cmd["target_label"] == "Downloads"
            assert cmd["target_rect"] == {"x": 60, "y": 140, "w": 160, "h": 28}
            assert cmd["window_rect"] == {"x": 40, "y": 50, "w": 900, "h": 600}
            assert cmd["model_tier"] == "2B"
            assert executed_specs == []

            pending = client.get("/api/actions/pending").json()
            assert pending["count"] == 1
            action_id = cmd["action_id"]

            # 2. Approving executes AXPress on the captured PID + center coordinates
            approve_resp = client.post(
                f"/api/actions/{action_id}/approve", json={"confirmed": True}
            )
            assert approve_resp.status_code == 200
            approved = approve_resp.json()
            assert approved["ok"] is True
            assert approved["executed"] is True
            assert approved["delivery"] == "ax_press"
            assert approved["beam"] == "done"
            assert len(executed_specs) == 1
            assert executed_specs[0]["action"]["pid"] == 555
            assert executed_specs[0]["action"]["x"] == 140
            assert executed_specs[0]["action"]["y"] == 154

            # 3. High-risk action refuses unconfirmed approve (403) and supports cancel cleanly
            risky_resp = client.post(
                "/api/command",
                json={"prompt": "Empty Trash now", "require_approval": True, "pid": 555},
            )
            assert risky_resp.status_code == 200
            risky = risky_resp.json()
            assert risky["requires_confirmation"] is True
            assert risky["requires_approval"] is True
            assert risky["beam"] == "alert"

            refused = client.post(
                f"/api/actions/{risky['action_id']}/approve", json={"confirmed": False}
            )
            assert refused.status_code == 403
            assert len(executed_specs) == 1

            cancelled = client.post(f"/api/actions/{risky['action_id']}/cancel")
            assert cancelled.status_code == 200
            assert cancelled.json()["cancelled"] is True
            assert client.get("/api/actions/pending").json()["count"] == 0
    finally:
        server.pending_actions.clear()
        test_store.close()
