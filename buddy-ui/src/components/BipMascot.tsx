import type { MascotState } from '../bip/mood';
import { BipEyes } from './BipEyes';

// The BIP mascot slot ("Loaf": a fluffy black loaf cat). Same state API the live version will
// take (state + eye colour + level). For now: the chosen render with its baked-in eyes removed,
// and BIP's real eyes drawn live on top, so every state (listening, alarm, happy...) shows on
// the actual character. A 2.5D animated build will replace these internals later; keep the props.
//
// Variants:
//   stage  the whole character, softly vignetted into the page (full panel)
//   badge  a round portrait of the face (overlay, next to the cursor)

export type MascotVariant = 'stage' | 'badge';

interface BipMascotProps {
  state: MascotState;
  eyeColor: string;
  level?: number;
  variant?: MascotVariant;
  follow?: boolean;
  className?: string;
  label: string;
  onPoke?: () => void;
}

const BODY_SRC = '/bip/loaf-body.webp';

export function BipMascot({
  state,
  eyeColor,
  level = 0,
  variant = 'stage',
  follow = true,
  className,
  label,
  onPoke,
}: BipMascotProps) {
  return (
    <div
      className={`bip-mascot bip-mascot--${variant} ${className ?? ''}`}
      data-state={state}
      role="img"
      aria-label={label}
      onClick={onPoke}
    >
      <div className="bip-mascot__frame">
        <div className="bip-mascot__body">
          <img src={BODY_SRC} alt="" draggable={false} decoding="async" />
          <BipEyes className="bip-mascot__eyes" state={state} color={eyeColor} level={level} follow={follow} />
        </div>
      </div>
    </div>
  );
}
