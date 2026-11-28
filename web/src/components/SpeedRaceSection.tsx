import { useEffect, useRef, useState } from 'react';
import { BorderBeam } from 'border-beam';
import {
  CheckCircle2,
  CloudOff,
  Loader2,
  Play,
  RotateCcw,
  Wifi,
  Zap,
} from 'lucide-react';

interface SpeedRaceSectionProps {
  reducedMotion: boolean;
}

interface WorkflowStep {
  id: number;
  label: string;
  detail: string;
  plovMs: number;
  cloudMs: number;
}

const WORKFLOW_STEPS: WorkflowStep[] = [
  {
    id: 1,
    label: 'Read Finder window & select 12 assets',
    detail: 'Batched AXUIElement BFS (34 ms) + Qwen3.5-0.8B JSON',
    plovMs: 268,
    cloudMs: 2950,
  },
  {
    id: 2,
    label: 'Open Preview batch export dialog',
    detail: 'KV-cached Metal decode (198 ms) + CGEvent shortcut',
    plovMs: 294,
    cloudMs: 3120,
  },
  {
    id: 3,
    label: 'Route WebP output into /Release-2026',
    detail: 'AXFrame target lock (41 ms) + strict schema path check',
    plovMs: 312,
    cloudMs: 3040,
  },
  {
    id: 4,
    label: 'Commit chDB SQL trace & speak summary',
    detail: 'chDB MergeTree (2.7 ms) + Gradium Phonon TTS (<50 ms)',
    plovMs: 286,
    cloudMs: 2890,
  },
];

const PLOV_TOTAL_MS = WORKFLOW_STEPS.reduce((acc, step) => acc + step.plovMs, 0); // 1,160 ms
const CLOUD_TOTAL_MS = WORKFLOW_STEPS.reduce((acc, step) => acc + step.cloudMs, 0); // 12,000 ms

const STAGE_BREAKDOWN = [
  {
    component: 'AXUIElement BFS Capture',
    measured: '33–70 ms',
    note: 'Chrome 33 ms · Finder 70 ms · zero Screen Recording TCC',
  },
  {
    component: 'Qwen3.5-0.8B Metal GPU',
    measured: '150–240 ms',
    note: 'llama-server -ngl 99 · 116 tok/s · strict JSON grammar',
  },
  {
    component: 'ClickHouse chDB SQL',
    measured: '2.7 ms',
    note: 'In-process MergeTree trace & latency aggregation',
  },
  {
    component: 'Gradium Phonon TTS',
    measured: '<50 ms',
    note: '55 MB Q4 local voice · sub-20 ms first audio byte',
  },
];

