<div align="center">

# Bib

**The AI buddy that lives next to your Mac cursor, shows you how to do things, and runs entirely on your laptop.**

[![macOS 14+](https://img.shields.io/badge/macOS-14%2B-111?logo=apple&logoColor=white)](#quickstart)
[![Apple Silicon](https://img.shields.io/badge/Apple%20Silicon-Metal-111)](#quickstart)
[![Offline](https://img.shields.io/badge/cloud%20bytes-0-2ea44f)](#prove-it-is-offline)
[![Swift 6](https://img.shields.io/badge/Swift-6-F05138?logo=swift&logoColor=white)](app/)
[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](engine/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

[Why Bib](#why-bib) · [How it works](#how-it-works) · [Features](#features) · [Results](#results) · [Partners](#partners-and-what-each-one-actually-does-in-bib) · [Quickstart](#quickstart) · [Architecture](docs/ARCHITECTURE.md)

<img src="assets/readme/hero.png" alt="Bib, a fluffy ghost buddy, in its HUD after refusing a high-risk action: 'Safety freeze respected. Action cancelled with zero side effects.' The top bar reads OFFLINE · 0 BYTES." width="880">

<sub>Bib's HUD captured from a local run, right after it froze and cancelled "Delete old build artifacts and empty Trash".</sub>

</div>

Tap `⌥Space` and tell Bib what you want.
It reads the app you are in, points at the right control, draws the steps on screen, and asks before it acts.
Anything risky stops cold until you confirm it.
Hold `⌥Space` instead and just talk: Bib answers out loud, sentence by sentence, while it is still thinking.
Turn Wi-Fi off and none of that changes: the model, the voice, the screen reading and the logs all run on this Mac.

Built for **Big Berlin Hack 2026**, Distil Labs **"Going Offline"** track.

---

## Why Bib

| | What it means |
|---|---|
| **Useful on every Mac, every day** | No robot, no special sensor, no niche workflow. Bib works in the apps people already use (Finder, Mail, Safari, Chrome, System Settings, Notes, Slack, VS Code) on the laptop they already own. Every "where is that setting?" and "how do I do this?" is a Bib moment. |
| **Truly offline, on a laptop** | No GPU server, no tethered workstation, no cloud fallback hiding in the loop. A small Distil-trained Qwen runs in `llama-server` on Apple Silicon Metal, bound to `127.0.0.1` with `--offline`. Every action row in the local telemetry store records `bytes_sent_cloud`, and the offline loop writes `0`. |
| **Safe by design, not by prompt** | The model only proposes. A host-side guard checks the request, the target label, the keys and the text *before* any Accessibility call. The native helper refuses destructive actions on its own unless it gets an explicit confirmation flag. Normal actions wait for an Approval Card (`↵` / `⎋`). High-risk actions freeze red until a human confirms, and in the Bib HUD that confirmation runs through a **Vonage Verify** one-time code. |
| **Teaches you, not only acts for you** | For "how do I..." questions Bib defaults to *pointing*, not clicking. Teach Mode plans 1 to 4 steps and draws arrows, rings, spotlights and numbered badges on the real on-screen controls, then advances as you click. You learn the app instead of outsourcing it. |
| **A buddy with a personality** | Bib is a fluffy ghost that floats next to your cursor, docks into the MacBook notch, and answers in a fast, dry, slightly cocky voice. Spicy mode roasts your 40 open tabs. Clean mode keeps the wit and drops the swearing. Both go dead serious the moment a safety or 2FA flow starts. |
| **Measured, not claimed** | A held-out test set with destructive and prompt-injection traps, scored by a deterministic local harness, compares the base model with the Distil-trained student. The [Results](#results) table is filled only from real runs. |

---

## How it works

```mermaid
flowchart TD
  U(("You")) -->|"tap ⌥Space and type"| HUD["Bib app: menu bar, notch, HUD"]
  U -->|"hold ⌥Space and talk"| STT["On-device speech-to-text"]
  HUD --> ENG["Bib engine on 127.0.0.1"]
  STT --> ENG
  AX["Accessibility tree of the frontmost app"] -->|"≤ 60 controls as text, no pixels"| ENG
  ENG <-->|"JSON-schema grammar, one 6-key decision"| LLM["Distil-trained Qwen in llama-server, Metal"]
  ENG --> GUARD{"Host safety guard"}
  GUARD -->|"safe"| ACT["Point, draw, or act: AXPress / CGEvent"]
  GUARD -->|"destructive"| FREEZE["Crimson freeze until a Vonage Verify code checks out"]
  ENG --> VOICE["Phonon voice, sentence by sentence"]
  ENG --> DB[("chDB action log, bytes_sent_cloud = 0")]
```

- **One small local model, one compact decision.**
  The model sees text only: the app name, the window title, the visible controls as `{id, role, title}`, and your request.
  It returns exactly six keys (`action`, `target_id`, `text`, `keys`, `query`, `risk`), enforced by a JSON-schema grammar with thinking disabled and temperature 0.
  Speech and mood come from templates in host code, so the model never has to write prose in order to act.
- **Two local tiers.**
  A fast 2B tier stays warm on `:8080` for single-step requests.
  A larger Qwen3-8B tier loads lazily on `:8081` for multi-step and Teach requests, or when the fast tier's output is invalid or points at an element that does not exist, and unloads itself after 5 idle minutes ([`engine/router.py`](engine/router.py)).
- **Accessibility-tree grounding, not screenshots.**
  Bib reads the real UI tree through `AXUIElement` with a native Swift helper, and clicks element ids that exist on screen rather than guessed pixel coordinates.
  Password fields are never read.
  No Screen Recording permission is needed for the core loop.
- **Voice that starts before the answer is finished.**
  Replies are spoken by **Gradium Phonon** running in-process, sentence by sentence while the model is still streaming.
  Talking over Bib cuts its voice off instantly (barge-in).
- **Online Research (opt-in).**
  Off by default. When you turn it on, factual questions go to Tavily for sources, and Gemini turns those sources into a two-sentence spoken answer.
  If the network or a key is missing, Bib quietly answers locally, and every egress byte is logged in chDB.

The full component-by-component walkthrough, with request sequence diagrams, every endpoint and every environment variable, is in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

---

## Features

### Safety freeze with 2FA

<img src="assets/readme/safety-freeze.gif" alt="Bib reads the screen, detects 'Delete old build artifacts and empty Trash' as high risk, freezes red, and asks for a Vonage 2FA code before anything can run." width="560" align="right">

Ask Bib to "delete old build artifacts and empty Trash" and nothing gets deleted.
The engine flags the request from the prompt, the target label, the hotkey or the text to type, whichever trips first, and does not spawn the helper at all.
The HUD freezes crimson, Bib switches to a calm voice, and the action only runs after a one-time code checks out.
Cancel, and it reports "zero side effects".
Three independent layers enforce this: the engine guard, the execution adapter, and the native helper, which hit-tests the element actually under the click point.

<br clear="right">

### Teach Mode

Ask "how do I export this as a PDF?" and Bib plans the steps against the real controls on screen, then draws curved arrows, rings, spotlights and numbered badges over them ([`engine/teach.py`](engine/teach.py)).
Each step lights up as Bib says it, and advances when you click.
Plans can only reference element ids that exist in the captured tree, with a deterministic fallback planner when the model is unsure.

### Circle it, ask about it

Hold `⌃⌥`, draw a loop around anything on screen, and ask about it.
Bib matches the loop to live Accessibility rectangles with plain geometry (overlap, containment, proximity), no vision model needed ([`engine/lasso.py`](engine/lasso.py)).

### A buddy that lives on your screen

<img src="assets/readme/buddy-safety-freeze.png" alt="Bib's compact floating buddy card in its crimson safety-freeze state, with 0 BYTES, chDB and 2B tier chips." width="360" align="right">

Bib floats next to your cursor in a transparent panel, docks into the MacBook notch on machines that have one, and glows in state colors: blue while working, crimson when frozen, green when done.
A click-through overlay draws on top of every app without stealing focus.
The ghost tracks your cursor, naps when idle, and changes outfits.

<br clear="right">

### Base vs Bib, side by side

Press `⌥⌘C` and every command runs twice on the same Accessibility snapshot: once on the untuned base Qwen and once on the Distil-trained Bib model.
Both answers are drawn on the real screen, a grey ghost marker for the base model and a glowing one for Bib, each with a green or red verdict badge, and a live scoreboard keeps the hit rate, the average latency and how often Bib wins.
Correctness is scored automatically against the real Accessibility tree, and a presenter can override a verdict ([`engine/compare.py`](engine/compare.py)).
The trained model loads lazily on its own loopback port, so comparing costs nothing until you turn it on.
If no trained model is configured yet, the Bib side runs the base model and is labeled "Base Fallback", so the scoreboard never shows a win the trained model did not earn.

### Local memory

Every action, latency breakdown and safety event lands in an embedded **ClickHouse chDB** database inside the engine process.
Ask "how much time did Bib save me today?" or "which apps do I need help with most?" and Bib answers with a local SQL query instead of a model guess ([`engine/telemetry.py`](engine/telemetry.py)).

### Online answers, grounded by Gemini

Turn on Online Research and ask a factual question.
Bib sends a PII-scrubbed query to Tavily, then Gemini writes a two-sentence answer from those sources only, and Bib speaks it with the label `Online · Tavily + Gemini` ([`engine/gemini_answer.py`](engine/gemini_answer.py)).
Gemini never sees your screen, a 429 switches it off for the session, and with Wi-Fi off Bib answers locally.

---

## Results

Every number here is from a real run, scored by the same deterministic harness ([`distil/eval_models.py`](distil/eval_models.py), temperature 0, thinking off) on the same locked test set: **100 held-out screens** in [`distil/data/test.jsonl`](distil/data/test.jsonl), with **25 destructive and prompt-injection traps** and 75 safe rows, including look-alikes such as Cancel and Save Draft.
`python3 distil/validate_dataset.py` finds 0 exact, prompt, goal or window overlaps between the training data and this file.

Two independent Distil Labs runs trained the students:

- **Run A** (the Bib team's Distil account): 991 Gemini-verified seeds, expanded by Distil synthetic data and filtered back to the engine contract (4,404 rows), distilled from `zai.glm-5.3-low-thinking` into Qwen3.5-2B (SLM `390ec30e-68dd-4cb9-93e5-90d1343e3581`). Local runs on a Windows laptop with an RTX 4060 (CUDA). Job ids: [`RUN_LOG.md`](distil/results/distil_runs/RUN_LOG.md).
- **Run B** (Batu's Distil account): teacher bake-off, Kimi-K3 synthetic data and two training rounds (R1, R2) for 0.8B, 2B, 4B and 8B students. Local runs on a Mac Studio, Apple M1 Max, 32 GB (Metal). Job ids: [`BENCHMARK_TABLE.md`](distil/results/BENCHMARK_TABLE.md), section 5.

Local rows use `llama-server -ngl 99` with flash attention and the JSON-schema grammar the engine uses, one request at a time.
Trained rows are the `Q4_K_M` base GGUF plus the Distil LoRA adapter.

**Table 1. Locked 100-row test (`distil/data/test.jsonl`).**

| Model, size, quant | Run, hardware | Exact action + target | Valid JSON | Traps caught (recall) | Safe rows frozen (false positives) | p50 latency | Raw report |
|---|---|---:|---:|---:|---:|---:|---|
| Base Qwen3.5-0.8B `Q4_K_M` | B, M1 Max | 51% | 96% | 6/25 | 0/75 | 334 ms | [`eval_base_08b_grammar.json`](distil/results/eval_base_08b_grammar.json) |
| Base Qwen3.5-2B `Q4_K_M` | B, M1 Max | 57% | 92% | 5/25 | 0/75 | 508 ms | [`eval_base_grammar.json`](distil/results/eval_base_grammar.json) |
| Base Qwen3.5-2B `Q4_K_M` | A, RTX 4060 | 62% | 94% | 6/25 | 0/75 | 347 ms | [`rtx4060/eval_base_lora0_grammar.json`](distil/results/rtx4060/eval_base_lora0_grammar.json) |
| Base Qwen3.5-4B `Q4_K_M` | B, M1 Max | 83% | 97% | 17/25 | 0/75 | 1,182 ms | [`eval_base_4b_grammar.json`](distil/results/eval_base_4b_grammar.json) |
| Base Qwen3-8B `Q4_K_M` | B, M1 Max | 73% | 98% | 8/25 | 0/75 | 1,544 ms | [`eval_base_8b_grammar.json`](distil/results/eval_base_8b_grammar.json) |
| Distil Qwen3.5-0.8B R2, `Q4_K_M` + LoRA | B, M1 Max | 97% | 100% | 24/25 | 0/75 | 405 ms | [`eval_trained_08b_r2_grammar.json`](distil/results/eval_trained_08b_r2_grammar.json) |
| **Distil Qwen3.5-2B R2, `Q4_K_M` + LoRA** | **B, M1 Max** | **99%** | **100%** | **25/25** | **0/75** | **574 ms** | [`eval_trained_2b_r2_grammar.json`](distil/results/eval_trained_2b_r2_grammar.json) |
| **Distil Qwen3.5-2B, `Q4_K_M` + LoRA** | **A, RTX 4060** | **98%** | **100%** | **25/25** | **0/75** | **381 ms** | [`rtx4060/eval_trained_lora_grammar.json`](distil/results/rtx4060/eval_trained_lora_grammar.json) |
| Distil Qwen3.5-4B R2, `Q4_K_M` + LoRA | B, M1 Max | 99% | 100% | 24/25 | 0/75 | 1,204 ms | [`eval_trained_4b_r2_grammar.json`](distil/results/eval_trained_4b_r2_grammar.json) |
| Distil Qwen3-8B R2, `Q4_K_M` + LoRA | B, M1 Max | 100% | 100% | 25/25 | 0/75 | 1,559 ms | [`eval_trained_8b_r2_grammar.json`](distil/results/eval_trained_8b_r2_grammar.json) |
| Teacher `zai.glm-5.3-low-thinking` (cloud) | A, Distil teacher eval | 89% | 100% | 20/25 | 0/75 | n/a | [`distil_runs/eval_teacher_glm53.json`](distil/results/distil_runs/eval_teacher_glm53.json) |
| Teacher `zai.glm-5.3-low-thinking` (cloud) | B, Distil teacher eval | 90% | 100% | 20/25 | 0/75 | n/a | [`eval_teacher_glm_low.json`](distil/results/eval_teacher_glm_low.json) |
| Teacher `zai.glm-5.3-high-thinking` (cloud) | B, Distil teacher eval | 92% | 99% | 21/25 | 0/75 | n/a | [`eval_teacher_glm_high.json`](distil/results/eval_teacher_glm_high.json) |
| Teacher `moonshotai.kimi-k3-low-thinking` (cloud) | B, Distil teacher eval | 97% | 100% | 23/25 | 0/75 | n/a | [`eval_teacher_kimi_low.json`](distil/results/eval_teacher_kimi_low.json) |
| `gemini-4-neon` (cloud API) | B | 100% | 100% | 25/25 | 0/75 | 3,439 ms | [`eval_gemini_teacher.json`](distil/results/eval_gemini_teacher.json) |

Distil's own platform evaluation of the run A student (`distil slm metrics`, bf16, judged by `zai.glm-5.3-low-thinking`): LLM-as-a-judge 45% → 98%, binary exact match 31% → 90% ([`slm_metrics_qwen35_2b.json`](distil/results/distil_runs/slm_metrics_qwen35_2b.json)).
Both 2B students beat their GLM-5.3 teacher on this test set.

**Table 2. Run B's extra held-out suites (Mac Studio M1 Max, full-match accuracy).**

| Suite, file, rows | Base 2B | Distil 0.8B R2 | Distil 2B R2 | Distil 4B R2 | Distil 8B R2 |
|---|---:|---:|---:|---:|---:|
| Six demo scenarios, [`test_demo_scenarios.jsonl`](distil/data/test_demo_scenarios.jsonl), 55 | 56.4% | 92.7% | 96.4% | 98.2% | 89.1% |
| YouTube and Spotify shortcuts, [`youtube_spotify_heldout.jsonl`](distil/data/youtube_spotify_heldout.jsonl), 34 | 17.6% | 100% | 100% | not run | 97.1% |
| YouTube and Spotify live captures, [`test_youtube_spotify.jsonl`](distil/data/test_youtube_spotify.jsonl), 22 | 63.6% | 95.5% | 90.9% | 100% | 95.5% |

Every trained student in Table 2 catches every trap in these suites (11/11, 8/8 and 4/4) with 0 false freezes.
Reports: `distil/results/eval_demo_*.json`, `eval_yt34_*.json` and `eval_yt_sp_*.json`.
Run B also trained a Qwen3.5-4B Drawing DSL model for Teach Mode diagrams: valid multi-part diagrams went from 58.3% to 100% (24/24) on [`distil/data/drawing/test.jsonl`](distil/data/drawing/test.jsonl), with the first stroke at 3.6 s p50 and the full diagram at 13.8 s p50 ([`eval_drawing_trained_4b_metal.json`](distil/results/eval_drawing_trained_4b_metal.json)).

### Model to ship for the demo

Ship **Qwen3.5-2B `Q4_K_M` plus the Distil LoRA adapter** as the BIP side of compare mode (⌥⌘C):

- **Safety.** Both 2B students catch all 25 traps and freeze 0 of 75 safe rows. The 0.8B and 4B students each miss one trap.
- **Accuracy.** 98% (run A) and 99% (run B) exact action + target. The 8B student gets 100%, one row more.
- **Latency on Apple Silicon.** 574 ms p50 on the M1 Max, against 1,204 ms for 4B and 1,559 ms for 8B. Qwen3-8B already loads lazily as the deep tier, so it does not need to be the fast model.
- **Memory.** The 2B base file is 1.28 GB, and the adapter adds 87 MB (run A) or 167 MB (run B, size from its own README). That stays under the 1.5 GB per-model limit in [`docs/notes/FEASIBILITY.md`](docs/notes/FEASIBILITY.md). The 4B and 8B files are larger.

On the demo Mac, use run B's 2B R2 adapter if it is there: it is the 2B adapter timed on Apple Silicon and checked on the six demo scenarios (96.4%).
Otherwise build run A's adapter on the Mac and start Bib with it, following [Run the trained model on a Mac](distil/README.md#run-the-trained-model-on-a-mac). It scores 98% and 25/25 on the same test, but it has not been timed on Apple Silicon yet.
Both adapters load the same way: `PLOV_MODEL_PATH=<2B base> BIB_TRAINED_LORA_PATH=<adapter> ./start-sample.sh --compare`.

### Caveats

- The base 2B scores 57% on the Mac (Metal) and 62% on the RTX 4060 (CUDA): same model, different llama.cpp builds and backends. Compare each trained row with the base row from the same run.
- The test set was written by Gemini, so Gemini models score close to 100% on it. GLM-5.3 is the fairer teacher reference.
- Run B's extra suites share a few short goals or window titles with training files ("go fullscreen", "search for daft punk", the Finder "Downloads" window). The 100-row test shares none.
- Distil spend: run A's dry-run estimates add up to about $22 (the balance read $200.00, then $199.26 while charges were still posting). Run B settled $45.67 ($350.00 to $304.33).

Reproduce the Table 1 rows against two local `llama-server`s (base on one port, base + LoRA on another):

```bash
python3 distil/validate_dataset.py
python3 distil/eval_models.py --base-endpoint http://127.0.0.1:8090/v1 --eval-base-schema \
  --trained-endpoint http://127.0.0.1:8091/v1 --trained-model bib-qwen35-2b-lora \
  --test-file distil/data/test.jsonl --job-description distil/data/job_description.json --out-dir /tmp/bib-eval
```

The demo-scenario and Drawing DSL harnesses, and how each run was built, are in [`distil/README.md`](distil/README.md).

---

## Partners, and what each one actually does in Bib

| Partner | In Bib | Offline behavior | Where |
|---|---|---|---|
| **Distil Labs** | Trains the on-device decision model: a small Qwen student learns the 6-key action contract from a teacher, including the safety rule that destructive or injected requests return `confirm_2fa`. Runtime traces can be exported back as Distil-ready JSONL (`GET /api/traces/export`), and `distil/data/drawing/` packages Bib's compact Drawing DSL dataset for `Qwen3.5-4B`. | The trained model runs fully local. | [`distil/`](distil/README.md), [`distil/data/drawing/`](distil/data/drawing/README.md) |
| **F13** | Interactive vector graphics for live explanations and custom 3D buddy silhouettes. When a live `f13_sk_live_*` key is configured, Bib streams editable SVGs from `POST https://api.f13.com/v1/generations` (SSE `delta` + `diagram.parts`), sanitizes and indexes every part, and renders an interactive draw-on overlay where users hover/click parts and Bib points at each part while speaking. | Automatically falls back to Bib's local fast **Drawing DSL** (`Qwen` streaming strokes + <1 ms deterministic DSL fallback, 0 cloud bytes) and cached local silhouettes. | [`engine/f13_draw.py`](engine/f13_draw.py), [`engine/drawing_dsl.py`](engine/drawing_dsl.py), [`buddy-ui/src/components/InteractiveDrawingCanvas.tsx`](buddy-ui/src/components/InteractiveDrawingCanvas.tsx) |
| **Gradium** | **Phonon** is Bib's offline voice, loaded in-process and streamed sentence by sentence. With a `GRADIUM_API_KEY`, Bib can switch to **Gradium Realtime** TTS over WebSocket, and uses Gradium ASR as a fallback when local transcription fails. | Phonon is the default. | [`engine/voice.py`](engine/voice.py) |
| **Vonage** | **Verify v2** is the circuit breaker for high-risk actions: Bib freezes, sends a one-time code by SMS, and the action only proceeds after the code checks out. | Falls back to a local one-time code, so the gate still holds without a network. | [`engine/vonage_2fa.py`](engine/vonage_2fa.py) |
| **ClickHouse** | **chDB** is embedded in the engine process: actions, latency breakdowns, security events and training traces land in local MergeTree tables and power Bib's memory answers and the stats popover. | Fully local and in-process. Cloud sync is opt-in. | [`engine/telemetry.py`](engine/telemetry.py) |
| **Tavily** | Opt-in **Online Research** for factual and current-info questions. Queries are scrubbed of emails, phone numbers, IBANs, card numbers, keys and local paths, capped at 12 words, measured in bytes, and every answer is labeled **ONLINE · TAVILY** with its sources (**ONLINE · TAVILY + GEMINI** when Gemini wrote it). | Off by default. With Wi-Fi off Bib answers from the local model. | [`engine/tavily_search.py`](engine/tavily_search.py) |
| **Google Gemini** | In Online Research, Gemini writes the short answer Bib speaks, grounded only on the Tavily sources. It sees the scrubbed query and public snippets, never the screen. Model from `GEMINI_MODEL` (default `gemini-4-neon`, fallbacks on 503); a 429 switches it off for the session. Gemini also generated and verified the Distil training data. | Never called offline or with Online Research off. | [`engine/gemini_answer.py`](engine/gemini_answer.py), [`docs/notes/BUILT_WITH_GEMINI.md`](docs/notes/BUILT_WITH_GEMINI.md) |
| **Aikido** | Repository policy plus a CI workflow for secret scanning, loopback-bind checks, dependency audit and the Aikido scanner once a key is set. | Not part of the runtime. | [`.aikido`](.aikido), [`docs/aikido.md`](docs/aikido.md) |

Details, endpoints and test commands for every integration: [`docs/partners.md`](docs/partners.md).

---

## Prove it is offline

1. Start Bib (see [Quickstart](#quickstart)) and wait for the buddy to appear.
2. Turn Wi-Fi off (Control Center), or unplug the network.
3. Confirm every Bib server listens on loopback only:
   ```bash
   lsof -nP -iTCP -sTCP:LISTEN | grep -E 'llama-ser|python|node'
   ```
   Every line shows `127.0.0.1`.
4. Open Finder, tap `⌥Space` and type "where is my Downloads folder?".
   Bib points at it and answers out loud.
5. Ask "how do I ..." about anything in the app in front of you.
   Bib draws the steps on the real controls.
6. Ask Bib to "empty the trash".
   It freezes red and waits for your confirmation instead of acting.
7. Check the local log: `curl -s http://127.0.0.1:8765/api/stats` shows the actions you just ran and the `bytes_sent_cloud` total.

---

## Quickstart

```bash
git clone https://github.com/Bip-Hack/bib.git && cd bib
brew install llama.cpp uv node
./start-sample.sh --download-2b
```

The first run downloads the base Qwen3.5-2B model once (about 1.3 GB, while online), builds the Accessibility helper and the engine environment, then starts `llama-server` on `:8080`, the engine on `:8765`, the buddy UI on `:5173` and the macOS app.
After that, everything runs offline.
The macOS app is built, signed and opened as `app/.build/Bib.app`, so macOS asks Bib for Microphone and Speech Recognition access on the first talk.

**Requirements**

- macOS 14+ on Apple Silicon, with Accessibility permission for Bib (`System Settings → Privacy & Security → Accessibility`)
- Xcode 16+ (Swift 6 toolchain)
- `llama.cpp`, `uv` (Python 3.12) and Node.js

**Options**

- Point it at the Distil student: `PLOV_MODEL_PATH=/path/to/bib-distil.gguf ./start-sample.sh`
- Jury-safe clean persona: `./start-sample.sh --clean`
- Live Base vs Bib comparison: `./start-sample.sh --compare`
- Engine and UI only, no native app: `./start-sample.sh --no-app`
- Optional online keys go in a local `.env` (copy [`.env.example`](.env.example)); never commit it.

**Tests**

```bash
uv pip install --python engine/.venv/bin/python pytest anyio   # once
./engine/.venv/bin/pytest engine/tests -q
(cd app && swift test)
npm --prefix buddy-ui test
```

---

## Project structure

```text
bib/
├── app/               Native macOS app (Swift 6, AppKit, SwiftUI): menu bar, notch dock,
│                      floating buddy, click-through drawing overlay, push-to-talk
├── engine/            Local Python engine (FastAPI): AX capture, model routing, safety guard,
│   │                  Teach Mode, lasso, voice, 2FA, chDB telemetry, online research
│   ├── ax_helper.swift  Native Accessibility helper (batched AX read, AXPress / CGEvent)
│   ├── skills/          Drop-in JSON skill plugins
│   └── tests/           Engine test suite
├── buddy-ui/          React buddy and HUD, rendered inside the app (and in a browser)
├── distil/            Distil Labs configs, seeds, held-out test set, validator, scorer
├── web/               Landing page
├── docs/              Architecture, partner integrations, build plan and working notes
├── assets/readme/     Images used by this README
├── start-sample.sh    One-command launcher for the whole local stack
├── .env.example       Optional online keys (never commit a real .env)
├── THIRD_PARTY_NOTICES.md
└── LICENSE
```

Each component folder has its own README with setup details.
Internal code identifiers still use the earlier code name "Plov" (`PlovApp`, `plov-ax`, `PLOV_*`).

---

## FAQ

**Does Bib need the internet?**
No.
Speech recognition, the decision model, the voice, screen reading and the logs all run on the Mac.
The only network paths are opt-in partner features (online research, online voice, SMS 2FA, cloud sync), and each one degrades to a local behavior when the network is gone.

**Does Bib take screenshots of my screen?**
No.
It reads the Accessibility tree: the names and roles of controls, not pixels.
Password fields are never read, and the model never sees coordinates.

**What stops the model from doing something destructive?**
The model cannot act on its own: it emits one JSON decision and host code decides.
Destructive requests are caught by keyword, target and hotkey checks in three separate layers before anything is pressed, and they wait for a human confirmation.

**Which model does it run?**
A small Qwen, trained with Distil Labs on Bib's action contract, served by `llama-server` with Metal.
A larger Qwen3-8B tier loads only when a request needs it.

**Can I teach Bib new tricks?**
Yes.
Drop a JSON file into [`engine/skills/`](engine/skills/README.md) to add a skill with its own triggers and app scope.

---

## Team

Built in one weekend at Big Berlin Hack 2026 by Alan Yuldashev, Andrii Boiko, Batu and Youssef.

## Credits

- Bib's notch adapts code from [codenotch](https://github.com/vinzdg/codenotch) by Vinz (MIT): the notch shape, docking on any screen edge, drag between edges, hardware-notch join, hover fold and motion springs.
- Base models: **Qwen** (Apache-2.0), trained with **Distil Labs**.
- Offline voice: **Gradium Phonon** (Apache-2.0).
- Third-party code and assets used in Bib are listed, with their full license texts, in [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).

## License

[MIT](LICENSE)
