"""Security tests for F13 / Drawing DSL output: SVG allow-list, offline-only and screen-context gates."""

from __future__ import annotations

import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

ENGINE_DIR = Path(__file__).resolve().parents[1]
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

from drawing_dsl import (  # noqa: E402
    MAX_SVG_CHARS,
    build_instant_drawing_dsl,
    compile_dsl_to_svg,
    sanitize_and_index_svg,
)
from f13_draw import F13DrawManager  # noqa: E402
import server  # noqa: E402

LIVE_KEY = "f13_sk_live_" + "C" * 43
BAD_TAGS = {"script", "a", "animate", "set", "image", "style", "foreignobject", "img", "iframe"}

XSS_VECTORS = [
    '<svg xmlns="http://www.w3.org/2000/svg"><a><animate attributeName="href" values="javascript:alert(1)"/><text>x</text></a></svg>',
    '<svg xmlns="http://www.w3.org/2000/svg"><set attributeName="onmouseover" to="alert(1)"/></svg>',
    '<svg xmlns="http://www.w3.org/2000/svg"><a href="java&#x09;script:alert(1)"><text>x</text></a></svg>',
    '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"><use xlink:href="data:image/svg+xml;base64,PHN2Zy8+#x"/></svg>',
    '<svg xmlns="http://www.w3.org/2000/svg"><image href="https://tracker.example/p.png"/></svg>',
    '<svg xmlns="http://www.w3.org/2000/svg"><style>@import url(https://evil.example/x.css);</style></svg>',
    '<svg xmlns="http://www.w3.org/2000/svg"><rect fill="url(https://evil.example/p.svg#a)" width="9" height="9"/></svg>',
    '<svg xmlns="http://www.w3.org/2000/svg"><rect style="fill:u\\72l(https://evil.example)" width="9" height="9"/></svg>',
    '<svg xmlns="http://www.w3.org/2000/svg"><foreignObject><div xmlns="http://www.w3.org/1999/xhtml">x</div></foreignObject></svg>',
    '<svg xmlns="http://www.w3.org/2000/svg"><html:script xmlns:html="http://www.w3.org/1999/xhtml">alert(1)</html:script></svg>',
]


def _assert_clean(svg: str) -> None:
    root = ET.fromstring(svg)
    for node in root.iter():
        assert node.tag.rsplit("}", 1)[-1].lower() not in BAD_TAGS, svg
        for key, value in node.attrib.items():
            assert not key.rsplit("}", 1)[-1].lower().startswith("on"), svg
            assert "javascript" not in value.lower() and "http" not in value.lower(), svg
            assert "data:" not in value.lower() and "\\" not in value, svg


@pytest.mark.parametrize("raw", XSS_VECTORS)
def test_sanitizer_is_an_allow_list(raw: str) -> None:
    _assert_clean(sanitize_and_index_svg(raw)["svg"])


def test_sanitizer_refuses_dtd_and_oversized_input() -> None:
    bomb = (
        '<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY a "AAAAAAAAAA">'
        '<!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">]>'
        '<svg xmlns="http://www.w3.org/2000/svg"><text>&b;</text></svg>'
    )
    assert "AAAAAAAAAA" not in sanitize_and_index_svg(bomb)["svg"]
    huge = '<svg xmlns="http://www.w3.org/2000/svg"><text>' + "x" * MAX_SVG_CHARS + "</text></svg>"
    assert len(sanitize_and_index_svg(huge)["svg"]) < 20_000


def test_sanitizer_keeps_dsl_output_and_local_references() -> None:
    compiled = compile_dsl_to_svg(build_instant_drawing_dsl("Explain how these tables relate"))
    cleaned = sanitize_and_index_svg(compiled["svg"])
    assert len(cleaned["parts"]) == len(compiled["parts"])
    assert 'fill="url(#bib-grid)"' in cleaned["svg"]
    assert "--draw-delay:" in cleaned["svg"]

    kept = sanitize_and_index_svg(
        '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
        'viewBox="0 0 10 10" style="position:fixed;inset:0">'
        '<defs><pattern id="g"/></defs><use xlink:href="#g"/></svg>'
    )["svg"]
    assert 'href="#g"' in kept and "xlink" not in kept
    assert "position" not in kept


def _sse(*frames: dict[str, Any]) -> bytes:
    return "".join(f"data: {json.dumps(frame)}\n\n" for frame in frames).encode("utf-8")


