export interface DrawingPartMeta {
  id: string;
  name: string;
  narration: string;
  stroke_index: number;
  cx: number;
  cy: number;
  cx_norm: number;
  cy_norm: number;
  color?: string;
  anchor_id?: number | null;
  anchor_rect?: { x: number; y: number; w: number; h: number } | null;
}

export interface InteractiveDrawing {
  drawing_id: string;
  prompt: string;
  provider: 'f13' | 'local-dsl' | 'local-instant-dsl' | 'sample-svg' | string;
  model: string;
  source_mode: 'online' | 'offline' | string;
  source_label: string;
  kind: string;
  title: string;
  summary: string;
  svg: string;
  width: number;
  height: number;
  parts: DrawingPartMeta[];
  ttfs_ms: number;
  total_ms: number;
  bytes_sent_cloud: number;
  editable_svg?: boolean;
  f13_fallback_reason?: string;
  f13_fallback_detail?: string;
}

export interface DrawStatusInfo {
  draw_mode: 'auto' | 'f13' | 'local';
  f13_base_url: string;
  f13_configured: boolean;
  f13_live_ready: boolean;
  f13_key_status: string;
  f13_detail: string;
  avg_f13_ttfs_ms: number | null;
  avg_local_ttfs_ms: number | null;
}

// Allow-lists, not block-lists (mirrors `sanitize_and_index_svg` in engine/drawing_dsl.py).
// The markup is rebuilt from tokens: only listed elements and attributes survive, a dropped
// element takes its subtree with it, and every text and attribute value is re-escaped. The
// result goes into `dangerouslySetInnerHTML`, and script in this WebView could call the engine.
const MAX_SVG_CHARS = 400_000;
const ALLOWED_TAGS = new Set([
  'svg', 'g', 'defs', 'title', 'desc', 'path', 'rect', 'circle', 'ellipse', 'line',
  'polyline', 'polygon', 'text', 'tspan', 'lineargradient', 'radialgradient', 'stop',
  'pattern', 'marker', 'clippath', 'mask', 'symbol', 'use',
]);
const ALLOWED_ATTRS = new Set([
  'id', 'class', 'viewbox', 'width', 'height', 'x', 'y', 'x1', 'y1', 'x2', 'y2',
  'cx', 'cy', 'r', 'rx', 'ry', 'fx', 'fy', 'fr', 'd', 'points', 'transform',
  'fill', 'fill-opacity', 'fill-rule', 'stroke', 'stroke-width', 'stroke-opacity',
  'stroke-linecap', 'stroke-linejoin', 'stroke-dasharray', 'stroke-dashoffset',
  'stroke-miterlimit', 'opacity', 'style', 'font-size', 'font-family', 'font-weight',
  'font-style', 'text-anchor', 'dominant-baseline', 'alignment-baseline',
  'letter-spacing', 'dx', 'dy', 'rotate', 'textlength', 'lengthadjust', 'offset',
  'stop-color', 'stop-opacity', 'gradientunits', 'gradienttransform', 'spreadmethod',
  'patternunits', 'patterncontentunits', 'patterntransform', 'preserveaspectratio',
  'markerwidth', 'markerheight', 'markerunits', 'refx', 'refy', 'orient', 'clip-path',
  'clip-rule', 'clippathunits', 'mask', 'maskunits', 'maskcontentunits', 'marker-start',
  'marker-mid', 'marker-end', 'visibility', 'display', 'paint-order', 'vector-effect',
  'shape-rendering', 'role', 'tabindex', 'href',
]);
const SAFE_ATTR_NAME_RE = /^(?:data|aria)-[a-z0-9_.-]+$/;
const LOCAL_REF_RE = /^#[\w.:-]+$/;
const LOCAL_URL_RE = /url\(\s*['"]?#[\w.:-]+['"]?\s*\)/gi;
const UNSAFE_STYLE_RE = /expression|@import|javascript|behavior|binding|\\|position\s*:/i;
// Comment | CDATA | doctype/PI | close tag | open tag | stray "<" | text. Quoted values stop at
// "<" so a malformed tag can never make one token scan past the next one (linear time).
const TOKEN_RE =
  /<!--[\s\S]*?(?:-->|$)|<!\[CDATA\[[\s\S]*?(?:\]\]>|$)|<[!?][^>]*(?:>|$)|<\/([A-Za-z][\w:.-]*)\s*>|<([A-Za-z][\w:.-]*)((?:\s+[^\s"'<>/=]+(?:\s*=\s*(?:"[^"<]*"|'[^'<]*'|[^\s"'<>=`]+))?)*)\s*(\/?)>|<|[^<]+/g;
const ATTR_RE = /([^\s"'<>/=]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'<>=`]+)))?/g;
const NAMED_ENTITIES: Record<string, string> = { quot: '"', apos: "'", lt: '<', gt: '>', amp: '&', nbsp: ' ' };

function decodeEntities(value: string): string {
  return value.replace(/&(#x[0-9a-f]+|#\d+|[a-z]+);/gi, (whole, body: string) => {
    if (body[0] !== '#') return NAMED_ENTITIES[body.toLowerCase()] ?? whole;
    const code = body[1] === 'x' || body[1] === 'X' ? Number.parseInt(body.slice(2), 16) : Number.parseInt(body.slice(1), 10);
    return Number.isFinite(code) && code > 0 && code <= 0x10ffff ? String.fromCodePoint(code) : '';
  });
}

function escapeMarkup(value: string): string {
  return value.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

function svgAttrAllowed(name: string, value: string): boolean {
  if (!ALLOWED_ATTRS.has(name) && !SAFE_ATTR_NAME_RE.test(name)) return false;
  if (name === 'href' && !LOCAL_REF_RE.test(value.trim())) return false;
  // CSS escapes could spell url( or javascript; only free-text data-/aria- values may hold them.
  if (value.includes('\\') && !SAFE_ATTR_NAME_RE.test(name)) return false;
  if (value.replace(LOCAL_URL_RE, '').replace(/\s/g, '').toLowerCase().includes('url(')) return false;
  if (name === 'style' && UNSAFE_STYLE_RE.test(value)) return false;
  return true;
}

function cleanAttrs(rawAttrs: string, isRoot: boolean): string {
  const seen = new Set<string>();
  let out = '';
  for (const m of rawAttrs.matchAll(ATTR_RE)) {
    const rawName = m[1];
    let name = rawName.toLowerCase();
    if (name === 'xlink:href') name = 'href';
    const value = decodeEntities(m[2] ?? m[3] ?? m[4] ?? '');
    if (seen.has(name) || (isRoot && name === 'style') || !svgAttrAllowed(name, value)) continue;
    seen.add(name);
    out += ` ${name === 'href' ? 'href' : rawName}="${escapeMarkup(value)}"`;
  }
  return out;
}

/** Allow-list SVG sanitizer run on every live F13 or DSL vector before it is rendered. */
export function sanitizeSvgMarkup(rawSvg: string): string {
  if (!rawSvg || rawSvg.length > MAX_SVG_CHARS) return '';
  const out: string[] = [];
  const open: string[] = [];
  let skipDepth = 0;
  for (const m of rawSvg.matchAll(TOKEN_RE)) {
    const [token, closeName, openName, rawAttrs, selfClosing] = m;
    if (closeName !== undefined) {
      if (skipDepth > 0) {
        skipDepth -= 1;
        continue;
      }
      const at = open.map((name) => name.toLowerCase()).lastIndexOf(closeName.toLowerCase());
      if (at === -1) continue;
      while (open.length > at) out.push(`</${open.pop()}>`);
      continue;
    }
    if (openName !== undefined) {
      const isSelfClosing = selfClosing === '/';
      const lower = openName.toLowerCase();
      // The first element must be <svg>; anything not listed is dropped with its subtree.
      const allowed = skipDepth === 0 && ALLOWED_TAGS.has(lower) && (open.length > 0 || lower === 'svg');
      if (!allowed) {
        if (!isSelfClosing) skipDepth += 1;
        continue;
      }
      out.push(`<${openName}${cleanAttrs(rawAttrs ?? '', open.length === 0)}${isSelfClosing ? '/>' : '>'}`);
      if (!isSelfClosing) open.push(openName);
      continue;
    }
    if (skipDepth > 0 || open.length === 0 || token.startsWith('<!') || token.startsWith('<?')) continue;
    out.push(token === '<' ? '&lt;' : escapeMarkup(decodeEntities(token)));
  }
  while (open.length > 0) out.push(`</${open.pop()}>`);
  return out.join('');
}

/** Extract interactive `data-part-*` metadata from any normalized SVG string. */
export function extractPartsFromSvg(svg: string): DrawingPartMeta[] {
  const parts: DrawingPartMeta[] = [];
  const vbMatch = svg.match(/viewBox\s*=\s*"([^"]+)"/i);
  let vw = 640;
  let vh = 380;
  if (vbMatch) {
    const nums = vbMatch[1].trim().split(/[\s,]+/).map(Number);
    if (nums.length === 4 && nums[2] > 0 && nums[3] > 0) {
      vw = nums[2];
      vh = nums[3];
    }
  }

  const groupRe = /<g\b([^>]*)>/gi;
  let match: RegExpExecArray | null = groupRe.exec(svg);
  let idx = 0;
  while (match !== null) {
    const attrs = match[1];
    const idMatch = attrs.match(/\bdata-part-id\s*=\s*"([^"]+)"/i) ?? attrs.match(/\bid\s*=\s*"([^"]+)"/i);
    if (idMatch) {
      const id = idMatch[1];
      const nameMatch = attrs.match(/\bdata-part-name\s*=\s*"([^"]+)"/i);
      const narrMatch = attrs.match(/\bdata-part-narration\s*=\s*"([^"]+)"/i);
      const cxMatch = attrs.match(/\bdata-cx\s*=\s*"([^"]+)"/i);
      const cyMatch = attrs.match(/\bdata-cy\s*=\s*"([^"]+)"/i);
      const cx = cxMatch ? Number.parseFloat(cxMatch[1]) : vw * ((idx + 1) / 5);
      const cy = cyMatch ? Number.parseFloat(cyMatch[1]) : vh * 0.5;
      parts.push({
        id,
        name: nameMatch ? nameMatch[1] : id,
        narration: narrMatch ? narrMatch[1] : `Highlighting ${nameMatch ? nameMatch[1] : id}.`,
        stroke_index: idx,
        cx: Number.isFinite(cx) ? cx : vw * 0.5,
        cy: Number.isFinite(cy) ? cy : vh * 0.5,
        cx_norm: Number.isFinite(cx) ? Math.max(0.05, Math.min(0.95, cx / vw)) : 0.5,
        cy_norm: Number.isFinite(cy) ? Math.max(0.08, Math.min(0.92, cy / vh)) : 0.5,
        color: 'ocean',
      });
      idx += 1;
    }
    match = groupRe.exec(svg);
  }
  return parts;
}

