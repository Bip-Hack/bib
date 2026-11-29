# Distillation provenance

Run records copied from the working `runs/` folder (untracked) so the training history can be checked without it.
Data card: [`../README.md`](../README.md). Weights: https://github.com/B0yko/bip/releases/tag/models-iter5.

| File | What it shows |
|---|---|
| `distil_budget.json` | Distil Labs account balance and spend at the start (USD 200, 0 spent) |
| `distil_status.json` | Iter 0 and iter 1 job ids, dataset ids, statuses, dry-run cost estimates, teacher-eval scores |
| `distil_iter0.log` | Iter 0 run: seed upload, teacher evaluation, smoke-128 synthetic generation and SLM job |
| `distil_iter1.log` | Iter 1 run: shared 1,500-row GLM-5.3 synthetic set, Qwen3.5-2B and Qwen3-1.7B SLM jobs |
| `distil_ai2_verify.log` | Dry run on Mac Studio ai2: LoRA merge and MLX q4/q8 conversion checks |
| `distil_metrics_i1_1_7b.json` | Platform metrics of the iter 1 Qwen3-1.7B job |
| `iter2_neon_status.json` | Iter 2 Gemini 4 Neon generation: accepted and rejected rows, rejection reasons, buckets, tools, languages, leakage, tokens, dataset id |
| `iter2_neon_gen.log` | Iter 2 generator log |
| `iter2_diagnostic_ai2.json`, `iter2_diagnostic_ai2.md` | Local diagnostic preview of the iter 2 data on ai2 (marked diagnostic only by its author) |
| `iter3_neon_status.json` | Iter 3 hard-negative patch: buckets, rejections, coverage before and after, leakage |
| `iter3_neon_gen.log` | Iter 3 generator log |
| `iter4_progress.md` | Iter 4 and 5 overnight log: jobs, evals, frontier baselines, promotion decisions |
| `adapters/<run>/` | Per trained adapter: platform `README.md`, training `config.yaml`, `model_client.py`, and `model-adapter/` `adapter_config.json`, `README.md`, licenses |

Adapters included (LoRA r=64, alpha=64 per `adapter_config.json`):

| Run | Base model |
|---|---|
| `distil_iter2_qwen35_2b` | Qwen/Qwen3.5-2B |
| `distil_iter2_qwen3_1_7b` | Qwen/Qwen3-1.7B |
| `distil_iter3_qwen35_2b` | Qwen/Qwen3.5-2B |
| `distil_iter3_qwen35_4b` | Qwen/Qwen3.5-4B |
| `distil_iter3_qwen3_1_7b` | Qwen/Qwen3-1.7B |

Not included: adapter weights (`adapter_model.safetensors`), `model.tar`, tokenizer files and chat templates. The iter 4
and 5 runs have no folder under `runs/distil_artifacts/`; their job ids are in `iter4_progress.md`.
Generation logs for iter 4 and 5 are summarized in `../iter4/iter4_gen_status.json` and `../iter4/iter5_gen_status.json`.
