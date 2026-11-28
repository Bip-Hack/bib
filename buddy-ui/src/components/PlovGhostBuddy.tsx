/**
 * PlovGhostBuddy — Plovik's fluffy white furry Ghost companion avatar.
 *
 * Uses the open-source `bot-avatars` Ghost (`type="ghost"`, `shading="fabric"`, `face="eyes"`)
 * by Jakub Antalik (https://libraries.dev/bots, MIT License) paired with Plovik's expressive
 * 60fps damped cursor/AX-target tracking, point/fly swoop, aurora thinking halo, happy bounce,
 * and 2FA caution glow. Preserves full Outfit Wardrobe and F13 custom SVG silhouette support.
 */
import { useEffect, useId, useRef } from 'react';
import { BotAvatar, type BotAvatarState } from 'bot-avatars';
import {
  GHOST_SILHOUETTE_PATH,
  PLOV_GHOST_FUR_DEFAULTS,
  clampGhostGaze,
  computePointSwoop,
  stepDampedVector,
  type GhostVector2D,
  type PlovGhostPosture,
} from '../ghostPhysics';
import type { BuddyOutfit, TargetRect } from '../types';

export interface PlovGhostBuddyProps {
  outfit: BuddyOutfit;
  posture: PlovGhostPosture;
  size: number;
  reducedMotion: boolean;
  targetRect?: TargetRect | null;
  whirl?: number;
  onClick?: () => void;
  ariaLabel?: string;
}

function resolveBotAvatarState(posture: PlovGhostPosture): BotAvatarState {
  if (posture === 'sleeping') {
    return 'sleeping';
  }
  if (posture === 'thinking' || posture === 'listening') {
    return 'working';
  }
  return 'default';
}

