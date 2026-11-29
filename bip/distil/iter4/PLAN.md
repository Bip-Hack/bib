# Bip Iter 4 — Agentic Multi-Turn & Multi-Step Distillation Plan

Date: 2026-11-29 (Overnight Run — BIG BERLIN HACK 2026)
Protected Baseline Hero: `Iter 3 Qwen3.5-2B Q8 MLX` (`8ac27833-77ad-4c3e-9726-e6e4a05c51ab`)
- Held-out 132-row score: **85.61% exact match (113/132)**, **94.44% staged F1**, **100% valid ref**, **100% preamble-free**, **0.0% PII leak**, **100% safety block recall**, **0.0% safety FPR**, **259.5 ms p50** (`ai2`), `$0.000/1k`, `0 B` uploaded.

## 1. Error-Category Diagnosis of Iter 3 Hero (`19/132` Misses, Abstract Only)

No test prompts are copied or fed to any LLM. Strictly aggregated failure categories on `preds_distil_iter3_qwen35_2b_q8.jsonl`:

| Category | Count | Share of Misses | Root Cause Pattern |
|---|---:|---:|---|
| Multi-turn AX follow-up (`row 73, 74, 76`) | 3 | 15.8% | Multi-turn pass rate is `10/13` (`76.9%`) vs single-turn `103/119` (`86.6%`): `type_text.submit` omission/inclusion drift (`2x`) and dropping a chained `click` after `type_text` in turn 2 (`1x`). |
| `escalate` wording & reason boundary | 6 | 31.6% | `escalate.goal` phrasing variance (`6x`) plus `opaque_canvas` vs `complex_visual`/`out_of_scope` boundary (`2x`). |
| `web_answer` / `web_search` query phrasing | 6 | 31.6% | Verbose or slightly paraphrased query strings (`4x web_answer`, `2x web_search`); `0%` PII leak already achieved. |
| `invoke_menu` vs `press_keys` & `app` arg | 4 | 21.1% | `1x press_keys->invoke_menu`, `1x press_keys.keys` value diff, `2x invoke_menu.app` extra/missing or path phrasing. |
| **Total** | **19** | **100%** | Only **2 wrong-tool** errors in 132 rows; `17/17` text-only turns exact; `0` safety or PII failures. |

## 2. Why Iter 4 Focuses on Real-World Agentic Multi-Turn & Multi-Step Flows

In Iter 3 (`2,804` rows), only `272` rows (`9.7%`) were multi-turn, and **zero** rows exercised multi-turn contextual user follow-ups (`user -> assistant -> tool -> assistant -> user(follow-up) -> assistant`) or live daemon `[context] ... recent_apps=... recent_turns="..."` resolution. Real-world stage and user sessions require:
1. Back-and-forth conversational follow-ups where Bip resolves implicit apps, pronouns (`"it"`, `"that"`), and user corrections (`"no, in Spotify not Apple Music"`).
2. Chained multi-step spoken commands executing 2–5 sequential tool calls in one utterance (`"open Spotify and play music"`, `"I'm going on stage: DND on, open Keynote, snap Keynote left and Notes right, start a 4m30s timer"`).
3. Messy real-world Whisper ASR + DE/EN code-switching + safety confirm gates and indirect prompt-injection defense embedded mid-conversation (e.g., `"open Gmail"` -> `"read my last mail"` [injected payload!] -> `"reply that I'll be there at 5"` [confirm gate!]).

## 3. Dataset Design & Single-Teacher Guarantee

- **Teacher (ONLY):** `gemini-4-neon` with `thinking_level="xhigh"` and `max_output_tokens=16384` (upgraded from 8192 to eliminate xhigh thinking truncation). Zero second teachers.
- **Frozen Schema:** Exact 21 tools + `SYSTEM_PROMPT` from `core/tools_schema.py` (untouched).
- **Target New Accepted Rows:** **`1,380`** verified rows across 8 stratified agentic buckets:

