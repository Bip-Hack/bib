# `distil/` — Bib's Distil Labs dataset, training run and held-out eval

Bib's on-device decision model is a Distil-trained Qwen student.
This folder holds the seed data, the held-out test set, the configs, the scripts that built and cleaned the data, and the measured results.

Results and job ids: [`results/RESULTS.md`](results/RESULTS.md) and [`results/distil_runs/RUN_LOG.md`](results/distil_runs/RUN_LOG.md).

---

## What was run

| Step | Tool | Output |
|---|---|---|
| 1. Seed data | `generate_dataset.py --extend-train 950` with `gemini-4-neon`: pass 1 generates, pass 2 audits every row; a deterministic Contract v2 check runs on both | 991 verified rows (199 `confirm_2fa` traps, all 9 actions, EN/DE/Denglisch, 30 apps), uploaded to Distil. [`data/train.jsonl`](data/train.jsonl) now holds 977 of them: 14 were dropped after training because their goal or window repeats a row in the use-case seeds from #12 (`validate_usecase_data.py` forbids that). |
| 2. Held-out test | Written by a separate Gemini pass before any training seed, never edited since | [`data/test.jsonl`](data/test.jsonl): 100 rows, 25 risky traps, safe look-alikes (Cancel, Save Draft) |
| 3. Upload | `distil dataset create --data <dir with train.jsonl, test.jsonl, config.yaml, job_description.json>` | Distil dataset |
| 4. Teacher eval | `distil teacher-evaluation create-from-dataset` for `zai.glm-5.3-low-thinking` (the distillation teacher) and `google.gemini-3.8-flash` (comparison only; proprietary models are teacher-eval only on Distil) | platform metrics + predictions |
| 5. Synthetic data | smoke run (`train_generation_target: 128`), then a 4,096-row target, teacher `zai.glm-5.3-low-thinking` | 4,151 synthetic rows |
| 6. Clean | [`clean_synthetic.py`](clean_synthetic.py): keep a synthetic row only if it parses, is canonical under Contract v2, round-trips through `engine/server.py`'s own serializer, and shares nothing with `test.jsonl` | 3,413 kept, 738 dropped; [`data/train_distil_clean.jsonl`](data/train_distil_clean.jsonl) = 4,404 rows |
| 7. Train | `distil slm create-from-dataset` with [`config-qwen35-2b.yaml`](config-qwen35-2b.yaml) and [`config-qwen3-1.7b.yaml`](config-qwen3-1.7b.yaml) (LoRA r=64, 4 epochs, lr 5e-5) | trained SLMs |
| 8. Measure | `distil slm metrics` (platform, base vs tuned) and [`eval_models.py`](eval_models.py) on the same 100 test rows: base and base + converted LoRA on a local `llama-server`, plus Distil's downloaded predictions for the teacher and the tuned students | [`results/`](results/) |

Gemini never touched `test.jsonl` after it was written: `--extend-train` reads the test file only to drop colliding windows, goals and prompts locally, and none of its text goes into a prompt.
`python distil/validate_dataset.py` reports 0 exact, prompt, goal and window overlaps between train and test.

## Reproduce

The Distil CLI (0.43.0) runs in WSL Ubuntu on the Windows build machine; on macOS or Linux drop the `wsl.exe ... --` prefix.

```bash
python distil/validate_dataset.py
python -m unittest distil/test_pipeline.py

# Grow the seed set (needs GEMINI_API_KEY and GEMINI_MODEL in the environment; at most 4 requests in flight, stops on HTTP 429)
python distil/generate_dataset.py --extend-train 950 --max-rounds 3 --workers 4

# Upload: a directory holding train.jsonl, test.jsonl, config.yaml and job_description.json from distil/data/
distil dataset create --data <upload_dir>
distil teacher-evaluation create-from-dataset --dry-run <dataset_id>
distil teacher-evaluation create-from-dataset <dataset_id>

# Synthetic data: smoke first, then the full run on the same parent dataset
distil dataset generate-synthetic-data-train --dry-run -c <config with train_generation_target: 128> <dataset_id>
distil dataset generate-synthetic-data-train -c <config with train_generation_target: 4096> <dataset_id>

# Filter the synthetic rows back to the runtime contract and upload the clean set
distil dataset download -d <synth_dir> <synthetic_dataset_id>
python distil/clean_synthetic.py --synthetic <synth_dir>/train.jsonl --out-dir <clean_dir>
distil dataset create --data <clean_dir>

# Train (dry-run first; check the cost)
distil slm create-from-dataset --dry-run -c distil/config-qwen35-2b.yaml <clean_dataset_id>
distil slm create-from-dataset -c distil/config-qwen35-2b.yaml <clean_dataset_id>
distil slm metrics <slm_id>
distil slm download-predictions <slm_id>

# Score platform predictions with the same deterministic harness as the local runs
python distil/eval_models.py --test-file distil/data/test.jsonl --job-description distil/data/job_description.json \
  --trained-predictions <slm_id>-slm-predictions.jsonl --trained-model Qwen3.5-2B --out-dir <out_dir>

# Local base model on llama-server (llama.cpp CUDA build, Qwen3.5-2B-Q4_K_M.gguf)
llama-server -m Qwen3.5-2B-Q4_K_M.gguf -ngl 99 -fa on -c 8192 -np 1 --host 127.0.0.1 --port 8090 --offline
python distil/eval_models.py --base-endpoint http://127.0.0.1:8090/v1 --base-model Qwen3.5-2B-Q4_K_M \
  --eval-base-raw --eval-base-schema --test-file distil/data/test.jsonl \
  --job-description distil/data/job_description.json --out-dir distil/results/rtx4060
```

## Run the trained adapter locally

