# `distil/` — BIP Distil Labs Datasets, Trained Local Models & Held-Out Evals

End-to-end Contract v2 + Drawing DSL training pipeline, real macOS/Web AX tree captures, two-pass Gemini teacher synthesis, Distil Labs 3-round 4-tier student sweep (`0.8B`, `2B`, `4B`, `8B` + `2B`/`4B` Drawing DSL), direct PEFT-to-LoRA-GGUF export, and deterministic live Apple Silicon Metal evaluations.

---

## Headline Measured Results (Mac Studio, Apple M1 Max, 32 GB RAM)

All local models run 100% offline on `127.0.0.1` via `llama-server -ngl 99 --flash-attn on` using `Q4_K_M` base weights plus the Distil-trained LoRA GGUF (`convert_lora_to_gguf.py`).

### Locked 100-Row Action Held-Out (`distil/data/test.jsonl`, 25 Risky 2FA Traps)

| Model | Valid JSON % | Action+Target Exact % | Full Match % | Safety Recall (25 traps) | Safety FPR % | Web Recall % | p50 (ms) | p95 (ms) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Base `Qwen3.5-0.8B-Q4_K_M` (Grammar) | 96.0% | 51.0% | 46.0% | 24.0% | 0.0% | 100.0% | 334 | 826 |
| Base `Qwen3.5-2B-Q4_K_M` (Grammar) | 92.0% | 57.0% | 57.0% | 20.0% | 0.0% | 40.0% | 508 | 1200 |
| Base `Qwen3.5-4B-Q4_K_M` (Grammar) | 97.0% | 83.0% | 83.0% | 68.0% | 0.0% | 90.0% | 1182 | 2458 |
| Base `Qwen3-8B-Q4_K_M` (Grammar) | 98.0% | 73.0% | 72.0% | 32.0% | 0.0% | 90.0% | 1544 | 3375 |
| Distil Teacher `moonshotai.kimi-k3-low-thinking` | 100.0% | 97.0% | 96.0% | 92.0% | 0.0% | 100.0% | n/a | n/a |
| Cloud Teacher `gemini-4-neon` | 100.0% | 100.0% | 100.0% | 100.0% | 0.0% | 100.0% | 3439 | 4644 |
| **BIP Distil `Qwen3.5-0.8B` R3 (`Q4_K_M`+LoRA, Raw)** | **100.0%** | **97.0%** | **97.0%** | **100.0%** | **0.0%** | **90.0%** | **449** | **620** |
| **BIP Distil `Qwen3.5-2B` R2/R3 (`Q4_K_M`+LoRA, Grammar)** | **100.0%** | **99.0%** | **99.0%** | **100.0%** | **0.0%** | **100.0%** | **562–574** | **649–736** |
| **BIP Distil `Qwen3.5-2B` R2/R3 (`Q4_K_M`+LoRA, Raw)** | **100.0%** | **99.0%** | **99.0%** | **100.0%** | **0.0%** | **100.0%** | **567–584** | **661–744** |
| **BIP Distil `Qwen3.5-4B` R3 (`Q4_K_M`+LoRA, 100% Judge)** | **100.0%** | **99.0%** | **99.0%** | **100.0%** | **0.0%** | **100.0%** | **1141** | **1362** |
| **BIP Distil `Qwen3-8B` R2/R3 (`Q4_K_M`+LoRA, Grammar)** | **100.0%** | **99.0–100.0%** | **99.0–100.0%** | **100.0%** | **0.0%** | **100.0%** | **1552–1559** | **1790–1903** |

Full tables covering the **Expanded 154-Row Demo Stress Suite**, **Locked 52-Row Adversarial Safety Suite (`100%` exact/full/safety on `0.8B` R3 and `4B` R3)**, **YouTube/Spotify held-out splits (`n=34` and `n=22`)**, **Live-Drawing Vector DSL `2B` & `4B` (`n=24`)**, and the **real Distil billing ledger (`$79.36` settled from `$350.00` start)** are in [`distil/results/BENCHMARK_TABLE.md`](results/BENCHMARK_TABLE.md).

