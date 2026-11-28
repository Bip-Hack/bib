/**
 * F13 Native SVG -> 3D `BotAvatar` Path Normalizer.
 *
 * Extracts the primary `<path d="...">` (or shape primitive) from raw F13 SVG
 * output or raw SVG path strings, computes exact geometric bounds (including
 * cubic/quadratic Bézier extrema and elliptical arcs), and uniformly scales +
 * centers coordinates into the `100x100` body box centered on `(50, 50)`
 * required by `bot-avatars`'s `path` prop.
 */

export interface PathBounds {
  minX: number;
  minY: number;
  maxX: number;
  maxY: number;
  width: number;
  height: number;
  centerX: number;
  centerY: number;
}

export interface NormalizeSvgOptions {
  /**
   * Maximum span along the dominant axis inside the 100x100 box.
   * Defaults to `84` (spanning `[8, 92]`), matching `bot-avatars` built-in
   * silhouettes so 3D cushion extrusion and plush `fabric` fur fibres never clip.
   */
  targetSpan?: number;
  /** Target center X in body units. Default `50`. */
  centerX?: number;
  /** Target center Y in body units. Default `50`. */
  centerY?: number;
  /** Merge all foreground `<path>` elements instead of picking primary path. Default `false`. */
  combinePaths?: boolean;
}

export interface NormalizedSvgResult {
  /** Normalized SVG `d` string centered on `(50, 50)` inside `100x100`. */
  path: string;
  /** Raw extracted `d` string prior to coordinate normalization. */
  rawPath: string;
  /** Bounding box of the normalized path in `100x100` space. */
  bounds: PathBounds;
  /** Bounding box of the raw source path before normalization. */
  sourceBounds: PathBounds;
}

type AbsCommand =
  | { code: 'M'; x: number; y: number }
  | { code: 'L'; x: number; y: number }
  | { code: 'C'; x1: number; y1: number; x2: number; y2: number; x: number; y: number }
  | { code: 'Q'; x1: number; y1: number; x: number; y: number }
  | {
      code: 'A';
      rx: number;
      ry: number;
      rot: number;
      largeArc: 0 | 1;
      sweep: 0 | 1;
      x: number;
      y: number;
    }
  | { code: 'Z' };

interface RawTokenCommand {
  cmd: string;
  args: number[];
}

const FALLBACK_PLUSH_ORB = 'M50 8A42 42 0 1 1 50 92A42 42 0 1 1 50 8Z';

function round2(n: number): number {
  const r = Math.round(n * 100) / 100;
  return Object.is(r, -0) ? 0 : r;
}

function fmt(n: number): string {
  return String(round2(n));
}

function stripCodeFences(raw: string): string {
  const trimmed = raw.trim();
  const fenceMatch = trimmed.match(/^```(?:svg|xml|html)?\s*([\s\S]*?)\s*```$/i);
  return fenceMatch ? fenceMatch[1].trim() : trimmed;
}

function parseAttr(tag: string, name: string): string | null {
  const re = new RegExp(`\\b${name}\\s*=\\s*(?:"([^"]*)"|'([^']*)')`, 'i');
  const m = tag.match(re);
  if (!m) return null;
  return (m[1] ?? m[2] ?? '').trim();
}

function parseNumAttr(tag: string, name: string, fallback = 0): number {
  const raw = parseAttr(tag, name);
  if (!raw) return fallback;
  const val = Number.parseFloat(raw);
  return Number.isFinite(val) ? val : fallback;
}

function parseViewBox(svg: string): [number, number, number, number] | null {
  const svgTag = svg.match(/<svg\b[^>]*>/i)?.[0];
  if (!svgTag) return null;
  const vb = parseAttr(svgTag, 'viewBox');
  if (!vb) {
    const w = parseNumAttr(svgTag, 'width', NaN);
    const h = parseNumAttr(svgTag, 'height', NaN);
    if (Number.isFinite(w) && Number.isFinite(h) && w > 0 && h > 0) {
      return [0, 0, w, h];
    }
    return null;
  }
  const parts = vb
    .trim()
    .split(/[\s,]+/)
    .map(Number);
  if (parts.length === 4 && parts.every((n) => Number.isFinite(n)) && parts[2] > 0 && parts[3] > 0) {
    return [parts[0], parts[1], parts[2], parts[3]];
  }
  return null;
}

