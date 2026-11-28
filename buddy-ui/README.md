# Plov Buddy UI (`buddy-ui/`)

React + Vite + TypeScript companion UI for Plov, combining [`bot-avatars`](https://libraries.dev/bots) and [`border-beam`](https://libraries.dev/beam).

## Features

- **Animated Plov Character (`bot-avatars`)**: Plush `fabric` shading, `mouth` face, pointer-tracking eyes, click-hop, active spin `whirl`, and `default` / `working` / `sleeping` states.
- **Live Outfit Customizer**: 4 one-click presets (**Plush King**, **Cyber Hacker**, **Cozy Dev**, **Grandmaster**) plus individual toggles for shape, shading, hat, glasses, headphones, bow tie, mouth, and body color (persisted in `localStorage`).
- **State-Coded `BorderBeam`**: Wraps both the active buddy card and the full-viewport edge when the local AI operates:
  - **Ocean / Cyan**: Local Distil AI active
  - **Amber / Gold**: Base 0.8B compare mode
  - **Crimson (`pulse-inner`)**: Safety / 2FA freeze with inline Approve / Cancel controls
  - **Emerald (`pulse-inner`)**: Action complete confirmation flash
- **Local Engine + Graceful Preview Fallback**: Connects to `ws://127.0.0.1:8765/ws` and `POST http://127.0.0.1:8765/api/command`, and seamlessly falls back to interactive local simulation when the engine is offline.
- **Dual Modes**:
  - Full Browser Preview: `http://127.0.0.1:5173`
  - Transparent macOS `WKWebView` `NSPanel` Mode: `http://127.0.0.1:5173/?mode=overlay`

## Quickstart

```bash
cd buddy-ui
npm install
npm run dev
```

Build & typecheck:

```bash
npm run build
```
