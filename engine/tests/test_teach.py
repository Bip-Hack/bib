"""Unit tests for Plov's offline screen-drawing & multi-step Teach Mode planner,
overlay annotation synthesis, step progression endpoints, and Contract v2 compatibility.
"""

from __future__ import annotations

import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

_PYTEST_CHDB_DIR = tempfile.mkdtemp(prefix="plov_pytest_teach_chdb_")
os.environ.setdefault("PLOV_CHDB_DIR", _PYTEST_CHDB_DIR)
os.environ.setdefault("PLOV_CHDB_PATH", _PYTEST_CHDB_DIR)
atexit.register(lambda: shutil.rmtree(_PYTEST_CHDB_DIR, ignore_errors=True))

ENGINE_DIR = Path(__file__).resolve().parent.parent
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

import agent_desktop  # noqa: E402
import server  # noqa: E402
import teach  # noqa: E402
from telemetry import TelemetryStore  # noqa: E402
from voice import HybridVoiceDaemon  # noqa: E402
from vonage_2fa import Vonage2FAGate  # noqa: E402


SAMPLE_ELEMENTS: list[dict[str, Any]] = [
    {"id": 1, "role": "AXMenuBarItem", "title": "File", "x": 64, "y": 4, "w": 42, "h": 22, "enabled": True},
    {"id": 2, "role": "AXMenuItem", "title": "Export as PDF", "x": 68, "y": 144, "w": 164, "h": 24, "enabled": True},
    {"id": 3, "role": "AXButton", "title": "Save", "x": 540, "y": 410, "w": 92, "h": 30, "enabled": True},
    {"id": 4, "role": "AXButton", "title": "Zero Rect Ghost", "x": 10, "y": 10, "w": 0, "h": 24, "enabled": True},
    {"id": 5, "role": "AXOutlineRow", "title": "Downloads", "x": 52, "y": 180, "w": 150, "h": 28, "enabled": True},
]


def test_is_teach_prompt_detects_walkthrough_intents_without_false_positives() -> None:
    assert teach.is_teach_prompt("How do I export this document as PDF?") is True
    assert teach.is_teach_prompt("Walk me through saving as PDF") is True
    assert teach.is_teach_prompt("Teach me how to rename this folder") is True
    assert teach.is_teach_prompt("Wie mache ich einen PDF Export?") is True

    # Direct commands must remain on the Contract v2 single-action loop.
    assert teach.is_teach_prompt("Click Export") is False
    assert teach.is_teach_prompt("Open Downloads") is False
    assert teach.is_teach_prompt("Empty Trash now") is False


def test_resolve_teach_steps_and_build_annotations_anchors_strictly_to_real_ax_rects() -> None:
    elements_by_id = {el["id"]: el for el in SAMPLE_ELEMENTS}
    raw_steps = [
        {"target_id": 999, "verb": "Click", "label": "Hallucinated", "kind": "ring"},
        {"target_id": 4, "verb": "Click", "label": "Zero Rect Ghost", "kind": "ring"},
        {"target_id": 1, "verb": "Click", "label": "File", "kind": "ring"},
        {"target_id": 1, "verb": "Click", "label": "Duplicate File", "kind": "spotlight"},
        {"target_id": 2, "verb": "Choose", "label": "Export as PDF", "kind": "spotlight"},
        {"target_id": 3, "verb": "Click", "label": "Save", "kind": "ring"},
    ]

    steps = teach.resolve_teach_steps(raw_steps, elements_by_id, active_step_index=0, max_steps=4)
    assert len(steps) == 3
    assert [s.target_id for s in steps] == [1, 2, 3]
    assert [s.step for s in steps] == [1, 2, 3]
    assert [s.status for s in steps] == ["active", "upcoming", "upcoming"]
    assert steps[0].rect.model_dump() == {"x": 64, "y": 4, "width": 42, "height": 22}
    assert steps[1].title == "Choose Export as PDF"

    annotations = teach.build_annotations_for_steps(steps, active_step_index=0)
    kinds = {a.type for a in annotations}
    assert {"spotlight", "ring", "arrow", "step_badge"}.issubset(kinds)

    # Step 1 arrow originates from Plovik (from_rect is None); step 2 arrow chains from step 1's AX rect.
    step1_arrow = next(a for a in annotations if a.type == "arrow" and a.step == 1)
    step2_arrow = next(a for a in annotations if a.type == "arrow" and a.step == 2)
    assert step1_arrow.from_rect is None
    assert step2_arrow.from_rect == steps[0].rect
    assert step2_arrow.rect == steps[1].rect

    badges = [a for a in annotations if a.type == "step_badge"]
    assert [b.label for b in badges] == [
        "1. Click File",
        "2. Choose Export as PDF",
        "3. Click Save",
    ]

    # Each beat draws in a fixed order: arrow, spotlight, ring, then the badge.
    order = ["arrow", "spotlight", "ring", "step_badge"]
    step1 = {a.type: a for a in annotations if a.step == 1}
    delays = [step1[kind].reveal_delay_ms for kind in order]
    assert delays == [teach.REVEAL_DELAY_MS[kind] for kind in order]
    assert delays == sorted(delays) and delays[0] == 0
    assert all(a.beat_index == (a.step or 1) - 1 for a in annotations)


