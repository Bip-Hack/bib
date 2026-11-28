import {
  Check,
  GitCompareArrows,
  Play,
  RotateCcw,
  Sparkles,
  X,
} from 'lucide-react';
import type { CompareResult, CompareScoreboard as CompareScoreboardData } from '../types';

interface CompareScoreboardProps {
  enabled: boolean;
  trainedAvailable: boolean;
  trainedFallbackToBase: boolean;
  comparison: CompareResult | null;
  scoreboard: CompareScoreboardData;
  submitting: boolean;
  compact?: boolean;
  onRunPreview: () => void;
  onReset: () => void;
  onOverrideVerdict: (side: 'base' | 'bib', nextCorrect: boolean) => void;
}

function formatMs(ms: number | undefined | null): string {
  if (typeof ms !== 'number' || !Number.isFinite(ms) || ms <= 0) return '—';
  return `${Math.round(ms)} ms`;
}

export function CompareScoreboard({
  enabled,
  trainedAvailable,
  trainedFallbackToBase,
  comparison,
  scoreboard,
  submitting,
  compact = false,
  onRunPreview,
  onReset,
  onOverrideVerdict,
}: CompareScoreboardProps) {
  if (!enabled) return null;

  const hasRounds = scoreboard.rounds > 0;
  const fallbackActive = !trainedAvailable || trainedFallbackToBase;

  if (compact) {
    return (
      <div className="compare-compact-bar" role="region" aria-label="Base vs Bib scoreboard">
        <div className="compare-compact-bar__header">
          <span className="compare-compact-bar__title">
            <GitCompareArrows size={11} />
            <span>Base vs Bib</span>
          </span>
          <span
            className={`compare-source-badge ${fallbackActive ? 'is-fallback' : 'is-trained'}`}
            title={
              fallbackActive
                ? 'No trained GGUF found yet — falling back to Base Qwen3.5-2B'
                : 'Dedicated Distil-trained Bib GGUF active'
            }
          >
            {fallbackActive ? 'Fallback' : 'Trained'}
          </span>
        </div>

        {hasRounds || comparison ? (
          <div className="compare-compact-bar__scores tabular-nums">
            <span className="compare-compact-side is-base">
              <span className="compare-dot compare-dot--base" />
              <span>
                Base {scoreboard.base_correct}/{scoreboard.rounds}
              </span>
              {comparison && (
                <span className={comparison.base.correct ? 'is-hit' : 'is-miss'}>
                  {comparison.base.correct ? '✓' : '✗'} {formatMs(comparison.base.latency_ms)}
                </span>
              )}
            </span>
            <span className="compare-compact-sep">vs</span>
            <span className="compare-compact-side is-bib">
              <span className="compare-dot compare-dot--bib" />
              <span>
                Bib {scoreboard.bib_correct}/{scoreboard.rounds}
              </span>
              {comparison && (
                <span className={comparison.bib.correct ? 'is-hit' : 'is-miss'}>
                  {comparison.bib.correct ? '✓' : '✗'} {formatMs(comparison.bib.latency_ms)}
                </span>
              )}
            </span>
          </div>
        ) : (
          <div className="compare-compact-bar__empty">
            <span>Run any command to compare live · ⌥⌘C</span>
          </div>
        )}
      </div>
    );
  }

  const speedupRatio =
    comparison && comparison.bib.latency_ms > 0 && comparison.base.latency_ms > comparison.bib.latency_ms
      ? (comparison.base.latency_ms / comparison.bib.latency_ms).toFixed(1)
      : null;

  return (
    <section className="compare-panel" aria-label="Base vs Bib live comparison scoreboard">
      <div className="compare-panel__header">
        <div className="compare-panel__top-row">
          <div className="compare-panel__title-group">
            <span className="compare-panel__title">
              <GitCompareArrows size={13.5} />
              <span>Base vs Bib</span>
            </span>
            <span
              className={`compare-source-badge ${fallbackActive ? 'is-fallback' : 'is-trained'}`}
              title={
                fallbackActive
                  ? 'Set BIB_TRAINED_MODEL_PATH to point at a trained GGUF — using Base fallback until available'
                  : 'Trained Distil GGUF loaded on dedicated local llama-server'
              }
            >
              {fallbackActive ? 'Base Fallback' : 'Trained GGUF'}
            </span>
            <kbd className="compare-kbd" title="Toggle Base vs Bib Compare Mode">
              ⌥⌘C
            </kbd>
          </div>

          <div className="compare-panel__actions">
            <button
              type="button"
              className="compare-action-btn compare-action-btn--demo"
              disabled={submitting}
              onClick={onRunPreview}
              title="Show Base (wrong) vs Bib (right) side-by-side preview on screen"
            >
              <Play size={11} />
              <span>Stage Demo</span>
            </button>
            {hasRounds && (
              <button
                type="button"
                className="compare-action-btn"
                onClick={onReset}
                title="Reset Base vs Bib running scoreboard"
                aria-label="Reset scoreboard"
              >
                <RotateCcw size={11} />
              </button>
            )}
          </div>
        </div>

        <div className="compare-panel__scoreboard tabular-nums">
          <span className="compare-score-chip is-base" title="Base Qwen3.5-2B score & average latency">
            <span className="compare-dot compare-dot--base" />
            <span>
              Base {scoreboard.base_correct}/{scoreboard.rounds}
            </span>
            {scoreboard.base_avg_ms > 0 && (
              <span className="compare-score-chip__ms">{scoreboard.base_avg_ms}ms</span>
            )}
          </span>
          <span className="compare-score-chip is-bib" title="Bib trained score & average latency">
            <span className="compare-dot compare-dot--bib" />
            <span>
              Bib {scoreboard.bib_correct}/{scoreboard.rounds}
            </span>
            {scoreboard.bib_avg_ms > 0 && (
              <span className="compare-score-chip__ms">{scoreboard.bib_avg_ms}ms</span>
            )}
          </span>
          {scoreboard.bib_wins > 0 && (
            <span className="compare-wins-chip">Bib +{scoreboard.bib_wins}</span>
          )}
        </div>
      </div>

      {comparison ? (
        <div className="compare-cards">
          {/* Base Model Card — muted slate ghost aesthetic */}
          <article className="compare-card compare-card--base">
            <div className="compare-card__top">
              <div className="compare-card__identity">
                <span className="compare-marker-swatch compare-marker-swatch--base" aria-hidden="true" />
                <span className="compare-card__name">Base Qwen3.5-2B</span>
              </div>
              <button
                type="button"
                className={`compare-verdict-btn ${comparison.base.correct ? 'is-correct' : 'is-incorrect'}`}
                onClick={() => onOverrideVerdict('base', !comparison.base.correct)}
                title="Click to toggle Base verdict on stage"
              >
                {comparison.base.correct ? <Check size={11} /> : <X size={11} />}
                <span>{comparison.base.correct ? 'Correct' : 'Wrong'}</span>
              </button>
            </div>

            <div className="compare-card__target">
              <span className="compare-action-tag">{comparison.base.action.toUpperCase()}</span>
              <span className="compare-target-label">
                {comparison.base.target_label || comparison.base.text || 'No valid target'}
              </span>
            </div>

            <div className="compare-card__meta tabular-nums">
              <span className="compare-latency">{formatMs(comparison.base.latency_ms)}</span>
              {comparison.base.reason && (
                <span className="compare-reason" title={comparison.base.reason}>
                  {comparison.base.reason}
                </span>
              )}
            </div>
          </article>

          {/* Bib Trained Model Card — boreal aurora glow */}
          <article className="compare-card compare-card--bib">
            <div className="compare-card__top">
              <div className="compare-card__identity">
                <span className="compare-marker-swatch compare-marker-swatch--bib" aria-hidden="true" />
                <span className="compare-card__name">
                  <Sparkles size={11.5} />
                  <span>{comparison.bib.label || 'Bib (Distil)'}</span>
                </span>
              </div>
              <button
                type="button"
                className={`compare-verdict-btn ${comparison.bib.correct ? 'is-correct' : 'is-incorrect'}`}
                onClick={() => onOverrideVerdict('bib', !comparison.bib.correct)}
                title="Click to toggle Bib verdict on stage"
              >
                {comparison.bib.correct ? <Check size={11} /> : <X size={11} />}
                <span>{comparison.bib.correct ? 'Correct' : 'Wrong'}</span>
              </button>
            </div>

            <div className="compare-card__target">
              <span className="compare-action-tag compare-action-tag--bib">
                {comparison.bib.action.toUpperCase()}
              </span>
              <span className="compare-target-label">
                {comparison.bib.target_label || comparison.bib.text || 'No valid target'}
              </span>
            </div>

            <div className="compare-card__meta tabular-nums">
              <span className="compare-latency compare-latency--bib">
                {formatMs(comparison.bib.latency_ms)}
              </span>
              {speedupRatio && Number(speedupRatio) >= 1.1 && (
                <span className="compare-speedup-pill">{speedupRatio}× faster</span>
              )}
              {comparison.bib.reason && (
                <span className="compare-reason" title={comparison.bib.reason}>
                  {comparison.bib.reason}
                </span>
              )}
            </div>
          </article>
        </div>
      ) : (
        <div className="compare-empty">
          <span>
            Compare Mode armed — send any command below or click <strong>Stage Demo</strong> to see Base (grey ghost) vs Bib (aurora glow) side by side.
          </span>
        </div>
      )}
    </section>
  );
}
