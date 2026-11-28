import { Check, Play, RotateCcw, X } from 'lucide-react';
import type { CompareResult, CompareScoreboard, CompareSideResult } from '../types';

// Base vs BIP: every command runs on the stock model and on BIP's distilled one, side by side,
// with a running score. Verdicts can be flipped by hand on stage. ⌥⌘C toggles it.

interface CompareProps {
  trainedAvailable: boolean;
  trainedFallbackToBase: boolean;
  comparison: CompareResult | null;
  scoreboard: CompareScoreboard;
  submitting: boolean;
  onRunPreview: () => void;
  onReset: () => void;
  onOverrideVerdict: (side: 'base' | 'bib', nextCorrect: boolean) => void;
}

function ms(value: number | undefined | null): string {
  if (typeof value !== 'number' || !Number.isFinite(value) || value <= 0) return '';
  return `${Math.round(value)} ms`;
}

function Side({
  name,
  side,
  result,
  faster,
  onToggle,
}: {
  name: string;
  side: 'base' | 'bib';
  result: CompareSideResult;
  faster: string | null;
  onToggle: () => void;
}) {
  const target = result.target_label || result.text || 'No valid target';
  return (
    <div className="vs__side" data-side={side} data-correct={result.correct}>
      <div className="vs__top">
        <span className="vs__name">
          <span className="vs__dot" aria-hidden="true" />
          {name}
        </span>
        <button
          type="button"
          className="vs__verdict"
          onClick={onToggle}
          title="Flip this verdict"
          aria-label={`${name}: ${result.correct ? 'correct' : 'wrong'}. Flip verdict`}
        >
          {result.correct ? <Check size={13} strokeWidth={2.4} /> : <X size={13} strokeWidth={2.4} />}
          {result.correct ? 'Right' : 'Wrong'}
        </button>
      </div>
      <p className="vs__target">
        <span className="vs__action mono">{result.action.toLowerCase()}</span> {target}
      </p>
      <p className="vs__meta">
        <span className="mono tabular">{ms(result.latency_ms)}</span>
        {faster && <span className="vs__faster">{faster}× faster</span>}
        {result.reason && <span className="vs__reason">{result.reason}</span>}
      </p>
    </div>
  );
}

export function Compare({
  trainedAvailable,
  trainedFallbackToBase,
  comparison,
  scoreboard,
  submitting,
  onRunPreview,
  onReset,
  onOverrideVerdict,
}: CompareProps) {
  const fallback = !trainedAvailable || trainedFallbackToBase;
  const faster =
    comparison && comparison.bib.latency_ms > 0 && comparison.base.latency_ms > comparison.bib.latency_ms * 1.1
      ? (comparison.base.latency_ms / comparison.bib.latency_ms).toFixed(1)
      : null;

  return (
    <section className="vs" aria-label="Base vs BIP">
      <div className="vs__head">
        <h2 className="thread__title">Base vs BIP</h2>
        <span className="vs__score mono tabular" aria-label="Score">
          {scoreboard.base_correct}/{scoreboard.rounds} <span className="vs__sep">vs</span> {scoreboard.bib_correct}/
          {scoreboard.rounds}
        </span>
        <span
          className="vs__badge"
          title={
            fallback
              ? 'No trained model found yet (BIB_TRAINED_MODEL_PATH). BIP falls back to Base.'
              : 'The distilled BIP model is loaded locally'
          }
        >
          {fallback ? 'Base fallback' : 'Trained model'}
        </span>
        <span className="vs__actions">
          <button type="button" className="btn btn--quiet btn--sm" onClick={onRunPreview} disabled={submitting}>
            <Play size={12} aria-hidden="true" /> Demo
          </button>
          {scoreboard.rounds > 0 && (
            <button
              type="button"
              className="btn btn--quiet btn--sm btn--icon"
              onClick={onReset}
              aria-label="Reset score"
              title="Reset score"
            >
              <RotateCcw size={13} aria-hidden="true" />
            </button>
          )}
        </span>
      </div>
      {comparison ? (
        <div className="vs__grid">
          <Side
            name="Base"
            side="base"
            result={comparison.base}
            faster={null}
            onToggle={() => onOverrideVerdict('base', !comparison.base.correct)}
          />
          <Side
            name="BIP"
            side="bib"
            result={comparison.bib}
            faster={faster}
            onToggle={() => onOverrideVerdict('bib', !comparison.bib.correct)}
          />
        </div>
      ) : (
        <p className="vs__empty">
          Ask anything and both models answer side by side. Or run the demo. <span className="keyhint">⌥⌘C</span> turns this
          off.
        </p>
      )}
    </section>
  );
}

/** One line for the overlay bubble. */
export function CompareLine({ comparison, scoreboard }: { comparison: CompareResult | null; scoreboard: CompareScoreboard }) {
  const mark = (r?: CompareSideResult) =>
    r ? (r.correct ? <Check size={11} strokeWidth={2.6} aria-label="right" /> : <X size={11} strokeWidth={2.6} aria-label="wrong" />) : null;
  return (
    <p className="vs-line mono tabular">
      <span data-side="base">
        Base {scoreboard.base_correct}/{scoreboard.rounds} {mark(comparison?.base)}{' '}
        {comparison ? ms(comparison.base.latency_ms) : ''}
      </span>
      <span className="vs__sep">vs</span>
      <span data-side="bib">
        BIP {scoreboard.bib_correct}/{scoreboard.rounds} {mark(comparison?.bib)}{' '}
        {comparison ? ms(comparison.bib.latency_ms) : ''}
      </span>
    </p>
  );
}
