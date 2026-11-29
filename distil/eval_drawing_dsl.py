#!/usr/bin/env python3
"""Live streaming & offline evaluator for Bib's 4B Drawing DSL model.

Measures real Apple Silicon Metal streaming latency:
- TTFT (Time to First Token)
- TTFS (Time to First Stroke: first completed shape object inside `"parts":[...]`)
- Time to First Part (first completed part object inside `"parts":[...]`)
- Total completion latency & tokens/sec

And deterministic quality on `distil/data/drawing/test.jsonl` (n=24):
- Valid JSON %
- Schema-valid Multi-Part DSL % (2..8 parts, valid shapes/colors/640x380 bounds)
- Anchor Referential Integrity % (all non-null `anchor_id`s exist in input `elements`)
- Kind Match % (exact match against held-out ground-truth diagram kind)
- Mean parts & shapes per diagram
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

ALLOWED_KINDS = {"diagram", "chart", "flow", "schema", "callout", "annotate"}
ALLOWED_SHAPES = {"box", "arrow", "bar", "circle", "step", "callout", "line"}
ALLOWED_COLORS = {"ocean", "amber", "emerald", "crimson", "violet", "slate"}


class StreamingStrokeDetector:
    """Tracks the exact wall-clock time when the first shape & first part close inside `"parts":[...]`."""

    def __init__(self) -> None:
        self.buf = ""
        self._parts_started = False
        self._scan_pos = 0
        self._in_str = False
        self._escape = False
        self._depth = 0
        self._shapes_depth = 0
        self._in_shapes_array = False
        self.first_shape_ts: float | None = None
        self.first_part_ts: float | None = None

    def feed(self, chunk: str, now: float) -> None:
        self.buf += chunk
        if not self._parts_started:
            idx = self.buf.find('"parts"')
            if idx == -1:
                return
            arr = self.buf.find("[", idx)
            if arr == -1:
                return
            self._parts_started = True
            self._scan_pos = arr + 1

        n = len(self.buf)
        i = self._scan_pos
        while i < n:
            ch = self.buf[i]
            if self._in_str:
                if self._escape:
                    self._escape = False
                elif ch == "\\":
                    self._escape = True
                elif ch == '"':
                    self._in_str = False
            else:
                if ch == '"':
                    self._in_str = True
                elif ch == "{":
                    self._depth += 1
                elif ch == "}":
                    if self._depth == 2 and self.first_shape_ts is None:
                        # Inside a part (depth 1), any nested object (depth 2) is a shape inside `"shapes": [...]`
                        self.first_shape_ts = now
                    elif self._depth == 1 and self.first_part_ts is None:
                        self.first_part_ts = now
                    self._depth = max(0, self._depth - 1)
                elif ch == "]" and self._depth == 0:
                    i += 1
                    break
            i += 1
        self._scan_pos = i


def validate_dsl(dsl: Any, user_obj: dict[str, Any]) -> dict[str, Any]:
    """Validate a parsed Drawing DSL object against Bib's exact contract."""
    errors: list[str] = []
    if not isinstance(dsl, dict):
        return {"valid": False, "anchor_ok": False, "parts": 0, "shapes": 0, "kind": None, "errors": ["not dict"]}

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
        errors.append(f"bad kind {kind!r}")
    if not isinstance(dsl.get("title"), str) or not dsl["title"].strip():
        errors.append("missing title")
    if not isinstance(dsl.get("summary"), str) or not dsl["summary"].strip():
        errors.append("missing summary")

    canvas = dsl.get("canvas")
    if not isinstance(canvas, dict):
        errors.append("missing canvas")
        cw, ch = 640, 380
    else:
        cw = canvas.get("w", 0)
        ch = canvas.get("h", 0)
        if not (isinstance(cw, (int, float)) and isinstance(ch, (int, float)) and 320 <= cw <= 960 and 200 <= ch <= 640):
            errors.append(f"canvas bounds {canvas}")

    parts = dsl.get("parts")
    if not isinstance(parts, list) or not (2 <= len(parts) <= 8):
        errors.append("parts count out of 2..8")
        parts = []

    seen_pids: set[str] = set()
    anchor_ok = True
    anchored_count = 0
    shape_count = 0
    for idx, part in enumerate(parts):
        if not isinstance(part, dict):
            errors.append(f"part[{idx}] not dict")
            continue
        pid = part.get("id")
        if not isinstance(pid, str) or not pid or pid in seen_pids:
            errors.append(f"bad part id {pid!r}")
        else:
            seen_pids.add(pid)
        if not isinstance(part.get("label"), str) or not part["label"].strip():
            errors.append(f"part {pid} missing label")
        if not isinstance(part.get("narration"), str) or not part["narration"].strip():
            errors.append(f"part {pid} missing narration")
        aid = part.get("anchor_id")
        if aid is not None:
            anchored_count += 1
            if not isinstance(aid, int) or aid not in element_ids:
                anchor_ok = False
                errors.append(f"bad anchor_id {aid}")
        shapes = part.get("shapes")
        if not isinstance(shapes, list) or not (1 <= len(shapes) <= 4):
            errors.append(f"part {pid} shapes count")
            continue
        for shape in shapes:
            shape_count += 1
            if not isinstance(shape, dict):
                errors.append("shape not dict")
                continue
            st = shape.get("type")
            sc = shape.get("color")
            if st not in ALLOWED_SHAPES:
                errors.append(f"bad shape type {st!r}")
            if sc not in ALLOWED_COLORS:
                errors.append(f"bad shape color {sc!r}")

    return {
        "valid": len(errors) == 0,
        "anchor_ok": anchor_ok,
        "anchored_count": anchored_count,
        "parts": len(parts),
        "shapes": shape_count,
        "kind": kind,
        "errors": errors,
    }


