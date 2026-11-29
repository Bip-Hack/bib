"""F13 Interactive Vector Graphics Client + Fast Local Drawing DSL Orchestrator.

Two complementary drawing paths under one unified interactive SVG contract:
1. Online F13 Developer API (`POST https://api.f13.com/v1/generations` SSE stream):
   Reads `F13_API_KEY` from the environment or runtime key file
   (`~/.config/f13/hack.key` by default, configurable via `F13_KEY_PATH`).
   Never prints, logs, or serializes the raw key. Requires an `f13_sk_live_*` key
   for `https://api.f13.com` (or a custom `F13_API_BASE_URL` for alternative endpoints).
2. Offline / Fast Local Drawing DSL (`llama-server` streaming JSON-schema decode):
   Streams Bib's compact Drawing DSL from local Apple Silicon Qwen (2B / 4B Distil / 8B),
   emitting each completed part as a progressive SVG stroke the instant its JSON object
   closes, with a <1 ms deterministic fallback when `llama-server` is unavailable.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, Literal

import httpx

try:
    from .drawing_dsl import (
        DRAWING_DSL_JSON_SCHEMA,
        DRAWING_DSL_SYSTEM_PROMPT,
        MAX_SVG_CHARS,
        DrawingShapeSpec,
        DrawingSpec,
        IncrementalPartParser,
        build_instant_drawing_dsl,
        close_partial_svg,
        compile_dsl_to_svg,
        compile_part_svg,
        compile_partial_shapes_svg,
        compile_shape_svg,
        sanitize_and_index_svg,
    )
except ImportError:
    from drawing_dsl import (
        DRAWING_DSL_JSON_SCHEMA,
        DRAWING_DSL_SYSTEM_PROMPT,
        MAX_SVG_CHARS,
        DrawingShapeSpec,
        DrawingSpec,
        IncrementalPartParser,
        build_instant_drawing_dsl,
        close_partial_svg,
        compile_dsl_to_svg,
        compile_part_svg,
        compile_partial_shapes_svg,
        compile_shape_svg,
        sanitize_and_index_svg,
    )

DrawMode = Literal["auto", "f13", "local"]
DEFAULT_F13_BASE_URL = "https://api.f13.com"
DEFAULT_F13_KEY_PATH = "~/.config/f13/hack.key"

_SVG_STROKE_TAG_RE = re.compile(
    r"<(?:path|rect|circle|ellipse|line|polygon|polyline|g)\b[^>]*(?:/>|</(?:path|rect|circle|ellipse|line|polygon|polyline|g)>)",
    re.IGNORECASE,
)

# Hand-crafted sample SVGs (including raw multi-part SVG matching F13's diagram.parts format)
# so the interactive overlay renderer can be tested and demonstrated 100% offline.
HANDCRAFTED_ER_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 380" width="640" height="380">
  <rect x="0" y="0" width="640" height="380" rx="14" fill="#0B101D"/>
  <g id="users_tbl" data-part-name="users table" data-part-narration="users stores unique customer accounts keyed by user_id.">
    <rect x="36" y="116" width="164" height="122" rx="12" fill="rgba(255,201,143,0.14)" stroke="#FFC98F" stroke-width="2"/>
    <line x1="46" y1="148" x2="190" y2="148" stroke="#FFC98F" stroke-opacity="0.4"/>
    <text x="52" y="138" fill="#FFF4E6" font-size="13" font-weight="700">users</text>
    <text x="52" y="172" fill="#FFE7C8" font-size="11">PK  id (uuid)</text>
    <text x="52" y="194" fill="#CFCAC1" font-size="11">email (unique)</text>
    <text x="52" y="216" fill="#CFCAC1" font-size="11">plan (tier)</text>
  </g>
  <g id="rel_user_orders" data-part-name="1:N relation" data-part-narration="One user can have many orders via orders.user_id.">
    <path d="M 200 176 Q 226 156 254 176" fill="none" stroke="#FFB547" stroke-width="2.4" stroke-linecap="round"/>
    <path d="M 244 170 L 254 176 L 244 182" fill="none" stroke="#FFB547" stroke-width="2.4" stroke-linecap="round"/>
    <rect x="206" y="142" width="42" height="20" rx="10" fill="#141418" stroke="#FFB547" stroke-width="1"/>
    <text x="227" y="156" text-anchor="middle" fill="#FFF8E1" font-size="10.5" font-weight="600">1 : N</text>
  </g>
  <g id="orders_tbl" data-part-name="orders table" data-part-narration="orders links each purchase back to users and holds total cents.">
    <rect x="256" y="116" width="166" height="122" rx="12" fill="rgba(91,242,166,0.14)" stroke="#5BF2A6" stroke-width="2"/>
    <line x1="266" y1="148" x2="412" y2="148" stroke="#5BF2A6" stroke-opacity="0.4"/>
    <text x="272" y="138" fill="#E6FFF6" font-size="13" font-weight="700">orders</text>
    <text x="272" y="172" fill="#A7F3D0" font-size="11">PK  id (uuid)</text>
    <text x="272" y="194" fill="#FDE68A" font-size="11">FK  user_id → users.id</text>
    <text x="272" y="216" fill="#CFCAC1" font-size="11">total_cents · status</text>
  </g>
  <g id="items_tbl" data-part-name="line_items table" data-part-narration="line_items breaks an order into individual products and quantities.">
    <path d="M 422 176 Q 446 156 468 176" fill="none" stroke="#F2EFE8" stroke-width="2.4" stroke-linecap="round"/>
    <path d="M 458 170 L 468 176 L 458 182" fill="none" stroke="#F2EFE8" stroke-width="2.4" stroke-linecap="round"/>
    <rect x="470" y="116" width="144" height="122" rx="12" fill="rgba(242,239,232,0.15)" stroke="#F2EFE8" stroke-width="2"/>
    <line x1="480" y1="148" x2="604" y2="148" stroke="#F2EFE8" stroke-opacity="0.4"/>
    <text x="486" y="138" fill="#F2EFE8" font-size="13" font-weight="700">line_items</text>
    <text x="486" y="172" fill="#CFCAC1" font-size="11">FK  order_id</text>
    <text x="486" y="194" fill="#CFCAC1" font-size="11">FK  sku_id</text>
    <text x="486" y="216" fill="#CFCAC1" font-size="11">qty · unit_price</text>
  </g>
</svg>"""


