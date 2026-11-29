"""EntityResolver must fix typos without collapsing names onto unrelated short apps.

Regression cases from the headless routing oracle (tools/bip_brain_oracle.py, tester 47175, 29.11):
  * "open whatsapp" became "open App" (WRatio substring credit to an app literally named "App" on mbp),
    so Bip opened a random app and acked success.
  * "open linekdin" stayed untouched, so the 2B model guessed open_app "Line" and failed.
"""

from __future__ import annotations

import pytest

from core.voice import EntityResolver

# The real installed-app names on the demo MacBook Pro that caused the collisions, plus the usual apps.
MBP_APPS = [
    "App", "App Store", "Apps", "Happier", "Google Chrome", "Safari", "Slack", "Spotify", "Telegram", "Notes",
    "Finder", "Mail", "Calculator", "System Settings", "Photo Booth", "Preview", "Visual Studio Code",
]


@pytest.fixture()
def resolver() -> EntityResolver:
    return EntityResolver(apps=MBP_APPS)


@pytest.mark.parametrize(
    ("said", "expected"),
    [
        ("open whatsapp", "open WhatsApp"),  # web service name, never the app called "App"
        ("open linekdin", "open LinkedIn"),
        ("open youtub", "open YouTube"),
        ("open gmial", "open Gmail"),
        ("open chrome", "open Google Chrome"),  # a shorter spoken name may still expand
        ("bip open spotfy", "bip open Spotify"),
        ("open telegarm", "open Telegram"),
        ("open slak", "open Slack"),
        ("open notes", "open Notes"),
    ],
)
def test_app_and_web_typos(resolver: EntityResolver, said: str, expected: str) -> None:
    assert resolver.resolve_command(said).resolved_text == expected


@pytest.mark.parametrize("said", ["open linkedin in browser", "open youtube", "open gmail and read my last email"])
def test_exact_web_services_untouched(resolver: EntityResolver, said: str) -> None:
    assert resolver.resolve_command(said).resolved_text == said


def test_installed_app_beats_web_service() -> None:
    r = EntityResolver(apps=[*MBP_APPS, "WhatsApp"])
    assert r.resolve_command("open whatsap").resolved_text == "open WhatsApp"
    hit = r.match_entity("whatsap", categories=("app",))
    assert hit is not None and hit.category == "app"


@pytest.mark.parametrize("word", ["line", "app", "it", "maps"])
def test_short_or_generic_words_do_not_become_web_services(word: str) -> None:
    assert EntityResolver.match_web_service(word) is None


def test_longer_spoken_name_never_collapses_to_substring_app(resolver: EntityResolver) -> None:
    assert resolver.match_entity("whatsapp", categories=("app",)) is None


@pytest.mark.parametrize(
    "said",
    [
        "press enter",  # was "press Print Center" -> the model pressed Cmd+P (oracle M20, R1)
        "hit enter",
        "type github.com and press enter",  # was typed as "github.com and press Print Center" (M38)
        "type hello and press return",
        "press escape",
        "press esc",
        "press space",
        "press backspace",
        "press page down",
    ],
)
def test_key_names_are_never_rewritten_to_apps(said: str) -> None:
    # "Print Center" and "Control Center" are real mbp apps that fuzzy-match key names.
    r = EntityResolver(apps=[*MBP_APPS, "Print Center", "Control Center", "Screen Sharing", "Escape Room"])
    assert r.resolve_command(said).resolved_text == said


def test_open_control_center_still_resolves() -> None:
    r = EntityResolver(apps=[*MBP_APPS, "Control Center"])
    assert r.resolve_command("open control center").resolved_text == "open Control Center"


# Real app names on the demo MacBook Pro that common words used to collapse onto (oracle 08:24, chains.json CHAIN-F).
MBP_LOOKALIKES = [*MBP_APPS, "Phone", "News", "Home", "Font Book", "Print Center", "TextEdit", "FaceTime"]


@pytest.mark.parametrize(
    "said",
    [
        "close both",  # was "close Photo Booth": CHAIN-F "close both" quit the wrong app behind a confirm
        "quit both",
        "close one",  # was Phone
        "open new",  # was News
        "close ones",  # was News
        "close some",  # was Home
        "close more",  # was App Store
        "close things",  # was System Settings
        "switch to front",  # was Font Book
        "in center",  # was Print Center
        "close all",
        "close them",
        "close the other one",
        "close the last one",
    ],
)
def test_quantifiers_and_references_are_never_rewritten_to_apps(said: str) -> None:
    r = EntityResolver(apps=MBP_LOOKALIKES)
    assert r.resolve_command(said).resolved_text == said


@pytest.mark.parametrize(
    ("said", "expected"),
    [
        ("open chrome", "open Google Chrome"),  # one spoken word = one word of the name
        ("open photobooth", "open Photo Booth"),  # the name written together
        ("open photo booth", "open Photo Booth"),
        ("open home", "open Home"),  # an exact app name stays an app
        ("open phone", "open Phone"),
        ("open facetime", "open FaceTime"),
        ("open textedit", "open TextEdit"),
        ("open system settings", "open System Settings"),
        ("open font book", "open Font Book"),
    ],
)
def test_real_app_names_still_resolve(said: str, expected: str) -> None:
    assert EntityResolver(apps=MBP_LOOKALIKES).resolve_command(said).resolved_text == expected


@pytest.mark.parametrize(("word", "app"), [("both", "Photo Booth"), ("front", "Font Book"), ("more", "App Store")])
def test_single_word_needs_a_whole_word_of_a_multiword_name(word: str, app: str) -> None:
    r = EntityResolver(apps=[app])
    assert r.match_entity(word, categories=("app",)) is None



@pytest.mark.parametrize(
    "text",
    ["Open Spotify and Play ACDC Back in Black", "play back in black on spotify", "search for back in black"],
)
def test_play_and_search_queries_are_never_rewritten_to_app_names(text: str) -> None:
    from core.voice import EntityResolver

    res = EntityResolver(apps=["Slack", "Spotify", "Notes"]).resolve_command(text)
    assert "Slack" not in res.resolved_text
    assert "lack" in res.resolved_text.lower()


def test_app_mishearings_still_resolve_outside_play_queries() -> None:
    from core.voice import EntityResolver

    r = EntityResolver(apps=["Slack", "Spotify", "Notes"])
    assert r.resolve_command("open slag").resolved_text == "open Slack"
    assert r.resolve_command("type hello in notes").resolved_text == "type hello in Notes"