def stream_completion(
    endpoint: str,
    model: str,
    system_prompt: str,
    user_content: str,
    max_tokens: int = 768,
    use_json_object: bool = True,
) -> dict[str, Any]:
    url = endpoint.rstrip("/") + "/chat/completions"
    payload: dict[str, Any] = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_content},
        ],
        "temperature": 0.0,
        "max_tokens": max_tokens,
        "stream": True,
        "chat_template_kwargs": {"enable_thinking": False},
    }
    if use_json_object:
        payload["response_format"] = {"type": "json_object"}

    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    detector = StreamingStrokeDetector()
    t0 = time.perf_counter()
    first_tok_ts: float | None = None
    chunks: list[str] = []

    if not url.startswith(("http://", "https://")):
        raise ValueError(f"Unsupported endpoint URL: {url!r}")
    with urllib.request.urlopen(req, timeout=120) as resp:  # nosec B310 # nosemgrep: python.lang.security.audit.dynamic-urllib-use-detected.dynamic-urllib-use-detected
        for raw_line in resp:
            line = raw_line.decode("utf-8", errors="replace").strip()
            if not line.startswith("data:"):
                continue
            data_str = line[5:].strip()
            if data_str == "[DONE]":
                break
            try:
                evt = json.loads(data_str)
            except json.JSONDecodeError:
                continue
            choices = evt.get("choices") or []
            if not choices:
                continue
            delta = (choices[0].get("delta") or {}).get("content")
            if not delta:
                continue
            now = time.perf_counter()
            if first_tok_ts is None:
                first_tok_ts = now
            chunks.append(delta)
            detector.feed(delta, now)

    t_end = time.perf_counter()
    full_text = "".join(chunks).strip()
    return {
        "text": full_text,
        "ttft_ms": round((first_tok_ts - t0) * 1000, 1) if first_tok_ts else None,
        "ttfs_ms": round((detector.first_shape_ts - t0) * 1000, 1) if detector.first_shape_ts else None,
        "first_part_ms": round((detector.first_part_ts - t0) * 1000, 1) if detector.first_part_ts else None,
        "total_ms": round((t_end - t0) * 1000, 1),
        "chars": len(full_text),
    }


def pct(vals: list[float], p: float) -> float | None:
    if not vals:
        return None
    s = sorted(vals)
    idx = min(len(s) - 1, max(0, int(round((p / 100.0) * (len(s) - 1)))))
    return round(s[idx], 1)


