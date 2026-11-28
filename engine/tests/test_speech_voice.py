"""Spoken-line quality: TTS normalizer, sentence chunker pacing, and line rotation."""

from __future__ import annotations

import random
import re
import string
import sys
from pathlib import Path

import pytest

ENGINE_DIR = Path(__file__).resolve().parents[1]
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

import persona  # noqa: E402
import server  # noqa: E402
import speech_lines  # noqa: E402
from speech_lines import LINES, SAFETY, LineRotator, join_spoken_list, say  # noqa: E402
from speech_text import (  # noqa: E402
    normalize_for_speech,
    number_to_words,
    ordinal_to_words,
    spoken_shortcut,
    trim_to_sentences,
)
from teach import TeachStep, build_step_narration_sentences, spoken_goal  # noqa: E402
from telemetry import TelemetryStore  # noqa: E402
from voice import SentenceChunker, _clean_text_for_tts  # noqa: E402

# ---------------------------------------------------------------------------
# Normalizer
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "spoken"),
    [
        ("First audio in 320 ms.", "First audio in three hundred twenty milliseconds."),
        ("Done in 1 ms", "Done in one millisecond"),
        ("Median 1.5s, saved ~45s.", "Median one point five seconds, saved about forty-five seconds."),
        ("Bib saved you 1.3 min today", "Bib saved you one point three minutes today"),
        ("Press ⌘⇧N for a new window.", "Press Command Shift N for a new window."),
        ("Hit cmd+shift+n now.", "Hit Command Shift N now."),
        ("Use Ctrl + C to copy.", "Use Control C to copy."),
        ("2FA is required.", "two F A is required."),
        ("chDB answers on macOS via the AX tree.", "C H D B answers on Mac O S via the A X tree."),
        ("See https://docs.python.org/3/library/re.html for more.", "See docs dot python dot org for more."),
        ("Open http://127.0.0.1:8765/health now.", "Open localhost now."),
        ("Saved to ~/Downloads/report.pdf", "Saved to report dot P D F"),
        ("**Done!** 🎉 Open `Settings`.", "Done! Open Settings."),
        ("File → Export as PDF", "File, then Export as P D F"),
        ("It's 20% faster and costs $5.", "It's twenty percent faster and costs five dollars."),
        ("About 1,250 files.", "About one thousand two hundred fifty files."),
        ("Released in 2026.", "Released in twenty twenty-six."),
        ("Meet at 10:30 or 9:05.", "Meet at ten thirty or nine oh five."),
        ("Pointing to 'Share'.", "Pointing to Share."),
        ("The 21st try.", "The twenty-first try."),
        ("3.5x faster on an M1.", "three point five times faster on an M one."),
        ("- First\n- Second", "First. Second"),
    ],
)
def test_normalize_for_speech_reads_naturally(raw: str, spoken: str) -> None:
    assert normalize_for_speech(raw) == spoken


@pytest.mark.parametrize(
    "raw",
    [
        "First audio in 320 ms, p50 is 1.5s.",
        "Press ⌘⇧N or cmd+s, then visit github.com/foo.",
        "Saved to /Users/me/Final_v9_REAL.key at 10:30 in 2026 (3×).",
        "Qwen3.5-2B: 120 tok/s, 32 GB, 10k tokens, code 007, version 1.2.3.",
    ],
)
def test_normalize_for_speech_is_idempotent_and_digit_free(raw: str) -> None:
    once = normalize_for_speech(raw)
    assert normalize_for_speech(once) == once
    assert not re.search(r"\d", once)
    assert "http" not in once and "/" not in once


def test_normalizer_never_reads_raw_urls_or_paths() -> None:
    spoken = normalize_for_speech("Docs at https://example.com/a/b?x=1 and C:\\Users\\me\\notes.txt")
    assert "example dot com" in spoken
    assert "notes dot text" in spoken
    for leftover in ("https", "://", "?x", "\\", "Users"):
        assert leftover not in spoken


def test_spoken_shortcut() -> None:
    assert spoken_shortcut("cmd+shift+n") == "Command Shift N"
    assert spoken_shortcut("⌘⇧N") == "Command Shift N"
    assert spoken_shortcut("command+option+esc") == "Command Option Escape"
    assert spoken_shortcut("F5") == "F5"


def test_number_and_ordinal_words() -> None:
    assert number_to_words(0) == "zero"
    assert number_to_words(42) == "forty-two"
    assert number_to_words(1203) == "one thousand two hundred three"
    assert number_to_words(2_000_017) == "two million seventeen"
    assert ordinal_to_words(1) == "first"
    assert ordinal_to_words(12) == "twelfth"
    assert ordinal_to_words(40) == "fortieth"
    assert ordinal_to_words(103) == "one hundred third"


