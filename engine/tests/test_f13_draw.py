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


@pytest.mark.anyio
async def test_esp_key_probes_f13_once_caches_401_and_sets_fallback_badge(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    key_file = tmp_path / "hack.key"
    fake_esp = "f13_esp_" + "z" * 88
    key_file.write_text(fake_esp + "\n", encoding="utf-8")
    monkeypatch.delenv("F13_API_KEY", raising=False)
    monkeypatch.setenv("F13_KEY_PATH", str(key_file))

    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            401,
            json={"message": "Invalid or expired access token", "error": "Unauthorized", "statusCode": 401},
        )

    mgr = F13DrawManager(feature_flag="auto")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as mock_client:
        events_first = [
            ev
            async for ev in mgr.stream_generate(
                "Explain OAuth 2.0 with a diagram",
                use_llm=False,
                client=mock_client,
            )
        ]
        events_second = [
            ev
            async for ev in mgr.stream_generate(
                "Draw DNS lookup flow",
                use_llm=False,
                client=mock_client,
            )
        ]

    # Probed once on first auto call, cached on second call without leaking secret
    assert calls == 1
    assert mgr.get_status()["f13_last_response_class"] == "f13_http_401"
    serialized = json.dumps([events_first, events_second, mgr.get_status()])
    assert fake_esp not in serialized

    for events in (events_first, events_second):
        final = [e["drawing"] for e in events if e["event"] == "complete"][0]
        assert final["f13_fallback_reason"] == "f13_http_401"
        strokes = [e for e in events if e["event"] == "stroke"]
        assert len(strokes) >= 3
        assert all("<svg" in (s.get("partial_svg") or "") and "</svg>" in (s.get("partial_svg") or "") for s in strokes)


