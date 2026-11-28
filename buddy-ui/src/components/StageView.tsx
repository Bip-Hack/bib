import { useEffect, useRef, useState, type FormEvent } from 'react';
import { BorderBeam } from 'border-beam';
import {
  ArrowUp,
  Check,
  Cpu,
  Database,
  Flame,
  GitCompareArrows,
  Globe,
  Mic,
  Moon,
  Plane,
  Radio,
  Shield,
  ShieldCheck,
  Shirt,
  Sparkles,
  Square,
  Sun,
  Volume2,
  VolumeX,
  Wand2,
  WifiOff,
  Zap,
} from 'lucide-react';
import { BEAM_SPECS } from '../beamConfig';
import { resolveGhostPosture } from '../ghostPhysics';
import { DEMO_PROMPTS, OUTFIT_PRESETS } from '../outfits';
import type { BuddyOutfit } from '../types';
import type { PlovEngineSnapshot } from '../usePlovEngine';
import { ClickHouseStatsPopover } from './ClickHouseStatsPopover';
import { CompareScoreboard } from './CompareScoreboard';
import { OutfitPopover, type PopoverTab } from './OutfitPopover';
import { PlovGhostBuddy } from './PlovGhostBuddy';
import { GlassAnswerPanel } from './GlassAnswerPanel';
import { Vonage2FAModal } from './Vonage2FAModal';

interface StageViewProps {
  engine: PlovEngineSnapshot;
  outfit: BuddyOutfit;
  reducedMotion: boolean;
  onOutfitChange: (next: BuddyOutfit) => void;
}

function formatModelBadge(rawModel: string): string {
  const cleaned = rawModel
    .trim()
    .replace(/\.gguf$/i, '')
    .replace(/-(?:IQ\d+_[A-Z0-9_]+|Q\d+_[A-Z0-9_]+|Q\d+_\d+|BF16|F16|FP16)$/i, '')
    .replace(/\s*·\s*Metal$/i, '')
    .replace(/\s*\(Local Metal\)$/i, '')
    .trim();
  return cleaned || rawModel;
}