def test_teach_endpoints_multi_step_progression_ws_broadcast_and_contract_v2_compat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PLOV_AX_BACKEND", "plov-ax")
    test_store = TelemetryStore(db_dir=tmp_path / "teach_chdb", database="plov_test_teach")
    test_voice = HybridVoiceDaemon(mode="auto", enabled=False)
    test_gate = Vonage2FAGate()

    class _StubAXAdapter(agent_desktop.AgentDesktopAdapter):
        async def snapshot_async(self, **_kwargs: Any) -> dict[str, Any]:
            return {
                "ok": True,
                "trusted": True,
                "backend": "plov-ax",
                "capture_ms": 18.2,
                "latency_ms": 18.2,
                "app": {"name": "Preview", "bundle_id": "com.apple.Preview", "pid": 777},
                "window": {"title": "Report.pdf", "x": 40, "y": 30, "w": 960, "h": 720},
                "elements": SAMPLE_ELEMENTS,
            }

    async def _fake_teach_llm(
        _client: Any, _prompt: str, _ax_data: dict[str, Any], max_steps: int = 4
    ) -> tuple[dict[str, Any], float, str]:
        return (
            {
                "goal_summary": "Export document as PDF",
                "steps": [
                    {"target_id": 1, "verb": "Click", "label": "File", "kind": "ring"},
                    {"target_id": 2, "verb": "Choose", "label": "Export as PDF", "kind": "spotlight"},
                    {"target_id": 3, "verb": "Click", "label": "Save", "kind": "ring"},
                ][:max_steps],
            },
            194.5,
            "Qwen3.5-2B-Q4_K_M",
        )

    async def _fake_contract_v2_llm(
        _client: Any, _prompt: str, _summary: str, _skill: Any, **_kw: Any
    ) -> tuple[dict[str, Any], float, str]:
        return (
            {
                "action": "point",
                "target_id": 5,
                "text": None,
                "keys": None,
                "query": None,
                "risk": "safe",
            },
            142.0,
            "Qwen3.5-2B-Q4_K_M",
        )

    monkeypatch.setattr(server, "telemetry_store", test_store)
    monkeypatch.setattr(server, "voice_daemon", test_voice)
    monkeypatch.setattr(server, "twofa_gate", test_gate)
    monkeypatch.setattr(server, "ax_adapter", _StubAXAdapter())
    monkeypatch.setattr(server, "query_local_llm_teach", _fake_teach_llm)
    monkeypatch.setattr(server, "query_local_llm", _fake_contract_v2_llm)
    server.teach_sessions.clear()

    try:
        with TestClient(server.app) as client:
            with client.websocket_connect("/ws") as ws:
                hello = ws.receive_json()
                assert hello["type"] == "connected"

                # 1. Dedicated POST /api/teach returns 3 steps + layered annotations & broadcasts over WS.
                resp = client.post("/api/teach", json={"prompt": "How do I export to PDF?"})
                assert resp.status_code == 200
                body = resp.json()
                assert body["ok"] is True
                assert body["action"] == "teach"
                assert body["beam"] == "active"
                assert body["teach_active_step"] == 0
                assert len(body["teach_steps"]) == 3
                assert len(body["annotations"]) >= 9
                assert body["target_rect"] == {"x": 64, "y": 4, "w": 42, "h": 22}
                session_id = body["teach_session_id"]
                assert session_id.startswith("teach_")

                # WS received planning status + final teach result with annotations
                ws_plan = ws.receive_json()
                assert ws_plan["action"] == "teach_planning"
                ws_result = ws.receive_json()
                assert ws_result["action"] == "teach"
                assert ws_result["teach_session_id"] == session_id
                assert len(ws_result["annotations"]) == len(body["annotations"])

                # 2. GET /api/teach/active reflects live session.
                active = client.get("/api/teach/active").json()
                assert active["active"] is True
                assert active["teach_session_id"] == session_id

                # 3. Advance step 1 -> step 2 -> step 3 -> complete.
                adv1 = client.post(f"/api/teach/{session_id}/advance").json()
                assert adv1["teach_active_step"] == 1
                assert adv1["teach_steps"][0]["status"] == "completed"
                assert adv1["teach_steps"][1]["status"] == "active"
                assert adv1["beam"] == "active"
                ws_adv1 = ws.receive_json()
                assert ws_adv1["teach_active_step"] == 1

                adv2 = client.post(f"/api/teach/{session_id}/advance").json()
                assert adv2["teach_active_step"] == 2
                assert adv2["teach_steps"][2]["status"] == "active"
                _ = ws.receive_json()

                adv3 = client.post(f"/api/teach/{session_id}/advance").json()
                assert adv3["teach_active_step"] == 3
                assert adv3["teach_completed"] is True
                assert adv3["beam"] == "done"
                assert all(s["status"] == "completed" for s in adv3["teach_steps"])
                _ = ws.receive_json()

                # 4. Clear session broadcasts idle + empty annotations.
                cleared = client.post(f"/api/teach/{session_id}/clear").json()
                assert cleared["ok"] is True
                assert cleared["cleared"] is True
                assert cleared["beam"] == "idle"
                assert cleared["annotations"] == []
                ws_clear = ws.receive_json()
                assert ws_clear["action"] == "teach_cleared"
                assert ws_clear["annotations"] == []

            # 5. /api/command auto-routes "How do I ..." into Teach Mode cleanly.
            auto_teach = client.post(
                "/api/command",
                json={"prompt": "How do I export this as PDF?"},
            )
            assert auto_teach.status_code == 200
            auto_body = auto_teach.json()
            assert auto_body["action"] == "teach"
            assert len(auto_body["teach_steps"]) == 3

            # 6. Normal Contract v2 prompt stays 100% backward-compatible on single-decision loop.
            normal_cmd = client.post(
                "/api/command",
                json={"prompt": "Where is Downloads?", "dry_run": True},
            )
            assert normal_cmd.status_code == 200
            normal_body = normal_cmd.json()
            assert normal_body["action"] == "point"
            assert normal_body["target_label"] == "Downloads"
            assert normal_body["target_rect"] == {"x": 52, "y": 180, "w": 150, "h": 28}
            assert "teach_steps" not in normal_body
    finally:
        server.teach_sessions.clear()
        test_store.close()


