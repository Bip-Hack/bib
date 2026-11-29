import { useEffect, useMemo, useRef, useState } from 'react';
import {
  Check,
  Copy,
  Cpu,
  Play,
  Sparkles,
  Square,
  X,
} from 'lucide-react';
import {
  sanitizeSvgMarkup,
  type DrawingPartMeta,
  type DrawStatusInfo,
  type InteractiveDrawing,
} from '../f13/interactiveDrawing';

interface InteractiveDrawingCanvasProps {
  drawing: InteractiveDrawing | null;
  streaming: boolean;
  streamingStrokeCount: number;
  streamingPartialSvg?: string | null;
  fallbackReason?: string | null;
  highlightedPartId: string | null;
  drawStatus: DrawStatusInfo | null;
  reducedMotion: boolean;
  compact?: boolean;
  onHighlightPart: (partId: string | null, speak?: boolean) => void;
  onClear: () => void;
  onChangeMode?: (mode: 'auto' | 'f13' | 'local') => void;
}

/**
 * Interactive vector/SVG explanation overlay for Bib (F13 online SVG + Local DSL):
 * - Animated stroke-by-stroke draw-on reveal
 * - Hover & click any SVG part (or legend pill) to highlight & inspect it
 * - Floating pointer beacon synced with Bib's spoken narration walkthrough
 * - One-click Copy SVG (editable vector output) + mode/latency telemetry badge
 */
