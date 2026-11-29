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

test('allow-list sanitizer drops SVG XSS vectors a block-list misses', () => {
  const vectors = [
    '<svg><a><animate attributeName="href" values="javascript:alert(1)"/><text>x</text></a></svg>',
    '<svg><set attributeName="onmouseover" to="alert(1)"/></svg>',
    '<svg><a href="java&#x09;script:alert(1)"><text>x</text></a></svg>',
    '<svg><use href="data:image/svg+xml;base64,PHN2Zy8+#x"/></svg>',
    '<svg><image href="https://tracker.example/p.png"/></svg>',
    '<svg><style>@import url(https://evil.example/x.css);</style></svg>',
    '<svg><style><img src=x onerror=alert(1)></style></svg>',
    '<svg><rect fill="url(https://evil.example/p.svg#a)" width="9" height="9"/></svg>',
    '<svg><rect style="fill:u\\72l(https://evil.example)" width="9" height="9"/></svg>',
    '<svg><foreignObject><img src=x onerror=alert(1)></foreignObject></svg>',
    '<svg><SCRIPT>alert(1)</SCRIPT><svg/onload=alert(1)>',
    '<img src=x onerror=alert(1)><svg></svg>',
    '<svg><title><img src=x onerror=alert(1)></title></svg>',
    '<svg><text>&lt;img src=x onerror=alert(1)&gt;</text></svg>',
  ];
  const badTags = new Set(['img', 'script', 'a', 'animate', 'set', 'image', 'style', 'foreignobject']);
  for (const raw of vectors) {
    const clean = sanitizeSvgMarkup(raw);
    // Escaped text (&lt;img…&gt;) is inert; only real tags and attributes matter.
    for (const [, name] of clean.matchAll(/<\/?([A-Za-z][\w:.-]*)/g)) {
      assert.ok(!badTags.has(name.toLowerCase()), `${JSON.stringify(raw)} kept <${name}>: ${clean}`);
    }
    for (const [, name, value] of clean.matchAll(/\s([^\s=<>"'/]+)="([^"]*)"/g)) {
      assert.ok(!/^on/i.test(name), `${JSON.stringify(raw)} kept ${name}: ${clean}`);
      assert.ok(!/javascript|https?:|data:|\\/i.test(value), `${JSON.stringify(raw)} kept ${name}="${value}"`);
    }
  }
});

test('allow-list sanitizer keeps every part of the offline samples and local references', () => {
  for (const sample of OFFLINE_SAMPLE_DRAWINGS) {
    const clean = sanitizeSvgMarkup(sample.svg);
    assert.equal(extractPartsFromSvg(clean).length, extractPartsFromSvg(sample.svg).length);
  }
  const kept = sanitizeSvgMarkup(
    '<svg viewBox="0 0 10 10" style="position:fixed"><defs><pattern id="g"/></defs><rect fill="url(#g)" style="--draw-delay:95ms" width="9" height="9"/><use xlink:href="#g"/></svg>',
  );
  assert.ok(kept.includes('fill="url(#g)"'));
  assert.ok(kept.includes('style="--draw-delay:95ms"'));
  assert.ok(kept.includes('<use href="#g"/>'));
  assert.ok(!kept.includes('position'), 'root inline style is dropped');
  assert.equal(sanitizeSvgMarkup('<svg>' + 'x'.repeat(400_001) + '</svg>'), '');
});
