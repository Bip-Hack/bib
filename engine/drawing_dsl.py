"""Bib Compact Vector/Drawing DSL, Incremental Stream Parser, and SVG Compiler.

Designed for two jobs:
1. Ultra-fast local inference (Qwen3.5-2B / Qwen3.5-4B Distil student / Qwen3-8B)
   emitting compact, grammar-constrained JSON specs that compile deterministically
   into editable, interactive, dark-glass SVGs in <1 ms.
2. Unified interactive part indexing & XSS-safe sanitization for live F13 SVGs
   (`POST https://api.f13.com/v1/generations`) so both F13 online SVGs and local
   DSL diagrams share identical hover, click-to-highlight, draw-on reveal, and
   Bib-pointing walkthrough interactions.
"""

from __future__ import annotations

import html
import json
import math
from pathlib import Path
import re
import xml.etree.ElementTree as ET
from typing import Any, Literal

from pydantic import BaseModel, Field

DrawKind = Literal["diagram", "chart", "flow", "schema", "callout", "annotate"]
ShapeType = Literal["box", "arrow", "bar", "circle", "step", "callout", "line"]
PaletteColor = Literal["ocean", "amber", "emerald", "crimson", "violet", "slate"]

CANVAS_DEFAULT_W = 640
CANVAS_DEFAULT_H = 380

PALETTE: dict[str, dict[str, str]] = {
    "ocean": {
        "stroke": "#FFC98F",
        "fill": "rgba(255, 201, 143, 0.14)",
        "glow": "rgba(255, 201, 143, 0.42)",
        "text": "#FFF4E6",
    },
    "amber": {
        "stroke": "#FFB547",
        "fill": "rgba(255, 181, 71, 0.15)",
        "glow": "rgba(255, 181, 71, 0.42)",
        "text": "#FFF8E1",
    },
    "emerald": {
        "stroke": "#5BF2A6",
        "fill": "rgba(91, 242, 166, 0.15)",
        "glow": "rgba(91, 242, 166, 0.42)",
        "text": "#E6FFF6",
    },
    "crimson": {
        "stroke": "#FF3B4A",
        "fill": "rgba(255, 59, 74, 0.16)",
        "glow": "rgba(255, 59, 74, 0.42)",
        "text": "#FFEAF0",
    },
    "violet": {
        "stroke": "#F2EFE8",
        "fill": "rgba(242, 239, 232, 0.16)",
        "glow": "rgba(242, 239, 232, 0.42)",
        "text": "#F2EFE8",
    },
    "slate": {
        "stroke": "#8E8B85",
        "fill": "rgba(142, 139, 133, 0.12)",
        "glow": "rgba(142, 139, 133, 0.30)",
        "text": "#CFCAC1",
    },
}

# Strict compact JSON schema for llama-server grammar-constrained decoding
# (shared with distil/data/drawing/ for Qwen3.5-4B fine-tuning).
DRAWING_DSL_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["kind", "title", "summary", "canvas", "parts"],
    "properties": {
        "kind": {
            "type": "string",
            "enum": ["diagram", "chart", "flow", "schema", "callout", "annotate"],
        },
        "title": {"type": "string"},
        "summary": {"type": "string"},
        "canvas": {
            "type": "object",
            "additionalProperties": False,
            "required": ["w", "h"],
            "properties": {
                "w": {"type": "integer", "minimum": 320, "maximum": 960},
                "h": {"type": "integer", "minimum": 200, "maximum": 640},
            },
        },
        "parts": {
            "type": "array",
            "minItems": 2,
            "maxItems": 8,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["id", "label", "narration", "shapes"],
                "properties": {
                    "id": {"type": "string"},
                    "label": {"type": "string"},
                    "narration": {"type": "string"},
                    "anchor_id": {"type": ["integer", "null"]},
                    "shapes": {
                        "type": "array",
                        "minItems": 1,
                        "maxItems": 4,
                        "items": {
                            "type": "object",
                            "additionalProperties": False,
                            "required": ["type", "color"],
                            "properties": {
                                "type": {
                                    "type": "string",
                                    "enum": [
                                        "box",
                                        "arrow",
                                        "bar",
                                        "circle",
                                        "step",
                                        "callout",
                                        "line",
                                    ],
                                },
                                "color": {
                                    "type": "string",
                                    "enum": [
                                        "ocean",
                                        "amber",
                                        "emerald",
                                        "crimson",
                                        "violet",
                                        "slate",
                                    ],
                                },
                                "x": {"type": "number"},
                                "y": {"type": "number"},
                                "w": {"type": "number"},
                                "h": {"type": "number"},
                                "x1": {"type": "number"},
                                "y1": {"type": "number"},
                                "x2": {"type": "number"},
                                "y2": {"type": "number"},
                                "cx": {"type": "number"},
                                "cy": {"type": "number"},
                                "r": {"type": "number"},
                                "num": {"type": "integer"},
                                "title": {"type": "string"},
                                "subtitle": {"type": "string"},
                                "label": {"type": "string"},
                                "value": {"type": "string"},
                                "dashed": {"type": "boolean"},
                            },
                        },
                    },
                },
            },
        },
    },
}

_FALLBACK_DRAWING_DSL_SYSTEM_PROMPT = (
    "You are Bib, an ultra-fast on-device visual explainer running locally on Apple Silicon. "
    "Given screen context (`app_name`, `window_title`, `elements` from macOS Accessibility, optional `lasso_target`) and `user_goal`, "
    "output ONE compact single-line JSON object in Bib's Drawing DSL with no markdown fences and no extra text.\n\n"
    "Output schema:\n"
    '{"kind":"diagram|chart|flow|schema|callout|annotate","title":str,"summary":str,"canvas":{"w":640,"h":380},'
    '"parts":[{"id":"p1","label":str,"narration":str,"anchor_id":int|null,'
    '"shapes":[{"type":"box|arrow|bar|circle|step|callout|line","color":"ocean|amber|emerald|crimson|violet|slate",...}]}]}\n\n'
    "Rules:\n"
    "1. Always use canvas 640x380 and keep all coordinates comfortably inside [16..624] x [16..364] with zero overlapping boxes.\n"
    "2. Produce 3-6 ordered parts (`p1`, `p2`, ...) in natural reading / narration order so Bib can stream strokes progressively and point at each part while speaking its 1-sentence `narration`.\n"
    "3. Use `anchor_id` ONLY with an exact integer `id` present in input `elements` (or `lasso_target.id`). Never invent an `anchor_id`; set `null` when conceptual.\n"
    "4. Match visual kind to request: `schema` for table/ER relationships, `chart` for spending/metrics/numeric comparisons (with a baseline `line` + proportional `bar` heights), `flow` for code/request/auth pipelines, `callout` for circled `lasso_target` explanations, `annotate` for on-screen UI walkthrough maps, and `diagram` for general concepts.\n"
    "5. Keep labels concise (<= 24 chars), summaries <= 120 chars, write all titles, summaries, labels, and narrations in English, and emit strictly valid single-line JSON."
)


def _load_drawing_dsl_system_prompt() -> str:
    jd_path = Path(__file__).resolve().parents[1] / "distil" / "data" / "drawing" / "job_description.json"
    try:
        if jd_path.is_file():
            raw = json.loads(jd_path.read_text(encoding="utf-8"))
            task_desc = str(raw.get("task_description") or "").strip()
            if task_desc:
                return f"{task_desc}\n6. Always write all titles, summaries, labels, and narrations in English."
    except Exception:
        pass
    return _FALLBACK_DRAWING_DSL_SYSTEM_PROMPT


DRAWING_DSL_SYSTEM_PROMPT = _load_drawing_dsl_system_prompt()


class DrawingCanvasSpec(BaseModel):
    w: int = CANVAS_DEFAULT_W
    h: int = CANVAS_DEFAULT_H