F13_STREAM = _sse(
    {"type": "delta", "text": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 380">'},
    {"type": "delta", "text": '<g id="p1"><rect x="40" y="100" width="140" height="80"/></g>'},
    {"type": "delta", "text": '<script>alert(1)</script><g id="p2"><rect x="260" y="100" width="140" height="80"/></g></svg>'},
    {"type": "done"},
)


@pytest.mark.anyio
async def test_offline_only_never_calls_f13(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("F13_API_KEY", LIVE_KEY)
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, content=F13_STREAM)

    events: list[dict[str, Any]] = []
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as mock_client:
        async for ev in F13DrawManager(feature_flag="f13").stream_generate(
            "Diagram this code flow", mode="f13", use_llm=False, client=mock_client, allow_cloud=False
        ):
            events.append(ev)

    assert calls == []
    final = [e["drawing"] for e in events if e["event"] == "complete"][0]
    assert final["source_mode"] == "offline"
    assert final["bytes_sent_cloud"] == 0
    assert final["f13_fallback_reason"] == "cloud_blocked"


@pytest.mark.anyio
@pytest.mark.parametrize("share", [False, True])
async def test_screen_context_reaches_f13_only_with_opt_in(monkeypatch: pytest.MonkeyPatch, share: bool) -> None:
    monkeypatch.setenv("F13_API_KEY", LIVE_KEY)
    sent: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content)["prompt"])
        return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, content=F13_STREAM)

    events: list[dict[str, Any]] = []
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as mock_client:
        async for ev in F13DrawManager(feature_flag="f13").stream_generate(
            "Diagram this code flow",
            mode="f13",
            app_name="SecretBank",
            window_title="Account 4711",
            elements=[{"id": 1, "title": "Transfer 9000 EUR"}],
            client=mock_client,
            share_screen_context=share,
        ):
            events.append(ev)

    assert len(sent) == 1
    for private in ("SecretBank", "Account 4711", "Transfer 9000 EUR"):
        assert (private in sent[0]) is share
    # Strokes never carry raw, unsanitized F13 markup; any progressive preview and the final SVG are sanitized.
    for e in events:
        if e["event"] == "stroke" and "partial_svg" in e:
            _assert_clean(e["partial_svg"])
    final = [e["drawing"] for e in events if e["event"] == "complete"][0]
    assert final["provider"] == "f13"
    _assert_clean(final["svg"])


@pytest.mark.anyio
async def test_oversized_f13_stream_falls_back(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("F13_API_KEY", LIVE_KEY)
    big = _sse(
        {"type": "delta", "text": '<svg xmlns="http://www.w3.org/2000/svg">'},
        *({"type": "delta", "text": "<text>" + "x" * 50_000 + "</text>"} for _ in range(9)),
        {"type": "done"},
    )

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, content=big)

    events: list[dict[str, Any]] = []
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as mock_client:
        async for ev in F13DrawManager(feature_flag="f13").stream_generate(
            "Chart my spending", mode="f13", use_llm=False, client=mock_client
        ):
            events.append(ev)

    final = [e["drawing"] for e in events if e["event"] == "complete"][0]
    assert final["f13_fallback_reason"] == "f13_svg_too_large"
    assert final["source_mode"] == "offline"


def test_draw_endpoint_honours_offline_only_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("F13_API_KEY", LIVE_KEY)

    async def _offline_llama(_client: Any) -> tuple[bool, dict[str, str]]:
        return (False, {"model_name": "Qwen3.5-2B-Test"})

    async def _no_cloud(*_args: Any, **_kwargs: Any):
        raise AssertionError("F13 must not be called while Offline only is on")
        yield {}  # pragma: no cover

    monkeypatch.setattr(server, "check_llama_health", _offline_llama)
    monkeypatch.setattr(server.f13_draw_manager, "stream_f13_online", _no_cloud)
    monkeypatch.setattr(server.settings_store, "offline_only", True)

    with TestClient(server.app) as client:
        res = client.post(
            "/api/draw",
            json={"prompt": "Diagram this code flow", "mode": "f13", "use_llm": False, "voice_enabled": False},
        )
    assert res.status_code == 200
    assert res.json()["bytes_sent_cloud"] == 0
    assert res.json()["drawing"]["f13_fallback_reason"] == "cloud_blocked"
