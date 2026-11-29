# Bip Option B — Tailscale-Style Menu Bar App + Desktop Corner Mascot Plan

- **Owner / Approver:** Andrii
- **Execution Session (App & Engine):** Separate top-level session on **Claude 1 (`pi`) / `pi-claude-tether/claude-fable-5-2` (`thinking: xhigh`)**, delegating disjoint coding lanes to `pi-claude-tether/claude-fable-5-2` (`thinking: high`) subagents as needed.
- **Mascot Design Session (4-Family Bakeoff):** Separate top-level session running 4 parallel cross-provider designers:
  1. **Claude 1 (`pi`):** `pi-claude-tether/claude-fable-5-2` (`thinking: "xhigh"`)
  2. **GPT 1 (`pi_openai_codex`):** `openai-codex/gpt-6-astra` (`thinking: "xhigh"`)
  3. **Gemini (`pi_google`):** `google/gemini-4-neon` (`thinking: "xhigh"`)
  4. **OpenRouter (`pi_openrouter`):** `openrouter/moonshotai/kimi-k3.1-pro` (`thinking: "max"`)
- **Hard Deadline Alignment:** Ready & verified on `mbp` well before **Sun 29 Nov 09:30 CET** code freeze.

- **Track 2 status (28 Nov, 23:40 CET):** built and verified, see **§5 As built**. It differs from §3 in three places, each on Andrii's live feedback: the bottom-center HUD pill is off by default, the menu bar extra is a native macOS menu instead of a custom popover, and it has no Lights Out row (`⌥⌘L` itself is unchanged).

## 1. Strict Isolation & Non-Interference Rules
Another orchestrator is actively managing Distil Cloud training, `ai2`/`ai3` merges, `out/eval/`, `distil/`, `README.md`, and `PITCH_SCRIPT.md`.
- **Allowed write paths for Option B Build:** `build/bip/overlay/**`, `build/bip/docs/OPTION_B_APP_MASCOT_PLAN.md`.
- **Allowed write paths for Mascot Bakeoff:** `build/bip/out/mascot-bakeoff/**`.
- **Forbidden paths (DO NOT TOUCH):** `core/tools_schema.py`, `core/**`, `swift/**`, `distil/**`, `out/eval/**`, `runs/dev_progress.md`.
- **Security & hygiene:** Swift 6 strict concurrency (`-warnings-as-errors`), zero committed secrets, zero external network loads, zero AI attribution in commits or files, `scripts/check_secrets.py` must pass before any commit.

## 2. Track 1 — 4-Family Mascot Design Bakeoff (`out/mascot-bakeoff/`)
Each of the 4 LLM families independently designs an iconic, original **Bip** desktop pet mascot paired with Andrii's custom Gradium Studio male voice **`Playful Best Friend` (`CUBXfiuKCI89YAL4`)** — warm, witty, genuinely expressive, zero clipart/cringe, clearly readable on a conference hall projector from 10 m away.

### Mandatory Design Requirements (All 4 Designers)
1. **Original Character Identity:** Distinct silhouette and personality (not a generic blue circle or Clippy clone; inspired by the polish of Codex Pet / Tamagotchi-meets-Apple-Hardware).
2. **All 6 Interactive Live States (CSS/SVG/Canvas animated):**
   - `idle`: subtle breathing, periodic natural eye blink, cozy presence in bottom-right corner.
   - `listening`: perks up on `"Hey Bip"`, ears/antenna/ring reactive waveform pulse.
   - `thinking`: fast micro-focus animation (`~150 ms` local Distil inference beat).
   - `acting`: energetic glance/lean toward screen action while syncing with the glowing AI cursor.
   - `speaking`: warm expressive mouth/body bounce synced with `Playful Best Friend` speech bubble.
   - `blocked`: instant **Crimson Lock Shield** defense stance (stern/protective expression, red glow, shield barrier on prompt injection).
3. **SwiftUI-Ready Vector Geometry:** Pure layered vector primitives (`Path`, `RoundedRectangle`, `Ellipse`, gradients, spring transforms) directly portable into SwiftUI `Canvas` / `View` at 60 fps (`<2%` CPU on M5 Pro, zero raster dependencies).
4. **Deliverables per family:**
   - `out/mascot-bakeoff/mascot_{fable,astra,neon,kimi}.html` (self-contained single-character preview with 6-state toggle buttons)
   - `out/mascot-bakeoff/mascot_{fable,astra,neon,kimi}_spec.md` (color tokens, proportions, SwiftUI `Canvas` porting blueprint)
5. **Interactive Side-by-Side Gallery:** `out/mascot-bakeoff/gallery.html` rendering all 4 mascots side-by-side with one shared 6-state toolbar, verified via `html_preview` and presented inline via `html_render` so Andrii picks the winner in one click.

