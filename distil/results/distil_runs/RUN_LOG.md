# Distil Labs run log

Every id below is a real Distil Labs platform job, created with CLI 0.43.0.
Costs are the CLI `--dry-run` estimates checked before each paid step, plus the balance after.

| Step | Id | Dataset | Notes |
|---|---|---|---|
| Pilot dataset upload (287 seeds + 100 held-out test) | `d5245de8-2c60-4ddf-a938-52f7f7ddf9b3` | - | free |
| Teacher eval, `zai.glm-5.3-low-thinking` | `749b9c9a-b902-4591-9a48-5b29e949f789` | pilot | est. $0.87, same test.jsonl and config as the final dataset |
| Teacher eval, `google.gemini-3.8-flash` (comparison only) | `02c4c7d8-5486-490b-8e95-870fe7524570` | pilot | est. $0.78, proprietary teachers are teacher-eval only on Distil |
| Final dataset upload (991 Gemini-verified seeds + same 100 held-out test) | `d9db01b0-a8b7-430c-b786-d658f295cd1e` | - | free |
| Smoke synthgen, target 128 (attempt 1) | `c396c7f3-83f0-4f2c-8584-404ea085e236` | final | failed after ~1 min with a server error and no logs; retried unchanged |
| Smoke synthgen, target 128 (pilot, bisect) | `a96852a0-46d9-4100-8aca-59d468af1d1f` | pilot | cancelled once the retry on the final dataset was running |
| Smoke synthgen, target 128 (attempt 2) | `a07859fb-103e-46e9-b575-155f0fc59b38` | final | est. $0.54 |
| Full synthgen, target 4096 | `b53bc126-8e3c-4521-8846-4698645f2507` | final | est. $17.12; output is filtered by `distil/clean_synthetic.py` before training |
| Clean training dataset (991 seeds + 3,413 filtered synthetic rows = 4,404) | `7d2e732c-d646-42f8-a42b-71cc20cdd438` | - | free; 738 of 4,151 synthetic rows rejected by `clean_synthetic.py`, 0 goal/window/prompt overlap with test |
| SLM training, `Qwen3.5-2B` (primary, matches the local GGUF) | `390ec30e-68dd-4cb9-93e5-90d1343e3581` | clean | est. $0.90 (3.6M SFT tokens, medium tier) |
| SLM training, `Qwen3-1.7B` (dense fallback) | `f3bff56b-5b6b-4fdc-b21c-512812fa3744` | clean | est. $0.90 |

## Results of the trained students

| SLM | Platform LLM-as-a-judge (base → tuned) | Platform binary (base → tuned) | Harness exact action + target on Distil predictions |
|---|---:|---:|---:|
| `390ec30e-68dd-4cb9-93e5-90d1343e3581` Qwen3.5-2B | 45% → 98% | 31% → 90% | 98% (25/25 traps, 0 false freezes) |
| `f3bff56b-5b6b-4fdc-b21c-512812fa3744` Qwen3-1.7B | 42% → 97% | 34% → 89% | 97% (25/25 traps, 0 false freezes) |

The Qwen3.5-2B adapter (`distil slm download`, rank 64) was converted with `distil/lora_to_gguf.py` to an 87 MB f16 LoRA GGUF and served as `Qwen3.5-2B-Q4_K_M.gguf --lora ...` on an RTX 4060: 98% exact action + target, 25/25 traps, p50 381 ms ([`../rtx4060/eval_trained_lora_grammar.json`](../rtx4060/eval_trained_lora_grammar.json)).
Weights and adapters are not committed.

Balance: $200.00 before the first paid step, $199.26 reported by `distil billing balance` at 2026-11-29 01:33 UTC. The `--dry-run` estimates of all paid steps add up to about $22.
