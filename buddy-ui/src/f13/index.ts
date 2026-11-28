export {
  computeCommandsBounds,
  extractPrimaryPath,
  normalizeSvgPath,
  normalizeSvgToBotPath,
  type NormalizeSvgOptions,
  type NormalizedSvgResult,
  type PathBounds,
} from './svgNormalize.ts';

export {
  F13_BUDDIES_STORAGE_KEY,
  F13_PRESET_BUDDIES,
  cacheF13Buddy,
  isF13LiveConfigured,
  loadCachedF13Buddies,
  summonF13Buddy,
  summonPresetBuddy,
  type F13BuddySource,
  type F13ClientConfig,
  type F13CustomBuddy,
} from './f13Client.ts';
