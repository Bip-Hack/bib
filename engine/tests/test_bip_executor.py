"""Bip harness bridge: `/api/command` and voice turns drive the Bip daemon and BipNative.

Covers the ui.sock NDJSON client against a fake Bip daemon (same framing as bip/core/daemon.py),
the Wi-Fi honesty regression end to end through the engine API, and the fallback to the engine's
own pipeline when the harness did nothing (for example with no model loaded).
"""

from __future__ import annotations

import asyncio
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

_PYTEST_CHDB_DIR = tempfile.mkdtemp(prefix="plov_pytest_bip_chdb_")
os.environ.setdefault("PLOV_CHDB_DIR", _PYTEST_CHDB_DIR)
os.environ.setdefault("PLOV_CHDB_PATH", _PYTEST_CHDB_DIR)
atexit.register(lambda: shutil.rmtree(_PYTEST_CHDB_DIR, ignore_errors=True))

ENGINE_DIR = Path(__file__).resolve().parent.parent
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

import persona  # noqa: E402
import server  # noqa: E402
from bip_executor import BipExecutor, wants_bip_executor  # noqa: E402
from system_control import SystemControl, load_bip_firewall  # noqa: E402
from telemetry import TelemetryStore  # noqa: E402
from voice import HybridVoiceDaemon  # noqa: E402

from test_system_control import FakeMac, FakeNative, FakeReader  # noqa: E402


class FakeBipDaemon:
    """Minimal ui.sock server: answers each command in order, like `_BipIPCServer._handle_client`."""

    def __init__(self, socket_path: Path, script: dict[str, list[dict[str, Any]]]) -> None:
        self.socket_path = socket_path
        self.script = script
        self.received: list[dict[str, Any]] = []
        self._server: asyncio.AbstractServer | None = None

    async def __aenter__(self) -> "FakeBipDaemon":
        self._server = await asyncio.start_unix_server(self._handle, path=str(self.socket_path))
        return self

    async def __aexit__(self, *_exc: Any) -> None:
        assert self._server is not None
        self._server.close()
        await self._server.wait_closed()

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        while True:
            line = await reader.readline()
            if not line:
                break
            cmd = json.loads(line)
            self.received.append(cmd)
            if cmd["type"] == "query_telemetry":
                events = [{"type": "telemetry_snapshot", "summary": [], "security_events": []}]
            else:
                events = self.script.get(str(cmd.get("text") or cmd.get("type")), [])
            for event in events:
                writer.write((json.dumps(event) + "\n").encode())
            await writer.drain()
        writer.close()


def _short_socket_dir() -> Path:
    # AF_UNIX paths are capped near 104 bytes on macOS; pytest's tmp_path is often longer.
    return Path(tempfile.mkdtemp(prefix="bipx_", dir="/tmp"))


OPEN_CALCULATOR_EVENTS = [
    {"type": "transcript", "turn_id": "t_1", "text": "open calculator", "is_final": True, "stt_ms": 0},
    {"type": "tool_event", "turn_id": "t_1", "step": 1, "tool": "open_app", "args": {"app": "Calculator"}, "status": "running", "ms": 0, "detail": ""},
    {"type": "tool_event", "turn_id": "t_1", "step": 1, "tool": "open_app", "args": {"app": "Calculator"}, "status": "ok", "ms": 84.0, "detail": "Opened Calculator"},
    {"type": "latency", "turn_id": "t_1", "model": "distil-qwen35-2b-q4", "llm_ms": 180},
]


def test_run_turn_collects_one_turn_until_the_end_marker() -> None:
    sock_dir = _short_socket_dir()

    async def scenario() -> Any:
        ui = sock_dir / "ui.sock"
        native = sock_dir / "native.sock"
        native.touch()
        async with FakeBipDaemon(ui, {"open calculator": OPEN_CALCULATOR_EVENTS}) as daemon:
            result = await BipExecutor(ui_socket=ui, native_socket=native).run_turn("open calculator")
        return daemon, result

    try:
        daemon, result = asyncio.run(scenario())
    finally:
        shutil.rmtree(sock_dir, ignore_errors=True)
    assert [c["type"] for c in daemon.received] == ["text_command", "query_telemetry"]
    assert result.ok and result.error is None
    assert result.transcript == "open calculator"
    assert [(s.tool, s.status) for s in result.steps] == [("open_app", "ok")]  # running -> ok is one step
    assert result.mutated and result.handled
    assert result.latency["model"] == "distil-qwen35-2b-q4"


