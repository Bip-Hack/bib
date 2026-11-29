import { useEffect, useRef, useState, type FormEvent } from 'react';
import { ArrowUp, Mic, Square } from 'lucide-react';
import { formatModelName, mascotStateFor, phaseLabel, resolvePhase } from '../bip/mood';
import { cleanAnswerText, type WaveformMode } from '../glassPanel';
import type { PlovEngineSnapshot } from '../usePlovEngine';
import { RevealingText, SourceLine, Waveform } from './Answer';
import { Approval } from './Approval';
import { BipMascot } from './BipMascot';
import { CompareLine } from './Compare';
import { InteractiveDrawingCanvas } from './InteractiveDrawingCanvas';
import { Morph } from './Morph';
import { SafetyHold } from './SafetyHold';

// The overlay (`?mode=overlay`): hosted in the app's transparent floating panel (380×420) next
// to the cursor. Just BIP and what it's saying. No chrome, no background: the desktop shows
// through everywhere except the bubble and the mascot. The top 28 px belong to the native drag bar.

interface OverlayViewProps {
  engine: PlovEngineSnapshot;
  eye: string;
  reducedMotion: boolean;
}

export function OverlayView({ engine, eye, reducedMotion }: OverlayViewProps) {
  const [draft, setDraft] = useState('');
  const inputRef = useRef<HTMLInputElement | null>(null);

  const phase = resolvePhase({
    sleeping: engine.sleeping,
    busy: engine.busy,
    submitting: engine.submitting,
    beamMode: engine.beamMode,
    action: engine.action,
    voiceListening: engine.voiceListening,
    voiceSpeaking: engine.voiceSpeaking,
    hasPendingApproval: engine.pendingApproval !== null,
    hasPendingConfirmation: engine.pendingConfirmation !== null,
  });
  const held = engine.pendingConfirmation !== null;
  const asking = engine.pendingApproval !== null && !held;
  const variant = held ? 'hold' : asking ? 'card' : 'line';
  const showBubble = held || asking || (!engine.sleeping && engine.speech.trim().length > 0);

  const prompt = engine.lastPrompt.trim();
  const echoes = prompt.length > 0 && (engine.speech.trim() === `“${prompt}”` || engine.speech.trim() === `"${prompt}"`);
  const thinking = phase === 'thinking' && (echoes || !engine.speech.trim());
  const listening = phase === 'listening';
  const answer = listening ? engine.voiceTranscript || 'Listening.' : thinking ? 'Thinking' : cleanAnswerText(engine.speech);
  const wave: WaveformMode | null = listening ? 'listening' : phase === 'speaking' ? 'speaking' : phase === 'thinking' ? 'thinking' : null;

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.altKey && (event.metaKey || event.ctrlKey) && event.code === 'KeyC') {
        event.preventDefault();
        void engine.toggleCompareEnabled();
        return;
      }
      if (event.key !== 'Escape') return;
      if (engine.pendingConfirmation) engine.cancelPending();
      else if (engine.pendingApproval) void engine.cancelPendingAction();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [engine]);

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!draft.trim() || engine.submitting) return;
    void engine.sendCommand(draft.trim());
    setDraft('');
  };

  return (
    <div className="ov" data-phase={phase} data-variant={variant}>
      <Morph
        className="ov__bubble voice"
        data-variant={variant}
        data-phase={phase}
        data-show={showBubble}
        aria-live="polite"
      >
        {held && engine.pendingConfirmation ? (
          <SafetyHold
            compact
            pending={engine.pendingConfirmation}
            onStart={engine.startVonage2FA}
            onVerify={engine.verifyVonage2FA}
            onCancel={engine.cancelPending}
          />
        ) : asking && engine.pendingApproval ? (
          <Approval
            compact
            pending={engine.pendingApproval}
            busy={engine.submitting}
            onApprove={() => void engine.approvePendingAction()}
            onCancel={() => void engine.cancelPendingAction()}
          />
        ) : (
          <div className="line line--compact">
            <p className="line__text" data-phase={thinking ? 'thinking' : phase} key={thinking || listening ? phase : prompt}>
              {thinking || listening ? answer : <RevealingText text={answer} reducedMotion={reducedMotion} />}
            </p>
            <Waveform className="line__wave" mode={wave} reducedMotion={reducedMotion} />
            {(engine.activeDrawing || engine.drawingStreaming) && (
              <InteractiveDrawingCanvas
                drawing={engine.activeDrawing}
                streaming={engine.drawingStreaming}
                streamingStrokeCount={engine.drawingStrokeCount}
                streamingPartialSvg={engine.drawingPartialSvg}
                fallbackReason={engine.drawingFallbackReason}
                highlightedPartId={engine.highlightedPartId}
                drawStatus={engine.drawStatus}
                reducedMotion={reducedMotion}
                compact
                onHighlightPart={(pid, speak) => void engine.highlightDrawingPart(pid, speak)}
                onClear={() => void engine.clearDrawing()}
                onChangeMode={(mode) => void engine.setDrawMode(mode)}
              />
            )}
            {engine.compareEnabled && (
              <CompareLine comparison={engine.lastComparison} scoreboard={engine.compareScoreboard} />
            )}
            <p className="line__meta">
              <SourceLine
                action={engine.action}
                sourceMode={engine.sourceMode}
                searchSources={engine.searchSources}
                cloudBytes={engine.lastCloudBytes}
                latencyMs={engine.latencyMs}
                modelLabel={formatModelName(engine.modelName)}
                connected={engine.connected}
              />
            </p>
          </div>
        )}
      </Morph>

      <div className="ov__row">
        <BipMascot
          variant="badge"
          className="ov__mascot"
          state={mascotStateFor(phase, engine.spicyMode)}
          eyeColor={eye}
          label={`BIP, ${phaseLabel(phase).toLowerCase()}`}
          onPoke={() => (engine.sleeping ? engine.toggleSleep() : inputRef.current?.focus())}
        />
        <form className="ov__ask ask" onSubmit={submit} data-listening={engine.voiceListening} aria-hidden={held}>
          <button
            type="button"
            className="ask__mic"
            onClick={() => void engine.toggleVoiceTalk()}
            aria-pressed={engine.voiceListening}
            aria-label={engine.voiceListening ? 'Stop listening and send' : 'Talk to BIP'}
            tabIndex={held ? -1 : 0}
          >
            {engine.voiceListening ? <Square size={12} fill="currentColor" /> : <Mic size={16} strokeWidth={1.75} />}
          </button>
          <input
            ref={inputRef}
            className="ask__input"
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            placeholder={engine.voiceListening ? 'Listening…' : 'Ask BIP'}
            aria-label="Ask BIP"
            autoComplete="off"
            spellCheck={false}
            tabIndex={held ? -1 : 0}
          />
          <button
            type="submit"
            className="ask__send"
            disabled={!draft.trim() || engine.submitting}
            aria-label="Send"
            tabIndex={held ? -1 : 0}
          >
            <ArrowUp size={15} strokeWidth={2} />
          </button>
        </form>
      </div>
    </div>
  );
}
