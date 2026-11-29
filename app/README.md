# `app/` — Bib macOS Desktop Shell (Swift 6 + AppKit + SwiftUI)

Clean, zero-Xcode-conflict Swift Package (`macOS 14+`, Swift 6) inspired by [farzaa/clicky](https://github.com/farzaa/clicky) (MIT) and [libraries.dev/beam](https://libraries.dev/beam) (MIT).

It runs as a lightweight menu-bar (`LSUIElement` / `.accessory`) desktop shell with three transparent native layers:

0. **Bib's Notch (default home, `Notch/`)** - a black notch welded to any screen edge or joined to the MacBook's hardware notch, adapted from [vinzdg/codenotch](https://github.com/vinzdg/codenotch) (MIT). It folds to a small tab, peeks on hover with a hint card, shows the live voice stage (listening waveform from the mic, thinking, speaking waveform, Clear pill) and docks the plan-preview approval card (`THE PLAN` / `YOU'LL GET` / `Do it · Adjust · No`). Click it to open the glass panel out of the notch; drag it to any edge of any display (placement is remembered). `PLOV_DOCK_MODE=floating` restores the floating panel. `PLOV_NOTCH_PROOF_DIR=<dir>` writes a snapshot of every edge and state.
1. **Floating `BuddyPanel` (optional, `PLOV_DOCK_MODE=floating`, `NSPanel`, `.floating`, `.nonactivatingPanel`, draggable)** — hosts a transparent `WKWebView` (`drawsBackground = false`) pointing at `http://127.0.0.1:5173/?mode=overlay` (the `buddy-ui` overlay with the BIP mascot), with a native fallback card and automatic 3-second reconnect whenever `buddy-ui` is not yet running.
2. **Per-`NSScreen` Click-Through `OverlayWindow` (`.screenSaver`, `ignoresMouseEvents = true`)** — subscribes to `ws://127.0.0.1:8765/ws` (`URLSessionWebSocketTask`) and draws the target `AXFrame` highlight, Teach Mode arrows, rings and numbered badges, the lasso stroke, the Base vs Bib compare markers and the flying cursor buddy. The shader-free `TimelineView + AngularGradient` border beam now appears only for the crimson safety freeze; the notch is the signal for listening, thinking and done.

Two more surfaces sit next to these:

- **Glass answer panel** (`BibGlassPanelController.swift`): typed questions and longer answers, approvals and the safety hold open attached to the notch; short spoken answers drop out of the notch itself.
- **Settings window** (`BibSettingsWindowController.swift`, `⌘,`): General, Voice, Models, Personality, Safety, Privacy & Partners, History and Info tabs. Preferences live in `UserDefaults`, Cloud Brain keys in the Keychain (`BibKeychainStore.swift`), and the app pushes the active configuration to `POST /api/settings`.
- **Dictation** (`Dictation*.swift`): hold Right `⌥` to dictate into any app with a local `whisper.cpp` `ggml-large-v3-turbo` model (`whisper-server`, falling back to `whisper-cli`; `brew install whisper-cpp`). The model downloads once from the menu bar.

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

Run unit tests (event decoding, coordinate mapping, notch docking, settings, glass panel, push-to-talk, dictation, Teach and lasso overlays):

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
| Talk to Bib | hold `⌥Space` | The notch opens into a listening pill with BIP's eyes following the mic level; the live transcript fills the question, then Bib's answer streams in while it speaks |
| Dictate | hold Right `⌥` | Local Whisper dictation into the focused app (hotkey selectable in the menu: Right `⌥`, Fn, Right `⌘`, `⌥D`, `⌃⇧Space`) |
| Circle it, ask about it | hold `⌃⌥` and draw | Spatial lasso; `⌥⌘L` previews it |
| Compare Mode: Base vs Bib | `⌥⌘C` | Runs each command on the base and the trained model and draws both answers |
| Voice Output on / off | `⌥⌘V` | Toggles spoken replies |
| Spicy / Clean | `⌥⌘S` | Toggles the persona tone |
| Open BIP's Notch | `⌥⌘N` | Opens the notch deck |
| Preview Teach Mode | `⌥⌘T` | Offline Teach Mode guide preview |
| Preview Glass Panel | `⌥⌘G` | Offline scripted voice turn (listen → think → answer while speaking), no engine or mic needed |
| Toggle Floating Buddy | `⌥⌘B` | Show / hide the floating `BuddyPanel` |
| Cycle Demo BorderBeam Preview | `⌥⌘D` | Cycles the beam states (active, base, crimson freeze, done, idle) |
| Settings | `⌘,` | Opens the native Settings window |
| Open Full HUD in Browser | `⌥⌘H` | Opens `http://127.0.0.1:5173` in your default browser |
| Reload Buddy Overlay | `⌥⌘R` | Forces a fresh reload of `http://127.0.0.1:5173/?mode=overlay` |
| Reset Buddy Position | Menu bar | Snaps `BuddyPanel` back to the bottom-right corner |
| Quit Bib | `⌘Q` | Cleanly closes overlays, WebSocket, and menu bar item |

`⌥Space` (push-to-talk) and `⌥⌘P` (command bar) are registered system hotkeys (`CarbonHotKeys.swift`), so they work without Accessibility permission.
The other global shortcuts use `NSEvent` monitors, which need Accessibility permission while another app is focused; Bib already needs that permission for `AXUIElement` capture.
Push-to-talk, the command bar and dictation hotkeys can be rebound in Settings.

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
| `PLOV_DOCK_MODE` | notch | `floating` restores the floating `BuddyPanel` instead of the notch |
| `PLOV_SIMULATE_NOTCH` | unset | Draws a simulated hardware notch on Macs without one (also in the menu as Simulate Notch) |
| `PLOV_NOTCH_PROOF_DIR` | unset | Writes a snapshot of every notch edge and state to the directory |
| `BIB_OPEN_SETTINGS` | unset | Opens the Settings window on launch at the named tab (for example `general`) |
| `BIB_WHISPER_MODEL` / `PLOV_WHISPER_MODEL` | auto | Path to a `ggml-large-v3-turbo` model for dictation |
| `BIB_WHISPER_SERVER_BIN`, `BIB_WHISPER_BIN` / `PLOV_WHISPER_BIN` | Homebrew | `whisper-server` and `whisper-cli` binaries for dictation |
| `PLOV_CODESIGN_IDENTITY` | `-` (ad-hoc) | Signing identity used by `make-bundle.sh` |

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
│   ├── PlovCore/                        # Platform-free models: events, settings, dictation settings,
│   │                                    # glass panel model, BIP moods, coordinate mapper
│   └── PlovApp/
│       ├── PlovAppMain.swift            # @main LSUIElement entry + AppDelegate
│       ├── PlovAppState.swift           # @Observable state + demo preview cycler
│       ├── PlovEngineClient.swift       # WebSocket client with backoff reconnect
│       ├── PlovEngineHTTPClient.swift   # /api/command, approvals, settings
│       ├── MenuBarController.swift      # NSStatusItem, menu, global hotkeys
│       ├── CarbonHotKeys.swift          # Registered ⌥Space / ⌥⌘P hotkeys (no Accessibility needed)
│       ├── Notch/                       # The notch: window, shape, voice stage, plan card, proof runner
│       ├── BibGlassPanel*.swift         # Glass answer panel attached to the notch
│       ├── BibSettings*.swift           # Settings window and store
│       ├── BibKeychainStore.swift       # Cloud Brain keys in the macOS Keychain
│       ├── Bip*.swift                   # BIP eyes, theme, notch settings card, snapshot tool
│       ├── Dictation*.swift             # Local Whisper dictation (capture, engine, models, HUD, history)
│       ├── SpeechInputController.swift  # Push-to-talk capture + on-device STT
│       ├── OverlayWindow.swift          # Per-NSScreen click-through .screenSaver NSWindow
│       ├── OverlayCanvasView.swift      # Target highlight, Teach, compare and flying-buddy layers
│       ├── TeachOverlayViews.swift      # Arrows, rings, spotlights, numbered badges
│       ├── LassoOverlayView.swift       # Spatial lasso stroke
│       ├── CompareOverlayViews.swift    # Base vs Bib markers and scoreboard
│       ├── BorderBeamView.swift         # Shader-free beam, used for the safety freeze
│       └── BuddyPanel.swift             # Optional floating NSPanel + WKWebView
└── Tests/
    └── PlovCoreTests/                   # Swift Testing coverage for PlovCore
```
