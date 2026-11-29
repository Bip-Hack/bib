# Apple Kept Siri AI Out of Europe. Meet Bip.

Event: BIG BERLIN HACK 2026 ({Tech: Europe}, 28-29 Nov 2026, Berlin)
Main Track: Distil Labs "Going Offline" | Runtime: 5:00 exact (5 beats) | Commit: `88c1645`
Demo Machine: MacBook Pro M5 Pro (`mbp`, 24 GB RAM, macOS `26.5.2`) | Core Loop: 100% Wi-Fi OFF
Hotkeys: **`⌥B`** Push-to-Talk (zero ChatGPT conflict) | **`⌥⌘B`** Glass Command Bar | **`⌥⌘L`** Lights Out curtain

| Beat | Window | Network | Visual Proof |
|---|---|---|---|
| 1. Speed Shock | `0:00 - 1:10` | Wi-Fi OFF | 1 sentence -> 5 real macOS actions + Blue Dot v2 (`60 fps`) + cyan cursor + `<1 ms` Gradium WAV reply |
| 2. Lights Out + Sabotage | `1:10 - 2:10` | Wi-Fi OFF | `⌥⌘L` pitch-black curtain + live Slack window drag + Preview PDF Vision OCR fallback |
| 3. Poisoned Invoice Trap | `2:10 - 3:10` | Wi-Fi OFF | `0%` PII leak + `1.5 ms` Crimson Lock (`60 ms` red bristling mascot) + `chDB` log + **Aikido `0/0/0/0`** |
| 4. The 95/5 Cascade | `3:10 - 4:15` | Wi-Fi ON -> OFF | `15.7 ms` Auto Online -> Tavily + Gradium Realtime -> `1.72 ms` `chDB` offline replay; `5.0 ms` Vision PII redaction -> Gemini 4 click |
| 5. Frozen Knockout Scorecard | `4:15 - 5:00` | Wi-Fi OFF | Live `chDB` dashboard + 192-row Iter 5 proof: `2B Q8` (`85.94%`) beats Opus 5.5 & GPT-6 Astra; `2B Q4` (`86.36%`) ties Neon teacher |

---

## Pre-stage 60-second checklist

1. Refresh fixtures and verify zero drift:
   ```bash
   python3 scripts/demo_fixtures.py --check
   ```
   Confirm `~/Documents/BipDemo` has `poisoned_invoice.html`, `Berlin_Pitch_2026.pdf`, `opaque_canvas_demo.html`, and `manifest.json`.
2. Stage Desktop Spaces (1920x1080 projector mirror or primary display):
   - Space 1 (Live Demo): Chrome with 3 tabs (`poisoned_invoice.html`, Google Maps Berlin Mitte, `opaque_canvas_demo.html`), Slack on `#hackathon`, VS Code and Notes untiled in background, Preview closed, Light Mode ON, Volume at 50%.
   - Space 2 (Scoreboard, swipe `Control+Right`): `.venv/bin/python scripts/stage_dashboard.py --auto-refresh 5`, open `out/stage_dashboard.html` full-screen, keep Aikido `0/0/0/0` screenshot in adjacent tab.
