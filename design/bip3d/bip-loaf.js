// BIP — "Loaf" mascot, real time, no fur strands.
// A raymarched signed-distance sculpture of the Loaf cat: a bell-shaped body with the head merged in
// and two pointed ears. Fur is suggested by sculpted, downward-flowing tufts with soft
// grooves between them, a velvet rim light, and a fine fuzz halo on the silhouette. The eyes are
// painted live on a smoother face patch with the lidded expression system, and glow onto the fur.
// Everything is a shape function, so ears, squash and puff all morph live.
//
//   const bip = createBipLoaf(container);
//   bip.setState('smug'); bip.setEyeColor('#FFE7C8'); bip.hop(); bip.destroy();

export const BIP_STATES = ['deadpan', 'smug', 'listening', 'thinking', 'speaking', 'happy', 'approval', 'alarm', 'sleep'];
export const BIP_EYE_COLORS = { porcelain: '#FFE7C8', ice: '#9FEBFF', ember: '#FF9A5C' };
const ALARM_RED = '#FF3B4A';

// Eye sizes in world units (the cat is ~1.6 tall). lid = fraction of the eye hidden by the upper lid.
const STATE_TARGETS = {
  deadpan:   { w: 0.25, h: 0.17, lidL: 0.47, lidR: 0.47, angL: -0.03, angR: 0.03, smile: 0, bright: 1.0, tilt: 0, lean: 0, perk: 0, puff: 1 },
  smug:      { w: 0.25, h: 0.17, lidL: 0.40, lidR: 0.60, angL: 0.10, angR: -0.12, smile: 0, bright: 1.0, tilt: 0.09, lean: 0, perk: 0.2, puff: 1, gazeX: 0.045 },
  listening: { w: 0.18, h: 0.26, lidL: 0.0, lidR: 0.0, angL: 0, angR: 0, smile: 0, bright: 1.2, tilt: 0, lean: 0.1, perk: 1, puff: 1.02 },
  thinking:  { w: 0.23, h: 0.12, lidL: 0.32, lidR: 0.32, angL: 0, angR: 0, smile: 0, bright: 0.92, tilt: -0.05, lean: 0, perk: 0.4, puff: 1 },
  speaking:  { w: 0.21, h: 0.2, lidL: 0.22, lidR: 0.22, angL: 0, angR: 0, smile: 0, bright: 1.08, tilt: 0, lean: 0.04, perk: 0.5, puff: 1 },
  happy:     { w: 0.26, h: 0.2, lidL: 0.0, lidR: 0.0, angL: 0, angR: 0, smile: 1, bright: 1.12, tilt: 0.05, lean: 0, perk: 0.7, puff: 1.02 },
  approval:  { w: 0.21, h: 0.2, lidL: 0.16, lidR: 0.16, angL: 0, angR: 0, smile: 0, bright: 1.05, tilt: 0, lean: 0.06, perk: 0.6, puff: 1, gazeX: 0.06, gazeY: -0.035 },
  alarm:     { w: 0.29, h: 0.032, lidL: 0.0, lidR: 0.0, angL: 0, angR: 0, smile: 0, bright: 1.3, tilt: 0, lean: 0, perk: -1, puff: 1.07 },
  sleep:     { w: 0.25, h: 0.17, lidL: 0.94, lidR: 0.94, angL: 0, angR: 0, smile: 0, bright: 0.55, tilt: 0.04, lean: -0.03, perk: -0.3, puff: 0.99 },
};

const VERT = `#version 300 es
in vec2 aPos; void main() { gl_Position = vec4(aPos, 0.0, 1.0); }`;

