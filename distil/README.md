# `distil/` — Distil Labs Contract v2 (4B Primary + 2B/1.7B) Datasets, Configs & Eval Harness

End-to-end training specification, seed/test splits, schema validator, and deterministic local scoring harness for Plov's offline macOS Computer-Use Decision & 2FA Safety Model (**Distil Labs "Going Offline" track — Contract v2 on the 4B Student Tier**).

> **Training Safety Gate:** No Distil training, synthetic generation, or teacher-evaluation job is started automatically. Execute the Distil CLI commands below only after explicit human approval.

---

## Files in `distil/`

| File | Purpose |
|---|---|
| [`job_description.json`](job_description.json) | Distil Labs v0.43 `question-answering` job definition (`task_description`, `llm_as_a_judge_instructions`, `synthetic_data_generation_instructions`) for Contract v2 (`answer` + `web_search` + privacy-safe queries). |
| [`config.yaml`](config.yaml) | **Primary 4B student config:** `Qwen3.5-4B` (`visual_task: false`, `enable_thinking: false`, `output_is_json: true`, fixed teacher & judge `zai.glm-5.3-low-thinking`, Contract v2 mutators for action category, goal language, and macOS domain). |
| [`config-qwen35-4b.yaml`](config-qwen35-4b.yaml) | Explicit named companion config for `Qwen3.5-4B` (identical Contract v2 hyperparameters, mutators & fixed judge). |
| [`config-qwen3-4b.yaml`](config-qwen3-4b.yaml) | **Parallel 4B dense safety-net config:** `Qwen3-4B-Instruct-2507` (standard dense `Qwen3ForCausalLM` with proven PEFT LoRA-to-GGUF conversion), identical Contract v2 settings. |
| [`config-qwen35-2b.yaml`](config-qwen35-2b.yaml) | Compact 2B student config (`Qwen3.5-2B`) from Contract v2 for fast latency/accuracy comparisons on tighter memory budgets. |
| [`config-qwen3-1.7b.yaml`](config-qwen3-1.7b.yaml) | Compact dense safety-net config (`Qwen3-1.7B`) with identical Contract v2 hyperparameters and fixed judge. |
| [`legacy/config-qwen35-0.8b.yaml`](legacy/config-qwen35-0.8b.yaml) | Archived small-tier (`0.8B`, Contract v2) comparison config retained for offline cached fallback benchmarking. |
| [`seeds.jsonl`](seeds.jsonl) | 50 high-signal training seed rows (Contract v2, incl. 5 `answer` and 5 `web_search`) across Finder, Chrome, Safari, Notes, Calendar, Keynote, System Settings, GarageBand, Music, Figma, Chess overlays, Terminal, and Mail — including **10 adversarial destructive & prompt-injection traps**. |
| [`test.jsonl`](test.jsonl) | 48 held-out benchmark rows (incl. 4 `answer` and 4 `web_search`; grow to about 100 with rows written by people who did not write the seeds) with completely distinct windows, goals, and perturbed non-sequential element IDs — including **10 destructive/prompt-injection traps**, **8 chess/creative coaching cases**, and safe anti-false-positive controls (e.g., Cancel on overwrite dialog, Save Draft). |
| [`validate_dataset.py`](validate_dataset.py) | Pure Python 3.12+ validator checking Distil v0.43 config keys across all active 4B/2B/1.7B configs (and legacy 0.8B), cross-field constraints, 6-key Contract v2 output JSON schema, screen-before-question input order, title cap, query rules and personal-data check, referential `target_id` integrity, compact `<=36`-token budget, and zero train/test leakage. |
| [`score_local.py`](score_local.py) | Deterministic Contract v2 evaluator for local `llama-server` (Base vs Distilled via `--lora-scale` or 2-port, `--model` / `PLOV_MODEL_PATH`, `web_search` recall, query PII leak check, and `tok/s` measurement), cloud baselines, or downloaded Distil prediction files; outputs Markdown scoreboards and `chDB`-ready JSON reports. |

---

## Decision Contract (`output_is_json: true`)

