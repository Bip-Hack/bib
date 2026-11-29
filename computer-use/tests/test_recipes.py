"""Unit tests for Bip's Ghost OS-inspired Deterministic Local Workflow Recipes Engine."""

from __future__ import annotations

import json
import os
import pathlib
import stat
import time
from urllib.parse import parse_qs, urlparse

import pytest

from core.recipes import (
    BUILTIN_RECIPE_NAMES,
    Recipe,
    RecipeMatch,
    RecipeRegistry,
    RecipeStep,
    build_gmail_compose_url,
    default_builtin_recipes,
    describe_step,
    detect_default_editor,
    find_stage_deck,
    is_valid_email,
    validate_recipe_name,
)
from core.security import validate_tool_call
from core.tools_schema import TOOL_NAMES

# ---------------------------------------------------------------------------
# Schema, Slug & Built-in Validation
# ---------------------------------------------------------------------------


def test_builtin_recipes_only_use_frozen_bip_tools() -> None:
    builtins = default_builtin_recipes()
    assert {r.name for r in builtins} == BUILTIN_RECIPE_NAMES
    assert len(builtins) == 7
    assert "stage-showtime" in BUILTIN_RECIPE_NAMES
    for recipe in builtins:
        assert recipe.builtin is True
        assert recipe.triggers
        assert recipe.steps
        for step in recipe.steps:
            assert step.tool in TOOL_NAMES


def test_recipe_step_rejects_unknown_tools_and_bad_args() -> None:
    with pytest.raises(ValueError, match="Unknown or forbidden recipe tool"):
        RecipeStep("toggle_dark_mode", {"enabled": True})

    with pytest.raises(ValueError, match="Unknown or forbidden recipe tool"):
        RecipeStep("run_shell", {"cmd": "ls"})

    with pytest.raises(ValueError, match="missing required argument"):
        RecipeStep("open_app", {})

    with pytest.raises(ValueError, match="unexpected argument"):
        RecipeStep("open_app", {"app": "Safari", "extra": 1})

    with pytest.raises(ValueError, match="must be integer"):
        RecipeStep("set_volume", {"level": True})

    with pytest.raises(ValueError, match="not in"):
        RecipeStep("system_toggle", {"setting": "dark_mode", "state": "invalid"})

    with pytest.raises(ValueError, match="requires either 'level' or 'muted'"):
        RecipeStep("set_volume", {})


@pytest.mark.parametrize(
    "valid_slug",
    [
        "a",
        "focus-mode",
        "my_recipe_01",
        "0-start-ok",
        "a" * 48,
    ],
)
def test_validate_recipe_name_accepts_valid_slugs(valid_slug: str) -> None:
    assert validate_recipe_name(valid_slug) == valid_slug


@pytest.mark.parametrize(
    "bad_slug",
    [
        "",
        "Focus-Mode",
        "-leading-dash",
        "_leading_underscore",
        "has space",
        "../escape",
        "sub/dir",
        "a\\b",
        "bad.json",
        "a" * 49,
        "null\x00byte",
    ],
)
def test_validate_recipe_name_rejects_invalid_slugs(bad_slug: str) -> None:
    with pytest.raises(ValueError):
        validate_recipe_name(bad_slug)


def test_recipe_roundtrip_and_tuple_step_coercion() -> None:
    recipe = Recipe(
        name="standup-flow",
        description="Open Calendar and Slack for standup.",
        triggers=["morning standup", "start standup"],
        steps=[
            ("open_app", {"app": "Calendar"}),
            RecipeStep("open_app", {"app": "Slack"}),
        ],  # type: ignore[arg-type]
        spoken_ack="Opening Calendar and Slack.",
    )
    payload = recipe.to_dict()
    restored = Recipe.from_dict(payload)
    assert restored == recipe
    assert restored.steps[0].args == {"app": "Calendar"}
    assert restored.steps[0].as_tuple() == ("open_app", {"app": "Calendar"})

    # Also accepts "args" alias in JSON.
    alias_payload = {
        "name": "standup-alias",
        "description": "Standup via args key.",
        "triggers": ["standup alias"],
        "steps": [{"tool": "open_app", "args": {"app": "Notes"}}],
    }
    alias_recipe = Recipe.from_dict(alias_payload)
    assert alias_recipe.steps == (RecipeStep("open_app", {"app": "Notes"}),)


