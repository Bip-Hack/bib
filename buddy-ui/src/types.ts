import type {
  DrawStatusInfo,
  DrawingPartMeta,
  InteractiveDrawing,
} from './f13/interactiveDrawing';

/** Engine activity state on the wire (`state` in ws events). */
export type BuddyActivityState = 'default' | 'working' | 'sleeping';

export type EngineBeamState = 'idle' | 'active' | 'base' | 'alert' | 'done';

/** Visual beam state combines engine beam with Distil vs Base compare mode. */
export type VisualBeamMode = 'idle' | 'distil' | 'base' | 'alert' | 'done';

export type ModelCompareMode = 'distil' | 'base';

/** Gradium hybrid voice pipeline mode (`Offline Phonon` vs `Online Realtime`). */
export type VoiceMode = 'offline' | 'online';

export interface AppUsageStat {
  appName: string;
  actions: number;
  actionsToday: number;
  avgMs: number;
  successRate: number;
  sharePct: number;
  topAction: string;
}

export interface RecentActionItem {
  ts: string;
  appName: string;
  prompt: string;
  action: string;
  totalMs: number;
  success: boolean;
  bytesSentCloud: number;
  online: boolean;
}

export interface ResearchSource {
  title: string;
  url: string;
  domain: string;
  snippet?: string;
}

export interface ClickHouseStats {
  p50Ms: number;
  cloudMs: number;
  speedupX: number;
  cloudBytes: number;
  blockedHighRisk: number;
  totalQueries: number;
  actionsToday: number;
  secondsSavedToday: number;
  minutesSavedToday: number;
  savedSummary: string;
  onlineActions: number;
  offlineActions: number;
  topApps: AppUsageStat[];
  recentActions: RecentActionItem[];
  engine: string;
  liveFromEngine: boolean;
}

export interface VonageStartResult {
  requestId: string;
  channel: string;
  maskedTarget: string;
  demoCode?: string;
  liveFromEngine: boolean;
}

export interface VonageVerifyResult {
  ok: boolean;
  error?: string;
}

export interface TargetRect {
  x: number;
  y: number;
  w?: number;
  h?: number;
  width?: number;
  height?: number;
}

export interface CompareSideResult {
  side: 'base' | 'bib';
  label: string;
  model: string;
  action: string;
  target_id?: number | null;
  target_label: string;
  target_rect?: TargetRect | null;
  latency_ms: number;
  correct: boolean;
  verdict_source?: string;
  reason?: string;
  risk?: string;
  text?: string | null;
  keys?: string | null;
  query?: string | null;
  error?: string | null;
}

export interface CompareResult {
  round_id: string;
  prompt: string;
  app?: string;
  trained_fallback_to_base?: boolean;
  preview?: boolean;
  base: CompareSideResult;
  bib: CompareSideResult;
  timestamp?: string;
}

export interface CompareScoreboard {
  rounds: number;
  base_correct: number;
  base_incorrect: number;
  bib_correct: number;
  bib_incorrect: number;
  base_accuracy_pct: number;
  bib_accuracy_pct: number;
  base_avg_ms: number;
  bib_avg_ms: number;
  bib_wins: number;
  base_wins: number;
  ties: number;
  recent?: CompareResult[];
}

export interface CompareStatus {
  enabled: boolean;
  base_url?: string;
  trained_url?: string;
  base_model?: string;
  trained_model?: string;
  trained_available: boolean;
  trained_ready?: boolean;
  trained_fallback_to_base: boolean;
  trained_source?: string;
  fallback_reason?: string | null;
  scoreboard: CompareScoreboard;
  last_comparison?: CompareResult | null;
}

