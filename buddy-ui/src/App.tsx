import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { OverlayView } from './components/OverlayView';
import { StageView } from './components/StageView';
import { summonF13Buddy } from './f13';
import { loadSavedOutfit, OUTFIT_PRESETS, saveOutfit } from './outfits';
import type { BuddyOutfit, PlovWsEvent } from './types';
import { usePlovEngine } from './usePlovEngine';

declare global {
  interface Window {
    plovOverlay?: {
      pushEvent: (event: PlovWsEvent) => void;
      setPreset: (presetId: string) => void;
      runPrompt: (prompt: string) => void;
      summonBuddy: (promptOrSvg: string) => Promise<void>;
    };
  }
}

function useReducedMotion(): boolean {
  const [reduced, setReduced] = useState(false);

  useEffect(() => {
    const query = window.matchMedia('(prefers-reduced-motion: reduce)');
    setReduced(query.matches);
    const onChange = (event: MediaQueryListEvent) => setReduced(event.matches);
    query.addEventListener('change', onChange);
    return () => query.removeEventListener('change', onChange);
  }, []);

  return reduced;
}

export function App() {
  const isOverlay = useMemo(() => {
    const params = new URLSearchParams(window.location.search);
    return params.get('mode') === 'overlay';
  }, []);

  const reducedMotion = useReducedMotion();
  const [outfit, setOutfit] = useState<BuddyOutfit>(() => loadSavedOutfit());
  const outfitRef = useRef<BuddyOutfit>(outfit);
  outfitRef.current = outfit;

  const engine = usePlovEngine();

  useEffect(() => {
    document.documentElement.classList.toggle('is-overlay', isOverlay);
    document.body.classList.toggle('is-overlay', isOverlay);
  }, [isOverlay]);

  const handleOutfitChange = useCallback((next: BuddyOutfit) => {
    setOutfit(next);
    saveOutfit(next);
  }, []);

  useEffect(() => {
    window.plovOverlay = {
      pushEvent: (event) => engine.injectOverlayEvent(event),
      setPreset: (presetId) => {
        const match = OUTFIT_PRESETS.find((preset) => preset.id === presetId);
        if (match) {
          handleOutfitChange({
            presetId: match.id,
            customBuddyId: null,
            customPath: null,
            customName: null,
            ...match.outfit,
          });
        }
      },
      runPrompt: (prompt) => {
        void engine.sendCommand(prompt);
      },
      summonBuddy: async (promptOrSvg) => {
        const current = outfitRef.current;
        const summoned = await summonF13Buddy(promptOrSvg);
        handleOutfitChange({
          ...current,
          presetId: null,
          type: 'clover',
          customBuddyId: summoned.id,
          customPath: summoned.path,
          customName: summoned.name,
          color: summoned.color,
        });
      },
    };
    return () => {
      delete window.plovOverlay;
    };
  }, [engine, handleOutfitChange]);

  if (isOverlay) {
    return (
      <OverlayView
        engine={engine}
        outfit={outfit}
        reducedMotion={reducedMotion}
        onOutfitChange={handleOutfitChange}
      />
    );
  }

  return (
    <StageView
      engine={engine}
      outfit={outfit}
      reducedMotion={reducedMotion}
      onOutfitChange={handleOutfitChange}
    />
  );
}

export default App;
