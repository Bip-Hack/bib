<p align="center">
  <img src="docs/assets/bip-cat-eyes.gif" width="240" alt="Bip's cat eyes cycling through idle, listening, thinking, acting, speaking, and blocked, when the fur turns red and bristles">
</p>

<h1 align="center">Bip</h1>

<p align="center"><b>Computer use today is slow, and it isn't private. Bip fixes both.</b><br>
Cloud agents send your screen to a server and take 2 to 6 seconds per action.<br>
Bip runs on your Mac with Wi-Fi off and acts in 259 ms.</p>

<p align="center"><b>A 2B model distilled on Distil Labs for $7.10 that beats its teacher, Gemini 4 Neon<br>
(85.9% vs 83.9% on held-out tests), and runs 23x faster.</b></p>

<p align="center">
  <img src="https://img.shields.io/badge/track-Distil%20Labs%3A%20Going%20Offline-6f42c1" alt="Track: Distil Labs, Going Offline">
  <img src="https://img.shields.io/badge/vs%20base%20model-6.3x%20more%20commands%20right-2ea44f" alt="6.3x more commands right than the base model">
  <img src="https://img.shields.io/badge/vs%20its%20cloud%20teacher-beats%20it%2C%2023x%20faster-2ea44f" alt="Beats its cloud teacher, 23x faster">
  <img src="https://img.shields.io/badge/training%20cost-%247.10-blue" alt="Training cost: $7.10">
  <img src="https://img.shields.io/badge/runs-offline%20on%20Apple%20Silicon-black?logo=apple" alt="Runs offline on Apple Silicon">
  <img src="https://img.shields.io/badge/tests-2090-blue" alt="2090 tests">
</p>

Bip is a voice agent for the Mac. Hold ⌥B, speak, let go, and Bip acts on your apps through macOS
Accessibility. The model that picks the actions is Qwen3.5-2B, distilled with Distil Labs and run on the laptop with
MLX. Your voice and your screen never leave the machine.

## The 30-second version

Track: **Distil Labs: Going Offline**. Every number links to the file it comes from.

