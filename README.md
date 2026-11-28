# Hi, this is Bib.

**An offline AI buddy that lives next to your Mac cursor — powered by a distilled on-device model.**

It reads your screen natively through macOS Accessibility (`AXUIElement`), thinks locally on Apple Silicon Metal GPU in **~220–350 ms/step**, speaks with zero-latency local voice, and guides or acts on your desktop with **Wi-Fi completely off**.

Modeled cleanly after [HeyClicky](https://github.com/farzaa/clicky)'s floating macOS companion pattern (MIT), built from scratch for **Big Berlin Hack 2026** with an upgraded Apple-grade SwiftUI HUD and a 100% local Distil Labs SLM stack.

> **Scope focus:** macOS Desktop first. Offline iPhone P2P remote (`MultipeerConnectivity`) is deferred to Phase 2 / stretch once the desktop loop and demo are rock-solid.
>
> **Build plan ([`docs/BUILD_PLAN.md`](docs/BUILD_PLAN.md)) is the source of truth.** The product is the offline screen helper: Bib reads the screen through Accessibility, points or acts after approval, and fetches web answers through a nearby device with signal using a sealed ~0.9 KB query. Chess is a showcase skill only, not the Distil training target. Older strategy notes live in [`docs/VERIFIER_AUDIT.md`](docs/VERIFIER_AUDIT.md).
>
> **Open Team Workflow ([`docs/TEAM_WORKFLOW.md`](docs/TEAM_WORKFLOW.md)):** All 5 team members and their coding agents are free to build any creative skill plugin (`skills/*.json`), UI upgrade (`buddy-ui/`), macOS shell feature (`app/`), or backend capability (`engine/`). No Distil training is started yet while we validate the live offline Desktop preview.

---

## Why Bib?

- **100% Offline, ~10x Faster than Cloud Computer Use:** Cloud GUI agents stream screenshots over the internet and take 2–5 seconds per click. Bib captures cross-app & browser Accessibility trees via [`vercel-labs/agent-desktop`](https://github.com/vercel-labs/agent-desktop) (with automatic native Swift `plov-ax` fallback) in milliseconds and runs a Distil Labs fine-tuned **4B** model (`Qwen3.5-4B` / `Qwen3-4B-Instruct-2507`, with compact `2B`/`1.7B` configs and cached `0.8B` fallback) locally on Apple Silicon Metal.
- **Ultra-Clean Apple-Grade UI (`libraries.dev/bots` + `libraries.dev/beam` + Liquid Glass + Offline Screen-Draw Teach Mode):** Bib's default character is the fluffy white furry **Ghost** buddy (`type="ghost"`, `shading="fabric"`, `face="eyes"`) from [`bot-avatars`](https://libraries.dev/bots) (MIT License, Jakub Antalik), enhanced with 60fps cursor/AX-target eye tracking, organic float, point/fly swoops, and mirrored natively in SwiftUI (`PlovGhostBuddyView`) for the MacBook notch and click-through `OverlayWindow` — while keeping Wardrobe presets and F13 3D SVG summon selectable. Paired with a borderless, non-activating `NSPanel` menu bar companion (`LSUIElement=true`), sleek animated [`BorderBeamKit`](https://libraries.dev/beam) (MIT) state edges around the controlled window / target `AXFrame` (Cobalt-Indigo for Distil, Amber for Base A/B, Crimson for 2FA safety freeze, Emerald for complete), a click-through **Offline Teach & Screen-Draw Overlay** (drawing animated curved Bezier arrows, luminous organic rings, soft spotlights, and auto-clamped numbered step badges over real macOS `AXUIElement` rects with click-through step progression and `Esc` dismissal), live **Base vs. Distilled (`⌥⌘M`)** toggle pill, millisecond latency badge, and `NWPathMonitor` offline shield.

> **UX Inspiration & Attribution:** Bib's floating macOS companion shell and click-through on-screen drawing/teaching overlay UX are inspired by [HeyClicky (`farzaa/clicky`)](https://github.com/farzaa/clicky) (MIT). All Swift, SwiftUI, TypeScript, and Python code in Bib is written 100% from scratch for offline on-device execution over native macOS Accessibility rects.
- **Built for Un-Gameable Measurable Distillation Gains:** Every step is a compact strict JSON decision (`visual_task: false`, `output_is_json: true`), scored with a deterministic local harness (`distil/score_local.py`) on a held-out Contract v2 test set written by different people than the training seeds (covering UI actions, `answer`, `web_search` with zero PII leakage, and destructive 2FA traps). Base vs tuned numbers are published only once measured.

---

## Built with Gemini 4 + Firstmate Fleet

Bib is built end-to-end with **Google DeepMind Gemini 4 (Neon + Carbon)** orchestrated through **Firstmate multi-worktree parallel fleets** and **`agy` swarms**:

- **Gemini 4 Neon** drives systems architecture: Swift 6 concurrency, `agent-desktop` + `AXUIElement` drivers, persistent ClickHouse `chDB` telemetry, Vonage 2FA safety invariants, Distil Labs 4B dataset engineering, and PR reviews.
- **Gemini 4 Carbon** drives visual & interactive craft: the `bot-avatars` / `border-beam` Buddy UI, Outfit Studio, F13 SVG-to-3D summon, and the `web/` showcase landing page.
- Every lane runs in an isolated git worktree with hardware-in-the-loop Apple M1 Max verification before opening a PR. Read the full engineering story and orchestration diagram in **[`docs/BUILT_WITH_GEMINI.md`](docs/BUILT_WITH_GEMINI.md)**.

---

## Architecture (macOS Desktop First)

```text
+-------------------------------------------------------------------+
|  app/  (macOS SwiftUI + AppKit Menu Bar & Floating Cursor Buddy)  |
|  - NSStatusItem + borderless non-activating NSPanel HUD           |
|  - Batched AXUIElement BFS capture (33-108 ms)                    |
|  - CGEvent pointer / keyboard execution + highlight rings         |
|  - Global push-to-talk hotkey + Base-vs-Distil live toggle        |
+-------------------------------+-----------------------------------+
                                | Local HTTP / WebSocket (127.0.0.1)
                                v
+-------------------------------------------------------------------+
|  engine/  (Persistent Local Python 3.12 Daemon)                   |
|  +-------------------------+  +---------------------------------+ |
|  | agent-desktop + plov-ax |  | llama-server (Metal 4B / 0.8B)  | |
|  | @ref AX snapshots & ops |  | Qwen3.5-4B / Qwen3-4B GGUF      | |
|  | Auto fallback + guards  |  | Strict JSON schema, 127.0.0.1   | |
|  +-------------------------+  +---------------------------------+ |
|  +-------------------------+  +---------------------------------+ |
|  | ClickHouse chDB (SQL)   |  | Safety, Voice & 2FA Gate        | |
|  | Traces, latency, logs   |  | Vonage Verify v2 Crimson gate   | |
|  | Gradium Phonon + RT WS  |  | Aikido security-scanned repo    | |
|  +-------------------------+  +---------------------------------+ |
+-------------------------------------------------------------------+
                                ^
                                | Offline trace export & eval loop
+-------------------------------------------------------------------+
|  distil/  (Distil Labs Contract v2 Training & Eval Pipeline)      |
|  - Seed (50) + held-out test (48) JSONL (visual_task: false)      |
|  - Primary 4B sweep: Qwen3.5-4B + Qwen3-4B-Instruct-2507          |
|  - Compact configs: Qwen3.5-2B + Qwen3-1.7B + held-out eval       |
+-------------------------------------------------------------------+
```

---

## Repository Layout

| Path | Purpose |
|---|---|
| [`app/`](app/README.md) | Native macOS SwiftPM Clicky-style app (`LSUIElement`, transparent `WKWebView` `BuddyPanel`, click-through `BorderBeam` `OverlayWindow`) |
| [`buddy-ui/`](buddy-ui/README.md) | React + Vite + TypeScript UI (`bot-avatars` with Outfit Studio + `border-beam` HUD + `?mode=overlay` transparent mode) |
| [`engine/`](engine/README.md) | Local Python 3.12 daemon (`vercel-labs/agent-desktop` + `plov-ax` hybrid AX driver, 4B-first `llama-server` bridge, Crimson 2FA safety guard, `chDB` telemetry, Gradium hybrid voice, WS `:8765`, `engine/skills/` plugin loader) |
| [`start-sample.sh`](start-sample.sh) | One-command offline launcher auto-discovering cached 4B GGUF (or 0.8B fallback) and starting `llama-server :8080`, `engine :8765`, and `buddy-ui :5173` |
| [`distil/`](distil/README.md) | Distil Labs Contract v2 (4B primary `Qwen3.5-4B` + `Qwen3-4B-Instruct-2507`, plus `Qwen3.5-2B` & `Qwen3-1.7B`) dataset schemas, synthetic data configs, validator, LoRA-to-GGUF conversion, held-out benchmarks |
| [`docs/BUILD_PLAN.md`](docs/BUILD_PLAN.md) | Source-of-truth build plan, Contract v2 architecture, sealed ~0.9 KB web-search relay, and team milestones |
| [`docs/BUILT_WITH_GEMINI.md`](docs/BUILT_WITH_GEMINI.md) | Engineering showcase: how Bib is built with Gemini 4 (Neon + Carbon) + Firstmate multi-worktree parallel fleets & `agy` swarms |
| [`web/`](web/README.md) | Project landing page & live Base-vs-Distil benchmark viewer |
| [`video/`](video/README.md) | 2-minute submission video script, recording checklist, and assets |
| [`docs/TEAM_WORKFLOW.md`](docs/TEAM_WORKFLOW.md) | Open 5-person + agent workflow, `skills/*.json` plugin architecture, and `./start-sample.sh` quickstart |
| [`docs/VERIFIER_AUDIT.md`](docs/VERIFIER_AUDIT.md) | Audited build recommendation (**Option B-Gated**), Top 3 creative picks, UI guardrails, and 4 build-trap fixes |
| [`docs/CLICKY_ARCHITECTURE.md`](docs/CLICKY_ARCHITECTURE.md) | `farzaa/clicky` audit, fresh adaptation matrix, Liquid Glass HUD & `libraries.dev/beam` SwiftUI/React Border Beam spec |
| [`docs/CHESS_COACH.md`](docs/CHESS_COACH.md) | Deep-dive plan for **Bib Chess** (Stockfish 19, Distil schema & programmatic eval, 90-sec stage script, 5-person split) |
| [`docs/CREATIVE_TASKS.md`](docs/CREATIVE_TASKS.md) | 15 creative offline macOS buddy skills (Grandmaster Cursor, ChromaSprite, ShaderSprite, BeatSprite, and 11 more) |
| [`docs/JUDGING.md`](docs/JUDGING.md) | Big Berlin Hack rules, tracks, side challenges, scoring weights, and deadlines |
| [`docs/FEASIBILITY.md`](docs/FEASIBILITY.md) | Live-verified Apple M1 Max benchmarks and mandatory technical guardrails |
| [`docs/IDEAS_50.md`](docs/IDEAS_50.md) | 50 researched offline product ideas, Top 10 shortlist, and Top 3 finalist deep dives |
| [`docs/USE_CASES.md`](docs/USE_CASES.md) | 60 demo use cases for the 2-minute pitch |
| [`AGENTS.md`](AGENTS.md) | Coding conventions, architecture contracts, and security rules for AI coding agents ([`CLAUDE.md`](CLAUDE.md) mirrors it) |

---

## Quickstart (Prerequisites & Local Setup)

### Requirements

- **macOS 14.2+** on Apple Silicon (verified on Apple M1 Max, 32 GB RAM)
- **Xcode 15+** with macOS Accessibility permission enabled (`System Settings -> Privacy & Security -> Accessibility`)
- **Homebrew `llama.cpp`** (`brew install llama.cpp`) for local Metal `llama-server`
- **`agent-desktop` CLI** (`npm install -g agent-desktop`, Apache-2.0) for cross-app/browser accessibility-tree Computer Use (falls back automatically to native Swift `plov-ax` if absent)
- **Python 3.12** via `uv` (`uv venv --python 3.12`) — required for `chdb` macOS arm64 wheels
- **Distil Labs CLI** (`distil update && distil auth`) for Contract v2 4B/2B dataset & SLM runs

### Run the Offline Desktop Preview (1 Command)

```bash
./start-sample.sh
```

Then in a second terminal, launch the floating macOS Clicky shell + click-through `BorderBeam` overlay:

```bash
cd app && swift run PlovApp
```

- Full browser HUD & Outfit Studio: `http://127.0.0.1:5173`
- Transparent overlay mode (loaded automatically inside `PlovApp`): `http://127.0.0.1:5173/?mode=overlay`
- Local Engine & WebSocket: `http://127.0.0.1:8765` (`ws://127.0.0.1:8765/ws`)

### Environment Variables

Never commit secrets. Copy `.env.example` to `.env` (gitignored) when running online partner integrations:

- `GRADIUM_API_KEY` — Gradium Realtime Voice API (online mode; offline falls back automatically to local 55 MB Phonon `ptts`)
- `VONAGE_API_KEY` / `VONAGE_API_SECRET` — Vonage Verify v2 2FA step-up gate
- `CLICKHOUSE_URL` / `CLICKHOUSE_KEY` *(optional)* — ClickHouse Cloud sync alongside offline `chDB`
- `TAVILY_API_KEY` — Web search on the answer server
- `GEMINI_API_KEY` / `GEMINI_MODEL` — Gemini API on the answer server (`GEMINI_MODEL=gemini-4-neon`; key only in local `.env`)

---

## Models

| Model | Where | Notes |
|---|---|---|
| Distil Labs fine-tuned **4B** (`Qwen3.5-4B`, `Qwen3-4B-Instruct-2507`) plus compact `Qwen3.5-2B` & `Qwen3-1.7B` (teacher `zai.glm-5.3-low-thinking`) | On-device decision model in `engine/` via `llama-server` | Text-only AX input, strict Contract v2 JSON output; primary chosen by held-out eval |
| Base `Qwen3.5-4B` / `Qwen3-4B-Instruct-2507` / `Qwen3.5-2B` / `Qwen3-1.7B` GGUF (with cached `Qwen3.5-0.8B` fallback) | On-device local answers and the base row of the eval | `start-sample.sh` auto-prefers cached 4B GGUFs and falls back cleanly to 0.8B |
| `gemini-4-neon` via the Gemini API (fallbacks `gemini-3.5-flash`, `gemini-3.1-flash-lite`) | Answer server core path: compresses Tavily results into a signed answer of 480 bytes or less; cloud ceiling row in the eval | Model name set only by `GEMINI_MODEL` |
| Gradium Phonon 31M EN / Gradium Realtime API | Speech output offline / online | Phonon 31M is Apache-2.0 |
| Apple on-device speech recognition | Offline speech input on macOS | No Gradium offline speech-to-text exists |

## Partner Technology Matrix (Big Berlin Hack)

Competition rule: **minimum 4 partner technologies**. Bib integrates **5 core partners** authentically (plus optional 6th):

| Partner | Role in Bib | Track / Side Challenge |
|---|---|---|
| **Distil Labs** | Core fine-tuned **4B** (`Qwen3.5-4B` / `Qwen3-4B-Instruct-2507`) & compact `2B`/`1.7B` offline `AX-tree -> JSON action` SLM + held-out eval vs. base | **Going Offline** (€2,500 -> €10,000 Final) |
| **Gradium** | Hybrid voice: **Realtime Voice API** online + **Phonon 31M (`55 MB` Q4)** offline TTS | **Best use of voice** (€500 + credits) |
| **ClickHouse (`chDB`)** | Embedded 2.7 ms local SQL trace store, latency telemetry, and eval ledger (+ Cloud sync) | **Best Build** (€500 + credits) |
| **Vonage** | Verify v2 2FA circuit-breaker before destructive or external OS actions | **Lock It Down with 2FA** (credits + hardware) |
| **Aikido Security** | Continuous repo SAST/SCA/secret scanning + zero-vuln final security report | **Most Secure Build** (€1,000) |
| **F13** *(optional)* | Interactive GPU/Metal graphics overlay if we ship the physics/visual layer | **Interactive Graphics** (€2,500) |

---

## 5-Person Team Tracks

| Track | Primary Folder | Focus |
|---|---|---|
| **1. macOS App & Cursor Buddy UI** | `app/` | Menu bar `NSPanel`, translucent Apple-grade buddy orb, pointing/highlight overlays, `AXUIElement` + `CGEvent` loop |
| **2. Local Engine & Partner APIs** | `engine/` | Persistent Python 3.12 daemon: `agent-desktop` + `plov-ax` hybrid driver, `llama-server` wrapper, `chDB` telemetry/traces, Gradium Phonon + Realtime, Vonage Verify 2FA |
| **3. Distil Labs ML & Benchmarks** | `distil/` | `visual_task: false` Contract v2 JSONL dataset + synthgen, parallel 4B (`Qwen3.5-4B` + `Qwen3-4B-Instruct-2507`) & 2B/1.7B sweep, LoRA-to-GGUF conversion, held-out scorecard |
| **4. Security, QA & Repo Ops** | repo-wide | Aikido continuous scans, strict secret hygiene, end-to-end Wi-Fi-OFF smoke tests, submission checklist |
| **5. Pitch, Web & 2-Min Demo Video** | `web/`, `video/` | Live Base-vs-Distil stage narrative, landing page, 2-min demo video before Sunday 13:30 CET |

**Hard Deadlines (CET):** Code freeze **Sun 29 Nov ~11:30** · Target submit **13:30** · Hard submission deadline **14:00** · Live finalist demos **15:30**.

---

## Open-Source Credits & License Audit

- **Unified Multi-Edge Notch Dock (`codenotch`):** [`vinzdg/codenotch`](https://github.com/vinzdg/codenotch) — **MIT License** (`Copyright (c) 2026 Vinz`). Bib's unified macOS notch window architecture, concave outer-ear silhouette (`SideNotchShape`), one-dimensional stack-space edge placement (`NotchEdge` / `NotchPlacement`), magnetic multi-edge drag/snap docking across displays, fluid springs (`NotchMotion`), hover tooltip silhouette, and click-through `NotchHostingView` hit-testing are ported and adapted from `codenotch`. Full license text is reproduced in [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).
- **Bib Fluffy Ghost Buddy (`bot-avatars`):** [`https://libraries.dev/bots`](https://libraries.dev/bots) (`bot-avatars` v0.2.2 on npm, [`Jakubantalik/Libraries.dev`](https://github.com/Jakubantalik/Libraries.dev/tree/main/packages/bot-avatars)) — verified **MIT License** (`Copyright (c) 2026 Jakub Antalik`, confirmed in package `LICENSE` and `https://libraries.dev/terms.html` *"The libraries as published on npm are open-source packages released under the MIT License"*). Integrated with credit as Bib's default fluffy white furry Ghost (`type="ghost"`, `shading="fabric"`, `face="eyes"`) in `buddy-ui/` and `web/`, plus a clean-room native SwiftUI mirror (`PlovGhostBuddyView`) in `app/` for zero-dependency macOS notch and `AXFrame` overlay rendering.
- **Border Beam (`border-beam`):** [`https://libraries.dev/beam`](https://libraries.dev/beam) — **MIT License** (`Copyright (c) 2026 Jakub Antalik`).
- **Companion Shell Pattern:** Inspired by [`farzaa/clicky`](https://github.com/farzaa/clicky) — **MIT License**.

---

## License

MIT
