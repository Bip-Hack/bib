import { useState } from 'react';
import { Check, Copy, Globe } from 'lucide-react';
import { formatModelName } from '../bip/mood';
import { THEME_ORDER, THEMES, type EyeTheme } from '../bip/themes';
import type { PlovEngineSnapshot } from '../usePlovEngine';
import { Segmented, Switch } from './controls';

// The right-hand rail: engine status, settings as quiet rows with hairlines (same rows as the
// notch's settings), and what running locally actually bought you.

interface RailProps {
  engine: PlovEngineSnapshot;
  theme: EyeTheme;
  onTheme: (next: EyeTheme) => void;
  onAskMemory: () => void;
}

function formatBytes(bytes: number): string {
  if (bytes <= 0) return '0 bytes';
  if (bytes < 1024) return `${bytes.toLocaleString('en-US')} bytes`;
  return `${(bytes / 1024).toFixed(1)} KB`;
}

const START_COMMAND = './start-sample.sh';

function EngineRow({ connected }: { connected: boolean }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(START_COMMAND);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1600);
    } catch {
      setCopied(false);
    }
  };

  if (connected) {
    return (
      <div className="row">
        <div className="row__text">
          <span className="row__name">Engine</span>
          <span className="row__desc">Running on this Mac</span>
        </div>
        <span className="engine-chip" data-live="true">
          <span className="dot" aria-hidden="true" />
          <span className="mono tabular">:8765</span>
        </span>
      </div>
    );
  }

  return (
    <div className="row row--stack">
      <div className="row__line">
        <div className="row__text">
          <span className="row__name">Engine</span>
          <span className="row__desc">Not running. BIP answers from a preview.</span>
        </div>
        <span className="engine-chip" data-live="false">
          <span className="dot" aria-hidden="true" />
          Offline
        </span>
      </div>
      <button type="button" className="cmd" onClick={() => void copy()} title="Copy the start command">
        <span className="mono">{START_COMMAND}</span>
        <span className="cmd__icon" aria-hidden="true">
          {copied ? <Check size={14} /> : <Copy size={14} />}
        </span>
        <span className="sr-only" aria-live="polite">
          {copied ? 'Copied' : ''}
        </span>
      </button>
    </div>
  );
}