export function InteractiveDrawingCanvas({
  drawing,
  streaming,
  streamingStrokeCount,
  streamingPartialSvg = null,
  fallbackReason = null,
  highlightedPartId,
  drawStatus,
  reducedMotion,
  compact = false,
  onHighlightPart,
  onClear,
  onChangeMode,
}: InteractiveDrawingCanvasProps) {
  const svgHostRef = useRef<HTMLDivElement | null>(null);
  const [hoveredPartId, setHoveredPartId] = useState<string | null>(null);
  const [walking, setWalking] = useState(false);
  const [copied, setCopied] = useState(false);

  const rawMarkup = drawing?.svg || (streaming ? streamingPartialSvg || '' : '');
  const safeSvg = useMemo(
    () => (rawMarkup ? sanitizeSvgMarkup(rawMarkup) : ''),
    [rawMarkup],
  );

  const activePartId = hoveredPartId ?? highlightedPartId ?? drawing?.parts?.[0]?.id ?? null;
  const activePart: DrawingPartMeta | null = useMemo(() => {
    if (!drawing?.parts?.length) return null;
    return drawing.parts.find((p) => p.id === activePartId) ?? drawing.parts[0] ?? null;
  }, [activePartId, drawing?.parts]);

  // Apply active/dimmed CSS classes directly onto the live SVG `<g data-part-id="...">` nodes
  useEffect(() => {
    const host = svgHostRef.current;
    if (!host) return;
    const nodes = host.querySelectorAll<SVGGElement>('[data-part-id]');
    nodes.forEach((node) => {
      const pid = node.getAttribute('data-part-id');
      const isActive = Boolean(activePartId && pid === activePartId);
      const isDimmed = Boolean(activePartId && pid !== activePartId);
      node.classList.toggle('is-highlighted', isActive);
      node.classList.toggle('is-dimmed', isDimmed);
    });
  }, [activePartId, safeSvg]);

  // Guided part-by-part walkthrough: Bib points at each part in order while speaking
  useEffect(() => {
    if (!walking || !drawing?.parts?.length) return undefined;
    let index = 0;
    onHighlightPart(drawing.parts[0].id, true);
    const timer = window.setInterval(() => {
      index += 1;
      if (index >= drawing.parts.length) {
        setWalking(false);
        return;
      }
      onHighlightPart(drawing.parts[index].id, true);
    }, 2200);
    return () => window.clearInterval(timer);
  }, [walking, drawing?.drawing_id, drawing?.parts, onHighlightPart]);

  // Stop walkthrough if drawing changes
  useEffect(() => {
    setWalking(false);
    setHoveredPartId(null);
  }, [drawing?.drawing_id]);

  if (!drawing && !streaming) return null;

  const handleSvgClick = (event: React.MouseEvent<HTMLDivElement>) => {
    const target = event.target as Element | null;
    const partEl = target?.closest?.('[data-part-id]');
    if (!partEl) return;
    const pid = partEl.getAttribute('data-part-id');
    if (pid) {
      setWalking(false);
      onHighlightPart(pid, true);
    }
  };

  const handleSvgMouseMove = (event: React.MouseEvent<HTMLDivElement>) => {
    const target = event.target as Element | null;
    const partEl = target?.closest?.('[data-part-id]');
    const pid = partEl?.getAttribute('data-part-id') ?? null;
    if (pid !== hoveredPartId) {
      setHoveredPartId(pid);
    }
  };

  const handleCopySvg = async () => {
    if (!safeSvg) return;
    try {
      await navigator.clipboard.writeText(safeSvg);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1600);
    } catch {
      // Clipboard may be unavailable in headless tests
    }
  };

  const isF13Live = drawing?.provider === 'f13';
  const activeFallback = drawing?.f13_fallback_reason || fallbackReason;
  const currentMode = drawStatus?.draw_mode ?? 'auto';
  const nextMode: 'auto' | 'f13' | 'local' =
    currentMode === 'auto' ? 'local' : currentMode === 'local' ? 'f13' : 'auto';

  return (
    <section
      className={`bib-draw-card ${compact ? 'is-compact' : ''} ${
        reducedMotion ? 'is-reduced' : ''
      } ${streaming ? 'is-streaming' : ''}`}
      aria-label={drawing ? `Interactive drawing: ${drawing.title}` : 'Drawing live explanation'}
    >
      <header className="bib-draw-card__header">
        <div className="bib-draw-card__title-wrap">
          <span
            className={`bib-draw-badge ${isF13Live ? 'is-f13' : 'is-local'}`}
            title={drawStatus?.f13_detail || 'Interactive vector explanation'}
          >
            {isF13Live ? <Sparkles size={11} /> : <Cpu size={11} />}
            <span>
              {streaming
                ? `DRAWING · STROKE ${Math.max(1, streamingStrokeCount)}`
                : isF13Live
                  ? 'F13 · LIVE SVG'
                  : '4B DSL · 0 B'}
            </span>
          </span>
          {Boolean(activeFallback) && (
            <span
              className="bib-draw-badge"
              style={{
                background: 'rgba(245, 196, 67, 0.18)',
                border: '1px solid rgba(245, 196, 67, 0.5)',
                color: '#fde68a',
              }}
              title={drawing?.f13_fallback_detail || `Online fallback (${activeFallback})`}
            >
              <span>FALLBACK · 4B LOCAL</span>
            </span>
          )}
          <h3 className="bib-draw-card__title">
            {drawing?.title || 'Sketching explanation…'}
          </h3>
        </div>

        <div className="bib-draw-card__actions">
          {drawing && (
            <span
              className="bib-draw-latency tabular-nums"
              title={`Time to first stroke: ${drawing.ttfs_ms} ms · Total: ${drawing.total_ms} ms`}
            >
              TTFS {drawing.ttfs_ms}ms · {drawing.total_ms}ms
            </span>
          )}
          {onChangeMode && (
            <button
              type="button"
              className="bib-draw-icon-btn bib-draw-icon-btn--text"
              onClick={() => onChangeMode(nextMode)}
              title={
                drawStatus?.f13_live_ready
                  ? `Drawing mode: ${currentMode.toUpperCase()} (click to switch)`
                  : `Drawing mode: ${currentMode.toUpperCase()} · ${drawStatus?.f13_detail || 'F13 requires an f13_sk_live_* key'}`
              }
            >
              {currentMode.toUpperCase()}
            </button>
          )}
          {drawing?.parts && drawing.parts.length > 1 && (
            <button
              type="button"
              className={`bib-draw-icon-btn ${walking ? 'is-active' : ''}`}
              onClick={() => setWalking((prev) => !prev)}
              title={walking ? 'Stop BIP walkthrough' : 'Walk through parts with BIP pointing'}
              aria-label={walking ? 'Stop walkthrough' : 'Play BIP walkthrough'}
            >
              {walking ? <Square size={11} /> : <Play size={11} />}
            </button>
          )}
          {safeSvg && (
            <button
              type="button"
              className="bib-draw-icon-btn"
              onClick={() => void handleCopySvg()}
              title="Copy editable SVG markup"
              aria-label="Copy SVG"
            >
              {copied ? <Check size={12} /> : <Copy size={12} />}
            </button>
          )}
          <button
            type="button"
            className="bib-draw-icon-btn"
            onClick={onClear}
            title="Close drawing overlay"
            aria-label="Close drawing"
          >
            <X size={12} />
          </button>
        </div>
      </header>

      <div
        className="bib-draw-stage"
        onClick={handleSvgClick}
        onMouseMove={handleSvgMouseMove}
        onMouseLeave={() => setHoveredPartId(null)}
      >
        {safeSvg ? (
          <div
            ref={svgHostRef}
            key={drawing?.drawing_id}
            className="bib-draw-svg-host"
            // Safe: sanitized by both engine (`sanitize_and_index_svg`) and client (`sanitizeSvgMarkup`, allow-list after #29)
            dangerouslySetInnerHTML={{ __html: safeSvg }} // nosemgrep: typescript.react.security.audit.react-dangerouslysetinnerhtml.react-dangerouslysetinnerhtml
          />
        ) : (
          <div className="bib-draw-skeleton">
            <span className="bib-draw-skeleton__pulse" />
            <span>Streaming vector strokes…</span>
          </div>
        )}

        {/* Bib live pointer beacon hovering over the active/spoken part */}
        {activePart && safeSvg && (
          <div
            className="bib-draw-pointer"
            style={{
              left: `${Math.round(activePart.cx_norm * 1000) / 10}%`,
              top: `${Math.round(activePart.cy_norm * 1000) / 10}%`,
            }}
            aria-hidden="true"
          >
            <span className="bib-draw-pointer__ring" />
            <span className="bib-draw-pointer__dot" />
          </div>
        )}
      </div>

      {/* Active part caption + clickable part pills */}
      {activePart && (
        <div className="bib-draw-caption">
          <span className="bib-draw-caption__name">{activePart.name}</span>
          <span className="bib-draw-caption__text">{activePart.narration}</span>
        </div>
      )}

      {drawing?.parts && drawing.parts.length > 0 && (
        <div className="bib-draw-parts" role="list" aria-label="Interactive diagram parts">
          {drawing.parts.map((part, index) => {
            const isSelected = part.id === activePart?.id;
            return (
              <button
                key={part.id}
                type="button"
                role="listitem"
                className={`bib-draw-part-pill ${isSelected ? 'is-active' : ''}`}
                onMouseEnter={() => setHoveredPartId(part.id)}
                onMouseLeave={() => setHoveredPartId(null)}
                onClick={() => {
                  setWalking(false);
                  onHighlightPart(part.id, true);
                }}
              >
                <span className="bib-draw-part-pill__num">{index + 1}</span>
                <span>{part.name}</span>
              </button>
            );
          })}
        </div>
      )}
    </section>
  );
}
