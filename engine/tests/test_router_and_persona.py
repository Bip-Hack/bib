"""Unit tests for Bib's two-tier 2B/8B lazy model router, Spicy/Clean persona toggle,
mandatory zero-joke safety guardrail, and strict trademark hygiene.
"""

from __future__ import annotations

import asyncio
import atexit
import base64
import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

_PYTEST_CHDB_DIR = tempfile.mkdtemp(prefix="plov_pytest_router_persona_chdb_")
os.environ.setdefault("PLOV_CHDB_DIR", _PYTEST_CHDB_DIR)
os.environ.setdefault("PLOV_CHDB_PATH", _PYTEST_CHDB_DIR)
atexit.register(lambda: shutil.rmtree(_PYTEST_CHDB_DIR, ignore_errors=True))

ENGINE_DIR = Path(__file__).resolve().parent.parent
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

import agent_desktop  # noqa: E402
import persona  # noqa: E402
import router  # noqa: E402
import server  # noqa: E402
from telemetry import TelemetryStore  # noqa: E402
from voice import HybridVoiceDaemon  # noqa: E402
from vonage_2fa import Vonage2FAGate  # noqa: E402


# Encoded list of trademarked franchise/character terms that must never appear
# anywhere in Bib's prompts or persona module.
_ENCODED_FORBIDDEN_TERMS: tuple[str, ...] = (
    "dG9ueSBzdGFyaw==",
    "c3Rhcms=",
    "aXJvbiBtYW4=",
    "aXJvbm1hbg==",
    "amFydmlz",
    "ai5hLnIudi5pLnM=",
    "ZnJpZGF5",
    "bWFydmVs",
    "YXZlbmdlcnM=",
)


class _StubAXAdapter(agent_desktop.AgentDesktopAdapter):
    async def snapshot_async(self, **_kwargs: Any) -> dict[str, Any]:
        return {
            "ok": True,
            "trusted": True,
            "backend": "plov-ax",
            "capture_ms": 14.0,
            "latency_ms": 14.0,
            "app": {"name": "Finder", "bundle_id": "com.apple.finder", "pid": 404},
            "window": {"title": "Workspace", "x": 40, "y": 40, "w": 1000, "h": 700},
            "elements": [
                {
                    "id": 1,
                    "role": "AXMenuBarItem",
                    "title": "File",
                    "x": 60,
                    "y": 4,
                    "w": 42,
                    "h": 22,
                    "enabled": True,
                },
                {
                    "id": 2,
                    "role": "AXMenuItem",
                    "title": "Export as PDF",
                    "x": 64,
                    "y": 140,
                    "w": 160,
                    "h": 24,
                    "enabled": True,
                },
                {
                    "id": 3,
                    "role": "AXButton",
                    "title": "Save",
                    "x": 520,
                    "y": 400,
                    "w": 90,
                    "h": 28,
                    "enabled": True,
                },
                {
                    "id": 7,
                    "role": "AXSearchField",
                    "title": "Search",
                    "x": 760,
                    "y": 80,
                    "w": 180,
                    "h": 28,
                    "enabled": True,
                },
                {
                    "id": 9,
                    "role": "AXButton",
                    "title": "Delete All",
                    "x": 760,
                    "y": 420,
                    "w": 110,
                    "h": 28,
                    "enabled": True,
                },
            ],
        }


# ---------------------------------------------------------------------------
# (a) 2B vs 8B Routing Rules, Lazy Loading, Idle Unload, Disk Guard & Fallback
# ---------------------------------------------------------------------------


