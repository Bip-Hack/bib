import { Image as ImageIcon, Paperclip, Type } from 'lucide-react';
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { bip } from '../bip';
import { useInView } from '../hooks/useMedia';
import { ChevronDown, PlaneGlyph } from './icons';

const STEPS = [
  { say: 'Click the arrow next to Send', kind: 'ring', approach: undefined },
  { say: 'Now Send Later…', kind: 'spot', approach: [-1, 0.2] },
  { say: 'Pick a time, then Schedule', kind: 'arrow', approach: [-1, 0.12] },
] as const;

type Box = { x: number; y: number; w: number; h: number };

function Annotation({ step, box }: { step: number; box: Box | null }) {
  if (!box || step > 2) return null;
  const kind = STEPS[step].kind;
  const pad = 6;
  const r = { x: box.x - pad, y: box.y - pad, w: box.w + pad * 2, h: box.h + pad * 2 };
  // arrow sweeps in from the empty space to the right, into the control's bottom edge
  const ax1 = r.x + r.w * 0.62;
  const ay1 = r.y + r.h + 3;
  const ax0 = ax1 + 170;
  const ay0 = ay1 + 58;
  const c2x = ax1 + 6;
  const c2y = ay1 + 44;
  const ang = Math.atan2(ay1 - c2y, ax1 - c2x);
  const head = (da: number) => `${ax1 - 12 * Math.cos(ang + da)} ${ay1 - 12 * Math.sin(ang + da)}`;
  return (
    <>
      <svg className="annot" key={step} aria-hidden="true">
        <defs>
          <mask id="spot-hole">
            <rect x="0" y="0" width="100%" height="100%" fill="white" />
            <rect x={r.x} y={r.y} width={r.w} height={r.h} rx={9} fill="black" />
          </mask>
        </defs>
        {kind === 'spot' && <rect className="annot-spot" x="0" y="0" width="100%" height="100%" mask="url(#spot-hole)" />}
        {(kind === 'ring' || kind === 'spot') && (
          <rect className="annot-ring" x={r.x} y={r.y} width={r.w} height={r.h} rx={9} pathLength={100} />
        )}
        {kind === 'arrow' && (
          <>
            <path className="annot-arrow" d={`M ${ax0} ${ay0} C ${ax0 - 70} ${ay0 + 8}, ${c2x} ${c2y}, ${ax1} ${ay1}`} pathLength={100} />
            <path className="annot-head" d={`M ${head(0.5)} L ${ax1} ${ay1} L ${head(-0.5)}`} pathLength={100} />
          </>
        )}
      </svg>
      <span className="step-badge" key={`b${step}`} style={{ left: r.x - 11, top: r.y - 11 }} aria-hidden="true">
        {step + 1}
      </span>
    </>
  );
}

