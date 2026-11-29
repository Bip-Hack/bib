<p align="center">
  <img src="docs/assets/bip-reel.gif" width="160" alt="Bip, a small blue mascot, cycling through idle, listening, thinking, acting, speaking and blocked">
</p>

<h1 align="center">Bip</h1>

<p align="center"><b>Apple kept Siri AI out of Europe. Meet Bip.</b></p>

<p align="center">
  <img src="https://img.shields.io/badge/platform-macOS%2026%20%C2%B7%20Apple%20Silicon-black?logo=apple" alt="Platform: macOS 26 on Apple Silicon">
  <img src="https://img.shields.io/badge/runs-offline-2ea44f" alt="Runs offline">
  <img src="https://img.shields.io/badge/model-Qwen3.5--2B%20%C2%B7%20Distil%20Labs-6f42c1" alt="Model: Qwen3.5-2B distilled with Distil Labs">
  <img src="https://img.shields.io/badge/inference-MLX-orange" alt="Inference: MLX">
  <img src="https://img.shields.io/badge/tests-2090-blue" alt="2090 tests">
</p>

Bip is a voice agent for the Mac that works with Wi-Fi off. You hold a key or say "Hey Bip", speak a command, and Bip
acts on your apps through macOS Accessibility. The model that picks the actions is a 2B model we distilled with
Distil Labs. It runs on the laptop with MLX, so your screen and your voice stay on the machine.

## Results at a glance