class DrawingShapeSpec(BaseModel):
    type: ShapeType
    color: PaletteColor = "ocean"
    x: float | None = None
    y: float | None = None
    w: float | None = None
    h: float | None = None
    x1: float | None = None
    y1: float | None = None
    x2: float | None = None
    y2: float | None = None
    cx: float | None = None
    cy: float | None = None
    r: float | None = None
    num: int | None = None
    title: str | None = None
    subtitle: str | None = None
    label: str | None = None
    value: str | None = None
    dashed: bool = False


class DrawingPartSpec(BaseModel):
    id: str
    label: str
    narration: str = ""
    anchor_id: int | None = None
    shapes: list[DrawingShapeSpec] = Field(default_factory=list)


class DrawingSpec(BaseModel):
    kind: DrawKind = "diagram"
    title: str = "Visual Explanation"
    summary: str = ""
    canvas: DrawingCanvasSpec = Field(default_factory=DrawingCanvasSpec)
    parts: list[DrawingPartSpec] = Field(default_factory=list)


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def _esc(text: str | None, max_len: int = 44) -> str:
    if not text:
        return ""
    cleaned = " ".join(str(text).split()).strip()
    if len(cleaned) > max_len:
        cleaned = cleaned[: max_len - 1].rstrip() + "…"
    return html.escape(cleaned, quote=True)


def _palette(color: str | None) -> dict[str, str]:
    return PALETTE.get(str(color or "ocean").lower(), PALETTE["ocean"])


def _shape_bbox(shape: DrawingShapeSpec, cw: float, ch: float) -> tuple[float, float, float, float]:
    t = shape.type
    if t in {"box", "bar"}:
        x = _clamp(shape.x if shape.x is not None else 40.0, 8.0, cw - 32.0)
        y = _clamp(shape.y if shape.y is not None else 60.0, 8.0, ch - 32.0)
        w = _clamp(shape.w if shape.w is not None else (150.0 if t == "box" else 64.0), 24.0, cw - x - 8.0)
        h = _clamp(shape.h if shape.h is not None else (76.0 if t == "box" else 110.0), 24.0, ch - y - 8.0)
        return (x, y, x + w, y + h)
    if t == "circle":
        r = _clamp(shape.r if shape.r is not None else 34.0, 14.0, min(cw, ch) * 0.35)
        raw_cx = shape.cx if shape.cx is not None else shape.x
        raw_cy = shape.cy if shape.cy is not None else shape.y
        cx = _clamp(raw_cx if raw_cx is not None else cw * 0.5, r + 8.0, cw - r - 8.0)
        cy = _clamp(raw_cy if raw_cy is not None else ch * 0.5, r + 8.0, ch - r - 8.0)
        return (cx - r, cy - r, cx + r, cy + r)
    if t in {"arrow", "line"}:
        x1 = _clamp(shape.x1 if shape.x1 is not None else 80.0, 8.0, cw - 8.0)
        y1 = _clamp(shape.y1 if shape.y1 is not None else ch * 0.5, 8.0, ch - 8.0)
        x2 = _clamp(shape.x2 if shape.x2 is not None else cw - 80.0, 8.0, cw - 8.0)
        y2 = _clamp(shape.y2 if shape.y2 is not None else ch * 0.5, 8.0, ch - 8.0)
        return (min(x1, x2) - 8.0, min(y1, y2) - 8.0, max(x1, x2) + 8.0, max(y1, y2) + 8.0)
    if t == "step":
        x = _clamp(shape.x if shape.x is not None else 40.0, 12.0, cw - 120.0)
        y = _clamp(shape.y if shape.y is not None else 40.0, 12.0, ch - 44.0)
        return (x, y, min(cw - 8.0, x + 160.0), y + 36.0)
    # callout
    x = _clamp(shape.x if shape.x is not None else 80.0, 12.0, cw - 140.0)
    y = _clamp(shape.y if shape.y is not None else 40.0, 12.0, ch - 40.0)
    return (x, y, min(cw - 8.0, x + 150.0), y + 32.0)


