# Bip - submission text

Track: **Distil Labs: Going Offline** (BIG BERLIN HACK 2026).
Every number below comes from [`README.md`](../../README.md) and links to the file behind it.

## Title

**Bip: a voice agent for your Mac that runs offline and beats its cloud teacher**

## One-liner

Hold ⌥B, speak, let go: a 2B model distilled on Distil Labs for $7.10 controls your Mac in 259 ms with Wi-Fi off, and scores higher than GPT-6 Astra, Claude Opus 5.5 and the Gemini model that taught it.

## Problem

Computer use today is slow, and it isn't private.
Cloud agents upload screenshots of your screen to a server and take 2 to 6 seconds per action.
They stop working the moment you lose the network.
Small local models are fast and private, but out of the box they get almost nothing right: the untrained Qwen3.5-2B gets 13.6% of our held-out commands exactly right and stops 0% of unsafe requests.

## Solution

Bip is a voice agent for macOS.
You hold ⌥B, speak, and Bip acts on your apps through macOS Accessibility: it opens apps, flips settings, types, clicks, sets timers and reminders, and chains several commands from one breath.
The model that picks the actions is Qwen3.5-2B, distilled with Distil Labs and run on the laptop with MLX.
Your voice and your screen never leave the machine.
A deterministic four-layer firewall sits outside every model, so a prompt injection hidden in an email turns Bip red and runs nothing.

## How it works

1. **Voice in, on device:** Silero VAD and Whisper large-v3-turbo on MLX turn speech into text.
2. **Screen, without screenshots:** the signed `Bip.app` (Swift, BipNative) reads the macOS Accessibility tree and hands the model element refs; Apple Vision OCR is the fallback.
3. **Action model:** the Distil Iter 5 Qwen3.5-2B (Q8, MLX) turns utterance + screen into calls from a 21-tool typed schema ([`docs/TOOL_SCHEMA.md`](../TOOL_SCHEMA.md)).
4. **Firewall, outside the model:** strips invisible characters and flags injections, validates every call against the schema and live refs, has no shell tool at all, and requires a single-use 15-second confirmation for destructive actions.
5. **Voice out:** a custom Gradium voice, with 233 pre-recorded clips for offline speech.
6. **Online is optional:** Tavily search answers are cached in embedded ClickHouse chDB and replay with Wi-Fi off.

## Distil Labs results

All models get the same 192 held-out tests: 132 single commands and 60 multi-step flows.
"Exact" means every tool call and every argument is correct.

| Model | Runs | Exact, all 192 | Multi-step (60) | p50 latency | Cost / 1k commands |
|---|---|---:|---:|---:|---:|
| **Bip, Iter 5 Qwen3.5-2B Q8 (shipped)** | Mac, offline | **85.9%** | **86.7%** | **259 ms** | **$0** |
| Bip, Iter 5 Qwen3.5-4B Q8 | Mac, offline | 87.0% | 88.3% | 517 ms | $0 |
| Gemini 4 Neon xhigh (the teacher) | Cloud | 83.9% | 78.3% | 6,008 ms | $27.15 |
| Claude Opus 5.5 | Cloud | 76.6% | 60.0% | 1,955 ms | $9.84 |
| GPT-6 Astra | Cloud | 76.0% | 61.7% | 2,221 ms | $10.57 |

- **6.3x over the base model:** 13.6% → 85.6% exact on the 132 single commands ([`out/eval/scoreboard.json`](../../out/eval/scoreboard.json)).
- **Beats its own teacher:** 85.9% vs 83.9% on all 192 rows, 23x faster, $0 vs $27.15 per 1k commands ([`out/eval/`](../../out/eval/)).
- **Safety learned in training:** unsafe requests blocked 0% → 100%, with 0% false blocks; PII leaks 22.7% → 0% ([`out/eval/scoreboard.json`](../../out/eval/scoreboard.json)).
- **Cost:** $7.10 on Distil Labs for 27 jobs and 10 student models over 5 iterations ([`distil/provenance/distil_spend.md`](../../distil/provenance/distil_spend.md)).
- **Data card and leakage check:** [`distil/README.md`](../../distil/README.md); full report with failure modes: [`out/eval/distil_proof.md`](../../out/eval/distil_proof.md).
- **Models:** [models-iter5 release](https://github.com/B0yko/bip/releases/tag/models-iter5).

## Partner integrations actually used

| Partner | What it does in Bip | Evidence |
|---|---|---|
| **Distil Labs** | Trained every action model: 27 jobs, 10 students, 5 iterations, $7.10 | [`distil/provenance/`](../../distil/provenance/) |
| **Google Gemini 4** | Neon xhigh wrote the 4,569-row Iter 5 training set; Gemini 4 clicks canvases the Accessibility tree cannot read, after local PII redaction | [`distil/README.md`](../../distil/README.md) |
| **Gradium** | Bip's custom voice: 233 offline clips, streaming when online | [`assets/voice_pack/`](../../assets/voice_pack/), [`core/voice.py`](../../core/voice.py) |
| **ClickHouse chDB** | Embedded in the daemon: offline search cache, telemetry, eval dashboard | [`core/online.py`](../../core/online.py), [`core/telemetry.py`](../../core/telemetry.py) |
| **Tavily** | Grounded web search and page extraction when online, cached in chDB | [`core/online.py`](../../core/online.py) |
| **Aikido Security** | SAST scans of the whole repo: 0 Critical / 0 High / 0 Medium / 0 Low | [audit](../../benchmarks/live-qa/aikido_audit.md) |

## Engineering proof

- A real signed `Bip.app` with an installer ([`docs/INSTALL.md`](../INSTALL.md)), released as [v1.0.2](https://github.com/B0yko/bip/releases/tag/v1.0.2).
- 2,090 tests: 1,872 Python, 109 BipNative and 109 BipOverlay Swift tests.
- Live check on the demo MacBook Pro: 29/30 scripted scenarios passed ([report](../../benchmarks/live-qa/visual_qa/scenario_report.md)).
- Reach: 35 apps by name, 30 web services, 28 System Settings panes, plus any installed app.

## Team

- **Andrii Boiko** - model training on Distil Labs, daemon, native app, eval harness.
- **Batu** - product, pitch, QA and integration.
- **Ansor Juraev**, **Alan Yuldashev**, **Youssef** - contributors (see `git shortlog`).

Roles are a draft: confirm the final roster and roles before submitting (see [`CHECKLIST.md`](CHECKLIST.md)).

## What's next

- **Windows and Linux port, in progress:** the daemon, tool schema and firewall are Python and carry over; the port swaps the macOS Accessibility layer for UI Automation (Windows) and AT-SPI (Linux), and MLX for a cross-platform runtime for the same distilled model.
- Reliable messaging flows (sending files and texts in chat apps), the known weak spot today.
- Multilingual voice: the training data already has German; next is a German demo and more languages.
- Keep distilling: each Distil Labs iteration cost cents to dollars, so we retrain from real usage failures.
