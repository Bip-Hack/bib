import assert from 'node:assert/strict';
import test from 'node:test';
import { EYE_POSES, Spring } from '../src/bip/eyePoses.ts';
import { formatModelName, mascotStateFor, resolvePhase, type PhaseInputs } from '../src/bip/mood.ts';
import { resolveInitialTheme, THEMES } from '../src/bip/themes.ts';
import { appendTurn, earlierTurns, latestQuestion, toneFor, type Turn } from '../src/conversation.ts';
import { parseTeachSession } from '../src/teach.ts';

const calm: PhaseInputs = {
  sleeping: false,
  busy: false,
  submitting: false,
  beamMode: 'idle',
  action: 'READY',
  voiceListening: false,
  voiceSpeaking: false,
  hasPendingApproval: false,
  hasPendingConfirmation: false,
};

test('phase: a safety hold outranks everything, then the user, then BIP at work', () => {
  assert.equal(resolvePhase(calm), 'idle');
  assert.equal(resolvePhase({ ...calm, hasPendingConfirmation: true, busy: true, voiceListening: true }), 'danger');
  assert.equal(resolvePhase({ ...calm, beamMode: 'alert' }), 'danger');
  assert.equal(resolvePhase({ ...calm, beamMode: 'alert', action: 'ERROR' }), 'error');
  assert.equal(resolvePhase({ ...calm, hasPendingApproval: true, busy: true }), 'approval');
  assert.equal(resolvePhase({ ...calm, voiceListening: true, busy: true }), 'listening');
  assert.equal(resolvePhase({ ...calm, submitting: true }), 'thinking');
  assert.equal(resolvePhase({ ...calm, voiceSpeaking: true }), 'speaking');
  assert.equal(resolvePhase({ ...calm, sleeping: true }), 'sleep');
  assert.equal(resolvePhase({ ...calm, beamMode: 'done' }), 'done');
});

test('mascot: engine states map onto the eye vocabulary, spicy idles smug', () => {
  assert.equal(mascotStateFor('idle', false), 'deadpan');
  assert.equal(mascotStateFor('idle', true), 'smug');
  assert.equal(mascotStateFor('danger', true), 'alarm');
  assert.equal(mascotStateFor('done', false), 'happy');
  assert.equal(mascotStateFor('thinking', false), 'thinking');
  assert.equal(mascotStateFor('approval', false), 'approval');
  assert.equal(mascotStateFor('sleep', false), 'sleep');
  // Every mascot state has a full eye pose; alarm is a thin bar.
  for (const state of Object.keys(EYE_POSES) as (keyof typeof EYE_POSES)[]) {
    const pose = EYE_POSES[state];
    assert.ok(pose.w > 0 && pose.h > 0, state);
  }
  assert.ok(EYE_POSES.alarm.h < EYE_POSES.deadpan.h / 4);
  assert.ok(EYE_POSES.smug.lidR > EYE_POSES.smug.lidL, 'smug: one lid lower');
});

test('spring settles on its target without blowing up', () => {
  const s = new Spring(0);
  s.target = 1;
  for (let i = 0; i < 120; i += 1) s.step(1 / 60);
  assert.ok(Math.abs(s.value - 1) < 0.01);
  assert.ok(s.settled);
});

test('themes: query beats storage beats Porcelain', () => {
  assert.equal(resolveInitialTheme('', null), 'porcelain');
  assert.equal(resolveInitialTheme('', 'ember'), 'ember');
  assert.equal(resolveInitialTheme('?theme=ice', 'ember'), 'ice');
  assert.equal(resolveInitialTheme('?theme=purple', 'nope'), 'porcelain');
  assert.equal(THEMES.porcelain.eye, '#FFE7C8');
});

test('model names lose their quantisation suffixes', () => {
  assert.equal(formatModelName('Qwen3.5-2B-Q4_K_M.gguf'), 'Qwen3.5-2B');
  assert.equal(formatModelName('/models/Qwen3.5-4B-Q4_K_M.gguf'), 'Qwen3.5-4B');
  assert.equal(formatModelName('Qwen3.5-2B · Metal'), 'Qwen3.5-2B');
  assert.equal(formatModelName('Bib-Qwen3.5-2B-Distil'), 'BIP 2B · Distil');
  assert.equal(formatModelName('BIP-Qwen3.5-2B-Distil'), 'BIP 2B · Distil');
  assert.equal(formatModelName('bib-distil-4b-lora.gguf'), 'BIP 4B · Distil');
});

test('conversation log: dedupes repeats, caps length, splits off the latest exchange', () => {
  let turns: Turn[] = [];
  turns = appendTurn(turns, { who: 'you', text: ' hi ', tone: 'plain', at: 1 });
  turns = appendTurn(turns, { who: 'bip', text: 'Hey.', tone: 'done', at: 2 });
  turns = appendTurn(turns, { who: 'bip', text: 'Hey.', tone: 'done', at: 3 });
  turns = appendTurn(turns, { who: 'you', text: '   ', tone: 'plain', at: 4 });
  assert.equal(turns.length, 2);
  assert.equal(turns[0].text, 'hi');
  turns = appendTurn(turns, { who: 'you', text: 'second', tone: 'plain', at: 5 });
  assert.deepEqual(
    earlierTurns(turns).map((t) => t.text),
    ['hi', 'Hey.'],
  );
  assert.equal(latestQuestion(turns)?.text, 'second');
  let many: Turn[] = [];
  for (let i = 0; i < 60; i += 1) many = appendTurn(many, { who: i % 2 ? 'bip' : 'you', text: `t${i}`, tone: 'plain', at: i }, 10);
  assert.equal(many.length, 10);
  assert.equal(many[9].text, 't59');
  assert.equal(
    toneFor({ action: 'X', beamMode: 'alert', hasPendingApproval: false, hasPendingConfirmation: true }),
    'danger',
  );
  assert.equal(toneFor({ action: 'ERROR', beamMode: 'alert', hasPendingApproval: false, hasPendingConfirmation: false }), 'error');
});

test('teach: payloads normalise, clear, or stay silent', () => {
  assert.equal(parseTeachSession({}), undefined);
  assert.equal(parseTeachSession({ teach_steps: [] }), null);
  const session = parseTeachSession({
    teach_goal: 'Export a PNG',
    teach_active_step: 1,
    teach_steps: [
      { step: 1, title: 'Open File', instruction: 'Open File' },
      { step: 2, title: 'Click Export', instruction: 'Click Export (Button)' },
      { title: 'Pick PNG' },
    ],
  });
  assert.ok(session);
  assert.equal(session.goal, 'Export a PNG');
  assert.deepEqual(
    session.steps.map((s) => s.status),
    ['completed', 'active', 'upcoming'],
  );
  assert.equal(session.steps[0].instruction, '', 'instruction equal to title is dropped');
  assert.equal(session.steps[2].step, 3);
  assert.equal(session.activeStep, 1);
});