function shapePrimitivesToPaths(svg: string): string[] {
  const out: string[] = [];

  for (const m of svg.matchAll(/<circle\b[^>]*>/gi)) {
    const tag = m[0];
    const cx = parseNumAttr(tag, 'cx', 50);
    const cy = parseNumAttr(tag, 'cy', 50);
    const r = parseNumAttr(tag, 'r', 0);
    if (r > 0) {
      out.push(
        `M${cx} ${cy - r}A${r} ${r} 0 1 1 ${cx} ${cy + r}A${r} ${r} 0 1 1 ${cx} ${cy - r}Z`,
      );
    }
  }

  for (const m of svg.matchAll(/<ellipse\b[^>]*>/gi)) {
    const tag = m[0];
    const cx = parseNumAttr(tag, 'cx', 50);
    const cy = parseNumAttr(tag, 'cy', 50);
    const rx = parseNumAttr(tag, 'rx', 0);
    const ry = parseNumAttr(tag, 'ry', 0);
    if (rx > 0 && ry > 0) {
      out.push(
        `M${cx} ${cy - ry}A${rx} ${ry} 0 1 1 ${cx} ${cy + ry}A${rx} ${ry} 0 1 1 ${cx} ${cy - ry}Z`,
      );
    }
  }

  for (const m of svg.matchAll(/<polygon\b[^>]*>/gi)) {
    const pts = parseAttr(m[0], 'points');
    if (!pts) continue;
    const nums = pts
      .trim()
      .split(/[\s,]+/)
      .map(Number)
      .filter((n) => Number.isFinite(n));
    if (nums.length >= 6) {
      const segs: string[] = [`M${nums[0]} ${nums[1]}`];
      for (let i = 2; i + 1 < nums.length; i += 2) {
        segs.push(`L${nums[i]} ${nums[i + 1]}`);
      }
      segs.push('Z');
      out.push(segs.join(''));
    }
  }

  for (const m of svg.matchAll(/<rect\b[^>]*>/gi)) {
    const tag = m[0];
    const x = parseNumAttr(tag, 'x', 0);
    const y = parseNumAttr(tag, 'y', 0);
    const w = parseNumAttr(tag, 'width', 0);
    const h = parseNumAttr(tag, 'height', 0);
    const rx = Math.min(parseNumAttr(tag, 'rx', 0), w / 2, h / 2);
    if (w > 0 && h > 0) {
      if (rx > 0) {
        out.push(
          `M${x + rx} ${y}H${x + w - rx}A${rx} ${rx} 0 0 1 ${x + w} ${y + rx}V${y + h - rx}A${rx} ${rx} 0 0 1 ${x + w - rx} ${y + h}H${x + rx}A${rx} ${rx} 0 0 1 ${x} ${y + h - rx}V${y + rx}A${rx} ${rx} 0 0 1 ${x + rx} ${y}Z`,
        );
      } else {
        out.push(`M${x} ${y}H${x + w}V${y + h}H${x}Z`);
      }
    }
  }

  return out;
}

function skipSeparators(src: string, pos: number): number {
  let i = pos;
  while (i < src.length) {
    const ch = src.charCodeAt(i);
    if (ch === 32 || ch === 9 || ch === 10 || ch === 13 || ch === 44) {
      i += 1;
    } else {
      break;
    }
  }
  return i;
}

