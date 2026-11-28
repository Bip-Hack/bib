import type { TargetRect, VisualBeamMode } from './types';

export type PlovGhostPosture =
  | 'idle'
  | 'listening'
  | 'thinking'
  | 'point'
  | 'happy'
  | 'alert'
  | 'sleeping';

export interface GhostVector2D {
  x: number;
  y: number;
}

export interface DampedStepResult {
  position: GhostVector2D;
  velocity: GhostVector2D;
  settled: boolean;
}

export interface PointSwoopPose {
  offsetX: number;
  offsetY: number;
  tiltDeg: number;
}

/**
 * Studio fur & lighting defaults tuned to match the fluffy white furry Ghost
 * from https://libraries.dev/bots (`bot-avatars` v0.2.2, MIT License, Jakub Antalik).
 */
export const PLOV_GHOST_FUR_DEFAULTS = {
  color: '#F4F2FA',
  ink: '#1E1A33',
  furLength: 1.15,
  furDensity: 1.75,
  furFuzz: 0.95,
  furClumps: 0.35,
  furCurl: 0.7,
  furGravity: 0.85,
  rim: 0.72,
  highlight: 1.48,
  shadow: 1.15,
  spread: 1.65,
  light: 295,
  backSoftness: 0.88,
} as const;

/**
 * Three-scallop Ghost silhouette in the normalized 100x100 `bot-avatars` design box
 * (`bot-avatars`, MIT License, Copyright (c) 2026 Jakub Antalik).
 */
export const GHOST_SILHOUETTE_PATH =
  'M17 50C17 31.78 31.78 17 50 17C68.22 17 83 31.78 83 50V81.5Q72 93.5 61 81.5Q50 93.5 39 81.5Q28 93.5 17 81.5Z';

/**
 * Clamps a gaze / lean vector from the buddy's center toward a pointer or AX target
 * with smooth radial soft-saturation so eyes and body stay cute and readable at any distance.
 */
export function clampGhostGaze(
  originX: number,
  originY: number,
  targetX: number,
  targetY: number,
  trackingRadius: number,
  maxMagnitude = 1,
): GhostVector2D {
  if (
    !Number.isFinite(originX) ||
    !Number.isFinite(originY) ||
    !Number.isFinite(targetX) ||
    !Number.isFinite(targetY) ||
    !Number.isFinite(trackingRadius) ||
    !Number.isFinite(maxMagnitude) ||
    maxMagnitude <= 0
  ) {
    return { x: 0, y: 0 };
  }

  const safeRadius = Math.max(1, trackingRadius);
  const dx = (targetX - originX) / safeRadius;
  const dy = (targetY - originY) / safeRadius;
  const rawMag = Math.hypot(dx, dy);

  if (rawMag < 1e-6) {
    return { x: 0, y: 0 };
  }

  // Soft-knee saturation keeps near-field tracking 1:1 while bounding far-field pointers smoothly.
  const saturated = (rawMag / (1 + 0.35 * rawMag)) * 1.15;
  const clampedMag = Math.min(maxMagnitude, saturated);
  const scale = clampedMag / rawMag;

  return {
    x: dx * scale,
    y: dy * scale,
  };
}

/**
 * Advances a 2D spring-damped vector by `dtSeconds` and reports whether motion has settled
 * so callers can park `requestAnimationFrame` at zero idle CPU/GPU cost.
 */
export function stepDampedVector(
  current: GhostVector2D,
  velocity: GhostVector2D,
  target: GhostVector2D,
  dtSeconds: number,
  stiffness = 175,
  damping = 22,
): DampedStepResult {
  const dt = Math.min(0.05, Math.max(0, Number.isFinite(dtSeconds) ? dtSeconds : 0));
  if (dt === 0) {
    return { position: current, velocity, settled: false };
  }

  const ax = (target.x - current.x) * stiffness - velocity.x * damping;
  const ay = (target.y - current.y) * stiffness - velocity.y * damping;

  const vx = velocity.x + ax * dt;
  const vy = velocity.y + ay * dt;
  const px = current.x + vx * dt;
  const py = current.y + vy * dt;

  const dist = Math.hypot(target.x - px, target.y - py);
  const speed = Math.hypot(vx, vy);

  if (dist < 0.0015 && speed < 0.002) {
    return {
      position: { x: target.x, y: target.y },
      velocity: { x: 0, y: 0 },
      settled: true,
    };
  }

  return {
    position: { x: px, y: py },
    velocity: { x: vx, y: vy },
    settled: false,
  };
}

/**
 * Computes a bounded swoop offset and bank/tilt angle toward a target `AXFrame`
 * when Plovik flies over to point at a UI control.
 */
export function computePointSwoop(
  targetRect: TargetRect | null | undefined,
  referenceWidth = 1440,
  referenceHeight = 900,
  maxOffsetPx = 16,
  maxTiltDeg = 11,
): PointSwoopPose {
  if (!targetRect || !Number.isFinite(targetRect.x) || !Number.isFinite(targetRect.y)) {
    return { offsetX: 0, offsetY: 0, tiltDeg: 0 };
  }

  const w = targetRect.width ?? targetRect.w ?? 0;
  const h = targetRect.height ?? targetRect.h ?? 0;
  const centerX = targetRect.x + w * 0.5;
  const centerY = targetRect.y + h * 0.5;

  const originX = Math.max(320, referenceWidth) * 0.5;
  const originY = Math.max(240, referenceHeight) * 0.5;
  const gaze = clampGhostGaze(
    originX,
    originY,
    centerX,
    centerY,
    Math.min(referenceWidth, referenceHeight) * 0.45,
    1,
  );

  const tiltDeg = Math.max(
    -maxTiltDeg,
    Math.min(maxTiltDeg, gaze.x * maxTiltDeg - gaze.y * 2.5),
  );

  return {
    offsetX: gaze.x * maxOffsetPx,
    offsetY: gaze.y * (maxOffsetPx * 0.72) - 4,
    tiltDeg,
  };
}

export interface ResolveGhostPostureInput {
  sleeping: boolean;
  busy: boolean;
  beamMode: VisualBeamMode;
  action?: string | null;
  targetRect?: TargetRect | null;
  hasPendingConfirmation?: boolean;
  voiceListening?: boolean;
}

/**
 * Maps Plov engine + UI state into an expressive `PlovGhostPosture`.
 */
export function resolveGhostPosture(input: ResolveGhostPostureInput): PlovGhostPosture {
  if (input.sleeping) {
    return 'sleeping';
  }
  if (input.beamMode === 'alert' || input.hasPendingConfirmation) {
    return 'alert';
  }
  if (input.beamMode === 'done') {
    return 'happy';
  }

  const upperAction = (input.action ?? '').toUpperCase();
  const isPointingAction =
    upperAction.includes('POINT') ||
    upperAction.includes('HIGHLIGHT') ||
    upperAction.includes('CLICK') ||
    upperAction.includes('PRESS');

  if (
    input.targetRect &&
    (isPointingAction || input.beamMode === 'distil' || input.beamMode === 'base') &&
    !input.busy
  ) {
    return 'point';
  }

  if (input.voiceListening) {
    return 'listening';
  }

  if (input.busy || input.beamMode === 'distil' || input.beamMode === 'base') {
    return 'thinking';
  }

  return 'idle';
}
