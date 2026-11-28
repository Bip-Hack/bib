import { useEffect, useRef, useState } from 'react';
import { THEMES, THEME_ORDER, bip, useEyeTheme, type EyeTheme } from '../bip';
import { useStore, wifi } from '../state';
import { CheckGlyph, GitHubMark, WifiGlyph } from './icons';

const LINKS = [
  { href: '#points', label: 'Points' },
  { href: '#asks', label: 'Asks first' },
  { href: '#offline', label: 'Offline' },
  { href: '#voice', label: 'Voice' },
  { href: '#install', label: 'Install' },
];

export const REPO = 'https://github.com/Bip-Hack/bib';

function Clock() {
  const [t, setT] = useState(() => new Date());
  useEffect(() => {
    const id = window.setInterval(() => setT(new Date()), 15_000);
    return () => window.clearInterval(id);
  }, []);
  const day = t.toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short' });
  const time = t.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' });
  return (
    <span className="mb-clock" aria-hidden="true">
      {day.replace(',', '')} <span className="tabular">{time}</span>
    </span>
  );
}

/** BIP's deadpan half-lidded eyes, small enough for a menu bar. */
export function EyePair({ theme, size = 1 }: { theme: EyeTheme; size?: number }) {
  const s = THEMES[theme];
  const style = {
    background: s.core,
    boxShadow: `0 0 ${3 * size}px ${s.glow}, 0 0 ${8 * size}px ${s.glow}`,
    width: 7 * size,
    height: 3.6 * size,
  };
  return (
    <span className="eye-pair" style={{ gap: 4 * size }} aria-hidden="true">
      <span style={style} />
      <span style={style} />
    </span>
  );
}

function EyePicker() {
  const [theme, setTheme] = useEyeTheme();
  const [open, setOpen] = useState(false);
  const wrap = useRef<HTMLDivElement>(null);
  const btn = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: PointerEvent) => {
      if (!wrap.current?.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setOpen(false);
        btn.current?.focus();
      }
    };
    window.addEventListener('pointerdown', onDown);
    window.addEventListener('keydown', onKey);
    return () => {
      window.removeEventListener('pointerdown', onDown);
      window.removeEventListener('keydown', onKey);
      bip.setTheme(theme);
    };
  }, [open, theme]);

  return (
    <div className="eye-picker" ref={wrap}>
      <button
        ref={btn}
        type="button"
        className="mb-icon"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={`BIP's eye color: ${THEMES[theme].label}`}
        onClick={() => setOpen((o) => !o)}
      >
        <EyePair theme={theme} />
      </button>
      {open && (
        <div className="mac-menu" role="menu" aria-label="BIP's eye color">
          <div className="mac-menu-title">BIP’s eye color</div>
          {THEME_ORDER.map((id) => (
            <button
              key={id}
              type="button"
              role="menuitemradio"
              aria-checked={theme === id}
              className="mac-menu-item"
              onPointerEnter={() => bip.setTheme(id)}
              onPointerLeave={() => bip.setTheme(theme)}
              onFocus={() => bip.setTheme(id)}
              onClick={() => {
                setTheme(id);
                setOpen(false);
                bip.celebrate(700);
              }}
            >
              <EyePair theme={id} size={1.15} />
              <span className="mac-menu-label">{THEMES[id].label}</span>
              <span className="mac-menu-check" aria-hidden="true">
                {theme === id && <CheckGlyph size={14} />}
              </span>
            </button>
          ))}
          <div className="mac-menu-foot">Hover to preview on the notch</div>
        </div>
      )}
    </div>
  );
}

export function MenuBar() {
  const online = useStore(wifi);
  const [scrolled, setScrolled] = useState(false);
  useEffect(() => {
    const on = () => setScrolled(window.scrollY > 8);
    on();
    window.addEventListener('scroll', on, { passive: true });
    return () => window.removeEventListener('scroll', on);
  }, []);

  return (
    <header className="menubar" data-scrolled={scrolled}>
      <div className="mb-side mb-left">
        <a href="#top" className="mb-brand" aria-label="BIP, back to top">
          BIP
        </a>
        <nav className="mb-nav" aria-label="Sections">
          {LINKS.map((l) => (
            <a key={l.href} href={l.href}>
              {l.label}
            </a>
          ))}
        </nav>
      </div>
      <div className="mb-notch-slot" aria-hidden="true" />
      <div className="mb-side mb-right">
        <EyePicker />
        <span className="mb-icon mb-wifi" id="menubar-wifi" title={online ? 'Wi-Fi on' : 'Wi-Fi off'}>
          <WifiGlyph on={online} />
          <span className="sr-only">{online ? 'Wi-Fi on' : 'Wi-Fi off'}</span>
        </span>
        <Clock />
        <a className="mb-icon mb-gh" href={REPO} target="_blank" rel="noreferrer" aria-label="BIP on GitHub">
          <GitHubMark size={16} />
        </a>
      </div>
    </header>
  );
}