export interface PlovWsEvent {
  type?: string;
  state?: BuddyActivityState | string;
  beam?: EngineBeamState;
  action?: string;
  action_id?: string | null;
  target_label?: string | null;
  target_rect?: TargetRect | null;
  window_rect?: TargetRect | null;
  latency_ms?: number;
  speech?: string;
  text?: string | null;
  model?: string;
  app?: string | null;
  risk?: 'low' | 'medium' | 'high' | 'high_2fa' | 'safe' | string;
  dry_run?: boolean;
  executed?: boolean;
  delivery?: string | null;
  requires_approval?: boolean;
  needs_confirmation?: boolean;
  requires_confirmation?: boolean;
  mode?: string;
  prompt?: string;
  demo?: boolean;
  voice_enabled?: boolean;
  voice_mode?: string;
  voice_provider?: string;
  voice_online_configured?: boolean;
  voice_speaking?: boolean;
  active_tier?: '2B' | '8B' | string;
  routed_tier?: '2B' | '8B' | string;
  routing_reason?: string;
  filler_speech?: string | null;
  spicy_mode?: boolean;
  spicy?: boolean;
  persona_name?: string;
  persona_mode?: 'spicy' | 'clean' | 'safety' | string;
  listening?: boolean;
  transcript?: string;
  first_audio_ms?: number;
  source_mode?: 'offline' | 'online' | string;
  source_label?: string;
  online_search?: boolean;
  search_provider?: string | null;
  search_sources?: ResearchSource[];
  bytes_sent_cloud?: number;
  pii_redacted?: string[];
  online_research_enabled?: boolean;
  tavily_configured?: boolean;
  research_ready?: boolean;
  compare_mode?: boolean;
  trained_available?: boolean;
  trained_fallback_to_base?: boolean;
  comparison?: CompareResult | null;
  compare_scoreboard?: CompareScoreboard | null;
  compare_status?: CompareStatus | null;
  cleared?: boolean;
  teach_session_id?: string | null;
  teach_goal?: string | null;
  teach_active_step?: number | null;
  teach_steps?: TeachStepWire[] | null;
  drawing_id?: string | null;
  drawing?: InteractiveDrawing | null;
  part_id?: string | null;
  part_name?: string | null;
  part_narration?: string | null;
  part?: DrawingPartMeta | null;
  stroke_index?: number;
  partial_svg?: string | null;
  part_svg?: string | null;
  provider?: string | null;
  f13_fallback_reason?: string | null;
  f13_fallback_detail?: string | null;
  ttfs_ms?: number;
  draw_mode?: 'auto' | 'f13' | 'local';
  f13_configured?: boolean;
  f13_live_ready?: boolean;
  f13_key_status?: string;
  f13_detail?: string;
  f13_draw?: DrawStatusInfo | null;
}

export interface PlovCommandResponse {
  action?: string;
  action_id?: string | null;
  target_id?: string | number | null;
  target_label?: string | null;
  x?: number | null;
  y?: number | null;
  target_rect?: TargetRect | null;
  window_rect?: TargetRect | null;
  speech?: string;
  text?: string | null;
  mood?: string;
  app?: string | null;
  risk?: 'low' | 'medium' | 'high' | 'high_2fa' | 'safe' | string;
  latency_ms?: number;
  ax_ms?: number;
  llm_ms?: number;
  model?: string;
  mode?: string;
  active_tier?: '2B' | '8B' | string;
  routed_tier?: '2B' | '8B' | string;
  routing_reason?: string;
  filler_speech?: string | null;
  spicy_mode?: boolean;
  persona_mode?: string;
  dry_run?: boolean;
  executed?: boolean;
  delivery?: string | null;
  requires_approval?: boolean;
  needs_confirmation?: boolean;
  requires_confirmation?: boolean;
  beam?: EngineBeamState;
  source_mode?: 'offline' | 'online' | string;
  source_label?: string;
  online_search?: boolean;
  search_provider?: string | null;
  search_sources?: ResearchSource[];
  bytes_sent_cloud?: number;
  pii_redacted?: string[];
  compare_mode?: boolean;
  comparison?: CompareResult | null;
  compare_scoreboard?: CompareScoreboard | null;
  trained_fallback_to_base?: boolean;
  teach_goal?: string | null;
  teach_active_step?: number | null;
  teach_steps?: TeachStepWire[] | null;
  drawing?: InteractiveDrawing | null;
  drawing_id?: string | null;
  ttfs_ms?: number;
}

export interface PendingApproval {
  actionId: string;
  action: string;
  targetLabel: string;
  app: string;
  speech: string;
  requiresConfirmation: boolean;
}

export interface PendingConfirmation {
  prompt: string;
  action: string;
  reason: string;
  /** Raised by the offline simulation, not the engine: only this kind takes the preview code. */
  preview?: boolean;
}

export interface DemoPrompt {
  id: string;
  label: string;
  prompt: string;
  category: 'creative' | 'desktop' | 'safety';
}

/** One step of a Teach sequence as the engine sends it (`engine/teach.py` TeachStep). */
export interface TeachStepWire {
  step?: number;
  title?: string;
  instruction?: string;
  action?: string;
  target_label?: string;
  status?: 'completed' | 'active' | 'upcoming' | string;
  kind?: string;
}

export interface TeachStep {
  step: number;
  title: string;
  instruction: string;
  status: 'completed' | 'active' | 'upcoming';
}

export interface TeachSession {
  goal: string;
  activeStep: number;
  steps: TeachStep[];
}