def test_trim_to_sentences_keeps_two_and_respects_abbreviations() -> None:
    assert trim_to_sentences("Damn, 47 tabs? That's a lot. You're a mess, champ.") == "Damn, 47 tabs? That's a lot."
    assert trim_to_sentences("Ask Dr. Smith. He knows. Third one.") == "Ask Dr. Smith. He knows."
    assert trim_to_sentences("Line one.\nLine two! Line three?") == "Line one. Line two!"
    assert trim_to_sentences("No terminator at all") == "No terminator at all"


def test_tts_entry_point_uses_normalizer() -> None:
    assert _clean_text_for_tts("Ready in 320 ms") == "Ready in three hundred twenty milliseconds"


# ---------------------------------------------------------------------------
# Sentence chunker pacing
# ---------------------------------------------------------------------------


def _run_chunker(tokens: list[str], **kwargs: int) -> list[str]:
    chunker = SentenceChunker(**kwargs)
    emitted: list[str] = []
    for tok in tokens:
        emitted.extend(chunker.feed(tok))
    emitted.extend(chunker.flush())
    return emitted


def test_first_clause_breaks_early_for_fast_first_audio() -> None:
    chunker = SentenceChunker()
    assert chunker.feed("Open Finder from the Dock,") == []  # comma not yet confirmed by whitespace
    assert chunker.feed(" then") == ["Open Finder from the Dock,"]


def test_first_clause_needs_a_few_words() -> None:
    # "Sure," alone is too short to speak by itself; wait for the sentence.
    assert _run_chunker(["Sure,", " I can do", " that now."]) == ["Sure, I can do that now."]


def test_run_on_first_sentence_splits_before_conjunction() -> None:
    tokens = "Open the File menu at the top left of the window and choose Export as PDF".split(" ")
    emitted = _run_chunker([t + " " for t in tokens])
    assert emitted[0] == "Open the File menu at the top left of the window"
    assert emitted[1].startswith("and choose Export")


def test_chunker_never_cuts_numbers_or_words() -> None:
    emitted = _run_chunker(["It took 1", ",250 ms and", " 3", ".5 seconds total. Done", " now."])
    joined = " ".join(emitted)
    assert "1,250" in joined and "3.5" in joined
    for chunk in emitted:
        assert not chunk.endswith(("1", "3", ","))


def test_short_trailing_fragment_merges_into_held_sentence() -> None:
    emitted = _run_chunker(["Done!", " Saved it.", " Ok"])
    assert emitted == ["Done!", "Saved it. Ok"]


def test_short_middle_sentence_merges_forward() -> None:
    emitted = _run_chunker(["Opening Finder for you.", " Got it.", " Now pick the Downloads folder."])
    assert emitted == ["Opening Finder for you.", "Got it. Now pick the Downloads folder."]


def test_flush_keeps_tail_and_resets_state() -> None:
    chunker = SentenceChunker()
    assert chunker.feed("Hi there friend, how are you doing today") == ["Hi there friend,"]
    assert chunker.flush() == ["how are you doing today"]
    assert chunker.flush() == []


# ---------------------------------------------------------------------------
# Line rotation and templates
# ---------------------------------------------------------------------------


def test_rotation_never_repeats_twice_in_a_row() -> None:
    rotator = LineRotator(random.Random(7))
    pool = LINES["point"]["spicy"]
    picks = [rotator.pick("point.spicy", pool) for _ in range(60)]
    assert all(a != b for a, b in zip(picks, picks[1:]))
    assert set(picks) == set(pool)


@pytest.mark.parametrize("spicy", [True, False])
def test_say_never_repeats_for_any_key(spicy: bool) -> None:
    fields = {name: "Save" for name in ("label", "snippet", "keys", "direction", "query", "error", "title", "goal", "apps", "items", "saved", "actions", "top_app")}
    for key in LINES:
        lines = [say(key, spicy=spicy, **fields) for _ in range(12)]
        assert all(a != b for a, b in zip(lines, lines[1:])) or len(set(speech_lines.pool_for(key, spicy=spicy)[1])) == 1


def test_every_template_is_short_and_uses_known_placeholders() -> None:
    allowed = {"label", "snippet", "keys", "direction", "query", "error", "title", "goal", "apps", "items", "saved", "actions", "top_app"}
    for key, tones in LINES.items():
        for tone, pool in tones.items():
            assert len(pool) >= 2 or tone == SAFETY, key
            for template in pool:
                names = {f for _, f, _, _ in string.Formatter().parse(template) if f}
                assert names <= allowed, (key, template)
                assert len(template.split()) <= 16, (key, template)
                assert "  " not in template and not template.startswith(" ")
                assert template[-1] in ".?!", (key, template)


