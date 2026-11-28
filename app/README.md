# `app/` — Bib macOS Desktop Shell (Swift 6 + AppKit + SwiftUI)

Clean, zero-Xcode-conflict Swift Package (`macOS 14+`, Swift 6) inspired by [farzaa/clicky](https://github.com/farzaa/clicky) (MIT) and [libraries.dev/beam](https://libraries.dev/beam) (MIT).

It runs as a lightweight menu-bar (`LSUIElement` / `.accessory`) desktop shell with three transparent native layers:

0. **Bib's Notch (default home, `Notch/`)** - a black notch welded to any screen edge or joined to the MacBook's hardware notch, adapted from [vinzdg/codenotch](https://github.com/vinzdg/codenotch) (MIT). It folds to a small tab, peeks on hover with a hint card, shows the live voice stage (listening waveform from the mic, thinking, speaking waveform, Clear pill) and docks the plan-preview approval card (`THE PLAN` / `YOU'LL GET` / `Do it · Adjust · No`). Click it to open the glass panel out of the notch; drag it to any edge of any display (placement is remembered). `PLOV_DOCK_MODE=floating` restores the floating panel. `PLOV_NOTCH_PROOF_DIR=<dir>` writes a snapshot of every edge and state.
1. **Floating `BuddyPanel` (optional, `NSPanel`, `.floating`, `.nonactivatingPanel`, draggable)** — hosts a transparent `WKWebView` (`drawsBackground = false`) pointing at `http://127.0.0.1:5173/?mode=overlay` (`buddy-ui` with `bot-avatars` + `border-beam`), with a clean native glass fallback card and automatic 3-second reconnect whenever `buddy-ui` is not yet running.
2. **Per-`NSScreen` Click-Through `OverlayWindow` (`.screenSaver`, `ignoresMouseEvents = true`)** — subscribes to `ws://127.0.0.1:8765/ws` (`URLSessionWebSocketTask`) and renders a 60fps shader-free SwiftUI `TimelineView + AngularGradient` **Border Beam** around the active screen/window plus a glowing target `AXFrame` highlight box, native SwiftUI fluffy white **Ghost** buddy (`PlovGhostBuddyView`, mirroring [`libraries.dev/bots`](https://libraries.dev/bots) MIT aesthetic across the MacBook notch, fallback card, and `AXFrame` pointer), and floating action caption.

---

## Quick Start

From the repository root:

```bash
app/make-bundle.sh            # swift build + package + ad-hoc sign app/.build/Bib.app
open app/.build/Bib.app
```

`./start-sample.sh` does this automatically.
Bib must run as `Bib.app` launched through `open` for voice: macOS only shows the Microphone and Speech Recognition prompts to an app bundle.
A bare `swift run PlovApp` is attributed to the launching terminal, so the prompt never appears and Bib shows a "Bib can't hear you yet" banner instead.
Set `PLOV_CODESIGN_IDENTITY` to a local signing identity to keep the Microphone grant across code changes (ad-hoc signatures change with every rebuild).

Run unit tests (coordinate mapping + WebSocket event decoding):

```bash
cd app
swift test
```

> **Tip:** You can launch `PlovApp` even before starting `engine/` or `buddy-ui/`. Use the menu bar icon (or `⌥⌘D`) to cycle through all live BorderBeam preview states immediately, and the floating `WKWebView` + WebSocket listener will attach automatically as soon as `:5173` and `:8765` come up.

---

## Menu Bar Actions & Global Shortcuts

| Action | Shortcut | Behavior |
|---|---|---|
| Ask Bib (Live Loop) | tap `⌥Space` / `⌥⌘P` | Captures frontmost app PID and opens the type-to-Bib glass bar; the bar morphs into the glass answer panel (question bubble, answer on glass, follow-ups). Actions show inline **Do it** (`↵`) / **Nah** (`⎋`) before `AXPress` |
| Talk to Bib | hold `⌥Space` | Screen-edge glow flows into the glass panel; the live transcript fills the question bubble and the bottom-edge waveform follows your voice, then Bib's answer streams in while it speaks |
| Preview Glass Panel | `⌥⌘G` | Offline scripted voice turn (listen → think → answer while speaking), no engine or mic needed |
| Toggle Floating Buddy | `⌥⌘B` | Show / hide the floating `BuddyPanel` |
| Cycle Demo BorderBeam Preview | `⌥⌘D` | Cycles **Ocean (Active)** → **Amber (Base)** → **Crimson (2FA Freeze)** → **Emerald (Complete)** → **Idle** |
| Open Full HUD in Browser | `⌥⌘H` | Opens `http://127.0.0.1:5173` in your default browser |
| Reload Buddy Overlay | `⌥⌘R` | Forces a fresh reload of `http://127.0.0.1:5173/?mode=overlay` |
| Reset Buddy Position | Menu bar | Snaps `BuddyPanel` back to the bottom-right corner |
| Quit Bib | `⌘Q` | Cleanly closes overlays, WebSocket, and menu bar item |

*(Global shortcuts while another app is focused require macOS Accessibility permission, which Bib already uses for `AXUIElement` capture.)*

---

## Environment Overrides

| Variable | Default | Purpose |
|---|---|---|
| `PLOV_ENGINE_URL` | `http://127.0.0.1:8765` | Local engine HTTP base URL for `/api/command` and approvals `/api/actions/{id}/approve|cancel` |
| `PLOV_UI_BASE_URL` | `http://127.0.0.1:5173` | Base URL opened by **Open Full HUD** |
| `PLOV_UI_URL` | `http://127.0.0.1:5173/?mode=overlay` | Transparent `WKWebView` URL loaded inside `BuddyPanel` |
| `PLOV_WS_URL` | `ws://127.0.0.1:8765/ws` | Local engine WebSocket stream |
| `BIB_PANEL_DEMO` | unset | `voice`, `typed` or `approval`: plays that offline glass panel scenario on launch (design review, recordings) |
| `BIB_PANEL_ASK` | unset | Types the given question into the glass panel on launch and asks the real engine (pipe-separated follow-ups are asked in turn) |

---

## WebSocket Event Contract (`ws://127.0.0.1:8765/ws`)

`PlovCore.PlovEvent` decodes live JSON frames broadcast by `engine/server.py`:

```json
{
  "state": "working",
  "beam": "active",
  "action": "click",
  "target_rect": { "x": 420, "y": 180, "w": 160, "h": 40 },
  "window_rect": { "x": 40, "y": 40, "w": 1200, "h": 800 },
  "latency_ms": 239,
  "speech": "Clicking Search bar",
  "model": "qwen3.5-0.8b-distil"
}
```

- **`beam` states**: `idle` (0 layers mounted), `active` (Ocean cobalt-indigo), `base` (Amber A/B compare), `alert` (Crimson 2FA safety freeze), `done` (Emerald confirmation pulse with automatic 1.6s fade-out).
- **Coordinates**: `target_rect` and `window_rect` use CoreGraphics / `AXUIElement` global top-left coordinates; `ScreenCoordinateMapper` converts them onto each attached `NSScreen`'s local SwiftUI frame.

---

## Architecture

```text
app/
├── Package.swift
├── Sources/
│   ├── PlovCore/
│   │   ├── PlovEvent.swift              # Sendable event & BeamMode wire schema
│   │   └── ScreenCoordinateMapper.swift # CG top-left <-> per-NSScreen SwiftUI mapper
│   └── PlovApp/
│       ├── PlovAppMain.swift            # @main LSUIElement entry + AppDelegate
│       ├── PlovAppState.swift           # @Observable state + Demo preview cycler
│       ├── PlovEngineClient.swift       # URLSessionWebSocketTask w/ backoff reconnect
│       ├── MenuBarController.swift      # NSStatusItem + NSMenu + global hotkeys
│       ├── BuddyPanel.swift             # Floating NSPanel + transparent WKWebView + fallback
│       ├── SpeechInputController.swift  # Push-to-talk capture + on-device STT (nonisolated audio callbacks)
│       ├── VoiceInputViews.swift        # Live listening meter + mic/speech permission banner
│       ├── OverlayWindow.swift          # Per-NSScreen click-through .screenSaver NSWindow
│       ├── BorderBeamView.swift         # 60fps shader-free TimelineView + AngularGradient beam
│       └── OverlayCanvasView.swift      # Perimeter/window beam + target AXFrame highlight
└── Tests/
    └── PlovCoreTests/
        └── PlovCoreTests.swift          # Swift Testing coverage for mapper & JSON decoding
```
