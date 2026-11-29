"""Multi-step plans for chained requests ("open a new tab and then go to apple.com").

The single-decision contract returns one action, so before this module a chained request
silently stopped after step one. Here the deep tier (Distil Qwen3.5-4B, thinking on) turns the request
into at most four label-based steps; the host then executes them one by one, re-reading the
screen before each step and grounding every target against live AX elements, so a step on
the next screen resolves against what is really there. Any destructive step freezes the whole
plan behind the existing 2FA gate before a single key is sent.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

MAX_PLAN_STEPS = 4

PLAN_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["summary", "steps"],
    "properties": {
        "summary": {"type": "string"},
        "steps": {
            "type": "array",
            "minItems": 1,
            "maxItems": MAX_PLAN_STEPS,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["action", "target", "text", "keys"],
                "properties": {
                    "action": {"type": "string", "enum": ["click", "type", "hotkey", "enter"]},
                    "target": {"type": ["string", "null"]},
                    "text": {"type": ["string", "null"]},
                    "keys": {"type": ["string", "null"]},
                },
            },
        },
    },
}

PLAN_SYSTEM_PROMPT = (
    "You are BIP's planner on a Mac. Turn the user's request into at most 4 concrete UI steps for the app on screen. "
    "Input: JSON with `app_name`, `window_title`, `elements` (visible `{id, role, title}`; titles may be German) and `user_goal`. "
    "Each step is one of: "
    "click (target = the exact title of a visible element, or the title you expect on the next screen), "
    "type (text = exact text; target = the input's title or null for the focused field), "
    "hotkey (keys = lowercase macOS shortcut like cmd+t), "
    "enter (press Return to submit). "
    "Prefer standard shortcuts when they are reliable: cmd+t new browser tab, cmd+l address bar, cmd+n new note or window, "
    "cmd+shift+n new Finder folder, cmd+f find. After typing a URL or search, add an enter step. "
    "Never add steps the user did not ask for. `summary` is one short sentence in the user's language. "
    "`text` holds ONLY the literal characters to type, never an instruction. "
    'Example for "open a new tab and go to example.org": '
    '{"summary":"New tab with example.org.","steps":[{"action":"hotkey","target":null,"text":null,"keys":"cmd+t"},'
    '{"action":"type","target":null,"text":"example.org","keys":null},{"action":"enter","target":null,"text":null,"keys":null}]}. '
    "Return ONE compact JSON object matching the schema."
)

_INSTRUCTION_TEXT_RE = re.compile(r"^\s*(?:type|enter|write|input|tippe|schreib\w*)\b.*?['\"\u2018\u201c](?P<literal>[^'\"\u2019\u201d]+)['\"\u2019\u201d]", re.IGNORECASE)


def literal_type_text(text: str) -> str:
    """Small planners sometimes write "Type 'apple.com' into the address field"; keep only 'apple.com'."""
    match = _INSTRUCTION_TEXT_RE.match(text or "")
    return match.group("literal").strip() if match else (text or "")

_STEP_SPLIT_RE = re.compile(r"\b(?:and then|then|after that|und dann|danach)\b|,\s*(?=\w)", re.IGNORECASE)


@dataclass
class PlanStep:
    action: str
    target: str | None = None
    text: str | None = None
    keys: str | None = None

    def describe(self) -> str:
        if self.action == "click":
            return f"click {self.target}" if self.target else "click"
        if self.action == "type":
            return f"type '{(self.text or '')[:40]}'"
        if self.action == "hotkey":
            return f"press {self.keys}"
        return "press Return"


@dataclass
class Plan:
    summary: str
    steps: list[PlanStep] = field(default_factory=list)

    def describe(self) -> str:
        return ", then ".join(step.describe() for step in self.steps)


def serialize_plan_prompt(ax_data: dict[str, Any], elements: list[dict[str, Any]], user_goal: str) -> str:
    app = ax_data.get("app") or {}
    window = ax_data.get("window") or {}
    app_name = str(app.get("name") or "Unknown").strip() or "Unknown"
    payload = {
        "app_name": app_name,
        "window_title": str(window.get("title") or app_name).strip()[:120],
        "elements": elements,
        "user_goal": user_goal.strip(),
    }
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def parse_plan(raw: dict[str, Any] | None) -> Plan | None:
    """Validate a planner response into executable steps (drops malformed steps)."""
    if not isinstance(raw, dict):
        return None
    steps: list[PlanStep] = []
    for item in raw.get("steps") or []:
        if not isinstance(item, dict):
            continue
        action = str(item.get("action") or "").strip().lower()
        target = (str(item.get("target")).strip() or None) if item.get("target") else None
        text = literal_type_text(str(item.get("text"))) if item.get("text") not in (None, "") else None
        keys = (str(item.get("keys")).strip().lower() or None) if item.get("keys") else None
        if action == "click" and not target:
            continue
        if action == "type" and not text:
            continue
        if action == "hotkey" and not keys:
            continue
        if action not in {"click", "type", "hotkey", "enter"}:
            continue
        steps.append(PlanStep(action=action, target=target, text=text, keys=keys))
        if len(steps) >= MAX_PLAN_STEPS:
            break
    if not steps:
        return None
    return Plan(summary=str(raw.get("summary") or "").strip(), steps=steps)


def plan_is_destructive(plan: Plan, find_keyword: Any, destructive_hotkeys: set[str]) -> str | None:
    """Return the reason if any step would be destructive (whole plan is then 2FA-gated)."""
    for step in plan.steps:
        for blob in (step.target, step.text):
            if blob and (kw := find_keyword(blob)):
                return f"destructive_plan_step:{kw}"
        if step.action == "hotkey" and step.keys and step.keys.replace(" ", "") in destructive_hotkeys:
            return f"destructive_plan_hotkey:{step.keys}"
    return None


def looks_multi_step(prompt: str) -> bool:
    return len([part for part in _STEP_SPLIT_RE.split(prompt or "") if part and part.strip()]) >= 2
