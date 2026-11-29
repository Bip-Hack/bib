import { useEffect, useRef, useState, type FormEvent } from 'react';
import { ArrowUp, Mic, Square, X } from 'lucide-react';
import { formatModelName, mascotStateFor, phaseLabel, resolvePhase, type Phase } from '../bip/mood';
import type { EyeTheme } from '../bip/themes';
import { earlierTurns, useConversation, type Turn } from '../conversation';
import { cleanAnswerText, type WaveformMode } from '../glassPanel';
import { DEMO_PROMPTS, MEMORY_PROMPT } from '../prompts';
import type { PlovEngineSnapshot } from '../usePlovEngine';
import { RevealingText, SourceLine, Waveform } from './Answer';
import { Approval } from './Approval';
import { BipMascot } from './BipMascot';
import { Compare } from './Compare';
import { InteractiveDrawingCanvas } from './InteractiveDrawingCanvas';
import { Morph } from './Morph';
import { Rail } from './Rail';
import { SafetyHold } from './SafetyHold';

// The full panel (127.0.0.1:5173): a calm control room. BIP in the middle, what it's saying
// right under it, the conversation below, settings and local memory in a quiet rail. One surface
// under the mascot changes shape for every state: a line, an approval card, a safety hold.

interface ControlRoomProps {
  engine: PlovEngineSnapshot;
  theme: EyeTheme;
  eye: string;
  reducedMotion: boolean;
  onTheme: (next: EyeTheme) => void;
}

function ThreadTurn({ turn }: { turn: Turn }) {
  return (
    <li className="turn" data-who={turn.who} data-tone={turn.tone}>
      <span className="turn__who">{turn.who === 'you' ? 'You' : 'BIP'}</span>
      <p className="turn__text">{turn.text}</p>
    </li>
  );
}