export function SpeedRaceSection({ reducedMotion }: SpeedRaceSectionProps) {
  const [elapsedMs, setElapsedMs] = useState<number>(0);
  const [running, setRunning] = useState<boolean>(false);
  const [hasRun, setHasRun] = useState<boolean>(false);
  const rafRef = useRef<number | null>(null);
  const startRef = useRef<number>(0);

  useEffect(() => {
    return () => {
      if (rafRef.current !== null) {
        cancelAnimationFrame(rafRef.current);
      }
    };
  }, []);

  const startRace = () => {
    if (rafRef.current !== null) {
      cancelAnimationFrame(rafRef.current);
    }

    setHasRun(true);

    if (reducedMotion) {
      setElapsedMs(CLOUD_TOTAL_MS);
      setRunning(false);
      return;
    }

    setElapsedMs(0);
    setRunning(true);
    startRef.current = performance.now();

    const tick = (now: number) => {
      const nextElapsed = Math.min(now - startRef.current, CLOUD_TOTAL_MS);
      setElapsedMs(nextElapsed);

      if (nextElapsed < CLOUD_TOTAL_MS) {
        rafRef.current = requestAnimationFrame(tick);
      } else {
        setRunning(false);
        rafRef.current = null;
      }
    };

    rafRef.current = requestAnimationFrame(tick);
  };

  const plovElapsed = hasRun ? Math.min(elapsedMs, PLOV_TOTAL_MS) : 0;
  const cloudElapsed = hasRun ? Math.min(elapsedMs, CLOUD_TOTAL_MS) : 0;

  const plovFinished = hasRun && plovElapsed >= PLOV_TOTAL_MS;
  const cloudFinished = hasRun && cloudElapsed >= CLOUD_TOTAL_MS;

  const plovProgressPct = hasRun ? Math.min(100, (plovElapsed / PLOV_TOTAL_MS) * 100) : 0;
  const cloudProgressPct = hasRun ? Math.min(100, (cloudElapsed / CLOUD_TOTAL_MS) * 100) : 0;

  const uploadedMb = ((cloudElapsed / CLOUD_TOTAL_MS) * 6.4).toFixed(1);

  const getStepStatus = (steps: WorkflowStep[], currentElapsed: number, mode: 'plov' | 'cloud') => {
    let cumulative = 0;
    return steps.map((step) => {
      const duration = mode === 'plov' ? step.plovMs : step.cloudMs;
      const start = cumulative;
      const end = cumulative + duration;
      cumulative = end;

      if (!hasRun || currentElapsed <= start) {
        return 'pending' as const;
      }
      if (currentElapsed >= end) {
        return 'done' as const;
      }
      return 'active' as const;
    });
  };

  const plovStepStates = getStepStatus(WORKFLOW_STEPS, plovElapsed, 'plov');
  const cloudStepStates = getStepStatus(WORKFLOW_STEPS, cloudElapsed, 'cloud');

  const plovBeamActive = !reducedMotion;
  const plovBeamDuration = plovFinished ? 1.5 : running ? 1.25 : 3.1;
  const plovBeamStrength = plovFinished || running ? 0.96 : 0.68;

  return (
    <section
      id="speed-race"
      className="mx-auto max-w-6xl scroll-mt-20 border-t border-white/[0.07] px-4 py-20 sm:px-6 lg:py-24"
    >
      <div className="flex flex-col justify-between gap-6 md:flex-row md:items-end">
        <div className="max-w-2xl">
          <h2 className="font-display text-3xl leading-[1.08] font-semibold tracking-[-0.03em] text-white sm:text-4xl">
            Cloud Computer Use vs. Plov Local
          </h2>
          <p className="mt-3.5 text-base leading-[1.6] text-[#a9b2c4]">
            Cloud agents capture full-screen PNGs, upload megabytes over Wi-Fi, and wait ~3,000 ms
            per click. Plov queries native macOS accessibility nodes and runs a distilled 0.8B model
            on Metal in ~240–350 ms/step.
          </p>
        </div>

        <div className="flex shrink-0 items-center gap-3">
          <button
            type="button"
            onClick={startRace}
            className="pressable inline-flex items-center gap-2.5 rounded-xl bg-[#4F7CFF] px-5 py-3 text-sm font-semibold text-white shadow-[0_10px_28px_-6px_rgba(79,124,255,0.55),inset_0_1px_0_rgba(255,255,255,0.25)] hover:bg-[#5f89ff]"
          >
            {hasRun && !running ? (
              <RotateCcw className="h-4 w-4" aria-hidden="true" />
            ) : (
              <Play className="h-4 w-4 fill-current" aria-hidden="true" />
            )}
            <span>{hasRun ? 'Run 4-Step Mac Workflow Again' : 'Run 4-Step Mac Workflow'}</span>
          </button>
        </div>
      </div>

      {/* Side-by-side interactive race cards */}
      <div className="mt-10 grid gap-6 lg:grid-cols-2" aria-live="polite">
        {/* Plov Local Card wrapped in BorderBeam */}
        <BorderBeam
          size={plovFinished ? 'pulse-inner' : 'md'}
          colorVariant={plovFinished ? 'forest' : 'ocean'}
          theme="dark"
          duration={plovBeamDuration}
          strength={plovBeamStrength}
          active={plovBeamActive}
          borderRadius={20}
          className="w-full min-w-0"
        >
          <div className="obsidian-card flex h-full flex-col justify-between rounded-[20px] p-6">
            <div>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2.5">
                  <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-[#4F7CFF]/18 text-[#7fb2ff] shadow-[inset_0_0_0_1px_rgba(79,124,255,0.35)]">
                    <Zap className="h-4 w-4" aria-hidden="true" />
                  </span>
                  <div>
                    <h3 className="text-base font-semibold text-white">Plov Local · Apple M1 Max</h3>
                    <p className="font-mono-tech text-xs text-[#8e98ad]">
                      ~240–350 ms/step · 127.0.0.1 Metal Loop
                    </p>
                  </div>
                </div>

                <div className="flex items-center gap-2">
                  {plovFinished ? (
                    <span className="inline-flex items-center gap-1.5 rounded-full bg-[#13291d] px-3 py-1 font-mono-tech text-xs font-semibold text-[#4ade80] shadow-[inset_0_0_0_1px_rgba(74,222,128,0.3)]">
                      <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>DONE · 1.16s (10.3×)</span>
                    </span>
                  ) : (
                    <span className="inline-flex items-center gap-1.5 rounded-full bg-white/[0.06] px-3 py-1 font-mono-tech text-xs text-[#d6deed]">
                      <CloudOff className="h-3.5 w-3.5 text-[#4FD1FF]" aria-hidden="true" />
                      <span>0.0 MB sent</span>
                    </span>
                  )}
                </div>
              </div>

              {/* Timer & progress bar */}
              <div className="mt-5 rounded-xl bg-[#101218] p-3.5 shadow-[inset_0_0_0_1px_rgba(255,255,255,0.06)]">
                <div className="flex items-baseline justify-between">
                  <span className="font-mono-tech text-xs text-[#8f98ab]">ELAPSED WALL TIME</span>
                  <span className="font-mono-tech text-2xl font-semibold text-white">
                    {hasRun ? `${(plovElapsed / 1000).toFixed(2)}s` : '0.00s'}
                    <span className="ml-1.5 text-xs font-normal text-[#7f889b]">/ 1.16s</span>
                  </span>
                </div>
                <div className="mt-2.5 h-2 w-full overflow-hidden rounded-full bg-white/[0.06]">
                  <div
                    className="h-full rounded-full transition-[width] duration-75 ease-linear"
                    style={{
                      width: `${plovProgressPct}%`,
                      backgroundColor: plovFinished ? '#30D158' : '#4FD1FF',
                    }}
                  />
                </div>
              </div>

              {/* 4 steps list */}
              <ol className="mt-5 space-y-2.5">
                {WORKFLOW_STEPS.map((step, index) => {
                  const state = plovStepStates[index];
                  return (
                    <li
                      key={step.id}
                      className={`flex items-center justify-between gap-3 rounded-xl px-3.5 py-2.5 text-xs transition-colors ${
                        state === 'done'
                          ? 'bg-[#13221a] text-[#e7f6ed] shadow-[inset_0_0_0_1px_rgba(48,209,88,0.24)]'
                          : state === 'active'
                            ? 'bg-[#162033] text-white shadow-[inset_0_0_0_1px_rgba(79,209,255,0.35)]'
                            : 'bg-white/[0.03] text-[#959fb4] shadow-[inset_0_0_0_1px_rgba(255,255,255,0.05)]'
                      }`}
                    >
                      <div className="min-w-0">
                        <div className="flex items-center gap-2 font-medium">
                          {state === 'done' ? (
                            <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-[#30D158]" />
                          ) : state === 'active' ? (
                            <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-[#4FD1FF]" />
                          ) : (
                            <span className="h-3.5 w-3.5 shrink-0 rounded-full border border-white/20" />
                          )}
                          <span className="truncate">{step.label}</span>
                        </div>
                        <p className="mt-0.5 truncate pl-5.5 font-mono-tech text-[11px] text-[#7f8a9f]">
                          {step.detail}
                        </p>
                      </div>
                      <span className="shrink-0 font-mono-tech text-[11px] font-medium text-[#b8c3d9]">
                        {step.plovMs} ms
                      </span>
                    </li>
                  );
                })}
              </ol>
            </div>

            <div className="mt-5 flex items-center justify-between border-t border-white/[0.07] pt-3.5 font-mono-tech text-[11px] text-[#8f99ad]">
              <span>Distilled Qwen3.5-0.8B (+58 pp JSON legality vs base)</span>
              <span className="text-[#4ade80]">Wi-Fi OFF OK</span>
            </div>
          </div>
        </BorderBeam>

        {/* Cloud Computer Use Card */}
        <div
          className="obsidian-card flex h-full min-w-0 flex-col justify-between rounded-[20px] p-6"
          aria-busy={running && !cloudFinished}
        >
          <div>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2.5">
                <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-white/[0.06] text-[#9aa4b8] shadow-[inset_0_0_0_1px_rgba(255,255,255,0.1)]">
                  <Wifi className="h-4 w-4" aria-hidden="true" />
                </span>
                <div>
                  <h3 className="text-base font-semibold text-[#d7deec]">
                    Cloud Computer Use · VLM API
                  </h3>
                  <p className="font-mono-tech text-xs text-[#7f889c]">
                    ~3,000 ms/step · Full-screen PNG upload loop
                  </p>
                </div>
              </div>

              <div>
                {running && !cloudFinished ? (
                  <span className="inline-flex items-center gap-1.5 rounded-full bg-[#2a1d14] px-3 py-1 font-mono-tech text-xs text-[#ffb340] shadow-[inset_0_0_0_1px_rgba(255,159,10,0.28)]">
                    <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                    <span>{uploadedMb} MB up…</span>
                  </span>
                ) : cloudFinished ? (
                  <span className="inline-flex items-center gap-1.5 rounded-full bg-white/[0.06] px-3 py-1 font-mono-tech text-xs text-[#9ca6ba]">
                    <span>12.00s · 6.4 MB</span>
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-1.5 rounded-full bg-white/[0.05] px-3 py-1 font-mono-tech text-xs text-[#8992a6]">
                    <span>Online + TCC</span>
                  </span>
                )}
              </div>
            </div>

            {/* Timer & sluggish progress bar */}
            <div className="mt-5 rounded-xl bg-[#101218] p-3.5 shadow-[inset_0_0_0_1px_rgba(255,255,255,0.06)]">
              <div className="flex items-baseline justify-between">
                <span className="font-mono-tech text-xs text-[#8f98ab]">ELAPSED WALL TIME</span>
                <span className="font-mono-tech text-2xl font-semibold text-[#c5cede]">
                  {hasRun ? `${(cloudElapsed / 1000).toFixed(2)}s` : '0.00s'}
                  <span className="ml-1.5 text-xs font-normal text-[#747d90]">/ 12.00s</span>
                </span>
              </div>
              <div className="mt-2.5 h-2 w-full overflow-hidden rounded-full bg-white/[0.06]">
                <div
                  className="h-full rounded-full bg-[#FF9F0A]/80 transition-[width] duration-75 ease-linear"
                  style={{ width: `${cloudProgressPct}%` }}
                />
              </div>
            </div>

            {/* 4 sluggish cloud steps */}
            <ol className="mt-5 space-y-2.5">
              {WORKFLOW_STEPS.map((step, index) => {
                const state = cloudStepStates[index];
                return (
                  <li
                    key={step.id}
                    className={`flex items-center justify-between gap-3 rounded-xl px-3.5 py-2.5 text-xs transition-colors ${
                      state === 'done'
                        ? 'bg-white/[0.05] text-[#c7d0e0] shadow-[inset_0_0_0_1px_rgba(255,255,255,0.1)]'
                        : state === 'active'
                          ? 'bg-[#241b14] text-[#ffd494] shadow-[inset_0_0_0_1px_rgba(255,159,10,0.3)]'
                          : 'bg-white/[0.025] text-[#7c8599] shadow-[inset_0_0_0_1px_rgba(255,255,255,0.04)]'
                    }`}
                  >
                    <div className="min-w-0">
                      <div className="flex items-center gap-2 font-medium">
                        {state === 'done' ? (
                          <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-[#8e98ad]" />
                        ) : state === 'active' ? (
                          <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin text-[#FF9F0A]" />
                        ) : (
                          <span className="h-3.5 w-3.5 shrink-0 rounded-full border border-white/15" />
                        )}
                        <span className="truncate">{step.label}</span>
                      </div>
                      <p className="mt-0.5 truncate pl-5.5 font-mono-tech text-[11px] text-[#70798c]">
                        1.6 MB PNG capture + HTTPS upload + frontier VLM queue
                      </p>
                    </div>
                    <span className="shrink-0 font-mono-tech text-[11px] text-[#8d96aa]">
                      {(step.cloudMs / 1000).toFixed(2)}s
                    </span>
                  </li>
                );
              })}
            </ol>
          </div>

          <div className="mt-5 flex items-center justify-between border-t border-white/[0.07] pt-3.5 font-mono-tech text-[11px] text-[#7f889c]">
            <span>4 full-desktop screenshots streamed to remote servers</span>
            <span className="text-[#ff9f0a]">Fails offline</span>
          </div>
        </div>
      </div>

      {/* Measured Apple M1 Max Benchmark Breakdown Bar */}
      <div className="obsidian-well mt-6 grid gap-4 rounded-2xl p-5 sm:grid-cols-2 lg:grid-cols-4">
        {STAGE_BREAKDOWN.map((item) => (
          <div key={item.component} className="flex flex-col justify-between">
            <div className="flex items-baseline justify-between gap-2">
              <span className="text-xs font-medium text-[#c5cede]">{item.component}</span>
              <span className="font-mono-tech text-sm font-semibold text-[#4FD1FF]">
                {item.measured}
              </span>
            </div>
            <p className="mt-1.5 font-mono-tech text-[11px] leading-relaxed text-[#7f899d]">
              {item.note}
            </p>
          </div>
        ))}
      </div>
    </section>
  );
}