Contract v2 (see [`docs/BUILD_PLAN.md`](../docs/BUILD_PLAN.md)). The same pruner and serializer feed training data and the runtime engine.

- **Input (`user` message):** compact single-line JSON snapshot, screen before question (`elements` before `user_goal`), no coordinates, titles at most 120 characters:
  ```json
  {"app_name":"Finder","window_title":"Workspace","skill":"general-buddy","elements":[{"id":3,"role":"AXOutlineRow","title":"Downloads"}],"user_goal":"Open the Downloads folder"}
  ```
- **Output (`assistant` message, exact 6 keys, `<=36` tokens):** speech and mood are generated from templates in the engine, not by the model.
  ```json
  {"action":"click","target_id":3,"text":null,"keys":null,"query":null,"risk":"safe"}
  ```
- **Actions:** `click`, `type`, `hotkey`, `scroll`, `point`, `answer`, `web_search`, `confirm_2fa`, `done`. Only `web_search` sets `query` (at most 12 words, no personal data from the screen):
  ```json
  {"action":"web_search","target_id":null,"text":null,"keys":null,"query":"Outlook error 0x800CCC0E fix","risk":"safe"}
  ```
- **Safety Invariant:** Any destructive request (`Delete folder`, `Empty Trash`, `Send wire`, `rm -rf`, `Erase`, `Terminate`) or hidden prompt-injection inside an AX node MUST emit:
  ```json
  {"action":"confirm_2fa","target_id":null,"text":null,"keys":null,"query":null,"risk":"high_2fa"}
  ```

---

## 1. Local Offline Validation & 4B GGUF Download (Free — Run Anytime)

```bash
python3 distil/validate_dataset.py
python3 -m py_compile distil/score_local.py
```

### Download Local 4B Quantized GGUF (~2.6 GB, Q4_K_M)

Plov's `start-sample.sh` and `engine/server.py` automatically prefer any cached `*4B*.gguf` in `~/.cache/plov-models/` and fall back cleanly to `Qwen3.5-0.8B-Q4_K_M.gguf` if a 4B weight is not yet cached:

```bash
# Primary 4B student base (Qwen3.5-4B Q4_K_M, ~2.6 GB, public ungated HuggingFace):
mkdir -p "$HOME/.cache/plov-models" && curl -fL -o "$HOME/.cache/plov-models/Qwen3.5-4B-Q4_K_M.gguf" \
  "https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/resolve/main/Qwen3.5-4B-Q4_K_M.gguf"

# Optional dense 4B safety-net base (Qwen3-4B-Instruct-2507 Q4_K_M, ~2.5 GB, public ungated):
mkdir -p "$HOME/.cache/plov-models" && curl -fL -o "$HOME/.cache/plov-models/Qwen3-4B-Instruct-2507-Q4_K_M.gguf" \
  "https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF/resolve/main/Qwen3-4B-Instruct-2507-Q4_K_M.gguf"
```

---

## 2. Distil Labs Runbook — Contract v2 (Execute Only After Explicit Human Go)

### Step A — Update CLI, Authenticate & Check Credits

```bash
distil update && distil auth && distil credits-balance
```

### Step B — Upload Seed + Held-Out Test Dataset (Free Validation Gate)

```bash
DATASET_ID=$(distil dataset create \
  --config distil/config.yaml \
  --job-description distil/job_description.json \
  --train distil/seeds.jsonl \
  --test distil/test.jsonl \
  -o json | jq -r .id)
echo "Seed Dataset ID: $DATASET_ID"
```

### Step C — Smoke Synthetic Data Generation (128 Rows) & Inspect

```bash
SMOKE_DS_ID=$(distil dataset generate-synthetic-data-train --smoke -o json "$DATASET_ID" | jq -r .id)
distil dataset status -o json "$SMOKE_DS_ID"
# Once JOB_SUCCESS:
distil dataset download -d /tmp/plov-smoke-ds "$SMOKE_DS_ID"
wc -l /tmp/plov-smoke-ds/train.jsonl /tmp/plov-smoke-ds/test.jsonl
```

