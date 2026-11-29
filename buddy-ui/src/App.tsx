import { useEffect, useMemo, useState } from 'react';
import { useEyeTheme } from './bip/useEyeTheme';
import { ControlRoom } from './components/ControlRoom';
import { OverlayView } from './components/OverlayView';
import type { PlovWsEvent } from './types';
import { usePlovEngine } from './usePlovEngine';

declare global {
  interface Window {
    /** Bridge the macOS app calls through WKWebView (`BuddyPanel.swift`). */
    plovOverlay?: {
      pushEvent: (event: PlovWsEvent) => void;
      runPrompt: (prompt: string) => void;
    };
  }
}

function useReducedMotion(): boolean {
  const [reduced, setReduced] = useState(() => {
    try {
      return window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    } catch {
      return false;
    }
  });
  useEffect(() => {
    const query = window.matchMedia('(prefers-reduced-motion: reduce)');
    const onChange = (event: MediaQueryListEvent) => setReduced(event.matches);
    query.addEventListener('change', onChange);
    return () => query.removeEventListener('change', onChange);
  }, []);
  return reduced;
}

export function App() {
  const isOverlay = useMemo(() => new URLSearchParams(window.location.search).get('mode') === 'overlay', []);
  const engine = usePlovEngine();
  const reducedMotion = useReducedMotion();
  const { theme, eye, setTheme } = useEyeTheme();

  useEffect(() => {
    document.documentElement.classList.toggle('is-overlay', isOverlay);
    document.body.classList.toggle('is-overlay', isOverlay);
  }, [isOverlay]);

  const { injectOverlayEvent, sendCommand } = engine;
  useEffect(() => {
    window.plovOverlay = {
      pushEvent: (event) => injectOverlayEvent(event),
      runPrompt: (prompt) => {
        void sendCommand(prompt);
      },
    };
    return () => {
      delete window.plovOverlay;
    };
  }, [injectOverlayEvent, sendCommand]);

  if (isOverlay) {
    return <OverlayView engine={engine} eye={eye} reducedMotion={reducedMotion} />;
  }
  return <ControlRoom engine={engine} theme={theme} eye={eye} reducedMotion={reducedMotion} onTheme={setTheme} />;
}

export default App;
