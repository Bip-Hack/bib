import { useState, type FormEvent } from 'react';
import { BotAvatar } from 'bot-avatars';
import { BorderBeam } from 'border-beam';
import { ArrowUp, Plane, Shirt, Terminal } from 'lucide-react';
import { BEAM_SPECS } from '../beamConfig';
import type { BuddyOutfit } from '../types';
import type { PlovEngineSnapshot } from '../usePlovEngine';
import { OutfitPopover } from './OutfitPopover';
import { SpeechBubble } from './SpeechBubble';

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
  const [draft, setDraft] = useState('');

  const spec = BEAM_SPECS[engine.beamMode];
  const beamActive = spec.active && !reducedMotion;

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    if (!draft.trim()) return;
    const text = draft.trim();
    setDraft('');
    void engine.sendCommand(text);
  };

  const latencyTone =
    engine.latencyMs === null
      ? 'neutral'
      : engine.latencyMs < 300
        ? 'fast'
        : engine.latencyMs < 600
          ? 'mid'
          : 'slow';

  return (
    <div className="overlay-root">
      <div className="overlay-stack">
        {/* Compact speech bubble floating above the buddy */}
        <SpeechBubble
          speech={engine.speech}
          action={engine.action}
          beamMode={engine.beamMode}
          targetRect={engine.targetRect}
          pendingConfirmation={engine.pendingConfirmation}
          compact
          onConfirm={() => void engine.confirmPending()}
          onCancel={engine.cancelPending}
        />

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
                  size={84}
                  aria-label={`Plov buddy, ${engine.avatarState}`}
                />
              </div>

              <div className="overlay-pod__right">
                <div className="overlay-status-row">
                  <span className="micro-offline">
                    <Plane size={10} />
                    <span>OFFLINE · 0 BYTES</span>
                  </span>
                  {engine.latencyMs !== null && (
                    <span className={`micro-latency micro-latency--${latencyTone} tabular-nums`}>
                      {engine.latencyMs} ms
                    </span>
                  )}
                </div>

                <div className="overlay-actions">
                  <button
                    type="button"
                    className={`overlay-chip ${promptOpen ? 'is-active' : ''}`}
                    onClick={() => {
                      setPromptOpen((v) => !v);
                      setOutfitOpen(false);
                    }}
                    title="Quick command"
                  >
                    <Terminal size={12} />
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
                    title="Customize outfit"
                  >
                    <Shirt size={12} />
                    <span>Outfit</span>
                  </button>
                  <button
                    type="button"
                    className={`overlay-chip ${engine.dryRun ? '' : 'is-live'}`}
                    onClick={() => engine.setDryRun(!engine.dryRun)}
                    title="Toggle Dry-Run / Execute"
                  >
                    <span>{engine.dryRun ? 'Dry-Run' : 'Execute'}</span>
                  </button>
                </div>
              </div>
            </div>
          </BorderBeam>

          {promptOpen && (
            <form className="overlay-input-bar" onSubmit={handleSubmit}>
              <input
                type="text"
                value={draft}
                onChange={(event) => setDraft(event.target.value)}
                placeholder="Ask Plov locally..."
                autoFocus
              />
              <button
                type="submit"
                className="send-btn send-btn--sm"
                disabled={!draft.trim() || engine.busy}
                aria-label="Send local command"
              >
                <ArrowUp size={14} />
              </button>
            </form>
          )}

          <OutfitPopover
            open={outfitOpen}
            outfit={outfit}
            compact
            onChange={onOutfitChange}
            onClose={() => setOutfitOpen(false)}
          />
        </div>
      </div>
    </div>
  );
}