def _read_f13_key_runtime() -> tuple[str | None, str]:
    """Load F13 API key strictly at runtime (env `F13_API_KEY` -> `F13_KEY_PATH`).

    Returns `(key_or_none, source_label)`. Never logs or exposes the key string.
    """
    env_key = os.environ.get("F13_API_KEY", "").strip()
    if env_key:
        return (env_key, "env:F13_API_KEY")

    key_path_str = os.environ.get("F13_KEY_PATH", DEFAULT_F13_KEY_PATH).strip()
    if key_path_str:
        key_path = Path(key_path_str).expanduser()
        if key_path.is_file():
            try:
                raw = key_path.read_text(encoding="utf-8").strip()
                # Support either raw key line or KEY=VALUE format without exposing value
                if "=" in raw and raw.split("=", 1)[0].strip().upper() == "F13_API_KEY":
                    raw = raw.split("=", 1)[1].strip().strip("'").strip('"')
                if raw:
                    return (raw, f"file:{key_path.name}")
            except OSError:
                return (None, "unreadable")
    return (None, "none")


def inspect_f13_key_compatibility(
    key: str | None,
    *,
    base_url: str = DEFAULT_F13_BASE_URL,
) -> dict[str, Any]:
    """Classify F13 key readiness without ever exposing secret material."""
    normalized_url = (base_url or DEFAULT_F13_BASE_URL).rstrip("/")
    is_default_api = normalized_url in {
        "https://api.f13.com",
        "https://api.staging.f13.com",
    }

    if not key:
        return {
            "configured": False,
            "live_ready": False,
            "key_status": "missing",
            "expected_key_format": "f13_sk_live_<43 chars>",
            "detail": (
                "Set F13_API_KEY or place an f13_sk_live_* key in ~/.config/f13/hack.key "
                "to enable live F13 SVG streaming."
            ),
        }

    if key.startswith("f13_sk_live_"):
        return {
            "configured": True,
            "live_ready": True,
            "key_status": "valid_sk_live",
            "expected_key_format": "f13_sk_live_<43 chars>",
            "detail": f"Live F13 bearer key ready for {normalized_url}/v1/generations.",
        }

    if key.startswith("f13_esp_"):
        if not is_default_api:
            return {
                "configured": True,
                "live_ready": True,
                "key_status": "custom_endpoint_esp",
                "expected_key_format": "f13_esp_* (custom endpoint)",
                "detail": f"ESP key active against custom F13_API_BASE_URL ({normalized_url}).",
            }
        return {
            "configured": True,
            "live_ready": False,
            "key_status": "key_format_mismatch_esp",
            "expected_key_format": "f13_sk_live_<43 chars>",
            "detail": (
                "Key uses prefix f13_esp_*, which api.f13.com rejects with 401 "
                "(api.f13.com requires Bearer f13_sk_live_* per docs.f13.com/authentication). "
                "Replace hack.key with an f13_sk_live_* key or set F13_API_BASE_URL to the "
                "ESP endpoint; using fast local Drawing DSL until then."
            ),
        }

    return {
        "configured": True,
        "live_ready": not is_default_api,
        "key_status": "unknown_prefix",
        "expected_key_format": "f13_sk_live_<43 chars>",
        "detail": (
            f"Unrecognized key prefix for {normalized_url}; api.f13.com expects f13_sk_live_*."
        ),
    }


