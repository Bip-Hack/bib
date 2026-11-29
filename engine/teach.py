"""Offline multi-step teaching & on-screen annotation planner for Plov.

Plans 1-to-4 step interactive visual guides anchored strictly to real macOS
Accessibility (`AXUIElement`) element rectangles using local `Qwen3.5-2B`
(with deterministic offline AX fallback) and synthesizes backward-compatible
overlay annotations (`arrow`, `ring`, `spotlight`, `step_badge`).
"""

from __future__ import annotations

import json
import re
import time
import uuid
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

try:
    from .speech_lines import say
except ImportError:
    from speech_lines import say

AnnotationKind = Literal["arrow", "circle", "ring", "highlight", "spotlight", "step_badge"]
StepStatus = Literal["upcoming", "active", "completed"]
AnnotationColor = Literal["ocean", "amber", "crimson", "emerald"]
StepEmphasisKind = Literal["ring", "spotlight", "arrow"]

TEACH_SESSION_TTL_SEC = 600.0
MAX_TEACH_STEPS = 4

# Strict compact JSON schema for local llama-server multi-step teach planning
# (enable_thinking=false, bounded to 1-4 real AX element IDs).
TEACH_PLAN_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["goal_summary", "steps", "tip"],
    "properties": {
        "goal_summary": {"type": "string"},
        # Spoken follow-up for what happens after the visible steps (next screen, shortcut).
        "tip": {"type": "string"},
        "steps": {
            "type": "array",
            "minItems": 1,
            "maxItems": MAX_TEACH_STEPS,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["target_id", "verb", "label", "kind"],
                "properties": {
                    "target_id": {"type": "integer"},
                    "verb": {
                        "type": "string",
                        "enum": ["Click", "Open", "Choose", "Type", "Toggle", "Check", "Select"],
                    },
                    "label": {"type": "string"},
                    "kind": {
                        "type": "string",
                        "enum": ["ring", "spotlight", "arrow"],
                    },
                },
            },
        },
    },
}

TEACH_SYSTEM_PROMPT = (
    "You are BIP, an offline macOS desktop teacher running locally. "
    "The user gives a JSON object with `app_name`, `window_title`, `elements` "
    "(visible UI controls as `{id, role, title}` from macOS Accessibility), optional `likely_targets` "
    "(elements whose titles match the goal, possibly translated: Wallpaper = Hintergrundbild, Documents = Dokumente), "
    "and `user_goal`. "
    "Plan a 1-to-4 step visual walkthrough using ONLY real `id` values present in `elements`, in the order the user clicks them. "
    "Only include controls visible right now. Step 1 must be the control that starts the task (prefer `likely_targets`). "
    "Never use window close, minimize or zoom buttons unless the goal is about the window itself. "
    "If the rest of the task happens on a screen that is not visible yet, stop and describe it in `tip` "
    "(one short sentence, may include a keyboard shortcut like Cmd+Shift+N). "
    "Keep each step `label` concise (2-5 words) and in the user's language. "
    "Return ONE compact JSON object matching the schema."
)

_WINDOW_CHROME_TITLES = {
    "axclosebutton",
    "axminimizebutton",
    "axzoombutton",
    "axfullscreenbutton",
    "mit dieser taste wird auch das fenster vergrößert",
}
_WINDOW_GOAL_RE = re.compile(r"\b(?:close|minimi[sz]e|zoom|full ?screen|window|fenster|schließ)\b", re.IGNORECASE)


def filter_teach_elements(elements: list[dict[str, Any]], user_goal: str) -> list[dict[str, Any]]:
    """Drop window chrome (close/minimize/zoom) that small planners love to pick as "step 1"."""
    if _WINDOW_GOAL_RE.search(user_goal or ""):
        return elements
    out = []
    for el in elements:
        title = str(el.get("title") or "").strip().lower()
        if title in _WINDOW_CHROME_TITLES or title.startswith("mit dieser taste wird auch das fenster"):
            continue
        out.append(el)
    return out