def score_predictions(rows: list[dict[str, Any]], label: str, preds: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(rows)
    valid_json = 0
    valid_dsl = 0
    anchor_ok = 0
    kind_match = 0
    parts_counts: list[int] = []
    shapes_counts: list[int] = []
    ttfts: list[float] = []
    ttfss: list[float] = []
    first_parts: list[float] = []
    totals: list[float] = []
    details: list[dict[str, Any]] = []

    for idx, (row, pred) in enumerate(zip(rows, preds)):
        user_obj = json.loads(row["messages"][0]["content"])
        gold_dsl = json.loads(row["messages"][1]["content"])
        raw = pred.get("text", "").strip()
        if raw.startswith("```"):
            raw = raw.strip("`").lstrip("json").strip()
        try:
            parsed = json.loads(raw)
            is_json = True
            valid_json += 1
        except Exception:
            parsed = None
            is_json = False

        res = validate_dsl(parsed, user_obj) if is_json else {
            "valid": False, "anchor_ok": False, "parts": 0, "shapes": 0, "kind": None, "errors": ["invalid json"]
        }
        if res["valid"]:
            valid_dsl += 1
        if is_json and res["anchor_ok"]:
            anchor_ok += 1
        if res["kind"] == gold_dsl.get("kind"):
            kind_match += 1
        if res["parts"]:
            parts_counts.append(res["parts"])
        if res["shapes"]:
            shapes_counts.append(res["shapes"])

        if pred.get("ttft_ms") is not None:
            ttfts.append(pred["ttft_ms"])
        if pred.get("ttfs_ms") is not None:
            ttfss.append(pred["ttfs_ms"])
        if pred.get("first_part_ms") is not None:
            first_parts.append(pred["first_part_ms"])
        if pred.get("total_ms") is not None:
            totals.append(pred["total_ms"])

        details.append({
            "idx": idx,
            "goal": user_obj.get("user_goal", ""),
            "gold_kind": gold_dsl.get("kind"),
            "pred_kind": res["kind"],
            "valid_json": is_json,
            "valid_dsl": res["valid"],
            "anchor_ok": res["anchor_ok"],
            "parts": res["parts"],
            "shapes": res["shapes"],
            "ttft_ms": pred.get("ttft_ms"),
            "ttfs_ms": pred.get("ttfs_ms"),
            "first_part_ms": pred.get("first_part_ms"),
            "total_ms": pred.get("total_ms"),
            "errors": res["errors"][:5],
        })

    summary = {
        "label": label,
        "n": n,
        "valid_json_pct": round(100.0 * valid_json / n, 1),
        "valid_dsl_pct": round(100.0 * valid_dsl / n, 1),
        "anchor_integrity_pct": round(100.0 * anchor_ok / n, 1),
        "kind_match_pct": round(100.0 * kind_match / n, 1),
        "mean_parts": round(statistics.mean(parts_counts), 2) if parts_counts else 0.0,
        "mean_shapes": round(statistics.mean(shapes_counts), 2) if shapes_counts else 0.0,
        "ttft_p50_ms": pct(ttfts, 50),
        "ttfs_p50_ms": pct(ttfss, 50),
        "ttfs_p95_ms": pct(ttfss, 95),
        "first_part_p50_ms": pct(first_parts, 50),
        "total_p50_ms": pct(totals, 50),
        "total_p95_ms": pct(totals, 95),
        "streaming_speedup_x": round(pct(totals, 50) / pct(ttfss, 50), 2) if (totals and ttfss and pct(ttfss, 50)) else None,
        "details": details,
    }
    return summary


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--test-file", required=True)
    ap.add_argument("--job-description", required=True)
    ap.add_argument("--label", required=True)
    ap.add_argument("--endpoint", help="OpenAI-compatible /v1 endpoint for live streaming eval")
    ap.add_argument("--model", default="Qwen3.5-4B-Q4_K_M")
    ap.add_argument("--predictions", help="Offline Distil predictions JSONL (text-only quality eval)")
    ap.add_argument("--no-json-object", action="store_true")
    ap.add_argument("--json-out", required=True)
    args = ap.parse_args()

    rows = [json.loads(line) for line in Path(args.test_file).read_text(encoding="utf-8").splitlines() if line.strip()]
    jd = json.loads(Path(args.job_description).read_text(encoding="utf-8"))
    system_prompt = jd["task_description"]

    preds: list[dict[str, Any]] = []
    if args.predictions:
        pred_rows = [json.loads(line) for line in Path(args.predictions).read_text(encoding="utf-8").splitlines() if line.strip()]
        for pr in pred_rows:
            if isinstance(pr, dict):
                txt = pr.get("prediction") or pr.get("output") or pr.get("response") or ""
                if isinstance(txt, dict):
                    txt = txt.get("content") if "content" in txt else json.dumps(txt)
                if not txt and isinstance(pr.get("messages"), list):
                    txt = pr["messages"][-1].get("content", "")
            else:
                txt = str(pr)
            preds.append({"text": txt if isinstance(txt, str) else json.dumps(txt)})
    else:
        if not args.endpoint:
            raise SystemExit("Provide --endpoint or --predictions")
        # Warm up Metal KV cache with 1 short dummy call
        try:
            stream_completion(args.endpoint, args.model, system_prompt, rows[0]["messages"][0]["content"], max_tokens=64, use_json_object=not args.no_json_object)
        except Exception:
            pass
        for i, row in enumerate(rows, 1):
            res = stream_completion(
                args.endpoint,
                args.model,
                system_prompt,
                row["messages"][0]["content"],
                max_tokens=768,
                use_json_object=not args.no_json_object,
            )
            preds.append(res)
            if i % 6 == 0 or i == len(rows):
                print(
                    f"  [{args.label}] {i}/{len(rows)} done "
                    f"(last TTFS={res['ttfs_ms']}ms, total={res['total_ms']}ms)",
                    flush=True,
                )

    summary = score_predictions(rows, args.label, preds)
    Path(args.json_out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.json_out).write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(
        f"\n=== Drawing DSL Eval: {summary['label']} (n={summary['n']}) ===\n"
        f"  Valid JSON:         {summary['valid_json_pct']}%\n"
        f"  Valid Multi-Part:   {summary['valid_dsl_pct']}%\n"
        f"  Anchor Integrity:   {summary['anchor_integrity_pct']}%\n"
        f"  Kind Match:         {summary['kind_match_pct']}%\n"
        f"  Mean parts/shapes:  {summary['mean_parts']} parts / {summary['mean_shapes']} shapes\n"
        f"  TTFS p50 / p95:     {summary['ttfs_p50_ms']} ms / {summary['ttfs_p95_ms']} ms\n"
        f"  Total p50 / p95:    {summary['total_p50_ms']} ms / {summary['total_p95_ms']} ms "
        f"(streaming speedup: {summary['streaming_speedup_x']}x)\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