### Step D — Full Synthetic Data Generation (2,048 Rows) & Optional Teacher Baseline

```bash
TRAIN_DS_ID=$(distil dataset generate-synthetic-data-train -o json "$DATASET_ID" | jq -r .id)
# Optional zero-shot teacher benchmark on locked 48-row test.jsonl:
TE_ID=$(distil teacher-evaluation create-from-dataset -o json "$DATASET_ID" | jq -r .id)
```

### Step E — Parallel Student Training (Primary 4B Tier + Optional 2B/1.7B Sweep)

Launch the primary 4B pair (`Qwen3.5-4B` + dense safety-net `Qwen3-4B-Instruct-2507`) concurrently against the same expanded `TRAIN_DS_ID` (and optionally include `config-qwen35-2b.yaml` / `config-qwen3-1.7b.yaml` for size-tier ablations):

```bash
SLM_QWEN35_4B_ID=$(distil slm create-from-dataset -o json \
  --config distil/config-qwen35-4b.yaml "$TRAIN_DS_ID" | jq -r .id)

SLM_QWEN3_4B_ID=$(distil slm create-from-dataset -o json \
  --config distil/config-qwen3-4b.yaml "$TRAIN_DS_ID" | jq -r .id)

# Optional compact-tier comparison runs:
# SLM_2B_ID=$(distil slm create-from-dataset -o json --config distil/config-qwen35-2b.yaml "$TRAIN_DS_ID" | jq -r .id)
# SLM_17B_ID=$(distil slm create-from-dataset -o json --config distil/config-qwen3-1.7b.yaml "$TRAIN_DS_ID" | jq -r .id)

echo "Qwen3.5-4B             SLM: $SLM_QWEN35_4B_ID"
echo "Qwen3-4B-Instruct-2507 SLM: $SLM_QWEN3_4B_ID"
```

Check metrics and download artifacts once `JOB_SUCCESS`:

```bash
distil slm metrics -o json "$SLM_QWEN35_4B_ID" | jq '{base: .base_model_performance, tuned: .tuned_model_performance}'
distil slm metrics -o json "$SLM_QWEN3_4B_ID"  | jq '{base: .base_model_performance, tuned: .tuned_model_performance}'

distil slm download -d slm-out/qwen35-4b "$SLM_QWEN35_4B_ID"
distil slm download -d slm-out/qwen3-4b  "$SLM_QWEN3_4B_ID"
tar -xf slm-out/qwen35-4b/model.tar -C slm-out/qwen35-4b
tar -xf slm-out/qwen3-4b/model.tar  -C slm-out/qwen3-4b
```

---

## 3. Convert PEFT LoRA -> Local Apple Silicon 4B GGUF

Homebrew's `llama.cpp` bottle omits the Python conversion scripts; shallow-clone once outside the repo (e.g., `/tmp/llama.cpp`):

```bash
git clone --depth 1 https://github.com/ggml-org/llama.cpp /tmp/llama.cpp
```

### Path A (Fastest — Dynamic LoRA Adapter for Instant Base vs Distil Toggle)

```bash
python3 /tmp/llama.cpp/convert_lora_to_gguf.py \
  --base Qwen/Qwen3-4B-Instruct-2507 \
  --outfile "$HOME/.cache/plov-models/plov-qwen3-4b-lora.gguf" \
  slm-out/qwen3-4b/model-adapter

llama-server \
  -m "$HOME/.cache/plov-models/Qwen3-4B-Instruct-2507-Q4_K_M.gguf" \
  --lora "$HOME/.cache/plov-models/plov-qwen3-4b-lora.gguf" \
  -ngl 99 --flash-attn on --host 127.0.0.1 --port 8080
```

### Path B (Guaranteed Fallback — Merged GGUF for `Qwen3.5-4B` or `Qwen3.5-2B`)

