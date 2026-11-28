import { normalizeSvgPath } from './svgNormalize.ts';

export const F13_BUDDIES_STORAGE_KEY = 'plov.f13.buddies'; // gitleaks:allow (localStorage key name, not a secret)

export type F13BuddySource = 'f13-live' | 'preset' | 'offline-synth';

export interface F13CustomBuddy {
  id: string;
  name: string;
  prompt: string;
  tagline: string;
  /** Normalized 100x100 SVG `d` path centered on `(50, 50)` for `<BotAvatar path={...} />`. */
  path: string;
  color: string;
  source: F13BuddySource;
  cachedOffline: boolean;
  createdAt: string;
}

export interface F13ClientConfig {
  apiUrl?: string;
  apiKey?: string;
  fetchImpl?: typeof fetch;
}

interface RawPresetDef {
  id: string;
  name: string;
  prompt: string;
  tagline: string;
  color: string;
  keywords: RegExp;
  rawSvg: string;
}

const RAW_PRESETS: RawPresetDef[] = [
  {
    id: 'berlin-bear',
    name: 'Berlin Bear',
    prompt: 'Berlin Bear plush mascot crest',
    tagline: 'Spree mascot · Plush fur',
    color: '#F59E42',
    keywords: /\b(berlin|bear|baer|bär|spree|ursa|teddy)\b/i,
    // Plump bear head + round ears + cozy shoulders, solid across (50, 50)
    rawSvg: `<svg viewBox="0 0 100 100" xmlns="http://www.w3.org/2000/svg">
      <path d="M 33 22 C 29 11 14 13 15 26 C 15 33 19 37 23 40 C 17 47 16 58 20 68 C 23 77 18 88 30 90 L 70 90 C 82 88 77 77 80 68 C 84 58 83 47 77 40 C 81 37 85 33 85 26 C 86 13 71 11 67 22 C 61 19 55 18 50 18 C 45 18 39 19 33 22 Z" />
    </svg>`,
  },
  {
    id: 'chess-knight',
    name: 'Chess Knight',
    prompt: 'Grandmaster Chess Knight silhouette',
    tagline: 'Delta tournament steed',
    color: '#8B7CFF',
    keywords: /\b(chess|knight|horse|steed|fork|elo|grandmaster)\b/i,
    // Tournament knight with arched mane, pointed ear, snout, and pedestal base, thick across (50, 50)
    rawSvg: `<svg viewBox="0 0 100 100" xmlns="http://www.w3.org/2000/svg">
      <path d="M 54 10 L 63 20 C 76 25 84 39 83 56 C 82 67 78 75 82 82 C 85 86 83 91 76 91 L 24 91 C 17 91 15 86 19 82 C 24 76 26 68 25 58 C 24 51 28 45 34 42 L 20 38 C 15 36 15 29 21 26 L 38 19 L 44 10 C 46 7 51 7 54 10 Z" />
    </svg>`,
  },
  {
    id: 'cyber-fox',
    name: 'Cyber Fox',
    prompt: 'Geometric Cyber Fox kitsune',
    tagline: 'Sharp vector kitsune',
    color: '#FF6E4A',
    keywords: /\b(cyber|fox|kitsune|wolf|shiba|cat|nine-tail)\b/i,
    // Tall geometric ears + wide cheek tufts + tapered chin, wide plush center at (50, 50)
    rawSvg: `<svg viewBox="0 0 100 100" xmlns="http://www.w3.org/2000/svg">
      <path d="M 20 11 C 23 9 27 11 38 25 C 42 24 46 23 50 23 C 54 23 58 24 62 25 C 73 11 77 9 80 11 C 83 13 85 28 83 41 L 91 53 C 93 57 91 62 86 66 L 61 87 C 55 92 45 92 39 87 L 14 66 C 9 62 7 57 9 53 L 17 41 C 15 28 17 13 20 11 Z" />
    </svg>`,
  },
  {
    id: 'lightning-bolt',
    name: 'Lightning Bolt',
    prompt: 'Supercharged Lightning Bolt mascot',
    tagline: '224 ms Metal speed',
    color: '#F5C443',
    keywords: /\b(lightning|bolt|volt|thunder|flash|spark|zap|electric)\b/i,
    // Mascot-proportioned wide thunderbolt so (50, 50) has generous plush width for eyes & mouth
    rawSvg: `<svg viewBox="0 0 100 100" xmlns="http://www.w3.org/2000/svg">
      <path d="M 38 9 L 74 9 C 78 9 80 13 78 17 L 66 39 L 82 39 C 86 39 88 44 85 48 L 46 90 C 42 94 36 90 38 85 L 45 61 L 20 61 C 16 61 14 56 16 52 L 33 13 C 34 10 36 9 38 9 Z" />
    </svg>`,
  },
  {
    id: 'rocket',
    name: 'Rocket',
    prompt: 'Chibi Orbital Rocket cruiser',
    tagline: 'Zero-cloud launch pod',
    color: '#4FD1FF',
    keywords: /\b(rocket|space|ship|launch|orbit|shuttle|astronaut|moon)\b/i,
    // Plump fuselage centered on (50, 50) with swept side fins and rounded thruster bell
    rawSvg: `<svg viewBox="0 0 100 100" xmlns="http://www.w3.org/2000/svg">
      <path d="M 50 8 C 63 16 74 32 76 50 L 90 66 C 93 70 91 76 85 76 L 73 74 C 70 81 65 86 58 88 L 55 92 L 45 92 L 42 88 C 35 86 30 81 27 74 L 15 76 C 9 76 7 70 10 66 L 24 50 C 26 32 37 16 50 8 Z" />
    </svg>`,
  },
];

