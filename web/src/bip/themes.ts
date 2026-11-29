// BIP's eye light. The only saturated colour on screen in calm states.
// Porcelain (warm white) is the default, per the chosen mascot ("The Object").

export type EyeTheme = 'porcelain' | 'ice' | 'ember';

export type RGB = [number, number, number];

export interface ThemeSpec {
  id: EyeTheme;
  label: string;
  core: string;
  glow: string;
  /** UI accent on the page (rings, switch, badges), readable on dark. */
  accent: string;
}

export const THEMES: Record<EyeTheme, ThemeSpec> = {
  porcelain: { id: 'porcelain', label: 'Porcelain', core: '#FFF4E6', glow: '#FFE7C8', accent: '#FFE7C8' },
  ice: { id: 'ice', label: 'Ice', core: '#E6FAFF', glow: '#4FD8FF', accent: '#4FD8FF' },
  ember: { id: 'ember', label: 'Ember', core: '#FFE2C7', glow: '#FF7A3D', accent: '#FF7A3D' },
};

export const THEME_ORDER: EyeTheme[] = ['porcelain', 'ice', 'ember'];

export const DANGER = '#FF3B4A';
export const THINK = '#FFB547';

export function hexToRgb(hex: string): RGB {
  const h = hex.replace('#', '');
  return [parseInt(h.slice(0, 2), 16) / 255, parseInt(h.slice(2, 4), 16) / 255, parseInt(h.slice(4, 6), 16) / 255];
}

const STORAGE_KEY = 'bip-eye-theme';

function isTheme(v: unknown): v is EyeTheme {
  return v === 'porcelain' || v === 'ice' || v === 'ember';
}

/** ?theme= wins, then the stored choice, then Porcelain. */
export function initialTheme(): EyeTheme {
  try {
    const q = new URLSearchParams(window.location.search).get('theme');
    if (isTheme(q)) return q;
  } catch {
    /* no-op */
  }
  try {
    const s = window.localStorage.getItem(STORAGE_KEY);
    if (isTheme(s)) return s;
  } catch {
    /* storage blocked */
  }
  return 'porcelain';
}

export function persistTheme(t: EyeTheme) {
  try {
    window.localStorage.setItem(STORAGE_KEY, t);
  } catch {
    /* storage blocked */
  }
}
