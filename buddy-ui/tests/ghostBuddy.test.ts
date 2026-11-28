import assert from 'node:assert/strict';
import test from 'node:test';
import {
  clampGhostGaze,
  computePointSwoop,
  resolveGhostPosture,
  stepDampedVector,
} from '../src/ghostPhysics.ts';
import { DEFAULT_OUTFIT, OUTFIT_PRESETS } from '../src/outfits.ts';

test('default Bib outfit is the fluffy white Ghost with dark oval eyes', () => {
  assert.equal(OUTFIT_PRESETS[0].id, 'plovik-ghost');
  assert.equal(OUTFIT_PRESETS[0].name, 'Ghost');
  assert.equal(DEFAULT_OUTFIT.presetId, 'plovik-ghost');
  assert.equal(DEFAULT_OUTFIT.type, 'ghost');
  assert.equal(DEFAULT_OUTFIT.shading, 'fabric');
  assert.equal(DEFAULT_OUTFIT.face, 'eyes');
  assert.equal(DEFAULT_OUTFIT.hat, 'none');
  assert.equal(DEFAULT_OUTFIT.glasses, 'none');
  assert.equal(DEFAULT_OUTFIT.color, '#F4F2FA');
});

test('clampGhostGaze bounds extreme cursor offsets radially inside face budget', () => {
  const zero = clampGhostGaze(200, 200, 200, 200, 300, 1);
  assert.equal(zero.x, 0);
  assert.equal(zero.y, 0);

  const far = clampGhostGaze(200, 200, 8000, -6000, 300, 1);
  const mag = Math.hypot(far.x, far.y);
  assert.ok(mag <= 1.000001 && mag > 0.9, `expected bounded magnitude near 1, got ${mag}`);
  assert.ok(far.x > 0 && far.y < 0);

  const invalid = clampGhostGaze(NaN, 100, 200, 200, 300, 1);
  assert.deepEqual(invalid, { x: 0, y: 0 });
});

test('stepDampedVector converges smoothly and reports settled', () => {
  let pos = { x: 0, y: 0 };
  let vel = { x: 0, y: 0 };
  const target = { x: 8, y: -4 };
  let settled = false;

  for (let i = 0; i < 90; i += 1) {
    const step = stepDampedVector(pos, vel, target, 1 / 60);
    pos = step.position;
    vel = step.velocity;
    settled = step.settled;
    if (settled) break;
  }

  assert.equal(settled, true);
  assert.equal(pos.x, target.x);
  assert.equal(pos.y, target.y);
});

test('resolveGhostPosture prioritizes sleeping, 2FA alert, happy, point, thinking, and idle', () => {
  assert.equal(
    resolveGhostPosture({ sleeping: true, busy: true, beamMode: 'alert' }),
    'sleeping',
  );
  assert.equal(
    resolveGhostPosture({ sleeping: false, busy: false, beamMode: 'alert' }),
    'alert',
  );
  assert.equal(
    resolveGhostPosture({ sleeping: false, busy: false, beamMode: 'done' }),
    'happy',
  );
  assert.equal(
    resolveGhostPosture({
      sleeping: false,
      busy: false,
      beamMode: 'distil',
      action: 'POINT',
      targetRect: { x: 1120, y: 620, w: 140, h: 36 },
    }),
    'point',
  );
  assert.equal(
    resolveGhostPosture({ sleeping: false, busy: true, beamMode: 'distil' }),
    'thinking',
  );
  assert.equal(
    resolveGhostPosture({ sleeping: false, busy: false, beamMode: 'idle' }),
    'idle',
  );

  const swoop = computePointSwoop({ x: 1200, y: 200, w: 120, h: 40 }, 1440, 900);
  assert.ok(swoop.offsetX > 0);
  assert.ok(swoop.offsetY < 0);
  assert.ok(Math.abs(swoop.tiltDeg) <= 11);
});
