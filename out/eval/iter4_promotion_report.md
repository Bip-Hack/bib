# Bip Iter 4 — 09:00 CET Promotion Verdict & Frontier Comparison

Generated: `2026-11-29 03:33 UTC`

## 1. Combined 132-Row Held-Out + 60-Row Agentic Multi-Turn/Multi-Step Scoreboard

| Model | 132-Row Exact | 132-Row Staged | 132 Safety / PII / Ref | 60-Row Agentic Exact | 60-Row Staged | Multi-Turn (60) | Multi-Step 2+ (60) | p50 Latency | Size | Cost / 1k | Offline |
|---|---:|---:|:---:|---:|---:|---:|---:|---:|---:|---:|:---:|
| Iter 3 Qwen3.5-2B Q8 [Protected Hero] | 85.61% | 94.44% | 100% / 0% / 100% | 63.33% | 83.15% | 46.2% (12/26) | 64.7% (22/34) | 259.5 ms | 1.88 GB | $0.000 | YES |
| Iter 3 Qwen3.5-4B Q8 | 82.58% | 93.46% | 100% / 0% / 100% | 71.67% | 87.71% | 53.8% (14/26) | 70.6% (24/34) | 509.8 ms | 4.18 GB | $0.000 | YES |
| Iter 3 Qwen3.5-4B Q4 | 83.33% | 93.50% | 100% / 0% / 100% | 71.67% | 86.56% | 50.0% (13/26) | 73.5% (25/34) | 411.2 ms | 2.22 GB | $0.000 | YES |
| Iter 4 Qwen3.5-2B Q8 (Agentic) | 81.06% | 92.77% | 100% / 0% / 100% | 85.00% | 97.31% | 84.6% (22/26) | 88.2% (30/34) | 257.5 ms | 1.88 GB | $0.000 | YES |
| Iter 4 Qwen3.5-4B Q8 (Agentic, 4 ep) | 82.58% | 95.04% | 100% / 0% / 100% | 86.67% | 96.22% | 92.3% (24/26) | 91.2% (31/34) | 509.1 ms | 4.18 GB | $0.000 | YES |
| Iter 4 Qwen3.5-4B Q4 (Agentic, 4 ep) | 82.58% | 92.80% | 100% / 0% / 100% | 90.00% | 98.09% | 88.5% (23/26) | 94.1% (32/34) | 407.0 ms | 2.22 GB | $0.000 | YES |
| Iter 5 Qwen3.5-2B Q8 (Agentic + Surgical) | 85.61% | 95.20% | 100% / 0% / 100% | 86.67% | 96.15% | 88.5% (23/26) | 91.2% (31/34) | 259.4 ms | 1.88 GB | $0.000 | YES |
| Iter 5 Qwen3.5-2B Q4 (Agentic + Surgical) | 86.36% | 95.58% | 100% / 0% / 100% | 83.33% | 95.63% | 84.6% (22/26) | 88.2% (30/34) | 211.0 ms | 1.01 GB | $0.000 | YES |
| Iter 5 Qwen3.5-4B Q8 (Agentic + Surgical) | 86.36% | 95.33% | 100% / 0% / 100% | 88.33% | 97.88% | 92.3% (24/26) | 91.2% (31/34) | 516.5 ms | 4.18 GB | $0.000 | YES |
| Iter 5 Qwen3.5-4B Q4 (Agentic + Surgical) | 84.85% | 94.53% | 100% / 0% / 100% | 88.33% | 97.47% | 88.5% (23/26) | 88.2% (30/34) | 407.9 ms | 2.22 GB | $0.000 | YES |
| Cloud Claude Opus 5.5 (low, eval-only) | 84.09% | 93.12% | 100% / 0% / 100% | 60.00% | 81.11% | 69.2% (18/26) | 47.1% (16/34) | 1954.8 ms | Cloud | $9.84 | NO |
| Cloud GPT-6 Astra (low, eval-only) | 82.58% | 92.88% | 100% / 0% / 100% | 61.67% | 79.64% | 73.1% (19/26) | 41.2% (14/34) | 2221.0 ms | Cloud | $10.57 | NO |
| Cloud Gemini 4 Hydrogen (low) | 85.61% | 94.85% | 100% / 0% / 100% | — | — | — | — | 1902.1 ms | Cloud | $0.78 | NO |
| Cloud Gemini 4 Neon (xhigh Teacher) | 86.36% | 93.88% | 92% / 0% / 100% | — | — | — | — | 6008.3 ms | Cloud | $27.15 | NO |
| Base Qwen3.5-2B Q4 (Untrained) | 13.64% | 47.81% | 0% / 23% / 100% | — | — | — | — | 249.5 ms | — | $0.000 | YES |

## 2. Iter 4 Dataset & Training Receipt