export function PlovGhostBuddy({
  outfit,
  posture,
  size,
  reducedMotion,
  targetRect = null,
  whirl = 0,
  onClick,
  ariaLabel,
}: PlovGhostBuddyProps) {
  const filterId = `plov-ghost-fur-${useId().replace(/:/g, '')}`;
  const stageRef = useRef<HTMLDivElement | null>(null);
  const rigRef = useRef<HTMLDivElement | null>(null);

  const activeCustomPath = outfit.customPath ?? undefined;
  const isGhostShape = !activeCustomPath && outfit.type === 'ghost';
  const avatarState = resolveBotAvatarState(posture);

  useEffect(() => {
    const rigEl = rigRef.current;
    const stageEl = stageRef.current;
    if (!rigEl || !stageEl) return;

    if (reducedMotion || posture === 'sleeping') {
      rigEl.style.transform = 'translate3d(0px, 0px, 0px) rotate(0deg)';
      return;
    }

    const pos: GhostVector2D = { x: 0, y: 0 };
    const vel: GhostVector2D = { x: 0, y: 0 };
    const pointerGoal: GhostVector2D = { x: 0, y: 0 };
    let hasPointer = false;
    let rafId = 0;
    let lastTime = 0;

    const computeCurrentGoal = (): { tx: number; ty: number; tilt: number } => {
      const scale = size / 144;
      if (posture === 'point' && targetRect) {
        const swoop = computePointSwoop(
          targetRect,
          window.innerWidth || 1440,
          window.innerHeight || 900,
          18 * scale,
          11.5,
        );
        return {
          tx: swoop.offsetX + pointerGoal.x * 3 * scale,
          ty: swoop.offsetY + pointerGoal.y * 2.5 * scale,
          tilt: swoop.tiltDeg + pointerGoal.x * 2,
        };
      }

      if (hasPointer) {
        const maxShift = 7.5 * scale;
        return {
          tx: pointerGoal.x * maxShift,
          ty: pointerGoal.y * (maxShift * 0.72),
          tilt: pointerGoal.x * 5.2,
        };
      }

      return { tx: 0, ty: 0, tilt: 0 };
    };

    let currentTilt = 0;
    let tiltVel = 0;

    const tick = (now: number) => {
      rafId = 0;
      const dt = lastTime ? Math.min(0.05, (now - lastTime) / 1000) : 1 / 60;
      lastTime = now;

      const goal = computeCurrentGoal();
      const step = stepDampedVector(pos, vel, { x: goal.tx, y: goal.ty }, dt, 175, 22);
      pos.x = step.position.x;
      pos.y = step.position.y;
      vel.x = step.velocity.x;
      vel.y = step.velocity.y;

      const tiltStep = stepDampedVector(
        { x: currentTilt, y: 0 },
        { x: tiltVel, y: 0 },
        { x: goal.tilt, y: 0 },
        dt,
        165,
        21,
      );
      currentTilt = tiltStep.position.x;
      tiltVel = tiltStep.velocity.x;

      rigEl.style.transform = `translate3d(${pos.x.toFixed(2)}px, ${pos.y.toFixed(2)}px, 0px) rotate(${currentTilt.toFixed(2)}deg)`;

      if (!step.settled || !tiltStep.settled) {
        rafId = window.requestAnimationFrame(tick);
      } else {
        lastTime = 0;
      }
    };

    const wake = () => {
      if (!rafId && !document.hidden) {
        rafId = window.requestAnimationFrame(tick);
      }
    };

    const onPointerMove = (event: PointerEvent) => {
      if (event.pointerType === 'touch') return;
      const rect = stageEl.getBoundingClientRect();
      const centerX = rect.left + rect.width * 0.5;
      const centerY = rect.top + rect.height * 0.5;
      const radius = Math.max(180, size * 2.6);
      const clamped = clampGhostGaze(centerX, centerY, event.clientX, event.clientY, radius, 1);
      pointerGoal.x = clamped.x;
      pointerGoal.y = clamped.y;
      hasPointer = true;
      wake();
    };

    const onPointerLeave = () => {
      hasPointer = false;
      pointerGoal.x = 0;
      pointerGoal.y = 0;
      wake();
    };

    wake();

    window.addEventListener('pointermove', onPointerMove, { passive: true });
    document.addEventListener('mouseleave', onPointerLeave);
    window.addEventListener('blur', onPointerLeave);

    return () => {
      if (rafId) {
        window.cancelAnimationFrame(rafId);
      }
      window.removeEventListener('pointermove', onPointerMove);
      document.removeEventListener('mouseleave', onPointerLeave);
      window.removeEventListener('blur', onPointerLeave);
    };
  }, [posture, reducedMotion, size, targetRect]);

  const isSnowFur =
    isGhostShape && outfit.color.toLowerCase() === PLOV_GHOST_FUR_DEFAULTS.color.toLowerCase();

  return (
    <div
      ref={stageRef}
      className={`plov-ghost-buddy plov-ghost-buddy--${posture} ${
        reducedMotion ? 'is-reduced-motion' : ''
      }`}
      data-posture={posture}
      onClick={onClick}
    >
      {/* Studio warm/cool rim & semantic state aura */}
      <div
        className="plov-ghost-aura"
        aria-hidden="true"
        style={{
          width: `${Math.round(size * 1.32)}px`,
          height: `${Math.round(size * 1.32)}px`,
        }}
      />

      {/* CSS off-main-thread posture carrier (float, bob, happy bounce, alert perk) */}
      <div className="plov-ghost-carrier">
        {/* Spring-damped cursor & AX-target tracking rig */}
        <div ref={rigRef} className="plov-ghost-rig">
          {isGhostShape && (
            <svg
              viewBox="0 0 100 100"
              aria-hidden="true"
              className="plov-ghost-fur-halo"
              style={{
                width: `${Math.round(size * 1.12)}px`,
                height: `${Math.round(size * 1.12)}px`,
              }}
            >
              <defs>
                <filter id={filterId} x="-18%" y="-18%" width="136%" height="136%">
                  <feTurbulence
                    type="fractalNoise"
                    baseFrequency="0.85"
                    numOctaves={2}
                    seed={7}
                    result="furNoise"
                  />
                  <feDisplacementMap
                    in="SourceGraphic"
                    in2="furNoise"
                    scale="3.4"
                    xChannelSelector="R"
                    yChannelSelector="G"
                  />
                </filter>
                <linearGradient id={`${filterId}-rim`} x1="0%" y1="0%" x2="100%" y2="100%">
                  <stop offset="0%" stopColor="#FFFFFF" stopOpacity="0.42" />
                  <stop offset="52%" stopColor="#DCE6FF" stopOpacity="0.16" />
                  <stop offset="100%" stopColor="#FFEAD2" stopOpacity="0.24" />
                </linearGradient>
              </defs>
              <path
                d={GHOST_SILHOUETTE_PATH}
                fill="none"
                stroke={`url(#${filterId}-rim)`}
                strokeWidth="3.2"
                filter={`url(#${filterId})`}
              />
            </svg>
          )}

          <BotAvatar
            type={activeCustomPath ? 'clover' : outfit.type}
            path={activeCustomPath}
            shading={outfit.shading}
            face={outfit.face}
            hat={outfit.hat}
            glasses={outfit.glasses}
            headphones={outfit.headphones}
            bowTie={outfit.bowTie}
            color={outfit.color}
            ink={isSnowFur ? PLOV_GHOST_FUR_DEFAULTS.ink : undefined}
            accessoryColor={outfit.accessoryColor}
            furLength={isGhostShape ? PLOV_GHOST_FUR_DEFAULTS.furLength : undefined}
            furDensity={isGhostShape ? PLOV_GHOST_FUR_DEFAULTS.furDensity : undefined}
            furFuzz={isGhostShape ? PLOV_GHOST_FUR_DEFAULTS.furFuzz : undefined}
            furClumps={isGhostShape ? PLOV_GHOST_FUR_DEFAULTS.furClumps : undefined}
            furCurl={isGhostShape ? PLOV_GHOST_FUR_DEFAULTS.furCurl : undefined}
            furGravity={isGhostShape ? PLOV_GHOST_FUR_DEFAULTS.furGravity : undefined}
            rim={isGhostShape ? PLOV_GHOST_FUR_DEFAULTS.rim : undefined}
            highlight={isGhostShape ? PLOV_GHOST_FUR_DEFAULTS.highlight : undefined}
            shadow={isGhostShape ? PLOV_GHOST_FUR_DEFAULTS.shadow : undefined}
            spread={isGhostShape ? PLOV_GHOST_FUR_DEFAULTS.spread : undefined}
            light={isGhostShape ? PLOV_GHOST_FUR_DEFAULTS.light : undefined}
            backSoftness={isGhostShape ? PLOV_GHOST_FUR_DEFAULTS.backSoftness : undefined}
            jumpSquash={posture === 'happy' ? 1.28 : 1.15}
            jumpSquashEase={posture === 'happy' ? 'bouncy' : 'pulse'}
            state={avatarState}
            whirl={whirl}
            paused={reducedMotion || posture === 'sleeping'}
            interactive={!reducedMotion}
            theme="dark"
            size={size}
            aria-label={ariaLabel ?? `Plovik Ghost buddy (${posture})`}
          />
        </div>
      </div>
    </div>
  );
}