const FRAG = `#version 300 es
precision highp float;
uniform vec2 uRes; uniform float uTime;
uniform vec3 uCamPos, uCamTarget; uniform float uFov;
uniform vec3 uRot;      // pitch, yaw, roll (body)
uniform vec3 uSquash;   // body scale x,y,z (squash & stretch, breathing)
uniform float uLift, uPuff;
uniform vec4 uEars;     // perk, twitchL, twitchR, unused
uniform vec4 uEyeA;     // w, h, lidL, lidR
uniform vec4 uEyeB;     // angL, angR, smile, bright
uniform vec2 uGaze;
uniform vec3 uEyeColor, uRimColor;
out vec4 outColor;

// ---------- utils ----------
mat3 rotX(float a){ float c=cos(a), s=sin(a); return mat3(1,0,0, 0,c,s, 0,-s,c); }
mat3 rotY(float a){ float c=cos(a), s=sin(a); return mat3(c,0,-s, 0,1,0, s,0,c); }
mat3 rotZ(float a){ float c=cos(a), s=sin(a); return mat3(c,s,0, -s,c,0, 0,0,1); }
float smin(float a, float b, float k){ float h = clamp(0.5 + 0.5*(b-a)/k, 0.0, 1.0); return mix(b, a, h) - k*h*(1.0-h); }
float smax(float a, float b, float k){ return -smin(-a, -b, k); }
float sdEllipsoid(vec3 p, vec3 r){ float k0 = length(p/r); float k1 = length(p/(r*r)); return k0*(k0-1.0)/k1; }
float sdCapsule(vec3 p, vec3 a, vec3 b, float r){ vec3 pa=p-a, ba=b-a; float h=clamp(dot(pa,ba)/dot(ba,ba),0.0,1.0); return length(pa-ba*h)-r; }
float sdRoundCone(vec3 p, vec3 a, vec3 b, float r1, float r2){
  vec3 ba = b - a; float l2 = dot(ba,ba); float rr = r1 - r2; float a2 = l2 - rr*rr; float il2 = 1.0/l2;
  vec3 pa = p - a; float y = dot(pa,ba); float z = y - l2; vec3 xv = pa*l2 - ba*y; float x2 = dot(xv,xv);
  float y2 = y*y*l2; float z2 = z*z*l2; float k = sign(rr)*rr*rr*x2;
  if (sign(z)*a2*z2 > k) return sqrt(x2 + z2)*il2 - r2;
  if (sign(y)*a2*y2 < k) return sqrt(x2 + y2)*il2 - r1;
  return (sqrt(x2*a2*il2) + y*rr)*il2 - r1;
}
vec3 hash33(vec3 p){ p = fract(p*vec3(0.1031, 0.1030, 0.0973)); p += dot(p, p.yxz + 33.33); return fract((p.xxy + p.yxx)*p.zyx); }
float hash13(vec3 p){ p = fract(p*0.1031); p += dot(p, p.zyx + 31.32); return fract((p.x + p.y)*p.z); }
float vnoise(vec3 x){ vec3 i=floor(x), f=fract(x); f=f*f*(3.0-2.0*f);
  return mix(mix(mix(hash13(i),hash13(i+vec3(1,0,0)),f.x), mix(hash13(i+vec3(0,1,0)),hash13(i+vec3(1,1,0)),f.x),f.y),
             mix(mix(hash13(i+vec3(0,0,1)),hash13(i+vec3(1,0,1)),f.x), mix(hash13(i+vec3(0,1,1)),hash13(i+vec3(1,1,1)),f.x),f.y), f.z); }
// Cellular noise -> F1, F2 (distance to nearest / second-nearest feature point).
vec2 worley(vec3 p){
  vec3 i = floor(p), f = fract(p); float d1 = 8.0, d2 = 8.0;
  for (int z=-1; z<=1; z++) for (int y=-1; y<=1; y++) for (int x=-1; x<=1; x++) {
    vec3 g = vec3(x,y,z); vec3 o = hash33(i+g); vec3 r = g + o - f; float d = dot(r,r);
    if (d < d1) { d2 = d1; d1 = d; } else if (d < d2) { d2 = d; }
  }
  return sqrt(vec2(d1, d2));
}

// ---------- the cat ----------
const vec3 EYE_L = vec3(-0.29, 1.04, 0.0);
const vec3 EYE_R = vec3( 0.29, 1.04, 0.0);

float earSDF(vec3 p, float side, float twitch){
  vec3 base = vec3(side*0.36, 1.30, 0.02);
  vec3 tip  = vec3(side*0.45, 1.66, -0.02);
  float perk = uEars.x;
  // Perk: taller and forward; flatten (negative perk): fold back and out.
  vec3 v = tip - base;
  v = rotZ(-side*(twitch*0.35 + min(perk,0.0)*-0.55)) * v;
  v = rotX(-perk*0.25) * v;
  v *= 1.0 + max(perk,0.0)*0.12 + min(perk,0.0)*0.18;
  vec3 q = p; q.z = base.z + (q.z - base.z)*1.55; // ears are thinner front-to-back
  return sdRoundCone(q, base, base + v, 0.2, 0.05) / 1.55;
}

// Base shape without tufts. Returns distance.
float baseSDF(vec3 p){
  float lower = sdEllipsoid(p - vec3(0.0, 0.58, 0.0), vec3(0.83, 0.62, 0.64) * uPuff);
  float head  = sdEllipsoid(p - vec3(0.0, 1.08, 0.03), vec3(0.63, 0.50, 0.56) * uPuff);
  float body = smin(lower, head, 0.42);
  body = smin(body, earSDF(p, -1.0, uEars.y), 0.09);
  body = smin(body, earSDF(p,  1.0, uEars.z), 0.09);
  return smax(body, -p.y, 0.06); // sits flat on the floor
}

float faceMask(vec3 p){
  // 0 on the smooth patch around the eyes, 1 elsewhere.
  vec2 q = p.xy;
  float dl = length((q - (EYE_L.xy + uGaze*0.6)) * vec2(1.0, 1.35));
  float dr = length((q - (EYE_R.xy + uGaze*0.6)) * vec2(1.0, 1.35));
  return smoothstep(0.13, 0.26, min(dl, dr)) * 1.0 + (1.0 - step(0.0, p.z));
}

// Soft billows: a few large, smooth "ups and downs" like plush fur, flowing slightly downward.
float tufts(vec3 p, out float clumpTop){
  vec3 q = p * vec3(4.2, 2.6, 4.2);
  float n = vnoise(q) * 0.55 + vnoise(q*2.1 + 4.0) * 0.30 + vnoise(q*4.3 + 9.0) * 0.15;
  clumpTop = smoothstep(0.35, 0.75, n);
  return n;
}

vec3 gLocal; // local-space position of the last map() call (for shading)
float map(vec3 pw, out float clump){
  vec3 p = pw - vec3(0.0, uLift, 0.0);
  p = transpose(rotZ(uRot.z) * rotY(uRot.y) * rotX(uRot.x)) * p;
  p /= uSquash;
  gLocal = p;
  float d = baseSDF(p);
  clump = 0.0;
  if (d < 0.12) {
    float amp = 0.05 * (0.6 + 0.4*uPuff*uPuff*uPuff) * clamp(faceMask(p), 0.18, 1.0);
    d -= amp * tufts(p, clump);
  }
  return d * min(uSquash.x, min(uSquash.y, uSquash.z));
}
float mapD(vec3 pw){ float c; return map(pw, c); }

vec3 calcNormal(vec3 p){
  const vec2 e = vec2(1.0, -1.0) * 0.0025;
  return normalize(e.xyy*mapD(p+e.xyy) + e.yyx*mapD(p+e.yyx) + e.yxy*mapD(p+e.yxy) + e.xxx*mapD(p+e.xxx));
}
float calcAO(vec3 p, vec3 n){
  float occ = 0.0, sca = 1.0;
  for (int i = 1; i <= 5; i++) { float h = 0.015 + 0.05*float(i); occ += (h - mapD(p + n*h))*sca; sca *= 0.7; }
  return clamp(1.0 - 2.4*occ, 0.0, 1.0);
}

// 2D eye shape (rounded capsule cut by a lid line and, when happy, a smile circle). <0 inside.
float sdArc(vec2 p, vec2 sc, float ra, float rb){ p.x = abs(p.x); return ((sc.y*p.x > sc.x*p.y) ? length(p - sc*ra) : abs(length(p) - ra)) - rb; }
float eyeShape(vec2 q, float w, float h, float lid, float ang, float smile){
  vec2 b = vec2(w, h)*0.5; float r = min(b.x, b.y);
  vec2 dd = abs(q) - b + r; float sd = length(max(dd, 0.0)) + min(max(dd.x, dd.y), 0.0) - r;
  float c = cos(ang), s = sin(ang); vec2 qr = vec2(c*q.x - s*q.y, s*q.x + c*q.y);
  sd = max(sd, qr.y - (h*0.5 - lid*h));
  if (smile > 0.01) {
    // Happy: a thin upward arc with round ends ( ^ ^ ), centred a little low so it reads as a squint-smile.
    float ra = w*0.46; float ap = 1.05;
    float arc = sdArc(q - vec2(0.0, -ra*0.55), vec2(sin(ap), cos(ap)), ra, 0.021);
    sd = mix(sd, arc, smoothstep(0.0, 1.0, smile));
  }
  return sd;
}

void main(){
  vec2 uv = (gl_FragCoord.xy - 0.5*uRes) / uRes.y;
  vec3 ww = normalize(uCamTarget - uCamPos);
  vec3 uu = normalize(cross(ww, vec3(0,1,0)));
  vec3 vv = cross(uu, ww);
  float fl = 1.0 / tan(radians(uFov)*0.5);
  vec3 rd = normalize(uv.x*uu + uv.y*vv + fl*0.5*ww);
  vec3 ro = uCamPos;

  // Bounding sphere around the cat.
  vec3 bc = vec3(0.0, 0.84 + uLift, 0.0); float br = 1.08;
  vec3 oc = ro - bc; float bb = dot(oc, rd); float cc = dot(oc, oc) - br*br; float disc = bb*bb - cc;

  vec3 col = vec3(0.0); float alpha = 0.0;
  bool hit = false; float t = 0.0; float minD = 1e9; vec3 pMin = vec3(0.0); float clump = 0.0;
  if (disc > 0.0) {
    t = max(-bb - sqrt(disc), 0.0); float tEnd = -bb + sqrt(disc);
    for (int i = 0; i < 96; i++) {
      vec3 p = ro + rd*t;
      float c; float d = map(p, c);
      if (d < minD) { minD = d; pMin = p; }
      if (d < 0.0012*t) { hit = true; clump = c; break; }
      t += d*0.72;
      if (t > tEnd) break;
    }
  }

  vec3 L = normalize(vec3(-0.65, 0.75, 0.55));   // key: upper left front
  vec3 B = normalize(vec3(0.25, 0.55, -1.0));    // back light: behind, slightly right
  if (hit) {
    vec3 p = ro + rd*t;
    float c; map(p, c);
    vec3 pl = gLocal;
    vec3 n = calcNormal(p);
    float ao = calcAO(p, n);
    vec3 V = -rd;
    float ndv = clamp(dot(n, V), 0.0, 1.0);
    // Velvet-black fur: almost no diffuse, lift on clump tops, warm rim at grazing angles.
    vec3 alb = vec3(0.0042, 0.0037, 0.0034);
    float diff = pow(clamp(dot(n, L)*0.5 + 0.5, 0.0, 1.0), 2.2);
    col = alb * (0.2 + 1.6*diff) * mix(0.55, 1.35, clump) * ao;
    float fres = pow(1.0 - ndv, 4.6);
    float back = clamp(dot(n, B)*0.6 + 0.4, 0.0, 1.0);
    float keyRim = clamp(dot(n, L), 0.0, 1.0);
    col += uRimColor * fres * (0.35*back + 0.65*keyRim) * mix(0.5, 1.2, clump) * sqrt(ao) * 1.0;
    // Fine fur grain in the shading only.
    col *= 0.78 + 0.44*vnoise(pl*vec3(150.0, 26.0, 150.0)) * (0.6 + 0.4*vnoise(pl*vec3(60.0, 12.0, 60.0)));

    // Eyes (painted on the front of the face) + their glow on the fur.
    float front = smoothstep(0.05, 0.35, pl.z);
    vec2 gz = uGaze;
    float eL = eyeShape(pl.xy - (EYE_L.xy + gz), uEyeA.x, uEyeA.y, uEyeA.z, uEyeB.x, uEyeB.z);
    float eR = eyeShape(pl.xy - (EYE_R.xy + gz), uEyeA.x, uEyeA.y, uEyeA.w, uEyeB.y, uEyeB.z);
    float e = min(eL, eR);
    float px = 0.0035;
    float cov = (1.0 - smoothstep(-px, px, e)) * front;
    float glow = exp(-max(e, 0.0)*26.0) * front;
    float bright = uEyeB.w;
    col += uEyeColor * glow * 0.10 * bright * (0.4 + clump);
    vec3 eyeCol = mix(uEyeColor, vec3(1.0), 0.35) * 1.6 * bright;
    // hot core
    float core = 1.0 - smoothstep(-0.03, 0.0, e);
    eyeCol = mix(eyeCol, eyeCol*1.25, core);
    col = mix(col, eyeCol, cov);
    alpha = 1.0;
  }

  // Fuzz halo: rays that pass just outside the surface pick up warm backlit fluff.
  if (!hit && minD < 0.08) {
    vec3 n = calcNormal(pMin);
    float back = clamp(dot(n, B)*0.5 + 0.5, 0.0, 1.0);
    float key = clamp(dot(n, L)*0.5 + 0.5, 0.0, 1.0);
    float grain = vnoise(pMin*vec3(140.0, 60.0, 140.0)) * vnoise(pMin*vec3(60.0, 25.0, 60.0) + 3.0);
    float topBias = smoothstep(-0.2, 0.7, n.y) * 0.7 + 0.3;
    float f = (1.0 - smoothstep(0.0, 0.028 + 0.03*grain, minD)) * (0.2 + 1.6*grain) * topBias;
    col = uRimColor * (0.55*back + 0.75*key) * 1.5;
    alpha = clamp(f, 0.0, 1.0) * 0.85;
  }

  // Contact shadow on the floor (y = 0) for pixels that miss the cat.
  if (alpha < 0.99 && rd.y < 0.0) {
    float tf = -ro.y / rd.y; vec3 pf = ro + rd*tf;
    vec3 c0 = vec3(0.0, 0.0, 0.08);
    float r = length((pf.xz - c0.xz) * vec2(0.95, 1.25));
    if (r < 2.2) {
      float dd = mapD(pf + vec3(0.0, 0.03, 0.0));
      float contact = 1.0 - smoothstep(0.0, 0.35, dd);
      float soft = 1.0 - smoothstep(0.2, 1.25, r);
      float sh = clamp(contact*0.65 + soft*0.35, 0.0, 1.0) * (1.0 - smoothstep(0.0, 0.5, uLift*3.0)*0.5);
      // composite under the halo: black with alpha
      float a2 = sh * 0.8;
      col = col*alpha + vec3(0.0)*(1.0 - alpha);
      alpha = alpha + a2*(1.0 - alpha);
      col = alpha > 0.0 ? col / alpha : col;
    }
  }

  col = pow(max(col, 0.0), vec3(1.0/2.2));
  outColor = vec4(col*alpha, alpha);
}`;

