import { useEffect, useRef } from 'react';
import { Database, Plane, ShieldAlert, X, Zap } from 'lucide-react';
import type { ClickHouseStats } from '../types';

interface ClickHouseStatsPopoverProps {
  open: boolean;
  stats: ClickHouseStats;
  onClose: () => void;
}

export function ClickHouseStatsPopover({
  open,
  stats,
  onClose,
}: ClickHouseStatsPopoverProps) {
  const panelRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose();
    };
    const onPointerDown = (event: MouseEvent) => {
      const target = event.target as Node | null;
      if (panelRef.current && target && !panelRef.current.contains(target)) {
        const trigger = (target as HTMLElement).closest?.('[data-stats-trigger="true"]');
        if (!trigger) onClose();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    window.addEventListener('mousedown', onPointerDown);
    return () => {
      window.removeEventListener('keydown', onKeyDown);
      window.removeEventListener('mousedown', onPointerDown);
    };
  }, [open, onClose]);

  if (!open) return null;

  const localRatioPct = Math.min(
    100,
    Math.max(4, (stats.p50Ms / Math.max(1, stats.cloudMs)) * 100),
  );

  return (
    <div
      ref={panelRef}
      className="stats-popover"
      role="dialog"
      aria-label="ClickHouse chDB live telemetry"
    >
      <div className="stats-popover__header">
        <div className="stats-popover__title">
          <Database size={13} />
          <span>ClickHouse chDB</span>
          <span className="stats-zero-badge">
            <Plane size={10} />
            <span>{stats.cloudBytes} bytes cloud</span>
          </span>
        </div>
        <button
          type="button"
          className="icon-btn icon-btn--sm"
          onClick={onClose}
          aria-label="Close ClickHouse telemetry"
        >
          <X size={13} />
        </button>
      </div>

      <div className="stats-bars">
        <div className="stats-bar-row">
          <div className="stats-bar-row__meta">
            <span className="stats-bar-row__label">chDB + Metal (p50)</span>
            <span className="stats-bar-row__val stats-bar-row__val--local tabular-nums">
              {stats.p50Ms} ms
            </span>
          </div>
          <div className="stats-track">
            <div
              className="stats-fill stats-fill--local"
              style={{ width: `${localRatioPct}%` }}
            />
          </div>
        </div>

        <div className="stats-bar-row">
          <div className="stats-bar-row__meta">
            <span className="stats-bar-row__label">Cloud Agent Baseline</span>
            <span className="stats-bar-row__val tabular-nums">
              {stats.cloudMs.toLocaleString()} ms
            </span>
          </div>
          <div className="stats-track">
            <div className="stats-fill stats-fill--cloud" style={{ width: '100%' }} />
          </div>
        </div>
      </div>

      <div className="stats-metrics-grid">
        <div className="stats-metric-card">
          <span className="stats-metric-card__value stats-metric-card__value--accent tabular-nums">
            <Zap size={12} />
            {stats.speedupX.toFixed(1)}×
          </span>
          <span className="stats-metric-card__label">Speedup</span>
        </div>
        <div className="stats-metric-card">
          <span className="stats-metric-card__value stats-metric-card__value--emerald tabular-nums">
            {stats.cloudBytes} B
          </span>
          <span className="stats-metric-card__label">Cloud Egress</span>
        </div>
        <div className="stats-metric-card">
          <span className="stats-metric-card__value stats-metric-card__value--crimson tabular-nums">
            <ShieldAlert size={12} />
            {stats.blockedHighRisk}
          </span>
          <span className="stats-metric-card__label">High-Risk Blocked</span>
        </div>
      </div>

      <div className="stats-popover__footer">
        <span>
          {stats.liveFromEngine
            ? 'Live SQL · GET 127.0.0.1:8765/api/stats'
            : 'Embedded chDB preview · 100% loopback'}
        </span>
        <span className="tabular-nums">{stats.totalQueries} traces</span>
      </div>
    </div>
  );
}
