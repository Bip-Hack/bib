import type {
  BotAvatarFace,
  BotAvatarGlasses,
  BotAvatarHat,
  BotAvatarShading,
  BotAvatarState,
  BotAvatarType,
} from 'bot-avatars';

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

export interface PlovWsEvent {
  type?: string;
  state?: BotAvatarState;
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
}

export interface PendingApproval {
  actionId: string;
  action: string;
  targetLabel: string;
  app: string;
  speech: string;
  requiresConfirmation: boolean;
}

export interface BuddyOutfit {
  presetId: string | null;
  type: BotAvatarType;
  /** Optional F13 normalized 100x100 SVG path fed directly into `<BotAvatar path={...} />`. */
  customBuddyId?: string | null;
  customName?: string | null;
  customPath?: string | null;
  shading: BotAvatarShading;
  face: BotAvatarFace;
  hat: BotAvatarHat;
  glasses: BotAvatarGlasses;
  headphones: boolean;
  bowTie: boolean;
  color: string;
  accessoryColor: string;
}

export interface OutfitPreset {
  id: string;
  name: string;
  tagline: string;
  outfit: Omit<BuddyOutfit, 'presetId' | 'customBuddyId' | 'customPath' | 'customName'>;
}

export interface PendingConfirmation {
  prompt: string;
  action: string;
  reason: string;
}

export interface DemoPrompt {
  id: string;
  label: string;
  prompt: string;
  category: 'creative' | 'desktop' | 'safety';
}