function readNumber(src: string, pos: number): { value: number; next: number } | null {
  let i = skipSeparators(src, pos);
  if (i >= src.length) return null;

  const start = i;
  if (src[i] === '+' || src[i] === '-') {
    i += 1;
  }

  let hasDigits = false;
  while (i < src.length && src.charCodeAt(i) >= 48 && src.charCodeAt(i) <= 57) {
    hasDigits = true;
    i += 1;
  }

  if (i < src.length && src[i] === '.') {
    i += 1;
    while (i < src.length && src.charCodeAt(i) >= 48 && src.charCodeAt(i) <= 57) {
      hasDigits = true;
      i += 1;
    }
  }

  if (!hasDigits) return null;

  if (i < src.length && (src[i] === 'e' || src[i] === 'E')) {
    let exp = i + 1;
    if (exp < src.length && (src[exp] === '+' || src[exp] === '-')) {
      exp += 1;
    }
    let expDigits = false;
    while (exp < src.length && src.charCodeAt(exp) >= 48 && src.charCodeAt(exp) <= 57) {
      expDigits = true;
      exp += 1;
    }
    if (expDigits) {
      i = exp;
    }
  }

  const value = Number.parseFloat(src.slice(start, i));
  if (!Number.isFinite(value)) return null;
  return { value, next: i };
}

function readFlag(src: string, pos: number): { value: 0 | 1; next: number } | null {
  const i = skipSeparators(src, pos);
  if (i >= src.length) return null;
  if (src[i] === '0') return { value: 0, next: i + 1 };
  if (src[i] === '1') return { value: 1, next: i + 1 };
  return null;
}

const PARAM_COUNTS: Record<string, number> = {
  M: 2,
  L: 2,
  H: 1,
  V: 1,
  C: 6,
  S: 4,
  Q: 4,
  T: 2,
  A: 7,
  Z: 0,
};

function tokenizeSvgPath(d: string): RawTokenCommand[] {
  const out: RawTokenCommand[] = [];
  let i = 0;
  const len = d.length;

  while (i < len) {
    i = skipSeparators(d, i);
    if (i >= len) break;

    const cmd = d[i];
    const upper = cmd.toUpperCase();
    if (!(upper in PARAM_COUNTS)) {
      // Skip unexpected token character cleanly
      i += 1;
      continue;
    }
    i += 1;

    const arity = PARAM_COUNTS[upper];
    if (arity === 0) {
      out.push({ cmd, args: [] });
      continue;
    }

    let firstTuple = true;
    while (i < len) {
      const tuple: number[] = [];
      let cursor = i;
      let ok = true;

      for (let p = 0; p < arity; p += 1) {
        if (upper === 'A' && (p === 3 || p === 4)) {
          const flag = readFlag(d, cursor);
          if (!flag) {
            ok = false;
            break;
          }
          tuple.push(flag.value);
          cursor = flag.next;
        } else {
          const num = readNumber(d, cursor);
          if (!num) {
            ok = false;
            break;
          }
          tuple.push(num.value);
          cursor = num.next;
        }
      }

      if (!ok) break;
      const effectiveCmd =
        !firstTuple && cmd === 'M' ? 'L' : !firstTuple && cmd === 'm' ? 'l' : cmd;
      out.push({ cmd: effectiveCmd, args: tuple });
      i = cursor;
      firstTuple = false;
    }
  }

  return out;
}

