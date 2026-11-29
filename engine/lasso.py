"""Offline User-to-AI Spatial Lasso -> macOS AXUIElement bounding-box matcher.

Matches a user's hand-drawn lasso bounding rectangle (CG global top-left points)
against live `plov-ax` / `agent-desktop` Accessibility elements with zero cloud
vision model and zero Contract v2 schema changes.
"""

from __future__ import annotations

import math
from typing import Any

_INTERACTIVE_ROLE_HINTS: tuple[str, ...] = (
    "button",
    "menuitem",
    "textfield",
    "searchfield",
    "textarea",
    "checkbox",
    "radiobutton",
    "popupbutton",
    "combobox",
    "tab",
    "link",
    "slider",
    "switch",
    "outlinerow",
    "cell",
    "toolbar",
)

_CONTAINER_ROLE_HINTS: tuple[str, ...] = (
    "scrollarea",
    "splitgroup",
    "group",
    "window",
    "webarea",
    "layoutarea",
)


def _extract_rect(raw: dict[str, Any]) -> tuple[float, float, float, float] | None:
    bounds = raw.get("bounds") if isinstance(raw.get("bounds"), dict) else raw
    try:
        x = float(bounds.get("x", raw.get("x", 0)) or 0)
        y = float(bounds.get("y", raw.get("y", 0)) or 0)
        w_raw = bounds.get("w", bounds.get("width", raw.get("w", raw.get("width", 0))))
        h_raw = bounds.get("h", bounds.get("height", raw.get("h", raw.get("height", 0))))
        w = float(w_raw or 0)
        h = float(h_raw or 0)
    except (TypeError, ValueError):
        return None
    if w <= 0 or h <= 0:
        return None
    return (x, y, w, h)


def _intersection_area(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
) -> float:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    x1 = max(ax, bx)
    y1 = max(ay, by)
    x2 = min(ax + aw, bx + bw)
    y2 = min(ay + ah, by + bh)
    if x2 <= x1 or y2 <= y1:
        return 0.0
    return (x2 - x1) * (y2 - y1)


def match_lasso_to_ax_elements(
    lasso_rect: dict[str, Any] | None,
    elements: list[dict[str, Any]],
    *,
    max_fallback_distance_pt: float = 140.0,
) -> dict[str, Any] | None:
    """Match a user-drawn CG global `lasso_rect` against live AX elements.

    Scoring favors specific interactive controls enclosed by (or overlapping) the
    hand-drawn circle over huge enclosing container groups, with a forgiving
    nearest-centroid fallback when the user circled right next to a small icon.
    """
    if not lasso_rect or not elements:
        return None
    lasso = _extract_rect(lasso_rect)
    if lasso is None:
        return None

    lx, ly, lw, lh = lasso
    lasso_area = max(1.0, lw * lh)
    lasso_cx = lx + lw * 0.5
    lasso_cy = ly + lh * 0.5
    lasso_diag = max(24.0, math.hypot(lw, lh))

    scored: list[tuple[float, float, dict[str, Any], dict[str, int], str]] = []

    for el in elements:
        rect = _extract_rect(el)
        if rect is None:
            continue
        ex, ey, ew, eh = rect
        el_area = max(1.0, ew * eh)
        el_cx = ex + ew * 0.5
        el_cy = ey + eh * 0.5
        role_lower = str(el.get("role") or "").lower()
        title = str(el.get("title") or el.get("name") or el.get("description") or "").strip()

        inter = _intersection_area(lasso, rect)
        union = max(1.0, lasso_area + el_area - inter)
        iou = inter / union
        containment = inter / el_area  # high when a loose circle wraps a compact button
        lasso_fill = inter / lasso_area
        center_dist = math.hypot(el_cx - lasso_cx, el_cy - lasso_cy)
        proximity = max(0.0, 1.0 - center_dist / max(lasso_diag * 1.4, max_fallback_distance_pt))

        if inter <= 0.0 and center_dist > max_fallback_distance_pt:
            continue

        is_interactive = any(hint in role_lower for hint in _INTERACTIVE_ROLE_HINTS)
        is_container = any(hint in role_lower for hint in _CONTAINER_ROLE_HINTS) and not is_interactive

        score = (
            iou * 3.4
            + containment * 2.6
            + lasso_fill * 1.1
            + proximity * 1.35
        )
        if title:
            score += 0.45
        if is_interactive:
            score += 0.75
        if is_container and el_area > lasso_area * 3.5:
            score -= 2.4
        elif el_area > lasso_area * 8.0:
            score -= 1.8

        short_rect = {
            "x": int(round(ex)),
            "y": int(round(ey)),
            "w": int(round(ew)),
            "h": int(round(eh)),
        }
        label = title or str(el.get("role") or "Control").removeprefix("AX")
        scored.append((score, -center_dist, el, short_rect, label))

    if not scored:
        return None

    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    best_score, _, best_el, best_rect, best_label = scored[0]
    nearby = [
        {
            "id": item[2].get("id"),
            "role": str(item[2].get("role") or ""),
            "title": item[4],
            "rect": item[3],
        }
        for item in scored[1:3]
    ]

    return {
        "element": best_el,
        "target_id": best_el.get("id"),
        "role": str(best_el.get("role") or "AXElement"),
        "target_label": best_label,
        "target_rect": best_rect,
        "score": round(best_score, 3),
        "nearby": nearby,
    }


def format_lasso_prompt_hint(match: dict[str, Any] | None) -> str:
    """Build a concise Contract v2 spatial prefix describing the user's circled AX control."""
    if not match:
        return ""
    tid = match.get("target_id")
    label = str(match.get("target_label") or "").strip()
    role = str(match.get("role") or "AXElement").strip()
    id_part = f"#{tid} " if tid is not None else ""
    return f"[circled: {id_part}'{label}' ({role})]"


def format_lasso_voice_context(
    match: dict[str, Any] | None,
    *,
    app_name: str,
    window_title: str = "",
) -> str:
    """Build concise grounded screen context for streaming voice replies about a circled element."""
    if not match:
        return f"User circled a region in {app_name}."
    label = str(match.get("target_label") or "UI control")
    role = str(match.get("role") or "control").removeprefix("AX")
    win_part = f' in window "{window_title}"' if window_title else ""
    nearby_titles = [str(n.get("title") or "") for n in (match.get("nearby") or []) if n.get("title")]
    nearby_part = f" Nearby controls: {', '.join(nearby_titles)}." if nearby_titles else ""
    return (
        f'User circled the {role} labeled "{label}" in {app_name}{win_part}.{nearby_part} '
        "Answer directly and concisely about what this circled element is or does."
    )
