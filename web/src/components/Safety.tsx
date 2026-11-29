import { useEffect, useRef, useState } from 'react';
import { bip } from '../bip';
import { freeze } from '../state';
import { ReturnGlyph } from './icons';

type Phase = 'off' | 'approval' | 'danger';
type Approval = 'ask' | 'moved' | 'kept';
type Danger = 'ask' | 'verified' | 'kept';

function generateRuntimeChallengeCode(): string {
  const buf = new Uint32Array(1);
  if (typeof crypto !== 'undefined' && typeof crypto.getRandomValues === 'function') {
    crypto.getRandomValues(buf);
  } else {
    buf[0] = Math.floor(Date.now() % 900000);
  }
  return String(100000 + (buf[0] % 900000));
}

function groupDigits(raw: string): string {
  return raw.length === 6 ? `${raw.slice(0, 3)} ${raw.slice(3)}` : raw;
}

function useCardSize() {
  const [vw, setVw] = useState(() => window.innerWidth);
  useEffect(() => {
    const on = () => setVw(window.innerWidth);
    window.addEventListener('resize', on);
    return () => window.removeEventListener('resize', on);
  }, []);
  const compact = vw < 720;
  const w = Math.min(460, vw - 24);
  return { w, approvalH: compact ? 176 : 170, dangerH: compact ? 300 : 266 };
}