function toAbsoluteCommands(tokens: RawTokenCommand[]): AbsCommand[] {
  const abs: AbsCommand[] = [];
  let cx = 0;
  let cy = 0;
  let sx = 0;
  let sy = 0;
  let lastCtrlX = 0;
  let lastCtrlY = 0;
  let prevUpper = '';

  for (const { cmd, args } of tokens) {
    const rel = cmd === cmd.toLowerCase();
    const upper = cmd.toUpperCase();

    switch (upper) {
      case 'M': {
        const x = (rel ? cx : 0) + args[0];
        const y = (rel ? cy : 0) + args[1];
        abs.push({ code: 'M', x, y });
        cx = x;
        cy = y;
        sx = x;
        sy = y;
        lastCtrlX = x;
        lastCtrlY = y;
        break;
      }
      case 'L': {
        const x = (rel ? cx : 0) + args[0];
        const y = (rel ? cy : 0) + args[1];
        abs.push({ code: 'L', x, y });
        cx = x;
        cy = y;
        lastCtrlX = x;
        lastCtrlY = y;
        break;
      }
      case 'H': {
        const x = (rel ? cx : 0) + args[0];
        abs.push({ code: 'L', x, y: cy });
        cx = x;
        lastCtrlX = x;
        lastCtrlY = cy;
        break;
      }
      case 'V': {
        const y = (rel ? cy : 0) + args[0];
        abs.push({ code: 'L', x: cx, y });
        cy = y;
        lastCtrlX = cx;
        lastCtrlY = y;
        break;
      }
      case 'C': {
        const ox = rel ? cx : 0;
        const oy = rel ? cy : 0;
        const x1 = ox + args[0];
        const y1 = oy + args[1];
        const x2 = ox + args[2];
        const y2 = oy + args[3];
        const x = ox + args[4];
        const y = oy + args[5];
        abs.push({ code: 'C', x1, y1, x2, y2, x, y });
        lastCtrlX = x2;
        lastCtrlY = y2;
        cx = x;
        cy = y;
        break;
      }
      case 'S': {
        const ox = rel ? cx : 0;
        const oy = rel ? cy : 0;
        const x1 = prevUpper === 'C' || prevUpper === 'S' ? 2 * cx - lastCtrlX : cx;
        const y1 = prevUpper === 'C' || prevUpper === 'S' ? 2 * cy - lastCtrlY : cy;
        const x2 = ox + args[0];
        const y2 = oy + args[1];
        const x = ox + args[2];
        const y = oy + args[3];
        abs.push({ code: 'C', x1, y1, x2, y2, x, y });
        lastCtrlX = x2;
        lastCtrlY = y2;
        cx = x;
        cy = y;
        break;
      }
      case 'Q': {
        const ox = rel ? cx : 0;
        const oy = rel ? cy : 0;
        const x1 = ox + args[0];
        const y1 = oy + args[1];
        const x = ox + args[2];
        const y = oy + args[3];
        abs.push({ code: 'Q', x1, y1, x, y });
        lastCtrlX = x1;
        lastCtrlY = y1;
        cx = x;
        cy = y;
        break;
      }
      case 'T': {
        const ox = rel ? cx : 0;
        const oy = rel ? cy : 0;
        const x1 = prevUpper === 'Q' || prevUpper === 'T' ? 2 * cx - lastCtrlX : cx;
        const y1 = prevUpper === 'Q' || prevUpper === 'T' ? 2 * cy - lastCtrlY : cy;
        const x = ox + args[0];
        const y = oy + args[1];
        abs.push({ code: 'Q', x1, y1, x, y });
        lastCtrlX = x1;
        lastCtrlY = y1;
        cx = x;
        cy = y;
        break;
      }
      case 'A': {
        const ox = rel ? cx : 0;
        const oy = rel ? cy : 0;
        const rx = Math.abs(args[0]);
        const ry = Math.abs(args[1]);
        const rot = args[2];
        const largeArc: 0 | 1 = args[3] ? 1 : 0;
        const sweep: 0 | 1 = args[4] ? 1 : 0;
        const x = ox + args[5];
        const y = oy + args[6];
        if (rx < 1e-6 || ry < 1e-6) {
          abs.push({ code: 'L', x, y });
        } else {
          abs.push({ code: 'A', rx, ry, rot, largeArc, sweep, x, y });
        }
        cx = x;
        cy = y;
        lastCtrlX = x;
        lastCtrlY = y;
        break;
      }
      case 'Z': {
        abs.push({ code: 'Z' });
        cx = sx;
        cy = sy;
        lastCtrlX = cx;
        lastCtrlY = cy;
        break;
      }
    }

    prevUpper = upper;
  }

  return abs;
}

function evalQuad(p0: number, p1: number, p2: number, t: number): number {
  const mt = 1 - t;
  return mt * mt * p0 + 2 * mt * t * p1 + t * t * p2;
}