def test_no_model_answer_is_not_treated_as_handled() -> None:
    sock_dir = _short_socket_dir()
    no_model = [
        {"type": "status", "state": "speaking", "say": "No local model loaded."},
        {"type": "answer_card", "turn_id": "t_2", "source": "local", "text": "No local model loaded."},
    ]

    async def scenario() -> Any:
        ui = sock_dir / "ui.sock"
        native = sock_dir / "native.sock"
        native.touch()
        async with FakeBipDaemon(ui, {"volume 25": no_model}):
            return await BipExecutor(ui_socket=ui, native_socket=native).run_turn("volume 25")

    try:
        result = asyncio.run(scenario())
    finally:
        shutil.rmtree(sock_dir, ignore_errors=True)
    assert result.ok and result.spoken == ["No local model loaded."]
    assert not result.executed_steps


def test_unreachable_daemon_is_an_error_not_a_hang() -> None:
    result = asyncio.run(BipExecutor(ui_socket="/nonexistent/x/ui.sock", native_socket="/nonexistent/x/n.sock").run_turn("open notes"))
    assert not result.ok and "unreachable" in (result.error or "")


def test_routing_vocabulary() -> None:
    for text in ("open calculator", "open spotify", "take a screenshot", "open bluetooth settings", "go to downloads"):
        assert wants_bip_executor(text), text
    for text in ("tell me a joke", "who are you", "what's the capital of australia"):
        assert not wants_bip_executor(text), text


# --- engine API ----------------------------------------------------------------------------------


@pytest.fixture()
def engine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    store = TelemetryStore(db_dir=tmp_path / "chdb", database="plov_test_bip")
    monkeypatch.setattr(server, "telemetry_store", store)
    monkeypatch.setattr(server, "voice_daemon", HybridVoiceDaemon(mode="offline_phonon", enabled=False))
    monkeypatch.setattr(server, "persona_state", persona.PersonaState(spicy_mode=False))
    mac = FakeMac(wifi=True)
    clock = {"now": 1000.0}

    async def _no_sleep(_sec: float) -> None:
        clock["now"] += 0.5

    lane = SystemControl(
        native=FakeNative(mac),
        reader=FakeReader(mac),
        firewall=load_bip_firewall(),
        clock=lambda: clock["now"],
        sleep=_no_sleep,
    )
    monkeypatch.setattr(server, "system_control", lane)
    chat_calls: list[str] = []

    async def _fake_tokens(_client: Any, prompt: str, **_kwargs: Any):
        chat_calls.append(prompt)
        for tok in ["Wi-Fi's off, ", "your brain's still on."]:
            yield tok

    async def _fake_chat_endpoint():
        return server.model_router.fast_url, server.FAST_TIER

    monkeypatch.setattr(server, "iter_local_voice_tokens", _fake_tokens)
    monkeypatch.setattr(server, "resolve_chat_endpoint", _fake_chat_endpoint)
    server.pending_actions.clear()
    try:
        yield {"mac": mac, "chat_calls": chat_calls}
    finally:
        server.pending_actions.clear()
        store.close()


def _voice(client: TestClient, prompt: str) -> dict[str, Any]:
    resp = client.post("/api/voice/stream-turn", json={"prompt": prompt, "voice_enabled": False, "stream": False})
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_wifi_off_by_voice_executes_and_never_reaches_chat(engine: dict[str, Any]) -> None:
    with TestClient(server.app) as client:
        done = _voice(client, "just turn off the Wi-Fi settings")
    assert engine["chat_calls"] == []
    assert engine["mac"].executed == [("system_toggle", {"setting": "wifi", "state": "off"})]
    assert engine["mac"].state["wifi"] is False
    assert done["speech"] == "Wi-Fi off."


def test_wifi_still_on_followup_retries_instead_of_roasting(engine: dict[str, Any]) -> None:
    mac = engine["mac"]
    mac.ignore_changes = True
    with TestClient(server.app) as client:
        first = _voice(client, "just turn off the Wi-Fi settings")
        assert "still on" in first["speech"]
        mac.ignore_changes = False
        second = _voice(client, "It's still on")
    assert engine["chat_calls"] == []
    assert len(mac.executed) == 2 and mac.state["wifi"] is False
    assert second["speech"] == "Checked again: Wi-Fi off."


