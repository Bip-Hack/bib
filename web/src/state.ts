import { useSyncExternalStore } from 'react';

// Tiny shared stores. The Wi-Fi switch in the Offline section drives the
// menu-bar glyph; the freeze flag drives the crimson screen rim.

function store<T>(initial: T) {
  let v = initial;
  const subs = new Set<() => void>();
  return {
    get: () => v,
    set: (n: T) => {
      if (n === v) return;
      v = n;
      subs.forEach((f) => f());
    },
    sub: (f: () => void) => {
      subs.add(f);
      return () => {
        subs.delete(f);
      };
    },
  };
}

export const wifi = store(true);
export const freeze = store(false);

export function useStore<T>(s: ReturnType<typeof store<T>>): T {
  return useSyncExternalStore(s.sub, s.get, s.get);
}

freeze.sub(() => {
  if (freeze.get()) document.documentElement.dataset.freeze = 'true';
  else delete document.documentElement.dataset.freeze;
});