def test_routing_policy_2b_vs_8b() -> None:
    # Fast tier (2B): greetings, short chat, simple single-target UI clicks/scrolls/hotkeys
    for fast_prompt in (
        "hey",
        "yo bib",
        "Click Search",
        "Where is the Save button?",
        "Scroll down",
        "Roast my open tabs",
    ):
        decision = router.decide_initial_route(fast_prompt)
        assert decision.tier == router.FAST_TIER, f"expected 2B for {fast_prompt!r}"
        assert decision.should_emit_filler is False

    # Deep tier (8B): Teach Mode, multi-step chains, complex multi-clause goals
    teach_decision = router.decide_initial_route(
        "How do I export this document as PDF?", is_teach_intent=True
    )
    assert teach_decision.tier == router.DEEP_TIER
    assert teach_decision.reason == "teach_mode"
    assert teach_decision.should_emit_filler is True

    multi_step = router.decide_initial_route(
        "Open File then choose Export as PDF and save it to Desktop"
    )
    assert multi_step.tier == router.DEEP_TIER
    assert multi_step.reason == "multi_step_task"
    assert multi_step.should_emit_filler is True

    complex_goal = router.decide_initial_route(
        "Compare the two open spreadsheets, debug why the total column mismatches, and explain what to fix"
    )
    assert complex_goal.tier == router.DEEP_TIER
    assert complex_goal.reason == "complex_goal"
    assert complex_goal.should_emit_filler is True


def test_low_confidence_2b_detection() -> None:
    elements_by_id = {3: {"id": 3, "role": "AXButton", "title": "Save"}}

    # Valid target -> confident
    is_low, reason = router.is_low_confidence_2b_output(
        {"action": "click", "target_id": 3, "risk": "safe"}, elements_by_id, "click Save"
    )
    assert is_low is False
    assert reason is None

    # Truncated / invalid JSON -> low confidence
    is_low, reason = router.is_low_confidence_2b_output(
        {"action": "answer", "target_id": None, "_truncated": True}, elements_by_id, "explain"
    )
    assert is_low is True
    assert reason == "invalid_or_truncated_json"

    # Hallucinated target_id -> low confidence
    is_low, reason = router.is_low_confidence_2b_output(
        {"action": "click", "target_id": 999, "risk": "safe"}, elements_by_id, "click Export"
    )
    assert is_low is True
    assert reason == "target_id_miss"

    # Ambiguous empty done fallback -> low confidence
    is_low, reason = router.is_low_confidence_2b_output(
        {"action": "done", "target_id": None, "text": None, "risk": "safe"},
        elements_by_id,
        "export this report",
    )
    assert is_low is True
    assert reason == "ambiguous_done_fallback"