/**
 * 5 crisp built-in local vector silhouettes normalized into the `100x100`
 * body box centered on `(50, 50)` so Summon Custom Buddy works 100% offline.
 */
export const F13_PRESET_BUDDIES: F13CustomBuddy[] = RAW_PRESETS.map((preset) => ({
  id: preset.id,
  name: preset.name,
  prompt: preset.prompt,
  tagline: preset.tagline,
  path: normalizeSvgPath(preset.rawSvg),
  color: preset.color,
  source: 'preset',
  cachedOffline: true,
  createdAt: '2026-11-28T10:00:00.000Z',
}));

function getEnvVar(key: string): string | undefined {
  try {
    const meta = import.meta as unknown as { env?: Record<string, string | undefined> };
    return meta.env?.[key]?.trim() || undefined;
  } catch {
    return undefined;
  }
}

export function isF13LiveConfigured(config?: F13ClientConfig): boolean {
  const url = config?.apiUrl ?? getEnvVar('VITE_F13_API_URL');
  return Boolean(url && url.trim().length > 0);
}

function hashPrompt(input: string): number {
  let h = 2166136261;
  for (let i = 0; i < input.length; i += 1) {
    h ^= input.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return h >>> 0;
}

const SYNTH_COLORS = [
  '#4FD1FF',
  '#4F7CFF',
  '#34D399',
  '#F5C443',
  '#FF9A62',
  '#FF5E8A',
  '#A78BFA',
];

/**
 * Deterministic symmetrical plush silhouette synthesizer when offline and the
 * user types an arbitrary custom prompt outside the 5 named presets.
 */
function synthesizeOfflineVector(prompt: string): { path: string; color: string } {
  const seed = hashPrompt(prompt.toLowerCase().trim());
  const lobes = 5 + (seed % 5); // 5..9 lobes/crests
  const wobble = 5 + ((seed >> 4) % 7); // 5..11 organic crest amplitude
  const earBoost = (seed >> 8) % 2 === 0 ? 7 : 0;
  const steps = 48;
  const pts: Array<[number, number]> = [];

  for (let i = 0; i < steps; i += 1) {
    const t = (i / steps) * Math.PI * 2 - Math.PI / 2;
    const harmonic = Math.cos(lobes * (t + Math.PI / 2)) * wobble;
    const topCrest =
      earBoost > 0 && Math.sin(t) < -0.35
        ? Math.pow(Math.abs(Math.cos(2 * t)), 2) * earBoost
        : 0;
    const r = 34 + harmonic * 0.55 + topCrest;
    pts.push([50 + Math.cos(t) * r, 50 + Math.sin(t) * r]);
  }

  const segs: string[] = [];
  const firstMidX = (pts[pts.length - 1][0] + pts[0][0]) / 2;
  const firstMidY = (pts[pts.length - 1][1] + pts[0][1]) / 2;
  segs.push(`M${firstMidX.toFixed(2)} ${firstMidY.toFixed(2)}`);

  for (let i = 0; i < pts.length; i += 1) {
    const curr = pts[i];
    const next = pts[(i + 1) % pts.length];
    const midX = (curr[0] + next[0]) / 2;
    const midY = (curr[1] + next[1]) / 2;
    segs.push(
      `Q${curr[0].toFixed(2)} ${curr[1].toFixed(2)} ${midX.toFixed(2)} ${midY.toFixed(2)}`,
    );
  }
  segs.push('Z');

  return {
    path: normalizeSvgPath(segs.join('')),
    color: SYNTH_COLORS[seed % SYNTH_COLORS.length],
  };
}

function titleFromPrompt(prompt: string): string {
  const clean = prompt
    .trim()
    .replace(/\s+/g, ' ')
    .slice(0, 24);
  if (!clean) return 'Custom Buddy';
  return clean.replace(/\b\w/g, (ch) => ch.toUpperCase());
}

function extractVectorFromApiPayload(payload: unknown): string | null {
  if (typeof payload === 'string' && payload.trim().length > 0) {
    return payload.trim();
  }
  if (!payload || typeof payload !== 'object') return null;

  const obj = payload as Record<string, unknown>;
  for (const key of ['svg', 'path', 'd', 'output', 'content', 'vector']) {
    if (typeof obj[key] === 'string' && (obj[key] as string).trim().length > 0) {
      return (obj[key] as string).trim();
    }
  }

  if (obj.data && typeof obj.data === 'object') {
    const nested = extractVectorFromApiPayload(obj.data);
    if (nested) return nested;
  }

  if (Array.isArray(obj.choices) && obj.choices.length > 0) {
    const first = obj.choices[0] as Record<string, unknown>;
    const msg = first.message as Record<string, unknown> | undefined;
    if (msg && typeof msg.content === 'string' && msg.content.trim().length > 0) {
      return msg.content.trim();
    }
  }

  return null;
}

export function loadCachedF13Buddies(storage?: Storage): F13CustomBuddy[] {
  try {
    const target =
      storage ?? (typeof window !== 'undefined' ? window.localStorage : undefined);
    if (!target) return [];
    const raw = target.getItem(F13_BUDDIES_STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw) as unknown;
    if (!Array.isArray(parsed)) return [];
    return parsed.filter(
      (item): item is F13CustomBuddy =>
        Boolean(
          item &&
            typeof item === 'object' &&
            typeof (item as F13CustomBuddy).id === 'string' &&
            typeof (item as F13CustomBuddy).name === 'string' &&
            typeof (item as F13CustomBuddy).path === 'string',
        ),
    );
  } catch {
    return [];
  }
}

export function cacheF13Buddy(
  buddy: F13CustomBuddy,
  storage?: Storage,
): F13CustomBuddy[] {
  const existing = loadCachedF13Buddies(storage);
  const deduped = [
    { ...buddy, cachedOffline: true },
    ...existing.filter((item) => item.id !== buddy.id),
  ].slice(0, 18);

  try {
    const target =
      storage ?? (typeof window !== 'undefined' ? window.localStorage : undefined);
    target?.setItem(F13_BUDDIES_STORAGE_KEY, JSON.stringify(deduped));
  } catch {
    // Ignore storage quota or private WebView restrictions.
  }

  return deduped;
}

/**
 * Selects one of the 5 built-in F13 vector presets and caches it locally in
 * `localStorage` (`plov.f13.buddies`) for Airplane Mode playback.
 */
export function summonPresetBuddy(
  presetId: string,
  storage?: Storage,
): F13CustomBuddy {
  const found =
    F13_PRESET_BUDDIES.find((p) => p.id === presetId) ?? F13_PRESET_BUDDIES[0];
  const hydrated: F13CustomBuddy = {
    ...found,
    cachedOffline: true,
    createdAt: new Date().toISOString(),
  };
  cacheF13Buddy(hydrated, storage);
  return hydrated;
}

/**
 * Summons a custom F13 vector buddy:
 * 1. Calls `VITE_F13_API_URL` + `VITE_F13_API_KEY` when configured for live
 *    F13 native SVG generation, normalizing into `100x100` centered on `(50, 50)`.
 * 2. Gracefully falls back to built-in vector silhouettes or deterministic
 *    offline vector synthesis so Airplane Mode works 100% out-of-the-box.
 * 3. Caches every summoned buddy in `localStorage` (`plov.f13.buddies`).
 */
export async function summonF13Buddy(
  rawPrompt: string,
  config?: F13ClientConfig,
  storage?: Storage,
): Promise<F13CustomBuddy> {
  const prompt = rawPrompt.trim() || 'Berlin Bear';

  // Direct SVG markup or raw path `d` string paste support
  if (/<(?:svg|path|circle|ellipse|polygon|rect)\b/i.test(prompt) || /^m[\s\d.+-]/i.test(prompt)) {
    const normalizedPath = normalizeSvgPath(prompt);
    const seed = hashPrompt(prompt);
    const directBuddy: F13CustomBuddy = {
      id: `svg-${seed.toString(16)}`,
      name: 'Custom SVG Buddy',
      prompt: 'Custom SVG Vector',
      tagline: 'Normalized 100×100 · Cached',
      path: normalizedPath,
      color: SYNTH_COLORS[seed % SYNTH_COLORS.length],
      source: 'f13-live',
      cachedOffline: true,
      createdAt: new Date().toISOString(),
    };
    cacheF13Buddy(directBuddy, storage);
    return directBuddy;
  }

  const apiUrl = config?.apiUrl ?? getEnvVar('VITE_F13_API_URL');
  const apiKey = config?.apiKey ?? getEnvVar('VITE_F13_API_KEY');
  const fetcher = config?.fetchImpl ?? (typeof fetch !== 'undefined' ? fetch : undefined);

  if (apiUrl && fetcher) {
    try {
      const controller = new AbortController();
      const timeout = setTimeout(() => controller.abort(), 8000);
      const headers: Record<string, string> = {
        'Content-Type': 'application/json',
        Accept: 'application/json, image/svg+xml, text/plain',
      };
      if (apiKey) {
        headers.Authorization = `Bearer ${apiKey}`;
        headers['x-api-key'] = apiKey;
      }

      const res = await fetcher(apiUrl, {
        method: 'POST',
        headers,
        body: JSON.stringify({
          prompt: `Solid centered mascot silhouette icon for 3D plush toy avatar: ${prompt}. Single clean filled SVG <path> in viewBox 0 0 100 100.`,
          raw_prompt: prompt,
          format: 'svg',
          viewBox: '0 0 100 100',
        }),
        signal: controller.signal,
      });
      clearTimeout(timeout);

      if (res.ok) {
        const contentType = res.headers.get('content-type') ?? '';
        const payload: unknown = contentType.includes('json')
          ? await res.json()
          : await res.text();
        const extracted = extractVectorFromApiPayload(payload);
        if (extracted) {
          const normalizedPath = normalizeSvgPath(extracted);
          const seed = hashPrompt(prompt);
          const liveBuddy: F13CustomBuddy = {
            id: `f13-${seed.toString(16)}`,
            name: titleFromPrompt(prompt),
            prompt,
            tagline: 'F13 Live Vector · Cached',
            path: normalizedPath,
            color: SYNTH_COLORS[seed % SYNTH_COLORS.length],
            source: 'f13-live',
            cachedOffline: true,
            createdAt: new Date().toISOString(),
          };
          cacheF13Buddy(liveBuddy, storage);
          return liveBuddy;
        }
      }
    } catch {
      // Fall through cleanly to offline vector preset / synthesis!
    }
  }

  // Match against the 5 crisp built-in vector silhouettes first
  const matchedPresetDef = RAW_PRESETS.find(
    (p) =>
      p.name.toLowerCase() === prompt.toLowerCase() ||
      p.id === prompt.toLowerCase() ||
      p.keywords.test(prompt),
  );

  if (matchedPresetDef) {
    return summonPresetBuddy(matchedPresetDef.id, storage);
  }

  const synth = synthesizeOfflineVector(prompt);
  const seed = hashPrompt(prompt);
  const offlineBuddy: F13CustomBuddy = {
    id: `local-${seed.toString(16)}`,
    name: titleFromPrompt(prompt),
    prompt,
    tagline: 'Offline F13 Vector · Cached',
    path: synth.path,
    color: synth.color,
    source: 'offline-synth',
    cachedOffline: true,
    createdAt: new Date().toISOString(),
  };
  cacheF13Buddy(offlineBuddy, storage);
  return offlineBuddy;
}