export function Teach() {
  const winRef = useRef<HTMLDivElement>(null);
  const chevRef = useRef<HTMLButtonElement>(null);
  const laterRef = useRef<HTMLButtonElement>(null);
  const schedRef = useRef<HTMLButtonElement>(null);
  const [step, setStep] = useState(0);
  const [box, setBox] = useState<Box | null>(null);
  const [nudge, setNudge] = useState(false);
  const active = useInView(winRef, 0.55);
  const targets = [chevRef, laterRef, schedRef];

  const measure = useCallback(() => {
    const w = winRef.current;
    const t = [chevRef, laterRef, schedRef][step]?.current;
    if (!w || !t) return setBox(null);
    const a = w.getBoundingClientRect();
    const b = t.getBoundingClientRect();
    setBox({ x: b.left - a.left, y: b.top - a.top, w: b.width, h: b.height });
  }, [step]);

  useLayoutEffect(() => {
    measure();
    // the menu and sheet animate in; measure again once they have settled
    const id = window.setTimeout(measure, 260);
    return () => window.clearTimeout(id);
  }, [measure]);

  useEffect(() => {
    const ro = new ResizeObserver(() => measure());
    if (winRef.current) ro.observe(winRef.current);
    return () => ro.disconnect();
  }, [measure]);

  useEffect(() => {
    if (!active) {
      bip.release('teach');
      void bip.recall('teach');
      return;
    }
    if (step > 2) {
      bip.release('teach');
      void bip.recall('teach').then(() => bip.celebrate());
      return;
    }
    bip.request('teach', 'pointing');
    const ref = targets[step];
    const delay = step === 0 ? 0 : 280;
    const id = window.setTimeout(() => {
      const s = STEPS[step];
      void bip.pointAt(
        () => ref.current?.getBoundingClientRect() ?? null,
        { label: s.say, side: 'right', approach: s.approach ? [s.approach[0], s.approach[1]] : undefined },
        'teach',
      );
    }, delay);
    return () => window.clearTimeout(id);
  }, [active, step]);

  useEffect(
    () => () => {
      bip.release('teach');
      void bip.recall('teach');
    },
    [],
  );

  const wrong = () => {
    if (step > 2) return;
    setNudge(true);
    bip.relabel('Not that one. The ring.');
    window.setTimeout(() => {
      setNudge(false);
      if (step <= 2) bip.relabel(STEPS[step].say);
    }, 1300);
  };

  return (
    <section id="points" className="section teach" aria-labelledby="teach-title">
      <div className="section-head">
        <h2 id="teach-title" className="display h2">
          It points.
          <br />
          It doesn’t guess.
        </h2>
        <div className="section-body">
          <p className="lede">
            Ask “how do I…” and BIP plans up to four steps, then draws them on the real controls: rings, spotlights, arrows and
            numbered badges. It waits for your click before it shows the next one, so you learn the app instead of handing it over.
          </p>
          <p className="fine">
            It knows where things are because it reads the app’s Accessibility tree, the map of every button by name and position.
            No screenshots, no guessed pixels, no Screen Recording permission.
          </p>
        </div>
      </div>

      <div className="mail-wrap">
        <div className="mail" ref={winRef} data-nudge={nudge} role="group" aria-label="Demo: Mail, scheduling a message">
          <div className="mail-bar">
            <div className="sw-lights" aria-hidden="true">
              <i />
              <i />
              <i />
            </div>
            <div className="mail-send">
              <button type="button" className="mail-btn" aria-label="Send" onClick={wrong}>
                <PlaneGlyph size={17} />
              </button>
              <button
                ref={chevRef}
                type="button"
                className="mail-btn mail-chev"
                aria-label="Send options"
                aria-expanded={step === 1}
                onClick={() => (step === 0 ? setStep(1) : wrong())}
              >
                <ChevronDown size={12} />
              </button>
            </div>
            <div className="mail-tools" aria-hidden="true">
              <Paperclip size={16} strokeWidth={1.7} />
              <Type size={16} strokeWidth={1.7} />
              <ImageIcon size={16} strokeWidth={1.7} />
            </div>
            <span className="mail-wtitle">Monday deck</span>
          </div>

          {step === 1 && (
            <div className="mail-menu" role="menu">
              <button type="button" role="menuitem" onClick={wrong}>
                Send Now
              </button>
              <button type="button" role="menuitem" onClick={wrong}>
                Send 9:00 PM Tonight
              </button>
              <button type="button" role="menuitem" onClick={wrong}>
                Send 8:00 AM Tomorrow
              </button>
              <span className="mail-menu-sep" />
              <button ref={laterRef} type="button" role="menuitem" onClick={() => setStep(2)}>
                Send Later…
              </button>
            </div>
          )}

          {step === 2 && (
            <div className="mail-sheet" role="dialog" aria-label="Send Later">
              <div className="mail-sheet-title">Send Later</div>
              <div className="mail-sheet-fields">
                <span className="field tabular">Mon 30 Nov 2026</span>
                <span className="field tabular">09:00</span>
              </div>
              <div className="mail-sheet-actions">
                <button type="button" className="mac-btn" onClick={wrong}>
                  Cancel
                </button>
                <button ref={schedRef} type="button" className="mac-btn mac-btn-default" onClick={() => setStep(3)}>
                  Schedule
                </button>
              </div>
            </div>
          )}

          <div className="mail-fields">
            <div className="mail-field">
              <span className="mail-k">To:</span>
              <span className="mail-chip">Sam Okafor</span>
            </div>
            <div className="mail-field">
              <span className="mail-k">Cc:</span>
            </div>
            <div className="mail-field">
              <span className="mail-k">Subject:</span> Monday deck
            </div>
          </div>
          <div className="mail-body">
            <p>Hi Sam,</p>
            <p>Deck’s attached. Slide four has the numbers we talked about, the rest is polish.</p>
            <p>See you Monday.</p>
          </div>

          {step > 2 && (
            <div className="mail-banner" role="status">
              <span>Send Later</span> Monday 30 November at 09:00
            </div>
          )}

          <Annotation step={step} box={box} />
        </div>
      </div>

      <div className="teach-foot">
        <p className="fine" aria-live="polite">
          {step <= 2 ? (
            <>
              Step {step + 1} of 3. Click what BIP is pointing at.
            </>
          ) : (
            'Scheduled. That’s three clicks you now know by heart.'
          )}
        </p>
        {step > 2 && (
          <button type="button" className="text-link" onClick={() => setStep(0)}>
            Show me again
          </button>
        )}
      </div>
    </section>
  );
}
