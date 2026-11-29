// BIP's eye light: the only saturated colour on screen in calm states.
// Same storage key and ids as the website (web/src/bip/themes.ts), colours from the Cloud mascot.

export type EyeTheme = 'porcelain' | 'ice' | 'ember';

export interface ThemeSpec {
  id: EyeTheme;
  label: string;
  /** Glow colour, fed to the mascot and used for UI accents. */
  eye: string;
  /** Hot centre of the eye. */
  core: string;
}

export const THEMES: Record<EyeTheme, ThemeSpec> = {
  porcelain: { id: 'porcelain', label: 'Porcelain', eye: '#FFE7C8', core: '#FFF4E6' },
  ice: { id: 'ice', label: 'Ice', eye: '#9FEBFF', core: '#E6FAFF' },
  ember: { id: 'ember', label: 'Ember', eye: '#FF9A5C', core: '#FFE2C7' },
};

export const THEME_ORDER: EyeTheme[] = ['porcelain', 'ice', 'ember'];

export const ALARM_RED = '#FF3B4A';

export const THEME_STORAGE_KEY = 'bip-eye-theme';

export function isEyeTheme(value: unknown): value is EyeTheme {
  return value === 'porcelain' || value === 'ice' || value === 'ember';
}

/** `?theme=` wins, then the stored choice, then Porcelain. */
export function resolveInitialTheme(search: string, stored: string | null): EyeTheme {
  try {
    const fromQuery = new URLSearchParams(search).get('theme');
    if (isEyeTheme(fromQuery)) return fromQuery;
  } catch {
    // Ignore malformed query strings.
  }
  if (isEyeTheme(stored)) return stored;
  return 'porcelain';
}
