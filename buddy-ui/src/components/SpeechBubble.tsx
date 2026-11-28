import { Check, ShieldAlert, X } from 'lucide-react';
import { BEAM_SPECS } from '../beamConfig';
import type {
  PendingApproval,
  PendingConfirmation,
  TargetRect,
  VisualBeamMode,
} from '../types';

interface SpeechBubbleProps {
  speech: string;
  action: string;
  beamMode: VisualBeamMode;
  targetRect: TargetRect | null;
  pendingConfirmation: PendingConfirmation | null;
  pendingApproval?: PendingApproval | null;
  approving?: boolean;
  onApprovePending?: () => void;
  onCancelPending?: () => void;
  compact?: boolean;
}

export function SpeechBubble({
  speech,
  action,
  beamMode,
  targetRect,
  pendingConfirmation,
  pendingApproval = null,
  approving = false,
  onApprovePending,
  onCancelPending,
  compact = false,
}: SpeechBubbleProps) {
  const spec = BEAM_SPECS[beamMode];

  return (
    <div
      className={`speech-bubble speech-bubble--${beamMode} ${
        compact ? 'speech-bubble--compact' : ''
      }`}
      role="status"
      aria-live="polite"
    >
      <div className="speech-bubble__meta">
        <span className="speech-bubble__badge">
          <span
            className="status-dot"
            style={{ backgroundColor: spec.accentHex }}
          />
          <span>{action}</span>
        </span>
        {targetRect && !compact && (
          <span className="speech-bubble__coords tabular-nums">
            {Math.round(targetRect.x)}, {Math.round(targetRect.y)}
          </span>
        )}
      </div>

      <p className="speech-bubble__text">{speech}</p>

      {pendingApproval && !pendingConfirmation && (
        <div className="speech-bubble__approval">
          <button
            type="button"
            className="speech-approval-btn speech-approval-btn--confirm"
            disabled={approving}
            onClick={onApprovePending}
          >
            <Check size={12} />
            <span>{approving ? 'Pressing...' : 'Approve (AXPress)'}</span>
          </button>
          <button
            type="button"
            className="speech-approval-btn speech-approval-btn--cancel"
            disabled={approving}
            onClick={onCancelPending}
          >
            <X size={12} />
            <span>Cancel</span>
          </button>
        </div>
      )}

      {pendingConfirmation && !compact && (
        <div className="speech-bubble__confirm-hint">
          <ShieldAlert size={12.5} />
          <span>Crimson lock active — verify via Vonage 2FA to proceed</span>
        </div>
      )}
    </div>
  );
}
