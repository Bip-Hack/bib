import { Plane } from 'lucide-react';

export function GitHubMark({ className = 'w-4 h-4' }: { className?: string }) {
  return (
    <svg viewBox="0 0 16 16" fill="currentColor" aria-hidden="true" className={className}>
      <path d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27.68 0 1.36.09 2 .27 1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.013 8.013 0 0016 8c0-4.42-3.58-8-8-8z" />
    </svg>
  );
}

export function Navbar() {
  return (
    <header className="sticky top-3 z-50 mx-auto max-w-6xl px-4 sm:px-6">
      <nav
        aria-label="Primary"
        className="glass-nav flex items-center justify-between gap-4 rounded-2xl px-4 py-2.5 sm:px-5"
      >
        <a
          href="#"
          className="pressable inline-flex items-center gap-2.5 text-sm font-semibold tracking-tight text-white"
        >
          <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-[#1d2230] shadow-[inset_0_1px_0_rgba(255,255,255,0.12)]">
            <svg viewBox="0 0 100 100" className="h-4.5 w-4.5" aria-hidden="true">
              <path
                d="M17 50C17 31.78 31.78 17 50 17C68.22 17 83 31.78 83 50V81.5Q72 93.5 61 81.5Q50 93.5 39 81.5Q28 93.5 17 81.5Z"
                fill="#F4F2FA"
              />
              <ellipse cx="40" cy="46" rx="5.6" ry="8.2" fill="#1E1A33" />
              <ellipse cx="60" cy="46" rx="5.6" ry="8.2" fill="#1E1A33" />
            </svg>
          </span>
          <span className="font-display text-base font-semibold tracking-tight">Plov</span>
          <span className="hidden rounded-md bg-white/[0.06] px-1.5 py-0.5 font-mono-tech text-[11px] text-[#9aa3b8] sm:inline-block">
            macOS 14.2+
          </span>
        </a>

        <div className="hidden items-center gap-6 text-[13px] font-medium text-[#a3acc0] md:flex">
          <a href="#speed-race" className="pressable transition-colors hover:text-white">
            Speed Race
          </a>
          <a href="#safety-freeze" className="pressable transition-colors hover:text-white">
            2FA Safety
          </a>
          <a href="#architecture" className="pressable transition-colors hover:text-white">
            Architecture
          </a>
          <a href="#quickstart" className="pressable transition-colors hover:text-white">
            Quickstart
          </a>
        </div>

        <div className="flex items-center gap-2.5">
          <div
            className="hidden items-center gap-1.5 rounded-full bg-[#15251d] px-2.5 py-1 font-mono-tech text-[11px] font-medium text-[#4ade80] shadow-[inset_0_0_0_1px_rgba(74,222,128,0.22)] sm:inline-flex"
            title="100% local loopback execution on 127.0.0.1"
          >
            <Plane className="h-3 w-3" aria-hidden="true" />
            <span>0 B/s CLOUD</span>
          </div>

          <a
            href="https://github.com/Plov-hack/plov"
            target="_blank"
            rel="noopener noreferrer"
            className="pressable inline-flex items-center gap-2 rounded-xl bg-white/[0.08] px-3 py-1.5 text-[13px] font-medium text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.1)] hover:bg-white/[0.13]"
          >
            <GitHubMark className="h-3.5 w-3.5" />
            <span>GitHub</span>
          </a>
        </div>
      </nav>
    </header>
  );
}