class Spring {
  constructor(v, k = 220, z = 0.72) { this.value = v; this.target = v; this.velocity = 0; this.k = k; this.c = 2 * Math.sqrt(k) * z; }
  step(dt) { this.velocity += (this.k * (this.target - this.value) - this.c * this.velocity) * dt; this.value += this.velocity * dt; return this.value; }
  snap(v) { this.value = this.target = v; this.velocity = 0; }
}
const hexToLin = (hex) => { const n = parseInt(hex.replace('#', ''), 16); return [(n >> 16) & 255, (n >> 8) & 255, n & 255].map((c) => Math.pow(c / 255, 2.2)); };

export function createBipLoaf(container, options = {}) {
  const opts = { followPointer: true, baseYaw: 0, eyeColor: BIP_EYE_COLORS.porcelain, state: 'deadpan', maxDpr: 1.5, ...options };
  // Small canvases (cursor buddy) render at 1x: the shader cost scales with pixels.
  const dprFor = () => Math.min(window.devicePixelRatio || 1, container.clientWidth < 260 ? 1.0 : opts.maxDpr);
  const reducedMotion = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
  const canvas = document.createElement('canvas');
  Object.assign(canvas.style, { display: 'block', width: '100%', height: '100%' });
  container.appendChild(canvas);
  const gl = canvas.getContext('webgl2', { premultipliedAlpha: true, alpha: true, antialias: false });
  if (!gl) throw new Error('WebGL2 not available');

  const sh = (type, src) => { const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s); if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s)); return s; };
  const prog = gl.createProgram();
  gl.attachShader(prog, sh(gl.VERTEX_SHADER, VERT)); gl.attachShader(prog, sh(gl.FRAGMENT_SHADER, FRAG));
  gl.linkProgram(prog);
  if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(prog));
  gl.useProgram(prog);
  const buf = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, buf);
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
  const loc = gl.getAttribLocation(prog, 'aPos'); gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
  const U = {}; ['uRes', 'uTime', 'uCamPos', 'uCamTarget', 'uFov', 'uRot', 'uSquash', 'uLift', 'uPuff', 'uEars', 'uEyeA', 'uEyeB', 'uGaze', 'uEyeColor', 'uRimColor'].forEach((n) => (U[n] = gl.getUniformLocation(prog, n)));

  const keys = ['w', 'h', 'lidL', 'lidR', 'angL', 'angR', 'smile', 'bright', 'gazeX', 'gazeY', 'r', 'g', 'b'];
  const P = {}; keys.forEach((k) => (P[k] = new Spring(0, 260, 0.74)));
  const S = {
    yaw: new Spring(opts.baseYaw, 60, 0.8), pitch: new Spring(0, 60, 0.8), roll: new Spring(0, 110, 0.62),
    lean: new Spring(0, 110, 0.7), lift: new Spring(0, 240, 0.42), squash: new Spring(1, 280, 0.4),
    perk: new Spring(0, 150, 0.55), puff: new Spring(1, 120, 0.6),
  };
  let state = opts.state, eyeColor = opts.eyeColor, level = 0, time = 0, destroyed = false;
  const pointer = { x: 0, y: 0 }, gazeTarget = { x: 0, y: 0 };
  let nextSaccade = 0, blink = 0, blinkPhase = -1, nextBlink = 1.4, nextTwitch = 2, twL = 0, twR = 0;

  function applyTargets(snap = false) {
    const t = STATE_TARGETS[state] ?? STATE_TARGETS.deadpan;
    const rgb = hexToLin(state === 'alarm' ? ALARM_RED : eyeColor);
    const tg = { gazeX: 0, gazeY: 0, ...t, r: rgb[0], g: rgb[1], b: rgb[2] };
    keys.forEach((k) => (snap ? P[k].snap(tg[k]) : (P[k].target = tg[k])));
    S.roll.target = t.tilt; S.lean.target = t.lean; S.perk.target = t.perk; S.puff.target = t.puff;
  }
  applyTargets(true);

  function resize() {
    const dpr = dprFor();
    const w = Math.max(1, Math.round(container.clientWidth * dpr)), h = Math.max(1, Math.round(container.clientHeight * dpr));
    if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
    gl.viewport(0, 0, w, h);
  }
  const ro = new ResizeObserver(resize); ro.observe(container); resize();

  // Render budget: pause when hidden or offscreen; 30 fps while idle (deadpan, sleep, alarm), 60 otherwise.
  let visible = true;
  const io = new IntersectionObserver((es) => { visible = es[0]?.isIntersecting ?? true; if (visible) kick(); });
  io.observe(container);
  const onVis = () => { if (!document.hidden) kick(); };
  document.addEventListener('visibilitychange', onVis);
  let last = performance.now(), rafId = 0, lastDraw = 0, interacting = 0;
  function kick() { if (!rafId && !destroyed) { last = performance.now(); rafId = requestAnimationFrame(frame); } }
  function frame(now) {
    rafId = 0;
    if (destroyed || document.hidden || !visible) return;
    rafId = requestAnimationFrame(frame);
    const idle = (state === 'deadpan' || state === 'sleep' || state === 'alarm') && now - interacting > 1500 && blinkPhase < 0;
    if (idle && now - lastDraw < 31) return;
    lastDraw = now;
    const dt = Math.min(0.05, (now - last) / 1000); last = now; time += dt;
    const frozen = state === 'alarm';

    if (!frozen && !reducedMotion && state !== 'sleep') {
      nextBlink -= dt;
      if (nextBlink <= 0 && blinkPhase < 0) { blinkPhase = 0; nextBlink = 2.4 + Math.random() * 3.8; if (Math.random() < 0.18) nextBlink = 0.32; }
      if (blinkPhase >= 0) { blinkPhase += dt; blink = blinkPhase < 0.07 ? blinkPhase / 0.07 : Math.max(0, 1 - (blinkPhase - 0.07) / 0.14); if (blinkPhase > 0.21) { blinkPhase = -1; blink = 0; } }
      nextTwitch -= dt; if (nextTwitch <= 0) { if (Math.random() > 0.5) twL = 1; else twR = 1; nextTwitch = 3 + Math.random() * 5; }
    } else { blink = 0; }
    twL = Math.max(0, twL - dt * 5); twR = Math.max(0, twR - dt * 5);

    const st = STATE_TARGETS[state] ?? {};
    if (!frozen) {
      nextSaccade -= dt;
      if (nextSaccade <= 0) { gazeTarget.x = pointer.x * 0.06; gazeTarget.y = -pointer.y * 0.035; nextSaccade = 0.12 + Math.random() * 0.35; }
      P.gazeX.target = (st.gazeX ?? 0) + gazeTarget.x + (state === 'thinking' ? Math.sin(time * 1.7) * 0.05 : 0);
      P.gazeY.target = (st.gazeY ?? 0) + gazeTarget.y;
    } else { P.gazeX.target = 0; P.gazeY.target = 0; }
    keys.forEach((k) => P[k].step(dt));

    if (!frozen && opts.followPointer && !reducedMotion) { S.yaw.target = opts.baseYaw + pointer.x * 0.38; S.pitch.target = pointer.y * 0.12 + S.lean.value; }
    else { S.yaw.target = opts.baseYaw; S.pitch.target = S.lean.value; }
    Object.values(S).forEach((s) => s.step(dt));

    const breathe = frozen || reducedMotion ? 0 : Math.sin(time * 1.5) * 0.012;
    const sq = S.squash.value;
    const speak = state === 'speaking' ? 0.12 * Math.abs(Math.sin(time * 9)) * (0.6 + 0.4 * Math.sin(time * 2.3)) : 0;
    const h = P.h.value * (1 + speak + (state === 'listening' ? level * 0.18 : 0));
    const lidL = Math.min(1, P.lidL.value + (1 - P.lidL.value) * blink);
    const lidR = Math.min(1, P.lidR.value + (1 - P.lidR.value) * blink);

    gl.uniform2f(U.uRes, canvas.width, canvas.height);
    gl.uniform1f(U.uTime, time);
    gl.uniform3f(U.uCamPos, 0, 0.95, 7.2);
    gl.uniform3f(U.uCamTarget, 0, 0.78, 0);
    gl.uniform1f(U.uFov, 21);
    gl.uniform3f(U.uRot, S.pitch.value, S.yaw.value, -S.roll.value);
    gl.uniform3f(U.uSquash, 1 / Math.sqrt(sq) + breathe, sq - breathe * 0.6, 1 / Math.sqrt(sq) + breathe * 0.5);
    gl.uniform1f(U.uLift, Math.max(0, S.lift.value));
    gl.uniform1f(U.uPuff, S.puff.value);
    gl.uniform4f(U.uEars, S.perk.value, Math.sin(twL * Math.PI), Math.sin(twR * Math.PI), 0);
    gl.uniform4f(U.uEyeA, Math.max(0.01, P.w.value), Math.max(0.005, h), lidL, lidR);
    gl.uniform4f(U.uEyeB, P.angL.value, P.angR.value, P.smile.value, Math.max(0, P.bright.value));
    gl.uniform2f(U.uGaze, P.gazeX.value, P.gazeY.value);
    gl.uniform3f(U.uEyeColor, P.r.value, P.g.value, P.b.value);
    gl.uniform3f(U.uRimColor, 1.0, 0.66, 0.42);
    gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
  }

  function onPointer(e) {
    const r = container.getBoundingClientRect();
    pointer.x = Math.max(-1, Math.min(1, (e.clientX - (r.left + r.width / 2)) / Math.max(320, window.innerWidth / 2)));
    pointer.y = Math.max(-1, Math.min(1, (e.clientY - (r.top + r.height / 2)) / Math.max(240, window.innerHeight / 2)));
    interacting = performance.now();
  }
  if (opts.followPointer) window.addEventListener('pointermove', onPointer, { passive: true });
  kick();

  return {
    get state() { return state; },
    setState(next) { if (!STATE_TARGETS[next]) return; const prev = state; state = next; interacting = performance.now(); applyTargets(); if (next === 'happy' && prev !== 'happy') this.hop(); },
    setEyeColor(hex) { eyeColor = hex; applyTargets(); },
    setLevel(v) { level = Math.max(0, Math.min(1, v)); },
    lookAt(x, y) { pointer.x = x; pointer.y = y; },
    hop() { if (reducedMotion || state === 'alarm') return; S.squash.value = 0.88; S.squash.velocity = 0; S.lift.velocity = 1.6; },
    nudge() { if (state === 'alarm') return; S.roll.velocity += 2.0; S.squash.value = 0.95; twL = 1; },
    destroy() { destroyed = true; cancelAnimationFrame(rafId); ro.disconnect(); io.disconnect(); document.removeEventListener('visibilitychange', onVis); window.removeEventListener('pointermove', onPointer); gl.deleteProgram(prog); canvas.remove(); },
  };
}
