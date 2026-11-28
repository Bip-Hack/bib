# `app/` — Plov macOS Desktop App (SwiftUI + AppKit)

Native macOS menu bar cursor buddy modeled cleanly after [HeyClicky](https://github.com/farzaa/clicky)'s UX pattern, rebuilt from scratch for **100% offline local inference** and upgraded Apple-grade UI.

## Responsibilities

- **Menu Bar & Floating HUD (`LSUIElement=true`)**: `NSStatusItem` + custom borderless, non-activating `NSPanel` with translucent materials, live **Base vs. Distilled** toggle pill, millisecond latency badge, and offline airplane-mode shield.
- **Cursor Overlay**: Full-screen transparent, click-through `NSPanel` joining all Spaces that glides next to the cursor, renders pointing arrows/highlight rings over target UI elements, and displays voice waveforms and concise captions.
- **Batched Accessibility Capture (`AXUIElement`)**: Fast BFS tree capture via `AXUIElementCopyMultipleAttributeValues` (33–108 ms on M1 Max, 150-node budget) with `AXEnhancedUserInterface = true` support for Chrome/Electron apps.
- **Action Execution (`CGEvent`)**: Deterministic click, type, scroll, and hotkey execution gated by the local safety/2FA verdict.
- **Global Push-to-Talk**: Listen-only `CGEvent` tap for background voice triggers without stealing focus.
- **Local Engine Client**: Talks strictly to `http://127.0.0.1:<port>` (`engine/`).

## Conventions

- All UI state updates run on `@MainActor`.
- Use `async/await` for AX capture and engine HTTP calls.
- Prefer Xcode (`Cmd+R`) over terminal `xcodebuild` when testing Accessibility/Screen Recording TCC permissions.

See [`../AGENTS.md`](../AGENTS.md) and [`../docs/FEASIBILITY.md`](../docs/FEASIBILITY.md) for contracts and benchmarks.
