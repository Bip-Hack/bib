# Plov UI & Clicky Adaptation Architecture

> Grounded audit of [`farzaa/clicky`](https://github.com/farzaa/clicky) (MIT, Swift/macOS 14.2+) mapped onto Plov's **macOS Desktop-first** architecture and verified M1 Max offline baseline (`AXUIElement` 33-108 ms · `llama-server` Qwen3.5-0.8B 239 ms / 116 tok/s · `chDB` 2.7 ms · Gradium Phonon 55 MB + Realtime API). iPhone Multipeer remote is cleanly deferred to Phase 2 / stretch.

---

## 1. `farzaa/clicky` Exact File & UI Architecture

Clicky is a menu-bar-only SwiftUI+AppKit macOS app (`LSUIElement = true`, no Dock icon, no main window, `app-sandbox = false`).

| Layer | Clicky Files | Exact Mechanism |
|---|---|---|
| **App Entry** | `leanring_buddyApp.swift` (89 L) | `@NSApplicationDelegateAdaptor(CompanionAppDelegate)` boots `MenuBarPanelManager` + `CompanionManager`, registers `SMAppService.mainApp`, initializes PostHog & Sparkle. |
| **Menu Bar Panel** | `MenuBarPanelManager.swift` (225 L), `CompanionPanelView.swift` (730 L), `DesignSystem.swift` (880 L) | `NSStatusItem` with custom drawn rotated triangle (`isTemplate = true`). Opens custom `KeyablePanel: NSPanel` (`.borderless`, `.nonactivatingPanel`, `.floating`, `320 pt` wide, `fittingSize` height, `.canJoinAllSpaces`, `.fullScreenAuxiliary`). Global `NSEvent` mouse-down monitor dismisses on outside click (0.3s delay during permission onboarding). Flat dark `#101211` palette. |
| **Cursor Buddy Overlay** | `OverlayWindow.swift` (881 L), `CompanionResponseOverlay.swift` (240 L, legacy unused) | `OverlayWindowManager` spawns one transparent click-through (`ignoresMouseEvents = true`) `OverlayWindow: NSWindow` per `NSScreen` at `.screenSaver` level (`canBecomeKey = false`). Hosts `BlueCursorView`: tracks `NSEvent.mouseLocation`, offsets `+35,+25`, switches across `Triangle` (`-35°`), `BlueCursorWaveformView` (power-reactive bars), `BlueCursorSpinnerView`, inline streaming bubble, and `BuddyNavigationMode` (`.followingCursor` -> `.navigatingToTarget` Bezier arc w/ `1.3x` swoop -> `.pointingAtTarget` bubble). |
| **Screen Capture & Pointing** | `CompanionScreenCaptureUtility.swift` (138 L), `ElementLocationDetector.swift` (390 L, legacy) | `SCShareableContent` + `SCScreenshotManager.captureImage` across all displays, excluding own bundle windows, cursor screen first, 1280px JPEG (0.8), mapped via `NSScreen.frame` (AppKit bottom-left). Claude emits `[POINT:x,y:label:screenN]` tags in text; `CompanionManager` scales screenshot pixels -> display points -> AppKit global coords. |
| **Voice Loop** | `GlobalPushToTalkShortcutMonitor.swift` (145 L), `BuddyDictationManager.swift` (890 L), `BuddyTranscriptionProvider.swift`, `AppleSpeech*`, `AssemblyAI*`, `OpenAI*`, `ElevenLabsTTSClient.swift` | Listen-only `CGEvent.tapCreate(.cgSessionEventTap, .headInsertEventTap, .listenOnly)` on `.flagsChanged`/`.keyDown`/`.keyUp` for `ctrl+option`. `AVAudioEngine` mic tap -> pluggable `BuddyTranscriptionProvider` (AssemblyAI WS default via single shared `URLSession`; `AppleSpeechTranscriptionProvider` already sets `requiresOnDeviceRecognition = true`). Audio output via `ElevenLabsTTSClient` (`eleven_flash_v2_5` MP3). |
| **Cloudflare Proxy & Deps** | `worker/src/index.ts` (142 L), `ClickyAnalytics.swift`, `Package.resolved` | 3 POST routes: `/chat` (Anthropic Messages SSE), `/tts` (ElevenLabs), `/transcribe-token` (AssemblyAI 480s token). SPM deps: `PostHog`, `Sparkle`, `PLCrashReporter`. |

**Critical macOS Gotcha from Clicky's `AGENTS.md`:** Rebuilding via ad-hoc unsigned `xcodebuild` can invalidate TCC grants; always sign consistently with your configured Apple Development signing team in Xcode/CLI.

---

## 2. Clean Adaptation Matrix for Fresh Repo (`Bip-Hack/bib`)

Build a **clean fresh macOS Desktop-first Swift/SwiftUI repo** (zero `leanring-buddy` legacy naming, zero unused 10 MB onboarding media, zero external telemetry/updater bloat). Re-implement Clicky's proven AppKit window patterns cleanly under MIT attribution.

| Component | Decision | Plov Replacement / Concrete Spec |
|---|---|---|
| `MenuBarPanelManager` (`NSStatusItem` + `KeyablePanel`) | **ADAPT** | Keep non-activating `.floating` `KeyablePanel` + outside-click dismissal; swap flat UI for Liquid Glass `PlovControlPanelView`. |
| `OverlayWindow` + `OverlayWindowManager` | **ADAPT & UPGRADE** | Keep per-`NSScreen` `.screenSaver` click-through `NSWindow`; upgrade `BlueCursorView` into `PlovOverlayCanvas` supporting Liquid Glass orb + `AXFrame` highlight rings + curved vector arrows + Border Beam. |
| `GlobalPushToTalkShortcutMonitor` + `BuddyDictationManager` | **ADAPT** | Keep listen-only `CGEvent` tap (`ctrl+option` + custom hotkeys) and `AVAudioEngine` power-level metering. |
| `AppleSpeechTranscriptionProvider` | **ADAPT (Primary Offline STT)** | Keep `SFSpeechAudioBufferRecognitionRequest` with `requiresOnDeviceRecognition = true` for zero-internet voice commands; add Gradium Realtime ASR when online. |
| `CompanionScreenCaptureUtility` | **DEFER (Optional Fallback)** | Primary sense loop uses **batched `AXUIElementCopyMultipleAttributeValues`** (33-108 ms, already trusted, zero Screen Recording TCC; set `AXEnhancedUserInterface = true` on Chrome/Electron). Keep ScreenCaptureKit behind an optional Set-of-Mark toggle. |
| `worker/`, `ClaudeAPI`, `OpenAIAPI`, `ElementLocationDetector`, `AssemblyAI*`, `ElevenLabs*`, `ClickyAnalytics`, `Sparkle`, `PLCrashReporter`, `CompanionResponseOverlay`, onboarding video/mp3/email | **DROP** | Strip all cloud proxies, pixel-guessing Vision calls, email gate, and third-party SDK bloat. |
| **NEW: Local Brain (`PlovSLMClient`)** | **BUILD** | Direct `URLSession` POST to `http://127.0.0.1:8080/v1/chat/completions` (`llama-server`, `Qwen3.5-0.8B` / `Qwen3-1.7B` Distil LoRA vs Base, `enable_thinking: false`, strict `json_schema`). Must support **both** `POST /lora-adapters` (`0.0` vs `1.0`) AND a 2-port fallback (`:8080` Base / `:8081` Distil, ~1.1 GB total RAM) if a merged GGUF is served. Returns typed `PlovAction` JSON — zero regex `[POINT:]` parsing. |
| **NEW: Hybrid Voice (`PlovTTSClient`)** | **BUILD** | Online: Gradium Realtime WebSocket (`wss://api.gradium.ai/api/speech/tts`). Offline / Airplane Mode: local Gradium Phonon (`ptts`, `phonon-31m-en` 55.1 MB Q4, sub-20 ms TTFB) via local Python daemon or `PhononTTS` Swift package. |
| **NEW: Local Telemetry (`chDB`) & 2FA** | **BUILD** | Persistent Python 3.12 daemon (`127.0.0.1:8765`) holds `chDB` (`4.5.1`, 2.7 ms MergeTree queries, avoids 5s import tax) + Vonage Verify v2 gate for risky actions (`risk == "high"`). |
| **STRETCH (Phase 2): iPhone Remote (`PlovPeerBridge`)** | **DEFER** | `MultipeerConnectivity` (`_plov-remote._tcp` / `_udp`, P2P Wi-Fi/BTLE, already verified compiling) or Safari PWA WS on `:8765`. Kept out of Phase 1 desktop critical path. |

**Unified Coordinate Contract (`ScreenCoordinateMapper`):** `AXUIElement` returns **CG global top-left** rects, while `NSScreen.frame` and `NSEvent.mouseLocation` use **AppKit global bottom-left**. Centralize one pure mapper:
- `cgRectToOverlayLocal(rect, screen)` -> `y_local = rect.origin.y - (primaryHeight - screen.frame.maxY)` (prevents multi-display & notch Y-inversion bugs).

---

## 3. Upgraded Apple-Grade UI Spec: Liquid Glass + `libraries.dev/beam`

**Aesthetic:** *Ultra-clean ambient control* inspired by [**Border Beam**](https://libraries.dev/beam) (Jakub Antalik, MIT — native SwiftUI+Metal `BorderBeamKit` & React `border-beam`). Instead of heavy cluttered chrome, when the local AI takes over, a sleek animated **Border Beam** lights up the screen perimeter / controlled window and the exact `AXFrame` target, paired with a minimal floating Liquid Glass orb and a single toggleable Stage HUD pill.

### Color & Surface Tokens
- **Glass Fill:** `NSVisualEffectView(.hudWindow, .behindWindow, .active)` + `Color.black.opacity(0.18)` + `1 pt` top-rim specular stroke (`white 0.30 -> 0.06`).
- **Type:** `SF Pro Rounded` (labels/captions) · `SF Mono` `.monospacedDigit()` (latency, tok/s, telemetry).
- **State Semantics:** Distil Active = **Cobalt-Indigo** (`#4F7CFF` / `.ocean`) · Base Comparison = **Amber** (`#FF9F0A` / `.sunset`) · 2FA Safety Freeze = **Crimson** (`#FF453A`) · Complete = **Emerald** (`#30D158`).

### Surface A: Animated Border Beam Overlay (`BorderBeamKit` in `OverlayWindow`, click-through `.screenSaver`)
Install via Xcode SPM: `.package(url: "https://github.com/Jakubantalik/Libraries.dev", branch: "main")` -> `.product(name: "BorderBeamKit", package: "Libraries.dev")` (`platforms: [.iOS(.v17), .macOS(.v14)]`, MIT).

> **Build & GPU Guardrails:**
> 1. `BeamShaders.metal` compiles into `default.metallib` via **Xcode / signed `xcodebuild`** (not bare `swift build`). Smoke-compile `BorderBeamKit` in the first 5 minutes and keep a 25-line SwiftUI `TimelineView + AngularGradient` fallback (`PlovFallbackBeam`) ready.
> 2. **Strict Restraint (Max 2 Beams):** Cap at max 2 simultaneous beams (1 active-window/perimeter + 1 target `AXFrame`, zero idle full-5K shader) so Metal GPU stays wide open for `llama-server`. Never stack beams on adjacent HUD elements, honor `accessibilityReduceMotion` on `.md`/`.line` by gating `active`, and pass explicit `borderRadius` in SwiftUI.

| Plov AI State | Target Region | `BorderBeam` SwiftUI Parameters | Visual Cue |
|---|---|---|---|
| **Idle** | None | `active: false` (`0.5s` fade-out; 0 GPU layers mounted) | Clean desktop, zero chrome |
| **Distil Active** (AI acting) | Active `AXWindow` frame or screen perimeter (`borderRadius: 18`) | `size: .md, colorVariant: .ocean, duration: 3.2, strength: 0.85, theme: .dark` | Cool cobalt-indigo beam riding screen/window edge |
| **Base Model A/B** | Active window / screen perimeter | `size: .md, colorVariant: .sunset, duration: 4.5, strength: 0.78` + `.hueRotation(.degrees(18))` | Warm amber edge unmistakably flags untrained Base 0.8B |
| **Target `AXFrame` Lock** | Exact element `AXFrame` (`+4 pt` inset) | `size: .pulseOutside, colorVariant: .ocean, borderRadius: 10, strength: 0.90, tuning: .init(glowBoost: 1.05, strokeOpacity: 1.71, innerOpacity: 1.71, bloomOpacity: 1.71)` | Outward bloom ring around exact native button/square (wraps `Color.clear`) |
| **2FA / Safety Freeze** | Screen/window perimeter (Vonage Verify pause) | `size: .pulseInner, colorVariant: .sunset, duration: 1.6, strength: 0.95, tuning: .init(glowBoost: 1.1, strokeOpacity: 1.5, innerOpacity: 1.4, bloomOpacity: 1.5)` + `.hueRotation(.degrees(-18))` | Urgent breathing crimson inward wash until 2FA approved |
| **Action Complete** | Screen/window perimeter (`1.2s` pulse -> off) | `size: .pulseInner, colorVariant: .ocean, duration: 1.4, strength: 0.90` + `.hueRotation(.degrees(-85))` | Crisp emerald confirmation flash, then fades out cleanly |

### Surface B: Liquid-Glass Buddy Orb & Curved Arrows (`OverlayWindow`)
- **Geometry:** `32x32 pt` refractive glass orb floating at cursor `(+28, +22)` via critically damped spring (`response: 0.22, dampingFraction: 0.78`), tinted to match active beam state.
- **5 Compact States:** **Idle** (subtle breathing core) -> **Listening** (`60x26 pt` frosted pill w/ 5 audio-reactive bars) -> **Thinking** (orbiting specular ring + live mono ms ticker) -> **Pointing** (0.36s Bezier swoop to target `AXFrame` + optional quadratic Bezier vector arrow w/ luminous dash flow for drags/chess moves) -> **Speaking** (edge-clamped frosted caption pill, `maxWidth: 280 pt`, auto-fades 3.5s post-Gradium TTS).

#### Teach Mode drawing (`TeachOverlayViews.swift`)
- **Beat choreography:** each spoken beat draws in a fixed order, set once in `REVEAL_DELAY_MS` (`engine/teach.py`) and mirrored by `OverlayAnnotation.defaultRevealDelayMs(for:)`. Order: arrow `0 ms` (0.46s strong ease-out draw-on, the head rides the drawing tip along the curve), spotlight `140 ms`, ring `220 ms` (drawn once the arrow lands), step badge `320 ms`.
- **Focus:** a soft `18%` black dim with a rounded cut-out frames the active step. The cut-out glides between steps and the dim fades out when the guide completes.
- **Light and dark screens:** every coloured stroke sits on a thin dark casing (`black 32%`, +2.2 pt wide). The casing is invisible on dark apps and gives a crisp edge on white documents. State colours are unchanged (BIP's warm light for the active step, emerald when done, amber, crimson).
- **GPU:** glows are filter-free stacked strokes. Only opacity breathes, through SwiftUI animation, not a per-frame body. The one `TimelineView` left is the small comet on the active arrow, with no blur or shadow. The single-target focus ripple runs at 30 fps without blur. Teach drawing adds no `BorderBeamView`, so the 2-beam cap holds.
- **Reduce Motion:** no draw-on, breathing, comet or gliding. Drawings appear in place, and the dim only fades.
- **Badges:** they rest at scale `1.0` so the text stays pixel-crisp. Status changes cross-fade, and the number turns into a checkmark.

### Surface C: Floating Stage HUD Pill (`StageHUDPanel`, interactive `.floating`, toggle `⌥⌘H`)
Minimal draggable non-activating `~390x38 pt` translucent capsule (`ignoresMouseEvents = false`) built for **back-row stage legibility**:
```text
[ ✈ 100% OFFLINE ]  │  ( Base 0.8B | ✦ Distil )  │  ● 239 ms · 116 t/s  │  🎙
```
1. **Offline Airplane-Mode Shield:** Live `NWPathMonitor` — flips to glowing emerald (`#30D158`) with `airplane` + `checkmark.shield.fill` (`"100% OFFLINE · METAL"`) the instant Wi-Fi drops.
2. **Base-vs-Distil Toggle Pill (`⌥⌘M`):** Hot-swaps `llama-server` LoRA scale (`POST /lora-adapters` `0.0` vs `1.0`, **0 ms reload, 0 extra RAM**) — or routes between `:8080` Base / `:8081` Distil if serving a merged GGUF — and flips Border Beam + orb live between **Amber (Base)** and **Cobalt-Indigo (Distil)**.
3. **Live Latency Badge (`tabularNums`):** `239 ms` (`<300` green / `300-700` amber / `>700` coral); click reveals `AX 42ms · SLM 184ms · chDB 3ms · TTS 18ms`.

### Surface D: Menu Bar Control Panel (`PlovControlPanelView`, `340 pt` wide)
Ultra-clean Apple Control Center cards inside `KeyablePanel`: **Header** (emblem, Offline Shield, `llama-server` status, quit) · **Engine & Skill Card** (Base/Distil toggle, skill cartridge picker, active GGUF) · **Voice & Guard Card** (`⌃⌥` keycaps, Phonon 55MB vs Gradium Realtime, Vonage 2FA toggle) · **Live `chDB` Telemetry Strip** (Base-vs-Distil JSON accuracy % + avg ms in 2.7 ms) · **Collapsible Permissions** (Accessibility + Mic; Screen Recording optional).

### Surface E: Matching React Landing Page (`web/`, `npm install border-beam`)
Mirror the exact desktop visual language on the Plov landing page (`border-beam`, MIT, zero deps, React 18+; add `"use client"` in Next.js App Router, explicit `theme="dark"`, and `prefers-reduced-motion` guard):
- **Hero Stage Demo Frame:** `<BorderBeam size="md" colorVariant="ocean" strength={0.85} active={!reduced}>` around the macOS demo player / interactive preview.
- **Interactive Base-vs-Distil Card:** Switch `colorVariant={mode === "distil" ? "ocean" : "sunset"}` on toggle so web visitors feel the exact same desktop beam transition.
- **Primary CTA / Command Input:** `<BorderBeam size="pulse-inner" colorVariant="ocean" strength={0.75}>` on primary CTA button; `<BorderBeam size="line" colorVariant="mono" active={isRunning}>` on any live prompt bar.

---

## 4. Window & Module Ownership Blueprint (Parallel Build Ready)

```text
app/Plov/         (macOS Desktop-first SwiftUI + AppKit target)
├── App/          PlovApp.swift, AppDelegate.swift, MenuBarPanelManager.swift, StageHUDPanelManager.swift
├── Overlay/      OverlayWindow.swift, PlovOverlayCanvas.swift, PlovBorderBeamOverlay.swift (BorderBeamKit + fallback), PlovBuddyOrbView.swift, VectorArrowView.swift
├── UI/           GlassSurface.swift, DesignTokens.swift, PlovControlPanelView.swift, StageHUDView.swift
├── Core/         PlovCoordinator.swift, ScreenCoordinateMapper.swift, AXTreeScanner.swift, CGEventExecutor.swift
├── Voice/        GlobalPushToTalkMonitor.swift, AudioMeter.swift, AppleOfflineSTT.swift, PlovTTSClient.swift
└── Network/      PlovSLMClient.swift (llama-server + /lora-adapters or 2-port fallback), ChDBClient.swift (localhost:8765)
# Phase 2 / Stretch: app/PlovRemote/ (iOS MultipeerConnectivity companion)
```
