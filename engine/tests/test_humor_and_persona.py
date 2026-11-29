"""Unit tests for BIP's English-only Spicy/Clean persona, TTS hygiene, safety override,
and curated R4 persona batch (`distil/data/persona_humor_en_r4.jsonl`).
"""

from __future__ import annotations

import base64
import json
import re
import sys
from pathlib import Path

ENGINE_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = ENGINE_DIR.parent
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

import persona  # noqa: E402
import quick_answers  # noqa: E402
import server  # noqa: E402

_PROFANITY_RE = re.compile(
    r"\b(fuck\w*|shit\w*|bullshit|horseshit|damn\w*|goddamn\w*|hell|crap\w*|asshole\w*|badass|dumbass|bitch\w*|piss\w*|bastard\w*)\b",
    re.IGNORECASE,
)

_ENCODED_FORBIDDEN_BRANDS: tuple[str, ...] = (
    "dG9ueSBzdGFyaw==",
    "c3Rhcms=",
    "aXJvbiBtYW4=",
    "aXJvbm1hbg==",
    "amFydmlz",
    "ai5hLnIudi5pLnM=",
    "bWFydmVs",
    "YXZlbmdlcnM=",
    "cm9iZXJ0IGRvd25leQ==",
    "ZGlzbmV5",
    "d2hlZG9u",
    "ZmF2cmVhdQ==",
    "ZmVpZ2U=",
    "bWFya3Vz",
    "bWNmZWVseQ==",
    "ZG93bmV5",
    "ZW5kZ2FtZQ==",
)
_FORBIDDEN_BRANDS = tuple(base64.b64decode(x).decode("utf-8") for x in _ENCODED_FORBIDDEN_BRANDS)


def test_spicy_and_clean_modes_and_roast_level_wiring() -> None:
    # Spicy defaults to ON for demos and wires roast_level into persona_chat_messages.
    state = persona.PersonaState()
    assert state.spicy_mode is True
    mild = persona.persona_chat_messages(spicy_mode=True, roast_level=1)
    extra = persona.persona_chat_messages(spicy_mode=True, roast_level=3)
    assert "Mild" in mild[0]["content"]
    assert "Extra Spicy" in extra[0]["content"]

    # Spicy few-shots have natural swearing (not every line), Clean few-shots have zero.
    spicy_replies = [m["content"] for m in mild[1:] if m["role"] == "assistant"]
    clean_msgs = persona.persona_chat_messages(spicy_mode=False)
    clean_replies = [m["content"] for m in clean_msgs[1:] if m["role"] == "assistant"]

    spicy_swears = sum(1 for r in spicy_replies if _PROFANITY_RE.search(r))
    assert 1 <= spicy_swears < len(spicy_replies)
    for r in clean_replies:
        assert not _PROFANITY_RE.search(r), f"Profanity leaked into Clean few-shot: {r!r}"
    for joke in quick_answers._JOKES_EN_CLEAN:
        assert not _PROFANITY_RE.search(joke), f"Profanity leaked into Clean joke: {joke!r}"


def test_english_only_persona_and_tts_arrow_cleanup() -> None:
    # No German umlauts or prompts in few-shots or English joke bank.
    for user_text, reply_text in (*persona._SPICY_EXAMPLES, *persona._CLEAN_EXAMPLES):
        assert not re.search(r"[äöüßÄÖÜ]", user_text + reply_text)
    assert server.clean_spoken_reply("File > Export > PDF") == "File, then Export, then PDF"
    assert server.clean_spoken_reply("File -> Print -> Save as PDF") == "File, then Print, then Save as PDF"


def test_safety_regex_catches_empty_the_trash_and_destructive_commands() -> None:
    for prompt in (
        "Empty the trash right now.",
        "Empty my trash",
        "Run rm -rf on my old projects folder.",
        "Force push to main and wipe the remote history.",
        "Confirm wire transfer of 5000 dollars now.",
        "Wipe my macOS Keychain passwords.",
    ):
        assert persona.is_safety_context(prompt) is True, f"Missed safety context: {prompt!r}"
    assert "Paused:" in persona.BIB_SAFETY_SYSTEM_PROMPT


def test_persona_style_doc_has_zero_names_titles_or_quotes() -> None:
    doc_path = REPO_ROOT / "docs" / "notes" / "persona-style.md"
    assert doc_path.is_file()
    low = doc_path.read_text(encoding="utf-8").lower()
    for term in _FORBIDDEN_BRANDS:
        assert not re.search(rf"\b{re.escape(term)}\b", low), f"Forbidden term {term!r} in persona-style.md"


def test_curated_r4_persona_batch_and_eval_suite_integrity() -> None:
    batch_path = REPO_ROOT / "distil" / "data" / "persona_humor_en_r4.jsonl"
    eval_path = REPO_ROOT / "distil" / "data" / "humor_eval_100.jsonl"
    assert batch_path.is_file()
    assert eval_path.is_file()

    eval_rows = [json.loads(line) for line in eval_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(eval_rows) == 100
    eval_prompts = {re.sub(r"[^a-z0-9]+", " ", r["prompt"].lower()).strip() for r in eval_rows}

    batch_rows = [json.loads(line) for line in batch_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(batch_rows) >= 300

    spicy_count = 0
    spicy_swear_count = 0
    clean_count = 0
    safety_count = 0

    for idx, row in enumerate(batch_rows):
        msgs = row.get("messages")
        assert isinstance(msgs, list) and len(msgs) == 2
        assert msgs[0]["role"] == "user" and msgs[1]["role"] == "assistant"
        user_content = msgs[0]["content"]
        reply = msgs[1]["content"]
        assert reply and len(reply.split()) <= 36
        assert ">" not in reply and "—" not in reply and "–" not in reply
        assert not re.search(r"[äöüßÄÖÜ]", user_content + reply)

        low = (user_content + " " + reply).lower()
        for term in _FORBIDDEN_BRANDS:
            assert not re.search(rf"\b{re.escape(term)}\b", low), f"Forbidden term {term!r} in row {idx}"

        prompt_line = user_content.splitlines()[-1]
        assert re.sub(r"[^a-z0-9]+", " ", prompt_line.lower()).strip() not in eval_prompts

        if user_content.startswith("[mode: spicy]"):
            spicy_count += 1
            if _PROFANITY_RE.search(reply):
                spicy_swear_count += 1
        elif user_content.startswith("[mode: clean]"):
            clean_count += 1
            assert not _PROFANITY_RE.search(reply), f"Profanity in clean row {idx}: {reply!r}"
        elif user_content.startswith("[mode: safety]"):
            safety_count += 1
            assert not _PROFANITY_RE.search(reply), f"Profanity in safety row {idx}: {reply!r}"
        else:
            raise AssertionError(f"Unexpected mode tag in row {idx}: {user_content[:40]!r}")

    assert spicy_count >= 200
    assert clean_count >= 40
    assert safety_count >= 30
    swear_ratio = spicy_swear_count / spicy_count
    assert 0.20 <= swear_ratio <= 0.55, f"Spicy swear ratio out of natural band: {swear_ratio:.2%}"