function evalCubic(p0: number, p1: number, p2: number, p3: number, t: number): number {
  const mt = 1 - t;
  return (
    mt * mt * mt * p0 +
    3 * mt * mt * t * p1 +
    3 * mt * t * t * p2 +
    t * t * t * p3
  );
}

function cubicExtremaT(p0: number, p1: number, p2: number, p3: number): number[] {
  const a = -p0 + 3 * p1 - 3 * p2 + p3;
  const b = 2 * (p0 - 2 * p1 + p2);
  const c = p1 - p0;
  const ts: number[] = [];

  if (Math.abs(a) < 1e-9) {
    if (Math.abs(b) > 1e-9) {
      const t = -c / b;
      if (t > 0 && t < 1) ts.push(t);
    }
    return ts;
  }

  const disc = b * b - 4 * a * c;
  if (disc < 0) return ts;
  const root = Math.sqrt(disc);
  const t1 = (-b + root) / (2 * a);
  const t2 = (-b - root) / (2 * a);
  if (t1 > 0 && t1 < 1) ts.push(t1);
  if (t2 > 0 && t2 < 1) ts.push(t2);
  return ts;
}

/** W3C SVG F.6.5 / F.6.6 endpoint-to-center elliptical arc sampler. */
function sampleArcPoints(
  x1: number,
  y1: number,
  rxIn: number,
  ryIn: number,
  phiDeg: number,
  largeArc: 0 | 1,
  sweep: 0 | 1,
  x2: number,
  y2: number,
  onPoint: (x: number, y: number) => void,
): void {
  if (Math.hypot(x2 - x1, y2 - y1) < 1e-7) return;
  let rx = Math.abs(rxIn);
  let ry = Math.abs(ryIn);

  const phi = (phiDeg * Math.PI) / 180;
  const cosPhi = Math.cos(phi);
  const sinPhi = Math.sin(phi);

  const dx2 = (x1 - x2) / 2;
  const dy2 = (y1 - y2) / 2;
  const x1p = cosPhi * dx2 + sinPhi * dy2;
  const y1p = -sinPhi * dx2 + cosPhi * dy2;

  const rxSq = rx * rx;
  const rySq = ry * ry;
  const x1pSq = x1p * x1p;
  const y1pSq = y1p * y1p;

  const lambda = x1pSq / rxSq + y1pSq / rySq;
  if (lambda > 1) {
    const scale = Math.sqrt(lambda);
    rx *= scale;
    ry *= scale;
  }

  const rx2 = rx * rx;
  const ry2 = ry * ry;
  const num = Math.max(0, rx2 * ry2 - rx2 * y1pSq - ry2 * x1pSq);
  const den = rx2 * y1pSq + ry2 * x1pSq;
  const rad = den > 1e-12 ? Math.sqrt(num / den) : 0;
  const sign = largeArc === sweep ? -1 : 1;

  const cxp = sign * rad * ((rx * y1p) / ry);
  const cyp = sign * rad * (-(ry * x1p) / rx);

  const centerX = cosPhi * cxp - sinPhi * cyp + (x1 + x2) / 2;
  const centerY = sinPhi * cxp + cosPhi * cyp + (y1 + y2) / 2;

  const vecAngle = (ux: number, uy: number, vx: number, vy: number): number => {
    const dot = ux * vx + uy * vy;
    const len = Math.hypot(ux, uy) * Math.hypot(vx, vy);
    const clamped = Math.min(1, Math.max(-1, len > 0 ? dot / len : 1));
    const ang = Math.acos(clamped);
    return ux * vy - uy * vx < 0 ? -ang : ang;
  };

  const ux = (x1p - cxp) / rx;
  const uy = (y1p - cyp) / ry;
  const vx = (-x1p - cxp) / rx;
  const vy = (-y1p - cyp) / ry;

  const theta1 = vecAngle(1, 0, ux, uy);
  let dTheta = vecAngle(ux, uy, vx, vy);

  if (!sweep && dTheta > 0) dTheta -= 2 * Math.PI;
  if (sweep && dTheta < 0) dTheta += 2 * Math.PI;

  const steps = 32;
  for (let s = 1; s < steps; s += 1) {
    const theta = theta1 + (dTheta * s) / steps;
    const ct = Math.cos(theta);
    const st = Math.sin(theta);
    const px = cosPhi * rx * ct - sinPhi * ry * st + centerX;
    const py = sinPhi * rx * ct + cosPhi * ry * st + centerY;
    onPoint(px, py);
  }
}