export const OFFLINE_SAMPLE_DRAWINGS: InteractiveDrawing[] = [
  {
    drawing_id: 'sample-er-tables',
    prompt: 'Explain how these tables relate',
    provider: 'sample-svg',
    model: 'BIP Vector DSL · Local',
    source_mode: 'offline',
    source_label: 'OFFLINE · INTERACTIVE SVG',
    kind: 'schema',
    title: 'Database Table Relationships (ER)',
    summary: 'Users own Orders (1:N), and each Order breaks into Line Items linked to Products.',
    width: 640,
    height: 380,
    ttfs_ms: 1,
    total_ms: 2,
    bytes_sent_cloud: 0,
    editable_svg: true,
    svg: `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 380" width="640" height="380" class="bib-interactive-svg">
  <rect x="0" y="0" width="640" height="380" rx="14" fill="rgba(12, 12, 15, 0.78)"/>
  <g id="p1" class="bib-draw-part" data-part-id="p1" data-part-name="users" data-part-narration="users holds each account primary key id and email." data-cx="116" data-cy="176">
    <rect class="bib-draw-stroke" x="36" y="118" width="160" height="116" rx="12" fill="rgba(255,201,143,0.14)" stroke="#FFC98F" stroke-width="2" style="--draw-delay:0ms;--path-len:552"/>
    <line class="bib-draw-stroke" x1="46" y1="150" x2="186" y2="150" stroke="#FFC98F" stroke-opacity="0.4" style="--draw-delay:40ms;--path-len:140"/>
    <text class="bib-draw-label" x="52" y="140" fill="#FFF4E6" font-size="13" font-weight="700" style="--draw-delay:60ms">users</text>
    <text class="bib-draw-sublabel" x="52" y="174" fill="#FFE7C8" font-size="11" style="--draw-delay:80ms">PK id · email · plan</text>
  </g>
  <g id="p2" class="bib-draw-part" data-part-id="p2" data-part-name="1:N relation" data-part-narration="Each user can place many orders through orders.user_id." data-cx="224" data-cy="168">
    <path class="bib-draw-stroke" d="M 196 176 Q 224 152 252 176" fill="none" stroke="#FFB547" stroke-width="2.4" stroke-linecap="round" style="--draw-delay:110ms;--path-len:80"/>
    <path class="bib-draw-stroke" d="M 242 170 L 252 176 L 242 182" fill="none" stroke="#FFB547" stroke-width="2.4" stroke-linecap="round" style="--draw-delay:160ms;--path-len:24"/>
    <rect class="bib-draw-label" x="204" y="138" width="40" height="20" rx="10" fill="#141418" stroke="#FFB547" stroke-width="1" style="--draw-delay:180ms"/>
    <text class="bib-draw-label" x="224" y="152" text-anchor="middle" fill="#FFF8E1" font-size="10.5" font-weight="600" style="--draw-delay:190ms">1 : N</text>
  </g>
  <g id="p3" class="bib-draw-part" data-part-id="p3" data-part-name="orders" data-part-narration="orders links back to users via user_id FK and tracks total cents." data-cx="334" data-cy="176">
    <rect class="bib-draw-stroke" x="254" y="118" width="160" height="116" rx="12" fill="rgba(91,242,166,0.14)" stroke="#5BF2A6" stroke-width="2" style="--draw-delay:220ms;--path-len:552"/>
    <line class="bib-draw-stroke" x1="264" y1="150" x2="404" y2="150" stroke="#5BF2A6" stroke-opacity="0.4" style="--draw-delay:260ms;--path-len:140"/>
    <text class="bib-draw-label" x="270" y="140" fill="#E6FFF6" font-size="13" font-weight="700" style="--draw-delay:280ms">orders</text>
    <text class="bib-draw-sublabel" x="270" y="174" fill="#A7F3D0" font-size="11" style="--draw-delay:300ms">PK id · FK user_id</text>
    <text class="bib-draw-sublabel" x="270" y="196" fill="#CFCAC1" font-size="11" style="--draw-delay:310ms">total_cents · status</text>
  </g>
  <g id="p4" class="bib-draw-part" data-part-id="p4" data-part-name="line_items" data-part-narration="line_items bridges orders and products with quantity and unit price." data-cx="536" data-cy="176">
    <path class="bib-draw-stroke" d="M 414 176 Q 440 152 466 176" fill="none" stroke="#F2EFE8" stroke-width="2.4" stroke-linecap="round" style="--draw-delay:330ms;--path-len:80"/>
    <rect class="bib-draw-stroke" x="468" y="118" width="140" height="116" rx="12" fill="rgba(242,239,232,0.15)" stroke="#F2EFE8" stroke-width="2" style="--draw-delay:360ms;--path-len:512"/>
    <text class="bib-draw-label" x="484" y="140" fill="#F2EFE8" font-size="13" font-weight="700" style="--draw-delay:410ms">line_items</text>
    <text class="bib-draw-sublabel" x="484" y="174" fill="#CFCAC1" font-size="11" style="--draw-delay:430ms">FK order_id · sku_id</text>
    <text class="bib-draw-sublabel" x="484" y="196" fill="#CFCAC1" font-size="11" style="--draw-delay:440ms">qty · unit_price</text>
  </g>
</svg>`,
    parts: [
      { id: 'p1', name: 'users', narration: 'users holds each account primary key id and email.', stroke_index: 0, cx: 116, cy: 176, cx_norm: 0.181, cy_norm: 0.463, color: 'ocean' },
      { id: 'p2', name: '1:N relation', narration: 'Each user can place many orders through orders.user_id.', stroke_index: 1, cx: 224, cy: 168, cx_norm: 0.35, cy_norm: 0.442, color: 'amber' },
      { id: 'p3', name: 'orders', narration: 'orders links back to users via user_id FK and tracks total cents.', stroke_index: 2, cx: 334, cy: 176, cx_norm: 0.522, cy_norm: 0.463, color: 'emerald' },
      { id: 'p4', name: 'line_items', narration: 'line_items bridges orders and products with quantity and unit price.', stroke_index: 3, cx: 536, cy: 176, cx_norm: 0.838, cy_norm: 0.463, color: 'violet' },
    ],
  },
  {
    drawing_id: 'sample-spending-chart',
    prompt: 'Chart my spending',
    provider: 'local-instant-dsl',
    model: 'BIP Vector DSL · Local',
    source_mode: 'offline',
    source_label: 'OFFLINE · LOCAL DSL',
    kind: 'chart',
    title: 'Monthly Spending Breakdown',
    summary: 'Housing leads at €1,250, followed by Food (€460), Travel (€290), and Tools (€140).',
    width: 640,
    height: 380,
    ttfs_ms: 1,
    total_ms: 1,
    bytes_sent_cloud: 0,
    editable_svg: true,
    svg: `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 380" width="640" height="380" class="bib-interactive-svg">
  <rect x="0" y="0" width="640" height="380" rx="14" fill="rgba(12, 12, 15, 0.78)"/>
  <line class="bib-draw-stroke" x1="48" y1="316" x2="592" y2="316" stroke="#8E8B85" stroke-opacity="0.55" stroke-width="1.5" style="--draw-delay:0ms;--path-len:544"/>
  <g id="p1" class="bib-draw-part" data-part-id="p1" data-part-name="Housing (€1,250)" data-part-narration="Housing takes the largest share at €1,250 (58% of monthly spend)." data-cx="128" data-cy="204">
    <rect class="bib-draw-stroke" x="84" y="92" width="88" height="224" rx="8" fill="rgba(255,201,143,0.16)" stroke="#FFC98F" stroke-width="2" style="--draw-delay:60ms;--path-len:624"/>
    <text class="bib-draw-label" x="128" y="82" text-anchor="middle" fill="#FFC98F" font-size="12" font-weight="700" style="--draw-delay:120ms">€1,250</text>
    <text class="bib-draw-sublabel" x="128" y="338" text-anchor="middle" fill="#FFF4E6" font-size="11.5" style="--draw-delay:130ms">Housing</text>
  </g>
  <g id="p2" class="bib-draw-part" data-part-id="p2" data-part-name="Food (€460)" data-part-narration="Groceries and dining come to €460 this month." data-cx="256" data-cy="265">
    <rect class="bib-draw-stroke" x="212" y="214" width="88" height="102" rx="8" fill="rgba(91,242,166,0.16)" stroke="#5BF2A6" stroke-width="2" style="--draw-delay:150ms;--path-len:380"/>
    <text class="bib-draw-label" x="256" y="204" text-anchor="middle" fill="#5BF2A6" font-size="12" font-weight="700" style="--draw-delay:210ms">€460</text>
    <text class="bib-draw-sublabel" x="256" y="338" text-anchor="middle" fill="#E6FFF6" font-size="11.5" style="--draw-delay:220ms">Food</text>
  </g>
  <g id="p3" class="bib-draw-part" data-part-id="p3" data-part-name="Travel (€290)" data-part-narration="Transit and train tickets total €290." data-cx="384" data-cy="281">
    <rect class="bib-draw-stroke" x="340" y="246" width="88" height="70" rx="8" fill="rgba(255,181,71,0.16)" stroke="#FFB547" stroke-width="2" style="--draw-delay:240ms;--path-len:316"/>
    <text class="bib-draw-label" x="384" y="236" text-anchor="middle" fill="#FFB547" font-size="12" font-weight="700" style="--draw-delay:290ms">€290</text>
    <text class="bib-draw-sublabel" x="384" y="338" text-anchor="middle" fill="#FFF8E1" font-size="11.5" style="--draw-delay:300ms">Travel</text>
  </g>
  <g id="p4" class="bib-draw-part" data-part-id="p4" data-part-name="Tools (€140)" data-part-narration="Software tools total €140—local AI with BIP costs €0." data-cx="512" data-cy="297">
    <rect class="bib-draw-stroke" x="468" y="278" width="88" height="38" rx="8" fill="rgba(242,239,232,0.18)" stroke="#F2EFE8" stroke-width="2" style="--draw-delay:330ms;--path-len:252"/>
    <text class="bib-draw-label" x="512" y="268" text-anchor="middle" fill="#F2EFE8" font-size="12" font-weight="700" style="--draw-delay:380ms">€140</text>
    <text class="bib-draw-sublabel" x="512" y="338" text-anchor="middle" fill="#F2EFE8" font-size="11.5" style="--draw-delay:390ms">Tools</text>
  </g>
</svg>`,
    parts: [
      { id: 'p1', name: 'Housing (€1,250)', narration: 'Housing takes the largest share at €1,250 (58% of monthly spend).', stroke_index: 0, cx: 128, cy: 204, cx_norm: 0.2, cy_norm: 0.537, color: 'ocean' },
      { id: 'p2', name: 'Food (€460)', narration: 'Groceries and dining come to €460 this month.', stroke_index: 1, cx: 256, cy: 265, cx_norm: 0.4, cy_norm: 0.697, color: 'emerald' },
      { id: 'p3', name: 'Travel (€290)', narration: 'Transit and train tickets total €290.', stroke_index: 2, cx: 384, cy: 281, cx_norm: 0.6, cy_norm: 0.739, color: 'amber' },
      { id: 'p4', name: 'Tools (€140)', narration: 'Software tools total €140—local AI with BIP costs €0.', stroke_index: 3, cx: 512, cy: 297, cx_norm: 0.8, cy_norm: 0.782, color: 'violet' },
    ],
  },
  {
    drawing_id: 'sample-code-flow',
    prompt: 'Diagram this code flow',
    provider: 'local-instant-dsl',
    model: 'BIP Vector DSL · Local',
    source_mode: 'offline',
    source_label: 'OFFLINE · LOCAL DSL',
    kind: 'flow',
    title: 'Request & Drawing Pipeline Flow',
    summary: 'Prompt + AX capture routes to F13 or local Qwen DSL, passes safety checks, and streams strokes live.',
    width: 640,
    height: 380,
    ttfs_ms: 1,
    total_ms: 2,
    bytes_sent_cloud: 0,
    editable_svg: true,
    svg: `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 380" width="640" height="380" class="bib-interactive-svg">
  <rect x="0" y="0" width="640" height="380" rx="14" fill="rgba(12, 12, 15, 0.78)"/>
  <g id="p1" class="bib-draw-part" data-part-id="p1" data-part-name="1. Capture" data-part-narration="Captures your prompt, lasso rect, and live AX tree." data-cx="102" data-cy="180">
    <rect class="bib-draw-stroke" x="34" y="136" width="136" height="88" rx="12" fill="rgba(255,201,143,0.14)" stroke="#FFC98F" stroke-width="2" style="--draw-delay:0ms;--path-len:448"/>
    <text class="bib-draw-label" x="102" y="174" text-anchor="middle" fill="#FFF4E6" font-size="13" font-weight="700" style="--draw-delay:60ms">1. Capture</text>
    <text class="bib-draw-sublabel" x="102" y="196" text-anchor="middle" fill="#FFE7C8" font-size="11" style="--draw-delay:80ms">Prompt + AX</text>
  </g>
  <g id="p2" class="bib-draw-part" data-part-id="p2" data-part-name="2. Model Router" data-part-narration="Routes to F13 SSE when online or local Qwen 4B/2B DSL offline." data-cx="290" data-cy="180">
    <path class="bib-draw-stroke" d="M 170 180 Q 194 162 218 180" fill="none" stroke="#FFC98F" stroke-width="2.2" style="--draw-delay:100ms;--path-len:64"/>
    <rect class="bib-draw-stroke" x="220" y="136" width="144" height="88" rx="12" fill="rgba(255,181,71,0.15)" stroke="#FFB547" stroke-width="2" style="--draw-delay:140ms;--path-len:464"/>
    <text class="bib-draw-label" x="292" y="174" text-anchor="middle" fill="#FFF8E1" font-size="13" font-weight="700" style="--draw-delay:190ms">2. Router</text>
    <text class="bib-draw-sublabel" x="292" y="196" text-anchor="middle" fill="#FDE68A" font-size="11" style="--draw-delay:210ms">F13 or Local DSL</text>
  </g>
  <g id="p3" class="bib-draw-part" data-part-id="p3" data-part-name="3. Live Overlay" data-part-narration="Sanitizes SVG, animates strokes, and points BIP at each part." data-cx="504" data-cy="180">
    <path class="bib-draw-stroke" d="M 364 180 Q 392 162 420 180" fill="none" stroke="#5BF2A6" stroke-width="2.2" style="--draw-delay:240ms;--path-len:72"/>
    <rect class="bib-draw-stroke" x="422" y="136" width="176" height="88" rx="12" fill="rgba(91,242,166,0.15)" stroke="#5BF2A6" stroke-width="2" style="--draw-delay:280ms;--path-len:528"/>
    <text class="bib-draw-label" x="510" y="174" text-anchor="middle" fill="#E6FFF6" font-size="13" font-weight="700" style="--draw-delay:330ms">3. Live Overlay</text>
    <text class="bib-draw-sublabel" x="510" y="196" text-anchor="middle" fill="#A7F3D0" font-size="11" style="--draw-delay:350ms">Draw-on + Point</text>
  </g>
</svg>`,
    parts: [
      { id: 'p1', name: '1. Capture', narration: 'Captures your prompt, lasso rect, and live AX tree.', stroke_index: 0, cx: 102, cy: 180, cx_norm: 0.159, cy_norm: 0.474, color: 'ocean' },
      { id: 'p2', name: '2. Model Router', narration: 'Routes to F13 SSE when online or local Qwen 4B/2B DSL offline.', stroke_index: 1, cx: 292, cy: 180, cx_norm: 0.456, cy_norm: 0.474, color: 'amber' },
      { id: 'p3', name: '3. Live Overlay', narration: 'Sanitizes SVG, animates strokes, and points BIP at each part.', stroke_index: 2, cx: 510, cy: 180, cx_norm: 0.797, cy_norm: 0.474, color: 'emerald' },
    ],
  },
];

export function matchOfflinePreviewDrawing(prompt: string): InteractiveDrawing {
  const low = prompt.toLowerCase();
  if (/(spend|budget|expense|cost|chart|ausgaben|kosten)/i.test(low)) {
    return OFFLINE_SAMPLE_DRAWINGS[1];
  }
  if (/(code|flow|pipeline|auth|api|architecture|loop|git)/i.test(low)) {
    return OFFLINE_SAMPLE_DRAWINGS[2];
  }
  return OFFLINE_SAMPLE_DRAWINGS[0];
}
