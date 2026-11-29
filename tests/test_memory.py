"""Comprehensive unit tests for Bip's Agentic Memory & Harness Intelligence (`core/memory.py`)."""

from __future__ import annotations

import json
import pathlib
import stat
import time

import pytest

from core.memory import (
    DEFAULT_MEMORY_PATH,
    MAX_FACTS,
    MAX_RECENT_OUTCOMES,
    MEMORY_PATH_ENV,
    AgentMemory,
    MemoryActionKind,
    build_memory_context,
    extract_memory_command,
    is_incomplete_utterance,
    suggest_recovery,
    validate_memory_path,
)

# ---------------------------------------------------------------------------
# Path Validation & Persistence Security
# ---------------------------------------------------------------------------


def test_validate_memory_path_rejects_traversal_and_bad_inputs(tmp_path: pathlib.Path) -> None:
    with pytest.raises(ValueError, match="non-empty"):
        validate_memory_path("")
    with pytest.raises(ValueError, match="non-empty"):
        validate_memory_path("   ")
    with pytest.raises(ValueError, match="Null byte"):
        validate_memory_path(str(tmp_path / "mem\x00.json"))
    with pytest.raises(ValueError, match=r"\.\."):
        validate_memory_path(str(tmp_path / ".." / "escape.json"))
    with pytest.raises(ValueError, match=r"\.\."):
        validate_memory_path("~/Library/Caches/Bip/../../etc/passwd")
    with pytest.raises(ValueError, match="directory"):
        validate_memory_path(tmp_path)
    with pytest.raises(ValueError, match="outside allowed roots"):
        validate_memory_path("/etc/bip_memory.json")


