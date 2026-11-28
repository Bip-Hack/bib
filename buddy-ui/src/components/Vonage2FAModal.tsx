import { useEffect, useRef, useState, type FormEvent } from 'react';
import { Check, KeyRound, Lock, ShieldAlert, Smartphone, X } from 'lucide-react';
import type {
  PendingConfirmation,
  VonageStartResult,
  VonageVerifyResult,
} from '../types';

interface Vonage2FAModalProps {
  pending: PendingConfirmation | null;
  compact?: boolean;
  onStart2FA: () => Promise<VonageStartResult>;
  onVerify2FA: (
    requestId: string,
    code: string,
    demoCode?: string,
  ) => Promise<VonageVerifyResult>;
  onCancel: () => void;
}

export function Vonage2FAModal({
  pending,
  compact = false,
  onStart2FA,
  onVerify2FA,
  onCancel,
}: Vonage2FAModalProps) {
  const [session, setSession] = useState<VonageStartResult | null>(null);
  const [code, setCode] = useState('');
  const [starting, setStarting] = useState(false);
  const [verifying, setVerifying] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const codeInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    setSession(null);
    setCode('');
    setStarting(false);
    setVerifying(false);
    setError(null);
  }, [pending?.prompt, pending?.action]);

  useEffect(() => {
    if (!pending) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onCancel();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [pending, onCancel]);

  useEffect(() => {
    if (session) {
      codeInputRef.current?.focus();
    }
  }, [session]);

  if (!pending) return null;

  const handleStart = async () => {
    setStarting(true);
    setError(null);
    try {
      const started = await onStart2FA();
      setSession(started);
    } catch {
      setError('Could not initiate Vonage 2FA.');
    } finally {
      setStarting(false);
    }
  };

  const handleVerify = async (event: FormEvent) => {
    event.preventDefault();
    if (!session) return;
    const cleaned = code.replace(/\D/g, '').slice(0, 6);
    if (cleaned.length !== 6) {
      setError('Enter the 6-digit verification code.');
      return;
    }

    setVerifying(true);
    setError(null);
    try {
      const res = await onVerify2FA(session.requestId, cleaned, session.demoCode);
      if (!res.ok) {
        setError(res.error ?? 'Verification failed.');
      }
    } finally {
      setVerifying(false);
    }
  };

  const cardContent = (
    <div
      className={`vonage-card ${compact ? 'vonage-card--compact' : ''}`}
      role="dialog"
      aria-modal={!compact}
      aria-label="Vonage 2FA safety confirmation"
    >
      <div className="vonage-card__header">
        <span className="vonage-badge">
          <ShieldAlert size={13} />
          <span>Vonage 2FA · Safety Gate</span>
        </span>
        <button
          type="button"
          className="icon-btn icon-btn--sm"
          onClick={onCancel}
          aria-label="Cancel protected action"
        >
          <X size={13} />
        </button>
      </div>

      <p className="vonage-card__prompt" title={pending.prompt}>
        “{pending.prompt}”
      </p>
      <p className="vonage-card__reason">{pending.reason}</p>

      {!session ? (
        <div className="vonage-card__actions">
          <button
            type="button"
            className="vonage-btn vonage-btn--cancel"
            onClick={onCancel}
          >
            <X size={13} />
            <span>Cancel</span>
          </button>
          <button
            type="button"
            className="vonage-btn vonage-btn--primary"
            disabled={starting}
            onClick={() => void handleStart()}
          >
            <Smartphone size={13} />
            <span>{starting ? 'Starting...' : 'Start Vonage 2FA'}</span>
          </button>
        </div>
      ) : (
        <form className="vonage-verify-form" onSubmit={(e) => void handleVerify(e)}>
          <div className="vonage-session-row">
            <span className="vonage-session-target">
              <Lock size={11} />
              <span>{session.maskedTarget}</span>
            </span>
            {session.demoCode && (
              <button
                type="button"
                className="vonage-demo-pin tabular-nums"
                onClick={() => {
                  setCode(session.demoCode ?? '');
                  setError(null);
                  codeInputRef.current?.focus();
                }}
                title="Click to autofill demo PIN"
              >
                <KeyRound size={10} />
                <span>PIN {session.demoCode}</span>
              </button>
            )}
          </div>

          <div className="vonage-otp-row">
            <input
              ref={codeInputRef}
              type="text"
              inputMode="numeric"
              autoComplete="one-time-code"
              maxLength={6}
              value={code}
              onChange={(event) => {
                const digits = event.target.value.replace(/\D/g, '').slice(0, 6);
                setCode(digits);
                if (error) setError(null);
              }}
              placeholder="000000"
              className="vonage-otp-input tabular-nums"
              aria-label="6-digit Vonage verification code"
            />
            <button
              type="submit"
              className="vonage-btn vonage-btn--verify"
              disabled={code.length !== 6 || verifying}
            >
              <Check size={13} />
              <span>{verifying ? 'Checking...' : 'Verify'}</span>
            </button>
            <button
              type="button"
              className="vonage-btn vonage-btn--cancel"
              onClick={onCancel}
            >
              <span>Cancel</span>
            </button>
          </div>

          {error && <div className="vonage-error">{error}</div>}
        </form>
      )}
    </div>
  );

  if (compact) {
    return cardContent;
  }

  return <div className="vonage-backdrop">{cardContent}</div>;
}