export function ControlRoom({ engine, theme, eye, reducedMotion, onTheme }: ControlRoomProps) {
  const [draft, setDraft] = useState('');
  const inputRef = useRef<HTMLInputElement | null>(null);
  const threadRef = useRef<HTMLOListElement | null>(null);
  const convo = useConversation(engine);

  const phase: Phase = resolvePhase({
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
  const mascotState = mascotStateFor(phase, engine.spicyMode);
  const held = engine.pendingConfirmation !== null;
  const asking = engine.pendingApproval !== null && !held;
  const variant = held ? 'hold' : asking ? 'card' : 'line';

  // While a voice turn is in flight the engine echoes the quoted prompt as its speech.
  const prompt = engine.lastPrompt.trim();
  const echoes = prompt.length > 0 && (engine.speech.trim() === `“${prompt}”` || engine.speech.trim() === `"${prompt}"`);
  const thinking = phase === 'thinking' && (echoes || !engine.speech.trim());
  const listening = phase === 'listening';
  const answer = listening
    ? engine.voiceTranscript || 'Listening.'
    : thinking
      ? 'Thinking'
      : cleanAnswerText(engine.speech);
  const wave: WaveformMode | null = listening
    ? 'listening'
    : phase === 'speaking'
      ? 'speaking'
      : phase === 'thinking'
        ? 'thinking'
        : null;
  const earlier = earlierTurns(convo.turns);

  // ⌘K to ask, ⌥⌘C to compare, Esc to back out of whatever BIP is waiting on, Return to approve.
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const mod = event.metaKey || event.ctrlKey;
      if (mod && !event.altKey && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        inputRef.current?.focus();
        return;
      }
      if (mod && event.altKey && event.code === 'KeyC') {
        event.preventDefault();
        void engine.toggleCompareEnabled();
        return;
      }
      if (event.key === 'Escape') {
        if (engine.pendingConfirmation) engine.cancelPending();
        else if (engine.pendingApproval) void engine.cancelPendingAction();
        return;
      }
      if (
        event.key === 'Enter' &&
        engine.pendingApproval &&
        !engine.pendingConfirmation &&
        document.activeElement !== inputRef.current &&
        !(document.activeElement instanceof HTMLButtonElement)
      ) {
        event.preventDefault();
        convo.expectReply();
        void engine.approvePendingAction();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [convo, engine]);

  useEffect(() => {
    const el = threadRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [earlier.length]);

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!draft.trim() || engine.submitting) return;
    convo.ask(draft);
    setDraft('');
  };

  const speaking = engine.voiceSpeaking && !engine.voiceMuted;
  const modelLabel = formatModelName(engine.modelName);

  return (
    <div className="room" data-phase={phase}>
      <header className="room__bar">
        <div className="brand">
          <span className="wordmark">BIP</span>
          <span className="brand__status" data-phase={phase} aria-live="polite">
            {phaseLabel(phase)}
          </span>
        </div>
        <span className="room__hint">
          <span className="keyhint">⌘K</span> to ask
          <span className="room__hint-sep" aria-hidden="true" />
          <span className="keyhint">⌥ Space</span> to talk
        </span>
      </header>

      <main className="room__main">
        <section className="stage" aria-label="BIP">
          <BipMascot
            variant="stage"
            state={mascotState}
            eyeColor={eye}
            label={`BIP, ${phaseLabel(phase).toLowerCase()}`}
            onPoke={engine.sleeping ? engine.toggleSleep : undefined}
          />

          <Morph className="voice" data-variant={variant} data-phase={phase} aria-live="polite">
            {held && engine.pendingConfirmation ? (
              <SafetyHold
                pending={engine.pendingConfirmation}
                onStart={engine.startVonage2FA}
                onVerify={async (...args) => {
                  convo.expectReply();
                  return engine.verifyVonage2FA(...args);
                }}
                onCancel={engine.cancelPending}
              />
            ) : asking && engine.pendingApproval ? (
              <Approval
                pending={engine.pendingApproval}
                busy={engine.submitting}
                meta={`${engine.latencyMs ?? engine.stats.p50Ms} ms · ${modelLabel}`}
                onApprove={() => {
                  convo.expectReply();
                  void engine.approvePendingAction();
                }}
                onCancel={() => void engine.cancelPendingAction()}
              />
            ) : (
              <div className="line">
                {prompt && !listening && (
                  <p className="line__asked" title={prompt}>
                    {prompt}
                  </p>
                )}
                <p
                  className="line__text"
                  data-phase={thinking ? 'thinking' : phase}
                  data-long={answer.length > 80}
                  key={thinking || listening ? phase : prompt}
                >
                  {thinking || listening ? answer : <RevealingText text={answer} reducedMotion={reducedMotion} />}
                </p>
                <Waveform className="line__wave" mode={wave} reducedMotion={reducedMotion} />
                <p className="line__meta">
                  <SourceLine
                    action={engine.action}
                    sourceMode={engine.sourceMode}
                    searchSources={engine.searchSources}
                    cloudBytes={engine.lastCloudBytes}
                    latencyMs={engine.latencyMs}
                    modelLabel={modelLabel}
                    connected={engine.connected}
                  />
                </p>
              </div>
            )}
          </Morph>

          {engine.teach && engine.teach.steps.length > 0 && !held && (
            <ol className="steps" aria-label={engine.teach.goal || 'Steps'}>
              {engine.teach.steps.map((step) => (
                <li key={step.step} className="steps__item" data-status={step.status}>
                  <span className="steps__num mono tabular">{step.step}</span>
                  <span className="steps__text">
                    <span className="steps__title">{step.title}</span>
                    {step.instruction && <span className="steps__hint">{step.instruction}</span>}
                  </span>
                </li>
              ))}
            </ol>
          )}
        </section>

        <section className="thread" aria-label="Conversation">
          {(engine.activeDrawing || engine.drawingStreaming) && !held && (
            <InteractiveDrawingCanvas
              drawing={engine.activeDrawing}
              streaming={engine.drawingStreaming}
              streamingStrokeCount={engine.drawingStrokeCount}
              streamingPartialSvg={engine.drawingPartialSvg}
              fallbackReason={engine.drawingFallbackReason}
              highlightedPartId={engine.highlightedPartId}
              drawStatus={engine.drawStatus}
              reducedMotion={reducedMotion}
              onHighlightPart={(pid, speak) => void engine.highlightDrawingPart(pid, speak)}
              onClear={() => void engine.clearDrawing()}
              onChangeMode={(mode) => void engine.setDrawMode(mode)}
            />
          )}
          {engine.compareEnabled && !held && (
            <Compare
              trainedAvailable={engine.trainedAvailable}
              trainedFallbackToBase={engine.trainedFallbackToBase}
              comparison={engine.lastComparison}
              scoreboard={engine.compareScoreboard}
              submitting={engine.submitting}
              onRunPreview={() => void engine.runComparePreview()}
              onReset={() => void engine.resetCompareScoreboard()}
              onOverrideVerdict={(side, next) => void engine.overrideCompareVerdict(side, next)}
            />
          )}
          {earlier.length > 0 && !engine.compareEnabled ? (
            <>
              <div className="thread__head">
                <h2 className="thread__title">Earlier</h2>
                <button type="button" className="link" onClick={convo.clear}>
                  Clear
                </button>
              </div>
              <ol className="thread__list" ref={threadRef}>
                {earlier.map((turn) => (
                  <ThreadTurn key={turn.id} turn={turn} />
                ))}
              </ol>
            </>
          ) : (
            !prompt &&
            !engine.compareEnabled &&
            !engine.teach && (
              <div className="try">
                <h2 className="thread__title">Try</h2>
                <ul className="try__list">
                  {DEMO_PROMPTS.map((demo) => (
                    <li key={demo.id}>
                      <button
                        type="button"
                        className="try__item"
                        data-category={demo.category}
                        disabled={engine.submitting || held}
                        onClick={() => convo.ask(demo.prompt)}
                      >
                        <span className="try__label">{demo.label}</span>
                        <span className="try__prompt">{demo.prompt}</span>
                        <ArrowUp className="try__go" size={15} aria-hidden="true" />
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            )
          )}
        </section>

        <div className="dock">
          <form className="ask" onSubmit={submit} data-listening={engine.voiceListening}>
            <button
              type="button"
              className="ask__mic"
              onClick={() => void engine.toggleVoiceTalk()}
              aria-pressed={engine.voiceListening}
              aria-label={engine.voiceListening ? 'Stop listening and send' : 'Talk to BIP'}
              title={engine.voiceListening ? 'Stop and send' : 'Talk (or hold ⌥ Space)'}
              disabled={held}
            >
              {engine.voiceListening ? <Square size={14} fill="currentColor" /> : <Mic size={18} strokeWidth={1.75} />}
            </button>
            <input
              ref={inputRef}
              className="ask__input"
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              placeholder={
                engine.voiceListening
                  ? 'Listening. Click the mic again to send.'
                  : engine.sleeping
                    ? 'BIP is napping. Ask anything to wake it.'
                    : 'Ask BIP'
              }
              aria-label="Ask BIP"
              disabled={held}
              autoComplete="off"
              spellCheck={false}
            />
            {speaking ? (
              <button
                type="button"
                className="ask__send"
                onClick={() => void engine.stopVoicePlayback()}
                aria-label="Stop speaking"
                title="Stop speaking"
              >
                <X size={16} />
              </button>
            ) : (
              <button
                type="submit"
                className="ask__send"
                disabled={!draft.trim() || engine.submitting || held}
                aria-label="Send"
              >
                <ArrowUp size={17} strokeWidth={2} />
              </button>
            )}
          </form>
          {(earlier.length > 0 || prompt || engine.compareEnabled) && (
            <div className="chips" aria-label="Try">
              {DEMO_PROMPTS.map((demo) => (
                <button
                  key={demo.id}
                  type="button"
                  className="chip"
                  disabled={engine.submitting || held}
                  onClick={() => convo.ask(demo.prompt)}
                  title={demo.prompt}
                >
                  {demo.label}
                </button>
              ))}
            </div>
          )}
        </div>
      </main>

      <aside className="rail" aria-label="Settings and memory" data-dim={held} inert={held}>
        <Rail engine={engine} theme={theme} onTheme={onTheme} onAskMemory={() => convo.ask(MEMORY_PROMPT)} />
      </aside>
    </div>
  );
}
