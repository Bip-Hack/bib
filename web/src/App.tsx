import { BipNotch } from './bip';
import { BipObject } from './components/BipObject';
import { Hero } from './components/Hero';
import { Install } from './components/Install';
import { MenuBar } from './components/MenuBar';
import { Offline } from './components/Offline';
import { Safety } from './components/Safety';
import { Teach } from './components/Teach';
import { Voice } from './components/Voice';
import { useReducedMotion } from './hooks/useMedia';

export function App() {
  const reduced = useReducedMotion();
  return (
    <>
      <a className="skip" href="#points">
        Skip to content
      </a>
      <MenuBar />
      <BipNotch reduced={reduced} />
      <main>
        <Hero />
        <BipObject />
        <Teach />
        <Safety />
        <Offline />
        <Voice />
      </main>
      <Install />
      <div className="screen-rim" aria-hidden="true" />
    </>
  );
}