def test_validate_memory_path_default_and_env(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    monkeypatch.delenv(MEMORY_PATH_ENV, raising=False)
    resolved_default = validate_memory_path(None)
    assert resolved_default == DEFAULT_MEMORY_PATH.expanduser().resolve()

    custom = tmp_path / "env_mem.json"
    monkeypatch.setenv(MEMORY_PATH_ENV, str(custom))
    assert validate_memory_path(None) == custom.resolve()

    monkeypatch.setenv(MEMORY_PATH_ENV, str(tmp_path / ".." / "bad.json"))
    with pytest.raises(ValueError, match=r"\.\."):
        validate_memory_path(None)


def test_atomic_save_permissions_and_reload(tmp_path: pathlib.Path) -> None:
    mem_file = tmp_path / "nested" / "memory.json"
    now = 1_700_000_000.0
    mem = AgentMemory(mem_file, clock=lambda: now)

    mem.set_preference("music_app", "Spotify", explicit=True)
    mem.set_preference("browser", "Google Chrome", explicit=True)
    mem.add_fact("Standup is at 10am every weekday", tags=("work",))
    mem.record_app_use("Cursor")
    mem.add_alias("nodes", "Notes")

    assert mem_file.exists()
    mode = stat.S_IMODE(mem_file.stat().st_mode)
    assert mode == 0o600

    # No stray temp files left behind
    leftovers = list(mem_file.parent.glob(".memory.*.tmp"))
    assert leftovers == []

    reloaded = AgentMemory(mem_file, clock=lambda: now + 5.0)
    assert reloaded.recovered_from_corruption is False
    assert reloaded.preferences["music_app"] == "Spotify"
    assert reloaded.preferences["browser"] == "Google Chrome"
    assert reloaded.preferences["editor"] == "Cursor"
    assert len(reloaded.facts) == 1
    assert "10am" in reloaded.facts[0].text
    assert reloaded.app_usage["Cursor"].count == 1
    assert reloaded.resolve_alias("nodes") == "Notes"


@pytest.mark.parametrize(
    "raw_content",
    [
        "",
        "   \n\t",
        "{not valid json",
        '["wrong", "root", "type"]',
        '"just a string"',
        '{"preferences": "bad", "facts": 123, "app_usage": [], "aliases": 42}',
    ],
)
def test_graceful_recovery_from_corrupt_files(tmp_path: pathlib.Path, raw_content: str) -> None:
    mem_file = tmp_path / "corrupt.json"
    mem_file.write_text(raw_content, encoding="utf-8")

    mem = AgentMemory(mem_file)
    assert mem.recovered_from_corruption is True
    assert isinstance(mem.preferences, dict)
    assert isinstance(mem.facts, list)
    assert isinstance(mem.app_usage, dict)
    assert isinstance(mem.aliases, dict)

    # Store remains usable and overwrites cleanly on next write
    assert mem.set_preference("music_app", "Spotify")
    reloaded = AgentMemory(mem_file)
    assert reloaded.recovered_from_corruption is False
    assert reloaded.preferences["music_app"] == "Spotify"


def test_partial_corruption_preserves_valid_entries(tmp_path: pathlib.Path) -> None:
    mem_file = tmp_path / "partial.json"
    payload = {
        "preferences": {"music_app": "Spotify"},
        "explicit_preferences": ["music_app"],
        "facts": [
            {"id": "ok1", "text": "My coffee order is flat white", "tags": ["coffee"]},
            {"id": "bad1"},  # missing text
            "not-a-dict",
        ],
        "app_usage": {
            "Cursor": {"app": "Cursor", "count": 4, "last_used_ts": 100.0},
            "Broken": "not-a-dict",
        },
        "aliases": {"nodes": "Notes"},
    }
    mem_file.write_text(json.dumps(payload), encoding="utf-8")

    mem = AgentMemory(mem_file)
    assert mem.recovered_from_corruption is True
    assert mem.preferences["music_app"] == "Spotify"
    assert len(mem.facts) == 1
    assert mem.facts[0].text == "My coffee order is flat white"
    assert mem.app_usage["Cursor"].count == 4
    assert mem.resolve_alias("nodes") == "Notes"


# ---------------------------------------------------------------------------
# Preferences, Bounded LRU Facts, App Usage & 10-Turn Outcomes
# ---------------------------------------------------------------------------


def test_explicit_preference_protected_from_auto_learning(tmp_path: pathlib.Path) -> None:
    mem = AgentMemory(tmp_path / "mem.json")
    mem.set_preference("music_app", "Spotify", explicit=True)

    # Opening Apple Music repeatedly must NOT clobber explicit Spotify preference
    for _ in range(5):
        mem.record_app_use("Music")
    assert mem.get_preference("music_app") == "Spotify"
    assert mem.app_usage["Music"].count == 5

    # Unpinned domain (editor) DOES auto-learn and switches to dominant app
    mem.record_app_use("Xcode")
    assert mem.get_preference("editor") == "Xcode"
    mem.record_app_use("Cursor")
    mem.record_app_use("Cursor")
    assert mem.get_preference("editor") == "Cursor"


def test_facts_lru_eviction_and_deduplication(tmp_path: pathlib.Path) -> None:
    t = [1000.0]

    def tick() -> float:
        t[0] += 1.0
        return t[0]

    mem = AgentMemory(tmp_path / "mem.json", max_facts=3, clock=tick)
    f1 = mem.add_fact("My bike lock code is 1234")
    f2 = mem.add_fact("Standup is at 10am")
    f3 = mem.add_fact("Favorite cafe is Bonanza Coffee")
    assert f1 is not None and f2 is not None and f3 is not None

    # Touch f1 via search so f2 becomes the LRU entry
    hits = mem.search_facts("bike lock", touch=True)
    assert len(hits) == 1 and hits[0].id == f1.id

    # Adding 4th fact evicts f2 (least recently accessed)
    mem.add_fact("Gym is on Tuesdays and Thursdays")
    texts = [f.text for f in mem.facts]
    assert len(texts) == 3
    assert "Standup is at 10am" not in texts
    assert "My bike lock code is 1234" in texts

    # Deduplication refreshes existing fact instead of duplicating
    dup = mem.add_fact("my bike lock code is 1234")
    assert dup is not None and dup.id == f1.id
    assert len(mem.facts) == 3


def test_default_max_facts_cap(tmp_path: pathlib.Path) -> None:
    t = [1.0]
    mem = AgentMemory(tmp_path / "mem.json", auto_save=False, clock=lambda: (t.__setitem__(0, t[0] + 1.0) or t[0]))
    for i in range(MAX_FACTS + 15):
        mem.add_fact(f"Saved note number {i} about topic{i}")
    assert len(mem.facts) == MAX_FACTS
    assert not any("topic0" in f.text for f in mem.facts)
    assert any(f"topic{MAX_FACTS + 14}" in f.text for f in mem.facts)


def test_recent_outcomes_rolling_window_and_app_learning(tmp_path: pathlib.Path) -> None:
    t = [100.0]
    mem = AgentMemory(tmp_path / "mem.json", auto_save=False, clock=lambda: (t.__setitem__(0, t[0] + 1.0) or t[0]))

    for i in range(14):
        mem.record_turn(
            f"open app {i}",
            tools=[("open_app", {"app": "Spotify"})],
            ok=(i % 3 != 0),
            error_detail="" if (i % 3 != 0) else f"err {i}",
            apps=["Spotify"],
        )

    assert len(mem.recent_outcomes) == MAX_RECENT_OUTCOMES
    assert mem.recent_outcomes[0].utterance == "open app 4"
    assert mem.recent_outcomes[-1].utterance == "open app 13"
    # Only successful turns increment app usage
    assert mem.app_usage["Spotify"].count == 9
    assert mem.preferences["music_app"] == "Spotify"


# ---------------------------------------------------------------------------
# Smart Context Builder
# ---------------------------------------------------------------------------


def test_build_memory_context_only_relevant_prefs_and_last_err(tmp_path: pathlib.Path) -> None:
    now = 5000.0
    mem = AgentMemory(tmp_path / "mem.json", auto_save=False, clock=lambda: now)
    mem.set_preference("music_app", "Spotify", explicit=True)
    mem.set_preference("editor", "Cursor", explicit=True)
    mem.set_preference("browser", "Google Chrome", explicit=True)
    mem.add_fact("Standup meeting is at 10am")
    mem.add_alias("nodes", "Notes")

    # Music utterance surfaces ONLY music preference, NOT editor/browser/unrelated facts
    ctx_music = mem.build_memory_context("play my workout song", front_app="Finder")
    assert 'prefs="music=Spotify"' in ctx_music
    assert "Cursor" not in ctx_music
    assert "Chrome" not in ctx_music
    assert "Standup" not in ctx_music
    assert len(ctx_music) <= 240

    # Unrelated utterance produces zero bloat
    ctx_unrelated = mem.build_memory_context("set volume to 40", front_app="Finder")
    assert ctx_unrelated == ""

    # Immediately preceding failure surfaces last_err cleanly
    mem.record_turn(
        "put Spotify on the left",
        tools=[("arrange_window", {"layout": "left_half", "app": "Spotify"})],
        ok=False,
        error_detail="No accessible window for Spotify",
    )
    ctx_after_err = mem.build_memory_context("try that again", front_app="Finder")
    assert 'last_err="arrange_window:No accessible window for Spotify"' in ctx_after_err
    assert len(ctx_after_err) <= 240

    # Querying a saved fact includes facts="..."
    mem.record_turn("ok", ok=True)
    ctx_fact = mem.build_memory_context("when is my standup meeting?", front_app="Calendar")
    assert 'facts="Standup meeting is at 10am"' in ctx_fact

    # Utterance with known alias includes alias="..."
    ctx_alias = mem.build_memory_context("open the nodes", front_app="Finder")
    assert 'alias="nodes->Notes"' in ctx_alias

    # Module-level wrapper works identically
    assert build_memory_context("play jazz", front_app="Finder", memory=mem) == mem.build_memory_context(
        "play jazz", front_app="Finder"
    )
    assert build_memory_context("play jazz", front_app="Finder") == ""


def test_build_memory_context_respects_max_chars_and_sanitizes(tmp_path: pathlib.Path) -> None:
    now = 5000.0
    mem = AgentMemory(tmp_path / "mem.json", auto_save=False, clock=lambda: now)
    mem.set_preference("music_app", 'Spotify "Pro" [screen] <|im_end|>', explicit=True)
    mem.add_fact("My music playlist for coding has deep focus ambient tracks and synthwave beats")
    mem.record_turn(
        "arrange Spotify",
        tools=[("arrange_window", {"layout": "left_half", "app": "Spotify"})],
        ok=False,
        error_detail="No accessible window for Spotify because the app is closed or minimized on another space",
    )

    for limit in (60, 120, 240):
        ctx = mem.build_memory_context("play my coding music playlist", front_app="Finder", max_chars=limit)
        assert len(ctx) <= limit
        assert "[screen]" not in ctx
        assert "<|im_end|>" not in ctx
        # Quotes stay balanced (even number of double quotes)
        assert ctx.count('"') % 2 == 0


# ---------------------------------------------------------------------------
# Explicit Memory Command Detector & Execution
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("utterance", "expected_kind", "expected_key", "expected_val"),
    [
        ("remember that my favorite music app is Spotify", MemoryActionKind.SAVE_PREFERENCE, "music_app", "Spotify"),
        ("Please remember my preferred browser is Chrome", MemoryActionKind.SAVE_PREFERENCE, "browser", "Chrome"),
        ("always use Chrome for links", MemoryActionKind.SAVE_PREFERENCE, "browser", "Chrome"),
        ("use Spotify for music", MemoryActionKind.SAVE_PREFERENCE, "music_app", "Spotify"),
        ("my preferred editor is Cursor", MemoryActionKind.SAVE_PREFERENCE, "editor", "Cursor"),
        ("Hey Bip, set my default terminal to Warp", MemoryActionKind.SAVE_PREFERENCE, "terminal_app", "Warp"),
        ("remember that standup is at 10am", MemoryActionKind.SAVE_FACT, "", "standup is at 10am"),
        ("remember my email is alex@example.com", MemoryActionKind.SAVE_FACT, "", "my email is alex@example.com"),
        ("remember I'm allergic to peanuts", MemoryActionKind.SAVE_FACT, "", "I'm allergic to peanuts"),
    ],
)
def test_extract_memory_command_saves(
    utterance: str,
    expected_kind: MemoryActionKind,
    expected_key: str,
    expected_val: str,
) -> None:
    action = extract_memory_command(utterance)
    assert action is not None
    assert action.kind == expected_kind
    assert action.key == expected_key
    assert action.value == expected_val
    assert action.confirmation


