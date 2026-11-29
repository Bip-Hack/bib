"""Tests for F13 interactive SVG streaming, Bib compact Drawing DSL, and FastAPI draw routes."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

ENGINE_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = ENGINE_DIR.parent
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

from drawing_dsl import (  # noqa: E402
    IncrementalPartParser,
    build_instant_drawing_dsl,
    compile_dsl_to_svg,
    is_draw_prompt,
    sanitize_and_index_svg,
)
from f13_draw import (  # noqa: E402
    F13DrawManager,
    inspect_f13_key_compatibility,
)
import server  # noqa: E402


def test_f13_key_compatibility_and_zero_secret_leak() -> None:
    live = inspect_f13_key_compatibility("f13_sk_live_" + "x" * 43)
    assert live["configured"] is True
    assert live["live_ready"] is True
    assert live["key_status"] == "valid_sk_live"

    esp_default = inspect_f13_key_compatibility("f13_esp_secret_token_value")
    assert esp_default["configured"] is True
    assert esp_default["live_ready"] is False
    assert esp_default["key_status"] == "key_format_mismatch_esp"
    assert "secret_token_value" not in json.dumps(esp_default)

    esp_custom = inspect_f13_key_compatibility(
        "f13_esp_secret_token_value",
        base_url="https://esp.custom-f13.example",
    )
    assert esp_custom["live_ready"] is True
    assert esp_custom["key_status"] == "custom_endpoint_esp"

    missing = inspect_f13_key_compatibility(None)
    assert missing["configured"] is False
    assert missing["live_ready"] is False


def test_incremental_part_parser_emits_parts_progressively() -> None:
    parser = IncrementalPartParser()
    spec = build_instant_drawing_dsl("Explain how these tables relate")
    raw = json.dumps(spec.model_dump())

    emitted_ids: list[str] = []
    # Feed 37-byte chunks to simulate llama-server token streaming
    for offset in range(0, len(raw), 37):
        parts = parser.feed(raw[offset : offset + 37])
        emitted_ids.extend(p.id for p in parts)

    assert len(emitted_ids) == len(spec.parts)
    assert emitted_ids[0] == "p1"


def test_svg_sanitizer_strips_xss_and_indexes_f13_diagram_parts() -> None:
    raw_svg = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 380" onload="evil()">
      <script>alert(1)</script>
      <foreignObject><div>bad</div></foreignObject>
      <g id="node_users" onclick="steal()">
        <rect x="40" y="100" width="160" height="90" fill="#4FD1FF"/>
        <text x="60" y="140">users</text>
      </g>
      <g id="node_orders">
        <rect x="280" y="100" width="160" height="90" fill="#34D399"/>
        <text x="300" y="140">orders</text>
      </g>
    </svg>"""
    indexed = sanitize_and_index_svg(
        raw_svg,
        diagram_meta={
            "kind": "schema",
            "title": "Tables",
            "description": "Users linked to orders.",
            "parts": [
                {"id": "node_users", "name": "Users Table"},
                {"id": "node_orders", "name": "Orders Table"},
            ],
        },
    )
    assert "<script" not in indexed["svg"]
    assert "foreignObject" not in indexed["svg"]
    assert "onclick" not in indexed["svg"]
    assert "onload" not in indexed["svg"]
    assert len(indexed["parts"]) == 2
    assert indexed["parts"][0]["id"] == "node_users"
    assert indexed["parts"][0]["name"] == "Users Table"
    assert 0.0 < indexed["parts"][0]["cx_norm"] < 1.0


def test_dsl_compiles_with_ax_anchor_rects() -> None:
    elements = [
        {"id": 12, "role": "AXButton", "title": "Export", "bounds": {"x": 500, "y": 120, "w": 90, "h": 32}},
        {"id": 13, "role": "AXButton", "title": "Share", "bounds": {"x": 600, "y": 120, "w": 80, "h": 32}},
    ]
    lasso = {
        "target_id": 12,
        "role": "AXButton",
        "target_label": "Export",
        "target_rect": {"x": 500, "y": 120, "w": 90, "h": 32},
        "nearby": [{"id": 13, "role": "AXButton", "title": "Share"}],
    }
    spec = build_instant_drawing_dsl(
        "Explain this circled button",
        elements=elements,
        lasso_match=lasso,
        app_name="Figma",
    )
    compiled = compile_dsl_to_svg(spec, elements_by_id={12: elements[0], 13: elements[1]})
    assert "<svg" in compiled["svg"]
    assert compiled["parts"][0]["anchor_id"] == 12
    assert compiled["parts"][0]["anchor_rect"] == {"x": 500, "y": 120, "w": 90, "h": 32}


