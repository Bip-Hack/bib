import assert from 'node:assert/strict';
import test from 'node:test';
import {
  cleanAnswerText,
  latencyLabel,
  extendRevealSchedule,
  revealTokens,
  speechEnvelope,
  waveformSamples,
} from '../src/glassPanel.ts';

test('reveal tokens keep trailing whitespace so they rebuild the original text', () => {
  const text = 'The planets orbit\n\nthe Sun  at 1 AU.';
  const tokens = revealTokens(text);
  assert.equal(tokens.join(''), text);
  assert.equal(tokens[0], 'The ');
  assert.equal(tokens.length, 8);
  assert.deepEqual(revealTokens(''), []);
});

test('reveal schedule keeps earlier words and queues bursts behind the cascade', () => {
  const first = extendRevealSchedule([], 3, 1000, 14);
  assert.deepEqual(first, [1000, 1014, 1028]);
  const burst = extendRevealSchedule(first, 5, 1005, 14);
  assert.deepEqual(burst.slice(0, 3), first);
  assert.deepEqual(burst.slice(3), [1042, 1056]);
  assert.deepEqual(extendRevealSchedule(burst, 2, 2000), [1000, 1014]);
});

test('waveform stays bounded, deterministic, and louder with energy', () => {
  const quiet = waveformSamples(64, 3.2, 0, 'listening');
  const loud = waveformSamples(64, 3.2, 1, 'listening');
  assert.equal(loud.length, 64);
  assert.ok(loud.every((value) => value >= 0 && value <= 1));
  const sum = (values: number[]) => values.reduce((total, value) => total + value, 0);
  assert.ok(sum(loud) > sum(quiet) * 3);
  assert.deepEqual(loud, waveformSamples(64, 3.2, 1, 'listening'));
  assert.deepEqual(waveformSamples(0, 1, 1, 'thinking'), []);
  assert.ok(waveformSamples(8, 1, Number.NaN, 'thinking').every(Number.isFinite));
  for (let step = 0; step < 100; step += 1) {
    const value = speechEnvelope(step * 0.037);
    assert.ok(value >= 0 && value <= 1);
  }
});

test('answer cleanup strips Markdown emphasis', () => {
  assert.equal(cleanAnswerText('  **Mercury** is `0.39` AU  '), 'Mercury is 0.39 AU');
});

test('latency label never uses locale grouping', () => {
  assert.equal(latencyLabel(412), '412 ms');
  assert.equal(latencyLabel(1656), '1.7 s');
  assert.equal(latencyLabel(-3), '0 ms');
});
