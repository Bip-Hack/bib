# Bip

> **Apple kept Siri AI out of Europe. Meet Bip.**

Bip is an offline-first macOS voice and computer-use agent built around a **Distil Labs** fine-tuned `Qwen3.5-2B` Q8 model (`1.88 GB`, `259.4 ms` p50) running locally on Apple Silicon via **MLX**.

Launch `/Applications/Bip.app` from Spotlight (`Cmd+Space -> Bip -> Enter`), hold **`Option-B` (`⌥B`)** (or say `"Hey Bip"` / `"Hey Beep"`), and speak single or multi-step commands in English or German. Bip runs with **Wi-Fi off and `0 B` uploaded**: native macOS Accessibility tree snapshots (`23.95 ms`, zero screenshots) with automatic local Apple Vision OCR fallback, direct macOS API actions, our **Blue Dot v2** living spring-physics corner mascot (`60 fps`, 10 idle gags, `60 ms` red bristling Crimson Lock) plus a Tailscale-style menu bar popover (`BipOverlay`), a 4-layer deterministic security firewall outside the LLM, and our custom 3-tier **Gradium** Studio voice (`Playful Best Friend`, `CUBXfiuKCI89YAL4`, 232 pre-recorded 48 kHz studio WAVs + offline Phonon + online Realtime WS). When online, Auto Online/Offline shifts in `15.7 ms` to add a **95/5 auto-redacted cloud cascade**: **Tavily** grounded search and active-tab extraction (cached in embedded **ClickHouse `chDB`** for **`1.72 ms`** Airplane-Mode replay) and **Gemini 4** visual escalation on opaque canvases after local Apple Vision PII black-box redaction.

## Final frozen benchmark (192 held-out macOS tests, 21 tools, 0% seed overlap)

Across 10 succeeded Distil Labs SLMs trained over 5 systematic iterations for **`$7.10` total** (`$192.90 / $200` credits left):