@pytest.mark.anyio
async def test_f13_online_sse_stream_mock_transport(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("F13_API_KEY", "f13_sk_live_" + "A" * 43)
    sse_payload = (
        'data: {"type":"delta","text":"<svg xmlns=\\"http://www.w3.org/2000/svg\\" viewBox=\\"0 0 640 380\\">"}\n\n'
        'data: {"type":"delta","text":"<g id=\\"p1\\"><rect x=\\"40\\" y=\\"100\\" width=\\"140\\" height=\\"80\\"/></g>"}\n\n'
        'data: {"type":"delta","text":"<g id=\\"p2\\"><rect x=\\"260\\" y=\\"100\\" width=\\"140\\" height=\\"80\\"/></g></svg>"}\n\n'
        'data: {"type":"diagram","diagram":{"kind":"flow","title":"Mock F13 Flow","parts":[{"id":"p1","name":"Input"},{"id":"p2","name":"Output"}]}}\n\n'
        'data: {"type":"saved","asset":{"id":"asset-1","svgUrl":"https://cdn.f13.com/1.svg","latencyMs":410}}\n\n'
        'data: {"type":"done"}\n\n'
    )

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/generations"
        assert request.headers["Authorization"].startswith("Bearer f13_sk_live_")
        assert "Idempotency-Key" in request.headers
        return httpx.Response(
            200,
            headers={"Content-Type": "text/event-stream"},
            content=sse_payload.encode("utf-8"),
        )

    mgr = F13DrawManager(feature_flag="auto")
    events: list[dict[str, Any]] = []
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as mock_client:
        async for ev in mgr.stream_generate("Diagram this code flow", client=mock_client):
            events.append(ev)

    types = [e["event"] for e in events]
    assert "start" in types
    assert "stroke" in types
    assert "complete" in types
    final = [e["drawing"] for e in events if e["event"] == "complete"][0]
    assert final["provider"] == "f13"
    assert final["source_mode"] == "online"
    assert final["bytes_sent_cloud"] > 0
    assert final["f13_asset_id"] == "asset-1"
    assert len(final["parts"]) == 2
    assert final["parts"][0]["name"] == "Input"


@pytest.mark.anyio
async def test_f13_http_401_falls_back_cleanly_to_local_dsl(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("F13_API_KEY", "f13_sk_live_" + "B" * 43)

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"statusCode": 401, "message": "Invalid API key"})

    mgr = F13DrawManager(feature_flag="f13")
    events: list[dict[str, Any]] = []
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as mock_client:
        async for ev in mgr.stream_generate(
            "Chart my spending",
            use_llm=False,
            client=mock_client,
        ):
            events.append(ev)

    final = [e["drawing"] for e in events if e["event"] == "complete"][0]
    assert final["provider"] == "local-instant-dsl"
    assert final["source_mode"] == "offline"
    assert final["bytes_sent_cloud"] == 0
    assert final["f13_fallback_reason"] == "f13_http_401"


def test_draw_endpoints_and_command_auto_routing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("F13_API_KEY", raising=False)
    monkeypatch.setenv("F13_KEY_PATH", "/nonexistent/f13.key")

    async def _offline_llama(_client: Any) -> tuple[bool, dict[str, str]]:
        return (False, {"model_name": "Qwen3.5-2B-Test", "model_file": "test.gguf", "model_tier": "2B", "model_quant": "Q4_K_M"})

    monkeypatch.setattr(server, "check_llama_health", _offline_llama)

    with TestClient(server.app) as client:
        st = client.get("/api/draw/status")
        assert st.status_code == 200
        status_json = st.json()
        assert status_json["f13_live_ready"] is False
        assert status_json["draw_mode"] in {"auto", "local", "f13"}

        samples = client.get("/api/draw/samples")
        assert samples.status_code == 200
        assert len(samples.json()["samples"]) >= 3

        mode_res = client.post("/api/draw/mode", json={"mode": "local"})
        assert mode_res.status_code == 200
        assert mode_res.json()["draw_mode"] == "local"

        draw_res = client.post(
            "/api/draw",
            json={
                "prompt": "Explain how these tables relate",
                "mode": "local",
                "use_llm": False,
                "voice_enabled": False,
            },
        )
        assert draw_res.status_code == 200
        payload = draw_res.json()
        assert payload["ok"] is True
        assert payload["action"] == "draw"
        assert payload["bytes_sent_cloud"] == 0
        assert payload["drawing"]["kind"] == "schema"
        assert len(payload["drawing"]["parts"]) >= 4

        # Highlight a specific part
        part_id = payload["drawing"]["parts"][1]["id"]
        hl = client.post("/api/draw/highlight", json={"part_id": part_id, "speak": False})
        assert hl.status_code == 200
        assert hl.json()["part"]["id"] == part_id

        # SSE streaming endpoint emits progressive strokes
        with client.stream(
            "POST",
            "/api/draw/stream",
            json={"prompt": "Chart my spending", "mode": "local", "use_llm": False},
        ) as stream_res:
            assert stream_res.status_code == 200
            body = "".join(stream_res.iter_text())
            assert '"event": "start"' in body
            assert '"event": "stroke"' in body
            assert '"event": "complete"' in body

        # Command auto-routing recognizes draw prompts without bypassing safety
        assert is_draw_prompt("Explain how these tables relate") is True
        assert is_draw_prompt("Chart my spending") is True
        assert is_draw_prompt("Diagram this code flow") is True
        assert is_draw_prompt("Delete old files and empty trash") is False

        cmd_res = client.post(
            "/api/command",
            json={
                "prompt": "Chart my spending",
                "voice_enabled": False,
                "dry_run": True,
            },
        )
        assert cmd_res.status_code == 200
        assert cmd_res.json()["action"] == "draw"
        assert cmd_res.json()["drawing"]["kind"] == "chart"

        clear_res = client.post("/api/draw/clear")
        assert clear_res.status_code == 200
        assert clear_res.json()["cleared"] is True


def test_all_distil_drawing_dataset_rows_compile_to_valid_svg() -> None:
    dataset_dir = REPO_ROOT / "distil" / "data" / "drawing"
    total = 0
    for split in ("seeds.jsonl", "test.jsonl"):
        path = dataset_dir / split
        assert path.is_file(), f"Missing {path}"
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            dsl = json.loads(row["messages"][1]["content"])
            compiled = compile_dsl_to_svg(dsl)
            assert "<svg" in compiled["svg"]
            assert "</svg>" in compiled["svg"]
            assert len(compiled["parts"]) == len(dsl["parts"])
            total += 1
    assert total == 84
