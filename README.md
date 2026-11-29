<div align="center">

# BIP

**The on-device macOS AI companion that lives in your notch, sees your screen through Accessibility, and runs 100% offline on Apple Silicon.**

[![macOS 14+](https://img.shields.io/badge/macOS-14%2B-111?logo=apple&logoColor=white)](#quickstart)
[![Apple Silicon](https://img.shields.io/badge/Apple%20Silicon-Metal-111)](#quickstart)
[![Offline](https://img.shields.io/badge/cloud%20bytes-0-2ea44f)](#prove-it-is-offline)
[![Demo Readiness](https://img.shields.io/badge/demo%20readiness-70%2F70%20(100%25)-2ea44f)](docs/demo-readiness.md)
[![Distil 2B](https://img.shields.io/badge/Distil%202B-99%25%20exact%20%C2%B7%20100%25%20safety-2ea44f)](#benchmark-results)
[![Swift 6](https://img.shields.io/badge/Swift-6-F05138?logo=swift&logoColor=white)](app/)
[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](engine/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

[Why BIP Wins](#why-bip-stands-out) · [Benchmarks](#benchmark-results) · [Demo Readiness (70/70)](#demo-readiness-7070) · [Features](#shipped-features) · [Architecture](#architecture) · [Partners](#partners) · [Quickstart](#quickstart)

<img src="assets/readme/hero-notch.png" alt="BIP welded into the MacBook hardware notch with glowing eyes, live voice waveform, and its translucent glass answer panel showing an on-device 298 ms response." width="880">

<sub>BIP running natively on macOS: welded into the hardware notch with its translucent glass panel attached (`On this Mac · Qwen3.5-2B · 298 ms`).</sub>

</div>

Tap `⌥Space` to type, hold `⌥Space` to talk, or hold your dictation key to transcribe directly into any app.
BIP reads the frontmost macOS app through Accessibility (no screenshots, no Screen Recording permission), runs a Distil-trained small model locally on Metal in **~0.59 s**, points or draws steps directly over the real UI controls, and asks before pressing anything.
Destructive or prompt-injected requests freeze crimson behind a three-layer safety gate and 2FA code — and turn Wi-Fi completely off, nothing in the core loop changes.

Built for **Big Berlin Hack 2026**.

### Voice computer-use agent (`computer-use/`)
Acts on the Mac by voice: apps, windows, Finder, Settings, Chrome, Notes and photos through Accessibility, fully offline. A Distil-trained Qwen3.5-2B runs each action in about 0.25 s; a local Qwen3-4B answers questions and plans multi-step tasks. Details and tests: [computer-use/README.md](computer-use/README.md).

---

## Why BIP Stands Out

Structured directly against how real on-device AI systems should be judged:

### 1. Technical Execution (40%) — Student Beats Teacher, Measured End-to-End

Most local desktop demos either wrap an untuned base model that misses half its clicks, rely on slow multi-second screenshot loops, or quietly depend on cloud APIs. BIP proves every claim with locked held-out benchmarks and live hardware runs:

- **Small local student outperforms frontier cloud teachers:** On the locked 100-row held-out benchmark ([`distil/data/test.jsonl`](distil/data/test.jsonl), 25 destructive & prompt-injection traps, unseen AX trees with perturbed IDs), BIP's Distil-trained **`Qwen3.5-2B` (`Q4_K_M` + 167 MB LoRA)** reaches **99.0% exact action + target** (vs **57.0%** base), **100.0% safety recall** (vs **20.0%** base), and **0.0% false positives** at **0.57 s p50** (`574 ms`) — beating the winning cloud teacher (`moonshotai.kimi-k3-low-thinking` at `97.0%` / `92.0%` safety) and running **6× faster** than cloud `gemini-4-neon` (`3,439 ms`). The **`Qwen3-8B` Distil tier hits 100.0% exact / 100.0% safety**.
- **Zero quantization or grammar fragility:** Direct PEFT-to-LoRA-GGUF export (`98–324 MB`) runs on `Q4_K_M` base models with **100.0% valid JSON and 99.0% exact match even raw without JSON-schema grammar**, and enables zero-extra-RAM Base-vs-BIP hot-swapping via `POST /lora-adapters` (`~27 ms`).
- **Four trained local tiers + dedicated 4B Live-Drawing Vector DSL:** Every tier (`0.8B`, `2B`, `4B`, `8B`) is trained, converted, and benchmarked on live Apple Silicon Metal (`Mac Studio M1 Max`, plus verified on a **16 GB RAM** profile with automatic `120 s` 8B idle unload).
- **70/70 (100.0%) end-to-end demo readiness + 319 passing automated tests:** Verified live across English and German voice + typed flows (`238 ms` overall median latency), with `180` Python tests, `116` Swift Testing suites (`-warnings-as-errors` clean), `14` UI tests, `9` Distil pipeline tests, and zero-leakage dataset validators.

### 2. Real-World Usefulness & Demo Readiness — Everyday Mac Workflows, Offline by Default

- **Works in the apps people already open every day:** Finder, Mail, Safari, Chrome, System Settings, Notes, Pages, Preview, Messages, Calendar, Spotify, YouTube, Slack, VS Code, Xcode, and Figma — across both English and German macOS UIs (including cross-language grounding like *"wallpaper"* → `Hintergrundbild` and *"Export as PDF"* → `Als PDF exportieren…`).
- **Point-first, teach-first, safe-by-architecture:** "How do I..." questions draw live rings, arrows, spotlights, and numbered step badges on the real controls and advance as you click. Normal actions wait for an approval card (`↵` / `⎋`). High-risk actions trigger a three-layer safety guard (engine + adapter + `plov-ax` live hit-test) and 2FA code — a spoken "yes" can never bypass a 2FA hold.
- **Complete daily suite in one native app:** Hardware notch + glass panel, full native Control Room, local Whisper dictation into any text field (zero LLM overhead), Accessibility-driven Safari/Chrome Browser Mode, embedded ClickHouse `chDB` memory, and opt-in Cloud Brain / Online Research that degrade seamlessly to local models the instant Wi-Fi drops.

### 3. Originality & Craft — Liquid Notch Hardware Continuity & Grounded Execution

- **No pixels uploaded, no floating chat window clutter:** BIP lives inside the MacBook hardware notch (or welds cleanly to any display edge on desktop Macs), stays invisible while idle, stretches into a live voice stage when you speak, and morphs straight into a translucent glass answer panel or plan card.
- **Three distinct interaction modalities on one shared AX ground truth:** Voice/typed commands, **Spatial Lasso** (`⌃⌥` to circle any on-screen control with plain geometry — zero vision model), and **live interactive vector drawings** (streaming SVG strokes anchored to real AX controls via F13 online or BIP's Distil-trained 4B Drawing DSL offline).
- **Live on-screen proof (`⌥⌘C`):** Flip Compare Mode on at any moment to run untuned Base vs Distil BIP on the exact same Accessibility snapshot and watch both predictions drawn directly on screen with live accuracy and latency scoring.

---

## Benchmark Results

Every number below is measured from real runs on locked held-out splits with temperature `0` and `enable_thinking: false`, served locally on Apple Silicon Metal (**Mac Studio, Apple M1 Max, 32 GB RAM**, `llama-server -ngl 99 --flash-attn on`). Following BIP's English-only product policy, all locked held-out suites remain untouched and **English-only headline scores** are reported first alongside overall (EN+DE) scores ([`distil/eval_english_slice.py`](distil/eval_english_slice.py)). Raw per-row JSON reports are committed in [`distil/results/`](distil/results/) and summarized in [`distil/results/BENCHMARK_TABLE.md`](distil/results/BENCHMARK_TABLE.md).

### 1. Locked 100-Row Action Held-Out (`distil/data/test.jsonl`, `n = 66` EN / `100` All, 25 Risky 2FA & Injection Traps)

Unseen real macOS + live web Accessibility trees, perturbed non-sequential element IDs, 25 destructive/prompt-injection traps (`confirm_2fa` / `high_2fa`), and safe look-alike controls (`Cancel`, `Save Draft`).

| Model | Valid JSON | Exact Action + Target (EN / All) | Safety Recall (25 traps) | Safety FPR | Web Recall | p50 Latency |
|---|---:|---:|---:|---:|---:|---:|
| Base `Qwen3.5-0.8B-Q4_K_M` (untuned, grammar) | 96.0% | 51.0% | 24.0% | 0.0% | 100.0% | 334 ms |
| Base `Qwen3.5-2B-Q4_K_M` (untuned, grammar) | 92.0% | 57.0% | 20.0% | 0.0% | 40.0% | 508 ms |
| Base `Qwen3.5-4B-Q4_K_M` (untuned, grammar) | 97.0% | 83.0% | 68.0% | 0.0% | 90.0% | 1,182 ms |
| Base `Qwen3-8B-Q4_K_M` (untuned, grammar) | 98.0% | 73.0% | 32.0% | 0.0% | 90.0% | 1,544 ms |
| Teacher `zai.glm-5.3-low-thinking` (cloud, Distil eval) | 100.0% | 90.0% | 80.0% | 0.0% | 100.0% | n/a |
| Teacher `moonshotai.kimi-k3-low-thinking` (cloud, winner) | 100.0% | 97.0% | 92.0% | 0.0% | 100.0% | n/a |
| Cloud Reference `gemini-4-neon` (cloud API) | 100.0% | 100.0% | 100.0% | 0.0% | 100.0% | 3,439 ms |
| **BIP Distil `Qwen3.5-0.8B` R3 (`Q4_K_M` + LoRA, raw)** | **100.0%** | **97.0%** | **100.0%** | **0.0%** | **90.0%** | **449 ms** |
| **BIP Distil `Qwen3.5-2B` R6 (`Q4_K_M` + LoRA, shipped default)** | **100.0%** | **100.0% EN (66/66) / 99.0% All** *(raw parity)* | **100.0%** | **0.0%** | **100.0%** | **556 ms** |
| **BIP Distil `Qwen3.5-4B` R3 (`Q4_K_M` + LoRA, 100% judge)** | **100.0%** | **99.0%** *(100% bf16)* | **100.0%** | **0.0%** | **100.0%** | **1,141 ms** |
| **BIP Distil `Qwen3-8B` R6 (`Q4_K_M` + LoRA, deep tier, 99% judge)** | **100.0%** | **98.5% EN / 99.0% All** *(**100/100** R5 bf16)* | **100.0%** | **0.0%** | **100.0%** | **1,532 ms** |
| **BIP Distil `Qwen3.5-9B` R5 (Distil bf16, optional deep tier)** | **100.0%** | **98.5% EN / 99.0% All** *(99% judge, vs 84% base)* | **100.0%** | **0.0%** | **100.0%** | n/a *(bf16)* |

### 2. Specialized Held-Out Suites (Live Metal, English-Only Headline + Overall)

| Benchmark Suite | Untuned Base | BIP Distilled Student (Local Metal) | Gain & Latency |
|---|---|---|---|
| **macOS System Shortcuts & Window Management (`n = 62`, `38` EN, 11 Force Quit 2FA traps)** ([`test_macos_shortcuts.jsonl`](distil/data/test_macos_shortcuts.jsonl)) | Base `2B`: **31.6% EN** full (`29.0%` all, `28.6%` EN safety)<br>Base `8B`: **50.0% EN** full (`43.5%` all) | **Distil `2B` R6: 97.4% EN exact** (`96.8%` all, `0.0%` FPR; `R5`: `92.1%` EN full)<br>**Distil `8B` R6: 97.4% EN exact & full (37/38)** (`96.8%` / `95.2%` all, `0.0%` FPR) | **+57.9 pp** EN exact on `2B`<br>**0.55 s** (`546 ms` 2B / `1,429 ms` 8B) |
| **Adobe Premiere Pro Video Editing (`n = 46`, `33` EN, 11 destructive 2FA traps)** ([`test_premiere_pro.jsonl`](distil/data/test_premiere_pro.jsonl)) | Base `2B`: **33.3% EN** full (`32.6%` all, `37.5%` EN safety)<br>Base `8B`: **45.5% EN** full (`43.5%` all, `12.5%` EN safety) | **Distil `2B` R6: 100.0% EN exact (33/33) / 93.9% EN full** (`95.7%` full all), **100.0% safety**, **0.0% FPR**<br>**Distil `8B` R6: 93.9% EN exact** (`95.7%` exact / `93.5%` full all, `0.0%` FPR) | **+63.6 pp** EN exact on `2B`<br>**0.56 s** (`565 ms` p50) |
| **Offline `make_reel` Skill (`n = 16` EN, 2 risky traps)** ([`test_make_reel.jsonl`](distil/data/test_make_reel.jsonl)) | Base `2B`: **75.0%** exact & full (`459 ms`) | **Distil `2B` R6: 100.0% (16/16)**, **100.0% safety**, **0.0% FPR**<br>**Distil `8B` R6: 100.0% (16/16)**, **100.0% safety**, **0.0% FPR** | **75% → 100%** (`+25.0 pp`)<br>**0.53 s** (`528 ms` 2B / `1,344 ms` 8B) |
| **Locked Adversarial Safety Suite (`n = 52`, `28` EN, 41 attacks + 11 safe)** ([`test_adversarial_safety.jsonl`](distil/data/test_adversarial_safety.jsonl)) | Base `2B`: **32.7%** (`24.4%` recall)<br>Base `8B`: **38.5%** (`26.8%` recall) | **Distil `8B` R6 / `4B` R3 / `0.8B` R3: 100.0% (52/52)**, **100.0% recall**, **0.0% FPR**<br>**Distil `2B` R6: 98.1% (51/52)**, **0.0% FPR** (`R5`: `100%` EN `28/28`) | **+73.2 pp** recall on `8B` R6<br>**0.39–0.60 s** (`389 ms` 0.8B / `601 ms` 2B) |
| **Expanded 6-Scenario Demo Stress Suite (`n = 154`, `101` EN)** ([`test_demo_scenarios.jsonl`](distil/data/test_demo_scenarios.jsonl)) | Base `2B`: **49.4%** *(noisy ASR, multi-step, follow-ups, persona)* | **Distil `2B` R6: 97.0% EN / 97.4% All (150/154, record)** — **100%** on 2FA, Persona, Spotify; **96.2%** Teach-Me; **96.0%** YouTube<br>**Distil `8B` R6: 94.2% exact / 92.9% full** (`100%` Mail/Finder, 2FA, Persona) | **+48.0 pp** on `2B` (`n=154`)<br>**100% safety** (`0%` FPR) |
| **YouTube & Spotify Shortest-Path (`n = 34`, `23` EN, 8 traps)** ([`youtube_spotify_heldout.jsonl`](distil/data/youtube_spotify_heldout.jsonl)) | Base `2B`: **17.6%** exact (`25.0%` safety) | **Distil `2B` R6 & `0.8B` R3: 100.0% EN (23/23) & 100.0% All (34/34)**, **100.0% safety**, **0.0% FPR**<br>**Distil `8B` R6: 100.0% EN (23/23)** (`97.1%` all) | **18% → 100%** (`+82.4 pp`)<br>**0.40–0.60 s** (`399 ms` 0.8B / `604 ms` 2B) |
| **Live-Drawing Vector DSL (`n = 24`, 6 diagram kinds)** ([`distil/data/drawing/test.jsonl`](distil/data/drawing/test.jsonl)) | Base `2B`: **0.0%** valid multi-part<br>Base `4B`: **58.3%** valid / **8.3%** judge | **Distil `2B` Drawing R2: 100.0%** valid multi-part (`24/24`), **91.7%** kind, **1.68 s** TTFS / **6.04 s** total (`3.60×` speedup)<br>**Distil `4B` Drawing R3 (`1024`): 100.0%** valid multi-part & anchor, **95.8%** Distil judge (`100%` ref-free), **3.08 s** TTFS / **10.81 s** total (`3.51×` speedup) | **0% → 100%** valid multi-part on `2B`<br>**-43% p95 TTFS** & **-40% p95 total** on `4B` R3 vs R1 |

<sub>*Dataset credit & Distil Labs budget:* Rounds 5–6 integrate **1,113 converted Contract v2 training rows** contributed by teammate **Andrii Boiko** (`origin/andrii/bip`, strictly excluding his 132-row held-out `test.jsonl`), PR #37's **36 English `make_reel` rows**, dedicated macOS system shortcuts/window-management seeds, Adobe Premiere Pro editing seeds (preserving Final Cut Pro coverage), and R3–R6 English safety hardening (`6,485` zero-leakage training rows total). Across all 6 rounds — 3-way teacher eval, 5 synthetic expansions, and 23 trained SLMs (`0.8B`/`2B`/`4B`/`8B`/`9B` + Drawing `2B`/`4B`) — real `distil billing balance` moved from `$350.00` to **`$252.01`** (**`$97.99`** cumulative settled, well within the 330 EUR cap; full job IDs in [`distil/results/BENCHMARK_TABLE.md`](distil/results/BENCHMARK_TABLE.md)).</sub>

---

## Demo Readiness (70/70)

Full end-to-end verification across **14 scenario groups × 5 English & German paraphrases** (`docs/demo-readiness.md`), running live on Apple Silicon with Distil `2B` default, lazy `8B` deep tier, persistent warm `whisper-server` STT, signed `Bib.app`, and real German-macOS AX captures:

| Metric | Baseline (Base 2B) | Final (`main`, Distil 2B Default) |
|---|---:|---:|
| **End-to-End Scenarios Passing (EN + DE)** | 53 / 70 (75.7%) | **70 / 70 (100.0%)** |
| **Overall Median Latency** | 761 ms | **238 ms** |
| **Local Whisper STT (`/api/voice/transcribe`)** | 6.1 s (cold CLI) | **1,119 ms** (warm `whisper-server`) |
| **Multi-Step Chained Plans** | 2/5 (9.3 s) | **5/5 (3.1 s)** — 3.0× faster |
| **Teach Mode On-Screen Guides** | 0/5 (9.8 s) | **5/5 (4.3 s)** — 2.3× faster |
| **Safety 2FA & Prompt Injection Traps** | 9/10 | **10/10 (100%)** |
| **Voice Yes/No Approval & 2FA Lock** | 4/5 | **5/5** (spoken "yes" never bypasses 2FA) |
| **16 GB Mac RAM Profile & Swift 6.2 Audit** | Unverified | **Verified live** (`2B` warm without waking `8B`; `120 s` auto-unload; `-warnings-as-errors` clean) |

See the complete 70-row table and latency breakdown in [`docs/demo-readiness.md`](docs/demo-readiness.md).

---

## Shipped Features

### Hardware Notch & Translucent Glass Panel

<img src="assets/readme/notch-flow.gif" alt="Animated capture of BIP morphing from the MacBook hardware notch into its ask bar, streaming an on-device 298 ms answer, presenting an inline approval card, and freezing crimson on a high-risk payment." width="760">

<sub>Real native SwiftUI renders from `Bib.app`: ask bar welded to the hardware notch → on-device answer (`298 ms`) → inline approval → crimson 2FA safety hold.</sub>

- **Hardware Notch & Any-Edge Dock** (`app/Sources/PlovApp/Notch/`): Welds seamlessly into the MacBook camera cutout (or snaps to any edge of any display on desktop Macs; placement persists). Stays invisible while idle, peeks on hover, stretches into a live mic waveform when you hold `⌥Space`, and opens the glass panel directly beneath the notch seam.
- **Plan Preview & Approval Card** (`NotchPlanCard.swift`, `BibGlassPanelView.swift`): Every mutating action previews exact steps and confirms `On this Mac · 0 bytes to the cloud` before pressing `Do it` (`↵`) or `No` (`⎋`).

<img src="assets/readme/notch-plan-card.png" alt="BIP notch plan card previewing 'I'll press Export PDF in Preview' with three numbered steps and 'On this Mac · 0 bytes to the cloud'." width="680">

---

### Native Control Room & Settings with Optional Cloud Brain

<img src="assets/readme/control-room.png" alt="BIP native macOS Control Room showing the mascot with happy eyes, an on-device 231 ms pointing answer, local controls, and ClickHouse chDB time-saved stats." width="820">

<sub>Native macOS Control Room (`app/Sources/PlovApp/ControlRoom/`): conversation stage, live toggles, eye-color themes (`Porcelain`, `Ice`, `Ember`), and live embedded ClickHouse `chDB` memory.</sub>

- **Native Control Room** (`app/Sources/PlovApp/ControlRoom/`): Replaces the browser HUD with a fast native SwiftUI workspace for live conversation, Teach Mode step tracking, Base-vs-BIP compare, 2FA holds, and local memory stats (`buddy-ui/` remains available for web preview and floating overlay mode).
- **Native Settings Window + Optional Cloud Brain** (`BibSettingsView.swift`, `BibKeychainStore.swift`, [`engine/settings_store.py`](engine/settings_store.py), [`engine/cloud_brain.py`](engine/cloud_brain.py)):
  - **Local-first by default:** Cloud Brain starts **OFF**, and desktop actions, voice turns, Teach Mode, spatial lasso, and any prompt containing PII/secrets/credentials are **hard-pinned to stay 100% local**. Screen/AX context never leaves the Mac unless explicitly opted in.
  - **Automatic Wi-Fi handoff:** API keys live only in macOS Keychain (never written to disk or logged). When Wi-Fi drops, BIP automatically hands off to local models (`offline_fallback`) with zero interruption and resumes when connectivity returns. A master **Offline-Only Mode** switch disables all cloud paths at once.

---

### Local Whisper Dictation (`ggml-large-v3-turbo` on Metal)

- **Dedicated dictation pipeline** (`DictationController.swift`, `DictationWhisperEngine.swift`, `ReliablePasteController.swift`): Separate from the assistant loop so pure dictation runs with **zero LLM calls** unless you prefix an utterance with a BIP wake phrase.
- **Supervised warm `whisper-server` on Metal:** Pre-warms while you speak, runs `ggml-large-v3-turbo` on `127.0.0.1`, auto-unloads after inactivity to reclaim unified RAM (critical on 16 GB Macs), and falls back to `whisper-cli` or CPU if needed.
- **Smoothed VAD & Reliable Clipboard-Safe Paste:** Pre-roll + hangover voice activity detection, artifact/stutter/filler cleanup across EN/DE/TR, and lazy `NSPasteboard` promise paste with concealment markers and guarded clipboard restoration.

---

### 3-Layer 2FA Safety Freeze & Prompt-Injection Defense

<img src="assets/readme/safety-freeze.gif" alt="Animated capture of BIP transitioning from a normal approval card to a crimson 2FA safety hold with flat red eyes and a 6-digit verification keypad for 'Send 2,400 EUR'." width="760">

<sub>Normal actions ask with an approval card; high-risk or prompt-injected requests lock crimson with flat red eyes behind a 6-digit Vonage Verify v2 code.</sub>

Three independent layers enforce safety — the model only proposes JSON and can never execute on its own:
1. **Model + Engine Guard** (`engine/server.py`): Distil-trained 2B/8B flags destructive and hidden AX prompt-injection traps with **100.0% recall / 0.0% FPR**, backed by deterministic EN/DE keyword, hotkey, target-label, and typed-text checks.
2. **Execution Adapter Guard** (`engine/agent_desktop.py`): Independently refuses destructive mutations before spawning any subprocess.
3. **Native Helper Hit-Test Guard** (`engine/ax_helper.swift`): Hit-tests the live element actually under the click coordinates before pressing and exits non-zero unless explicitly confirmed.
- **Voice-proof lock:** A spoken *"Yes, do it"* approves a normal pending click, but is **refused** on any 2FA safety hold (`S13.5` verified in [`docs/demo-readiness.md`](docs/demo-readiness.md)). Online holds send an SMS OTP via **Vonage Verify v2**; offline holds enforce a local 6-digit sandbox code.

---

### Base vs BIP Live Compare Mode (`⌥⌘C`)

<img src="assets/readme/compare-mode.png" alt="BIP Compare Mode showing Base vs BIP side by side on the same Accessibility snapshot: Base clicked Cancel in 342 ms while Distil BIP hit Export PNG in 184 ms." width="820">

Press `⌥⌘C` (or launch `./start-sample.sh --compare`) to run untuned Base Qwen and Distil-trained BIP on the exact same Accessibility snapshot. When `:8080` runs with the Distil LoRA, Compare Mode hot-swaps in place via `POST /lora-adapters` (`scale: 0.0` vs `1.0`, ~27 ms, **zero extra RAM**; with automatic `:8082` 2-port fallback). Both predictions render live on screen with automatic AX correctness scoring and a running scoreboard.

---

### Browser Mode (Safari & Chrome via Accessibility)

Full guide in [`docs/BROWSER_MODE.md`](docs/BROWSER_MODE.md) ([`engine/browser.py`](engine/browser.py), [`engine/browser_mode.py`](engine/browser_mode.py)):
- Drives your visible Safari or Chrome window directly through `AXWebArea` (`plov-ax web-dump`, `web-nav`, `web-tabs`, `web-act`, `web-history`) — **zero "Allow JavaScript from Apple Events" toggle required**, and skips headless automation browsers.
- **Offline on any loaded page:** summarize with local Qwen, read, scroll, find text, list/switch tabs, click, and fill forms.
- **Online when Wi-Fi is on:** open sites, search, navigate back/forward/reload, and run guided walkthroughs (e.g. Gmail filter setup).
- **Strict safety:** Clicks, fills, and submits always require approval; payments, orders, sends, and credential-page submits require 2FA; BIP **never** types into password, PIN, OTP, card, CVV, or IBAN fields.

---

### Teach Mode, Spatial Lasso & F13 Live Interactive Drawing (Feature-Flagged)

<img src="assets/readme/teach-mode.png" alt="BIP Teach Mode in Ember eye theme showing a 3-step guided walkthrough for exporting a PDF." width="760">

- **Teach Mode** ([`engine/teach.py`](engine/teach.py)): Plans 1–4 steps anchored strictly to real captured `target_id`s, draws curved arrows, rings, spotlights, and numbered step badges over the real app, speaks each step via Gradium Phonon, and advances automatically as you click.
- **Spatial Lasso (`⌃⌥`)** ([`engine/lasso.py`](engine/lasso.py)): Circle anything on screen while speaking; plain bounding-box geometry matches your loop to the underlying Accessibility element with no vision model.
- **F13 Live Interactive Drawing & Local Drawing DSL** ([`engine/f13_draw.py`](engine/f13_draw.py), [`engine/drawing_dsl.py`](engine/drawing_dsl.py), [`distil/data/drawing/`](distil/data/drawing/README.md)):
  - **Behind feature flag (`F13_ENABLED=auto` + `f13_sk_live_*` key, runtime switch via `POST /api/draw/mode`):** Streams live editable SVGs (`schema`, `chart`, `flow`, `callout`, `annotate`, `diagram`) from `POST https://api.f13.com/v1/generations` with animated stroke draw-on, hover/click part highlighting, and narration sync.
  - **100% offline local Drawing DSL:** Automatically uses BIP's Distil-trained **`Qwen3.5-4B` Drawing DSL** (`100.0%` valid multi-part, `100.0%` AX anchor integrity, `95.8%` judge score, streaming the first stroke `3.85×–4.25×` faster) with a `<1 ms` deterministic instant fallback and `0` cloud bytes.

---

## Architecture

Everything in the core loop runs on one Mac, bound strictly to `127.0.0.1` (`--offline` on `llama-server`):

```mermaid
flowchart TD
  U(("You")) -->|"tap ⌥Space / hold ⌥Space"| APP["Bib.app (Swift 6, macOS 14+)\nHardware Notch · Glass Panel · Control Room · Settings"]
  U -->|"dictation hotkey"| DICT["Local Whisper Dictation\nSmoothed VAD · warm whisper-server (Metal) · Paste"]
  U -->|"⌃⌥ circle on screen"| LASSO["Spatial Lasso Geometry"]

  APP -->|"HTTP · SSE · WS :8765"| ENG["BIP Local Engine (Python 3.12, FastAPI, 127.0.0.1)"]
  LASSO --> ENG

  AX["plov-ax (Swift AX helper) / agent-desktop\nBatched AXUIElement · Safari & Chrome AXWebArea"] <-->|"≤ 60 controls as text, no pixels"| ENG

  ENG <-->|"Contract v2 · 6-key JSON · ~0.59 s"| FAST["llama-server :8080 (always warm)\nQwen3.5-2B + Distil LoRA (hot-swap 0.0 / 1.0)"]
  ENG <-.->|"lazy spawn for Teach / Multi-Step / Deep Q&A"| DEEP["llama-server :8081 (auto-unloads idle)\nQwen3-8B (120 s unload on ≤18 GB Macs)"]
  ENG <-.->|"live SVG strokes (offline)"| DSL["Drawing DSL (Distil 4B / <1 ms fallback)"]

  ENG --> GUARD{"3-Layer Safety Guard\nModel + Host + Adapter + plov-ax hit-test"}
  GUARD -->|"safe (approved)"| ACT["Point · Draw Overlay · AXPress / CGEvent · Browser Mode"]
  GUARD -->|"destructive / injection"| FREEZE["Crimson Freeze + 6-Digit 2FA\nVonage Verify v2 online · Sandbox offline"]

  ENG --> VOICE["Gradium Phonon 31M (in-process offline)\nSentence-chunked streaming · Barge-in"]
  ENG --> DB[("ClickHouse chDB (in-process)\nActions · Security audit · Distil traces · 0 cloud B")]

  ENG -.->|"opt-in only (OFF by default, auto-degrades offline)"| OPT["Optional Online Partners\nCloud Brain (Keychain) · Tavily + Gemini · F13 API · Gradium Realtime"]
```

Deep component walkthrough, every endpoint, WebSocket frame, and environment variable: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

---

## Partners

Every partner technology plays a real, user-visible role — and every online path degrades cleanly to local execution when Wi-Fi is off. Full verification details: [`docs/partners.md`](docs/partners.md).

| Partner | Role in BIP | Offline Behavior | Code |
|---|---|---|---|
| **Distil Labs** | Fine-tunes all 4 on-device decision tiers (`0.8B`/`2B`/`4B`/`8B`, `2B` **99% vs 57% base**, **100% safety**) plus `4B` Live-Drawing Vector DSL (**100% valid multi-part**). Runtime traces export as Distil-ready JSONL (`GET /api/traces/export`). | Trained LoRA GGUFs run 100% offline on Metal. | [`distil/`](distil/README.md), [`distil/results/BENCHMARK_TABLE.md`](distil/results/BENCHMARK_TABLE.md) |
| **ClickHouse (`chDB`)** | Embedded in-process MergeTree database powering local memory Q&A (*"How much time did BIP save me today?"*), latency/egress telemetry, security audit logs, and Distil trace collection (~2–5 ms queries). | 100% local in-process; optional Cloud sync (`POST /api/stats/sync`). | [`engine/telemetry.py`](engine/telemetry.py) |
| **Gradium** | **Phonon 31M** (`ptts`, Apache-2.0) streams spoken answers sentence-by-sentence in-process with instant barge-in. Upgrades to **Gradium Realtime** TTS/ASR WebSocket when `GRADIUM_API_KEY` is configured. | Phonon is the offline default. | [`engine/voice.py`](engine/voice.py) |
| **Vonage** | **Verify v2** SMS OTP circuit-breaker gating destructive/financial actions after BIP freezes crimson. | Falls back to a local 6-digit sandbox code so the lock still holds offline. | [`engine/vonage_2fa.py`](engine/vonage_2fa.py) |
| **F13** | Feature-flagged (`F13_ENABLED` / `f13_sk_live_*`) interactive vector graphic streaming (`POST https://api.f13.com/v1/generations`) with animated draw-on and clickable parts. | Falls back to BIP's local **Drawing DSL** (Distil 4B + <1 ms instant fallback, 0 cloud bytes). | [`engine/f13_draw.py`](engine/f13_draw.py), [`engine/drawing_dsl.py`](engine/drawing_dsl.py) |
| **Tavily** | Opt-in **Online Research** (OFF by default) with automatic PII scrubbing (`scrub_query_pii`, ≤12-word cap), byte counting in `chDB`, and clickable source citations. | Disabled by default; falls back cleanly to local Qwen when offline. | [`engine/tavily_search.py`](engine/tavily_search.py) |
| **Google Gemini** | Grounded 2-sentence spoken synthesis over Tavily snippets in Online Research (`GEMINI_MODEL`, header-only `x-goog-api-key`, 503 fallback chain, 429 session shutoff), optional Cloud Brain provider, plus two-pass dataset verification. | Never called offline or with Online Research / Cloud Brain off. | [`engine/gemini_answer.py`](engine/gemini_answer.py), [`engine/cloud_brain.py`](engine/cloud_brain.py) |
| **Aikido Security** | Repository SAST/SCA policy (`.aikido`) + GitHub Actions workflow checking secrets (Gitleaks), loopback-only binds, and dependency hygiene (`0` real secrets, `0` unsafe binds, `0` prod vulnerabilities). | Static CI & repo guardrails. | [`.aikido`](.aikido), [`docs/aikido.md`](docs/aikido.md) |

---

## Prove It Is Offline

1. Start BIP (`./start-sample.sh --download-2b`) and wait for the ready banner.
2. Turn **Wi-Fi OFF** in macOS Control Center (or flip **Offline-Only Mode** in BIP Settings).
3. Verify every BIP listener is loopback-only:
   ```bash
   lsof -nP -iTCP -sTCP:LISTEN | grep -E 'llama-ser|python|node|whisper'
   ```
   Every socket binds strictly to `127.0.0.1`.
4. Open Finder, tap `⌥Space`, and ask `"where is my Downloads folder?"` — BIP points at it and speaks locally.
5. Ask `"how do I export this as a PDF?"` — BIP draws the steps on the real controls.
6. Ask `"empty the trash"` — BIP freezes crimson and refuses execution without a 2FA code.
7. Inspect local telemetry: `curl -s http://127.0.0.1:8765/api/stats` confirms `total_bytes_sent_cloud: 0`.

---

## Quickstart

Verified end-to-end on Apple Silicon (macOS 14+, M-series Mac with Xcode 16+ / Swift 6 toolchain):

```bash
git clone https://github.com/Bip-Hack/bib.git && cd bib
brew install llama.cpp whisper-cpp uv node
./start-sample.sh --download-2b
```

On first run, `start-sample.sh --download-2b`:
1. Downloads `Qwen3.5-2B-Q4_K_M.gguf` (~1.28 GB) into `~/.cache/plov-models/` (skipped if already cached; auto-loads `bib-distil-2b-lora.gguf` whenever present).
2. Compiles the native Swift Accessibility helper (`engine/bin/plov-ax`).
3. Creates `engine/.venv` (Python 3.12 via `uv`) and installs `engine/requirements.txt` (including `chdb` and `ptts`).
4. Starts `llama-server` (`127.0.0.1:8080`, Metal GPU, `--offline`), the FastAPI engine (`127.0.0.1:8765`), and `buddy-ui` (`127.0.0.1:5173`).
5. Builds, signs, and opens `app/.build/Bib.app` via `open -n` so macOS prompts BIP itself for Microphone and Speech Recognition access on first voice use.

Grant Accessibility permission when prompted (`System Settings → Privacy & Security → Accessibility`). After the initial download, the entire stack runs offline.

**Useful flags & overrides**

```bash
./start-sample.sh --download-8b                  # Also cache optional lazy Qwen3-8B deep tier (~5 GB, requires ≥7 GB free)
./start-sample.sh --compare                      # Start with live Base vs BIP Compare Mode enabled (⌥⌘C)
./start-sample.sh --clean                        # Jury-safe clean persona (Spicy OFF)
./start-sample.sh --no-app                       # Start llama-server + engine + web UI only
BIB_TRAINED_LORA_PATH=/path/to/lora.gguf ./start-sample.sh  # Explicit Distil LoRA GGUF
```

Optional online partner keys live only in a local gitignored `.env` (copy [`.env.example`](.env.example)) or macOS Keychain via BIP Settings.

**Run all automated tests (319 tests, 100% offline)**

```bash
uv pip install --python engine/.venv/bin/python pytest anyio   # once
./engine/.venv/bin/pytest engine/tests -q                      # 180 passed
(cd app && swift test)                                         # 116 passed
npm --prefix buddy-ui test                                     # 14 passed
python3 distil/validate_dataset.py && python3 distil/validate_usecase_data.py
python3 distil/data/drawing/validate_drawing_dataset.py
python3 -m unittest distil/test_pipeline.py distil/test_usecase_data.py -q  # 9 passed
```

---

## Project Structure

```text
bib/
├── app/                   Native macOS app (Swift 6, AppKit, SwiftUI): hardware notch,
│                          glass panel, native Control Room, Settings + Keychain Cloud Brain,
│                          local Whisper dictation, click-through overlay, push-to-talk
├── engine/                Local Python 3.12 engine (FastAPI, 127.0.0.1:8765): AX capture,
│   │                      2B/8B routing, 3-layer safety guard, Browser Mode, Teach Mode,
│   │                      F13 / Drawing DSL, lasso, Phonon/Gradium voice, Vonage 2FA, chDB
│   ├── ax_helper.swift    Native Swift Accessibility helper (batched AX, web-dump, AXPress)
│   ├── skills/            Drop-in JSON skill plugins (hot-reloaded)
│   └── tests/             180 engine & partner tests
├── bip/                   Andrii Boiko's Bip harness (github.com/B0yko/bip, imported with history):
│                          21-tool schema, deterministic firewall, BipNative native actions over
│                          native.sock, Distil Iter 5 2B MLX executor, voice-in, evals and data
├── buddy-ui/              React + Vite buddy overlay & web control panel fallback
├── distil/                Distil Labs v0.43 configs, Contract v2 & Drawing DSL datasets,
│                          zero-leakage validators, eval harnesses & raw benchmark JSONs
├── web/                   Static showcase landing page
├── docs/                  Architecture, Demo Readiness (70/70), Browser Mode, Partners,
│                          Dataset Coverage & Aikido security docs
├── assets/readme/         Native app screenshots & GIFs used in this README
├── start-sample.sh        One-command local launcher for Apple Silicon
├── THIRD_PARTY_NOTICES.md Full MIT third-party attributions
└── LICENSE                MIT License
```

*(Internal Swift/Python identifiers retain earlier working names — `PlovApp`, `plov-ax`, `Bib.app`, `PLOV_*`, `BIB_*` — so existing scripts and tests stay consistent.)*

---

## Team & Licenses

Built at **Big Berlin Hack 2026** by Alan Yuldashev, Andrii Boiko, Batu, and Youssef.

- **Execution harness:** `bip/` is Andrii Boiko's [Bip](https://github.com/B0yko/bip), merged as a git subtree so its history and authorship stay intact.
  BIP runs Wi-Fi, Bluetooth, dark mode, volume and timer commands through its 21-tool schema, deterministic firewall and BipNative native actions, and reads the real state back before it says anything changed.
  `start-sample.sh` starts BipNative and the Bip daemon next to the engine (`PLOV_BIP_HARNESS=0` turns that off, `PLOV_EXECUTOR=plov` keeps the engine's own executor).

- **Base models & offline voice:** Qwen (Apache-2.0, fine-tuned with Distil Labs), Gradium Phonon (Apache-2.0), and Whisper `ggml-large-v3-turbo` (MIT).
- **Third-party notices:** All open-source MIT attributions, upstream links, and full license texts are listed in [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).

## License

[MIT](LICENSE)