def _build_f13_prompt(
    prompt: str,
    *,
    app_name: str = "",
    window_title: str = "",
    elements: list[dict[str, Any]] | None = None,
    lasso_match: dict[str, Any] | None = None,
) -> str:
    """Build a crisp F13 diagram prompt grounded in on-screen context without PII."""
    parts = [
        "Clean, editable dark-mode interactive vector diagram (640x380 viewBox, high-contrast cyan/amber/emerald accents, clearly grouped semantic <g id='...'> parts with readable labels).",
        f"Request: {prompt.strip()}",
    ]
    if app_name:
        parts.append(f"App context: {app_name}" + (f" ({window_title[:48]})" if window_title else ""))
    if lasso_match:
        lbl = str(lasso_match.get("target_label") or "")
        role = str(lasso_match.get("role") or "").removeprefix("AX")
        if lbl:
            parts.append(f"User circled control: {lbl} ({role}).")
    elif elements:
        titles = [
            str(el.get("title") or el.get("name") or "").strip()[:36]
            for el in elements[:8]
            if str(el.get("title") or el.get("name") or "").strip()
        ]
        if titles:
            parts.append("Visible labels: " + ", ".join(titles[:6]))
    return " ".join(parts)[:1950]


def _serialize_local_dsl_user_input(
    prompt: str,
    *,
    app_name: str = "",
    window_title: str = "",
    elements: list[dict[str, Any]] | None = None,
    lasso_match: dict[str, Any] | None = None,
) -> str:
    compact_els = [
        {
            "id": el.get("id"),
            "role": str(el.get("role") or "AXElement"),
            "title": str(el.get("title") or el.get("name") or "")[:64],
        }
        for el in (elements or [])[:20]
        if str(el.get("title") or el.get("name") or "").strip()
    ]
    payload: dict[str, Any] = {
        "app_name": app_name or "Desktop",
        "window_title": (window_title or "")[:64],
        "elements": compact_els,
        "user_goal": prompt.strip(),
    }
    if lasso_match:
        payload["lasso_target"] = {
            "id": lasso_match.get("target_id"),
            "role": lasso_match.get("role"),
            "title": lasso_match.get("target_label"),
        }
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