def test_extract_memory_command_query_list_and_forget() -> None:
    q1 = extract_memory_command("what do you remember about Spotify")
    assert q1 is not None and q1.kind == MemoryActionKind.QUERY and q1.query == "Spotify"

    q2 = extract_memory_command("what's my preferred browser?")
    assert q2 is not None and q2.kind == MemoryActionKind.QUERY and q2.key == "browser"

    la = extract_memory_command("what do you remember?")
    assert la is not None and la.kind == MemoryActionKind.LIST_ALL

    fg = extract_memory_command("forget that standup is at 10am")
    assert fg is not None and fg.kind == MemoryActionKind.FORGET and "standup" in fg.query

    fg_all = extract_memory_command("clear my memory")
    assert fg_all is not None and fg_all.kind == MemoryActionKind.FORGET


@pytest.mark.parametrize(
    "normal_command",
    [
        "remind me to buy milk at 5pm",
        "remind me about the dentist tomorrow",
        "set a reminder to call mom",
        "create a note about groceries",
        "make a note that the build passed",
        "take a note about Berlin",
        "remember to buy milk",
        "open Notes",
        "open Spotify",
        "play jazz on Spotify",
        "use Safari to open github.com",
        "forget it",
        "never mind, forget it",
        "schedule a meeting at 3pm",
    ],
)
def test_extract_memory_command_never_intercepts_normal_tools(normal_command: str) -> None:
    assert extract_memory_command(normal_command) is None


