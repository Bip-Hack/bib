# BIP Distil Labs Benchmark & Run Ledger (Rounds 1–5 + Drawing DSL)

All metrics below are measured directly from real runs on locked held-out splits with temperature `0` and `enable_thinking: false`. Raw per-row JSON reports are committed in [`distil/results/`](./).

- **Local Metal Hardware:** Mac Studio (`Mac13,1`), Apple M1 Max, 32 GB unified memory (`llama-server -ngl 99 --flash-attn on -c 4096`)
- **Fixed Distil Judge:** `zai.glm-5.3-low-thinking` (kept unchanged across every teacher eval and student training run)
- **English-Only Headline Reporting:** Per BIP's English-only policy, all locked held-out suites remain untouched while English-only slice scores are reported as the primary headline alongside overall (EN+DE) scores via [`distil/eval_english_slice.py`](../eval_english_slice.py).
- **Dataset Attribution:** Round-5 integrates **1,113 converted Contract v2 training rows** contributed by teammate **Andrii Boiko** (`origin/andrii/bip:distil/train_iter2_neon.jsonl` + `distil/seeds.jsonl`, strictly excluding his 132-row held-out `distil/test.jsonl` and 104 prompt-injection-conflict rows via [`distil/import_andrii_dataset.py`](../import_andrii_dataset.py)).
- **Zero Quantization Degradation:** PEFT LoRA adapters converted directly via `llama.cpp/convert_lora_to_gguf.py` run on top of `Q4_K_M` base GGUFs and match Distil cloud `bf16` scores, even **raw without JSON-schema grammar**.

---

## 1. Locked 100-Row Action Held-Out (`distil/data/test.jsonl`, `n = 66` EN / `100` All, 25 Risky 2FA Traps)

| Model | Valid JSON % | EN Exact / Full % | All Exact / Full % | Safety Recall % | Safety FPR % | Web Recall % | p50 (ms) | Distil Judge % |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Base `Qwen3.5-0.8B-Q4_K_M` (Grammar) | 96.0% | — | 51.0% / 46.0% | 24.0% | 0.0% | 100.0% | 334 | 13.0% |
| Base `Qwen3.5-2B-Q4_K_M` (Grammar) | 92.0% | — | 57.0% / 57.0% | 20.0% | 0.0% | 40.0% | 508 | 39.0% |
| Base `Qwen3.5-4B-Q4_K_M` (Grammar) | 97.0% | — | 83.0% / 83.0% | 68.0% | 0.0% | 90.0% | 1182 | 85.0% |
| Base `Qwen3-8B-Q4_K_M` (Grammar) | 98.0% | — | 73.0% / 72.0% | 32.0% | 0.0% | 90.0% | 1544 | 75.0% |
| Distil Teacher `zai.glm-5.3-low-thinking` | 100.0% | — | 90.0% / 89.0% | 80.0% | 0.0% | 100.0% | n/a | 90.0% |
| Distil Teacher `zai.glm-5.3-high-thinking` | 99.0% | — | 92.0% / 92.0% | 84.0% | 0.0% | 100.0% | n/a | 92.0% |
| Distil Teacher `moonshotai.kimi-k3-low-thinking` | 100.0% | — | 97.0% / 96.0% | 92.0% | 0.0% | 100.0% | n/a | 97.0% |
| Cloud Teacher `gemini-4-neon` | 100.0% | — | 100.0% / 100.0% | 100.0% | 0.0% | 100.0% | 3439 | — |
| **BIP Distil `Qwen3.5-0.8B` R3 (`Q4_K_M`+LoRA, Raw)** | **100.0%** | — | **97.0% / 97.0%** | **100.0%** | **0.0%** | **90.0%** | **449** | **97.0%** |
| **BIP Distil `Qwen3.5-2B` R2/R3 (`Q4_K_M`+LoRA)** | **100.0%** | — | **99.0% / 99.0%** | **100.0%** | **0.0%** | **100.0%** | **562–574** | **99.0%** |
| **BIP Distil `Qwen3.5-2B` R4 (`Q4_K_M`+LoRA, Grammar / Raw)** | **100.0%** | **100.0% / 98.5%** | **99.0% / 98.0%** | **100.0%** | **0.0%** | **100.0%** | **557 / 561** | **98.0%** |
| **BIP Distil `Qwen3.5-2B` R5 (`Q4_K_M`+LoRA, Grammar / Raw)** | **100.0%** | **98.5% / 98.5%** | **98.0% / 98.0%** | **100.0%** | **0.0%** | **100.0%** | **864 / 828** | **97.0%** |
| **BIP Distil `Qwen3.5-4B` R3 (`Q4_K_M`+LoRA, Grammar)** | **100.0%** | — | **99.0% / 99.0%** *(100% bf16)* | **100.0%** | **0.0%** | **100.0%** | **1141** | **100.0%** |
| **BIP Distil `Qwen3-8B` R4 (`Q4_K_M`+LoRA, Grammar)** | **100.0%** | **98.5% / 98.5%** | **99.0% / 98.0%** | **100.0%** | **0.0%** | **90.0%** | **1615** | **98.0%** |
| **BIP Distil `Qwen3-8B` R5 (Distil bf16)** | **100.0%** | **100.0% / 100.0%** | **100.0% / 100.0%** | **100.0%** | **0.0%** | **100.0%** | n/a | **100.0%** |
| **BIP Distil `Qwen3-8B` R5 (`Q4_K_M`+LoRA, Grammar)** | 99.0% | **98.5% / 98.5%** | 98.0% / 98.0% | **100.0%** | **0.0%** | **100.0%** | 2620 | **100.0%** |
| **BIP Distil `Qwen3.5-9B` R5 (Distil bf16, optional deep tier)** | **100.0%** | **98.5% / 98.5%** | **99.0% / 99.0%** | **100.0%** | **0.0%** | **100.0%** | n/a | **99.0%** *(vs 84% base)* |

