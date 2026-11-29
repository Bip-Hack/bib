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
