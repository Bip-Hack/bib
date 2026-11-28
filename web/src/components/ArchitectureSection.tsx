import {
  Cpu,
  Database,
  KeyRound,
  Shapes,
  ShieldCheck,
  Volume2,
} from 'lucide-react';
import type { ReactNode } from 'react';

interface PartnerSpec {
  name: string;
  role: string;
  metric: string;
  detail: string;
  accent: string;
  icon: ReactNode;
}

const PARTNERS: PartnerSpec[] = [
  {
    name: 'Distil Labs',
    role: 'Offline Fine-Tuned SLM',
    metric: '150–240 ms · +58 pp JSON',
    detail:
      'Fine-tunes Qwen3.5-0.8B & Qwen3-1.7B on text-only AXUIElement trees (visual_task: false) into strict GGUF action routers running locally on Apple Silicon Metal.',
    accent: '#4F7CFF',
    icon: <Cpu className="h-4 w-4 text-[#7ba4ff]" aria-hidden="true" />,
  },
  {
    name: 'F13',
    role: 'Vector Buddies & HUD Graphics',
    metric: '100×100 SVG → 3D Plush',
    detail:
      'Extrudes custom SVG vector silhouettes (Berlin Bear, Chess Knight) into 3D pillow normals and faux-fur pile alongside click-through BorderBeam window overlays.',
    accent: '#8B95FF',
    icon: <Shapes className="h-4 w-4 text-[#a8b0ff]" aria-hidden="true" />,
  },
  {
    name: 'ClickHouse (chDB)',
    role: 'Embedded SQL Observability',
    metric: '2.7 ms MergeTree SQL',
    detail:
      'Runs in-process inside the persistent Python 3.12 daemon to record every AX snapshot, model latency, Distil A/B score, and 2FA audit event with zero server setup.',
    accent: '#F5C443',
    icon: <Database className="h-4 w-4 text-[#f5c443]" aria-hidden="true" />,
  },
  {
    name: 'Gradium',
    role: 'Phonon Offline + Realtime Voice',
    metric: '55 MB Q4 · <50 ms TTS',
    detail:
      'Hybrid voice stack: switches seamlessly between Gradium Realtime WebSocket voice when online and local 55 MB Phonon 31M TTS (sub-20 ms TTFB) in airplane mode.',
    accent: '#4FD1FF',
    icon: <Volume2 className="h-4 w-4 text-[#4fd1ff]" aria-hidden="true" />,
  },
  {
    name: 'Vonage',
    role: 'Verify v2 2FA Action Lock',
    metric: 'Hardware Out-of-Band Gate',
    detail:
      'Hard circuit-breaker inside engine/ safety guard: halts CGEvent execution on high-risk actions until a verified 6-digit Vonage Verify v2 code clears the lock.',
    accent: '#FF453A',
    icon: <KeyRound className="h-4 w-4 text-[#ff6961]" aria-hidden="true" />,
  },
  {
    name: 'Aikido Security',
    role: 'Zero-Vuln SAST / SCA / Secrets',
    metric: '0 Critical / High CVEs',
    detail:
      'Continuous static analysis, dependency auditing, and strict secret hygiene across Swift, Python, and TypeScript packages with loopback-only 127.0.0.1 bindings.',
    accent: '#30D158',
    icon: <ShieldCheck className="h-4 w-4 text-[#4ade80]" aria-hidden="true" />,
  },
];