| Claim | Number | Evidence |
|---|---|---|
| Task | Spoken sentence + live screen (Accessibility tree) → exact tool calls, 21 typed tools | [`docs/TOOL_SCHEMA.md`](docs/TOOL_SCHEMA.md) |
| Gain over the base model (held-out) | 13.6% → **85.6%** exact (**6.3x**); unsafe requests blocked 0% → **100%**; PII leaks 22.7% → **0%** | [`out/eval/scoreboard.json`](out/eval/scoreboard.json) |
| Against frontier cloud models | **85.9%** vs GPT-6 Astra 76.0% and Claude Opus 5.5 76.6% on all 192 held-out rows | [`out/eval/`](out/eval/) |
| Against its own teacher, Gemini 4 Neon xhigh | **Beats it**: **85.9%** vs 83.9% on all 192 held-out rows; on multi-step flows **86.7%** (2B) and **88.3%** (4B) vs 78.3%; blocks **100%** of unsafe requests vs 92.3%; **23x faster**; **$0** vs $27.15 per 1k commands | [`out/eval/`](out/eval/) |
| Multi-step flows (60 held-out) | **86.7%** (2B) and **88.3%** (4B) vs Neon 78.3%, Astra 61.7%, Opus 60.0% | `out/eval/score_agentic60_*.json` |
| Training cost on Distil Labs | **$7.10** for 27 jobs and 10 student models over 5 iterations | [`distil/provenance/distil_spend.md`](distil/provenance/distil_spend.md) |
| Speed on the laptop | **259 ms** p50 per command, offline, MLX on Apple Silicon | [`out/eval/scoreboard.json`](out/eval/scoreboard.json) |
| Reach | **35** apps by name, **30** web services, **28** System Settings panes, any installed app | [What Bip controls](#what-bip-controls) |
| Safety demo | Catches a prompt injection hidden in an email, turns red, runs nothing from it | [`core/email_showcase.py`](core/email_showcase.py) |
| Engineering | Real `Bip.app` with installer, 2,090 tests, 0 findings on the Aikido SAST scan | [`docs/INSTALL.md`](docs/INSTALL.md), [audit](benchmarks/live-qa/aikido_audit.md) |

## Results at a glance

**A 2B model that runs on your Mac with Wi-Fi off beats GPT-6 Astra, Claude Opus 5.5, and the Gemini model that
taught it.** Every model gets the same 192 held-out tests.

| | Model | Runs | Tasks done exactly right<br><sub>all 192 tests</sub> | Multi-step tasks<br><sub>60 of the 192</sub> | Unsafe requests let through | Response time<br><sub>median</sub> | Cost per 1,000 commands |
|:---:|---|---|---:|---:|---|---:|---:|
| 🐱 | **Bip** (2B, shipped) | 💻 **On your Mac, offline** | **85.9%** | **86.7%** | **None** | **0.26 s**¹ | **$0** |
| 🐱 | **Bip** (4B) | 💻 **On your Mac, offline** | **87.0%** | **88.3%** | **None** | **0.52 s**¹ | **$0** |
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
trip. Sources: [`out/eval/scoreboard.json`](out/eval/scoreboard.json), `out/eval/score_agentic60_*.json`. Every model
and iteration: [Results](#results).</sub>

## How partners powered Bip

| Partner | What it did for Bip | What it got us | Evidence |
|---|---|---|---|
| **Distil Labs** | Trained every action model: 27 jobs, 10 students (Qwen3-1.7B to Qwen3.5-4B), 5 iterations during the hackathon | 13.6% → 85.6% exact, a 2B model that beats its teacher, for **$7.10** of the $200 credits | [`distil/provenance/`](distil/provenance/), [data card](distil/README.md) |
| **Google Gemini 4 Neon** | The teacher: wrote the 4,569-row Iter 5 training set with xhigh thinking; also the cloud ceiling we score against | A strong teacher: the student now beats it on the held-out sets (85.9% vs 83.9%) at 23x the speed | [data card](distil/README.md) |
| **Gradium** | Bip's voice: a custom voice, 233 pre-recorded clips for offline speech, streaming when online | Bip talks with Wi-Fi off, in its own voice | [`assets/voice_pack/`](assets/voice_pack/), [`core/voice.py`](core/voice.py) |
| **ClickHouse chDB** | Embedded database inside the daemon: offline search cache, telemetry, eval dashboard | Online answers replay offline; no server to run | [`core/online.py`](core/online.py), [`core/telemetry.py`](core/telemetry.py) |
| **Tavily** | Grounded web search and page extraction when online, cached in chDB | Answers with sources, still available after Wi-Fi drops | [`core/online.py`](core/online.py) |
| **Aikido Security** | SAST scans of the whole repo, findings fixed in `e942361` and `85fed57..e88aad8` | 0 Critical / 0 High / 0 Medium / 0 Low at `88c1645` | [audit](benchmarks/live-qa/aikido_audit.md) |

## What Bip controls

**56 Mac apps shown here, and any other installed app.** Bip opens them and works inside them through Accessibility.

<p align="center">
  <img src="docs/assets/apps/finder.png" width="40" alt="Finder" title="Finder">
  <img src="docs/assets/apps/safari.png" width="40" alt="Safari" title="Safari">
  <img src="docs/assets/apps/google-chrome.png" width="40" alt="Google Chrome" title="Google Chrome">
  <img src="docs/assets/apps/slack.png" width="40" alt="Slack" title="Slack">
  <img src="docs/assets/apps/mail.png" width="40" alt="Mail" title="Mail">
  <img src="docs/assets/apps/messages.png" width="40" alt="Messages" title="Messages">
  <img src="docs/assets/apps/notes.png" width="40" alt="Notes" title="Notes">
  <img src="docs/assets/apps/calendar.png" width="40" alt="Calendar" title="Calendar">
  <img src="docs/assets/apps/reminders.png" width="40" alt="Reminders" title="Reminders">
  <img src="docs/assets/apps/photos.png" width="40" alt="Photos" title="Photos">
  <img src="docs/assets/apps/photo-booth.png" width="40" alt="Photo Booth" title="Photo Booth">
  <img src="docs/assets/apps/preview.png" width="40" alt="Preview" title="Preview">
  <img src="docs/assets/apps/music.png" width="40" alt="Music" title="Music">
  <img src="docs/assets/apps/spotify.png" width="40" alt="Spotify" title="Spotify">
  <img src="docs/assets/apps/system-settings.png" width="40" alt="System Settings" title="System Settings">
  <img src="docs/assets/apps/telegram.png" width="40" alt="Telegram" title="Telegram">
  <img src="docs/assets/apps/whatsapp.png" width="40" alt="Whatsapp" title="Whatsapp">
  <img src="docs/assets/apps/chatgpt.png" width="40" alt="ChatGPT" title="ChatGPT">
  <img src="docs/assets/apps/claude.png" width="40" alt="Claude" title="Claude">
  <img src="docs/assets/apps/cursor.png" width="40" alt="Cursor" title="Cursor">
  <img src="docs/assets/apps/visual-studio-code.png" width="40" alt="Visual Studio Code" title="Visual Studio Code">
  <img src="docs/assets/apps/xcode.png" width="40" alt="Xcode" title="Xcode">
  <img src="docs/assets/apps/terminal.png" width="40" alt="Terminal" title="Terminal">
  <img src="docs/assets/apps/keynote.png" width="40" alt="Keynote" title="Keynote">
  <img src="docs/assets/apps/numbers.png" width="40" alt="Numbers" title="Numbers">
  <img src="docs/assets/apps/pages.png" width="40" alt="Pages" title="Pages">
  <img src="docs/assets/apps/microsoft-word.png" width="40" alt="Microsoft Word" title="Microsoft Word">
  <img src="docs/assets/apps/microsoft-excel.png" width="40" alt="Microsoft Excel" title="Microsoft Excel">
  <img src="docs/assets/apps/maps.png" width="40" alt="Maps" title="Maps">
  <img src="docs/assets/apps/facetime.png" width="40" alt="FaceTime" title="FaceTime">
  <img src="docs/assets/apps/contacts.png" width="40" alt="Contacts" title="Contacts">
  <img src="docs/assets/apps/app-store.png" width="40" alt="App Store" title="App Store">
  <img src="docs/assets/apps/textedit.png" width="40" alt="TextEdit" title="TextEdit">
  <img src="docs/assets/apps/quicktime-player.png" width="40" alt="QuickTime Player" title="QuickTime Player">
  <img src="docs/assets/apps/podcasts.png" width="40" alt="Podcasts" title="Podcasts">
  <img src="docs/assets/apps/tv.png" width="40" alt="TV" title="TV">
  <img src="docs/assets/apps/news.png" width="40" alt="News" title="News">
  <img src="docs/assets/apps/weather.png" width="40" alt="Weather" title="Weather">
  <img src="docs/assets/apps/clock.png" width="40" alt="Clock" title="Clock">
  <img src="docs/assets/apps/calculator.png" width="40" alt="Calculator" title="Calculator">
  <img src="docs/assets/apps/freeform.png" width="40" alt="Freeform" title="Freeform">
  <img src="docs/assets/apps/shortcuts.png" width="40" alt="Shortcuts" title="Shortcuts">
  <img src="docs/assets/apps/stocks.png" width="40" alt="Stocks" title="Stocks">
  <img src="docs/assets/apps/home.png" width="40" alt="Home" title="Home">
  <img src="docs/assets/apps/voice-memos.png" width="40" alt="Voice Memos" title="Voice Memos">
  <img src="docs/assets/apps/garageband.png" width="40" alt="GarageBand" title="GarageBand">
  <img src="docs/assets/apps/steam.png" width="40" alt="Steam" title="Steam">
  <img src="docs/assets/apps/ticktick.png" width="40" alt="TickTick" title="TickTick">
  <img src="docs/assets/apps/stickies.png" width="40" alt="Stickies" title="Stickies">
  <img src="docs/assets/apps/journal.png" width="40" alt="Journal" title="Journal">
  <img src="docs/assets/apps/dictionary.png" width="40" alt="Dictionary" title="Dictionary">
  <img src="docs/assets/apps/font-book.png" width="40" alt="Font Book" title="Font Book">
  <img src="docs/assets/apps/image-capture.png" width="40" alt="Image Capture" title="Image Capture">
  <img src="docs/assets/apps/activity-monitor.png" width="40" alt="Activity Monitor" title="Activity Monitor">
  <img src="docs/assets/apps/disk-utility.png" width="40" alt="Disk Utility" title="Disk Utility">
  <img src="docs/assets/apps/screenshot.png" width="40" alt="Screenshot" title="Screenshot">
</p>

**Web services, opened in your own browser profile.**

<p align="center">
  <img src="docs/assets/web/gmail.svg" width="40" alt="Gmail" title="Gmail">
  <img src="docs/assets/web/google.svg" width="40" alt="Google" title="Google">
  <img src="docs/assets/web/googlecalendar.svg" width="40" alt="Google Calendar" title="Google Calendar">
  <img src="docs/assets/web/googledocs.svg" width="40" alt="Google Docs" title="Google Docs">
  <img src="docs/assets/web/googledrive.svg" width="40" alt="Google Drive" title="Google Drive">
  <img src="docs/assets/web/googlemaps.svg" width="40" alt="Google Maps" title="Google Maps">
  <img src="docs/assets/web/youtube.svg" width="40" alt="YouTube" title="YouTube">
  <img src="docs/assets/web/github.svg" width="40" alt="GitHub" title="GitHub">
  <img src="docs/assets/web/notion.svg" width="40" alt="Notion" title="Notion">
  <img src="docs/assets/web/figma.svg" width="40" alt="Figma" title="Figma">
  <img src="docs/assets/web/linear.svg" width="40" alt="Linear" title="Linear">
  <img src="docs/assets/web/discord.svg" width="40" alt="Discord" title="Discord">
  <img src="docs/assets/web/zoom.svg" width="40" alt="Zoom" title="Zoom">
  <img src="docs/assets/web/trello.svg" width="40" alt="Trello" title="Trello">
  <img src="docs/assets/web/miro.svg" width="40" alt="Miro" title="Miro">
  <img src="docs/assets/web/perplexity.svg" width="40" alt="Perplexity" title="Perplexity">
  <img src="docs/assets/web/reddit.svg" width="40" alt="Reddit" title="Reddit">
  <img src="docs/assets/web/x.svg" width="40" alt="X" title="X">
  <img src="docs/assets/web/instagram.svg" width="40" alt="Instagram" title="Instagram">
  <img src="docs/assets/web/facebook.svg" width="40" alt="Facebook" title="Facebook">
  <img src="docs/assets/web/netflix.svg" width="40" alt="Netflix" title="Netflix">
</p>

The counts below come from the code, not estimates.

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
