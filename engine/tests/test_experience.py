"""Experience-layer tests: turn intent, target grounding, exact quick answers, persona output."""

from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

import pytest

ENGINE_DIR = Path(__file__).resolve().parents[1]
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

import grounding  # noqa: E402
import intent  # noqa: E402
import persona  # noqa: E402
import quick_answers  # noqa: E402

FINDER_ELEMENTS = [
    {"id": 6, "role": "AXButton", "title": "Teilen"},
    {"id": 9, "role": "AXButton", "title": "Suchen"},
    {"id": 13, "role": "AXRow", "title": "Programme"},
    {"id": 14, "role": "AXRow", "title": "Schreibtisch"},
    {"id": 15, "role": "AXRow", "title": "Dokumente"},
    {"id": 16, "role": "AXRow", "title": "Downloads"},
    {"id": 49, "role": "AXRow", "title": "Applications"},
    {"id": 54, "role": "AXRow", "title": "Downloads"},
]


@pytest.mark.parametrize(
    ("transcript", "kind"),
    [
        ("Hey big.", "chat"),
        ("Tell me a joke", "chat"),
        ("Roast my desktop.", "chat"),
        ("What is 17 times 23?", "chat"),
        ("Open applications.", "action"),
        ("Hey Bib, open Bluetooth", "action"),
        ("Empty the trash.", "action"),
        ("where is my Documents folder?", "action"),
        ("How do I turn on Bluetooth?", "teach"),
        ("click it", "clarify"),
        ("Open that thing", "clarify"),
        ("click the button", "clarify"),
        ("undo that", "undo"),
    ],
)
def test_classify_turn_kinds(transcript: str, kind: str) -> None:
    assert intent.classify_turn(transcript).kind == kind


def test_approval_replies_only_count_with_a_pending_action() -> None:
    assert intent.classify_turn("yes do it", has_pending_action=True).kind == "approve"
    assert intent.classify_turn("no, cancel that", has_pending_action=True).kind == "reject"
    assert intent.classify_turn("yes do it", has_pending_action=False).kind == "chat"


def test_wake_name_mishears_are_stripped_and_greetings_fixed() -> None:
    assert intent.strip_wake_name("Hey big, open Downloads") == "open Downloads"
    assert intent.normalize_greeting("Hey big.") == "Hey BIP."
    assert intent.normalize_greeting("Hey Bib.") == "Hey BIP."
    assert intent.classify_turn("BIP open Safari").prompt == "open Safari"
    assert intent.classify_turn("Bib open Safari").prompt == "open Safari"


def test_language_and_screen_context_detection() -> None:
    assert intent.detect_language("Erzähl mir einen Witz") == "de"
    assert intent.detect_language("Who won the World Cup 2014?") == "en"
    assert intent.needs_screen_context("Roast my desktop")
    assert not intent.needs_screen_context("Tell me a joke")


def test_grounding_fills_missing_target_and_maps_english_to_german_titles() -> None:
    result = grounding.ground_decision(
        {"action": "click", "target_id": None, "risk": "safe"}, "where is my Documents folder?", FINDER_ELEMENTS
    )
    assert result.status == "filled"
    assert result.decision["target_id"] == 15
    # "where is" keeps pointing instead of turning into a click.
    point = grounding.ground_decision(
        {"action": "point", "target_id": None, "risk": "safe"}, "where is my Documents folder?", FINDER_ELEMENTS
    )
    assert point.decision["action"] == "point"


def test_grounding_repairs_wrong_neighbour_and_prefers_first_exact_alias() -> None:
    repaired = grounding.ground_decision(
        {"action": "click", "target_id": 15, "risk": "safe"}, "open the Downloads folder", FINDER_ELEMENTS
    )
    assert repaired.status == "repaired"
    assert repaired.decision["target_id"] == 16
    alias = grounding.ground_decision(
        {"action": "click", "target_id": None, "risk": "safe"}, "Open applications", FINDER_ELEMENTS
    )
    assert alias.decision["target_id"] == 13


def test_grounding_keeps_agreeing_model_and_never_touches_2fa() -> None:
    agreed = grounding.ground_decision({"action": "click", "target_id": 16, "risk": "safe"}, "open Downloads", FINDER_ELEMENTS)
    assert agreed.status == "agreed"
    gated = {"action": "confirm_2fa", "target_id": None, "risk": "high_2fa"}
    assert grounding.ground_decision(gated, "delete Downloads", FINDER_ELEMENTS).status == "untouched"


def test_grounding_asks_when_several_partial_matches_tie() -> None:
    elements = [
        {"id": 3, "role": "AXRow", "title": "Report Q1 final.pdf"},
        {"id": 4, "role": "AXRow", "title": "Report Q2 final.pdf"},
    ]
    result = grounding.ground_decision({"action": "click", "target_id": None, "risk": "safe"}, "open the report", elements)
    assert result.status == "clarify"
    assert len(result.options) == 2


