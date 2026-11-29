import assert from 'node:assert/strict';
import test from 'node:test';
import { LOCAL_PREVIEW_2FA_PREFIX, OFFLINE_DEMO_2FA_PIN, previewCodeReleases } from '../src/safetyGate.ts';

const engineHold = { prompt: 'Delete all files in Downloads', action: 'confirm_2fa', reason: 'Destructive' };
const previewHold = { ...engineHold, preview: true };
const localId = `${LOCAL_PREVIEW_2FA_PREFIX}1700000000000`;

test('the preview code releases only the offline simulation hold', () => {
  assert.equal(previewCodeReleases(previewHold, localId, OFFLINE_DEMO_2FA_PIN), true);
});

test('an engine hold never takes the preview code, even with the engine gone', () => {
  assert.equal(previewCodeReleases(engineHold, localId, OFFLINE_DEMO_2FA_PIN), false);
  assert.equal(previewCodeReleases(engineHold, 'sandbox-abc123', OFFLINE_DEMO_2FA_PIN), false);
  assert.equal(previewCodeReleases(null, localId, OFFLINE_DEMO_2FA_PIN), false);
});

test('no backdoor codes and no engine sessions in the local path', () => {
  assert.equal(previewCodeReleases(previewHold, localId, '123456'), false);
  assert.equal(previewCodeReleases(previewHold, 'sandbox-abc123', OFFLINE_DEMO_2FA_PIN), false);
});
