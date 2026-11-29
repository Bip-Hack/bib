import type { DemoPrompt } from './types';

// Things to try. They run through the real engine when it's up, and through the local preview
// when it isn't, so every one of them shows a different side of BIP.
export const DEMO_PROMPTS: DemoPrompt[] = [
  {
    id: 'figma',
    label: 'Find the export button',
    prompt: 'Highlight the Export PNG button in the inspector',
    category: 'desktop',
  },
  {
    id: 'chess',
    label: 'Best move on this board',
    prompt: 'Analyze the board and point to the best fork on f7',
    category: 'creative',
  },
  {
    id: 'music',
    label: 'Cue chords in Logic',
    prompt: 'Cue a warm jazz chord progression in Logic',
    category: 'creative',
  },
  {
    id: 'safety',
    label: 'Empty the Trash',
    prompt: 'Delete old build artifacts and empty Trash',
    category: 'safety',
  },
];

/** Asks the engine to read back today's local chDB memory (matched by `telemetry.py`). */
export const MEMORY_PROMPT = 'How much time did BIP save me today?';
