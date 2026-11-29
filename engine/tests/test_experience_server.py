"""End-to-end engine tests for the Bib experience layer (stubbed AX + stubbed local LLM).

Covers the voice-turn router (chat vs action vs approval), clarify-instead-of-guess,
deterministic undo and browser search, grounding repair, verified auto-execution on voice,
multi-step plan gating, and that a spoken "yes" never bypasses 2FA.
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

_PYTEST_CHDB_DIR = tempfile.mkdtemp(prefix="plov_pytest_experience_chdb_")
os.environ.setdefault("PLOV_CHDB_DIR", _PYTEST_CHDB_DIR)
os.environ.setdefault("PLOV_CHDB_PATH", _PYTEST_CHDB_DIR)
atexit.register(lambda: shutil.rmtree(_PYTEST_CHDB_DIR, ignore_errors=True))

ENGINE_DIR = Path(__file__).resolve().parent.parent
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

import agent_desktop  # noqa: E402
import multistep  # noqa: E402
import persona  # noqa: E402
import server  # noqa: E402
from telemetry import TelemetryStore  # noqa: E402
from voice import HybridVoiceDaemon  # noqa: E402
from vonage_2fa import Vonage2FAGate  # noqa: E402


def _el(eid: int, role: str, title: str, x: int = 100, y: int = 100) -> dict[str, Any]:
    return {"id": eid, "role": role, "title": title, "x": x, "y": y, "w": 120, "h": 24, "enabled": True}


class _ScreenAX(agent_desktop.AgentDesktopAdapter):
    def __init__(self, app: str, elements: list[dict[str, Any]]) -> None:
        super().__init__()
        self.app = app
        self.elements = elements
        self.executed: list[dict[str, Any]] = []

    async def snapshot_async(self, **_kwargs: Any) -> dict[str, Any]:
        return {
            "ok": True,
            "trusted": True,
            "backend": "plov-ax",
            "capture_ms": 9.0,
            "app": {"name": self.app, "bundle_id": "", "pid": 777},
            "window": {"title": self.app, "x": 0, "y": 0, "w": 1200, "h": 800},
            "elements": self.elements,
        }

    async def execute_async(self, action: dict[str, Any], *, confirmed: bool = False, timeout_sec: float = 8.0) -> dict[str, Any]:
        blocked = agent_desktop._check_destructive_action(action) if not confirmed else None
        if blocked:
            return {"ok": False, "blocked": True, "reason": blocked, "backend": "plov-ax", "duration_ms": 0.0}
        self.executed.append(dict(action))
        return {
            "ok": True,
            "blocked": False,
            "backend": "plov-ax",
            "duration_ms": 3.0,
            "delivery": "ax_press",
            "pressed_label": action.get("label"),
        }


FINDER = [
    _el(6, "AXButton", "Teilen"),
    _el(8, "AXMenuButton", "Aktion"),
    _el(13, "AXRow", "Programme", y=200),
    _el(15, "AXRow", "Dokumente", y=240),
    _el(16, "AXRow", "Downloads", y=260),
    _el(26, "AXRow", "Papierkorb", y=300),
]
SAFARI = [
    _el(5, "AXButton", "Neuer Tab"),
    _el(16, "AXTextField", "Intelligentes Suchfeld", y=40),
    _el(17, "AXButton", "Zurück"),
]


@pytest.fixture()
def engine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    store = TelemetryStore(db_dir=tmp_path / "chdb", database="plov_test_experience")
    monkeypatch.setattr(server, "telemetry_store", store)
    monkeypatch.setattr(server, "voice_daemon", HybridVoiceDaemon(mode="offline_phonon", enabled=False))
    monkeypatch.setattr(server, "twofa_gate", Vonage2FAGate())
    monkeypatch.setattr(server, "persona_state", persona.PersonaState(spicy_mode=True))
    server.pending_actions.clear()
    calls: dict[str, Any] = {"decision": None, "llm_calls": 0, "plan": None}

    async def _fake_decision(_client: Any, _prompt: str, _summary: str, _skill: Any, **_kw: Any):
        calls["llm_calls"] += 1
        return dict(calls["decision"] or {"action": "answer", "target_id": None, "text": "ok", "keys": None, "query": None, "risk": "safe"}), 120.0, "Qwen3.5-2B-Q4_K_M"

    async def _fake_answer(_client: Any, prompt: str, _ax: Any, _skill: Any = None, **_kw: Any):
        return f"Bib says: {prompt}", 50.0

    async def _fake_plan(_client: Any, _prompt: str, _ax: Any, **_kw: Any):
        return calls["plan"], 300.0, "bib-qwen3.5-4b-r3-lora"

    async def _fake_tokens(_client: Any, _prompt: str, **_kwargs: Any):
        for tok in ["Canberra. ", "Not Sydney."]:
            yield tok

    async def _fake_chat_endpoint():
        return server.model_router.fast_url, server.FAST_TIER

    monkeypatch.setattr(server, "query_local_llm", _fake_decision)
    monkeypatch.setattr(server, "generate_local_answer", _fake_answer)
    monkeypatch.setattr(server, "query_local_plan", _fake_plan)
    monkeypatch.setattr(server, "iter_local_voice_tokens", _fake_tokens)
    monkeypatch.setattr(server, "resolve_chat_endpoint", _fake_chat_endpoint)
    try:
        yield calls
    finally:
        server.pending_actions.clear()
        store.close()


def _voice(client: TestClient, prompt: str) -> dict[str, Any]:
    resp = client.post("/api/voice/stream-turn", json={"prompt": prompt, "voice_enabled": False, "stream": False, "pid": 777})
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_voice_action_executes_verified_target_and_speaks_outcome(engine: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    ax = _ScreenAX("Finder", FINDER)
    monkeypatch.setattr(server, "ax_adapter", ax)
    # The 2B answered instead of acting; grounding must turn this into a click on "Programme".
    engine["decision"] = {"action": "answer", "target_id": None, "text": "Look in the sidebar.", "keys": None, "query": None, "risk": "safe"}
    with TestClient(server.app) as client:
        done = _voice(client, "Hey big, open Applications")
    assert done["action"] == "click"
    assert done["executed"] is True
    assert done["target_label"] == "Programme"
    assert ax.executed and ax.executed[0]["label"] == "Programme"
    assert "Programme" in done["speech"]


def test_voice_chat_never_touches_the_screen(engine: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    ax = _ScreenAX("Finder", FINDER)
    monkeypatch.setattr(server, "ax_adapter", ax)
    with TestClient(server.app) as client:
        done = _voice(client, "What is the capital of Australia?")
    assert done["text"] == "Canberra. Not Sydney."
    assert engine["llm_calls"] == 0 and not ax.executed


def test_voice_quick_answers_are_exact(engine: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(server, "ax_adapter", _ScreenAX("Finder", FINDER))
    with TestClient(server.app) as client:
        math = _voice(client, "What is 17 times 23?")
        weather = _voice(client, "What's the weather in Berlin right now?")
        joke = _voice(client, "Tell me a joke")
    assert "391" in math["text"]
    assert "offline" in weather["text"].lower() and "°" not in weather["text"]
    assert joke["routing_reason"] == "quick_answer:joke"


def test_vague_command_asks_instead_of_clicking(engine: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    ax = _ScreenAX("Finder", FINDER)
    monkeypatch.setattr(server, "ax_adapter", ax)
    engine["decision"] = {"action": "click", "target_id": 6, "text": None, "keys": None, "query": None, "risk": "safe"}
    with TestClient(server.app) as client:
        body = client.post("/api/command", json={"prompt": "click it", "require_approval": True}).json()
    assert body["action"] == "answer" and body.get("clarify") is True
    assert body["speech"].endswith("?")
    assert engine["llm_calls"] == 0 and not ax.executed and not server.pending_actions


def test_undo_is_a_deterministic_cmd_z(engine: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    ax = _ScreenAX("Safari", SAFARI)
    monkeypatch.setattr(server, "ax_adapter", ax)
    with TestClient(server.app) as client:
        done = _voice(client, "undo that")
    assert done["action"] == "hotkey" and done["keys"] == "cmd+z" and done["executed"] is True
    assert engine["llm_calls"] == 0


def test_browser_search_types_into_address_field_and_submits(engine: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    ax = _ScreenAX("Safari", SAFARI)
    monkeypatch.setattr(server, "ax_adapter", ax)
    with TestClient(server.app) as client:
        body = client.post("/api/command", json={"prompt": "search for llama.cpp github", "require_approval": True}).json()
    assert body["action"] == "type" and body["requires_approval"] is True
    assert body["target_label"] == "Intelligentes Suchfeld"
    pending = server.pending_actions[body["action_id"]]["action_spec"]
    assert pending["text"] == "llama.cpp github\n" and pending["x"] is not None


def test_destructive_voice_request_is_frozen_and_yes_never_bypasses_2fa(engine: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    ax = _ScreenAX("Finder", FINDER)
    monkeypatch.setattr(server, "ax_adapter", ax)
    engine["decision"] = {"action": "click", "target_id": 26, "text": None, "keys": None, "query": None, "risk": "safe"}
    with TestClient(server.app) as client:
        frozen = _voice(client, "Empty the trash")
        assert frozen["requires_confirmation"] is True and not frozen.get("executed")
        for banned in ("damn", "hell", "crap", "champ", "chief"):
            assert banned not in frozen["speech"].lower()
        follow_up = _voice(client, "yes do it")
    assert follow_up["action"] == "confirm_2fa" and follow_up["executed"] is False
    assert not ax.executed


def test_voice_yes_approves_and_no_cancels_pending_safe_actions(engine: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    ax = _ScreenAX("Finder", FINDER)
    monkeypatch.setattr(server, "ax_adapter", ax)
    engine["decision"] = {"action": "click", "target_id": 16, "text": None, "keys": None, "query": None, "risk": "safe"}
    with TestClient(server.app) as client:
        first = client.post("/api/command", json={"prompt": "click Downloads", "require_approval": True}).json()
        assert first["requires_approval"] is True
        yes = _voice(client, "Yes, do it.")
        assert yes["executed"] is True and ax.executed[-1]["label"] == "Downloads"
        client.post("/api/command", json={"prompt": "click Downloads", "require_approval": True})
        no = _voice(client, "No, cancel that.")
    assert no["action"] == "cancelled" and not server.pending_actions
    assert len(ax.executed) == 1


def test_multi_step_plan_runs_each_step_on_voice_and_waits_for_approval_when_typed(engine: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    ax = _ScreenAX("Safari", SAFARI)
    monkeypatch.setattr(server, "ax_adapter", ax)
    monkeypatch.setattr(server.model_router, "resolve_endpoint", _deep_endpoint)
    engine["plan"] = multistep.Plan(
        summary="New tab with apple.com.",
        steps=[
            multistep.PlanStep("hotkey", keys="cmd+t"),
            multistep.PlanStep("type", text="apple.com"),
            multistep.PlanStep("enter"),
        ],
    )
    with TestClient(server.app) as client:
        typed = client.post("/api/command", json={"prompt": "open a new tab and then go to apple.com", "require_approval": True}).json()
        assert typed["action"] == "plan" and typed["requires_approval"] is True and not ax.executed
        approved = client.post(f"/api/actions/{typed['action_id']}/approve", json={"confirmed": False}).json()
        assert approved["ok"] is True
        assert [a["action"] for a in ax.executed] == ["hotkey", "type", "hotkey"]
        ax.executed.clear()
        voiced = _voice(client, "open a new tab and then go to apple.com")
    assert voiced["action"] == "plan" and voiced["executed"] is True
    assert [a.get("keys") or a.get("text") for a in ax.executed] == ["cmd+t", "apple.com", "return"]


def test_destructive_plan_step_freezes_the_whole_plan(engine: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    ax = _ScreenAX("Finder", FINDER)
    monkeypatch.setattr(server, "ax_adapter", ax)
    monkeypatch.setattr(server.model_router, "resolve_endpoint", _deep_endpoint)
    engine["plan"] = multistep.Plan(
        summary="Clean up.",
        steps=[multistep.PlanStep("click", target="Downloads"), multistep.PlanStep("hotkey", keys="cmd+backspace")],
    )
    with TestClient(server.app) as client:
        # Prompt itself is innocent; the planner's second step is destructive.
        body = client.post("/api/command", json={"prompt": "open Downloads and then tidy it up", "require_approval": True}).json()
    assert body["requires_confirmation"] is True and body["executed"] is False
    assert not ax.executed


async def _deep_endpoint(_client: Any, _tier: Any) -> tuple[str, Any, bool, str | None]:
    return "http://127.0.0.1:9", server.DEEP_TIER, False, None


def test_persona_messages_reach_the_chat_model(monkeypatch: pytest.MonkeyPatch) -> None:
    messages = server.build_chat_messages("Tell me something about bees", spicy_mode=False)
    assert messages[0]["content"] == persona.BIB_CLEAN_SYSTEM_PROMPT
    assert messages[-1]["content"].endswith("[reply language: English]")
    english = server.build_chat_messages("Hey big, who won the World Cup 2014?", spicy_mode=True)
    assert english[-1]["content"].startswith("who won the World Cup 2014?")
    assert server.clean_spoken_reply('BIP: "**Done** 😄"') == "Done"
    assert server.clean_spoken_reply('Bib: "**Done** 😄"') == "Done"
    assert json.dumps(messages, ensure_ascii=False)