def test_command_api_reports_verified_tool_results(engine: dict[str, Any]) -> None:
    with TestClient(server.app) as client:
        resp = client.post("/api/command", json={"prompt": "turn off the wifi", "voice_enabled": False})
    body = resp.json()
    assert body["executed"] is True
    assert body["ax_backend"] == "bip-native"
    assert body["routing_reason"] == "system_control:action"
    assert body["tools"][0]["verified"] is True and body["tools"][0]["observed"] is False


def test_chat_cannot_claim_an_action_it_did_not_run(engine: dict[str, Any]) -> None:
    with TestClient(server.app) as client:
        done = _voice(client, "how are you doing today")
    assert engine["chat_calls"]
    assert "Wi-Fi's off" not in done["speech"]
    assert done["speech"].startswith("I didn't change anything.")


def test_bip_harness_without_model_falls_back_to_engine_pipeline(engine: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    async def _no_model_turn(_text: str, **_kw: Any) -> Any:
        from bip_executor import BipTurnResult

        return BipTurnResult(ok=True, spoken=["No local model loaded."])

    monkeypatch.setattr(server.bip_executor, "should_route", lambda _p: True)
    monkeypatch.setattr(server.bip_executor, "run_turn", _no_model_turn)
    called: list[str] = []

    async def _fake_answer(_client: Any, prompt: str, _ax: Any, _skill: Any = None, **_kw: Any):
        called.append(prompt)
        return "Engine answer.", 10.0

    async def _fake_decision(*_a: Any, **_kw: Any):
        return {"action": "answer", "target_id": None, "text": "Engine answer.", "keys": None, "query": None, "risk": "safe"}, 50.0, "Qwen3.5-2B"

    from test_experience_server import _ScreenAX

    monkeypatch.setattr(server, "ax_adapter", _ScreenAX("Finder", []))
    monkeypatch.setattr(server, "generate_local_answer", _fake_answer)
    monkeypatch.setattr(server, "query_local_llm", _fake_decision)
    with TestClient(server.app) as client:
        body = client.post("/api/command", json={"prompt": "open calculator", "voice_enabled": False}).json()
    assert body.get("ax_backend") != "bip-native"
    assert body.get("routing_reason") != "bip_executor"


def test_failed_harness_tool_is_reported_not_retried_elsewhere(engine: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    from bip_executor import BipToolStep, BipTurnResult

    async def _missing_app(_text: str, **_kw: Any) -> Any:
        return BipTurnResult(
            ok=True,
            steps=[BipToolStep(tool="open_app", args={"app": "Spotify"}, status="error", detail="not found", ms=37.0)],
            spoken=["I looked everywhere, no Spotify here."],
        )

    async def _must_not_run(*_a: Any, **_kw: Any):
        raise AssertionError("engine pipeline must not take over a failed harness tool")

    monkeypatch.setattr(server.bip_executor, "should_route", lambda _p: True)
    monkeypatch.setattr(server.bip_executor, "run_turn", _missing_app)
    monkeypatch.setattr(server, "query_local_llm", _must_not_run)
    with TestClient(server.app) as client:
        body = client.post("/api/command", json={"prompt": "open spotify", "voice_enabled": False}).json()
    assert body["executed"] is False
    assert body["speech"] == "I looked everywhere, no Spotify here."
    assert body["routing_reason"] == "bip_executor"


def test_executor_mode_switch_keeps_our_models_selectable(engine: dict[str, Any]) -> None:
    try:
        with TestClient(server.app) as client:
            body = client.post("/api/executor/mode", json={"mode": "plov"}).json()
            assert body["bip"]["mode"] == "plov" and body["bip"]["enabled"] is False
            assert server.bip_executor.should_route("open calculator") is False
            assert client.post("/api/executor/mode", json={"mode": "nope"}).status_code == 422
    finally:
        server.bip_executor.set_mode("auto")


def test_health_and_results_say_which_model_did_what(engine: dict[str, Any]) -> None:
    with TestClient(server.app) as client:
        roles = client.get("/api/executor/status").json()["model_roles"]
        body = client.post("/api/command", json={"prompt": "turn off the wifi", "voice_enabled": False}).json()
    assert set(roles) >= {"executor", "planner", "persona", "system_control"}
    assert roles["persona"]["by"] == "BIP (Distil)" and roles["planner"]["by"] == "BIP (Distil)"
    assert body["model_roles"]["system_control"]["label"].startswith("BipNative")


def test_safe_actions_run_without_asking_by_default() -> None:
    from settings_store import EngineSettingsStore

    assert EngineSettingsStore.__dataclass_fields__["approval_policy"].default == "risky_only"


def test_typed_command_goes_executor_first_then_speaks(engine: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    from bip_executor import BipToolStep, BipTurnResult

    async def _ran_tool(_text: str, **_kw: Any) -> Any:
        return BipTurnResult(
            ok=True,
            steps=[BipToolStep(tool="take_screenshot", args={}, status="ok", detail="", ms=84.0)],
        )

    async def _must_not_run(*_a: Any, **_kw: Any):
        raise AssertionError("executor-first: no browser or LLM route may run before the Bip harness")

    monkeypatch.setattr(server.bip_executor, "should_route", lambda _p: True)
    monkeypatch.setattr(server.bip_executor, "run_turn", _ran_tool)
    monkeypatch.setattr(server, "_resolve_browser_route", _must_not_run)
    monkeypatch.setattr(server, "query_local_llm", _must_not_run)
    with TestClient(server.app) as client:
        body = client.post("/api/command", json={"prompt": "take a screenshot", "voice_enabled": False}).json()
    assert body["executed"] is True and body["routing_reason"] == "bip_executor"
    assert body["speech"] == "Screenshot taken."
    assert body["model"] == "Bip Iter5 2B (MLX executor)"


def test_voice_action_request_goes_to_executor_not_chat(engine: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    from bip_executor import BipToolStep, BipTurnResult

    ran: list[str] = []

    async def _wrote(text: str, **_kw: Any) -> Any:
        ran.append(text)
        return BipTurnResult(ok=True, steps=[BipToolStep(tool="create_note", args={"body": "hello jury"}, status="ok", detail="", ms=90.0)])

    monkeypatch.setattr(server.bip_executor, "sockets_present", lambda: True)
    monkeypatch.setattr(server.bip_executor, "run_turn", _wrote)
    assert server._executor_takes("write a note saying hello jury")
    assert server._executor_takes("dump the messy notes into my inbox")
    assert not server._executor_takes("are you smarter than siri?")
    with TestClient(server.app) as client:
        body = client.post("/api/command", json={"prompt": "dump the messy notes into my inbox", "voice_enabled": False}).json()
    assert body["routing_reason"] == "bip_executor" and ran == ["dump the messy notes into my inbox"]


def test_bip_failure_verdict_beats_an_ok_tool_event(engine: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    from bip_executor import BipToolStep, BipTurnResult

    async def _not_up(_text: str, **_kw: Any) -> Any:
        return BipTurnResult(
            ok=True,
            steps=[BipToolStep(tool="open_app", args={"app": "Notes"}, status="ok", detail="", ms=80.0)],
            spoken=["Notes didn't come up, sorry."],
        )

    monkeypatch.setattr(server.bip_executor, "should_route", lambda _p: True)
    monkeypatch.setattr(server.bip_executor, "run_turn", _not_up)
    with TestClient(server.app) as client:
        body = client.post("/api/command", json={"prompt": "dump the messy notes into my inbox", "voice_enabled": False}).json()
    assert "Notes didn't come up" in body["speech"] and "is up" not in body["speech"]
    assert body["beam"] == "alert"


@pytest.mark.parametrize(
    ("spoken", "expect", "beam"),
    [
        ("Couldn't take the screenshot.", "Couldn't take the screenshot.", "alert"),
        ("I don't remember your old wallpaper, sorry!", "old wallpaper", "alert"),
        ("Wallpaper set.", "Wallpaper set.", "done"),
    ],
)
def test_bip_lane_turn_without_tool_events_is_handled_never_chat(
    engine: dict[str, Any], monkeypatch: pytest.MonkeyPatch, spoken: str, expect: str, beam: str
) -> None:
    from bip_executor import BipTurnResult

    async def _lane(_text: str, **_kw: Any) -> Any:
        return BipTurnResult(ok=True, steps=[], spoken=[spoken])

    async def _no_chat(*_a: Any, **_kw: Any) -> Any:
        raise AssertionError("a turn Bip answered must not reach the engine's chat or click path")

    monkeypatch.setattr(server.bip_executor, "should_route", lambda _p: True)
    monkeypatch.setattr(server.bip_executor, "run_turn", _lane)
    monkeypatch.setattr(server, "query_local_llm", _no_chat)
    with TestClient(server.app) as client:
        body = client.post("/api/command", json={"prompt": "take a screenshot and make it my wallpaper", "voice_enabled": False}).json()
    assert body["routing_reason"] == "bip_executor"
    assert expect in body["speech"] and body["beam"] == beam
