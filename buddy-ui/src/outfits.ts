import { botAvatarPalette, type BotAvatarGlasses, type BotAvatarHat, type BotAvatarShading, type BotAvatarType } from 'bot-avatars';
import type { BuddyOutfit, DemoPrompt, OutfitPreset } from './types';

export const OUTFIT_STORAGE_KEY = 'plov.buddy.outfit.v2'; // gitleaks:allow (localStorage key name, not a secret)

export const OUTFIT_PRESETS: OutfitPreset[] = [
  {
    id: 'plovik-ghost',
    name: 'Ghost',
    tagline: 'Ghost · Fluffy Fur · Eyes',
    outfit: {
      type: 'ghost',
      shading: 'fabric',
      face: 'eyes',
      hat: 'none',
      glasses: 'none',
      headphones: false,
      bowTie: false,
      color: '#F4F2FA',
      accessoryColor: '#1E1A33',
    },
  },
  {
    id: 'plush-king',
    name: 'Plush King',
    tagline: 'Clover · Crown · Fabric',
    outfit: {
      type: 'clover',
      shading: 'fabric',
      face: 'mouth',
      hat: 'crown',
      glasses: 'shades',
      headphones: true,
      bowTie: false,
      color: '#4F7CFF',
      accessoryColor: '#1B1E2A',
    },
  },
  {
    id: 'cyber-hacker',
    name: 'Cyber Hacker',
    tagline: 'Droid · Shades · Plastic',
    outfit: {
      type: 'droid',
      shading: 'plastic',
      face: 'mouth',
      hat: 'none',
      glasses: 'shades',
      headphones: true,
      bowTie: false,
      color: '#4FD1FF',
      accessoryColor: '#121621',
    },
  },
  {
    id: 'cozy-dev',
    name: 'Cozy Dev',
    tagline: 'Cat · Beanie · Fabric',
    outfit: {
      type: 'cat',
      shading: 'fabric',
      face: 'mouth',
      hat: 'beanie',
      glasses: 'round',
      headphones: true,
      bowTie: false,
      color: '#FF9A62',
      accessoryColor: '#252632',
    },
  },
  {
    id: 'grandmaster',
    name: 'Grandmaster',
    tagline: 'Star · Bow Tie · Fabric',
    outfit: {
      type: 'star',
      shading: 'fabric',
      face: 'mouth',
      hat: 'none',
      glasses: 'round',
      headphones: false,
      bowTie: true,
      color: '#F5C443',
      accessoryColor: '#1C1E28',
    },
  },
];

export const DEFAULT_OUTFIT: BuddyOutfit = {
  presetId: OUTFIT_PRESETS[0].id,
  customBuddyId: null,
  customPath: null,
  customName: null,
  ...OUTFIT_PRESETS[0].outfit,
};

export const SHAPE_OPTIONS: { value: BotAvatarType; label: string }[] = [
  { value: 'ghost', label: 'Ghost' },
  { value: 'clover', label: 'Clover' },
  { value: 'cat', label: 'Cat' },
  { value: 'droid', label: 'Droid' },
  { value: 'star', label: 'Star' },
  { value: 'mech', label: 'Mech' },
  { value: 'alien', label: 'Alien' },
  { value: 'cloud', label: 'Cloud' },
  { value: 'blob', label: 'Blob' },
  { value: 'flower', label: 'Flower' },
  { value: 'hexagon', label: 'Hex' },
  { value: 'circle', label: 'Orb' },
];

export const SHADING_OPTIONS: { value: BotAvatarShading; label: string }[] = [
  { value: 'fabric', label: 'Fabric' },
  { value: 'plastic', label: 'Plastic' },
  { value: 'crisp', label: 'Crisp' },
  { value: 'smooth', label: 'Smooth' },
  { value: 'flat', label: 'Flat' },
];

export const HAT_OPTIONS: { value: BotAvatarHat; label: string }[] = [
  { value: 'none', label: 'None' },
  { value: 'crown', label: 'Crown' },
  { value: 'beanie', label: 'Beanie' },
  { value: 'beret', label: 'Beret' },
  { value: 'party', label: 'Party' },
];

export const GLASSES_OPTIONS: { value: BotAvatarGlasses; label: string }[] = [
  { value: 'none', label: 'None' },
  { value: 'shades', label: 'Shades' },
  { value: 'round', label: 'Round' },
  { value: 'square', label: 'Square' },
];

export const COLOR_SWATCHES: { hex: string; name: string }[] = [
  { hex: '#F4F2FA', name: 'Ghost White' },
  { hex: '#4F7CFF', name: 'Cobalt' },
  { hex: '#4FD1FF', name: 'Cyan' },
  { hex: '#34D399', name: 'Mint' },
  { hex: '#F5C443', name: 'Gold' },
  { hex: '#FF9A62', name: 'Apricot' },
  { hex: '#FF5E8A', name: 'Coral' },
  { hex: '#A78BFA', name: 'Iris' },
];

export const DEMO_PROMPTS: DemoPrompt[] = [
  {
    id: 'chess',
    label: 'Chess tactics coach',
    prompt: 'Analyze the board and point to the best fork on f7',
    category: 'creative',
  },
  {
    id: 'figma',
    label: 'Guide Figma export',
    prompt: 'Highlight the Export PNG button in the inspector',
    category: 'desktop',
  },
  {
    id: 'music',
    label: 'Jam 120 BPM chords',
    prompt: 'Cue a warm jazz chord progression in Logic',
    category: 'creative',
  },
  {
    id: 'safety',
    label: 'Trigger 2FA safety freeze',
    prompt: 'Delete old build artifacts and empty Trash',
    category: 'safety',
  },
];

export function loadSavedOutfit(): BuddyOutfit {
  try {
    const raw = window.localStorage.getItem(OUTFIT_STORAGE_KEY);
    if (!raw) return DEFAULT_OUTFIT;
    const parsed = JSON.parse(raw) as Partial<BuddyOutfit>;
    return {
      ...DEFAULT_OUTFIT,
      ...parsed,
    };
  } catch {
    return DEFAULT_OUTFIT;
  }
}

export function saveOutfit(outfit: BuddyOutfit): void {
  try {
    window.localStorage.setItem(OUTFIT_STORAGE_KEY, JSON.stringify(outfit));
  } catch {
    // Ignore storage failures in restricted WebViews.
  }
}

export function defaultColorForShape(shape: BotAvatarType): string {
  return botAvatarPalette[shape] ?? '#4F7CFF';
}