# ---------------------------------------------------------------------------
# Built-in Recipe 0: stage-showtime (BIG BERLIN HACK Stage Command #1)
# ---------------------------------------------------------------------------


def test_stage_showtime_exact_quote_and_variants(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BIP_DECK_PATH", raising=False)
    reg = RecipeRegistry(recipes_dir=tmp_path, deck_search_dirs=())  # no deck known -> plain open_app Keynote
    expected_calls = [
        {"tool": "system_toggle", "args": {"setting": "dnd", "state": "on"}},
        {"tool": "open_app", "args": {"app": "Keynote"}},
        {"tool": "arrange_window", "args": {"app": "Keynote", "layout": "left_half"}},
        {"tool": "open_app", "args": {"app": "Notes"}},
        {"tool": "arrange_window", "args": {"app": "Notes", "layout": "right_half"}},
        {"tool": "start_timer", "args": {"duration_sec": 270, "label": "Pitch"}},
    ]

    stage_quote = (
        "I'm on in five. Turn on Do Not Disturb, open the deck, "
        "put Keynote on the left and Notes on the right, "
        "and start a four-and-a-half minute timer"
    )
    for phrase in [
        stage_quote,
        f"Hey Bip, {stage_quote}.",
        "I'm on in five",
        "I'm on in 5",
        "I’m on in five, turn on DND and open the deck",
        "I am on in five minutes, set up stage",
        "stage mode",
        "start stage mode",
        "turn on stage mode",
        "enter stage mode",
        "stage showtime",
        "showtime",
        "do not disturb, open the deck, keynote left, notes right, 4:30 timer",
        "turn on do not disturb, open the deck, put keynote on the left and notes on the right, and start a four-and-a-half minute timer",
        "dnd, keynote left, notes right, 4:30 timer",
        "open the deck, put keynote on the left and notes on the right, start a 4.5 minute timer",
    ]:
        m = reg.match(phrase)
        assert m is not None, f"expected stage-showtime match for {phrase!r}"
        assert m.recipe_name == "stage-showtime"
        assert m.as_tool_calls() == expected_calls
        assert m.elapsed_ms < 1.0
        for step in m.steps:
            assert step.tool in TOOL_NAMES
            assert validate_tool_call(step.tool, step.args).ok is True

    # Must NOT false-trigger on partial or reverse commands.
    for phrase in [
        "turn off stage mode",
        "exit stage mode",
        "leave stage mode",
        "stop stage mode",
        "put keynote on the left and notes on the right",
        "open keynote and notes",
        "turn on do not disturb",
        "turn off do not disturb",
        "turn off do not disturb, open the deck, keynote left, notes right, 4:30 timer",
        "open the deck",
        "set a timer for four-and-a-half minutes",
        "I'm on in ten",
    ]:
        assert reg.match(phrase) is None, f"should not hijack {phrase!r}"


# ---------------------------------------------------------------------------
# Built-in Recipe 1: gmail-compose
# ---------------------------------------------------------------------------


def test_build_gmail_compose_url_rfc3986_encoding_and_validation() -> None:
    url = build_gmail_compose_url(
        "alice.smith+demo@example.com",
        subject="Berlin Pitch & Q4?",
        body="Hi Alice,\nSee you at 2:00 PM! 100% ready.",
    )
    assert url.startswith("https://mail.google.com/mail/?view=cm&fs=1&to=")
    # Strict RFC 3986 percent-encoding uses %20 (never '+') for spaces.
    assert "%20" in url
    assert "Berlin%20Pitch%20%26%20Q4%3F" in url
    assert "alice.smith%2Bdemo%40example.com" in url
    assert "Hi%20Alice%2C%0ASee%20you%20at%202%3A00%20PM%21%20100%25%20ready." in url

    parsed = urlparse(url)
    assert parsed.scheme == "https"
    assert parsed.netloc == "mail.google.com"
    qs = parse_qs(parsed.query)
    assert qs["view"] == ["cm"]
    assert qs["fs"] == ["1"]
    assert qs["to"] == ["alice.smith+demo@example.com"]
    assert qs["su"] == ["Berlin Pitch & Q4?"]
    assert qs["body"] == ["Hi Alice,\nSee you at 2:00 PM! 100% ready."]
    assert validate_tool_call("open_url", {"url": url}).ok is True


@pytest.mark.parametrize(
    "bad_email",
    [
        "",
        "not-an-email",
        "Mom",
        "javascript:alert(1)",
        "javascript:alert(1)@evil.com",
        "data:text/html@evil.com",
        "alice@example.com\r\nBcc:evil@x.com",
        "alice..bob@example.com",
        "alice@localhost",
        "alice @example.com",
        "http://evil.com/@x.com",
    ],
)
def test_gmail_compose_url_rejects_unsafe_or_invalid_emails(bad_email: str) -> None:
    assert is_valid_email(bad_email) is False
    with pytest.raises(ValueError):
        build_gmail_compose_url(bad_email, subject="Hi", body="Test")


def test_gmail_compose_matching_variants(tmp_path: pathlib.Path) -> None:
    reg = RecipeRegistry(recipes_dir=tmp_path)

    m1 = reg.match(
        "Hey Bip, email alice@example.com about Berlin pitch saying see you at 2pm, thanks!"
    )
    assert isinstance(m1, RecipeMatch)
    assert m1.recipe_name == "gmail-compose"
    assert len(m1.steps) == 1
    assert m1.steps[0].tool == "open_url"
    qs1 = parse_qs(urlparse(m1.steps[0].args["url"]).query)
    assert qs1["to"] == ["alice@example.com"]
    assert qs1["su"] == ["Berlin pitch"]
    assert qs1["body"] == ["see you at 2pm, thanks"]

    m2 = reg.match(
        "compose email to bob@acme.io with subject Demo Day and body Ready to rock"
    )
    assert m2 is not None
    assert m2.recipe_name == "gmail-compose"
    qs2 = parse_qs(urlparse(m2.steps[0].args["url"]).query)
    assert qs2["to"] == ["bob@acme.io"]
    assert qs2["su"] == ["Demo Day"]
    assert qs2["body"] == ["Ready to rock"]

    # Subject-only and body-only and recipient-only variants
    m3 = reg.match("draft email to team@startup.dev about Release Notes")
    assert m3 is not None
    qs3 = parse_qs(urlparse(m3.steps[0].args["url"]).query)
    assert qs3["to"] == ["team@startup.dev"]
    assert qs3["su"] == ["Release Notes"]
    assert "body" not in qs3

    m4 = reg.match("write an email to sara@domain.org saying happy birthday")
    assert m4 is not None
    qs4 = parse_qs(urlparse(m4.steps[0].args["url"]).query)
    assert qs4["to"] == ["sara@domain.org"]
    assert "su" not in qs4
    assert qs4["body"] == ["happy birthday"]

    m5 = reg.match("compose email to solo@example.org")
    assert m5 is not None
    qs5 = parse_qs(urlparse(m5.steps[0].args["url"]).query)
    assert qs5["to"] == ["solo@example.org"]


def test_gmail_compose_does_not_hijack_non_emails_or_apple_mail(tmp_path: pathlib.Path) -> None:
    reg = RecipeRegistry(recipes_dir=tmp_path)
    assert reg.match("email Mom about dinner tonight") is None
    assert reg.match("email javascript:alert(1) about test saying hi") is None
    assert reg.match("email javascript:alert(1)@evil.com about test") is None
    assert reg.match("compose email in apple mail to alice@example.com about hi") is None


# ---------------------------------------------------------------------------
# Built-in Recipe 2: gmail-inbox
# ---------------------------------------------------------------------------


def test_gmail_inbox_matches_and_respects_apple_mail_boundaries(tmp_path: pathlib.Path) -> None:
    reg = RecipeRegistry(recipes_dir=tmp_path)
    inbox_calls = [
        {"tool": "open_url", "args": {"url": "https://mail.google.com/mail/u/0/#inbox"}}
    ]

    for phrase in [
        "open gmail",
        "check my gmail",
        "open my email",
        "Hey Bip, please check my gmail!",
        "open my email in chrome",
    ]:
        m = reg.match(phrase)
        assert m is not None, f"expected match for {phrase!r}"
        assert m.recipe_name == "gmail-inbox"
        assert m.as_tool_calls() == inbox_calls
        assert m.variables == {}

    # Read / check last email variants carry follow_up="read_last_email" for the agent loop.
    for phrase in [
        "open gmail and read my last mail",
        "open gmail and check my last email",
        "open gmail and read my last email",
        "open gmail and read the latest email",
        "open gmail, read my last mail",
        "Hey Bip, open gmail and read my last mail please",
        "open gmail in chrome and summarize my latest email",
        "read my last email in gmail",
        "read my last gmail",
        "open my email and read my last mail",
    ]:
        m = reg.match(phrase)
        assert m is not None, f"expected gmail-inbox read follow-up match for {phrase!r}"
        assert m.recipe_name == "gmail-inbox"
        assert m.as_tool_calls() == inbox_calls
        assert m.variables == {"follow_up": "read_last_email"}

    # Must NEVER hijack Apple Mail or destructive/search commands.
    for phrase in [
        "open mail",
        "open mail and read my last mail",
        "open apple mail",
        "open apple mail and read my last email",
        "check apple mail",
        "open my email in apple mail",
        "check email in mail app",
        "open gmail and delete my last email",
        "reply to my last email in gmail",
        "search gmail for invoice",
        "quit gmail",
    ]:
        assert reg.match(phrase) is None, f"should not hijack {phrase!r}"

    # Respects user preference for Apple Mail on generic "open my email",
    # while explicit "open gmail" or "open my email in chrome" still works.
    apple_mail_prefs = {"email": "Apple Mail"}
    assert reg.match("open my email", preferences=apple_mail_prefs) is None
    assert reg.match("open my email and read my last mail", preferences=apple_mail_prefs) is None
    assert reg.match("open gmail", preferences=apple_mail_prefs) is not None
    m_pref_read = reg.match("open gmail and read my last mail", preferences=apple_mail_prefs)
    assert m_pref_read is not None
    assert m_pref_read.variables == {"follow_up": "read_last_email"}
    m_chrome_read = reg.match(
        "open my email in chrome and check my last email", preferences=apple_mail_prefs
    )
    assert m_chrome_read is not None
    assert m_chrome_read.variables == {"follow_up": "read_last_email"}
    assert reg.match("open my email in chrome", preferences=apple_mail_prefs) is not None


# ---------------------------------------------------------------------------
# Built-in Recipe 3: spotify-play
# ---------------------------------------------------------------------------


def test_spotify_play_guarantees_both_steps_and_stays_conservative(tmp_path: pathlib.Path) -> None:
    reg = RecipeRegistry(recipes_dir=tmp_path)
    expected_calls = [
        {"tool": "open_app", "args": {"app": "Spotify"}},
        {"tool": "media_control", "args": {"action": "play"}},
    ]

    for phrase in [
        "open spotify and play",
        "open spotify and play music",
        "open spotify and play lo-fi",
        "open spotify and play jazz",
        "open spotify and play something chill",
        "open spotify and play chill lofi beats",
        "open spotify, play lo-fi",
        "play music on spotify",
        "play something chill on spotify",
        "play lo-fi on spotify",
        "put on something chill on spotify",
        "start spotify",
        "resume spotify",
        "Hey Bip, play some music on Spotify please",
    ]:
        m = reg.match(phrase)
        assert m is not None, f"expected match for {phrase!r}"
        assert m.recipe_name == "spotify-play"
        assert m.as_tool_calls() == expected_calls

    for phrase in [
        "open spotify",
        "launch spotify",
        "pause spotify",
        "stop spotify",
        "quit spotify",
        "next song on spotify",
        "play next song on spotify",
        "play previous track on spotify",
        "open spotify and pause",
        "open spotify and search for jazz",
        "play music on apple music",
        "play lo-fi on apple music",
        "open apple music and play jazz",
        "play music",
    ]:
        assert reg.match(phrase) is None, f"should not hijack {phrase!r}"


# ---------------------------------------------------------------------------
# Built-in Recipe 4: focus-mode
# ---------------------------------------------------------------------------


def test_focus_mode_uses_valid_bip_tools(tmp_path: pathlib.Path) -> None:
    reg = RecipeRegistry(recipes_dir=tmp_path)
    expected_calls = [
        {"tool": "system_toggle", "args": {"setting": "dark_mode", "state": "on"}},
        {"tool": "set_volume", "args": {"muted": True}},
        {"tool": "start_timer", "args": {"duration_sec": 1500, "label": "Focus"}},
    ]

    for phrase in [
        "focus mode",
        "deep work mode",
        "start pomodoro",
        "turn on focus mode",
        "Hey Bip, start a pomodoro timer please",
    ]:
        m = reg.match(phrase)
        assert m is not None, f"expected match for {phrase!r}"
        assert m.recipe_name == "focus-mode"
        assert m.as_tool_calls() == expected_calls
        for step in m.steps:
            assert validate_tool_call(step.tool, step.args).ok is True

    for phrase in [
        "turn off focus mode",
        "exit focus mode",
        "stop pomodoro",
        "set a timer for 25 minutes",
        "turn on dark mode",
    ]:
        assert reg.match(phrase) is None, f"should not hijack {phrase!r}"


# ---------------------------------------------------------------------------
# Built-in Recipe 5: coding-workspace
# ---------------------------------------------------------------------------


def test_coding_workspace_editor_preferences_and_fallback(tmp_path: pathlib.Path) -> None:
    reg = RecipeRegistry(recipes_dir=tmp_path, default_editor="Visual Studio Code")

    m_default = reg.match("coding setup")
    assert m_default is not None
    assert m_default.recipe_name == "coding-workspace"
    assert m_default.as_tool_calls() == [
        {"tool": "open_app", "args": {"app": "Visual Studio Code"}},
        {"tool": "arrange_window", "args": {"layout": "left_half", "app": "Visual Studio Code"}},
        {"tool": "open_app", "args": {"app": "Google Chrome"}},
        {"tool": "arrange_window", "args": {"layout": "right_half", "app": "Google Chrome"}},
    ]

    m_cursor = reg.match("dev workspace", preferences={"editor": "Cursor"})
    assert m_cursor is not None
    assert m_cursor.steps[0].args == {"app": "Cursor"}
    assert m_cursor.steps[1].args == {"layout": "left_half", "app": "Cursor"}
    assert m_cursor.steps[2].args == {"app": "Google Chrome"}
    assert m_cursor.steps[3].args == {"layout": "right_half", "app": "Google Chrome"}

    m_alias = reg.match("work setup", preferences={"code_editor": "vscode"})
    assert m_alias is not None
    assert m_alias.steps[0].args == {"app": "Visual Studio Code"}

    # Test detect_default_editor precedence: VS Code -> Cursor -> Terminal.
    apps_empty = tmp_path / "apps_empty"
    apps_empty.mkdir()
    assert detect_default_editor(apps_empty) == "Terminal"

    apps_cursor = tmp_path / "apps_cursor"
    (apps_cursor / "Cursor.app").mkdir(parents=True)
    assert detect_default_editor(apps_cursor) == "Cursor"

    (apps_cursor / "Visual Studio Code.app").mkdir(parents=True)
    assert detect_default_editor(apps_cursor) == "Visual Studio Code"


# ---------------------------------------------------------------------------
# Built-in Recipe 6: meeting-prep
# ---------------------------------------------------------------------------


def test_meeting_prep_matches_and_stays_conservative(tmp_path: pathlib.Path) -> None:
    reg = RecipeRegistry(recipes_dir=tmp_path)
    expected_calls = [
        {"tool": "open_app", "args": {"app": "Calendar"}},
        {"tool": "set_volume", "args": {"level": 50}},
    ]

    for phrase in [
        "meeting mode",
        "prep for meeting",
        "prepare for my meeting",
        "meeting prep",
        "Hey Bip, enable meeting mode",
    ]:
        m = reg.match(phrase)
        assert m is not None, f"expected match for {phrase!r}"
        assert m.recipe_name == "meeting-prep"
        assert m.as_tool_calls() == expected_calls

    for phrase in [
        "exit meeting mode",
        "create a meeting at 3pm",
        "open calendar",
        "set volume to 50",
    ]:
        assert reg.match(phrase) is None, f"should not hijack {phrase!r}"


# ---------------------------------------------------------------------------
# RecipeRegistry Persistence, Custom Recipes, Corruption & Path Security
# ---------------------------------------------------------------------------


def test_registry_save_reload_match_and_delete(tmp_path: pathlib.Path) -> None:
    reg = RecipeRegistry(recipes_dir=tmp_path)
    assert len(reg.list_recipes()) == 7
    assert reg.list_recipes(include_builtins=False) == []

    custom = Recipe(
        name="repo-quick-open",
        description="Open a GitHub repository in the browser.",
        triggers=("open repo {org} {repo}", "show github {org} {repo}"),
        steps=(
            RecipeStep("open_url", {"url": "https://github.com/{org}/{repo}"}),
        ),
        spoken_ack="Opening {org}/{repo} on GitHub.",
    )
    saved_path = reg.save_recipe(custom)
    assert saved_path == (tmp_path / "repo-quick-open.json").resolve()
    assert saved_path.exists()
    assert stat.S_IMODE(saved_path.stat().st_mode) == 0o600

    # Reload from disk in a fresh registry instance.
    reg2 = RecipeRegistry(recipes_dir=tmp_path)
    assert reg2.load_errors == []
    assert reg2.get_recipe("repo-quick-open") is not None
    assert len(reg2.list_recipes()) == 8

    m = reg2.match("open repo anthropic bip")
    assert m is not None
    assert m.recipe_name == "repo-quick-open"
    assert m.as_tool_calls() == [
        {"tool": "open_url", "args": {"url": "https://github.com/anthropic/bip"}}
    ]
    assert m.spoken_ack == "Opening anthropic/bip on GitHub."

    # Unsafe URL injection via placeholder is blocked by Layer-2 validate_tool_call.
    evil = Recipe(
        name="custom-link",
        description="Open a custom URL.",
        triggers=("visit {target}",),
        steps=(RecipeStep("open_url", {"url": "{target}"}),),
    )
    reg2.save_recipe(evil)
    assert reg2.match("visit javascript:alert(1)") is None
    assert reg2.match("visit file:///etc/passwd") is None
    valid_m = reg2.match("visit https://example.com")
    assert valid_m is not None
    assert valid_m.steps[0].args == {"url": "https://example.com"}

    # Delete custom recipe removes file and in-memory entry.
    assert reg2.delete_recipe("repo-quick-open") is True
    assert not saved_path.exists()
    assert reg2.get_recipe("repo-quick-open") is None
    assert reg2.delete_recipe("repo-quick-open") is False
    # Built-in-only recipe is not deleted.
    assert reg2.delete_recipe("meeting-prep") is False


def test_custom_override_and_restore_builtin(tmp_path: pathlib.Path) -> None:
    reg = RecipeRegistry(recipes_dir=tmp_path)
    override = Recipe(
        name="meeting-prep",
        description="Custom meeting prep with volume 35.",
        triggers=("meeting mode",),
        steps=(
            RecipeStep("open_app", {"app": "Calendar"}),
            RecipeStep("set_volume", {"level": 35}),
        ),
        spoken_ack="Custom meeting prep ready.",
    )
    reg.save_recipe(override)
    m_custom = reg.match("meeting mode")
    assert m_custom is not None
    assert m_custom.steps[1].args == {"level": 35}

    assert reg.delete_recipe("meeting-prep") is True
    m_builtin = reg.match("meeting mode")
    assert m_builtin is not None
    assert m_builtin.steps[1].args == {"level": 50}


def test_registry_skips_corrupt_files_and_rejects_traversal(tmp_path: pathlib.Path) -> None:
    # Directory path traversal rejected at construction.
    with pytest.raises(ValueError, match="Path traversal"):
        RecipeRegistry(recipes_dir=str(tmp_path / ".." / "escape"))

    with pytest.raises(ValueError, match="Invalid empty or null-byte"):
        RecipeRegistry(recipes_dir="bad\x00dir")

    recipes_dir = tmp_path / "recipes"
    recipes_dir.mkdir()

    # 1. Corrupt JSON
    (recipes_dir / "broken.json").write_text("{not valid json", encoding="utf-8")
    # 2. Empty file
    (recipes_dir / "empty.json").write_text("", encoding="utf-8")
    # 3. Unknown tool outside frozen 21 tools
    (recipes_dir / "bad-tool.json").write_text(
        json.dumps(
            {
                "name": "bad-tool",
                "description": "Uses disallowed tool",
                "triggers": ["bad tool"],
                "steps": [{"tool": "toggle_dark_mode", "args": {"enabled": True}}],
            }
        ),
        encoding="utf-8",
    )
    # 4. Mismatched slug vs filename
    (recipes_dir / "slug-a.json").write_text(
        json.dumps(
            {
                "name": "slug-b",
                "description": "Mismatched slug",
                "triggers": ["mismatch"],
                "steps": [{"tool": "open_app", "args": {"app": "Notes"}}],
            }
        ),
        encoding="utf-8",
    )
    # 5. Invalid filename slug (uppercase)
    (recipes_dir / "BadName.json").write_text("{}", encoding="utf-8")
    # 6. Symlink escaping recipes_dir
    outside_file = tmp_path / "outside.json"
    outside_file.write_text(
        json.dumps(
            {
                "name": "escaped",
                "description": "Escapes directory",
                "triggers": ["escaped"],
                "steps": [{"tool": "open_app", "args": {"app": "Notes"}}],
            }
        ),
        encoding="utf-8",
    )
    os.symlink(outside_file, recipes_dir / "escaped.json")
    # 7. One valid custom recipe alongside all the corrupt ones
    (recipes_dir / "good-flow.json").write_text(
        json.dumps(
            {
                "name": "good-flow",
                "description": "Valid custom recipe",
                "triggers": ["good flow"],
                "steps": [{"tool": "open_app", "args": {"app": "Notes"}}],
            }
        ),
        encoding="utf-8",
    )

    reg = RecipeRegistry(recipes_dir=recipes_dir)
    assert reg.get_recipe("good-flow") is not None
    assert reg.get_recipe("broken") is None
    assert reg.get_recipe("bad-tool") is None
    assert reg.get_recipe("slug-a") is None
    assert reg.get_recipe("escaped") is None
    assert len(reg.load_errors) == 6

    # Traversal attempts on delete_recipe raise ValueError.
    with pytest.raises(ValueError):
        reg.delete_recipe("../outside")


# ---------------------------------------------------------------------------
# Conservative Non-Hijacking & Sub-1 ms Performance Benchmarks
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "normal_command",
    [
        "",
        "   ",
        "open safari",
        "open notes",
        "quit slack",
        "set volume to 30",
        "mute volume",
        "turn on dark mode",
        "turn off do not disturb",
        "scroll down",
        "click e4",
        "press command k",
        "find files named invoice",
        "create a reminder to buy milk",
        "create a note called ideas",
        "set a timer for 10 minutes",
        "search google for berlin weather",
        "what is the weather in berlin",
        "open apple mail",
        "open mail",
        "open spotify",
        "pause music",
        "arrange window left half",
        "close chrome",
    ],
)
def test_never_hijacks_normal_commands(tmp_path: pathlib.Path, normal_command: str) -> None:
    reg = RecipeRegistry(recipes_dir=tmp_path)
    assert reg.match(normal_command) is None


