import { useEffect, useId, useRef } from 'react';
import { EYE_POSES, Spring } from '../bip/eyePoses';
import type { MascotState } from '../bip/mood';
import { ALARM_RED } from '../bip/themes';

// BIP's eyes, drawn live in SVG. Every pose springs into the next (never a swap), they blink
// every few seconds, glance toward the cursor, slide while thinking, pulse while speaking,
// and in alarm everything stops: stillness is the alarm.

export const EYES_VIEW = { w: 600, h: 300, halfGap: 132, cy: 150 } as const;

interface BipEyesProps {
  state: MascotState;
  color: string;
  /** 0..1 voice level while listening. */
  level?: number;
  /** Follow the pointer with small saccades. */
  follow?: boolean;
  className?: string;
}

const KEYS = ['w', 'h', 'lidL', 'lidR', 'angL', 'angR', 'smile', 'bright', 'gazeX', 'gazeY', 'r', 'g', 'b'] as const;
type Key = (typeof KEYS)[number];

function hexToRgb(hex: string): [number, number, number] {
  const n = parseInt(hex.replace('#', ''), 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

function prefersReducedMotion(): boolean {
  try {
    return window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  } catch {
    return false;
  }
}

export function BipEyes({ state, color, level = 0, follow = true, className }: BipEyesProps) {
  const uid = useId().replace(/[^a-zA-Z0-9]/g, '');
  const svgRef = useRef<SVGSVGElement | null>(null);
  const live = useRef({ state, color, level });
  live.current = { state, color, level };

  const springs = useRef<Record<Key, Spring> | null>(null);
  if (!springs.current) {
    const pose = EYE_POSES[state] ?? EYE_POSES.deadpan;
    const [r, g, b] = hexToRgb(state === 'alarm' ? ALARM_RED : color);
    const init: Record<Key, number> = { ...pose, r, g, b };
    springs.current = Object.fromEntries(KEYS.map((k) => [k, new Spring(init[k])])) as Record<Key, Spring>;
  }

  // Retarget on every state / colour change. Alarm snaps: no easing into danger.
  useEffect(() => {
    const sp = springs.current!;
    const pose = EYE_POSES[state] ?? EYE_POSES.deadpan;
    const [r, g, b] = hexToRgb(state === 'alarm' ? ALARM_RED : color);
    const target: Record<Key, number> = { ...pose, r, g, b };
    for (const k of KEYS) {
      if (state === 'alarm' || prefersReducedMotion()) sp[k].snap(target[k]);
      else sp[k].target = target[k];
    }
  }, [state, color]);

  useEffect(() => {
    const svg = svgRef.current;
    if (!svg) return undefined;
    const sp = springs.current!;
    const q = <T extends Element>(sel: string) => Array.from(svg.querySelectorAll<T>(sel));
    const capsules = q<SVGRectElement>('[data-capsule]');
    const lids = q<SVGRectElement>('[data-lid]');
    const smiles = q<SVGCircleElement>('[data-smile]');
    const glow = svg.querySelector<SVGGElement>('[data-glow]');
    const reduced = prefersReducedMotion();

    const pointer = { x: 0, y: 0 };
    const gaze = { x: 0, y: 0 };
    let nextSaccade = 0;
    let nextBlink = 1.2 + Math.random() * 2;
    let blinkT = -1;
    let blink = 0;
    let time = 0;
    let last = performance.now();
    let raf = 0;

    const onPointer = (event: PointerEvent) => {
      const rect = svg.getBoundingClientRect();
      const cx = rect.left + rect.width / 2;
      const cy = rect.top + rect.height / 2;
      pointer.x = Math.max(-1, Math.min(1, (event.clientX - cx) / Math.max(280, window.innerWidth / 2)));
      pointer.y = Math.max(-1, Math.min(1, (event.clientY - cy) / Math.max(220, window.innerHeight / 2)));
    };
    if (follow && !reduced) window.addEventListener('pointermove', onPointer, { passive: true });

    const frame = (now: number) => {
      raf = requestAnimationFrame(frame);
      const dt = Math.min(0.033, (now - last) / 1000);
      last = now;
      time += dt;
      const { state: st, level: lv } = live.current;
      const frozen = st === 'alarm';

      if (!frozen && !reduced && st !== 'sleep') {
        nextBlink -= dt;
        if (nextBlink <= 0 && blinkT < 0) {
          blinkT = 0;
          nextBlink = 2.6 + Math.random() * 3.4;
          if (Math.random() < 0.16) nextBlink = 0.3; // the occasional double blink
        }
        if (blinkT >= 0) {
          blinkT += dt;
          blink = blinkT < 0.07 ? blinkT / 0.07 : Math.max(0, 1 - (blinkT - 0.07) / 0.14);
          if (blinkT > 0.21) {
            blinkT = -1;
            blink = 0;
          }
        }
        nextSaccade -= dt;
        if (nextSaccade <= 0) {
          gaze.x = pointer.x * 26;
          gaze.y = pointer.y * 14;
          nextSaccade = 0.14 + Math.random() * 0.4;
        }
      } else {
        blink = 0;
      }

      const pose = EYE_POSES[st] ?? EYE_POSES.deadpan;
      if (frozen) {
        sp.gazeX.target = 0;
        sp.gazeY.target = 0;
      } else {
        const slide = st === 'thinking' && !reduced ? Math.sin(time * 1.7) * 34 : 0;
        sp.gazeX.target = pose.gazeX + gaze.x + slide;
        sp.gazeY.target = pose.gazeY + gaze.y;
      }
      for (const k of KEYS) sp[k].step(dt);

      const speak =
        st === 'speaking' && !reduced ? 0.12 * Math.abs(Math.sin(time * 9)) * (0.6 + 0.4 * Math.sin(time * 2.3)) : 0;
      const listen = st === 'listening' ? lv * 0.18 : 0;
      const w = Math.max(4, sp.w.value);
      const h = Math.max(2, sp.h.value) * (1 + speak + listen);
      const gx = sp.gazeX.value;
      const gy = sp.gazeY.value;
      const cy = EYES_VIEW.cy + gy;
      const [r, g, b] = [sp.r.value, sp.g.value, sp.b.value].map((v) => Math.round(Math.min(255, Math.max(0, v))));
      const fill = `rgb(${r},${g},${b})`;

      for (let i = 0; i < 2; i += 1) {
        const cx = EYES_VIEW.w / 2 + (i === 0 ? -EYES_VIEW.halfGap : EYES_VIEW.halfGap) + gx;
        const lidBase = i === 0 ? sp.lidL.value : sp.lidR.value;
        const lid = Math.min(1, lidBase + (1 - lidBase) * blink);
        const ang = ((i === 0 ? sp.angL.value : sp.angR.value) * 180) / Math.PI;
        const top = cy - h / 2;
        for (const el of capsules.filter((c) => c.dataset.capsule === String(i))) {
          el.setAttribute('x', String(cx - w / 2));
          el.setAttribute('y', String(top));
          el.setAttribute('width', String(w));
          el.setAttribute('height', String(h));
          el.setAttribute('rx', String(Math.min(w, h) / 2));
          el.setAttribute('fill', fill);
        }
        const lidEl = lids[i];
        lidEl.setAttribute('x', String(cx - 200));
        lidEl.setAttribute('y', String(top + lid * h - 0.5));
        lidEl.setAttribute('transform', `rotate(${ang.toFixed(3)} ${cx} ${cy})`);
        const smile = Math.max(0, sp.smile.value);
        const smileEl = smiles[i];
        smileEl.setAttribute('cx', String(cx));
        smileEl.setAttribute('cy', String(cy + h * 0.36));
        smileEl.setAttribute('r', String(smile > 0.01 ? h * 0.56 * smile : 0));
      }
      const bright = Math.max(0, sp.bright.value);
      svg.style.opacity = String(Math.min(1, 0.35 + bright * 0.65));
      if (glow) glow.style.opacity = String(Math.min(1, 0.55 * bright));
    };
    raf = requestAnimationFrame(frame);

    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener('pointermove', onPointer);
    };
  }, [follow]);

  const eye = (i: number) => (
    <rect key={i} data-capsule={i} mask={`url(#${uid}-m${i})`} />
  );

  return (
    <svg
      ref={svgRef}
      className={`bip-eyes ${className ?? ''}`}
      viewBox={`0 0 ${EYES_VIEW.w} ${EYES_VIEW.h}`}
      aria-hidden="true"
      overflow="visible"
    >
      <defs>
        {[0, 1].map((i) => (
          <mask key={i} id={`${uid}-m${i}`} maskUnits="userSpaceOnUse" x={-200} y={-200} width={1000} height={700}>
            <rect data-lid={i} width={400} height={600} fill="#fff" />
            <circle data-smile={i} r={0} fill="#000" />
          </mask>
        ))}
        <filter id={`${uid}-glow`} x="-60%" y="-120%" width="220%" height="340%">
          <feGaussianBlur stdDeviation="16" />
        </filter>
      </defs>
      <g data-glow filter={`url(#${uid}-glow)`}>
        {[0, 1].map(eye)}
      </g>
      <g>{[0, 1].map(eye)}</g>
    </svg>
  );
}