export function ArchitectureSection() {
  return (
    <section
      id="architecture"
      className="mx-auto max-w-6xl scroll-mt-20 border-t border-white/[0.07] px-4 py-20 sm:px-6 lg:py-24"
    >
      <div className="max-w-2xl">
        <h2 className="font-display text-3xl leading-[1.08] font-semibold tracking-[-0.03em] text-white sm:text-4xl">
          One Loopback System. Six Partner Engines.
        </h2>
        <p className="mt-3.5 text-base leading-[1.6] text-[#a9b2c4]">
          Every component binds strictly to{' '}
          <code className="rounded bg-white/[0.06] px-1.5 py-0.5 font-mono-tech text-[0.9em] text-[#e2e8f5]">
            127.0.0.1
          </code>
          . Native SwiftUI handles screen sensing and non-activating cursor overlays while the local
          Python 3.12 daemon coordinates Metal inference, embedded SQL telemetry, voice, and safety.
        </p>
      </div>

      {/* Cohesive 3-Tier Local Loopback Architecture Diagram */}
      <div className="obsidian-well mt-9 rounded-2xl p-5 sm:p-6">
        <div className="grid items-stretch gap-4 lg:grid-cols-[1fr_auto_1.25fr_auto_1fr]">
          {/* Node 1: macOS Shell */}
          <div className="rounded-xl bg-[#161922] p-4 shadow-[inset_0_1px_0_rgba(255,255,255,0.06),inset_0_0_0_1px_rgba(255,255,255,0.07)]">
            <div className="flex items-center justify-between">
              <span className="font-mono-tech text-xs font-semibold text-white">app/ + buddy-ui/</span>
              <span className="rounded bg-[#4F7CFF]/15 px-2 py-0.5 font-mono-tech text-[10px] text-[#8cb4ff]">
                SwiftPM · :5173
              </span>
            </div>
            <p className="mt-2 text-xs leading-relaxed text-[#9ea8bc]">
              Borderless <code className="font-mono-tech text-[#dce4f5]">NSPanel</code> cursor buddy,
              click-through <code className="font-mono-tech text-[#dce4f5]">BorderBeam</code>{' '}
              window frame, batched <code className="font-mono-tech text-[#dce4f5]">AXUIElement</code>{' '}
              BFS (33 ms), and <code className="font-mono-tech text-[#dce4f5]">CGEvent</code> dispatch.
            </p>
          </div>

          {/* Connector 1 */}
          <div className="flex items-center justify-center font-mono-tech text-[11px] text-[#6f7a90]">
            <span className="hidden lg:inline">WS :8765 ↔</span>
            <span className="lg:hidden">↕ WebSocket 127.0.0.1:8765</span>
          </div>

          {/* Node 2: Local Engine */}
          <div className="rounded-xl bg-[#161922] p-4 shadow-[inset_0_1px_0_rgba(255,255,255,0.06),inset_0_0_0_1px_rgba(79,209,255,0.22)]">
            <div className="flex items-center justify-between">
              <span className="font-mono-tech text-xs font-semibold text-white">
                engine/ + llama-server
              </span>
              <span className="rounded bg-[#4FD1FF]/15 px-2 py-0.5 font-mono-tech text-[10px] text-[#7ce2ff]">
                Metal · :8080
              </span>
            </div>
            <p className="mt-2 text-xs leading-relaxed text-[#9ea8bc]">
              Persistent Python 3.12 orchestrator: grammar-constrained Metal GGUF inference,{' '}
              <code className="font-mono-tech text-[#dce4f5]">chDB</code> 2.7 ms trace store,
              Gradium Phonon + Realtime TTS, and Vonage Verify v2 safety gate.
            </p>
          </div>

          {/* Connector 2 */}
          <div className="flex items-center justify-center font-mono-tech text-[11px] text-[#6f7a90]">
            <span className="hidden lg:inline">↔ JSONL / GGUF</span>
            <span className="lg:hidden">↕ Trace Export &amp; LoRA GGUF</span>
          </div>

          {/* Node 3: Distil Pipeline */}
          <div className="rounded-xl bg-[#161922] p-4 shadow-[inset_0_1px_0_rgba(255,255,255,0.06),inset_0_0_0_1px_rgba(255,255,255,0.07)]">
            <div className="flex items-center justify-between">
              <span className="font-mono-tech text-xs font-semibold text-white">distil/</span>
              <span className="rounded bg-[#30D158]/15 px-2 py-0.5 font-mono-tech text-[10px] text-[#6ee794]">
                PEFT → Q4_K_M
              </span>
            </div>
            <p className="mt-2 text-xs leading-relaxed text-[#9ea8bc]">
              Seed + synthetic JSONL pipeline, parallel{' '}
              <code className="font-mono-tech text-[#dce4f5]">Qwen3.5-0.8B</code> &amp;{' '}
              <code className="font-mono-tech text-[#dce4f5]">Qwen3-1.7B</code> student training,
              LoRA-to-GGUF conversion, and programmatic verifiers.
            </p>
          </div>
        </div>
      </div>

      {/* 6-Partner Integration Ledger Grid */}
      <div className="mt-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {PARTNERS.map((partner) => (
          <article
            key={partner.name}
            className="obsidian-card flex flex-col justify-between rounded-2xl p-5"
          >
            <div>
              <div className="flex items-center justify-between gap-3">
                <div className="flex items-center gap-2.5">
                  <span
                    className="flex h-8 w-8 items-center justify-center rounded-lg bg-white/[0.05] shadow-[inset_0_0_0_1px_rgba(255,255,255,0.09)]"
                  >
                    {partner.icon}
                  </span>
                  <div>
                    <h3 className="text-sm font-semibold text-white">{partner.name}</h3>
                    <p className="text-xs text-[#8a94a8]">{partner.role}</p>
                  </div>
                </div>
              </div>

              <p className="mt-3.5 text-[13px] leading-[1.58] text-[#aeb7c9]">{partner.detail}</p>
            </div>

            <div className="mt-4 flex items-center justify-between border-t border-white/[0.06] pt-3">
              <span className="font-mono-tech text-[11px] font-medium text-[#d7e0f2]">
                {partner.metric}
              </span>
              <span
                className="h-2 w-2 rounded-full"
                style={{ backgroundColor: partner.accent }}
                aria-hidden="true"
              />
            </div>
          </article>
        ))}
      </div>
    </section>
  );
}
