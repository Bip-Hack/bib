// BIP engine: one creature, one canvas, one material.
// Sections ask for a mood; the engine springs the whole body into that pose.
// The droplet can leave the notch, travel to any DOM element, sharpen into a
// pointer, grow a label, and flow back home.

import { FRAG, VERT, WAVE_BARS } from './shader';
import { type Layout, type Mood, type Pose, makeLayout, pose } from './moods';
import { DANGER, THEMES, THINK, hexToRgb, type EyeTheme, type RGB } from './themes';

class Spring {
  x: number;
  v = 0;
  target: number;
  constructor(
    x: number,
    public response = 0.42,
    public damping = 0.8,
  ) {
    this.x = x;
    this.target = x;
  }
  step(dt: number) {
    const w = (2 * Math.PI) / this.response;
    const a = w * w * (this.target - this.x) - 2 * this.damping * w * this.v;
    this.v += a * dt;
    this.x += this.v * dt;
  }
  snap(x: number) {
    this.x = x;
    this.target = x;
    this.v = 0;
  }
  set(response: number, damping: number) {
    this.response = response;
    this.damping = damping;
  }
}

type Vec = { x: Spring; y: Spring };
const vec = (x: number, y: number, r = 0.42, d = 0.8): Vec => ({ x: new Spring(x, r, d), y: new Spring(y, r, d) });

export type RectGetter = () => DOMRect | null;

export interface PointOptions {
  label?: string;
  /** Preferred label side. Falls back when it does not fit. */
  side?: 'left' | 'right';
  /** Direction the pointer comes in from (normalised internally). */
  approach?: [number, number];
}

type DropMode = 'none' | 'emerge' | 'travel' | 'point' | 'home';

interface Request {
  mood: Mood;
  card?: { w: number; h: number };
  seq: number;
}

const POSE_KEYS = ['bodyW', 'bodyH', 'bodyR', 'ax', 'ay', 'gap', 'eyeW', 'eyeH', 'happy', 'lidL', 'lidR', 'tiltL', 'tiltR', 'bright', 'wave', 'rimHeat', 'shimmer', 'pool'] as const;
type PoseKey = (typeof POSE_KEYS)[number];

const clamp = (v: number, a: number, b: number) => Math.min(b, Math.max(a, v));
const ease = (t: number) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);

function bez(p0: number, p1: number, p2: number, p3: number, t: number) {
  const u = 1 - t;
  return u * u * u * p0 + 3 * u * u * t * p1 + 3 * u * t * t * p2 + t * t * t * p3;
}

export class BipEngine {
  ok = false;
  reduced = false;
  theme: EyeTheme = 'ember';
  mood: Mood = 'idle';

  private canvas: HTMLCanvasElement | null = null;
  private gl: WebGL2RenderingContext | null = null;
  private loc: Record<string, WebGLUniformLocation | null> = {};
  private raf = 0;
  private last = 0;
  /** Engine clock (ms). Advances by frame time x timeScale, so slow motion is exact. */
  private clock = 0;
  /** 1 = real time. Dev builds expose it for frame-accurate captures. */
  timeScale = 1;
  private waits: { until: number; token: number; res: (ok: boolean) => void }[] = [];
  private dpr = 1;
  private layout: Layout = makeLayout(1440, 900);

  private requests = new Map<string, Request>();
  private seq = 0;
  private celebrateUntil = 0;
  private listeners = new Set<(m: Mood) => void>();

  private p: Record<PoseKey, Spring>;
  private cur: Pose;
  private core: RGB = [1, 0.886, 0.78];
  private glow: RGB = [1, 0.478, 0.239];
  private rim: RGB = [1, 0.478, 0.239];

  // life
  private look = vec(0, 0, 0.1, 0.86);
  private lookTarget = { x: 0, y: 0 };
  private nextSaccade = 0;
  private microT = 0;
  private micro = { x: 0, y: 0 };
  private hop = new Spring(0, 0.32, 0.55);
  private blinkStart = -1;
  private nextBlink = 1800;
  private doubleBlink = false;
  private cursor: { x: number; y: number } | null = null;
  private focus: RectGetter | null = null;
  private bars = new Float32Array(WAVE_BARS);
  private voice = 0;

