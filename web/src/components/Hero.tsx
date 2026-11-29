import { Accessibility, Bluetooth, Contrast, Globe, Image, Monitor, PanelBottom, Search, Settings, SlidersHorizontal, Wifi } from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';
import { bip } from '../bip';
import { useCoarsePointer, useReducedMotion } from '../hooks/useMedia';
import { OptionGlyph } from './icons';
import { REPO } from './MenuBar';

const QUESTION = 'Where do I turn on dark mode?';
const REPLY = 'That one. I point, you click.';
const REPLY_ALREADY = 'Already on. Showing off?';

type Phase = 'idle' | 'listening' | 'thinking' | 'pointing' | 'returning';
type Appearance = 'light' | 'dark' | 'auto';

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

function useHeroDemo(target: React.RefObject<HTMLButtonElement | null>, appearance: React.RefObject<Appearance>) {
  const [phase, setPhase] = useState<Phase>('idle');
  const [typed, setTyped] = useState('');
  const [pressed, setPressed] = useState(false);
  const [ring, setRing] = useState(false);
  const [runs, setRuns] = useState(0);
  const s = useRef({ phase: 'idle' as Phase, pressed: false, typedDone: false, run: 0, typer: 0, holdCap: 0 });

  const go = useCallback((p: Phase) => {
    s.current.phase = p;
    setPhase(p);
  }, []);

  const proceed = useCallback(
    async (run: number) => {
      const st = s.current;
      if (st.phase !== 'listening' || run !== st.run) return;
      window.clearTimeout(st.holdCap);
      go('thinking');
      bip.request('hero', 'thinking');
      await sleep(950);
      if (run !== st.run) return;
      go('pointing');
      bip.request('hero', 'pointing');
      const already = appearance.current === 'dark';
      const landed = await bip.pointAt(() => target.current?.getBoundingClientRect() ?? null, { label: already ? REPLY_ALREADY : REPLY, side: 'left', approach: [0.5, 1] }, 'hero');
      if (run !== st.run) return;
      if (landed) {
        setRing(true);
        bip.request('hero', 'smug');
        await sleep(2000);
        bip.request('hero', 'pointing');
        await sleep(1500);
      }
      if (run !== st.run) return;
      go('returning');
      await bip.recall('hero');
      bip.release('hero');
      if (run !== st.run) return;
      bip.celebrate();
      setTyped('');
      setRuns((n) => n + 1);
      go('idle');
    },
    [appearance, go, target],
  );

  const press = useCallback(() => {
    const st = s.current;
    st.pressed = true;
    setPressed(true);
    if (st.phase !== 'idle') return;
    const run = ++st.run;
    st.typedDone = false;
    setRing(false);
    setTyped('');
    go('listening');
    bip.request('hero', 'listening');
    let i = 0;
    window.clearInterval(st.typer);
    window.setTimeout(() => {
      if (run !== st.run) return;
      st.typer = window.setInterval(() => {
        i += 1;
        setTyped(QUESTION.slice(0, i));
        if (i >= QUESTION.length) {
          window.clearInterval(st.typer);
          st.typedDone = true;
          if (!st.pressed) void proceed(run);
          else st.holdCap = window.setTimeout(() => void proceed(run), 2400);
        }
      }, 44);
    }, 420);
  }, [go, proceed]);

  const release = useCallback(() => {
    const st = s.current;
    if (!st.pressed) return;
    st.pressed = false;
    setPressed(false);
    if (st.phase === 'listening' && st.typedDone) void proceed(st.run);
  }, [proceed]);

  /** Drop the run (visitor scrolled away): BIP must not keep acting for an off-screen hero. */
  const abort = useCallback(() => {
    const st = s.current;
    if (st.phase === 'idle') return;
    window.clearInterval(st.typer);
    window.clearTimeout(st.holdCap);
    st.run += 1;
    st.pressed = false;
    setPressed(false);
    setTyped('');
    go('idle');
    bip.release('hero');
    void bip.recall('hero');
  }, [go]);

  useEffect(
    () => () => {
      const st = s.current;
      window.clearInterval(st.typer);
      window.clearTimeout(st.holdCap);
      st.run += 1;
      bip.release('hero');
      void bip.recall('hero');
    },
    [],
  );

  return { phase, typed, pressed, ring, setRing, runs, press, release, abort };
}

/* ------------------------------------------------------------------ keycaps */

const KEY_WORD: Record<Phase, string> = { idle: '', listening: 'listening', thinking: 'thinking', pointing: 'pointing', returning: 'pointing' };

