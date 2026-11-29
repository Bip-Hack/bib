"""Unit and integration tests for engine/agent_desktop.py, 4B model discovery, and safety invariants.

Covers:
1. agent-desktop snapshot JSON parsing (nested tree -> normalized nodes with @s...:e... refs,
   AX* roles, names, bounds, and measured latency_ms).
2. Ref-based execution CLI command construction and dispatch (click, double_click, type,
   press, focus, launch, scroll).
3. Automatic graceful fallback to plov-ax when agent-desktop is absent, disabled via
   PLOV_AX_BACKEND=plov-ax, or errors/times out — observing `backend: "agent-desktop" | "plov-ax"`.
4. CRITICAL SAFETY INVARIANT: Destructive actions NEVER execute via agent-desktop or plov-ax
   before confirmation / Vonage Verify v2 2FA verification (both in engine/server.py and
   defense-in-depth inside agent_desktop.py).
5. 4B-first local GGUF auto-discovery, /health + /api/health + WS hello metadata, and chDB
   ax_backend telemetry logging.
6. Live agent-desktop CLI smoke test when the binary is installed on macOS.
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

_PYTEST_CHDB_DIR = tempfile.mkdtemp(prefix="plov_pytest_ad_chdb_")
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


SAMPLE_SNAPSHOT_ENVELOPE: dict[str, Any] = {
    "version": "2.6",
    "ok": True,
    "command": "snapshot",
    "data": {
        "app": "Safari",
        "complete": True,
        "ref_count": 3,
        "snapshot_id": "s8f3k2p9",
        "tree": {
            "role": "window",
            "name": "Big Berlin Hack",
            "bounds": {"x": 0.0, "y": 25.0, "width": 1440.0, "height": 875.0},
            "children": [
                {
                    "role": "textfield",
                    "name": "Address and Search",
                    "value": "https://example.org",
                    "ref_id": "@s8f3k2p9:e1",
                    "bounds": {"x": 200.0, "y": 42.0, "width": 600.0, "height": 28.0},
                    "available_actions": ["SetFocus", "Type"],
                },
                {
                    "role": "button",
                    "name": "Export PDF",
                    "ref_id": "@s8f3k2p9:e2",
                    "bounds": {"x": 860.0, "y": 42.0, "width": 100.0, "height": 28.0},
                    "available_actions": ["Click"],
                },
                {
                    "role": "button",
                    "name": "Delete Account",
                    "ref_id": "@s8f3k2p9:e3",
                    "bounds": {"x": 980.0, "y": 42.0, "width": 120.0, "height": 28.0},
                    "available_actions": ["Click"],
                },
            ],
        },
    },
}


# ---------------------------------------------------------------------------
# 1. Snapshot Parsing & Normalization
# ---------------------------------------------------------------------------


def test_parse_snapshot_tree_normalizes_refs_roles_and_bounds() -> None:
    snap = agent_desktop.parse_snapshot_tree(SAMPLE_SNAPSHOT_ENVELOPE, latency_ms=27.456)
    assert snap["ok"] is True
    assert snap["backend"] == "agent-desktop"
    assert snap["snapshot_id"] == "s8f3k2p9"
    assert snap["latency_ms"] == 27.46
    assert snap["capture_ms"] == 27.46
    assert snap["app"]["name"] == "Safari"
    assert snap["window"] == {"title": "Big Berlin Hack", "x": 0, "y": 25, "w": 1440, "h": 875}
    assert len(snap["elements"]) == 3

    e1, e2, e3 = snap["elements"]
    assert e1["id"] == 1
    assert e1["ref"] == "@s8f3k2p9:e1"
    assert e1["role"] == "AXTextField"
    assert e1["name"] == "Address and Search"
    assert e1["bounds"] == {"x": 200, "y": 42, "w": 600, "h": 28}

    assert e2["id"] == 2
    assert e2["ref"] == "@s8f3k2p9:e2"
    assert e2["role"] == "AXButton"
    assert e2["title"] == "Export PDF"

    assert e3["ref"] == "@s8f3k2p9:e3"
    assert e3["title"] == "Delete Account"


# ---------------------------------------------------------------------------
# 2. Ref-Based Execution & CLI Flags
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_agent_desktop_ref_execution_cli_commands(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PLOV_AX_BACKEND", "auto")
    recorded_cmds: list[list[str]] = []

    adapter = agent_desktop.AgentDesktopAdapter(binary="/usr/local/bin/agent-desktop")
    monkeypatch.setattr(adapter, "binary_path", lambda: "/usr/local/bin/agent-desktop")

    async def _fake_run(args: list[str], *, timeout_sec: float = 8.0) -> tuple[int, dict[str, Any], float]:
        recorded_cmds.append(args)
        return 0, {"ok": True, "data": {"disposition": {"delivery": "semantic"}}}, 12.5

    monkeypatch.setattr(adapter, "_run_agent_desktop", _fake_run)

    cases = [
        ({"action": "click", "ref": "@s1:e2", "label": "Export PDF"}, ["click", "@s1:e2"]),
        ({"action": "double_click", "ref": "@s1:e2"}, ["--headed", "double-click", "@s1:e2"]),
        ({"action": "type", "ref": "@s1:e1", "text": "hello world"}, ["type", "@s1:e1", "hello world"]),
        ({"action": "press", "combo": "cmd+l", "app": "Safari"}, ["press", "cmd+l", "--app", "Safari"]),
        ({"action": "focus", "ref": "@s1:e1"}, ["focus", "@s1:e1"]),
        ({"action": "focus", "app": "Finder"}, ["focus-window", "--app", "Finder"]),
        ({"action": "launch", "app": "Notes"}, ["launch", "--activate", "Notes"]),
        ({"action": "scroll", "ref": "@s1:e5", "direction": "down", "amount": 4}, ["scroll", "@s1:e5", "--direction", "down", "--amount", "4"]),
    ]

    for action_payload, expected_args in cases:
        res = await adapter.execute_async(action_payload, confirmed=False)
        assert res["ok"] is True
        assert res["backend"] == "agent-desktop"
        assert res["blocked"] is False

    assert recorded_cmds == [exp for _, exp in cases]


# ---------------------------------------------------------------------------
# 3. Graceful Fallback to plov-ax (Missing Binary, Config, Error)
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_snapshot_and_execute_fallback_to_plov_ax_on_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PLOV_AX_BACKEND", "auto")
    fallback_calls: list[list[str]] = []

    async def _fake_plov_ax(args: list[str], timeout_sec: float = 5.0) -> tuple[int, dict[str, Any]]:
        fallback_calls.append(args)
        if args[0] == "dump":
            return 0, {
                "ok": True,
                "trusted": True,
                "capture_ms": 41.0,
                "app": {"name": "Notes", "bundle_id": "com.apple.Notes", "pid": 42},
                "elements": [
                    {"id": 1, "role": "AXButton", "title": "New Note", "x": 10, "y": 20, "w": 80, "h": 24}
                ],
            }
        return 0, {"ok": True, "blocked": False, "duration_ms": 14.0}

    adapter = agent_desktop.AgentDesktopAdapter(
        binary="/usr/local/bin/agent-desktop",
        fallback_runner=_fake_plov_ax,
    )
    monkeypatch.setattr(adapter, "binary_path", lambda: "/usr/local/bin/agent-desktop")

    async def _failing_agent_desktop(
        args: list[str], *, timeout_sec: float = 5.0
    ) -> tuple[int, dict[str, Any], float]:
        return 1, {"ok": False, "error": {"code": "TIMEOUT", "message": "app unresponsive"}}, 55.0

    monkeypatch.setattr(adapter, "_run_agent_desktop", _failing_agent_desktop)

    snap = await adapter.snapshot_async(app="Notes", max_nodes=120)
    assert snap["ok"] is True
    assert snap["backend"] == "plov-ax"
    assert "TIMEOUT" in snap["fallback_reason"]
    assert snap["elements"][0]["title"] == "New Note"

    exec_res = await adapter.execute_async(
        {"action": "click", "ref": "@s1:e1", "x": 50, "y": 32, "label": "New Note"}
    )
    assert exec_res["ok"] is True
    assert exec_res["backend"] == "plov-ax"
    assert "TIMEOUT" in exec_res["fallback_reason"]
    assert fallback_calls[0][:3] == ["dump", "--max-nodes", "120"]
    assert fallback_calls[1][:3] == ["click", "50", "32"]


@pytest.mark.anyio
async def test_plov_ax_forced_backend_skips_agent_desktop(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PLOV_AX_BACKEND", "plov-ax")
    ad_called = False

    async def _fake_plov_ax(args: list[str], timeout_sec: float = 5.0) -> tuple[int, dict[str, Any]]:
        return 0, {"ok": True, "trusted": True, "capture_ms": 22.0, "app": {"name": "Finder"}, "elements": []}

    adapter = agent_desktop.AgentDesktopAdapter(fallback_runner=_fake_plov_ax)

    async def _should_not_run(*_a: Any, **_kw: Any) -> tuple[int, dict[str, Any], float]:
        nonlocal ad_called
        ad_called = True
        return 0, {"ok": True}, 0.0

    monkeypatch.setattr(adapter, "_run_agent_desktop", _should_not_run)

    snap = await adapter.snapshot_async()
    assert ad_called is False
    assert snap["backend"] == "plov-ax"
    assert snap["fallback_reason"] == "configured_plov_ax"


# ---------------------------------------------------------------------------
# 4. CRITICAL SAFETY INVARIANT: Crimson 2FA Gate BEFORE Any AX Mutation
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_agent_desktop_adapter_blocks_destructive_actions_before_subprocess(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ad_invoked = False
    plov_invoked = False

    async def _fake_plov_ax(_args: list[str], _timeout: float = 5.0) -> tuple[int, dict[str, Any]]:
        nonlocal plov_invoked
        plov_invoked = True
        return 0, {"ok": True}

    adapter = agent_desktop.AgentDesktopAdapter(fallback_runner=_fake_plov_ax)
    monkeypatch.setattr(adapter, "binary_path", lambda: "/usr/local/bin/agent-desktop")

    async def _fake_ad(_args: list[str], *, timeout_sec: float = 5.0) -> tuple[int, dict[str, Any], float]:
        nonlocal ad_invoked
        ad_invoked = True
        return 0, {"ok": True}, 1.0

    monkeypatch.setattr(adapter, "_run_agent_desktop", _fake_ad)

    for dangerous in [
        {"action": "click", "ref": "@s1:e3", "label": "Delete Account"},
        {"action": "press", "combo": "cmd+q"},
        {"action": "type", "ref": "@s1:e1", "text": "rm -rf /tmp/prod"},
        {"action": "click", "ref": "@s1:e2", "prompt": "Wire 5000 EUR now"},
    ]:
        res = await adapter.execute_async(dangerous, confirmed=False)
        assert res["ok"] is False
        assert res["blocked"] is True

    assert ad_invoked is False
    assert plov_invoked is False


def test_server_crimson_2fa_gate_blocks_before_agent_desktop_or_plov_ax_mutation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("VONAGE_API_KEY", raising=False)
    monkeypatch.setenv("PLOV_AX_BACKEND", "auto")

    test_store = TelemetryStore(db_dir=tmp_path / "safety_chdb", database="plov_test_safety_ad")
    test_voice = HybridVoiceDaemon(mode="auto", enabled=False)
    test_gate = Vonage2FAGate()
    execute_calls: list[dict[str, Any]] = []

    class _StubAdapter(agent_desktop.AgentDesktopAdapter):
        def is_available(self) -> bool:
            return True

        def binary_path(self) -> str | None:
            return "/opt/homebrew/bin/agent-desktop"

        def version(self) -> str | None:
            return "agent-desktop 1.3.1"

        async def snapshot_async(self, **_kwargs: Any) -> dict[str, Any]:
            return agent_desktop.parse_snapshot_tree(SAMPLE_SNAPSHOT_ENVELOPE, latency_ms=19.2)

        async def execute_async(
            self, action: dict[str, Any], *, confirmed: bool = False, timeout_sec: float = 8.0
        ) -> dict[str, Any]:
            execute_calls.append({"action": action, "confirmed": confirmed})
            return {
                "ok": True,
                "blocked": False,
                "action": action["action"],
                "backend": "agent-desktop",
                "ref": action.get("ref"),
                "duration_ms": 11.4,
            }

    stub_adapter = _StubAdapter()
    monkeypatch.setattr(server, "telemetry_store", test_store)
    monkeypatch.setattr(server, "voice_daemon", test_voice)
    monkeypatch.setattr(server, "twofa_gate", test_gate)
    monkeypatch.setattr(server, "ax_adapter", stub_adapter)

    async def _fake_status(_args: list[str], timeout_sec: float = 5.0) -> tuple[int, dict[str, Any]]:
        return 0, {"ok": True, "trusted": True, "app": {"name": "Safari"}}

    monkeypatch.setattr(server, "run_ax_command", _fake_status)

    # LLM maliciously/naively returns low risk click on "Delete Account" (element 3, @s8f3k2p9:e3)
    async def _llm_clicks_delete(*_a: Any, **_kw: Any) -> tuple[dict[str, Any], float, str]:
        return (
            {
                "action": "click",
                "target_id": 3,
                "x": 1040,
                "y": 56,
                "text": None,
                "hotkey": None,
                "speech": "Clicking Delete Account.",
                "mood": "focused",
                "risk": "low",
            },
            180.0,
            "Qwen3.5-4B-Q4_K_M",
        )

    monkeypatch.setattr(server, "query_local_llm", _llm_clicks_delete)

    try:
        with TestClient(server.app) as client:
            # 1. Unconfirmed destructive command MUST freeze with Crimson alert & ZERO mutations
            blocked_resp = client.post(
                "/api/command",
                json={"prompt": "Click button 3", "dry_run": False, "confirmed": False},
            )
            assert blocked_resp.status_code == 200
            b_data = blocked_resp.json()
            assert b_data["requires_confirmation"] is True
            assert b_data["twofa_required"] is True
            assert b_data["executed"] is False
            assert b_data["beam"] == "alert"
            assert b_data["risk_level"] == "high_2fa"
            assert b_data["ax_backend"] == "agent-desktop"
            assert b_data["model_tier"] == "4B"
            assert execute_calls == []  # ZERO mutations dispatched!

            # 2. Complete Vonage 2FA sandbox verification -> then command is allowed to execute
            start_2fa = client.post(
                "/api/2fa/start",
                json={
                    "action_id": b_data["action_id"],
                    "reason": b_data["safety_reason"],
                    "channel": "silent_demo",
                },
            ).json()
            verify_2fa = client.post(
                "/api/2fa/verify",
                json={"request_id": start_2fa["request_id"], "code": start_2fa["sandbox_hint"]},
            ).json()
            assert verify_2fa["verified"] is True

            approved_resp = client.post(
                "/api/command",
                json={
                    "prompt": "Click button 3",
                    "dry_run": False,
                    "twofa_request_id": start_2fa["request_id"],
                },
            )
            assert approved_resp.status_code == 200
            a_data = approved_resp.json()
            assert a_data["executed"] is True
            assert a_data["beam"] == "done"
            assert a_data["ax_backend"] == "agent-desktop"
            assert len(execute_calls) == 1
            assert execute_calls[0]["confirmed"] is True
            assert execute_calls[0]["action"]["ref"] == "@s8f3k2p9:e3"

            # 3. Verify chDB logged ax_backend="agent-desktop"
            stats = client.get("/api/stats").json()
            assert stats["ax_backend_counts"].get("agent-desktop", 0) >= 2
            assert stats["recent_actions"][0]["ax_backend"] == "agent-desktop"
    finally:
        test_store.close()


# ---------------------------------------------------------------------------
# 5. 4B-First Model Auto-Discovery + /api/health + WS Hello Payload
# ---------------------------------------------------------------------------


def test_discover_local_model_prefers_4b_over_08b(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PLOV_MODEL_PATH", raising=False)
    monkeypatch.setenv("PLOV_MODEL_DIR", str(tmp_path))

    m08 = tmp_path / "Qwen3.5-0.8B-Q4_K_M.gguf"
    m08.write_bytes(b"gguf-08b")
    assert server.discover_local_model(tmp_path) == m08
    assert server.parse_model_metadata(m08)["model_tier"] == "0.8B"

    m4_dense = tmp_path / "Qwen3-4B-Instruct-2507-Q4_K_M.gguf"
    m4_dense.write_bytes(b"gguf-qwen3-4b")
    assert server.discover_local_model(tmp_path) == m4_dense
    meta_dense = server.parse_model_metadata(m4_dense)
    assert meta_dense["model_tier"] == "4B"
    assert meta_dense["model_quant"] == "Q4_K_M"

    m4_primary = tmp_path / "Qwen3.5-4B-Q4_K_M.gguf"
    m4_primary.write_bytes(b"gguf-qwen35-4b")
    assert server.discover_local_model(tmp_path) == m4_primary
    meta_primary = server.parse_model_metadata(m4_primary)
    assert meta_primary["model_file"] == "Qwen3.5-4B-Q4_K_M.gguf"
    assert meta_primary["model_tier"] == "4B"
    assert meta_primary["model_quant"] == "Q4_K_M"

    # Explicit PLOV_MODEL_PATH wins over auto-discovery
    monkeypatch.setenv("PLOV_MODEL_PATH", str(m08))
    assert server.discover_local_model(tmp_path) == m08


def test_health_and_ws_hello_expose_model_tier_and_ax_backend(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    m4 = tmp_path / "Qwen3.5-4B-Q4_K_M.gguf"
    m4.write_bytes(b"gguf-4b")
    monkeypatch.setenv("PLOV_MODEL_PATH", str(m4))
    monkeypatch.setenv("PLOV_AX_BACKEND", "auto")
    # Never read model metadata from whatever llama-server happens to be live on :8080.
    monkeypatch.setattr(server, "LLAMA_BASE_URL", "http://127.0.0.1:9")

    async def _fake_status(_args: list[str], timeout_sec: float = 5.0) -> tuple[int, dict[str, Any]]:
        return 0, {"ok": True, "trusted": True, "app": {"name": "Finder"}}

    monkeypatch.setattr(server, "run_ax_command", _fake_status)

    with TestClient(server.app) as client:
        for route in ("/health", "/api/health"):
            resp = client.get(route)
            assert resp.status_code == 200
            body = resp.json()
            assert body["model_file"] == "Qwen3.5-4B-Q4_K_M.gguf"
            assert body["model_tier"] == "4B"
            assert body["model_quant"] == "Q4_K_M"
            assert body["ax_backend"] in {"agent-desktop", "plov-ax"}
            assert "agent_desktop_available" in body

        with client.websocket_connect("/ws") as ws:
            hello = ws.receive_json()
            assert hello["type"] == "connected"
            assert hello["model_file"] == "Qwen3.5-4B-Q4_K_M.gguf"
            assert hello["model_tier"] == "4B"
            assert hello["model_quant"] == "Q4_K_M"
            assert hello["ax_backend"] in {"agent-desktop", "plov-ax"}


# ---------------------------------------------------------------------------
# 6. Live agent-desktop Smoke Test (runs when CLI is installed)
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not agent_desktop.is_available(), reason="agent-desktop CLI not installed")
@pytest.mark.anyio
async def test_live_agent_desktop_dock_snapshot_smoke(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PLOV_AX_BACKEND", "agent-desktop")
    adapter = agent_desktop.AgentDesktopAdapter()
    assert adapter.version() is not None

    snap = await adapter.snapshot_async(surface="dock", compact=True, interactive_only=True, timeout_sec=5.0)
    assert snap["backend"] == "agent-desktop"
    assert snap["ok"] is True
    assert snap["snapshot_id"]
    assert snap["latency_ms"] > 0
    assert len(snap["elements"]) > 0
    assert any(str(el.get("ref", "")).startswith("@") for el in snap["elements"])
