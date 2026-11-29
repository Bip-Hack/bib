import { useEffect, useMemo, useRef } from 'react';
import { Database, Globe, Lock } from 'lucide-react';
import {
  extendRevealSchedule,
  latencyLabel,
  revealTokens,
  speechEnvelope,
  waveformSamples,
  type WaveformMode,
} from '../glassPanel';
import type { ResearchSource } from '../types';

// The pieces of an answer, shared by the panel and the overlay:
// words that arrive on a calm cascade, a waveform in BIP's eye light, and a quiet line that
// says where the answer came from (this Mac, local chDB memory, or the web via Tavily).

/** Answer text whose words fade in as they stream. Each word's delay is fixed when it first appears. */
export function RevealingText({ text, reducedMotion }: { text: string; reducedMotion: boolean }) {
  const scheduleRef = useRef<number[]>([]);
  const delaysRef = useRef<number[]>([]);
  const tokens = useMemo(() => revealTokens(text), [text]);
  const now = performance.now();
  scheduleRef.current = extendRevealSchedule(scheduleRef.current, tokens.length, now, 22);
  for (let index = delaysRef.current.length; index < tokens.length; index += 1) {
    delaysRef.current.push(Math.max(0, scheduleRef.current[index] - now));
  }
  return (
    <>
      {tokens.map((token, index) => (
        <span
          key={index}
          className={reducedMotion ? undefined : 'word'}
          style={reducedMotion ? undefined : { animationDelay: `${delaysRef.current[index] ?? 0}ms` }}
        >
          {token}
        </span>
      ))}
    </>
  );
}

/** A thin waveform drawn in the current eye colour while BIP listens, thinks or speaks. */
export function Waveform({
  mode,
  reducedMotion,
  className,
}: {
  mode: WaveformMode | null;
  reducedMotion: boolean;
  className?: string;
}) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const modeRef = useRef(mode);
  modeRef.current = mode;

  useEffect(() => {
    const canvas = canvasRef.current;
    const context = canvas?.getContext('2d');
    if (!canvas || !context) return undefined;
    let frame = 0;
    let level = 0;
    let last = performance.now();

    const draw = (nowMs: number) => {
      frame = requestAnimationFrame(draw);
      const dt = Math.min(0.05, (nowMs - last) / 1000);
      last = nowMs;
      const current = modeRef.current;
      // Fade the line in and out instead of popping it.
      level += ((current ? 1 : 0) - level) * Math.min(1, dt * 7);
      const ratio = window.devicePixelRatio || 1;
      const width = canvas.clientWidth;
      const height = canvas.clientHeight;
      if (canvas.width !== Math.round(width * ratio)) canvas.width = Math.round(width * ratio);
      if (canvas.height !== Math.round(height * ratio)) canvas.height = Math.round(height * ratio);
      context.setTransform(ratio, 0, 0, ratio, 0, 0);
      context.clearRect(0, 0, width, height);
      if (level < 0.01) return;

      const eye = getComputedStyle(canvas).getPropertyValue('--eye').trim() || '#ffe7c8';
      const time = reducedMotion ? 0 : nowMs / 1000;
      const m: WaveformMode = current ?? 'thinking';
      const energy = m === 'thinking' ? 0.4 : m === 'speaking' ? speechEnvelope(time) : speechEnvelope(time * 0.8 + 0.7) * 0.85;
      const samples = waveformSamples(64, time, reducedMotion ? 0.3 : energy, m);
      const mid = height / 2;
      const amp = (height / 2 - 2) * level;

      context.beginPath();
      samples.forEach((value, index) => {
        const x = (width * index) / (samples.length - 1);
        const y = mid - value * amp;
        if (index === 0) context.moveTo(x, y);
        else context.lineTo(x, y);
      });
      for (let index = samples.length - 1; index >= 0; index -= 1) {
        const x = (width * index) / (samples.length - 1);
        context.lineTo(x, mid + samples[index] * amp);
      }
      context.closePath();
      context.globalAlpha = 0.9 * level;
      context.fillStyle = eye;
      context.shadowColor = eye;
      context.shadowBlur = 10;
      context.fill();
      context.globalAlpha = 1;
      context.shadowBlur = 0;
    };
    frame = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(frame);
  }, [reducedMotion]);

  return <canvas ref={canvasRef} className={`wave ${className ?? ''}`} data-on={mode !== null} aria-hidden="true" />;
}

/** Where the answer came from. Plain text, a link only when the web was involved. */
export function SourceLine({
  action,
  sourceMode,
  searchSources,
  cloudBytes,
  latencyMs,
  modelLabel,
  connected,
}: {
  action: string;
  sourceMode: 'offline' | 'online';
  searchSources: ResearchSource[];
  cloudBytes: number;
  latencyMs: number | null;
  modelLabel: string;
  connected: boolean;
}) {
  if (sourceMode === 'online' && searchSources.length > 0) {
    const [first, ...rest] = searchSources;
    return (
      <span className="source source--online">
        <Globe size={12} aria-hidden="true" />
        <a href={first.url} target="_blank" rel="noopener noreferrer" title={first.title}>
          {first.domain || first.title}
        </a>
        {rest.length > 0 && <span>+{rest.length}</span>}
        <span className="source__dim">· {cloudBytes.toLocaleString('en-US')} bytes sent to Tavily</span>
      </span>
    );
  }
  if (action.toUpperCase() === 'MEMORY') {
    return (
      <span className="source">
        <Database size={12} aria-hidden="true" />
        <span>From memory on this Mac</span>
        <span className="source__dim">· chDB</span>
      </span>
    );
  }
  return (
    <span className="source">
      <Lock size={11} aria-hidden="true" />
      <span className="mono tabular">
        {latencyMs !== null ? `${latencyLabel(latencyMs)} · ` : ''}
        {modelLabel}
      </span>
      {!connected && <span className="source__dim">· preview</span>}
    </span>
  );
}