export function computeCommandsBounds(commands: AbsCommand[]): PathBounds {
  let minX = Number.POSITIVE_INFINITY;
  let minY = Number.POSITIVE_INFINITY;
  let maxX = Number.NEGATIVE_INFINITY;
  let maxY = Number.NEGATIVE_INFINITY;

  const include = (x: number, y: number) => {
    if (!Number.isFinite(x) || !Number.isFinite(y)) return;
    if (x < minX) minX = x;
    if (y < minY) minY = y;
    if (x > maxX) maxX = x;
    if (y > maxY) maxY = y;
  };

  let px = 0;
  let py = 0;
  let sx = 0;
  let sy = 0;

  for (const cmd of commands) {
    switch (cmd.code) {
      case 'M':
        px = cmd.x;
        py = cmd.y;
        sx = cmd.x;
        sy = cmd.y;
        break;
      case 'L':
        include(px, py);
        include(cmd.x, cmd.y);
        px = cmd.x;
        py = cmd.y;
        break;
      case 'Q': {
        include(px, py);
        include(cmd.x, cmd.y);
        const denomX = px - 2 * cmd.x1 + cmd.x;
        if (Math.abs(denomX) > 1e-9) {
          const tx = (px - cmd.x1) / denomX;
          if (tx > 0 && tx < 1) include(evalQuad(px, cmd.x1, cmd.x, tx), py);
        }
        const denomY = py - 2 * cmd.y1 + cmd.y;
        if (Math.abs(denomY) > 1e-9) {
          const ty = (py - cmd.y1) / denomY;
          if (ty > 0 && ty < 1) include(px, evalQuad(py, cmd.y1, cmd.y, ty));
        }
        px = cmd.x;
        py = cmd.y;
        break;
      }
      case 'C': {
        include(px, py);
        include(cmd.x, cmd.y);
        for (const tx of cubicExtremaT(px, cmd.x1, cmd.x2, cmd.x)) {
          include(evalCubic(px, cmd.x1, cmd.x2, cmd.x, tx), evalCubic(py, cmd.y1, cmd.y2, cmd.y, tx));
        }
        for (const ty of cubicExtremaT(py, cmd.y1, cmd.y2, cmd.y)) {
          include(evalCubic(px, cmd.x1, cmd.x2, cmd.x, ty), evalCubic(py, cmd.y1, cmd.y2, cmd.y, ty));
        }
        px = cmd.x;
        py = cmd.y;
        break;
      }
      case 'A':
        include(px, py);
        include(cmd.x, cmd.y);
        sampleArcPoints(
          px,
          py,
          cmd.rx,
          cmd.ry,
          cmd.rot,
          cmd.largeArc,
          cmd.sweep,
          cmd.x,
          cmd.y,
          include,
        );
        px = cmd.x;
        py = cmd.y;
        break;
      case 'Z':
        px = sx;
        py = sy;
        break;
    }
  }

  // Fallback if path only had moveto commands
  if (!Number.isFinite(minX)) {
    for (const cmd of commands) {
      if (cmd.code === 'M') include(cmd.x, cmd.y);
    }
  }

  if (!Number.isFinite(minX)) {
    return {
      minX: 8,
      minY: 8,
      maxX: 92,
      maxY: 92,
      width: 84,
      height: 84,
      centerX: 50,
      centerY: 50,
    };
  }

  const width = Math.max(0, maxX - minX);
  const height = Math.max(0, maxY - minY);
  return {
    minX,
    minY,
    maxX,
    maxY,
    width,
    height,
    centerX: (minX + maxX) / 2,
    centerY: (minY + maxY) / 2,
  };
}

