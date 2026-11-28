import { ShieldAlert } from 'lucide-react';
import { BEAM_SPECS } from '../beamConfig';
import type { PendingConfirmation, TargetRect, VisualBeamMode } from '../types';

interface SpeechBubbleProps {
  speech: string;
  action: string;
  beamMode: VisualBeamMode;
  targetRect: TargetRect | null;
  pendingConfirmation: PendingConfirmation | null;
  compact?: boolean;
}

export function SpeechBubble({
  speech,
  action,
  beamMode,
  targetRect,
  pendingConfirmation,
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

      {pendingConfirmation && !compact && (
        <div className="speech-bubble__confirm-hint">
          <ShieldAlert size={12.5} />
          <span>Crimson lock active — verify via Vonage 2FA to proceed</span>
        </div>
      )}
    </div>
  );
}
