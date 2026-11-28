import { useState } from 'react';
import { BorderBeam } from 'border-beam';
import {
  ArrowDownRight,
  CheckCircle2,
  Cpu,
  MousePointerClick,
  Navigation,
  Orbit,
  Plane,
  ShieldAlert,
  Sparkles,
} from 'lucide-react';
import { CRIMSON_BEAM_CSS, HERO_BUDDIES, type BuddyPresetItem } from '../data/buddies';
import { GitHubMark } from './Navbar';
import { PlovGhostBuddy, type ShowcaseGhostPosture } from './PlovGhostBuddy';

interface HeroSectionProps {
  reducedMotion: boolean;
}

const POSTURE_CHIPS: { id: ShowcaseGhostPosture; label: string }[] = [
  { id: 'idle', label: 'Idle Float' },
  { id: 'thinking', label: 'Thinking' },
  { id: 'point', label: 'Point / Fly' },
  { id: 'happy', label: 'Happy' },
  { id: 'alert', label: '2FA Alert' },
];

export function HeroSection({ reducedMotion }: HeroSectionProps) {
  const [selectedId, setSelectedId] = useState<string>(HERO_BUDDIES[0].id);
  const [posture, setPosture] = useState<ShowcaseGhostPosture>('idle');
  const [whirlEnabled, setWhirlEnabled] = useState<boolean>(false);
  const [quipIndex, setQuipIndex] = useState<number>(0);
  const [hopCount, setHopCount] = useState<number>(0);

  const activeBuddy: BuddyPresetItem =
    HERO_BUDDIES.find((item) => item.id === selectedId) ?? HERO_BUDDIES[0];

  const activeQuip = activeBuddy.quips[quipIndex % activeBuddy.quips.length];

  const handleSelectBuddy = (preset: BuddyPresetItem) => {
    setSelectedId(preset.id);
    setQuipIndex(0);
  };

  const handleAvatarClick = () => {
    setHopCount((count) => count + 1);
    setQuipIndex((idx) => idx + 1);
  };

  const handleToggleWhirl = () => {
    setWhirlEnabled((prev) => {
      const next = !prev;
      if (next && posture === 'idle') {
        setPosture('thinking');
      }
      return next;
    });
  };

  const beamVariant =
    posture === 'alert'
      ? 'sunset'
      : posture === 'happy'
        ? 'forest'
        : activeBuddy.kind === 'f13-svg'
          ? 'colorful'
          : 'ocean';

  return (
    <section className="relative mx-auto max-w-6xl px-4 pt-10 pb-20 sm:px-6 sm:pt-16 lg:pt-20 lg:pb-28">
      <div className="grid items-center gap-12 lg:grid-cols-[1.04fr_0.96fr] lg:gap-12">
        {/* Left column: Headline, Airplane Mode badge, value prop, CTAs */}
        <div className="flex min-w-0 flex-col items-start">
          <div className="mb-6 inline-flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center gap-2 rounded-full bg-[#13241b] px-3.5 py-1.5 font-mono-tech text-xs font-medium tracking-wide text-[#4ade80] shadow-[inset_0_0_0_1px_rgba(74,222,128,0.28)]">
              <Plane className="h-3.5 w-3.5" aria-hidden="true" />
              <span>AIRPLANE MODE READY</span>
            </span>
            <span className="inline-flex items-center gap-1.5 rounded-full bg-white/[0.05] px-3 py-1.5 font-mono-tech text-xs text-[#b4bdd0] shadow-[inset_0_0_0_1px_rgba(255,255,255,0.08)]">
              <Cpu className="h-3.5 w-3.5 text-[#4FD1FF]" aria-hidden="true" />
              <span>Apple Silicon Metal · ~240 ms/step</span>
            </span>
          </div>

          <h1 className="font-display text-4xl leading-[1.05] font-semibold tracking-[-0.035em] text-white sm:text-5xl lg:text-[3.55rem]">
            Meet Plovik — your offline{' '}
            <span className="text-[#9ec5ff]">fluffy Ghost</span> Mac buddy. Zero bytes to the cloud.
          </h1>

          <p className="mt-6 max-w-[62ch] text-base leading-[1.6] text-[#b2bacb] sm:text-lg">
            Plovik lives in your MacBook notch and beside your cursor in a non-activating{' '}
            <code className="rounded bg-white/[0.06] px-1.5 py-0.5 font-mono-tech text-[0.9em] text-[#e2e8f5]">
              NSPanel
            </code>
            . It reads native{' '}
            <code className="rounded bg-white/[0.06] px-1.5 py-0.5 font-mono-tech text-[0.9em] text-[#e2e8f5]">
              AXUIElement
            </code>{' '}
            trees in 33 ms, runs a Distil Labs fine-tuned model locally on Metal, swoops to point
            at controls, and summons custom plush buddies from any F13 SVG silhouette.
          </p>

          <div className="mt-8 flex flex-wrap items-center gap-3.5">
            <a
              href="#quickstart"
              className="pressable inline-flex items-center gap-2 rounded-xl bg-white px-5 py-3 text-sm font-semibold text-[#0b0d12] shadow-[0_8px_24px_rgba(255,255,255,0.12)] hover:bg-[#e9eef9]"
            >
              <span>3-Command Quickstart</span>
              <ArrowDownRight className="h-4 w-4" aria-hidden="true" />
            </a>

            <a
              href="https://github.com/Plov-hack/plov"
              target="_blank"
              rel="noopener noreferrer"
              className="pressable inline-flex items-center gap-2.5 rounded-xl bg-[#191c25] px-5 py-3 text-sm font-medium text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.1),inset_0_0_0_1px_rgba(255,255,255,0.1)] hover:bg-[#212532]"
            >
              <GitHubMark className="h-4 w-4" />
              <span>Plov-hack/plov</span>
            </a>

            <a
              href="#speed-race"
              className="pressable inline-flex items-center gap-1.5 rounded-xl px-3.5 py-3 text-sm font-medium text-[#9aa4b8] hover:text-white"
            >
              <span>Run live benchmark</span>
              <span aria-hidden="true">→</span>
            </a>
          </div>

          {/* Crisp measured telemetry strip */}
          <dl className="mt-10 grid w-full grid-cols-3 gap-3 border-t border-white/[0.08] pt-6 sm:max-w-lg">
            <div>
              <dt className="font-mono-tech text-[11px] text-[#858fa3]">LOCAL LOOP</dt>
              <dd className="mt-1 font-mono-tech text-lg font-semibold text-white sm:text-xl">
                ~240 ms
              </dd>
            </div>
            <div>
              <dt className="font-mono-tech text-[11px] text-[#858fa3]">CLOUD VLM</dt>
              <dd className="mt-1 font-mono-tech text-lg font-semibold text-[#7d8597] line-through decoration-[#ff453a]/70 sm:text-xl">
                ~3,000 ms
              </dd>
            </div>
            <div>
              <dt className="font-mono-tech text-[11px] text-[#858fa3]">WI-FI UPLOAD</dt>
              <dd className="mt-1 font-mono-tech text-lg font-semibold text-[#4ade80] sm:text-xl">
                0 Bytes
              </dd>
            </div>
          </dl>
        </div>

        {/* Right column: Interactive Fluffy Ghost Buddy + BorderBeam Stage + Switcher */}
        <div className="flex min-w-0 flex-col gap-3.5">
          <BorderBeam
            size={posture === 'alert' ? 'pulse-inner' : 'md'}
            colorVariant={beamVariant}
            theme="dark"
            duration={posture === 'alert' ? 1.35 : 2.8}
            strength={posture === 'alert' ? 0.98 : 0.92}
            active={!reducedMotion}
            borderRadius={24}
            css={posture === 'alert' ? CRIMSON_BEAM_CSS : undefined}
            className="w-full shadow-[0_24px_60px_-15px_rgba(0,0,0,0.75)]"
          >
            <div className="obsidian-card relative rounded-[24px] p-5 sm:p-6">
              {/* Card top bar: Active buddy metadata + Whirl toggle */}
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <span
                    className="h-2.5 w-2.5 rounded-full ring-1 ring-white/25"
                    style={{ backgroundColor: activeBuddy.color }}
                  />
                  <span className="text-sm font-semibold text-white">{activeBuddy.name}</span>
                  <span className="rounded-md bg-white/[0.06] px-2 py-0.5 font-mono-tech text-[11px] text-[#a0aab8]">
                    {activeBuddy.subtitle}
                  </span>
                </div>

                <button
                  type="button"
                  onClick={handleToggleWhirl}
                  aria-pressed={whirlEnabled}
                  className={`pressable inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 font-mono-tech text-[11px] font-medium ${
                    whirlEnabled
                      ? 'bg-[#4fd1ff]/20 text-[#7ce2ff] shadow-[inset_0_0_0_1px_rgba(79,209,255,0.45)]'
                      : 'bg-white/[0.06] text-[#a5aec0] hover:bg-white/[0.1] hover:text-white'
                  }`}
                >
                  <Orbit className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Whirl {whirlEnabled ? 'ON' : 'OFF'}</span>
                </button>
              </div>

              {/* Expressive Ghost Posture Switcher */}
              <div
                role="group"
                aria-label="Preview Plovik animation states"
                className="mt-3 flex flex-wrap items-center gap-1.5"
              >
                {POSTURE_CHIPS.map((chip) => {
                  const active = posture === chip.id;
                  return (
                    <button
                      key={chip.id}
                      type="button"
                      onClick={() => setPosture(chip.id)}
                      aria-pressed={active}
                      className={`pressable inline-flex items-center gap-1 rounded-lg px-2.5 py-1 font-mono-tech text-[11px] font-medium ${
                        active
                          ? chip.id === 'alert'
                            ? 'bg-[#ff453a]/22 text-[#ff9b95] shadow-[inset_0_0_0_1px_rgba(255,69,58,0.45)]'
                            : chip.id === 'happy'
                              ? 'bg-[#30d158]/20 text-[#8af4a7] shadow-[inset_0_0_0_1px_rgba(48,209,88,0.42)]'
                              : 'bg-[#4f7cff]/22 text-[#b4d2ff] shadow-[inset_0_0_0_1px_rgba(79,124,255,0.45)]'
                          : 'bg-white/[0.04] text-[#98a2b6] hover:bg-white/[0.09] hover:text-white'
                      }`}
                    >
                      {chip.id === 'point' && <Navigation className="h-3 w-3" aria-hidden="true" />}
                      {chip.id === 'thinking' && <Sparkles className="h-3 w-3" aria-hidden="true" />}
                      {chip.id === 'happy' && <CheckCircle2 className="h-3 w-3" aria-hidden="true" />}
                      {chip.id === 'alert' && <ShieldAlert className="h-3 w-3" aria-hidden="true" />}
                      <span>{chip.label}</span>
                    </button>
                  );
                })}
              </div>

              {/* Speech bubble readout */}
              <div className="mt-3.5 rounded-xl bg-[#111319] px-3.5 py-2.5 text-[13px] leading-snug text-[#d5dceb] shadow-[inset_0_0_0_1px_rgba(255,255,255,0.06)]">
                <span className="mr-2 font-mono-tech text-[11px] text-[#6d9bff]">plov://hud</span>
                <span>
                  “
                  {posture === 'point'
                    ? 'Swooping to AXButton "Export PNG" — press Return to approve AXPress.'
                    : posture === 'alert'
                      ? 'Crimson safety hold! High-risk action frozen pending Vonage 2FA.'
                      : posture === 'happy'
                        ? 'AXPress verified locally in 224 ms — zero bytes uploaded.'
                        : activeQuip}
                  ”
                </span>
              </div>

              {/* Unclipped stage so Ghost float, swoop, and click-hops never crop */}
              <div className="relative flex min-h-[234px] flex-col items-center justify-center pt-8 pb-3 overflow-visible">
                {posture === 'point' && (
                  <div className="pointer-events-none absolute top-3 right-2 inline-flex items-center gap-1.5 rounded-lg bg-[#132038] px-2.5 py-1 font-mono-tech text-[11px] text-[#8ec8ff] shadow-[inset_0_0_0_1px_rgba(79,209,255,0.45),0_8px_20px_rgba(0,0,0,0.4)]">
                    <Navigation className="h-3 w-3 -rotate-45 text-[#4fd1ff]" aria-hidden="true" />
                    <span>AXButton · Export PNG</span>
                  </div>
                )}

                <div
                  aria-hidden="true"
                  className="pointer-events-none absolute bottom-4 h-7 w-36 rounded-full blur-md transition-opacity duration-300"
                  style={{ backgroundColor: `${activeBuddy.color}24` }}
                />

                <PlovGhostBuddy
                  buddy={activeBuddy}
                  posture={posture}
                  whirlEnabled={whirlEnabled}
                  reducedMotion={reducedMotion}
                  size={156}
                  onClick={handleAvatarClick}
                />
              </div>

              {/* Interactive hint footer inside stage */}
              <div className="flex flex-wrap items-center justify-between gap-2 border-t border-white/[0.07] pt-3 text-xs text-[#8f98ab]">
                <span className="inline-flex items-center gap-1.5">
                  <MousePointerClick className="h-3.5 w-3.5 text-[#4FD1FF]" aria-hidden="true" />
                  <span>Move cursor anywhere to track eyes · Click Plovik to hop</span>
                </span>
                <span className="font-mono-tech text-[11px] text-[#aeb7ca]">
                  shading=&quot;fabric&quot; · hops: {hopCount}
                </span>
              </div>

              {/* F13 Custom Vector Path Live Inspector when a vector silhouette is active */}
              {activeBuddy.kind === 'f13-svg' && activeBuddy.path && (
                <div className="mt-3.5 flex items-center gap-3 rounded-xl bg-[#10131c] p-3 shadow-[inset_0_0_0_1px_rgba(139,149,255,0.24)]">
                  <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-lg bg-[#171b29] shadow-[inset_0_0_0_1px_rgba(255,255,255,0.08)]">
                    <svg viewBox="0 0 100 100" className="h-8 w-8" aria-hidden="true">
                      <path
                        d={activeBuddy.path}
                        fill={`${activeBuddy.color}28`}
                        stroke={activeBuddy.color}
                        strokeWidth="4"
                      />
                    </svg>
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                      <span className="font-mono-tech text-[11px] font-semibold text-[#a8b3ff]">
                        F13 VECTOR → LIVING PLUSH BUDDY
                      </span>
                    </div>
                    <p className="truncate font-mono-tech text-[11px] text-[#8d96ab]">
                      {activeBuddy.vectorSpec}
                    </p>
                  </div>
                </div>
              )}

              {/* 1-Click Outfit & F13 Vector Buddy Switcher */}
              <div className="mt-4">
                <div className="mb-2 flex items-center justify-between">
                  <span className="text-xs font-medium text-[#b5bece]">
                    1-Click Companion &amp; F13 Vector Buddy Switcher
                  </span>
                  <span className="font-mono-tech text-[11px] text-[#7c869b]">
                    Default Ghost + 4 Outfits + 2 F13 SVGs
                  </span>
                </div>

                <div
                  role="group"
                  aria-label="Select Plovik Ghost, outfit preset, or F13 custom SVG silhouette"
                  className="grid grid-cols-2 gap-2"
                >
                  {HERO_BUDDIES.map((preset, index) => {
                    const isSelected = preset.id === activeBuddy.id;
                    const isDefaultGhost = index === 0;
                    return (
                      <button
                        key={preset.id}
                        type="button"
                        onClick={() => handleSelectBuddy(preset)}
                        aria-pressed={isSelected}
                        className={`pressable flex items-center justify-between gap-2 rounded-xl px-3 py-2 text-left text-xs transition-colors ${
                          isDefaultGhost ? 'col-span-2' : ''
                        } ${
                          isSelected
                            ? 'bg-white/[0.12] text-white shadow-[inset_0_0_0_1px_rgba(255,255,255,0.24)]'
                            : 'bg-white/[0.04] text-[#a6afbf] shadow-[inset_0_0_0_1px_rgba(255,255,255,0.06)] hover:bg-white/[0.08] hover:text-white'
                        }`}
                      >
                        <span className="flex min-w-0 items-center gap-2">
                          <span
                            className="h-2 w-2 shrink-0 rounded-full ring-1 ring-white/20"
                            style={{ backgroundColor: preset.color }}
                          />
                          <span className="truncate font-medium">{preset.name}</span>
                          {isDefaultGhost && (
                            <span className="hidden truncate font-mono-tech text-[10.5px] text-[#9aa4b8] sm:inline">
                              — Fluffy white furry Ghost · cursor-tracking oval eyes
                            </span>
                          )}
                        </span>
                        {isDefaultGhost && (
                          <span className="shrink-0 rounded bg-white/[0.12] px-1.5 py-0.5 font-mono-tech text-[10px] font-medium text-white">
                            DEFAULT
                          </span>
                        )}
                        {preset.kind === 'f13-svg' && (
                          <span className="shrink-0 rounded bg-[#8B95FF]/20 px-1.5 py-0.5 font-mono-tech text-[10px] font-medium text-[#b8c0ff]">
                            F13 SVG
                          </span>
                        )}
                      </button>
                    );
                  })}
                </div>
              </div>
            </div>
          </BorderBeam>
        </div>
      </div>
    </section>
  );
}
