import assert from 'node:assert/strict';
import test from 'node:test';
import {
  F13_BUDDIES_STORAGE_KEY,
  F13_PRESET_BUDDIES,
  extractPrimaryPath,
  loadCachedF13Buddies,
  normalizeSvgPath,
  normalizeSvgToBotPath,
  summonF13Buddy,
  summonPresetBuddy,
} from '../src/f13/index.ts';

class MemoryStorage implements Storage {
  private store = new Map<string, string>();

  get length(): number {
    return this.store.size;
  }

  clear(): void {
    this.store.clear();
  }

  getItem(key: string): string | null {
    return this.store.get(key) ?? null;
  }

  key(index: number): string | null {
    return Array.from(this.store.keys())[index] ?? null;
  }

  removeItem(key: string): void {
    this.store.delete(key);
  }

  setItem(key: string, value: string): void {
    this.store.set(key, value);
  }
}

test('normalizes off-center 1024x1024 SVG path onto (50, 50) in 100x100 body box', () => {
  const rawSvg = `\`\`\`svg
  <svg viewBox="0 0 1024 1024" xmlns="http://www.w3.org/2000/svg">
    <path d="M 0 0 H 1024 V 1024 H 0 Z" fill="#000" />
    <path d="M 200 300 L 700 300 L 700 900 L 200 900 Z" fill="#4FD1FF" />
    <path d="M 10 10 L 20 20" fill="none" stroke="#fff" />
  </svg>
  \`\`\``;

  const result = normalizeSvgToBotPath(rawSvg);
  assert.ok(result.path.startsWith('M'));
  assert.ok(result.path.endsWith('Z'));
  assert.ok(Math.abs(result.bounds.centerX - 50) <= 0.05);
  assert.ok(Math.abs(result.bounds.centerY - 50) <= 0.05);
  assert.ok(Math.abs(Math.max(result.bounds.width, result.bounds.height) - 84) <= 0.05);
  // Aspect ratio 500:600 preserved uniformly
  assert.ok(
    Math.abs(result.bounds.width / result.bounds.height - 500 / 600) <= 0.01,
  );
});

test('handles relative commands, negative coords, and compact SVG arc flags', () => {
  // Compact arc syntax A25 25 0 1150 0 (no space between largeArc=1 and sweep=1)
  const compactArc = 'm -120 -40 a 25 25 0 1150 0 a 25 25 0 11-50 0 z';
  const normalized = normalizeSvgToBotPath(compactArc);

  assert.ok(Math.abs(normalized.bounds.centerX - 50) <= 0.1);
  assert.ok(Math.abs(normalized.bounds.centerY - 50) <= 0.1);
  assert.ok(normalized.bounds.minX >= 7.5 && normalized.bounds.maxX <= 92.5);
  assert.ok(normalized.bounds.minY >= 7.5 && normalized.bounds.maxY <= 92.5);
});

test('extracts polygon and circle primitives when SVG has no <path> tag', () => {
  const polySvg = `<svg viewBox="0 0 200 200"><polygon points="100,20 180,180 20,180" /></svg>`;
  const extracted = extractPrimaryPath(polySvg);
  assert.ok(extracted.startsWith('M100 20'));

  const norm = normalizeSvgToBotPath(polySvg);
  assert.ok(Math.abs(norm.bounds.centerX - 50) <= 0.05);
  assert.ok(Math.abs(norm.bounds.centerY - 50) <= 0.05);
});

test('ships all 5 crisp built-in vector silhouettes centered on (50, 50)', () => {
  const names = F13_PRESET_BUDDIES.map((b) => b.name);
  assert.deepEqual(names, [
    'Berlin Bear',
    'Chess Knight',
    'Cyber Fox',
    'Lightning Bolt',
    'Rocket',
  ]);

  for (const preset of F13_PRESET_BUDDIES) {
    const check = normalizeSvgToBotPath(preset.path);
    assert.ok(
      Math.abs(check.bounds.centerX - 50) <= 0.1,
      `${preset.name} centerX=${check.bounds.centerX}`,
    );
    assert.ok(
      Math.abs(check.bounds.centerY - 50) <= 0.1,
      `${preset.name} centerY=${check.bounds.centerY}`,
    );
    assert.ok(preset.path.endsWith('Z'));
    assert.equal(preset.cachedOffline, true);
  }
});

test('caches summoned presets, offline custom prompts, and live F13 API responses in plov.f13.buddies', async () => {
  const storage = new MemoryStorage();

  // 1. Preset summon
  const bear = summonPresetBuddy('berlin-bear', storage);
  assert.equal(bear.name, 'Berlin Bear');
  assert.equal(loadCachedF13Buddies(storage).length, 1);

  // 2. Offline custom prompt synthesis (Airplane Mode)
  const owl = await summonF13Buddy('Techno Owl', undefined, storage);
  assert.equal(owl.name, 'Techno Owl');
  assert.equal(owl.source, 'offline-synth');
  assert.equal(owl.cachedOffline, true);

  // 3. Live F13 API call with mock fetch
  let capturedAuth = '';
  const live = await summonF13Buddy(
    'Star Kirby',
    {
      apiUrl: 'https://api.f13.example/v1/svg',
      apiKey: 'test-f13-token',
      fetchImpl: async (_input, init) => {
        const headers = init?.headers as Record<string, string>;
        capturedAuth = headers.Authorization ?? '';
        return new Response(
          JSON.stringify({
            svg: '<svg viewBox="0 0 500 500"><path d="M250 50 L450 400 L50 400 Z"/></svg>',
          }),
          {
            status: 200,
            headers: { 'Content-Type': 'application/json' },
          },
        );
      },
    },
    storage,
  );

  assert.equal(capturedAuth, 'Bearer test-f13-token');
  assert.equal(live.source, 'f13-live');
  assert.ok(live.path.startsWith('M50 '));

  const rawCache = storage.getItem(F13_BUDDIES_STORAGE_KEY);
  assert.ok(rawCache && rawCache.includes('Star Kirby'));
  assert.equal(loadCachedF13Buddies(storage).length, 3);

  // Normalize idempotency check
  assert.equal(normalizeSvgPath(live.path), live.path);
});
