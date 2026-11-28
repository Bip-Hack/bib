# Plov Buddy UI (`buddy-ui/`)

React + Vite + TypeScript companion UI for Plov, combining [`bot-avatars`](https://libraries.dev/bots), [`border-beam`](https://libraries.dev/beam), **F13 native SVG-to-3D buddy generation**, and minimal partner HUD controls.

## Features

- **Animated Plov Character (`bot-avatars`)**: Plush `fabric` shading, `mouth` face, pointer-tracking eyes, click-hop, active spin `whirl`, and `default` / `working` / `sleeping` states.
- **F13 Native SVG -> 3D `BotAvatar` Generator (`src/f13/`)**:
  - `svgNormalize.ts` extracts the primary `<path d="...">` from raw SVG output or path data and normalizes coordinates into the `100×100` body box centered on `(50, 50)`.
  - `f13Client.ts` connects to `VITE_F13_API_URL` + `VITE_F13_API_KEY` when configured, ships **5 built-in crisp local vector silhouettes** (*Berlin Bear*, *Chess Knight*, *Cyber Fox*, *Lightning Bolt*, *Rocket*), and caches every summoned buddy in `localStorage` (`plov.f13.buddies`) for 100% Airplane Mode playback.
  - **F13 Vector Summon** tab inside `OutfitPopover.tsx` with prompt input, 1-click silhouettes, live `100×100` SVG preview, *Cached for Offline* badge, and instant 3D plush `<BotAvatar path={...} />` live swap.
- **Minimal Partner Controls**:
  - **ClickHouse `chDB` Live Stats Pill & Popover**: Polls `GET /api/stats` (with local fallback) comparing `chDB` `p50 ms` vs. `3,000 ms` cloud baseline, `speedup_x`, `0 bytes cloud`, and blocked high-risk count.
  - **Gradium Voice Pill**: Toggles `Offline Phonon` vs. `Online Realtime` via `POST /api/voice/mode` plus mute/unmute control.
  - **Vonage 2FA Verification Modal**: Triggered on Crimson `BorderBeam` safety holds (`requires_confirmation` / `beam: "alert"`), providing 1-click **Start Vonage 2FA** (`POST /api/2fa/start`), 6-digit OTP verification (`POST /api/2fa/verify`), and Cancel.
- **Dual Modes**:
  - Full Browser Stage: `http://127.0.0.1:5173`
  - Transparent macOS `WKWebView` `BuddyPanel` (`380×420`): `http://127.0.0.1:5173/?mode=overlay`

## Quickstart

```bash
npm --prefix buddy-ui install
npm --prefix buddy-ui run dev
```

Verify unit tests, types, and production bundle:

```bash
npm --prefix buddy-ui test
npm --prefix buddy-ui run typecheck
npm --prefix buddy-ui run build
```
