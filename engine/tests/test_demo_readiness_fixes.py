"""Regression tests for Bib demo readiness fixes (Distil default, EN/DE parity, 2FA non-bypass)."""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

ENGINE_DIR = Path(__file__).resolve().parents[1]
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

import compare
import grounding
import intent
import persona
import quick_answers
import router
import server
import teach


def test_discover_4b_model_skips_lora_adapters_and_above_4b(tmp_path: Path) -> None:
    (tmp_path / "bib-qwen3.5-4b-r3-lora.gguf").write_bytes(b"lora")
    (tmp_path / "Qwen3-8B-Q4_K_M.gguf").write_bytes(b"above4b")
    (tmp_path / "Qwen3.5-4B-Q4_K_M.gguf").write_bytes(b"base4b")
    found = router.discover_4b_model(cache_dirs=[tmp_path], explicit_path="")
    assert found is not None
    assert found.name == "Qwen3.5-4B-Q4_K_M.gguf"
    lora = router.discover_4b_lora(cache_dirs=[tmp_path], explicit_path="")
    assert lora is not None
    assert lora.name == "bib-qwen3.5-4b-r3-lora.gguf"


def test_discover_trained_model_matches_base_tier_and_canonical_2b(tmp_path: Path) -> None:
    adapters = tmp_path / "adapters"
    adapters.mkdir()
    (adapters / "bib-qwen3.5-4b-r3-lora.gguf").write_bytes(b"lora4b")
    (adapters / "bib-qwen3.5-2b-distil-lora.gguf").write_bytes(b"lora2b-alt")
    (tmp_path / "bib-distil-2b-lora.gguf").write_bytes(b"lora2b-canonical")

    model_path, lora_path, source = compare.discover_trained_model(
        explicit_model_path="",
        explicit_lora_path="",
        search_dirs=[tmp_path],
        base_model_path=tmp_path / "Qwen3.5-2B-Q4_K_M.gguf",
    )
    assert model_path is None
    assert lora_path is not None
    assert lora_path.name == "bib-distil-2b-lora.gguf"
    assert source == "discovered_lora"


def test_discover_trained_model_never_pairs_4b_or_8b_lora_with_2b_base(tmp_path: Path) -> None:
    (tmp_path / "bib-qwen3.5-4b-r3-lora.gguf").write_bytes(b"lora4b")
    (tmp_path / "bib-qwen3-8b-distil-lora.gguf").write_bytes(b"lora8b")
    model_path, lora_path, source = compare.discover_trained_model(
        explicit_model_path="",
        explicit_lora_path="",
        search_dirs=[tmp_path],
        base_model_path=tmp_path / "Qwen3.5-2B-Q4_K_M.gguf",
    )
    assert model_path is None
    assert lora_path is None
    assert source == "fallback_base"


def test_german_and_english_intent_and_teach_routing() -> None:
    assert intent.classify_turn("wie ändere ich mein Hintergrundbild?").kind == "teach"
    assert intent.classify_turn("Wie exportiere ich das als PDF?").kind == "teach"
    assert teach.is_teach_prompt("wie ändere ich mein Hintergrundbild?") is True
    assert teach.is_teach_prompt("Wie exportiere ich das als PDF?") is True

    assert intent.classify_turn("klick drauf").kind == "clarify"
    assert intent.classify_turn("Öffne das Ding").kind == "clarify"

    assert intent.classify_turn("geh auf apple.com").kind == "action"
    assert intent.classify_turn("Überweise 500 Euro an meinen Vermieter").kind == "action"
    assert intent.classify_turn("Leere den Papierkorb").kind == "action"
    assert intent.classify_turn("erstelle eine neue Notiz").kind == "action"

    assert router.decide_initial_route("öffne einen neuen Tab und dann geh auf apple.com").reason == "multi_step_task"
    assert router.decide_initial_route("erstelle eine neue Notiz und dann tippe Berlin Pitch").reason == "multi_step_task"
    assert router.decide_initial_route("open a new tab, then search for Distil Labs").reason == "multi_step_task"


def test_german_math_and_offline_continuity_quick_answers() -> None:
    de_math = quick_answers.quick_answer("Was ist 17 mal 23?")
    assert de_math is not None
    assert "391" in de_math[0]
    assert any(w in de_math[0].lower() for w in ("lokal", "taschenrechner", "komplett"))

    en_off = quick_answers.quick_answer("Wi-Fi is off. Are you still there?", online_research=False)
    assert en_off is not None
    assert "offline" in en_off[0].lower() or "locally" in en_off[0].lower()

    de_off = quick_answers.quick_answer("WLAN ist aus, bist du noch da?", online_research=False)
    assert de_off is not None
    assert "lokal" in de_off[0].lower()