def test_sub_millisecond_matching_speed(tmp_path: pathlib.Path) -> None:
    reg = RecipeRegistry(recipes_dir=tmp_path, default_editor="Visual Studio Code")
    # Add a few custom recipes to exercise both custom + built-in paths.
    for i in range(5):
        reg.save_recipe(
            Recipe(
                name=f"custom-flow-{i}",
                description=f"Custom flow {i}",
                triggers=(f"run custom workflow {i}", f"launch task {i} for {{project}}"),
                steps=(RecipeStep("open_app", {"app": "Notes"}),),
            )
        )

    samples = [
        "I'm on in five. Turn on Do Not Disturb, open the deck, put Keynote on the left and Notes on the right, and start a four-and-a-half minute timer",
        "email alice@example.com about Berlin pitch saying see you at 2pm",
        "open gmail",
        "open gmail and read my last mail",
        "open spotify and play lo-fi",
        "play something chill on spotify",
        "focus mode",
        "coding setup",
        "prep for meeting",
        "launch task 3 for bip",
        "open safari and search for python docs",
        "remind me to call Alex tomorrow at 10am",
        "set volume to 45",
    ]

    # Warm-up pass
    for s in samples:
        reg.match(s)

    latencies_ms: list[float] = []
    for _ in range(50):
        for s in samples:
            t0 = time.perf_counter()
            reg.match(s, preferences={"editor": "Cursor"})
            latencies_ms.append((time.perf_counter() - t0) * 1000.0)

    latencies_ms.sort()
    mean_ms = sum(latencies_ms) / len(latencies_ms)
    p99_ms = latencies_ms[int(len(latencies_ms) * 0.99)]
    assert mean_ms < 0.1, f"Mean match latency too high: {mean_ms:.3f} ms"
    assert p99_ms < 0.5, f"p99 match latency exceeded 0.5 ms: {p99_ms:.3f} ms"