function AskKeys({ pressed, onDown, onUp, coarse, phase }: { pressed: boolean; onDown: () => void; onUp: () => void; coarse: boolean; phase: Phase }) {
  const busy = phase !== 'idle';
  return (
    <button
      type="button"
      className="ask-keys"
      data-pressed={pressed}
      data-busy={busy}
      aria-label={coarse ? 'Tap to ask BIP' : 'Press and hold to ask BIP'}
      onPointerDown={(e) => {
        if (e.button !== 0) return;
        e.currentTarget.setPointerCapture(e.pointerId);
        onDown();
      }}
      onPointerUp={onUp}
      onPointerCancel={onUp}
      onLostPointerCapture={onUp}
      onKeyDown={(e) => {
        if ((e.key === 'Enter' || e.key === ' ') && !e.repeat) {
          e.preventDefault();
          onDown();
        }
      }}
      onKeyUp={(e) => {
        if (e.key === 'Enter' || e.key === ' ') onUp();
      }}
      onContextMenu={(e) => e.preventDefault()}
    >
      <span className="key key-opt" aria-hidden="true">
        <OptionGlyph size={18} className="key-glyph" />
        <span className="key-word">option</span>
      </span>
      <span className="key key-space" aria-hidden="true">
        <span className="key-word key-word-space">{busy ? KEY_WORD[phase] : coarse ? 'tap to ask' : 'hold to ask'}</span>
      </span>
    </button>
  );
}

/* ----------------------------------------------------------- the mock window */

const SIDEBAR = [
  { icon: Wifi, label: 'Wi-Fi' },
  { icon: Bluetooth, label: 'Bluetooth' },
  { icon: Globe, label: 'Network' },
  { sep: true },
  { icon: Settings, label: 'General' },
  { icon: Contrast, label: 'Appearance', active: true },
  { icon: Accessibility, label: 'Accessibility' },
  { icon: SlidersHorizontal, label: 'Control Centre' },
  { icon: PanelBottom, label: 'Desktop & Dock' },
  { icon: Monitor, label: 'Displays' },
  { icon: Image, label: 'Wallpaper' },
] as const;

function Thumb({ kind }: { kind: Appearance }) {
  return (
    <span className={`thumb thumb-${kind}`} aria-hidden="true">
      <span className="thumb-bar" />
      <span className="thumb-win">
        <span className="thumb-line" />
        <span className="thumb-line short" />
      </span>
    </span>
  );
}

function SettingsWindow({
  appearance,
  onPick,
  darkRef,
  ring,
}: {
  appearance: Appearance;
  onPick: (a: Appearance) => void;
  darkRef: React.RefObject<HTMLButtonElement | null>;
  ring: boolean;
}) {
  return (
    <div className="sw" data-appearance={appearance === 'dark' ? 'dark' : 'light'} role="group" aria-label="Demo: System Settings, Appearance">
      <aside className="sw-side">
        <div className="sw-lights" aria-hidden="true">
          <i />
          <i />
          <i />
        </div>
        <div className="sw-search">
          <Search size={13} strokeWidth={2} aria-hidden="true" />
          Search
        </div>
        <ul className="sw-list">
          {SIDEBAR.map((it, i) =>
            'sep' in it ? (
              <li key={i} className="sw-sep" aria-hidden="true" />
            ) : (
              <li key={it.label} className={'active' in it ? 'is-active' : undefined}>
                <span className="sw-ico">
                  <it.icon size={12} strokeWidth={2.2} />
                </span>
                {it.label}
              </li>
            ),
          )}
        </ul>
      </aside>
      <div className="sw-main">
        <div className="sw-title">
          <div className="sw-lights sw-lights-compact" aria-hidden="true">
            <i />
            <i />
            <i />
          </div>
          Appearance
        </div>
        <div className="sw-group">
          <div className="sw-row sw-row-top">
            <span className="sw-label">Appearance</span>
            <div className="sw-thumbs" role="radiogroup" aria-label="Appearance">
              {(['light', 'dark', 'auto'] as Appearance[]).map((k) => (
                <button
                  key={k}
                  ref={k === 'dark' ? darkRef : undefined}
                  type="button"
                  role="radio"
                  aria-checked={appearance === k}
                  className="sw-thumb"
                  onClick={() => onPick(k)}
                >
                  <Thumb kind={k} />
                  <span className="sw-thumb-label">{k === 'light' ? 'Light' : k === 'dark' ? 'Dark' : 'Auto'}</span>
                  {k === 'dark' && (
                    <svg className="teach-ring" data-on={ring} viewBox="0 0 94 68" aria-hidden="true">
                      <rect className="ring-ink" x="2" y="2" width="90" height="64" rx="14" pathLength={100} />
                      <rect className="ring-light" x="2" y="2" width="90" height="64" rx="14" pathLength={100} />
                    </svg>
                  )}
                </button>
              ))}
            </div>
          </div>
          <div className="sw-row">
            <span className="sw-label">Sidebar icon size</span>
            <span className="sw-value">Medium</span>
          </div>
          <div className="sw-row">
            <span className="sw-label">Allow wallpaper tinting in windows</span>
            <span className="sw-switch" data-on="true" aria-hidden="true" />
          </div>
        </div>
        <div className="sw-group">
          <div className="sw-row">
            <span className="sw-label">Show scroll bars</span>
            <span className="sw-value">Automatically</span>
          </div>
          <div className="sw-row">
            <span className="sw-label">Click in the scroll bar to</span>
            <span className="sw-value">Jump to the next page</span>
          </div>
        </div>
      </div>
    </div>
  );
}

/* --------------------------------------------------------------------- hero */