@pytest.mark.anyio
async def test_f13_online_default_omits_accent_and_closes_partial_svg(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("F13_API_KEY", "f13_sk_live_" + "C" * 43)
    sse_payload = (
        'data: {"type":"delta","text":"<svg xmlns=\\"http://www.w3.org/2000/svg\\" viewBox=\\"0 0 640 380\\"><g id=\\"p1\\">"}\n\n'
        'data: {"type":"delta","text":"<rect x=\\"40\\" y=\\"100\\" width=\\"140\\" height=\\"80\\"/>"}\n\n'
        'data: {"type":"delta","text":"</g></svg>"}\n\n'
        'data: {"type":"save_error","message":"Could not save to your workspace"}\n\n'
        'data: {"type":"done"}\n\n'
    )

    seen_body: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen_body.update(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200,
            headers={"Content-Type": "text/event-stream"},
            content=sse_payload.encode("utf-8"),
        )

    mgr = F13DrawManager(feature_flag="auto")
    events: list[dict[str, Any]] = []
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as mock_client:
        async for ev in mgr.stream_generate("Draw a box", client=mock_client):
            events.append(ev)

    assert "accent" not in seen_body
    strokes = [e for e in events if e["event"] == "stroke"]
    assert len(strokes) >= 1
    assert strokes[0]["partial_svg"].endswith("</g></svg>")
    complete = [e["drawing"] for e in events if e["event"] == "complete"][0]
    assert complete["provider"] == "f13"


@pytest.mark.anyio
async def test_4b_drawing_discovery_and_16gb_mutual_exclusion(tmp_path: Path) -> None:
    from router import (
        ModelRouter,
        discover_4b_drawing_adapter,
        discover_4b_drawing_model,
    )

    models_dir = tmp_path / "models"
    draw_dir = models_dir / "adapters" / "drawing"
    draw_dir.mkdir(parents=True)

    base_4b = models_dir / "Qwen3.5-4B-Q4_K_M.gguf"
    base_8b = models_dir / "Qwen3-8B-Q4_K_M.gguf"
    lora_r1 = draw_dir / "bip-qwen3.5-4b-drawing-r1-lora.gguf"
    lora_r3 = draw_dir / "bip-qwen3.5-4b-drawing-r3-lora.gguf"
    for p in (base_4b, base_8b, lora_r1, lora_r3):
        p.write_bytes(b"GGUF")

    assert discover_4b_drawing_model([models_dir]) == base_4b
    assert discover_4b_drawing_adapter([models_dir]) == lora_r3

    class _FakeProc:
        def __init__(self, port: int) -> None:
            self.port = port
            self.returncode: int | None = None

        def terminate(self) -> None:
            self.returncode = 0

        async def wait(self) -> int:
            self.returncode = 0
            return 0

    running_ports: set[int] = set()
    peak_concurrent = 0

    async def fake_spawner(_model_path: Path, port: int) -> _FakeProc:
        nonlocal peak_concurrent
        proc = _FakeProc(port)
        running_ports.add(port)
        peak_concurrent = max(peak_concurrent, len(running_ports))
        return proc

    async def fake_health(_client: httpx.AsyncClient, url: str) -> bool:
        port = int(url.rsplit(":", 1)[-1])
        if port == 8081 and router._deep_proc is not None and router._deep_proc.returncode is not None:
            running_ports.discard(8081)
        if port == 8083 and router._draw_4b_proc is not None and router._draw_4b_proc.returncode is not None:
            running_ports.discard(8083)
        return port in running_ports

    router = ModelRouter(
        cache_dirs=[models_dir],
        deep_port=8081,
        draw_4b_port=8083,
        enable_lazy_spawn=True,
        draw_4b_auto_download=False,
        spawner=fake_spawner,
        health_checker=fake_health,
    )

    async with httpx.AsyncClient() as client:
        ok_8b, _ = await router.ensure_deep_tier_ready(client)
        assert ok_8b is True
        assert 8081 in running_ports

        # Spawning 4B Drawing must unload 8B first so 16 GB budget is never exceeded
        draw_url, label, err = await router.ensure_draw_4b_ready(client)
        if router._deep_proc is None or router._deep_proc.returncode is not None:
            running_ports.discard(8081)
        assert draw_url == "http://127.0.0.1:8083"
        assert label == "BIP 4B · Distil"
        assert err is None
        assert router._deep_proc is None
        assert 8081 not in running_ports

        # Spawning 8B again unloads 4B Drawing first
        ok_8b_again, _ = await router.ensure_deep_tier_ready(client)
        assert ok_8b_again is True
        assert router._draw_4b_proc is None


def test_drawing_routing_never_leaks_to_plain_chat_or_teach(monkeypatch: pytest.MonkeyPatch) -> None:
    from intent import classify_turn, is_conversational_question

    monkeypatch.delenv("F13_API_KEY", raising=False)
    monkeypatch.setenv("F13_KEY_PATH", "/nonexistent/f13.key")

    async def _offline_llama(_client: Any) -> tuple[bool, dict[str, str]]:
        return (False, {"model_name": "Qwen3.5-2B-Test", "model_file": "test.gguf", "model_tier": "2B", "model_quant": "Q4_K_M"})

    monkeypatch.setattr(server, "check_llama_health", _offline_llama)

    draw_prompts = [
        "Draw how OAuth 2.0 works",
        "Explain DNS resolution with a diagram",
        "Show me how these tables relate with a flowchart",
        "Explain this architecture visually",
        "Walk me through the request pipeline with a diagram",
        "Sketch a microservice data flow",
    ]
    for prompt in draw_prompts:
        assert is_draw_prompt(prompt) is True, prompt
        assert classify_turn(prompt).kind == "draw", prompt
        assert is_conversational_question(prompt) is False, prompt

    # Non-drawing UI commands and destructive prompts must NOT route to drawing
    assert is_draw_prompt("Click the Chart tab") is False
    assert is_draw_prompt("Open Sketch") is False
    assert is_draw_prompt("What is OAuth 2.0?") is False

    with TestClient(server.app) as client:
        for prompt in draw_prompts[:3]:
            res = client.post("/api/command", json={"prompt": prompt, "voice_enabled": False})
            assert res.status_code == 200
            assert res.json()["action"] == "draw", prompt

        # Voice stream-turn ALSO routes drawing prompts to drawing, never plain chat
        with client.stream(
            "POST",
            "/api/voice/stream-turn",
            json={"prompt": "Explain OAuth 2.0 with a diagram", "voice_enabled": False, "play": False, "stream": True},
        ) as vres:
            assert vres.status_code == 200
            vbody = "".join(vres.iter_text())
            assert '"intent": "draw"' in vbody
            assert server.f13_draw_manager.active_drawing is not None