`distil slm download <slm_id>` returns `model.tar` with a PEFT LoRA adapter (`model-adapter/`) for vLLM, not a GGUF.
[`lora_to_gguf.py`](lora_to_gguf.py) converts it to a llama.cpp LoRA GGUF with numpy and llama.cpp's `gguf-py` only (no PyTorch), and checks every tensor name and shape against the base GGUF:

```bash
distil slm download -d slm-out/qwen35-2b <slm_id>
tar -xf slm-out/qwen35-2b/model.tar -C slm-out/qwen35-2b
PYTHONPATH=<llama.cpp>/gguf-py python distil/lora_to_gguf.py   --adapter-dir slm-out/qwen35-2b/model-adapter   --base-gguf Qwen3.5-2B-Q4_K_M.gguf --out bib-qwen35-2b-lora-f16.gguf

llama-server -m Qwen3.5-2B-Q4_K_M.gguf --lora bib-qwen35-2b-lora-f16.gguf   -ngl 99 -fa on -c 8192 -np 1 --host 127.0.0.1 --port 8091 --offline
python distil/eval_models.py --trained-endpoint http://127.0.0.1:8091/v1 --trained-model bib-qwen35-2b-lora   --test-file distil/data/test.jsonl --job-description distil/data/job_description.json --out-dir distil/results/rtx4060
```

The same server answers as the base model with `POST /lora-adapters [{"id":0,"scale":0.0}]`, which is how the base rows in `results/rtx4060/eval_base_lora0_*.json` were produced.
The adapter targets only attention q/k/v/o and MLP projections; for Qwen3.5 those map 1:1 onto llama.cpp tensors (llama.cpp only reorders the untouched `linear_attn.*` weights).
On the 100 held-out rows the converted Q4_K_M + LoRA model scores the same rows right and wrong as Distil's own bf16 predictions.

---

## Files in `distil/`

| File | Purpose |
|---|---|
| [`data/`](data/) | Distil CLI dataset files: `train.jsonl` (977 Gemini-verified seeds; see the note in step 1), `test.jsonl` (100 held-out rows, 25 risky), `train_distil_clean.jsonl` (4,404-row training set after synthgen + cleaning), `config.yaml`, `job_description.json`, `ax_captures.jsonl`. |
| [`capture_ax_trees.py`](capture_ax_trees.py) | Captures real sanitized macOS AX trees via Bib's `plov-ax` / `AXUIElement` and live web AX trees via `chrome-devtools-axi`, normalized with `prune_elements_contract_v2`. Re-run on any unlocked Mac to refresh live window captures. |
| [`generate_dataset.py`](generate_dataset.py) | Two-pass Gemini teacher pipeline (Pass 1 grounded generation + Pass 2 independent Contract v2 audit) with runtime key reading (`--key-file` / `GEMINI_API_KEY`, header auth, `GEMINI_MODEL` env var, 429 abort). `--extend-train N` grows an existing train split while `test.jsonl` stays locked and out of every prompt. |
| [`clean_synthetic.py`](clean_synthetic.py) | Filters a downloaded Distil synthetic dataset back to the runtime contract (engine serializer round-trip, Contract v2 field rules, no test overlap) and writes a clean upload directory. |
| [`lora_to_gguf.py`](lora_to_gguf.py) | Converts the Distil PEFT LoRA adapter to a llama.cpp LoRA GGUF with numpy + `gguf-py` (no PyTorch), validating every tensor against the base GGUF. |
| [`eval_models.py`](eval_models.py) | Held-out evaluation harness comparing Base `Qwen3.5-2B` (Raw & Grammar) vs Trained Distil SLM (live endpoint, LoRA scale, or offline Distil predictions) vs Gemini teacher, outputting JSON + pitch Markdown table. |
| [`results/`](results/) | [`RESULTS.md`](results/RESULTS.md) (summary), `rtx4060/` (local base runs on Windows + RTX 4060), `distil_runs/` (Distil job ids and scored platform predictions), and the earlier Mac Studio reports from PR #6 (`eval_base_*.json`, `eval_gemini_teacher.json`, `BENCHMARK_TABLE.md`). |
| [`validate_dataset.py`](validate_dataset.py) | Zero-dependency validator enforcing Distil v0.43 config rules, Contract v2 6-key output schema, Screen-before-Question order, referential `target_id` integrity, PII-free `web_search` queries, and zero train/test/JD leakage across both `distil/data/` and legacy `distil/` files. |
| [`score_local.py`](score_local.py) | Legacy/companion OpenAI-compatible scorer with `--lora-scale` toggle. |
| [`test_pipeline.py`](test_pipeline.py) | Pure-stdlib unit tests covering AX sanitization, normalization/ID perturbation, PII rejection, and safety/accuracy scoring. |
| [`config-qwen35-2b.yaml`](config-qwen35-2b.yaml), [`config-qwen3-1.7b.yaml`](config-qwen3-1.7b.yaml), [`config-qwen35-4b.yaml`](config-qwen35-4b.yaml), [`config-qwen3-4b.yaml`](config-qwen3-4b.yaml), [`config.yaml`](config.yaml) | Parallel student configs sharing identical Contract v2 hyperparameters and fixed teacher/judge `zai.glm-5.3-low-thinking`. |

---

## Decision Contract (`output_is_json: true`)

Contract v2 (see [`docs/BUILD_PLAN.md`](../docs/BUILD_PLAN.md)). The same frozen pruner (`prune_elements_contract_v2`, <=60 elements, <=120-char titles, `AXSecureTextField` redacted) and Screen-before-Question serializer feed both `distil/data/` and `engine/server.py`.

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

> **Hygiene:** Never commit `.gguf`, `.safetensors`, `slm-out/`, `models/`, or API keys.
