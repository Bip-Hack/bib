import { useEffect, useRef } from 'react';
import { bip } from '../bip';
import { useInView } from '../hooks/useMedia';
import { createBip, type BipCat } from '../bip/bipCat.js';

/**
 * "Meet BIP": the stage for the 3D object.
 *
 * Integration slot: mount the three.js object from design/bip3d into the
 * element marked `data-bip3d-slot` (`createBip(slotRef.current)`), drive it
 * with `setState` / `lookAt`, and hide the poster once the first frame renders
 * (set `data-live="true"` on `.meet-stage`). The poster is the chosen render
 * and stays as the fallback for no-WebGL and before load.
 */
export function BipObject() {
  const stageRef = useRef<HTMLDivElement>(null);
  const slotRef = useRef<HTMLDivElement>(null);
  const seen = useInView(stageRef, 0.6);

  // Mount the live Loaf. If WebGL2 is missing, the poster simply stays.
  useEffect(() => {
    const slot = slotRef.current;
    const stage = stageRef.current;
    if (!slot || !stage) return;
    let loaf: BipCat | null = null;
    try {
      loaf = createBip(slot, { quality: 'high' });
      requestAnimationFrame(() => stage.setAttribute('data-live', 'true'));
    } catch {
      return;
    }
    const live = loaf;
    let timer = 0;
    const enter = () => live.setState('listening');
    const leave = () => live.setState('deadpan');
    const click = () => {
      live.setState('happy');
      window.clearTimeout(timer);
      timer = window.setTimeout(() => live.setState('smug'), 1500);
    };
    stage.addEventListener('pointerenter', enter);
    stage.addEventListener('pointerleave', leave);
    stage.addEventListener('click', click);
    return () => {
      window.clearTimeout(timer);
      stage.removeEventListener('pointerenter', enter);
      stage.removeEventListener('pointerleave', leave);
      stage.removeEventListener('click', click);
      live.destroy();
    };
  }, []);

  // the notch glances down at its own portrait
  useEffect(() => {
    if (!seen) return;
    bip.setFocus(() => stageRef.current?.getBoundingClientRect() ?? null);
    const id = window.setTimeout(() => bip.setFocus(null), 2200);
    return () => {
      window.clearTimeout(id);
      bip.setFocus(null);
    };
  }, [seen]);

  return (
    <section className="meet" aria-labelledby="meet-title">
      <div className="meet-copy">
        <h2 id="meet-title" className="display h2">
          Meet BIP.
        </h2>
        <p className="lede">
          A small black loaf of a cat with two warm, half-lidded eyes. Deadpan by default. It perks up the moment you talk to it.
          Go on, poke it.
        </p>
      </div>
      <div className="meet-stage" ref={stageRef} data-live="false">
        <img
          className="meet-poster"
          src="/bip/bip-loaf.webp"
          width={1100}
          height={1100}
          loading="lazy"
          decoding="async"
          alt="BIP: a small black loaf of a cat with two warm, half-lidded glowing eyes"
        />
        <div ref={slotRef} className="bip3d-slot" data-bip3d-slot aria-hidden="true" />
      </div>
    </section>
  );
}
