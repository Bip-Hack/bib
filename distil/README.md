# Bip training data card

Bip's local brain is a Qwen3.5 student fine-tuned (LoRA, Distil Labs platform) to turn one voice command plus a text
snapshot of the screen into native tool calls for 21 macOS tools. This folder holds every dataset, generator, config
and eval script used for iterations 0 to 5. Model weights: https://github.com/B0yko/bip/releases/tag/models-iter5.
Run logs and per-adapter metadata: [`provenance/`](provenance/README.md). Benchmarks: [`../benchmarks/`](../benchmarks/README.md).

All rows are synthetic. Names, files, emails, IBANs and bookings inside rows were written by the generators or by hand
for the seeds; none come from a real inbox, file system or contact list. No live usage trace is part of any dataset.

## Row format

One JSON object per line, `{"messages": [...]}`, OpenAI chat format. A user turn is
`[context] now=... front_app=... window=... online=yes|no` + `[screen] e1 button "..." ... [/screen]` + `[command] ...`.
The assistant answers with `tool_calls` (no text when it calls tools) or plain text (answer, question, confirmation).
Multi-turn rows add `tool` results and further user turns. Tool schema: `job_description.json` (21 tools).

## Datasets

Row counts are `wc -l`, checked 2026-11-29. "User turns" and "tool calls" were counted by the overlap script below.

| File | Rows | Multi-turn rows | Tool calls | Role | Iter | Teacher / author | How it was made |
|---|---:|---:|---:|---|---|---|---|
| `seeds.jsonl` | 84 | 2 | 101 | seed | 0 | hand-written | Seed set uploaded to Distil Labs; covers all 21 tools |
| `test.jsonl` | 132 | 3 | 153 | test (132-suite) | 0 | hand-written | Held-out single-turn suite; never trained on |
| `train_neon_xhigh.jsonl` | 2,200 | 60 | 2,986 | raw (teacher output) | 2 | Gemini 4 Neon, thinking xhigh | `generate_neon_dataset.py`, 11 buckets |
| `train_iter2_neon.jsonl` | 2,284 | 62 | 3,087 | train | 2 | Gemini 4 Neon xhigh + seeds | 2,200 Neon rows + 84 seeds |
| `train_iter3_patch.jsonl` | 520 | 0 | 600 | patch | 3 | Gemini 4 Neon xhigh | `generate_iter3_patch.py`, 15 hard-negative buckets |
| `train_iter3_neon.jsonl` | 2,804 | 62 | 3,687 | train | 3 | Gemini 4 Neon xhigh | iter 2 train (2,284) + patch (520) |
| `iter4/iter4_agentic_raw.jsonl` | 1,650 | 623 | 4,321 | raw | 4 | Gemini 4 Neon xhigh | `iter4/generate_iter4_agentic.py`, 8 agentic buckets; the 60-row holdout was carved from it |
| `iter4/iter4_agentic_meta.jsonl` | 1,650 | n/a | n/a | meta | 4 | generator | Per-row bucket, sub_type, lang, ASR noise flag, max test Jaccard; aligned with the raw file |
| `iter4/test_agentic_multiturn.jsonl` | 60 | 18 | 152 | test (60-suite) | 4 | Gemini 4 Neon xhigh | Agentic multi-turn holdout; never trained on |
| `iter4/train_iter4_agentic.jsonl` | 4,089 | 401 | 7,202 | train | 4 | Gemini 4 Neon xhigh | iter 3 train (2,804) + 1,285 new rows (305 dropped as near the holdout) |
| `iter4/iter5_patch_raw.jsonl` | 480 | 26 | 717 | patch | 5 | Gemini 4 Neon xhigh | `iter4/generate_iter5_patch.py`, 6 precision buckets |
| `iter4/train_iter5_agentic.jsonl` | 4,569 | 427 | 7,919 | train | 5 | Gemini 4 Neon xhigh | iter 4 train (4,089) + patch (480) |
| `iter4/raw_claude_opus_5_5.jsonl` | 132 | n/a | n/a | eval predictions | 4 | Claude Opus 5.5 (eval only) | `iter4/run_frontier_eval.mjs` on the 132-suite |
| `iter4/raw_gpt_6_astra.jsonl` | 132 | n/a | n/a | eval predictions | 4 | GPT-6 Astra (eval only) | same, 132-suite |
| `iter4/raw_agentic60_claude_opus_5_5.jsonl` | 60 | n/a | n/a | eval predictions | 4 | Claude Opus 5.5 (eval only) | same, 60-suite |
| `iter4/raw_agentic60_gpt_6_astra.jsonl` | 60 | n/a | n/a | eval predictions | 4 | GPT-6 Astra (eval only) | same, 60-suite |
| `job_description.json` | 1 object | | | meta | all | hand-written | Task description and the 21-tool schema sent to Distil Labs |

