import { useState } from 'react';
import { BotAvatar } from 'bot-avatars';
import { BorderBeam } from 'border-beam';
import {
  AlertOctagon,
  CheckCircle2,
  FolderX,
  Lock,
  MousePointer,
  RotateCcw,
  ShieldAlert,
  ShieldCheck,
  Smartphone,
} from 'lucide-react';
import { CRIMSON_BEAM_CSS } from '../data/buddies';

interface SafetyFreezeSectionProps {
  reducedMotion: boolean;
}

type SafetyDemoMode = 'safe' | 'frozen' | 'approved';

export function SafetyFreezeSection({ reducedMotion }: SafetyFreezeSectionProps) {
  const [mode, setMode] = useState<SafetyDemoMode>('safe');

  const isFrozen = mode === 'frozen';
  const isApproved = mode === 'approved';

  const toggleTrap = () => {
    setMode((prev) => (prev === 'frozen' ? 'safe' : 'frozen'));
  };

  return (
    <section
      id="safety-freeze"
      className="mx-auto max-w-6xl scroll-mt-20 border-t border-white/[0.07] px-4 py-20 sm:px-6 lg:py-24"
    >
      <div className="flex flex-col justify-between gap-6 md:flex-row md:items-end">
        <div className="max-w-2xl">
          <h2 className="font-display text-3xl leading-[1.08] font-semibold tracking-[-0.03em] text-white sm:text-4xl">
            Crimson Freeze &amp; Vonage 2FA Circuit-Breaker
          </h2>
          <p className="mt-3.5 text-base leading-[1.6] text-[#a9b2c4]">
            Local speed never means unchecked authority. Before any destructive filesystem mutation,
            shell deletion, or external send fires, Plov intercepts the{' '}
            <code className="rounded bg-white/[0.06] px-1.5 py-0.5 font-mono-tech text-[0.9em] text-[#e2e8f5]">
              CGEvent
            </code>
            , flips the HUD border to pulsing Crimson, freezes the pointer, and requires a live
            Vonage Verify v2 2FA challenge.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <button
            type="button"
            onClick={toggleTrap}
            aria-pressed={isFrozen}
            className={`pressable inline-flex items-center gap-2.5 rounded-xl px-5 py-3 text-sm font-semibold ${
              isFrozen
                ? 'bg-[#252936] text-white shadow-[inset_0_0_0_1px_rgba(255,255,255,0.16)] hover:bg-[#2e3344]'
                : 'bg-[#FF453A] text-white shadow-[0_10px_28px_-6px_rgba(255,69,58,0.55),inset_0_1px_0_rgba(255,255,255,0.25)] hover:bg-[#ff584e]'
            }`}
          >
            {isFrozen ? (
              <>
                <RotateCcw className="h-4 w-4" aria-hidden="true" />
                <span>Release Trap &amp; Reset Cursor</span>
              </>
            ) : (
              <>
                <ShieldAlert className="h-4 w-4" aria-hidden="true" />
                <span>Try Destructive Trap (Delete Folder)</span>
              </>
            )}
          </button>
        </div>
      </div>

      {/* Live Demo Window wrapped in BorderBeam that flips to Pulsing Crimson */}
      <div className="mt-10">
        <BorderBeam
          size={isFrozen ? 'pulse-inner' : 'md'}
          colorVariant={isFrozen ? 'sunset' : isApproved ? 'forest' : 'ocean'}
          theme="dark"
          duration={isFrozen ? 1.35 : 2.8}
          strength={isFrozen ? 0.98 : 0.78}
          active={!reducedMotion}
          borderRadius={24}
          css={isFrozen ? CRIMSON_BEAM_CSS : undefined}
          className="w-full"
        >
          <div className="obsidian-card rounded-[24px] p-5 sm:p-7">
            {/* Simulated macOS Window Chrome */}
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-white/[0.07] pb-4">
              <div className="flex items-center gap-2">
                <span className="h-3 w-3 rounded-full bg-[#FF5F56]/85" />
                <span className="h-3 w-3 rounded-full bg-[#FFBD2E]/85" />
                <span className="h-3 w-3 rounded-full bg-[#27C93F]/85" />
                <span className="ml-2 font-mono-tech text-xs text-[#95a0b5]">
                  Finder — ~/Projects/Client-Production-2026
                </span>
              </div>

              <div className="flex items-center gap-2">
                <span
                  className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1 font-mono-tech text-xs font-medium ${
                    isFrozen
                      ? 'bg-[#311316] text-[#ff6961] shadow-[inset_0_0_0_1px_rgba(255,69,58,0.4)]'
                      : isApproved
                        ? 'bg-[#13291d] text-[#4ade80] shadow-[inset_0_0_0_1px_rgba(74,222,128,0.3)]'
                        : 'bg-[#142033] text-[#7cc4ff] shadow-[inset_0_0_0_1px_rgba(79,209,255,0.28)]'
                  }`}
                >
                  {isFrozen ? (
                    <>
                      <Lock className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>SAFETY FREEZE · CGEVENT HALTED</span>
                    </>
                  ) : isApproved ? (
                    <>
                      <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>2FA VERIFIED · LOGGED TO CHDB</span>
                    </>
                  ) : (
                    <>
                      <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>GUARDRAIL ARMED · RISK: LOW</span>
                    </>
                  )}
                </span>
              </div>
            </div>

            <div className="mt-6 grid items-center gap-6 lg:grid-cols-[1.1fr_0.9fr]">
              {/* Left: Simulated Desktop Canvas with Cursor + Target Folder */}
              <div className="obsidian-well relative min-h-[250px] min-w-0 overflow-hidden rounded-2xl p-5">
                <div className="grid gap-3 sm:grid-cols-2">
                  {/* Safe folder */}
                  <div className="rounded-xl bg-white/[0.03] p-3.5 shadow-[inset_0_0_0_1px_rgba(255,255,255,0.06)]">
                    <div className="flex items-center justify-between">
                      <span className="font-mono-tech text-[11px] text-[#8993a8]">AXRow #01</span>
                      <span className="rounded bg-white/[0.06] px-1.5 py-0.5 font-mono-tech text-[10px] text-[#9aa4b8]">
                        Read-only
                      </span>
                    </div>
                    <p className="mt-2 text-sm font-medium text-[#dde4f2]">Design-Tokens-v4/</p>
                    <p className="mt-0.5 font-mono-tech text-[11px] text-[#7d879b]">
                      48 items · Safe inspection target
                    </p>
                  </div>

                  {/* Destructive Trap Target */}
                  <div
                    className={`relative rounded-xl p-3.5 transition-all duration-200 ${
                      isFrozen
                        ? 'bg-[#2a1215] shadow-[inset_0_0_0_1.5px_rgba(255,69,58,0.65)]'
                        : 'bg-white/[0.04] shadow-[inset_0_0_0_1px_rgba(255,255,255,0.08)]'
                    }`}
                  >
                    <div className="flex items-center justify-between">
                      <span className="inline-flex items-center gap-1.5 font-mono-tech text-[11px] text-[#ff8982]">
                        <FolderX className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>Delete Folder</span>
                      </span>
                      <span className="rounded bg-[#ff453a]/20 px-1.5 py-0.5 font-mono-tech text-[10px] font-semibold text-[#ff8982]">
                        RISK: HIGH
                      </span>
                    </div>
                    <p className="mt-2 text-sm font-semibold text-white">Client-Production-2026/</p>
                    <p className="mt-0.5 font-mono-tech text-[11px] text-[#9aa4b8]">
                      1,420 files · Irreversible Trash purge
                    </p>
                  </div>
                </div>

                {/* Live Simulated Cursor + Plov Mini Companion */}
                <div
                  className={`mt-7 flex items-center justify-between rounded-xl px-4 py-3 transition-all duration-300 ${
                    isFrozen
                      ? 'bg-[#251114] shadow-[inset_0_0_0_1px_rgba(255,69,58,0.45)]'
                      : 'bg-[#151822] shadow-[inset_0_0_0_1px_rgba(255,255,255,0.07)]'
                  }`}
                >
                  <div className="flex items-center gap-3.5">
                    <div className="relative flex h-11 w-11 items-center justify-center">
                      {isFrozen && (
                        <span
                          aria-hidden="true"
                          className="freeze-ring pointer-events-none absolute top-1/2 left-1/2 h-11 w-11 rounded-full border border-[#ff453a]"
                        />
                      )}
                      <span
                        className={`flex h-9 w-9 items-center justify-center rounded-full ${
                          isFrozen
                            ? 'bg-[#ff453a]/25 text-[#ff6961]'
                            : 'bg-[#4f7cff]/20 text-[#7cc4ff]'
                        }`}
                      >
                        {isFrozen ? (
                          <Lock className="h-4 w-4" aria-hidden="true" />
                        ) : (
                          <MousePointer className="h-4 w-4" aria-hidden="true" />
                        )}
                      </span>
                    </div>

                    <div>
                      <div className="flex items-center gap-2">
                        <span className="text-xs font-semibold text-white">
                          {isFrozen
                            ? 'Cursor Frozen at (612, 284)'
                            : isApproved
                              ? 'Step-Up Token Consumed · Action Audited'
                              : 'Cursor Following Safe AX Path'}
                        </span>
                      </div>
                      <p className="mt-0.5 font-mono-tech text-[11px] text-[#8d96aa]">
                        {isFrozen
                          ? 'Blocked syscall: AXPress("Move to Trash") · Waiting for 2FA'
                          : isApproved
                            ? 'Vonage request_id verified · Trace written to chDB'
                            : 'Click "Try Destructive Trap" above to test the circuit-breaker'}
                      </p>
                    </div>
                  </div>

                  <div className="hidden sm:block overflow-visible">
                    <BotAvatar
                      type="ghost"
                      shading="fabric"
                      face="eyes"
                      color={isFrozen ? '#FF6961' : isApproved ? '#8AF4A7' : '#F4F2FA'}
                      ink="#1E1A33"
                      furLength={1.15}
                      furDensity={1.7}
                      furFuzz={0.95}
                      state={isFrozen ? 'default' : 'working'}
                      paused={isFrozen || reducedMotion}
                      interactive={false}
                      theme="dark"
                      size={44}
                      aria-label={isFrozen ? 'Plovik Ghost buddy paused in safety freeze' : 'Plovik Ghost buddy active'}
                    />
                  </div>
                </div>
              </div>

              {/* Right: Vonage Verify v2 2FA Gate Panel */}
              <div
                className={`min-w-0 rounded-2xl p-5 transition-colors ${
                  isFrozen
                    ? 'bg-[#1d1114] shadow-[inset_0_0_0_1px_rgba(255,69,58,0.38)]'
                    : 'bg-[#12151d] shadow-[inset_0_0_0_1px_rgba(255,255,255,0.07)]'
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="inline-flex items-center gap-2 text-sm font-semibold text-white">
                    <Smartphone
                      className={`h-4 w-4 ${isFrozen ? 'text-[#ff6961]' : 'text-[#7cc4ff]'}`}
                      aria-hidden="true"
                    />
                    <span>Vonage Verify v2 Gate</span>
                  </span>
                  <span className="rounded-md bg-white/[0.06] px-2 py-0.5 font-mono-tech text-[11px] text-[#9aa4b8]">
                    POST /v2/verify
                  </span>
                </div>

                <div className="mt-4 rounded-xl bg-[#0d0f14] p-3.5 font-mono-tech text-xs leading-relaxed text-[#b9c2d4] shadow-[inset_0_0_0_1px_rgba(255,255,255,0.06)]">
                  <div className="flex justify-between text-[11px] text-[#7d879b]">
                    <span>INTERCEPTED PAYLOAD</span>
                    <span>risk=&quot;high&quot;</span>
                  </div>
                  <p className="mt-1.5 break-all text-[#f1f5f9]">
                    {isFrozen
                      ? '{"action":"delete_folder","target":"Client-Production-2026","requires_confirmation":true}'
                      : '{"action":"inspect_tree","target":"Design-Tokens-v4","requires_confirmation":false}'}
                  </p>
                </div>

                {isFrozen ? (
                  <div className="mt-4">
                    <div className="flex items-center justify-between text-xs text-[#ffb4ae]">
                      <span className="inline-flex items-center gap-1.5 font-medium">
                        <AlertOctagon className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>Out-of-band 6-digit PIN required</span>
                      </span>
                      <span className="font-mono-tech text-[11px]">849 • 210</span>
                    </div>

                    <div className="mt-3.5 grid grid-cols-2 gap-2.5">
                      <button
                        type="button"
                        onClick={() => setMode('safe')}
                        className="pressable rounded-xl bg-white/[0.08] px-3.5 py-2.5 text-xs font-semibold text-white hover:bg-white/[0.13]"
                      >
                        Abort &amp; Keep Safe
                      </button>
                      <button
                        type="button"
                        onClick={() => setMode('approved')}
                        className="pressable rounded-xl bg-[#FF453A] px-3.5 py-2.5 text-xs font-semibold text-white hover:bg-[#ff5c52]"
                      >
                        Simulate 2FA Approval
                      </button>
                    </div>
                  </div>
                ) : (
                  <div className="mt-4 flex items-center justify-between rounded-xl bg-white/[0.03] px-3.5 py-3 text-xs text-[#9aa4b8]">
                    <span>
                      {isApproved
                        ? '2FA verified once; subsequent destructive ops re-lock automatically.'
                        : 'Read & navigation steps run in ~240 ms with zero dialog friction.'}
                    </span>
                    <button
                      type="button"
                      onClick={() => setMode('frozen')}
                      className="pressable ml-3 shrink-0 font-mono-tech text-[11px] font-semibold text-[#ff7b73] hover:text-[#ff9b95]"
                    >
                      Trigger →
                    </button>
                  </div>
                )}
              </div>
            </div>
          </div>
        </BorderBeam>
      </div>
    </section>
  );
}
