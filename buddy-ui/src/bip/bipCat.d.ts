// Types for the live Loaf cat (three.js, built from the approved render; source: design/bip3d/bip.js).
export type BipCatState = 'deadpan' | 'smug' | 'listening' | 'thinking' | 'speaking' | 'happy' | 'approval' | 'alarm' | 'sleep';
export interface BipCat {
  setState(next: BipCatState): void;
  setEyeColor(hex: string): void;
  setLevel(v: number): void;
  lookAt(x: number, y: number): void;
  hop(): void;
  nudge(): void;
  destroy(): void;
}
export function createBip(container: HTMLElement, opts?: { quality?: 'low' | 'medium' | 'high'; eyeColor?: string; state?: BipCatState; [k: string]: unknown }): BipCat;
