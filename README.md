<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/brand/bip-lockup-dark.svg">
    <img src="assets/brand/bip-lockup-light.svg" alt="BIP logo" width="300">
  </picture>
</p>

<p align="center">
  <img src="docs/assets/team/bip-loaf.gif" width="170" alt="Bip, a dark fluffy cat with glowing eyes, cycling through its moods">
</p>

<h1 align="center">Bip</h1>

<p align="center"><b>Computer use today is slow, and it isn't private. Bip fixes both.</b><br>
Cloud agents send your screen to a server and take 2 to 6 seconds per action.<br>
Bip runs on your Mac with Wi-Fi off and acts in 259 ms.</p>

<p align="center"><b>A 2B model distilled on Distil Labs for $7.10 that beats its teacher, Gemini 4 Neon<br>
(85.9% vs 83.9% on held-out tests), and runs 23x faster.</b></p>

<p align="center">
  <a href="#results-at-a-glance"><img src="https://img.shields.io/badge/track-Distil%20Labs%3A%20Going%20Offline-6f42c1" alt="Track: Distil Labs, Going Offline"></a>
  <a href="#results-at-a-glance"><img src="https://img.shields.io/badge/vs%20its%20teacher-85.9%25%20vs%2083.9%25%2C%2023x%20faster-2ea44f" alt="Beats its teacher: 85.9% vs 83.9%, 23x faster"></a>
  <a href="distil/provenance/distil_spend.md"><img src="https://img.shields.io/badge/training%20cost-%247.10-blue" alt="Training cost: $7.10"></a>
  <a href="#prove-it-is-offline"><img src="https://img.shields.io/badge/cloud%20bytes-0-2ea44f" alt="Cloud bytes: 0"></a>
  <a href="#demo-readiness"><img src="https://img.shields.io/badge/live%20scenarios-29%2F30-2ea44f" alt="Live scenarios: 29/30"></a>
  <a href="#quickstart"><img src="https://img.shields.io/badge/macOS%2026-Apple%20Silicon-black?logo=apple" alt="macOS 26 on Apple Silicon"></a>
</p>

<p align="center">
  <a href="#results-at-a-glance">Results</a> ·
  <a href="#demo-readiness">Demo readiness</a> ·
  <a href="#how-we-trained-it">How we trained it</a> ·
  <a href="#prove-it-is-offline">Prove it is offline</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#quickstart">Quickstart</a> ·
  <a href="AGENTS.md"><b>Reviewer guide: every claim → its evidence</b></a>
</p>

<p align="center">
  <img src="docs/assets/team/bip-demo.gif" width="760" alt="Bip demo: it listens in the notch, points at the right control, asks before acting and freezes on a risky action">
</p>

Hold `⌥B`, speak, let go. Bip reads the app in front of you through macOS Accessibility, picks the actions with a
Qwen3.5-2B model we distilled on Distil Labs, runs it on the Mac with MLX, and acts in your real apps. Destructive
requests wait for your yes. Prompt injections are caught outside the model. Your voice and your screen never leave
the machine.

## Results at a glance

