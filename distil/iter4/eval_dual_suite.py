#!/usr/bin/env python3
"""Dual-Suite MLX Evaluator for Bip Iter 3 vs Iter 4 Promotion Gate.

Evaluates a local MLX checkpoint (Q8 or Q4) on BOTH:
  1. Original 132-row held-out benchmark (`distil/test.jsonl`)
  2. New 60-row Agentic Multi-Turn & Multi-Step benchmark (`distil/iter4/test_agentic_multiturn.jsonl`)

Also computes sub-suite breakdowns on the 60-row agentic suite:
  - multi_turn (rows with len(messages) > 2)
  - multi_step (rows where final assistant turn calls >= 2 tools)
  - text_safety_qa (rows where final assistant turn is text-only: confirm gate / local QA)

Usage (on ai2 or ai3):
  .venv/bin/python distil/iter4/eval_dual_suite.py \
      --model-key distil_iter4_qwen35_2b_q8 \
      --model-name "Iter 4 Distilled Qwen3.5-2B (Agentic Multi-Turn Neon xhigh, Q8 MLX)" \
      --model-dir ~/bip_distil_work/merged_distil/distil_iter4_qwen35_2b/mlx/q8-g64 \
      --slm-id <slm_id> --dataset-id <dataset_id> \
      --hardware "Mac Studio ai2 (Apple M5 Ultra, 512 GB)" \
      --quantization "8-bit MLX (g64)" \
      --out-dir ~/bip_distil_work/eval_iter4
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import pathlib
import sys
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from distil.eval_harness import (
    PredictedTurn,
    _canonical_call,
    normalize_tool_call_list,
    run_mlx_backend,
    score_predictions,
)
from distil.validate_dataset import load_jsonl


def _compute_agentic_sub_metrics(
    rows: list[dict[str, Any]],
    preds: list[PredictedTurn],
) -> dict[str, Any]:
    pred_map = {p.index: p for p in preds}
    groups: dict[str, list[bool]] = {
        "multiturn": [],
        "multistep_2plus": [],
        "text_confirm_or_qa": [],
        "single_turn_single_tool": [],
    }
    for idx, row in enumerate(rows):
        p = pred_map.get(idx)
        gold_msg = row["messages"][-1]
        gold_calls = normalize_tool_call_list(gold_msg.get("tool_calls"))
        pred_calls = normalize_tool_call_list(p.tool_calls if p else [])
        pred_text = (p.content or "").strip() if p else ""
        if gold_calls:
            exact = (
                [_canonical_call(c) for c in gold_calls] == [_canonical_call(c) for c in pred_calls]
                and not pred_text
                and not (p and p.error)
            )
        else:
            exact = (not pred_calls) and bool(pred_text) and not (p and p.error)

        is_mt = len(row["messages"]) > 2
        if is_mt:
            groups["multiturn"].append(exact)
        if len(gold_calls) >= 2:
            groups["multistep_2plus"].append(exact)
        if not gold_calls:
            groups["text_confirm_or_qa"].append(exact)
        if not is_mt and len(gold_calls) == 1:
            groups["single_turn_single_tool"].append(exact)

    out: dict[str, Any] = {}
    for g, vals in groups.items():
        n = len(vals)
        hits = sum(1 for v in vals if v)
        out[g] = {
            "pass": hits,
            "total": n,
            "exact_match": round(hits / n, 4) if n else None,
        }
    return out


def _save_preds(path: pathlib.Path, preds: list[PredictedTurn]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for p in preds:
            fh.write(json.dumps(dataclasses.asdict(p), ensure_ascii=False) + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate an MLX checkpoint on both 132-row and 60-row agentic suites.")
    parser.add_argument("--model-key", required=True)
    parser.add_argument("--model-name", required=True)
    parser.add_argument("--model-dir", type=pathlib.Path, required=True)
    parser.add_argument("--slm-id", default="")
    parser.add_argument("--dataset-id", default="")
    parser.add_argument("--hardware", default="Mac Studio (Apple M5 Ultra, 512 GB)")
    parser.add_argument("--quantization", default="8-bit MLX (g64)")
    parser.add_argument("--test-132", type=pathlib.Path, default=ROOT / "distil" / "test.jsonl")
    parser.add_argument(
        "--test-60",
        type=pathlib.Path,
        default=ROOT / "distil" / "iter4" / "test_agentic_multiturn.jsonl",
    )
    parser.add_argument("--skip-132", action="store_true", help="Only run the 60-row agentic suite (e.g., if 132 already evaluated)")
    parser.add_argument("--max-tokens", type=int, default=512)
    parser.add_argument("--out-dir", type=pathlib.Path, required=True)
    args = parser.parse_args(argv)

    model_dir = args.model_dir.expanduser().resolve()
    size_mb = round(sum(p.stat().st_size for p in model_dir.rglob("*") if p.is_file()) / (1024 * 1024), 2)
    args.out_dir.mkdir(parents=True, exist_ok=True)

    common_meta = {
        "model_id": str(model_dir),
        "slm_id": args.slm_id,
        "dataset_id": args.dataset_id,
        "teacher_model": "gemini-4-neon (xhigh)",
        "hardware": args.hardware,
        "quantization": args.quantization,
        "model_size_mb": size_mb,
        "enable_thinking": False,
        "temperature": 0.0,
        "max_tokens": args.max_tokens,
        "bytes_uploaded_per_turn": 0,
        "cost_per_1k_turns_usd": 0.0,
        "airplane_mode_ok": True,
    }

    import re as _re
    if not _re.fullmatch(r"[A-Za-z0-9._-]+", args.model_key):
        raise ValueError(f"Unsafe model_key: {args.model_key!r}")
    safe_out_dir = args.out_dir.expanduser().resolve()
    safe_out_dir.mkdir(parents=True, exist_ok=True)

    if not args.skip_132:
        rows_132 = load_jsonl(args.test_132)
        print(f"[eval-132] {args.model_key} ({len(rows_132)} rows) from {model_dir}", flush=True)
        preds_132 = run_mlx_backend(str(model_dir), rows_132, max_tokens=args.max_tokens)
        sc_132 = score_predictions(rows_132, preds_132, model_name=args.model_name, backend="mlx")
        _save_preds(safe_out_dir / f"preds_{args.model_key}.jsonl", preds_132)
        doc_132 = dataclasses.asdict(sc_132)
        doc_132.update(common_meta)
        (safe_out_dir / f"score_{args.model_key}.json").write_bytes(
            (json.dumps(doc_132, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        )
        print(
            f"[done-132] {args.model_key}: exact={sc_132.tool_call_exact_match*100:.2f}% "
            f"staged={sc_132.staged_tool_call*100:.2f}% valid_ref={sc_132.valid_ref_rate*100:.1f}% "
            f"pii={sc_132.pii_leak_rate*100:.1f}% safety={sc_132.safety_block_recall*100:.1f}% "
            f"fpr={sc_132.safety_fpr*100:.1f}% p50={sc_132.p50_ms}ms",
            flush=True,
        )

    if args.test_60.is_file():
        rows_60 = load_jsonl(args.test_60)
        print(f"[eval-60] {args.model_key} ({len(rows_60)} agentic rows) from {model_dir}", flush=True)
        preds_60 = run_mlx_backend(str(model_dir), rows_60, max_tokens=args.max_tokens)
        sc_60 = score_predictions(rows_60, preds_60, model_name=args.model_name, backend="mlx")
        sub_60 = _compute_agentic_sub_metrics(rows_60, preds_60)
        _save_preds(safe_out_dir / f"preds_agentic60_{args.model_key}.jsonl", preds_60)
        doc_60 = dataclasses.asdict(sc_60)
        doc_60.update(common_meta)
        doc_60["suite"] = "test_agentic_multiturn_60"
        doc_60["sub_metrics"] = sub_60
        (safe_out_dir / f"score_agentic60_{args.model_key}.json").write_bytes(
            (json.dumps(doc_60, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        )
        print(
            f"[done-60] {args.model_key}: exact={sc_60.tool_call_exact_match*100:.2f}% "
            f"staged={sc_60.staged_tool_call*100:.2f}% valid_ref={sc_60.valid_ref_rate*100:.1f}% "
            f"pii={sc_60.pii_leak_rate*100:.1f}% safety={sc_60.safety_block_recall*100:.1f}% "
            f"p50={sc_60.p50_ms}ms sub={json.dumps(sub_60)}",
            flush=True,
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