def test_memory_command_end_to_end_lifecycle(tmp_path: pathlib.Path) -> None:
    mem = AgentMemory(tmp_path / "mem.json")

    r1 = mem.try_handle_memory_command("remember that my favorite music app is Spotify")
    assert r1 is not None and r1.handled and "Spotify" in r1.reply
    assert mem.get_preference("music_app") == "Spotify"

    r2 = mem.try_handle_memory_command("remember my email is dev@example.com")
    assert r2 is not None and r2.handled
    assert len(mem.facts) == 1

    r3 = mem.try_handle_memory_command("what do you remember about my email?")
    assert r3 is not None and r3.handled and "dev@example.com" in r3.reply

    r4 = mem.try_handle_memory_command("what do you remember about music?")
    assert r4 is not None and r4.handled and "Spotify" in r4.reply

    r5 = mem.try_handle_memory_command("what do you remember?")
    assert r5 is not None and r5.handled and "Spotify" in r5.reply

    r6 = mem.try_handle_memory_command("forget my email")
    assert r6 is not None and r6.handled and r6.affected_count >= 1
    assert mem.search_facts("email") == []

    # Normal tool command returns None from try_handle_memory_command
    assert mem.try_handle_memory_command("remind me to buy milk at 5pm") is None


# ---------------------------------------------------------------------------
# Incomplete / Filler Utterance Guard
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "fragment",
    [
        "",
        "   ",
        "...",
        "Can you please",
        "Can you please?",
        "Okay, okay",
        "ok ok",
        "Hey",
        "Hey Bip",
        "Um",
        "Uh, um",
        "Yeah",
        "Please",
        "Could you",
        "Could you please",
        "Can you",
        "Would you please",
        "Hey Bip, um, can you please",
        "I want to",
        "I need you to",
        "Open the",
        "Search for",
        "Click on the",
    ],
)
def test_is_incomplete_utterance_catches_cutoffs(fragment: str) -> None:
    assert is_incomplete_utterance(fragment) is True


