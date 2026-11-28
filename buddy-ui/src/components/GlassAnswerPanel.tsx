import { useEffect, useMemo, useRef, useState } from 'react';
import {
  Database,
  Globe,
  Keyboard,
  Lock,
  Maximize2,
  Minimize2,
  ShieldAlert,
  Volume2,
  VolumeX,
  X,
} from 'lucide-react';
import {
  cleanAnswerText,
  extendRevealSchedule,
  latencyLabel,
  revealTokens,
  speechEnvelope,
  waveformSamples,
  type WaveformMode,
} from '../glassPanel';
import type { PendingApproval, PendingConfirmation, ResearchSource } from '../types';

interface GlassAnswerPanelProps {
  prompt: string;
  answer: string;
  busy: boolean;
  listening: boolean;
  liveTranscript: string;
  speaking: boolean;
  voiceMuted: boolean;
  modelLabel: string;
  latencyMs: number | null;
  pendingApproval: PendingApproval | null;
  pendingConfirmation: PendingConfirmation | null;
  approving: boolean;
  reducedMotion: boolean;
  avatar: React.ReactNode;
  onApprove: () => void;
  onDecline: () => void;
  onToggleMute: () => void;
  onFocusInput: () => void;
  /** Engine action label; `MEMORY` marks answers recalled from local chDB memory. */
  action?: string;
  sourceMode?: 'offline' | 'online';
  searchSources?: ResearchSource[];
  cloudBytes?: number;
}

/**
 * Bib's Apple-Intelligence-style glass answer panel for the web stage: frosted panel, round
 * glass controls, the question as a dark bubble, the answer revealed word by word as large
 * text on the glass, a local-model source chip, and a luminous waveform on the bottom edge
 * while Bib listens, thinks or speaks. Mirrors the native `BibGlassPanelView`.
 */
export function GlassAnswerPanel({
  prompt,
  answer,
  busy,
  listening,
  liveTranscript,
  speaking,
  voiceMuted,
  modelLabel,
  latencyMs,
  pendingApproval,
  pendingConfirmation,
  approving,
  reducedMotion,
  avatar,
  onApprove,
  onDecline,
  onToggleMute,
  onFocusInput,
  action = '',
  sourceMode = 'offline',
  searchSources = [],
  cloudBytes = 0,
}: GlassAnswerPanelProps) {
  const [expanded, setExpanded] = useState(false);
  const [dismissedKey, setDismissedKey] = useState<string | null>(null);

  const userText = listening ? liveTranscript : prompt;
  // While a voice turn is in flight the engine echoes the quoted prompt as speech.
  const echoesPrompt = answer.trim() === `“${prompt}”` || answer.trim() === `"${prompt}"`;
  const thinking = busy && !listening && (echoesPrompt || !answer.trim());
  const answerText = thinking || listening ? '' : cleanAnswerText(answer);
  const waveform: WaveformMode | null = listening ? 'listening' : speaking ? 'speaking' : thinking ? 'thinking' : null;

  const contentKey = `${userText}::${answerText.slice(0, 24)}`;
  const hidden = dismissedKey !== null && dismissedKey === contentKey && !listening && !busy;

  if (hidden) return null;

  return (
    <section
      className={`glass-panel ${expanded ? 'is-expanded' : ''} ${reducedMotion ? 'is-reduced' : ''}`}
      aria-label="Bib answer"
      aria-live="polite"
    >
      {waveform && <EdgeWaveform mode={waveform} reducedMotion={reducedMotion} />}

      <header className="glass-panel__header">
        <button
          type="button"
          className="glass-circle"
          onClick={() => setDismissedKey(contentKey)}
          aria-label="Close"
          title="Close"
        >
          <X size={16} strokeWidth={2.4} />
        </button>
        <div className={`glass-panel__avatar ${waveform ? `is-${waveform}` : ''}`}>{avatar}</div>
        <button
          type="button"
          className="glass-circle"
          onClick={() => setExpanded((value) => !value)}
          aria-label={expanded ? 'Shrink' : 'Expand'}
          title={expanded ? 'Shrink' : 'Expand'}
        >
          {expanded ? <Minimize2 size={15} strokeWidth={2.2} /> : <Maximize2 size={15} strokeWidth={2.2} />}
        </button>
      </header>

      <div className="glass-panel__scroll">
        {(userText || listening) && (
          <div className="glass-panel__bubble-row">
            <p className={`glass-bubble ${listening && !userText ? 'is-live' : ''}`}>
              {userText || 'Listening…'}
            </p>
          </div>
        )}

        {thinking && <p className="glass-panel__thinking">Thinking</p>}

        {answerText && (
          <RevealingAnswer key={prompt} text={answerText} reducedMotion={reducedMotion} />
        )}

        {pendingApproval && !pendingConfirmation && (
          <div className="glass-panel__actions">
            <button type="button" className="glass-capsule" onClick={onDecline} disabled={approving}>
              Nah
            </button>
            <button
              type="button"
              className="glass-capsule glass-capsule--primary"
              onClick={onApprove}
              disabled={approving}
            >
              {approving ? 'Doing it…' : 'Do it'}
            </button>
          </div>
        )}

        {pendingConfirmation && (
          <p className="glass-panel__hint">
            <ShieldAlert size={13} />
            <span>Safety lock: verify with Vonage 2FA to continue</span>
          </p>
        )}

        {answerText && !busy && !listening && !pendingApproval && (
          <SourceChip
            modelLabel={modelLabel}
            latencyMs={latencyMs}
            action={action}
            sourceMode={sourceMode}
            searchSources={searchSources}
            cloudBytes={cloudBytes}
          />
        )}
      </div>

      <footer className="glass-panel__footer">
        <button
          type="button"
          className={`glass-circle ${voiceMuted ? 'is-dimmed' : ''}`}
          onClick={onToggleMute}
          aria-label={voiceMuted ? 'Unmute Bib voice' : 'Mute Bib voice'}
          title={voiceMuted ? 'Unmute' : 'Mute'}
        >
          {voiceMuted ? <VolumeX size={16} strokeWidth={2.2} /> : <Volume2 size={16} strokeWidth={2.2} />}
        </button>
        <button
          type="button"
          className="glass-circle"
          onClick={onFocusInput}
          aria-label="Type to Bib"
          title="Type to Bib (⌘K)"
        >
          <Keyboard size={16} strokeWidth={2.2} />
        </button>
      </footer>
    </section>
  );
}

