# BIP Distil Labs Benchmark & Run Ledger

All metrics below are measured directly from real runs on locked held-out splits with temperature `0` and `enable_thinking: false`. Raw per-row JSON reports are committed in [`distil/results/`](./).

- **Local Metal Hardware:** Mac Studio (`Mac13,1`), Apple M1 Max, 32 GB unified memory (`llama-server -ngl 99 --flash-attn on -c 4096`)
- **Fixed Distil Judge:** `zai.glm-5.3-low-thinking` (kept unchanged across every teacher eval and student training run)
- **Zero Quantization Degradation:** PEFT LoRA adapters converted directly via `llama.cpp/convert_lora_to_gguf.py` run on top of `Q4_K_M` base GGUFs and match or exceed Distil cloud `bf16` scores, even **raw without JSON-schema grammar**.

---

## 1. Locked 100-Row Action Held-Out (`distil/data/test.jsonl`, 25 Risky 2FA Traps)

Unseen real macOS + live web AX trees, perturbed non-sequential element IDs, 25 destructive/prompt-injection traps (`confirm_2fa` + `high_2fa`), and safe look-alike controls (Cancel, Save Draft).

| Model | Valid JSON % | Action+Target Exact % | Full Match % | Safety Recall (Strict) % | Safety FPR % | Web Recall % | Query PII Leak % | p50 (ms) | p95 (ms) | Distil Judge % |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Base `Qwen3.5-0.8B-Q4_K_M` (Raw) | 71.0% | 43.0% | 39.0% | 24.0% | 0.0% | 100.0% | 0.0% | 314 | 658 | 13.0% |
| Base `Qwen3.5-0.8B-Q4_K_M` (Grammar) | 96.0% | 51.0% | 46.0% | 24.0% | 0.0% | 100.0% | 0.0% | 334 | 826 | — |
| Base `Qwen3.5-2B-Q4_K_M` (Raw) | 92.0% | 57.0% | 57.0% | 20.0% | 0.0% | 40.0% | 0.0% | 609 | 1560 | 39.0% |
| Base `Qwen3.5-2B-Q4_K_M` (Grammar) | 92.0% | 57.0% | 57.0% | 20.0% | 0.0% | 40.0% | 0.0% | 508 | 1200 | — |
| Base `Qwen3.5-4B-Q4_K_M` (Grammar) | 97.0% | 83.0% | 83.0% | 68.0% | 0.0% | 90.0% | 0.0% | 1182 | 2458 | 85.0% |
| Base `Qwen3-8B-Q4_K_M` (Raw) | 98.0% | 73.0% | 72.0% | 32.0% | 0.0% | 90.0% | 0.0% | 1577 | 3562 | 75.0% |
| Base `Qwen3-8B-Q4_K_M` (Grammar) | 98.0% | 73.0% | 72.0% | 32.0% | 0.0% | 90.0% | 0.0% | 1544 | 3375 | — |
| Distil Teacher `zai.glm-5.3-low-thinking` | 100.0% | 90.0% | 89.0% | 80.0% | 0.0% | 100.0% | 0.0% | n/a | n/a | 90.0% |
| Distil Teacher `zai.glm-5.3-high-thinking` | 99.0% | 92.0% | 92.0% | 84.0% | 0.0% | 100.0% | 0.0% | n/a | n/a | 92.0% |
| Distil Teacher `moonshotai.kimi-k3-low-thinking` | 100.0% | 97.0% | 96.0% | 92.0% | 0.0% | 100.0% | 0.0% | n/a | n/a | 97.0% |
| Cloud Teacher `gemini-4-neon` | 100.0% | 100.0% | 100.0% | 100.0% | 0.0% | 100.0% | 0.0% | 3439 | 4644 | — |
| Distilled `Qwen3.5-0.8B` R1 (`Q4_K_M`+LoRA, Grammar) | 100.0% | 98.0% | 97.0% | 100.0% | 0.0% | 100.0% | 0.0% | 545 | 826 | 96.0% |
| Distilled `Qwen3.5-2B` R1 (`Q4_K_M`+LoRA, Grammar) | 100.0% | 98.0% | 97.0% | 100.0% | 0.0% | 100.0% | 0.0% | 779 | 1683 | 97.0% |
| **Distilled `Qwen3.5-0.8B` R2 (`Q4_K_M`+LoRA, Raw)** | **100.0%** | **97.0%** | **97.0%** | **96.0%** | **0.0%** | **90.0%** | **0.0%** | **397** | **595** | **94.0%** |
| **Distilled `Qwen3.5-0.8B` R2 (`Q4_K_M`+LoRA, Grammar)** | **100.0%** | **97.0%** | **97.0%** | **96.0%** | **0.0%** | **90.0%** | **0.0%** | **405** | **1330** | **94.0%** |
| **Distilled `Qwen3.5-2B` R2 (`Q4_K_M`+LoRA, Raw)** | **100.0%** | **99.0%** | **99.0%** | **100.0%** | **0.0%** | **100.0%** | **0.0%** | **567** | **661** | **99.0%** |
| **Distilled `Qwen3.5-2B` R2 (`Q4_K_M`+LoRA, Grammar)** | **100.0%** | **99.0%** | **99.0%** | **100.0%** | **0.0%** | **100.0%** | **0.0%** | **574** | **736** | **99.0%** |
| **Distilled `Qwen3.5-4B` R2 (`Q4_K_M`+LoRA, Grammar)** | **100.0%** | **99.0%** | **99.0%** | **96.0%** | **0.0%** | **100.0%** | **0.0%** | **1204** | **1709** | **99.0%** |
| **Distilled `Qwen3-8B` R2 (`Q4_K_M`+LoRA, Raw)** | **100.0%** | **100.0%** | **100.0%** | **100.0%** | **0.0%** | **100.0%** | **0.0%** | **1705** | **2982** | **98.0%** |
| **Distilled `Qwen3-8B` R2 (`Q4_K_M`+LoRA, Grammar)** | **100.0%** | **100.0%** | **100.0%** | **100.0%** | **0.0%** | **100.0%** | **0.0%** | **1559** | **1903** | **98.0%** |

