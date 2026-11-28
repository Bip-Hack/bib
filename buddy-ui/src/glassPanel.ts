// Shared math for Bib's glass answer panel on the web stage. Mirrors the native
// `BibWaveform` / `BibTextReveal` in app/Sources/PlovCore/BibGlassPanelModel.swift so both
// surfaces breathe the same way.

export type WaveformMode = 'listening' | 'speaking' | 'thinking';

/** Syllable-like envelope in 0..1 used while Bib's voice plays. */
export function speechEnvelope(time: number): number {
  const syllable = Math.abs(Math.sin(time * 2 * Math.PI * 2.15));
  const phrase = 0.62 + 0.38 * Math.sin(time * 2 * Math.PI * 0.37 + 1.1);
  const jitter = 0.5 + 0.5 * Math.sin(time * 2 * Math.PI * 5.3 + 0.4);
  return Math.min(1, Math.max(0, 0.3 + 0.7 * syllable * phrase * (0.75 + 0.25 * jitter)));
}

/** Normalized heights (0..1) for `count` samples across the panel's bottom edge. */
export function waveformSamples(
  count: number,
  time: number,
  energy: number,
  mode: WaveformMode,
): number[] {
  if (count <= 0) return [];
  if (count === 1) return [0];
  const clamped = Number.isFinite(energy) ? Math.min(1, Math.max(0, energy)) : 0;
  const [floor, gain, speed] =
    mode === 'listening' ? [0.1, 0.9, 1.0] : mode === 'speaking' ? [0.14, 0.86, 1.25] : [0.12, 0.18, 0.55];
  const amplitude = floor + gain * clamped;
  const out: number[] = new Array(count);
  for (let index = 0; index < count; index += 1) {
    const x = index / (count - 1);
    const t = time * speed;
    const primary = 0.5 + 0.5 * Math.sin(x * 2 * Math.PI * 2.3 - t * 2.9);
    const counter = 0.5 + 0.5 * Math.sin(x * 2 * Math.PI * 4.7 + t * 3.7 + 0.8);
    const fine = 0.5 + 0.5 * Math.sin(x * 2 * Math.PI * 9.1 - t * 6.1 + 2.1);
    const combined = 0.52 * primary + 0.33 * counter + 0.15 * fine;
    const shaped = Math.pow(combined, 1.8);
    const window = 0.35 + 0.65 * Math.sin(x * Math.PI);
    out[index] = Math.min(1, Math.max(0, shaped * amplitude * window));
  }
  return out;
}

/** Splits text into tokens that keep their trailing whitespace (concatenation == input). */
export function revealTokens(text: string): string[] {
  const tokens: string[] = [];
  let current = '';
  let trailing = false;
  for (const char of text) {
    const isSpace = /\s/.test(char);
    if (isSpace) {
      current += char;
      trailing = true;
    } else {
      if (trailing) {
        tokens.push(current);
        current = '';
        trailing = false;
      }
      current += char;
    }
  }
  if (current) tokens.push(current);
  return tokens;
}

/**
 * Extends a reveal schedule (absolute ms timestamps) for newly arrived tokens, keeping earlier
 * entries so streaming never restarts the cascade.
 */
export function extendRevealSchedule(
  schedule: number[],
  tokenCount: number,
  now: number,
  intervalMs = 14,
): number[] {
  if (tokenCount <= schedule.length) return schedule.slice(0, tokenCount);
  const next = schedule.slice();
  let previous = next.length ? next[next.length - 1] : -Infinity;
  for (let index = next.length; index < tokenCount; index += 1) {
    const start = Math.max(now, previous + intervalMs);
    next.push(start);
    previous = start;
  }
  return next;
}

/** Removes light Markdown emphasis so revealed text reads cleanly on glass. */
export function cleanAnswerText(raw: string): string {
  return raw.replace(/\*\*|__|`/g, '').trim();
}

/** Compact, locale-independent latency label: "412 ms", "1.7 s". */
export function latencyLabel(milliseconds: number): string {
  const rounded = Math.max(0, Math.round(milliseconds));
  return rounded < 1000 ? `${rounded} ms` : `${(rounded / 1000).toFixed(1)} s`;
}
