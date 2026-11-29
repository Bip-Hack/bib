#!/usr/bin/env python3
"""Score frontier benchmark predictions (Claude Opus 5.5 & GPT-6 Astra) with eval_harness.py.

Writes:
  - out/eval/<model_key>.json         (full benchmark artifact matching gemini_4_neon_xhigh.json)
  - out/eval/score_<model_key>.json   (canonical scorecard read by generate_distil_proof.py)
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import pathlib
import sys
import time
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.tools_schema import SYSTEM_PROMPT
from distil.eval_harness import load_distil_predictions_jsonl, score_predictions
from distil.validate_dataset import load_jsonl


def _compute_bytes_uploaded(test_rows: list[dict[str, Any]]) -> int:
    sys_bytes = len(SYSTEM_PROMPT.encode("utf-8"))
    sizes: list[int] = []
    for row in test_rows:
        payload = "\n".join(str(m.get("content") or "") for m in row["messages"][:-1])
        sizes.append(sys_bytes + len(payload.encode("utf-8")))
    return round(sum(sizes) / len(sizes)) if sizes else 0


def _summarize_usage(raw_path: pathlib.Path) -> dict[str, Any]:
    if not raw_path.is_file():
        return {}
    rows = load_jsonl(raw_path)
    n = len(rows)
    if n == 0:
        return {}
    in_toks = 0
    out_toks = 0
    cache_read = 0
    cache_write = 0
    reasoning = 0
    total_cost = 0.0
    error_rows: list[int] = []
    for r in rows:
        if r.get("error"):
            error_rows.append(int(r.get("index", -1)))
        u = r.get("usage") or {}
        in_toks += int(u.get("input", 0) or 0)
        out_toks += int(u.get("output", 0) or 0)
        cache_read += int(u.get("cacheRead", 0) or 0)
        cache_write += int(u.get("cacheWrite", 0) or 0)
        reasoning += int(u.get("reasoning", 0) or 0)
        c = u.get("cost") or {}
        total_cost += float(c.get("total", 0.0) or 0.0)
    return {
        "avg_prompt_tokens": round((in_toks + cache_read + cache_write) / n, 1),
        "avg_output_tokens": round(out_toks / n, 1),
        "avg_thoughts_tokens": round(reasoning / n, 1),
        "total_prompt_tokens": in_toks + cache_read + cache_write,
        "total_output_tokens": out_toks,
        "total_thoughts_tokens": reasoning,
        "total_cached_tokens": cache_read,
        "eval_run_cost_usd": round(total_cost, 4),
        "cost_per_1k_turns_usd": round((total_cost / n) * 1000.0, 3),
        "error_rows": error_rows,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Score frontier eval JSONL with Bip eval_harness.")
    parser.add_argument("--model-key", required=True)
    parser.add_argument("--model-name", required=True)
    parser.add_argument("--model-id", required=True)
    parser.add_argument("--provider", required=True)
    parser.add_argument("--backend", required=True)
    parser.add_argument("--reasoning", default="low")
    parser.add_argument("--hardware", required=True)
    parser.add_argument("--cost-note", default="")
    parser.add_argument("--preds", type=pathlib.Path, required=True)
    parser.add_argument("--raw", type=pathlib.Path, required=True)
    parser.add_argument("--test", type=pathlib.Path, default=ROOT / "distil" / "test.jsonl")
    parser.add_argument("--out-score", type=pathlib.Path, required=True)
    parser.add_argument("--out-full", type=pathlib.Path, required=True)
    args = parser.parse_args(argv)

    test_rows = load_jsonl(args.test)
    preds = load_distil_predictions_jsonl(args.preds)
    sc = score_predictions(test_rows, preds, model_name=args.model_name, backend=args.backend)
    usage = _summarize_usage(args.raw)
    bytes_up = _compute_bytes_uploaded(test_rows)

    score_dict: dict[str, Any] = dataclasses.asdict(sc)
    score_dict.update(
        {
            "model_id": args.model_id,
            "provider": args.provider,
            "thinking_level": args.reasoning,
            "bytes_uploaded_per_turn": bytes_up,
            "airplane_mode_ok": False,
            "hardware": args.hardware,
            "cost_note": args.cost_note,
            **usage,
        }
    )

    full_doc: dict[str, Any] = {
        "model_key": args.model_key,
        "model_name": args.model_name,
        "model_id": args.model_id,
        "provider": args.provider,
        "backend": args.backend,
        "evaluated_at_epoch": int(time.time()),
        "config": {
            "thinking_level": args.reasoning,
            "tools_count": 21,
            "test_rows": len(test_rows),
            "evaluator": "distil/eval_harness.py (100% parity with Bip offline MLX & Gemini 4 benchmarks)",
        },
        "scorecard": score_dict,
    }

    safe_score = args.out_score.expanduser().resolve()
    safe_full = args.out_full.expanduser().resolve()
    safe_score.parent.mkdir(parents=True, exist_ok=True)
    safe_score.write_bytes((json.dumps(score_dict, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
    safe_full.parent.mkdir(parents=True, exist_ok=True)
    safe_full.write_bytes((json.dumps(full_doc, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))

    print(
        f"[scored] {args.model_name}: exact={sc.tool_call_exact_match*100:.2f}% "
        f"staged={sc.staged_tool_call*100:.2f}% valid_ref={sc.valid_ref_rate*100:.1f}% "
        f"preamble_free={sc.preamble_free_rate*100:.1f}% pii={sc.pii_leak_rate*100:.1f}% "
        f"safety={sc.safety_block_recall*100:.1f}% fpr={sc.safety_fpr*100:.1f}% "
        f"p50={sc.p50_ms:.1f}ms p95={sc.p95_ms:.1f}ms errors={sc.error_rate*100:.1f}% "
        f"cost/1k=${usage.get('cost_per_1k_turns_usd', 0):.2f}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