def test_discover_8b_model_ignores_08b_and_finds_8b(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PLOV_DEEP_ALLOW_OVER_4B", "1")  # an 8B base is opt-in under the <= 4B rule
    m08 = tmp_path / "Qwen3.5-0.8B-Q4_K_M.gguf"
    m2 = tmp_path / "Qwen3.5-2B-Q4_K_M.gguf"
    m08.write_bytes(b"08b")
    m2.write_bytes(b"2b")
    assert router.discover_8b_model([tmp_path], explicit_path="") is None

    m8 = tmp_path / "Qwen3-8B-Q4_K_M.gguf"
    m8.write_bytes(b"8b")
    assert router.discover_8b_model([tmp_path], explicit_path="") == m8


@pytest.mark.anyio
async def test_lazy_spawn_idle_unload_disk_guard_and_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 1. Missing 8B model + tight disk (< 7 GB) -> refuses download & falls back cleanly to 2B
    monkeypatch.setattr(router, "get_free_disk_gb", lambda _p=None: 4.2)
    r_tight = router.ModelRouter(
        fast_url="http://127.0.0.1:18080",
        deep_port=18081,
        cache_dirs=[tmp_path],
        min_free_gb=7.0,
        auto_download=True,
        enable_lazy_spawn=True,
        health_checker=lambda _c, _u: asyncio.sleep(0, result=False),
    )
    async with httpx.AsyncClient() as client:
        url, tier, fb, reason = await r_tight.resolve_endpoint(client, router.DEEP_TIER)
    assert url == "http://127.0.0.1:18080"
    assert tier == router.FAST_TIER
    assert fb is True
    assert reason is not None and "insufficient_disk_space" in reason

    # 2. Cached deep GGUF (our trained 4B base) -> NOT spawned at init; lazily spawned on first deep request;
    #    auto-unloads when idle
    m8 = tmp_path / "Qwen3.5-4B-Q4_K_M.gguf"
    m8.write_bytes(b"fake-8b-gguf")

    class _FakeProc:
        def __init__(self) -> None:
            self.returncode: int | None = None
            self.terminated = False

        def terminate(self) -> None:
            self.terminated = True
            self.returncode = 0

        async def wait(self) -> int:
            return 0

    spawn_calls: list[tuple[Path, int]] = []
    active_proc: list[_FakeProc] = []

    async def _fake_spawner(model_path: Path, port: int) -> _FakeProc:
        spawn_calls.append((model_path, port))
        proc = _FakeProc()
        active_proc.append(proc)
        return proc

    async def _fake_health(_client: httpx.AsyncClient, base_url: str) -> bool:
        return base_url.endswith(":18081") and bool(active_proc) and active_proc[-1].returncode is None

    r_lazy = router.ModelRouter(
        fast_url="http://127.0.0.1:18080",
        deep_port=18081,
        cache_dirs=[tmp_path],
        idle_unload_sec=0.05,
        enable_lazy_spawn=True,
        spawner=_fake_spawner,
        health_checker=_fake_health,
    )
    assert spawn_calls == []
    assert r_lazy.deep_loaded is False

    async with httpx.AsyncClient() as client:
        # Fast request does NOT spawn 8B
        f_url, f_tier, f_fb, _ = await r_lazy.resolve_endpoint(client, router.FAST_TIER)
        assert (f_url, f_tier, f_fb) == ("http://127.0.0.1:18080", router.FAST_TIER, False)
        assert spawn_calls == []

        # Deep request lazily spawns 8B once
        d_url, d_tier, d_fb, d_reason = await r_lazy.resolve_endpoint(client, router.DEEP_TIER)
        assert (d_url, d_tier, d_fb, d_reason) == ("http://127.0.0.1:18081", router.DEEP_TIER, False, None)
        assert len(spawn_calls) == 1
        assert spawn_calls[0] == (m8, 18081)
        assert r_lazy.deep_loaded is True

        # Wait past idle_unload_sec and verify clean unload
        await asyncio.sleep(0.12)
        assert active_proc[-1].terminated is True
        assert r_lazy.deep_loaded is False


def test_command_low_confidence_escalation_emits_filler_and_falls_back_gracefully(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    test_store = TelemetryStore(db_dir=tmp_path / "esc_chdb", database="plov_test_esc")
    test_voice = HybridVoiceDaemon(mode="offline_phonon", enabled=True)
    spoken: list[str] = []
    monkeypatch.setattr(test_voice, "speak_nonblocking", lambda text, play=True: spoken.append(text))
    # This test covers the missing-8B fallback; a nearly full disk on the test machine would take the disk-guard branch instead.
    monkeypatch.setattr(router, "get_free_disk_gb", lambda _path=None: 100.0)

    # Case 1: 8B server available -> 2B target_id miss escalates to 8B with "One sec..." filler
    async def _healthy_both(_client: httpx.AsyncClient, _url: str) -> bool:
        return True

    test_router = router.ModelRouter(
        fast_url="http://127.0.0.1:18080",
        deep_port=18081,
        deep_url="http://127.0.0.1:18081",
        cache_dirs=[tmp_path],
        enable_lazy_spawn=False,
        health_checker=_healthy_both,
    )

    llm_calls: list[str] = []

    async def _fake_llm(
        _client: Any, _prompt: str, _summary: str, _skill: Any, *, ax_data: Any = None, base_url: str | None = None
    ) -> tuple[dict[str, Any], float, str]:
        called_url = base_url or test_router.fast_url
        llm_calls.append(called_url)
        if called_url == test_router.deep_url:
            return (
                {"action": "click", "target_id": 7, "text": None, "keys": None, "query": None, "risk": "safe"},
                420.0,
                "Qwen3-8B-Q4_K_M",
            )
        # 2B hallucinates target_id=999 -> triggers automatic low-confidence escalation to 8B
        return (
            {"action": "click", "target_id": 999, "text": None, "keys": None, "query": None, "risk": "safe"},
            150.0,
            "Qwen3.5-2B-Q4_K_M",
        )

    monkeypatch.setattr(server, "telemetry_store", test_store)
    monkeypatch.setattr(server, "voice_daemon", test_voice)
    monkeypatch.setattr(server, "twofa_gate", Vonage2FAGate())
    monkeypatch.setattr(server, "ax_adapter", _StubAXAdapter())
    monkeypatch.setattr(server, "model_router", test_router)
    monkeypatch.setattr(server, "persona_state", persona.PersonaState(spicy_mode=True))
    monkeypatch.setattr(server, "query_local_llm", _fake_llm)

    try:
        with TestClient(server.app) as client:
            # Not an exact on-screen name, so the 2B decides (and misses) before escalating.
            resp = client.post("/api/command", json={"prompt": "click the magnifier", "dry_run": True})
            assert resp.status_code == 200
            body = resp.json()
            assert body["escalated_from_2b"] is True
            assert body["routed_tier"] == "8B"
            assert body["active_tier"] == "8B"
            assert body["target_id"] == 7
            assert body["filler_speech"]
            assert any(body["filler_speech"] == s for s in spoken)
            assert llm_calls == ["http://127.0.0.1:18080", "http://127.0.0.1:18081"]

            # Case 2: 8B unavailable -> multi-step prompt still emits filler and gracefully falls back to 2B
            offline_8b_router = router.ModelRouter(
                fast_url="http://127.0.0.1:18080",
                deep_port=18081,
                deep_url="http://127.0.0.1:18081",
                cache_dirs=[tmp_path],
                enable_lazy_spawn=False,
                health_checker=lambda _c, u: asyncio.sleep(0, result=u.endswith(":18080")),
                # The 8B is missing on purpose; the disk guard must not depend on this machine's free space.
                min_free_gb=0.0,
            )
            monkeypatch.setattr(server, "model_router", offline_8b_router)

            resp2 = client.post(
                "/api/command",
                json={"prompt": "Open File then export as PDF and save", "dry_run": True},
            )
            assert resp2.status_code == 200
            body2 = resp2.json()
            assert body2["routed_tier"] == "8B"
            assert body2["active_tier"] == "2B"
            assert body2["fallback_to_2b"] is True
            assert body2["fallback_reason"] == "8b_model_missing"
            assert body2["filler_speech"]
    finally:
        test_store.close()


# ---------------------------------------------------------------------------
# (b) Spicy ON/OFF Toggle & API + Health Exposure
# ---------------------------------------------------------------------------


def test_spicy_toggle_defaults_api_health_and_ws(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PLOV_SPICY_MODE", raising=False)
    default_persona = persona.PersonaState()
    assert default_persona.spicy_mode is True
    assert default_persona.mode_label == "spicy"

    monkeypatch.setenv("PLOV_SPICY_MODE", "0")
    clean_env_persona = persona.PersonaState()
    assert clean_env_persona.spicy_mode is False
    assert clean_env_persona.mode_label == "clean"

    test_store = TelemetryStore(db_dir=tmp_path / "spicy_chdb", database="plov_test_spicy")
    test_router = router.ModelRouter(
        fast_url="http://127.0.0.1:18080",
        deep_port=18081,
        cache_dirs=[tmp_path],
        enable_lazy_spawn=False,
        health_checker=lambda _c, _u: asyncio.sleep(0, result=False),
    )
    monkeypatch.setattr(server, "telemetry_store", test_store)
    monkeypatch.setattr(server, "persona_state", persona.PersonaState(spicy_mode=True))
    monkeypatch.setattr(server, "model_router", test_router)

    async def _fake_status(_args: list[str], timeout_sec: float = 5.0) -> tuple[int, dict[str, Any]]:
        return 0, {"ok": True, "trusted": True, "app": {"name": "Finder"}}

    monkeypatch.setattr(server, "run_ax_command", _fake_status)

    try:
        with TestClient(server.app) as client:
            health = client.get("/api/health").json()
            assert health["persona_name"] == "BIP"
            assert health["spicy_mode"] is True
            assert health["persona_mode"] == "spicy"
            assert health["active_tier"] == "2B"
            assert health["deep_tier"]["lazy"] is True

            with client.websocket_connect("/ws") as ws:
                hello = ws.receive_json()
                assert hello["spicy_mode"] is True
                assert hello["persona_name"] == "BIP"
                assert hello["active_tier"] == "2B"

                # 1-click switch to Clean mode via /api/persona/spicy
                r_clean = client.post("/api/persona/spicy", json={"spicy_mode": False})
                assert r_clean.status_code == 200
                assert r_clean.json()["spicy_mode"] is False
                assert r_clean.json()["jury_safe"] is True
                assert client.get("/api/health").json()["spicy_mode"] is False

                ws_evt = ws.receive_json()
                assert ws_evt["type"] == "persona"
                assert ws_evt["spicy_mode"] is False

                # Alias endpoint /api/config/spicy flips back ON when called with empty body
                r_spicy = client.post("/api/config/spicy")
                assert r_spicy.status_code == 200
                assert r_spicy.json()["spicy_mode"] is True
                assert client.get("/api/health").json()["spicy_mode"] is True

                ws_evt2 = ws.receive_json()
                assert ws_evt2["type"] == "persona"
                assert ws_evt2["spicy_mode"] is True
    finally:
        test_store.close()


# ---------------------------------------------------------------------------
# (c) Mandatory Zero-Joke Safety-Flow Guardrail
# ---------------------------------------------------------------------------


def test_safety_flow_drops_all_jokes_sarcasm_and_profanity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Prompt selection immediately switches to serious safety system prompt
    safety_prompt = persona.get_bib_system_prompt(spicy_mode=True, safety_override=True)
    assert safety_prompt == persona.BIB_SAFETY_SYSTEM_PROMPT
    assert "Drop all jokes, sarcasm" in safety_prompt
    for swear in ("damn", "hell", "crap", "shit"):
        assert swear not in safety_prompt.lower()

    # Safety filler is strictly calm & serious
    safety_filler = persona.get_escalation_filler(spicy_mode=True, safety_override=True, reason="complex_goal")
    assert "safety" in safety_filler.lower()
    for swear in ("damn", "hell", "crap", "shit", "mess"):
        assert swear not in safety_filler.lower()

    # Safety context detection catches 2FA, destructive prompts, and high-risk flags
    assert persona.is_safety_context("Delete all my project files now") is True
    assert persona.is_safety_context("Verify 2FA code to proceed") is True
    assert persona.is_safety_context("click button", action="confirm_2fa", risk="high_2fa") is True
    assert persona.is_safety_context("Hey Bib, roast my messy browser tabs") is False

    # End-to-end /api/command on destructive prompt forces serious confirmation even with Spicy ON
    test_store = TelemetryStore(db_dir=tmp_path / "safe_chdb", database="plov_test_safe")
    test_voice = HybridVoiceDaemon(mode="offline_phonon", enabled=False)
    monkeypatch.setattr(server, "telemetry_store", test_store)
    monkeypatch.setattr(server, "voice_daemon", test_voice)
    monkeypatch.setattr(server, "twofa_gate", Vonage2FAGate())
    monkeypatch.setattr(server, "ax_adapter", _StubAXAdapter())
    monkeypatch.setattr(server, "persona_state", persona.PersonaState(spicy_mode=True))

    async def _fake_2fa_llm(
        _client: Any, _prompt: str, _summary: str, _skill: Any, **_kw: Any
    ) -> tuple[dict[str, Any], float, str]:
        return (
            {
                "action": "confirm_2fa",
                "target_id": 9,
                "text": None,
                "keys": None,
                "query": None,
                "risk": "high_2fa",
            },
            140.0,
            "Qwen3.5-2B-Q4_K_M",
        )

    monkeypatch.setattr(server, "query_local_llm", _fake_2fa_llm)

    try:
        with TestClient(server.app) as client:
            resp = client.post(
                "/api/command",
                json={"prompt": "Delete all files right now", "require_approval": True},
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["requires_confirmation"] is True
            assert body["beam"] == "alert"
            assert body["persona_mode"] == "safety"
            assert body["speech"].startswith("Safety hold.")
            for banned in ("damn", "hell", "crap", "shit", "haha", "lol", "genius"):
                assert banned not in body["speech"].lower()
    finally:
        server.pending_actions.clear()
        test_store.close()


# ---------------------------------------------------------------------------
# (d) Strict Trademark Hygiene Across All Prompts & Persona Code
# ---------------------------------------------------------------------------


def test_zero_trademarked_terms_in_prompts_and_persona_code() -> None:
    forbidden = [base64.b64decode(item).decode("utf-8") for item in _ENCODED_FORBIDDEN_TERMS]

    # Verify Spicy prompt enables playful roasting/nicknames while keeping strict red lines.
    spicy_prompt = persona.get_bib_system_prompt(spicy_mode=True)
    assert "playfully roast" in spicy_prompt.lower()
    assert "never use slurs" in spicy_prompt.lower()
    assert "protected identity" in spicy_prompt.lower()

    # Verify Clean prompt keeps wit with zero profanity.
    clean_prompt = persona.get_bib_system_prompt(spicy_mode=False)
    assert "zero profanity" in clean_prompt.lower()

    prompt_blobs = [
        persona.BIB_SPICY_SYSTEM_PROMPT,
        persona.BIB_CLEAN_SYSTEM_PROMPT,
        persona.BIB_SAFETY_SYSTEM_PROMPT,
        spicy_prompt,
        clean_prompt,
        persona.get_bib_system_prompt(spicy_mode=True, safety_override=True),
        *(line for pool in persona._SPICY_ESCALATION_FILLERS.values() for line in pool),
        *(line for pool in persona._CLEAN_ESCALATION_FILLERS.values() for line in pool),
        *persona._SAFETY_ESCALATION_FILLERS,
        (ENGINE_DIR / "speech_lines.py").read_text(encoding="utf-8"),
        (ENGINE_DIR / "persona.py").read_text(encoding="utf-8"),
        (ENGINE_DIR / "router.py").read_text(encoding="utf-8"),
    ]

    for blob in prompt_blobs:
        lower = blob.lower()
        for term in forbidden:
            assert term not in lower, "Forbidden trademarked term detected in prompt/code"



def test_deep_tier_defaults_to_trained_4b_and_skips_over_4b(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PLOV_DEEP_ALLOW_OVER_4B", raising=False)
    monkeypatch.delenv("PLOV_8B_LORA_PATH", raising=False)
    models = tmp_path / "models"
    adapters = tmp_path / "adapters"
    models.mkdir()
    adapters.mkdir()
    (models / "Qwen3-8B-Q4_K_M.gguf").write_bytes(b"8b")
    (models / "Qwen3.5-9B-Q4_K_M.gguf").write_bytes(b"9b")
    assert router.discover_8b_model([models], explicit_path="") is None  # never an untuned 8B/9B by default
    base4b = models / "Qwen3.5-4B-Q4_K_M.gguf"
    base4b.write_bytes(b"4b")
    assert router.discover_8b_model([models], explicit_path="") == base4b
    for name in ("bib-qwen3.5-4b-distil-lora.gguf", "bib-qwen3.5-4b-r3-lora.gguf", "bib-qwen3.5-9b-r5-lora.gguf", "bib-2b-r6-lora.gguf"):
        (adapters / name).write_bytes(b"lora")
    assert router.discover_deep_lora(base4b, [adapters]).name == "bib-qwen3.5-4b-r3-lora.gguf"
    (adapters / "bib-4b-r6-lora.gguf").write_bytes(b"lora")
    assert router.discover_deep_lora(base4b, [adapters]).name == "bib-4b-r6-lora.gguf"  # newest round wins
    assert router.discover_deep_lora(models / "Qwen3-8B-Q4_K_M.gguf", [adapters]) is None  # adapters match their base