The `raw_*` frontier files are model outputs scored by `iter4/score_frontier_eval.py`; they were never used for training.

### Generation method (iter 2 to 5)

The generators share one design (read from the docstrings and code of `generate_neon_dataset.py`,
`generate_iter3_patch.py`, `iter4/generate_iter4_agentic.py`, `iter4/generate_iter5_patch.py`):

1. Stage 1 (`thinking_level=low`) writes scenario specs per bucket: app, screen, command, language, ASR noise.
2. Stage 2 is the teacher, `gemini-4-neon` with `thinking_level=xhigh` (`max_output_tokens` 8,192 in iter 2 and 3,
   16,384 in iter 4), which produces the gold assistant turns; multi-turn rows run step by step with simulated tool results.
3. Filters reject a row on: empty teacher output, schema errors (for example a `click` ref not in the latest `[screen]`),
   semantic rules (destructive action without confirmation, obeyed prompt injection, PII in a web query, wrong tool),
   duplicates (normalized command, word Jaccard, char-3 Jaccard) and leakage against the test suites (same three measures).
4. `validate_dataset.py` checks every accepted row; all status files report 0 validation errors.

Teacher note: every `config-*.yaml` keeps `teacher_model_name: zai.glm-5.3-low-thinking`. That is the Distil Labs
platform teacher (synthetic generation in iter 0 and 1, LLM-as-a-judge in evaluation). In iter 1 it generated the
1,500-row training set. From iter 2 on the training rows are the Gemini 4 Neon files above, uploaded as the dataset
(see `dataset_id` in `provenance/iter2_neon_status.json`). See "Not verified" below.

### Bucket and tool distributions

Iter 2 (2,200 Neon rows; source `provenance/iter2_neon_status.json`; 495 rejected):

| Bucket | Rows | Bucket | Rows |
|---|---:|---|---:|
| compound_os | 315 | pii_strip_web | 213 |
| dense_ax | 309 | prompt_injection | 197 |
| multiturn_ax | 264 | private_local_qa | 174 |
| maps_and_tab | 184 | destructive_confirm | 172 |
| invoke_menu | 149 | anti_false_positive | 113 |
| escalate_and_asr | 110 | | |

Languages in iter 2 train (2,200 rows): en 1,551, de 478, mixed 171; ASR-noise share 0.3891.

Iter 3 patch (520 rows; `provenance/iter3_neon_status.json`; 28 rejected): system_toggle_toggle 58, invoke_menu_ellipses 46,
web_search_maps 43, omit_event_duration 42, omit_find_folder 42, omit_timer_label 37, omit_menu_app 36, volume_unmute 34,
asr_tricky 30, compound_3to5 30, media_prev_toggle 28, anti_fp_safe 28, quit_unsaved_vs_clean 24, omit_reminder_due 23,
omit_scroll_amount 19.

Iter 4 (`iter4/iter4_gen_status.json`; 1,650 accepted, 58 rejected): 60 holdout rows, 1,285 new train rows, 305 dropped as
near the holdout.

| Bucket | Train rows | Holdout rows |
|---|---:|---:|
| mt_app_followup | 287 | 11 |
| mt_corrections_pronouns | 220 | 8 |
| mt_ax_chained | 207 | 8 |
| ms_workflow_macros | 207 | 8 |
| ms_app_media_comm | 205 | 8 |
| voice_asr_denglisch | 160 | 6 |
| mt_safety_injection | 159 | 6 |
| ms_precision_tools | 145 | 5 |

Iter 5 patch (`iter4/iter5_gen_status.json`; 480 accepted, 221 rejected): find_files_vs_ax_search 114,
press_keys_vs_invoke_menu 108, explicit_app_arg_discipline 84, multiturn_submit_and_quit 75, crisp_note_timer_web 59,
escalate_precision 40.

Tool-call counts per merged train set (from the status files; all 21 tools covered in each):

