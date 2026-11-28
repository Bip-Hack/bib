import { useEffect, useRef, useState, type FormEvent } from 'react';
import {
  Check,
  Headphones,
  Palette,
  Plane,
  RotateCcw,
  Smile,
  Sparkles,
  Wand2,
  X,
} from 'lucide-react';
import {
  F13_PRESET_BUDDIES,
  isF13LiveConfigured,
  loadCachedF13Buddies,
  summonF13Buddy,
  summonPresetBuddy,
  type F13CustomBuddy,
} from '../f13';
import {
  COLOR_SWATCHES,
  GLASSES_OPTIONS,
  HAT_OPTIONS,
  OUTFIT_PRESETS,
  SHADING_OPTIONS,
  SHAPE_OPTIONS,
  defaultColorForShape,
} from '../outfits';
import type { BuddyOutfit } from '../types';

export type PopoverTab = 'wardrobe' | 'f13';

interface OutfitPopoverProps {
  open: boolean;
  outfit: BuddyOutfit;
  compact?: boolean;
  initialTab?: PopoverTab;
  activeTab?: PopoverTab;
  onTabChange?: (tab: PopoverTab) => void;
  onChange: (next: BuddyOutfit) => void;
  onClose: () => void;
}

export function OutfitPopover({
  open,
  outfit,
  compact = false,
  initialTab = 'wardrobe',
  activeTab,
  onTabChange,
  onChange,
  onClose,
}: OutfitPopoverProps) {
  const panelRef = useRef<HTMLDivElement | null>(null);
  const resolvedTab = activeTab ?? initialTab;
  const [tab, setTab] = useState<PopoverTab>(resolvedTab);
  const [summonPrompt, setSummonPrompt] = useState('');
  const [summoning, setSummoning] = useState(false);
  const [cachedBuddies, setCachedBuddies] = useState<F13CustomBuddy[]>(() =>
    loadCachedF13Buddies(),
  );

  useEffect(() => {
    if (open) {
      setTab(resolvedTab);
      setCachedBuddies(loadCachedF13Buddies());
    }
  }, [open, resolvedTab]);

  const selectTab = (next: PopoverTab) => {
    setTab(next);
    onTabChange?.(next);
  };

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose();
    };
    const onPointerDown = (event: MouseEvent) => {
      const target = event.target as Node | null;
      if (panelRef.current && target && !panelRef.current.contains(target)) {
        const trigger = (target as HTMLElement).closest?.('[data-outfit-trigger="true"]');
        if (!trigger) onClose();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    window.addEventListener('mousedown', onPointerDown);
    return () => {
      window.removeEventListener('keydown', onKeyDown);
      window.removeEventListener('mousedown', onPointerDown);
    };
  }, [open, onClose]);

  if (!open) return null;

  const patch = (partial: Partial<BuddyOutfit>) => {
    onChange({
      ...outfit,
      ...partial,
      presetId: null,
    });
  };

  const applyF13Buddy = (buddy: F13CustomBuddy) => {
    setCachedBuddies(loadCachedF13Buddies());
    onChange({
      ...outfit,
      presetId: null,
      // Use 'clover' base preset so face sits cleanly centered at (50, 50)
      type: 'clover',
      color: buddy.color,
      customBuddyId: buddy.id,
      customName: buddy.name,
      customPath: buddy.path,
    });
  };

  const handlePresetSummon = (presetId: string) => {
    const summoned = summonPresetBuddy(presetId);
    applyF13Buddy(summoned);
  };

  const handlePromptSummon = async (event: FormEvent) => {
    event.preventDefault();
    if (!summonPrompt.trim() || summoning) return;
    setSummoning(true);
    try {
      const summoned = await summonF13Buddy(summonPrompt.trim());
      setSummonPrompt('');
      applyF13Buddy(summoned);
    } finally {
      setSummoning(false);
    }
  };

  const clearCustomBuddy = () => {
    onChange({
      ...outfit,
      customBuddyId: null,
      customName: null,
      customPath: null,
    });
  };

  const previewPath = outfit.customPath ?? F13_PRESET_BUDDIES[0].path;
  const previewName = outfit.customName ?? `${F13_PRESET_BUDDIES[0].name} (Preview)`;
  const f13Live = isF13LiveConfigured();

  // Custom non-preset buddies summoned by user prompts
  const customHistory = cachedBuddies.filter(
    (b) => !F13_PRESET_BUDDIES.some((preset) => preset.id === b.id),
  );

  return (
    <div
      ref={panelRef}
      className={`outfit-popover ${compact ? 'outfit-popover--compact' : ''}`}
      role="dialog"
      aria-label="Customize Plov outfit and F13 vector buddy"
    >
      <div className="outfit-popover__header">
        <div className="outfit-popover__title">
          {tab === 'f13' ? <Wand2 size={14} /> : <Sparkles size={14} />}
          <span>{tab === 'f13' ? 'Summon Your Buddy' : 'Plov Wardrobe'}</span>
        </div>
        <button
          type="button"
          className="icon-btn icon-btn--sm"
          onClick={onClose}
          aria-label="Close customizer"
        >
          <X size={14} />
        </button>
      </div>

      {/* Wardrobe vs F13 Vector Summon Tab Switcher */}
      <div className="popover-tabs" role="tablist" aria-label="Buddy customization mode">
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'wardrobe'}
          className={`popover-tab ${tab === 'wardrobe' ? 'is-active' : ''}`}
          onClick={() => selectTab('wardrobe')}
        >
          <Sparkles size={12} />
          <span>Wardrobe</span>
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'f13'}
          className={`popover-tab popover-tab--f13 ${tab === 'f13' ? 'is-active' : ''}`}
          onClick={() => selectTab('f13')}
        >
          <Wand2 size={12} />
          <span>F13 Vector Summon</span>
        </button>
      </div>

      {tab === 'f13' ? (
        <div className="f13-tab-panel">
          {/* Prompt Input for Live F13 SVG Generation / Offline Vector Synth */}
          <form className="f13-summon-form" onSubmit={(e) => void handlePromptSummon(e)}>
            <input
              type="text"
              className="f13-summon-input"
              value={summonPrompt}
              onChange={(event) => setSummonPrompt(event.target.value)}
              placeholder="e.g. Berlin Bear, Cyber Fox, Owl..."
              aria-label="Summon custom vector buddy prompt"
            />
            <button
              type="submit"
              className="f13-summon-btn"
              disabled={!summonPrompt.trim() || summoning}
            >
              <Wand2 size={12} />
              <span>{summoning ? '...' : 'Summon'}</span>
            </button>
          </form>

          {/* 5 Crisp Built-In Local Vector Silhouettes */}
          <div className="outfit-section">
            <div className="outfit-section__label-row">
              <span className="outfit-section__label">1-Click Vector Silhouettes</span>
              <span className="f13-api-tag">
                {f13Live ? 'F13 API Ready' : 'Offline Ready'}
              </span>
            </div>
            <div className="f13-preset-grid">
              {F13_PRESET_BUDDIES.map((preset) => {
                const active = outfit.customBuddyId === preset.id;
                return (
                  <button
                    key={preset.id}
                    type="button"
                    className={`f13-preset-chip ${active ? 'is-active' : ''}`}
                    onClick={() => handlePresetSummon(preset.id)}
                  >
                    <svg
                      viewBox="0 0 100 100"
                      className="f13-preset-chip__svg"
                      aria-hidden="true"
                    >
                      <path d={preset.path} fill={preset.color} />
                    </svg>
                    <span className="f13-preset-chip__name">{preset.name}</span>
                  </button>
                );
              })}
            </div>
          </div>

          {/* Cached Custom Prompt History (if user summoned custom prompts) */}
          {customHistory.length > 0 && (
            <div className="outfit-section">
              <div className="outfit-section__label">Summoned Cache</div>
              <div className="chip-wrap">
                {customHistory.slice(0, 4).map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    className={`mini-chip ${
                      outfit.customBuddyId === item.id ? 'is-active' : ''
                    }`}
                    onClick={() => applyF13Buddy(item)}
                  >
                    {item.name}
                  </button>
                ))}
              </div>
            </div>
          )}

          {/* Normalized 100x100 SVG Vector Preview + Cached for Offline Badge */}
          <div className="f13-preview-card">
            <div className="f13-preview-box" title="Normalized 100×100 body box centered on (50, 50)">
              <svg viewBox="0 0 100 100" className="f13-preview-svg">
                <line x1="50" y1="0" x2="50" y2="100" className="f13-grid-line" />
                <line x1="0" y1="50" x2="100" y2="50" className="f13-grid-line" />
                <path
                  d={previewPath}
                  fill={outfit.customPath ? outfit.color : F13_PRESET_BUDDIES[0].color}
                  fillOpacity="0.26"
                  stroke={outfit.customPath ? outfit.color : F13_PRESET_BUDDIES[0].color}
                  strokeWidth="2.4"
                />
                <circle cx="50" cy="50" r="2.2" className="f13-origin-dot" />
              </svg>
            </div>

            <div className="f13-preview-meta">
              <div className="f13-preview-meta__top">
                <span className="f13-preview-name">{previewName}</span>
                <span className="f13-offline-badge">
                  <Plane size={10} />
                  <span>Cached for Offline</span>
                </span>
              </div>
              <span className="f13-preview-coords tabular-nums">
                100×100 SVG → 3D Plush &lt;BotAvatar path /&gt;
              </span>
              <div className="f13-preview-actions">
                {outfit.customPath ? (
                  <>
                    <span className="f13-live-swap-tag">
                      <Check size={11} />
                      <span>Live on 3D stage</span>
                    </span>
                    <button
                      type="button"
                      className="text-reset-btn"
                      onClick={clearCustomBuddy}
                    >
                      <RotateCcw size={11} />
                      <span>Classic shape</span>
                    </button>
                  </>
                ) : (
                  <button
                    type="button"
                    className="f13-equip-btn"
                    onClick={() => handlePresetSummon(F13_PRESET_BUDDIES[0].id)}
                  >
                    <span>Equip {F13_PRESET_BUDDIES[0].name} in 3D</span>
                  </button>
                )}
              </div>
            </div>
          </div>

          {/* Quick Material & Color controls right inside Summon tab */}
          <div className="outfit-section outfit-section--last">
            <div className="outfit-section__label">3D Material Finish</div>
            <div className="segmented-row">
              {SHADING_OPTIONS.map((item) => (
                <button
                  key={item.value}
                  type="button"
                  className={`seg-btn ${outfit.shading === item.value ? 'is-active' : ''}`}
                  onClick={() => patch({ shading: item.value })}
                >
                  {item.label}
                </button>
              ))}
            </div>
          </div>
        </div>
      ) : (
        <>
          {/* 1-Click Outfit Presets */}
          <div className="outfit-section">
            <div className="outfit-section__label">1-Click Presets</div>
            <div className="preset-grid">
              {OUTFIT_PRESETS.map((preset) => {
                const active = outfit.presetId === preset.id && !outfit.customPath;
                return (
                  <button
                    key={preset.id}
                    type="button"
                    className={`preset-card ${active ? 'is-active' : ''}`}
                    onClick={() =>
                      onChange({
                        presetId: preset.id,
                        ...preset.outfit,
                        customBuddyId: null,
                        customName: null,
                        customPath: null,
                      })
                    }
                  >
                    <span
                      className="preset-card__dot"
                      style={{ background: preset.outfit.color }}
                    />
                    <span className="preset-card__meta">
                      <span className="preset-card__name">{preset.name}</span>
                      <span className="preset-card__tag">{preset.tagline}</span>
                    </span>
                  </button>
                );
              })}
            </div>
          </div>

          {/* Shape */}
          <div className="outfit-section">
            <div className="outfit-section__label">Shape</div>
            <div className="chip-grid chip-grid--shapes">
              {SHAPE_OPTIONS.map((item) => (
                <button
                  key={item.value}
                  type="button"
                  className={`mini-chip ${
                    !outfit.customPath && outfit.type === item.value ? 'is-active' : ''
                  }`}
                  onClick={() =>
                    patch({
                      type: item.value,
                      customBuddyId: null,
                      customName: null,
                      customPath: null,
                    })
                  }
                >
                  {item.label}
                </button>
              ))}
            </div>
          </div>

          {/* Shading */}
          <div className="outfit-section">
            <div className="outfit-section__label">Material Shading</div>
            <div className="segmented-row">
              {SHADING_OPTIONS.map((item) => (
                <button
                  key={item.value}
                  type="button"
                  className={`seg-btn ${outfit.shading === item.value ? 'is-active' : ''}`}
                  onClick={() => patch({ shading: item.value })}
                >
                  {item.label}
                </button>
              ))}
            </div>
          </div>

          {/* Hat & Glasses */}
          <div className="outfit-row-2">
            <div className="outfit-section">
              <div className="outfit-section__label">Hat</div>
              <div className="chip-wrap">
                {HAT_OPTIONS.map((item) => (
                  <button
                    key={item.value}
                    type="button"
                    className={`mini-chip ${outfit.hat === item.value ? 'is-active' : ''}`}
                    onClick={() => patch({ hat: item.value })}
                  >
                    {item.label}
                  </button>
                ))}
              </div>
            </div>

            <div className="outfit-section">
              <div className="outfit-section__label">Glasses</div>
              <div className="chip-wrap">
                {GLASSES_OPTIONS.map((item) => (
                  <button
                    key={item.value}
                    type="button"
                    className={`mini-chip ${
                      outfit.glasses === item.value ? 'is-active' : ''
                    }`}
                    onClick={() => patch({ glasses: item.value })}
                  >
                    {item.label}
                  </button>
                ))}
              </div>
            </div>
          </div>

          {/* Gear Toggles */}
          <div className="outfit-section">
            <div className="outfit-section__label">Wearables</div>
            <div className="toggle-row">
              <button
                type="button"
                className={`toggle-pill ${outfit.headphones ? 'is-active' : ''}`}
                onClick={() => patch({ headphones: !outfit.headphones })}
              >
                <Headphones size={13} />
                <span>Headphones</span>
              </button>
              <button
                type="button"
                className={`toggle-pill ${outfit.bowTie ? 'is-active' : ''}`}
                onClick={() => patch({ bowTie: !outfit.bowTie })}
              >
                <span className="bowtie-glyph" aria-hidden="true">
                  ⋈
                </span>
                <span>Bow Tie</span>
              </button>
              <button
                type="button"
                className={`toggle-pill ${outfit.face === 'mouth' ? 'is-active' : ''}`}
                onClick={() =>
                  patch({ face: outfit.face === 'mouth' ? 'eyes' : 'mouth' })
                }
              >
                <Smile size={13} />
                <span>Mouth</span>
              </button>
            </div>
          </div>

          {/* Color Swatches */}
          <div className="outfit-section outfit-section--last">
            <div className="outfit-section__label-row">
              <span className="outfit-section__label">
                <Palette size={12} /> Body Color
              </span>
              <button
                type="button"
                className="text-reset-btn"
                onClick={() => patch({ color: defaultColorForShape(outfit.type) })}
                title="Reset to shape's native color"
              >
                <RotateCcw size={11} />
                <span>Shape default</span>
              </button>
            </div>
            <div className="swatch-row">
              {COLOR_SWATCHES.map((swatch) => {
                const active = outfit.color.toLowerCase() === swatch.hex.toLowerCase();
                return (
                  <button
                    key={swatch.hex}
                    type="button"
                    className={`color-swatch ${active ? 'is-active' : ''}`}
                    style={{ backgroundColor: swatch.hex }}
                    onClick={() => patch({ color: swatch.hex })}
                    title={swatch.name}
                    aria-label={`Set color to ${swatch.name}`}
                  />
                );
              })}
              <label className="color-picker-chip" title="Custom color">
                <input
                  type="color"
                  value={outfit.color}
                  onChange={(event) => patch({ color: event.target.value })}
                  aria-label="Pick custom avatar color"
                />
                <span>+</span>
              </label>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