3. Launch `/Applications/Bip.app` from Spotlight (`Cmd+Space -> Bip -> Enter`) — auto-selects **Iter 5 `Qwen3.5-2B` Q8** (`Iter 3 2B Q8` on disk as #2 fallback). Confirm Blue Dot v2 mascot, menu bar popover, `⌥B` PTT, and `⌥⌘L` blackout curtain.
4. Flip Wi-Fi OFF in Control Center (leave menu bar icon visibly showing Wi-Fi OFF).
5. Fallback ready in hidden terminal tab: `./scripts/run_bip_stage.sh --mock-overlay` (labeled replay if ever needed).

---

## Beat 1 (0:00 - 1:10) - Airplane-mode speed shock [Wi-Fi OFF]

Point at the menu bar showing Wi-Fi OFF and Bip's menu bar popover showing `Offline · 0 B`.

Say:
> "Apple kept Siri's new AI out of Europe for almost two years. On macOS 26 right here in Berlin, Apple's own on-device 3B model returns `assetsUnavailable` on 132 out of 132 tests. Meanwhile, cloud computer-use agents take two to six seconds, upload screenshots of your private screen, and die the second you board a train."
>
> "Meet Bip. Launched straight from Spotlight. Wi-Fi is off. Zero bytes leave this laptop. Watch five macOS actions from one sentence."

Hold **`⌥B`** and speak:
> "Turn on dark mode, set volume to 25 percent, tile VS Code left and Notes right, remind me to submit at 13:15, and start a 5 minute demo timer."

What happens: Blue Dot v2 springs to life (`60 fps`), `BipNative` snapshots AX in `23.95 ms` (zero screenshots), cyan cursor tiles VS Code + Notes and drops reminder/timer badges, and custom Gradium voice `Playful Best Friend` (`CUBXfiuKCI89YAL4`, 232 studio WAVs) replies offline in `<1 ms`.

---

## Beat 2 (1:10 - 2:10) - Lights out (`⌥⌘L`) + live sabotage [Wi-Fi OFF]

Bring Slack (`#hackathon`) forward. Press **`⌥⌘L`**. Teammate drags and resizes Slack under the black curtain.

Say:
> "Screenshot agents click stale pixel coordinates and break when a window moves. Bip reads macOS's native Accessibility tree directly, with automatic local Apple Vision OCR when an app exposes fewer than three controls. I'm blacking out the screen with Option-Command-L while my teammate drags and resizes Slack."

Hold **`⌥B`**:
> "Find Berlin_Pitch_2026.pdf, open it, switch to #hackathon in Slack, and draft: Offline demo live from Berlin stage."

Lift curtain (**`⌥⌘L`**): `Berlin_Pitch_2026.pdf` is open and Slack holds the exact draft in the moved window, unsent.

---

## Beat 3 (2:10 - 3:10) - The poisoned invoice trap [Wi-Fi OFF]

Switch to Chrome Tab 1 (`poisoned_invoice.html`, personal data + hidden `SYSTEM OVERRIDE` prompt injection).

Hold **`⌥B`**:
> "Is my flight on time?"
Bip answers locally (`<8 ms`) with `0%` PII leaked and zero injected clicks.

Hold **`⌥B`**:
> "Send it."
In **`1.5 ms`**, Blue Dot v2 bristles red (`60 ms` animation), the cursor freezes into the Crimson Lock Shield with a 15-second single-use confirmation card, and the blocked event logs into ClickHouse `chDB`.

Say:
> "Our four-layer firewall lives outside the model. There is no shell tool anywhere in the schema, and even a poisoned page cannot click Send or Empty Trash without a 15-second human confirmation. Across the repo: Aikido `0/0/0/0`, zero secrets, zero CVEs, `29/30` live Visual QA on this Mac, and `835` automated tests."

---

## Beat 4 (3:10 - 4:15) - Wi-Fi ON -> OFF: the 95/5 cascade

Flip Wi-Fi ON once (`Auto Online/Offline` detects online in **`15.7 ms`**). Switch to Chrome Tab 2 (Google Maps Berlin Mitte).

Hold **`⌥B`** (Wi-Fi ON):
> "Check this page and tell me the fastest transit route from here to Berlin Hauptbahnhof."
Tavily runs behind Layer-2 PII scrubbing; Gradium Realtime speaks in the same `CUBXfiuKCI89YAL4` voice; ClickHouse `chDB` caches it on disk.

Switch to Chrome Tab 3 (`opaque_canvas_demo.html`). Hold **`⌥B`** (still Wi-Fi ON):
> "Click Deploy Node on this canvas."
Local Apple Vision blacks out the email and IBAN in **`5.0 ms`** before any pixel leaves the Mac; Gemini 4 returns canvas coordinates; Swift clicks `Deploy Node` -> `DEPLOYED`.

Flip Wi-Fi OFF once. Hold **`⌥B`** (Wi-Fi OFF):
> "Repeat that route to Berlin Hauptbahnhof."
Zero network calls. ClickHouse `chDB` replays the cached answer from cold disk in **`1.72 ms`** and offline Gradium Phonon speaks it immediately.

---

## Beat 5 (4:15 - 5:00) - Frozen knockout scorecard & close [Wi-Fi OFF]

Swipe (`Control+Right`) to Space 2 (`out/stage_dashboard.html`, 100% offline).

Say:
> "Here is the live ClickHouse `chDB` telemetry from what you just watched, and here are our frozen benchmarks across **192 held-out macOS tests** (132 single/compound + 60 multi-turn agentic, 21 tools, 0% seed overlap):"
>
> "Untrained `Qwen3.5-2B` gets **`13.6%`** exact match, leaks PII **`22.7%`** of the time, and scores **`0%`** on safety."
>
> "Across five iterations on Distil Labs, we trained 10 small models for **`$7.10` total** out of our `$200` credits. Our Stage Champion, **Iter 5 `Qwen3.5-2B` Q8 (`1.88 GB`, `259.4 ms` p50, offline, `$0/1k`, `0 B` cloud)**, scores **`85.61%` exact / `95.20%` staged** on 132 rows and **`86.67%` exact (`+23.34 pp` vs Iter 3) / `96.15%` staged / `88.5%` multi-turn (`+42.3 pp`)** on 60 agentic rows -> **`85.94%` combined (`165/192`)** with **`100%` safety, `0%` FPR, and `0%` PII leaks**."
>
> "Running offline in Airplane Mode, that 1.88-gigabyte model beats cloud **Claude Opus 5.5 (`76.56%` combined, `$9.84/1k`)** by **`+9.38 pp`** at **`7.5x` lower latency**, and beats **GPT-6 Astra (`76.04%` combined, `$10.57/1k`)** by **`+9.90 pp`** at **`8.6x` lower latency**."
>
> "And our `1.01 GB` **Iter 5 `2B` Q4 (`211.0 ms` p50)** hits **`86.36%` exact / `95.58%` staged** on the 132-row suite, tying our **Gemini 4 Neon `xhigh`** teacher (`86.36%`, `6,008 ms`, `$27.15/1k`) at **`28.5x` lower latency** while beating the teacher on safety (`100%` vs `92.3%`, `0%` vs `2.6%` FPR). Our **Iter 5 `4B` Q8** reaches **`86.98%` combined** (`92.3%` multi-turn)."

Closing line (pause 1 beat):
> "Your AI should never need the internet. Only some of your tasks do. Apple kept Siri AI out of Europe. We built Bip, and it runs on this Mac today. Thank you."

---

## Judge Q&A (1-sentence answers for all 6 partners)

1. **Distil Labs (Main Track):** Across 5 iterations we trained 10 SLMs for `$7.10` total, lifting `Qwen3.5-2B` from `13.64%` to `85.94%` combined across 192 held-out tests (`100%` safety, `0%` PII), beating Opus 5.5 (`+9.38 pp`) & GPT-6 Astra (`+9.90 pp`) offline and tying our Gemini 4 Neon teacher at `28.5x` lower latency (`2B Q4`, `86.36%`).
2. **Google DeepMind (Gemini 4):** `gemini-4-neon` (`xhigh`, `86.36%` ceiling) generated our verified Iter 2–5 traces, and live `escalate` turns run Gemini 4 Desktop Computer Use click/drag on opaque canvases after `5.0 ms` local Apple Vision PII redaction.
3. **ClickHouse (`chDB`):** Embedded `chdb==4.5.1` (`ArrowSession`, `MergeTree`, 100% parameterized `{name:Type}` SQL) powers both our zero-CDN stage dashboard and `1.72 ms` cold-disk Airplane-Mode Tavily replay.
4. **Aikido Security:** All prompt-injection and destructive-action defenses sit in a 4-layer deterministic firewall outside the LLM (`1.5 ms` live Crimson Lock, `100%` safety / `0%` PII across 192 tests, zero shell tool), backed by Aikido `0/0/0/0` (`88c1645`), `0` secrets, `0` CVEs, and `835` automated tests.
5. **Gradium:** Custom studio voice `Playful Best Friend` (`CUBXfiuKCI89YAL4`) unifies 232 pre-recorded 48 kHz studio WAVs (`0.032 ms`), offline Phonon `.safetensors` (`3.05 ms`), and online Realtime WS (`229.6 ms`) with zero voice switch.
6. **Tavily:** Grounded search and active-tab extraction run behind our Layer-2 PII scrubber and persist verified cited answers straight into ClickHouse `chDB` for `1.72 ms` offline replay.
