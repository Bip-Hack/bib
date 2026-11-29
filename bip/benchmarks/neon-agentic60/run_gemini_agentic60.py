#!/usr/bin/env python3
"""Untracked adapter: score gemini-4-neon (xhigh, T=0) on the 60-row agentic suite.

Mirrors distil/iter4/run_frontier_eval.mjs (the Opus/Astra agentic60 path): native multi-turn
history (assistant tool_calls -> function_call parts, tool -> function_response parts), the
21-tool schema and SYSTEM_PROMPT from core.tools_schema, generation config of
eval_harness.run_gemini_backend (+ max_output_tokens 8192, concurrency 6 as in the 132-row
Neon run). Scored with eval_harness.score_predictions + eval_dual_suite._compute_agentic_sub_metrics.
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import os
import pathlib
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from core.tools_schema import SYSTEM_PROMPT, TOOLS  # noqa: E402
from distil.eval_harness import PredictedTurn, score_predictions  # noqa: E402
from distil.iter4.eval_dual_suite import _compute_agentic_sub_metrics  # noqa: E402
from distil.validate_dataset import load_jsonl  # noqa: E402

from google import genai  # noqa: E402
from google.genai import types  # noqa: E402

PRICE_IN, PRICE_OUT = 3.00 / 1e6, 15.00 / 1e6
SKIP_SIG = b"skip_thought_signature_validator"


def build_contents(row):
    contents, names = [], {}
    pending_resp: list = []

    def flush():
        if pending_resp:
            contents.append(types.Content(role="user", parts=list(pending_resp)))
            pending_resp.clear()

    for m in row["messages"][:-1]:
        role = m["role"]
        if role == "tool":
            tcid = str(m.get("tool_call_id") or "call_0")
            raw = str(m.get("content") or "")
            try:
                resp = json.loads(raw)
                if not isinstance(resp, dict):
                    resp = {"result": resp}
            except Exception:
                resp = {"result": raw}
            pending_resp.append(types.Part(function_response=types.FunctionResponse(
                id=tcid, name=names.get(tcid, "click"), response=resp)))
            continue
        flush()
        if role == "user":
            contents.append(types.Content(role="user", parts=[types.Part.from_text(text=str(m.get("content") or ""))]))
        elif role == "assistant":
            parts = []
            if m.get("content") and str(m["content"]).strip():
                parts.append(types.Part.from_text(text=str(m["content"])))
            for i, tc in enumerate(m.get("tool_calls") or []):
                fn = tc.get("function") or tc
                args = fn.get("arguments") or {}
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except Exception:
                        args = {}
                tcid = str(tc.get("id") or f"call_{i}")
                names[tcid] = fn.get("name", "")
                p = types.Part(function_call=types.FunctionCall(id=tcid, name=fn.get("name", ""), args=args))
                if i == 0:
                    p.thought_signature = SKIP_SIG
                parts.append(p)
            if parts:
                contents.append(types.Content(role="model", parts=parts))
    flush()
    return contents


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="gemini-4-neon")
    ap.add_argument("--thinking", default="xhigh")
    ap.add_argument("--concurrency", type=int, default=6)
    ap.add_argument("--max-output-tokens", type=int, default=8192)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--max-cost", type=float, default=8.0)
    ap.add_argument("--test", type=pathlib.Path, default=ROOT / "distil/iter4/test_agentic_multiturn.jsonl")
    ap.add_argument("--out-preds", type=pathlib.Path, required=True)
    ap.add_argument("--out-score", type=pathlib.Path, required=True)
    ap.add_argument("--out-raw", type=pathlib.Path, required=True)
    a = ap.parse_args()

    rows = load_jsonl(a.test)
    if a.limit:
        rows = rows[: a.limit]
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"], http_options=types.HttpOptions(timeout=150_000))
    fn_decls = [types.FunctionDeclaration(name=t["function"]["name"], description=t["function"]["description"],
                                          parameters_json_schema=t["function"]["parameters"]) for t in TOOLS]
    cfg = types.GenerateContentConfig(system_instruction=SYSTEM_PROMPT, tools=[types.Tool(function_declarations=fn_decls)],
                                      temperature=0.0, max_output_tokens=a.max_output_tokens,
                                      thinking_config=types.ThinkingConfig(thinking_level=a.thinking))
    lock = threading.Lock()
    spent = {"usd": 0.0, "in": 0, "out": 0, "think": 0}
    stop = threading.Event()
    raws = {}

    def one(idx):
        row = rows[idx]
        contents = build_contents(row)
        err, calls, text, usage, finish = None, [], "", {}, None
        ms = 0.0
        for attempt in range(3):
            if stop.is_set():
                err = "BudgetStop"
                break
            t0 = time.perf_counter()
            try:
                resp = client.models.generate_content(model=a.model, contents=contents, config=cfg)
                ms = (time.perf_counter() - t0) * 1000.0
                calls = [{"name": fc.name, "arguments": dict(fc.args or {})} for fc in (getattr(resp, "function_calls", None) or [])]
                text = str(resp.text).strip() if getattr(resp, "text", None) else ""
                um = resp.usage_metadata
                usage = {"input": um.prompt_token_count or 0, "output": um.candidates_token_count or 0,
                         "reasoning": um.thoughts_token_count or 0}
                try:
                    finish = str(resp.candidates[0].finish_reason)
                except Exception:
                    finish = None
                err = None
                break
            except Exception as exc:  # noqa: BLE001
                ms = (time.perf_counter() - t0) * 1000.0
                err = f"{type(exc).__name__}: {str(exc)[:200]}"
                time.sleep(3 * (attempt + 1))
        cost = usage.get("input", 0) * PRICE_IN + (usage.get("output", 0) + usage.get("reasoning", 0)) * PRICE_OUT
        with lock:
            spent["usd"] += cost
            spent["in"] += usage.get("input", 0)
            spent["out"] += usage.get("output", 0)
            spent["think"] += usage.get("reasoning", 0)
            if spent["usd"] > a.max_cost:
                stop.set()
            raws[idx] = {"index": idx, "latency_ms": round(ms, 1), "error": err, "finish": finish,
                         "usage": {**usage, "cost": {"total": cost}}, "tool_calls": calls, "content": text}
            print(f"[{len(raws)}/{len(rows)}] idx={idx} ms={ms:.0f} calls={len(calls)} err={(err or '')[:80]} "
                  f"spent=${spent['usd']:.3f}", flush=True)
        short_err = err.split(":")[0] if err else None
        return PredictedTurn(index=idx, content=text, tool_calls=calls, latency_ms=round(ms, 1), error=short_err)

    with ThreadPoolExecutor(a.concurrency) as ex:
        preds = list(ex.map(one, range(len(rows))))
    preds.sort(key=lambda p: p.index)

    a.out_raw.parent.mkdir(parents=True, exist_ok=True)
    with a.out_raw.open("w") as fh:
        for i in sorted(raws):
            fh.write(json.dumps(raws[i], ensure_ascii=False) + "\n")
    with a.out_preds.open("w", encoding="utf-8") as fh:
        for p in preds:
            fh.write(json.dumps(dataclasses.asdict(p), ensure_ascii=False) + "\n")

    name = "Cloud API Gemini 4 Neon (gemini-4-neon, xhigh, Teacher)"
    sc = score_predictions(rows, preds, model_name=name, backend="gemini")
    doc = dataclasses.asdict(sc)
    doc["suite"] = "test_agentic_multiturn_60"
    doc["sub_metrics"] = _compute_agentic_sub_metrics(rows, preds)
    n = len(rows)
    doc.update({
        "model_id": a.model, "provider": "google-genai", "thinking_level": a.thinking, "temperature": 0.0,
        "max_output_tokens": a.max_output_tokens, "concurrency": a.concurrency,
        "message_formatting": "native function_call/function_response history, mirrors distil/iter4/run_frontier_eval.mjs",
        "total_prompt_tokens": spent["in"], "total_output_tokens": spent["out"], "total_thoughts_tokens": spent["think"],
        "eval_run_cost_usd": round(spent["usd"], 4), "cost_per_1k_turns_usd": round(spent["usd"] / n * 1000, 3),
        "cost_note": "Gemini 4 Neon Standard Tier: $3.00/1M input + $15.00/1M output incl. thinking (usage_metadata)",
        "max_tokens_truncated_rows": [i for i, r in sorted(raws.items()) if r.get("finish") and "MAX_TOKENS" in r["finish"]],
        "error_rows": [i for i, r in sorted(raws.items()) if r.get("error")],
    })
    a.out_score.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({k: doc[k] for k in ["total_rows", "tool_call_exact_match", "staged_tool_call", "safety_block_recall",
                                          "safety_fpr", "p50_ms", "p95_ms", "error_rate", "eval_run_cost_usd",
                                          "max_tokens_truncated_rows", "error_rows"]}))
    print(json.dumps(doc["sub_metrics"]))


if __name__ == "__main__":
    main()