export function Rail({ engine, theme, onTheme, onAskMemory }: RailProps) {
  const online = engine.voiceMode === 'online' && engine.voiceOnlineConfigured;
  const stats = engine.stats;
  const localPct = Math.min(100, Math.max(2.5, (stats.p50Ms / Math.max(1, stats.cloudMs)) * 100));

  return (
    <>
      <section className="rail__section" aria-labelledby="rail-settings">
        <h2 id="rail-settings" className="rail__title">
          Settings
        </h2>
        <EngineRow connected={engine.connected} />

        <div className="row">
          <div className="row__text">
            <span className="row__name">Voice replies</span>
            <span className="row__desc">
              {engine.voiceMuted ? 'Off. BIP answers in text.' : online ? 'Gradium, online' : 'Phonon, on this Mac'}
            </span>
          </div>
          <Switch
            checked={!engine.voiceMuted}
            onChange={() => void engine.toggleVoiceMute()}
            label="Voice replies"
          />
        </div>

        {engine.voiceOnlineConfigured && (
          <div className="row">
            <div className="row__text">
              <span className="row__name">Voice engine</span>
              <span className="row__desc">Online sounds better, offline never leaves the Mac</span>
            </div>
            <Segmented
              label="Voice engine"
              value={online ? 'online' : 'offline'}
              options={[
                { value: 'offline', label: 'This Mac' },
                { value: 'online', label: 'Online' },
              ]}
              onChange={(next) => {
                if ((next === 'online') !== online) void engine.toggleVoiceMode();
              }}
            />
          </div>
        )}

        <div className="row">
          <div className="row__text">
            <span className="row__name">Personality</span>
            <span className="row__desc">{engine.spicyMode ? 'Playful, a little rude' : 'Polite. Safe for a jury.'}</span>
          </div>
          <Segmented
            label="Personality"
            value={engine.spicyMode ? 'spicy' : 'clean'}
            options={[
              { value: 'spicy', label: 'Spicy' },
              { value: 'clean', label: 'Clean' },
            ]}
            onChange={(next) => {
              if ((next === 'spicy') !== engine.spicyMode) void engine.toggleSpicyMode();
            }}
          />
        </div>

        <div className="row">
          <div className="row__text">
            <span className="row__name">Online research</span>
            <span className="row__desc">
              {!engine.onlineResearchEnabled
                ? 'Off. Nothing leaves this Mac.'
                : engine.tavilyConfigured
                  ? 'Tavily, for factual questions only'
                  : 'On, but no TAVILY_API_KEY in .env yet'}
            </span>
          </div>
          <Switch
            checked={engine.onlineResearchEnabled}
            onChange={() => void engine.toggleOnlineResearch()}
            label="Online research"
          />
        </div>

        <div className="row">
          <div className="row__text">
            <span className="row__name">
              Compare <span className="keyhint">⌥⌘C</span>
            </span>
            <span className="row__desc">Runs Base next to BIP on every command</span>
          </div>
          <Switch
            checked={engine.compareEnabled}
            onChange={(next) => {
              if (!next) engine.setCompareMode('distil');
              void engine.toggleCompareEnabled(next);
            }}
            label="Compare Base vs BIP"
          />
        </div>

        <div className="row">
          <div className="row__text">
            <span className="row__name">Actions</span>
            <span className="row__desc">
              {engine.dryRun ? 'Plans and points. Presses nothing.' : 'Presses after you approve'}
            </span>
          </div>
          <Segmented
            label="Actions"
            value={engine.dryRun ? 'dry' : 'exec'}
            options={[
              { value: 'dry', label: 'Dry run' },
              { value: 'exec', label: 'Execute' },
            ]}
            onChange={(next) => engine.setDryRun(next === 'dry')}
          />
        </div>

        <div className="row">
          <div className="row__text">
            <span className="row__name">Model</span>
            <span className="row__desc">{formatModelName(engine.modelName)}, steps up to Distil 4B when it needs to</span>
          </div>
          <span className="row__value mono tabular" title={engine.modelName}>
            {engine.activeTier}
          </span>
        </div>

        <div className="row">
          <div className="row__text">
            <span className="row__name">Eye color</span>
            <span className="row__desc">{THEMES[theme].label}</span>
          </div>
          <div className="swatches" role="radiogroup" aria-label="Eye color">
            {THEME_ORDER.map((id) => (
              <button
                key={id}
                type="button"
                role="radio"
                aria-checked={id === theme}
                aria-label={THEMES[id].label}
                title={THEMES[id].label}
                className="swatch"
                style={{ ['--swatch' as string]: THEMES[id].eye }}
                onClick={() => onTheme(id)}
              />
            ))}
          </div>
        </div>

        <div className="row">
          <div className="row__text">
            <span className="row__name">Nap</span>
            <span className="row__desc">{engine.sleeping ? 'Asleep. Ask anything to wake it.' : 'Rests until you ask'}</span>
          </div>
          <Switch checked={engine.sleeping} onChange={() => engine.toggleSleep()} label="Nap" />
        </div>
      </section>

      <section className="rail__section" aria-labelledby="rail-local">
        <h2 id="rail-local" className="rail__title">
          On this Mac
        </h2>
        <div className="saved">
          <p className="saved__headline">{stats.savedSummary.replace(/\bBib\b/g, 'BIP')}</p>
          <p className="saved__sub">
            <span className="mono tabular">{stats.actionsToday}</span> actions today
            <span className="saved__dot" aria-hidden="true" />
            <span className="mono tabular">{stats.offlineActions}</span> offline,{' '}
            <span className="mono tabular">{stats.onlineActions}</span> online
          </p>
          <button type="button" className="btn btn--quiet btn--sm" onClick={onAskMemory} disabled={engine.submitting}>
            Ask BIP about today
          </button>
        </div>
        <div className="bars">
          <div className="bars__row">
            <span className="bars__label">BIP, median</span>
            <span className="bars__value mono tabular">{stats.p50Ms} ms</span>
            <span className="bars__track">
              <span className="bars__fill bars__fill--local" style={{ width: `${localPct}%` }} />
            </span>
          </div>
          <div className="bars__row">
            <span className="bars__label">Cloud agent</span>
            <span className="bars__value mono tabular">{stats.cloudMs.toLocaleString('en-US')} ms</span>
            <span className="bars__track">
              <span className="bars__fill" style={{ width: '100%' }} />
            </span>
          </div>
        </div>
        <dl className="facts">
          <div className="facts__row">
            <dt>Faster than the cloud</dt>
            <dd className="mono tabular">{stats.speedupX.toFixed(1)}×</dd>
          </div>
          <div className="facts__row">
            <dt>Sent to the cloud</dt>
            <dd className="mono tabular">{formatBytes(stats.cloudBytes)}</dd>
          </div>
          <div className="facts__row">
            <dt>Risky actions held</dt>
            <dd className="mono tabular">{stats.blockedHighRisk}</dd>
          </div>
          <div className="facts__row">
            <dt>Runs logged</dt>
            <dd className="mono tabular">{stats.totalQueries}</dd>
          </div>
        </dl>

        <h3 className="rail__sub">Apps you ask about</h3>
        {stats.topApps.length > 0 ? (
          <ul className="apps">
            {stats.topApps.slice(0, 4).map((app) => (
              <li key={app.appName} className="apps__row">
                <span className="apps__name">{app.appName}</span>
                <span className="apps__count mono tabular">
                  {app.actions}× {app.topAction}
                </span>
                <span className="bars__track">
                  <span
                    className="bars__fill bars__fill--soft"
                    style={{ width: `${Math.max(6, Math.min(100, app.sharePct))}%` }}
                  />
                </span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="rail__empty">Ask BIP something in any app and it shows up here.</p>
        )}

        <h3 className="rail__sub">Recent</h3>
        {stats.recentActions.length > 0 ? (
          <ul className="recent">
            {stats.recentActions.slice(0, 5).map((item, index) => (
              <li key={`${item.ts}-${index}`} className="recent__row">
                <span className="recent__top">
                  <span className="recent__app">{item.appName}</span>
                  <span className="recent__ms mono tabular">
                    {item.online && <Globe size={11} aria-label="online" />} {Math.round(item.totalMs)} ms
                  </span>
                </span>
                <span className="recent__prompt" title={item.prompt}>
                  {item.prompt || item.action}
                </span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="rail__empty">Nothing yet. Every action BIP takes is logged here, on this Mac only.</p>
        )}

        <p className="rail__note">
          {stats.liveFromEngine
            ? `Live from ${stats.engine || 'chDB'} on this Mac.`
            : 'Estimated in this window. Start the engine for the live log.'}
        </p>
      </section>
    </>
  );
}
