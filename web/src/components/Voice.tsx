import { useEffect, useRef, useState } from 'react';
import { bip } from '../bip';

type Mode = 'spicy' | 'clean';

// Written in BIP's voice: fast, dry, slightly cocky. Spicy swears a little.
// Both modes go flat and serious the moment something is destructive.
const LINES = [
  {
    ask: '“I have 40 tabs open, where’s my settings tab?”',
    chip: '40 open tabs',
    spicy: 'Forty tabs. Hell of a reading list. Close twelve and I’ll find it.',
    clean: 'Forty tabs. Bold. Close twelve and I’ll find it.',
  },
  {
    ask: '“Where’s my Downloads folder?”',
    chip: 'Where’s Downloads?',
    spicy: 'Sidebar, under Favorites. It’s been there the whole damn time.',
    clean: 'Sidebar, under Favorites. It’s been there the whole time.',
  },
  {
    ask: '“Can you make the text bigger?”',
    chip: 'Bigger text',
    spicy: 'Command and plus. Stop squinting, you’re scaring me.',
    clean: 'Command and plus. Your eyes will thank us both.',
  },
  {
    ask: '“Empty the trash.”',
    chip: 'Empty the trash',
    spicy: 'That’s permanent. I need a one-time code first.',
    clean: 'That’s permanent. I need a one-time code first.',
    serious: true,
  },
] as const;

export function Voice() {
  const [mode, setMode] = useState<Mode>('spicy');
  const [i, setI] = useState(0);
  const [heard, setHeard] = useState(0);
  const timer = useRef(0);
  const line = LINES[i];

  useEffect(() => {
    if (heard === 0) return;
    window.clearTimeout(timer.current);
    bip.request('voice', 'serious' in line ? 'serious' : mode === 'spicy' ? 'smug' : 'speaking');
    timer.current = window.setTimeout(() => bip.release('voice'), 'serious' in line ? 2200 : 1900);
    return () => window.clearTimeout(timer.current);
  }, [heard, line, mode]);

  useEffect(
    () => () => {
      window.clearTimeout(timer.current);
      bip.release('voice');
    },
    [],
  );

  const say = (n: number) => {
    setI(n);
    setHeard((h) => h + 1);
  };

  return (
    <section id="voice" className="section voice" aria-labelledby="voice-title">
      <div className="voice-head">
        <h2 id="voice-title" className="display h2">
          Dry. A little cocky.
          <br />
          <span className="muted-strong">Dead serious when it counts.</span>
        </h2>
        <div className="seg" role="radiogroup" aria-label="Personality">
          {(['spicy', 'clean'] as Mode[]).map((m) => (
            <button
              key={m}
              type="button"
              role="radio"
              aria-checked={mode === m}
              className="seg-btn"
              onClick={() => {
                setMode(m);
                setHeard((h) => h + 1);
              }}
            >
              {m === 'spicy' ? 'Spicy' : 'Clean'}
            </button>
          ))}
        </div>
      </div>

      <div className="voice-stage">
        <div className="voice-asks" role="list">
          {LINES.map((l, n) => (
            <button key={l.chip} type="button" role="listitem" className="voice-ask" aria-pressed={n === i} onClick={() => say(n)}>
              {l.chip}
            </button>
          ))}
        </div>
        <figure className="voice-quote" data-serious={'serious' in line} aria-live="polite">
          <figcaption className="voice-asked">{line.ask}</figcaption>
          <blockquote key={`${i}-${mode}-${heard}`} className="display voice-line">
            {line[mode]}
          </blockquote>
        </figure>
      </div>

      <p className="fine voice-foot">
        Replies are spoken by Gradium Phonon, on your Mac. Spicy roasts your tabs; clean keeps the wit and drops the swearing. Start it
        clean with <span className="mono">./start-sample.sh --clean</span>.
      </p>
    </section>
  );
}