function isFullFrameBackgroundRect(
  commands: AbsCommand[],
  bounds: PathBounds,
  viewBox: [number, number, number, number] | null,
): boolean {
  if (!viewBox) return false;
  const drawCmds = commands.filter((c) => c.code !== 'M' && c.code !== 'Z');
  if (drawCmds.length > 4 || !drawCmds.every((c) => c.code === 'L')) return false;
  const [vx, vy, vw, vh] = viewBox;
  return (
    bounds.width >= vw * 0.94 &&
    bounds.height >= vh * 0.94 &&
    Math.abs(bounds.minX - vx) <= vw * 0.05 &&
    Math.abs(bounds.minY - vy) <= vh * 0.05
  );
}

/**
 * Extracts the primary `<path d="...">` string from raw SVG markup (or returns
 * raw path data directly when given a `d` string).
 */
export function extractPrimaryPath(svgOrPath: string, combinePaths = false): string {
  const cleaned = stripCodeFences(svgOrPath);
  if (!cleaned) return FALLBACK_PLUSH_ORB;

  const looksLikeMarkup = /<(?:svg|path|circle|ellipse|polygon|rect|g)\b/i.test(cleaned);
  if (!looksLikeMarkup) {
    return cleaned;
  }

  const viewBox = parseViewBox(cleaned);
  interface Candidate {
    d: string;
    fillNone: boolean;
    commands: AbsCommand[];
    bounds: PathBounds;
    area: number;
  }

  const candidates: Candidate[] = [];
  for (const m of cleaned.matchAll(/<path\b[^>]*>/gi)) {
    const tag = m[0];
    const d = parseAttr(tag, 'd');
    if (!d) continue;
    const fillAttr = parseAttr(tag, 'fill');
    const styleAttr = parseAttr(tag, 'style') ?? '';
    const fillNone =
      fillAttr?.toLowerCase() === 'none' || /fill\s*:\s*none/i.test(styleAttr);
    const commands = toAbsoluteCommands(tokenizeSvgPath(d));
    const bounds = computeCommandsBounds(commands);
    const area = bounds.width * bounds.height;
    if (area > 0) {
      candidates.push({ d, fillNone, commands, bounds, area });
    }
  }

  if (candidates.length === 0) {
    for (const primD of shapePrimitivesToPaths(cleaned)) {
      const commands = toAbsoluteCommands(tokenizeSvgPath(primD));
      const bounds = computeCommandsBounds(commands);
      const area = bounds.width * bounds.height;
      if (area > 0) {
        candidates.push({ d: primD, fillNone: false, commands, bounds, area });
      }
    }
  }

  if (candidates.length === 0) {
    return FALLBACK_PLUSH_ORB;
  }

  const filled = candidates.filter((c) => !c.fillNone);
  let pool = filled.length > 0 ? filled : candidates;

  if (pool.length > 1) {
    const nonBg = pool.filter(
      (c) => !isFullFrameBackgroundRect(c.commands, c.bounds, viewBox),
    );
    if (nonBg.length > 0) {
      pool = nonBg;
    }
  }

  if (combinePaths && pool.length > 1) {
    return pool.map((c) => c.d.trim()).join(' ');
  }

  pool.sort((a, b) => b.area - a.area);
  return pool[0].d;
}