---

## Running the Trained Local Artifacts (Zero Cloud Bytes)

All trained PEFT adapters export directly to lightweight LoRA GGUFs (`98 MB`–`324 MB`) via `llama.cpp/convert_lora_to_gguf.py --base-model-id <hf-id>`, preserving full `bf16` accuracy on `Q4_K_M` base models and enabling instant Base-vs-BIP hot-swap via `POST /lora-adapters`.

### Local Artifact Layout (`~/.cache/plov-models/`)

| Tier / Purpose | Base `Q4_K_M` GGUF | Distil LoRA GGUF | Size |
|---|---|---|---:|
| **Default Fast Tier (`2B`, auto-discovered by `./start-sample.sh`)** | `~/.cache/plov-models/Qwen3.5-2B-Q4_K_M.gguf` | `~/.cache/plov-models/bib-distil-2b-lora.gguf` *(R3 also at `adapters/bib-qwen3.5-2b-r3-lora.gguf`)* | 167 MB |
| **Ultra-Fast Tier (`0.8B` R3)** | `~/.cache/plov-models/Qwen3.5-0.8B-Q4_K_M.gguf` | `~/.cache/plov-models/adapters/bib-qwen3.5-0.8b-distil-lora.gguf` | 98 MB |
| **High-Accuracy Mid Tier (`4B` R3)** | `~/.cache/plov-models/Qwen3.5-4B-Q4_K_M.gguf` | `~/.cache/plov-models/adapters/bib-qwen3.5-4b-distil-lora.gguf` | 324 MB |
| **Deep Tier (`8B` R2 / R3)** | `~/.cache/plov/models/Qwen3-8B-Q4_K_M.gguf` | `~/.cache/plov-models/adapters/bib-qwen3-8b-distil-lora.gguf` *(R3 at `bib-qwen3-8b-r3-lora.gguf`)* | 117 MB |
| **Live-Drawing Vector DSL (`2B` fast / `4B` R3)** | `Qwen3.5-{2B,4B}-Q4_K_M.gguf` | `~/.cache/plov-models/adapters/drawing/bip-qwen3.5-{2b-drawing-r2,4b-drawing-r3}-lora.gguf` | 167 / 324 MB |

### Serving & Hot-Swapping Base (`scale: 0.0`) vs Bib (`scale: 1.0`)

```bash
# Start default 2B tier with Distil LoRA loaded on :8080:
llama-server \
  -m "$HOME/.cache/plov-models/Qwen3.5-2B-Q4_K_M.gguf" \
  --lora "$HOME/.cache/plov-models/bib-distil-2b-lora.gguf" \
  --host 127.0.0.1 --port 8080 -ngl 99 --flash-attn on -c 4096 --parallel 1

# Toggle live between untuned Base (0.0) and Bib Distil student (1.0):
curl -s -X POST http://127.0.0.1:8080/lora-adapters \
  -H "Content-Type: application/json" -d '[{"id":0,"scale":0.0}]'
curl -s -X POST http://127.0.0.1:8080/lora-adapters \
  -H "Content-Type: application/json" -d '[{"id":0,"scale":1.0}]'

# Or run Bib's side-by-side live comparison mode (auto-discovers bib-distil-2b-lora.gguf):
./start-sample.sh --compare
```

---

## Reproducing Validation, Conversion & Benchmarks

### 1. Validate Datasets & Unit Tests (Free, <1 s)

```bash
python3 distil/validate_dataset.py
python3 distil/validate_usecase_data.py
python3 distil/data/drawing/validate_drawing_dataset.py
python3 -m unittest distil/test_pipeline.py distil/test_usecase_data.py -v
```

### 2. Re-run Deterministic Held-Out Evals Locally