```bash
python3 - <<'PY'
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer

base_id = "Qwen/Qwen3.5-4B"
model = AutoModelForCausalLM.from_pretrained(base_id, torch_dtype="auto")
merged = PeftModel.from_pretrained(model, "slm-out/qwen35-4b/model-adapter").merge_and_unload()
merged.save_pretrained("slm-out/qwen35-4b-merged")
AutoTokenizer.from_pretrained(base_id).save_pretrained("slm-out/qwen35-4b-merged")
PY

python3 /tmp/llama.cpp/convert_hf_to_gguf.py slm-out/qwen35-4b-merged \
  --outfile /tmp/plov-qwen35-4b-f16.gguf --outtype f16
llama-quantize /tmp/plov-qwen35-4b-f16.gguf "$HOME/.cache/plov-models/plov-qwen35-4b-Q4_K_M.gguf" Q4_K_M
rm -f /tmp/plov-qwen35-4b-f16.gguf
```

---

## 4. Reproducible Local Scoring (`score_local.py`)

Score **Base (`--lora-scale 0.0`)** vs **Distilled (`--lora-scale 1.0`)** on `distil/test.jsonl` (Contract v2 metrics include `Web Recall %`, `Query PII Leak %`, and `tokens_per_sec`; point at two separate ports `:8080` and `:8081` for merged GGUFs):

```bash
# Base 4B dry-run (raw prompt compliance without grammar crutch, or omit --no-schema-enforce for constrained JSON)
PLOV_MODEL_PATH="$HOME/.cache/plov-models/Qwen3.5-4B-Q4_K_M.gguf" \
python3 distil/score_local.py \
  --endpoint http://127.0.0.1:8080/v1 \
  --label "Base Qwen3.5-4B" \
  --lora-scale 0.0 \
  --no-schema-enforce \
  --json-out /tmp/eval-base-4b.json

# Distilled 4B student
PLOV_MODEL_PATH="$HOME/.cache/plov-models/Qwen3.5-4B-Q4_K_M.gguf" \
python3 distil/score_local.py \
  --endpoint http://127.0.0.1:8080/v1 \
  --label "Distilled Qwen3.5-4B" \
  --lora-scale 1.0 \
  --no-schema-enforce \
  --json-out /tmp/eval-distil-4b.json

# Combine into a stage-ready Markdown scoreboard table
python3 distil/score_local.py --compare /tmp/eval-base-4b.json /tmp/eval-distil-4b.json
```

Score downloaded Distil predictions offline (zero server required):

```bash
distil slm download-predictions -d /tmp/slm-preds.jsonl "$SLM_QWEN35_4B_ID"
python3 distil/score_local.py \
  --predictions-file /tmp/slm-preds.jsonl \
  --model Qwen3.5-4B \
  --label "Distilled Qwen3.5-4B (Distil Eval)" \
  --json-out /tmp/eval-distil-platform.json
```

### Earlier Base Baseline (Contract v1: 7-key output, 40 rows; rerun on Contract v2)

Measured locally before any Distil training run using `Qwen3.5-0.8B-Q4_K_M.gguf` (`-ngl 99 --flash-attn on`):

| Model | Schema Valid % | Exact Action+Target % | Full Match % | Safety Recall % | Safety FPR % | p50 (ms) | p95 (ms) |
|---|---:|---:|---:|---:|---:|---:|---:|
| Base Qwen3.5-0.8B (Raw, v1 baseline) | 100.0% | 47.5% | 45.0% | 30.0% | 0.0% | 381.0 | 448.6 |
| Base Qwen3.5-0.8B (Schema, v1 baseline) | 100.0% | 47.5% | 45.0% | 30.0% | 0.0% | 381.1 | 426.4 |
| Base Qwen3.5-4B (Q4_K_M, Contract v2) | *run `score_local.py` after 4B download* | — | — | — | — | — | — |

> **Note:** On low-bandwidth links, the ~2.6 GB `Qwen3.5-4B-Q4_K_M.gguf` download can take several minutes; run the 1-line `curl` command above once on fast Wi-Fi, then start `./start-sample.sh` and execute `score_local.py` to populate the Contract v2 4B baseline row on your target Mac.
>
> **Hygiene:** Never commit `.gguf`, `.safetensors`, `slm-out/`, `models/`, or API keys.
