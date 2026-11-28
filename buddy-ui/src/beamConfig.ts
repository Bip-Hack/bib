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
  ambientGlow: string;
  /** Optional CSS override for crisp crimson 2FA freeze tuning. */
  css?: string;
}

const CRIMSON_CSS = `
[data-beam="{id}"]::before,
[data-beam="{id}"]::after,
[data-beam="{id}"] [data-beam-bloom] {
  filter: hue-rotate(-24deg) saturate(1.45) brightness(1.08) !important;
}
`;

export const BEAM_SPECS: Record<VisualBeamMode, BeamVisualSpec> = {
  idle: {
    active: false,
    colorVariant: 'ocean',
    cardSize: 'md',
    viewportSize: 'md',
    duration: 3.2,
    strength: 0,
    viewportStrength: 0,
    label: 'Standby',
    accentHex: '#6E8BFF',
    ambientGlow: 'rgba(79, 124, 255, 0.14)',
  },
  distil: {
    active: true,
    colorVariant: 'ocean',
    cardSize: 'md',
    viewportSize: 'md',
    duration: 2.6,
    strength: 0.92,
    viewportStrength: 0.78,
    label: 'Local AI Active',
    accentHex: '#4FD1FF',
    ambientGlow: 'rgba(79, 209, 255, 0.22)',
  },
  base: {
    active: true,
    colorVariant: 'gold',
    cardSize: 'md',
    viewportSize: 'md',
    duration: 3.6,
    strength: 0.88,
    viewportStrength: 0.72,
    label: 'Base 0.8B Compare',
    accentHex: '#FF9F0A',
    ambientGlow: 'rgba(255, 159, 10, 0.22)',
  },
  alert: {
    active: true,
    colorVariant: 'sunset',
    cardSize: 'pulse-inner',
    viewportSize: 'pulse-inner',
    duration: 1.45,
    strength: 0.98,
    viewportStrength: 0.9,
    label: 'Safety / 2FA Freeze',
    accentHex: '#FF453A',
    ambientGlow: 'rgba(255, 69, 58, 0.26)',
    css: CRIMSON_CSS,
  },
  done: {
    active: true,
    colorVariant: 'forest',
    cardSize: 'pulse-inner',
    viewportSize: 'pulse-inner',
    duration: 1.35,
    strength: 0.9,
    viewportStrength: 0.7,
    label: 'Action Complete',
    accentHex: '#30D158',
    ambientGlow: 'rgba(48, 209, 88, 0.22)',
  },
};
