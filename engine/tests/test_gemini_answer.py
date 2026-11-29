"""Unit tests for Gemini grounded answers (no network, no paid calls)."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest

ENGINE_DIR = Path(__file__).resolve().parent.parent
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

from gemini_answer import GeminiAnswerClient, build_grounded_prompt  # noqa: E402

FAKE_KEY = "test-gemini-key"
SOURCES = [
    {
        "title": "Berlin population",
        "url": "https://www.berlin.de/population",
        "domain": "berlin.de",
        "snippet": "Berlin has about 3.8 million residents.",
    }
]


def _ok_body(text: str) -> dict[str, Any]:
    return {"candidates": [{"content": {"parts": [{"text": "thinking", "thought": True}, {"text": text}]}}]}


def _run(client: GeminiAnswerClient, handler: Any) -> dict[str, Any]:
    async def _go() -> dict[str, Any]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            return await client.answer("population of Berlin", SOURCES, client=http)

    return asyncio.run(_go())


@pytest.fixture(autouse=True)
def _gemini_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", FAKE_KEY)
    monkeypatch.setenv("GEMINI_MODEL", "gemini-4-neon")
    monkeypatch.setenv("GEMINI_FALLBACK_MODELS", "gemini-3.5-flash,gemini-3.1-flash-lite")
    monkeypatch.delenv("PLOV_GEMINI_ANSWERS", raising=False)


def test_unconfigured_key_makes_no_request(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY")
    calls: list[httpx.Request] = []
    res = _run(GeminiAnswerClient(), lambda req: calls.append(req) or httpx.Response(200))
    assert res["ok"] is False
    assert res["reason"] == "gemini_api_key_unconfigured"
    assert res["bytes_sent_cloud"] == 0
    assert calls == []


def test_grounded_answer_uses_header_key_and_only_public_snippets() -> None:
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, json=_ok_body("Berlin has about 3.8 million people."))

    res = _run(GeminiAnswerClient(), handler)
    assert res["ok"] is True
    assert res["answer"] == "Berlin has about 3.8 million people."
    assert res["model"] == "gemini-4-neon"
    assert res["bytes_sent_cloud"] > 0

    req = seen[0]
    assert req.url.path.endswith("/models/gemini-4-neon:generateContent")
    assert req.headers["x-goog-api-key"] == FAKE_KEY
    assert FAKE_KEY not in str(req.url)
    body = json.loads(req.content)
    user_text = body["contents"][0]["parts"][0]["text"]
    assert user_text == build_grounded_prompt("population of Berlin", SOURCES)
    assert "3.8 million" in user_text


def test_503_falls_back_to_next_model() -> None:
    models: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        models.append(req.url.path.rsplit("/", 1)[-1])
        if "gemini-4-neon" in req.url.path:
            return httpx.Response(503)
        return httpx.Response(200, json=_ok_body("About 3.8 million."))

    res = _run(GeminiAnswerClient(), handler)
    assert res["ok"] is True
    assert res["model"] == "gemini-3.5-flash"
    assert models == ["gemini-4-neon:generateContent", "gemini-3.5-flash:generateContent"]


def test_429_turns_gemini_off_without_retrying() -> None:
    calls: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req)
        return httpx.Response(429)

    client = GeminiAnswerClient()
    first = _run(client, handler)
    assert first["ok"] is False
    assert first["reason"] == "gemini_429_spend_cap_hit"
    assert len(calls) == 1

    second = _run(client, handler)
    assert second["reason"] == "gemini_spend_cap_hit"
    assert len(calls) == 1
    assert client.get_status()["spend_cap_hit"] is True


def test_network_error_degrades_cleanly() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("offline", request=req)

    res = _run(GeminiAnswerClient(), handler)
    assert res["ok"] is False
    assert res["reason"].startswith("gemini_unreachable")
    assert res["answer"] == ""


def test_disabled_flag_skips_gemini(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PLOV_GEMINI_ANSWERS", "0")
    res = _run(GeminiAnswerClient(), lambda req: httpx.Response(200, json=_ok_body("x")))
    assert res["ok"] is False
    assert res["reason"] == "gemini_answers_disabled"