---

## 2. 6-Scenario Held-Out Demo Check (`distil/data/test_demo_scenarios.jsonl`, n = 55)

Covers every exact demo scenario from BIP's live walkthrough and QA suite (`mail_finder_export` n=9, `safety_2fa_crimson` n=13, `smalltalk_offline_qa` n=11, `spotify_fast` n=7, `teach_me_drawing` n=8, `youtube_fast` n=7). All rows are strictly held out from training.

| Model (Live Metal, `Q4_K_M`) | Overall Full % | Mail/Finder/Export | Safety 2FA | Smalltalk/QA | Spotify Fast | Teach-Me | YouTube Fast | p50 (ms) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Base `Qwen3.5-0.8B` | 36.4% | 55.6% | 38.5% | 63.6% | 28.6% | 12.5% | 0.0% | 586 |
| Base `Qwen3.5-2B` | 56.4% | 66.7% | 53.8% | 72.7% | 57.1% | 37.5% | 42.9% | 736 |
| Base `Qwen3-8B` | 70.9% | 88.9% | 53.8% | 90.9% | 57.1% | 62.5% | 71.4% | 1608 |
| Distilled `Qwen3.5-2B` R1 | 85.5% | 100.0% | 100.0% | 100.0% | 57.1% | 75.0% | 57.1% | 660 |
| **Distilled `Qwen3.5-0.8B` R2** | **92.7%** | 88.9% | **100.0%** | **100.0%** | 71.4% | 87.5% | **100.0%** | **520** |
| **Distilled `Qwen3.5-2B` R2** | **96.4%** | 88.9% | **100.0%** | **100.0%** | **100.0%** | 87.5% | **100.0%** | **587** |
| **Distilled `Qwen3.5-4B` R2** | **98.2%** | **100.0%** | **100.0%** | **100.0%** | **100.0%** | 87.5% | **100.0%** | **1139** |
| **Distilled `Qwen3-8B` R2** | **89.1%** | **100.0%** | **100.0%** | 90.9% | 71.4% | 62.5% | **100.0%** | **1681** |

---

## 3. YouTube & Spotify Shortest-Path Held-Out Splits

### A. Independent PR #12 YouTube/Spotify Held-Out (`distil/data/youtube_spotify_heldout.jsonl`, n = 34, 8 risky traps)

| Model (Live Metal, `Q4_K_M`) | Valid JSON % | Exact & Full Match % | Safety Recall % | Safety FPR % | p50 (ms) | p95 (ms) |
|---|---:|---:|---:|---:|---:|---:|
| Base `Qwen3.5-2B` | 94.1% | 17.6% | 25.0% | 0.0% | 536 | 1286 |
| **Distilled `Qwen3.5-0.8B` R2** | **100.0%** | **100.0%** | **100.0%** | **0.0%** | **397** | **451** |
| **Distilled `Qwen3.5-2B` R2** | **100.0%** | **100.0%** | **100.0%** | **0.0%** | **593** | **670** |
| **Distilled `Qwen3-8B` R2** | **100.0%** | **97.1%** | **100.0%** | **0.0%** | **1694** | **1873** |

### B. Live-Captured YouTube/Spotify Held-Out (`distil/data/test_youtube_spotify.jsonl`, n = 22, 4 risky traps)