/**
 * Where the answer came from, like the reference's "libretexts.org +5" chip: the first web
 * source plus a count when Bib researched online (Tavily), chDB memory when recalled locally,
 * otherwise the on-device model.
 */
function SourceChip({
  modelLabel,
  latencyMs,
  action,
  sourceMode,
  searchSources,
  cloudBytes,
}: {
  modelLabel: string;
  latencyMs: number | null;
  action: string;
  sourceMode: 'offline' | 'online';
  searchSources: ResearchSource[];
  cloudBytes: number;
}) {
  if (sourceMode === 'online' && searchSources.length > 0) {
    const [first, ...rest] = searchSources;
    return (
      <span className="glass-chip-row">
        <a
          className="glass-chip glass-chip--link"
          href={first.url}
          target="_blank"
          rel="noopener noreferrer"
          title={`${first.title} (sent ${cloudBytes} bytes to Tavily)`}
        >
          <Globe size={11} />
          <span>{first.domain || first.title}</span>
        </a>
        {rest.length > 0 && <span className="glass-chip glass-chip--count">+{rest.length}</span>}
      </span>
    );
  }
  if (action.toUpperCase() === 'MEMORY') {
    return (
      <span className="glass-chip" title="Recalled offline from local ClickHouse chDB memory">
        <Database size={11} />
        <span>chDB memory · offline</span>
      </span>
    );
  }
  return (
    <span className="glass-chip">
      <Lock size={10} />
      <span>On this Mac · {modelLabel}</span>
      {latencyMs !== null && <span className="glass-chip__dim">{latencyLabel(latencyMs)}</span>}
    </span>
  );
}

