import { useCallback, useEffect, useRef, useState } from 'react';
import { parseTeachSession } from './teach';
import {
  ENGINE_OFF_HOLD_MESSAGE,
  LOCAL_PREVIEW_2FA_PREFIX,
  OFFLINE_DEMO_2FA_PIN,
  previewCodeReleases,
} from './safetyGate';
import {
  matchOfflinePreviewDrawing,
  type DrawStatusInfo,
  type InteractiveDrawing,
} from './f13/interactiveDrawing';
import type {
  BuddyActivityState,
  AppUsageStat,
  ClickHouseStats,
  CompareResult,
  CompareScoreboard,
  CompareStatus,
  EngineBeamState,
  ModelCompareMode,
  PendingApproval,
  PendingConfirmation,
  PlovCommandResponse,
  PlovWsEvent,
  RecentActionItem,
  ResearchSource,
  TargetRect,
  TeachSession,
  VisualBeamMode,
  VoiceMode,
  VonageStartResult,
  VonageVerifyResult,
} from './types';

const _VITE_ENV = (import.meta as unknown as { env?: Record<string, string | undefined> }).env;

function resolveLoopbackEngineBase(): string {
  try {
    const param = new URLSearchParams(window.location.search).get('engine');
    if (param) {
      const parsed = new URL(param);
      if (
        (parsed.protocol === 'http:' || parsed.protocol === 'https:') &&
        (parsed.hostname === '127.0.0.1' || parsed.hostname === 'localhost')
      ) {
        return parsed.origin;
      }
    }
  } catch {
    // Ignore invalid query override.
  }
  return _VITE_ENV?.VITE_ENGINE_HTTP_BASE?.replace(/\/$/, '') || 'http://127.0.0.1:8765';
}

const ENGINE_HTTP_BASE = resolveLoopbackEngineBase();
const ENGINE_WS_URL =
  _VITE_ENV?.VITE_ENGINE_WS_URL && ENGINE_HTTP_BASE === 'http://127.0.0.1:8765'
    ? _VITE_ENV.VITE_ENGINE_WS_URL
    : `${ENGINE_HTTP_BASE.replace(/^http/, 'ws')}/ws`;
const VOICE_MODE_STORAGE_KEY = 'plov.voice.mode';
const VOICE_MUTED_STORAGE_KEY = 'plov.voice.muted';
const SPICY_MODE_STORAGE_KEY = 'bib.persona.spicy';
const COMPARE_ENABLED_STORAGE_KEY = 'bib.compare.enabled';
const CLOUD_BASELINE_MS = 3000;
const GENERIC_ANSWER_PLACEHOLDER = 'Answering locally from screen context.';

const EMPTY_COMPARE_SCOREBOARD: CompareScoreboard = {
  rounds: 0,
  base_correct: 0,
  base_incorrect: 0,
  bib_correct: 0,
  bib_incorrect: 0,
  base_accuracy_pct: 0,
  bib_accuracy_pct: 0,
  base_avg_ms: 0,
  bib_avg_ms: 0,
  bib_wins: 0,
  base_wins: 0,
  ties: 0,
  recent: [],
};

function recomputeLocalScoreboard(rounds: CompareResult[]): CompareScoreboard {
  const total = rounds.length;
  if (total === 0) return { ...EMPTY_COMPARE_SCOREBOARD };
  let baseCorrect = 0;
  let bibCorrect = 0;
  let bibWins = 0;
  let baseWins = 0;
  let baseSum = 0;
  let bibSum = 0;
  for (const r of rounds) {
    if (r.base.correct) baseCorrect += 1;
    if (r.bib.correct) bibCorrect += 1;
    if (r.bib.correct && !r.base.correct) bibWins += 1;
    else if (r.base.correct && !r.bib.correct) baseWins += 1;
    baseSum += r.base.latency_ms;
    bibSum += r.bib.latency_ms;
  }
  return {
    rounds: total,
    base_correct: baseCorrect,
    base_incorrect: total - baseCorrect,
    bib_correct: bibCorrect,
    bib_incorrect: total - bibCorrect,
    base_accuracy_pct: Math.round((baseCorrect / total) * 1000) / 10,
    bib_accuracy_pct: Math.round((bibCorrect / total) * 1000) / 10,
    base_avg_ms: Math.round(baseSum / total),
    bib_avg_ms: Math.round(bibSum / total),
    bib_wins: bibWins,
    base_wins: baseWins,
    ties: total - bibWins - baseWins,
    recent: rounds.slice(-10),
  };
}

function resolveDisplaySpeech(
  action?: string | null,
  speech?: string | null,
  text?: string | null,
): string | null {
  const cleanSpeech = typeof speech === 'string' ? speech.trim() : '';
  const cleanText = typeof text === 'string' ? text.trim() : '';
  const lowerAction = (action ?? '').trim().toLowerCase();
  if ((lowerAction === 'answer' || lowerAction === 'speak') && cleanText.length > 0) {
    if (!cleanSpeech || cleanSpeech === GENERIC_ANSWER_PLACEHOLDER) {
      return cleanText;
    }
  }
  if (cleanSpeech.length > 0) return cleanSpeech;
  if (cleanText.length > 0) return cleanText;
  return null;
}

export interface PlovEngineSnapshot {
  connected: boolean;
  avatarState: BuddyActivityState;
  beamMode: VisualBeamMode;
  compareMode: ModelCompareMode;
  dryRun: boolean;
  speech: string;
  action: string;
  latencyMs: number | null;
  modelName: string;
  targetRect: TargetRect | null;
  pendingApproval: PendingApproval | null;
  pendingConfirmation: PendingConfirmation | null;
  blockedHighRiskCount: number;
  runCount: number;
  busy: boolean;
  submitting: boolean;
  sleeping: boolean;
  stats: ClickHouseStats;
  voiceMode: VoiceMode;
  voiceMuted: boolean;
  voiceSpeaking: boolean;
  voiceListening: boolean;
  voiceTranscript: string;
  /** Latest question sent to Bib (typed, spoken, or relayed from the native app). */
  lastPrompt: string;
  voiceProvider: string;
  voiceOnlineConfigured: boolean;
  spicyMode: boolean;
  activeTier: '2B' | '8B';
  /** Active Teach sequence drawn over the app, if any. */
  teach: TeachSession | null;
  onlineResearchEnabled: boolean;
  tavilyConfigured: boolean;
  sourceMode: 'offline' | 'online';
  sourceLabel: string;
  searchSources: ResearchSource[];
  lastCloudBytes: number;
  compareEnabled: boolean;
  trainedAvailable: boolean;
  trainedFallbackToBase: boolean;
  lastComparison: CompareResult | null;
  compareScoreboard: CompareScoreboard;
  activeDrawing: InteractiveDrawing | null;
  drawingStreaming: boolean;
  drawingStrokeCount: number;
  drawingPartialSvg: string | null;
  drawingFallbackReason: string | null;
  highlightedPartId: string | null;
  drawStatus: DrawStatusInfo | null;
  requestDrawing: (prompt: string, options?: { mode?: 'auto' | 'f13' | 'local'; walkthrough?: boolean }) => Promise<void>;
  highlightDrawingPart: (partId: string | null, speak?: boolean) => Promise<void>;
  clearDrawing: () => Promise<void>;
  setDrawMode: (mode: 'auto' | 'f13' | 'local') => Promise<void>;
  setCompareMode: (mode: ModelCompareMode) => void;
  toggleCompareEnabled: (explicit?: boolean) => Promise<void>;
  resetCompareScoreboard: () => Promise<void>;
  overrideCompareVerdict: (side: 'base' | 'bib', nextCorrect: boolean) => Promise<void>;
  runComparePreview: () => Promise<void>;
  setDryRun: (next: boolean) => void;
  toggleSleep: () => void;
  toggleVoiceMode: () => Promise<void>;
  toggleVoiceMute: () => Promise<void>;
  toggleSpicyMode: () => Promise<void>;
  toggleOnlineResearch: () => Promise<void>;
  toggleVoiceTalk: () => Promise<void>;
  stopVoicePlayback: () => Promise<void>;
  sendVoiceStreamTurn: (prompt: string, speechEndEpochMs?: number) => Promise<void>;
  startVonage2FA: () => Promise<VonageStartResult>;
  verifyVonage2FA: (
    requestId: string,
    code: string,
    demoCode?: string,
  ) => Promise<VonageVerifyResult>;
  sendCommand: (prompt: string, options?: { confirmed?: boolean; twofaRequestId?: string }) => Promise<void>;
  approvePendingAction: () => Promise<void>;
  cancelPendingAction: () => Promise<void>;
  confirmPending: () => Promise<void>;
  cancelPending: () => void;
  injectOverlayEvent: (event: PlovWsEvent) => void;
}

const RISKY_KEYWORDS =
  /\b(delete|remove|trash|rm\s|format|send\s+money|wire|transfer|password|sudo|kill|wipe|drop\s+table)\b/i;

function encodeMono16kWav(chunks: Float32Array[], sourceSampleRate: number): Blob {
  let totalSamples = 0;
  for (const chunk of chunks) totalSamples += chunk.length;
  const targetRate = 16000;
  const ratio = sourceSampleRate > 0 ? sourceSampleRate / targetRate : 1;
  const outLength = Math.max(1, Math.floor(totalSamples / ratio));
  const merged = new Float32Array(totalSamples);
  let offset = 0;
  for (const chunk of chunks) {
    merged.set(chunk, offset);
    offset += chunk.length;
  }

  const buffer = new ArrayBuffer(44 + outLength * 2);
  const view = new DataView(buffer);
  const writeString = (pos: number, str: string) => {
    for (let i = 0; i < str.length; i += 1) {
      view.setUint8(pos + i, str.charCodeAt(i));
    }
  };
  writeString(0, 'RIFF');
  view.setUint32(4, 36 + outLength * 2, true);
  writeString(8, 'WAVE');
  writeString(12, 'fmt ');
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, targetRate, true);
  view.setUint32(28, targetRate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeString(36, 'data');
  view.setUint32(40, outLength * 2, true);

  let writeOffset = 44;
  for (let i = 0; i < outLength; i += 1) {
    const srcIdx = Math.min(totalSamples - 1, Math.floor(i * ratio));
    const sample = Math.max(-1, Math.min(1, merged[srcIdx] ?? 0));
    view.setInt16(writeOffset, sample < 0 ? sample * 0x8000 : sample * 0x7fff, true);
    writeOffset += 2;
  }
  return new Blob([buffer], { type: 'audio/wav' });
}

