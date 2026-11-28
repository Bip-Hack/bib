/**
 * PlovGhostBuddy (Web Showcase) — Plovik's interactive fluffy white furry Ghost buddy.
 *
 * Uses the open-source `bot-avatars` Ghost (`type="ghost"`, `shading="fabric"`, `face="eyes"`)
 * by Jakub Antalik (https://libraries.dev/bots, MIT License) paired with 60fps spring-damped
 * cursor tracking, point/fly target swoop, aurora thinking halo, happy squash-and-stretch
 * bounce, and crimson 2FA caution glow.
 */
import { useEffect, useId, useRef } from 'react';
import { BotAvatar, type BotAvatarState } from 'bot-avatars';
import type { BuddyPresetItem } from '../data/buddies';

export type ShowcaseGhostPosture = 'idle' | 'thinking' | 'point' | 'happy' | 'alert';

const GHOST_SILHOUETTE_PATH =
  'M17 50C17 31.78 31.78 17 50 17C68.22 17 83 31.78 83 50V81.5Q72 93.5 61 81.5Q50 93.5 39 81.5Q28 93.5 17 81.5Z';

interface Vec2 {
  x: number;
  y: number;
}

function clampGaze(ox: number, oy: number, tx: number, ty: number, radius: number): Vec2 {
  const dx = (tx - ox) / Math.max(1, radius);
  const dy = (ty - oy) / Math.max(1, radius);
  const mag = Math.hypot(dx, dy);
  if (!Number.isFinite(mag) || mag < 1e-6) {
    return { x: 0, y: 0 };
  }
  const sat = Math.min(1, (mag / (1 + 0.35 * mag)) * 1.15);
  const s = sat / mag;
  return { x: dx * s, y: dy * s };
}

function stepSpring(
  pos: Vec2,
  vel: Vec2,
  target: Vec2,
  dt: number,
  stiffness = 175,
  damping = 22,
): { pos: Vec2; vel: Vec2; settled: boolean } {
  const ax = (target.x - pos.x) * stiffness - vel.x * damping;
  const ay = (target.y - pos.y) * stiffness - vel.y * damping;
  const vx = vel.x + ax * dt;
  const vy = vel.y + ay * dt;
  const px = pos.x + vx * dt;
  const py = pos.y + vy * dt;
  if (Math.hypot(target.x - px, target.y - py) < 0.0015 && Math.hypot(vx, vy) < 0.002) {
    return { pos: { ...target }, vel: { x: 0, y: 0 }, settled: true };
  }
  return { pos: { x: px, y: py }, vel: { x: vx, y: vy }, settled: false };
}

export interface PlovGhostBuddyProps {
  buddy: BuddyPresetItem;
  posture: ShowcaseGhostPosture;
  whirlEnabled: boolean;
  reducedMotion: boolean;
  size?: number;
  onClick?: () => void;
}

