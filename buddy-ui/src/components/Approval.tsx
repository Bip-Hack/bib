import { useEffect, useRef } from 'react';
import { CornerDownLeft } from 'lucide-react';
import type { PendingApproval } from '../types';

// "Approve this step?" BIP found the control and is waiting for a yes before it presses anything.

interface ApprovalProps {
  pending: PendingApproval;
  busy: boolean;
  meta?: string;
  compact?: boolean;
  onApprove: () => void;
  onCancel: () => void;
}

function verbFor(action: string): string {
  const a = action.toLowerCase();
  if (a.includes('type')) return 'type into';
  if (a.includes('open')) return 'open';
  if (a.includes('scroll')) return 'scroll';
  return 'press';
}

export function Approval({ pending, busy, meta, compact = false, onApprove, onCancel }: ApprovalProps) {
  const approveRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    approveRef.current?.focus({ preventScroll: true });
  }, [pending.actionId]);

  const target = pending.targetLabel.trim();
  const title = target ? `Press “${target}”?` : 'Approve this step?';
  const app = pending.app && pending.app !== 'Active App' ? pending.app : null;

  return (
    <div className={`approval ${compact ? 'approval--compact' : ''}`}>
      <p className="card__title">{title}</p>
      <p className="card__sub">
        {app ? `${app}. ` : ''}
        BIP wants to {verbFor(pending.action)} {target ? 'it' : 'this'} for you. {pending.speech}
      </p>
      <div className="card__foot">
        {meta && !compact && <span className="card__meta mono tabular">{meta}</span>}
        <div className="card__actions">
          <button type="button" className="btn btn--quiet" onClick={onCancel} disabled={busy}>
            Cancel {!compact && <span className="keyhint">esc</span>}
          </button>
          <button ref={approveRef} type="button" className="btn btn--primary" onClick={onApprove} disabled={busy}>
            {busy ? 'Pressing…' : 'Approve'}
            {!compact && !busy && (
              <span className="keyhint" aria-label="Return">
                <CornerDownLeft size={12} strokeWidth={2} />
              </span>
            )}
          </button>
        </div>
      </div>
    </div>
  );
}