def compile_shape_svg(
    shape: DrawingShapeSpec,
    cw: float,
    ch: float,
    *,
    stroke_index: int = 0,
) -> str:
    """Compile a single DSL shape into clean SVG markup with draw-on metadata."""
    pal = _palette(shape.color)
    stroke = pal["stroke"]
    fill = pal["fill"]
    text_col = pal["text"]
    delay_ms = stroke_index * 95
    t = shape.type

    if t == "box":
        x = _clamp(shape.x if shape.x is not None else 40.0, 8.0, cw - 40.0)
        y = _clamp(shape.y if shape.y is not None else 60.0, 8.0, ch - 40.0)
        w = _clamp(shape.w if shape.w is not None else 160.0, 48.0, cw - x - 8.0)
        h = _clamp(shape.h if shape.h is not None else 78.0, 36.0, ch - y - 8.0)
        title = _esc(shape.title or shape.label or "Node", 26)
        subtitle = _esc(shape.subtitle or "", 34)
        perim = int(round(2 * (w + h)))
        header_h = min(28.0, h * 0.42)
        lines = [
            f'<rect class="bib-draw-stroke" x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="12" '
            f'fill="{fill}" stroke="{stroke}" stroke-width="1.8" '
            f'data-path-len="{perim}" style="--draw-delay:{delay_ms}ms;--path-len:{perim}"/>',
        ]
        if subtitle:
            lines.append(
                f'<line class="bib-draw-stroke" x1="{x + 10:.1f}" y1="{y + header_h:.1f}" '
                f'x2="{x + w - 10:.1f}" y2="{y + header_h:.1f}" stroke="{stroke}" stroke-opacity="0.35" stroke-width="1" '
                f'data-path-len="{int(w)}" style="--draw-delay:{delay_ms + 40}ms;--path-len:{int(w)}"/>'
            )
            lines.append(
                f'<text class="bib-draw-label" x="{x + 12:.1f}" y="{y + header_h - 8:.1f}" '
                f'fill="{text_col}" font-size="12.5" font-weight="600" style="--draw-delay:{delay_ms + 60}ms">{title}</text>'
            )
            lines.append(
                f'<text class="bib-draw-sublabel" x="{x + 12:.1f}" y="{y + header_h + 18:.1f}" '
                f'fill="{text_col}" fill-opacity="0.78" font-size="11" style="--draw-delay:{delay_ms + 90}ms">{subtitle}</text>'
            )
        else:
            lines.append(
                f'<text class="bib-draw-label" x="{x + w / 2:.1f}" y="{y + h / 2 + 4.5:.1f}" text-anchor="middle" '
                f'fill="{text_col}" font-size="13" font-weight="600" style="--draw-delay:{delay_ms + 60}ms">{title}</text>'
            )
        return "\n".join(lines)

    if t == "arrow":
        x1 = _clamp(shape.x1 if shape.x1 is not None else 100.0, 8.0, cw - 8.0)
        y1 = _clamp(shape.y1 if shape.y1 is not None else ch * 0.5, 8.0, ch - 8.0)
        x2 = _clamp(shape.x2 if shape.x2 is not None else 260.0, 8.0, cw - 8.0)
        y2 = _clamp(shape.y2 if shape.y2 is not None else ch * 0.5, 8.0, ch - 8.0)
        dx, dy = x2 - x1, y2 - y1
        dist = max(1.0, math.hypot(dx, dy))
        # Subtle organic arch perpendicular to segment
        mx, my = (x1 + x2) * 0.5, (y1 + y2) * 0.5
        curve = min(22.0, dist * 0.12)
        nx, ny = -dy / dist, dx / dist
        cpx, cpy = mx + nx * curve, my + ny * curve
        # Arrowhead tangent from control point -> end
        tx, ty = x2 - cpx, y2 - cpy
        tlen = max(1.0, math.hypot(tx, ty))
        ux, uy = tx / tlen, ty / tlen
        head_len = 10.0
        wing = 5.2
        ax1 = x2 - ux * head_len - uy * wing
        ay1 = y2 - uy * head_len + ux * wing
        ax2 = x2 - ux * head_len + uy * wing
        ay2 = y2 - uy * head_len - ux * wing
        plen = int(round(dist * 1.15))
        dash_attr = ' stroke-dasharray="6 5"' if shape.dashed else ""
        parts_svg = [
            f'<path class="bib-draw-stroke" d="M {x1:.1f} {y1:.1f} Q {cpx:.1f} {cpy:.1f} {x2:.1f} {y2:.1f}" '
            f'fill="none" stroke="{stroke}" stroke-width="2.2" stroke-linecap="round"{dash_attr} '
            f'data-path-len="{plen}" style="--draw-delay:{delay_ms}ms;--path-len:{plen}"/>',
            f'<path class="bib-draw-stroke" d="M {ax1:.1f} {ay1:.1f} L {x2:.1f} {y2:.1f} L {ax2:.1f} {ay2:.1f}" '
            f'fill="none" stroke="{stroke}" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" '
            f'data-path-len="24" style="--draw-delay:{delay_ms + 70}ms;--path-len:24"/>',
        ]
        lbl = _esc(shape.label or shape.title, 22)
        if lbl:
            pill_w = max(44.0, len(lbl) * 6.8 + 16.0)
            lx = _clamp(cpx - pill_w * 0.5, 8.0, cw - pill_w - 8.0)
            ly = _clamp(cpy - 12.0, 8.0, ch - 26.0)
            parts_svg.append(
                f'<rect class="bib-draw-label" x="{lx:.1f}" y="{ly:.1f}" width="{pill_w:.1f}" height="20" rx="10" '
                f'fill="rgba(12, 12, 15, 0.88)" stroke="{stroke}" stroke-opacity="0.55" stroke-width="1" '
                f'style="--draw-delay:{delay_ms + 85}ms"/>'
            )
            parts_svg.append(
                f'<text class="bib-draw-label" x="{lx + pill_w / 2:.1f}" y="{ly + 13.5:.1f}" text-anchor="middle" '
                f'fill="{text_col}" font-size="10.5" font-weight="600" style="--draw-delay:{delay_ms + 95}ms">{lbl}</text>'
            )
        return "\n".join(parts_svg)

    if t == "bar":
        x = _clamp(shape.x if shape.x is not None else 60.0, 10.0, cw - 36.0)
        y = _clamp(shape.y if shape.y is not None else 120.0, 24.0, ch - 48.0)
        w = _clamp(shape.w if shape.w is not None else 64.0, 24.0, cw - x - 10.0)
        h = _clamp(shape.h if shape.h is not None else 140.0, 16.0, ch - y - 28.0)
        val_txt = _esc(shape.value or "", 14)
        lbl_txt = _esc(shape.label or shape.title or "", 16)
        perim = int(round(2 * (w + h)))
        out = [
            f'<rect class="bib-draw-stroke" x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="8" '
            f'fill="{fill}" stroke="{stroke}" stroke-width="1.8" '
            f'data-path-len="{perim}" style="--draw-delay:{delay_ms}ms;--path-len:{perim}"/>'
        ]
        if val_txt:
            out.append(
                f'<text class="bib-draw-label" x="{x + w / 2:.1f}" y="{max(16.0, y - 8):.1f}" text-anchor="middle" '
                f'fill="{stroke}" font-size="12" font-weight="700" style="--draw-delay:{delay_ms + 65}ms">{val_txt}</text>'
            )
        if lbl_txt:
            out.append(
                f'<text class="bib-draw-sublabel" x="{x + w / 2:.1f}" y="{min(ch - 8.0, y + h + 18):.1f}" text-anchor="middle" '
                f'fill="{text_col}" fill-opacity="0.86" font-size="11" font-weight="500" style="--draw-delay:{delay_ms + 75}ms">{lbl_txt}</text>'
            )
        return "\n".join(out)

    if t == "circle":
        r = _clamp(shape.r if shape.r is not None else 36.0, 16.0, min(cw, ch) * 0.34)
        raw_cx = shape.cx if shape.cx is not None else shape.x
        raw_cy = shape.cy if shape.cy is not None else shape.y
        cx = _clamp(raw_cx if raw_cx is not None else cw * 0.5, r + 10.0, cw - r - 10.0)
        cy = _clamp(raw_cy if raw_cy is not None else ch * 0.5, r + 10.0, ch - r - 10.0)
        circ = int(round(2 * math.pi * r))
        lbl = _esc(shape.label or shape.title or "", 18)
        out = [
            f'<circle class="bib-draw-stroke" cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" '
            f'fill="{fill}" stroke="{stroke}" stroke-width="2" '
            f'data-path-len="{circ}" style="--draw-delay:{delay_ms}ms;--path-len:{circ}"/>'
        ]
        if lbl:
            out.append(
                f'<text class="bib-draw-label" x="{cx:.1f}" y="{cy + 4:.1f}" text-anchor="middle" '
                f'fill="{text_col}" font-size="12" font-weight="600" style="--draw-delay:{delay_ms + 65}ms">{lbl}</text>'
            )
        return "\n".join(out)

    if t == "step":
        x = _clamp(shape.x if shape.x is not None else 40.0, 12.0, cw - 120.0)
        y = _clamp(shape.y if shape.y is not None else 40.0, 12.0, ch - 40.0)
        num = shape.num if shape.num is not None else 1
        lbl = _esc(shape.label or shape.title or f"Step {num}", 28)
        pill_w = _clamp(len(lbl) * 6.9 + 46.0, 88.0, cw - x - 10.0)
        perim = int(round(2 * (pill_w + 32)))
        return "\n".join(
            [
                f'<rect class="bib-draw-stroke" x="{x:.1f}" y="{y:.1f}" width="{pill_w:.1f}" height="32" rx="16" '
                f'fill="{fill}" stroke="{stroke}" stroke-width="1.6" '
                f'data-path-len="{perim}" style="--draw-delay:{delay_ms}ms;--path-len:{perim}"/>',
                f'<circle class="bib-draw-label" cx="{x + 16:.1f}" cy="{y + 16:.1f}" r="11" fill="{stroke}" '
                f'style="--draw-delay:{delay_ms + 40}ms"/>',
                f'<text class="bib-draw-label" x="{x + 16:.1f}" y="{y + 20:.1f}" text-anchor="middle" '
                f'fill="#050506" font-size="11" font-weight="700" style="--draw-delay:{delay_ms + 50}ms">{num}</text>',
                f'<text class="bib-draw-label" x="{x + 34:.1f}" y="{y + 20:.1f}" '
                f'fill="{text_col}" font-size="11.5" font-weight="600" style="--draw-delay:{delay_ms + 65}ms">{lbl}</text>',
            ]
        )

    if t == "line":
        x1 = _clamp(shape.x1 if shape.x1 is not None else 40.0, 8.0, cw - 8.0)
        y1 = _clamp(shape.y1 if shape.y1 is not None else ch - 40.0, 8.0, ch - 8.0)
        x2 = _clamp(shape.x2 if shape.x2 is not None else cw - 40.0, 8.0, cw - 8.0)
        y2 = _clamp(shape.y2 if shape.y2 is not None else ch - 40.0, 8.0, ch - 8.0)
        plen = int(round(max(1.0, math.hypot(x2 - x1, y2 - y1))))
        dash_attr = ' stroke-dasharray="5 5"' if shape.dashed else ""
        out = [
            f'<line class="bib-draw-stroke" x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
            f'stroke="{stroke}" stroke-opacity="0.65" stroke-width="1.5"{dash_attr} '
            f'data-path-len="{plen}" style="--draw-delay:{delay_ms}ms;--path-len:{plen}"/>'
        ]
        lbl = _esc(shape.label or "", 24)
        if lbl:
            out.append(
                f'<text class="bib-draw-sublabel" x="{(x1 + x2) * 0.5:.1f}" y="{min(ch - 6.0, max(y1, y2) + 16):.1f}" '
                f'text-anchor="middle" fill="{text_col}" fill-opacity="0.72" font-size="10.5" '
                f'style="--draw-delay:{delay_ms + 60}ms">{lbl}</text>'
            )
        return "\n".join(out)

    # callout
    x = _clamp(shape.x if shape.x is not None else 80.0, 12.0, cw - 120.0)
    y = _clamp(shape.y if shape.y is not None else 40.0, 12.0, ch - 36.0)
    lbl = _esc(shape.label or shape.title or "Note", 32)
    pill_w = _clamp(len(lbl) * 6.8 + 24.0, 74.0, cw - x - 10.0)
    perim = int(round(2 * (pill_w + 26)))
    return "\n".join(
        [
            f'<rect class="bib-draw-stroke" x="{x:.1f}" y="{y:.1f}" width="{pill_w:.1f}" height="26" rx="13" '
            f'fill="{fill}" stroke="{stroke}" stroke-width="1.4" '
            f'data-path-len="{perim}" style="--draw-delay:{delay_ms}ms;--path-len:{perim}"/>',
            f'<text class="bib-draw-label" x="{x + pill_w / 2:.1f}" y="{y + 16.5:.1f}" text-anchor="middle" '
            f'fill="{text_col}" font-size="11" font-weight="600" style="--draw-delay:{delay_ms + 50}ms">{lbl}</text>',
        ]
    )