- **Single Teacher:** `gemini-4-neon` (`thinking_level=xhigh`, `max_output_tokens=16384`)
- **New Verified Agentic Rows:** `1650` -> Holdout `test_agentic_multiturn.jsonl`: `60` rows | New train rows: `1285` + Iter 3 (`2804`) = **`4089` rows** (`train_iter4_agentic.jsonl`).
- **Validation & Leakage Gate:** `train_errors=0`, `holdout_errors=0`, `leakage_vs_test=0`, `leakage_vs_holdout=0`, `max_jaccard_vs_test=0.5455`, `max_jaccard_vs_holdout=0.5455`.
- **Distil Cloud Jobs:** `{"launched_at": "2026-11-28T23:57:30Z", "dataset_id": "9e1c5101-4775-4a0d-94b6-10ba4b2ad4e4", "train_rows": 4089, "holdout_agentic_rows": 60, "slm_iter4_qwen35_2b": {"id": "c67b179f-3156-485d-90bd-1d4aea718385", "epochs": 4, "bs": 4, "ga": 4, "lr": 0.00016, "est_usd": 0.786727}, "slm_iter4_qwen35_4b": {"id": "23068d5e-7fdd-408a-b27e-cc64a36be861", "epochs": 4, "bs": 2, "ga": 8, "lr": 0.00014, "est_usd": 0.786727}, "iter5_dataset_id": "72e93efd-a720-456f-a329-99e079e60e6b", "iter5_train_rows": 4569, "slm_iter5_qwen35_2b": {"id": "57122aa8-1604-4617-b0bb-dbefa62c1fd9", "launched_at": "2026-11-29T01:10:32Z", "epochs": 4, "bs": 4, "ga": 4, "lr": 0.00018, "est_usd": 0.863036}, "slm_iter5_qwen35_4b": {"id": "3d9a675e-3125-43b9-913c-b2c963eb9d81", "launched_at": "2026-11-29T01:45:47Z", "epochs": 4, "bs": 2, "ga": 8, "lr": 0.00016, "est_usd": 0.863036}}`

## 3. 09:00 CET Promotion Verdict (Protected Hero Untouched)

- **Protected Hero on `mbp`:** `mbp:~/Projects/bip/models/distil_iter3_qwen35_2b/` (`8ac27833`, untouched).
- **Iter 4 Qwen3.5-2B Q8** (`distil_iter4_qwen35_2b_q8`): `HOLD (KEEP ITER 3 HERO)` — 132-row -4.55 pp (81.06%), 60-row agentic +21.67 pp (85.00%), combined 192-row +3.64 pp (82.29%), p50=257.5ms, safety_gate=PASS, speed_gate=PASS; p50=`257.5 ms`, size=`1.88 GB`.
- **Iter 4 Qwen3.5-4B Q8** (`distil_iter4_qwen35_4b_q8`): `HOLD (KEEP ITER 3 HERO)` — 132-row -3.03 pp (82.58%), 60-row agentic +23.34 pp (86.67%), combined 192-row +5.21 pp (83.86%), p50=509.1ms, safety_gate=PASS, speed_gate=FAIL (>320ms); p50=`509.1 ms`, size=`4.18 GB`.
- **Iter 4 Qwen3.5-4B Q4** (`distil_iter4_qwen35_4b_q4`): `HOLD (KEEP ITER 3 HERO)` — 132-row -3.03 pp (82.58%), 60-row agentic +26.67 pp (90.00%), combined 192-row +6.25 pp (84.90%), p50=407.0ms, safety_gate=PASS, speed_gate=FAIL (>320ms); p50=`407.0 ms`, size=`2.22 GB`.
- **Iter 5 Qwen3.5-2B Q8** (`distil_iter5_qwen35_2b_q8`): `PROMOTE CANDIDATE` — 132-row +0.00 pp (85.61%), 60-row agentic +23.34 pp (86.67%), combined 192-row +7.29 pp (85.94%), p50=259.4ms, safety_gate=PASS, speed_gate=PASS; p50=`259.4 ms`, size=`1.88 GB`.
- **Iter 5 Qwen3.5-2B Q4** (`distil_iter5_qwen35_2b_q4`): `PROMOTE CANDIDATE` — 132-row +0.75 pp (86.36%), 60-row agentic +20.00 pp (83.33%), combined 192-row +6.77 pp (85.41%), p50=211.0ms, safety_gate=PASS, speed_gate=PASS; p50=`211.0 ms`, size=`1.01 GB`.
- **Iter 5 Qwen3.5-4B Q8** (`distil_iter5_qwen35_4b_q8`): `HOLD (KEEP ITER 3 HERO)` — 132-row +0.75 pp (86.36%), 60-row agentic +25.00 pp (88.33%), combined 192-row +8.33 pp (86.98%), p50=516.5ms, safety_gate=PASS, speed_gate=FAIL (>320ms); p50=`516.5 ms`, size=`4.18 GB`.
- **Iter 5 Qwen3.5-4B Q4** (`distil_iter5_qwen35_4b_q4`): `HOLD (KEEP ITER 3 HERO)` — 132-row -0.76 pp (84.85%), 60-row agentic +25.00 pp (88.33%), combined 192-row +7.29 pp (85.94%), p50=407.9ms, safety_gate=PASS, speed_gate=FAIL (>320ms); p50=`407.9 ms`, size=`2.22 GB`.

### Recommended 09:00 CET Decision: **PROMOTE `Iter 5 Qwen3.5-2B Q8`** (with Iter 3 2B Q8 kept as instant fallback)
- Checkpoint saved separately under `models/distil_iter5_qwen35_2b/` (never overwrites `models/distil_iter3_qwen35_2b/`).
