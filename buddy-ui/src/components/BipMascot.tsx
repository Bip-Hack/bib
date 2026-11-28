import { useEffect, useRef, useState } from 'react';
import type { MascotState } from '../bip/mood';
import { createBip, type BipCat, type BipCatState } from '../bip/bipCat.js';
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
// The live cat follows the pointer itself; `follow` only applies to the static fallback eyes.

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
  const liveRef = useRef<HTMLDivElement>(null);
  const catRef = useRef<BipCat | null>(null);
  const [live, setLive] = useState(false);

  // The live three.js cat (built from the approved render). If WebGL fails, the static render
  // with code-drawn eyes below stays visible.
  useEffect(() => {
    const el = liveRef.current;
    if (!el) return;
    try {
      catRef.current = createBip(el, { quality: variant === 'badge' ? 'low' : 'medium', eyeColor, state: state as BipCatState });
      setLive(true);
    } catch {
      catRef.current = null;
    }
    return () => {
      catRef.current?.destroy();
      catRef.current = null;
    };
    // mount once per variant
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [variant]);
  useEffect(() => { catRef.current?.setState(state as BipCatState); }, [state]);
  useEffect(() => { catRef.current?.setEyeColor(eyeColor); }, [eyeColor]);
  useEffect(() => { catRef.current?.setLevel(level); }, [level]);

  return (
    <div
      className={`bip-mascot bip-mascot--${variant} ${className ?? ''}`}
      data-state={state}
      data-live={live ? 'true' : 'false'}
      role="img"
      aria-label={label}
      onClick={onPoke}
    >
      <div className="bip-mascot__frame">
        <div className="bip-mascot__body">
          <img src={BODY_SRC} alt="" draggable={false} decoding="async" />
          <BipEyes className="bip-mascot__eyes" state={state} color={eyeColor} level={level} follow={follow} />
        </div>
        <div ref={liveRef} className="bip-mascot__live" aria-hidden="true" />
      </div>
    </div>
  );
}