@pytest.mark.parametrize(
    "real_command",
    [
        "yes",
        "Yes.",
        "no",
        "No!",
        "play",
        "pause",
        "stop",
        "mute",
        "louder",
        "quieter",
        "scroll down",
        "go back",
        "undo",
        "copy",
        "paste",
        "cancel",
        "how are you",
        "Hey Bip, how are you?",
        "Please pause",
        "Can you please play",
        "open Notes",
        "open the nodes",
        "set volume to 50",
        "remind me to buy milk at 5pm",
    ],
)
def test_is_incomplete_utterance_allows_real_commands(real_command: str) -> None:
    assert is_incomplete_utterance(real_command) is False


# ---------------------------------------------------------------------------
# Actionable Recovery Hints
# ---------------------------------------------------------------------------


def test_suggest_recovery_invoke_menu_misrouted_open_app() -> None:
    installed = ["Safari", "Notes", "Spotify", "Slack", "Google Chrome", "Cursor"]
    rec = suggest_recovery(
        "open the nodes",
        "invoke_menu",
        {"path": ["Marcy", "open the nodes"]},
        "Top-level menu not found: Marcy",
        installed,
    )
    assert rec is not None
    assert rec.reason == "invoke_menu_misrouted_open_app"
    assert len(rec.steps) == 1
    assert rec.steps[0].tool == "open_app"
    assert rec.steps[0].args == {"app": "Notes"}
    assert rec.learned_alias == ("nodes", "Notes")