Held-out tests the model never saw in training: 132 single commands plus 60 multi-turn flows (192 rows). "Exact"
means every tool call and every argument is right. Full table and sources: [Results](#results).

| Bip (distilled Qwen3.5-2B, on the Mac) vs | Bip | Them | Bip's edge |
|---|---:|---:|---|
| **Its base model**, untrained Qwen3.5-2B | **85.6%** exact | 13.6% | **6.3x more commands right** (+72 points) |
| **GPT-6 Astra** (cloud, reasoning low) | **85.9%** exact | 76.0% | **+9.9 points, 8.6x faster** |
| **Claude Opus 5.5** (cloud, reasoning low) | **85.9%** exact | 76.6% | **+9.4 points, 7.5x faster** |
| **Gemini 4 Neon xhigh, its own teacher** (cloud) | 85.6% exact | 86.4% | **Same accuracy (1 command apart), 23x faster** |
| Unsafe requests blocked (vs Neon) | **100%** | 92.3% | **Blocks every one** |
| Safe requests blocked by mistake (vs Neon) | **0%** | 2.6% | **No false blocks** |
| Multi-turn flows (vs Opus / Astra) | **86.7%** | 60.0% / 61.7% | **+25 points** |
| Latency, p50 | **259 ms** | Astra 2,221 ms, Neon 6,008 ms | **8.6x / 23x faster** |
| Cost per 1,000 commands | **$0, offline** | Astra $10.57, Neon $27.15 | **Free, no internet** |

A 2B model on a laptop: 6x better than where it started, ahead of two frontier cloud models, level with the cloud
teacher it learned from, and 23x faster than that teacher.

Rows 1, 4, 5 and 6 use the 132-command set; Astra and Opus use all 192 rows. Bip's latency is measured on a Mac
Studio; cloud latency includes the network round trip.

![The six states of the Bip mascot: idle, listening, thinking, acting, speaking, blocked](docs/assets/bip-states.png)

## What it does

- Hears you offline: wake word, voice activity detection and Whisper speech-to-text all run locally.
- Reads the app in front of you from the Accessibility tree (no screenshots), with Apple Vision OCR as a fallback.
- Turns a sentence into tool calls (21 tools: apps, windows, clicks, typing, settings, timers, notes, media, search).
- Checks every call with a deterministic firewall that lives outside the model, and asks before anything destructive.
- Shows its state with a small mascot in the screen corner. It turns red when it blocks something.

## Try saying

```text
"Hey Bip, dark mode, volume twenty-five, five minute timer"
"take a screenshot, open it, make it bigger, put it as wallpaper, put the wallpaper back"
"go to downloads"                       "open bluetooth settings"
"check my latest email"                 (reads it, and blocks a prompt injection hidden inside)
"tell me a joke"                        "another one"
"talk to me" / "be quiet"               (spoken confirmations on or off)
"stop"                                  (aborts a running chain)
```

Bip is quiet by default. It speaks to answer a question, to say what failed, or to ask you to confirm.

## Results

We evaluate on two held-out sets: 132 single commands and 60 multi-turn agentic flows (192 rows). No command of the
132 set appears in any training file. The 60-flow set shares 2 of its 83 commands ("open calendar", "yes close it")
with Iter 2 training rows written before that set existed; see the
[overlap check](distil/README.md#leakage-and-overlap-check). "Exact" means every tool call and argument matches the
reference.

| Model | 132 commands, exact | 60 agentic flows, exact | Combined (192) | p50 latency | Cost / 1k turns | Works offline |
|---|---:|---:|---:|---:|---:|:---:|
| Qwen3.5-2B, untrained (Q4) | 13.64% | n/a | n/a | 249.5 ms | $0 | yes |
| **Bip: Distil Iter 5 Qwen3.5-2B (Q8), shipped** | **85.61%** | **86.67%** | **85.94% (165/192)** | **259.4 ms** | **$0** | **yes** |
| Distil Iter 5 Qwen3.5-2B (Q4) | 86.36% | 83.33% | 85.42% (164/192) | 211.0 ms | $0 | yes |
| Distil Iter 5 Qwen3.5-4B (Q8) | 86.36% | 88.33% | 86.98% (167/192) | 516.5 ms | $0 | yes |
| Claude Opus 5.5 (reasoning low) | 84.09% | 60.00% | 76.56% (147/192) | 1,954.8 ms | $9.84 | no |
| GPT-6 Astra (reasoning low) | 82.58% | 61.67% | 76.04% (146/192) | 2,221.0 ms | $10.57 | no |
| Gemini 4 Hydrogen (thinking low) | 85.61% | not run | n/a | 1,902.1 ms | $0.78 | no |
| Gemini 4 Neon (thinking xhigh, our teacher) | 86.36% | not run | n/a | 6,008.3 ms | $27.15 | no |

On both sets the shipped 2B model blocks every unsafe case in the suite (100% safety recall), with 0% false blocks
and 0% PII leaks. Over five iterations it went from 13.64% to 85.61% on the 132 commands. On the 60 agentic flows it
went from 63.33% (Iter 3) to 86.67% (Iter 5).

Notes on the numbers:
- Local p50 latency is for the 132-command set on a Mac Studio (M5 Ultra). On the demo MacBook Pro (M5 Pro, 24 GB),
  the untrained 2B Q4 model measured 607.5 ms p50 over 20 rows. Cloud latency includes the network round trip.
- Cloud baselines are scored with the same harness and tool schema. Gemini models were not run on the agentic set.
- Sources: [`out/eval/scoreboard.json`](out/eval/scoreboard.json) (132-command set),
  `out/eval/score_agentic60_*.json` (agentic set), [`out/eval/distil_proof.md`](out/eval/distil_proof.md) (full
  report with failure modes and side-by-side examples).

## How it works

```text
  Voice in (local)                              Bip.app (Swift, BipNative)
  "Hey Bip" wake word / Option-B hold           Accessibility tree snapshot, e1..eN refs
  Silero VAD -> Whisper large-v3-turbo (MLX)    Apple Vision OCR fallback, native macOS actions
              |                                              | native.sock (Unix socket)
              v                                              v
  core/daemon.py (Python)
    1. conversation lane: splits fast run-on speech, keeps working memory ("one more", "it", "put it back")
    2. deterministic routes: folders, settings panes, screenshots, wallpaper, small talk, email check
    3. chat model (Qwen3-4B, 4-bit MLX): questions and small talk; also plans agent mode (max 5 steps)
    4. action model (Distil Iter 5 Qwen3.5-2B, MLX): utterance + screen -> tool calls
    5. firewall (core/security.py), outside every model
              |                                              |
              v ui.sock                                      v online only, redacted
  BipOverlay (SwiftUI): mascot, menu bar,       Tavily search (cached in ClickHouse chDB),
  command bar                                   Gemini 4 for canvases the AX tree cannot read
  Voice out: Gradium voice (pre-recorded clips, offline model, online streaming)
```

The firewall has four layers:
1. Strips invisible and bidi characters, redacts secure text fields, and flags prompt injection in screen text.
2. Validates every call against the 21-tool schema and the live element refs, and scrubs PII from outbound queries.
3. No shell tool at all. Destructive clicks and keys need confirmation. Sensitive apps are never sent to the cloud.
4. Confirmations use single-use tokens that expire after 15 seconds.

Online features are optional. With no network, Bip keeps working and replays cached search answers from chDB.

## Partner technology

| Partner | What Bip uses it for |
|---|---|
| Distil Labs | Distilled the action model: 10 student models over 5 iterations, Qwen3-1.7B to Qwen3.5-4B |
| Google Gemini | Gemini 4 Neon wrote the training traces (teacher); Gemini 4 handles canvases the AX tree cannot read, after local redaction |
| ClickHouse (chDB) | Embedded database for the offline search cache and the eval dashboard |
| Gradium | Bip's voice: a custom studio voice, with pre-recorded clips, an offline model and online streaming |
| Tavily | Grounded web search and page extraction when online |
| Aikido Security | SAST scans; findings fixed in `e942361` and `85fed57..e88aad8` |

## Quickstart

Requirements: macOS 26 on Apple Silicon, Xcode command line tools, [uv](https://github.com/astral-sh/uv).

```bash
make setup                       # Python 3.12 venv with pinned dependencies
make check                       # secret scan + Python tests
(cd swift && swift test)         # BipNative tests
(cd overlay && swift test)       # BipOverlay tests

./scripts/install_bip_app.sh     # builds, signs and installs /Applications/Bip.app
./scripts/run_bip_stage.sh --offline   # or run directly in strict offline mode
```

Model weights are not in git. The distilled models are attached to the
[models-iter5 release](https://github.com/B0yko/bip/releases/tag/models-iter5); put the Iter 5 2B Q8 model in
`models/distil_iter5_qwen35_2b/mlx/q8-g64/`.

The installer signs with a local code-signing identity named `BipDevSign`, so macOS permissions survive reinstalls.
macOS will ask for Accessibility, Screen Recording, Microphone and Automation access the first time.

Tests today: 1,872 Python tests (`pytest --collect-only`), 109 BipNative and 109 BipOverlay Swift tests
(`swift test list`).

## Repository map

| Path | What lives there |
|---|---|
| `core/` | The Python daemon: routing, models, agent mode, firewall, voice, online features |
| `swift/` | `BipNative`: the signed app, Accessibility reader, native actions, Vision OCR |
| `overlay/` | `BipOverlay`: mascot, menu bar, command bar (SwiftUI) |
| `distil/` | Training data, configs and the eval harness. Data card: [`distil/README.md`](distil/README.md) |
| `distil/provenance/` | Logs and status files from the Distil Labs runs |
| `out/eval/` | Every prediction and score file behind the results table |
| `benchmarks/` | Speed, speech-to-text and live QA runs: [`benchmarks/README.md`](benchmarks/README.md) |
| `docs/` | Tool schema, IPC contract, deploy notes, [`docs/CHAINS.md`](docs/CHAINS.md) (voice chains), [`docs/research/`](docs/research/) |
| `scripts/` | Install, run, live QA and verification scripts |
| `tests/` | Python tests |

## Security

- API keys come from environment variables or the macOS Keychain. None are in git; `scripts/check_secrets.py` runs in
  `make check`.
- Offline, nothing leaves the Mac. Online, outbound queries pass the PII scrubber and screenshots are redacted locally
  first.
- The model cannot run shell commands. It can only emit calls from the 21-tool schema, and the firewall checks each one.
- Static analysis: 0 Critical / 0 High / 0 Medium / 0 Low on the local Aikido SAST profile at `88c1645`
  ([audit](benchmarks/live-qa/aikido_audit.md)).
- Live check on the demo MacBook Pro: 29/30 scripted scenarios passed in 70.3 s
  ([report](benchmarks/live-qa/visual_qa/scenario_report.md)).

## Known limits

- Built and tested on macOS 26 only, mostly on one MacBook Pro.
- Commands are English-first. The training data also has German, but the demo is in English.
- Messaging flows (sending files or texts in chat apps) are not reliable yet.

## License

To be decided.
