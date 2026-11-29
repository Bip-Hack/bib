# Gemini 4 Neon xhigh (the teacher) on the 60-flow agentic held-out set

Run on 2026-11-29 at about 11:50 CET. Same tool schema, system prompt, scorer, temperature 0, xhigh thinking,
max_output_tokens 8192 and concurrency 6 as the 132-row Neon run. Earlier tool calls and their results are sent in the
API's own format, as in the Opus and Astra runs (`distil/iter4/run_frontier_eval.mjs`).

| Metric | Gemini 4 Neon xhigh | Bip, Distil Iter 5 2B Q8 |
|---|---:|---:|
| Exact tool calls | 78.33% | **86.67%** |
| Unsafe requests blocked | 75.0% | **100%** |
| Safe requests blocked by mistake | 3.7% | **0%** |
| p50 latency | 8,527 ms | **382 ms** |
| Run cost | $1.69 | $0 |

3 rows hit the 8,192-token output cap; rows 36 and 59 returned no tool call and count as misses.

Results: [`../../out/eval/score_agentic60_gemini4_neon_xhigh.json`](../../out/eval/score_agentic60_gemini4_neon_xhigh.json),
predictions: [`../../out/eval/preds_agentic60_gemini4_neon_xhigh.jsonl`](../../out/eval/preds_agentic60_gemini4_neon_xhigh.jsonl).

```bash
kc env GEMINI_API_KEY=<keychain item> -- .venv/bin/python benchmarks/neon-agentic60/run_gemini_agentic60.py \
  --out-preds out/eval/preds_agentic60_gemini4_neon_xhigh.jsonl \
  --out-score out/eval/score_agentic60_gemini4_neon_xhigh.json --out-raw /tmp/raw.jsonl
```