export function PlovGhostBuddy({
  buddy,
  posture,
  whirlEnabled,
  reducedMotion,
  size = 156,
  onClick,
}: PlovGhostBuddyProps) {
  const filterId = `web-ghost-fur-${useId().replace(/:/g, '')}`;
  const stageRef = useRef<HTMLDivElement | null>(null);
  const rigRef = useRef<HTMLDivElement | null>(null);

  const isGhostShape = !buddy.path && buddy.type === 'ghost';
  const isSnowFur = isGhostShape && buddy.color.toLowerCase() === '#f4f2fa';
  const botState: BotAvatarState =
    posture === 'thinking' || whirlEnabled ? 'working' : 'default';

  useEffect(() => {
    const stageEl = stageRef.current;
    const rigEl = rigRef.current;
    if (!stageEl || !rigEl) return;

    if (reducedMotion) {
      rigEl.style.transform = 'translate3d(0px, 0px, 0px) rotate(0deg)';
      return;
    }

    let pos: Vec2 = { x: 0, y: 0 };
    let vel: Vec2 = { x: 0, y: 0 };
    let tilt = 0;
    let tiltVel = 0;
    let pointer: Vec2 = { x: 0, y: 0 };
    let hasPointer = false;
    let rafId = 0;
    let lastTime = 0;

    const resolveGoal = (): { tx: number; ty: number; deg: number } => {
      if (posture === 'point') {
        // Swoop & bank toward the top-right simulated AX target badge while staying cursor-responsive.
        return {
          tx: 26 + pointer.x * 5,
          ty: -16 + pointer.y * 4,
          deg: 10.5 + pointer.x * 2.5,
        };
      }
      if (hasPointer) {
        return {
          tx: pointer.x * 9,
          ty: pointer.y * 6.5,
          deg: pointer.x * 5.8,
        };
      }
      return { tx: 0, ty: 0, deg: 0 };
    };

    const tick = (now: number) => {
      rafId = 0;
      const dt = lastTime ? Math.min(0.05, (now - lastTime) / 1000) : 1 / 60;
      lastTime = now;

      const goal = resolveGoal();
      const s1 = stepSpring(pos, vel, { x: goal.tx, y: goal.ty }, dt, 175, 22);
      pos = s1.pos;
      vel = s1.vel;

      const s2 = stepSpring(
        { x: tilt, y: 0 },
        { x: tiltVel, y: 0 },
        { x: goal.deg, y: 0 },
        dt,
        165,
        21,
      );
      tilt = s2.pos.x;
      tiltVel = s2.vel.x;

      rigEl.style.transform = `translate3d(${pos.x.toFixed(2)}px, ${pos.y.toFixed(2)}px, 0px) rotate(${tilt.toFixed(2)}deg)`;

      if (!s1.settled || !s2.settled) {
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
      const cx = rect.left + rect.width * 0.5;
      const cy = rect.top + rect.height * 0.5;
      pointer = clampGaze(cx, cy, event.clientX, event.clientY, Math.max(240, size * 2.8));
      hasPointer = true;
      wake();
    };

    const onPointerLeave = () => {
      hasPointer = false;
      pointer = { x: 0, y: 0 };
      wake();
    };

    wake();

    window.addEventListener('pointermove', onPointerMove, { passive: true });
    document.addEventListener('mouseleave', onPointerLeave);
    window.addEventListener('blur', onPointerLeave);

    return () => {
      if (rafId) window.cancelAnimationFrame(rafId);
      window.removeEventListener('pointermove', onPointerMove);
      document.removeEventListener('mouseleave', onPointerLeave);
      window.removeEventListener('blur', onPointerLeave);
    };
  }, [posture, reducedMotion, size]);

  return (
    <div
      ref={stageRef}
      className={`web-ghost-buddy web-ghost-buddy--${posture}`}
      data-posture={posture}
    >
      <div
        aria-hidden="true"
        className="web-ghost-aura"
        style={{
          width: `${Math.round(size * 1.35)}px`,
          height: `${Math.round(size * 1.35)}px`,
        }}
      />

      <div className="web-ghost-carrier">
        <div ref={rigRef} className="web-ghost-rig">
          {isGhostShape && (
            <svg
              viewBox="0 0 100 100"
              aria-hidden="true"
              className="web-ghost-fur-halo"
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
                  <stop offset="0%" stopColor="#FFFFFF" stopOpacity="0.44" />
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
            type={buddy.type}
            path={buddy.path}
            shading={buddy.shading}
            face={buddy.face}
            hat={buddy.hat}
            glasses={buddy.glasses}
            headphones={buddy.headphones}
            bowTie={buddy.bowTie}
            color={buddy.color}
            ink={isSnowFur ? '#1E1A33' : undefined}
            accessoryColor={buddy.accessoryColor}
            furLength={isGhostShape ? 1.15 : undefined}
            furDensity={isGhostShape ? 1.75 : undefined}
            furFuzz={isGhostShape ? 0.95 : undefined}
            furClumps={isGhostShape ? 0.35 : undefined}
            furCurl={isGhostShape ? 0.7 : undefined}
            furGravity={isGhostShape ? 0.85 : undefined}
            rim={isGhostShape ? 0.72 : undefined}
            highlight={isGhostShape ? 1.48 : undefined}
            shadow={isGhostShape ? 1.15 : undefined}
            spread={isGhostShape ? 1.65 : undefined}
            light={isGhostShape ? 295 : undefined}
            backSoftness={isGhostShape ? 0.88 : undefined}
            jumpSquash={posture === 'happy' ? 1.28 : 1.15}
            jumpSquashEase={posture === 'happy' ? 'bouncy' : 'pulse'}
            state={botState}
            whirl={whirlEnabled ? 1.45 : 0}
            paused={reducedMotion}
            interactive={!reducedMotion}
            theme="dark"
            size={size}
            onClick={onClick}
            className="cursor-pointer"
            aria-label={`${buddy.name} interactive 3D plush buddy (${posture}). Move cursor to track eyes or click to hop.`}
          />
        </div>
      </div>
    </div>
  );
}
