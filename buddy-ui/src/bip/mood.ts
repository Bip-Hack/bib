// What BIP is doing right now, derived from the engine snapshot.
// One `phase` drives the whole UI (layout, copy, the mascot), so every surface agrees.

import type { VisualBeamMode } from '../types';

export type Phase =
  | 'idle'
  | 'listening'
  | 'thinking'
  | 'speaking'
  | 'approval'
  | 'danger'
  | 'done'
  | 'error'
  | 'sleep';

/** States understood by `createBipCat(...).setState`. */
export type MascotState =
  | 'deadpan'
  | 'smug'
  | 'listening'
  | 'thinking'
  | 'speaking'
  | 'happy'
  | 'approval'
  | 'alarm'
  | 'sleep';

export interface PhaseInputs {
  sleeping: boolean;
  busy: boolean;
  submitting: boolean;
  beamMode: VisualBeamMode;
  action: string;
  voiceListening: boolean;
  voiceSpeaking: boolean;
  hasPendingApproval: boolean;
  hasPendingConfirmation: boolean;
}

/** Priority: a safety hold beats everything, then the user's turn, then BIP's work. */
export function resolvePhase(input: PhaseInputs): Phase {
  if (input.hasPendingConfirmation) return 'danger';
  if (input.beamMode === 'alert') return input.action === 'ERROR' ? 'error' : 'danger';
  if (input.hasPendingApproval) return 'approval';
  if (input.voiceListening) return 'listening';
  if (input.busy || input.submitting) return 'thinking';
  if (input.voiceSpeaking) return 'speaking';
  if (input.sleeping) return 'sleep';
  if (input.beamMode === 'done') return 'done';
  return 'idle';
}

/**
 * Engine phase to mascot expression. Idle is deadpan; with the Spicy personality on,
 * BIP idles smug instead, so the personality switch is visible on its face.
 */
export function mascotStateFor(phase: Phase, spicy: boolean): MascotState {
  switch (phase) {
    case 'listening':
      return 'listening';
    case 'thinking':
      return 'thinking';
    case 'speaking':
      return 'speaking';
    case 'approval':
      return 'approval';
    case 'danger':
      return 'alarm';
    case 'done':
      return 'happy';
    case 'sleep':
      return 'sleep';
    case 'error':
      return 'deadpan';
    case 'idle':
    default:
      return spicy ? 'smug' : 'deadpan';
  }
}

/** Short human status for the header and the overlay. */
export function phaseLabel(phase: Phase): string {
  switch (phase) {
    case 'listening':
      return 'Listening';
    case 'thinking':
      return 'Thinking';
    case 'speaking':
      return 'Speaking';
    case 'approval':
      return 'Waiting for you';
    case 'danger':
      return 'On hold';
    case 'done':
      return 'Done';
    case 'error':
      return 'Something broke';
    case 'sleep':
      return 'Napping';
    default:
      return 'Ready';
  }
}

/** Strip quantisation suffixes so the model reads as a name, not a filename. */
export function formatModelName(rawModel: string): string {
  const base = rawModel.trim().replace(/^.*\//, '');
  const lower = base.toLowerCase();
  if (lower.includes('distil')) {
    if (lower.includes('2b')) return 'BIP 2B · Distil';
    if (lower.includes('8b')) return 'BIP 8B · Distil';
    if (lower.includes('4b')) return 'BIP 4B · Distil';
    if (lower.includes('0.8b')) return 'BIP 0.8B · Distil';
  }
  const cleaned = base
    .replace(/\.gguf$/i, '')
    .replace(/-(?:IQ\d+_[A-Z0-9_]+|Q\d+_[A-Z0-9_]+|Q\d+_\d+|BF16|F16|FP16)$/i, '')
    .replace(/\s*·\s*Metal$/i, '')
    .replace(/\s*\(Local Metal\)$/i, '')
    .replace(/^bib(?=[\s-]|$)/i, 'BIP')
    .trim();
  return cleaned || rawModel;
}
