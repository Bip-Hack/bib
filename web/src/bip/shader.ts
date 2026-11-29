// BIP is drawn as signed distance fields in one fragment shader.
// One material (liquid black glass, hairline light rim), one light (the eyes).
// The notch, the listening pill, the card, the droplet and its label are all
// one field joined with smooth-min, so splits and merges are real metaball
// behaviour, not crossfades.

export const VERT = `#version 300 es
in vec2 a_pos;
void main() { gl_Position = vec4(a_pos, 0.0, 1.0); }
`;

export const WAVE_BARS = 14;

export const FRAG = `#version 300 es
precision highp float;

uniform vec2  u_res;      // device px
uniform float u_dpr;
uniform float u_time;
uniform vec4  u_notch;    // cx, w, h, r          (css px, y down)
uniform vec4  u_dropA;    // ax, ay, ra, on
uniform vec4  u_dropB;    // bx, by, rb, goo k
uniform vec4  u_label;    // x, y, w, h (top-left)
uniform vec4  u_eyeL;     // cx, cy, w, h
uniform vec4  u_eyeR;
uniform vec4  u_eyeFx;    // happy, bright, wave, -
uniform vec4  u_lid;      // left: amount, tilt; right: amount, tilt
uniform vec3  u_core;
uniform vec3  u_glow;
uniform vec4  u_rim;      // rgb, heat
uniform vec4  u_fx;       // shimmerX, shimmer, pool, shadow
uniform vec4  u_wave;     // cx, cy, width, height
uniform float u_bars[${WAVE_BARS}];

out vec4 o;

float smin(float a, float b, float k) {
  float h = max(k - abs(a - b), 0.0) / k;
  return min(a, b) - h * h * k * 0.25;
}

float sdBox(vec2 p, vec2 b, float r) {
  vec2 q = abs(p) - b + r;
  return length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - r;
}

float cro(vec2 a, vec2 b) { return a.x * b.y - a.y * b.x; }

// Inigo Quilez, uneven capsule between two circles.
float sdUneven(vec2 p, vec2 pa, vec2 pb, float ra, float rb) {
  vec2 ba = pb - pa;
  float h = dot(ba, ba);
  float dr = ra - rb;
  if (h <= dr * dr + 0.05) {
    return ra > rb ? length(p - pa) - ra : length(p - pb) - rb;
  }
  p -= pa;
  vec2 q = vec2(dot(p, vec2(ba.y, -ba.x)), dot(p, ba)) / h;
  q.x = abs(q.x);
  vec2 c = vec2(sqrt(h - dr * dr), dr);
  float k = cro(c, q);
  float m = dot(c, q);
  float n = dot(q, q);
  if (k < 0.0) return sqrt(h * n) - ra;
  if (k > c.x) return sqrt(h * (n + 1.0 - 2.0 * q.y)) - rb;
  return m - ra;
}

float sdNotch(vec2 p) {
  float cx = u_notch.x, w = u_notch.y, h = u_notch.z, r = u_notch.w;
  float ext = 80.0;
  vec2 c = vec2(cx, (h - ext) * 0.5);
  vec2 b = vec2(w * 0.5, (h + ext) * 0.5);
  float d = sdBox(p - c, b, min(r, min(b.x, b.y)));
  // the top edge of the screen is material too: the smooth union gives the
  // notch its concave shoulders where it meets the bezel
  return smin(d, p.y, 12.0);
}

float sdDrop(vec2 p) {
  if (u_dropA.w < 0.5) return 1e5;
  float d = sdUneven(p, u_dropA.xy, u_dropB.xy, max(u_dropA.z, 0.01), max(u_dropB.z, 0.01));
  if (u_label.z > 1.0) {
    vec2 lc = u_label.xy + u_label.zw * 0.5;
    float dl = sdBox(p - lc, u_label.zw * 0.5, u_label.w * 0.5);
    d = smin(d, dl, 20.0);
  }
  return d;
}

float smax(float a, float b, float k) { return -smin(-a, -b, k); }

// An eye is a soft capsule behind smoked glass with a heavy flat upper lid.
// lid = how much of the eye the lid covers (0 open, 1 shut), tilt in radians.
float sdEye(vec2 p, vec4 e, float happy, float lid, float tilt) {
  vec2 q = p - e.xy;
  float w = max(e.z, 0.5), h = max(e.w, 0.5);
  float cap = sdBox(q, vec2(w, h) * 0.5, min(w, h) * 0.5);
  if (lid > 0.002) {
    float yLid = -h * 0.5 + clamp(lid, 0.0, 1.0) * (h + 2.0);
    vec2 n = vec2(-sin(tilt), cos(tilt));
    cap = smax(cap, yLid - dot(q, n), 1.6);
  }
  if (happy > 0.002) {
    float ra = max(h * 0.42, w * 0.95);
    float th = w * 0.34;
    vec2 a = vec2(abs(q.x), -(q.y - ra * 0.62));
    vec2 sc = vec2(sin(1.0), cos(1.0));
    float arc = ((sc.y * a.x > sc.x * a.y) ? length(a - sc * ra) : abs(length(a) - ra)) - th;
    cap = mix(cap, arc, happy);
  }
  return cap;
}

float sdBars(vec2 p) {
  if (u_eyeFx.z < 0.01) return 1e5;
  if (abs(p.x - u_wave.x) > u_wave.z * 0.5 + 4.0 || abs(p.y - u_wave.y) > u_wave.w) return 1e5;
  float d = 1e5;
  float n = float(${WAVE_BARS});
  for (int i = 0; i < ${WAVE_BARS}; i++) {
    float x = u_wave.x - u_wave.z * 0.5 + (float(i) + 0.5) * u_wave.z / n;
    float hh = max(2.6, u_bars[i] * u_wave.w * u_eyeFx.z);
    d = min(d, sdBox(p - vec2(x, u_wave.y), vec2(1.3, hh * 0.5), 1.3));
  }
  return d;
}

void main() {
  vec2 p = vec2(gl_FragCoord.x, u_res.y - gl_FragCoord.y) / u_dpr;
  float px = 1.0 / u_dpr;

  float dN = sdNotch(p);
  float dD = sdDrop(p);
  float d = smin(dN, dD, u_dropB.w);

  float cov = clamp(0.5 - d / px, 0.0, 1.0);

  // -- eyes & light ---------------------------------------------------------
  float happy = u_eyeFx.x;
  float bright = u_eyeFx.y;
  float de = min(sdEye(p, u_eyeL, happy, u_lid.x, u_lid.y), sdEye(p, u_eyeR, happy, u_lid.z, u_lid.w));
  float ew = max(min(u_eyeL.z, u_eyeL.w), 2.5);
  float eyeCore = clamp(0.5 - de / px, 0.0, 1.0);
  float near = max(de, 0.0);
  // light diffusing behind smoked glass: tight, no halo
  float eyeGlow = exp(-near / (ew * 0.6)) * 0.5 + exp(-near / (ew * 3.0)) * 0.08;
  vec3 eyeCol = mix(u_glow, u_core, smoothstep(0.0, -ew * 0.38, de));

  // -- material ---------------------------------------------------------------
  vec2 g = vec2(dFdx(d), -dFdy(d));
  float gl = length(g);
  vec2 n2 = gl > 1e-5 ? g / gl : vec2(0.0);
  float depth = max(-d, 0.0);
  float edge = 1.0 - smoothstep(0.0, 10.0, depth);
  // the notch is hardware: flat. Only the free liquid gets a domed profile.
  float liquid = 1.0 - smoothstep(-4.0, 10.0, dD - dN);
  vec3 N = normalize(vec3(n2 * edge * mix(0.35, 1.6, liquid), 1.0));
  vec3 L = normalize(vec3(-0.35, -0.8, 0.6));
  float spec = pow(max(dot(reflect(-L, N), vec3(0.0, 0.0, 1.0)), 0.0), 26.0);

  vec3 col = vec3(0.018, 0.018, 0.022);
  // eyes light the inside of the black
  col += u_glow * eyeGlow * bright * 0.5;

  // waveform between the eyes
  float db = sdBars(p);
  float barCore = clamp(0.5 - db / px, 0.0, 1.0);
  col += u_glow * exp(-max(db, 0.0) / 3.5) * 0.22 * u_eyeFx.z;
  col = mix(col, mix(u_glow, u_core, 0.45), barCore * 0.92);

  // hairline rim, hidden where the body meets the top edge
  vec3 rimCol = u_rim.rgb;
  float band = exp(-abs(d + 0.7) / 0.6) * smoothstep(0.5, 4.0, p.y);
  float shimmer = u_fx.y * exp(-pow((p.x - u_fx.x) / 46.0, 2.0));
  // free liquid carries a brighter rim so it reads on the notch-black page
  col += rimCol * band * (0.07 + u_rim.a * 0.55 + shimmer * 0.9 + liquid * 0.45);
  col += mix(vec3(1.0), rimCol, 0.25) * pow(edge, 3.0) * 0.045 * smoothstep(0.5, 6.0, p.y);
  col += vec3(1.0) * spec * mix(0.12, 0.7, liquid);

  col = mix(col, eyeCol * min(bright, 1.4), eyeCore);

  // -- outside: light pool from the eyes, contact shadow under the droplet --
  vec2 mid = (u_eyeL.xy + u_eyeR.xy) * 0.5;
  float pd = length((p - mid) * vec2(0.5, 1.0));
  float poolWin = 1.0 - smoothstep(110.0, 190.0, pd);
  vec3 outside = u_glow * exp(-pd / 80.0) * u_fx.z * poolWin;
  outside += u_glow * eyeGlow * bright * 0.08;
  float sh = 0.0;
  if (u_dropA.w > 0.5) {
    float ds = sdDrop(p - vec2(0.0, 9.0));
    sh = (1.0 - smoothstep(-6.0, 22.0, ds)) * u_fx.w;
  }

  // dither the soft light so it never bands on 8-bit displays
  float n = fract(sin(dot(gl_FragCoord.xy, vec2(12.9898, 78.233))) * 43758.5453);
  outside += (n - 0.5) / 255.0 * step(0.002, dot(outside, vec3(1.0)));
  float a = cov + sh * (1.0 - cov);
  o = vec4(col * cov + max(outside, 0.0) * (1.0 - cov), a);
}
`;
