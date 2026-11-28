// BIP's eye vocabulary as numbers (design/BIP_DESIGN.md): heavy flat upper lids, deadpan idle.
// Units are the eye canvas of the mascot (one eye ~176 wide); the renderer scales them.

import type { MascotState } from './mood';

export interface EyePose {
  /** Eye width / height before the lid cuts it. */
  w: number;
  h: number;
  /** Upper lid cover per eye, 0 open .. 1 shut. */
  lidL: number;
  lidR: number;
  /** Lid angle per eye in radians (positive tips the inner corner down). */
  angL: number;
  angR: number;
  /** 0..1: carve the eye into a ^ arc. */
  smile: number;
  /** Glow strength. */
  bright: number;
  /** Where the eyes rest, in eye units. */
  gazeX: number;
  gazeY: number;
}

export const EYE_POSES: Record<MascotState, EyePose> = {
  deadpan: { w: 176, h: 118, lidL: 0.38, lidR: 0.4, angL: 0.03, angR: -0.03, smile: 0, bright: 1, gazeX: 0, gazeY: 0 },
  smug: { w: 176, h: 118, lidL: 0.4, lidR: 0.62, angL: -0.1, angR: 0.12, smile: 0, bright: 1, gazeX: 30, gazeY: 0 },
  listening: { w: 124, h: 186, lidL: 0, lidR: 0, angL: 0, angR: 0, smile: 0, bright: 1.2, gazeX: 0, gazeY: -6 },
  thinking: { w: 160, h: 86, lidL: 0.34, lidR: 0.34, angL: 0, angR: 0, smile: 0, bright: 0.92, gazeX: 0, gazeY: -10 },
  speaking: { w: 146, h: 146, lidL: 0.22, lidR: 0.22, angL: 0, angR: 0, smile: 0, bright: 1.08, gazeX: 0, gazeY: 0 },
  happy: { w: 166, h: 150, lidL: 0, lidR: 0, angL: 0, angR: 0, smile: 1, bright: 1.12, gazeX: 0, gazeY: 0 },
  approval: { w: 146, h: 146, lidL: 0.16, lidR: 0.16, angL: 0, angR: 0, smile: 0, bright: 1.05, gazeX: 0, gazeY: 34 },
  alarm: { w: 200, h: 20, lidL: 0, lidR: 0, angL: 0, angR: 0, smile: 0, bright: 1.25, gazeX: 0, gazeY: 0 },
  sleep: { w: 176, h: 118, lidL: 0.93, lidR: 0.93, angL: 0, angR: 0, smile: 0, bright: 0.55, gazeX: 0, gazeY: 6 },
};

/** Critically-damped-ish spring, same constants as the native notch eyes. */
export class Spring {
  value: number;
  target: number;
  velocity = 0;
  private k: number;
  private c: number;

  constructor(value: number, stiffness = 260, damping = 0.74) {
    this.value = value;
    this.target = value;
    this.k = stiffness;
    this.c = 2 * Math.sqrt(stiffness) * damping;
  }

  step(dt: number): number {
    this.velocity += (this.k * (this.target - this.value) - this.c * this.velocity) * dt;
    this.value += this.velocity * dt;
    return this.value;
  }

  snap(value: number): void {
    this.value = value;
    this.target = value;
    this.velocity = 0;
  }

  get settled(): boolean {
    return Math.abs(this.target - this.value) < 0.01 && Math.abs(this.velocity) < 0.01;
  }
}
