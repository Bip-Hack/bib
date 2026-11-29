"""Regression tests for BIP final QA & Captain feedback fixes:
- Verified system controls & chat honesty guard ("just turn off the Wi-Fi settings", "it's still on")
- Honest Accessibility denial (never claim executed:true when untrusted) + Bib.app WS AX proxy
- Fast 2B default active tier & sub-2s chat routing ("what is a black hole?" -> 2B, deep -> 8B)
- Sub-1s streaming TTS clause chunking & vague command / wake-name fixes
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

ENGINE_DIR = Path(__file__).resolve().parents[1]
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

import server  # noqa: E402
from intent import classify_turn, normalize_greeting  # noqa: E402
from router import DEEP_TIER, FAST_TIER, ModelRouter  # noqa: E402
from system_actions import (  # noqa: E402
    SystemActionSpec,
    guard_chat_action_honesty,
    is_action_still_failed_followup,
    parse_system_action,
)
from voice import SentenceChunker  # noqa: E402


def test_intent_system_controls_and_vague_fixes() -> None:
    wifi_intent = classify_turn("just turn off the Wi-Fi settings")
    assert wifi_intent.kind == "action"
    assert wifi_intent.reason == "system_control"

    followup_intent = classify_turn("It's still on")
    assert followup_intent.kind == "action"
    assert followup_intent.reason == "retry_followup"
    assert is_action_still_failed_followup("It's still on") is True

    vague = classify_turn("Click that button over there")
    assert vague.kind == "clarify"

    assert normalize_greeting("Hey Viv.") == "Hey BIP."
    assert parse_system_action("Wi-Fi is off. Are you still there?") is None
    assert parse_system_action("just turn off the Wi-Fi settings") == SystemActionSpec(
        "wifi", "off", "Turn off Wi-Fi"
    )
    assert parse_system_action("switch to dark mode") == SystemActionSpec(
        "dark_mode", "on", "Enable Dark Mode"
    )


def test_chat_honesty_post_filter_blocks_fabricated_action_claims() -> None:
    dishonest = "Wi-Fi's off, your brain's still on. You're welcome."
    filtered = guard_chat_action_honesty(dishonest, "just turn off the Wi-Fi settings")
    assert "Wi-Fi's off" not in filtered
    assert "verify" in filtered.lower()

    normal_chat = "A black hole is a region of spacetime where gravity traps even light."
    assert guard_chat_action_honesty(normal_chat, "what is a black hole?") == normal_chat


def test_short_chat_routes_to_2b_and_explicit_deep_to_8b(monkeypatch: pytest.MonkeyPatch) -> None:
    assert server.is_explicit_deep_chat("what is a black hole?") is False
    assert server.is_explicit_deep_chat("Hey BIP") is False
    assert server.is_explicit_deep_chat("explain in detail how black holes form") is True

    async def _run() -> None:
        async def _always_healthy(_client: Any, _url: str) -> bool:
            return True

        monkeypatch.setattr(server.model_router, "_is_url_healthy", _always_healthy)
        monkeypatch.setattr(server, "http_client", object())
        monkeypatch.delenv("PLOV_CHAT_TIER", raising=False)

        url_short, tier_short = await server.resolve_chat_endpoint("what is a black hole?")
        assert tier_short == FAST_TIER
        assert url_short == server.model_router.fast_url

        url_deep, tier_deep = await server.resolve_chat_endpoint("explain in detail how black holes work")
        assert tier_deep == DEEP_TIER
        assert url_deep == server.model_router.deep_url

    asyncio.run(_run())


def test_router_health_active_tier_defaults_to_2b(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _run() -> None:
        router = ModelRouter(fast_url="http://127.0.0.1:8080", deep_port=8081)
        router._last_active_tier = DEEP_TIER

        async def _healthy(_client: Any, _url: str) -> bool:
            return True

        monkeypatch.setattr(router, "_is_url_healthy", _healthy)
        status = await router.get_status(object(), fast_ready=True, fast_model_name="Qwen3.5-2B")  # type: ignore[arg-type]
        assert status["active_tier"] == FAST_TIER
        assert status["deep_tier"]["ready"] is True

    asyncio.run(_run())


def test_untrusted_ax_never_claims_executed(monkeypatch: pytest.MonkeyPatch) -> None:
    class _UntrustedAX:
        async def snapshot_async(self, **kwargs: Any) -> dict[str, Any]:
            return {
                "ok": True,
                "trusted": True,
                "backend": "plov-ax",
                "capture_ms": 5.0,
                "app": {"name": "Finder", "pid": 123},
                "window": {"title": "Home", "x": 0, "y": 0, "w": 800, "h": 600},
                "elements": [
                    {"id": 1, "role": "AXOutlineRow", "title": "Downloads", "x": 50, "y": 80, "w": 120, "h": 24, "enabled": True}
                ],
            }

        async def execute_async(self, action: dict[str, Any], *, confirmed: bool = False, timeout_sec: float = 8.0) -> dict[str, Any]:
            return {
                "ok": False,
                "blocked": False,
                "trusted": False,
                "permission_required": "accessibility",
                "reason": "accessibility_permission_required",
                "error": "BIP needs Accessibility permission in System Settings (AXIsProcessTrusted() == false).",
                "duration_ms": 2.0,
                "backend": "plov-ax",
            }

        def get_status(self) -> dict[str, Any]:
            return {"active_backend": "plov-ax", "agent_desktop_available": False}

    monkeypatch.setattr(server, "ax_adapter", _UntrustedAX())
    with TestClient(server.app) as client:
        resp = client.post(
            "/api/command",
            json={"prompt": "open Downloads", "require_approval": False, "voice_enabled": False},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["executed"] is False
        assert body["permission_required"] == "accessibility"
        assert body["beam"] == "alert"
        assert "Accessibility permission" in body["speech"]


def test_system_action_and_retry_followup_verify_truth(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[SystemActionSpec] = []

    async def _fake_exec(spec: SystemActionSpec, *, dry_run: bool = False) -> dict[str, Any]:
        calls.append(spec)
        if len(calls) == 1:
            return {
                "ok": False,
                "verified": False,
                "executed": False,
                "kind": spec.kind,
                "desired": spec.desired,
                "label": spec.label,
                "actual_state": "on",
                "speech": "I tried to turn Wi-Fi off on en0, but macOS still reports Wi-Fi is on.",
                "error": "wifi_state_mismatch",
                "delivery": "networksetup",
                "duration_ms": 12.0,
            }
        return {
            "ok": True,
            "verified": True,
            "executed": True,
            "kind": spec.kind,
            "desired": spec.desired,
            "label": spec.label,
            "actual_state": "off",
            "speech": "Wi-Fi is now off (verified on en0).",
            "error": None,
            "delivery": "networksetup",
            "duration_ms": 15.0,
        }

    monkeypatch.setattr(server, "execute_system_action", _fake_exec)
    monkeypatch.setattr(server.system_control, "owns", lambda _p: False)
    server._last_system_action.clear()

    with TestClient(server.app) as client:
        r1 = client.post(
            "/api/command",
            json={"prompt": "just turn off the Wi-Fi settings", "voice_enabled": False},
        ).json()
        assert r1["executed"] is False
        assert r1["verified"] is False
        assert "still reports Wi-Fi is on" in r1["speech"]

        r2 = client.post(
            "/api/command",
            json={"prompt": "It's still on", "voice_enabled": False},
        ).json()
        assert r2["executed"] is True
        assert r2["verified"] is True
        assert "verified" in r2["speech"].lower()
        assert len(calls) == 2


def test_sentence_chunker_fast_first_clause() -> None:
    chunker = SentenceChunker()
    chunks = chunker.feed("A black hole is really wild, and its gravity traps even light itself.") + chunker.flush()
    assert len(chunks) == 2
    assert chunks[0] == "A black hole is really wild,"
