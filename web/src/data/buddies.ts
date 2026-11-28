import type {
  BotAvatarFace,
  BotAvatarGlasses,
  BotAvatarHat,
  BotAvatarShading,
  BotAvatarType,
} from 'bot-avatars';

export interface BuddyPresetItem {
  id: string;
  name: string;
  subtitle: string;
  kind: 'outfit' | 'f13-svg';
  type: BotAvatarType;
  path?: string;
  shading: BotAvatarShading;
  face: BotAvatarFace;
  hat: BotAvatarHat;
  glasses: BotAvatarGlasses;
  headphones: boolean;
  bowTie: boolean;
  color: string;
  accessoryColor: string;
  quips: string[];
  vectorSpec?: string;
}

/**
 * Custom 100x100 F13 SVG silhouettes centered on (50, 50) with solid core geometry
 * so BotAvatar bakes 3D pillow normals + faux-fur fabric pile directly from vector paths.
 */
export const BERLIN_BEAR_SVG_PATH =
  'M 50 15 C 56 15 61 17 65 20 C 67 13 74 9 81 12 C 88 15 90 23 85 29 C 83 32 81 34 80 35 C 85 43 87 54 86 66 C 85 81 74 90 50 90 C 26 90 15 81 14 66 C 13 54 15 43 20 35 C 19 34 17 32 15 29 C 10 23 12 15 19 12 C 26 9 33 13 35 20 C 39 17 44 15 50 15 Z';

export const CHESS_KNIGHT_SVG_PATH =
  'M 46 8 C 64 10 80 22 83 42 C 85 55 81 67 77 75 L 86 80 C 88 82 88 90 83 90 L 17 90 C 12 90 12 82 15 80 L 23 75 C 18 65 18 50 24 39 L 15 36 C 11 34 11 26 17 23 L 33 16 L 38 9 C 40 7 43 7 46 8 Z';

export const HERO_BUDDIES: BuddyPresetItem[] = [
  {
    id: 'plovik-ghost',
    name: 'Plovik Ghost',
    subtitle: 'Ghost · Fluffy Fur · Eyes',
    kind: 'outfit',
    type: 'ghost',
    shading: 'fabric',
    face: 'eyes',
    hat: 'none',
    glasses: 'none',
    headphones: false,
    bowTie: false,
    color: '#F4F2FA',
    accessoryColor: '#1E1A33',
    quips: [
      'Fluffy Ghost docked in your MacBook notch — move your cursor and watch my eyes follow.',
      'AXUIElement tree captured in 34 ms. Swooping over to point at your target control.',
      'Wi-Fi off, Metal warm. Zero screenshots ever leave this Mac.',
    ],
  },
  {
    id: 'plush-king',
    name: 'Plush King',
    subtitle: 'Clover · Crown · Fabric',
    kind: 'outfit',
    type: 'clover',
    shading: 'fabric',
    face: 'mouth',
    hat: 'crown',
    glasses: 'shades',
    headphones: true,
    bowTie: false,
    color: '#4F7CFF',
    accessoryColor: '#1B1E2A',
    quips: [
      'AXUIElement tree captured in 34 ms. Ready next to your cursor.',
      'Wi-Fi off, Metal warm. Point me at any macOS window.',
      'Zero screenshots uploaded. Strict JSON action ready in 239 ms.',
    ],
  },
  {
    id: 'cyber-hacker',
    name: 'Cyber Hacker',
    subtitle: 'Droid · Shades · Fabric',
    kind: 'outfit',
    type: 'droid',
    shading: 'fabric',
    face: 'mouth',
    hat: 'none',
    glasses: 'shades',
    headphones: true,
    bowTie: false,
    color: '#38BDF8',
    accessoryColor: '#111622',
    quips: [
      '127.0.0.1 loopback locked. Outbound socket traffic: 0 bytes.',
      'Qwen3.5-0.8B Q4_K_M streaming at 116 tok/s on Apple Silicon.',
      'chDB MergeTree trace committed in 2.7 ms.',
    ],
  },
  {
    id: 'cozy-dev',
    name: 'Cozy Dev',
    subtitle: 'Cat · Beanie · Fabric',
    kind: 'outfit',
    type: 'cat',
    shading: 'fabric',
    face: 'mouth',
    hat: 'beanie',
    glasses: 'round',
    headphones: true,
    bowTie: false,
    color: '#FF9A62',
    accessoryColor: '#252632',
    quips: [
      'Highlighting Export PNG in Figma inspector — no cloud round-trip.',
      'Phonon 55 MB local voice warmed up: sub-20 ms first audio byte.',
      'Click me to hop, or toggle Whirl to test spin physics.',
    ],
  },
  {
    id: 'grandmaster',
    name: 'Grandmaster',
    subtitle: 'Star · Bow Tie · Fabric',
    kind: 'outfit',
    type: 'star',
    shading: 'fabric',
    face: 'mouth',
    hat: 'none',
    glasses: 'round',
    headphones: false,
    bowTie: true,
    color: '#F5C443',
    accessoryColor: '#1C1E28',
    quips: [
      'Stockfish 19 + Distil coach sees Knight fork on f7 in 218 ms.',
      'Distilled 0.8B crushes base JSON legality by +58 percentage points.',
      'Cartridge #1: offline tactical board overlay locked at 60 fps.',
    ],
  },
  {
    id: 'berlin-bear',
    name: 'Berlin Bear',
    subtitle: 'F13 Custom SVG Silhouette',
    kind: 'f13-svg',
    type: 'circle',
    path: BERLIN_BEAR_SVG_PATH,
    shading: 'fabric',
    face: 'mouth',
    hat: 'crown',
    glasses: 'none',
    headphones: false,
    bowTie: true,
    color: '#E07A48',
    accessoryColor: '#1A1D26',
    quips: [
      'Summoned live from a 100×100 F13 SVG vector path into 3D plush fur!',
      'Big Berlin Hack mascot — baked pillow normals + studio rim light in 38 ms.',
      'Drop any SVG silhouette into Plov to spawn a custom cursor buddy.',
    ],
    vectorSpec: 'viewBox="0 0 100 100" · 14 cubic segments → 64×64 matcap pillow + faux-fur pile',
  },
  {
    id: 'chess-knight',
    name: 'Chess Knight',
    subtitle: 'F13 Custom SVG Silhouette',
    kind: 'f13-svg',
    type: 'circle',
    path: CHESS_KNIGHT_SVG_PATH,
    shading: 'fabric',
    face: 'mouth',
    hat: 'none',
    glasses: 'round',
    headphones: false,
    bowTie: true,
    color: '#8B95FF',
    accessoryColor: '#181B24',
    quips: [
      'Staunton Knight SVG contour extruded into a living 3D plush piece!',
      'Eyes track your Mac pointer 1:1 while coaching tactical forks.',
      'Custom F13 vector geometry + fabric fur shading with zero WebGL overhead.',
    ],
    vectorSpec: 'viewBox="0 0 100 100" · Staunton contour → 3D cushion heightfield + rim sheen',
  },
];

export const CRIMSON_BEAM_CSS = `
[data-beam="{id}"]::before,
[data-beam="{id}"]::after,
[data-beam="{id}"] [data-beam-bloom] {
  filter: hue-rotate(-24deg) saturate(1.45) brightness(1.08) !important;
}
`;