# ---------------------------------------------------------------------------
# G23: stage opener honesty (ack from outcomes) and "open the deck" opening the real deck
# ---------------------------------------------------------------------------

_STAGE_QUOTE = (
    "BIP, I'm on in five. Turn on Do Not Disturb, open the deck, put Keynote on the left and Notes on the right, "
    "and start a four-and-a-half minute timer."
)


def _stage(tmp_path: pathlib.Path, **kw: object) -> RecipeMatch:
    reg = RecipeRegistry(recipes_dir=tmp_path / "recipes", **kw)  # type: ignore[arg-type]
    m = reg.match(_STAGE_QUOTE)
    assert m is not None and m.recipe_name == "stage-showtime"
    return m


def test_stage_outcome_ack_all_ok_keeps_recipe_ack(tmp_path: pathlib.Path) -> None:
    m = _stage(tmp_path, deck_search_dirs=())
    outcomes = [(s.tool, s.args_template, True) for s in m.steps]
    assert m.outcome_ack(outcomes) == m.spoken_ack
    assert "tiled" in m.outcome_ack(outcomes)


def test_stage_outcome_ack_never_claims_a_failed_tile(tmp_path: pathlib.Path) -> None:
    """01:18:11Z trace: arrange_window(Keynote) failed, Bip still said 'Keynote and Notes tiled'."""
    m = _stage(tmp_path, deck_search_dirs=())
    outcomes = [(s.tool, s.args_template, not (s.tool == "arrange_window" and s.args_template.get("app") == "Keynote"))
                for s in m.steps]
    ack = m.outcome_ack(outcomes)
    assert "tiled" not in ack
    assert "Didn't work: Keynote on the left." in ack
    assert "Notes on the right" in ack.split("Didn't work")[0]
    assert "4:30 Pitch timer" in ack


