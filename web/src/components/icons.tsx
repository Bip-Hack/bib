// Authored glyphs, one stroke family (1.6 at 20px). Key-cap symbols are drawn
// rather than typed so they render the same on every OS.

type P = { className?: string; size?: number; title?: string };

const svg = (size: number, className?: string, title?: string) => ({
  width: size,
  height: size,
  viewBox: '0 0 20 20',
  fill: 'none',
  stroke: 'currentColor',
  strokeWidth: 1.6,
  strokeLinecap: 'round' as const,
  strokeLinejoin: 'round' as const,
  className,
  'aria-hidden': title ? undefined : true,
  role: title ? 'img' : undefined,
});

export const OptionGlyph = ({ size = 20, className, title }: P) => (
  <svg {...svg(size, className, title)}>
    {title && <title>{title}</title>}
    <path d="M3 5.5h4.2l5.6 9H17M12.2 5.5H17" />
  </svg>
);

export const ReturnGlyph = ({ size = 20, className, title }: P) => (
  <svg {...svg(size, className, title)}>
    {title && <title>{title}</title>}
    <path d="M15.5 4.5v5.2a2 2 0 0 1-2 2H5" />
    <path d="M8 8.5 4.8 11.7 8 14.9" />
  </svg>
);

export const EscGlyph = ({ size = 20, className, title }: P) => (
  <svg {...svg(size, className, title)}>
    {title && <title>{title}</title>}
    <path d="M10.2 4.2a6 6 0 1 0 5.6 3.9" />
    <path d="M12.5 3.4h3.8v3.8M16.3 3.4l-5 5" />
  </svg>
);

export const CommandGlyph = ({ size = 20, className, title }: P) => (
  <svg {...svg(size, className, title)}>
    {title && <title>{title}</title>}
    <path d="M7.5 7.5h5v5h-5zM7.5 7.5V5.8A1.8 1.8 0 1 0 5.8 7.5h1.7M12.5 7.5V5.8a1.8 1.8 0 1 1 1.7 1.7h-1.7M12.5 12.5v1.7a1.8 1.8 0 1 0 1.7-1.7h-1.7M7.5 12.5v1.7a1.8 1.8 0 1 1-1.7-1.7h1.7" />
  </svg>
);

export const WifiGlyph = ({ size = 18, className, on = true }: P & { on?: boolean }) => (
  <svg {...svg(size, className)} viewBox="0 0 20 20">
    <path d="M2.6 7.6a10.6 10.6 0 0 1 14.8 0" opacity={on ? 1 : 0.32} />
    <path d="M5.2 10.3a6.9 6.9 0 0 1 9.6 0" opacity={on ? 1 : 0.32} />
    <path d="M7.8 13a3.1 3.1 0 0 1 4.4 0" opacity={on ? 1 : 0.32} />
    <circle cx="10" cy="15.6" r=".9" fill="currentColor" stroke="none" opacity={on ? 1 : 0.32} />
    {!on && <path d="M3.5 3.5 16.5 16.5" />}
  </svg>
);

export const GitHubMark = ({ size = 18, className }: P) => (
  <svg width={size} height={size} viewBox="0 0 16 16" className={className} aria-hidden="true" fill="currentColor">
    <path d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27.68 0 1.36.09 2 .27 1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.01 8.01 0 0 0 16 8c0-4.42-3.58-8-8-8Z" />
  </svg>
);

export const CopyGlyph = ({ size = 16, className }: P) => (
  <svg {...svg(size, className)}>
    <rect x="6.5" y="6.5" width="10" height="10" rx="2" />
    <path d="M13.5 6.5V5a1.5 1.5 0 0 0-1.5-1.5H5A1.5 1.5 0 0 0 3.5 5v7A1.5 1.5 0 0 0 5 13.5h1.5" />
  </svg>
);

export const CheckGlyph = ({ size = 16, className }: P) => (
  <svg {...svg(size, className)}>
    <path d="m4.5 10.5 3.5 3.5 7.5-8" />
  </svg>
);

export const ArrowGlyph = ({ size = 16, className }: P) => (
  <svg {...svg(size, className)}>
    <path d="M4 10h11.5M11 5.5l4.5 4.5-4.5 4.5" />
  </svg>
);

export const PlaneGlyph = ({ size = 18, className }: P) => (
  <svg {...svg(size, className)}>
    <path d="M17 3 8.6 11.4M17 3l-5.2 14-3.2-5.6L3 8.2 17 3Z" />
  </svg>
);

export const ChevronDown = ({ size = 14, className }: P) => (
  <svg {...svg(size, className)} strokeWidth={2}>
    <path d="m5.5 8 4.5 4.5L14.5 8" />
  </svg>
);