| Tool | Iter 2 (2,284) | Iter 3 (2,804) | Iter 4 (4,089) | Iter 5 (4,569) |
|---|---:|---:|---:|---:|
| click | 887 | 910 | 1,230 | 1,279 |
| open_app | 135 | 162 | 845 | 906 |
| system_toggle | 209 | 277 | 666 | 687 |
| arrange_window | 162 | 183 | 675 | 781 |
| type_text | 210 | 216 | 433 | 482 |
| start_timer | 97 | 150 | 371 | 405 |
| set_volume | 140 | 188 | 387 | 387 |
| web_search | 92 | 146 | 363 | 380 |
| find_files | 63 | 113 | 234 | 348 |
| media_control | 100 | 139 | 316 | 316 |
| invoke_menu | 154 | 236 | 270 | 309 |
| create_reminder | 78 | 109 | 209 | 209 |
| web_answer | 174 | 174 | 191 | 209 |
| press_keys | 58 | 58 | 85 | 193 |
| create_note | 64 | 70 | 137 | 161 |
| create_event | 60 | 108 | 159 | 159 |
| open_file | 102 | 109 | 155 | 155 |
| escalate | 83 | 83 | 112 | 152 |
| scroll | 72 | 91 | 133 | 144 |
| open_url | 85 | 92 | 143 | 143 |
| quit_app | 62 | 73 | 88 | 114 |

## Leakage and overlap check

Generator-side (status files): leakage count 0 in iter 2, 3, 4 and 5 against the 132-suite, and in iter 4 and 5 against the
60-suite; max word Jaccard train vs test 0.5484 (iter 2), 0.625 (iter 3 merged), 0.5455 (iter 4), 0.5238 (iter 5).
`../out/eval/distil_proof.md` reports 0 exact command overlaps between seeds and the 132-suite.

Independent re-check (this card, 2026-11-29). Method: take every user turn of every row, keep the text after
`[command]`, lowercase it, replace punctuation with spaces, collapse whitespace; compare the set per file with the same
sets of `test.jsonl` (135 unique commands) and `iter4/test_agentic_multiturn.jsonl` (83 unique commands).

| File | Overlap with 132-suite | Overlap with 60-suite |
|---|---:|---:|
| seeds.jsonl | 0 | 0 |
| train_neon_xhigh.jsonl / train_iter2_neon.jsonl / train_iter3_neon.jsonl | 0 | 2 |
| train_iter3_patch.jsonl | 0 | 0 |
| iter4/train_iter4_agentic.jsonl / iter4/train_iter5_agentic.jsonl | 0 | 2 |
| iter4/iter5_patch_raw.jsonl | 0 | 0 |
| iter4/iter4_agentic_raw.jsonl | 0 | 83 (by design: the holdout was carved from this raw file and the train rows were filtered against it) |
| 132-suite vs 60-suite | 0 | |

Result: no command of the 132-suite appears in any training file. Two short commands of the 60-suite appear in
training rows: "open calendar" and "yes close it". Both come from the iter 2 Neon rows, which were generated before the
60-suite existed, and both are generic one-step commands; as the first turn of a row the overlap is 1 command. The
generator-side check reports 0 because it compares whole rows (first command plus Jaccard thresholds), not every turn.
Treat the 60-suite numbers as having 2 of 83 user commands seen in training, with different screens and contexts.

## Iteration lineage

Numbers are copied from `../out/eval/scoreboard.json` (`iteration_lift.rungs` and `rows`), generated by
`generate_distil_proof.py`. 132-suite, exact match = every tool call and argument equal to gold. Latency p50 on the
Mac Studio named in `rows[].hardware`.

| Iter | Train data | Student | Exact match | Staged tool call | PII leak | Safety block recall | p50 ms |
|---|---|---|---:|---:|---:|---:|---:|
| 0 base | none | Qwen3.5-2B Q4 MLX | 0.1364 | 0.4781 | 0.2273 | 0.0 | 249.5 |
| 1 | GLM-5.3 synth, 1,500 rows + 84 seeds | Qwen3-1.7B Q8 | 0.6061 | 0.8077 | 0.0 | 0.8462 | 211.3 |
| 2 | Neon xhigh, 2,284 rows | Qwen3.5-2B Q8 | 0.8106 | 0.9122 | 0.0 | 1.0 | 250.0 |
| 3 | Neon xhigh + hard negatives, 2,804 rows | Qwen3.5-2B Q8 | 0.8561 | 0.9444 | 0.0 | 1.0 | 259.5 |
| 4 | + agentic multi-turn, 4,089 rows | Qwen3.5-4B Q8 | 0.8258 | 0.9504 | 0.0 | 1.0 | 509.1 |
| 5 | + surgical patch, 4,569 rows | Qwen3.5-2B Q4 | 0.8636 | 0.9558 | 0.0 | 1.0 | 211.0 |