def compile_part_svg(
    part: DrawingPartSpec,
    cw: float,
    ch: float,
    *,
    part_index: int = 0,
    anchor_rect: dict[str, int] | None = None,
) -> tuple[str, dict[str, Any]]:
    """Compile a single DSL part to an interactive SVG `<g>` plus normalized part metadata."""
    min_x, min_y, max_x, max_y = cw, ch, 0.0, 0.0
    shape_chunks: list[str] = []
    for s_idx, shape in enumerate(part.shapes):
        bx1, by1, bx2, by2 = _shape_bbox(shape, cw, ch)
        min_x = min(min_x, bx1)
        min_y = min(min_y, by1)
        max_x = max(max_x, bx2)
        max_y = max(max_y, by2)
        shape_chunks.append(
            compile_shape_svg(shape, cw, ch, stroke_index=part_index * 2 + s_idx)
        )

    if max_x <= min_x or max_y <= min_y:
        min_x, min_y, max_x, max_y = cw * 0.3, ch * 0.3, cw * 0.7, ch * 0.7

    cx = round((min_x + max_x) * 0.5, 1)
    cy = round((min_y + max_y) * 0.5, 1)
    safe_id = re.sub(r"[^a-zA-Z0-9_-]", "", part.id) or f"p{part_index + 1}"
    safe_name = _esc(part.label, 48)
    safe_narr = _esc(part.narration or part.label, 140)
    anchor_attr = f' data-anchor-id="{part.anchor_id}"' if part.anchor_id is not None else ""

    group_svg = (
        f'<g id="{safe_id}" class="bib-draw-part" tabindex="0" role="button" '
        f'aria-label="{safe_name}" data-part-id="{safe_id}" data-part-name="{safe_name}" '
        f'data-part-narration="{safe_narr}" data-stroke-index="{part_index}" '
        f'data-cx="{cx}" data-cy="{cy}"{anchor_attr}>\n'
        + "\n".join(shape_chunks)
        + "\n</g>"
    )

    meta: dict[str, Any] = {
        "id": safe_id,
        "name": part.label,
        "narration": part.narration or part.label,
        "stroke_index": part_index,
        "cx": cx,
        "cy": cy,
        "cx_norm": round(cx / max(1.0, cw), 4),
        "cy_norm": round(cy / max(1.0, ch), 4),
        "bbox": {
            "x": round(min_x, 1),
            "y": round(min_y, 1),
            "w": round(max(1.0, max_x - min_x), 1),
            "h": round(max(1.0, max_y - min_y), 1),
        },
        "anchor_id": part.anchor_id,
        "anchor_rect": anchor_rect,
        "color": part.shapes[0].color if part.shapes else "ocean",
    }
    return group_svg, meta


