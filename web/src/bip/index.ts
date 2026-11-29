// BIP, the creature. Self-contained: swap the shader/moods to change the
// mascot form, keep the API (request / release / pointAt / recall / celebrate).
export { bip, type PointOptions, type RectGetter } from './engine';
export { BipNotch, useEyeTheme, useBipMood, setEyeTheme } from './BipNotch';
export type { Mood } from './moods';
export { THEMES, THEME_ORDER, type EyeTheme } from './themes';