def test_stage_outcome_ack_names_steps_that_never_ran(tmp_path: pathlib.Path) -> None:
    m = _stage(tmp_path, deck_search_dirs=())
    first_two = [(s.tool, s.args_template, True) for s in m.steps[:2]]
    ack = m.outcome_ack(first_two)
    assert ack.startswith("Done: Do Not Disturb on, Keynote open.")
    assert "Not run: Keynote on the left, Notes open, Notes on the right, 4:30 Pitch timer." in ack


def test_describe_step_phrases() -> None:
    assert describe_step("system_toggle", {"setting": "dnd", "state": "on"}) == "Do Not Disturb on"
    assert describe_step("arrange_window", {"app": "Notes", "layout": "right_half"}) == "Notes on the right"
    assert describe_step("start_timer", {"duration_sec": 90}) == "1:30 timer"
    assert describe_step("open_file", {"path": "/Users/a/Documents/BipDemo/Pitch.key"}) == "Pitch open"


def test_open_the_deck_opens_the_newest_keynote_file(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))  # open_file is allowlisted to ~/Documents etc.
    monkeypatch.delenv("BIP_DECK_PATH", raising=False)
    demo = tmp_path / "Documents" / "BipDemo"
    demo.mkdir(parents=True)
    old_deck, new_deck = demo / "Old.key", demo / "Berlin Pitch.key"
    old_deck.write_bytes(b"k")
    new_deck.write_bytes(b"k")
    os.utime(old_deck, (time.time() - 3600, time.time() - 3600))
    (demo / "notes.pdf").write_bytes(b"%PDF")
    m = _stage(tmp_path, deck_search_dirs=(demo,))
    calls = m.as_tool_calls()
    assert calls[1] == {"tool": "open_file", "args": {"path": str(new_deck.resolve())}}
    assert {"tool": "arrange_window", "args": {"app": "Keynote", "layout": "left_half"}} in calls
    assert m.elapsed_ms < 1.0


def test_deck_preference_wins_and_bad_paths_fall_back(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("BIP_DECK_PATH", raising=False)
    docs = tmp_path / "Documents"
    docs.mkdir()
    chosen = docs / "Final.key"
    chosen.write_bytes(b"k")
    assert find_stage_deck({"deck_path": str(chosen)}, ()) == str(chosen.resolve())
    assert find_stage_deck({"deck_path": str(docs / "missing.key")}, ()) is None
    assert find_stage_deck({"deck_path": str(docs / "slides.pdf")}, ()) is None
    outside = tmp_path / "elsewhere"  # exists but outside the open_file allowlist -> keep open_app Keynote
    outside.mkdir()
    (outside / "X.key").write_bytes(b"k")
    m = RecipeRegistry(recipes_dir=tmp_path / "r", deck_search_dirs=(outside,)).match(_STAGE_QUOTE)
    assert m is not None and m.as_tool_calls()[1] == {"tool": "open_app", "args": {"app": "Keynote"}}
