"""v1.0.4 (10:24): Whisper hears "Slack" as "swag" and "VS Code" as "quote code"; Bip must still open the right app.

Two layers: a fixed app vocabulary at the head of Whisper's initial_prompt, and live mishearings in the app-name
resolver (only after an app verb, only when the target is installed and no app has the literal name).
"""

from __future__ import annotations

import pytest

from core import conversation as conv
from core import ui_intents
from core.voice import STT_VOCABULARY, EntityResolver, OfflineSTT, _is_vocab_echo, build_initial_prompt

INSTALLED = ["Slack", "Telegram", "Visual Studio Code", "Google Chrome", "Notes", "Finder", "Safari"]


@pytest.fixture()
def resolver() -> EntityResolver:
    return EntityResolver(apps=INSTALLED)


@pytest.mark.parametrize(
    ("utt", "want"),
    [
        ("open swag", "open Slack"),
        ("Can you open swag", "Can you open Slack"),
        ("can you please open swag", "can you please open Slack"),
        ("open the swag", "open Slack"),
        ("open flack", "open Slack"),
        ("open quote code", "open Visual Studio Code"),
        ("Can you open quote code", "Can you open Visual Studio Code"),
        ("open vs cold", "open Visual Studio Code"),
        ("open telegraph", "open Telegram"),
        ("open tele gram", "open Telegram"),
    ],
)
def test_live_mishearings_open_the_installed_app(resolver: EntityResolver, utt: str, want: str) -> None:
    assert resolver.resolve_command(utt).resolved_text == want


def test_resolve_app_name_feeds_the_lane(resolver: EntityResolver) -> None:
    m = resolver.resolve_app_name("swag")
    assert m is not None and m.resolved == "Slack" and m.score >= 90.0
    ctx = conv.ParseContext(resolve_app=lambda n: (lambda x: x.resolved if x else None)(resolver.resolve_app_name(n)))
    act = conv.parse_segment("can you please open swag", conv.WorkingMemory(), ctx)
    assert act is not None and act.kind == "open_app" and act.args["app"] == "Slack"


def test_a_literal_installed_app_is_never_remapped() -> None:
    r = EntityResolver(apps=["Slack", "Swag"])
    assert r.resolve_command("open swag").resolved_text == "open Swag"


def test_cloud_becomes_claude_only_when_claude_is_installed(resolver: EntityResolver) -> None:
    assert resolver.resolve_command("open cloud").resolved_text == "open cloud"
    assert resolver.resolve_app_name("cloud") is None
    with_claude = EntityResolver(apps=INSTALLED + ["Claude"])
    assert with_claude.resolve_command("open cloud").resolved_text == "open Claude"
    assert with_claude.resolve_command("save it to the cloud").resolved_text == "save it to the cloud"


@pytest.mark.parametrize("utt", ["search for swag", "search youtube for swag", "find swag on this page"])
def test_swag_in_a_search_query_stays_swag(resolver: EntityResolver, utt: str) -> None:
    assert resolver.resolve_command(utt).resolved_text == utt


def test_bare_swag_on_a_search_site_is_still_a_query() -> None:
    assert ui_intents.parse_bare_query("swag") == "swag"


def test_prompt_starts_with_the_vocabulary_short_and_deduped() -> None:
    prompt = build_initial_prompt(apps=["Google Chrome", "Slack", "Figma"])
    vocab = ", ".join(STT_VOCABULARY)
    assert prompt.startswith("Bip macOS commands: " + vocab)
    assert len(vocab.split()) <= 40 and prompt.count("Slack") == 1 and "Google Chrome" not in prompt
    assert prompt.endswith("Figma")
    long = build_initial_prompt(apps=[f"App{i}" for i in range(200)])
    assert len(long.split()) <= 120 and "Claude" in long


def test_vocabulary_echo_on_near_silence_is_dropped() -> None:
    assert _is_vocab_echo("Slack, Telegram, Chrome, Notes, Finder.")
    assert _is_vocab_echo("Bip macOS commands: Slack, Telegram")
    assert not _is_vocab_echo("open Slack")
    assert not _is_vocab_echo("Photo Booth")

    stt = OfflineSTT(vad_fn=lambda _c, _sr: 0.95, transcribe_fn=lambda _a, **_k: {"text": "Slack, Telegram, Chrome, Notes"})
    assert stt.transcribe([0.2] * 16000).text == ""
    seen: dict = {}

    def _fake(_a, **kw):
        seen.update(kw)
        return {"text": "Can you open Slack?"}

    stt2 = OfflineSTT(vad_fn=lambda _c, _sr: 0.95, transcribe_fn=_fake)
    assert stt2.transcribe([0.2] * 16000).text == "Can you open Slack?"
    assert "Slack" in seen["initial_prompt"] and "Claude" in seen["initial_prompt"]
