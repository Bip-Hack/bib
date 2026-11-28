import { useState } from 'react';
import { BorderBeam } from 'border-beam';
import { Check, Copy, ExternalLink, Terminal } from 'lucide-react';
import { GitHubMark } from './Navbar';

interface QuickstartFooterProps {
  reducedMotion: boolean;
}

interface CommandStep {
  step: string;
  comment: string;
  command: string;
}

const COMMAND_STEPS: CommandStep[] = [
  {
    step: '1',
    comment: 'Clone repository',
    command: 'git clone https://github.com/Plov-hack/plov.git && cd plov',
  },
  {
    step: '2',
    comment: 'Start offline Metal llama-server (:8080), engine (:8765), and buddy HUD (:5173)',
    command: './start-sample.sh',
  },
  {
    step: '3',
    comment: 'Launch native macOS floating companion & click-through BorderBeam overlay',
    command: 'swift run --package-path app PlovApp',
  },
];

const ALL_COMMANDS = COMMAND_STEPS.map((s) => s.command).join('\n');

export function QuickstartFooter({ reducedMotion }: QuickstartFooterProps) {
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  const handleCopy = async (key: string, text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedKey(key);
      window.setTimeout(() => {
        setCopiedKey((current) => (current === key ? null : current));
      }, 1800);
    } catch {
      // Ignore clipboard permission errors in restricted contexts
    }
  };

  return (
    <footer
      id="quickstart"
      className="mx-auto max-w-6xl scroll-mt-20 border-t border-white/[0.07] px-4 pt-20 pb-16 sm:px-6 lg:pt-24"
    >
      <div className="grid items-start gap-10 lg:grid-cols-[0.9fr_1.1fr]">
        <div>
          <h2 className="font-display text-3xl leading-[1.08] font-semibold tracking-[-0.03em] text-white sm:text-4xl">
            Run Plov Locally in Three Commands
          </h2>
          <p className="mt-3.5 text-base leading-[1.6] text-[#a9b2c4]">
            Built for Apple Silicon Macs (macOS 14.2+, Xcode 15+, Homebrew{' '}
            <code className="rounded bg-white/[0.06] px-1.5 py-0.5 font-mono-tech text-[0.9em] text-[#e2e8f5]">
              llama.cpp
            </code>
            , and Python 3.12 via{' '}
            <code className="rounded bg-white/[0.06] px-1.5 py-0.5 font-mono-tech text-[0.9em] text-[#e2e8f5]">
              uv
            </code>
            ). Turn Wi-Fi off once warmed and run the entire loop on{' '}
            <code className="rounded bg-white/[0.06] px-1.5 py-0.5 font-mono-tech text-[0.9em] text-[#e2e8f5]">
              127.0.0.1
            </code>
            .
          </p>

          <div className="mt-7 flex flex-wrap items-center gap-3">
            <a
              href="https://github.com/Plov-hack/plov"
              target="_blank"
              rel="noopener noreferrer"
              className="pressable inline-flex items-center gap-2.5 rounded-xl bg-white px-5 py-3 text-sm font-semibold text-[#0c0d10] hover:bg-[#e8eef9]"
            >
              <GitHubMark className="h-4 w-4" />
              <span>Open GitHub Repository</span>
              <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
            </a>

            <button
              type="button"
              onClick={() => void handleCopy('all', ALL_COMMANDS)}
              className="pressable inline-flex items-center gap-2 rounded-xl bg-white/[0.07] px-4 py-3 font-mono-tech text-xs font-medium text-white shadow-[inset_0_0_0_1px_rgba(255,255,255,0.1)] hover:bg-white/[0.12]"
            >
              {copiedKey === 'all' ? (
                <>
                  <Check className="h-3.5 w-3.5 text-[#4ade80]" aria-hidden="true" />
                  <span>Copied all 3 commands</span>
                </>
              ) : (
                <>
                  <Copy className="h-3.5 w-3.5 text-[#9aa4b8]" aria-hidden="true" />
                  <span>Copy all</span>
                </>
              )}
            </button>
          </div>
        </div>

        {/* 3-Command Copy-Paste Terminal Card */}
        <BorderBeam
          size="line"
          colorVariant="ocean"
          theme="dark"
          strength={0.85}
          active={!reducedMotion}
          borderRadius={20}
          className="w-full"
        >
          <div className="obsidian-card rounded-[20px] p-5 sm:p-6">
            <div className="flex items-center justify-between border-b border-white/[0.07] pb-3.5">
              <div className="flex items-center gap-2 font-mono-tech text-xs text-[#95a0b5]">
                <Terminal className="h-3.5 w-3.5 text-[#4FD1FF]" aria-hidden="true" />
                <span>zsh — local Apple Silicon stack</span>
              </div>
              <span className="font-mono-tech text-[11px] text-[#7a8499]">MIT License</span>
            </div>

            <div className="mt-4 space-y-3">
              {COMMAND_STEPS.map((item) => {
                const isCopied = copiedKey === item.step;
                return (
                  <div
                    key={item.step}
                    className="rounded-xl bg-[#0e1016] p-3.5 shadow-[inset_0_0_0_1px_rgba(255,255,255,0.06)]"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono-tech text-[11px] text-[#7c869c]">
                        # {item.step}. {item.comment}
                      </span>
                      <button
                        type="button"
                        onClick={() => void handleCopy(item.step, item.command)}
                        aria-label={`Copy command ${item.step}: ${item.command}`}
                        className="pressable inline-flex items-center gap-1 rounded-md bg-white/[0.06] px-2 py-1 font-mono-tech text-[11px] text-[#c3ccde] hover:bg-white/[0.12] hover:text-white"
                      >
                        {isCopied ? (
                          <>
                            <Check className="h-3 w-3 text-[#4ade80]" aria-hidden="true" />
                            <span>Copied</span>
                          </>
                        ) : (
                          <>
                            <Copy className="h-3 w-3" aria-hidden="true" />
                            <span>Copy</span>
                          </>
                        )}
                      </button>
                    </div>
                    <pre className="mt-2 overflow-x-auto font-mono-tech text-[13px] text-[#eef2ff]">
                      <code>$ {item.command}</code>
                    </pre>
                  </div>
                );
              })}
            </div>
          </div>
        </BorderBeam>
      </div>

      {/* Minimal clean colophon — zero personal contact details */}
      <div className="mt-16 flex flex-col items-start justify-between gap-4 border-t border-white/[0.06] pt-6 text-xs text-[#7f899e] sm:flex-row sm:items-center">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
          <span className="font-medium text-[#b9c2d4]">Plov</span>
          <span>Offline macOS Desktop AI Companion · Big Berlin Hack 2026</span>
        </div>

        <div className="flex flex-wrap items-center gap-5">
          <a
            href="https://libraries.dev"
            target="_blank"
            rel="noopener noreferrer"
            className="transition-colors hover:text-white"
          >
            Built with Libraries.dev (bot-avatars &amp; border-beam)
          </a>
          <a
            href="https://github.com/Plov-hack/plov"
            target="_blank"
            rel="noopener noreferrer"
            className="font-mono-tech transition-colors hover:text-white"
          >
            github.com/Plov-hack/plov
          </a>
        </div>
      </div>
    </footer>
  );
}
