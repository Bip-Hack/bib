# BIP web panel and overlay (`buddy-ui/`)

React + Vite + TypeScript. Two surfaces, one engine connection (`usePlovEngine`, `127.0.0.1:8765`):

- **Control panel**, `http://127.0.0.1:5173`: what the app opens from the notch (Settings > Developer > Web buddy / Full HUD).
  BIP in the middle, the current answer under it, the conversation below, settings and local memory in a quiet rail.
- **Overlay**, `http://127.0.0.1:5173/?mode=overlay`: hosted in the app's transparent 380×420 floating panel
  (`app/Sources/PlovApp/BuddyPanel.swift`). Just BIP and a speech bubble; the background stays transparent and the top
  28 px are left to the native drag bar.

Design language: `design/BIP_DESIGN.md` (warm blacks, porcelain text, one light = BIP's eyes, morph never swap).

## What's in it

- **Mascot slot** (`components/BipMascot.tsx`): the "Loaf" cat render (`public/bip/loaf-body.webp`, the round-6 V2 render with
  its painted eyes removed) with BIP's eyes drawn live in SVG on top (`components/BipEyes.tsx`, poses in `bip/eyePoses.ts`).
  Engine state maps to an expression in `bip/mood.ts`: idle = deadpan (smug with the Spicy personality), listening = tall eyes,
  thinking = narrowed and sliding, approval = looking down at the card, danger = flat red bars and everything still,
  done = `^ ^`. Props are `state`, `eyeColor`, `level`, so a richer animated build can replace the internals.
- **One answer surface** (`components/Morph.tsx`) that springs between a line, an approval card and the safety hold.
  Words arrive on a cascade, a waveform in the eye colour shows while BIP listens, thinks or speaks, and a source line says
  where the answer came from (this Mac, chDB memory, or Tavily with the bytes sent).
- **Approval** (Return / Esc) and **Vonage 2FA hold** with a keypad (`components/SafetyHold.tsx`). In the built-in preview
  (no engine) the code is `281126`. With the engine and no Vonage key, the engine creates a random 6-digit sandbox code,
  prints it to its console and returns it as `sandbox_hint`.
- **Base vs BIP compare** (⌥⌘C), **online research** toggle, **ClickHouse chDB memory** (time saved, top apps, recent
  actions, "Ask BIP about today"), Teach steps, voice, personality, dry run / execute, nap, eye colour
  (Porcelain / Ice / Ember, shared with the website through `localStorage` key `bip-eye-theme`, or `?theme=`).
- **Bridge for the app**: `window.plovOverlay.pushEvent(event)` and `window.plovOverlay.runPrompt(prompt)`.

Without the engine everything still works through the built-in preview (simulated answers, approvals and the 2FA flow).

## Run and check

```bash
npm --prefix buddy-ui install
npm --prefix buddy-ui run dev        # 127.0.0.1:5173
npm --prefix buddy-ui run typecheck
npm --prefix buddy-ui test
npm --prefix buddy-ui run build
```