def test_lines_have_no_swearing_and_safety_lines_have_no_jokes() -> None:
    banned = re.compile(r"\b(?:damn|hell|crap|shit|haha|lol|ooh|yay)\b")
    for key, tones in LINES.items():
        for tone, pool in tones.items():
            for template in pool:
                lower = template.lower()
                assert not banned.search(lower), (key, template)
                if tone == SAFETY:
                    assert "!" not in template, (key, template)
                    assert not any(w in lower for w in ("champ", "chief", "boss", "genius", "relax")), template


def test_safety_hold_lines_are_unambiguous() -> None:
    for _ in range(6):
        line = persona.render_safety_confirmation_speech("Delete All")
        assert line.startswith("Safety hold.")
        assert "Delete All" in line and "confirm" in line.lower()
    assert "two-factor" in persona.render_safety_confirmation_speech("", "destructive_2fa").lower()
    assert persona.render_safety_confirmation_speech("").startswith("Safety hold.")


def test_join_spoken_list() -> None:
    assert join_spoken_list(["Finder"]) == "Finder"
    assert join_spoken_list(["Finder", "Safari", "Mail"]) == "Finder, Safari and Mail"


def test_decision_templates_lead_with_the_action() -> None:
    speech, mood = server.render_decision_template("point", "Share")
    assert "Share" in speech and mood == "focused"
    speech, _ = server.render_decision_template("click", "Search", spicy=False)
    assert "Search" in speech and "'" not in speech
    speech, _ = server.render_decision_template("hotkey", "", keys="cmd+shift+n")
    assert "Command Shift N" in speech
    speech, _ = server.render_decision_template("type", "Search", text="hello world")
    assert '"hello world"' in speech and '"' not in normalize_for_speech(speech)
    speech, mood = server.render_decision_template("click", "Delete", risk="high_2fa")
    assert speech.startswith("Safety hold.") and mood == "alert"
    assert server.render_decision_template("answer", "")[0] == "Answering locally from screen context."


def test_executed_speech_is_past_tense() -> None:
    assert "Search" in server.render_executed_speech("click", "Search")
    assert server.render_executed_speech("point", "Share") is None
    assert "Command Shift N" in normalize_for_speech(server.render_executed_speech("hotkey", "", keys="cmd+shift+n"))


# ---------------------------------------------------------------------------
# Teach narration and memory answers
# ---------------------------------------------------------------------------


def _step(n: int, title: str) -> TeachStep:
    return TeachStep.model_validate(
        {
            "step": n,
            "target_id": n,
            "title": title,
            "instruction": title,
            "target_label": title.split()[-1],
            "rect": {"x": 10 * n, "y": 10, "w": 40, "h": 20},
        }
    )


def test_teach_narration_lowercases_verbs_and_varies_middles() -> None:
    steps = [_step(1, "Click File"), _step(2, "Choose Export"), _step(3, "Pick PDF"), _step(4, "Click Save")]
    sentences = build_step_narration_sentences(steps, spicy=False)
    assert len(sentences) == 4
    assert "click File" in sentences[0]
    assert "choose Export" in sentences[1] and "pick PDF" in sentences[2]
    # Two middle steps draw from the same pool but never with the same opener.
    assert sentences[1].replace("choose Export", "X") != sentences[2].replace("pick PDF", "X")
    assert "click Save" in sentences[3]
    assert all(s.endswith(".") for s in sentences)


def test_spoken_goal_reads_as_a_verb_phrase() -> None:
    assert spoken_goal("How do I export this document as PDF?") == "export this document as PDF"
    assert spoken_goal("Export the document as PDF") == "export the document as PDF"
    assert spoken_goal("PDF export guide") is None


def test_memory_answers_are_spoken_sentences(tmp_path: Path) -> None:
    store = TelemetryStore(db_dir=tmp_path / "mem", database="plov_test_mem_speech")
    try:
        empty = store.answer_memory_question("How much time did Bib save me today?", spicy=False)
        assert empty is not None
        assert any(word in empty.lower() for word in ("logged", "recorded"))
        for app_name in ("Figma", "Figma", "Safari"):
            store.log_action(
                app_name=app_name,
                prompt="Click Export",
                action="click",
                target_id=1,
                ax_ms=10.0,
                llm_ms=300.0,
                total_ms=320.0,
                model_mode="local",
                ax_backend="plov-ax",
                success=True,
                bytes_sent_cloud=0,
            )
        apps = store.answer_memory_question("Which apps do I need help with most in Bib?")
        assert apps is not None and "Figma" in apps and "×" not in apps and "(" not in apps
        summary = store.answer_memory_question("How much time did Bib save me today?")
        assert summary is not None and "Figma" in summary and "p50" not in summary
        recent = store.answer_memory_question("Show my recent actions")
        assert recent is not None
        assert " in Figma" in recent or " in Safari" in recent
    finally:
        store.close()
