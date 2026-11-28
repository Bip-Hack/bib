export type BipLoafState = 'deadpan' | 'smug' | 'listening' | 'thinking' | 'speaking' | 'happy' | 'approval' | 'alarm' | 'sleep';
export interface BipLoaf {
  readonly state: BipLoafState;
  setState(next: BipLoafState): void;
  setEyeColor(hex: string): void;
  setLevel(v: number): void;
  lookAt(x: number, y: number): void;
  hop(): void;
  nudge(): void;
  destroy(): void;
}
export const BIP_STATES: BipLoafState[];
export const BIP_EYE_COLORS: { porcelain: string; ice: string; ember: string };
export function createBipLoaf(container: HTMLElement, options?: { followPointer?: boolean; baseYaw?: number; eyeColor?: string; state?: BipLoafState; maxDpr?: number }): BipLoaf;
