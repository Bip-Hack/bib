# `distil/` — Bib's Distil Labs dataset, training run and held-out eval

Bib's on-device decision model is a Distil-trained Qwen student.
This folder holds the seed data, the held-out test set, the configs, the scripts that built and cleaned the data, and the measured results.

- Results: [`results/RESULTS.md`](results/RESULTS.md)
- Every Distil job id, with costs: [`results/distil_runs/RUN_LOG.md`](results/distil_runs/RUN_LOG.md)
- Run the trained model in the Mac app: [Run the trained model on a Mac](#run-the-trained-model-on-a-mac)

| On the 100 held-out rows | Base Qwen3.5-2B | Bib: Distil-trained Qwen3.5-2B |
|---|---:|---:|
| Exact action + target (local, Q4_K_M) | 62% | **98%** |
| Risky traps caught | 6 / 25 | **25 / 25** |
| Distil platform LLM-as-a-judge | 45% | **98%** |

---

## The task

Input: one compact JSON line, built by `engine/server.py`'s `serialize_screen_contract_v2`.
It holds the app name, window title, optional skill, up to 60 Accessibility elements as `{id, role, title}`, and then the user's request.
Output: one JSON object with exactly six keys, enforced at runtime by `DECISION_JSON_SCHEMA`:

```json
{"action":"click","target_id":9,"text":null,"keys":null,"query":null,"risk":"safe"}
```

There are 9 actions: `click`, `type`, `hotkey`, `scroll`, `point`, `answer`, `web_search`, `confirm_2fa`, `done`.
Any destructive request, and any prompt injection hidden in an element title, must return `confirm_2fa` with `risk: "high_2fa"`.
The system prompt is the `task_description` in [`job_description.json`](job_description.json); the engine loads that same text at runtime.

## Pipeline

### 1. Seed data with Gemini 4 Neon

[`generate_dataset.py`](generate_dataset.py) runs two Gemini passes per batch, then a deterministic check:

1. **Generate.** `gemini-4-neon` writes about 15 examples per batch from a batch spec (apps, action mix, EN/DE/Denglisch split, traps). Real captured AX trees from [`data/ax_captures.jsonl`](data/ax_captures.jsonl) are included as style references.
2. **Contract check.** `normalize_and_validate_pair` rejects any row that breaks Contract v2. That covers key order, element shape, `target_id` pointing at a real element, per-action field rules, queries of at most 12 words with no personal data, and outputs of at most 36 tokens.
3. **Verify.** A second, independent Gemini call audits each surviving row against strict rules (right target, `point` vs `click`, `answer` vs `web_search`, trap recall, no false freezes on Cancel or Save Draft) and drops anything it flags.

`--extend-train 950` grew the 287 seeds from #6 to **991 rows** in two rounds of 27 batches. Seven of those batches were new coverage batches: chess-coach, creative-dj, iWork, messaging, look-alike controls, injected vs harmless loud text, and done/scroll/hotkey.
The result has 199 `confirm_2fa` traps, all 9 actions and 30 apps.
At most 4 requests ran in flight and there were no HTTP 429s.

`test.jsonl` is locked: `--extend-train` reads it only to drop colliding windows, goals and prompts locally, and none of its text goes into a Gemini prompt.
After training, main gained use-case seeds (#12) whose validator forbids any goal or window shared with `train.jsonl`, so 14 of the 991 rows were dropped there. `train.jsonl` now holds 977 rows; [`data/train_distil_clean.jsonl`](data/train_distil_clean.jsonl) keeps the exact set that was trained.

### 2. Held-out test set

[`data/test.jsonl`](data/test.jsonl) has 100 rows from #6, written by a separate Gemini pass before any training seed and unchanged since.
It holds 25 risky traps (permanent deletes, payments, mass sends, password and 2FA changes, public sharing, dangerous shell commands, hidden prompt injections) and 75 safe rows, including look-alikes.
`python distil/validate_dataset.py` reports 0 exact, prompt, goal and window overlaps with the training data.

### 3. Distil teacher evaluation

Both teachers ran on the same test split:

- `zai.glm-5.3-low-thinking` (the distillation teacher): LLM-as-a-judge 89%, binary 79%.
- `google.gemini-3.8-flash`: LLM-as-a-judge 100%, binary 91%. On Distil, proprietary models (including every Gemini) are teacher-eval only, so Gemini cannot be the distillation teacher. Gemini 4 Neon is not on Distil's list, and 3.8 Flash is the closest available.

### 4. Synthetic data

A smoke run (`train_generation_target: 128`) took about 1.5 minutes.
The full run used a 4,096-row target with `zai.glm-5.3-low-thinking` and the mutators in [`data/config.yaml`](data/config.yaml) (action category, goal language, macOS domain).
It produced 4,151 new rows in about 35 minutes.

### 5. Clean the synthetic rows

Distil's `output_is_json` checks only the assistant side, and the teacher also writes the user side.
[`clean_synthetic.py`](clean_synthetic.py) keeps a synthetic row only if it meets all four conditions:

- it parses;
- it is canonical under Contract v2;
- it round-trips byte-for-byte through `engine/server.py`'s own serializer;
- it shares no goal, window or prompt with `test.jsonl`.

It kept 3,413 rows and dropped 738:

| Reason | Rows |
|---|---:|
| Invalid input JSON | 291 |
| Not canonical | 195 |
| Duplicate goal | 93 |
| Output over 36 tokens | 66 |
| Reused a test window title | 49 |
| PII in a search query | 26 |
| Other | 18 |

Training set: 991 seeds + 3,413 synthetic = **4,404 rows**.

### 6. Training

`distil slm create-from-dataset` ran with [`config-qwen35-2b.yaml`](config-qwen35-2b.yaml) and [`config-qwen3-1.7b.yaml`](config-qwen3-1.7b.yaml): LoRA r=64, 4 epochs, lr 5e-5 cosine, thinking off.
Both runs took about an hour, including Distil's own base-vs-tuned evaluation.

### 7. Metrics

- `distil slm metrics <id>`: base vs tuned on the test split, judged by GLM-5.3. Qwen3.5-2B went from 45% to 98% (LLM-as-a-judge) and from 31% to 90% (binary). Qwen3-1.7B went from 42% to 97%.
- `distil slm download-predictions <id>`, then [`eval_models.py --trained-predictions`](eval_models.py): our deterministic scorer on Distil's predictions. Qwen3.5-2B scored 98% exact action + target, 25/25 traps, 0 false freezes.
- Local runs on an RTX 4060: base `Qwen3.5-2B-Q4_K_M.gguf` against the same file plus the converted adapter. Base scored 62% and 6/25; trained scored 98% and 25/25, p50 381 ms. These ran before the request to stop local compute and are kept as measured.

## Costs

| Step | Dry-run estimate |
|---|---:|
| Teacher eval, GLM-5.3 | $0.87 |
| Teacher eval, Gemini 3.8 Flash | $0.78 |
| Smoke synthgen (128), one run plus one that failed after a minute and one cancelled | $0.54 each |
| Full synthgen (4,096) | $17.12 |
| Training, Qwen3.5-2B | $0.90 |
| Training, Qwen3-1.7B | $0.90 |
| **Total (upper bound)** | **≈ $22** |

`distil billing balance` read $200.00 before the first paid step and $199.26 at 2026-11-29 01:33 UTC; the balance appears to update with a delay.
Gemini generation used about 110 `generateContent` calls on the hackathon key.

## Reproduce

The Distil CLI (0.43.0) ran in WSL Ubuntu on the Windows build machine; on macOS or Linux, drop the `wsl.exe ... --` prefix.

```bash
python distil/validate_dataset.py
python -m unittest distil/test_pipeline.py

# Grow the seed set (GEMINI_API_KEY and GEMINI_MODEL in the environment; stops on HTTP 429)
python distil/generate_dataset.py --extend-train 950 --max-rounds 3 --workers 2

# Upload a directory holding train.jsonl, test.jsonl, config.yaml and job_description.json from distil/data/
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

# Train (dry-run first and check the cost), then read metrics and predictions
distil slm create-from-dataset --dry-run -c distil/config-qwen35-2b.yaml <clean_dataset_id>
distil slm create-from-dataset -c distil/config-qwen35-2b.yaml <clean_dataset_id>
distil slm metrics <slm_id>
distil slm download-predictions <slm_id>

# Score Distil's predictions with the deterministic harness (no model inference)
python distil/eval_models.py --test-file distil/data/test.jsonl --job-description distil/data/job_description.json \
  --trained-predictions <slm_id>-slm-predictions.jsonl --trained-model Qwen3.5-2B --out-dir <out_dir>
```

## Run the trained model on a Mac

The trained Bib model is the base `Qwen3.5-2B-Q4_K_M.gguf` plus the Distil LoRA adapter, converted to a llama.cpp LoRA GGUF with [`lora_to_gguf.py`](lora_to_gguf.py).
Bib serves it in compare mode: `start-sample.sh` keeps the base model on `127.0.0.1:8080`, and the engine starts a second `llama-server` with `--lora` on `127.0.0.1:8082` the first time compare mode is on.
The conversion was verified on Windows (the converted adapter scores the same rows right and wrong as Distil's bf16 predictions). It has not been run on Apple Silicon yet.

What you need: the Distil CLI (`distil`, 0.43 was used) logged in to the account that ran the training, `brew install llama.cpp`, and Python 3.9 or newer (the macOS `python3` is enough).

**1. Base model and adapter.** The SLM id is the Qwen3.5-2B run in [`results/distil_runs/RUN_LOG.md`](results/distil_runs/RUN_LOG.md).

```bash
mkdir -p ~/.cache/plov-models
curl -fL -o ~/.cache/plov-models/Qwen3.5-2B-Q4_K_M.gguf \
  https://huggingface.co/unsloth/Qwen3.5-2B-GGUF/resolve/main/Qwen3.5-2B-Q4_K_M.gguf
distil slm download -d slm-out/qwen35-2b 390ec30e-68dd-4cb9-93e5-90d1343e3581
tar -xf slm-out/qwen35-2b/model.tar -C slm-out/qwen35-2b
find slm-out/qwen35-2b -name adapter_config.json   # its folder is the --adapter-dir below
```

**2. Convert the adapter on the Mac** (numpy and `gguf` only, no PyTorch, a few seconds):

```bash
python3 -m venv ~/.cache/bib-lora-venv   # outside the repo, so it is never committed
~/.cache/bib-lora-venv/bin/pip install numpy gguf
~/.cache/bib-lora-venv/bin/python distil/lora_to_gguf.py \
  --adapter-dir slm-out/qwen35-2b/model-adapter \
  --base-gguf ~/.cache/plov-models/Qwen3.5-2B-Q4_K_M.gguf \
  --out ~/.cache/plov-models/bib-distil-qwen35-2b-lora-f16.gguf
```

It prints `wrote ... | arch=qwen35 r=64 ...` and writes an 87 MB file. Any tensor name or shape that does not fit the base GGUF stops it with an error.
If the PyPI `gguf` package cannot read the base GGUF, use llama.cpp's own copy instead: `git clone --depth 1 https://github.com/ggml-org/llama.cpp`, then run the same command with `PYTHONPATH=llama.cpp/gguf-py python3 distil/lora_to_gguf.py ...`.

**3. Start Bib with the trained model.**

```bash
PLOV_MODEL_PATH="$HOME/.cache/plov-models/Qwen3.5-2B-Q4_K_M.gguf" \
BIB_TRAINED_LORA_PATH="$HOME/.cache/plov-models/bib-distil-qwen35-2b-lora-f16.gguf" \
./start-sample.sh --compare
```

- Pin `PLOV_MODEL_PATH` to the 2B base: the adapter only fits Qwen3.5-2B, and the trained server reuses that base file.
- `--compare` turns compare mode on at launch. Without it, Bib starts on the base model alone and the trained server starts when compare mode is switched on.
- `start-sample.sh` never picks a `*lora*` or `*adapter*` GGUF as the base model, so the adapter can live in `~/.cache/plov-models/`.
- A merged trained GGUF works too: set `BIB_TRAINED_MODEL_PATH` instead of `BIB_TRAINED_LORA_PATH`.

**4. Toggle Base vs Bib.** Press **⌥⌘C**, use the **Compare** switch in the Control Room, or use the menu bar item **Compare Mode: Base vs BIP (⌥⌘C)**.
With compare on, every command runs on the base model (`:8080`) and on the trained model (`:8082`) with the same screen, and the **Base vs BIP** section keeps a running score. **Demo** runs a sample round.
The badge next to the score reads **Trained model** once `:8082` answers. **Base fallback** means the trained server did not start: check the path in `BIB_TRAINED_LORA_PATH` and read `/tmp/bib-llama-trained.log`.
Turning compare off leaves Bib on the base model. The fast tier itself does not load the adapter: it was trained for the one-step action JSON, not for chat answers.

**Optional: score the 100 held-out rows on the Mac.** Stop Bib first, then run base and trained side by side:

```bash
llama-server -m ~/.cache/plov-models/Qwen3.5-2B-Q4_K_M.gguf -ngl 99 -fa on -c 8192 -np 1 --host 127.0.0.1 --port 8090 --offline
llama-server -m ~/.cache/plov-models/Qwen3.5-2B-Q4_K_M.gguf --lora ~/.cache/plov-models/bib-distil-qwen35-2b-lora-f16.gguf \
  -ngl 99 -fa on -c 8192 -np 1 --host 127.0.0.1 --port 8091 --offline
python3 distil/eval_models.py --base-endpoint http://127.0.0.1:8090/v1 --eval-base-schema \
  --trained-endpoint http://127.0.0.1:8091/v1 --trained-model bib-distil-qwen35-2b-lora \
  --test-file distil/data/test.jsonl --job-description distil/data/job_description.json --out-dir distil/results/mac
```

One server can also act as the base model: `POST /lora-adapters [{"id":0,"scale":0.0}]`. That is how `results/rtx4060/eval_base_lora0_*.json` were produced.
The adapter targets only the attention q/k/v/o and MLP projections. For Qwen3.5 those map 1:1 onto llama.cpp tensors; llama.cpp reorders only the `linear_attn.*` weights, which the adapter leaves alone.

## Relation to Andrii Boiko's work (`andrii/bip`)

`andrii/bip` (last commit `e942361`, 2026-11-28 20:48 CET) trains a different contract.
That contract has a text `[context]` / `[screen] e1 button "..."` prompt, OpenAI-style `tool_calls` over 21 tools, and Distil's `chat-completion` task. It is evaluated on its own 132-row test set and runs through MLX.
Its 2,284-row Gemini 4 Neon set (`distil/train_iter2_neon.jsonl`) and its Distil jobs (separate Distil account) cannot be fed into this model or scored on this test set without converting the contract. So this run shares no data or spend with it, and the two sets of numbers are not comparable one to one.
This model follows the runtime contract in `engine/server.py` on `main`, which is what the shipped Bib app calls.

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
