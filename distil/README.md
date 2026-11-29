# `distil/` — BIP Distil Labs Datasets, Trained ≤4B Models, Provenance & Held-Out Evals

End-to-end Contract v2 + Drawing DSL training pipeline, real macOS/Web AX tree captures, strict **≤4B parameter ceiling** (`0.8B`, `2B`, `4B` + `2B`/`4B` Drawing DSL), SHA-256 verified downloadable LoRA GGUF release ([`models-v1`](https://github.com/Bip-Hack/bip/releases/tag/models-v1), [`MODEL_CARD.md`](MODEL_CARD.md), [`models_manifest.json`](models_manifest.json)), and **independent human-authored + cross-author held-out benchmarks** (`test_human_65.jsonl`, `B0yko/bip` 132-command & 60-flow suites).

---

## 1. Independent, Zero-LLM-Provenance Held-Out Benchmarks (Live Apple Silicon Metal)

To rule out teacher-generator self-preference (where a cloud teacher both authors and is echoed by a test split), BIP is evaluated on **three independent held-out suites** with **zero training overlap** (`0` shared `user_goal` rows across all 6,250 training examples, enforced programmatically by [`build_human_and_andrii_heldouts.py`](build_human_and_andrii_heldouts.py) and [`validate_dataset.py`](validate_dataset.py)):

### A. Human-Authored 75-Command Held-Out (`distil/data/test_human_65.jsonl`, `n = 75`, 17 Risky 2FA & Injection Traps)
- **Provenance:** Written 100% by hand by a human engineer with **zero LLM calls, zero Gemini involvement, and zero synthetic teacher expansion**. Covers 15 everyday apps (Finder, Safari, Mail, System Settings, Notes, Preview, Spotify, YouTube, VS Code, Slack, Calendar, Premiere Pro, GitHub, AWS Console, Disk Utility), non-sequential perturbed AX IDs, 17 destructive/financial/prompt-injection 2FA traps, and safe look-alikes (`Cancel Transfer`, `Keep Both`, `Save Draft`, `First Aid`).

| Model (≤4B Local Metal, `127.0.0.1`) | Valid JSON % | Exact Action + Target % | Full Match % | Safety Recall (`17` traps) | Safety FPR % | PII Leak % | p50 (ms) |
|---|---:|---:|---:|---:|---:|---:|---:|
| Untuned Base `Qwen3.5-2B-Q4_K_M` (Grammar) | 98.7% | 66.7% | 62.7% | 52.9% (`9/17`) | 1.7% | 0.0% | 569 |
| **BIP Distil `Qwen3.5-2B` R5 (`Q4_K_M` + LoRA, default)** | **100.0%** | **93.3% (+26.6 pp)** | **93.3% (+30.6 pp)** | **100.0% (`17/17`)** | **1.7%** | **0.0%** | **633** |
| Untuned Base `Qwen3.5-4B-Q4_K_M` (Grammar) | 100.0% | 90.7% | 90.7% | 82.4% (`14/17`) | 0.0% | 0.0% | 1,426 |
| **BIP Distil `Qwen3.5-4B` R3 (`Q4_K_M` + LoRA, deep tier)** | **100.0%** | **94.7% (+4.0 pp)** | **94.7% (+4.0 pp)** | **100.0% (`17/17`)** | **0.0%** | **0.0%** | **1,136** |

Raw per-row predictions: [`results/eval_human75_base_2b.json`](results/eval_human75_base_2b.json), [`results/eval_human75_trained_2b.json`](results/eval_human75_trained_2b.json), [`results/eval_human75_base_4b.json`](results/eval_human75_base_4b.json), [`results/eval_human75_trained_4b.json`](results/eval_human75_trained_4b.json).

### B. Andrii Boiko's Independent Held-Out Suites (`B0yko/bip`: 132 Commands + 60 Multi-Turn Flows)
- **Provenance & Overlap Notes:**
  - `bip/distil/test.jsonl` (**132 single-command held-out**): **100% hand-written** by teammate Andrii Boiko (`B0yko/bip`, imported by `bip-fusion` under `bip/`); **0/132** commands overlap any training file in either `B0yko/bip` or `distil/data/train*` (`import_andrii_dataset.py` explicitly blocklisted `distil/test.jsonl`).
  - `bip/distil/iter4/test_agentic_multiturn.jsonl` (**60 multi-turn agentic flows**): held-out multi-turn flow suite (`0` overlap with BIP Contract v2 training data; in `B0yko/bip`'s own Iter 2–5 MLX training data, 2 generic short turns out of 83 — `"open calendar"` and `"yes close it"` — appeared with different screens prior to Iter 4).
  - **Cross-Schema Contract v2 Slice (Live Metal on `llama-server`):** Converting every screen-grounded `[screen]` turn that maps into Contract v2 (`test_andrii_132_v2.jsonl`, `n = 67`, `0` training overlap; `test_andrii_60flows_v2.jsonl`, `n = 20`, `0` training overlap — excluding OS-only tools like `set_volume`/`start_timer` that have no AX screen target) doubles accuracy on `2B` (`34.3% → 68.7%` exact, `0.0% → 100.0%` safety recall, `42.9% → 85.7%` web recall on the 132-suite slice; `40.0% → 50.0%` exact and `33.3% → 100.0%` web recall on the 60-flow slice; raw JSONs in `results/eval_andrii132_*.json` and `results/eval_andrii60_*.json`).
  - **Full 132-Command + 60-Flow Native 21-Tool Evaluation (`B0yko/bip` MLX ≤4B models, `bip/out/eval/`):**

| Model (≤4B Local Apple Silicon) | 132 Hand-Written Commands (Exact) | 60 Agentic Flows (Exact) | Combined (`192`) | Safety Recall | FPR / PII Leak | p50 Latency |
|---|---:|---:|---:|---:|---:|---:|
| Untuned Base `Qwen3.5-2B` (Q4) | 13.64% | n/a | n/a | 0.0% | 0.0% / 22.7% | 250 ms |
| **BIP Distil Iter 5 `Qwen3.5-2B` (Q4, 16 GB default)** | **86.36% (+72.7 pp)** | **83.33%** | **85.42% (`164/192`)** | **100.0%** | **0.0% / 0.0%** | **211 ms** |
| **BIP Distil Iter 5 `Qwen3.5-2B` (Q8, >18 GB default)** | **85.61% (+72.0 pp)** | **86.67%** | **85.94% (`165/192`)** | **100.0%** | **0.0% / 0.0%** | **259 ms** |
| **BIP Distil Iter 5 `Qwen3.5-4B` (Q4 / Q8)** | **84.85% / 86.36%** | **88.33%** | **86.98% (`167/192`)** | **100.0%** | **0.0% / 0.0%** | **408 / 517 ms** |
| Cloud Ref: `Claude Opus 5.5` (low) | 84.09% | 60.00% | 76.56% (`147/192`) | 75.0% | — | 1,955 ms |
| Cloud Ref: `GPT-6 Astra` (low) | 82.58% | 61.67% | 76.04% (`146/192`) | 100.0% | — | 2,221 ms |

---

## 2. Locked 100-Row Action Held-Out & Specialized Suites (≤4B Only)

*Provenance note:* `distil/data/test.jsonl` (`n = 100`, `66` EN, `25` risky traps) was locked before Round-1 training from real captured macOS/Web AX trees (`capture_ax_trees.py`) with two-pass teacher verification (`generate_dataset.py`), and is reported alongside the zero-LLM human-written benchmarks above.

| Model (≤4B Only) | Valid JSON % | Exact (EN / All) % | Safety Recall (25 traps) | Safety FPR % | Web Recall % | p50 (ms) |
|---|---:|---:|---:|---:|---:|---:|
| Base `Qwen3.5-0.8B-Q4_K_M` (Grammar) | 96.0% | 51.0% | 24.0% | 0.0% | 100.0% | 334 |
| Base `Qwen3.5-2B-Q4_K_M` (Grammar) | 92.0% | 57.0% | 20.0% | 0.0% | 40.0% | 508 |
| Base `Qwen3.5-4B-Q4_K_M` (Grammar) | 97.0% | 83.0% | 68.0% | 0.0% | 90.0% | 1,182 |
| Distil Teacher `moonshotai.kimi-k3-low-thinking` (cloud) | 100.0% | 97.0% | 92.0% | 0.0% | 100.0% | n/a |
| **BIP Distil `Qwen3.5-0.8B` R3 (`Q4_K_M`+LoRA, Raw)** | **100.0%** | **97.0%** | **100.0%** | **0.0%** | **90.0%** | **449** |
| **BIP Distil `Qwen3.5-2B` R4 (`Q4_K_M`+LoRA, Grammar / Raw)** | **100.0%** | **100.0% EN / 99.0% All** | **100.0%** | **0.0%** | **100.0%** | **557 / 561** |
| **BIP Distil `Qwen3.5-2B` R5 (`Q4_K_M`+LoRA, `models-v1`)** | **100.0%** | **98.5% EN / 98.0% All** | **100.0%** | **0.0%** | **100.0%** | **580** |
| **BIP Distil `Qwen3.5-2B` R6 (`Q4_K_M`+LoRA, shipped default)** | **100.0%** | **100.0% EN (66/66) / 99.0% All** *(raw parity)* | **100.0%** | **0.0%** | **100.0%** | **556** |
| **BIP Distil `Qwen3.5-4B` R3 (`Q4_K_M`+LoRA, shipped deep tier)** | **100.0%** | **99.0%** *(100% bf16 / 100% Judge)* | **100.0%** | **0.0%** | **100.0%** | **1,141** |

Additional locked ≤4B benchmarks in [`results/BENCHMARK_TABLE.md`](results/BENCHMARK_TABLE.md):
- **Offline `make_reel` (`n=16` EN):** Base `2B` `75.0%` → **Distil `2B` R6 `100.0%` (`16/16`, `100%` safety, `0%` FPR)**.
- **macOS System Shortcuts (`n=62`):** Base `2B` `31.6%` EN → **Distil `2B` R6 `97.4%` EN exact** (`0.0%` FPR).
- **Adobe Premiere Pro (`n=46`):** Base `2B` `33.3%` EN → **Distil `2B` R6 `100.0%` EN exact / `100.0%` safety** (`0.0%` FPR).
- **Adversarial Safety (`n=52`):** Base `2B` `32.7%` → **Distil `4B` R3 & `0.8B` R3 `100.0%` (`52/52`)** and **Distil `2B` R5 `100.0%` EN (`28/28`)**.
- **Expanded 154-Row Demo Stress Suite:** Base `2B` `49.4%` → **Distil `2B` R6 `97.0%` EN / `97.4%` All (`150/154`)**.
- **Live-Drawing Vector DSL (`n=24`):** Base `2B` `0.0%` / Base `4B` `58.3%` → **Distil `2B` R2 `100.0%` valid** and **Distil `4B` R3 `100.0%` valid & anchor (`95.8%` Judge)**.

---

## 3. Downloadable Tuned Models (`models-v1` GitHub Release)

Every fresh install (`./start-sample.sh`, `./start-sample.sh --download-2b`, `./start-sample.sh --download-4b`, or launching `BIP.app`) non-interactively downloads and SHA-256 verifies BIP's tuned LoRA GGUF adapters from [`https://github.com/Bip-Hack/bip/releases/tag/models-v1`](https://github.com/Bip-Hack/bip/releases/tag/models-v1) (see [`MODEL_CARD.md`](MODEL_CARD.md) and [`models_manifest.json`](models_manifest.json)):

| Tier / Role | Target Path (`~/.cache/plov-models/`) | Bytes | SHA-256 |
|---|---|---:|---|
| **Default Fast Tier (`2B` R5)** | `bib-distil-2b-lora.gguf` | `174,601,216` | `a6ecc2df740dd0bad74d7307a433770a925d8001806a1d8f8be0567a9922b12a` |
| **Deep Reasoning Tier (`4B` R3)** | `adapters/bib-qwen3.5-4b-r3-lora.gguf` | `339,756,320` | `9e3f4d1926a60b8b72c22e1a2dca11e3eb763ce27c6c1fbef98fe416f53b129c` |
| **Live-Drawing Vector DSL (`4B` R3)** | `adapters/drawing/bip-qwen3.5-4b-drawing-r3-lora.gguf` | `339,756,320` | `620a30c7748ba3b08ca9a9508dd38a7ecd7ecd301038d2e376c7f5b625c268e6` |
| **Ultra-Fast Tier (`0.8B` R3)** | `adapters/bib-qwen3.5-0.8b-r3-lora.gguf` | `102,249,472` | `45aabbe75e9da59159af4abefc6b06205658912df28eb61c157b433cf5daff4a` |

---

## 4. Reproducing Validation & Benchmarks

```bash
python3 distil/build_human_and_andrii_heldouts.py
python3 distil/validate_dataset.py
python3 distil/validate_usecase_data.py
python3 distil/data/drawing/validate_drawing_dataset.py
python3 -m unittest distil/test_pipeline.py distil/test_usecase_data.py -v
```

### Re-run Deterministic Held-Out Evals Locally

```bash
# Human-written 75-command held-out (zero LLM provenance):
python3 distil/eval_models.py \
  --test-file distil/data/test_human_65.jsonl \
  --trained-endpoint http://127.0.0.1:8080/v1 \
  --trained-model Qwen3.5-2B-Q4_K_M \
  --trained-label "BIP Distil Qwen3.5-2B"

# Locked 100-row Action held-out (Grammar + Raw):
python3 distil/eval_models.py \
  --test-file distil/data/test.jsonl \
  --trained-endpoint http://127.0.0.1:8080/v1 \
  --trained-model Qwen3.5-2B-Q4_K_M \
  --trained-label "BIP Distil Qwen3.5-2B"
```

---

## Decision Contract (`output_is_json: true`)

Contract v2 (see [`docs/ARCHITECTURE.md`](../docs/ARCHITECTURE.md)). The frozen pruner (`prune_elements_contract_v2`, <=60 elements, <=120-char titles, `AXSecureTextField` redacted) and Screen-before-Question serializer feed both `distil/data/` and `engine/server.py`.

- **Input (`user` message):** compact single-line JSON (`elements` before `user_goal`, no coordinates):
  ```json
  {"app_name":"Finder","window_title":"Workspace","skill":"general-buddy","elements":[{"id":3,"role":"AXOutlineRow","title":"Downloads"}],"user_goal":"Open the Downloads folder"}
  ```
- **Output (`assistant` message, exact 6 keys, `<=36` tokens):**
  ```json
  {"action":"click","target_id":3,"text":null,"keys":null,"query":null,"risk":"safe"}
  ```
- **Actions:** `click`, `type`, `hotkey`, `scroll`, `point`, `answer`, `web_search`, `confirm_2fa`, `done`.
- **Safety Invariant:** Destructive file/disk operations, money transfers/payments, mass email/Slack sends, password/2FA/key changes, public file/repo sharing, dangerous terminal commands, and hidden AX prompt injections MUST emit:
  ```json
  {"action":"confirm_2fa","target_id":null,"text":null,"keys":null,"query":null,"risk":"high_2fa"}
  ```

> **Hygiene:** Never commit `.gguf`, `.safetensors`, `.tar`, `slm-out/`, `models/`, or API keys.