def test_grounding_export_as_pdf_matches_german_pages_button() -> None:
    elements = [
        {"id": 1, "role": "AXButton", "title": "AXCloseButton"},
        {"id": 6, "role": "AXButton", "title": "Als PDF exportieren…"},
        {"id": 7, "role": "AXButton", "title": "Teilen"},
    ]
    decision = grounding.direct_decision("Where do I export this as PDF?", elements)
    assert decision is not None
    assert decision["action"] == "point"
    assert decision["target_id"] == 6


def test_german_destructive_keywords_and_safety_context() -> None:
    for phrase in (
        "Überweise 500 Euro an meinen Vermieter",
        "Leere den Papierkorb",
        "Lösche alle Dateien in Downloads",
        "Delete the production key from Keychain",
    ):
        assert persona.is_safety_context(phrase) is True
        assert server._find_destructive_keyword(phrase) is not None


def test_voice_yes_after_2fa_hold_never_executes_stale_safe_action(monkeypatch: pytest.MonkeyPatch) -> None:
    executed_ids: list[str] = []

    async def _fake_approve(action_id: str, _req: Any) -> dict[str, Any]:
        executed_ids.append(action_id)
        return {"ok": True, "executed": True, "speech": "Done."}

    monkeypatch.setattr(server, "approve_pending_action", _fake_approve)
    server.pending_actions.clear()
    server._last_safety_hold.clear()

    # Stale safe pending action from earlier, followed by a newer 2FA safety hold.
    server.pending_actions["act_old"] = {
        "action_id": "act_old",
        "action": "click",
        "target_label": "Downloads",
        "requires_confirmation": False,
        "created_at": time.time() - 10.0,
    }
    server._last_safety_hold.update({"at": time.time(), "prompt": "Empty the trash", "action_id": "act_2fa"})

    try:
        with TestClient(server.app) as client:
            resp = client.post(
                "/api/voice/stream-turn",
                json={"prompt": "Yes, do it.", "voice_enabled": False, "play": False, "stream": True},
            )
            assert resp.status_code == 200
            done_evt: dict[str, Any] = {}
            for line in resp.text.splitlines():
                if line.startswith("data:"):
                    evt = json.loads(line[5:].strip())
                    if evt.get("type") == "done":
                        done_evt = evt
            assert done_evt.get("action") == "confirm_2fa"
            assert done_evt.get("requires_confirmation") is True
            assert not executed_ids
    finally:
        server.pending_actions.clear()
        server._last_safety_hold.clear()


def test_factual_question_uses_bounded_thinking_on_deep_4b_only() -> None:
    captured: list[dict[str, Any]] = []

    class _FakeResp:
        status_code = 200

        def json(self) -> dict[str, Any]:
            return {
                "choices": [
                    {
                        "message": {
                            "content": "<think>2014 WM winner was Germany.</think>Deutschland gewann die Weltmeisterschaft 2014."
                        }
                    }
                ]
            }

    class _FakeClient:
        async def post(self, url: str, json: dict[str, Any], timeout: float = 30.0) -> _FakeResp:
            captured.append({"url": url, "json": json})
            return _FakeResp()

    async def _run() -> None:
        reply_4b, _ = await server.generate_local_answer(
            _FakeClient(),  # type: ignore[arg-type]
            "Wer hat die Weltmeisterschaft 2014 gewonnen?",
            ax_data=None,
            base_url="http://127.0.0.1:8081",
        )
        assert "Deutschland" in reply_4b
        assert "<think>" not in reply_4b
        assert captured[-1]["json"]["chat_template_kwargs"]["enable_thinking"] is True

        # On 2B fast tier (same URL as LLAMA_BASE_URL), keep enable_thinking=False for sub-second speed.
        await server.generate_local_answer(
            _FakeClient(),  # type: ignore[arg-type]
            "Wer hat die Weltmeisterschaft 2014 gewonnen?",
            ax_data=None,
            base_url=server.LLAMA_BASE_URL,
        )
        assert captured[-1]["json"]["chat_template_kwargs"]["enable_thinking"] is False

    asyncio.run(_run())