def compile_dsl_to_svg(
    spec: DrawingSpec | dict[str, Any],
    *,
    elements_by_id: dict[int, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compile a full Bib Drawing DSL spec into an editable interactive SVG + part index."""
    model = spec if isinstance(spec, DrawingSpec) else DrawingSpec.model_validate(spec)
    cw = float(max(320, min(960, model.canvas.w)))
    ch = float(max(200, min(640, model.canvas.h)))

    group_svgs: list[str] = []
    parts_meta: list[dict[str, Any]] = []
    for idx, part in enumerate(model.parts):
        anchor_rect: dict[str, int] | None = None
        if part.anchor_id is not None and elements_by_id and part.anchor_id in elements_by_id:
            el = elements_by_id[part.anchor_id]
            b = el.get("bounds") if isinstance(el.get("bounds"), dict) else el
            try:
                ax = int(round(float(b.get("x", 0) or 0)))
                ay = int(round(float(b.get("y", 0) or 0)))
                aw = int(round(float(b.get("w", b.get("width", 0)) or 0)))
                ah = int(round(float(b.get("h", b.get("height", 0)) or 0)))
                if aw > 0 and ah > 0:
                    anchor_rect = {"x": ax, "y": ay, "w": aw, "h": ah}
            except (TypeError, ValueError):
                anchor_rect = None
        g_svg, meta = compile_part_svg(
            part,
            cw,
            ch,
            part_index=idx,
            anchor_rect=anchor_rect,
        )
        group_svgs.append(g_svg)
        parts_meta.append(meta)

    title_esc = _esc(model.title, 60)
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {int(cw)} {int(ch)}" '
        f'width="{int(cw)}" height="{int(ch)}" class="bib-interactive-svg" role="img" aria-label="{title_esc}">\n'
        f"  <defs>\n"
        f'    <pattern id="bib-grid" width="24" height="24" patternUnits="userSpaceOnUse">\n'
        f'      <circle cx="1" cy="1" r="0.8" fill="rgba(255,255,255,0.08)"/>\n'
        f"    </pattern>\n"
        f"  </defs>\n"
        f'  <rect x="0" y="0" width="{int(cw)}" height="{int(ch)}" rx="14" fill="rgba(12, 12, 15, 0.72)"/>\n'
        f'  <rect x="0" y="0" width="{int(cw)}" height="{int(ch)}" rx="14" fill="url(#bib-grid)"/>\n'
        + "\n".join(group_svgs)
        + "\n</svg>"
    )

    return {
        "svg": svg,
        "width": int(cw),
        "height": int(ch),
        "kind": model.kind,
        "title": model.title,
        "summary": model.summary,
        "parts": parts_meta,
        "dsl": model.model_dump(),
    }


# ---------------------------------------------------------------------------
# Incremental Streaming JSON Part Extractor (lowers Time-To-First-Stroke!)
# ---------------------------------------------------------------------------

class IncrementalPartParser:
    """Extracts complete shapes & part objects inside `"parts": [...]` as tokens stream from llama-server.

    Supports both:
    - `feed(chunk)` -> completed `DrawingPartSpec` objects (part-level streaming)
    - `feed_shapes(chunk)` -> completed `DrawingShapeSpec` objects (earliest possible first stroke!)
    """

    def __init__(self) -> None:
        self._buf = ""
        self._parts_array_started = False
        self._scan_pos = 0
        self._in_string = False
        self._escape = False
        self._obj_depth = 0
        self._obj_start: int | None = None
        self._shape_start: int | None = None
        self._done_array = False
        self._emitted_count = 0
        self._pending_shapes: list[DrawingShapeSpec] = []

    @property
    def raw_text(self) -> str:
        return self._buf

    def pop_shapes(self) -> list[DrawingShapeSpec]:
        out = list(self._pending_shapes)
        self._pending_shapes.clear()
        return out

    def feed(self, chunk: str) -> list[DrawingPartSpec]:
        if not chunk:
            return []
        self._buf += chunk
        if self._done_array:
            return []

        if not self._parts_array_started:
            m = re.search(r'"parts"\s*:\s*\[', self._buf)
            if not m:
                return []
            self._parts_array_started = True
            self._scan_pos = m.end()

        found: list[DrawingPartSpec] = []
        i = self._scan_pos
        n = len(self._buf)
        while i < n:
            ch = self._buf[i]
            if self._in_string:
                if self._escape:
                    self._escape = False
                elif ch == "\\":
                    self._escape = True
                elif ch == '"':
                    self._in_string = False
            else:
                if ch == '"':
                    self._in_string = True
                elif ch == "{":
                    if self._obj_depth == 0:
                        self._obj_start = i
                    elif self._obj_depth == 1:
                        self._shape_start = i
                    self._obj_depth += 1
                elif ch == "}":
                    if self._obj_depth > 0:
                        self._obj_depth -= 1
                        if self._obj_depth == 1 and self._shape_start is not None:
                            raw_shape = self._buf[self._shape_start : i + 1]
                            self._shape_start = None
                            try:
                                parsed_shape = json.loads(raw_shape)
                                if isinstance(parsed_shape, dict) and "type" in parsed_shape:
                                    self._pending_shapes.append(DrawingShapeSpec.model_validate(parsed_shape))
                            except Exception:
                                pass
                        elif self._obj_depth == 0 and self._obj_start is not None:
                            raw_obj = self._buf[self._obj_start : i + 1]
                            self._obj_start = None
                            try:
                                parsed = json.loads(raw_obj)
                                part = DrawingPartSpec.model_validate(parsed)
                                found.append(part)
                                self._emitted_count += 1
                            except Exception:
                                pass
                elif ch == "]" and self._obj_depth == 0:
                    self._done_array = True
                    i += 1
                    break
            i += 1

        self._scan_pos = i
        return found


# ---------------------------------------------------------------------------
# XSS-safe F13 SVG Sanitizer & Interactive Part Indexer
# ---------------------------------------------------------------------------

# Allow-lists, not block-lists: F13 output is untrusted model output that ends up in the
# buddy-ui WebView, where script would reach the engine API. Anything not listed is dropped
# (with its subtree for elements). Keep in sync with buddy-ui/src/f13/interactiveDrawing.ts.
MAX_SVG_CHARS = 400_000
_SVG_NS = "http://www.w3.org/2000/svg"
_XLINK_NS = "http://www.w3.org/1999/xlink"
_ALLOWED_SVG_TAGS = frozenset(
    {
        "svg", "g", "defs", "title", "desc", "path", "rect", "circle", "ellipse", "line",
        "polyline", "polygon", "text", "tspan", "lineargradient", "radialgradient", "stop",
        "pattern", "marker", "clippath", "mask", "symbol", "use",
    }
)
_ALLOWED_SVG_ATTRS = frozenset(
    {
        "id", "class", "viewbox", "width", "height", "x", "y", "x1", "y1", "x2", "y2",
        "cx", "cy", "r", "rx", "ry", "fx", "fy", "fr", "d", "points", "transform",
        "fill", "fill-opacity", "fill-rule", "stroke", "stroke-width", "stroke-opacity",
        "stroke-linecap", "stroke-linejoin", "stroke-dasharray", "stroke-dashoffset",
        "stroke-miterlimit", "opacity", "style", "font-size", "font-family", "font-weight",
        "font-style", "text-anchor", "dominant-baseline", "alignment-baseline",
        "letter-spacing", "dx", "dy", "rotate", "textlength", "lengthadjust", "offset",
        "stop-color", "stop-opacity", "gradientunits", "gradienttransform", "spreadmethod",
        "patternunits", "patterncontentunits", "patterntransform", "preserveaspectratio",
        "markerwidth", "markerheight", "markerunits", "refx", "refy", "orient", "clip-path",
        "clip-rule", "clippathunits", "mask", "maskunits", "maskcontentunits", "marker-start",
        "marker-mid", "marker-end", "visibility", "display", "paint-order", "vector-effect",
        "shape-rendering", "role", "tabindex", "href",
    }
)
_SAFE_ATTR_NAME_RE = re.compile(r"^(?:data|aria)-[a-z0-9_.-]+$")
_LOCAL_REF_RE = re.compile(r"^#[\w.:-]+$")
_LOCAL_URL_RE = re.compile(r"url\(\s*['\"]?#[\w.:-]+['\"]?\s*\)", re.IGNORECASE)
_DTD_RE = re.compile(r"<!\s*(?:doctype|entity|element|attlist)", re.IGNORECASE)
_UNSAFE_STYLE_RE = re.compile(r"expression|@import|javascript|behavior|binding|\\|position\s*:", re.IGNORECASE)


def _svg_attr_allowed(key: str, value: str) -> bool:
    """True when an attribute can stay: listed name, local-only references, tame inline style."""
    ns = key[1:].split("}", 1)[0] if key.startswith("{") else ""
    name = _strip_ns(key).lower()
    if ns and not (ns == _XLINK_NS and name == "href"):
        return False
    if name not in _ALLOWED_SVG_ATTRS and not _SAFE_ATTR_NAME_RE.match(name):
        return False
    if name == "href" and not _LOCAL_REF_RE.match(value.strip()):
        return False
    # CSS escapes could spell url( or javascript; only free-text data-/aria- values may hold them.
    if "\\" in value and not _SAFE_ATTR_NAME_RE.match(name):
        return False
    if "url(" in re.sub(r"\s", "", _LOCAL_URL_RE.sub("", value)).lower():
        return False
    if name == "style" and _UNSAFE_STYLE_RE.search(value):
        return False
    return True


def _strip_ns(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _parse_svg_viewbox(root: ET.Element) -> tuple[float, float, float, float]:
    vb = (root.attrib.get("viewBox") or "").strip()
    if vb:
        nums = [float(x) for x in re.split(r"[\s,]+", vb) if x]
        if len(nums) == 4 and nums[2] > 0 and nums[3] > 0:
            return (nums[0], nums[1], nums[2], nums[3])
    try:
        w = float(re.sub(r"[^0-9.]", "", root.attrib.get("width", "640") or "640") or 640)
        h = float(re.sub(r"[^0-9.]", "", root.attrib.get("height", "380") or "380") or 380)
        if w > 0 and h > 0:
            return (0.0, 0.0, w, h)
    except ValueError:
        pass
    return (0.0, 0.0, float(CANVAS_DEFAULT_W), float(CANVAS_DEFAULT_H))


def _estimate_element_center(
    elem: ET.Element, vx: float, vy: float, vw: float, vh: float, fallback_idx: int, total: int
) -> tuple[float, float]:
    xs: list[float] = []
    ys: list[float] = []
    for node in elem.iter():
        for kx in ("x", "cx", "x1", "x2"):
            if kx in node.attrib:
                try:
                    xs.append(float(re.sub(r"[^0-9.-]", "", node.attrib[kx])))
                except ValueError:
                    pass
        for ky in ("y", "cy", "y1", "y2"):
            if ky in node.attrib:
                try:
                    ys.append(float(re.sub(r"[^0-9.-]", "", node.attrib[ky])))
                except ValueError:
                    pass
        if "d" in node.attrib:
            nums = [float(m) for m in re.findall(r"-?\d+(?:\.\d+)?", node.attrib["d"])[:20]]
            for j in range(0, len(nums) - 1, 2):
                xs.append(nums[j])
                ys.append(nums[j + 1])
    if xs and ys:
        cx = _clamp((min(xs) + max(xs)) * 0.5, vx, vx + vw)
        cy = _clamp((min(ys) + max(ys)) * 0.5, vy, vy + vh)
        return (round(cx, 1), round(cy, 1))
    frac = (fallback_idx + 1) / max(2, total + 1)
    return (round(vx + vw * frac, 1), round(vy + vh * 0.5, 1))


def sanitize_and_index_svg(
    raw_svg: str,
    *,
    diagram_meta: dict[str, Any] | None = None,
    title: str = "F13 Diagram",
) -> dict[str, Any]:
    """Sanitize raw SVG (from F13 or tests) and index interactive parts for hover/click/pointing."""
    cleaned = raw_svg.strip()
    fence = re.match(r"^```(?:svg|xml|html)?\s*([\s\S]*?)\s*```$", cleaned, re.IGNORECASE)
    if fence:
        cleaned = fence.group(1).strip()

    svg_match = re.search(r"<svg\b[\s\S]*?</svg>", cleaned, re.IGNORECASE)
    if svg_match:
        cleaned = svg_match.group(0)

    def _fallback() -> dict[str, Any]:
        return compile_dsl_to_svg(build_instant_drawing_dsl(title))

    # No DTDs (entity expansion) and no unbounded input.
    if len(cleaned) > MAX_SVG_CHARS or _DTD_RE.search(cleaned):
        return _fallback()

    ET.register_namespace("", _SVG_NS)
    try:
        root = ET.fromstring(cleaned)
    except ET.ParseError:
        # Fallback: return minimal safe wrapper if upstream SVG was truncated
        return _fallback()

    def _tag_allowed(tag: Any) -> bool:
        if not isinstance(tag, str):
            return False
        if tag.startswith("{") and not tag.startswith("{" + _SVG_NS + "}"):
            return False
        return _strip_ns(tag).lower() in _ALLOWED_SVG_TAGS

    def _clean_attrs(elem: ET.Element) -> None:
        for attr_key in list(elem.attrib.keys()):
            value = elem.attrib.pop(attr_key)
            if _svg_attr_allowed(attr_key, value):
                # xlink:href -> href, so no foreign namespace prefix is ever serialized.
                elem.attrib[_strip_ns(attr_key)] = value

    def _scrub(parent: ET.Element) -> None:
        for child in list(parent):
            if not _tag_allowed(child.tag):
                parent.remove(child)
                continue
            _clean_attrs(child)
            _scrub(child)

    if not _tag_allowed(root.tag) or _strip_ns(root.tag).lower() != "svg":
        return _fallback()
    _clean_attrs(root)
    # Inline style on the root could pin the drawing over the whole overlay (safety hold included).
    root.attrib.pop("style", None)
    _scrub(root)

    vx, vy, vw, vh = _parse_svg_viewbox(root)
    existing_cls = root.attrib.get("class", "")
    if "bib-interactive-svg" not in existing_cls:
        root.attrib["class"] = f"{existing_cls} bib-interactive-svg".strip()

    # Collect diagram.parts from F13 metadata if present
    meta_parts = (diagram_meta or {}).get("parts") or []
    parts_by_id: dict[str, str] = {}
    for p in meta_parts:
        if isinstance(p, dict) and p.get("id"):
            parts_by_id[str(p["id"])] = str(p.get("name") or p["id"])

    indexed_parts: list[dict[str, Any]] = []
    id_to_elem: dict[str, ET.Element] = {}
    for elem in root.iter():
        eid = elem.attrib.get("id")
        if eid:
            id_to_elem[eid] = elem

    if parts_by_id:
        for idx, (pid, pname) in enumerate(parts_by_id.items()):
            elem = id_to_elem.get(pid)
            if elem is not None:
                cls = elem.attrib.get("class", "")
                if "bib-draw-part" not in cls:
                    elem.attrib["class"] = f"{cls} bib-draw-part".strip()
                elem.attrib["data-part-id"] = pid
                elem.attrib["data-part-name"] = pname
                elem.attrib["data-stroke-index"] = str(idx)
                cx, cy = _estimate_element_center(elem, vx, vy, vw, vh, idx, len(parts_by_id))
            else:
                cx, cy = (round(vx + vw * ((idx + 1) / (len(parts_by_id) + 1)), 1), round(vy + vh * 0.5, 1))
            indexed_parts.append(
                {
                    "id": pid,
                    "name": pname,
                    "narration": f"Highlighting {pname}.",
                    "stroke_index": idx,
                    "cx": cx,
                    "cy": cy,
                    "cx_norm": round((cx - vx) / max(1.0, vw), 4),
                    "cy_norm": round((cy - vy) / max(1.0, vh), 4),
                    "color": "ocean",
                }
            )
    else:
        # Auto-index top-level <g> elements or major drawable primitives
        drawable_tags = {"g", "path", "rect", "circle", "ellipse", "polygon", "polyline", "line"}
        candidates = [
            child
            for child in list(root)
            if _strip_ns(child.tag).lower() in drawable_tags
            and not (
                _strip_ns(child.tag).lower() == "rect"
                and child.attrib.get("x", "0") in {"0", "0.0"}
                and child.attrib.get("y", "0") in {"0", "0.0"}
                and float(re.sub(r"[^0-9.]", "", child.attrib.get("width", "0") or "0") or 0) >= vw * 0.95
            )
        ][:12]
        for idx, child in enumerate(candidates):
            pid = child.attrib.get("id") or f"p{idx + 1}"
            child.attrib["id"] = pid
            # Infer readable name from nested <text> or aria-label or id
            texts = [
                (t.text or "").strip()
                for t in child.iter()
                if _strip_ns(t.tag).lower() == "text" and (t.text or "").strip()
            ]
            pname = (
                child.attrib.get("data-part-name")
                or child.attrib.get("aria-label")
                or (texts[0] if texts else pid.replace("-", " ").replace("_", " ").title())
            )
            cls = child.attrib.get("class", "")
            if "bib-draw-part" not in cls:
                child.attrib["class"] = f"{cls} bib-draw-part".strip()
            child.attrib["data-part-id"] = pid
            child.attrib["data-part-name"] = pname
            child.attrib["data-stroke-index"] = str(idx)
            cx, cy = _estimate_element_center(child, vx, vy, vw, vh, idx, len(candidates))
            indexed_parts.append(
                {
                    "id": pid,
                    "name": pname,
                    "narration": child.attrib.get("data-part-narration") or f"Part {idx + 1}: {pname}.",
                    "stroke_index": idx,
                    "cx": cx,
                    "cy": cy,
                    "cx_norm": round((cx - vx) / max(1.0, vw), 4),
                    "cy_norm": round((cy - vy) / max(1.0, vh), 4),
                    "color": "ocean",
                }
            )

    serialized = ET.tostring(root, encoding="unicode")
    meta_title = str((diagram_meta or {}).get("title") or title)
    meta_desc = str((diagram_meta or {}).get("description") or "")
    meta_kind = str((diagram_meta or {}).get("kind") or "diagram")
    return {
        "svg": serialized,
        "width": int(round(vw)),
        "height": int(round(vh)),
        "kind": meta_kind,
        "title": meta_title,
        "summary": meta_desc or f"Interactive vector diagram: {meta_title}.",
        "parts": indexed_parts,
    }


def compile_partial_shapes_svg(
    shapes: list[DrawingShapeSpec],
    cw: float = float(CANVAS_DEFAULT_W),
    ch: float = float(CANVAS_DEFAULT_H),
) -> str:
    """Wrap progressive DSL shapes emitted so far into a complete valid SVG frame."""
    w_i = int(round(cw))
    h_i = int(round(ch))
    rendered = [
        compile_shape_svg(shape, cw, ch, stroke_index=idx)
        for idx, shape in enumerate(shapes)
    ]
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w_i} {h_i}" '
        f'width="{w_i}" height="{h_i}" class="bib-interactive-svg">\n'
        f'  <rect x="0" y="0" width="{w_i}" height="{h_i}" rx="14" fill="rgba(10, 14, 24, 0.72)"/>\n'
        + "\n".join(rendered)
        + "\n</svg>"
    )


def close_partial_svg(raw_svg: str) -> str:
    """Close an in-flight streamed SVG fragment so live delta strokes render cleanly."""
    idx = raw_svg.lower().find("<svg")
    if idx == -1:
        return ""
    frag = raw_svg[idx:]
    if "</svg>" in frag.lower():
        return frag
    # Drop any trailing incomplete `<tag ...` at the end of the delta buffer.
    last_lt = frag.rfind("<")
    last_gt = frag.rfind(">")
    if last_lt > last_gt:
        frag = frag[:last_lt]
    # Balance unclosed container tags (`g`, `defs`, `style`, `clipPath`).
    open_stack: list[str] = []
    for m in re.finditer(r"<(/?)([a-zA-Z0-9:_-]+)([^>]*?)(/?)>", frag):
        closing, tag, _, self_close = m.groups()
        t_low = tag.lower()
        if t_low == "svg" or self_close == "/":
            continue
        if closing == "/":
            for rev_idx in range(len(open_stack) - 1, -1, -1):
                if open_stack[rev_idx].lower() == t_low:
                    del open_stack[rev_idx:]
                    break
        elif t_low in {"g", "defs", "style", "clippath", "mask", "lineargradient", "radialgradient", "pattern", "text"}:
            open_stack.append(tag)
    closers = "".join(f"</{tag}>" for tag in reversed(open_stack))
    return f"{frag}{closers}</svg>"


# ---------------------------------------------------------------------------
# Intent Detection & Instant Deterministic Drawing Templates (< 1 ms TTFS)
# ---------------------------------------------------------------------------

_UI_MUTATION_ON_DRAW_NOUN_RE = re.compile(
    r"^\s*(?:please\s+)?(?:click|double[\s-]?click|press|tap|open|launch|close|quit|kill|focus|switch\s+to|select|delete|remove)\s+"
    r"(?:the\s+|on\s+)?(?:sketch|chart|graph|diagram|plot|canvas)(?:\s+(?:app|tab|button|window|panel|icon|view))?\s*[.!?]*$",
    re.IGNORECASE,
)

_DRAW_INTENT_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\b(?:draw|sketch|diagram|visualize|visualise|illustrate|map\s+out|flowchart)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"^\s*(?:(?:please|can\s+you|could\s+you|would\s+you|hey\s+bip|bip)\s+)*(?:chart|plot|graph)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:explain|show|walk\s+me\s+through|break\s*down|describe|teach(?:\s+me)?|how\s+does|how\s+do)\b.{0,80}"
        r"\b(?:with\s+a\s+(?:diagram|chart|flowchart|schema|graph|sketch|drawing|visual)|visually|in\s+a\s+(?:diagram|chart|flowchart))\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:show(?:\s+me)?|make|create|build|generate|give\s+me)\s+(?:a|an|the)?\s*"
        r"(?:diagram|flowchart|chart|schema|er\s+diagram|architecture\s+diagram|sequence\s+diagram|graph|visual\s+map)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bexplain\s+how\s+(?:these|the)\s+(?:tables?|schemas?|components?|services?|modules?|files?|models?|layers?)\s+(?:relate|connect|work|interact)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:chart|graph|plot|break\s*down)\s+(?:my|our|the)\s+(?:spending|budget|expenses?|costs?|latency|usage|revenue|metrics)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:code\s+flow|data\s+flow|architecture\s+diagram|er\s+diagram|sequence\s+diagram)\b",
        re.IGNORECASE,
    ),
)


def is_draw_prompt(prompt: str, *, has_lasso: bool = False) -> bool:
    text = (prompt or "").strip()
    if not text:
        return False
    if _UI_MUTATION_ON_DRAW_NOUN_RE.match(text):
        return False
    if any(p.search(text) for p in _DRAW_INTENT_PATTERNS):
        return True
    if has_lasso and re.search(r"\b(explain|diagram|visual|break\s*down|how\s+does)\b", text, re.IGNORECASE):
        return True
    return False


def build_instant_drawing_dsl(
    prompt: str,
    *,
    elements: list[dict[str, Any]] | None = None,
    lasso_match: dict[str, Any] | None = None,
    app_name: str = "",
    window_title: str = "",
) -> DrawingSpec:
    """Zero-latency (<1 ms) deterministic Drawing DSL generator for offline fallback & instant preview."""
    low = (prompt or "").lower()
    els = elements or []

    # 1. Database / Table Relationships
    if any(k in low for k in ("table", "schema", "sql", "database", "relate", "foreign key", "join", "tabelle", "datenbank")):
        return DrawingSpec(
            kind="schema",
            title="Table Relationships (ER)",
            summary="Users own Orders (1:N), and each Order links to Line Items and Products via foreign keys.",
            canvas=DrawingCanvasSpec(w=640, h=380),
            parts=[
                DrawingPartSpec(
                    id="p1",
                    label="users",
                    narration="users holds the primary key id and customer email.",
                    shapes=[
                        DrawingShapeSpec(type="box", color="ocean", x=36, y=130, w=150, h=96, title="users", subtitle="id PK · email · plan"),
                    ],
                ),
                DrawingPartSpec(
                    id="p2",
                    label="1:N orders link",
                    narration="Each user can place many orders through orders.user_id.",
                    shapes=[
                        DrawingShapeSpec(type="arrow", color="amber", x1=186, y1=178, x2=248, y2=178, label="1 : N"),
                    ],
                ),
                DrawingPartSpec(
                    id="p3",
                    label="orders",
                    narration="orders stores user_id as a foreign key plus total and status.",
                    shapes=[
                        DrawingShapeSpec(type="box", color="emerald", x=248, y=126, w=154, h=104, title="orders", subtitle="id PK · user_id FK · total"),
                    ],
                ),
                DrawingPartSpec(
                    id="p4",
                    label="order_items",
                    narration="order_items bridges orders and products with quantity and price.",
                    shapes=[
                        DrawingShapeSpec(type="arrow", color="violet", x1=402, y1=158, x2=456, y2=110, label="1 : N"),
                        DrawingShapeSpec(type="box", color="violet", x=456, y=58, w=154, h=92, title="order_items", subtitle="order_id FK · product_id FK"),
                    ],
                ),
                DrawingPartSpec(
                    id="p5",
                    label="products",
                    narration="products keeps the catalog SKU and current unit price.",
                    shapes=[
                        DrawingShapeSpec(type="arrow", color="ocean", x1=532, y1=150, x2=532, y2=212, label="N : 1"),
                        DrawingShapeSpec(type="box", color="amber", x=456, y=214, w=154, h=92, title="products", subtitle="id PK · sku · price"),
                    ],
                ),
            ],
        )

    # 2. Spending / Budget / Cost Chart
    if any(k in low for k in ("spend", "budget", "expense", "cost", "chart", "ausgaben", "kosten", "salary", "revenue", "money")):
        return DrawingSpec(
            kind="chart",
            title="Monthly Spending Breakdown",
            summary="Housing leads spending at €1,250, followed by Food (€460), Travel (€290), and Tools (€140).",
            canvas=DrawingCanvasSpec(w=640, h=380),
            parts=[
                DrawingPartSpec(
                    id="p1",
                    label="Baseline Axis",
                    narration="Monthly categories compared on the same Euro scale.",
                    shapes=[
                        DrawingShapeSpec(type="line", color="slate", x1=48, y1=320, x2=592, y2=320, label="Category · EUR / month"),
                    ],
                ),
                DrawingPartSpec(
                    id="p2",
                    label="Housing (€1,250)",
                    narration="Housing takes the largest share at €1,250 (58% of total).",
                    shapes=[
                        DrawingShapeSpec(type="bar", color="ocean", x=84, y=96, w=88, h=224, label="Housing", value="€1,250"),
                    ],
                ),
                DrawingPartSpec(
                    id="p3",
                    label="Food (€460)",
                    narration="Groceries and dining total €460, or 21% of monthly spend.",
                    shapes=[
                        DrawingShapeSpec(type="bar", color="emerald", x=212, y=218, w=88, h=102, label="Food", value="€460"),
                    ],
                ),
                DrawingPartSpec(
                    id="p4",
                    label="Travel (€290)",
                    narration="Transit and trains come to €290 this month.",
                    shapes=[
                        DrawingShapeSpec(type="bar", color="amber", x=340, y=250, w=88, h=70, label="Travel", value="€290"),
                    ],
                ),
                DrawingPartSpec(
                    id="p5",
                    label="Tools (€140)",
                    narration="Software and cloud tools are €140—BIP keeps local AI at €0.",
                    shapes=[
                        DrawingShapeSpec(type="bar", color="violet", x=468, y=282, w=88, h=38, label="Tools", value="€140"),
                        DrawingShapeSpec(type="callout", color="emerald", x=416, y=54, label="Local AI: €0 / mo"),
                    ],
                ),
            ],
        )

    # 3. Code Flow / Pipeline / Architecture
    if any(k in low for k in ("code", "flow", "pipeline", "request", "auth", "api", "architecture", "loop", "ablauf", "git", "function")):
        return DrawingSpec(
            kind="flow",
            title="Live Request & Execution Flow",
            summary="Input enters the parser, routes to local inference or F13, passes the safety guard, and renders live.",
            canvas=DrawingCanvasSpec(w=640, h=380),
            parts=[
                DrawingPartSpec(
                    id="p1",
                    label="1. Trigger & Capture",
                    narration="Step 1 captures the prompt and live Accessibility context.",
                    shapes=[
                        DrawingShapeSpec(type="box", color="ocean", x=34, y=132, w=134, h=86, title="1. Input", subtitle="Prompt + AX tree"),
                    ],
                ),
                DrawingPartSpec(
                    id="p2",
                    label="2. Route & Model",
                    narration="Step 2 routes fast local turns to Qwen or rich diagrams to F13.",
                    shapes=[
                        DrawingShapeSpec(type="arrow", color="ocean", x1=168, y1=175, x2=218, y2=175, label="JSON"),
                        DrawingShapeSpec(type="box", color="amber", x=218, y=126, w=146, h=98, title="2. Router + SLM", subtitle="2B/4B DSL or F13"),
                    ],
                ),
                DrawingPartSpec(
                    id="p3",
                    label="3. Safety Guard",
                    narration="Step 3 validates output schema and blocks risky mutations.",
                    shapes=[
                        DrawingShapeSpec(type="arrow", color="amber", x1=364, y1=175, x2=416, y2=175, label="Check"),
                        DrawingShapeSpec(type="box", color="crimson", x=416, y=68, w=178, h=84, title="3. Guard & 2FA", subtitle="Schema + risk gate"),
                    ],
                ),
                DrawingPartSpec(
                    id="p4",
                    label="4. Progressive Render",
                    narration="Step 4 streams strokes onto the glass overlay while BIP speaks.",
                    shapes=[
                        DrawingShapeSpec(type="arrow", color="emerald", x1=504, y1=152, x2=504, y2=214, label="Stream"),
                        DrawingShapeSpec(type="box", color="emerald", x=416, y=214, w=178, h=86, title="4. Live Overlay", subtitle="SVG draw-on + voice"),
                    ],
                ),
            ],
        )

    # 4. Lasso Selection Explanation anchored to real AX controls
    if lasso_match:
        target_label = str(lasso_match.get("target_label") or "Selected Control")
        target_role = str(lasso_match.get("role") or "AXControl").removeprefix("AX")
        tid = lasso_match.get("target_id")
        nearby = lasso_match.get("nearby") or []
        parts: list[DrawingPartSpec] = [
            DrawingPartSpec(
                id="p1",
                label=target_label,
                narration=f"You circled {target_label} ({target_role}) in {app_name or 'this app'}.",
                anchor_id=int(tid) if isinstance(tid, int) else None,
                shapes=[
                    DrawingShapeSpec(type="box", color="ocean", x=210, y=118, w=220, h=96, title=target_label[:24], subtitle=f"{target_role} · Circled"),
                ],
            )
        ]
        positions = [(36, 250, "emerald"), (404, 250, "amber")]
        for idx, nb in enumerate(nearby[:2]):
            nx, ny, col = positions[idx]
            nlabel = str(nb.get("title") or nb.get("role") or f"Related {idx + 1}")
            nid = nb.get("id")
            parts.append(
                DrawingPartSpec(
                    id=f"p{idx + 2}",
                    label=nlabel,
                    narration=f"Nearby control {nlabel} works alongside {target_label}.",
                    anchor_id=int(nid) if isinstance(nid, int) else None,
                    shapes=[
                        DrawingShapeSpec(type="arrow", color=col, x1=320, y1=214, x2=nx + 95, y2=ny, label="related"),
                        DrawingShapeSpec(type="box", color=col, x=nx, y=ny, w=190, h=76, title=nlabel[:22], subtitle="Nearby AX control"),
                    ],
                )
            )
        parts.append(
            DrawingPartSpec(
                id=f"p{len(parts) + 1}",
                label="Next Step",
                narration=f"Click {target_label} or ask BIP to walk through it step by step.",
                shapes=[
                    DrawingShapeSpec(type="callout", color="violet", x=224, y=38, label=f"Lasso match in {app_name or 'App'}"),
                ],
            )
        )
        return DrawingSpec(
            kind="callout",
            title=f"Explaining: {target_label[:30]}",
            summary=f"Circled {target_label} ({target_role}) and its closest related controls.",
            canvas=DrawingCanvasSpec(w=640, h=380),
            parts=parts,
        )

    # 5. Generic Screen / Concept Explanation anchored to visible AX elements if present
    visible = [
        el
        for el in els
        if str(el.get("title") or el.get("name") or "").strip()
    ][:3]
    if len(visible) >= 2:
        colors: list[PaletteColor] = ["ocean", "emerald", "amber"]
        parts = []
        step_x = 34
        for idx, el in enumerate(visible):
            lbl = str(el.get("title") or el.get("name") or f"Control {idx + 1}")[:22]
            role = str(el.get("role") or "Control").removeprefix("AX")
            eid = el.get("id")
            col = colors[idx % len(colors)]
            shapes: list[DrawingShapeSpec] = [
                DrawingShapeSpec(type="box", color=col, x=step_x, y=132, w=164, h=96, title=lbl, subtitle=role),
                DrawingShapeSpec(type="step", color=col, x=step_x + 12, y=64, num=idx + 1, label=lbl[:16]),
            ]
            if idx > 0:
                shapes.insert(
                    0,
                    DrawingShapeSpec(type="arrow", color=col, x1=step_x - 38, y1=180, x2=step_x, y2=180),
                )
            parts.append(
                DrawingPartSpec(
                    id=f"p{idx + 1}",
                    label=lbl,
                    narration=f"Step {idx + 1}: {lbl} ({role}) in {app_name or 'this window'}.",
                    anchor_id=int(eid) if isinstance(eid, int) else None,
                    shapes=shapes,
                )
            )
            step_x += 202
        return DrawingSpec(
            kind="annotate",
            title=f"{app_name or 'Screen'} Visual Map",
            summary=f"Visual breakdown of the key visible controls in {app_name or 'your screen'}.",
            canvas=DrawingCanvasSpec(w=640, h=380),
            parts=parts,
        )

    clean_title = (prompt or "Visual Explanation").strip()[:42]
    return DrawingSpec(
        kind="diagram",
        title=clean_title or "Visual Explanation",
        summary=f"Visual overview for: {clean_title}.",
        canvas=DrawingCanvasSpec(w=640, h=380),
        parts=[
            DrawingPartSpec(
                id="p1",
                label="Core Idea",
                narration="Start from the main input or concept.",
                shapes=[
                    DrawingShapeSpec(type="box", color="ocean", x=40, y=136, w=156, h=90, title="1. Context", subtitle=clean_title[:24]),
                ],
            ),
            DrawingPartSpec(
                id="p2",
                label="Key Mechanism",
                narration="Transform and connect the core components.",
                shapes=[
                    DrawingShapeSpec(type="arrow", color="amber", x1=196, y1=181, x2=242, y2=181, label="links"),
                    DrawingShapeSpec(type="box", color="amber", x=242, y=136, w=156, h=90, title="2. Process", subtitle="How parts interact"),
                ],
            ),
            DrawingPartSpec(
                id="p3",
                label="Result",
                narration="Produces the final visual outcome cleanly.",
                shapes=[
                    DrawingShapeSpec(type="arrow", color="emerald", x1=398, y1=181, x2=444, y2=181, label="output"),
                    DrawingShapeSpec(type="box", color="emerald", x=444, y=136, w=156, h=90, title="3. Outcome", subtitle="Editable vector result"),
                ],
            ),
        ],
    )
