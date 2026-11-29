import { useCallback, useEffect, useState } from 'react';
import { resolveInitialTheme, THEME_STORAGE_KEY, THEMES, type EyeTheme } from './themes';

function readStored(): string | null {
  try {
    return window.localStorage.getItem(THEME_STORAGE_KEY);
  } catch {
    return null;
  }
}

/** BIP's eye colour, shared with the website's choice and synced across open tabs/panels. */
export function useEyeTheme(): { theme: EyeTheme; eye: string; setTheme: (next: EyeTheme) => void } {
  const [theme, setThemeState] = useState<EyeTheme>(() =>
    resolveInitialTheme(window.location.search, readStored()),
  );

  useEffect(() => {
    document.documentElement.dataset.eye = theme;
  }, [theme]);

  useEffect(() => {
    const onStorage = (event: StorageEvent) => {
      if (event.key !== THEME_STORAGE_KEY) return;
      setThemeState(resolveInitialTheme('', event.newValue));
    };
    window.addEventListener('storage', onStorage);
    return () => window.removeEventListener('storage', onStorage);
  }, []);

  const setTheme = useCallback((next: EyeTheme) => {
    setThemeState(next);
    try {
      window.localStorage.setItem(THEME_STORAGE_KEY, next);
    } catch {
      // Storage blocked (private WebView): the choice lasts for this session.
    }
  }, []);

  return { theme, eye: THEMES[theme].eye, setTheme };
}
