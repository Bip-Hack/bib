import { useEffect, useRef, useState } from 'react';
import { bip } from '../bip';
import { useInView } from '../hooks/useMedia';
import { CheckGlyph, CopyGlyph, GitHubMark, OptionGlyph } from './icons';
import { REPO } from './MenuBar';

const COMMANDS = ['brew install llama.cpp', 'git clone https://github.com/Bip-Hack/bib && cd bib', './start-sample.sh'];

function CopyButton({ text }: { text: string }) {
  const [done, setDone] = useState(false);
  return (
    <button
      type="button"
      className="copy"
      aria-label={done ? 'Copied' : 'Copy commands'}
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(text);
          setDone(true);
          window.setTimeout(() => setDone(false), 1600);
        } catch {
          /* clipboard blocked: the text is selectable */
        }
      }}
    >
      {done ? <CheckGlyph /> : <CopyGlyph />}
      <span>{done ? 'Copied' : 'Copy'}</span>
    </button>
  );
}

export function Install() {
  const endRef = useRef<HTMLDivElement>(null);
  const atEnd = useInView(endRef, 0.6);

  useEffect(() => {
    if (atEnd) bip.request('footer', 'sleepy');
    else bip.release('footer');
    return () => bip.release('footer');
  }, [atEnd]);

  return (
    <>
      <section id="install" className="section install" aria-labelledby="install-title">
        <div className="install-grid">
          <div>
            <h2 id="install-title" className="display h2">
              Run it on your Mac.
            </h2>
            <ul className="reqs">
              <li>macOS 14 or later on Apple Silicon</li>
              <li>Accessibility permission for BIP</li>
              <li>llama.cpp, uv (Python 3.12), Node.js, Xcode 16+</li>
              <li>
                A cached GGUF model, or fetch the base Qwen3.5-2B once with <span className="mono nowrap">--download-2b</span>
              </li>
            </ul>
          </div>
          <div className="code-block">
            <div className="code-block-bar">
              <span>Terminal</span>
              <CopyButton text={COMMANDS.join('\n')} />
            </div>
            <pre className="mono">
              {COMMANDS.map((c) => (
                <span key={c} className="code-line">
                  <span className="t-dim" aria-hidden="true">
                    ${' '}
                  </span>
                  {c}
                  {'\n'}
                </span>
              ))}
            </pre>
            <p className="code-note">
              First run builds the Accessibility helper and the engine, then starts llama-server on :8080, the engine on :8765, the
              buddy UI on :5173 and the Mac app. Point it at the Distil student with{' '}
              <span className="mono">PLOV_MODEL_PATH=/path/to/model.gguf ./start-sample.sh</span>.
            </p>
          </div>
        </div>
      </section>

      <footer className="closing" ref={endRef}>
        <p className="display closing-line">
          Hold <span className="closing-key"><OptionGlyph size={44} title="Option" /></span> Space.
          <br />
          <span className="muted-strong">Ask anything.</span>
        </p>
        <a className="gh-btn" href={REPO} target="_blank" rel="noreferrer">
          <GitHubMark size={18} />
          Bip-Hack/bib
        </a>
        <div className="colophon">
          <span>BIP. Built for Big Berlin Hack 2026, Distil Labs “Going Offline” track.</span>
          <span>MIT licensed. See THIRD_PARTY_NOTICES.md for open-source attributions.</span>
        </div>
      </footer>
    </>
  );
}