interface BrowserSpeechRecognition {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  onresult: ((event: { results: ArrayLike<{ isFinal: boolean; 0: { transcript: string } }> }) => void) | null;
  onerror: ((event: { error: string }) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
}

function loadInitialVoiceMode(): VoiceMode {
  // Always boot into offline Phonon until the engine confirms GRADIUM_API_KEY is configured.
  return 'offline';
}

function loadInitialVoiceMuted(): boolean {
  try {
    return window.localStorage.getItem(VOICE_MUTED_STORAGE_KEY) === 'true';
  } catch {
    return false;
  }
}

function loadInitialSpicyMode(): boolean {
  try {
    const raw = window.localStorage.getItem(SPICY_MODE_STORAGE_KEY);
    if (raw === 'false') return false;
    return true;
  } catch {
    return true;
  }
}

function loadInitialCompareEnabled(): boolean {
  try {
    return window.localStorage.getItem(COMPARE_ENABLED_STORAGE_KEY) === 'true';
  } catch {
    return false;
  }
}

function median(values: number[]): number {
  if (values.length === 0) return 224;
  const sorted = [...values].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  return sorted.length % 2 === 0
    ? Math.round((sorted[mid - 1] + sorted[mid]) / 2)
    : Math.round(sorted[mid]);
}

function numField(obj: Record<string, unknown>, keys: string[], fallback: number): number {
  for (const key of keys) {
    const val = obj[key];
    if (typeof val === 'number' && Number.isFinite(val)) {
      return val;
    }
  }
  return fallback;
}

function formatFallbackSavedSummary(actionsToday: number, secondsSaved: number): string {
  if (actionsToday <= 0 || secondsSaved <= 0) return 'Ready to save you time today';
  if (secondsSaved < 60) return `BIP saved you ~${secondsSaved}s today`;
  const mins = Math.round((secondsSaved / 60) * 10) / 10;
  return Number.isInteger(mins)
    ? `BIP saved you ${mins} min today`
    : `BIP saved you ${mins.toFixed(1)} min today`;
}

function parseTopApps(raw: unknown): AppUsageStat[] {
  if (!Array.isArray(raw)) return [];
  const parsed: AppUsageStat[] = [];
  for (const item of raw) {
    if (!item || typeof item !== 'object') continue;
    const obj = item as Record<string, unknown>;
    const appName = String(obj.app_name ?? obj.appName ?? '').trim();
    if (!appName) continue;
    parsed.push({
      appName,
      actions: Math.max(0, Math.round(numField(obj, ['actions', 'count'], 0))),
      actionsToday: Math.max(0, Math.round(numField(obj, ['actions_today', 'actionsToday'], 0))),
      avgMs: Math.round(numField(obj, ['avg_ms', 'avgMs'], 0)),
      successRate: Math.round(numField(obj, ['success_rate', 'successRate'], 100)),
      sharePct: Math.round(numField(obj, ['share_pct', 'sharePct'], 0) * 10) / 10,
      topAction: String(obj.top_action ?? obj.topAction ?? 'point'),
    });
  }
  return parsed;
}

function parseRecentActions(raw: unknown): RecentActionItem[] {
  if (!Array.isArray(raw)) return [];
  const parsed: RecentActionItem[] = [];
  for (const item of raw) {
    if (!item || typeof item !== 'object') continue;
    const obj = item as Record<string, unknown>;
    const bytes = Math.max(0, Math.round(numField(obj, ['bytes_sent_cloud', 'bytesSentCloud'], 0)));
    parsed.push({
      ts: String(obj.ts ?? ''),
      appName: String(obj.app_name ?? obj.appName ?? 'Mac'),
      prompt: String(obj.prompt ?? ''),
      action: String(obj.action ?? 'point'),
      totalMs: Math.round(numField(obj, ['total_ms', 'totalMs'], 0)),
      success: obj.success !== false && obj.success !== 0,
      bytesSentCloud: bytes,
      online: Boolean(obj.online) || bytes > 0,
    });
  }
  return parsed;
}

function parseEngineStats(
  raw: Record<string, unknown>,
  fallbackSamples: number[],
  fallbackBlocked: number,
): ClickHouseStats {
  const nested =
    raw.stats && typeof raw.stats === 'object'
      ? (raw.stats as Record<string, unknown>)
      : raw;

  const totalQueries = Math.max(
    0,
    Math.round(
      numField(
        nested,
        ['total_actions', 'total_commands', 'total_events', 'queries', 'total_runs', 'count'],
        fallbackSamples.length,
      ),
    ),
  );
  const p50Raw = numField(
    nested,
    ['p50_ms', 'chdb_p50_ms', 'local_p50_ms', 'latency_p50_ms', 'p50'],
    totalQueries > 0 ? median(fallbackSamples) : 0,
  );
  const p50Ms = totalQueries > 0 ? Math.max(1, Math.round(p50Raw)) : 0;
  const cloudMs = Math.max(
    500,
    Math.round(
      numField(
        nested,
        ['cloud_ms', 'cloud_baseline_ms', 'cloud_p50_ms'],
        CLOUD_BASELINE_MS,
      ),
    ),
  );
  const speedupRaw = numField(
    nested,
    ['speedup_x', 'speedup'],
    p50Ms > 0 ? cloudMs / Math.max(1, p50Ms) : 0,
  );
  const speedupX = Math.round(speedupRaw * 10) / 10;
  const cloudBytes = Math.max(
    0,
    Math.round(
      numField(nested, ['bytes_sent_cloud', 'cloud_bytes', 'bytes_cloud', 'external_bytes'], 0),
    ),
  );
  const blockedHighRisk = Math.max(
    0,
    Math.round(
      numField(
        nested,
        ['blocked_high_risk', 'blocked_count', 'high_risk_blocked', 'safety_blocks'],
        fallbackBlocked,
      ),
    ),
  );
  const actionsToday = Math.max(
    0,
    Math.round(numField(nested, ['actions_today', 'actionsToday'], totalQueries)),
  );
  const secondsSavedToday = Math.max(
    0,
    Math.round(numField(nested, ['seconds_saved_today', 'secondsSavedToday'], actionsToday * 16)),
  );
  const minutesSavedToday =
    Math.round(
      numField(nested, ['minutes_saved_today', 'minutesSavedToday'], secondsSavedToday / 60) * 10,
    ) / 10;
  const savedSummary =
    typeof nested.saved_summary === 'string' && nested.saved_summary.trim().length > 0
      ? nested.saved_summary.trim()
      : formatFallbackSavedSummary(actionsToday, secondsSavedToday);
  const onlineActions = Math.max(
    0,
    Math.round(numField(nested, ['online_actions', 'onlineActions'], 0)),
  );
  const offlineActions = Math.max(
    0,
    Math.round(numField(nested, ['offline_actions', 'offlineActions'], Math.max(0, totalQueries - onlineActions))),
  );
  const topApps = parseTopApps(nested.top_apps ?? nested.topApps);
  const recentActions = parseRecentActions(nested.recent_actions ?? nested.recentActions);
  const engineLabel =
    typeof nested.engine === 'string' && nested.engine.trim().length > 0
      ? nested.engine.trim()
      : 'chDB';

  return {
    p50Ms,
    cloudMs,
    speedupX,
    cloudBytes,
    blockedHighRisk,
    totalQueries,
    actionsToday,
    secondsSavedToday,
    minutesSavedToday,
    savedSummary,
    onlineActions,
    offlineActions,
    topApps,
    recentActions,
    engine: engineLabel,
    liveFromEngine: true,
  };
}

function resolveVisualBeam(
  beam: EngineBeamState,
  compareMode: ModelCompareMode,
  modelName?: string,
  wireMode?: string,
): VisualBeamMode {
  if (beam === 'alert') return 'alert';
  if (beam === 'done') return 'done';
  if (beam === 'base') return 'base';
  if (beam === 'active') {
    if (
      wireMode === 'base' ||
      compareMode === 'base' ||
      (modelName && /base/i.test(modelName))
    ) {
      return 'base';
    }
    return 'distil';
  }
  return 'idle';
}

function buildSimulatedResult(
  prompt: string,
  compareMode: ModelCompareMode,
  dryRun: boolean,
  confirmed: boolean,
): {
  action: string;
  speech: string;
  latencyMs: number;
  risk: 'low' | 'high';
  targetRect: TargetRect;
  model: string;
} {
  const trimmed = prompt.trim();
  const isRisky = RISKY_KEYWORDS.test(trimmed) && !confirmed;
  const isBase = compareMode === 'base';

  if (/^\s*(hey|hi|hello|hallo|servus|moin|yo|heya)([\s,!?.]+(bip|bib|plov|plovik|buddy))?[\s,!?.]*$/i.test(trimmed)) {
    return {
      action: 'ANSWER',
      speech: "Hey. I'm BIP, running entirely on your Mac. What do you need?",
      latencyMs: isBase ? 310 : 182,
      risk: 'low',
      targetRect: { x: 560, y: 380, w: 0, h: 0 },
      model: isBase ? 'Qwen3.5-2B (Base)' : 'Qwen3.5-2B (Local Metal)',
    };
  }

  if (isRisky) {
    return {
      action: '2FA_HOLD',
      speech: 'This one can’t be undone. Confirm with a code before I touch it.',
      latencyMs: isBase ? 412 : 194,
      risk: 'high',
      targetRect: { x: 640, y: 420, w: 180, h: 40 },
      model: isBase ? 'Qwen3.5-0.8B (Base)' : 'Qwen3.5-0.8B (Local Metal)',
    };
  }

  if (/chess|fork|board|move|queen|knight/i.test(trimmed)) {
    return {
      action: dryRun ? 'POINT (DRY)' : 'POINT',
      speech: isBase
        ? 'Base guess: maybe knight to h6? Unverified legal square.'
        : 'Knight to f7 forks Queen and Rook (+4.2). Highlighting target square.',
      latencyMs: isBase ? 518 : 224,
      risk: 'low',
      targetRect: { x: 712, y: 318, w: 72, h: 72 },
      model: isBase ? 'Qwen3.5-0.8B (Base)' : 'Qwen3.5-0.8B (Local Metal)',
    };
  }

  if (/figma|export|design|inspector|button/i.test(trimmed)) {
    return {
      action: dryRun ? 'HIGHLIGHT (DRY)' : 'CLICK',
      speech: isBase
        ? 'Base guess: scanning right sidebar without exact AXFrame lock.'
        : dryRun
          ? 'Locked onto AXButton "Export PNG" (41 ms AX + 183 ms Metal). Dry-run only.'
          : 'Clicked AXButton "Export PNG" natively via CGEvent.',
      latencyMs: isBase ? 486 : 224,
      risk: 'low',
      targetRect: { x: 1188, y: 742, w: 212, h: 34 },
      model: isBase ? 'Qwen3.5-0.8B (Base)' : 'Qwen3.5-0.8B (Local Metal)',
    };
  }

  if (/music|chord|bpm|logic|beat|synth|jam/i.test(trimmed)) {
    return {
      action: dryRun ? 'MIDI_CUE (DRY)' : 'MIDI_CUE',
      speech: isBase
        ? 'Base guess: generic C major loop at unknown tempo.'
        : 'Queued Dm9 -> G13 -> Cmaj9 at 120 BPM on Track 1.',
      latencyMs: isBase ? 492 : 238,
      risk: 'low',
      targetRect: { x: 480, y: 560, w: 320, h: 56 },
      model: isBase ? 'Qwen3.5-0.8B (Base)' : 'Qwen3.5-0.8B (Local Metal)',
    };
  }

  if (confirmed) {
    return {
      action: dryRun ? 'CONFIRMED (DRY)' : 'EXECUTED',
      speech: dryRun
        ? 'Vonage 2FA verified. Simulated clean completion in Dry-Run mode.'
        : 'Vonage 2FA verified. Executed safely on local Mac with zero cloud bytes.',
      latencyMs: isBase ? 445 : 218,
      risk: 'low',
      targetRect: { x: 640, y: 420, w: 180, h: 40 },
      model: isBase ? 'Qwen3.5-0.8B (Base)' : 'Qwen3.5-0.8B (Local Metal)',
    };
  }

  return {
    action: dryRun ? 'PLAN (DRY)' : 'ACT',
    speech: isBase
      ? `Base 0.8B tentative plan for "${trimmed.slice(0, 42)}".`
      : dryRun
        ? `Planned "${trimmed.slice(0, 42)}". Switch to Execute and I’ll do it.`
        : `Completed "${trimmed.slice(0, 42)}" locally via AXUIElement.`,
    latencyMs: isBase ? 464 : 228,
    risk: 'low',
    targetRect: { x: 560, y: 380, w: 164, h: 38 },
    model: isBase ? 'Qwen3.5-0.8B (Base)' : 'Qwen3.5-0.8B (Local Metal)',
  };
}

export function usePlovEngine(): PlovEngineSnapshot {
  const [connected, setConnected] = useState(false);
  const [compareMode, setCompareModeState] = useState<ModelCompareMode>('distil');
  const [dryRun, setDryRun] = useState(true);
  const [sleeping, setSleeping] = useState(false);
  const [busy, setBusy] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [beamMode, setBeamMode] = useState<VisualBeamMode>('idle');
  const [speech, setSpeech] = useState('Ready when you are.');
  const [action, setAction] = useState('READY');
  const [latencyMs, setLatencyMs] = useState<number | null>(224);
  const [modelName, setModelName] = useState('Qwen3.5-2B · Metal');
  const [targetRect, setTargetRect] = useState<TargetRect | null>(null);
  const [pendingApproval, setPendingApproval] = useState<PendingApproval | null>(null);
  const [pendingConfirmation, setPendingConfirmation] = useState<PendingConfirmation | null>(null);
  const [blockedHighRiskCount, setBlockedHighRiskCount] = useState(1);
  const [runCount, setRunCount] = useState(0);

  const [voiceMode, setVoiceMode] = useState<VoiceMode>(() => loadInitialVoiceMode());
  const [voiceMuted, setVoiceMuted] = useState<boolean>(() => loadInitialVoiceMuted());
  const [voiceSpeaking, setVoiceSpeaking] = useState<boolean>(false);
  const [voiceListening, setVoiceListening] = useState<boolean>(false);
  const [voiceTranscript, setVoiceTranscript] = useState<string>('');
  const [lastPrompt, setLastPrompt] = useState<string>('');
  const [voiceProvider, setVoiceProvider] = useState<string>('offline_phonon');
  const [voiceOnlineConfigured, setVoiceOnlineConfigured] = useState<boolean>(false);
  const [spicyMode, setSpicyMode] = useState<boolean>(() => loadInitialSpicyMode());
  const [activeTier, setActiveTier] = useState<'2B' | '8B'>('2B');
  const [teach, setTeach] = useState<TeachSession | null>(null);
  const [onlineResearchEnabled, setOnlineResearchEnabled] = useState<boolean>(false);
  const [tavilyConfigured, setTavilyConfigured] = useState<boolean>(false);
  const [sourceMode, setSourceMode] = useState<'offline' | 'online'>('offline');
  const [sourceLabel, setSourceLabel] = useState<string>('Offline · Local');
  const [searchSources, setSearchSources] = useState<ResearchSource[]>([]);
  const [lastCloudBytes, setLastCloudBytes] = useState<number>(0);
  const [compareEnabled, setCompareEnabledState] = useState<boolean>(() =>
    loadInitialCompareEnabled(),
  );
  const [trainedAvailable, setTrainedAvailable] = useState<boolean>(false);
  const [trainedFallbackToBase, setTrainedFallbackToBase] = useState<boolean>(true);
  const [lastComparison, setLastComparison] = useState<CompareResult | null>(null);
  const [compareScoreboard, setCompareScoreboard] = useState<CompareScoreboard>(() => ({
    ...EMPTY_COMPARE_SCOREBOARD,
  }));
  const [activeDrawing, setActiveDrawing] = useState<InteractiveDrawing | null>(null);
  const [drawingStreaming, setDrawingStreaming] = useState<boolean>(false);
  const [drawingStrokeCount, setDrawingStrokeCount] = useState<number>(0);
  const [drawingPartialSvg, setDrawingPartialSvg] = useState<string | null>(null);
  const [drawingFallbackReason, setDrawingFallbackReason] = useState<string | null>(null);
  const [highlightedPartId, setHighlightedPartId] = useState<string | null>(null);
  const [drawStatus, setDrawStatus] = useState<DrawStatusInfo | null>(null);
  const localCompareRoundsRef = useRef<CompareResult[]>([]);
  const compareEnabledRef = useRef<boolean>(compareEnabled);
  compareEnabledRef.current = compareEnabled;

  const micStreamRef = useRef<MediaStream | null>(null);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const pcmChunksRef = useRef<Float32Array[]>([]);
  const speechRecRef = useRef<BrowserSpeechRecognition | null>(null);
  const streamAbortRef = useRef<AbortController | null>(null);
  const listeningRef = useRef<boolean>(false);
  const latestTranscriptRef = useRef<string>('');

  const samplesRef = useRef<number[]>([218, 224, 227, 234, 194]);
  const blockedCountRef = useRef<number>(2);
  const lastPromptRef = useRef<string>('Protected desktop action');

  const buildFallbackStats = useCallback((): ClickHouseStats => {
    const p50Ms = median(samplesRef.current);
    const speedupX = Math.round((CLOUD_BASELINE_MS / Math.max(1, p50Ms)) * 10) / 10;
    const count = samplesRef.current.length;
    const secondsSaved = count * 18;
    return {
      p50Ms,
      cloudMs: CLOUD_BASELINE_MS,
      speedupX,
      cloudBytes: 0,
      blockedHighRisk: blockedCountRef.current,
      totalQueries: count,
      actionsToday: count,
      secondsSavedToday: secondsSaved,
      minutesSavedToday: Math.round((secondsSaved / 60) * 10) / 10,
      savedSummary: formatFallbackSavedSummary(count, secondsSaved),
      onlineActions: 0,
      offlineActions: count,
      topApps: [
        { appName: 'Figma', actions: 2, actionsToday: 2, avgMs: 224, successRate: 100, sharePct: 40, topAction: 'point' },
        { appName: 'Safari', actions: 2, actionsToday: 2, avgMs: 218, successRate: 100, sharePct: 40, topAction: 'click' },
        { appName: 'Finder', actions: 1, actionsToday: 1, avgMs: 194, successRate: 100, sharePct: 20, topAction: 'teach' },
      ],
      recentActions: [],
      engine: 'chDB preview',
      liveFromEngine: false,
    };
  }, []);

  const [stats, setStats] = useState<ClickHouseStats>(() => ({
    p50Ms: 224,
    cloudMs: CLOUD_BASELINE_MS,
    speedupX: 13.4,
    cloudBytes: 0,
    blockedHighRisk: 2,
    totalQueries: 5,
    actionsToday: 5,
    secondsSavedToday: 90,
    minutesSavedToday: 1.5,
    savedSummary: 'BIP saved you 1.5 min today',
    onlineActions: 0,
    offlineActions: 5,
    topApps: [
      { appName: 'Figma', actions: 2, actionsToday: 2, avgMs: 224, successRate: 100, sharePct: 40, topAction: 'point' },
      { appName: 'Safari', actions: 2, actionsToday: 2, avgMs: 218, successRate: 100, sharePct: 40, topAction: 'click' },
      { appName: 'Finder', actions: 1, actionsToday: 1, avgMs: 194, successRate: 100, sharePct: 20, topAction: 'teach' },
    ],
    recentActions: [],
    engine: 'chDB preview',
    liveFromEngine: false,
  }));

  const recordLocalSample = useCallback(
    (ms: number, blocked = false) => {
      if (Number.isFinite(ms) && ms > 0) {
        samplesRef.current = [...samplesRef.current.slice(-29), Math.round(ms)];
      }
      if (blocked) {
        blockedCountRef.current += 1;
      }
      setStats((prev) => {
        if (prev.liveFromEngine) {
          return {
            ...prev,
            blockedHighRisk: blocked ? prev.blockedHighRisk + 1 : prev.blockedHighRisk,
            totalQueries: prev.totalQueries + 1,
          };
        }
        return buildFallbackStats();
      });
    },
    [buildFallbackStats],
  );

  const compareModeRef = useRef<ModelCompareMode>(compareMode);
  compareModeRef.current = compareMode;

  const doneResetTimerRef = useRef<number | null>(null);
  const simTimerRef = useRef<number | null>(null);

  const clearTimers = useCallback(() => {
    if (doneResetTimerRef.current !== null) {
      window.clearTimeout(doneResetTimerRef.current);
      doneResetTimerRef.current = null;
    }
    if (simTimerRef.current !== null) {
      window.clearTimeout(simTimerRef.current);
      simTimerRef.current = null;
    }
  }, []);

  const scheduleIdleSettle = useCallback((delayMs = 2000) => {
    if (doneResetTimerRef.current !== null) {
      window.clearTimeout(doneResetTimerRef.current);
    }
    doneResetTimerRef.current = window.setTimeout(() => {
      setBeamMode((current) => (current === 'done' ? 'idle' : current));
      doneResetTimerRef.current = null;
    }, delayMs);
  }, []);

  const applyVoiceFields = useCallback(
    (fields: {
      voice_enabled?: boolean;
      enabled?: boolean;
      voice_mode?: string;
      mode?: string;
      voice_provider?: string;
      active_provider?: string;
      voice_online_configured?: boolean;
      online_configured?: boolean;
      voice_speaking?: boolean;
      speaking?: boolean;
    }) => {
      const enabledVal =
        typeof fields.voice_enabled === 'boolean'
          ? fields.voice_enabled
          : typeof fields.enabled === 'boolean'
            ? fields.enabled
            : undefined;
      if (enabledVal !== undefined) {
        const nextMuted = !enabledVal;
        setVoiceMuted(nextMuted);
        try {
          window.localStorage.setItem(VOICE_MUTED_STORAGE_KEY, String(nextMuted));
        } catch {
          // Ignore storage errors.
        }
      }
      const onlineConfiguredVal =
        typeof fields.voice_online_configured === 'boolean'
          ? fields.voice_online_configured
          : typeof fields.online_configured === 'boolean'
            ? fields.online_configured
            : undefined;
      if (onlineConfiguredVal !== undefined) {
        setVoiceOnlineConfigured(onlineConfiguredVal);
      }
      const rawProvider = fields.voice_provider ?? fields.active_provider;
      if (typeof rawProvider === 'string' && rawProvider.trim().length > 0) {
        setVoiceProvider(rawProvider.trim());
      }
      const rawMode = fields.voice_mode ?? fields.mode;
      if (onlineConfiguredVal === false) {
        setVoiceMode('offline');
        try {
          window.localStorage.setItem(VOICE_MODE_STORAGE_KEY, 'offline');
        } catch {
          // Ignore storage errors.
        }
      } else if (typeof rawMode === 'string' && rawMode.trim().length > 0) {
        const lower = rawMode.trim().toLowerCase();
        const uiMode: VoiceMode =
          lower === 'online_gradium' || lower === 'online' || rawProvider === 'online_gradium'
            ? 'online'
            : 'offline';
        setVoiceMode(uiMode);
      }
      const speakingVal =
        typeof fields.voice_speaking === 'boolean'
          ? fields.voice_speaking
          : typeof fields.speaking === 'boolean'
            ? fields.speaking
            : undefined;
      if (speakingVal !== undefined) {
        setVoiceSpeaking(speakingVal);
      }
    },
    [],
  );

  const applyPersonaAndTierFields = useCallback(
    (fields: {
      spicy_mode?: boolean;
      spicy?: boolean;
      active_tier?: string;
      routed_tier?: string;
    }) => {
      const spicyVal =
        typeof fields.spicy_mode === 'boolean'
          ? fields.spicy_mode
          : typeof fields.spicy === 'boolean'
            ? fields.spicy
            : undefined;
      if (spicyVal !== undefined) {
        setSpicyMode(spicyVal);
        try {
          window.localStorage.setItem(SPICY_MODE_STORAGE_KEY, String(spicyVal));
        } catch {
          // Ignore storage errors.
        }
      }
      const rawTier = fields.active_tier ?? fields.routed_tier;
      if (rawTier === '8B' || rawTier === '2B') {
        setActiveTier(rawTier);
      }
    },
    [],
  );

  const applyResearchFields = useCallback(
    (fields: {
      online_research_enabled?: boolean;
      enabled?: boolean;
      tavily_configured?: boolean;
      configured?: boolean;
    }) => {
      const enabledVal =
        typeof fields.online_research_enabled === 'boolean'
          ? fields.online_research_enabled
          : typeof fields.enabled === 'boolean'
            ? fields.enabled
            : undefined;
      if (enabledVal !== undefined) {
        setOnlineResearchEnabled(enabledVal);
      }
      const confVal =
        typeof fields.tavily_configured === 'boolean'
          ? fields.tavily_configured
          : typeof fields.configured === 'boolean'
            ? fields.configured
            : undefined;
      if (confVal !== undefined) {
        setTavilyConfigured(confVal);
      }
    },
    [],
  );

  const applyCompareFields = useCallback(
    (fields: {
      compare_mode?: boolean;
      trained_available?: boolean;
      trained_fallback_to_base?: boolean;
      comparison?: CompareResult | null;
      compare_scoreboard?: CompareScoreboard | null;
      compare_status?: CompareStatus | null;
      cleared?: boolean;
    }) => {
      const status = fields.compare_status;
      const enabledVal =
        typeof fields.compare_mode === 'boolean'
          ? fields.compare_mode
          : typeof status?.enabled === 'boolean'
            ? status.enabled
            : undefined;
      if (enabledVal !== undefined) {
        compareEnabledRef.current = enabledVal;
        setCompareEnabledState(enabledVal);
        try {
          window.localStorage.setItem(COMPARE_ENABLED_STORAGE_KEY, String(enabledVal));
        } catch {
          // Ignore storage errors.
        }
      }

      const trainedAvail =
        typeof fields.trained_available === 'boolean'
          ? fields.trained_available
          : typeof status?.trained_available === 'boolean'
            ? status.trained_available
            : undefined;
      if (trainedAvail !== undefined) {
        setTrainedAvailable(trainedAvail);
      }

      const fallbackVal =
        typeof fields.trained_fallback_to_base === 'boolean'
          ? fields.trained_fallback_to_base
          : typeof status?.trained_fallback_to_base === 'boolean'
            ? status.trained_fallback_to_base
            : undefined;
      if (fallbackVal !== undefined) {
        setTrainedFallbackToBase(fallbackVal);
      }

      if (fields.cleared === true) {
        setLastComparison(null);
      } else if (fields.comparison) {
        setLastComparison(fields.comparison);
      } else if (status?.last_comparison) {
        setLastComparison(status.last_comparison);
      }

      const sb = fields.compare_scoreboard ?? status?.scoreboard;
      if (sb && typeof sb.rounds === 'number') {
        setCompareScoreboard(sb);
        if (sb.rounds === 0) {
          localCompareRoundsRef.current = [];
        }
      }
    },
    [],
  );

  const applyEvent = useCallback(
    (event: PlovWsEvent) => {
      applyVoiceFields(event);
      applyPersonaAndTierFields(event);
      applyCompareFields(event);
      if (event.type === 'research') {
        applyResearchFields(event);
        return;
      }
      if (
        typeof event.online_research_enabled === 'boolean' ||
        typeof event.tavily_configured === 'boolean'
      ) {
        applyResearchFields({
          online_research_enabled: event.online_research_enabled,
          tavily_configured: event.tavily_configured,
        });
      }
      if (event.type === 'voice' || event.type === 'persona' || event.type === 'compare_mode') {
        return;
      }
      const nextTeach = parseTeachSession(event);
      if (nextTeach !== undefined) {
        setTeach(nextTeach);
      }
      if (event.type === 'draw_mode') {
        if (event.draw_mode) {
          setDrawStatus((prev) => ({
            draw_mode: event.draw_mode ?? prev?.draw_mode ?? 'auto',
            f13_base_url: prev?.f13_base_url ?? 'https://api.f13.com',
            f13_configured: event.f13_configured ?? prev?.f13_configured ?? false,
            f13_live_ready: event.f13_live_ready ?? prev?.f13_live_ready ?? false,
            f13_key_status: event.f13_key_status ?? prev?.f13_key_status ?? 'missing',
            f13_detail: event.f13_detail ?? prev?.f13_detail ?? '',
            avg_f13_ttfs_ms: prev?.avg_f13_ttfs_ms ?? null,
            avg_local_ttfs_ms: prev?.avg_local_ttfs_ms ?? null,
          }));
        }
        return;
      }
      if (event.type === 'draw_start') {
        setActiveDrawing(null);
        setDrawingPartialSvg(null);
        setDrawingFallbackReason(event.f13_fallback_reason ?? null);
        setDrawingStreaming(true);
        setDrawingStrokeCount(0);
        setBusy(true);
        setBeamMode(compareModeRef.current);
        setAction('DRAWING');
        if (event.prompt) {
          lastPromptRef.current = event.prompt;
          setLastPrompt(event.prompt);
        }
        return;
      }
      if (event.type === 'draw_stroke') {
        setDrawingStreaming(true);
        setDrawingStrokeCount((prev) =>
          typeof event.stroke_index === 'number' ? Math.max(prev, event.stroke_index + 1) : prev + 1,
        );
        if (typeof event.partial_svg === 'string' && event.partial_svg.includes('<svg')) {
          setDrawingPartialSvg(event.partial_svg);
        }
        if (event.f13_fallback_reason) {
          setDrawingFallbackReason(event.f13_fallback_reason);
        }
        return;
      }
      if (event.type === 'draw_complete' && event.drawing) {
        setDrawingStreaming(false);
        setDrawingPartialSvg(null);
        setDrawingFallbackReason(event.drawing.f13_fallback_reason ?? event.f13_fallback_reason ?? null);
        setActiveDrawing(event.drawing);
        setHighlightedPartId(event.drawing.parts?.[0]?.id ?? null);
        setBusy(false);
        setBeamMode('done');
        setAction('DRAW');
        if (event.speech) setSpeech(event.speech);
        if (typeof event.latency_ms === 'number') setLatencyMs(Math.round(event.latency_ms));
        setSourceMode(event.drawing.source_mode === 'online' ? 'online' : 'offline');
        setSourceLabel(event.drawing.source_label || 'Offline · Local DSL');
        setLastCloudBytes(event.drawing.bytes_sent_cloud ?? 0);
        scheduleIdleSettle(2400);
        return;
      }
      if (event.type === 'draw_highlight') {
        setHighlightedPartId(event.part_id ?? null);
        if (event.part_narration) {
          setSpeech(event.part_narration);
        }
        if (event.target_rect !== undefined) {
          setTargetRect(event.target_rect);
        }
        return;
      }
      if (event.type === 'draw_clear') {
        setActiveDrawing(null);
        setDrawingPartialSvg(null);
        setDrawingFallbackReason(null);
        setDrawingStreaming(false);
        setHighlightedPartId(null);
        return;
      }
      if (event.type === 'voice_listening') {
        const isListening = Boolean(event.listening);
        listeningRef.current = isListening;
        setVoiceListening(isListening);
        if (typeof event.transcript === 'string') {
          setVoiceTranscript(event.transcript);
        }
        if (typeof event.speech === 'string' && event.speech.trim().length > 0) {
          setSpeech(event.speech);
        }
        return;
      }
      // Demo preview events animate the beam/avatar visually without locking out user input.
      if (event.demo === true) {
        setSleeping(false);
        setBusy(false);
      } else if (event.state === 'sleeping') {
        setSleeping(true);
        setBusy(false);
      } else if (event.state === 'working') {
        setSleeping(false);
        setBusy(true);
      } else if (event.state === 'default') {
        setSleeping(false);
        setBusy(false);
      }

      const resolvedSpeech = resolveDisplaySpeech(event.action, event.speech, event.text);
      if (resolvedSpeech) {
        setSpeech(resolvedSpeech);
      }
      if (typeof event.action === 'string' && event.action.trim().length > 0) {
        const rawAct = event.action.trim();
        setAction(rawAct === 'compare_preview' ? 'BASE vs BIP' : rawAct.toUpperCase());
      }
      if (typeof event.latency_ms === 'number' && Number.isFinite(event.latency_ms)) {
        setLatencyMs(Math.round(event.latency_ms));
      }
      if (typeof event.model === 'string' && event.model.trim().length > 0) {
        setModelName(event.model);
      }
      if (event.target_rect !== undefined) {
        setTargetRect(event.target_rect);
      }
      if (typeof event.prompt === 'string' && event.prompt.trim().length > 0) {
        lastPromptRef.current = event.prompt.trim();
        setLastPrompt(event.prompt.trim());
      }
      if (event.source_mode === 'online' || event.online_search === true) {
        setSourceMode('online');
        setSourceLabel(event.source_label || 'Online · Tavily');
        if (Array.isArray(event.search_sources)) {
          setSearchSources(event.search_sources);
        }
        setLastCloudBytes(typeof event.bytes_sent_cloud === 'number' ? event.bytes_sent_cloud : 0);
      } else if (event.source_mode === 'offline' || event.type === 'result') {
        setSourceMode('offline');
        setSourceLabel(event.source_label || 'Offline · Local');
        setSearchSources([]);
        setLastCloudBytes(0);
      }

      const isConfirmationHold =
        event.risk === 'high' ||
        event.risk === 'high_2fa' ||
        event.requires_confirmation === true ||
        event.needs_confirmation === true ||
        event.action === 'confirm_required' ||
        event.action === 'confirm_2fa' ||
        (event.beam === 'alert' && event.action !== 'error' && event.demo !== true);

      if (isConfirmationHold) {
        setBusy(false);
        setPendingApproval(null);
        setBeamMode('alert');
        recordLocalSample(event.latency_ms ?? 194, true);
        setPendingConfirmation({
          prompt: event.prompt ?? lastPromptRef.current,
          action: event.action ?? '2FA_HOLD',
          reason:
            resolvedSpeech ??
            'High-risk action intercepted. Verify via Vonage 2FA to proceed.',
        });
        return;
      }

      if (event.requires_approval === true && event.action_id) {
        setBusy(false);
        setPendingConfirmation(null);
        setPendingApproval({
          actionId: event.action_id,
          action: event.action ?? 'click',
          targetLabel: event.target_label ?? '',
          app: event.app ?? 'Active App',
          speech: resolvedSpeech ?? 'Ready to press target.',
          requiresConfirmation: Boolean(event.requires_confirmation),
        });
      } else if (
        event.type === 'result' ||
        event.beam === 'done' ||
        event.beam === 'idle' ||
        event.action === 'cancelled'
      ) {
        setPendingApproval(null);
      }

      if (event.beam === 'alert') {
        setBusy(false);
        setBeamMode('alert');
        return;
      }

      if (event.beam) {
        const nextVisual = resolveVisualBeam(
          event.beam,
          compareModeRef.current,
          event.model,
          event.mode,
        );
        setBeamMode(nextVisual);
        if (nextVisual === 'done') {
          setBusy(false);
          setPendingConfirmation(null);
          scheduleIdleSettle(2100);
        } else if (nextVisual === 'idle') {
          setBusy(false);
        }
      }
    },
    [applyPersonaAndTierFields, applyResearchFields, applyVoiceFields, recordLocalSample, scheduleIdleSettle],
  );

  const refreshStats = useCallback(async () => {
    try {
      const controller = new AbortController();
      const timeout = window.setTimeout(() => controller.abort(), 1400);
      const res = await fetch(`${ENGINE_HTTP_BASE}/api/stats`, {
        signal: controller.signal,
      });
      window.clearTimeout(timeout);
      if (res.ok) {
        const data = (await res.json()) as Record<string, unknown>;
        setStats(parseEngineStats(data, samplesRef.current, blockedCountRef.current));
        return;
      }
    } catch {
      // Engine offline or /api/stats not mounted yet — keep local fallback.
    }
    setStats((prev) => (prev.liveFromEngine ? buildFallbackStats() : prev));
  }, [buildFallbackStats]);

  // Poll ClickHouse chDB stats (`GET /api/stats`) with graceful local fallback
  useEffect(() => {
    let disposed = false;

    const pollStats = async () => {
      if (disposed) return;
      await refreshStats();
    };

    void pollStats();
    const timer = window.setInterval(() => {
      void pollStats();
    }, 4000);

    return () => {
      disposed = true;
      window.clearInterval(timer);
    };
  }, [refreshStats]);

  useEffect(() => {
    let disposed = false;
    let socket: WebSocket | null = null;
    let reconnectTimer: number | null = null;
    let attempt = 0;

    const checkHealth = async () => {
      try {
        const controller = new AbortController();
        const timeout = window.setTimeout(() => controller.abort(), 1400);
        const res = await fetch(`${ENGINE_HTTP_BASE}/api/health`, {
          signal: controller.signal,
        });
        window.clearTimeout(timeout);
        if (!disposed && res.ok) {
          const data = (await res.json()) as {
            model?: string;
            llama_model?: string;
            voice_enabled?: boolean;
            voice_mode?: string;
            voice_provider?: string;
            voice_online_configured?: boolean;
            voice_speaking?: boolean;
            spicy_mode?: boolean;
            active_tier?: string;
            online_research_enabled?: boolean;
            tavily_configured?: boolean;
            compare_mode?: boolean;
            trained_available?: boolean;
            trained_fallback_to_base?: boolean;
            compare_scoreboard?: CompareScoreboard | null;
            compare_status?: CompareStatus | null;
            f13_draw?: DrawStatusInfo | null;
          };
          const resolvedModel = data.model ?? data.llama_model;
          if (resolvedModel) setModelName(resolvedModel);
          applyVoiceFields(data);
          applyPersonaAndTierFields(data);
          applyResearchFields({
            online_research_enabled: data.online_research_enabled,
            tavily_configured: data.tavily_configured,
          });
          applyCompareFields(data);
          if (data.f13_draw) setDrawStatus(data.f13_draw);
        }
      } catch {
        // Local engine offline — interactive preview fallback remains active.
      }
    };

    const connectWs = () => {
      if (disposed) return;
      try {
        socket = new WebSocket(ENGINE_WS_URL);
      } catch {
        scheduleReconnect();
        return;
      }

      socket.onopen = () => {
        if (disposed) return;
        attempt = 0;
        setConnected(true);
        void checkHealth();
      };

      socket.onmessage = (msg) => {
        if (disposed) return;
        try {
          const payload = JSON.parse(String(msg.data)) as PlovWsEvent;
          applyEvent(payload);
        } catch {
          // Ignore non-JSON frames.
        }
      };

      socket.onclose = () => {
        if (disposed) return;
        setConnected(false);
        scheduleReconnect();
      };

      socket.onerror = () => {
        socket?.close();
      };
    };

    const scheduleReconnect = () => {
      if (disposed) return;
      attempt += 1;
      const delay = Math.min(10000, 1500 * Math.pow(1.4, Math.min(attempt, 5)));
      reconnectTimer = window.setTimeout(connectWs, delay);
    };

    connectWs();
    void checkHealth();

    return () => {
      disposed = true;
      clearTimers();
      if (reconnectTimer !== null) window.clearTimeout(reconnectTimer);
      socket?.close();
    };
  }, [applyCompareFields, applyEvent, applyPersonaAndTierFields, applyResearchFields, applyVoiceFields, clearTimers]);

  const syncVoiceEndpoint = useCallback(async (nextMode: VoiceMode, nextMuted: boolean) => {
    try {
      const controller = new AbortController();
      const timeout = window.setTimeout(() => controller.abort(), 1600);
      const res = await fetch(`${ENGINE_HTTP_BASE}/api/voice/mode`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          mode: nextMode === 'offline' ? 'offline_phonon' : 'online_gradium',
          enabled: !nextMuted,
        }),
        signal: controller.signal,
      });
      window.clearTimeout(timeout);
      if (res.ok) {
        const data = (await res.json()) as Record<string, unknown>;
        applyVoiceFields(data);
      }
    } catch {
      // Local fallback keeps Gradium mode responsive when offline.
    }
  }, [applyVoiceFields]);

  const toggleVoiceMode = useCallback(async () => {
    if (voiceMode === 'offline' && !voiceOnlineConfigured) {
      setVoiceMode('offline');
      await syncVoiceEndpoint('offline', voiceMuted);
      return;
    }
    const nextMode: VoiceMode = voiceMode === 'offline' ? 'online' : 'offline';
    setVoiceMode(nextMode);
    try {
      window.localStorage.setItem(VOICE_MODE_STORAGE_KEY, nextMode);
    } catch {
      // Ignore storage errors.
    }
    await syncVoiceEndpoint(nextMode, voiceMuted);
  }, [syncVoiceEndpoint, voiceMode, voiceMuted, voiceOnlineConfigured]);

  const toggleVoiceMute = useCallback(async () => {
    const nextMuted = !voiceMuted;
    setVoiceMuted(nextMuted);
    if (nextMuted) {
      setVoiceSpeaking(false);
    }
    try {
      window.localStorage.setItem(VOICE_MUTED_STORAGE_KEY, String(nextMuted));
    } catch {
      // Ignore storage errors.
    }
    try {
      const controller = new AbortController();
      const timeout = window.setTimeout(() => controller.abort(), 1600);
      const res = await fetch(`${ENGINE_HTTP_BASE}/api/voice/toggle`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ enabled: !nextMuted }),
        signal: controller.signal,
      });
      window.clearTimeout(timeout);
      if (res.ok) {
        const data = (await res.json()) as Record<string, unknown>;
        applyVoiceFields(data);
        return;
      }
    } catch {
      // Fall through to legacy /api/voice/mode sync when offline.
    }
    await syncVoiceEndpoint(voiceMode, nextMuted);
  }, [applyVoiceFields, syncVoiceEndpoint, voiceMode, voiceMuted]);

  const toggleSpicyMode = useCallback(async () => {
    const nextSpicy = !spicyMode;
    setSpicyMode(nextSpicy);
    try {
      window.localStorage.setItem(SPICY_MODE_STORAGE_KEY, String(nextSpicy));
    } catch {
      // Ignore storage errors.
    }
    try {
      const controller = new AbortController();
      const timeout = window.setTimeout(() => controller.abort(), 1600);
      const res = await fetch(`${ENGINE_HTTP_BASE}/api/persona/spicy`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ spicy_mode: nextSpicy }),
        signal: controller.signal,
      });
      window.clearTimeout(timeout);
      if (res.ok) {
        const data = (await res.json()) as Record<string, unknown>;
        applyPersonaAndTierFields(data);
      }
    } catch {
      // Keep local toggle responsive when offline.
    }
  }, [applyPersonaAndTierFields, spicyMode]);

  const toggleOnlineResearch = useCallback(async () => {
    const nextEnabled = !onlineResearchEnabled;
    setOnlineResearchEnabled(nextEnabled);
    try {
      const controller = new AbortController();
      const timeout = window.setTimeout(() => controller.abort(), 1600);
      const res = await fetch(`${ENGINE_HTTP_BASE}/api/research/mode`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ enabled: nextEnabled }),
        signal: controller.signal,
      });
      window.clearTimeout(timeout);
      if (res.ok) {
        const data = (await res.json()) as Record<string, unknown>;
        applyResearchFields(data);
        if (nextEnabled && data.configured === false) {
          setSpeech(
            'Online research is on, but there’s no TAVILY_API_KEY in the local .env yet. BIP stays offline until there is.',
          );
        }
      }
    } catch {
      // Offline preview keeps toggle responsive with zero outbound calls.
    }
  }, [applyResearchFields, onlineResearchEnabled]);

  const stopVoicePlayback = useCallback(async () => {
    streamAbortRef.current?.abort();
    streamAbortRef.current = null;
    setVoiceSpeaking(false);
    try {
      await fetch(`${ENGINE_HTTP_BASE}/api/voice/stop`, { method: 'POST' });
    } catch {
      // Best-effort barge-in stop.
    }
  }, []);

  const sendVoiceStreamTurn = useCallback(
    async (rawPrompt: string, speechEndEpochMs?: number) => {
      const prompt = rawPrompt.trim();
      if (!prompt) return;

      lastPromptRef.current = prompt;
      setLastPrompt(prompt);
      streamAbortRef.current?.abort();
      const controller = new AbortController();
      streamAbortRef.current = controller;

      clearTimers();
      setSleeping(false);
      setPendingConfirmation(null);
      setPendingApproval(null);
      setBusy(true);
      setSubmitting(true);
      setBeamMode('distil');
      setAction('VOICE STREAM');
      setSpeech(`“${prompt}”`);

      const startedAt = performance.now();
      try {
        const response = await fetch(`${ENGINE_HTTP_BASE}/api/voice/stream-turn`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
          body: JSON.stringify({
            prompt,
            include_screen: false,
            voice_enabled: !voiceMuted,
            play: true,
            stream: true,
            speech_end_epoch_ms: speechEndEpochMs ?? Date.now(),
          }),
          signal: controller.signal,
        });

        if (!response.ok || !response.body) {
          throw new Error(`Voice stream returned ${response.status}`);
        }

        setConnected(true);
        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = '';

        while (true) {
          const { done, value } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });
          const lines = buffer.split('\n');
          buffer = lines.pop() ?? '';

          for (const rawLine of lines) {
            const line = rawLine.trim();
            if (!line.startsWith('data:')) continue;
            const jsonText = line.slice(5).trim();
            if (!jsonText || jsonText === '[DONE]') continue;
            try {
              const evt = JSON.parse(jsonText) as {
                type?: string;
                text?: string;
                first_audio_ms?: number;
                total_llm_ms?: number;
                model?: string;
                error?: string;
              };
              if (evt.type === 'delta' && evt.text) {
                setSpeech(evt.text);
              } else if (evt.type === 'audio_started') {
                setVoiceSpeaking(true);
                if (typeof evt.first_audio_ms === 'number') {
                  setLatencyMs(Math.round(evt.first_audio_ms));
                }
              } else if (evt.type === 'done') {
                if (evt.text) setSpeech(evt.text);
                if (evt.model) setModelName(evt.model);
                const ms = Math.round(
                  evt.first_audio_ms ?? evt.total_llm_ms ?? performance.now() - startedAt,
                );
                setLatencyMs(ms);
                recordLocalSample(ms, false);
                setAction('ANSWER');
                setBeamMode('done');
                scheduleIdleSettle(2100);
              } else if (evt.type === 'error') {
                setBeamMode('alert');
                setAction('ERROR');
                setSpeech(evt.error ?? 'Local voice stream failed.');
              }
            } catch {
              // Ignore malformed SSE chunk.
            }
          }
        }
      } catch (err) {
        if ((err as Error)?.name !== 'AbortError') {
          setBeamMode('alert');
          setAction('ERROR');
          setSpeech('Voice needs the engine. Start it on :8765 and try again.');
        }
      } finally {
        setBusy(false);
        setSubmitting(false);
      }
    },
    [clearTimers, recordLocalSample, scheduleIdleSettle, voiceMuted],
  );

  const toggleVoiceTalk = useCallback(async () => {
    const cleanupAudio = () => {
      try {
        speechRecRef.current?.stop();
      } catch {
        // Ignore stop errors.
      }
      speechRecRef.current = null;
      if (micStreamRef.current) {
        for (const track of micStreamRef.current.getTracks()) track.stop();
        micStreamRef.current = null;
      }
      if (audioCtxRef.current) {
        void audioCtxRef.current.close();
        audioCtxRef.current = null;
      }
    };

    if (listeningRef.current) {
      const speechEndMs = Date.now();
      listeningRef.current = false;
      setVoiceListening(false);

      const capturedChunks = pcmChunksRef.current;
      const sampleRate = audioCtxRef.current?.sampleRate ?? 48000;
      pcmChunksRef.current = [];
      const fallbackText = latestTranscriptRef.current.trim();
      cleanupAudio();

      if (capturedChunks.length > 0) {
        setAction('TRANSCRIBING');
        setSpeech('Transcribing locally...');
        try {
          const wavBlob = encodeMono16kWav(capturedChunks, sampleRate);
          const res = await fetch(`${ENGINE_HTTP_BASE}/api/voice/transcribe`, {
            method: 'POST',
            headers: { 'Content-Type': 'audio/wav' },
            body: wavBlob,
          });
          if (res.ok) {
            const data = (await res.json()) as { ok?: boolean; text?: string };
            const text = (data.text ?? '').trim() || fallbackText;
            if (text) {
              setVoiceTranscript(text);
              await sendVoiceStreamTurn(text, speechEndMs);
              return;
            }
          }
        } catch {
          // Fall through to browser transcript if available.
        }
      }

      if (fallbackText) {
        await sendVoiceStreamTurn(fallbackText, speechEndMs);
      } else {
        setAction('READY');
        setSpeech('Didn’t catch that. Click the mic or hold ⌥Space and try again.');
      }
      return;
    }

    // Barge-in: immediately stop any active Phonon utterance before opening the mic.
    await stopVoicePlayback();
    latestTranscriptRef.current = '';
    setVoiceTranscript('');
    pcmChunksRef.current = [];

    if (navigator.mediaDevices?.getUserMedia) {
      try {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        micStreamRef.current = stream;
        const AudioCtx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
        const ctx = new AudioCtx();
        audioCtxRef.current = ctx;
        const source = ctx.createMediaStreamSource(stream);
        const processor = ctx.createScriptProcessor(4096, 1, 1);
        processor.onaudioprocess = (event) => {
          if (!listeningRef.current) return;
          const input = event.inputBuffer.getChannelData(0);
          pcmChunksRef.current.push(new Float32Array(input));
        };
        source.connect(processor);
        processor.connect(ctx.destination);

        listeningRef.current = true;
        setVoiceListening(true);
        setAction('LISTENING');
        setSpeech('Listening. Click the mic again to send.');
        return;
      } catch {
        cleanupAudio();
      }
    }

    // Fallback to browser SpeechRecognition if raw audio capture is blocked.
    const SpeechRecCtor =
      (window as unknown as { SpeechRecognition?: new () => BrowserSpeechRecognition }).SpeechRecognition ??
      (window as unknown as { webkitSpeechRecognition?: new () => BrowserSpeechRecognition }).webkitSpeechRecognition;

    if (SpeechRecCtor) {
      const rec = new SpeechRecCtor();
      rec.lang = 'en-US';
      rec.interimResults = true;
      rec.continuous = false;
      rec.onresult = (event) => {
        let combined = '';
        for (let i = 0; i < event.results.length; i += 1) {
          combined += event.results[i][0]?.transcript ?? '';
        }
        latestTranscriptRef.current = combined.trim();
        setVoiceTranscript(combined.trim());
        if (combined.trim()) setSpeech(combined.trim());
      };
      rec.onend = () => {
        if (!listeningRef.current) return;
        listeningRef.current = false;
        setVoiceListening(false);
        const text = latestTranscriptRef.current.trim();
        if (text) {
          void sendVoiceStreamTurn(text, Date.now());
        }
      };
      rec.onerror = () => {
        listeningRef.current = false;
        setVoiceListening(false);
        setSpeech('Microphone permission denied. Hold ⌥Space in the native app or allow Mic access.');
      };
      speechRecRef.current = rec;
      listeningRef.current = true;
      setVoiceListening(true);
      setAction('LISTENING');
      setSpeech('Listening.');
      rec.start();
      return;
    }

    setSpeech('Hold ⌥Space on your Mac to talk to BIP.');
  }, [sendVoiceStreamTurn, stopVoicePlayback]);

  const startVonage2FA = useCallback(async (): Promise<VonageStartResult> => {
    // Only the offline simulation's own hold uses the preview code. A hold the engine raised
    // needs a code the engine issues and checks; if the engine is gone, it stays blocked.
    if (pendingConfirmation?.preview) {
      return {
        requestId: `${LOCAL_PREVIEW_2FA_PREFIX}${Date.now()}`,
        channel: 'SMS / Offline Sim',
        maskedTarget: 'Vonage Verify v2 · Demo Gate',
        demoCode: OFFLINE_DEMO_2FA_PIN,
        liveFromEngine: false,
      };
    }

    const currentAction = pendingConfirmation?.action ?? 'HIGH_RISK';
    const currentPrompt = pendingConfirmation?.prompt ?? lastPromptRef.current;
    const currentReason = (pendingConfirmation?.reason || 'High-risk action').slice(0, 500);

    let res: Response;
    try {
      const controller = new AbortController();
      const timeout = window.setTimeout(() => controller.abort(), 4500);
      try {
        res = await fetch(`${ENGINE_HTTP_BASE}/api/2fa/start`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            action_id: `web-hold-${Date.now()}`,
            reason: currentReason,
            action: currentAction,
            prompt: currentPrompt,
            channel: 'sms',
          }),
          signal: controller.signal,
        });
      } finally {
        window.clearTimeout(timeout);
      }
    } catch {
      throw new Error(ENGINE_OFF_HOLD_MESSAGE);
    }

    const data = (await res.json().catch(() => ({}))) as Record<string, unknown>;
    const requestId = data.request_id ?? data.verification_id;
    if (!res.ok || typeof requestId !== 'string' || !requestId) {
      throw new Error('Couldn’t send a code. Try again, or cancel.');
    }
    const demoCode = [data.sandbox_hint, data.demo_code, data.mock_code].find(
      (value): value is string => typeof value === 'string' && /^\d{6}$/.test(value),
    );
    return {
      requestId,
      channel: String(data.channel ?? 'SMS'),
      maskedTarget: String(data.masked_phone ?? data.to ?? 'Vonage Verify v2'),
      demoCode,
      liveFromEngine: true,
    };
  }, [pendingConfirmation]);

  const setCompareMode = useCallback((mode: ModelCompareMode) => {
    setCompareModeState(mode);
    setBeamMode((current) => {
      if (current === 'distil' || current === 'base') {
        return mode;
      }
      return current;
    });
    setModelName(mode === 'base' ? 'Qwen3.5-2B · Base' : 'Qwen3.5-2B · Metal');
  }, []);

  const toggleCompareEnabled = useCallback(
    async (explicit?: boolean) => {
      const next = typeof explicit === 'boolean' ? explicit : !compareEnabledRef.current;
      compareEnabledRef.current = next;
      setCompareEnabledState(next);
      if (!next) {
        setLastComparison(null);
      }
      try {
        window.localStorage.setItem(COMPARE_ENABLED_STORAGE_KEY, String(next));
      } catch {
        // Ignore storage errors.
      }
      try {
        const controller = new AbortController();
        const timeout = window.setTimeout(() => controller.abort(), 2000);
        const res = await fetch(`${ENGINE_HTTP_BASE}/api/compare/toggle`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ enabled: next }),
          signal: controller.signal,
        });
        window.clearTimeout(timeout);
        if (res.ok) {
          const data = (await res.json()) as CompareStatus;
          applyCompareFields({ compare_status: data, cleared: !next });
        }
      } catch {
        // Keep local toggle responsive when engine is offline.
      }
    },
    [applyCompareFields],
  );

  const resetCompareScoreboard = useCallback(async () => {
    localCompareRoundsRef.current = [];
    setLastComparison(null);
    setCompareScoreboard({ ...EMPTY_COMPARE_SCOREBOARD });
    try {
      const controller = new AbortController();
      const timeout = window.setTimeout(() => controller.abort(), 2000);
      const res = await fetch(`${ENGINE_HTTP_BASE}/api/compare/reset`, {
        method: 'POST',
        signal: controller.signal,
      });
      window.clearTimeout(timeout);
      if (res.ok) {
        const data = (await res.json()) as CompareStatus;
        applyCompareFields({ compare_status: data, cleared: true });
      }
    } catch {
      // Local reset already applied.
    }
  }, [applyCompareFields]);

  const overrideCompareVerdict = useCallback(
    async (side: 'base' | 'bib', nextCorrect: boolean) => {
      const current = lastComparison;
      if (!current) return;

      const updated: CompareResult = {
        ...current,
        base: side === 'base' ? { ...current.base, correct: nextCorrect, verdict_source: 'user_override' } : current.base,
        bib: side === 'bib' ? { ...current.bib, correct: nextCorrect, verdict_source: 'user_override' } : current.bib,
      };
      setLastComparison(updated);
      localCompareRoundsRef.current = localCompareRoundsRef.current.map((item) =>
        item.round_id === updated.round_id ? updated : item,
      );
      if (localCompareRoundsRef.current.length > 0) {
        setCompareScoreboard(recomputeLocalScoreboard(localCompareRoundsRef.current));
      }

      try {
        const res = await fetch(`${ENGINE_HTTP_BASE}/api/compare/verdict`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            round_id: current.round_id,
            ...(side === 'base' ? { base_correct: nextCorrect } : { bib_correct: nextCorrect }),
          }),
        });
        if (res.ok) {
          const data = (await res.json()) as {
            comparison?: CompareResult;
            scoreboard?: CompareScoreboard;
          };
          applyCompareFields({
            comparison: data.comparison,
            compare_scoreboard: data.scoreboard,
          });
        }
      } catch {
        // Offline local override stays in place.
      }
    },
    [applyCompareFields, lastComparison],
  );

  const runComparePreview = useCallback(async () => {
    compareEnabledRef.current = true;
    setCompareEnabledState(true);
    setSubmitting(true);
    try {
      const controller = new AbortController();
      const timeout = window.setTimeout(() => controller.abort(), 3000);
      const res = await fetch(`${ENGINE_HTTP_BASE}/api/compare/preview`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ prompt: 'Export canvas as PNG', use_live_ax: true }),
        signal: controller.signal,
      });
      window.clearTimeout(timeout);
      if (res.ok) {
        const data = (await res.json()) as PlovCommandResponse;
        setConnected(true);
        applyCompareFields(data);
        if (data.speech) setSpeech(data.speech);
        if (typeof data.latency_ms === 'number') setLatencyMs(Math.round(data.latency_ms));
        setAction('COMPARE');
        setBeamMode('distil');
        return;
      }
    } catch {
      // Offline preview fallback below.
    } finally {
      setSubmitting(false);
    }

    const simRound: CompareResult = {
      round_id: `cmp_sim_${Date.now()}`,
      prompt: 'Export canvas as PNG',
      app: 'Workspace',
      trained_fallback_to_base: !trainedAvailable,
      preview: true,
      base: {
        side: 'base',
        label: 'Base Qwen3.5-2B',
        model: 'Qwen3.5-2B-Q4_K_M',
        action: 'click',
        target_id: 4,
        target_label: 'Cancel',
        target_rect: { x: 360, y: 320, w: 156, h: 38 },
        latency_ms: 342,
        correct: false,
        verdict_source: 'ground_truth',
        reason: "Picked 'Cancel' instead of 'Export PNG'",
      },
      bib: {
        side: 'bib',
        label: 'BIP (Distil)',
        model: 'BIP-Qwen3.5-2B-Distil',
        action: 'point',
        target_id: 12,
        target_label: 'Export PNG',
        target_rect: { x: 760, y: 320, w: 176, h: 38 },
        latency_ms: 184,
        correct: true,
        verdict_source: 'ground_truth',
        reason: "Hit expected target 'Export PNG'",
      },
    };
    localCompareRoundsRef.current = [...localCompareRoundsRef.current, simRound];
    setLastComparison(simRound);
    setCompareScoreboard(recomputeLocalScoreboard(localCompareRoundsRef.current));
    setAction('COMPARE');
    setLatencyMs(184);
    setSpeech("Base missed 'Cancel' (342 ms). BIP hit 'Export PNG' (184 ms).");
    setBeamMode('done');
    scheduleIdleSettle(2600);
  }, [applyCompareFields, scheduleIdleSettle, trainedAvailable]);

  const toggleSleep = useCallback(() => {
    setSleeping((prev) => {
      const next = !prev;
      if (next) {
        setBusy(false);
        setBeamMode('idle');
        setPendingConfirmation(null);
        setAction('SLEEPING');
        setSpeech('Resting quietly on your desktop. Tap or type to wake.');
      } else {
        setAction('READY');
        setSpeech('Awake and watching locally. Zero cloud calls.');
      }
      return next;
    });
  }, []);

  const sendCommand = useCallback(
    async (rawPrompt: string, options?: { confirmed?: boolean; twofaRequestId?: string }) => {
      const prompt = rawPrompt.trim();
      if (!prompt) return;

      lastPromptRef.current = prompt;
      setLastPrompt(prompt);
      const confirmed = Boolean(options?.confirmed);
      clearTimers();
      setRunCount((count) => count + 1);
      setSleeping(false);
      setPendingConfirmation(null);
      setPendingApproval(null);
      setBusy(true);
      setSubmitting(true);
      setBeamMode(compareModeRef.current);
      setAction(dryRun ? 'THINKING (DRY)' : 'THINKING');
      setSpeech('Reading your screen…');

      const startedAt = performance.now();

      try {
        const controller = new AbortController();
        const timeout = window.setTimeout(() => controller.abort(), 45000);
        let response: Response;
        try {
          response = await fetch(`${ENGINE_HTTP_BASE}/api/command`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              prompt,
              dry_run: dryRun,
              confirmed,
              twofa_request_id: options?.twofaRequestId,
              require_approval: !dryRun && !confirmed,
              online_research: onlineResearchEnabled,
              mode: compareModeRef.current,
              compare: compareEnabledRef.current,
            }),
            signal: controller.signal,
          });
        } finally {
          window.clearTimeout(timeout);
        }

        if (!response.ok) {
          let detail = `Engine returned ${response.status}`;
          try {
            const errJson = (await response.json()) as { detail?: string };
            if (errJson.detail) detail = errJson.detail;
          } catch {
            // Keep status message.
          }
          setConnected(true);
          setBusy(false);
          setBeamMode('alert');
          setAction('ERROR');
          setSpeech(detail);
          return;
        }

        setConnected(true);
        const data = (await response.json()) as PlovCommandResponse;
        const measuredMs =
          typeof data.latency_ms === 'number'
            ? Math.round(data.latency_ms)
            : Math.round(performance.now() - startedAt);

        setLatencyMs(measuredMs);
        if (data.model) setModelName(data.model);
        applyPersonaAndTierFields(data);
        applyCompareFields(data);
        if (data.drawing) {
          setDrawingStreaming(false);
          setDrawingPartialSvg(null);
          setDrawingFallbackReason(data.drawing.f13_fallback_reason ?? null);
          setActiveDrawing(data.drawing);
          setHighlightedPartId(data.drawing.parts?.[0]?.id ?? null);
        }
        const nextTeach = parseTeachSession(data);
        if (nextTeach !== undefined) setTeach(nextTeach);
        if (data.source_mode === 'online' || data.online_search === true) {
          setSourceMode('online');
          setSourceLabel(data.source_label || 'Online · Tavily');
          setSearchSources(Array.isArray(data.search_sources) ? data.search_sources : []);
          setLastCloudBytes(typeof data.bytes_sent_cloud === 'number' ? data.bytes_sent_cloud : 0);
        } else {
          setSourceMode('offline');
          setSourceLabel(data.source_label || 'Offline · Local');
          setSearchSources([]);
          setLastCloudBytes(0);
        }
        void refreshStats();

        const resolvedRect: TargetRect | null =
          data.target_rect ??
          (typeof data.x === 'number' && typeof data.y === 'number'
            ? { x: data.x, y: data.y }
            : null);
        setTargetRect(resolvedRect);

        const resolvedSpeech =
          resolveDisplaySpeech(data.action, data.speech, data.text) ??
          'Action completed locally.';

        const isHighRisk =
          (data.risk === 'high' ||
            data.risk === 'high_2fa' ||
            data.requires_confirmation === true ||
            data.needs_confirmation === true ||
            data.action === 'confirm_required' ||
            data.action === 'confirm_2fa' ||
            data.beam === 'alert') &&
          !confirmed;

        recordLocalSample(measuredMs, isHighRisk);

        if (isHighRisk) {
          setBusy(false);
          setBeamMode('alert');
          setBlockedHighRiskCount((count) => count + 1);
          setAction('2FA HOLD');
          setSpeech(resolvedSpeech);
          setPendingConfirmation({
            prompt,
            action: data.action ?? 'HIGH_RISK',
            reason: resolvedSpeech,
          });
          return;
        }

        if (data.requires_approval && data.action_id) {
          setBusy(false);
          setBeamMode(compareModeRef.current);
          setAction((data.action ?? 'APPROVAL').toUpperCase());
          setSpeech(resolvedSpeech);
          setPendingApproval({
            actionId: data.action_id,
            action: data.action ?? 'click',
            targetLabel: data.target_label ?? '',
            app: data.app ?? 'Active App',
            speech: resolvedSpeech,
            requiresConfirmation: Boolean(data.requires_confirmation),
          });
          return;
        }

        if (data.drawing) {
          setActiveDrawing(data.drawing);
          setDrawingStreaming(false);
          setHighlightedPartId(data.drawing.parts?.[0]?.id ?? null);
        }

        setBusy(false);
        setAction((data.action ?? (dryRun ? 'DRY_RUN' : 'DONE')).toUpperCase());
        setSpeech(resolvedSpeech);
        setBeamMode('done');
        scheduleIdleSettle(2100);
        return;
      } catch {
        // Engine truly unreachable — fall back gracefully to local interactive simulation.
        setConnected(false);
      } finally {
        setSubmitting(false);
      }

      // Graceful local interactive simulation fallback (preview always feels alive!)
      const sim = buildSimulatedResult(prompt, compareModeRef.current, dryRun, confirmed);
      const visualThinkDelay = compareModeRef.current === 'base' ? 900 : 680;

      simTimerRef.current = window.setTimeout(() => {
        simTimerRef.current = null;
        setLatencyMs(sim.latencyMs);
        setModelName(sim.model);
        setTargetRect(sim.targetRect);
        setBusy(false);
        recordLocalSample(sim.latencyMs, sim.risk === 'high');

        if (sim.risk === 'high') {
          setBeamMode('alert');
          setBlockedHighRiskCount((count) => count + 1);
          setAction('2FA HOLD');
          setSpeech(sim.speech);
          setPendingConfirmation({
            prompt,
            action: sim.action,
            reason: sim.speech,
            preview: true,
          });
          return;
        }

        setAction(sim.action);
        setSpeech(sim.speech);
        if (compareEnabledRef.current) {
          const simComp: CompareResult = {
            round_id: `cmp_sim_${Date.now()}`,
            prompt,
            app: 'Desktop',
            trained_fallback_to_base: !trainedAvailable,
            base: {
              side: 'base',
              label: 'Base Qwen3.5-2B',
              model: 'Qwen3.5-2B-Q4_K_M',
              action: 'click',
              target_id: 1,
              target_label: 'Cancel',
              target_rect: {
                x: Math.max(80, sim.targetRect.x - 240),
                y: sim.targetRect.y,
                w: 120,
                h: 36,
              },
              latency_ms: sim.latencyMs + 148,
              correct: false,
              verdict_source: 'auto_ax',
              reason: 'Base picked wrong nearby control',
            },
            bib: {
              side: 'bib',
              label: 'BIP (Distil)',
              model: 'BIP-Qwen3.5-2B-Distil',
              action: sim.action.toLowerCase(),
              target_id: 2,
              target_label: prompt.slice(0, 32),
              target_rect: sim.targetRect,
              latency_ms: sim.latencyMs,
              correct: true,
              verdict_source: 'auto_ax',
              reason: 'BIP locked exact target',
            },
          };
          localCompareRoundsRef.current = [...localCompareRoundsRef.current, simComp];
          setLastComparison(simComp);
          setCompareScoreboard(recomputeLocalScoreboard(localCompareRoundsRef.current));
        }
        setBeamMode('done');
        scheduleIdleSettle(2200);
      }, visualThinkDelay);
    },
    [applyCompareFields, applyPersonaAndTierFields, clearTimers, dryRun, onlineResearchEnabled, recordLocalSample, refreshStats, scheduleIdleSettle, trainedAvailable],
  );

  const approvePendingAction = useCallback(async () => {
    if (!pendingApproval || submitting) return;
    const { actionId } = pendingApproval;
    setSubmitting(true);
    setBusy(true);
    try {
      const res = await fetch(`${ENGINE_HTTP_BASE}/api/actions/${actionId}/approve`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ confirmed: true }),
      });
      if (res.ok) {
        const data = (await res.json()) as PlovCommandResponse;
        setPendingApproval(null);
        setAction((data.action ?? 'EXECUTED').toUpperCase());
        setSpeech(data.speech || 'Executed via AXPress.');
        setBeamMode(data.executed === false ? 'alert' : 'done');
        scheduleIdleSettle(2100);
      }
    } finally {
      setBusy(false);
      setSubmitting(false);
    }
  }, [pendingApproval, scheduleIdleSettle, submitting]);

  const cancelPendingAction = useCallback(async () => {
    if (!pendingApproval) return;
    const { actionId } = pendingApproval;
    setPendingApproval(null);
    setBusy(false);
    setBeamMode('idle');
    setAction('CANCELLED');
    setSpeech('Action cancelled.');
    try {
      await fetch(`${ENGINE_HTTP_BASE}/api/actions/${actionId}/cancel`, {
        method: 'POST',
      });
    } catch {
      // Best-effort cancel.
    }
  }, [pendingApproval]);

  const confirmPending = useCallback(async () => {
    if (!pendingConfirmation) return;
    await sendCommand(pendingConfirmation.prompt, { confirmed: true });
  }, [pendingConfirmation, sendCommand]);

  const verifyVonage2FA = useCallback(
    async (
      requestId: string,
      rawCode: string,
      _demoCode?: string,
    ): Promise<VonageVerifyResult> => {
      const code = rawCode.replace(/\s+/g, '').trim();
      if (!/^\d{6}$/.test(code)) {
        return { ok: false, error: 'The code has 6 digits.' };
      }
      const pending = pendingConfirmation;
      if (!pending) {
        return { ok: false, error: 'Nothing is waiting for a code.' };
      }

      // The offline simulation's own hold: checked here, and releasing it runs nothing, so the
      // public preview code can never push a real command through.
      if (pending.preview) {
        if (!previewCodeReleases(pending, requestId, code)) {
          return { ok: false, error: `That code doesn’t match. In preview it’s ${OFFLINE_DEMO_2FA_PIN}.` };
        }
        setPendingConfirmation(null);
        setBusy(false);
        setBeamMode('done');
        setAction('PREVIEW');
        setSpeech('Verified. This is the preview, so nothing ran.');
        scheduleIdleSettle(2100);
        return { ok: true };
      }

      // A hold the engine raised: only the engine's verdict releases it. No local fallback.
      let res: Response;
      try {
        const controller = new AbortController();
        const timeout = window.setTimeout(() => controller.abort(), 4500);
        try {
          res = await fetch(`${ENGINE_HTTP_BASE}/api/2fa/verify`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ request_id: requestId, code }),
            signal: controller.signal,
          });
        } finally {
          window.clearTimeout(timeout);
        }
      } catch {
        return { ok: false, error: ENGINE_OFF_HOLD_MESSAGE };
      }

      const data = (await res.json().catch(() => ({}))) as Record<string, unknown>;
      if (res.ok && data.verified === true) {
        await sendCommand(pending.prompt, { confirmed: true, twofaRequestId: requestId });
        return { ok: true };
      }
      const message = [data.message, data.detail, data.error].find(
        (value): value is string => typeof value === 'string' && value.length > 0,
      );
      return { ok: false, error: message ?? 'That code doesn’t match.' };
    },
    [pendingConfirmation, scheduleIdleSettle, sendCommand],
  );

  const cancelPending = useCallback(() => {
    setPendingConfirmation(null);
    setBusy(false);
    setBeamMode('idle');
    setAction('CANCELLED');
    setSpeech('Left it alone. Nothing changed.');
    // Tell the engine too, so every other screen surface (the Windows Tk overlay, the native
    // Mac overlay) drops its red freeze: the cancel endpoint broadcasts beam=idle for any id.
    void fetch(`${ENGINE_HTTP_BASE}/api/actions/confirmation/cancel`, { method: 'POST' }).catch(() => {});
  }, []);

  const requestDrawing = useCallback(
    async (
      rawPrompt: string,
      options?: { mode?: 'auto' | 'f13' | 'local'; walkthrough?: boolean },
    ) => {
      const prompt = rawPrompt.trim();
      if (!prompt) return;
      lastPromptRef.current = prompt;
      setLastPrompt(prompt);
      setDrawingStreaming(true);
      setDrawingStrokeCount(0);
      setBusy(true);
      setBeamMode(compareModeRef.current);
      setAction('DRAWING');
      setSpeech('Sketching an interactive diagram…');
      try {
        const res = await fetch(`${ENGINE_HTTP_BASE}/api/draw`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            prompt,
            mode: options?.mode,
            walkthrough: Boolean(options?.walkthrough),
          }),
        });
        if (res.ok) {
          const data = (await res.json()) as PlovCommandResponse;
          if (data.drawing) {
            setActiveDrawing(data.drawing);
            setHighlightedPartId(data.drawing.parts?.[0]?.id ?? null);
            setLatencyMs(Math.round(data.drawing.total_ms));
            setSourceMode(data.drawing.source_mode === 'online' ? 'online' : 'offline');
            setSourceLabel(data.drawing.source_label);
            setLastCloudBytes(data.drawing.bytes_sent_cloud ?? 0);
          }
          setDrawingStreaming(false);
          setBusy(false);
          setAction('DRAW');
          setSpeech(data.speech || data.drawing?.summary || 'Interactive drawing ready.');
          setBeamMode('done');
          scheduleIdleSettle(2400);
          return;
        }
      } catch {
        // Offline standalone preview fallback
      }
      const preview = matchOfflinePreviewDrawing(prompt);
      setActiveDrawing(preview);
      setHighlightedPartId(preview.parts[0]?.id ?? null);
      setDrawingStreaming(false);
      setBusy(false);
      setAction('DRAW');
      setLatencyMs(preview.total_ms);
      setSpeech(preview.summary);
      setBeamMode('done');
      scheduleIdleSettle(2400);
    },
    [scheduleIdleSettle],
  );

  const highlightDrawingPart = useCallback(
    async (partId: string | null, speak = false) => {
      setHighlightedPartId(partId);
      const localPart = activeDrawing?.parts?.find((p) => p.id === partId);
      if (localPart?.narration) {
        setSpeech(localPart.narration);
      }
      try {
        await fetch(`${ENGINE_HTTP_BASE}/api/draw/highlight`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ part_id: partId, speak }),
        });
      } catch {
        // Offline standalone preview keeps local highlight active.
      }
    },
    [activeDrawing?.parts],
  );

  const clearDrawing = useCallback(async () => {
    setActiveDrawing(null);
    setDrawingStreaming(false);
    setHighlightedPartId(null);
    try {
      await fetch(`${ENGINE_HTTP_BASE}/api/draw/clear`, { method: 'POST' });
    } catch {
      // Ignore offline clear error.
    }
  }, []);

  const setDrawMode = useCallback(async (mode: 'auto' | 'f13' | 'local') => {
    setDrawStatus((prev) =>
      prev
        ? { ...prev, draw_mode: mode }
        : {
            draw_mode: mode,
            f13_base_url: 'https://api.f13.com',
            f13_configured: false,
            f13_live_ready: false,
            f13_key_status: 'missing',
            f13_detail: '',
            avg_f13_ttfs_ms: null,
            avg_local_ttfs_ms: null,
          },
    );
    try {
      const res = await fetch(`${ENGINE_HTTP_BASE}/api/draw/mode`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ mode }),
      });
      if (res.ok) {
        const status = (await res.json()) as DrawStatusInfo;
        setDrawStatus(status);
      }
    } catch {
      // Keep local selection responsive offline.
    }
  }, []);

  const avatarState: BuddyActivityState =
    submitting || busy ? 'working' : sleeping ? 'sleeping' : 'default';

  return {
    connected,
    avatarState,
    beamMode,
    compareMode,
    dryRun,
    speech,
    action,
    latencyMs,
    modelName,
    targetRect,
    pendingApproval,
    pendingConfirmation,
    blockedHighRiskCount,
    runCount,
    busy,
    submitting,
    sleeping,
    stats,
    voiceMode,
    voiceMuted,
    voiceSpeaking,
    voiceListening,
    voiceTranscript,
    lastPrompt,
    voiceProvider,
    voiceOnlineConfigured,
    spicyMode,
    activeTier,
    teach,
    onlineResearchEnabled,
    tavilyConfigured,
    sourceMode,
    sourceLabel,
    searchSources,
    lastCloudBytes,
    compareEnabled,
    trainedAvailable,
    trainedFallbackToBase,
    lastComparison,
    compareScoreboard,
    activeDrawing,
    drawingStreaming,
    drawingStrokeCount,
    drawingPartialSvg,
    drawingFallbackReason,
    highlightedPartId,
    drawStatus,
    requestDrawing,
    highlightDrawingPart,
    clearDrawing,
    setDrawMode,
    setCompareMode,
    toggleCompareEnabled,
    resetCompareScoreboard,
    overrideCompareVerdict,
    runComparePreview,
    setDryRun,
    toggleSleep,
    toggleVoiceMode,
    toggleVoiceMute,
    toggleSpicyMode,
    toggleOnlineResearch,
    toggleVoiceTalk,
    stopVoicePlayback,
    sendVoiceStreamTurn,
    startVonage2FA,
    verifyVonage2FA,
    sendCommand,
    approvePendingAction,
    cancelPendingAction,
    confirmPending,
    cancelPending,
    injectOverlayEvent: applyEvent,
  };
}
