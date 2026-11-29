<div align="center">

<img src="docs/assets/bip-cat-eyes.gif" width="240" alt="Bip's cat eyes cycling through idle, listening, thinking, acting, speaking, and blocked, when the fur turns red and bristles">

# Bip

**Computer use today is slow, and it isn't private. Bip fixes both.**<br>
Cloud agents send your screen to a server and take 2 to 6 seconds per action.<br>
Bip runs on your Mac with Wi-Fi off and acts in 259 ms.

**A 2B model distilled on Distil Labs for $7.10 that beats its teacher, Gemini 4 Neon<br>
(85.9% vs 83.9% on held-out tests), and runs 23x faster.**

[![Track: Distil Labs, Going Offline](https://img.shields.io/badge/track-Distil%20Labs%3A%20Going%20Offline-6f42c1)](#why-bip-stands-out)
[![Accuracy: 85.9% vs teacher 83.9%](https://img.shields.io/badge/accuracy-85.9%25%20vs%20teacher%2083.9%25-2ea44f)](#results-at-a-glance)
[![23x faster than its teacher](https://img.shields.io/badge/speed-23x%20faster%20than%20its%20teacher-2ea44f)](#results-at-a-glance)
[![Training cost: $7.10](https://img.shields.io/badge/training%20cost-%247.10-blue)](distil/provenance/distil_spend.md)
[![Cloud bytes: 0](https://img.shields.io/badge/cloud%20bytes-0-2ea44f)](#prove-it-is-offline)
[![Live scenarios: 29/30](https://img.shields.io/badge/live%20scenarios-29%2F30-2ea44f)](#demo-readiness)
[![Tests: 2,194](https://img.shields.io/badge/tests-2%2C194-blue)](#quickstart)
[![macOS 26 on Apple Silicon](https://img.shields.io/badge/macOS%2026-Apple%20Silicon-111?logo=apple)](#quickstart)

[Why Bip](#why-bip-stands-out) · [Results](#results-at-a-glance) · [Demo readiness](#demo-readiness) · [What it controls](#what-bip-controls) · [Prove it is offline](#prove-it-is-offline) · [How it works](#how-it-works) · [Partners](#how-partners-powered-bip) · [Quickstart](#quickstart)

</div>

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

Hold `⌥B`, speak, let go. Bip reads the app in front of you through macOS Accessibility, picks the actions with a
Qwen3.5-2B model distilled on Distil Labs and run on the Mac with MLX, and acts in your real apps. Destructive
requests wait for your yes. Prompt injections are caught outside the model, and Bip turns red. Your voice and your
screen never leave the machine.

Built at **Big Berlin Hack 2026** for the Distil Labs track, "Going Offline".

## Why Bip stands out

Laid out the way the track is judged.

### 1. Technical execution (40%): the student beats its teacher, measured on held-out tests

- **Training made the difference.** The untrained Qwen3.5-2B gets 13.6% of 132 held-out commands exactly right,
  stops none of the unsafe ones and has a 22.7% PII leak rate. After five rounds on Distil Labs: **85.6%**
  exact, **100%** of unsafe requests stopped, **0%** PII leaks ([`out/eval/scoreboard.json`](out/eval/scoreboard.json)).
- **It beats the model that taught it.** Gemini 4 Neon (thinking xhigh) wrote the training data. On all 192 held-out
  tests Bip scores **85.9% vs 83.9%**, on multi-step tasks **86.7% vs 78.3%**, and answers **23x faster**, for $0
  instead of $27.15 per 1,000 commands.
- **It beats frontier cloud models.** GPT-6 Astra scores 76.0% and Claude Opus 5.5 76.6% on the same 192 tests.
- **Cheap and reproducible.** $7.10 of Distil Labs credits for 27 jobs and 10 student models
  ([spend](distil/provenance/distil_spend.md)). Every prediction file, the training data with its
  [overlap check](distil/README.md#leakage-and-overlap-check), and the
  [model weights](https://github.com/B0yko/bip/releases/tag/models-iter5) are in this repo.

### 2. Real-world usefulness (30%): everyday Mac work by voice, offline

- **The apps people open every day.** 35 apps by name and any installed app, 30 web services in your own browser
  profile, 28 System Settings panes, through 21 typed tools ([What Bip controls](#what-bip-controls)).
- **Talk the way you talk.** One breath can hold several commands ("dark mode, volume twenty-five, five minute
  timer"), and Bip remembers what "one more", "all of them" and "put it back" refer to ([`docs/CHAINS.md`](docs/CHAINS.md)).
- **Tested end to end on a real Mac.** 29 of 30 scripted desktop scenarios pass in the installed app
  ([Demo readiness](#demo-readiness)).
- **Safe by design.** "delete all files in Desktop" gets "Are you sure?". An email with a hidden prompt injection
  turns Bip red and nothing in it runs.

### 3. Creativity (30%): an agent with a face, in the notch

<p align="center"><img src="docs/assets/bip-notch.png" width="880" alt="Bip's eyes docked in the MacBook notch; on the right, Bip blocks a prompt injection: the eyes turn into red bars, red fur bristles out of the notch, and a bubble says Nope. That's a prompt injection. Blocked it.">

<br><sub>Rendered by the app itself (`BipOverlay --snapshot`): the eyes live in the notch and follow your pointer. When Bip blocks an attack, the fur bristles red.</sub></p>

- **It lives in the notch.** Drag the eyes into the MacBook notch and they dock there; drag them out and they float.
  They look at your pointer, listen, think and speak.
- **It gets angry.** On a blocked attack the eyes turn into red bars and red fur bristles out of the notch.
- **It reads the screen as text.** The Accessibility tree gives Bip numbered controls (`e1..eN`); screenshots are a
  fallback and are redacted on the Mac before anything goes online.
- **Its own voice, offline.** A custom Gradium voice with 233 pre-recorded lines and a local speech model. Bip is
  quiet by default and speaks to answer, to say what failed, or to ask.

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

## How partners powered Bip

| Partner | What it did for Bip | What it got us | Offline | Evidence |
|---|---|---|---|---|
| **Distil Labs** | Trained every action model: 27 jobs, 10 students (Qwen3-1.7B to Qwen3.5-4B), 5 iterations during the hackathon | 13.6% → 85.6% exact, a 2B model that beats its teacher, for **$7.10** of the $200 credits | The trained model runs on the Mac | [`distil/provenance/`](distil/provenance/), [data card](distil/README.md) |
| **Google Gemini 4 Neon** | The teacher: wrote the 4,569-row Iter 5 training set with xhigh thinking; also the cloud ceiling we score against | A strong teacher: the student now beats it on the held-out sets (85.9% vs 83.9%) at 23x the speed | Training only; never called offline | [data card](distil/README.md) |
| **Gradium** | Bip's voice: a custom voice, 233 pre-recorded clips for offline speech, streaming when online | Bip talks with Wi-Fi off, in its own voice | Pre-recorded clips and a local voice model | [`assets/voice_pack/`](assets/voice_pack/), [`core/voice.py`](core/voice.py) |
| **ClickHouse chDB** | Embedded database inside the daemon: offline search cache, telemetry, eval dashboard | Online answers replay offline; no server to run | In-process, always local | [`core/online.py`](core/online.py), [`core/telemetry.py`](core/telemetry.py) |
| **Tavily** | Grounded web search and page extraction when online, cached in chDB | Answers with sources, still available after Wi-Fi drops | Online only; cached answers replay from chDB | [`core/online.py`](core/online.py) |
| **Aikido Security** | SAST scans of the whole repo, findings fixed in `e942361` and `85fed57..e88aad8` | 0 Critical / 0 High / 0 Medium / 0 Low at `88c1645` | Static scan of the code | [audit](benchmarks/live-qa/aikido_audit.md) |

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

## Security

- API keys come from environment variables or the macOS Keychain. None are in git; `scripts/check_secrets.py` runs in
  `make check`.
- Offline, nothing leaves the Mac. Online, outbound queries pass the PII scrubber and screenshots are redacted locally
  first.
- The model cannot run shell commands. It can only emit calls from the 21-tool schema, and the firewall checks each one.
- Static analysis: 0 Critical / 0 High / 0 Medium / 0 Low on the local Aikido SAST profile at `88c1645`
  ([audit](benchmarks/live-qa/aikido_audit.md)).
- Live check of the installed app on a MacBook Air: 29/30 scripted scenarios passed in 70.3 s
  ([report](benchmarks/live-qa/visual_qa/scenario_report.md)).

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
