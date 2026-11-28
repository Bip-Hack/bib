# `web/` — Plov Landing Page

Apple-grade dark-obsidian landing page and interactive benchmark showcase for **Plov**, built with React 19, Vite, TypeScript, Tailwind CSS, and Libraries.dev's [`bot-avatars`](https://libraries.dev/bots.html) + [`border-beam`](https://libraries.dev/beam).

## Sections

1. **Interactive Hero** — Features Plovik's default fluffy white furry **Ghost** buddy (`PlovGhostBuddy` wrapping [`bot-avatars`](https://libraries.dev/bots) MIT `type="ghost"`, `shading="fabric"`, `face="eyes"`) with cursor-tracking dark oval eyes, interactive posture pills (`Idle Float`, `Thinking`, `Point / Fly`, `Happy`, `2FA Alert`), click-hop, `whirl` spin toggle, and a 1-click **Companion & F13 Vector Buddy Switcher** (`Plovik Ghost`, `Plush King`, `Cyber Hacker`, `Cozy Dev`, `Grandmaster`, plus custom 100×100 SVG `path` silhouettes for **Berlin Bear** and **Chess Knight**).
2. **Cloud vs. Plov Local Speed Race** — Interactive 4-step macOS workflow benchmark backed by Apple M1 Max measurements (`AXUIElement` 33–70 ms, `Qwen3.5-0.8B` Metal 150–240 ms, `chDB` 2.7 ms, `Phonon` TTS <50 ms = ~240–350 ms/step vs. ~3,000 ms/step cloud VLM loop).
3. **Crimson Safety Freeze & Vonage 2FA Preview** — Interactive `Delete Folder` destructive trap that flips the window's `BorderBeam` to pulsing Crimson, freezes cursor `CGEvent` execution, and presents the Vonage Verify v2 2FA circuit-breaker.
4. **Architecture & 6-Partner Strip** — Local `127.0.0.1` loopback topology across **Distil Labs**, **F13**, **ClickHouse (`chDB`)**, **Gradium**, **Vonage**, and **Aikido Security**.
5. **3-Command Quickstart Footer** — Copy-paste commands (`./start-sample.sh` and `swift run --package-path app PlovApp`) + repository link (`https://github.com/Plov-hack/plov`).

## Local Development & Verification

```bash
npm --prefix web install
npm --prefix web run typecheck
npm --prefix web run build
npm --prefix web run dev
```

## Deployment

Includes [`vercel.json`](vercel.json) configured for zero-config static Vite SPA deployment (`dist/`). Keep personal contact details strictly out of all public web pages.