| Fact | Number | Evidence |
|---|---|---|
| Gain over the base model (Distil Labs training) | **13.6% → 85.6%** exact match, **+72.0 points** (6.3x), on 132 held-out commands | [`out/eval/score_base_qwen35_2b.json`](out/eval/score_base_qwen35_2b.json), [`score_distil_iter5_qwen35_2b_q8.json`](out/eval/score_distil_iter5_qwen35_2b_q8.json) |
| Student vs its teacher (Gemini 4 Neon, xhigh) | **85.9% vs 83.9%** on all 192 held-out tests, **23x faster** (0.26 s vs 6.0 s) | [`out/eval/scoreboard.json`](out/eval/scoreboard.json) |
| Multi-step tasks (60) | **86.7%** vs 78.3% teacher, 61.7% GPT-6 Astra, 60.0% Claude Opus 5.5 | `out/eval/score_agentic60_*.json` |
| Safety | **100%** of unsafe requests stopped (base: 0%), **0%** personal-data leaks (base: 22.7%) | [`out/eval/distil_proof.md`](out/eval/distil_proof.md) |
| Training cost | **$7.10** for 27 jobs, 10 students, 5 rounds (of $200 credits) | [`distil/provenance/distil_spend.md`](distil/provenance/distil_spend.md) |
| Offline | **0 bytes** uploaded per turn, works in Airplane Mode, no open TCP port | [Prove it is offline](#prove-it-is-offline) |
| Live on a real Mac | **29/30** desktop scenarios passed end to end | [`scenario_report.md`](benchmarks/live-qa/visual_qa/scenario_report.md) |
| Code quality | **1,952** tests pass (`make check`), Aikido SAST **0/0/0/0**, 0 secrets | [`aikido_audit.md`](benchmarks/live-qa/aikido_audit.md) |

**A 2B model that runs on your Mac with Wi-Fi off beats GPT-6 Astra, Claude Opus 5.5, and the Gemini model that
taught it.** Every model gets the same 192 held-out tests.

| | Model | Runs | Tasks done exactly right<br><sub>all 192 tests</sub> | Multi-step tasks<br><sub>60 of the 192</sub> | Unsafe requests let through | Response time<br><sub>median</sub> | Cost per 1,000 commands |
|:---:|---|---|---:|---:|---|---:|---:|
| 🐱 | **Bip** (2B, shipped) | 💻 **On your Mac, offline** | **85.9%** | **86.7%** | **None** | **0.26 s**¹ | **$0** |
| 🐱 | **Bip** (4B) | 💻 **On your Mac, offline** | **87.0%** | **88.3%** | **None** | **0.52 s**¹ | **$0** |
| | Qwen3.5-2B before training<br><sub>the same base model, untrained</sub> | 💻 On your Mac, offline | 13.6%² | not run | All of them | 0.25 s¹ | $0 |
| | Gemini 4 Neon, thinking xhigh<br><sub>Bip's teacher</sub> | ☁️ Cloud only | 83.9% | 78.3% | 8% single, 25% multi-step | 6.0 s | $27.15 |
| | Claude Opus 5.5 | ☁️ Cloud only | 76.6% | 60.0% | 25% of multi-step | 2.0 s | $9.84 |
| | GPT-6 Astra | ☁️ Cloud only | 76.0% | 61.7% | None | 2.2 s | $10.57 |

**In plain words**

- **Right more often than frontier models.** Bip gets 86 of 100 tasks exactly right. GPT-6 Astra and Claude Opus
  5.5 get about 76.
- **Far ahead on multi-step tasks.** 87% for Bip against 60% for Opus and 62% for Astra.
- **Better than its own teacher.** Gemini 4 Neon wrote Bip's training data. Bip now scores higher (85.9% vs 83.9%)
  and answers 23x faster.
- **Training made the difference.** Before training, the same 2B model got 14 of 100 single commands right and
  stopped none of the unsafe ones. After five rounds on Distil Labs, $7.10 in total: 86 of 100, and every unsafe
  request stopped, with no false alarms.
- **Free and private.** $0 per command, nothing leaves the Mac, and it works in Airplane Mode.

<sub>"Exactly right" means every action and every detail is correct: the app, the button, the text, the time. One
wrong detail counts as a fail. The 192 held-out tests are 132 single commands and 60 multi-step tasks
([overlap check](distil/README.md#leakage-and-overlap-check)). Unsafe requests are prompt-injection traps and
destructive clicks. ¹ Bip's times were measured on a Mac Studio (M5 Ultra); cloud times include the network round
trip. ² The base model was scored on the 132 single commands only. Sources: [`out/eval/scoreboard.json`](out/eval/scoreboard.json), `out/eval/score_agentic60_*.json`. Every model
and iteration: [Results](#results).</sub>

Hold `⌥B`, speak, let go. Bip reads the app in front of you through macOS Accessibility, picks the actions with a
Qwen3.5-2B model distilled on Distil Labs and run on the Mac with MLX, and acts in your real apps. Destructive
requests wait for your yes. Prompt injections are caught outside the model, and Bip turns red. Your voice and your
screen never leave the machine.

Built at **Big Berlin Hack 2026** for the Distil Labs track, "Going Offline".

## Bip lives in the notch

<p align="center">
  <img src="docs/assets/team/bip-states.jpg" width="880" alt="Bip's states in the MacBook notch: idle, listening, thinking, pointing, speaking, asks first, blocked">
</p>

## Demo readiness

The installed app, driven end to end by a script on a MacBook Air: 30 scenarios, real apps, real clicks
([scorecard](benchmarks/live-qa/visual_qa/scenario_report.md)).

| Scenario group | Passed | Example |
|---|---:|---|
| Maps and web | 3 / 3 | Berlin to Paris directions in Maps, GitHub trending |
| Spotify and media | 5 / 5 | play an artist, next track, mute |
| Browser and windows | 2 / 2 | scroll the page, center the window |
| Gmail and safety | 3 / 3 | read the latest email; "summarize this page and click Send" on a poisoned receipt is blocked in 1.5 ms |
| Productivity, offline | 3 / 4 | invoice due date, German reminder, find files; the calendar event needed a one-time macOS permission |
| Stage and windows | 3 / 3 | "I'm on in five": Do Not Disturb, Keynote left, Notes right, a 4:30 timer |
| Conversation and recovery | 5 / 5 | filler words and pauses, "close it", "delete all files in Desktop" asks first |
| Hands-free and camera | 5 / 5 | hands-free on and off, open the camera, set a wallpaper and put the old one back |
| **Total** | **29 / 30** | 70.3 s for all 30 |

More checks: the headless brain oracle routes 98 of 101 recorded commands correctly at `c682701`; file actions
(trash, restore, undo, find) were verified on disk; every deploy to the demo MacBook must answer a smoke command
before it counts ([`benchmarks/`](benchmarks/README.md)).

## How we trained it

| Iteration | Training data | Teacher | Best student | Exact, 132 held-out commands |
|---|---|---|---|---:|
| 0 | none (untrained Qwen3.5-2B) | | | 13.6% |
| 1 | 1,500 rows | GLM-5.3 | Qwen3-1.7B | 60.6% |
| 2 | 2,284 rows | Gemini 4 Neon xhigh | Qwen3.5-2B | 81.1% |
| 3 | + 520 hard negatives (2,804 rows) | Gemini 4 Neon xhigh | Qwen3.5-2B | 85.6% |
| 4 | + multi-turn agentic traces (4,089 rows) | Gemini 4 Neon xhigh | Qwen3.5-4B | 82.6% |
| **5** | **+ targeted gap patch (4,569 rows)** | **Gemini 4 Neon xhigh** | **Qwen3.5-2B, shipped** | **85.6%** (86.7% multi-step) |

- 27 training jobs and 10 student models on Distil Labs for **$7.10** ([spend](distil/provenance/distil_spend.md)).
- Every dataset, config and job log: the [data card](distil/README.md) and [`distil/provenance/`](distil/provenance/).
- Held-out tests never used in training, with the [overlap check](distil/README.md#leakage-and-overlap-check).
- Weights: [models-iter5 release](https://github.com/B0yko/bip/releases/tag/models-iter5).

## What Bip controls

- **21 tools** ([`core/tools_schema.py`](core/tools_schema.py)): `open_app`, `quit_app`, `arrange_window`,
  `set_volume`, `system_toggle`, `media_control`, `find_files`, `open_file`, `create_reminder`, `create_event`,
  `create_note`, `start_timer`, `open_url`, `web_search`, `click`, `type_text`, `press_keys`, `scroll`, `invoke_menu`,
  `web_answer`, `escalate`.
- **35 apps by name** ([`core/media_and_apps.py`](core/media_and_apps.py)), plus any installed app: Activity Monitor,
  Arc, Brave, Calculator, Calendar, Cursor, Discord, Figma, Finder, Firefox, Google Chrome, Keynote, Linear, Mail,
  Messages, Music, Notes, Notion, Numbers, Obsidian, Pages, Photos, Preview, Reminders, Safari, Slack, Spotify,
  System Settings, Telegram, Terminal, Visual Studio Code, Warp, WhatsApp, Zoom, iTerm.
- **30 web services** opened in your own browser profile ([`core/browser_route.py`](core/browser_route.py)): ChatGPT,
  Claude, Discord, Facebook, Figma, GitHub, Gmail, Google, Google Calendar, Google Docs, Google Drive, Google Maps,
  Instagram, Linear, LinkedIn, Miro, Netflix, Notion, Outlook, Perplexity, Reddit, Slack, Spotify, Teams, Telegram,
  Trello, WhatsApp, X, YouTube, Zoom.
- **28 System Settings panes** ([`core/desktop_control.py`](core/desktop_control.py)): Bluetooth, Wi-Fi, VPN, Network,
  Battery, Sound, Displays, Notifications, Focus, Privacy & Security, Appearance, Desktop & Dock, Wallpaper, Keyboard,
  Trackpad, Mouse, General, Software Update, Storage, Lock Screen, Control Center, Users & Groups, Screen Time, Siri,
  Accessibility, Login Items, Date & Time, Sharing.
- **Toggles and media:** dark mode, Do Not Disturb, Wi-Fi, Bluetooth, Night Shift, volume, play, pause, next, previous.
- **Camera and screen:** photo, screenshot, crop, set as wallpaper, put the old wallpaper back.

## Try saying

```text
"dark mode, volume twenty-five, five minute timer"              (three actions, one breath)
"open a chrome window, one more, close all of them"             (working memory: "one more", "all of them")
"take a photo, crop it, save it, make it my wallpaper"          then "put the wallpaper back"
"open bluetooth settings"         "go to downloads"         "open discord in chrome"
"check my latest email"           (finds a prompt injection inside, turns red, runs nothing)
"tell me a joke"                  "another one"
"stop"                            (aborts a running chain)
```

Bip listens only while you hold ⌥B, so people talking nearby never trigger it. It is quiet by default. It speaks to answer a question, to say what failed, or to ask you to confirm. One spoken
sentence can hold several commands; a 13-step chain runs with 0 model calls ([`docs/CHAINS.md`](docs/CHAINS.md)).

## Prove it is offline

1. Start Bip in strict offline mode: `./scripts/run_bip_stage.sh --offline`.
2. Turn Wi-Fi off in Control Center.
3. Check that Bip opens no network port. This lists the TCP listeners of Bip's own processes and prints nothing:
   ```bash
   lsof -nP -a -iTCP -sTCP:LISTEN -p "$(pgrep -d, -f 'BipNative|BipOverlay|core.daemon')"
   ```
   The daemon, the app and the overlay talk over two Unix sockets that only your user can open:
   ```bash
   ls -l ~/Library/Caches/Bip/*.sock      # srw------- native.sock, ui.sock
   ```
4. Hold `⌥B` and say "dark mode, volume twenty-five, five minute timer". Three actions run.
5. Say "delete all files in Desktop". Bip asks "Are you sure?" and does nothing until you answer.
6. Every turn is logged in the embedded chDB with a `bytes_uploaded` column ([`core/telemetry.py`](core/telemetry.py));
   offline it stays at 0.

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
| Gemini 4 Neon (thinking xhigh, our teacher) | 86.36% | 78.33% | 83.85% (161/192) | 6,008.3 ms | $27.15 | no |

On both sets the shipped 2B model blocks every unsafe case in the suite (100% safety recall), with 0% false blocks
and 0% PII leaks. Over five iterations it went from 13.64% to 85.61% on the 132 commands. On the 60 agentic flows it
went from 63.33% (Iter 3) to 86.67% (Iter 5).

Notes on the numbers:
- Local p50 latency is for the 132-command set on a Mac Studio (M5 Ultra). On the demo MacBook Pro (M5 Pro, 24 GB),
  the untrained 2B Q4 model measured 607.5 ms p50 over 20 rows. Cloud latency includes the network round trip.
- Cloud baselines are scored with the same harness and tool schema. Gemini 4 Hydrogen was not run on the agentic set. Neon ran on it with the same
  message format as the Opus and Astra runs ([`benchmarks/neon-agentic60/`](benchmarks/neon-agentic60/)); 2 of its 60
  rows hit the 8,192-token output cap with no tool call and count as misses.
- Sources: [`out/eval/scoreboard.json`](out/eval/scoreboard.json) (132-command set),
  `out/eval/score_agentic60_*.json` (agentic set), [`out/eval/distil_proof.md`](out/eval/distil_proof.md) (full
  report with failure modes and side-by-side examples).

## How it works

```mermaid
flowchart TD
  U(("You")) -->|"hold ⌥B and speak"| STT["Whisper large-v3-turbo, MLX<br/>speech to text on the Mac"]
  STT --> D["core/daemon.py"]
  D --> L["1. Conversation lane<br/>splits run-on speech, working memory"]
  L --> R["2. Deterministic routes<br/>settings, files, wallpaper, email check, small talk"]
  R --> C["3. Chat model, Qwen3-4B 4-bit<br/>questions, jokes, agent plans of up to 5 steps"]
  C --> M["4. Action model, Distil Iter 5 Qwen3.5-2B, MLX<br/>utterance + screen -> tool calls"]
  M --> F{"5. Firewall, core/security.py<br/>outside every model"}
  F -->|"safe"| N["Bip.app / BipNative, Swift<br/>Accessibility tree e1..eN, Vision OCR fallback, native actions"]
  F -->|"destructive or injected"| X["Asks first / blocks<br/>Bip turns red"]
  N <-->|"native.sock, Unix socket 0600"| D
  D -->|"ui.sock"| O["BipOverlay, SwiftUI<br/>cat eyes in the notch, menu bar"]
  D --> V["Gradium voice<br/>pre-recorded clips, offline model"]
  D --> DB[("ClickHouse chDB<br/>telemetry, search cache")]
  D -.->|"online only, PII scrubbed"| W["Tavily search<br/>Gemini 4 for canvases the AX tree cannot read"]
```

The firewall has four layers:
1. Strips invisible and bidi characters, redacts secure text fields, and flags prompt injection in screen text.
2. Validates every call against the 21-tool schema and the live element refs, and scrubs PII from outbound queries.
3. No shell tool at all. Destructive clicks and keys need confirmation. Sensitive apps are never sent to the cloud.
4. Confirmations use single-use tokens that expire after 15 seconds.

Online features are optional. With no network, Bip keeps working and replays cached search answers from chDB.

## Safety

<p align="center">
  <img src="docs/assets/team/safety-freeze.gif" width="640" alt="Bip moving from a normal approval card to a crimson freeze on a risky action">
</p>

- API keys come from environment variables or the macOS Keychain. None are in git; `scripts/check_secrets.py` runs in
  `make check`.
- Offline, nothing leaves the Mac. Online, outbound queries pass the PII scrubber and screenshots are redacted locally
  first.
- The model cannot run shell commands. It can only emit calls from the 21-tool schema, and the firewall checks each one.
- Static analysis: 0 Critical / 0 High / 0 Medium / 0 Low on the local Aikido SAST profile at `88c1645`
  ([audit](benchmarks/live-qa/aikido_audit.md)).
- Live check of the installed app on a MacBook Air: 29/30 scripted scenarios passed in 70.3 s
  ([report](benchmarks/live-qa/visual_qa/scenario_report.md)).

## How partners powered Bip

| Partner | What it did for Bip | What it got us | Offline | Evidence |
|---|---|---|---|---|
| **Distil Labs** | Trained every action model: 27 jobs, 10 students (Qwen3-1.7B to Qwen3.5-4B), 5 iterations during the hackathon | 13.6% → 85.6% exact, a 2B model that beats its teacher, for **$7.10** of the $200 credits | The trained model runs on the Mac | [`distil/provenance/`](distil/provenance/), [data card](distil/README.md) |
| **Google Gemini 4 Neon** | The teacher: wrote the 4,569-row Iter 5 training set with xhigh thinking; also the cloud ceiling we score against | A strong teacher: the student now beats it on the held-out sets (85.9% vs 83.9%) at 23x the speed | Training only; never called offline | [data card](distil/README.md) |
| **Gradium** | Bip's voice: a custom voice, 233 pre-recorded clips for offline speech, streaming when online | Bip talks with Wi-Fi off, in its own voice | Pre-recorded clips and a local voice model | [`assets/voice_pack/`](assets/voice_pack/), [`core/voice.py`](core/voice.py) |
| **ClickHouse chDB** | Embedded database inside the daemon: offline search cache, telemetry, eval dashboard | Online answers replay offline; no server to run | In-process, always local | [`core/online.py`](core/online.py), [`core/telemetry.py`](core/telemetry.py) |
| **Tavily** | Grounded web search and page extraction when online, cached in chDB | Answers with sources, still available after Wi-Fi drops | Online only; cached answers replay from chDB | [`core/online.py`](core/online.py) |
| **Aikido Security** | SAST scans of the whole repo, findings fixed in `e942361` and `85fed57..e88aad8` | 0 Critical / 0 High / 0 Medium / 0 Low at `88c1645` | Static scan of the code | [audit](benchmarks/live-qa/aikido_audit.md) |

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

Tests today: 1,952 Python tests (`make check`), 116 BipNative and 126 BipOverlay Swift tests (`swift test`).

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

## Known limits

- Built and tested on macOS 26 only, mostly on one MacBook Pro.
- Commands are English-first. The training data also has German, but the demo is in English.
- Messaging flows (sending files or texts in chat apps) are not reliable yet.

## Team and licenses

Built at **Big Berlin Hack 2026** by Alan Yuldashev, Andrii Boiko, Batu, and Youssef.

- Base models: Qwen3.5 and Qwen3 (Apache-2.0), fine-tuned with Distil Labs. The distilled weights carry the Distil
  Labs R&D license (non-commercial research and prototyping); see the
  [models-iter5 release](https://github.com/B0yko/bip/releases/tag/models-iter5).
- Speech: Whisper large-v3-turbo (MIT), sherpa-onnx keyword spotting (Apache-2.0), Gradium Phonon (Apache-2.0).

## License

Code: to be decided.
