import { useCallback, useEffect, useRef, useState } from 'react';
import { Delete } from 'lucide-react';
import type { PendingConfirmation, VonageStartResult, VonageVerifyResult } from '../types';

// The safety hold. A risky action is frozen until the user proves it's them with a one-time
// code from Vonage Verify. Only the offline simulation's own hold takes the preview code; a hold
// the engine raised stays blocked while the engine is unreachable. Lives inside the
// voice surface, so the line BIP was saying becomes this card instead of a modal popping over it.

interface SafetyHoldProps {
  pending: PendingConfirmation;
  compact?: boolean;
  onStart: () => Promise<VonageStartResult>;
  onVerify: (requestId: string, code: string, demoCode?: string) => Promise<VonageVerifyResult>;
  onCancel: () => void;
}

const KEYS = ['1', '2', '3', '4', '5', '6', '7', '8', '9', '', '0', 'del'] as const;

function groupCode(code: string): string {
  return code.length === 6 ? `${code.slice(0, 3)} ${code.slice(3)}` : code;
}

export function SafetyHold({ pending, compact = false, onStart, onVerify, onCancel }: SafetyHoldProps) {
  const [session, setSession] = useState<VonageStartResult | null>(null);
  const [code, setCode] = useState('');
  const [starting, setStarting] = useState(false);
  const [verifying, setVerifying] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [wrong, setWrong] = useState(0);
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    setSession(null);
    setCode('');
    setError(null);
    setStarting(false);
    setVerifying(false);
  }, [pending.prompt, pending.action]);

  useEffect(() => {
    if (session) inputRef.current?.focus({ preventScroll: true });
  }, [session]);

  const start = async () => {
    setStarting(true);
    setError(null);
    try {
      setSession(await onStart());
    } catch (err) {
      setError(err instanceof Error && err.message ? err.message : 'Couldn’t send a code. Try again, or cancel.');
    } finally {
      setStarting(false);
    }
  };

  const verify = useCallback(
    async (candidate: string) => {
      if (!session || candidate.length !== 6 || verifying) return;
      setVerifying(true);
      setError(null);
      try {
        const result = await onVerify(session.requestId, candidate, session.demoCode);
        if (!result.ok) {
          setError(result.error ?? 'That code doesn’t match.');
          setWrong((n) => n + 1);
          setCode('');
        }
      } finally {
        setVerifying(false);
      }
    },
    [onVerify, session, verifying],
  );

  const update = (next: string) => {
    const digits = next.replace(/\D/g, '').slice(0, 6);
    setCode(digits);
    if (error) setError(null);
    if (digits.length === 6) void verify(digits);
  };

  const press = (key: (typeof KEYS)[number]) => {
    if (!key) return;
    if (key === 'del') update(code.slice(0, -1));
    else update(code + key);
    inputRef.current?.focus({ preventScroll: true });
  };

  return (
    <div className={`hold ${compact ? 'hold--compact' : ''}`}>
      <div className="hold__head">
        <p className="hold__title">Hold. Confirm to continue.</p>
        <p className="hold__what" title={pending.prompt}>
          “{pending.prompt}”
        </p>
        {!compact && <p className="hold__why">{pending.reason}</p>}
      </div>

      {!session ? (
        <div className="hold__actions">
          <button type="button" className="btn btn--quiet" onClick={onCancel}>
            Cancel <span className="keyhint">esc</span>
          </button>
          <button
            type="button"
            className="btn btn--danger"
            disabled={starting}
            onClick={() => void start()}
            autoFocus
          >
            {starting ? 'Sending…' : 'Text me a code'}
          </button>
        </div>
      ) : (
        <div className="hold__verify">
          <label className={compact ? 'sr-only' : 'hold__label'} htmlFor="bip-hold-code">
            {session.liveFromEngine
              ? `Code sent to ${session.maskedTarget}`
              : 'Engine offline: use the preview code'}
          </label>
          <div className="code" data-wrong={wrong > 0 && error ? 'true' : 'false'} key={wrong}>
            <input
              id="bip-hold-code"
              ref={inputRef}
              className="code__input"
              inputMode="numeric"
              autoComplete="one-time-code"
              maxLength={6}
              value={code}
              disabled={verifying}
              onChange={(event) => update(event.target.value)}
              aria-describedby="bip-hold-status"
            />
            {Array.from({ length: 6 }, (_, i) => (
              <span
                key={i}
                className="code__slot"
                data-filled={i < code.length}
                data-caret={i === code.length && !verifying}
                aria-hidden="true"
              >
                {code[i] ?? ''}
              </span>
            ))}
          </div>

          <div className="keypad" role="group" aria-label="Keypad">
            {KEYS.map((key, i) =>
              key === '' ? (
                <span key={i} aria-hidden="true" />
              ) : (
                <button
                  key={i}
                  type="button"
                  className="keypad__key"
                  disabled={verifying}
                  onClick={() => press(key)}
                  aria-label={key === 'del' ? 'Delete last digit' : key}
                >
                  {key === 'del' ? <Delete size={compact ? 15 : 18} strokeWidth={1.75} /> : key}
                </button>
              ),
            )}
          </div>

          <div className="hold__foot">
            <p id="bip-hold-status" className="hold__status" data-error={error ? 'true' : 'false'} aria-live="polite">
              {verifying
                ? 'Checking…'
                : error ?? (compact ? (session.liveFromEngine ? `Sent to ${session.maskedTarget}` : 'Preview code') : '')}
            </p>
            <div className="hold__foot-actions">
              {session.demoCode && (
                <button
                  type="button"
                  className="btn btn--quiet btn--sm"
                  onClick={() => update(session.demoCode ?? '')}
                  title="Fill the preview code"
                >
                  Use <span className="mono tabular">{groupCode(session.demoCode)}</span>
                </button>
              )}
              <button type="button" className="btn btn--quiet btn--sm" onClick={onCancel}>
                Cancel
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