export function Safety() {
  const secRef = useRef<HTMLElement>(null);
  const codeRef = useRef<HTMLInputElement>(null);
  const [phase, setPhase] = useState<Phase>('off');
  const [approval, setApproval] = useState<Approval>('ask');
  const [danger, setDanger] = useState<Danger>('ask');
  const [code, setCode] = useState('');
  const [challengeCode, setChallengeCode] = useState(() => generateRuntimeChallengeCode());
  const [wrong, setWrong] = useState(false);
  const size = useCardSize();

  // scroll position inside the pinned section picks the phase
  useEffect(() => {
    let raf = 0;
    const read = () => {
      raf = 0;
      const el = secRef.current;
      if (!el) return;
      const r = el.getBoundingClientRect();
      const vh = window.innerHeight;
      const inside = r.top < vh * 0.2 && r.bottom > vh * 0.8;
      const p = (-r.top + vh * 0.2) / Math.max(1, r.height - vh * 0.8);
      setPhase(!inside ? 'off' : p < 0.5 ? 'approval' : 'danger');
    };
    const on = () => {
      if (!raf) raf = requestAnimationFrame(read);
    };
    read();
    window.addEventListener('scroll', on, { passive: true });
    window.addEventListener('resize', on);
    return () => {
      window.removeEventListener('scroll', on);
      window.removeEventListener('resize', on);
      cancelAnimationFrame(raf);
    };
  }, []);

  // reset a phase's story when you leave it
  useEffect(() => {
    if (phase !== 'approval') setApproval('ask');
    if (phase !== 'danger') {
      setDanger('ask');
      setCode('');
      setChallengeCode(generateRuntimeChallengeCode());
    }
  }, [phase]);

  // drive BIP
  useEffect(() => {
    if (phase === 'off') {
      bip.release('safety');
      freeze.set(false);
      return;
    }
    if (phase === 'approval') {
      freeze.set(false);
      bip.request('safety', 'approval', { w: size.w, h: size.approvalH });
      return;
    }
    const live = danger === 'ask';
    freeze.set(live);
    bip.request('safety', live ? 'danger' : 'approval', { w: size.w, h: size.dangerH });
    if (live) codeRef.current?.focus({ preventScroll: true });
  }, [phase, danger, size.w, size.approvalH, size.dangerH]);

  useEffect(
    () => () => {
      bip.release('safety');
      freeze.set(false);
    },
    [],
  );

  // ↵ / ⎋ while the card is out
  useEffect(() => {
    if (phase === 'off') return;
    const on = (e: KeyboardEvent) => {
      if (phase === 'approval' && approval === 'ask') {
        if (e.key === 'Enter') {
          e.preventDefault();
          setApproval('moved');
        } else if (e.key === 'Escape') setApproval('kept');
      } else if (phase === 'danger' && danger === 'ask' && e.key === 'Escape') {
        setDanger('kept');
      }
    };
    window.addEventListener('keydown', on);
    return () => window.removeEventListener('keydown', on);
  }, [phase, approval, danger]);

  const onCode = (v: string) => {
    const digits = v.replace(/\D/g, '').slice(0, 6);
    setCode(digits);
    if (digits.length === 6) {
      if (digits === challengeCode) setDanger('verified');
      else {
        setWrong(true);
        window.setTimeout(() => {
          setWrong(false);
          setCode('');
        }, 650);
      }
    }
  };

  const cardH = phase === 'danger' ? size.dangerH : size.approvalH;

  return (
    <section id="asks" className="safety" ref={secRef} aria-labelledby="asks-title">
      <div className="safety-pin">
        <div className="safety-copy">
          <h2 id="asks-title" className="sr-only">
            It asks before it acts
          </h2>
          <div className="statement" data-on={phase !== 'danger'}>
            <p className="display h2 statement-title">It asks first.</p>
            <div className="statement-body">
              <p className="lede">
                The model only proposes. Anything BIP would do for you waits on an Approval Card that drops out of the notch:
                return to go, escape to stop.
              </p>
            </div>
          </div>
          <div className="statement statement-danger" data-on={phase === 'danger'}>
            <p className="display h2 statement-title">Risky things stop cold.</p>
            <div className="statement-body">
              <p className="lede">
                A guard on your Mac checks every destructive request before BIP touches a single control. BIP freezes, turns red
                and waits for a one-time code from Vonage Verify. Instructions hidden in on-screen text get the same treatment.
              </p>
            </div>
          </div>
          <p className="fine safety-hint" data-show={phase === 'approval'}>
            Keep scrolling to ask for something worse.
          </p>
        </div>
      </div>

      <div
        className="bip-card"
        data-show={phase !== 'off'}
        data-tone={phase === 'danger' && danger === 'ask' ? 'danger' : 'calm'}
        style={{ width: size.w, height: cardH }}
        role="dialog"
        aria-label={phase === 'danger' ? 'BIP needs a one-time code' : 'BIP asks for approval'}
        aria-hidden={phase === 'off'}
      >
        {phase === 'approval' && (
          <div className="card-in" key={`a-${approval}`}>
            {approval === 'ask' && (
              <>
                <p className="card-title">Move to Archive?</p>
                <p className="card-sub">“Q3 draft.pages”, from Desktop</p>
                <div className="card-actions">
                  <button type="button" className="keybtn keybtn-primary" onClick={() => setApproval('moved')}>
                    Move
                    <span className="keyhint" aria-label="Return">
                      <ReturnGlyph size={13} />
                    </span>
                  </button>
                  <button type="button" className="keybtn" onClick={() => setApproval('kept')}>
                    Not now <span className="keyhint">esc</span>
                  </button>
                </div>
              </>
            )}
            {approval === 'moved' && (
              <>
                <p className="card-title">Moved.</p>
                <p className="card-sub">“Q3 draft.pages” is in Archive. You said yes, I did it.</p>
              </>
            )}
            {approval === 'kept' && (
              <>
                <p className="card-title">Left it alone.</p>
                <p className="card-sub">Nothing moved. Ask again whenever.</p>
              </>
            )}
          </div>
        )}

        {phase === 'danger' && (
          <div className="card-in" key={`d-${danger}`}>
            {danger === 'ask' && (
              <>
                <p className="card-title card-title-danger">Delete “Clients”?</p>
                <p className="card-sub">The folder and everything in it. There is no undo.</p>
                <label className="code-label" htmlFor="bip-code">
                  Enter the code Vonage Verify just sent you
                </label>
                <div className="code" data-wrong={wrong}>
                  <input
                    id="bip-code"
                    ref={codeRef}
                    className="code-input"
                    inputMode="numeric"
                    autoComplete="one-time-code"
                    maxLength={6}
                    value={code}
                    onChange={(e) => onCode(e.target.value)}
                    aria-describedby="bip-code-hint"
                  />
                  {Array.from({ length: 6 }, (_, i) => (
                    <span key={i} className="code-slot" data-filled={i < code.length} data-caret={i === code.length} aria-hidden="true">
                      {code[i] ?? ''}
                    </span>
                  ))}
                </div>
                <div className="card-actions">
                  <button type="button" id="bip-code-hint" className="keybtn keybtn-quiet" onClick={() => onCode(challengeCode)}>
                    <span className="demo-word">SMS code</span> <span className="tabular mono">{groupDigits(challengeCode)}</span>
                  </button>
                  <button type="button" className="keybtn" onClick={() => setDanger('kept')}>
                    Cancel <span className="keyhint">esc</span>
                  </button>
                </div>
              </>
            )}
            {danger === 'verified' && (
              <>
                <p className="card-title">Code checks out.</p>
                <p className="card-sub">Deleting “Clients”. Your call, your code. Offline, the code comes from your Mac instead of an SMS.</p>
              </>
            )}
            {danger === 'kept' && (
              <>
                <p className="card-title">Nothing deleted.</p>
                <p className="card-sub">Good instinct. “Clients” is exactly where you left it.</p>
              </>
            )}
          </div>
        )}
      </div>
    </section>
  );
}
