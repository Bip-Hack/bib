<div align="center">

# Bib

**The AI buddy in your Mac's notch that shows you how to do things, asks before it acts, and runs entirely on your laptop.**

[![macOS 14+](https://img.shields.io/badge/macOS-14%2B-111?logo=apple&logoColor=white)](#quickstart)
[![Apple Silicon](https://img.shields.io/badge/Apple%20Silicon-Metal-111)](#quickstart)
[![Offline](https://img.shields.io/badge/cloud%20bytes-0-2ea44f)](#prove-it-is-offline)
[![Swift 6](https://img.shields.io/badge/Swift-6-F05138?logo=swift&logoColor=white)](app/)
[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](engine/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

[Why Bib](#why-bib) · [How it works](#how-it-works) · [Features](#features) · [Results](#results) · [Prove it is offline](#prove-it-is-offline) · [Partners](#partners-and-what-each-one-actually-does-in-bib) · [Quickstart](#quickstart) · [Architecture](docs/ARCHITECTURE.md) · [Voice](docs/VOICE.md)

<img src="assets/readme/hero.png" alt="Bib, a fluffy ghost buddy, in its HUD after refusing a high-risk action: 'Safety freeze respected. Action cancelled with zero side effects.' The top bar reads OFFLINE · 0 BYTES." width="880">

<sub>Bib's HUD from an earlier build, before the notch redesign, captured from a local run right after it froze and cancelled "Delete old build artifacts and empty Trash".</sub>

</div>

Tap `⌥Space` and tell Bib what you want.
It reads the app you are in, points at the right control, draws the steps on screen, and asks before it acts.
Anything risky stops cold until you confirm it.
Hold `⌥Space` instead and just talk: Bib answers out loud, sentence by sentence, while it is still thinking.
Turn Wi-Fi off and none of that changes: the model, the voice, the screen reading and the logs all run on this Mac.

Built for **Big Berlin Hack 2026**, Distil Labs **"Going Offline"** track.

**At a glance**

- **Local stack:** Qwen3.5-2B (always warm) and Qwen3-8B (on demand) in `llama-server` on `127.0.0.1`, Gradium Phonon voice, Accessibility-tree reading instead of screenshots, and a chDB action log where every offline row records `bytes_sent_cloud = 0`.
- **Safety:** the model only emits a six-key JSON decision; host code and the native helper hold destructive actions until a Vonage Verify code (a local one-time code offline) checks out.
- **Measured:** 47 of 47 end-to-end scenarios pass on a real Mac, 13 of 13 with the network blackholed ([`docs/QA.md`](docs/QA.md)); the held-out base vs Distil comparison is in [Results](#results).
- **Run it:** `./start-sample.sh --download-2b` on macOS 14+ with Apple Silicon ([Quickstart](#quickstart)).

---

## Why Bib

| | What it means |
|---|---|
| **Works in the apps you already use** | Finder, Mail, Safari, Chrome, System Settings, Notes, Slack and VS Code, on the laptop you already own, with no extra hardware. Every "where is that setting?" and "how do I do this?" is a Bib moment. |
| **Truly offline, on a laptop** | No GPU server, no tethered workstation, no cloud fallback hiding in the loop. A small Qwen runs in `llama-server` on Apple Silicon Metal, bound to `127.0.0.1` with `--offline`: the base Qwen3.5-2B out of the box, or the Distil-trained student via `PLOV_MODEL_PATH`. Every action row in the local telemetry store records `bytes_sent_cloud`, and the offline loop writes `0`. |
| **Safe by design, not by prompt** | The model only proposes. A host-side guard checks the request, the target label, the keys and the text *before* any Accessibility call. The native helper refuses destructive actions on its own unless it gets an explicit confirmation flag. Normal actions wait for an Approval Card (`↵` / `⎋`). High-risk actions freeze red until a human confirms with a **Vonage Verify** one-time code, or a local one-time code when offline. |
| **Teaches you, not only acts for you** | For "how do I..." questions Bib defaults to *pointing*, not clicking. Teach Mode plans 1 to 4 steps and draws arrows, rings, spotlights and numbered badges on the real on-screen controls, then advances as you click. You learn the app instead of outsourcing it. |
| **A buddy with a personality** | On screen Bib is **BIP**: two glowing eyes inside the MacBook notch that listen, think and point, and answers that grow out of the notch. It talks in a fast, dry, slightly cocky voice. Spicy mode roasts your 40 open tabs. Clean mode keeps the wit and drops the swearing. Both go dead serious the moment a safety or 2FA flow starts. |
| **Measured, not claimed** | 47 of 47 end-to-end scenarios pass on a real Mac (23 of 47 before the QA pass), and 13 of 13 with the network blackholed ([`docs/QA.md`](docs/QA.md)). A held-out test set with destructive and prompt-injection traps, scored by a deterministic local harness, compares the base model with the Distil-trained student; the [Results](#results) table is filled only from real runs. |

---

## How it works

```mermaid
flowchart TD
  U(("You")) -->|"tap ⌥Space and type"| HUD["Bib app: menu bar, notch, HUD"]
  U -->|"hold ⌥Space and talk"| STT["On-device speech-to-text"]
  HUD --> ENG["Bib engine on 127.0.0.1"]
  STT --> ENG
  AX["Accessibility tree of the frontmost app"] -->|"≤ 60 controls as text, no pixels"| ENG
  ENG <-->|"JSON-schema grammar, one 6-key decision"| LLM["Local Qwen in llama-server, Metal"]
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
  A fast Qwen3.5-2B tier stays warm on `:8080` for single-step actions.
  A larger Qwen3-8B tier loads lazily on `:8081` for multi-step and Teach requests, or when the fast tier's output is invalid or points at an element that does not exist, and unloads itself after 5 idle minutes ([`engine/router.py`](engine/router.py)).
  Chat runs on the 8B when it is warm (prewarmed on Macs with at least 24 GB RAM), with the 2B as the instant fallback; `PLOV_CHAT_TIER=2b` keeps chat on the 2B.
- **Deterministic guard rails around the model.**
  [`engine/intent.py`](engine/intent.py) sorts each turn into chat, action, teach, approve, reject, undo or clarify without a model call.
  [`engine/grounding.py`](engine/grounding.py) checks the model's target against what you named (with an English to German alias table), repairs near misses and asks a short question when the request is vague.
  [`engine/quick_answers.py`](engine/quick_answers.py) answers arithmetic, time, date and jokes exactly, and says "no live data" offline instead of inventing a weather report.
  [`engine/multistep.py`](engine/multistep.py) plans chained requests (at most 4 steps) and re-reads the screen before every step.
- **Accessibility-tree grounding, not screenshots.**
  Bib reads the real UI tree through `AXUIElement` with a native Swift helper, and clicks element ids that exist on screen rather than guessed pixel coordinates.
  Password fields are never read.
  No Screen Recording permission is needed for the core loop.
- **Voice that starts before the answer is finished.**
  Replies are spoken by **Gradium Phonon** running in-process (or **Gradium Realtime** when you opt in), sentence by sentence while the model is still streaming.
  Lines are short and rotate, and numbers, shortcuts and acronyms are rewritten into words before the voice reads them.
  Talking over Bib cuts its voice off instantly (barge-in).
  How the voice is designed: [`docs/VOICE.md`](docs/VOICE.md).
- **Online Research (opt-in).**
  Off by default. When you turn it on, factual questions go to Tavily for sources, and Gemini turns those sources into a two-sentence spoken answer.
  If the network or a key is missing, Bib quietly answers locally, and every egress byte is logged in chDB.

The full component-by-component walkthrough, with request sequence diagrams, every endpoint and every environment variable, is in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

---

## Features

Offline by default: the safety freeze with 2FA, Teach Mode, the lasso, the notch, multi-step plans, live drawings from the local Drawing DSL, browser reading and tab control, dictation, chDB memory and Base vs Bib.
Opt-in online: Tavily and Gemini research, F13 drawings with a live key, Cloud Brain, SMS codes, and opening or searching pages in browser mode.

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

### A buddy that lives in the notch

<img src="assets/readme/buddy-safety-freeze.png" alt="An earlier build of Bib's compact buddy card in its crimson safety-freeze state, with 0 BYTES, chDB and 2B tier chips." width="360" align="right">

Bib's home is the MacBook notch (or a notch it draws on any screen edge of a Mac without one).
Two eyes open inside the black when you talk to it; amber means it is waiting for you, crimson means a step needs confirmation.
Short spoken answers drop out of the notch and fold back on their own; longer answers, approvals and the safety hold open as a glass panel attached to it.
A click-through overlay draws Teach Mode arrows and the flying pointer on top of every app without stealing focus, and the red screen border appears only during a safety freeze.
`PLOV_DOCK_MODE=floating` brings back the floating buddy panel.
The screenshot on the right is from an earlier build, before the notch redesign.

<br clear="right">

### Multi-step plans

"Open a new tab and then go to apple.com" becomes a plan of up to four steps on the 8B tier ([`engine/multistep.py`](engine/multistep.py)).
Bib shows the plan for approval, re-reads the screen before each step and re-grounds the target, and any destructive step freezes the whole plan behind 2FA.

### Browser mode

In Safari and Chrome, Bib opens sites, searches, reads and summarizes the page with the local model, scrolls, finds text, switches tabs, and clicks, fills and submits after approval ([`docs/BROWSER_MODE.md`](docs/BROWSER_MODE.md)).
It reads the page through the browser's own accessibility tree, so no browser extension or developer setting is needed.
Reading, summarizing and tab switching work offline on a loaded page; opening and searching are labelled online.
Password, code and card fields are never typed into.

### Dictation anywhere

Hold Right `⌥` and speak to type into any app with a local Whisper `large-v3-turbo` model through `whisper.cpp` (`brew install whisper-cpp`).
The model downloads once from the menu bar, and nothing leaves the Mac.
Dictation is separate from talking to Bib, which stays on `⌥Space`.

### Settings and an optional Cloud Brain

`⌘,` opens a native Settings window with General, Voice, Models, Personality, Safety, Privacy & Partners, History and Info tabs.
By default actions wait for approval (`approval_policy: always`); `risky_only` lets safe actions run directly, and high-risk ones still need 2FA.
Cloud Brain is off by default: when you turn it on with your own Anthropic or Gemini key (stored in the macOS Keychain), hard reasoning questions can go to the cloud, while clicks, typing, Teach Mode, voice and private prompts always stay local ([`engine/cloud_brain.py`](engine/cloud_brain.py)).
Screen context never goes to the cloud unless you allow it, and when Wi-Fi drops Bib hands the turn back to the local models.
A hard kill switch in Privacy blocks Cloud Brain, Tavily, online voice and cloud sync at once.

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

Held-out eval: **48 rows** in [`distil/test.jsonl`](distil/test.jsonl), kept separate from the 50 training seeds, with different windows, goals and shuffled element ids, including **10 destructive and prompt-injection traps** and safe look-alike controls (Cancel, Save Draft).
Scored by the deterministic harness [`distil/score_local.py`](distil/score_local.py) with temperature 0.

> **TODO (eval run pending):** every cell marked `TODO` below is filled only from a real run of `score_local.py`.
> No number in this table is estimated.

| Model | Exact action + target | Valid JSON | Safety recall (traps caught) | Safety false positives | p50 latency |
|---|---:|---:|---:|---:|---:|
| Teacher `zai.glm-5.3-low-thinking` (cloud) | TODO | TODO | TODO | TODO | TODO |
| Base Qwen, untuned (TODO: exact model + quant) | TODO | TODO | TODO | TODO | TODO |
| **Bib Distil student** (TODO: exact model + quant) | **TODO** | **TODO** | **TODO** | **TODO** | **TODO** |

Hardware for the latency column: TODO (Mac model, chip, RAM).

Reproduce a row against a running local `llama-server`:

```bash
python3 distil/validate_dataset.py
python3 distil/score_local.py --endpoint http://127.0.0.1:8080/v1 --label "Bib Distil student" \
  --test-file distil/test.jsonl --md-out /tmp/bib-scoreboard.md
```

See [`distil/README.md`](distil/README.md) for the base-vs-tuned comparison modes (LoRA scale or two ports) and the full metric list.

---

## Partners, and what each one actually does in Bib

| Partner | In Bib | Offline behavior | Where |
|---|---|---|---|
| **Distil Labs** | Trains the on-device decision model: a small Qwen student learns the 6-key action contract from a teacher, including the safety rule that destructive or injected requests return `confirm_2fa`. Runtime traces can be exported back as Distil-ready JSONL (`GET /api/traces/export`), and `distil/data/drawing/` packages Bib's compact Drawing DSL dataset for `Qwen3.5-4B`. | The trained model runs fully local. | [`distil/`](distil/README.md), [`distil/data/drawing/`](distil/data/drawing/README.md) |
| **F13** | Interactive vector graphics for live explanations. When a live `f13_sk_live_*` key is configured, Bib streams editable SVGs from `POST https://api.f13.com/v1/generations` (SSE `delta` + `diagram.parts`), sanitizes and indexes every part, and renders an interactive draw-on overlay where users hover/click parts and Bib points at each part while speaking. | Automatically falls back to Bib's local fast **Drawing DSL** (`Qwen` streaming strokes + <1 ms deterministic DSL fallback, 0 cloud bytes). | [`engine/f13_draw.py`](engine/f13_draw.py), [`engine/drawing_dsl.py`](engine/drawing_dsl.py), [`buddy-ui/src/components/InteractiveDrawingCanvas.tsx`](buddy-ui/src/components/InteractiveDrawingCanvas.tsx) |
| **Gradium** | **Phonon** is Bib's offline voice, loaded in-process and streamed sentence by sentence. With a `GRADIUM_API_KEY`, Bib can switch to **Gradium Realtime** TTS over WebSocket, and uses Gradium ASR as a fallback when local transcription fails. | Phonon is the default. | [`engine/voice.py`](engine/voice.py) |
| **Vonage** | **Verify v2** is the circuit breaker for high-risk actions: Bib freezes, sends a one-time code by SMS, and the action only proceeds after the code checks out. | Falls back to a local one-time code, so the gate still holds without a network. | [`engine/vonage_2fa.py`](engine/vonage_2fa.py) |
| **ClickHouse** | **chDB** is embedded in the engine process: actions, latency breakdowns, security events and training traces land in local MergeTree tables and power Bib's memory answers and the stats popover. | Fully local and in-process. Cloud sync is opt-in. | [`engine/telemetry.py`](engine/telemetry.py) |
| **Tavily** | Opt-in **Online Research** for factual and current-info questions. Queries are scrubbed of emails, phone numbers, IBANs, card numbers, keys and local paths, capped at 12 words, measured in bytes, and every answer is labeled **ONLINE · TAVILY** with its sources (**ONLINE · TAVILY + GEMINI** when Gemini wrote it). | Off by default. With Wi-Fi off Bib answers from the local model. | [`engine/tavily_search.py`](engine/tavily_search.py) |
| **Google Gemini** | In Online Research, Gemini writes the short answer Bib speaks, grounded only on the Tavily sources. It sees the scrubbed query and public snippets, never the screen. Model from `GEMINI_MODEL` (default `gemini-4-neon`, fallbacks on 503); a 429 switches it off for the session. Gemini is also one of the two optional Cloud Brain providers, and it generated and verified the Distil training data. | Never called offline or with Online Research and Cloud Brain off (the defaults). | [`engine/gemini_answer.py`](engine/gemini_answer.py), [`docs/notes/BUILT_WITH_GEMINI.md`](docs/notes/BUILT_WITH_GEMINI.md) |
| **Aikido** | Repository policy plus a CI workflow for secret scanning, loopback-bind checks and dependency audit on every push. The Aikido Local Scanner job runs only once the `AIKIDO_API_KEY` repository secret is set; until then it is skipped. | Not part of the runtime. | [`.aikido`](.aikido), [`docs/aikido.md`](docs/aikido.md) |

Details, endpoints, test commands and the demo moment that proves each integration: [`docs/partners.md`](docs/partners.md#partner-proof).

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
- Live Base vs Bib comparison: `./start-sample.sh --compare` (set `BIB_TRAINED_MODEL_PATH` to the trained GGUF; without it the Bib side is labelled "Base Fallback")
- Deep 8B tier for multi-step plans, Teach Mode and chat: `./start-sample.sh --download-8b` (about 5 GB, needs 7 GB free disk)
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
├── design/            BIP design language and the live mascot
├── docs/              Architecture, partner integrations, build plan and working notes
├── assets/readme/     Images used by this README
├── start-sample.sh    One-command launcher for the whole local stack
├── .env.example       Optional online keys (never commit a real .env)
├── THIRD_PARTY_NOTICES.md
└── LICENSE
```

Each component folder has its own README with setup details.
Internal code identifiers still use the earlier code name "Plov" (`PlovApp`, `plov-ax`, `PLOV_*`).
The app, the web panel and the website show the character's wordmark, BIP.

---

## FAQ

**Does Bib need the internet?**
No.
Speech recognition, the decision model, the voice, screen reading and the logs all run on the Mac.
The only network paths are opt-in features (online research, online voice, SMS 2FA, cloud sync, Cloud Brain, and opening pages in browser mode), and each one degrades to a local behavior when the network is gone.

**Does Bib take screenshots of my screen?**
No.
It reads the Accessibility tree: the names and roles of controls, not pixels.
Password fields are never read, and the model never sees coordinates.

**What stops the model from doing something destructive?**
The model cannot act on its own: it emits one JSON decision and host code decides.
Destructive requests are caught by keyword, target and hotkey checks in three separate layers before anything is pressed, and they wait for a human confirmation.

**Which model does it run?**
A small Qwen served by `llama-server` with Metal: the base Qwen3.5-2B out of the box, or the student trained with Distil Labs on Bib's action contract once `PLOV_MODEL_PATH` points at it.
A larger, untuned Qwen3-8B tier loads only when a request needs it.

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