export function StageView({
  engine,
  outfit,
  reducedMotion,
  onOutfitChange,
}: StageViewProps) {
  const [draft, setDraft] = useState('');
  const [outfitOpen, setOutfitOpen] = useState(false);
  const [studioTab, setStudioTab] = useState<PopoverTab>('wardrobe');
  const [statsOpen, setStatsOpen] = useState(false);
  const inputRef = useRef<HTMLInputElement | null>(null);

  const spec = BEAM_SPECS[engine.beamMode];
  const beamActive = spec.active && !reducedMotion;
  const activeCustomPath = outfit.customPath ?? undefined;

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && !event.altKey && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        inputRef.current?.focus();
      } else if (event.altKey && (event.metaKey || event.ctrlKey) && event.code === 'KeyC') {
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
    const prompt = draft.trim();
    setDraft('');
    void engine.sendCommand(prompt);
  };

  const openStudioTab = (targetTab: PopoverTab) => {
    setStatsOpen(false);
    if (outfitOpen && studioTab === targetTab) {
      setOutfitOpen(false);
    } else {
      setStudioTab(targetTab);
      setOutfitOpen(true);
    }
  };

  const displayMs = engine.latencyMs ?? engine.stats.p50Ms;
  const latencyTone =
    displayMs < 300 ? 'fast' : displayMs < 600 ? 'mid' : 'slow';

  const activeBuddyLabel =
    outfit.customName ??
    OUTFIT_PRESETS.find((preset) => preset.id === outfit.presetId)?.name ??
    'Custom';

  const compactModelLabel = formatModelBadge(engine.modelName);
  const isOnlineVoice = engine.voiceMode === 'online' && engine.voiceOnlineConfigured;
  const voiceStatusLabel = engine.voiceMuted
    ? 'Muted'
    : engine.voiceSpeaking
      ? 'Speaking'
      : isOnlineVoice
        ? 'Online Voice'
        : 'Offline Voice';

  const ghostPosture = resolveGhostPosture({
    sleeping: engine.sleeping,
    busy: engine.busy,
    beamMode: engine.beamMode,
    action: engine.action,
    targetRect: engine.targetRect,
    hasPendingConfirmation: engine.pendingConfirmation !== null,
  });

  return (
    <div
      className="stage-shell"
      style={{
        ['--ambient-glow' as string]: spec.ambientGlow,
        ['--state-accent' as string]: spec.accentHex,
      }}
    >
      {/* Full-viewport edge BorderBeam active whenever the local AI operates */}
      <div className="viewport-beam-layer" aria-hidden="true">
        <BorderBeam
          size={spec.viewportSize}
          colorVariant={spec.colorVariant}
          theme="dark"
          duration={spec.duration}
          strength={spec.viewportStrength}
          active={beamActive}
          borderRadius={20}
          css={spec.css}
          className="viewport-beam-frame"
        >
          <div className="viewport-beam-inner" />
        </BorderBeam>
      </div>

      {/* Subtle ambient background glow */}
      <div className="stage-ambient" aria-hidden="true" />

      {/* Top Apple-style Floating Stage HUD Pill */}
      <header className="top-hud">
        <div className="hud-pill">
          <button
            type="button"
            className={`offline-badge offline-badge--btn ${
              engine.onlineResearchEnabled ? 'is-research-on' : ''
            }`}
            onClick={() => void engine.toggleOnlineResearch()}
            aria-pressed={engine.onlineResearchEnabled}
            title={
              engine.onlineResearchEnabled
                ? engine.tavilyConfigured
                  ? 'Online Research (Tavily) ON for factual questions — click to return to strict Offline default'
                  : 'Online Research toggled ON (set TAVILY_API_KEY in local .env to query Tavily) — click to return to strict Offline default'
                : 'Offline by default (0 bytes cloud). Click to opt into Online Research (Tavily) for factual questions'
            }
          >
            {engine.onlineResearchEnabled ? <Globe size={13} /> : <Plane size={13} />}
            <span>
              {engine.onlineResearchEnabled
                ? 'ONLINE RESEARCH · TAVILY'
                : 'OFFLINE · 0 BYTES'}
            </span>
          </button>

          <span className="hud-divider" aria-hidden="true" />

          {/* Base vs Bib Live Compare Mode Toggle (⌥⌘C) */}
          <div className="mode-switch" role="group" aria-label="Bib vs Base compare mode">
            <button
              type="button"
              className={`mode-switch__btn ${
                !engine.compareEnabled ? 'is-active is-distil' : ''
              }`}
              onClick={() => {
                engine.setCompareMode('distil');
                if (engine.compareEnabled) void engine.toggleCompareEnabled(false);
              }}
              aria-pressed={!engine.compareEnabled}
              title="Standard Bib single-model mode"
            >
              <Sparkles size={12} />
              <span>Bib</span>
            </button>
            <button
              type="button"
              className={`mode-switch__btn ${
                engine.compareEnabled ? 'is-active is-compare' : ''
              }`}
              onClick={() => void engine.toggleCompareEnabled(!engine.compareEnabled)}
              aria-pressed={engine.compareEnabled}
              title="Run Base Qwen3.5-2B vs Trained Bib side-by-side on every command (⌥⌘C)"
            >
              <GitCompareArrows size={12} />
              <span>Base vs Bib</span>
              {engine.compareScoreboard.rounds > 0 && (
                <span className="mode-switch__score tabular-nums">
                  {engine.compareScoreboard.base_correct}:{engine.compareScoreboard.bib_correct}
                </span>
              )}
            </button>
          </div>

          <span className="hud-divider" aria-hidden="true" />

          {/* ClickHouse Live chDB Stats Drawer/Pill */}
          <div className="stats-anchor">
            <button
              type="button"
              data-stats-trigger="true"
              className={`stats-pill-btn latency-pill--${latencyTone} tabular-nums ${
                statsOpen ? 'is-active' : ''
              }`}
              onClick={() => {
                setStatsOpen((open) => !open);
                setOutfitOpen(false);
              }}
              aria-expanded={statsOpen}
              title={`ClickHouse chDB memory & telemetry: ${engine.stats.savedSummary} · ${engine.stats.p50Ms} ms p50 vs 3,000 ms cloud`}
            >
              <span className="latency-dot" />
              <Database size={11.5} />
              <span>
                {engine.stats.actionsToday > 0 && engine.stats.secondsSavedToday >= 60
                  ? `${engine.stats.minutesSavedToday}m saved`
                  : `${displayMs} ms`}
              </span>
              <span className="stats-pill-btn__speedup">
                {engine.stats.speedupX > 0 ? `${engine.stats.speedupX.toFixed(1)}×` : 'chDB'}
              </span>
            </button>

            <ClickHouseStatsPopover
              open={statsOpen}
              stats={engine.stats}
              onClose={() => setStatsOpen(false)}
              onAskMemory={() => void engine.sendCommand('How much time did Bib save me today?')}
            />
          </div>

          <span className="hud-divider" aria-hidden="true" />

          {/* Compact Voice Status Pill (Offline Voice / Online Voice / Muted) */}
          <div
            className={`voice-pill-group ${
              !engine.voiceMuted && engine.voiceSpeaking ? 'is-speaking' : ''
            }`}
            role="group"
            aria-label="Bib voice controls"
          >
            <button
              type="button"
              className={`voice-toggle-btn ${
                engine.voiceMuted
                  ? 'is-muted'
                  : engine.voiceSpeaking
                    ? 'is-on is-speaking'
                    : 'is-on'
              }`}
              onClick={() => void engine.toggleVoiceMute()}
              aria-pressed={!engine.voiceMuted}
              aria-label={
                engine.voiceMuted ? 'Unmute Bib voice output' : 'Mute Bib voice output'
              }
              title={
                engine.voiceMuted
                  ? 'Muted — click to unmute'
                  : engine.voiceSpeaking
                    ? 'Bib is speaking — click to mute'
                    : `${voiceStatusLabel} — click to mute`
              }
            >
              {engine.voiceMuted ? <VolumeX size={13.5} /> : <Volume2 size={13.5} />}
              <span>{voiceStatusLabel}</span>
            </button>
            {engine.voiceOnlineConfigured && (
              <button
                type="button"
                className={`voice-mode-btn ${isOnlineVoice ? 'is-online' : 'is-offline'}`}
                onClick={() => void engine.toggleVoiceMode()}
                title="Switch between Offline Voice and Online Voice"
              >
                {isOnlineVoice ? <Radio size={12} /> : <WifiOff size={12} />}
                <span>{isOnlineVoice ? 'Switch Offline' : 'Switch Online'}</span>
              </button>
            )}
          </div>

          <span className="hud-divider" aria-hidden="true" />

          {/* Bib Spicy / Jury-Safe Clean 1-Click Toggle Pill */}
          <button
            type="button"
            className={`spicy-toggle-btn ${engine.spicyMode ? 'is-spicy' : 'is-clean'}`}
            onClick={() => void engine.toggleSpicyMode()}
            aria-pressed={engine.spicyMode}
            title={
              engine.spicyMode
                ? 'Bib Spicy mode ON — 1-click switch to Jury-Safe Clean mode (POST /api/persona/spicy)'
                : 'Bib Jury-Safe Clean mode active — click to re-enable Spicy mode (POST /api/persona/spicy)'
            }
          >
            {engine.spicyMode ? <Flame size={13} /> : <Shield size={13} />}
            <span>{engine.spicyMode ? 'Spicy' : 'Clean'}</span>
          </button>

          <span className="hud-divider" aria-hidden="true" />

          {/* Dry-Run / Execute Toggle */}
          <button
            type="button"
            className={`exec-toggle ${engine.dryRun ? 'is-dry' : 'is-execute'}`}
            onClick={() => engine.setDryRun(!engine.dryRun)}
            title="Switch between safe Dry-Run planning and live CGEvent execution"
          >
            {engine.dryRun ? <ShieldCheck size={13} /> : <Zap size={13} />}
            <span>{engine.dryRun ? 'Dry-Run' : 'Execute'}</span>
          </button>
        </div>
      </header>

      {/* Main Centered Buddy Sanctuary */}
      <main className="stage-main">
        <div className="buddy-cluster">
          {/* Apple-Intelligence-style glass answer panel */}
          <GlassAnswerPanel
            prompt={engine.lastPrompt}
            answer={engine.speech}
            busy={engine.busy}
            listening={engine.voiceListening}
            liveTranscript={engine.voiceTranscript}
            speaking={engine.voiceSpeaking}
            voiceMuted={engine.voiceMuted}
            modelLabel={compactModelLabel}
            latencyMs={engine.latencyMs}
            pendingApproval={engine.pendingApproval}
            pendingConfirmation={engine.pendingConfirmation}
            approving={engine.submitting}
            reducedMotion={reducedMotion}
            avatar={
              <PlovGhostBuddy
                outfit={outfit}
                posture={ghostPosture}
                size={34}
                reducedMotion={reducedMotion}
                ariaLabel={`Bib, ${ghostPosture}`}
              />
            }
            onApprove={() => void engine.approvePendingAction()}
            onDecline={() => void engine.cancelPendingAction()}
            onToggleMute={() => void engine.toggleVoiceMute()}
            onFocusInput={() => inputRef.current?.focus()}
            action={engine.action}
            sourceMode={engine.sourceMode}
            searchSources={engine.searchSources}
            cloudBytes={engine.lastCloudBytes}
          />

          {/* Active Buddy Card wrapped in BorderBeam */}
          <div className="buddy-card-anchor">
            <BorderBeam
              size={spec.cardSize}
              colorVariant={spec.colorVariant}
              theme="dark"
              duration={spec.duration}
              strength={spec.strength}
              active={beamActive}
              borderRadius={30}
              css={spec.css}
              className="buddy-card-beam"
            >
              <section className="buddy-card" aria-label="Bib desktop buddy">
                <div className="buddy-card__top">
                  <div className="buddy-identity">
                    <span className="buddy-identity__name">Bib</span>
                    <span className="buddy-identity__model" title={engine.modelName}>
                      <Cpu size={11} />
                      <span className="buddy-identity__model-text">{compactModelLabel}</span>
                      <span
                        className={`tier-badge ${engine.activeTier === '8B' ? 'is-deep' : 'is-fast'}`}
                        title={
                          engine.activeTier === '8B'
                            ? 'Deep 8B local tier active (lazy-loaded)'
                            : 'Fast 2B local tier active (always warm)'
                        }
                      >
                        {engine.activeTier}
                      </span>
                    </span>
                  </div>

                  <div className="buddy-card__controls">
                    <button
                      type="button"
                      className={`glass-action-btn glass-action-btn--pill voice-talk-btn ${
                        engine.voiceListening ? 'is-listening' : ''
                      }`}
                      onClick={() => void engine.toggleVoiceTalk()}
                      aria-pressed={engine.voiceListening}
                      title={
                        engine.voiceListening
                          ? 'Stop listening and send to Bib'
                          : 'Talk to Bib (Click Mic or Hold ⌥Space)'
                      }
                      aria-label={engine.voiceListening ? 'Stop listening' : 'Talk to Bib'}
                    >
                      {engine.voiceListening ? <Square size={12.5} /> : <Mic size={13.5} />}
                      <span>{engine.voiceListening ? 'Listening' : 'Talk'}</span>
                    </button>
                    <button
                      type="button"
                      className={`glass-action-btn glass-action-btn--pill voice-card-toggle ${
                        engine.voiceMuted
                          ? 'is-muted'
                          : engine.voiceSpeaking
                            ? 'is-on is-speaking'
                            : 'is-on'
                      }`}
                      onClick={() => void engine.toggleVoiceMute()}
                      aria-pressed={!engine.voiceMuted}
                      title={
                        engine.voiceMuted
                          ? 'Muted — click to unmute'
                          : `${voiceStatusLabel} — click to mute`
                      }
                      aria-label={engine.voiceMuted ? 'Unmute Bib voice' : 'Mute Bib voice'}
                    >
                      {engine.voiceMuted ? <VolumeX size={13} /> : <Volume2 size={13} />}
                      <span>
                        {engine.voiceMuted ? 'Muted' : engine.voiceSpeaking ? 'Speaking' : 'ON'}
                      </span>
                    </button>
                    <button
                      type="button"
                      className="glass-action-btn glass-action-btn--icon"
                      onClick={engine.toggleSleep}
                      title={engine.sleeping ? 'Wake Bib' : 'Nap mode'}
                      aria-label={engine.sleeping ? 'Wake Bib' : 'Put Bib to sleep'}
                    >
                      {engine.sleeping ? <Sun size={14} /> : <Moon size={14} />}
                    </button>
                    <button
                      type="button"
                      data-outfit-trigger="true"
                      className={`glass-action-btn glass-action-btn--pill glass-action-btn--summon ${
                        outfitOpen && studioTab === 'f13' ? 'is-active' : ''
                      }`}
                      onClick={() => openStudioTab('f13')}
                      title="Summon custom 3D buddy from F13 SVG vector"
                    >
                      <Wand2 size={13} />
                      <span>Summon</span>
                    </button>
                    <button
                      type="button"
                      data-outfit-trigger="true"
                      className={`glass-action-btn glass-action-btn--pill ${
                        outfitOpen && studioTab === 'wardrobe' ? 'is-active' : ''
                      }`}
                      onClick={() => openStudioTab('wardrobe')}
                      title={`Skin: ${activeBuddyLabel}`}
                    >
                      <Shirt size={13} />
                      <span className="glass-action-btn__label">{activeBuddyLabel}</span>
                    </button>
                  </div>
                </div>

                {/* Unclipped overflow-visible stage for Bib Ghost Buddy */}
                <div className="buddy-avatar-stage">
                  <div className="buddy-avatar-pedestal" aria-hidden="true" />
                  <PlovGhostBuddy
                    outfit={outfit}
                    posture={ghostPosture}
                    size={148}
                    reducedMotion={reducedMotion}
                    targetRect={engine.targetRect}
                    whirl={engine.busy ? 1.2 : 0}
                    ariaLabel={`Bib (${activeBuddyLabel}), ${ghostPosture}`}
                  />
                </div>

                <div className="buddy-card__footer">
                  <span className="state-caption">
                    <span
                      className="status-dot"
                      style={{ backgroundColor: spec.accentHex }}
                    />
                    <span>{spec.label}</span>
                  </span>
                  <span className="buddy-card__footer-right">
                    {activeCustomPath && (
                      <span
                        className="f13-card-cached-pill"
                        title="Custom F13 SVG silhouette cached in localStorage for Airplane Mode"
                      >
                        <Check size={10.5} />
                        <span>Cached for Offline</span>
                      </span>
                    )}
                    <span className="engine-link-caption">
                      {engine.connected ? 'Local engine live · :8765' : 'Interactive local preview'}
                    </span>
                  </span>
                </div>
              </section>
            </BorderBeam>

            {/* Live Wardrobe + F13 Vector Summon Popover */}
            <OutfitPopover
              open={outfitOpen}
              outfit={outfit}
              activeTab={studioTab}
              onTabChange={setStudioTab}
              onChange={onOutfitChange}
              onClose={() => setOutfitOpen(false)}
            />
          </div>

          {/* Side-by-Side Base vs Bib Live Comparison & Running Scoreboard */}
          <CompareScoreboard
            enabled={engine.compareEnabled}
            trainedAvailable={engine.trainedAvailable}
            trainedFallbackToBase={engine.trainedFallbackToBase}
            comparison={engine.lastComparison}
            scoreboard={engine.compareScoreboard}
            submitting={engine.submitting}
            onRunPreview={() => void engine.runComparePreview()}
            onReset={() => void engine.resetCompareScoreboard()}
            onOverrideVerdict={(side, next) => void engine.overrideCompareVerdict(side, next)}
          />
        </div>
      </main>

      {/* Bottom Apple-Style Floating Command Bar + Quick Creative Demo Pills */}
      <footer className="command-dock">
        <form className="command-bar" onSubmit={handleSubmit}>
          <button
            type="button"
            className={`voice-talk-bar-btn ${engine.voiceListening ? 'is-listening' : ''}`}
            onClick={() => void engine.toggleVoiceTalk()}
            aria-pressed={engine.voiceListening}
            aria-label={engine.voiceListening ? 'Stop listening and send' : 'Talk to Bib'}
            title={
              engine.voiceListening
                ? 'Stop listening and send to Bib'
                : 'Talk to Bib (or hold ⌥Space)'
            }
          >
            {engine.voiceListening ? <Square size={14} /> : <Mic size={15} />}
          </button>
          <input
            ref={inputRef}
            type="text"
            className="command-bar__input"
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            placeholder={
              engine.voiceListening
                ? 'Listening — click Stop to send to Bib...'
                : 'Ask Bib anything...'
            }
            aria-label="Command for Bib"
          />
          <kbd className="command-bar__kbd" aria-hidden="true">
            ⌘K
          </kbd>
          <button
            type="submit"
            className="send-btn"
            disabled={!draft.trim() || engine.submitting}
            aria-label="Run local command"
          >
            <ArrowUp size={16} />
          </button>
        </form>

        <div className="demo-pills" role="list" aria-label="Quick creative demos">
          {DEMO_PROMPTS.map((demo) => (
            <button
              key={demo.id}
              type="button"
              role="listitem"
              className={`demo-pill ${
                demo.category === 'safety' ? 'demo-pill--safety' : ''
              }`}
              disabled={engine.submitting}
              onClick={() => void engine.sendCommand(demo.prompt)}
            >
              {demo.label}
            </button>
          ))}
        </div>
      </footer>

      {/* Vonage Verify v2 Confirmation Modal on Crimson Safety Freeze */}
      <Vonage2FAModal
        pending={engine.pendingConfirmation}
        onStart2FA={engine.startVonage2FA}
        onVerify2FA={engine.verifyVonage2FA}
        onCancel={engine.cancelPending}
      />
    </div>
  );
}
