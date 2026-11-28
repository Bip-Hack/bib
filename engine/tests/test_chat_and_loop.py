"""Targeted unit tests for plain chat replies, truncated JSON recovery,
and the point/click -> approval card -> AXPress dispatch loop.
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

import httpx
import pytest
from fastapi.testclient import TestClient

_PYTEST_CHDB_DIR = tempfile.mkdtemp(prefix="plov_pytest_chat_loop_chdb_")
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


class _StubAXAdapter(agent_desktop.AgentDesktopAdapter):
    def __init__(self) -> None:
        super().__init__()
        self.executed_specs: list[dict[str, Any]] = []

    async def snapshot_async(self, **_kwargs: Any) -> dict[str, Any]:
        return {
            "ok": True,
            "trusted": True,
            "backend": "plov-ax",
            "capture_ms": 18.5,
            "latency_ms": 18.5,
            "app": {"name": "Finder", "bundle_id": "com.apple.finder", "pid": 479},
            "window": {"title": "Home", "x": 80, "y": 60, "w": 960, "h": 640},
            "elements": [
                {
                    "id": 3,
                    "role": "AXSearchField",
                    "title": "Search",
                    "x": 760,
                    "y": 90,
                    "w": 180,
                    "h": 28,
                    "enabled": True,
                },
                {
                    "id": 7,
                    "role": "AXOutlineRow",
                    "title": "Downloads",
                    "x": 100,
                    "y": 180,
                    "w": 140,
                    "h": 26,
                    "enabled": True,
                },
            ],
        }

    async def execute_async(
        self, action: dict[str, Any], *, confirmed: bool = False, timeout_sec: float = 8.0
    ) -> dict[str, Any]:
        self.executed_specs.append({"action": action, "confirmed": confirmed})
        return {
            "ok": True,
            "blocked": False,
            "action": action["action"],
            "backend": "plov-ax",
            "delivery": "ax_press",
            "duration_ms": 8.2,
        }


def test_plain_chat_hey_returns_real_answer_and_text_not_placeholder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PLOV_AX_BACKEND", "plov-ax")
    test_store = TelemetryStore(db_dir=tmp_path / "chat_chdb", database="plov_test_chat")
    test_voice = HybridVoiceDaemon(mode="auto", enabled=False)
    test_gate = Vonage2FAGate()
    stub_ax = _StubAXAdapter()

    async def _fake_llm(
        _client: Any, prompt: str, _summary: str, _skill: Any, **_kw: Any
    ) -> tuple[dict[str, Any], float, str]:
        if prompt.strip().lower() == "hey":
            return (
                {
                    "action": "answer",
                    "target_id": None,
                    "text": "Hey! I'm Bib, running locally on your Mac. How can I help?",
                    "keys": None,
                    "query": None,
                    "risk": "safe",
                },
                210.0,
                "Qwen3.5-2B-Q4_K_M",
            )
        # Simulate strict Contract v2 / Distil model emitting text=null for answer
        return (
            {
                "action": "answer",
                "target_id": None,
                "text": None,
                "keys": None,
                "query": None,
                "risk": "safe",
            },
            175.0,
            "Qwen3.5-2B-Q4_K_M",
        )

    async def _fake_local_answer(
        _client: Any, prompt: str, ax_data: dict[str, Any] | None, _skill: Any = None
    ) -> tuple[str, float]:
        app_name = ((ax_data or {}).get("app") or {}).get("name", "your Mac")
        return (
            f"I can guide you around {app_name}, point at buttons, and answer questions offline.",
            190.0,
        )

    monkeypatch.setattr(server, "telemetry_store", test_store)
    monkeypatch.setattr(server, "voice_daemon", test_voice)
    monkeypatch.setattr(server, "twofa_gate", test_gate)
    monkeypatch.setattr(server, "ax_adapter", stub_ax)
    monkeypatch.setattr(server, "query_local_llm", _fake_llm)
    monkeypatch.setattr(server, "generate_local_answer", _fake_local_answer)
    server.pending_actions.clear()

    try:
        with TestClient(server.app) as client:
            # (a1) Base Qwen3.5-2B provides direct text in Contract v2 answer
            r1 = client.post("/api/command", json={"prompt": "hey", "dry_run": True})
            assert r1.status_code == 200
            d1 = r1.json()
            assert d1["action"] == "answer"
            assert d1["text"] == "Hey! I'm Bib, running locally on your Mac. How can I help?"
            assert d1["speech"] == d1["text"]
            assert server.BASE_SYSTEM_PROMPT.startswith("You are Bib,")
            assert server.CONVERSATIONAL_SYSTEM_PROMPT.startswith("You are Bib,")
            assert server._is_plain_greeting("hey bib") is True
            assert d1["speech"] != "Answering locally from screen context."
            assert d1["target_rect"] is None
            assert d1["requires_approval"] is False
            assert d1["beam"] == "done"

            # (a2) Strict Contract v2 answer with text=null triggers local answer generator
            r2 = client.post(
                "/api/command",
                json={"prompt": "what can you do?", "require_approval": True},
            )
            assert r2.status_code == 200
            d2 = r2.json()
            assert d2["action"] == "answer"
            assert d2["text"] and "Finder" in d2["text"]
            assert d2["speech"] == d2["text"]
            assert d2["requires_approval"] is False
            assert stub_ax.executed_specs == []
    finally:
        server.pending_actions.clear()
        test_store.close()


@pytest.mark.anyio
async def test_query_local_llm_recovers_truncated_answer_json() -> None:
    truncated = (
        '{"action":"answer","target_id":null,"text":"Your screen shows Finder with Search and Downloads'
    )

    def _handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "model": "Qwen3.5-2B-Q4_K_M.gguf",
                "choices": [
                    {
                        "finish_reason": "length",
                        "message": {"role": "assistant", "content": truncated},
                    }
                ],
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as client:
        decision, llm_ms, model_used = await server.query_local_llm(
            client,
            prompt="explain what's on my screen",
            ax_summary='{"app_name":"Finder","window_title":"Home","elements":[],"user_goal":"explain"}',
            skill=None,
        )

    assert decision["action"] == "answer"
    assert decision["text"] == "Your screen shows Finder with Search and Downloads"
    assert decision["risk"] == "safe"
    assert model_used == "Qwen3.5-2B-Q4_K_M"
    assert llm_ms >= 0.0


def test_ui_action_goal_bounding_box_and_approval_axpress_dispatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PLOV_AX_BACKEND", "plov-ax")
    test_store = TelemetryStore(db_dir=tmp_path / "loop_chdb", database="plov_test_loop")
    test_voice = HybridVoiceDaemon(mode="auto", enabled=False)
    test_gate = Vonage2FAGate()
    stub_ax = _StubAXAdapter()

    async def _fake_llm(
        _client: Any, prompt: str, _summary: str, _skill: Any, **_kw: Any
    ) -> tuple[dict[str, Any], float, str]:
        if "where is" in prompt.lower():
            return (
                {
                    "action": "point",
                    "target_id": 3,
                    "text": None,
                    "keys": None,
                    "query": None,
                    "risk": "safe",
                },
                185.0,
                "Qwen3.5-2B-Q4_K_M",
            )
        return (
            {
                "action": "click",
                "target_id": 3,
                "text": None,
                "keys": None,
                "query": None,
                "risk": "safe",
            },
            195.0,
            "Qwen3.5-2B-Q4_K_M",
        )

    monkeypatch.setattr(server, "telemetry_store", test_store)
    monkeypatch.setattr(server, "voice_daemon", test_voice)
    monkeypatch.setattr(server, "twofa_gate", test_gate)
    monkeypatch.setattr(server, "ax_adapter", stub_ax)
    monkeypatch.setattr(server, "query_local_llm", _fake_llm)
    server.pending_actions.clear()

    try:
        with TestClient(server.app) as client:
            # (b) UI action goal -> click/point with valid target_id and bounding box
            point_resp = client.post(
                "/api/command",
                json={"prompt": "where is Search?", "require_approval": True, "pid": 479},
            )
            assert point_resp.status_code == 200
            p_body = point_resp.json()
            assert p_body["action"] == "point"
            assert p_body["target_id"] == 3
            assert p_body["target_rect"] == {"x": 760, "y": 90, "w": 180, "h": 28}
            assert p_body["requires_approval"] is True
            assert p_body["executed"] is False
            assert stub_ax.executed_specs == []

            # (c) Approval -> AXPress dispatch at verified bounding-box center
            click_resp = client.post(
                "/api/command",
                json={"prompt": "click Search", "require_approval": True, "pid": 479},
            )
            assert click_resp.status_code == 200
            c_body = click_resp.json()
            assert c_body["action"] == "click"
            assert c_body["target_id"] == 3
            assert c_body["target_rect"] == {"x": 760, "y": 90, "w": 180, "h": 28}
            assert c_body["requires_approval"] is True
            assert stub_ax.executed_specs == []

            approve_resp = client.post(
                f"/api/actions/{c_body['action_id']}/approve",
                json={"confirmed": True},
            )
            assert approve_resp.status_code == 200
            a_body = approve_resp.json()
            assert a_body["ok"] is True
            assert a_body["executed"] is True
            assert a_body["delivery"] == "ax_press"
            assert a_body["beam"] == "done"
            assert len(stub_ax.executed_specs) == 1
            spec = stub_ax.executed_specs[0]["action"]
            assert spec["pid"] == 479
            assert spec["x"] == 850
            assert spec["y"] == 104

            # Voice mode alias normalization from buddy-ui
            v_resp = client.post("/api/voice/mode", json={"mode": "offline", "muted": False})
            assert v_resp.status_code == 200
            assert v_resp.json()["mode"] == "offline_phonon"
            assert v_resp.json()["enabled"] is True
    finally:
        server.pending_actions.clear()
        test_store.close()


def test_missing_target_action_returns_honest_speech(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When the model returns click/point with no matching AX element, Bib reports it honestly."""
    monkeypatch.setenv("PLOV_AX_BACKEND", "plov-ax")
    test_store = TelemetryStore(db_dir=tmp_path / "miss_chdb", database="plov_test_miss")
    test_voice = HybridVoiceDaemon(mode="auto", enabled=False)
    stub_ax = _StubAXAdapter()

    async def _fake_missing_target(
        _client: Any, _prompt: str, _summary: str, _skill: Any, **_kw: Any
    ) -> tuple[dict[str, Any], float, str]:
        return (
            {"action": "click", "target_id": None, "text": None, "keys": None, "query": None, "risk": "safe"},
            120.0,
            "Qwen3.5-2B-Q4_K_M",
        )

    monkeypatch.setattr(server, "telemetry_store", test_store)
    monkeypatch.setattr(server, "voice_daemon", test_voice)
    monkeypatch.setattr(server, "ax_adapter", stub_ax)
    monkeypatch.setattr(server, "query_local_llm", _fake_missing_target)
    server.pending_actions.clear()

    try:
        with TestClient(server.app) as client:
            resp = client.post(
                "/api/command",
                json={"prompt": "click nonexistent button", "require_approval": True, "pid": 479},
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["requires_approval"] is False
            assert body["executed"] is False
            assert "Ready to press target control" not in body["speech"]
            assert "couldn't spot" in body["speech"].lower()
            assert "Finder" in body["speech"]
    finally:
        server.pending_actions.clear()
        test_store.close()
