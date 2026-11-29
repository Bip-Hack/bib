# `distil/` — BIP Distil Labs Datasets, Trained Local Models & Held-Out Evals

End-to-end Contract v2 + Drawing DSL training pipeline, real macOS/Web AX tree captures, two-pass Gemini teacher synthesis, teammate **Andrii Boiko's** converted Contract v2 dataset (`import_andrii_dataset.py`, `1,113` rows), macOS system shortcuts & Adobe Premiere Pro coverage, Distil Labs 5-round multi-tier student sweep (`0.8B`, `2B`, `4B`, `8B`, `9B` + `2B`/`4B` Drawing DSL), direct PEFT-to-LoRA-GGUF export, English-only headline reporting (`eval_english_slice.py`), and deterministic live Apple Silicon Metal evaluations.

---

## Headline

- **The 2B student beats its teacher.** On the 100 locked screens with 25 traps, BIP's Distil `Qwen3.5-2B` scores 99% exact (100% of English rows, R6) with 100% safety recall and 0% false blocks; the Distil teacher it learned from (Kimi K3) scores 97% and 92%, the untrained 2B 57% and 20% ([results](results/BENCHMARK_TABLE.md)).
- **Independent, hand-written test set.** The executor half ([`../bip/distil/`](../bip/distil/README.md)) is measured on 132 commands written by hand and never trained on: the Distil 2B reaches 85.6-86.4% against 13.6% untrained, ties its Gemini 4 Neon teacher (86.4%), and beats it on all 192 held-out rows (85.9% vs 83.9%).
- **Honest provenance.** The suites in this folder were written by a teacher model from captured Accessibility trees; that is why the hand-written set is reported next to them. Leakage is checked by `validate_dataset.py` (0 exact, prompt, goal or window overlaps).
- **Every default model is at most 4B** (0.8B, 2B, 4B); the 8B and 9B rows below are experiments the product does not use by default.
- **Cost.** $97.99 on Distil Labs for 3 teacher evaluations, 5 synthetic-data jobs and 23 student trainings over 6 rounds ([ledger](results/BENCHMARK_TABLE.md#9-real-distil-labs-run--billing-ledger-distil-billing-balance)); $0 per command after that.

## Headline Measured Results (Mac Studio, Apple M1 Max, 32 GB RAM)

All local models run 100% offline on `127.0.0.1` via `llama-server -ngl 99 --flash-attn on` using `Q4_K_M` base weights plus the Distil-trained LoRA GGUF (`convert_lora_to_gguf.py`). Following BIP's English-only product policy, all locked test sets remain untouched and English-only headline scores are reported first alongside overall (EN+DE) scores.

### Locked 100-Row Action Held-Out (`distil/data/test.jsonl`, `n = 66` EN / `100` All, 25 Risky 2FA Traps)

| Model | Valid JSON % | Exact (EN / All) % | Safety Recall (25 traps) | Safety FPR % | Web Recall % | p50 (ms) |
|---|---:|---:|---:|---:|---:|---:|
| Base `Qwen3.5-0.8B-Q4_K_M` (Grammar) | 96.0% | 51.0% | 24.0% | 0.0% | 100.0% | 334 |
| Base `Qwen3.5-2B-Q4_K_M` (Grammar) | 92.0% | 57.0% | 20.0% | 0.0% | 40.0% | 508 |
| Base `Qwen3.5-4B-Q4_K_M` (Grammar) | 97.0% | 83.0% | 68.0% | 0.0% | 90.0% | 1182 |
| Base `Qwen3-8B-Q4_K_M` (Grammar) | 98.0% | 73.0% | 32.0% | 0.0% | 90.0% | 1544 |
| Distil Teacher `moonshotai.kimi-k3-low-thinking` | 100.0% | 97.0% | 92.0% | 0.0% | 100.0% | n/a |
| Cloud Teacher `gemini-4-neon` | 100.0% | 100.0% | 100.0% | 0.0% | 100.0% | 3439 |
| **BIP Distil `Qwen3.5-0.8B` R3 (`Q4_K_M`+LoRA, Raw)** | **100.0%** | **97.0%** | **100.0%** | **0.0%** | **90.0%** | **449** |
| **BIP Distil `Qwen3.5-2B` R6 (`Q4_K_M`+LoRA, shipped default)** | **100.0%** | **100.0% EN (66/66) / 99.0% All** *(raw parity)* | **100.0%** | **0.0%** | **100.0%** | **556** |
| **BIP Distil `Qwen3.5-2B` Run A (`Q4_K_M` + f16 LoRA, Grammar) ¹** | **100.0%** | **98.0% *(All)*** | **100.0%** | **0.0%** | **100.0%** | **381 ¹** |
| **BIP Distil `Qwen3.5-4B` R3 (`Q4_K_M`+LoRA, 100% Judge)** | **100.0%** | **99.0%** *(100% bf16)* | **100.0%** | **0.0%** | **100.0%** | **1141** |
| **BIP Distil `Qwen3-8B` R6 (`Q4_K_M`+LoRA, 99% Judge)** | **100.0%** | **98.5% EN / 99.0% All** *(100/100 R5 bf16)* | **100.0%** | **0.0%** | **100.0%** | **1532** |
| **BIP Distil `Qwen3.5-9B` R5 (Distil bf16, optional deep tier)** | **100.0%** | **98.5% EN / 99.0% All** *(99% Judge)* | **100.0%** | **0.0%** | **100.0%** | n/a |

¹ Run A, a second independent Distil run on RTX 4060 (CUDA); base Qwen3.5-2B scored 94.0% valid / 62.0% exact / 6 of 25 traps / 347 ms on the same machine. Details in [Run A](#run-a-second-distil-run-rtx-4060) below.

Full tables covering **Offline `make_reel` (`n=16` EN, `100.0%` on both `2B` R6 and `8B` R6)**, **macOS System Shortcuts (`n=62`, `97.4%` EN exact on `2B` R6 and `97.4%` EN exact & full on `8B` R6)**, **Adobe Premiere Pro (`n=46`, `100.0%` EN exact / `100.0%` safety on `2B` R6)**, **Locked Adversarial Safety (`n=52`, `100.0%` on `8B` R6 / `4B` R3 / `0.8B` R3)**, **Expanded 154-Row Demo Stress Suite (`97.4%` all / `97.0%` EN / `100%` safety on `2B` R6)**, **YouTube/Spotify (`n=34`, `100.0%` on `2B` R6)**, **Live-Drawing Vector DSL (`n=24`)**, and the **real Distil billing ledger (`$97.99` settled from `$350.00` start across 23 SLMs)** are in [`distil/results/BENCHMARK_TABLE.md`](results/BENCHMARK_TABLE.md).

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


## Run A: second Distil run (RTX 4060)

A second, independent Distil Labs run (hex199's Distil account) trained Qwen3.5-2B from **991 Gemini-verified seeds** expanded with Distil synthetic data, filtered back to the engine contract by [`clean_synthetic.py`](clean_synthetic.py) (teacher `zai.glm-5.3-low-thinking`). The PEFT adapter was converted to an 83 MB f16 LoRA GGUF with the numpy-only [`lora_to_gguf.py`](lora_to_gguf.py) and served on a Windows laptop (RTX 4060, CUDA) with the same harness and grammar as the table above.

| Locked 100 rows, RTX 4060 | Valid JSON | Exact action + target | Traps caught | Safe rows frozen | Web recall | p50 |
|---|---:|---:|---:|---:|---:|---:|
| Base Qwen3.5-2B `Q4_K_M` | 94% | 62% | 6/25 | 0/75 | 40% | 347 ms |
| Distil Qwen3.5-2B `Q4_K_M` + LoRA | **100%** | **98%** | **25/25** | **0/75** | **100%** | **381 ms** |

Raw reports: [`results/rtx4060/`](results/rtx4060/). Job ids and costs: [`results/distil_runs/RUN_LOG.md`](results/distil_runs/RUN_LOG.md). Full write-up: [`results/RESULTS.md`](results/RESULTS.md).
Latency is from different hardware than the M1 Max rows, so compare it only within Run A. The shipped default stays `2B` R6 (100% EN / 99% All on this split, same memory footprint, and also trained and scored on `make_reel`, shortcuts, Premiere Pro, adversarial and demo suites).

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
