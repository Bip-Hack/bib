import { useEffect, useRef, useState, type FormEvent } from 'react';
import { BotAvatar } from 'bot-avatars';
import { BorderBeam } from 'border-beam';
import {
  ArrowUp,
  Cpu,
  Moon,
  Plane,
  ShieldCheck,
  Shirt,
  Sparkles,
  Sun,
  Zap,
} from 'lucide-react';
import { BEAM_SPECS } from '../beamConfig';
import { DEMO_PROMPTS, OUTFIT_PRESETS } from '../outfits';
import type { BuddyOutfit } from '../types';
import type { PlovEngineSnapshot } from '../usePlovEngine';
import { OutfitPopover } from './OutfitPopover';
import { SpeechBubble } from './SpeechBubble';

interface StageViewProps {
  engine: PlovEngineSnapshot;
  outfit: BuddyOutfit;
  reducedMotion: boolean;
  onOutfitChange: (next: BuddyOutfit) => void;
}

export function StageView({
  engine,
  outfit,
  reducedMotion,
  onOutfitChange,
}: StageViewProps) {
  const [draft, setDraft] = useState('');
  const [outfitOpen, setOutfitOpen] = useState(false);
  const inputRef = useRef<HTMLInputElement | null>(null);

  const spec = BEAM_SPECS[engine.beamMode];
  const beamActive = spec.active && !reducedMotion;

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        inputRef.current?.focus();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, []);

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    if (!draft.trim()) return;
    const prompt = draft.trim();
    setDraft('');
    void engine.sendCommand(prompt);
  };

  const latencyTone =
    engine.latencyMs === null
      ? 'neutral'
      : engine.latencyMs < 300
        ? 'fast'
        : engine.latencyMs < 600
          ? 'mid'
          : 'slow';

  const activePresetName =
    OUTFIT_PRESETS.find((preset) => preset.id === outfit.presetId)?.name ?? 'Custom';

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
          <div
            className="offline-badge"
            title={
              engine.connected
                ? 'Connected to local engine at 127.0.0.1:8765'
                : 'Standalone preview simulation — zero external network traffic'
            }
          >
            <Plane size={13} />
            <span>OFFLINE · 0 BYTES</span>
          </div>

          <span className="hud-divider" aria-hidden="true" />

          {/* Distil vs Base Live Compare Segmented Control */}
          <div className="mode-switch" role="group" aria-label="Model compare mode">
            <button
              type="button"
              className={`mode-switch__btn ${
                engine.compareMode === 'distil' ? 'is-active is-distil' : ''
              }`}
              onClick={() => engine.setCompareMode('distil')}
            >
              <Sparkles size={12} />
              <span>Distil</span>
            </button>
            <button
              type="button"
              className={`mode-switch__btn ${
                engine.compareMode === 'base' ? 'is-active is-base' : ''
              }`}
              onClick={() => engine.setCompareMode('base')}
            >
              <span>Base 0.8B</span>
            </button>
          </div>

          <span className="hud-divider" aria-hidden="true" />

          {/* Tabular-nums Latency Pill */}
          <div className={`latency-pill latency-pill--${latencyTone} tabular-nums`}>
            <span className="latency-dot" />
            <span>{engine.latencyMs !== null ? `${engine.latencyMs} ms` : '— ms'}</span>
          </div>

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
          {/* Live Action Speech Bubble */}
          <SpeechBubble
            speech={engine.speech}
            action={engine.action}
            beamMode={engine.beamMode}
            targetRect={engine.targetRect}
            pendingConfirmation={engine.pendingConfirmation}
            onConfirm={() => void engine.confirmPending()}
            onCancel={engine.cancelPending}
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
              <section className="buddy-card" aria-label="Plov desktop buddy">
                <div className="buddy-card__top">
                  <div className="buddy-identity">
                    <span className="buddy-identity__name">Plov</span>
                    <span className="buddy-identity__model">
                      <Cpu size={11} />
                      <span>{engine.modelName}</span>
                    </span>
                  </div>

                  <div className="buddy-card__controls">
                    <button
                      type="button"
                      className="glass-action-btn"
                      onClick={engine.toggleSleep}
                      title={engine.sleeping ? 'Wake Plov' : 'Nap mode'}
                      aria-label={engine.sleeping ? 'Wake Plov' : 'Put Plov to sleep'}
                    >
                      {engine.sleeping ? <Sun size={14} /> : <Moon size={14} />}
                    </button>
                    <button
                      type="button"
                      data-outfit-trigger="true"
                      className={`glass-action-btn glass-action-btn--pill ${
                        outfitOpen ? 'is-active' : ''
                      }`}
                      onClick={() => setOutfitOpen((open) => !open)}
                    >
                      <Shirt size={14} />
                      <span>{activePresetName}</span>
                    </button>
                  </div>
                </div>

                {/* Unclipped overflow-visible stage for BotAvatar hops & spins */}
                <div className="buddy-avatar-stage">
                  <div className="buddy-avatar-pedestal" aria-hidden="true" />
                  <BotAvatar
                    type={outfit.type}
                    shading={outfit.shading}
                    face={outfit.face}
                    hat={outfit.hat}
                    glasses={outfit.glasses}
                    headphones={outfit.headphones}
                    bowTie={outfit.bowTie}
                    color={outfit.color}
                    accessoryColor={outfit.accessoryColor}
                    state={engine.avatarState}
                    whirl={engine.busy ? 1.2 : 0}
                    interactive
                    theme="dark"
                    size={144}
                    aria-label={`Plov buddy (${activePresetName}), ${engine.avatarState}`}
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
                  <span className="engine-link-caption">
                    {engine.connected ? 'Local engine live · :8765' : 'Interactive local preview'}
                  </span>
                </div>
              </section>
            </BorderBeam>

            {/* Live Outfit Customizer Popover */}
            <OutfitPopover
              open={outfitOpen}
              outfit={outfit}
              onChange={onOutfitChange}
              onClose={() => setOutfitOpen(false)}
            />
          </div>
        </div>
      </main>

      {/* Bottom Apple-Style Floating Command Bar + Quick Creative Demo Pills */}
      <footer className="command-dock">
        <form className="command-bar" onSubmit={handleSubmit}>
          <input
            ref={inputRef}
            type="text"
            className="command-bar__input"
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            placeholder="Tell Plov what to guide or do on your Mac..."
            aria-label="Command for Plov"
          />
          <kbd className="command-bar__kbd" aria-hidden="true">
            ⌘K
          </kbd>
          <button
            type="submit"
            className="send-btn"
            disabled={!draft.trim() || engine.busy}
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
              disabled={engine.busy}
              onClick={() => void engine.sendCommand(demo.prompt)}
            >
              {demo.label}
            </button>
          ))}
        </div>
      </footer>
    </div>
  );
}
