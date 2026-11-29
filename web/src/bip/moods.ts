// The eye vocabulary as numbers, after design/BIP_DESIGN.md and the chosen
// mascot ("The Object": warm eyes behind smoked glass, heavy flat upper lids).
// Every mood is a full pose: body (the notch shape) + eyes + lids + light.
// The engine springs between poses, so any mood can morph into any other.

export type Mood =
  | 'idle'
  | 'listening'
  | 'thinking'
  | 'pointing'
  | 'speaking'
  | 'approval'
  | 'danger'
  | 'happy'
  | 'serious'
  | 'smug'
  | 'sleepy';

export interface Layout {
  vw: number;
  vh: number;
  compact: boolean;
  /** Collapsed notch size, from the viewport. */
  notchW: number;
  notchH: number;
  /** Card size for approval / danger, set by whoever asked for the card. */
  card: { w: number; h: number };
}

export interface Pose {
  bodyW: number;
  bodyH: number;
  bodyR: number;
  /** Eye pair anchor, in viewport px. */
  ax: number;
  ay: number;
  /** Half distance between the two eye centres. */
  gap: number;
  eyeW: number;
  eyeH: number;
  happy: number;
  /** Upper lid cover per eye, 0 open .. 1 shut. */
  lidL: number;
  lidR: number;
  /** Lid angle per eye, radians (positive tips the inner corner down). */
  tiltL: number;
  tiltR: number;
  bright: number;
  wave: number;
  /** 0 = theme rim, 1 = think amber, 2 = danger crimson. */
  rimTone: 0 | 1 | 2;
  rimHeat: number;
  shimmer: number;
  pool: number;
  /** Eyes go danger-red. */
  red: boolean;
  /** Danger: no blink, no saccade, no breathing. */
  frozen: boolean;
  /** How far the eyes may wander toward the cursor (px). */
  look: number;
}

export function makeLayout(vw: number, vh: number, card?: { w: number; h: number }): Layout {
  const compact = vw < 720;
  const notchW = compact ? 118 : Math.round(Math.min(208, Math.max(176, vw * 0.135)));
  const notchH = compact ? 30 : 36;
  return { vw, vh, compact, notchW, notchH, card: card ?? { w: Math.min(440, vw - 24), h: 210 } };
}

export function pose(m: Mood, L: Layout): Pose {
  const cx = L.vw / 2;
  const s = L.compact ? 0.84 : 1;
  // deadpan: wide soft eyes, lids resting at half
  const base: Pose = {
    bodyW: L.notchW,
    bodyH: L.notchH,
    bodyR: L.compact ? 11 : 13,
    ax: cx,
    ay: L.notchH * 0.5 + 1.5 * s,
    gap: 16 * s,
    eyeW: 16 * s,
    eyeH: 14 * s,
    happy: 0,
    lidL: 0.48,
    lidR: 0.56,
    tiltL: 0,
    tiltR: 0,
    bright: 1,
    wave: 0,
    rimTone: 0,
    rimHeat: 0.12,
    shimmer: 0,
    pool: 0.035,
    red: false,
    frozen: false,
    look: 4.5 * s,
  };
  const open = { lidL: 0, lidR: 0, tiltL: 0, tiltR: 0 };

  switch (m) {
    case 'idle':
      return base;

    case 'listening': {
      // wide awake: full tall capsules
      const w = L.compact ? Math.min(L.vw - 156, 270) : 460;
      const h = L.compact ? 54 : 64;
      return {
        ...base,
        ...open,
        bodyW: w,
        bodyH: h,
        bodyR: h / 2,
        ay: h * 0.5,
        gap: w / 2 - (L.compact ? 26 : 38),
        eyeW: 11 * s,
        eyeH: 26 * s,
        bright: 1.3,
        wave: 1,
        rimHeat: 0.45,
        pool: 0.09,
        look: 2,
      };
    }

    case 'thinking': {
      const w = L.compact ? 210 : 300;
      const h = L.compact ? 44 : 50;
      return {
        ...base,
        bodyW: w,
        bodyH: h,
        bodyR: h / 2,
        ay: h * 0.5 + 2 * s,
        gap: 18 * s,
        eyeW: 15 * s,
        eyeH: 14 * s,
        lidL: 0.62,
        lidR: 0.62,
        bright: 1.1,
        rimTone: 1,
        rimHeat: 0.5,
        shimmer: 1,
        pool: 0.06,
        look: 0,
      };
    }

    case 'pointing': {
      const w = L.compact ? 170 : 250;
      const h = L.compact ? 42 : 48;
      return { ...base, bodyW: w, bodyH: h, bodyR: h / 2, ay: h * 0.5 + 1, eyeW: 14 * s, eyeH: 17 * s, lidL: 0.26, lidR: 0.26, bright: 1.2, rimHeat: 0.3, pool: 0.06, look: 7 * s };
    }

    case 'speaking': {
      const w = L.compact ? 190 : 280;
      const h = L.compact ? 44 : 52;
      return { ...base, bodyW: w, bodyH: h, bodyR: h / 2, ay: h * 0.5 + 1, eyeW: 15 * s, eyeH: 16 * s, lidL: 0.34, lidR: 0.34, bright: 1.2, rimHeat: 0.35, pool: 0.07, look: 6 * s };
    }

    case 'smug': {
      // one lid lower, both a little tipped: "I know where it is"
      const w = L.compact ? 190 : 280;
      const h = L.compact ? 44 : 52;
      return {
        ...base,
        bodyW: w,
        bodyH: h,
        bodyR: h / 2,
        ay: h * 0.5 + 2,
        eyeW: 16 * s,
        eyeH: 16 * s,
        lidL: 0.36,
        lidR: 0.6,
        tiltL: -0.16,
        tiltR: 0.2,
        bright: 1.15,
        rimHeat: 0.3,
        pool: 0.06,
        look: 3 * s,
      };
    }

    case 'approval':
    case 'danger': {
      const { w, h } = L.card;
      const danger = m === 'danger';
      return {
        ...base,
        ...open,
        bodyW: w,
        bodyH: h,
        bodyR: 30,
        ax: cx - w / 2 + 42,
        ay: 44,
        gap: 11,
        eyeW: danger ? 20 : 12,
        eyeH: danger ? 4 : 15,
        lidL: danger ? 0 : 0.22,
        lidR: danger ? 0 : 0.22,
        bright: danger ? 1.2 : 1.15,
        rimTone: danger ? 2 : 0,
        rimHeat: danger ? 1 : 0.32,
        pool: danger ? 0.12 : 0.06,
        red: danger,
        frozen: danger,
        look: danger ? 0 : 4,
      };
    }

    case 'happy':
      return { ...base, ...open, bodyW: L.notchW + 22, bodyH: L.notchH + 6, ay: (L.notchH + 6) * 0.5 + 1, eyeW: 9 * s, eyeH: 18 * s, happy: 1, bright: 1.3, rimHeat: 0.3, pool: 0.08, look: 0 };

    case 'serious':
      return { ...base, ...open, eyeW: 18 * s, eyeH: 3.6 * s, bright: 1.05, rimHeat: 0.2, look: 0, frozen: true };

    case 'sleepy':
      return { ...base, lidL: 0.84, lidR: 0.84, bright: 0.6, pool: 0.015, look: 1 };
  }
}