def test_labels_match_tolerates_truncation_but_flags_mishits() -> None:
    assert grounding.labels_match("Downloads", "Downloads")
    assert grounding.labels_match("Bluetooth", None)
    assert grounding.labels_match("Neuer Tab", "Neuer Tab (Cmd+T)")
    assert not grounding.labels_match("Downloads", "Papierkorb")


def test_quick_math_is_exact() -> None:
    assert "391" in (quick_answers.try_math("What is 17 times 23?") or "")
    assert "4,096" in (quick_answers.try_math("what's 2 to the power of 12") or "")
    assert "15" in (quick_answers.try_math("what is 10 percent of 150") or "")
    assert quick_answers.try_math("What is the capital of France?") is None
    assert quick_answers.try_math("What is love") is None


def test_clock_and_offline_live_data_never_hallucinate() -> None:
    now = datetime(2026, 11, 28, 22, 5)
    assert "10:05 PM" in (quick_answers.try_clock("what time is it", now=now) or "")
    assert "22:05" in (quick_answers.try_clock("wie spät ist es", now=now) or "")
    reply = quick_answers.quick_answer("What's the weather in Berlin right now?", online_research=False)
    assert reply is not None and reply[1] == "offline_live_data"
    assert "offline" in reply[0].lower()
    assert quick_answers.quick_answer("What's the weather in Berlin right now?", online_research=True) is None


def test_persona_messages_are_static_and_clean_mode_has_no_profanity() -> None:
    spicy = persona.persona_chat_messages(spicy_mode=True)
    clean = persona.persona_chat_messages(spicy_mode=False)
    assert spicy == persona.persona_chat_messages(spicy_mode=True)
    assert spicy[0]["role"] == "system" and len(spicy) > 3
    clean_text = " ".join(m["content"] for m in clean[1:]).lower()
    for swear in ("damn", "hell ", "crap", "shit"):
        assert swear not in clean_text
    assert persona.persona_chat_messages(safety_override=True) == [
        {"role": "system", "content": persona.BIB_SAFETY_SYSTEM_PROMPT}
    ]


def test_spoken_action_templates_are_short_and_honest() -> None:
    assert persona.render_action_done_speech("click", "Bluetooth", seed=0) == "Bluetooth, done."
    assert persona.render_action_done_speech("click", "", seed=0) == "Done."
    assert "Downloads" in persona.render_mishit_speech("Downloads", "Papierkorb")
    question = persona.render_clarify_question(["Teilen", "Suchen"], spicy_mode=False)
    assert question.endswith("?") and "Teilen" in question


def test_direct_decision_skips_the_model_only_for_exact_short_commands() -> None:
    assert grounding.direct_decision("Open applications.", FINDER_ELEMENTS)["target_id"] == 13
    assert grounding.direct_decision("where is my Documents folder?", FINDER_ELEMENTS)["action"] == "point"
    assert grounding.direct_decision("open Downloads and then sort it by date please", FINDER_ELEMENTS) is None
    assert grounding.direct_decision("open the quarterly report", FINDER_ELEMENTS) is None


def test_type_grounding_never_types_into_buttons_or_rows() -> None:
    elements = [*FINDER_ELEMENTS, {"id": 30, "role": "AXTextField", "title": "Intelligentes Suchfeld"}]
    retargeted = grounding.ground_decision({"action": "type", "target_id": 16, "text": "x", "risk": "safe"}, "type x", elements)
    assert retargeted.decision["target_id"] == 30
    search = grounding.ground_decision({"action": "type", "target_id": 16, "text": "x", "risk": "safe"}, "search for x", FINDER_ELEMENTS)
    assert search.status == "needs_search_field" and search.options == ["Suchen"]


def test_browser_search_only_in_browsers() -> None:
    safari = [{"id": 16, "role": "AXTextField", "title": "Intelligentes Suchfeld"}]
    decision = grounding.browser_search_decision("go to apple.com", "Safari", safari)
    assert decision is not None and decision["text"] == "apple.com\n"
    assert grounding.browser_search_decision("open a new tab", "Safari", safari) is None
    assert grounding.browser_search_decision("search for invoices", "Finder", safari) is None


def test_standard_command_buttons_map_to_shortcuts_only_in_their_app() -> None:
    assert grounding.command_shortcut("Safari", "Neuer Tab") == "cmd+t"
    assert grounding.command_shortcut("Notizen", "Neue Notiz") == "cmd+n"
    assert grounding.command_shortcut("Finder", "Suchen") == "cmd+f"
    assert grounding.command_shortcut("Mail", "Suchen") is None
    assert grounding.command_shortcut("Safari", "Downloads") is None


def test_teach_entry_points_cover_tasks_whose_control_is_not_visible_yet() -> None:
    safari = [{"id": 4, "role": "AXButton", "title": "Teilen"}, {"id": 9, "role": "AXTextField", "title": "Intelligentes Suchfeld"}]
    assert [el["id"] for el in grounding.task_entry_candidates("walk me through adding a bookmark", safari)] == [4]
    assert grounding.task_entry_candidates("tell me a joke", safari) == []