## 3. Track 2 — Option B App & Mascot Runtime Architecture (`build/bip/overlay/`)
Everything lives cleanly inside our existing standalone Swift 6 SwiftUI executable **`BipOverlay`** (no heavy Dock window; preserves `Bip.app` TCC permissions untouched).

### Component A — Tailscale-Style Liquid Glass Menu Bar Popover
Files:
- `overlay/Sources/BipOverlay/MenuBarController.swift` (`NSStatusItem` with dynamic status dot + `NSPopover`)
- `overlay/Sources/BipOverlay/MenuBarPopoverView.swift` (SwiftUI Liquid Glass dark popover, `~300 pt` wide)
- `overlay/Sources/BipOverlayCore/MenuBarViewModel.swift` (pure testable state & formatting)

Sections (modeled on Tailscale's crisp macOS popover):
1. **Header + Master Toggle:** Bip mini-avatar, `"Bip"` + active status subtitle (`Offline · Ready` / `Listening` / `Blocked`), native macOS toggle switch.
2. **Privacy & Speed Pill Row:** Green `OFFLINE · 0 B UPLOADED` pill + live model chip (`Distil Q8 · <ms>` from latest `LatencyEvent`).
3. **Active Stack Info:** Local model name, custom voice (`Playful Best Friend · CUBXfiuKCI89YAL4`), security shield count (`Aikido 0 · Firewall Active`).
4. **Companion Controls:**
   - `Desktop Mascot` toggle (show/hide corner pet cleanly)
   - `Speech Bubbles` toggle
   - `Lights Out (⌥⌘L)` instant hide/restore button
5. **Recent Actions Feed:** Last 4 tool calls executed via `ui.sock` with tool icon, short label, and exact `ms`.
6. **Footer Actions:** `Open chDB Dashboard` (opens local `out/stage_dashboard.html` via `NSWorkspace`), `Run Demo Preview` (triggers 7-beat mock choreography), `Quit Bip Overlay`.

### Component B — Codex-Pet-Style Floating Corner Mascot (`BipMascot`)
Files:
- `overlay/Sources/BipOverlayCore/MascotStateMachine.swift` (pure deterministic state reducer mapping `OverlayState` & `UIEvent` -> `MascotMood`, speech bubble text, look-direction vector toward cursor target, and auto-revert timers)
- `overlay/Sources/BipOverlay/MascotDockPanel.swift` (floating borderless `NSPanel` pinned bottom-right with safe screen insets; click-through by default, hides/shows with `⌥⌘L` Lights Out & Menu Bar toggle)
- `overlay/Sources/BipOverlay/BipMascotRenderer.swift` (clean protocol + initial placeholder character, designed for a 5-minute drop-in swap once Andrii selects the winning mascot from the 4-family bakeoff!)
- `overlay/Sources/BipOverlay/MascotBubbleView.swift` (compact dark-glass speech bubble above the pet showing what Bip hears/says, crimson border on `blocked`)

### Component C — Seamless Integration with Existing 21-Tool Glowing Cursor
- Keep **100%** of `CursorChoreographyView.swift`, `OverlayPanel.swift`, `GlobalHotkeyManager.swift`, and `UISocketClient.swift` working cleanly.
- When `CursorChoreographyView` glides to a target `(x, y)` on screen, `MascotStateMachine` computes the normalized eye-tracking vector from the bottom-right dock to `(x, y)` so the mascot literally **watches its own glowing cursor** operate macOS!
- When `PromptInjectionBlocked` / `ConfirmRequired` fires, both the full-screen **Crimson Lock Shield** and the corner mascot switch synchronously to `blocked` defense stance.
- Zero breaking changes to `ui.sock` NDJSON contract (`IPCEvents.swift` stays backward-compatible with `core/daemon.py`).

## 4. Verification & Ship Checklist
1. `cd build/bip/overlay && swift test -Xswiftc -warnings-as-errors` — all existing `17/17` tests + new `MenuBarViewModel` & `MascotStateMachine` unit tests pass with **0 warnings**.
2. `cd build/bip/overlay && swift build -c release` succeeds cleanly.
3. Visual verification via `--mock-overlay` (confirming Menu Bar icon/popover, corner mascot across all 6 states, eye-tracking toward glowing cursor, Crimson Lock Shield sync, and `⌥⌘L` Lights Out).
4. Once Andrii picks the winning mascot from Track 1's 4-family gallery, port the winner verbatim into `BipMascotRenderer.swift`, re-run `swift test` + release build, and verify `python3 scripts/check_secrets.py` passes cleanly.
5. Sync `overlay/` to `mbp` and run `./scripts/sync_to_mbp.sh` so `mbp` builds the final Release `BipOverlay` binary cleanly.

## 5. As built — Track 2 (`overlay/`, 28 Nov)

### 5.1 What is on screen now
| Where | What | Notes |
|---|---|---|
| Menu bar | `Bip` status item (template cursor glyph + title) with a native `NSMenu` | Drawn by AppKit: system material, fonts, checkmarks, badges, `⌘Q`. Menu tracking never activates the process, so the IPC focus rule holds by construction. |
| Bottom-right corner | Mascot (136 pt) + speech bubble + timer chip in its own click-through `NSPanel` | Pinned inside `visibleFrame` (above the Dock), level `.statusBar`, below the `.screenSaver` cursor overlay. |
| Full screen | Glowing AI cursor, target highlights, Crimson Lock Shield, Lights Out curtain | `CursorChoreographyView.swift`, `OverlayPanel.swift`, `GlobalHotkeyManager.swift`, `UISocketClient.swift` are byte-identical to before. |
| Bottom-center | Nothing | The HUD pill is off by default (it sat on app input bars). `--hud-pill` or `BIP_OVERLAY_HUD=1` brings it back. |

Menu, top to bottom: header `Bip` + status line (`Ready · Offline · 0 B uploaded`, `Listening · …`, `Blocked · …`, `Paused`, `Waiting for Bip core`) + master `NSSwitch`; model with latency badge (`Distil Qwen3.5 2B Q4` · `148 ms`); `Voice: Playful Best Friend`; `Desktop Mascot` and `Speech Bubbles` (checkmarks); `Recent Actions` (last 4, exact `ms`, blocked injections included); `Open chDB Dashboard`; `Run Demo Preview`; `Quit Bip` (`⌘Q`).

Where the old pill's content went: state, offline/online and uploaded bytes to the menu header; latency to the model line; the live timer countdown to a chip beside the mascot; PII and cache proof to the bubble caption (`Tavily Cache · 4 ms`). The answer toast only shows when the bubble cannot (mascot or bubbles off, Lights Out) and then docks bottom-right.

`⌥⌘L` keeps its meaning from `PITCH_SCRIPT.md` Beat 2: the blackout curtain drops and the glowing cursor keeps working on top of it. The mascot goes dark with the curtain and returns when it lifts.

### 5.2 Files
| File | Role |
|---|---|
| `Sources/BipOverlayCore/MascotStateMachine.swift` | Pure reducer: `ChoreographyEngine` + `IPCEvent` -> mood (6 states), dwell queue, bubble text, look vector, accent, countdown fraction; `MascotDockLayout` (bottom-right geometry). |
| `Sources/BipOverlayCore/MenuBarViewModel.swift` | Pure menu state: switches, recent-actions feed, upload/model/latency counters, `MenuBarPresentation`; `DashboardLocator`. |
| `Sources/BipOverlay/BipMascotRenderer.swift` | `BipMascotRenderer` protocol, `MascotRenderContext`, `BipMascotCatalog`, host view (frame clock + input smoothing), placeholder character. |
| `Sources/BipOverlay/MascotDockPanel.swift` | Corner `NSPanel`, pointer tracker, dock root view. |
| `Sources/BipOverlay/MascotBubbleView.swift` | Speech bubble (crimson border when blocked) and timer chip. |
| `Sources/BipOverlay/MenuBarController.swift` | `NSStatusItem` + `NSMenu` + header view with `NSSwitch`. |
| `Sources/BipOverlay/SnapshotExporter.swift` | `--snapshot <dir>`: renders all six states offscreen to `mascot_states.png` (works over SSH and on a locked screen). |
| `OverlayViewModel.swift`, `OverlayCanvasView.swift`, `main.swift`, `LaunchConfig.swift`, `MockChoreography.swift`, `IPCEvents.swift` | Wiring, flags, extended mock, one additive IPC field. |
| `Tests/BipOverlayTests/MascotStateMachineTests.swift` (12), `MenuBarViewModelTests.swift` (10) | New unit tests. |

### 5.3 Dropping in the bakeoff winner (about 5 minutes)
1. Add `Sources/BipOverlay/<Name>MascotRenderer.swift`:
   ```swift
   struct WinnerMascotRenderer: BipMascotRenderer {
       static let id = "winner"
       static let displayName = "Bip"
       init() {}
       func body(context: MascotRenderContext) -> some View {
           Canvas { graphics, size in /* port the winner's draw(ctx, t, state) here */ }
       }
   }
   ```
2. In `BipMascotCatalog` (`BipMascotRenderer.swift`): add `MascotCatalogEntry(WinnerMascotRenderer.self)` to `entries` and set `defaultID = WinnerMascotRenderer.id`.
3. `swift test -Xswiftc -warnings-as-errors && swift build -c release && .build/release/BipOverlay --snapshot /tmp/bip-shots` and open `/tmp/bip-shots/mascot_states.png`.

`MascotRenderContext` gives a renderer everything per frame: `mood`, `previousMood`, `transition` (eased 0→1 pose blend), `moodAge`, `look` (smoothed unit vector toward the glowing cursor, x right, y down), `audioLevel` (smoothed mic RMS), `accent` + `accentWeights` (local cyan / cloud purple / blocked crimson crossfade), `blockedFraction` (lock countdown 1→0), `time` (seconds) and `size`. A renderer is a pure function of it: no timers, no images, no network. Several renderers can stay registered; `--mascot <id>` or `BIP_OVERLAY_MASCOT_ID` picks one for an A/B on the real desktop.

### 5.4 Mascot behavior
- Mood = `blocked` while a Crimson Lock is up, else from `status.state` (`idle`/`wake_armed`/`error` → idle, `listening`/`prefilling` → listening, `thinking`, `acting`, `speaking`, `confirm` → blocked).
- Dwell queue keeps sub-second states readable: listening 0.30 s, thinking 0.45 s, acting 0.90 s, speaking 1.2–4.5 s by line length. `blocked` and a fresh `listening` cut in instantly; new work cuts speech short after 1.2 s so the mascot stays in sync with the cursor.
- Eyes: unit vector from the mascot's center to the glowing cursor (full deflection from 360 pt), updated on every tick, so they follow the Gemini drag live. While idle with no AI cursor on screen they glance at the user's own pointer at 65 % strength.
- Bubble: transcript (`hearing`), tool badge + exact ms (`acting`), spoken line or answer card + source (`speaking`), defense line (`blocked`, crimson border, stays for the whole lock).

### 5.5 `ui.sock` contract
Unchanged for all 9 events. One additive, optional field: `status.say` (string). When the core sends `{"type":"status","state":"speaking","say":"Dark mode is on."}` the bubble shows the line verbatim. Without it (today's `core/daemon.py`) the bubble shows a result summary (`Done · Dark Mode ON`) and never an invented quote. Wiring it is one line in `core/daemon.py::_speak_line` (outside this track's write paths).

### 5.6 Flags
`--mock` (alias `--mock-overlay`), `--loop`, `--lights-out`, `--no-mascot`, `--no-bubbles`, `--no-menu-bar`, `--mascot <id>`, `--hud-pill`, `--snapshot <dir>`. Environment kill switches that need no script change: `BIP_OVERLAY_MASCOT=0`, `BIP_OVERLAY_BUBBLES=0`, `BIP_OVERLAY_MENUBAR=0`, `BIP_OVERLAY_HUD=1`, `BIP_OVERLAY_MASCOT_ID=<id>`.

The mock is still 7 beats (20.3 s) and now walks the mascot through `listening → thinking → acting → speaking → acting → blocked → acting (cloud) → speaking → idle` next to the full cursor choreography.

### 5.7 Verification (Air, Apple M5, macOS 26.6, Swift 6.4.2)
- `swift test -Xswiftc -warnings-as-errors`: **39/39 pass, 0 warnings** (17 existing untouched + 22 new). A deliberate break of two rules turns 10 tests red.
- `swift build -c release`: clean.
- `python3 scripts/check_secrets.py`: PASS (0 secrets, 0 SAST red flags).
- `BipOverlay --mock` for 24 s: no crash, empty stderr, clean exit on SIGTERM.
- CPU, release build, averaged over the run: idle 0.9 % without mascot, 3.5 % with the placeholder at 15 fps; full mock 6.6 % without, 12.4 % with. The `<2 %` idle target is not met yet: about 1.4 points are the SwiftUI frame clock itself, the rest is drawing.
- `mbp` (Swift 6.3.3, macOS 26.5 SDK), scratch copy in `/tmp/bip-overlay-check`, repo there untouched: `swift build -c release -Xswiftc -warnings-as-errors` clean, `--snapshot` renders. `swift test` cannot run there: only Command Line Tools are installed, which ship no `XCTest`.
- Not verified by eye: the open menu and the live panels on a real display (the Air's screen was locked for the whole session). The mascot sheet and the menu header were rendered offscreen and checked.

### 5.8 Open items outside this track's write paths
- `docs/PITCH_SCRIPT.md` lines 47, 68, 85, 160 and `README.md` still describe the HUD pill and `17` overlay tests.
- `core/daemon.py`: optional `say` field (§5.5).
- `scripts/sync_to_mbp.sh` to put this build on `mbp`.

