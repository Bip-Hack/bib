import { useEffect, useState, type FormEvent } from 'react';
import { BorderBeam } from 'border-beam';
import {
  ArrowUp,
  Database,
  Flame,
  GitCompareArrows,
  Globe,
  Mic,
  Plane,
  Radio,
  Shield,
  Square,
  Terminal,
  Volume2,
  VolumeX,
  Wand2,
  WifiOff,
} from 'lucide-react';
import { BEAM_SPECS } from '../beamConfig';
import { resolveGhostPosture } from '../ghostPhysics';
import type { BuddyOutfit } from '../types';
import type { PlovEngineSnapshot } from '../usePlovEngine';
import { CompareScoreboard } from './CompareScoreboard';
import { OutfitPopover, type PopoverTab } from './OutfitPopover';
import { PlovGhostBuddy } from './PlovGhostBuddy';
import { SpeechBubble } from './SpeechBubble';
import { Vonage2FAModal } from './Vonage2FAModal';

interface OverlayViewProps {
  engine: PlovEngineSnapshot;
  outfit: BuddyOutfit;
  reducedMotion: boolean;
  onOutfitChange: (next: BuddyOutfit) => void;
}

export function OverlayView({
  engine,
  outfit,
  reducedMotion,
  onOutfitChange,
}: OverlayViewProps) {
  const [promptOpen, setPromptOpen] = useState(false);
  const [outfitOpen, setOutfitOpen] = useState(false);
  const [memoryOpen, setMemoryOpen] = useState(false);
  const [studioTab, setStudioTab] = useState<PopoverTab>('f13');
  const [draft, setDraft] = useState('');

  const spec = BEAM_SPECS[engine.beamMode];
  const beamActive = spec.active && !reducedMotion;
  const ghostPosture = resolveGhostPosture({
    sleeping: engine.sleeping,
    busy: engine.busy,
    beamMode: engine.beamMode,
    action: engine.action,
    targetRect: engine.targetRect,
    hasPendingConfirmation: engine.pendingConfirmation !== null,
  });

  // Keep the 380x420 panel clean when a Vonage 2FA gate opens
  useEffect(() => {
    if (engine.pendingConfirmation) {
      setPromptOpen(false);
      setOutfitOpen(false);
      setMemoryOpen(false);
    }
  }, [engine.pendingConfirmation]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.altKey && (event.metaKey || event.ctrlKey) && event.code === 'KeyC') {
        event.preventDefault();
        void engine.toggleCompareEnabled();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [engine]);

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    if (!draft.trim()) return;
    const text = draft.trim();
    setDraft('');
    void engine.sendCommand(text);
  };

  const displayMs = engine.latencyMs ?? engine.stats.p50Ms;
  const latencyTone =
    displayMs < 300 ? 'fast' : displayMs < 600 ? 'mid' : 'slow';

  return (
    <div className="overlay-root">
      <div className="overlay-stack">
        {/* Compact Vonage 2FA card or live speech bubble */}
        {engine.pendingConfirmation ? (
          <Vonage2FAModal
            pending={engine.pendingConfirmation}
            compact
            onStart2FA={engine.startVonage2FA}
            onVerify2FA={engine.verifyVonage2FA}
            onCancel={engine.cancelPending}
          />
        ) : (
          <>
            <SpeechBubble
              speech={engine.speech}
              action={engine.action}
              beamMode={engine.beamMode}
              targetRect={engine.targetRect}
              pendingConfirmation={null}
              pendingApproval={engine.pendingApproval}
              approving={engine.submitting}
              onApprovePending={() => void engine.approvePendingAction()}
              onCancelPending={() => void engine.cancelPendingAction()}
              sourceMode={engine.sourceMode}
              sourceLabel={engine.sourceLabel}
              searchSources={engine.searchSources}
              cloudBytes={engine.lastCloudBytes}
              compact
            />
            <CompareScoreboard
              enabled={engine.compareEnabled}
              trainedAvailable={engine.trainedAvailable}
              trainedFallbackToBase={engine.trainedFallbackToBase}
              comparison={engine.lastComparison}
              scoreboard={engine.compareScoreboard}
              submitting={engine.submitting}
              compact
              onRunPreview={() => void engine.runComparePreview()}
              onReset={() => void engine.resetCompareScoreboard()}
              onOverrideVerdict={(side, next) => void engine.overrideCompareVerdict(side, next)}
            />
          </>
        )}

        {/* Compact floating translucent buddy pod wrapped in BorderBeam */}
        <div className="overlay-pod-anchor">
          <BorderBeam
            size={spec.cardSize}
            colorVariant={spec.colorVariant}
            theme="dark"
            duration={spec.duration}
            strength={spec.strength}
            active={beamActive}
            borderRadius={26}
            css={spec.css}
            className="overlay-beam-wrap"
          >
            <div className="overlay-pod">
              <div className="overlay-avatar-stage">
                <PlovGhostBuddy
                  outfit={outfit}
                  posture={ghostPosture}
                  size={84}
                  reducedMotion={reducedMotion}
                  targetRect={engine.targetRect}
                  whirl={engine.busy ? 1.2 : 0}
                  ariaLabel={`Bib Ghost buddy, ${ghostPosture}`}
                />
              </div>

              <div className="overlay-pod__right">
                <div className="overlay-status-row">
                  <button
                    type="button"
                    className={`micro-offline micro-offline--btn ${
                      engine.onlineResearchEnabled ? 'is-online-research' : ''
                    }`}
                    onClick={() => void engine.toggleOnlineResearch()}
                    title={
                      engine.onlineResearchEnabled
                        ? 'Online Research (Tavily) ON — click for strict Offline default'
                        : 'Offline default (0 bytes) — click to enable Tavily Online Research'
                    }
                  >
                    {engine.onlineResearchEnabled ? <Globe size={10} /> : <Plane size={10} />}
                    <span>{engine.onlineResearchEnabled ? 'TAVILY ON' : '0 BYTES'}</span>
                  </button>
                  <button
                    type="button"
                    className={`micro-chdb micro-chdb--btn tabular-nums ${
                      memoryOpen ? 'is-active' : ''
                    }`}
                    onClick={() => {
                      setMemoryOpen((v) => !v);
                      setPromptOpen(false);
                      setOutfitOpen(false);
                    }}
                    title={`ClickHouse chDB · ${engine.stats.savedSummary}`}
                  >
                    <Database size={9.5} />
                    <span>
                      {engine.stats.actionsToday > 0 && engine.stats.secondsSavedToday >= 60
                        ? `${engine.stats.minutesSavedToday}m`
                        : `${engine.stats.speedupX.toFixed(0)}× chDB`}
                    </span>
                  </button>
                  <span className={`micro-latency micro-latency--${latencyTone} tabular-nums`}>
                    {displayMs} ms
                  </span>
                  <span
                    className={`tier-badge tier-badge--compact ${
                      engine.activeTier === '8B' ? 'is-deep' : 'is-fast'
                    }`}
                    title={`Active local tier: ${engine.activeTier}`}
                  >
                    {engine.activeTier}
                  </span>
                </div>

                <div className="overlay-actions">
                  <button
                    type="button"
                    className={`overlay-chip voice-talk-chip ${
                      engine.voiceListening ? 'is-listening' : ''
                    }`}
                    onClick={() => void engine.toggleVoiceTalk()}
                    aria-pressed={engine.voiceListening}
                    title={
                      engine.voiceListening
                        ? 'Stop listening and send to Bib'
                        : 'Talk to Bib (or hold ⌥Space)'
                    }
                  >
                    {engine.voiceListening ? <Square size={10.5} /> : <Mic size={11.5} />}
                    <span>{engine.voiceListening ? 'Send' : 'Talk'}</span>
                  </button>
                  <button
                    type="button"
                    className={`overlay-chip ${promptOpen ? 'is-active' : ''}`}
                    onClick={() => {
                      setPromptOpen((v) => !v);
                      setOutfitOpen(false);
                    }}
                    title="Quick command"
                  >
                    <Terminal size={11.5} />
                    <span>Ask</span>
                  </button>
                  <button
                    type="button"
                    data-outfit-trigger="true"
                    className={`overlay-chip ${outfitOpen ? 'is-active' : ''}`}
                    onClick={() => {
                      setOutfitOpen((v) => !v);
                      setPromptOpen(false);
                    }}
                    title="F13 Vector Summon & Wardrobe"
                  >
                    <Wand2 size={11.5} />
                    <span>Summon</span>
                  </button>
                  <div className="voice-compact-group" role="group" aria-label="Gradium voice">
                    <button
                      type="button"
                      className={`overlay-chip voice-compact-toggle ${
                        engine.voiceMuted
                          ? 'is-muted'
                          : engine.voiceSpeaking
                            ? 'is-on is-speaking'
                            : 'is-on'
                      }`}
                      onClick={() => void engine.toggleVoiceMute()}
                      aria-pressed={!engine.voiceMuted}
                      aria-label={
                        engine.voiceMuted ? 'Unmute Bib voice' : 'Mute Bib voice'
                      }
                      title={
                        engine.voiceMuted
                          ? 'Muted — click to unmute'
                          : engine.voiceSpeaking
                            ? 'Bib is speaking — click to mute'
                            : engine.voiceMode === 'online' && engine.voiceOnlineConfigured
                              ? 'Online Voice — click to mute'
                              : 'Offline Voice — click to mute'
                      }
                    >
                      {engine.voiceMuted ? (
                        <VolumeX size={11.5} />
                      ) : (
                        <Volume2 size={11.5} />
                      )}
                      <span>
                        {engine.voiceMuted
                          ? 'Muted'
                          : engine.voiceSpeaking
                            ? 'Speaking'
                            : 'ON'}
                      </span>
                    </button>
                    <button
                      type="button"
                      className={`overlay-chip voice-compact-mode ${
                        engine.voiceMode === 'online' && engine.voiceOnlineConfigured
                          ? 'is-online'
                          : 'is-offline'
                      }`}
                      onClick={() => void engine.toggleVoiceMode()}
                      title={
                        engine.voiceOnlineConfigured
                          ? `Voice: ${
                              engine.voiceMode === 'offline'
                                ? 'Offline Voice'
                                : 'Online Voice'
                            }`
                          : 'Offline Voice active'
                      }
                    >
                      {engine.voiceMode === 'online' && engine.voiceOnlineConfigured ? (
                        <Radio size={10.5} />
                      ) : (
                        <WifiOff size={10.5} />
                      )}
                      <span>
                        {engine.voiceMode === 'online' && engine.voiceOnlineConfigured
                          ? 'Online Voice'
                          : 'Offline Voice'}
                      </span>
                    </button>
                  </div>
                  <button
                    type="button"
                    className={`overlay-chip spicy-compact-toggle ${
                      engine.spicyMode ? 'is-spicy' : 'is-clean'
                    }`}
                    onClick={() => void engine.toggleSpicyMode()}
                    aria-pressed={engine.spicyMode}
                    title={
                      engine.spicyMode
                        ? 'Bib Spicy mode ON — click for Jury-Safe Clean mode'
                        : 'Bib Clean mode (Jury-Safe) — click for Spicy mode'
                    }
                  >
                    {engine.spicyMode ? <Flame size={10.5} /> : <Shield size={10.5} />}
                    <span>{engine.spicyMode ? 'Spicy' : 'Clean'}</span>
                  </button>
                  <button
                    type="button"
                    className={`overlay-chip compare-compact-toggle ${
                      engine.compareEnabled ? 'is-active' : ''
                    }`}
                    onClick={() => void engine.toggleCompareEnabled()}
                    aria-pressed={engine.compareEnabled}
                    title="Toggle Base vs Bib live compare mode (⌥⌘C)"
                  >
                    <GitCompareArrows size={10.5} />
                    <span>{engine.compareEnabled ? 'Base vs Bib' : 'Compare'}</span>
                  </button>
                  <button
                    type="button"
                    className={`overlay-chip ${engine.dryRun ? '' : 'is-live'}`}
                    onClick={() => engine.setDryRun(!engine.dryRun)}
                    title="Toggle Dry-Run / Execute"
                  >
                    <span>{engine.dryRun ? 'Dry' : 'Exec'}</span>
                  </button>
                </div>
              </div>
            </div>
          </BorderBeam>

          {memoryOpen && (
            <div className="overlay-memory-card" role="region" aria-label="Bib local ClickHouse memory">
              <div className="overlay-memory-card__top">
                <span className="overlay-memory-card__title">
                  <Database size={11} />
                  <span>{engine.stats.savedSummary}</span>
                </span>
                <span className="overlay-memory-card__meta tabular-nums">
                  {engine.stats.actionsToday} today
                </span>
              </div>
              {engine.stats.topApps.length > 0 && (
                <div className="overlay-memory-card__apps">
                  {engine.stats.topApps.slice(0, 3).map((app) => (
                    <span key={app.appName} className="overlay-memory-chip">
                      {app.appName} · {app.actions}×
                    </span>
                  ))}
                </div>
              )}
              {engine.stats.recentActions.length > 0 && (
                <div className="overlay-memory-card__recent">
                  {engine.stats.recentActions.slice(0, 2).map((item, idx) => (
                    <div key={`${item.ts}-${idx}`} className="overlay-memory-row">
                      <span className="overlay-memory-row__app">{item.appName}</span>
                      <span className="overlay-memory-row__prompt">
                        {item.prompt || item.action}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {promptOpen && (
            <form className="overlay-input-bar" onSubmit={handleSubmit}>
              <input
                type="text"
                value={draft}
                onChange={(event) => setDraft(event.target.value)}
                placeholder="Ask Bib anything..."
                autoFocus
              />
              <button
                type="submit"
                className="send-btn send-btn--sm"
                disabled={!draft.trim() || engine.submitting}
                aria-label="Send local command"
              >
                <ArrowUp size={14} />
              </button>
            </form>
          )}

          <OutfitPopover
            open={outfitOpen}
            outfit={outfit}
            activeTab={studioTab}
            compact
            onTabChange={setStudioTab}
            onChange={onOutfitChange}
            onClose={() => setOutfitOpen(false)}
          />
        </div>
      </div>
    </div>
  );
}