_TEACH_INTENT_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bhow\s+do\s+i\b", re.IGNORECASE),
    re.compile(r"\bhow\s+can\s+i\b", re.IGNORECASE),
    re.compile(r"\bhow\s+to\b", re.IGNORECASE),
    re.compile(r"\bteach\s+me\b", re.IGNORECASE),
    re.compile(r"\bwalk\s+me\s+through\b", re.IGNORECASE),
    re.compile(r"\bguide\s+me\b", re.IGNORECASE),
    re.compile(r"\bshow\s+me\s+how\b", re.IGNORECASE),
    re.compile(r"\bstep\s+by\s+step\b", re.IGNORECASE),
    re.compile(r"\bwie\s+mache\s+ich\b", re.IGNORECASE),
    re.compile(r"\bwie\s+kann\s+ich\b", re.IGNORECASE),
    re.compile(
        r"\bwie\s+(?:ändere|aendere|exportiere|schalte|erstelle|füge|fuege|speichere|öffne|oeffne|stelle|aktiviere|deaktiviere)\s+ich\b",
        re.IGNORECASE,
    ),
    re.compile(r"\bzeig\s+mir\s+wie\b", re.IGNORECASE),
    re.compile(r"\berkl(?:ä|ae)r\s+mir\s+wie\b", re.IGNORECASE),
    re.compile(r"\bf(?:ü|ue)hr\s+mich\s+durch\b", re.IGNORECASE),
    re.compile(r"\bschritt\s+f(?:ü|ue)r\s+schritt\b", re.IGNORECASE),
)

_STOP_WORDS: set[str] = {
    "a",
    "an",
    "and",
    "at",
    "by",
    "can",
    "do",
    "for",
    "from",
    "guide",
    "how",
    "i",
    "in",
    "into",
    "is",
    "it",
    "me",
    "my",
    "of",
    "on",
    "or",
    "please",
    "show",
    "step",
    "teach",
    "the",
    "then",
    "this",
    "through",
    "to",
    "walk",
    "where",
    "with",
    "ich",
    "wie",
    "mir",
    "den",
    "die",
    "das",
    "ein",
    "eine",
}

_CLAUSE_SPLIT_RE = re.compile(r"\b(?:and\s+then|then|after\s+that|next)\b|->|,", re.IGNORECASE)
_TOKEN_RE = re.compile(r"[a-z0-9äöüß]+", re.IGNORECASE)


