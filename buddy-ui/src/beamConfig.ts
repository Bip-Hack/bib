import type { BorderBeamColorVariant, BorderBeamSize } from 'border-beam';
import type { VisualBeamMode } from './types';

export interface BeamVisualSpec {
  active: boolean;
  colorVariant: BorderBeamColorVariant;
  cardSize: BorderBeamSize;
  viewportSize: BorderBeamSize;
  duration: number;
  strength: number;
  viewportStrength: number;
  label: string;
  accentHex: string;
  secondaryHex: string;
  ambientGlow: string;
  /** Optional CSS override for Plov's Boreal Aurora & Crimson Lock optical tuning. */
  css?: string;
}

const AURORA_CSS = `
[data-beam="{id}"]::before,
[data-beam="{id}"]::after,
[data-beam="{id}"] [data-beam-bloom] {
  filter: saturate(1.18) brightness(1.06) !important;
}
`;

const CRIMSON_CSS = `
[data-beam="{id}"]::before,
[data-beam="{id}"]::after,
[data-beam="{id}"] [data-beam-bloom] {
  filter: hue-rotate(-24deg) saturate(1.42) brightness(1.06) !important;
}
`;

export const BEAM_SPECS: Record<VisualBeamMode, BeamVisualSpec> = {
  idle: {
    active: false,
    colorVariant: 'ocean',
    cardSize: 'md',
    viewportSize: 'md',
    duration: 3.6,
    strength: 0,
    viewportStrength: 0,
    label: 'Standby',
    accentHex: '#3B6CFF',
    secondaryHex: '#38D9F5',
    ambientGlow: 'rgba(59, 108, 255, 0.14)',
  },
  distil: {
    active: true,
    colorVariant: 'ocean',
    cardSize: 'md',
    viewportSize: 'md',
    duration: 3.2,
    strength: 0.9,
    viewportStrength: 0.74,
    label: 'Local AI Active',
    accentHex: '#38D9F5',
    secondaryHex: '#2EE6B8',
    ambientGlow: 'rgba(56, 217, 245, 0.20)',
    css: AURORA_CSS,
  },
  base: {
    active: true,
    colorVariant: 'gold',
    cardSize: 'md',
    viewportSize: 'md',
    duration: 4.2,
    strength: 0.86,
    viewportStrength: 0.7,
    label: 'Base 0.8B Compare',
    accentHex: '#F59E0B',
    secondaryHex: '#FACC15',
    ambientGlow: 'rgba(245, 158, 11, 0.20)',
  },
  alert: {
    active: true,
    colorVariant: 'sunset',
    cardSize: 'pulse-inner',
    viewportSize: 'pulse-inner',
    duration: 1.65,
    strength: 0.96,
    viewportStrength: 0.88,
    label: 'Safety / 2FA Freeze',
    accentHex: '#FF3B30',
    secondaryHex: '#FF2D55',
    ambientGlow: 'rgba(255, 59, 48, 0.24)',
    css: CRIMSON_CSS,
  },
  done: {
    active: true,
    colorVariant: 'forest',
    cardSize: 'pulse-inner',
    viewportSize: 'pulse-inner',
    duration: 1.45,
    strength: 0.88,
    viewportStrength: 0.68,
    label: 'Action Complete',
    accentHex: '#22C55E',
    secondaryHex: '#34D399',
    ambientGlow: 'rgba(34, 197, 94, 0.20)',
  },
};