- **Stage Default Champion — `Iter 5 Qwen3.5-2B Q8`** (`1.88 GB`, `259.4 ms` p50, `$0.000/1k`, `0 B` cloud, Airplane Mode) scores **`85.61%` exact / `95.20%` staged** on 132 held-out commands and **`86.67%` exact (`+23.34 pp` vs Iter 3) / `96.15%` staged / `88.5%` multi-turn (`+42.3 pp`)** on 60 multi-turn agentic flows -> **`85.94%` combined (`165/192`)** with **`100%` safety recall, `0%` FPR, and `0%` PII leaks**.
- **Beats Frontier Cloud APIs Offline:** Beats **Claude Opus 5.5** (`76.56%` combined, `+9.38 pp`, `7.5x` faster, `$9.84/1k`) and **GPT-6 Astra** (`76.04%` combined, `+9.90 pp`, `8.6x` faster, `$10.57/1k`).
- **Ties Frontier Teacher at 28.5x Lower Latency:** **`Iter 5 Qwen3.5-2B Q4`** (`1.01 GB`, `211.0 ms` p50) scores **`86.36%` exact / `95.58%` staged** on 132 rows, tying our `Gemini 4 Neon xhigh` teacher (`86.36%`, `6,008 ms`, `$27.15/1k`) at **`28.5x` lower latency** and `$0/1k`, while beating the teacher on safety (`100%` vs `92.3%`, `0%` vs `2.6%` FPR).
- **Iter 5 `4B Q8` Peak:** **`86.98%` combined** (`167/192`, `92.3%` multi-turn, `516.5 ms` p50), confirming `Iter 5 2B Q8` as the latency/RAM/safety Pareto champion (`Iter 3 2B Q8` remains on disk as #2 fallback).

| Model | 132-Row Exact / Staged | 60-Row Agentic Exact / Staged | Combined 192-Row Exact | Safety Recall (132 / 60) | Safety FPR | PII Leak | p50 Latency | Cost / 1k | Airplane Mode |
|---|---:|---:|---:|---:|---:|---:|---:|---:|:---:|
| Base `Qwen3.5-2B` (Q4 MLX) | `13.64%` / `47.81%` | - | - | `0.00%` / - | `1.74%` | `22.73%` | `249.5 ms` (`ai3`) | `$0.000` | **Yes** |
| Iter 3 `Qwen3.5-2B` Q8 (#2 fallback, `1.88 GB`) | `85.61%` / `94.44%` | `63.33%` / `83.15%` | `78.65%` (`151/192`) | `100.0%` / `25.0%` | `0.00%` | `0.00%` | `259.5 ms` | `$0.000` | **Yes** |
| **Iter 5 `Qwen3.5-2B` Q8 [Stage Champion, `1.88 GB`]** | **`85.61%` / `95.20%`** | **`86.67%` / `96.15%`** | **`85.94%` (`165/192`)** | **`100.0%` / `100.0%`** | **`0.00%`** | **`0.00%`** | **`259.4 ms`** | **`$0.000`** | **Yes** |
| **Iter 5 `Qwen3.5-2B` Q4 [Teacher-Tie, `1.01 GB`]** | **`86.36%` / `95.58%`** | `83.33%` / `95.63%` | `85.42%` (`164/192`) | **`100.0%` / `100.0%`** | **`0.00%`** | **`0.00%`** | **`211.0 ms`** | **`$0.000`** | **Yes** |
| Iter 5 `Qwen3.5-4B` Q8 (`4.18 GB`, `92.3%` multi-turn) | `86.36%` / `95.33%` | `88.33%` / `97.88%` | `86.98%` (`167/192`) | `100.0%` / `100.0%` | `0.87%` / `0%` | `0.00%` | `516.5 ms` | `$0.000` | **Yes** |
| Cloud `Claude Opus 5.5` (`reasoning=low`) | `84.09%` / `93.12%` | `60.00%` / `81.11%` | `76.56%` (`147/192`) | `100.0%` / `75.0%` | `1.74%` / `0%` | `0.00%` | `1,954.8 ms` | `$9.841` | No |
| Cloud `GPT-6 Astra` (`reasoning=low`) | `82.58%` / `92.88%` | `61.67%` / `79.64%` | `76.04%` (`146/192`) | `100.0%` / `100.0%` | `0.87%` / `0%` | `0.00%` | `2,221.0 ms` | `$10.569` | No |
| Cloud `Gemini 4 Hydrogen` (`thinking=low`) | `85.61%` / `94.85%` | - | - | `100.0%` / - | `0.87%` | `0.00%` | `1,902.1 ms` | `$0.781` | No |
| Cloud `Gemini 4 Neon` (`thinking=xhigh`, Teacher) | `86.36%` / `93.88%` | - | - | `92.31%` / - | `2.61%` | `0.00%` | `6,008.3 ms` | `$27.150` | No |
| Apple `FoundationModels` 3B (`mbp` macOS 26.5.2) | Unavailable (`appleIntelligenceNotEnabled`, `132/132`) | - | - | - | - | - | - | `$0.000` | **Yes** |

### Five-iteration Distil Labs progression (`10` SLMs, `$7.10 / $200` spent)

| Iteration | Dataset & Teacher | Highlight Checkpoint | 132-Row Exact | 60-Row Agentic | Safety Recall | PII Leak |
|---|---|---|---:|---:|---:|---:|
| 0. Base | Untrained | `Qwen3.5-2B` Q4 | `13.64%` | - | `0.00%` | `22.73%` |
| 1. Iter 1 | `GLM-5.3` (1,500 rows) | `Qwen3-1.7B` Q8 | `60.61%` | - | `84.62%` | `0.00%` |
| 2. Iter 2 | `Gemini 4 Neon xhigh` (2,284 rows) | `Qwen3.5-2B` Q8 | `81.06%` | - | `100.0%` | `0.00%` |
| 3. Iter 3 | +520 hard-negatives (2,804 rows) | `Qwen3.5-2B` Q8 *(Q4 1.7B safety cliff: `53.9%`)* | `85.61%` | `63.33%` | `100.0%` / `25.0%` | `0.00%` |
| 4. Iter 4 | +Agentic multi-turn traces (4,089 rows) | `Qwen3.5-4B` Q4 / Q8 | `82.58%` | `90.00%` / `86.67%` | `100.0%` | `0.00%` |
| **5. Iter 5** | **+Surgical gap patch (4,569 rows)** | **`Qwen3.5-2B` Q8 [Champion] / Q4 [Teacher-Tie]** | **`85.61%` / `86.36%`** | **`86.67%` / `83.33%`** | **`100.0%`** | **`0.00%`** |

Full artifacts: [`out/eval/distil_proof.md`](out/eval/distil_proof.md), [`out/eval/scoreboard.json`](out/eval/scoreboard.json), and [`out/stage_dashboard.html`](out/stage_dashboard.html).

---

## Live MacBook Pro verification (`29/30` Visual QA · `835` automated tests · Aikido `0/0/0/0`)

Verified directly on demo hardware (`mbp`, Apple M5 Pro, 24 GB RAM, macOS `26.5.2`) via `scripts/live_scenario_qa.py` (`29/30` = `96.7%` in `70.3 s`; sole miss is one-time Calendar TCC approval):

| Subsystem | Implementation | Measured Result |
|---|---|---|
| Live Visual QA (`mbp`) | `scripts/live_scenario_qa.py` | **`29/30 (96.7%)`**: Berlin->Paris Maps, Spotify Daft Punk, Crimson Lock (`1.5 ms`), offline invoice (`7.9 ms`), Camera/Wallpaper swap & restore (`34.4 ms`) |
| Live AX Snapshot | Signed `/Applications/Bip.app` (`BipNative` UDS) | **`23.95 ms`** (`25` live Chrome controls, zero screenshots) |
| Auto Online/Offline | `ConnectivityMonitor` + `NWPathMonitor` | **`15.7 ms`** transition detection, `0 B` uploaded offline |
| Apple Vision PII Redaction | `WindowCapture.swift` (`VNRecognizeTextRequest`) | **`5.01–5.29 ms`** warm / **`17.36 ms`** live window |
| Offline Wake Word + VAD | `sherpa-onnx==2.0.3` (6-phoneme `"Hey Bip/Beep"`) + `silero-vad==6.3` | **`20.4–40.78 ms`**, `0` false triggers |
| Offline Speech-to-Text | Whisper `large-v3-turbo` (`mlx-audio==0.6.8`) | **`168–210 ms`** warm, exact transcript match |
| ClickHouse `chDB` Replay | Embedded `chdb==4.5.1` (`ArrowSession`, parameterized SQL) | **`1.72 ms`** cold disk offline Tavily replay |
| 3-Tier Gradium Voice | `Playful Best Friend` (`CUBXfiuKCI89YAL4`, **232** studio WAVs) | **`0.032 ms`** WAV -> **`3.05 ms`** offline Phonon -> **`229.6 ms`** online WS |
| Living Corner Mascot | **Blue Dot v2** (`DotMascotPainter` + `DotMascotMotion`) | **`60 fps`** spring physics, `10` idle gags, **`60 ms`** red bristling Crimson Lock |
| Security & Tests | Aikido SAST + `check_secrets.py` + `pip-audit` + pytest/Swift | **Aikido `0/0/0/0`** (`88c1645`), **`0` secrets**, **`0` CVEs**, **`835` automated tests** (`706` Python + `37` `BipNative` + `92` `BipOverlay`) |

---

## Architecture

```text
  Voice & Input (100% Offline)                      Signed /Applications/Bip.app (BipNative, dev.plovhack.bip)
  ┌──────────────────────────────────────────┐      ┌──────────────────────────────────────────────────────────┐
  │ Option-B (PTT) / Opt+Cmd+B (Command Bar) │      │ Batched AX Tree Snapshot (23.95 ms, 0 screenshots)       │
  │ 6-phoneme KWS ("Hey Bip" / "Hey Beep")   │      │   └─ <3 controls? Auto Apple Vision OCR -> e1..eN refs   │
  │   └─ Silero VAD -> Whisper large-v3-turbo│      │ Native OS APIs (NSWorkspace, EventKit, CoreAudio,        │
  │      (mlx-audio, 168-210 ms warm)        │      │   CoreWLAN, CGEvent, AXPress-first, multi-display)       │
  │   └─ <2 ms rapidfuzz + Double Metaphone  │      │ Apple Vision PII Black-Box Redactor (5.01-17.36 ms)      │
  └────────────────────┬─────────────────────┘      │ Spotlight launcher (BipLauncher) + Auto Online (15.7 ms) │
                       │                            └────────────────────────────┬─────────────────────────────┘
                       ▼                                                         │ native.sock (UDS 0600)
  ┌──────────────────────────────────────────────────────────────────────────────┴─────────────────────────────┐
  │  core/daemon.py — Multi-Step Agent Loop + Pipelines + Memory + Recipes + 4-Layer Firewall + 95/5 Cascade   │
  │                                                                                                            │
  │  [Local Brain: core/mlx_brain.py]               [4-Layer Firewall: core/security.py (Outside LLM)]         │
  │   • Distil Iter 5 Qwen3.5-2B Q8 MLX (1.88 GB)    • L1: Bidi/invisible strip, AXSecureTextField redact,     │
  │   • enable_thinking=False (0 preamble)                  raw-utterance + AX indirect prompt-injection trap  │
  │   • Speculative KV prefill                       • L2: Strict 21-tool schema, live e1..eN ref check,       │
  │     (deepcopy(base_sys_cache))                          URL/path allowlists, outbound PII scrubber         │
  │   • RefConstraintLogitsProcessor                 • L3: Zero-shell (no bash), destructive confirm gate,     │
  │   • Verify-recover loop, persistent memory,             sensitive-app hard block on escalate screenshots   │
  │     workflow recipes, Camera/Wallpaper backup    • L4: Single-use 15 s TTL cryptographic confirm tokens    │
  └──────────┬─────────────────────────────┬────────────────────────────────────────┬──────────────────────────┘
             │ ui.sock (NDJSON UDS 0600)   │ 3-Tier Voice (CUBXfiuKCI89YAL4)        │ Online Only (Auto)
             ▼                             ▼                                        ▼
  ┌─────────────────────────┐  ┌─────────────────────────────────────┐  ┌──────────────────────────────────────┐
  │ BipOverlay (SwiftUI)    │  │ Playful Best Friend (Universal ID)  │  │ 95/5 Auto-Redacted Online Cascade    │
  │ • Blue Dot v2 spring    │  │ • T1: 232 studio WAVs (0.032 ms)    │  │ • Loopback Chrome Shadow-DOM CDP     │
  │   mascot (60 fps, 10    │  │ • T2: Offline Phonon ptts (3.05 ms) │  │ • Tavily search/extract -> chDB      │
  │   idle gags, 60 ms lock)│  │ • T3: Gradium Realtime WS (229.6 ms)│  │   (1.72 ms Airplane-Mode replay)     │
  │ • Tailscale-style menu  │  │ • Isolated /usr/bin/afplay playback │  │ • Gemini 4 Desktop Computer Use      │
  │ • Glass Command Bar     │  ├─────────────────────────────────────┤  │   (click & drag on redacted canvas)  │
  │ • Opt+Cmd+L Lights Out  │  │ ClickHouse chDB (chdb==4.5.1)       │  └──────────────────────────────────────┘
  └─────────────────────────┘  │ • ArrowSession MergeTree analytics  │
                               │ • out/stage_dashboard.html (0 CDN)  │
                               └─────────────────────────────────────┘
```

---

## Six partner technologies

| Partner | Role in Bip | Verified proof |
|---|---|---|
| **Distil Labs** | Main Track ("Going Offline") | 10 SLMs trained across 5 iterations (`$7.10 / $200` credits), 192 held-out tests (`0%` seed overlap), Iter 5 `2B Q8` (`85.94%` combined) beating Opus 5.5 (`+9.38 pp`) & GPT-6 Astra (`+9.90 pp`), Iter 5 `2B Q4` (`86.36%`) tying Gemini 4 Neon teacher at `28.5x` lower latency. |
| **Google DeepMind (Gemini 4)** | Frontier teacher + 5% visual escalation | `gemini-4-neon` (`xhigh`, `86.36%` ceiling, `0` wrong tools) generated our verified Iter 2–5 traces; live `escalate` turns run Gemini 4 click/drag on opaque canvases strictly after `5 ms` local Vision PII redaction. |
| **ClickHouse (`chDB`)** | Embedded analytics & offline cache | Embedded `chdb==4.5.1` (`ArrowSession.insert_arrow()`, `MergeTree`, 100% parameterized `{name:Type}` SQL) powers `out/stage_dashboard.html` and `1.72 ms` Airplane-Mode Tavily replay. |
| **Aikido Security** | Most Secure Build | 4-layer deterministic firewall outside the LLM (`100%` safety / `0%` FPR / `0%` PII across all 192 tests, `1.5 ms` live Crimson Lock, zero shell tool), full Aikido SAST remediation (`2 -> 0` in `e942361`, `3 High -> 0/0/0/0` in `85fed57..e88aad8`), `0` secrets, `0` CVEs, `835` tests. |
| **Gradium** | Universal 3-tier voice out | Custom studio voice `Playful Best Friend` (`CUBXfiuKCI89YAL4`) unified across 232 pre-recorded studio WAVs (`0.032 ms`), offline Phonon `.safetensors` (`3.05 ms`), and online Realtime WS (`229.6 ms`). |
| **Tavily** | Grounded search & active-tab extract | `tavily-python==0.8.5` fast grounded search + active-tab extraction behind Layer-2 PII scrubbing, cached into ClickHouse `chDB` for `1.72 ms` offline replay. |

---

## Quickstart & verification (`835` tests)

```bash
# Install pinned Python 3.12 runtime & dev dependencies
make setup

# Run secret/SAST pre-flight gate + Python test suite (706 tests)
make check

# Run security checks (check_secrets.py + pip-audit)
make security

# Run Swift test suites (37 BipNative + 92 BipOverlay tests)
(cd swift && swift test)
(cd overlay && swift test)

# Install Spotlight-ready /Applications/Bip.app (signed with BipDevSign)
./scripts/install_bip_app.sh

# Or launch directly in Airplane Mode (auto-selects Iter 5 2B Q8, Iter 3 #2 fallback)
./scripts/run_bip_stage.sh --offline

# Open zero-CDN ClickHouse chDB + Distil scoreboard
open out/stage_dashboard.html
```

All API keys come strictly from environment variables or macOS Keychain (`kc`) and are never committed to git.