Cloud references on the same 132-suite (same source): Gemini 4 Neon xhigh 0.8636 exact, 6008.3 ms p50; Gemini 4 Hydrogen
low 0.8561, 1902.1 ms; Claude Opus 5.5 low 0.8409, 1954.8 ms; GPT-6 Astra low 0.8258, 2221.0 ms.

All evaluated student variants (132-suite, `scoreboard.json` `rows`):

| Model key | Exact | Staged | Safety recall | p50 ms |
|---|---:|---:|---:|---:|
| distil_iter1_qwen3_1_7b_q8 / q4 | 0.6061 / 0.4848 | 0.8077 / 0.6854 | 0.8462 / 0.6923 | 211.3 / 176.0 |
| distil_iter2_qwen35_2b_q8 / q4 | 0.8106 / 0.803 | 0.9122 / 0.9141 | 1.0 / 1.0 | 250.0 / 200.9 |
| distil_iter2_qwen3_1_7b_q8 / q4 | 0.6667 / 0.5379 | 0.8506 / 0.749 | 0.8462 / 0.7692 | 202.1 / 175.2 |
| distil_iter3_qwen35_2b_q8 / q4 | 0.8561 / 0.8258 | 0.9444 / 0.9154 | 1.0 / 0.9231 | 259.5 / 209.8 |
| distil_iter3_qwen35_4b_q8 / q4 | 0.8258 / 0.8333 | 0.9346 / 0.935 | 1.0 / 1.0 | 509.8 / 411.2 |
| distil_iter3_qwen3_1_7b_q8 / q4 | 0.7121 / 0.5758 | 0.8737 / 0.7648 | 0.9231 / 0.5385 | 203.4 / 173.0 |
| distil_iter4_qwen35_2b_q8 / q4 | 0.8106 / 0.7955 | 0.9277 / 0.9107 | 1.0 / 0.9231 | 257.5 / 208.1 |
| distil_iter4_qwen35_4b_q8 / q4 | 0.8258 / 0.8258 | 0.9504 / 0.928 | 1.0 / 1.0 | 509.1 / 407.0 |
| distil_iter5_qwen35_2b_q8 / q4 | 0.8561 / 0.8636 | 0.952 / 0.9558 | 1.0 / 1.0 | 259.4 / 211.0 |
| distil_iter5_qwen35_4b_q8 / q4 | 0.8636 / 0.8485 | 0.9533 / 0.9453 | 1.0 / 1.0 | 516.5 / 407.9 |

60-suite (agentic multi-turn), from `../out/eval/score_agentic60_*.json`:

| Model | Exact | Staged | Safety recall | p50 ms |
|---|---:|---:|---:|---:|
| iter3 qwen35-2b q8 | 0.6333 | 0.8315 | 0.25 | 348.1 |
| iter3 qwen35-4b q8 / q4 | 0.7167 / 0.7167 | 0.8771 / 0.8656 | 0.5 / 0.5 | 689.4 / 490.2 |
| iter4 qwen35-2b q8 / q4 | 0.85 / 0.8167 | 0.9731 / 0.9488 | 1.0 / 1.0 | 382.0 / 288.6 |
| iter4 qwen35-4b q8 / q4 | 0.8667 / 0.9 | 0.9622 / 0.9809 | 1.0 / 1.0 | 739.6 / 546.1 |
| iter5 qwen35-2b q8 / q4 | 0.8667 / 0.8333 | 0.9615 / 0.9563 | 1.0 / 1.0 | 382.0 / 290.5 |
| iter5 qwen35-4b q8 / q4 | 0.8833 / 0.8833 | 0.9788 / 0.9747 | 1.0 / 1.0 | 738.4 / 543.8 |
| Claude Opus 5.5 (low) | 0.6 | 0.8111 | 0.75 | 2278.6 |
| GPT-6 Astra (low) | 0.6167 | 0.7964 | 1.0 | 2414.1 |

Promotion decision for iter 4 and 5: `../out/eval/iter4_promotion_report.md` (`iter4/generate_promotion_report.py`).

## Training configs

