import { Check, ShieldAlert, X } from 'lucide-react';
import { BEAM_SPECS } from '../beamConfig';
import type { PendingConfirmation, TargetRect, VisualBeamMode } from '../types';

interface SpeechBubbleProps {
  speech: string;
  action: string;
  beamMode: VisualBeamMode;
  targetRect: TargetRect | null;
  pendingConfirmation: PendingConfirmation | null;
  compact?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}

export function SpeechBubble({
  speech,
  action,
  beamMode,
  targetRect,
  pendingConfirmation,
  compact = false,
  onConfirm,
  onCancel,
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

      {pendingConfirmation && (
        <div className="speech-bubble__confirm">
          <span className="speech-bubble__guard-note">
            <ShieldAlert size={13} />
            <span>2FA / Safety Gate</span>
          </span>
          <div className="speech-bubble__confirm-actions">
            <button
              type="button"
              className="confirm-btn confirm-btn--cancel"
              onClick={onCancel}
            >
              <X size={12} />
              <span>Cancel</span>
            </button>
            <button
              type="button"
              className="confirm-btn confirm-btn--approve"
              onClick={onConfirm}
            >
              <Check size={12} />
              <span>Approve</span>
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
