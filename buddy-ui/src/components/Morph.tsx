import { useLayoutEffect, useRef, useState, type CSSProperties, type ReactNode } from 'react';

// A container that springs to the size of its content instead of jumping.
// The surface stays the same element while what's inside changes: a line becomes a card,
// a card grows a keypad. That's the "morph, never swap" rule in one component.

interface MorphProps {
  children: ReactNode;
  className?: string;
  style?: CSSProperties;
  /** Also animate width (for shrink-wrapped bubbles). */
  width?: boolean;
  as?: 'div' | 'section';
  [key: `data-${string}`]: string | boolean | undefined;
  role?: string;
  'aria-label'?: string;
  'aria-live'?: 'polite' | 'assertive' | 'off';
}

export function Morph({ children, className, style, width = false, as = 'div', ...rest }: MorphProps) {
  const innerRef = useRef<HTMLDivElement | null>(null);
  const [size, setSize] = useState<{ w: number; h: number } | null>(null);

  useLayoutEffect(() => {
    const inner = innerRef.current;
    if (!inner) return undefined;
    const measure = () => {
      const rect = inner.getBoundingClientRect();
      setSize((prev) =>
        prev && Math.abs(prev.h - rect.height) < 0.5 && Math.abs(prev.w - rect.width) < 0.5
          ? prev
          : { w: rect.width, h: rect.height },
      );
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(inner);
    return () => ro.disconnect();
  }, []);

  const Tag = as;
  return (
    <Tag
      className={`morph ${className ?? ''}`}
      style={{
        ...style,
        height: size ? size.h : undefined,
        width: width && size ? size.w : undefined,
      }}
      {...rest}
    >
      <div ref={innerRef} className={`morph__inner ${width ? 'morph__inner--fit' : ''}`}>
        {children}
      </div>
    </Tag>
  );
}