export function Hero() {
  const coarse = useCoarsePointer();
  const darkRef = useRef<HTMLButtonElement>(null);
  const heroRef = useRef<HTMLElement>(null);
  const [appearance, setAppearance] = useState<Appearance>('light');
  const appearanceRef = useRef<Appearance>('light');
  const [aside, setAside] = useState('');
  const demo = useHeroDemo(darkRef, appearanceRef);
  const visible = useRef(true);
  const abortRef = useRef(demo.abort);
  abortRef.current = demo.abort;

  useEffect(() => {
    const el = heroRef.current;
    if (!el) return;
    const io = new IntersectionObserver(
      ([e]) => {
        visible.current = e.intersectionRatio > 0.3;
        if (e.intersectionRatio < 0.15) abortRef.current();
      },
      { threshold: [0, 0.15, 0.3, 0.6] },
    );
    io.observe(el);
    return () => io.disconnect();
  }, []);

  // hold ⌥Space anywhere while the hero is on screen
  useEffect(() => {
    const down = (e: KeyboardEvent) => {
      if (e.code === 'Space' && e.altKey && !e.metaKey && !e.ctrlKey) {
        e.preventDefault();
        if (!e.repeat && visible.current) demo.press();
      }
    };
    const up = (e: KeyboardEvent) => {
      if (e.code === 'Space' || e.key === 'Alt') demo.release();
    };
    const blur = () => demo.release();
    window.addEventListener('keydown', down);
    window.addEventListener('keyup', up);
    window.addEventListener('blur', blur);
    return () => {
      window.removeEventListener('keydown', down);
      window.removeEventListener('keyup', up);
      window.removeEventListener('blur', blur);
    };
  }, [demo]);

  // BIP shows itself once, unprompted, if the visitor hasn't touched anything yet
  const reduced = useReducedMotion();
  const demoRef = useRef(demo);
  demoRef.current = demo;
  useEffect(() => {
    if (reduced) return;
    let touched = false;
    const mark = () => (touched = true);
    const events = ['keydown', 'pointerdown', 'wheel', 'touchstart'] as const;
    events.forEach((e) => window.addEventListener(e, mark, { passive: true, once: true }));
    let release = 0;
    const start = window.setTimeout(() => {
      const d = demoRef.current;
      if (touched || !visible.current || window.scrollY > 40 || d.phase !== 'idle' || d.runs > 0) return;
      d.press();
      release = window.setTimeout(() => demoRef.current.release(), 1700);
    }, 2400);
    return () => {
      window.clearTimeout(start);
      window.clearTimeout(release);
      events.forEach((e) => window.removeEventListener(e, mark));
    };
  }, [reduced]);

  useEffect(() => {
    if (!aside) return;
    const id = window.setTimeout(() => setAside(''), 1800);
    return () => window.clearTimeout(id);
  }, [aside]);

  const pick = (a: Appearance) => {
    const prev = appearanceRef.current;
    appearanceRef.current = a;
    setAppearance(a);
    if (a === prev) return;
    if (a === 'dark') {
      demo.setRing(false);
      bip.celebrate();
      setAside(demo.runs === 0 && demo.phase === 'idle' ? 'Ahead of me. Nice.' : 'Much better.');
    } else if (a === 'light') {
      setAside('Bold choice.');
    }
  };

  const showCaption = demo.phase === 'listening' || demo.phase === 'thinking';

  return (
    <section id="top" className="hero" ref={heroRef} aria-labelledby="hero-title">
      <div className="hero-copy">
        <h1 id="hero-title" className="display hero-title">
          Ask your Mac.
          <br />
          BIP points.
        </h1>
        <p className="lede hero-lede">
          BIP lives in your MacBook notch. Ask out loud how to do something and it reads the app you’re in, points at the right
          control and talks you through it. Everything runs on your Mac. Wi‑Fi optional.
        </p>
        <div className="ask">
          <AskKeys pressed={demo.pressed} phase={demo.phase} coarse={coarse} onDown={demo.press} onUp={demo.release} />
          <p className="ask-hint">
            {coarse ? (
              'Tap the keys and watch the notch.'
            ) : (
              <>
                Or hold <kbd aria-label="Option"><OptionGlyph size={12} /></kbd> <kbd>Space</kbd> on your keyboard.
              </>
            )}
          </p>
        </div>
        <a className="text-link hero-gh" href={REPO} target="_blank" rel="noreferrer">
          Open source on GitHub
        </a>
      </div>

      <div className="hero-stage">
        <SettingsWindow appearance={appearance} onPick={pick} darkRef={darkRef} ring={demo.ring && appearance !== 'dark'} />
      </div>

      <div className="bip-caption" data-show={showCaption || !!aside} aria-live="polite">
        {showCaption ? (
          <span className="caption-q" data-thinking={demo.phase === 'thinking'}>
            {demo.typed}
            {demo.phase === 'listening' && <span className="caret" aria-hidden="true" />}
          </span>
        ) : (
          aside && <span className="caption-aside">{aside}</span>
        )}
      </div>
    </section>
  );
}
