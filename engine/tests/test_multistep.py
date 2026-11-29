"""Multi-step plan parsing: malformed steps are dropped and type text is kept literal."""

from __future__ import annotations

import sys
from pathlib import Path

ENGINE_DIR = Path(__file__).resolve().parents[1]
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

import multistep  # noqa: E402


def test_parse_plan_keeps_literal_text_and_drops_broken_steps() -> None:
    plan = multistep.parse_plan(
        {
            "summary": "New tab with apple.com.",
            "steps": [
                {"action": "click", "target": "Neuer Tab", "text": None, "keys": None},
                {"action": "type", "target": None, "text": "Type 'apple.com' into the address field", "keys": None},
                {"action": "click", "target": None, "text": None, "keys": None},
                {"action": "enter", "target": None, "text": None, "keys": None},
            ],
        }
    )
    assert plan is not None
    assert [step.action for step in plan.steps] == ["click", "type", "enter"]
    assert plan.steps[1].text == "apple.com"
    assert plan.describe() == "click Neuer Tab, then type 'apple.com', then press Return"


def test_destructive_steps_gate_the_whole_plan() -> None:
    plan = multistep.parse_plan({"summary": "", "steps": [{"action": "hotkey", "target": None, "text": None, "keys": "cmd+backspace"}]})
    assert plan is not None
    assert multistep.plan_is_destructive(plan, lambda _text: None, {"cmd+backspace"}) == "destructive_plan_hotkey:cmd+backspace"
    assert multistep.looks_multi_step("open a new tab and then go to apple.com")
    assert not multistep.looks_multi_step("open Downloads")
