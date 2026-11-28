import { useEffect, useRef } from 'react';
import { Headphones, Palette, RotateCcw, Smile, Sparkles, X } from 'lucide-react';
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

interface OutfitPopoverProps {
  open: boolean;
  outfit: BuddyOutfit;
  compact?: boolean;
  onChange: (next: BuddyOutfit) => void;
  onClose: () => void;
}

export function OutfitPopover({
  open,
  outfit,
  compact = false,
  onChange,
  onClose,
}: OutfitPopoverProps) {
  const panelRef = useRef<HTMLDivElement | null>(null);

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

  return (
    <div
      ref={panelRef}
      className={`outfit-popover ${compact ? 'outfit-popover--compact' : ''}`}
      role="dialog"
      aria-label="Customize Plov outfit"
    >
      <div className="outfit-popover__header">
        <div className="outfit-popover__title">
          <Sparkles size={14} />
          <span>Plov Wardrobe</span>
        </div>
        <button
          type="button"
          className="icon-btn icon-btn--sm"
          onClick={onClose}
          aria-label="Close outfit customizer"
        >
          <X size={14} />
        </button>
      </div>

      {/* 1-Click Outfit Presets */}
      <div className="outfit-section">
        <div className="outfit-section__label">1-Click Presets</div>
        <div className="preset-grid">
          {OUTFIT_PRESETS.map((preset) => {
            const active = outfit.presetId === preset.id;
            return (
              <button
                key={preset.id}
                type="button"
                className={`preset-card ${active ? 'is-active' : ''}`}
                onClick={() =>
                  onChange({
                    presetId: preset.id,
                    ...preset.outfit,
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
              className={`mini-chip ${outfit.type === item.value ? 'is-active' : ''}`}
              onClick={() => patch({ type: item.value })}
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
                className={`mini-chip ${outfit.glasses === item.value ? 'is-active' : ''}`}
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
    </div>
  );
}