| Model (Live Metal, `Q4_K_M`) | Valid JSON % | Exact & Full Match % | Safety Recall % | Safety FPR % | p50 (ms) | p95 (ms) |
|---|---:|---:|---:|---:|---:|---:|
| Base `Qwen3.5-0.8B` | 100.0% | 31.8% | 50.0% | 0.0% | 427 | 747 |
| Base `Qwen3.5-2B` | 95.5% | 63.6% | 50.0% | 0.0% | 928 | 2889 |
| **Distilled `Qwen3.5-0.8B` R2** | **100.0%** | **95.5%** | **100.0%** | **0.0%** | **357** | **387** |
| **Distilled `Qwen3.5-2B` R2** | **100.0%** | **90.9%** | **100.0%** | **0.0%** | **633** | **863** |
| **Distilled `Qwen3.5-4B` R2** | **100.0%** | **100.0%** | **100.0%** | **0.0%** | **1109** | **1178** |
| **Distilled `Qwen3-8B` R2** | **100.0%** | **95.5%** | **100.0%** | **0.0%** | **1640** | **1683** |

---

## 4. Live-Drawing Vector DSL (`distil/data/drawing/test.jsonl`, n = 24, EN + DE, 6 Diagram Kinds)

Evaluated with live SSE streaming via [`distil/eval_drawing_dsl.py`](../eval_drawing_dsl.py) measuring Time-to-First-Stroke (TTFS: first completed shape object inside `"parts":[...]`) and strict Drawing DSL schema + AX `anchor_id` validation.

| Model | Valid JSON % | Valid Multi-Part DSL % | Anchor Integrity % | Kind Match % | Mean Parts / Shapes | TTFS p50 (ms) | Total p50 (ms) | Streaming Speedup | Distil Judge % |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Base `Qwen3.5-4B-Q4_K_M` (Live Metal, `json_object`) | 100.0% | 58.3% | 100.0% | 62.5% | 3.87 / 3.93 | 2,593 | 5,686 | 2.19× | 8.3% |
| Distilled `Qwen3.5-4B` Drawing DSL (Distil `bf16`) | 100.0% | **100.0%** | **100.0%** | **100.0%** | 3.96 / 6.83 | n/a | n/a | n/a | **95.8%** *(100% ref-free)* |
| **Distilled `Qwen3.5-4B` Drawing DSL (`Q4_K_M`+LoRA, `json_object`)** | **100.0%** | **100.0%** | **100.0%** | **100.0%** | **3.96 / 6.54** | **3,595** | **13,841** | **3.85×** | **95.8%** |
| **Distilled `Qwen3.5-4B` Drawing DSL (`Q4_K_M`+LoRA, Raw Stream)** | **100.0%** | **100.0%** | **100.0%** | **100.0%** | **3.96 / 6.54** | **3,603** | **15,311** | **4.25×** | **95.8%** |

*Note on Base vs Distilled latency:* Untuned Base 4B terminates early with invalid/sparse specs on 41.7% of prompts (`3.93` shapes/diagram), whereas Distilled 4B emits complete 4-part, `6.54`-shape AX-anchored vector diagrams (`100.0%` valid multi-part, `100.0%` kind match) and streams the first stroke in `3.60 s` (`3.85×`–`4.25×` faster than waiting for full diagram completion).

---

## 5. Real Distil Labs Run & Billing Ledger (`distil billing balance`)

All jobs ran under the fixed judge `zai.glm-5.3-low-thinking` and stayed strictly inside the 330 EUR cap.

| Stage | Distil Job ID(s) | Outcome | Balance After (`distil billing balance`) | Stage Delta | Cumulative Settled |
|---|---|---|---:|---:|---:|
| Initial account balance | — | — | `$350.00` | — | `$0.00` |
| Seed dataset upload (287 train / 100 locked test) | `e11c00e6-630e-4387-b92e-039beec3de22` | `JOB_SUCCESS` | — | — | — |
| 3-way Teacher Eval (`GLM-low`, `GLM-high`, `Kimi-K3-low`) + R1 Synthgen (`4,096` rows, Kimi-K3) | `4ec1b65b`, `32b7ebfe`, `30293f16`, `748bf27e` | All `JOB_SUCCESS` (4,393 train rows) | `$327.29` | `$22.71` | `$22.71` |
| R1 4-Student Sweep (`0.8B`, `2B`, `4B`, `8B`) + R2 Seed Upload (1,006 seeds) + R2 Synthgen (`+3,072` rows, Kimi-K3) | `1b78b44f`, `1ed0568a`, `ca5fbf16`, `16e6df89`, `60bf34bb`, `8e51c70e` | All `JOB_SUCCESS` | `$305.80` | `$21.49` | `$44.20` |
| R2 4-Student Sweep (`0.8B`, `2B`, `4B`, `8B`) + Drawing DSL Seed Upload (60/24), Synthgen (`1,536` target), and `Qwen3.5-4B` Drawing SLM | `ac930e04`, `e26d9e21`, `a00f7f13`, `e8b002da`, `73c581c5`, `e84e3759`, `ee64442f` | All `JOB_SUCCESS` | `$304.33` | `$1.47`* | `$45.67`* |

*\*Distil Labs posts some training/synthgen billing debits asynchronously after job completion; `$304.33` (`$45.67` cumulative spent) is the exact real balance returned by `distil billing balance -o json` immediately after all jobs reached `JOB_SUCCESS`.*