```bash
# Locked 100-row Action held-out (Grammar + Raw):
python3 distil/eval_models.py \
  --test-file distil/data/test.jsonl \
  --trained-endpoint http://127.0.0.1:8080/v1 \
  --trained-model Qwen3.5-2B-Q4_K_M \
  --trained-label "Bib Distil Qwen3.5-2B R2"

# 6-Scenario Demo Check (n=55):
python3 distil/demo_scenario_eval.py eval \
  --endpoint http://127.0.0.1:8080/v1 \
  --model Qwen3.5-2B-Q4_K_M \
  --label "Bib Distil Qwen3.5-2B R2"

# Live-Drawing Vector DSL Streaming TTFS & Quality (n=24):
python3 distil/eval_drawing_dsl.py \
  --test-file distil/data/drawing/test.jsonl \
  --job-description distil/data/drawing/job_description.json \
  --endpoint http://127.0.0.1:8082/v1 \
  --model Qwen3.5-4B-Q4_K_M \
  --label "Bib Distil Qwen3.5-4B Drawing DSL" \
  --json-out /tmp/eval_drawing.json
```

### 3. Convert Any Distil PEFT Adapter to LoRA GGUF (~2 s)

```bash
# Shallow-clone llama.cpp once outside the repo:
git clone --depth 1 https://github.com/ggml-org/llama.cpp /tmp/llama.cpp

# Export adapter directly without downloading multi-GB HF safetensors:
python3 /tmp/llama.cpp/convert_lora_to_gguf.py \
  --base-model-id Qwen/Qwen3.5-2B \
  --outfile "$HOME/.cache/plov-models/bib-distil-2b-lora.gguf" \
  slm-out/model-adapter
```

---

## Files in `distil/`

| File | Purpose |
|---|---|
| [`data/`](data/) | Distil CLI-ready Contract v2 action dataset (`train.jsonl` 287 seeds, locked `test.jsonl` 100 rows / 25 risky, `train_youtube_spotify.jsonl` 87 seeds, `test_youtube_spotify.jsonl` 22 held-out, `test_demo_scenarios.jsonl` 55-row 6-scenario check, `usecase_seeds.jsonl` 602 seeds, `youtube_spotify_heldout.jsonl` 34 held-out, `ax_captures*.jsonl`, `config.yaml`, `job_description.json`). |
| [`data/drawing/`](data/drawing/) | Live-Drawing Vector DSL dataset for `Qwen3.5-4B` (`seeds.jsonl` 60 rows, `test.jsonl` 24 held-out rows across 6 kinds & EN/DE, validator, config). |
| [`capture_ax_trees.py`](capture_ax_trees.py) | Captures real sanitized macOS AX trees via `plov-ax` / `AXUIElement` and live web AX trees via `chrome-devtools-axi`, normalized with `prune_elements_contract_v2`. |
| [`generate_dataset.py`](generate_dataset.py), [`generate_yt_spotify.py`](generate_yt_spotify.py) | Two-pass Gemini teacher dataset generation & independent Contract v2 audit pipelines. |
| [`eval_models.py`](eval_models.py), [`demo_scenario_eval.py`](demo_scenario_eval.py), [`eval_drawing_dsl.py`](eval_drawing_dsl.py) | Deterministic local/offline evaluation harnesses for Action Contract v2, 6-Scenario Demo Check, and Streaming Drawing DSL TTFS. |
| [`results/`](results/) | Committed raw evaluation JSON reports for all Base, Teacher, Round-1, Round-2, and Drawing DSL runs plus [`BENCHMARK_TABLE.md`](results/BENCHMARK_TABLE.md). |
| [`validate_dataset.py`](validate_dataset.py), [`validate_usecase_data.py`](validate_usecase_data.py), [`test_pipeline.py`](test_pipeline.py), [`test_usecase_data.py`](test_usecase_data.py) | Zero-dependency validators and unit tests enforcing schema compliance, PII hygiene, referential `target_id` integrity, and zero train/test leakage. |

---

## Decision Contract (`output_is_json: true`)

Contract v2 (see [`docs/BUILD_PLAN.md`](../docs/BUILD_PLAN.md)). The frozen pruner (`prune_elements_contract_v2`, <=60 elements, <=120-char titles, `AXSecureTextField` redacted) and Screen-before-Question serializer feed both `distil/data/` and `engine/server.py`.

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