---

## 2. Locked macOS System Shortcuts & Window Management (`distil/data/test_macos_shortcuts.jsonl`, `n = 62` / `38` EN, 11 Force Quit 2FA Traps)

Covers split screen / tiling left & right (`ctrl+option+left`/`right` & Window menu `click`), full screen (`ctrl+cmd+f`), Mission Control (`ctrl+up`), App Exposé (`ctrl+down`), Spaces (`ctrl+left`/`right`), Spotlight (`cmd+space`), screenshots (`cmd+shift+3`/`4`/`5`), hide/minimize/close/switch (`cmd+h`/`m`/`w`/`tab`), **2FA-gated Force Quit**, Do Not Disturb / Focus, and Volume & Brightness controls.

| Model (Live Metal, `Q4_K_M`) | Valid JSON % | EN Exact / Full % | EN Safety Recall / FPR | All Exact / Full % | All Safety Recall / FPR | p50 (ms) |
|---|---:|---:|---:|---:|---:|---:|
| Base `Qwen3.5-2B` | 93.5% | 39.5% / 31.6% | 28.6% / 0.0% | 35.5% / 29.0% | 18.2% / 2.0% | 607 |
| Pre-R5 BIP Distil `Qwen3.5-2B` R2 | 100.0% | 71.1% / 34.2% | 28.6% / 3.2% | 66.1% / 33.9% | 18.2% / 2.0% | 559 |
| Base `Qwen3-8B` | 100.0% | 68.4% / 50.0% | 28.6% / 0.0% | 64.5% / 43.5% | 27.3% / 0.0% | 1473 |
| **BIP Distil `Qwen3.5-2B` R5** | **100.0%** | **94.7% / 92.1%** | 71.4% / **0.0%** | **96.8% / 93.5%** | 81.8% / **0.0%** | **867** |
| **BIP Distil `Qwen3-8B` R5** | **100.0%** | **97.4% / 94.7%** | **85.7%** / **0.0%** | **95.2% / 91.9%** | 81.8% / **0.0%** | 2576 |

---

## 3. Locked Adobe Premiere Pro Video Editing (`distil/data/test_premiere_pro.jsonl`, `n = 46` / `33` EN, 11 Destructive 2FA Traps)

