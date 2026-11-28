import { ArchitectureSection } from './components/ArchitectureSection';
import { HeroSection } from './components/HeroSection';
import { Navbar } from './components/Navbar';
import { QuickstartFooter } from './components/QuickstartFooter';
import { SafetyFreezeSection } from './components/SafetyFreezeSection';
import { SpeedRaceSection } from './components/SpeedRaceSection';
import { useReducedMotion } from './hooks/useReducedMotion';

export function App() {
  const reducedMotion = useReducedMotion();

  return (
    <div className="relative min-h-screen bg-[#0c0d10] text-[#f5f7fa]">
      {/* Subtle top studio key-light glow matching Libraries.dev obsidian stage */}
      <div
        aria-hidden="true"
        className="pointer-events-none fixed inset-x-0 top-0 -z-0 h-[420px] bg-[radial-gradient(ellipse_60%_50%_at_50%_-10%,rgba(79,124,255,0.12),transparent)]"
      />

      <div className="relative z-10">
        <Navbar />
        <main>
          <HeroSection reducedMotion={reducedMotion} />
          <SpeedRaceSection reducedMotion={reducedMotion} />
          <SafetyFreezeSection reducedMotion={reducedMotion} />
          <ArchitectureSection />
        </main>
        <QuickstartFooter reducedMotion={reducedMotion} />
      </div>
    </div>
  );
}

export default App;