def test_teach_mode_offline_fallback_when_llama_server_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PLOV_AX_BACKEND", "plov-ax")
    test_store = TelemetryStore(db_dir=tmp_path / "teach_fallback_chdb", database="plov_test_teach_fb")
    test_voice = HybridVoiceDaemon(mode="auto", enabled=False)

    class _StubAXAdapter(agent_desktop.AgentDesktopAdapter):
        async def snapshot_async(self, **_kwargs: Any) -> dict[str, Any]:
            return {
                "ok": True,
                "trusted": True,
                "backend": "plov-ax",
                "capture_ms": 15.0,
                "latency_ms": 15.0,
                "app": {"name": "Preview", "pid": 777},
                "window": {"title": "Report.pdf", "x": 0, "y": 25, "w": 1200, "h": 800},
                "elements": SAMPLE_ELEMENTS,
            }

    async def _offline_llm(*_args: Any, **_kwargs: Any) -> tuple[dict[str, Any], float, str]:
        raise RuntimeError("llama-server offline")

    monkeypatch.setattr(server, "telemetry_store", test_store)
    monkeypatch.setattr(server, "voice_daemon", test_voice)
    monkeypatch.setattr(server, "ax_adapter", _StubAXAdapter())
    monkeypatch.setattr(server, "query_local_llm_teach", _offline_llm)
    server.teach_sessions.clear()

    try:
        with TestClient(server.app) as client:
            resp = client.post(
                "/api/command",
                json={
                    "prompt": "Open File then Export as PDF then Save",
                    "teach_mode": True,
                },
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["ok"] is True
            assert body["planner_source"] == "offline_ax_fallback"
            assert [s["target_id"] for s in body["teach_steps"]] == [1, 2, 3]
            assert all(
                a["rect"]["width"] > 0 and a["rect"]["height"] > 0
                for a in body["annotations"]
            )
    finally:
        server.teach_sessions.clear()
        test_store.close()