class F13DrawManager:
    """Orchestrates live F13 SVG streaming + fast local Drawing DSL generation."""

    def __init__(
        self,
        *,
        base_url: str | None = None,
        model: str | None = None,
        feature_flag: str | None = None,
    ) -> None:
        self.base_url = (
            base_url or os.environ.get("F13_API_BASE_URL", DEFAULT_F13_BASE_URL)
        ).rstrip("/")
        self.model = (model or os.environ.get("F13_MODEL", "")).strip() or None
        raw_flag = (feature_flag or os.environ.get("F13_ENABLED", "auto")).strip().lower()
        if raw_flag in {"0", "false", "off", "disabled"}:
            self.mode: DrawMode = "local"
        elif raw_flag in {"1", "true", "on", "f13"}:
            self.mode = "f13"
        else:
            self.mode = "auto"

        self.active_drawing: dict[str, Any] | None = None
        self.highlighted_part_id: str | None = None
        self.recent_metrics: list[dict[str, Any]] = []
        self.last_f13_response_class: str | None = None
        # SHA-256(key|base_url) -> (expires_monotonic, reason, detail); raw key is never stored.
        self._auth_rejected_cache: dict[str, tuple[float, str, str]] = {}

    def get_status(self) -> dict[str, Any]:
        key, source = _read_f13_key_runtime()
        compat = inspect_f13_key_compatibility(key, base_url=self.base_url)
        f13_runs = [m for m in self.recent_metrics if m.get("provider") == "f13"]
        local_runs = [m for m in self.recent_metrics if m.get("provider") != "f13"]
        avg_f13_ttfs = (
            round(sum(m["ttfs_ms"] for m in f13_runs) / len(f13_runs))
            if f13_runs
            else None
        )
        avg_local_ttfs = (
            round(sum(m["ttfs_ms"] for m in local_runs) / len(local_runs))
            if local_runs
            else None
        )
        return {
            "draw_mode": self.mode,
            "f13_base_url": self.base_url,
            "f13_model": self.model or "workspace-default",
            "f13_key_source": source,
            "f13_configured": compat["configured"],
            "f13_live_ready": compat["live_ready"],
            "f13_key_status": compat["key_status"],
            "f13_expected_key_format": compat["expected_key_format"],
            "f13_detail": compat["detail"],
            "f13_last_response_class": self.last_f13_response_class,
            "active_drawing_id": self.active_drawing.get("drawing_id") if self.active_drawing else None,
            "highlighted_part_id": self.highlighted_part_id,
            "avg_f13_ttfs_ms": avg_f13_ttfs,
            "avg_local_ttfs_ms": avg_local_ttfs,
            "total_drawings": len(self.recent_metrics),
        }

    def set_mode(self, mode: str) -> dict[str, Any]:
        clean = mode.strip().lower()
        if clean not in {"auto", "f13", "local"}:
            raise ValueError(f"Unsupported draw mode: {mode}")
        self.mode = clean  # type: ignore[assignment]
        return self.get_status()

    def clear(self) -> None:
        self.active_drawing = None
        self.highlighted_part_id = None

    def highlight_part(self, part_id: str | None) -> dict[str, Any] | None:
        self.highlighted_part_id = part_id
        if not self.active_drawing or not part_id:
            return None
        for part in self.active_drawing.get("parts") or []:
            if part.get("id") == part_id:
                return part
        return None

    def list_samples(self) -> list[dict[str, Any]]:
        """Curated interactive vector examples (hand-crafted raw SVG + local DSL charts/flows)."""
        er_svg = sanitize_and_index_svg(
            HANDCRAFTED_ER_SVG,
            diagram_meta={
                "kind": "schema",
                "title": "Database Tables & Foreign Keys (SVG)",
                "description": "Users own Orders (1:N), and each Order breaks into Line Items.",
            },
        )
        spend_dsl = compile_dsl_to_svg(build_instant_drawing_dsl("chart my spending"))
        flow_dsl = compile_dsl_to_svg(build_instant_drawing_dsl("diagram this code flow"))
        return [
            {
                "id": "sample-er-svg",
                "prompt": "Explain how these tables relate",
                "provider": "sample-svg",
                **er_svg,
            },
            {
                "id": "sample-spending-dsl",
                "prompt": "Chart my spending",
                "provider": "local-dsl",
                **spend_dsl,
            },
            {
                "id": "sample-code-flow-dsl",
                "prompt": "Diagram this code flow",
                "provider": "local-dsl",
                **flow_dsl,
            },
        ]

    async def stream_f13_online(
        self,
        prompt: str,
        *,
        app_name: str = "",
        window_title: str = "",
        elements: list[dict[str, Any]] | None = None,
        lasso_match: dict[str, Any] | None = None,
        accent: str | None = None,
        allow_probe_non_sk: bool = False,
        timeout_sec: float = 28.0,
        client: httpx.AsyncClient | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        """Stream an interactive SVG directly from F13 (`POST /v1/generations`)."""
        key, _ = _read_f13_key_runtime()
        compat = inspect_f13_key_compatibility(key, base_url=self.base_url)
        if not key or (not compat["live_ready"] and not allow_probe_non_sk):
            self.last_f13_response_class = compat["key_status"]
            yield {
                "event": "fallback",
                "reason": compat["key_status"],
                "detail": compat["detail"],
            }
            return

        key_digest = hashlib.sha256(f"{self.base_url}|{key}".encode("utf-8")).hexdigest()
        cached_reject = self._auth_rejected_cache.get(key_digest)
        if cached_reject and time.monotonic() < cached_reject[0]:
            self.last_f13_response_class = cached_reject[1]
            yield {
                "event": "fallback",
                "reason": cached_reject[1],
                "detail": cached_reject[2],
            }
            return

        drawing_id = f"draw-{uuid.uuid4().hex[:10]}"
        full_prompt = _build_f13_prompt(
            prompt,
            app_name=app_name,
            window_title=window_title,
            elements=elements,
            lasso_match=lasso_match,
        )
        body: dict[str, Any] = {
            "prompt": full_prompt,
            "output": "vector",
        }
        if self.model:
            body["model"] = self.model
        if accent and re.fullmatch(r"#[0-9a-fA-F]{6}", accent):
            body["accent"] = accent

        raw_body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        bytes_sent = len(raw_body)
        headers = {
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "Idempotency-Key": f"bib-{drawing_id}",
        }

        t0 = time.perf_counter()
        ttfs_ms: int | None = None
        svg_text = ""
        scan_from = 0
        diagram_meta: dict[str, Any] | None = None
        saved_asset: dict[str, Any] | None = None
        stroke_count = 0

        owns_client = client is None
        http = client or httpx.AsyncClient(timeout=httpx.Timeout(timeout_sec, connect=6.0))
        try:
            async with http.stream(
                "POST",
                f"{self.base_url}/v1/generations",
                headers=headers,
                content=raw_body,
            ) as resp:
                if resp.status_code != 200:
                    err_text = (await resp.aread()).decode("utf-8", errors="ignore")
                    if key and key in err_text:
                        err_text = err_text.replace(key, "<REDACTED>")
                    err_text = err_text[:200]
                    reason = f"f13_http_{resp.status_code}"
                    detail = f"F13 returned HTTP {resp.status_code}; switched to offline 4B Drawing DSL."
                    self.last_f13_response_class = reason
                    if resp.status_code == 401:
                        self._auth_rejected_cache[key_digest] = (
                            time.monotonic() + 120.0,
                            reason,
                            detail,
                        )
                    yield {
                        "event": "fallback",
                        "reason": reason,
                        "detail": detail,
                    }
                    return

                self.last_f13_response_class = "http_200_sse"
                yield {
                    "event": "start",
                    "drawing_id": drawing_id,
                    "provider": "f13",
                    "source_mode": "online",
                    "source_label": "ONLINE · F13 VECTOR",
                    "prompt": prompt,
                    "bytes_sent_cloud": bytes_sent,
                }

                sse_buf = ""
                async for text_chunk in resp.aiter_text():
                    sse_buf += text_chunk
                    while "\n\n" in sse_buf:
                        frame, sse_buf = sse_buf.split("\n\n", 1)
                        data_lines = [
                            ln[5:].strip()
                            for ln in frame.splitlines()
                            if ln.startswith("data:")
                        ]
                        if not data_lines:
                            continue
                        try:
                            payload = json.loads("\n".join(data_lines))
                        except json.JSONDecodeError:
                            continue
                        ftype = payload.get("type")
                        if ftype == "delta":
                            delta_text = str(payload.get("text") or "")
                            if delta_text:
                                svg_text += delta_text
                                if len(svg_text) > MAX_SVG_CHARS:
                                    yield {
                                        "event": "fallback",
                                        "reason": "f13_svg_too_large",
                                        "detail": "F13 sent more SVG than Bib renders; falling back locally.",
                                    }
                                    return
                                # Count only new tags, so a long stream stays linear.
                                new_matches = list(_SVG_STROKE_TAG_RE.finditer(svg_text, scan_from))
                                if new_matches:
                                    scan_from = new_matches[-1].end()
                                    if ttfs_ms is None:
                                        ttfs_ms = int(round((time.perf_counter() - t0) * 1000))
                                    stroke_count += len(new_matches)
                                    # Sanitize closed progressive preview before emitting so raw F13 markup never leaks.
                                    closed_partial = close_partial_svg(svg_text)
                                    safe_partial = (
                                        sanitize_and_index_svg(closed_partial)["svg"]
                                        if closed_partial
                                        else ""
                                    )
                                    stroke_ev: dict[str, Any] = {
                                        "event": "stroke",
                                        "drawing_id": drawing_id,
                                        "provider": "f13",
                                        "stroke_index": stroke_count - 1,
                                        "ttfs_ms": ttfs_ms,
                                    }
                                    if safe_partial:
                                        stroke_ev["partial_svg"] = safe_partial
                                    yield stroke_ev
                                else:
                                    scan_from = max(scan_from, len(svg_text) - 4096)
                        elif ftype == "diagram":
                            diagram_meta = payload.get("diagram") or {}
                        elif ftype == "saved":
                            saved_asset = payload.get("asset") or {}
                        elif ftype == "save_error":
                            # Per docs.f13.com/streaming: SVG markup from deltas is still complete.
                            saved_asset = saved_asset or {}
                        elif ftype == "error":
                            reason = f"f13_stream_{payload.get('code', 'error')}"
                            self.last_f13_response_class = reason
                            yield {
                                "event": "fallback",
                                "reason": reason,
                                "detail": str(payload.get("message") or "F13 stream error"),
                            }
                            return
                        elif ftype == "done":
                            break
        except Exception as exc:
            self.last_f13_response_class = "f13_network_error"
            yield {
                "event": "fallback",
                "reason": "f13_network_error",
                "detail": f"F13 unreachable ({type(exc).__name__}); falling back locally.",
            }
            return
        finally:
            if owns_client:
                await http.aclose()

        raw_svg = svg_text.strip()
        if "<svg" not in raw_svg.lower():
            yield {
                "event": "fallback",
                "reason": "f13_no_svg",
                "detail": "F13 stream ended without SVG markup; falling back locally.",
            }
            return

        total_ms = int(round((time.perf_counter() - t0) * 1000))
        if ttfs_ms is None:
            ttfs_ms = total_ms

        indexed = sanitize_and_index_svg(
            raw_svg,
            diagram_meta=diagram_meta,
            title=str((diagram_meta or {}).get("title") or prompt[:42]),
        )
        result = {
            "drawing_id": drawing_id,
            "prompt": prompt,
            "provider": "f13",
            "model": self.model or (saved_asset or {}).get("modelVersion") or "f13-vector",
            "source_mode": "online",
            "source_label": "ONLINE · F13 VECTOR",
            "bytes_sent_cloud": bytes_sent,
            "ttfs_ms": ttfs_ms,
            "total_ms": total_ms,
            "f13_asset_id": (saved_asset or {}).get("id"),
            "f13_svg_url": (saved_asset or {}).get("svgUrl"),
            "f13_latency_ms": (saved_asset or {}).get("latencyMs"),
            "editable_svg": True,
            **indexed,
        }
        self._record_complete(result)
        yield {"event": "complete", "drawing": result}

    async def stream_local_dsl(
        self,
        prompt: str,
        *,
        llama_url: str = "http://127.0.0.1:8083",
        model_label: str = "BIP 4B · Distil",
        app_name: str = "",
        window_title: str = "",
        elements: list[dict[str, Any]] | None = None,
        lasso_match: dict[str, Any] | None = None,
        use_llm: bool = True,
        timeout_sec: float = 28.0,
        client: httpx.AsyncClient | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        """Stream Bib's compact Drawing DSL from local llama-server with <1 ms fallback."""
        drawing_id = f"draw-{uuid.uuid4().hex[:10]}"
        t0 = time.perf_counter()
        ttfs_ms: int | None = None
        elements_by_id = {
            int(el["id"]): el
            for el in (elements or [])
            if isinstance(el.get("id"), int)
        }

        yield {
            "event": "start",
            "drawing_id": drawing_id,
            "provider": "local-dsl",
            "source_mode": "offline",
            "source_label": f"OFFLINE · {model_label} DSL",
            "prompt": prompt,
            "bytes_sent_cloud": 0,
        }

        spec: DrawingSpec | None = None
        parser = IncrementalPartParser()
        emitted_parts = 0
        emitted_shape_specs: list[DrawingShapeSpec] = []

        if use_llm and llama_url:
            user_content = _serialize_local_dsl_user_input(
                prompt,
                app_name=app_name,
                window_title=window_title,
                elements=elements,
                lasso_match=lasso_match,
            )
            payload = {
                "model": "local",
                "messages": [
                    {"role": "system", "content": DRAWING_DSL_SYSTEM_PROMPT},
                    {"role": "user", "content": user_content},
                ],
                "temperature": 0.0,
                "max_tokens": 900,
                "stream": True,
                "cache_prompt": True,
                "chat_template_kwargs": {"enable_thinking": False},
                # Lightweight json_object grammar avoids 19-optional-key GBNF backtracking (~3-4x faster TTFS)
                # while strict Pydantic DrawingSpec validation guarantees contract safety.
                "response_format": {"type": "json_object"},
            }
            owns_client = client is None
            http = client or httpx.AsyncClient(timeout=httpx.Timeout(timeout_sec, connect=4.0))
            emitted_strokes = 0
            try:
                async with http.stream(
                    "POST",
                    f"{llama_url.rstrip('/')}/v1/chat/completions",
                    json=payload,
                ) as resp:
                    if resp.status_code == 200:
                        async for raw_line in resp.aiter_lines():
                            line = raw_line.strip()
                            if not line.startswith("data:"):
                                continue
                            data_str = line[5:].strip()
                            if data_str == "[DONE]":
                                break
                            try:
                                chunk_obj = json.loads(data_str)
                            except json.JSONDecodeError:
                                continue
                            choices = chunk_obj.get("choices") or []
                            if not choices:
                                continue
                            delta = (choices[0].get("delta") or {}).get("content") or ""
                            if not delta:
                                continue
                            new_parts = parser.feed(delta)
                            for shape in parser.pop_shapes():
                                if ttfs_ms is None:
                                    ttfs_ms = int(round((time.perf_counter() - t0) * 1000))
                                emitted_shape_specs.append(shape)
                                shape_svg = compile_shape_svg(
                                    shape,
                                    640.0,
                                    380.0,
                                    stroke_index=emitted_strokes,
                                )
                                partial_svg = compile_partial_shapes_svg(emitted_shape_specs, 640.0, 380.0)
                                emitted_strokes += 1
                                yield {
                                    "event": "stroke",
                                    "drawing_id": drawing_id,
                                    "provider": "local-dsl",
                                    "stroke_index": emitted_strokes - 1,
                                    "shape": shape.model_dump(exclude_none=True),
                                    "part_svg": shape_svg,
                                    "partial_svg": partial_svg,
                                    "ttfs_ms": ttfs_ms,
                                }
                            for part in new_parts:
                                if ttfs_ms is None:
                                    ttfs_ms = int(round((time.perf_counter() - t0) * 1000))
                                anchor_rect = None
                                if part.anchor_id is not None and part.anchor_id in elements_by_id:
                                    el = elements_by_id[part.anchor_id]
                                    b = el.get("bounds") if isinstance(el.get("bounds"), dict) else el
                                    try:
                                        w = int(round(float(b.get("w", b.get("width", 0)) or 0)))
                                        h = int(round(float(b.get("h", b.get("height", 0)) or 0)))
                                        if w > 0 and h > 0:
                                            anchor_rect = {
                                                "x": int(round(float(b.get("x", 0) or 0))),
                                                "y": int(round(float(b.get("y", 0) or 0))),
                                                "w": w,
                                                "h": h,
                                            }
                                    except (TypeError, ValueError):
                                        anchor_rect = None
                                part_svg, part_meta = compile_part_svg(
                                    part,
                                    640.0,
                                    380.0,
                                    part_index=emitted_parts,
                                    anchor_rect=anchor_rect,
                                )
                                emitted_parts += 1
                                yield {
                                    "event": "part",
                                    "drawing_id": drawing_id,
                                    "provider": "local-dsl",
                                    "stroke_index": max(0, emitted_strokes - 1),
                                    "part": part_meta,
                                    "part_svg": part_svg,
                                    "ttfs_ms": ttfs_ms,
                                }
            except Exception:
                pass
            finally:
                if owns_client:
                    await http.aclose()

            raw_json = parser.raw_text.strip()
            if raw_json:
                try:
                    spec = DrawingSpec.model_validate(json.loads(raw_json))
                except Exception:
                    spec = None

        provider = "local-dsl"
        if spec is None or len(spec.parts) < 2:
            spec = build_instant_drawing_dsl(
                prompt,
                elements=elements,
                lasso_match=lasso_match,
                app_name=app_name,
                window_title=window_title,
            )
            provider = "local-instant-dsl"
            instant_shapes: list[DrawingShapeSpec] = []
            stroke_idx = 0
            for idx, part in enumerate(spec.parts):
                if ttfs_ms is None:
                    ttfs_ms = int(round((time.perf_counter() - t0) * 1000))
                part_svg, part_meta = compile_part_svg(part, float(spec.canvas.w), float(spec.canvas.h), part_index=idx)
                for shape in part.shapes:
                    instant_shapes.append(shape)
                    yield {
                        "event": "stroke",
                        "drawing_id": drawing_id,
                        "provider": provider,
                        "stroke_index": stroke_idx,
                        "shape": shape.model_dump(exclude_none=True),
                        "part": part_meta,
                        "part_svg": part_svg,
                        "partial_svg": compile_partial_shapes_svg(
                            instant_shapes,
                            float(spec.canvas.w),
                            float(spec.canvas.h),
                        ),
                        "ttfs_ms": ttfs_ms,
                    }
                    stroke_idx += 1

        compiled = compile_dsl_to_svg(spec, elements_by_id=elements_by_id)
        total_ms = int(round((time.perf_counter() - t0) * 1000))
        if ttfs_ms is None:
            ttfs_ms = total_ms

        result = {
            "drawing_id": drawing_id,
            "prompt": prompt,
            "provider": provider,
            "model": model_label if provider == "local-dsl" else f"{model_label} (instant DSL)",
            "source_mode": "offline",
            "source_label": (
                f"OFFLINE · {model_label} DSL"
                if provider == "local-dsl"
                else "OFFLINE · INSTANT DSL"
            ),
            "bytes_sent_cloud": 0,
            "ttfs_ms": ttfs_ms,
            "total_ms": total_ms,
            "editable_svg": True,
            **compiled,
        }
        self._record_complete(result)
        yield {"event": "complete", "drawing": result}

    async def stream_generate(
        self,
        prompt: str,
        *,
        mode: str | None = None,
        llama_url: str = "http://127.0.0.1:8083",
        model_label: str = "BIP 4B · Distil",
        app_name: str = "",
        window_title: str = "",
        elements: list[dict[str, Any]] | None = None,
        lasso_match: dict[str, Any] | None = None,
        accent: str | None = None,
        use_llm: bool = True,
        client: httpx.AsyncClient | None = None,
        allow_cloud: bool = True,
        share_screen_context: bool = False,
    ) -> AsyncIterator[dict[str, Any]]:
        """Unified streaming entry point: tries F13 when enabled & configured, else trained 4B DSL.

        `allow_cloud=False` (Offline only, or no network) keeps every request on this Mac, even
        when `mode="f13"`. Screen context (app, window title, visible labels, circled control)
        goes to F13 only with `share_screen_context=True`; the local DSL always gets it.
        """
        effective_mode = (mode or self.mode).strip().lower()
        key, _ = _read_f13_key_runtime()
        compat = inspect_f13_key_compatibility(key, base_url=self.base_url)

        try_f13 = effective_mode == "f13" or (effective_mode == "auto" and compat["configured"])
        fallback_note: dict[str, Any] | None = None

        if try_f13 and not allow_cloud:
            try_f13 = False
            fallback_note = {
                "event": "fallback",
                "reason": "cloud_blocked",
                "detail": "Offline only is on (or there is no network), so the drawing stayed on this Mac.",
            }
            yield fallback_note

        if try_f13:
            completed = False
            async for ev in self.stream_f13_online(
                prompt,
                app_name=app_name if share_screen_context else "",
                window_title=window_title if share_screen_context else "",
                elements=elements if share_screen_context else None,
                lasso_match=lasso_match if share_screen_context else None,
                accent=accent,
                allow_probe_non_sk=True,
                client=client,
            ):
                if ev.get("event") == "fallback":
                    fallback_note = ev
                    yield ev
                    break
                if ev.get("event") == "complete":
                    completed = True
                yield ev
            if completed:
                return

        async for ev in self.stream_local_dsl(
            prompt,
            llama_url=llama_url,
            model_label=model_label,
            app_name=app_name,
            window_title=window_title,
            elements=elements,
            lasso_match=lasso_match,
            use_llm=use_llm,
            client=client,
        ):
            if fallback_note:
                ev["f13_fallback_reason"] = fallback_note.get("reason")
                ev["f13_fallback_detail"] = fallback_note.get("detail")
                if ev.get("event") == "complete":
                    ev["drawing"]["f13_fallback_reason"] = fallback_note.get("reason")
                    ev["drawing"]["f13_fallback_detail"] = fallback_note.get("detail")
            yield ev

    def _record_complete(self, drawing: dict[str, Any]) -> None:
        self.active_drawing = drawing
        parts = drawing.get("parts") or []
        self.highlighted_part_id = parts[0]["id"] if parts else None
        self.recent_metrics.append(
            {
                "drawing_id": drawing.get("drawing_id"),
                "provider": drawing.get("provider"),
                "ttfs_ms": drawing.get("ttfs_ms", 0),
                "total_ms": drawing.get("total_ms", 0),
                "bytes_sent_cloud": drawing.get("bytes_sent_cloud", 0),
            }
        )
        self.recent_metrics = self.recent_metrics[-40:]
