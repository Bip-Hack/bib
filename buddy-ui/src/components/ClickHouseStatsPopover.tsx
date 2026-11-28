import { useEffect, useRef } from 'react';
import {
  AppWindow,
  Clock,
  Database,
  Globe,
  History,
  Plane,
  ShieldAlert,
  Sparkles,
  X,
  Zap,
} from 'lucide-react';
import type { ClickHouseStats } from '../types';

interface ClickHouseStatsPopoverProps {
  open: boolean;
  stats: ClickHouseStats;
  onClose: () => void;
  onAskMemory?: () => void;
}

function formatCloudBytes(bytes: number): string {
  if (bytes <= 0) return '0 B';
  if (bytes < 1024) return `${bytes} B`;
  return `${(bytes / 1024).toFixed(1)} KB`;
}

export function ClickHouseStatsPopover({
  open,
  stats,
  onClose,
  onAskMemory,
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
  const topApps = stats.topApps.slice(0, 4);
  const recentActions = stats.recentActions.slice(0, 4);

  return (
    <div
      ref={panelRef}
      className="stats-popover"
      role="dialog"
      aria-label="ClickHouse chDB Bib action memory and telemetry"
    >
      <div className="stats-popover__header">
        <div className="stats-popover__title">
          <Database size={13} />
          <span>Bib Memory · {stats.engine || 'chDB'}</span>
          <span className="stats-zero-badge">
            <Plane size={10} />
            <span>{formatCloudBytes(stats.cloudBytes)} cloud</span>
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

      {/* Hero: Local Action Memory Time Saved Today */}
      <div className="stats-saved-hero">
        <div className="stats-saved-hero__left">
          <span className="stats-saved-hero__eyebrow">
            <Clock size={11} />
            <span>LOCAL ACTION MEMORY</span>
          </span>
          <strong className="stats-saved-hero__headline">{stats.savedSummary}</strong>
        </div>
        <div className="stats-saved-hero__pills">
          <span className="stats-saved-pill tabular-nums">
            {stats.actionsToday} today
          </span>
          {onAskMemory && (
            <button
              type="button"
              className="stats-ask-btn"
              onClick={() => {
                onAskMemory();
                onClose();
              }}
              title="Ask Bib to summarize your local ClickHouse chDB memory"
            >
              <Sparkles size={10.5} />
              <span>Ask Bib</span>
            </button>
          )}
        </div>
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
            {formatCloudBytes(stats.cloudBytes)}
          </span>
          <span className="stats-metric-card__label">Cloud Egress</span>
        </div>
        <div className="stats-metric-card">
          <span className="stats-metric-card__value stats-metric-card__value--crimson tabular-nums">
            <ShieldAlert size={12} />
            {stats.blockedHighRisk}
          </span>
          <span className="stats-metric-card__label">2FA Blocked</span>
        </div>
      </div>

      {/* Top Apps You Need Help With */}
      <div className="stats-section">
        <div className="stats-section__header">
          <span className="stats-section__title">
            <AppWindow size={11.5} />
            <span>Apps you need help with</span>
          </span>
          <span className="stats-section__meta tabular-nums">
            {stats.offlineActions} offline · {stats.onlineActions} online
          </span>
        </div>
        {topApps.length > 0 ? (
          <div className="stats-apps-list">
            {topApps.map((app) => (
              <div key={app.appName} className="stats-app-row">
                <div className="stats-app-row__meta">
                  <span className="stats-app-row__name">{app.appName}</span>
                  <span className="stats-app-row__count tabular-nums">
                    {app.actions}× · {app.topAction}
                  </span>
                </div>
                <div className="stats-app-track">
                  <div
                    className="stats-app-fill"
                    style={{ width: `${Math.max(8, Math.min(100, app.sharePct))}%` }}
                  />
                </div>
              </div>
            ))}
          </div>
        ) : (
          <p className="stats-empty-note">Run a command to track your top macOS apps locally.</p>
        )}
      </div>

      {/* Recent Actions Memory */}
      <div className="stats-section">
        <div className="stats-section__header">
          <span className="stats-section__title">
            <History size={11.5} />
            <span>Recent actions</span>
          </span>
          <span className="stats-section__meta tabular-nums">
            {stats.totalQueries} total
          </span>
        </div>
        {recentActions.length > 0 ? (
          <ul className="stats-recent-list">
            {recentActions.map((item, idx) => (
              <li key={`${item.ts}-${idx}`} className="stats-recent-item">
                <div className="stats-recent-item__top">
                  <span className="stats-recent-app">{item.appName}</span>
                  <span className="stats-recent-badges">
                    {item.online && (
                      <span className="stats-recent-online">
                        <Globe size={9} />
                        <span>ONLINE</span>
                      </span>
                    )}
                    <span className="stats-recent-ms tabular-nums">
                      {Math.round(item.totalMs)} ms
                    </span>
                  </span>
                </div>
                <span className="stats-recent-prompt" title={item.prompt}>
                  {item.prompt || item.action}
                </span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="stats-empty-note">No actions recorded yet in local ClickHouse chDB.</p>
        )}
      </div>

      <div className="stats-popover__footer">
        <span>
          {stats.liveFromEngine
            ? 'Live SQL · GET 127.0.0.1:8765/api/stats'
            : 'Embedded chDB preview · 100% loopback'}
        </span>
        <span className="tabular-nums">{stats.totalQueries} logged</span>
      </div>
    </div>
  );
}
