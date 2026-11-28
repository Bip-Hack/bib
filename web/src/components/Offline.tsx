import { useEffect, useRef, useState } from 'react';
import { bip } from '../bip';
import { useStore, wifi } from '../state';

const LSOF = "lsof -nP -iTCP -sTCP:LISTEN | grep -E 'llama-ser|python|node'";

const LISTEN = [
  ['llama-ser', '127.0.0.1:8080', 'the model'],
  ['python3', '127.0.0.1:8765', 'the engine'],
  ['node', '127.0.0.1:5173', 'the buddy UI'],
] as const;

const STACK = [
  {
    verb: 'Hears',
    what: 'Push-to-talk speech-to-text, on device. Apple’s recogniser first, whisper-cli as the fallback.',
    who: null,
  },
  {
    verb: 'Reads',
    what: 'The frontmost app’s Accessibility tree: up to 150 nodes captured, pruned to the 60 that matter, sent as compact JSON. Text only.',
    who: null,
  },
  {
    verb: 'Decides',
    what: 'A small Qwen trained by Distil Labs runs in llama-server on Metal, bound to 127.0.0.1. It answers with one six-key JSON decision, nothing else.',
    who: 'Distil Labs',
  },
  {
    verb: 'Checks',
    what: 'A host-side guard screens every destructive request before any Accessibility call. High risk needs a one-time code.',
    who: 'Vonage Verify',
  },
  {
    verb: 'Speaks',
    what: 'Gradium Phonon (phonon-31m-en, Apache-2.0) runs in-process and streams the reply sentence by sentence. Talk over it and it stops.',
    who: 'Gradium',
  },
  {
    verb: 'Remembers',
    what: 'Every action, latency and safety event lands in chDB, ClickHouse embedded in the engine. Each row records bytes_sent_cloud. Offline it writes 0.',
    who: 'ClickHouse',
  },
];

function Terminal({ online, runId }: { online: boolean; runId: number }) {
  const [shown, setShown] = useState(99);
  useEffect(() => {
    if (runId === 0) return;
    setShown(0);
    let i = 0;
    const id = window.setInterval(() => {
      i += 1;
      setShown(i);
      if (i > 7) window.clearInterval(id);
    }, 140);
    return () => window.clearInterval(id);
  }, [runId]);

  return (
    <figure className="term" aria-label="Terminal: checking that BIP only listens on this Mac">
      <div className="term-bar" aria-hidden="true">
        <div className="sw-lights">
          <i />
          <i />
          <i />
        </div>
        <span>zsh</span>
      </div>
      <pre className="term-body mono">
        {!online && <span className="t-dim">{'# Wi-Fi: off\n'}</span>}
        <span className="t-cmd">
          <span className="t-dim">$ </span>
          {LSOF}
          {'\n'}
        </span>
        {LISTEN.map(([proc, addr, note], i) =>
          shown > i ? (
            <span key={proc} className="t-row">
              {proc.padEnd(10)} <span className="t-hi">{addr}</span> (LISTEN) <span className="t-dim t-note"># {note}</span>
              {'\n'}
            </span>
          ) : null,
        )}
        {shown > 3 && (
          <span className="t-cmd">
            <span className="t-dim">$ </span>curl -s http://127.0.0.1:8765/api/stats{'\n'}
          </span>
        )}
        {shown > 4 && (
          <span className="t-row">
            {'{ …, '}
            <span className="t-hi">"bytes_sent_cloud": 0</span>
            {' }'}
            {'\n'}
          </span>
        )}
      </pre>
      <figcaption className="term-cap">Abridged output of the offline check in the README. Every listener is on 127.0.0.1.</figcaption>
    </figure>
  );
}

export function Offline() {
  const online = useStore(wifi);
  const [runId, setRunId] = useState(0);
  const switchRef = useRef<HTMLButtonElement>(null);

  const flip = () => {
    const next = !online;
    wifi.set(next);
    setRunId((n) => n + 1);
    // BIP glances up at the menu-bar Wi-Fi icon, then shrugs it off
    const icon = document.getElementById('menubar-wifi');
    if (icon) {
      bip.setFocus(() => icon.getBoundingClientRect());
      window.setTimeout(() => {
        bip.setFocus(null);
        if (!next) bip.celebrate(800);
      }, 900);
    }
  };

  useEffect(() => () => wifi.set(true), []);

  return (
    <section id="offline" className="section offline" aria-labelledby="offline-title">
      <div className="offline-top">
        <div className="offline-copy">
          <h2 id="offline-title" className="display h2">
            Turn Wi‑Fi off.
            <br />
            <span className="muted-strong">Nothing changes.</span>
          </h2>
          <p className="lede">
            That’s the whole trick. The model, the voice, the screen reading and the logs all run on this Mac. No GPU server, no
            cloud fallback hiding in the loop. Go on, flip it.
          </p>
          <div className="big-switch-row">
            <button
              ref={switchRef}
              type="button"
              role="switch"
              aria-checked={online}
              className="big-switch"
              onClick={flip}
              aria-label="Wi-Fi"
            >
              <span className="big-switch-knob" />
            </button>
            <div className="big-switch-text">
              <span className="big-switch-name">Wi-Fi</span>
              <span className="big-switch-state" aria-live="polite">
                {online ? 'On' : 'Off. BIP didn’t notice.'}
              </span>
            </div>
          </div>
        </div>
        <Terminal online={online} runId={runId} />
      </div>

      <div className="stack" aria-label="What runs on your Mac">
        <h3 className="sr-only">Everything in the loop, and where it runs</h3>
        <ol className="stack-list">
          {STACK.map((s) => (
            <li key={s.verb} className="stack-row">
              <span className="stack-verb display">{s.verb}</span>
              <span className="stack-what">{s.what}</span>
              <span className="stack-who">{s.who ?? 'on your Mac'}</span>
            </li>
          ))}
        </ol>
        <p className="fine stack-note">
          Measured in the feasibility run on an Apple M1 Max, before the Distil student existed: reading the Accessibility tree took{' '}
          <span className="mono">33–108 ms</span>, a local decision with Qwen3.5-0.8B (Q4) about <span className="mono">240 ms</span> warm,
          and a log write <span className="mono">2.7 ms</span>. Numbers for the trained model will come from the held-out eval.
        </p>
        <p className="fine stack-note">
          Not in the offline loop: Tavily is not called in this build (BIP stops at the search query). There is no Aikido config in the
          repo; the code follows what a scan checks for, with every server on 127.0.0.1 and keys only in a local .env.
        </p>
      </div>
    </section>
  );
}
