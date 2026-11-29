import type { ReactNode } from 'react';

// The small control vocabulary, shared by every row: one switch, one segmented control.
// The selected thumb slides between options (one element moving), it never blinks across.

interface SwitchProps {
  checked: boolean;
  onChange: (next: boolean) => void;
  label: string;
  disabled?: boolean;
}

export function Switch({ checked, onChange, label, disabled }: SwitchProps) {
  return (
    <button
      type="button"
      role="switch"
      className="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={() => onChange(!checked)}
    >
      <span className="switch__knob" aria-hidden="true" />
    </button>
  );
}

interface SegmentedProps<T extends string> {
  value: T;
  options: { value: T; label: ReactNode; title?: string }[];
  onChange: (next: T) => void;
  label: string;
  tone?: 'eye' | 'danger';
}

export function Segmented<T extends string>({ value, options, onChange, label, tone }: SegmentedProps<T>) {
  const index = Math.max(
    0,
    options.findIndex((o) => o.value === value),
  );
  return (
    <div
      className="seg"
      role="radiogroup"
      aria-label={label}
      data-tone={tone}
      style={{ ['--seg-i' as string]: index, ['--seg-n' as string]: options.length }}
    >
      <span className="seg__thumb" aria-hidden="true" />
      {options.map((option) => (
        <button
          key={option.value}
          type="button"
          role="radio"
          aria-checked={option.value === value}
          className="seg__opt"
          title={option.title}
          onClick={() => onChange(option.value)}
        >
          {option.label}
        </button>
      ))}
    </div>
  );
}