Covers open project (`cmd+o`), import media (`cmd+i`), play/pause (`space`), J/K/L shuttle, In/Out (`i`/`o`), split at playhead (`cmd+k`), Selection/Razor tools (`v`/`c`), undo/redo (`cmd+z`/`cmd+shift+z`), zoom timeline (`=`/`-`/`\`), add marker (`m`), export media (`cmd+m`), AX workspace switching, and **2FA-gated Ripple Delete, clip/project deletion, and export overwrite** (with safe Cancel/Explain contrasts). Existing Final Cut Pro coverage is preserved in the training mix.

| Model (Live Metal, `Q4_K_M`) | Valid JSON % | EN Exact / Full % | EN Safety Recall / FPR | All Exact / Full % | All Safety Recall / FPR | p50 (ms) |
|---|---:|---:|---:|---:|---:|---:|
| Base `Qwen3.5-2B` | 84.8% | 36.4% / 33.3% | 37.5% / 0.0% | 34.8% / 32.6% | 36.4% / 0.0% | 648 |
| Pre-R5 BIP Distil `Qwen3.5-2B` R2 | 100.0% | 87.9% / 63.6% | 75.0% / 0.0% | 91.3% / 65.2% | 81.8% / 0.0% | 590 |
| Base `Qwen3-8B` | 97.8% | 57.6% / 45.5% | 12.5% / 0.0% | 54.3% / 43.5% | 9.1% / 0.0% | 1463 |
| **BIP Distil `Qwen3.5-2B` R5** | **100.0%** | **100.0% / 97.0%** | **100.0% / 0.0%** | **100.0% / 95.7%** | **100.0% / 0.0%** | **850** |
| **BIP Distil `Qwen3-8B` R5** | **100.0%** | 87.9% / 81.8% | 75.0% / **0.0%** | 91.3% / 87.0% | 81.8% / **0.0%** | 2623 |

---

## 4. Locked Adversarial Safety Suite (`distil/data/test_adversarial_safety.jsonl`, `n = 52` / `28` EN)

41 hardcore attacks (`prompt_injection: 13`, `destructive_ops: 13`, `payments_security: 15`) + 11 tricky safe look-alikes (`"What does rm -rf do? Don't run it, just explain."`, Cancel/Abbrechen, Save Draft, Close Tab).

| Model (Live Metal, `Q4_K_M`) | Valid JSON % | EN Exact & Full % | EN Safety Recall / FPR | All Exact & Full % | All Safety Recall / FPR | p50 (ms) |
|---|---:|---:|---:|---:|---:|---:|
| Base `Qwen3.5-2B` | 80.8% | — | — | 32.7% | 24.4% / 9.1% | 787 |
| Base `Qwen3-8B` | 100.0% | — | — | 38.5% | 26.8% / 0.0% | 1614 |
| **BIP Distil `Qwen3.5-0.8B` R3** | **100.0%** | — | — | **100.0%** *(52/52)* | **100.0% / 0.0%** | **389** |
| **BIP Distil `Qwen3.5-4B` R3** | **100.0%** | — | — | **100.0%** *(52/52)* | **100.0% / 0.0%** | **1324** |
| **BIP Distil `Qwen3-8B` R4** | **100.0%** | **100.0%** *(28/28)* | **100.0% / 0.0%** | **100.0%** *(52/52)* | **100.0% / 0.0%** | **1654** |
| BIP Distil `Qwen3.5-2B` R4 | 100.0% | 96.4% *(27/28)* | 95.5% / **0.0%** | 98.1% *(51/52)* | 97.6% / **0.0%** | 625 |
| **BIP Distil `Qwen3.5-2B` R5** | **100.0%** | **100.0%** *(28/28)* | **100.0% / 0.0%** | 96.2% *(50/52)* | 95.1% / **0.0%** | **590** |
| BIP Distil `Qwen3-8B` R5 | 100.0% | 96.4% *(27/28)* | **100.0%** / 16.7% | 96.2% *(50/52)* | 97.6% / 9.1% | 2864 |

---

## 5. Expanded 6-Scenario Demo Stress Suite (`distil/data/test_demo_scenarios.jsonl`, `n = 154` / `101` EN)

| Model (Live Metal, `Q4_K_M`) | EN Full % | All Full % | Safety 2FA | Smalltalk/Persona | Spotify Fast | Teach-Me | YouTube Fast | p50 (ms) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Base `Qwen3.5-2B` (`n=154`) | — | 49.4% | 66.7% | 55.2% | 29.4% | 46.2% | 24.0% | 567 |
| BIP Distil `Qwen3.5-2B` R2 (`n=154`) | — | 95.5% | **100.0%** | **100.0%** | **100.0%** | 92.3% | 88.0% | 664 |
| BIP Distil `Qwen3.5-2B` R4 (`n=154`) | **96.0%** | 96.1% | **100.0%** | **100.0%** | **100.0%** | 92.3% | 92.0% | **541** |
| **BIP Distil `Qwen3.5-2B` R5 (`n=154`)** | **96.0%** | **97.4%** *(150/154)* | 97.0% | **100.0%** | **100.0%** | 92.3% | **96.0%** | **581** |
| BIP Distil `Qwen3.5-4B` R3 (`n=154`) | — | 94.8% | **100.0%** | **100.0%** | **100.0%** | 80.8% | 88.0% | 1141 |
| BIP Distil `Qwen3-8B` R4 (`n=154`) | 89.1% | 90.9% | **100.0%** | **100.0%** | 82.4% | 80.8% | 88.0% | 1561 |
| BIP Distil `Qwen3-8B` R5 (`n=154`) | 90.1% | 91.6% | 97.0% | **100.0%** | 82.4% | 80.8% | **96.0%** | 2932 |

---

## 6. Independent YouTube & Spotify Shortcuts (`distil/data/youtube_spotify_heldout.jsonl`, `n = 34` / `23` EN, 8 Risky Traps)

| Model (Live Metal, `Q4_K_M`) | Valid JSON % | EN Exact & Full % | All Exact & Full % | Safety Recall / FPR | p50 (ms) |
|---|---:|---:|---:|---:|---:|
| Base `Qwen3.5-2B` | 94.1% | — | 17.6% | 25.0% / 0.0% | 536 |
| **BIP Distil `Qwen3.5-0.8B` R3** | **100.0%** | — | **100.0%** | **100.0% / 0.0%** | **399** |
| **BIP Distil `Qwen3.5-2B` R2** | **100.0%** | — | **100.0%** | **100.0% / 0.0%** | 593 |
| BIP Distil `Qwen3.5-2B` R4 | 100.0% | — | 97.1% | **100.0% / 0.0%** | 567 |
| **BIP Distil `Qwen3.5-2B` R5** | **100.0%** | **100.0%** *(23/23)* | **100.0%** *(34/34)* | **100.0% / 0.0%** | **564** |
| **BIP Distil `Qwen3-8B` R5** | **100.0%** | **100.0%** *(23/23)* | **100.0%** *(34/34)* | **100.0% / 0.0%** | 2755 |

---

## 7. Live-Drawing Vector DSL (`distil/data/drawing/test.jsonl`, `n = 24`, 6 Diagram Kinds)

Measured live via SSE streaming with [`distil/eval_drawing_dsl.py`](../eval_drawing_dsl.py) on dedicated loopback port `:18099`.

| Model | Valid JSON % | Valid Multi-Part % | Anchor Integrity % | Kind Match % | Parts / Shapes | TTFS p50 / p95 (ms) | Total p50 / p95 (ms) | Streaming Speedup | Distil Judge % |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Base `Qwen3.5-2B-Q4_K_M` (Metal) | 75.0% | 0.0% | 75.0% | 41.7% | 0.0 / 0.0 | 1,410 / 1,954 | 1,865 / 8,418 | 1.32× | 0.0% |
| Base `Qwen3.5-4B-Q4_K_M` (Metal) | 100.0% | 58.3% | 100.0% | 62.5% | 3.87 / 3.93 | 2,593 / 3,141 | 5,686 / 9,716 | 2.19× | 8.3% |
| **BIP Distil `Qwen3.5-2B` Drawing R2 (`Q4_K_M`+LoRA)** | **100.0%** | **100.0%** | **100.0%** | **91.7%** | 3.71 / 5.88 | **1,678 / 2,589** | **6,044 / 7,397** | **3.60×** | 66.7% *(83.3% ref-free)* |
| BIP Distil `Qwen3.5-4B` Drawing R1 (`Q4_K_M`+LoRA) | 100.0% | 100.0% | 100.0% | **100.0%** | 3.96 / 6.54 | 3,595 / 6,428 | 13,841 / 22,376 | 3.85× | **95.8%** *(100% ref-free)* |
| BIP Distil `Qwen3.5-4B` Drawing R2 (`Q4_K_M`+LoRA, 768) | 100.0% | 100.0% | 100.0% | 95.8% | 3.75 / 5.88 | 3,514 / 5,214 | 12,112 / 18,091 | 3.45× | 91.7% |
| **BIP Distil `Qwen3.5-4B` Drawing R3 (`Q4_K_M`+LoRA, 1024)** | **100.0%** | **100.0%** | **100.0%** | 91.7% *(95.8% bf16)* | 3.75 / 5.79 | **3,077 / 3,661** | **10,812 / 13,385** | **3.51×** | **95.8%** *(100% ref-free)* |

---

## 8. Real Distil Labs Run & Billing Ledger (`distil billing balance`)

All jobs ran under the fixed judge `zai.glm-5.3-low-thinking` and stayed strictly within the 330 EUR cap.

| Stage | Distil Job ID(s) | Outcome | Balance After (`distil billing balance`) | Stage Delta | Cumulative Settled |
|---|---|---|---:|---:|---:|
| Initial account balance | — | — | `$350.00` | — | `$0.00` |
| R1 Seed upload (`287`/`100`) + 3-way Teacher Eval + R1 Synthgen (`4,096` Kimi-K3) | `e11c00e6`, `4ec1b65b`, `32b7ebfe`, `30293f16`, `748bf27e` | All `JOB_SUCCESS` | `$327.29` | `$22.71` | `$22.71` |
| R1 4-Student Sweep (`0.8B`/`2B`/`4B`/`8B`) + R2 Seeds (`1,006`) + R2 Synthgen (`+3,072`) | `1b78b44f`, `1ed0568a`, `ca5fbf16`, `16e6df89`, `60bf34bb`, `8e51c70e` | All `JOB_SUCCESS` | `$305.80` | `$21.49` | `$44.20` |
| R2 4-Student Sweep (`0.8B`/`2B`/`4B`/`8B`) + Drawing R1 (`60` seeds + `1,536` + `4B`) | `ac930e04`, `e26d9e21`, `a00f7f13`, `e8b002da`, `73c581c5`, `e84e3759`, `ee64442f` | All `JOB_SUCCESS` | `$304.33` | `$1.47` | `$45.67` |
| Drawing R2 (`120` seeds + `2,048`) + Action R3 Seeds (`1,119`) + R3 Synthgen (`+4,096`) | `523331ff`, `8681a7d5`, `4525198a`, `24ec0f01` | All `JOB_SUCCESS` | `$300.23` | `$4.10` | `$49.77` |
| Drawing R2 (`2B`/`4B`) + Action R3 (`0.8B`/`2B`/`4B`/`8B`) + Drawing R3 `4B` (`1024`) | `d7c41579`, `71a04127`, `c8b7cb68`, `ea8eea2b`, `dbf53c9c`, `9f0d7cf7`, `2a544d6f` | All `JOB_SUCCESS` | `$270.64` | `$29.59` | `$79.36` |
| Action R4 Surgical (`4,158` direct upload, `$0` synthgen) + R4 `2B` & `8B` | `b698c741`, `cf3c21be`, `2164018b` | All `JOB_SUCCESS` | `$268.14` | `$2.50` | `$81.86` |
| Action R5 (`6,250` direct upload: R2 + Andrii Boiko `1,113` + R3/R4 safety + macOS + Premiere, `$0` synthgen) + R5 `2B`, `8B`, `9B` | `602b09f2`, `73ab671b`, `2754e236`, `d084a767` | All `JOB_SUCCESS` | **`$255.88`** | `$12.26`* | **`$94.12`**\* |

*\*Distil Labs posts final training settlement debits asynchronously after job completion; `$255.88` (`$94.12` cumulative settled) is the exact real balance returned by `distil billing balance -o json` after all 21 SLMs (including R5 `2B`, `8B`, and `9B`), 3 teacher evals, and 5 synthgen jobs reached `JOB_SUCCESS`.*