  // droplet
  private drop = {
    on: false,
    mode: 'none' as DropMode,
    A: vec(0, 0, 0.08, 0.9),
    B: vec(0, 0, 0.16, 0.7),
    ra: new Spring(0, 0.34, 0.7),
    rb: new Spring(0, 0.34, 0.7),
    goo: new Spring(26, 0.5, 1),
    getRect: null as RectGetter | null,
    dir: [0, 1] as [number, number],
    travel: { fx: 0, fy: 0, start: 0, dur: 600, toHome: false },
    labelW: new Spring(0, 0.34, 0.82),
    labelTarget: 0,
    labelSide: 'left' as 'left' | 'right' | 'above' | 'below',
    preferSide: 'left' as 'left' | 'right',
    token: 0,
    owner: '',
  };
  private labelEl: HTMLElement | null = null;
  private labelTextEl: HTMLElement | null = null;
  private rootStyle: CSSStyleDeclaration | null = null;
  private lastCssH = -1;
  private lastCssW = -1;

  constructor() {
    this.cur = pose('idle', this.layout);
    this.p = {} as Record<PoseKey, Spring>;
    for (const k of POSE_KEYS) this.p[k] = new Spring(this.cur[k] as number);
  }

  // ---------------------------------------------------------------- public

  attach(canvas: HTMLCanvasElement, labelEl: HTMLElement | null, labelTextEl: HTMLElement | null): boolean {
    this.canvas = canvas;
    this.labelEl = labelEl;
    this.labelTextEl = labelTextEl;
    this.rootStyle = document.documentElement.style;
    const gl = canvas.getContext('webgl2', { premultipliedAlpha: true, antialias: false, alpha: true, powerPreference: 'low-power' });
    if (!gl) {
      this.ok = false;
      return false;
    }
    this.gl = gl;
    const prog = this.program(gl);
    if (!prog) {
      this.ok = false;
      return false;
    }
    const buf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buf);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
    const ap = gl.getAttribLocation(prog, 'a_pos');
    gl.enableVertexAttribArray(ap);
    gl.vertexAttribPointer(ap, 2, gl.FLOAT, false, 0, 0);
    for (const n of ['u_res', 'u_dpr', 'u_time', 'u_notch', 'u_dropA', 'u_dropB', 'u_label', 'u_eyeL', 'u_eyeR', 'u_eyeFx', 'u_lid', 'u_core', 'u_glow', 'u_rim', 'u_fx', 'u_wave', 'u_bars']) {
      this.loc[n] = gl.getUniformLocation(prog, n);
    }
    this.ok = true;
    this.resize();
    this.snapToPose();
    window.addEventListener('pointermove', this.onPointer, { passive: true });
    window.addEventListener('resize', this.resize);
    this.last = performance.now();
    this.raf = requestAnimationFrame(this.frame);
    return true;
  }

  detach() {
    cancelAnimationFrame(this.raf);
    window.removeEventListener('pointermove', this.onPointer);
    window.removeEventListener('resize', this.resize);
    this.gl = null;
    this.ok = false;
  }

  subscribe(fn: (m: Mood) => void) {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  }

  /** Ask for a mood. The most recent live request wins. */
  request(owner: string, mood: Mood, card?: { w: number; h: number }) {
    this.requests.set(owner, { mood, card, seq: ++this.seq });
  }

  release(owner: string) {
    this.requests.delete(owner);
  }

  /** `^ ^` and a hop. Never overrides danger. */
  celebrate(ms = 1100) {
    this.celebrateUntil = this.clock + ms;
    if (!this.reduced) this.hop.v = -70;
  }

  setTheme(t: EyeTheme) {
    this.theme = t;
  }

  setReduced(r: boolean) {
    this.reduced = r;
  }

  setFocus(g: RectGetter | null) {
    this.focus = g;
  }

  get dropOwner() {
    return this.drop.on ? this.drop.owner : null;
  }

  /** Send the droplet to an element. Resolves when the pointer has landed. */
  async pointAt(getRect: RectGetter, opts: PointOptions = {}, owner = ''): Promise<boolean> {
    const d = this.drop;
    const token = ++d.token;
    d.owner = owner;
    const L = this.layout;
    d.preferSide = opts.side ?? 'left';
    d.labelTarget = 0;
    d.getRect = getRect;
    if (this.labelTextEl) this.labelTextEl.textContent = opts.label ?? '';

    const r = getRect();
    if (!r) return false;
    const cx = L.vw / 2;
    const rc = { x: r.left + r.width / 2, y: r.top + r.height / 2 };

    if (opts.approach) {
      const m = Math.hypot(opts.approach[0], opts.approach[1]) || 1;
      d.dir = [opts.approach[0] / m, opts.approach[1] / m];
    } else {
      const from = d.on ? { x: d.A.x.x, y: d.A.y.x } : { x: cx, y: this.p.bodyH.x };
      const dx = rc.x - from.x;
      const dy = rc.y - from.y;
      const m = Math.hypot(dx, dy) || 1;
      d.dir = [dx / m, dy / m];
    }

    if (this.reduced) {
      const { bead, tip } = this.pointGeometry(r);
      d.on = true;
      d.mode = 'point';
      d.A.x.snap(bead[0]);
      d.A.y.snap(bead[1]);
      d.B.x.snap(tip[0]);
      d.B.y.snap(tip[1]);
      d.ra.snap(11.5);
      d.rb.snap(1.6);
      d.labelW.snap(0);
      d.labelTarget = this.measureLabel();
      d.labelW.snap(d.labelTarget);
      return true;
    }

    if (!d.on) {
      // a drop forms at the bottom of the body and hangs from it
      const h = this.p.bodyH.x;
      d.on = true;
      d.mode = 'emerge';
      d.A.x.snap(cx);
      d.A.y.snap(h - 10);
      d.B.x.snap(cx);
      d.B.y.snap(h - 10);
      d.ra.snap(3);
      d.rb.snap(3);
      d.goo.snap(26);
      d.A.x.set(0.42, 0.72);
      d.A.y.set(0.42, 0.72);
      d.A.y.target = h + 30;
      d.ra.target = 13;
      d.rb.target = 9;
      d.B.y.target = h - 6;
      if (!(await this.wait(430, token))) return false;
    } else {
      d.labelTarget = 0;
      d.rb.target = 9;
      d.mode = 'travel';
      if (!(await this.wait(170, token))) return false;
    }

    // travel
    d.travel.fx = d.A.x.x;
    d.travel.fy = d.A.y.x;
    const { bead } = this.pointGeometry(r);
    const dist = Math.hypot(bead[0] - d.travel.fx, bead[1] - d.travel.fy);
    d.travel.dur = clamp(480 + dist * 0.5, 560, 1150);
    d.travel.start = this.clock;
    d.travel.toHome = false;
    d.mode = 'travel';
    d.A.x.set(0.06, 0.95);
    d.A.y.set(0.06, 0.95);
    d.B.x.set(0.15, 0.68);
    d.B.y.set(0.15, 0.68);
    d.ra.target = 12;
    d.rb.target = 8.5;
    if (!(await this.wait(d.travel.dur, token))) return false;

    // land: the tail catches up, the tip sharpens
    d.mode = 'point';
    d.A.x.set(0.2, 0.85);
    d.A.y.set(0.2, 0.85);
    d.B.x.set(0.3, 0.6);
    d.B.y.set(0.3, 0.6);
    d.ra.target = 11.5;
    d.rb.target = 1.6;
    if (!(await this.wait(260, token))) return false;
    d.labelTarget = this.measureLabel();
    return true;
  }

  /** Change the label while pointing. */
  relabel(text: string) {
    if (this.labelTextEl) this.labelTextEl.textContent = text;
    if (this.drop.mode === 'point') this.drop.labelTarget = this.measureLabel();
  }

  /** Bring the droplet home and merge it back into the notch. */
  async recall(owner?: string): Promise<void> {
    const d = this.drop;
    if (!d.on) return;
    if (owner !== undefined && owner !== d.owner) return;
    const token = ++d.token;
    d.labelTarget = 0;
    if (this.reduced) {
      d.on = false;
      d.mode = 'none';
      d.labelW.snap(0);
      return;
    }
    d.mode = 'travel';
    d.B.x.set(0.16, 0.7);
    d.B.y.set(0.16, 0.7);
    d.rb.target = 9;
    if (!(await this.wait(200, token))) return;
    d.travel.fx = d.A.x.x;
    d.travel.fy = d.A.y.x;
    const dist = Math.hypot(d.A.x.x - this.layout.vw / 2, d.A.y.x);
    d.travel.dur = clamp(420 + dist * 0.45, 520, 1000);
    d.travel.start = this.clock;
    d.travel.toHome = true;
    d.mode = 'home';
    d.A.x.set(0.06, 0.95);
    d.A.y.set(0.06, 0.95);
    if (!(await this.wait(d.travel.dur, token))) return;
    // merge: the drop sinks into the body
    d.mode = 'emerge';
    d.A.x.set(0.3, 0.85);
    d.A.y.set(0.3, 0.85);
    d.A.y.target = this.p.bodyH.x * 0.4;
    d.B.y.target = this.p.bodyH.x * 0.4;
    d.ra.target = 2;
    d.rb.target = 2;
    if (!(await this.wait(380, token))) return;
    d.on = false;
    d.mode = 'none';
    d.getRect = null;
  }

  // ---------------------------------------------------------------- internals

  private wait(ms: number, token: number) {
    return new Promise<boolean>((res) => {
      if (!this.ok) return void setTimeout(() => res(token === this.drop.token), ms);
      this.waits.push({ until: this.clock + ms, token, res });
    });
  }

  private measureLabel() {
    const el = this.labelTextEl;
    if (!el || !el.textContent) return 0;
    return Math.ceil(el.scrollWidth) + (this.layout.compact ? 28 : 34);
  }

  private pointGeometry(r: DOMRect) {
    const [dx, dy] = this.drop.dir;
    const cx = r.left + r.width / 2;
    const cy = r.top + r.height / 2;
    const hw = r.width / 2 + 9;
    const hh = r.height / 2 + 9;
    const tx = Math.abs(dx) > 1e-3 ? hw / Math.abs(dx) : Infinity;
    const ty = Math.abs(dy) > 1e-3 ? hh / Math.abs(dy) : Infinity;
    const t = Math.min(tx, ty);
    const tip: [number, number] = [cx - dx * t, cy - dy * t];
    const bead: [number, number] = [tip[0] - dx * 27, tip[1] - dy * 27];
    return { tip, bead };
  }

  private onPointer = (e: PointerEvent) => {
    if (e.pointerType === 'touch') return;
    this.cursor = { x: e.clientX, y: e.clientY };
  };

  private resize = () => {
    const c = this.canvas;
    if (!c) return;
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    this.dpr = Math.min(window.devicePixelRatio || 1, 2);
    c.width = Math.round(vw * this.dpr);
    c.height = Math.round(vh * this.dpr);
    this.layout = makeLayout(vw, vh, this.layout.card);
  };

  private program(gl: WebGL2RenderingContext) {
    const sh = (type: number, src: string) => {
      const s = gl.createShader(type)!;
      gl.shaderSource(s, src);
      gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) {
        console.warn('[bip] shader', gl.getShaderInfoLog(s));
        return null;
      }
      return s;
    };
    const v = sh(gl.VERTEX_SHADER, VERT);
    const f = sh(gl.FRAGMENT_SHADER, FRAG);
    if (!v || !f) return null;
    const p = gl.createProgram()!;
    gl.attachShader(p, v);
    gl.attachShader(p, f);
    gl.linkProgram(p);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)) {
      console.warn('[bip] link', gl.getProgramInfoLog(p));
      return null;
    }
    gl.useProgram(p);
    return p;
  }

  private resolveMood(t: number): { mood: Mood; card?: { w: number; h: number } } {
    let best: Request | null = null;
    for (const r of this.requests.values()) if (!best || r.seq > best.seq) best = r;
    const base = best ? best.mood : 'idle';
    if (t < this.celebrateUntil && base !== 'danger' && base !== 'approval') return { mood: 'happy' };
    return { mood: base, card: best?.card };
  }

  private snapToPose() {
    this.cur = pose(this.mood, this.layout);
    for (const k of POSE_KEYS) this.p[k].snap(this.cur[k] as number);
  }

  private applyPose(next: Pose, prevMood: Mood, mood: Mood) {
    const danger = next.frozen && mood === 'danger';
    const shrinking = next.bodyW * next.bodyH < this.p.bodyW.target * this.p.bodyH.target;
    let r = 0.42;
    let d = 0.8;
    if (this.reduced) {
      r = 0.15;
      d = 1;
    } else if (danger) {
      r = 0.16;
      d = 1;
    } else if (shrinking || prevMood === 'danger') {
      r = 0.34;
      d = 0.84;
    }
    for (const k of POSE_KEYS) {
      this.p[k].set(r, d);
      this.p[k].target = next[k] as number;
    }
    this.cur = next;
  }

  private frame = (ts: number) => {
    this.raf = requestAnimationFrame(this.frame);
    const gl = this.gl;
    if (!gl || !this.canvas) return;
    let dt = Math.min((ts - this.last) / 1000, 1 / 20);
    if (dt <= 0) dt = 1 / 60;
    this.last = ts;
    dt *= this.timeScale;
    this.clock += dt * 1000;
    const t = this.clock;
    const time = t / 1000;
    if (this.waits.length) {
      const due = this.waits.filter((w) => w.until <= t);
      this.waits = this.waits.filter((w) => w.until > t);
      due.forEach((w) => w.res(w.token === this.drop.token));
    }

    // ---- mood
    const res = this.resolveMood(t);
    if (res.card) this.layout.card = res.card;
    const target = pose(res.mood, this.layout);
    if (res.mood !== this.mood) {
      const prev = this.mood;
      this.mood = res.mood;
      this.listeners.forEach((fn) => fn(res.mood));
      this.applyPose(target, prev, res.mood);
    } else {
      // keep tracking layout changes (resize, card size)
      for (const k of POSE_KEYS) this.p[k].target = target[k] as number;
      this.cur = target;
    }
    const P = this.cur;
    const alive = !P.frozen && !this.reduced;

    // ---- colours
    const th = THEMES[this.theme];
    const coreT = P.red ? hexToRgb('#FFD3D7') : hexToRgb(th.core);
    const glowT = P.red ? hexToRgb(DANGER) : hexToRgb(th.glow);
    const rimT = P.rimTone === 2 ? hexToRgb(DANGER) : P.rimTone === 1 ? hexToRgb(THINK) : hexToRgb(th.glow);
    const cr = P.frozen ? 1 : 1 - Math.exp(-dt * 9);
    for (let i = 0; i < 3; i++) {
      this.core[i] += (coreT[i] - this.core[i]) * cr;
      this.glow[i] += (glowT[i] - this.glow[i]) * cr;
      this.rim[i] += (rimT[i] - this.rim[i]) * cr;
    }

    // ---- blink
    let blink = 0;
    if (alive) {
      if (this.blinkStart < 0 && t > this.nextBlink) {
        this.blinkStart = t;
      }
      if (this.blinkStart >= 0) {
        const e = t - this.blinkStart;
        if (e < 55) blink = e / 55;
        else if (e < 85) blink = 1;
        else if (e < 175) blink = 1 - (e - 85) / 90;
        else {
          this.blinkStart = -1;
          if (!this.doubleBlink && Math.random() < 0.18) {
            this.doubleBlink = true;
            this.nextBlink = t + 110;
          } else {
            this.doubleBlink = false;
            this.nextBlink = t + 3000 + Math.random() * 3000;
          }
        }
      }
    } else {
      this.blinkStart = -1;
    }

    // ---- look
    const d = this.drop;
    let lt: { x: number; y: number } | null = null;
    const focusRect = (d.mode === 'point' || d.mode === 'travel') && d.getRect ? null : this.focus?.();
    if (d.on && d.mode !== 'emerge') lt = { x: d.A.x.x, y: d.A.y.x };
    else if (focusRect) lt = { x: focusRect.left + focusRect.width / 2, y: focusRect.top + focusRect.height / 2 };
    else if (this.cursor) lt = this.cursor;
    if (!P.frozen) {
      let gx = 0;
      let gy = 0;
      if (this.mood === 'thinking' && !this.reduced) {
        gx = Math.sin(time * 3.1) * 6.5;
      } else if (lt && P.look > 0) {
        const vx = lt.x - P.ax;
        const vy = lt.y - P.ay;
        const m = Math.hypot(vx, vy) || 1;
        const k = Math.min(1, m / 240);
        gx = (vx / m) * P.look * k;
        gy = clamp((vy / m) * P.look * k * 0.6, -P.look * 0.3, P.look * 0.55);
      }
      if (alive && t > this.microT) {
        this.microT = t + 1400 + Math.random() * 2600;
        this.micro = { x: (Math.random() - 0.5) * 2.2, y: (Math.random() - 0.5) * 1.2 };
      }
      if (alive) {
        gx += this.micro.x;
        gy += this.micro.y;
      }
      // saccades: jump, don't glide
      const moved = Math.hypot(gx - this.lookTarget.x, gy - this.lookTarget.y);
      if (this.reduced || this.mood === 'thinking' || (moved > 0.6 && t > this.nextSaccade)) {
        this.lookTarget = { x: gx, y: gy };
        this.nextSaccade = t + 60 + Math.random() * 160;
      }
      this.look.x.target = this.lookTarget.x;
      this.look.y.target = this.lookTarget.y;
      if (this.mood === 'thinking') {
        this.look.x.set(0.3, 0.9);
      } else {
        this.look.x.set(0.1, 0.86);
      }
    } else {
      this.look.x.target = 0;
      this.look.y.target = 0;
    }

    // ---- voice (listening waveform / speaking syllables)
    let syl = 0;
    if (this.mood === 'listening' && !this.reduced) {
      const env = 0.35 + 0.65 * Math.abs(Math.sin(time * 4.3) * Math.sin(time * 1.7 + 1.1));
      this.voice += (env - this.voice) * (1 - Math.exp(-dt * 14));
      for (let i = 0; i < WAVE_BARS; i++) {
        const c = 1 - Math.abs((i + 0.5) / WAVE_BARS - 0.5) * 1.3;
        const tgt = clamp(this.voice * c * (0.45 + 0.55 * Math.abs(Math.sin(time * (6 + i * 0.7) + i * 1.9))) + Math.random() * 0.08, 0.05, 1);
        this.bars[i] += (tgt - this.bars[i]) * (1 - Math.exp(-dt * 22));
      }
    } else if (this.mood === 'listening') {
      for (let i = 0; i < WAVE_BARS; i++) this.bars[i] = 0.4;
      this.voice = 0.5;
    } else {
      this.voice *= Math.exp(-dt * 6);
    }
    if ((this.mood === 'speaking' || this.mood === 'smug') && !this.reduced) {
      syl = Math.pow(Math.max(0, Math.sin(time * 12.5 + Math.sin(time * 3.3) * 2.2)), 2) * (0.55 + 0.45 * Math.sin(time * 2.1));
    }

    // ---- springs
    const steps = Math.ceil(dt / (1 / 120));
    const h = dt / steps;
    this.stepDrop(t);
    for (let s = 0; s < steps; s++) {
      for (const k of POSE_KEYS) this.p[k].step(h);
      if (!P.frozen) {
        this.look.x.step(h);
        this.look.y.step(h);
      }
      this.hop.step(h);
      d.A.x.step(h);
      d.A.y.step(h);
      d.B.x.step(h);
      d.B.y.step(h);
      d.ra.step(h);
      d.rb.step(h);
      d.goo.step(h);
      d.labelW.step(h);
    }
    if (P.frozen) {
      this.look.x.snap(0);
      this.look.y.snap(0);
    }

    // ---- compose uniforms
    const L = this.layout;
    const breath = alive && (this.mood === 'idle' || this.mood === 'sleepy') ? 1 + 0.014 * Math.sin(time * 1.25) : 1;
    const bw = this.p.bodyW.x * breath;
    const bh = this.p.bodyH.x * (alive ? 1 + 0.01 * Math.sin(time * 1.25 + 0.6) : 1);
    const cx = L.vw / 2;

    const voiceBoost = this.mood === 'listening' ? this.voice * 0.16 : 0;
    // a blink is the heavy lid coming down, not the eye squashing
    const eh = Math.max(1.4, this.p.eyeH.x * (1 + voiceBoost + syl * 0.16));
    const ew = this.p.eyeW.x;
    const lidL = clamp(this.p.lidL.x, 0, 1);
    const lidR = clamp(this.p.lidR.x, 0, 1);
    const lid = (l: number) => l + (1.02 - l) * blink;
    const gap = this.p.gap.x;
    const ax = this.p.ax.x + this.look.x.x;
    const ay = this.p.ay.x + this.look.y.x + this.hop.x * 0.06;
    const bright = this.p.bright.x * (1 + syl * 0.25 + voiceBoost);

    const lw = d.labelW.x;
    const lh = L.compact ? 34 : 38;
    let lx = 0;
    let ly = 0;
    if (d.on && lw > 1) {
      const ra = d.ra.x;
      const Ax = d.A.x.x;
      const Ay = d.A.y.x;
      // the bead sits inside the label's end cap, so bubble and tail are one shape
      if (d.labelSide === 'left') {
        lx = Ax + ra * 0.9 - lw;
        ly = Ay - lh / 2;
      } else if (d.labelSide === 'right') {
        lx = Ax - ra * 0.9;
        ly = Ay - lh / 2;
      } else {
        lx = clamp(Ax - lw / 2, 10, L.vw - 10 - lw);
        ly = d.labelSide === 'above' ? Ay - ra * 0.4 - lh : Ay + ra * 0.4;
      }
    }

    const W = this.canvas.width;
    const H = this.canvas.height;
    gl.viewport(0, 0, W, H);
    gl.disable(gl.SCISSOR_TEST);
    gl.clearColor(0, 0, 0, 0);
    gl.clear(gl.COLOR_BUFFER_BIT);

    // scissor to what is alive: the notch + its light, the droplet, its label
    let x0 = cx - bw / 2 - 400;
    let x1 = cx + bw / 2 + 400;
    let y0 = 0;
    let y1 = bh + 210;
    if (d.on) {
      const pad = 60;
      x0 = Math.min(x0, d.A.x.x - pad, d.B.x.x - pad);
      x1 = Math.max(x1, d.A.x.x + pad, d.B.x.x + pad);
      y1 = Math.max(y1, d.A.y.x + pad, d.B.y.x + pad);
      if (lw > 1) {
        x0 = Math.min(x0, lx - 30);
        x1 = Math.max(x1, lx + lw + 30);
        y0 = Math.min(y0, ly - 30);
        y1 = Math.max(y1, ly + lh + 40);
      }
    }
    const dpr = this.dpr;
    const sx = clamp(Math.floor(x0 * dpr), 0, W);
    const sx1 = clamp(Math.ceil(x1 * dpr), 0, W);
    const sy = clamp(Math.floor(y0 * dpr), 0, H);
    const sy1 = clamp(Math.ceil(y1 * dpr), 0, H);
    gl.enable(gl.SCISSOR_TEST);
    gl.scissor(sx, H - sy1, Math.max(0, sx1 - sx), Math.max(0, sy1 - sy));

    const u = this.loc;
    gl.uniform2f(u.u_res, W, H);
    gl.uniform1f(u.u_dpr, dpr);
    gl.uniform1f(u.u_time, time);
    gl.uniform4f(u.u_notch, cx, bw, bh, Math.min(this.p.bodyR.x, bh));
    gl.uniform4f(u.u_dropA, d.A.x.x, d.A.y.x, Math.max(0, d.ra.x), d.on ? 1 : 0);
    gl.uniform4f(u.u_dropB, d.B.x.x, d.B.y.x, Math.max(0, d.rb.x), d.goo.x);
    gl.uniform4f(u.u_label, lx, ly, d.on ? lw : 0, lh);
    gl.uniform4f(u.u_eyeL, ax - gap, ay, ew, eh);
    gl.uniform4f(u.u_eyeR, ax + gap, ay, ew, eh);
    gl.uniform4f(u.u_eyeFx, clamp(this.p.happy.x, 0, 1), bright, clamp(this.p.wave.x, 0, 1.2), 0);
    gl.uniform4f(u.u_lid, lid(lidL), this.p.tiltL.x, lid(lidR), -this.p.tiltR.x);
    gl.uniform3f(u.u_core, this.core[0], this.core[1], this.core[2]);
    gl.uniform3f(u.u_glow, this.glow[0], this.glow[1], this.glow[2]);
    gl.uniform4f(u.u_rim, this.rim[0], this.rim[1], this.rim[2], this.p.rimHeat.x);
    const shimX = cx - bw / 2 + ((time * 0.55) % 1) * bw;
    gl.uniform4f(u.u_fx, shimX, clamp(this.p.shimmer.x, 0, 1), Math.max(0, this.p.pool.x), d.on ? 0.42 : 0);
    gl.uniform4f(u.u_wave, ax, ay, Math.max(0, gap * 2 - ew - 34), bh * 0.5);
    gl.uniform1fv(u.u_bars, this.bars);
    gl.drawArrays(gl.TRIANGLES, 0, 3);

    // ---- DOM follow-ups
    if (this.labelEl) {
      const full = d.labelTarget || 1;
      const prog = d.on ? clamp((lw / full - 0.72) * 3.6, 0, 1) : 0;
      if (d.on && lw > 1) {
        this.labelEl.style.transform = `translate3d(${lx}px, ${ly}px, 0)`;
        this.labelEl.style.width = `${lw}px`;
        this.labelEl.style.height = `${lh}px`;
        this.labelEl.style.opacity = String(prog);
      } else if (this.labelEl.style.opacity !== '0') {
        this.labelEl.style.opacity = '0';
      }
    }
    // the live body size, so DOM content can be revealed inside the liquid
    if (this.rootStyle && Math.abs(bh - this.lastCssH) > 0.25) {
      this.lastCssH = bh;
      this.rootStyle.setProperty('--bip-h', `${bh.toFixed(1)}px`);
    }
    if (this.rootStyle && Math.abs(bw - this.lastCssW) > 0.25) {
      this.lastCssW = bw;
      this.rootStyle.setProperty('--bip-w', `${bw.toFixed(1)}px`);
    }
  };

  private stepDrop(t: number) {
    const d = this.drop;
    if (!d.on) return;
    const L = this.layout;
    const r = d.getRect?.() ?? null;

    if (d.mode === 'travel' && d.getRect && r) {
      const { bead } = this.pointGeometry(r);
      const u = ease(clamp((t - d.travel.start) / d.travel.dur, 0, 1));
      const [dx, dy] = d.dir;
      const dist = Math.hypot(bead[0] - d.travel.fx, bead[1] - d.travel.fy);
      const c1x = d.travel.fx;
      const c1y = d.travel.fy + Math.min(150, dist * 0.35);
      const c2x = bead[0] - dx * Math.min(170, dist * 0.35);
      const c2y = bead[1] - dy * Math.min(170, dist * 0.35);
      d.A.x.target = bez(d.travel.fx, c1x, c2x, bead[0], u);
      d.A.y.target = bez(d.travel.fy, c1y, c2y, bead[1], u);
      d.B.x.target = d.A.x.x;
      d.B.y.target = d.A.y.x;
    } else if (d.mode === 'travel') {
      // label retracting before a move: keep the drop together
      d.B.x.target = d.A.x.x;
      d.B.y.target = d.A.y.x;
    } else if (d.mode === 'home') {
      const hx = L.vw / 2;
      const hy = this.p.bodyH.x + 8;
      const u = ease(clamp((t - d.travel.start) / d.travel.dur, 0, 1));
      const dist = Math.hypot(hx - d.travel.fx, hy - d.travel.fy);
      d.A.x.target = bez(d.travel.fx, d.travel.fx, hx, hx, u);
      d.A.y.target = bez(d.travel.fy, d.travel.fy - Math.min(90, dist * 0.2), hy + Math.min(160, dist * 0.35), hy, u);
      d.B.x.target = d.A.x.x;
      d.B.y.target = d.A.y.x;
    } else if (d.mode === 'point' && r) {
      const { bead, tip } = this.pointGeometry(r);
      d.A.x.target = bead[0];
      d.A.y.target = bead[1];
      d.B.x.target = tip[0];
      d.B.y.target = tip[1];
      if (d.labelTarget > 0) this.placeLabel(bead[0], bead[1], d.labelTarget);
    } else if (d.mode === 'emerge') {
      d.A.x.target = L.vw / 2;
      d.B.x.target = L.vw / 2;
    }
    d.labelW.target = d.mode === 'point' ? d.labelTarget : 0;
  }

  private placeLabel(ax: number, ay: number, w: number) {
    const d = this.drop;
    const L = this.layout;
    const room = (side: 'left' | 'right') => (side === 'left' ? ax - 20 : L.vw - ax - 20);
    const other = d.preferSide === 'left' ? 'right' : 'left';
    // never put the label on the side the pointer is aiming at
    const aimed: 'left' | 'right' = d.dir[0] >= 0 ? 'right' : 'left';
    if (room(d.preferSide) >= w && !(d.preferSide === aimed && Math.abs(d.dir[0]) > 0.75)) d.labelSide = d.preferSide;
    else if (room(other) >= w && !(other === aimed && Math.abs(d.dir[0]) > 0.75)) d.labelSide = other;
    else d.labelSide = d.dir[1] > 0 ? 'above' : 'below';
    void ay;
  }
}

export const bip = new BipEngine();
