# BIP — Design Language

The product is **BIP** (all caps in the wordmark and in prose). Not Bib, not Plov, not Bip.
This file is the single source of truth for the website (`web/`), the notch + HUD (`app/`) and the overlay (`buddy-ui/`).

## The one idea

**The notch is BIP.** BIP is made of the same black as the MacBook notch. When BIP is idle, the notch looks like hardware. When you talk to it, two eyes open inside the black, the notch *melts* downward like a liquid drop, stretches into a pill that listens, and when it needs to show you something a droplet detaches, slides down the screen and becomes the pointer. Then it flows back up and the notch is hardware again.

Everything else is disciplined around that: one liquid black material, one light (BIP's eyes), one motion verb (morph).

## The mascot (chosen 2026-11-28)

"The Object": a palm-sized Space Black aluminum squircle pebble with a flush black smoked-glass face and a notch-shaped dip machined into its top edge. Warm-white eyes glow behind the glass with heavy flat upper lids: dry, deadpan, quietly smug. Never a toy. Master image: `bip-mascot/round3/1-hero.png` (outside the repo). Live real-time 3D build: [`design/bip3d/bip3d.js`](bip3d/bip3d.js) (three.js, `createBip(el)`; prototype `design/bip3d/index.html`). In the notch only the glass face shows (black glass = notch), with the same eyes.

## Mascot rules

1. **Survives at 32 px inside a black pill.** Identity = two vertical capsule eyes glowing in black. If it doesn't read as BIP at notch size, it's wrong.
2. **Eyes do all the acting.** No mouth, no limbs. Emotion = eye shape (capsule height, squash, tilt, gap), position (saccades toward the cursor/target), blink, and body squash/stretch.
3. **Built from parametric shapes, not pictures.** BIP must be renderable live in code (SVG/WebGL on web, SwiftUI Canvas/Metal on the Mac) so it can morph into the notch, a pointer, a ring, a waveform. A raster mascot can't morph; that's why the forms stay simple.
4. **"Bip" sounds small and quick** (short *i*, plosive *b/p*): BIP moves fast and crisp, small overshoot, never wobbly-slow. Kiki more than bouba, but rounded.
5. **One material:** liquid black glass with a hairline light rim. Eye light carries the theme color.

### Eye vocabulary (shared by web + app)
| State | Eyes | Body |
|---|---|---|
| idle | 2 capsules, slow blink every 3–6 s (random), drift toward cursor | at rest, 1–2% breathing |
| listening | eyes taller + brighter, follow voice level | notch stretches wide into a pill, live waveform between eyes |
| thinking | eyes narrow to half-height, slide left↔right together | slow inner shimmer travels along rim |
| pointing | eyes look at target | droplet detaches (metaball split), travels, tip sharpens into a pointer |
| speaking | eyes pulse with syllables | pill breathes with audio envelope |
| approval | eyes look at the card | card morphs out of the pill (shared element) |
| danger / 2FA | eyes become flat horizontal bars, red | everything freezes; rim turns crimson; no idle motion at all |
| done / happy | eyes curve into `^ ^` arcs, one quick hop | droplet merges back into the notch |

## Color

Dark only. Warm-neutral blacks (never blue-grey), porcelain text, one light.

| Token | Value | Use |
|---|---|---|
| `--ink-0` | `#050506` | page / notch black |
| `--ink-1` | `#0C0C0F` | raised surface |
| `--ink-2` | `#141418` | cards, inputs |
| `--line` | `rgba(255,255,255,0.07)` | hairlines |
| `--line-strong` | `rgba(255,255,255,0.14)` | focused hairlines |
| `--bone` | `#F2EFE8` | primary text |
| `--mute` | `#8E8B85` | secondary text |
| `--faint` | `#55534F` | tertiary / disabled |
| `--think` | `#FFB547` | thinking |
| `--danger` | `#FF3B4A` | destructive / freeze |
| `--ok` | `#5BF2A6` | success |

**BIP's eye light (theme, user-selectable — "pick BIP's eye color"):**
| Theme | core | glow | note |
|---|---|---|---|
| **Porcelain** (default) | `#FFF4E6` | warm white `#FFE7C8` | premium, calm, reads as light behind glass |
| **Ice** | `#E6FAFF` | `#4FD8FF` | cool, technical |
| **Ember** | `#FFE2C7` | `#FF7A3D` | warm accent (founder disliked orange as default) |

Rules: the eye color is the *only* saturated color on screen in calm states. No gradient backgrounds, no purple-blue hero glow, no glassmorphism cards stacked on gradients. Light comes from BIP.

## Type

- Display + UI: a tight neo-grotesk with character (web: `Geist`-free; pick from Satoshi / General Sans / Switzer / Inter Display-free set — no Inter, no Space Grotesk). Mac app: SF Pro (system), SF Mono for numbers.
- Display sizes very large, tight tracking (−0.04em), short lines. Body 16–18 px, `--mute`.
- Mono only for real technical values (latency, key caps, model names). Not for decoration.

## Motion: morph, never swap

- **Shared-element continuity:** a thing transforms into the next thing. A pill becomes a card; a droplet becomes a pointer; the notch becomes the HUD. Never fade A out and B in when one can become the other.
- **Liquid:** joins and splits use metaball/gooey merges (SVG `feGaussianBlur + feColorMatrix` alpha threshold, WebGL SDF smooth-union, SwiftUI `Canvas` + `.blur` + `.alphaThreshold`).
- **Springs, not curves:** morph = response 0.42 s, damping 0.8 (≈4% overshoot). Micro = 0.25 s, damping 0.9. CSS: `linear()` spring approximations. Exit faster than enter.
- **Eyes are always alive** (blink, saccade) except in danger, where *everything* stops — stillness is the alarm.
- Respect `prefers-reduced-motion`: morphs become 150 ms crossfades, idle motion off.

## Surfaces

- **Notch (collapsed):** pure hardware black, invisible. Eyes appear only on hover/activity.
- **Notch (peek):** pill widens by ~60 pt each side; eyes on the left wing, status on the right wing.
- **Notch (expanded / HUD):** the black flows down into a rounded panel (continuous curvature, top corners concave into the menu bar like the real notch). Content inside is sparse, big, calm.
- **Settings:** lives inside the expanded notch, not a separate grey macOS window. Sections as quiet rows, hairline separators, toggles in eye color.
- **Website:** the browser viewport is a Mac screen; the top-center of the page is the notch. BIP lives there.

## Never

AI slop markers: purple/blue gradient blobs, glowing card grids, emoji, "✨", generic 3-column feature cards with icons, fake stats, testimonial carousels, every section in a bordered card, mono font everywhere, badges on badges.
