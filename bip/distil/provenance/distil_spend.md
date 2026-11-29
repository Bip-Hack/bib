# Distil Labs spend for the whole project

Read from the Distil Labs CLI by the usage tracker (`scripts/usage_tracker.py`) on 2026-11-29 at 10:22 UTC, after the
last training job. No job ran after that.

| Metric | Value |
|---|---|
| Starting credits | $200.00 |
| Spent | **$7.10** |
| Remaining | $192.90 |
| Training (SLM) jobs | 27: 22 succeeded, 5 failed |
| Datasets uploaded | 9 |
| Student models kept | 10, over 5 iterations (Qwen3-1.7B, Qwen3.5-2B, Qwen3.5-4B) |
| Cost per job | about $0.26 |

The starting balance (USD 200, 0 spent) is in [`distil_budget.json`](distil_budget.json). The shipped model is Iter 5
Qwen3.5-2B; its scores are in [`../../out/eval/`](../../out/eval/).
