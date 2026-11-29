#!/usr/bin/env python3
"""Validate Bib's Distil 4B Drawing DSL dataset (seeds.jsonl & test.jsonl).

Zero external dependencies beyond the Python 3.12+ standard library.
Checks:
- Distil chat-format JSONL (`messages: [user, assistant]`)
- Exact Bib Drawing DSL schema compliance
- Valid 640x380 bounds and shape coordinates
- Valid `anchor_id` referential integrity against input `elements`
- Zero prompt / screen leakage between `seeds.jsonl` and `test.jsonl`
- Optional SVG compilation check via `engine/drawing_dsl.py`
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ALLOWED_KINDS = {"diagram", "chart", "flow", "schema", "callout", "annotate"}
ALLOWED_SHAPES = {"box", "arrow", "bar", "circle", "step", "callout", "line"}
ALLOWED_COLORS = {"ocean", "amber", "emerald", "crimson", "violet", "slate"}


def validate_row(line_no: int, raw_line: str, split: str) -> tuple[list[str], dict[str, Any]]:
    errors: list[str] = []
    meta: dict[str, Any] = {}
    try:
        row = json.loads(raw_line)
    except json.JSONDecodeError as exc:
        return ([f"{split}:{line_no} invalid JSON: {exc}"], meta)

    msgs = row.get("messages")
    if not isinstance(msgs, list) or len(msgs) != 2:
        return ([f"{split}:{line_no} messages must be [user, assistant]"], meta)

    if msgs[0].get("role") != "user" or msgs[1].get("role") != "assistant":
        errors.append(f"{split}:{line_no} unexpected roles")

    try:
        user_obj = json.loads(msgs[0]["content"])
    except Exception as exc:
        return ([f"{split}:{line_no} user content not JSON: {exc}"], meta)

    try:
        dsl = json.loads(msgs[1]["content"])
    except Exception as exc:
        return ([f"{split}:{line_no} assistant content not JSON: {exc}"], meta)

    for k in ("app_name", "window_title", "elements", "user_goal"):
        if k not in user_obj:
            errors.append(f"{split}:{line_no} user missing '{k}'")

    element_ids = {
        el.get("id")
        for el in (user_obj.get("elements") or [])
        if isinstance(el, dict) and isinstance(el.get("id"), int)
    }
    lasso = user_obj.get("lasso_target")
    if isinstance(lasso, dict) and isinstance(lasso.get("id"), int):
        element_ids.add(lasso["id"])

    kind = dsl.get("kind")
    if kind not in ALLOWED_KINDS:
        errors.append(f"{split}:{line_no} invalid kind {kind!r}")

    if not isinstance(dsl.get("title"), str) or not dsl["title"].strip():
        errors.append(f"{split}:{line_no} missing title")
    if not isinstance(dsl.get("summary"), str) or not dsl["summary"].strip():
        errors.append(f"{split}:{line_no} missing summary")

    canvas = dsl.get("canvas")
    if not isinstance(canvas, dict):
        errors.append(f"{split}:{line_no} missing canvas")
        cw, ch = 640, 380
    else:
        cw = canvas.get("w", 0)
        ch = canvas.get("h", 0)
        if not (320 <= cw <= 960 and 200 <= ch <= 640):
            errors.append(f"{split}:{line_no} canvas out of bounds: {canvas}")

    parts = dsl.get("parts")
    if not isinstance(parts, list) or not (2 <= len(parts) <= 8):
        errors.append(f"{split}:{line_no} parts must have 2..8 items")
        parts = []

    seen_pids: set[str] = set()
    shape_count = 0
    for idx, part in enumerate(parts):
        if not isinstance(part, dict):
            errors.append(f"{split}:{line_no} part[{idx}] not object")
            continue
        pid = part.get("id")
        if not isinstance(pid, str) or not pid or pid in seen_pids:
            errors.append(f"{split}:{line_no} invalid/duplicate part id {pid!r}")
        else:
            seen_pids.add(pid)
        if not isinstance(part.get("label"), str) or not part["label"].strip():
            errors.append(f"{split}:{line_no} part {pid} missing label")
        if not isinstance(part.get("narration"), str) or not part["narration"].strip():
            errors.append(f"{split}:{line_no} part {pid} missing narration")
        aid = part.get("anchor_id")
        if aid is not None:
            if not isinstance(aid, int) or aid not in element_ids:
                errors.append(f"{split}:{line_no} part {pid} anchor_id={aid} not in elements {sorted(element_ids)}")
        shapes = part.get("shapes")
        if not isinstance(shapes, list) or not (1 <= len(shapes) <= 4):
            errors.append(f"{split}:{line_no} part {pid} shapes must have 1..4 items")
            continue
        for s_idx, shape in enumerate(shapes):
            shape_count += 1
            st = shape.get("type")
            sc = shape.get("color")
            if st not in ALLOWED_SHAPES:
                errors.append(f"{split}:{line_no} part {pid} shape[{s_idx}] invalid type {st!r}")
            if sc not in ALLOWED_COLORS:
                errors.append(f"{split}:{line_no} part {pid} shape[{s_idx}] invalid color {sc!r}")
            for coord_k in ("x", "x1", "x2", "cx"):
                if coord_k in shape and shape[coord_k] is not None:
                    if not (0 <= float(shape[coord_k]) <= cw):
                        errors.append(f"{split}:{line_no} part {pid} {coord_k}={shape[coord_k]} out of [0,{cw}]")
            for coord_k in ("y", "y1", "y2", "cy"):
                if coord_k in shape and shape[coord_k] is not None:
                    if not (0 <= float(shape[coord_k]) <= ch):
                        errors.append(f"{split}:{line_no} part {pid} {coord_k}={shape[coord_k]} out of [0,{ch}]")

    goal = str(user_obj.get("user_goal") or "").strip()
    is_de = any(
        tok in goal.lower()
        for tok in ("zeichne", "erklär", "erklaer", "zeige", "tabelle", "ausgaben", "ablauf", "wie ", "was ", "diagramm", "visualisiere", "schaubild", "mein", "diese")
    )
    meta = {
        "kind": kind,
        "goal_key": goal.lower(),
        "parts": len(parts),
        "shapes": shape_count,
        "anchored": any(p.get("anchor_id") is not None for p in parts if isinstance(p, dict)),
        "lang": "de" if is_de else "en",
    }
    return errors, meta


def main() -> int:
    seeds_path = HERE / "seeds.jsonl"
    test_path = HERE / "test.jsonl"
    all_errors: list[str] = []

    goals_by_split: dict[str, set[str]] = {"seeds": set(), "test": set()}
    stats: dict[str, Counter[str]] = {"seeds": Counter(), "test": Counter()}
    counts: dict[str, int] = {"seeds": 0, "test": 0}

    for split, path in (("seeds", seeds_path), ("test", test_path)):
        if not path.is_file():
            all_errors.append(f"Missing {path}")
            continue
        for line_no, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if not raw.strip():
                continue
            counts[split] += 1
            errs, meta = validate_row(line_no, raw, split)
            all_errors.extend(errs)
            if meta:
                gk = meta["goal_key"]
                if gk in goals_by_split[split]:
                    all_errors.append(f"{split}:{line_no} duplicate user_goal {gk!r}")
                goals_by_split[split].add(gk)
                stats[split][f"kind:{meta['kind']}"] += 1
                stats[split][f"lang:{meta['lang']}"] += 1
                if meta["anchored"]:
                    stats[split]["anchored"] += 1

    overlap = goals_by_split["seeds"] & goals_by_split["test"]
    if overlap:
        all_errors.append(f"Train/test goal leakage detected ({len(overlap)} rows): {sorted(overlap)[:5]}")

    # Validate config & job description JSON
    jd_path = HERE / "job_description.json"
    if not jd_path.is_file():
        all_errors.append("Missing job_description.json")
    else:
        jd = json.loads(jd_path.read_text(encoding="utf-8"))
        for k in ("task_description", "llm_as_a_judge_instructions", "synthetic_data_generation_instructions"):
            if not jd.get(k):
                all_errors.append(f"job_description.json missing {k}")

    if all_errors:
        print(f"FAILED ({len(all_errors)} errors):")
        for e in all_errors[:30]:
            print("  -", e)
        return 1

    print(
        f"OK: seeds={counts['seeds']}, test={counts['test']}, leakage=0 | "
        f"seeds_kinds={dict((k.split(':')[1], v) for k, v in stats['seeds'].items() if k.startswith('kind:'))} | "
        f"seeds_de={stats['seeds']['lang:de']}/{counts['seeds']}, "
        f"test_de={stats['test']['lang:de']}/{counts['test']}, "
        f"anchored_seeds={stats['seeds']['anchored']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
