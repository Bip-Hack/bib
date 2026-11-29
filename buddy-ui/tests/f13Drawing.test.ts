import assert from 'node:assert/strict';
import test from 'node:test';
import {
  OFFLINE_SAMPLE_DRAWINGS,
  extractPartsFromSvg,
  matchOfflinePreviewDrawing,
  sanitizeSvgMarkup,
} from '../src/f13/interactiveDrawing.ts';

test('sanitizes untrusted F13 SVG markup and strips scripts and event handlers', () => {
  const dirtySvg = `<svg viewBox="0 0 640 380" onload="alert(1)">
    <script>alert('xss')</script>
    <foreignObject><body xmlns="http://www.w3.org/1999/xhtml">bad</body></foreignObject>
    <g id="p1" data-part-id="p1" data-part-name="Users" onclick="evil()" data-cx="120" data-cy="180">
      <rect x="40" y="100" width="160" height="80" />
      <a href="javascript:alert(2)"><text>click</text></a>
    </g>
  </svg>`;

  const clean = sanitizeSvgMarkup(dirtySvg);
  assert.ok(!clean.includes('<script'));
  assert.ok(!clean.includes('foreignObject'));
  assert.ok(!clean.includes('onclick'));
  assert.ok(!clean.includes('onload'));
  assert.ok(!clean.includes('javascript:'));
  assert.ok(clean.includes('data-part-id="p1"'));
});

test('extracts interactive part metadata and matches offline sample drawings', () => {
  for (const sample of OFFLINE_SAMPLE_DRAWINGS) {
    const parts = extractPartsFromSvg(sample.svg);
    assert.ok(parts.length >= 3, `${sample.drawing_id} should have >=3 interactive parts`);
    assert.equal(sample.bytes_sent_cloud, 0);
    for (const part of parts) {
      assert.ok(part.cx_norm >= 0 && part.cx_norm <= 1);
      assert.ok(part.cy_norm >= 0 && part.cy_norm <= 1);
    }
  }

  assert.equal(matchOfflinePreviewDrawing('Chart my spending').kind, 'chart');
  assert.equal(matchOfflinePreviewDrawing('Diagram this code flow').kind, 'flow');
  assert.equal(matchOfflinePreviewDrawing('Explain how these tables relate').kind, 'schema');
});
