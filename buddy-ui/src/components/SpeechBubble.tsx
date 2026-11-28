import { Check, Database, ExternalLink, Globe, ShieldAlert, X } from 'lucide-react';
import { BEAM_SPECS } from '../beamConfig';
import type {
  PendingApproval,
  PendingConfirmation,
  ResearchSource,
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
  sourceMode?: 'offline' | 'online';
  sourceLabel?: string;
  searchSources?: ResearchSource[];
  cloudBytes?: number;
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
  sourceMode = 'offline',
  sourceLabel = '',
  searchSources = [],
  cloudBytes = 0,
  compact = false,
}: SpeechBubbleProps) {
  const spec = BEAM_SPECS[beamMode];
  const isOnline = sourceMode === 'online';
  const isMemory = !isOnline && action.toUpperCase() === 'MEMORY';

  return (
    <div
      className={`speech-bubble speech-bubble--${beamMode} ${
        isOnline ? 'speech-bubble--online' : ''
      } ${compact ? 'speech-bubble--compact' : ''}`}
      role="status"
      aria-live="polite"
    >
      <div className="speech-bubble__meta">
        <span className="speech-bubble__badge-group">
          <span className="speech-bubble__badge">
            <span
              className="status-dot"
              style={{ backgroundColor: isOnline ? '#38bdf8' : spec.accentHex }}
            />
            <span>{action}</span>
          </span>
          {isOnline && (
            <span
              className="speech-source-badge speech-source-badge--online"
              title={`Answered online via Tavily (${cloudBytes} bytes sent)`}
            >
              <Globe size={10} />
              <span>{sourceLabel || 'Online · Tavily'}</span>
              {cloudBytes > 0 && (
                <span className="speech-source-badge__bytes tabular-nums">
                  {cloudBytes} B
                </span>
              )}
            </span>
          )}
          {isMemory && (
            <span
              className="speech-source-badge speech-source-badge--memory"
              title="Answered 100% offline from local ClickHouse chDB SQL memory"
            >
              <Database size={10} />
              <span>chDB Memory · Offline</span>
            </span>
          )}
        </span>
        {targetRect && !compact && (
          <span className="speech-bubble__coords tabular-nums">
            {Math.round(targetRect.x)}, {Math.round(targetRect.y)}
          </span>
        )}
      </div>

      <p className="speech-bubble__text">{speech}</p>

      {isOnline && searchSources.length > 0 && (
        <div className="speech-bubble__sources" aria-label="Online Tavily sources">
          {searchSources.slice(0, compact ? 2 : 3).map((src, idx) => (
            <a
              key={`${src.url}-${idx}`}
              href={src.url}
              target="_blank"
              rel="noopener noreferrer"
              className="speech-source-link"
              title={src.title}
            >
              <ExternalLink size={10} />
              <span className="speech-source-link__domain">
                {src.domain || src.title}
              </span>
            </a>
          ))}
        </div>
      )}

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