function serializeCommands(commands: AbsCommand[]): string {
  const parts: string[] = [];
  for (const cmd of commands) {
    switch (cmd.code) {
      case 'M':
        parts.push(`M${fmt(cmd.x)} ${fmt(cmd.y)}`);
        break;
      case 'L':
        parts.push(`L${fmt(cmd.x)} ${fmt(cmd.y)}`);
        break;
      case 'Q':
        parts.push(`Q${fmt(cmd.x1)} ${fmt(cmd.y1)} ${fmt(cmd.x)} ${fmt(cmd.y)}`);
        break;
      case 'C':
        parts.push(
          `C${fmt(cmd.x1)} ${fmt(cmd.y1)} ${fmt(cmd.x2)} ${fmt(cmd.y2)} ${fmt(cmd.x)} ${fmt(cmd.y)}`,
        );
        break;
      case 'A':
        parts.push(
          `A${fmt(cmd.rx)} ${fmt(cmd.ry)} ${fmt(cmd.rot)} ${cmd.largeArc} ${cmd.sweep} ${fmt(cmd.x)} ${fmt(cmd.y)}`,
        );
        break;
      case 'Z':
        parts.push('Z');
        break;
    }
  }

  // Ensure closed outline so Path2D fills a solid 3D plush body
  if (parts.length > 0 && parts[parts.length - 1] !== 'Z') {
    parts.push('Z');
  }
  return parts.join('');
}

/**
 * Normalizes raw SVG markup or an SVG `d` path string into `bot-avatars`'s
 * `100x100` body box centered on `(50, 50)`, returning rich bounds metadata.
 */
export function normalizeSvgToBotPath(
  svgOrPath: string,
  options: NormalizeSvgOptions = {},
): NormalizedSvgResult {
  const targetSpan = Math.min(94, Math.max(32, options.targetSpan ?? 84));
  const targetCx = options.centerX ?? 50;
  const targetCy = options.centerY ?? 50;

  const rawPath = extractPrimaryPath(svgOrPath, options.combinePaths ?? false);
  const absCommands = toAbsoluteCommands(tokenizeSvgPath(rawPath));
  const sourceBounds = computeCommandsBounds(absCommands);

  const dominantSpan = Math.max(sourceBounds.width, sourceBounds.height);
  if (absCommands.length === 0 || dominantSpan < 1e-5) {
    const fallbackCmds = toAbsoluteCommands(tokenizeSvgPath(FALLBACK_PLUSH_ORB));
    const fbBounds = computeCommandsBounds(fallbackCmds);
    return {
      path: FALLBACK_PLUSH_ORB,
      rawPath,
      bounds: fbBounds,
      sourceBounds: fbBounds,
    };
  }

  const scale = targetSpan / dominantSpan;
  const tx = (x: number) => (x - sourceBounds.centerX) * scale + targetCx;
  const ty = (y: number) => (y - sourceBounds.centerY) * scale + targetCy;

  const transformed: AbsCommand[] = absCommands.map((cmd): AbsCommand => {
    switch (cmd.code) {
      case 'M':
        return { code: 'M', x: tx(cmd.x), y: ty(cmd.y) };
      case 'L':
        return { code: 'L', x: tx(cmd.x), y: ty(cmd.y) };
      case 'Q':
        return {
          code: 'Q',
          x1: tx(cmd.x1),
          y1: ty(cmd.y1),
          x: tx(cmd.x),
          y: ty(cmd.y),
        };
      case 'C':
        return {
          code: 'C',
          x1: tx(cmd.x1),
          y1: ty(cmd.y1),
          x2: tx(cmd.x2),
          y2: ty(cmd.y2),
          x: tx(cmd.x),
          y: ty(cmd.y),
        };
      case 'A':
        return {
          code: 'A',
          rx: cmd.rx * scale,
          ry: cmd.ry * scale,
          rot: cmd.rot,
          largeArc: cmd.largeArc,
          sweep: cmd.sweep,
          x: tx(cmd.x),
          y: ty(cmd.y),
        };
      case 'Z':
        return { code: 'Z' };
    }
  });

  const normalizedPath = serializeCommands(transformed);
  const roundedCommands = toAbsoluteCommands(tokenizeSvgPath(normalizedPath));
  const bounds = computeCommandsBounds(roundedCommands);

  return {
    path: normalizedPath,
    rawPath,
    bounds,
    sourceBounds,
  };
}

/** Convenience helper returning the normalized `100x100` SVG `d` string directly. */
export function normalizeSvgPath(
  svgOrPath: string,
  options?: NormalizeSvgOptions,
): string {
  return normalizeSvgToBotPath(svgOrPath, options).path;
}