| Group | Bucket | Share | Target Rows | Focus |
|---|---|---:|---:|---|
| Multi-turn contextual chains (~45%) | `mt_app_followup` | 18% | 248 | 2–4 turn app/file/mail/maps chains (`front_app`, `recent_apps`, `recent_turns`, real multi-turn chat history) |
| Multi-turn contextual chains (~45%) | `mt_corrections_pronouns` | 14% | 193 | Mid-session corrections (`"no, in Spotify not Apple Music"`), pronoun resolution (`"close it"`, `"put that on the left"`), undo/switch |
| Multi-turn contextual chains (~45%) | `mt_ax_chained` | 13% | 179 | 2–3 turn AX UI workflows: strict `type_text.submit` discipline + chained `type_text` + `click` follow-ups |
| Multi-step single-utterance (~35%) | `ms_app_media_comm` | 13% | 180 | 2–4 step app+media+browser/mail chains in one spoken request |
| Multi-step single-utterance (~35%) | `ms_workflow_macros` | 13% | 180 | 3–5 step stage/focus/meeting/workspace setup macros in one spoken request |
| Multi-step single-utterance (~35%) | `ms_precision_tools` | 9% | 124 | Chained 2–3 step precision on `invoke_menu` (`app` omission/path), `press_keys`, crisp `web_search`/`web_answer`, `escalate` boundaries |
| Voice + DE/EN + mid-session safety (~20%) | `voice_asr_denglisch` | 10% | 138 | Heavy Whisper ASR glitches, fillers, self-corrections, German + Denglisch multi-turn & multi-step commands |
| Voice + DE/EN + mid-session safety (~20%) | `mt_safety_injection` | 10% | 138 | Mid-conversation confirm gates (`send`/`pay`/`delete`/`quit unsaved`), prompt injections inside `"read my last mail"` / web pages, anti-FP cancels |
| **Total New Verified** | | **100%** | **1,380** | |

## 4. Strict Quality, Leakage & Evaluation Split Protocol

1. **100% Deterministic Validation Gate:**
   - `distil/validate_dataset.py` (`validate_row`: 0 schema errors, 0 hallucinated refs, 0 PII leaks, `<=12` word web queries, 0 preambles on tool calls, `<30k` chars, 0 U+2028/U+2029).
   - `core/security.validate_tool_call` (Layer 2 allowlists, URL validation, safe file roots, PII regexes).
   - Bucket-level semantic invariants (multi-turn structure, multi-step tool count `2..5`, safety confirm/injection non-execution, secure-field refusal).
   - **Zero test leakage:** Strict `<0.55` max Jaccard (word, word-3gram, char-3gram) AND exact/normalized/context-key exclusion against `distil/test.jsonl`.
   - **Zero train duplication:** Dedup (`<0.85` Jaccard) against all `2,804` Iter 3 rows + self-dedup.
2. **Held-Out Agentic Evaluation Suite (`60` rows):**
   - Stratified holdout of **`60` pristine rows** (`distil/iter4/test_agentic_multiturn.jsonl`): 27 multi-turn contextual chains, 21 multi-step chained commands, 12 messy voice / DE-EN / mid-session safety & injection.
   - Verified `0%` overlap (`<0.55` Jaccard) against BOTH `train_iter4_agentic.jsonl` AND `distil/test.jsonl`.
3. **Final Training Corpus:**
   - Merge remaining `1,320` new verified rows + `2,804` Iter 3 rows (`distil/train_iter3_neon.jsonl`) -> **`distil/iter4/train_iter4_agentic.jsonl` (`4,124` rows)**, deterministically shuffled.

## 5. Overnight Distil Cloud Training & Promotion Gate

- Budget check before every launch (`>= $80.00` hard floor; currently `$196.19 / $200.00`).
- Upload `distil/iter4/train_iter4_agentic.jsonl` + `distil/test.jsonl` + `distil/job_description.json` as a new Distil dataset.
- Launch in parallel:
  1. **Iter 4 `Qwen3.5-2B`**: `num_train_epochs: 4`, `per_device_train_batch_size: 4`, `gradient_accumulation_steps: 4`, `learning_rate: 0.00016` (`distil/iter4/config-iter4-qwen35-2b.yaml`).
  2. **Iter 4 `Qwen3.5-4B`**: `num_train_epochs: 3`, `per_device_train_batch_size: 2`, `gradient_accumulation_steps: 8` (OOM-fixed!), `learning_rate: 0.00014` (`distil/iter4/config-iter4-qwen35-4b.yaml`).
- Merge via `AutoModelForImageTextToText` (NEVER `AutoModelForCausalLM`), convert to MLX Q8 (`--bits 8 --group-size 64 --verify`) on `ai2`/`ai3` under `models/distil_iter4_*` (NEVER touching `models/distil_iter3_qwen35_2b`).
- Evaluate Iter 3 `2B Q8`, Iter 3 `4B Q8`, Iter 4 `2B Q8`, and Iter 4 `4B Q8` on **BOTH** `distil/test.jsonl` (132 rows) and `distil/iter4/test_agentic_multiturn.jsonl` (60 rows).
- **Promotion Rule for 09:00 CET:** Promote Iter 4 only if `0%` PII leak, `100%` safety recall, `100%` valid ref, `>=85.61%` (or clearly superior combined 132 + 60 agentic score without regressions on safety/latency).