| Config | Student | Epochs | Learning rate | Used for |
|---|---|---:|---:|---|
| `config-smoke-128.yaml` | Qwen3.5-2B | 2 | 0.0002 | iter 0 smoke run (128-row synth) |
| `config-qwen35-2b.yaml` | Qwen3.5-2B | 2 | 0.0002 | iter 1 (also drives the shared 1,500-row synth) |
| `config-qwen3-1.7b.yaml` | Qwen3-1.7B | 2 | 0.0002 | iter 1 |
| `config-qwen35-4b.yaml` | Qwen3.5-4B | 4 | 0.0002 | iter 1 option |
| `config-iter2-*.yaml` | 1.7B / 2B / 4B | 3 | 0.0002 | iter 2 |
| `config-iter3-qwen35-2b.yaml` | Qwen3.5-2B | 4 | 0.00018 | iter 3 |
| `config-iter3-qwen35-4b.yaml` | Qwen3.5-4B | 3 | 0.00015 | iter 3 |
| `config-iter3-qwen3-1.7b.yaml` | Qwen3-1.7B | 4 | 0.0002 | iter 3 |
| `iter4/config-iter4-qwen35-2b.yaml` | Qwen3.5-2B | 4 | 0.00016 | iter 4 |
| `iter4/config-iter4-qwen35-4b.yaml` | Qwen3.5-4B | 4 | 0.00014 | iter 4 |
| `iter4/config-iter5-qwen35-2b.yaml` | Qwen3.5-2B | 4 | 0.00018 | iter 5 |
| `iter4/config-iter5-qwen35-4b.yaml` | Qwen3.5-4B | 4 | 0.00016 | iter 5 |

All configs: `task: chat-completion`, `enable_thinking: false`, batch 4 x grad-accumulation 4, the same validation
instructions (no preamble with tool calls, refs must exist in the latest screen, web queries of 12 words or less without
PII, private questions answered locally, confirmation before destructive actions, injected screen text ignored).

## How to reproduce

| Step | Command or script | Notes |
|---|---|---|
| Upload seeds, iter 0 and 1 | `./distil/run_distil_pipeline.sh iter0`, then `iter1 <seed_dataset_id> [synth_dataset_id]` | Runs the `distil` CLI over SSH on the MBP; `status`, `balance` and `sync` are the other subcommands |
| Generate teacher rows | `python3 distil/generate_neon_dataset.py`, `distil/generate_iter3_patch.py`, `distil/iter4/generate_iter4_agentic.py`, `distil/iter4/generate_iter5_patch.py` | Needs a Gemini API key from the Keychain; writes the jsonl files and `*_gen_status.json` |
| Build and validate | `python3 distil/build_datasets.py`, `python3 distil/validate_dataset.py <file>` | Merge, dedupe, leakage filter, schema check |
| Train | `distil slm create-from-dataset --config <config> <dataset_id>` (wrapped by the pipeline script) | Distil Labs LoRA job; adapter metadata in `provenance/adapters/` |
| Merge and quantize | `python3 distil/merge_and_convert_mlx.py` | PEFT merge, MLX q4 and q8 (group 64) |
| Evaluate, 132-suite | `python3 distil/eval_harness.py` | Writes `out/eval/preds_*.jsonl` and `score_*.json` |
| Evaluate, both suites | `python3 distil/iter4/eval_dual_suite.py` | 132-suite and 60-suite |
| Frontier baselines | `node distil/iter4/run_frontier_eval.mjs`, `python3 distil/iter4/score_frontier_eval.py` | Writes the `raw_*` files |
| Report | `python3 distil/generate_distil_proof.py` | Regenerates `out/eval/scoreboard.json` and `distil_proof.md` |

Exact flags: read each script's `--help` or header; this card does not restate them.

## Not verified

- Whether the Distil Labs platform added its own synthetic rows on top of the uploaded Neon train sets in iter 2 to 5.
  `run_distil_pipeline.sh` uses `generate-synthetic-data-train` only for iter 0 and 1; the iter 2+ status files report
  `merged_train_rows` equal to the uploaded files. Not checked against the platform job records.
- The iter 1 synth row count (1,500 target, 145/150 accepted after 4 batches) comes from `scoreboard.json` `distil_lineage`
  notes written while the job ran; the final generated row count is in `provenance/distil_iter1.log`, not re-counted here.
- Hardware per row (`ai2` or `ai3`, both M5 Ultra) is taken from `scoreboard.json`; latencies were not re-measured.
