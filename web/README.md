# `web/`: the BIP landing page

The browser viewport is a Mac screen and the notch at the top is BIP. Hold `⌥ Space` (or press and hold the key caps; tap on phones) and the notch melts into a listening pill, types the question, thinks, drops a liquid droplet that travels down the page, sharpens into a pointer on the Dark appearance in a mock System Settings window, grows a reply, and flows back into the notch.

React 19, Vite, TypeScript, Tailwind 4. No 3D library yet: BIP in the notch is one WebGL2 fragment shader.

## Sections

1. **Hero**: headline, hold-to-ask key caps, mock System Settings (click Dark yourself afterwards).
2. **Meet BIP**: stage for the 3D object (see below), with the chosen render as poster.
3. **It points**: Teach mode in a mock Mail window. Three steps (ring, spotlight, arrow, numbered badges); the droplet points at each, and steps advance as you click.
4. **It asks first / Risky things stop cold**: pinned scroll. The notch flows into an Approval Card (`↵` / `esc`), then the danger case freezes the page with a crimson screen rim and a one-time-code gate (demo code `482 916`).
5. **Offline**: a Wi-Fi switch you flip (menu-bar icon follows), the README's offline check, the local loop with honest partner roles, feasibility latencies labelled as measured on an M1 Max.
6. **Voice**: spicy vs clean lines; the notch goes smug, or flat and serious for destructive asks.
7. **Install + close**: commands from the repo README.

## BIP, the creature (`src/bip/`)

Self-contained, so the final mascot form can be swapped without touching sections.

| File | What |
|---|---|
| `shader.ts` | SDF fragment shader: notch, pill, card, droplet and label are one smooth-union field (real metaball split/merge); eyes with heavy flat upper lids; hairline rim; contact shadow |
| `moods.ts` | Eye vocabulary as poses: idle (deadpan half-lidded), listening, thinking, pointing, speaking, smug, approval, danger, happy, serious, sleepy |
| `engine.ts` | Springs between poses, lid blinks, cursor saccades, mood arbitration, droplet choreography |
| `themes.ts` | Eye light: Porcelain (default), Ice, Ember. `?theme=porcelain\|ice\|ember`, persisted in localStorage |
| `BipNotch.tsx` | Mounts the canvas and label overlay; CSS fallback without WebGL2 |

```ts
import { bip } from './bip';
bip.request('owner', 'listening');      // most recent live request wins
bip.release('owner');
await bip.pointAt(() => el.getBoundingClientRect(), { label: 'That one.' }, 'owner');
await bip.recall('owner');
bip.celebrate();                        // ^ ^ and a hop
```

`prefers-reduced-motion`: no idle motion, morphs snap in about 150 ms, the droplet appears at its target instead of travelling.

## 3D object slot

`src/components/BipObject.tsx` renders `.meet-stage` with an empty `[data-bip3d-slot]` over the poster (`public/bip/bip-object.webp`, the chosen round-3 render). Mount `createBip(slot)` from `design/bip3d` there and set `data-live="true"` on `.meet-stage` to fade the poster out.

## Develop

```bash
npm --prefix web install
npm --prefix web run dev     # http://127.0.0.1:5174
npm --prefix web run build   # typecheck + build
```

Fonts are self-hosted in `public/fonts` (General Sans and Switzer from Fontshare, Fragment Mono from Google Fonts). `vercel.json` serves the static build.