class AnnotationRect(BaseModel):
    """CoreGraphics global top-left rectangle anchored to a real AX element."""

    x: int
    y: int
    width: int
    height: int

    @model_validator(mode="before")
    @classmethod
    def _accept_short_keys(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        normalized = dict(data)
        if "width" not in normalized and "w" in normalized:
            normalized["width"] = normalized["w"]
        if "height" not in normalized and "h" in normalized:
            normalized["height"] = normalized["h"]
        return normalized

    @property
    def is_valid(self) -> bool:
        return self.width > 0 and self.height > 0

    def to_short_rect(self) -> dict[str, int]:
        return {"x": self.x, "y": self.y, "w": self.width, "h": self.height}

    def center(self) -> tuple[int, int]:
        return (int(self.x + self.width / 2), int(self.y + self.height / 2))


class TeachStep(BaseModel):
    """Single step in a multi-step offline visual walkthrough."""

    step: int = Field(..., ge=1, le=MAX_TEACH_STEPS)
    title: str
    instruction: str
    action: str = "click"
    target_id: int | None = None
    target_label: str = ""
    rect: AnnotationRect
    status: StepStatus = "upcoming"
    kind: StepEmphasisKind = "ring"


class OverlayAnnotation(BaseModel):
    """Drawable vector annotation rendered by Plov's click-through macOS overlay."""

    id: str
    type: AnnotationKind
    step: int | None = None
    rect: AnnotationRect
    from_rect: AnnotationRect | None = None
    label: str | None = None
    status: StepStatus = "active"
    color: AnnotationColor = "ocean"
    beat_index: int | None = None
    reveal_delay_ms: int | None = None


def is_teach_prompt(prompt: str) -> bool:
    """Return True when a user prompt asks for a multi-step walkthrough or guide."""
    text = prompt.strip()
    if not text:
        return False
    return any(pattern.search(text) for pattern in _TEACH_INTENT_PATTERNS)


def _extract_rect_from_element(el: dict[str, Any]) -> AnnotationRect | None:
    raw_bounds = el.get("bounds") if isinstance(el.get("bounds"), dict) else el
    try:
        x = int(round(float(raw_bounds.get("x", el.get("x", 0)) or 0)))
        y = int(round(float(raw_bounds.get("y", el.get("y", 0)) or 0)))
        w_raw = raw_bounds.get("width", raw_bounds.get("w", el.get("w", 0)))
        h_raw = raw_bounds.get("height", raw_bounds.get("h", el.get("h", 0)))
        w = int(round(float(w_raw or 0)))
        h = int(round(float(h_raw or 0)))
    except (TypeError, ValueError):
        return None
    if w <= 0 or h <= 0:
        return None
    return AnnotationRect(x=x, y=y, width=w, height=h)


def _infer_verb_for_role(role: str) -> str:
    lower = role.lower()
    if "textfield" in lower or "textarea" in lower or "searchfield" in lower:
        return "Type"
    if "checkbox" in lower or "switch" in lower or "toggle" in lower:
        return "Toggle"
    if "popup" in lower or "menuitem" in lower or "combo" in lower or "radio" in lower:
        return "Choose"
    return "Click"


def _verb_to_action(verb: str) -> str:
    lower = verb.strip().lower()
    if lower == "type":
        return "type"
    if lower in {"choose", "select", "open", "toggle", "check", "click"}:
        return "click"
    return "point"


def _format_concise_step_title(verb: str, label: str) -> str:
    clean_verb = (verb or "Click").strip()
    clean_label = " ".join((label or "").split()).strip()
    if not clean_label:
        return clean_verb
    if clean_label.lower().startswith(clean_verb.lower() + " "):
        return clean_label[:44]
    return f"{clean_verb} {clean_label}"[:44]


def _tokenize(text: str) -> list[str]:
    return [
        tok.lower()
        for tok in _TOKEN_RE.findall(text)
        if len(tok) > 1 and tok.lower() not in _STOP_WORDS
    ]


def plan_teach_steps_fallback(
    prompt: str,
    elements: list[dict[str, Any]],
    max_steps: int = MAX_TEACH_STEPS,
) -> list[dict[str, Any]]:
    """Deterministic offline AX planner used when llama-server is offline or omits valid IDs.

    Never invents synthetic rects: every planned step references an existing AX element
    with positive width and height.
    """
    capped_steps = max(1, min(int(max_steps), MAX_TEACH_STEPS))
    valid_elements: list[tuple[dict[str, Any], AnnotationRect, str]] = []
    for el in elements:
        if "id" not in el:
            continue
        rect = _extract_rect_from_element(el)
        if rect is None:
            continue
        if el.get("enabled") is False:
            continue
        title = str(el.get("title") or el.get("name") or "").strip()
        if not title:
            continue
        valid_elements.append((el, rect, title))

    if not valid_elements:
        return []

    clauses = [c.strip() for c in _CLAUSE_SPLIT_RE.split(prompt) if c.strip()]
    if not clauses:
        clauses = [prompt]

    chosen_ids: set[int] = set()
    planned: list[dict[str, Any]] = []

    def _score_element(tokens: list[str], title: str, role: str) -> float:
        title_lower = title.lower()
        title_tokens = set(_tokenize(title))
        score = 0.0
        for tok in tokens:
            if tok in title_tokens:
                score += 4.0
            elif tok in title_lower:
                score += 2.5
        if any(r in role.lower() for r in ("button", "menuitem", "tab", "searchfield", "textfield", "popup")):
            score += 0.5
        return score

    # Pass 1: Match each clause in order so multi-clause instructions stay ordered.
    for clause in clauses:
        if len(planned) >= capped_steps:
            break
        tokens = _tokenize(clause)
        if not tokens:
            continue
        best_item: tuple[float, dict[str, Any], str] | None = None
        for el, _rect, title in valid_elements:
            eid = int(el["id"])
            if eid in chosen_ids:
                continue
            role = str(el.get("role") or "AXButton")
            score = _score_element(tokens, title, role)
            if score > 0.6 and (best_item is None or score > best_item[0]):
                best_item = (score, el, title)
        if best_item is not None:
            _, el, title = best_item
            eid = int(el["id"])
            chosen_ids.add(eid)
            role = str(el.get("role") or "AXButton")
            verb = _infer_verb_for_role(role)
            planned.append(
                {
                    "target_id": eid,
                    "verb": verb,
                    "label": title[:36],
                    "kind": "ring" if len(planned) == 0 else "spotlight",
                }
            )

    # Pass 2: If only 0-1 matches found from clauses, rank remaining elements against full prompt.
    if len(planned) < min(2, capped_steps):
        full_tokens = _tokenize(prompt)
        scored: list[tuple[float, dict[str, Any], str]] = []
        for el, _rect, title in valid_elements:
            eid = int(el["id"])
            if eid in chosen_ids:
                continue
            role = str(el.get("role") or "AXButton")
            score = _score_element(full_tokens, title, role)
            if score > 0.6:
                scored.append((score, el, title))
        scored.sort(key=lambda item: item[0], reverse=True)
        for _score, el, title in scored:
            if len(planned) >= capped_steps:
                break
            eid = int(el["id"])
            chosen_ids.add(eid)
            role = str(el.get("role") or "AXButton")
            planned.append(
                {
                    "target_id": eid,
                    "verb": _infer_verb_for_role(role),
                    "label": title[:36],
                    "kind": "ring" if len(planned) == 0 else "spotlight",
                }
            )

    # Pass 3: If no lexical overlap existed, pick the top visible primary interactive control.
    if not planned:
        for el, _rect, title in valid_elements[:1]:
            role = str(el.get("role") or "AXButton")
            planned.append(
                {
                    "target_id": int(el["id"]),
                    "verb": _infer_verb_for_role(role),
                    "label": title[:36],
                    "kind": "ring",
                }
            )

    return planned[:capped_steps]


def resolve_teach_steps(
    raw_steps: list[dict[str, Any]],
    elements_by_id: dict[int, dict[str, Any]],
    *,
    active_step_index: int = 0,
    max_steps: int = MAX_TEACH_STEPS,
) -> list[TeachStep]:
    """Validate planned steps against real AX elements, deduplicate, and assign statuses."""
    capped = max(1, min(int(max_steps), MAX_TEACH_STEPS))
    seen_ids: set[int] = set()
    resolved: list[TeachStep] = []

    for raw in raw_steps:
        if len(resolved) >= capped:
            break
        if not isinstance(raw, dict):
            continue
        raw_id = raw.get("target_id")
        if not isinstance(raw_id, int) or raw_id in seen_ids:
            continue
        element = elements_by_id.get(raw_id)
        if element is None:
            continue
        rect = _extract_rect_from_element(element)
        if rect is None:
            continue

        seen_ids.add(raw_id)
        role = str(element.get("role") or "AXButton")
        element_title = str(element.get("title") or element.get("name") or "").strip()
        verb = str(raw.get("verb") or _infer_verb_for_role(role)).strip() or "Click"
        raw_label = str(raw.get("label") or element_title or role).strip()
        concise_title = _format_concise_step_title(verb, raw_label)
        instruction = str(raw.get("instruction") or f"{concise_title} ({role.removeprefix('AX')})").strip()
        raw_kind = str(raw.get("kind") or ("ring" if len(resolved) == 0 else "spotlight")).lower()
        emphasis_kind: StepEmphasisKind = (
            raw_kind if raw_kind in {"ring", "spotlight", "arrow"} else "ring"
        )

        step_idx = len(resolved)
        status: StepStatus = (
            "completed"
            if step_idx < active_step_index
            else ("active" if step_idx == active_step_index else "upcoming")
        )
        resolved.append(
            TeachStep(
                step=step_idx + 1,
                title=concise_title,
                instruction=instruction,
                action=_verb_to_action(verb),
                target_id=raw_id,
                target_label=element_title or raw_label,
                rect=rect,
                status=status,
                kind=emphasis_kind,
            )
        )

    return resolved


# Intra-beat drawing order, in ms after the beat starts. The arrow leads and its head rides
# the drawing tip; the spotlight fades in as the head nears the target; the ring is drawn
# once the arrow lands; the badge arrives last. The macOS overlay mirrors these defaults
# in `OverlayAnnotation.defaultRevealDelayMs(for:)`.
REVEAL_DELAY_MS: dict[str, int] = {"arrow": 0, "spotlight": 140, "ring": 220, "step_badge": 320}


def build_annotations_for_steps(
    steps: list[TeachStep],
    active_step_index: int = 0,
) -> list[OverlayAnnotation]:
    """Synthesize layered vector overlay annotations for every step in a teach sequence.

    Produces `spotlight`, `ring`, `arrow`, and `step_badge` annotations anchored strictly
    to each step's real AX element rectangle.
    """
    annotations: list[OverlayAnnotation] = []
    if not steps:
        return annotations

    for idx, step in enumerate(steps):
        status: StepStatus = (
            "completed"
            if idx < active_step_index
            else ("active" if idx == active_step_index else "upcoming")
        )
        color: AnnotationColor = "emerald" if status == "completed" else "ocean"
        prev_rect = steps[idx - 1].rect if idx > 0 else None

        # 1. Soft rounded-rect spotlight framing the target control.
        annotations.append(
            OverlayAnnotation(
                id=f"step-{step.step}-spotlight",
                type="spotlight",
                step=step.step,
                rect=step.rect,
                from_rect=None,
                label=step.title,
                status=status,
                color=color,
                beat_index=idx,
                reveal_delay_ms=REVEAL_DELAY_MS["spotlight"],
            )
        )

        # 2. Luminous organic ring around active/completed steps (and ring-emphasized steps).
        if status in {"active", "completed"} or step.kind == "ring":
            annotations.append(
                OverlayAnnotation(
                    id=f"step-{step.step}-ring",
                    type="ring",
                    step=step.step,
                    rect=step.rect,
                    from_rect=None,
                    label=step.title,
                    status=status,
                    color=color,
                    beat_index=idx,
                    reveal_delay_ms=REVEAL_DELAY_MS["ring"],
                )
            )

        # 3. Animated curved Bezier arrow guiding the eye from Bib or the prior step.
        annotations.append(
            OverlayAnnotation(
                id=f"step-{step.step}-arrow",
                type="arrow",
                step=step.step,
                rect=step.rect,
                from_rect=prev_rect,
                label=None,
                status=status,
                color=color,
                beat_index=idx,
                reveal_delay_ms=REVEAL_DELAY_MS["arrow"],
            )
        )

        # 4. Auto-positioned numbered step pill ("1. Click Export").
        annotations.append(
            OverlayAnnotation(
                id=f"step-{step.step}-badge",
                type="step_badge",
                step=step.step,
                rect=step.rect,
                from_rect=None,
                label=f"{step.step}. {step.title}",
                status=status,
                color=color,
                beat_index=idx,
                reveal_delay_ms=REVEAL_DELAY_MS["step_badge"],
            )
        )

    return annotations


_GOAL_PREFIX_RE = re.compile(
    r"^(?:please\s+)?(?:(?:can|could|would)\s+you\s+)?"
    r"(?:(?:show|teach|tell)\s+me\s+|walk\s+me\s+through\s+|help\s+me\s+)?"
    r"(?:how\s+(?:do|can|would|should)\s+i\s+|how\s+to\s+|to\s+)?",
    re.IGNORECASE,
)
_GOAL_VERBS = frozenset(
    "add archive attach bookmark change clear close connect convert copy create crop delete disable "
    "download duplicate edit empty enable export filter find format forward get hide insert install "
    "log make merge move mute open paste pause pin play print record rename reply resize restore save "
    "schedule search select send set share show sign sort split start stop switch take turn unmute "
    "update upload use zoom".split()
)


def _lower_first(text: str) -> str:
    """'Click File' -> 'click File'; leaves acronyms like 'AXButton' alone."""
    if len(text) > 1 and text[0].isupper() and text[1].islower():
        return text[0].lower() + text[1:]
    return text


def spoken_goal(goal_summary: str) -> str | None:
    """Turn a goal or raw prompt into a speakable verb phrase, or None if it would sound odd."""
    goal = (goal_summary or "").strip().rstrip("?.! ")
    match = _GOAL_PREFIX_RE.match(goal)
    had_prefix = bool(match and match.group(0).strip())
    phrase = goal[match.end():].strip() if match else goal
    if not phrase or len(phrase) > 60:
        return None
    first_word = phrase.split()[0].lower()
    if not had_prefix and first_word not in _GOAL_VERBS:
        return None
    return _lower_first(phrase)


def build_step_narration_sentences(
    steps: list[TeachStep],
    goal_summary: str = "",
    tip: str = "",
    *,
    spicy: bool = True,
) -> list[str]:
    """One short spoken beat per step for voice-synced drawing, rotated so lines do not repeat.

    An optional planner `tip` (next screen or shortcut) is appended as a final spoken beat so the
    guide does not stop dead at the edge of what is visible right now.
    """
    if not steps:
        return []
    total = len(steps)
    sentences: list[str] = []
    for idx, step in enumerate(steps):
        title = _lower_first(step.title.strip().rstrip("."))
        if total == 1:
            key = "teach_single"
        elif idx == 0:
            key = "teach_first"
        elif idx == total - 1:
            key = "teach_last"
        else:
            key = "teach_middle"
        sentences.append(say(key, spicy=spicy, title=title))
    cleaned_tip = re.sub(r"\s+", " ", tip or "").strip()
    if cleaned_tip:
        if cleaned_tip[-1] not in ".!?":
            cleaned_tip += "."
        sentences.append(cleaned_tip[:160])
    return sentences


def teach_complete_speech(goal_summary: str, *, spicy: bool = True) -> str:
    goal = spoken_goal(goal_summary)
    if goal:
        return say("teach_complete", spicy=spicy, goal=goal)
    return say("teach_complete_nogoal", spicy=spicy)


def serialize_teach_prompt(
    ax_data: dict[str, Any],
    pruned_elements: list[dict[str, Any]],
    user_goal: str,
    max_steps: int = MAX_TEACH_STEPS,
    likely_targets: list[dict[str, Any]] | None = None,
) -> str:
    """Serialize screen context in Screen -> Question order using the frozen 60-element pruner."""
    app = ax_data.get("app") or {}
    window = ax_data.get("window") or {}
    app_name = str(app.get("name") or "Unknown").strip() or "Unknown"
    window_title = str(window.get("title") or app_name).strip()[:120] or app_name
    elements = pruned_elements or [
        {"id": 0, "role": "AXStaticText", "title": "(no interactive elements visible)"}
    ]
    payload = {
        "app_name": app_name,
        "window_title": window_title,
        "max_steps": max(1, min(int(max_steps), MAX_TEACH_STEPS)),
        "elements": elements,
    }
    if likely_targets:
        payload["likely_targets"] = likely_targets
    payload["user_goal"] = user_goal.strip()
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


class TeachSession(BaseModel):
    """Stateful multi-step teaching session tracked by the local engine."""

    session_id: str
    goal: str
    goal_summary: str
    app_name: str
    window_rect: dict[str, int] | None = None
    steps: list[TeachStep]
    active_step_index: int = 0
    model: str = ""
    ax_backend: str = "plov-ax"
    created_at: float = Field(default_factory=time.time)

    @property
    def is_completed(self) -> bool:
        return len(self.steps) > 0 and self.active_step_index >= len(self.steps)

    @property
    def active_step(self) -> TeachStep | None:
        if 0 <= self.active_step_index < len(self.steps):
            return self.steps[self.active_step_index]
        return None

    def sync_statuses(self) -> None:
        for idx, step in enumerate(self.steps):
            if idx < self.active_step_index:
                step.status = "completed"
            elif idx == self.active_step_index:
                step.status = "active"
            else:
                step.status = "upcoming"

    def annotations(self) -> list[OverlayAnnotation]:
        self.sync_statuses()
        return build_annotations_for_steps(self.steps, active_step_index=self.active_step_index)

    def to_event_fields(
        self,
        *,
        progressive_reveal: bool = False,
        narration_beat: int | None = None,
        revealed_beat_count: int | None = None,
        narration_sentence: str | None = None,
        spicy: bool = True,
    ) -> dict[str, Any]:
        self.sync_statuses()
        current = self.active_step
        target_rect = current.rect.to_short_rect() if current is not None else None
        target_label = current.target_label if current is not None else ""
        if self.is_completed:
            speech = teach_complete_speech(self.goal_summary, spicy=spicy)
            beam = "done"
        elif narration_sentence:
            speech = narration_sentence
            beam = "active"
        elif current is not None:
            speech = f"Step {current.step} of {len(self.steps)}: {current.title}."
            beam = "active"
        else:
            speech = say("teach_no_match", spicy=spicy)
            beam = "idle"

        resolved_beat = (
            narration_beat
            if narration_beat is not None
            else (self.active_step_index if current is not None else max(0, len(self.steps) - 1))
        )
        resolved_revealed = (
            revealed_beat_count
            if revealed_beat_count is not None
            else (1 if progressive_reveal and len(self.steps) > 1 else len(self.steps))
        )

        return {
            "beam": beam,
            "action": "teach",
            "action_id": self.session_id,
            "target_id": current.target_id if current is not None else None,
            "target_label": target_label,
            "target_rect": target_rect,
            "window_rect": self.window_rect,
            "speech": speech,
            "mood": "happy" if self.is_completed else "focused",
            "risk": "safe",
            "risk_level": "safe",
            "requires_approval": False,
            "requires_confirmation": False,
            "teach_session_id": self.session_id,
            "teach_goal": self.goal_summary,
            "teach_active_step": self.active_step_index,
            "teach_completed": self.is_completed,
            "teach_steps": [s.model_dump() for s in self.steps],
            "annotations": [a.model_dump() for a in self.annotations()],
            "progressive_reveal": progressive_reveal,
            "narration_beat": resolved_beat,
            "revealed_beat_count": resolved_revealed,
            "narration_sentence": narration_sentence or speech,
            "app": self.app_name,
            "model": self.model,
            "ax_backend": self.ax_backend,
        }


class TeachSessionManager:
    """In-memory manager for active offline teach walkthroughs."""

    def __init__(self, ttl_sec: float = TEACH_SESSION_TTL_SEC) -> None:
        self._ttl_sec = ttl_sec
        self._sessions: dict[str, TeachSession] = {}
        self._active_session_id: str | None = None

    def _prune(self) -> None:
        now = time.time()
        expired = [
            sid
            for sid, sess in self._sessions.items()
            if now - sess.created_at > self._ttl_sec
        ]
        for sid in expired:
            self._sessions.pop(sid, None)
            if self._active_session_id == sid:
                self._active_session_id = None

    def create(
        self,
        *,
        goal: str,
        goal_summary: str,
        app_name: str,
        window_rect: dict[str, int] | None,
        steps: list[TeachStep],
        model: str,
        ax_backend: str,
    ) -> TeachSession:
        self._prune()
        session_id = f"teach_{uuid.uuid4().hex[:10]}"
        session = TeachSession(
            session_id=session_id,
            goal=goal,
            goal_summary=goal_summary.strip() or goal.strip(),
            app_name=app_name,
            window_rect=window_rect,
            steps=steps,
            active_step_index=0,
            model=model,
            ax_backend=ax_backend,
        )
        session.sync_statuses()
        self._sessions[session_id] = session
        self._active_session_id = session_id
        return session

    def get(self, session_id: str | None = None) -> TeachSession | None:
        self._prune()
        sid = session_id or self._active_session_id
        if not sid:
            return None
        return self._sessions.get(sid)

    def advance(self, session_id: str | None = None, step_index: int | None = None) -> TeachSession | None:
        session = self.get(session_id)
        if session is None:
            return None
        if step_index is not None:
            session.active_step_index = max(0, min(int(step_index), len(session.steps)))
        else:
            session.active_step_index = min(session.active_step_index + 1, len(session.steps))
        session.sync_statuses()
        return session

    def clear(self, session_id: str | None = None) -> bool:
        self._prune()
        if session_id is not None:
            removed = self._sessions.pop(session_id, None) is not None
            if self._active_session_id == session_id:
                self._active_session_id = None
            return removed
        had_any = bool(self._sessions) or self._active_session_id is not None
        self._sessions.clear()
        self._active_session_id = None
        return had_any