def test_suggest_recovery_arrange_window_no_accessible_window() -> None:
    installed = ["Safari", "Notes", "Spotify", "Slack"]
    rec = suggest_recovery(
        "put Spotify on the left half",
        "arrange_window",
        {"layout": "left_half", "app": "Spotify"},
        "No accessible window for Spotify",
        installed,
    )
    assert rec is not None
    assert rec.reason == "arrange_window_no_window"
    assert len(rec.steps) == 2
    assert rec.steps[0].tool == "open_app"
    assert rec.steps[0].args == {"app": "Spotify"}
    assert rec.steps[1].tool == "arrange_window"
    assert rec.steps[1].args == {"layout": "left_half", "app": "Spotify"}
    assert rec.prefer_spotify is True


def test_suggest_recovery_media_control_and_explicit_spotify() -> None:
    installed = ["Safari", "Spotify", "Music"]

    # Case 1: media_control fails -> prefer_spotify=True
    rec1 = suggest_recovery(
        "play music",
        "media_control",
        {"action": "play"},
        "No active media player",
        installed,
        front_app="Safari",
    )
    assert rec1 is not None
    assert rec1.prefer_spotify is True
    assert any(s.tool == "open_app" and s.args.get("app") == "Spotify" for s in rec1.steps)

    # Case 2: user explicitly mentions Spotify while front app != Spotify
    rec2 = suggest_recovery(
        "play lo-fi on Spotify",
        "open_app",
        {"app": "Music"},
        "failed",
        installed,
        front_app="Google Chrome",
    )
    assert rec2 is not None
    assert rec2.prefer_spotify is True

    # Case 3: explicit Apple Music request does NOT force prefer_spotify
    rec3 = suggest_recovery(
        "play Apple Music",
        "media_control",
        {"action": "play"},
        "No active media player",
        installed,
        front_app="Finder",
    )
    assert rec3 is None


def test_suggest_recovery_open_app_typo_and_alias() -> None:
    installed = ["Safari", "Notes", "Spotify", "Slack", "Google Chrome"]
    rec = suggest_recovery(
        "open slak",
        "open_app",
        {"app": "slak"},
        "Application not found: slak",
        installed,
    )
    assert rec is not None
    assert rec.steps[0].tool == "open_app"
    assert rec.steps[0].args == {"app": "Slack"}
    assert rec.learned_alias == ("slak", "Slack")


# ---------------------------------------------------------------------------
# Sub-2ms Performance Guarantee
# ---------------------------------------------------------------------------


def test_hot_path_operations_stay_under_2ms(tmp_path: pathlib.Path) -> None:
    mem = AgentMemory(tmp_path / "perf.json", auto_save=False)
    mem.set_preference("music_app", "Spotify", explicit=True)
    mem.set_preference("browser", "Google Chrome", explicit=True)
    mem.set_preference("editor", "Cursor", explicit=True)
    for i in range(MAX_FACTS):
        mem.add_fact(f"Project alpha milestone {i} uses Python and MLX on Apple Silicon")
    for i in range(20):
        mem.add_alias(f"alias{i}", "Notes")
    mem.record_turn(
        "arrange Spotify left",
        tools=[("arrange_window", {"layout": "left_half", "app": "Spotify"})],
        ok=False,
        error_detail="No accessible window for Spotify",
    )
    installed = [f"App{i}" for i in range(40)] + ["Notes", "Spotify", "Google Chrome", "Cursor", "Slack"]

    iterations = 100
    t0 = time.perf_counter()
    for _ in range(iterations):
        mem.build_memory_context("play music on Spotify and check milestone 42", front_app="Finder")
        extract_memory_command("remember that my favorite music app is Spotify")
        is_incomplete_utterance("Can you please")
        suggest_recovery(
            "open the nodes",
            "invoke_menu",
            {"path": ["Marcy", "open the nodes"]},
            "Top-level menu not found: Marcy",
            installed,
        )
    avg_ms = ((time.perf_counter() - t0) * 1000.0) / iterations
    # All 4 hot-path operations COMBINED must be well under 2.0 ms
    assert avg_ms < 2.0, f"Combined hot-path took {avg_ms:.3f} ms (budget <2.0 ms)"