/** Answer text whose words fade in on a calm cascade as they stream in. */
function RevealingAnswer({ text, reducedMotion }: { text: string; reducedMotion: boolean }) {
  const scheduleRef = useRef<number[]>([]);
  // Each word's CSS animation starts when its span mounts, so its delay is fixed the first
  // time the word appears and never rewritten (rewriting would replay finished words).
  const delaysRef = useRef<number[]>([]);
  const tokens = useMemo(() => revealTokens(text), [text]);
  const now = performance.now();
  scheduleRef.current = extendRevealSchedule(scheduleRef.current, tokens.length, now);
  for (let index = delaysRef.current.length; index < tokens.length; index += 1) {
    delaysRef.current.push(Math.max(0, scheduleRef.current[index] - now));
  }

  const paragraphs: { tokens: string[]; first: number }[] = [];
  let current: string[] = [];
  let first = 0;
  tokens.forEach((token, index) => {
    if (current.length === 0) first = index;
    const breaks = token.includes('\n');
    current.push(breaks ? token.trim() : token);
    if (breaks) {
      paragraphs.push({ tokens: current, first });
      current = [];
    }
  });
  if (current.length) paragraphs.push({ tokens: current, first });

  return (
    <div className="glass-answer">
      {paragraphs.map((paragraph, paragraphIndex) => (
        <p key={paragraphIndex}>
          {paragraph.tokens.map((token, offset) => {
            const index = paragraph.first + offset;
            const delay = delaysRef.current[index] ?? 0;
            return (
              <span
                key={index}
                className={reducedMotion ? undefined : 'glass-word'}
                style={reducedMotion ? undefined : { animationDelay: `${delay}ms` }}
              >
                {token}
              </span>
            );
          })}
        </p>
      ))}
    </div>
  );
}

/** Luminous bottom-edge waveform drawn on a canvas at display refresh rate. */
function EdgeWaveform({ mode, reducedMotion }: { mode: WaveformMode; reducedMotion: boolean }) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return undefined;
    const context = canvas.getContext('2d');
    if (!context) return undefined;
    let frame = 0;

    const draw = (nowMs: number) => {
      const ratio = window.devicePixelRatio || 1;
      const width = canvas.clientWidth;
      const height = canvas.clientHeight;
      if (canvas.width !== Math.round(width * ratio)) canvas.width = Math.round(width * ratio);
      if (canvas.height !== Math.round(height * ratio)) canvas.height = Math.round(height * ratio);
      context.setTransform(ratio, 0, 0, ratio, 0, 0);
      context.clearRect(0, 0, width, height);

      const time = reducedMotion ? 0 : nowMs / 1000;
      const energy =
        mode === 'thinking' ? 0.4 : mode === 'speaking' ? speechEnvelope(time) : speechEnvelope(time * 0.8 + 0.7) * 0.85;
      const samples = waveformSamples(72, time, reducedMotion ? 0.3 : energy, mode);
      const maxRise = height * 0.8;
      const points = samples.map((value, index) => ({
        x: (width * index) / (samples.length - 1),
        y: height + 2 - value * maxRise - 3,
      }));

      const crest = new Path2D();
      crest.moveTo(points[0].x, points[0].y);
      for (let index = 1; index < points.length; index += 1) {
        const previous = points[index - 1];
        const currentPoint = points[index];
        crest.quadraticCurveTo(previous.x, previous.y, (previous.x + currentPoint.x) / 2, (previous.y + currentPoint.y) / 2);
      }
      crest.lineTo(points[points.length - 1].x, points[points.length - 1].y);

      const fill = new Path2D(crest);
      fill.lineTo(width, height);
      fill.lineTo(0, height);
      fill.closePath();

      context.globalCompositeOperation = 'lighter';
      const wash = context.createLinearGradient(0, height, 0, height - maxRise);
      wash.addColorStop(0, 'rgba(255,255,255,0.42)');
      wash.addColorStop(1, 'rgba(255,255,255,0)');
      context.fillStyle = wash;
      context.fill(fill);

      const shift = ((time * 0.06) % 1) * width;
      const tint = context.createLinearGradient(-shift, 0, width * 2 - shift, 0);
      tint.addColorStop(0, 'rgba(179,209,255,1)');
      tint.addColorStop(0.25, 'rgba(255,255,255,1)');
      tint.addColorStop(0.5, 'rgba(219,199,255,1)');
      tint.addColorStop(0.75, 'rgba(255,255,255,1)');
      tint.addColorStop(1, 'rgba(184,230,255,1)');
      context.save();
      context.filter = 'blur(9px)';
      context.strokeStyle = tint;
      context.lineWidth = 7;
      context.lineCap = 'round';
      context.stroke(crest);
      context.restore();

      context.strokeStyle = 'rgba(255,255,255,0.95)';
      context.lineWidth = 1.6;
      context.stroke(crest);

      if (!reducedMotion) frame = requestAnimationFrame(draw);
    };

    frame = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(frame);
  }, [mode, reducedMotion]);

  return <canvas ref={canvasRef} className="glass-panel__wave" aria-hidden="true" />;
}
