import { useEffect, useRef, useState, useSyncExternalStore } from 'react';
import { bip } from './engine';
import type { Mood } from './moods';
import { THEMES, initialTheme, persistTheme, type EyeTheme } from './themes';

// ---------------------------------------------------------------- theme store

let theme: EyeTheme = typeof window === 'undefined' ? 'porcelain' : initialTheme();
const themeSubs = new Set<() => void>();

export function setEyeTheme(t: EyeTheme) {
  theme = t;
  persistTheme(t);
  document.documentElement.dataset.eye = t;
  bip.setTheme(t);
  themeSubs.forEach((f) => f());
}

export function useEyeTheme(): [EyeTheme, (t: EyeTheme) => void] {
  const t = useSyncExternalStore(
    (f) => {
      themeSubs.add(f);
      return () => themeSubs.delete(f);
    },
    () => theme,
    () => theme,
  );
  return [t, setEyeTheme];
}

export function useBipMood(): Mood {
  const [m, setM] = useState<Mood>(bip.mood);
  useEffect(() => {
    const off = bip.subscribe(setM);
    return () => {
      off();
    };
  }, []);
  return m;
}

// ---------------------------------------------------------------- the creature

/**
 * BIP, living in the top-centre of the viewport as the notch.
 * One fixed canvas renders the whole liquid body; the label is DOM text laid
 * over the shape the shader draws for it.
 */
export function BipNotch({ reduced }: { reduced: boolean }) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const labelRef = useRef<HTMLDivElement>(null);
  const labelTextRef = useRef<HTMLSpanElement>(null);
  const [fallback, setFallback] = useState(false);

  useEffect(() => {
    document.documentElement.dataset.eye = theme;
    bip.setTheme(theme);
  }, []);

  useEffect(() => {
    bip.setReduced(reduced);
  }, [reduced]);

  useEffect(() => {
    const c = canvasRef.current;
    if (!c) return;
    const ok = bip.attach(c, labelRef.current, labelTextRef.current);
    if (!ok) setFallback(true);
    // dev only: frame-accurate captures via window.__bip.timeScale
    if (import.meta.env.DEV) (window as unknown as { __bip: typeof bip }).__bip = bip;
    return () => bip.detach();
  }, []);

  return (
    <>
      <canvas ref={canvasRef} className="bip-canvas" aria-hidden="true" />
      {fallback && <BipFallback />}
      <div ref={labelRef} className="bip-label" aria-live="polite">
        <span ref={labelTextRef} className="bip-label-text" />
      </div>
    </>
  );
}

/** No WebGL2: a still notch with two eyes, so the page never loses its character. */
function BipFallback() {
  const mood = useBipMood();
  const [t] = useEyeTheme();
  const spec = THEMES[t];
  const flat = mood === 'danger' || mood === 'serious';
  const open = mood === 'listening';
  return (
    <div className="bip-fallback" data-mood={mood} aria-hidden="true">
      {[0, 1].map((i) => (
        <span
          key={i}
          className="bip-fallback-eye"
          style={{
            background: mood === 'danger' ? '#FF3B4A' : spec.core,
            boxShadow: `0 0 10px ${mood === 'danger' ? '#FF3B4A' : spec.glow}`,
            height: flat ? 4 : open ? 20 : 8,
            width: flat ? 18 : open ? 9 : 15,
            borderRadius: flat || open ? 99 : '1px 1px 99px 99px',
          }}
        />
      ))}
    </div>
  );
}
