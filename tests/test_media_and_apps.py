"""Unit tests for core/media_and_apps.py (macOS App, Window & Media Reliability Layer)."""

from __future__ import annotations

import ast
import pathlib

import pytest

from core.media_and_apps import (
    ALLOWED_SPOTIFY_OSASCRIPT_COMMANDS,
    DEFAULT_AUTOMATION_BACKOFF_SEC,
    DEFAULT_OSASCRIPT_TIMEOUT_SEC,
    SPOTIFY_AUTOMATION_HINT,
    SPOTIFY_OPEN_ARGV,
    SPOTIFY_OSASCRIPT_COMMANDS,
    SpotifyController,
    canonicalize_app_name,
    detect_dual_window_split,
    is_automation_blocked_error,
    is_background_helper_detail,
    is_background_helper_name,
    is_suspicious_helper_activation,
    normalize_spotify_verb,
    reopen_app_window,
    reopen_regular_app,
    resolve_window_target_app,
    run_static_subprocess,
    should_target_spotify,
    validate_app_name,
)

# ---------------------------------------------------------------------------
# 1. Apple-Music-Proof SpotifyController
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("action", "utterance", "expected_verb"),
    [
        ("play", "", "play"),
        ("pause", "", "pause"),
        ("stop", "", "pause"),
        ("next", "", "next"),
        ("previous", "", "previous"),
        ("toggle", "play Spotify", "play"),
        ("toggle", "resume my music", "play"),
        ("toggle", "pause Spotify", "pause"),
        ("toggle", "stop the music", "pause"),
        ("toggle", "", "play_pause"),
        ("play_pause", "", "play_pause"),
    ],
)
def test_normalize_spotify_verb(action: str, utterance: str, expected_verb: str) -> None:
    assert normalize_spotify_verb(action, utterance) == expected_verb


@pytest.mark.parametrize(
    ("rc", "stderr", "expected"),
    [
        (124, "timeout", True),
        (124, "", True),
        (1, "execution error: Not authorized to send Apple events to Spotify. (-1743)", True),
        (1, "AppleEvent handler failed: errAEEventNotPermitted", True),
        (1, "Not authorised to send Apple events", True),
        (1, "Spotify got an error: Application isn't running. (-600)", False),
        (0, "", False),
    ],
)
def test_is_automation_blocked_error(rc: int, stderr: str, expected: bool) -> None:
    assert is_automation_blocked_error(rc, stderr) is expected


@pytest.mark.asyncio
async def test_spotify_controller_osascript_happy_path_uses_static_allowlist_and_fast_timeout() -> (
    None
):
    calls: list[tuple[tuple[str, ...], float]] = []
    keys_pressed: list[str] = []

    async def fake_osa(argv: tuple[str, ...], timeout: float) -> tuple[int, str, str]:
        calls.append((argv, timeout))
        return (0, "", "")

    async def fake_open(argv: tuple[str, ...], timeout: float) -> tuple[int, str, str]:
        raise AssertionError("open -a should not run when osascript succeeds")

    async def fake_press(keys: str) -> dict[str, object]:
        keys_pressed.append(keys)
        return {"ok": True}

    ctrl = SpotifyController(
        osascript_runner=fake_osa,
        open_runner=fake_open,
        press_keys_fn=fake_press,
        settle_sec=0.0,
    )

    for action, expected_verb in [
        ("play", "play"),
        ("pause", "pause"),
        ("toggle", "play_pause"),
        ("next", "next"),
        ("previous", "previous"),
    ]:
        res = await ctrl.control(action)
        assert res is not None
        assert res["ok"] is True
        assert res["detail"] == f"spotify:{expected_verb}"
        assert res["method"] == "osascript"
        assert res["automation_blocked"] is False

    assert len(calls) == 5
    assert keys_pressed == []
    for argv, timeout in calls:
        assert argv in ALLOWED_SPOTIFY_OSASCRIPT_COMMANDS
        assert timeout == pytest.approx(DEFAULT_OSASCRIPT_TIMEOUT_SEC)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("rc", "stderr"),
    [
        (1, "Not authorized to send Apple events to Spotify. (-1743)"),
        (1, "errAEEventNotPermitted"),
        (124, "timeout"),
    ],
)
@pytest.mark.parametrize(
    ("action", "expected_verb", "expected_shortcut"),
    [
        ("play", "play", "space"),
        ("pause", "pause", "space"),
        ("toggle", "play_pause", "space"),
        ("next", "next", "cmd+right"),
        ("previous", "previous", "cmd+left"),
    ],
)
async def test_spotify_controller_automation_blocked_triggers_safe_keyboard_fallback(
    rc: int,
    stderr: str,
    action: str,
    expected_verb: str,
    expected_shortcut: str,
) -> None:
    open_calls: list[tuple[str, ...]] = []
    sleep_calls: list[float] = []
    key_calls: list[str] = []

    async def fake_osa(argv: tuple[str, ...], timeout: float) -> tuple[int, str, str]:
        assert argv == SPOTIFY_OSASCRIPT_COMMANDS[expected_verb]
        return (rc, "", stderr)

    async def fake_open(argv: tuple[str, ...], timeout: float) -> tuple[int, str, str]:
        open_calls.append(argv)
        return (0, "", "")

    async def fake_sleep(sec: float) -> None:
        sleep_calls.append(sec)

    async def fake_press(keys: str) -> dict[str, object]:
        key_calls.append(keys)
        return {"ok": True}

    ctrl = SpotifyController(
        osascript_runner=fake_osa,
        open_runner=fake_open,
        press_keys_fn=fake_press,
        sleep_fn=fake_sleep,
        settle_sec=0.35,
    )

    res = await ctrl.control(action)
    assert res is not None
    assert res["ok"] is True
    assert res["detail"] == f"spotify_keyboard:{expected_verb}"
    assert res["method"] == "keyboard_fallback"
    assert res["keys"] == expected_shortcut
    assert res["automation_blocked"] is True
    assert res["hint"] == SPOTIFY_AUTOMATION_HINT
    assert ctrl.automation_blocked is True
    assert open_calls == [SPOTIFY_OPEN_ARGV]
    assert sleep_calls == [pytest.approx(0.35)]
    assert key_calls == [expected_shortcut]


@pytest.mark.asyncio
async def test_spotify_controller_60s_backoff_skips_osascript_then_recovers() -> None:
    now = 1000.0
    osa_calls = 0
    osa_should_succeed = False
    open_calls = 0
    key_calls: list[str] = []

    async def fake_osa(argv: tuple[str, ...], timeout: float) -> tuple[int, str, str]:
        nonlocal osa_calls
        osa_calls += 1
        if osa_should_succeed:
            return (0, "", "")
        return (124, "", "timeout")

    async def fake_open(argv: tuple[str, ...], timeout: float) -> tuple[int, str, str]:
        nonlocal open_calls
        open_calls += 1
        return (0, "", "")

    async def fake_press(keys: str) -> bool:
        key_calls.append(keys)
        return True

    ctrl = SpotifyController(
        osascript_runner=fake_osa,
        open_runner=fake_open,
        press_keys_fn=fake_press,
        clock_fn=lambda: now,
        settle_sec=0.0,
        automation_backoff_sec=DEFAULT_AUTOMATION_BACKOFF_SEC,
    )

    # First call hits timeout -> sets 60s backoff and falls back to keyboard
    r1 = await ctrl.control("play")
    assert r1["ok"] is True
    assert r1["detail"] == "spotify_keyboard:play"
    assert osa_calls == 1
    assert ctrl.automation_blocked is True
    assert ctrl.automation_blocked_remaining_sec == pytest.approx(60.0)

    # 30s later: still in backoff -> MUST NOT call osascript again
    now += 30.0
    r2 = await ctrl.control("next")
    assert r2["ok"] is True
    assert r2["detail"] == "spotify_keyboard:next"
    assert osa_calls == 1
    assert open_calls == 2
    assert key_calls == ["space", "cmd+right"]

    # After 60s expires: retries osascript; user granted permission -> recovers cleanly
    now += 31.0
    osa_should_succeed = True
    assert ctrl.automation_blocked is False
    r3 = await ctrl.control("pause")
    assert r3["ok"] is True
    assert r3["detail"] == "spotify:pause"
    assert r3["automation_blocked"] is False
    assert osa_calls == 2


@pytest.mark.asyncio
async def test_spotify_controller_non_tcc_failure_uses_fallback_without_backoff() -> None:
    keys: list[str] = []

    async def fake_osa(argv: tuple[str, ...], timeout: float) -> tuple[int, str, str]:
        return (1, "", "Application isn't running. (-600)")

    async def fake_open(argv: tuple[str, ...], timeout: float) -> tuple[int, str, str]:
        return (0, "", "")

    async def fake_press(shortcut: str) -> dict[str, object]:
        keys.append(shortcut)
        return {"ok": True}

    ctrl = SpotifyController(
        osascript_runner=fake_osa,
        open_runner=fake_open,
        press_keys_fn=fake_press,
        settle_sec=0.0,
    )
    res = await ctrl.control("play")
    assert res["ok"] is True
    assert res["detail"] == "spotify_keyboard:play"
    assert res["automation_blocked"] is False
    assert "hint" not in res
    assert ctrl.automation_blocked is False
    assert keys == ["space"]


@pytest.mark.asyncio
async def test_spotify_controller_never_returns_none_even_on_total_failure() -> None:
    async def fail_osa(argv: tuple[str, ...], timeout: float) -> tuple[int, str, str]:
        return (124, "", "timeout")

    async def fail_open(argv: tuple[str, ...], timeout: float) -> tuple[int, str, str]:
        return (1, "", "Unable to find application named 'Spotify'")

    async def ok_open(argv: tuple[str, ...], timeout: float) -> tuple[int, str, str]:
        return (0, "", "")

    # Case 1: open -a Spotify fails -> must NOT press stray key, must NOT return None
    stray_keys: list[str] = []
    c1 = SpotifyController(
        osascript_runner=fail_osa,
        open_runner=fail_open,
        press_keys_fn=lambda k: stray_keys.append(k) is None,
        settle_sec=0.0,
    )
    r1 = await c1.control("play")
    assert r1 is not None
    assert r1["ok"] is False
    assert r1["detail"] == "spotify_open_failed:play"
    assert stray_keys == []

    # Case 2: press_keys_fn is None -> must NOT return None
    c2 = SpotifyController(
        osascript_runner=fail_osa,
        open_runner=ok_open,
        press_keys_fn=None,
        settle_sec=0.0,
    )
    r2 = await c2.control("next")
    assert r2 is not None
    assert r2["ok"] is False
    assert r2["detail"] == "spotify_keyboard_unavailable:next"

    # Case 3: press_keys_fn raises -> must NOT return None
    async def exploding_press(k: str) -> None:
        raise RuntimeError("Accessibility denied")

    c3 = SpotifyController(
        osascript_runner=fail_osa,
        open_runner=ok_open,
        press_keys_fn=exploding_press,
        settle_sec=0.0,
    )
    r3 = await c3.control("previous")
    assert r3 is not None
    assert r3["ok"] is False
    assert r3["detail"] == "spotify_keyboard_failed:previous"
    assert "Accessibility denied" in r3["error"]

    # Case 4: press_keys_fn returns {"ok": False} -> must NOT return None
    c4 = SpotifyController(
        osascript_runner=fail_osa,
        open_runner=ok_open,
        press_keys_fn=lambda k: {"ok": False, "error": "CGEvent blocked"},
        settle_sec=0.0,
    )
    r4 = await c4.control("pause")
    assert r4 is not None
    assert r4["ok"] is False
    assert r4["detail"] == "spotify_keyboard_failed:pause"


def test_should_target_spotify_rules() -> None:
    assert should_target_spotify("play Spotify") is True
    assert should_target_spotify("play Apple Music", front_app="Spotify") is False
    assert should_target_spotify("next song", front_app="Spotify") is True
    assert should_target_spotify("next song", front_app="Music") is False
    assert should_target_spotify("pause", recent_apps=["Spotify", "Notes"]) is True
    assert should_target_spotify("pause", recent_apps=["Music", "Spotify"]) is False
    assert should_target_spotify("play", preferred_apps={"music": "Spotify"}) is True
    assert (
        should_target_spotify("play", preferred_apps={"music": "Apple Music"}, spotify_running=True)
        is False
    )
    assert should_target_spotify("play", spotify_running=True) is True
    assert should_target_spotify("play", spotify_running=False) is False


# ---------------------------------------------------------------------------
# 2. XPC-Helper-Proof App Reopen Guard
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("requested", "detail", "expected"),
    [
        ("Notes", "Activated LinkedNotesUIService", True),
        ("Google Chrome", "Activated Google Chrome Helper (Renderer)", True),
        ("Spotify", "Activated SpotifyWebHelper", True),
        ("Notes", "Activated com.apple.Notes.WidgetExtension", True),
        ("Notes", "Activated CoreSpotlightDaemon", True),
        ("Notes", "Activated UserEventAgent", True),
        ("Notes", "Activated NotesXPC", True),
        ("Notes", "Activated QuickLookViewService", True),
        ("Notes", "Activated BipOverlay", True),
        ("Spotify", "Activated Spotify (0 windows)", True),
        ("Spotify", "Activated Spotify - no visible windows", True),
        ("Notes", "Activated Notes", False),
        ("Spotify", "Activated Spotify", False),
        ("Chrome", "Activated Google Chrome", False),
        ("Slack", "Activated Slack", False),
        ("Visual Studio Code", "Activated Visual Studio Code", False),
        ("Notes", "", False),
    ],
)
def test_is_suspicious_helper_activation(requested: str, detail: str, expected: bool) -> None:
    assert is_suspicious_helper_activation(requested, detail) is expected


def test_is_background_helper_detail_and_name() -> None:
    assert is_background_helper_detail("Activated LinkedNotesUIService") is True
    assert is_background_helper_detail("Activated Code Helper (GPU)") is True
    assert is_background_helper_detail("Activated Notes") is False
    assert is_background_helper_name("LinkedNotesUIService") is True
    assert is_background_helper_name("BipOverlay") is True
    assert is_background_helper_name("BipNative") is True
    assert is_background_helper_name("Spotify") is False
    assert is_background_helper_name("Notes") is False


@pytest.mark.asyncio
async def test_reopen_app_window_canonicalizes_and_runs_static_open_argv() -> None:
    seen: list[tuple[str, ...]] = []

    async def fake_runner(argv: tuple[str, ...]) -> tuple[int, str, str]:
        seen.append(argv)
        return (0, "", "")

    res1 = await reopen_app_window("chrome", runner=fake_runner)
    assert res1["ok"] is True
    assert res1["app"] == "Google Chrome"
    assert res1["detail"] == "reopened:Google Chrome"
    assert res1["argv"] == ["/usr/bin/open", "-na", "Google Chrome", "--args", "--profile-directory=Profile 1"]

    res2 = await reopen_regular_app("Notes", runner=fake_runner)
    assert res2["ok"] is True
    assert res2["app"] == "Notes"

    res3 = await reopen_app_window("browser", runner=fake_runner, preferred_apps={"browser": "Arc"})
    assert res3["ok"] is True
    assert res3["app"] == "Arc"

    assert seen == [
        ("/usr/bin/open", "-na", "Google Chrome", "--args", "--profile-directory=Profile 1"),
        ("/usr/bin/open", "-a", "Notes"),
        ("/usr/bin/open", "-a", "Arc"),
    ]


@pytest.mark.asyncio
async def test_reopen_app_window_handles_open_failure() -> None:
    async def fail_runner(argv: tuple[str, ...], timeout: float) -> tuple[int, str, str]:
        return (1, "", "Unable to find application named 'NonexistentApp'")

    res = await reopen_app_window("NonexistentApp", runner=fail_runner)
    assert res["ok"] is False
    assert res["detail"] == "reopen_failed:NonexistentApp"
    assert "NonexistentApp" in res["error"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad_name",
    [
        "",
        "   ",
        "../Spotify",
        "Notes/..",
        "/Applications/Notes.app",
        "Notes\\evil",
        "-a",
        "--args",
        "-n",
        "Spotify; rm -rf /",
        "Notes$(whoami)",
        "Notes`id`",
        "Notes | cat /etc/passwd",
        "Notes\x00",
        "Notes\nid",
        "A" * 65,
    ],
)
async def test_reopen_app_window_rejects_injection_and_invalid_names(bad_name: str) -> None:
    called = False

    async def should_not_run(argv: tuple[str, ...], timeout: float) -> tuple[int, str, str]:
        nonlocal called
        called = True
        return (0, "", "")

    with pytest.raises(ValueError):
        validate_app_name(bad_name)

    with pytest.raises(ValueError):
        await reopen_app_window(bad_name, runner=should_not_run)

    assert called is False


def test_canonicalize_app_name() -> None:
    assert canonicalize_app_name("chrome") == "Google Chrome"
    assert canonicalize_app_name("VS Code") == "Visual Studio Code"
    assert canonicalize_app_name("apple notes") == "Notes"
    assert canonicalize_app_name("browser", preferred_apps={"browser": "Arc"}) == "Arc"


# ---------------------------------------------------------------------------
# 3. Pronoun & Window-Target Resolver
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("utterance", "args", "front_app", "recent_apps", "preferred_apps", "expected"),
    [
        # Live MBP trace: "open Spotify", then "put it on the screen"
        ("put it on the screen", {"layout": "center"}, "Terminal", ["Spotify"], {}, "Spotify"),
        (
            "put it on the left",
            {"layout": "left_half"},
            "LinkedNotesUIService",
            ["Notes", "Spotify"],
            {},
            "Notes",
        ),
        (
            "move that to the right",
            {"layout": "right_half"},
            "BipOverlay",
            ["Google Chrome"],
            {},
            "Google Chrome",
        ),
        ("maximize the window", {"layout": "maximize"}, "BipNative", ["Slack"], {}, "Slack"),
        ("center this", {"layout": "center"}, "", ["LinkedNotesUIService", "Notes"], {}, "Notes"),
        # Model emitted literal pronoun in args["app"]
        (
            "put it on the left",
            {"layout": "left_half", "app": "it"},
            "Terminal",
            ["Spotify"],
            {},
            "Spotify",
        ),
        # Explicit args["app"] canonicalized
        (
            "put chrome on the left",
            {"layout": "left_half", "app": "chrome"},
            "Terminal",
            ["Spotify"],
            {},
            "Google Chrome",
        ),
        (
            "put my browser on the right",
            {"layout": "right_half", "app": "browser"},
            "Terminal",
            [],
            {"browser": "Arc"},
            "Arc",
        ),
        # Real user front_app kept for pronoun reference
        ("put it on the left", {"layout": "left_half"}, "Slack", ["Spotify"], {}, "Slack"),
        # Explicit app in utterance when model omitted args["app"]
        ("put Spotify on the screen", {"layout": "center"}, "Terminal", ["Notes"], {}, "Spotify"),
        # XPC/overlay helper front_app even without pronoun resolves to recent real app
        ("maximize", {"layout": "maximize"}, "LinkedNotesUIService", ["Notes"], {}, "Notes"),
        ("center", {"layout": "center"}, "BipOverlay", ["Spotify"], {}, "Spotify"),
        # Terminal without pronoun does not hijack another app
        ("maximize", {"layout": "maximize"}, "Terminal", ["Spotify"], {}, None),
        # No recent real apps available
        (
            "put it on the screen",
            {"layout": "center"},
            "BipNative",
            ["LinkedNotesUIService"],
            {},
            None,
        ),
    ],
)
def test_resolve_window_target_app(
    utterance: str,
    args: dict[str, object],
    front_app: str,
    recent_apps: list[str],
    preferred_apps: dict[str, str],
    expected: str | None,
) -> None:
    assert (
        resolve_window_target_app(utterance, args, front_app, recent_apps, preferred_apps)
        == expected
    )


# ---------------------------------------------------------------------------
# 4. Compound Dual-Window Split Helper
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("utterance", "preferred_apps", "expected"),
    [
        (
            "put Chrome on the left and Notes on the right",
            None,
            [
                {"app": "Google Chrome", "layout": "left_half"},
                {"app": "Notes", "layout": "right_half"},
            ],
        ),
        (
            "put Spotify left and Slack right",
            None,
            [
                {"app": "Spotify", "layout": "left_half"},
                {"app": "Slack", "layout": "right_half"},
            ],
        ),
        (
            "put Notes on the right and Spotify on the left",
            None,
            [
                {"app": "Notes", "layout": "right_half"},
                {"app": "Spotify", "layout": "left_half"},
            ],
        ),
        (
            "snap Visual Studio Code to the left half and Google Chrome to the right half",
            None,
            [
                {"app": "Visual Studio Code", "layout": "left_half"},
                {"app": "Google Chrome", "layout": "right_half"},
            ],
        ),
        (
            "Chrome left, Notes right, please",
            None,
            [
                {"app": "Google Chrome", "layout": "left_half"},
                {"app": "Notes", "layout": "right_half"},
            ],
        ),
        (
            "put my browser on the left and my editor on the right",
            {"browser": "Arc", "editor": "Cursor"},
            [
                {"app": "Arc", "layout": "left_half"},
                {"app": "Cursor", "layout": "right_half"},
            ],
        ),
        (
            "split Chrome and Notes side by side",
            None,
            [
                {"app": "Google Chrome", "layout": "left_half"},
                {"app": "Notes", "layout": "right_half"},
            ],
        ),
        (
            "split screen Spotify and Slack",
            None,
            [
                {"app": "Spotify", "layout": "left_half"},
                {"app": "Slack", "layout": "right_half"},
            ],
        ),
    ],
)
def test_detect_dual_window_split_matches(
    utterance: str,
    preferred_apps: dict[str, str] | None,
    expected: list[dict[str, str]],
) -> None:
    assert detect_dual_window_split(utterance, preferred_apps=preferred_apps) == expected


@pytest.mark.parametrize(
    "utterance",
    [
        "",
        "put Chrome on the left",
        "put Chrome on the left and Notes on the left",
        "put Chrome on the left and Chrome on the right",
        "turn left and then go right",
        "open Spotify and play music",
        "put it on the left and Notes on the right",
        "put ../evil on the left and Notes on the right",
        "put Chrome;id on the left and Notes on the right",
        "put LinkedNotesUIService on the left and Notes on the right",
    ],
)
def test_detect_dual_window_split_rejects_non_splits_and_invalid_inputs(utterance: str) -> None:
    assert detect_dual_window_split(utterance) is None


# ---------------------------------------------------------------------------
# 5. Module Security & Hygiene Invariants
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad_argv",
    [
        (),
        ("/bin/sh", "-c", "id"),
        ("osascript", "-e", 'tell application "Spotify" to play'),
        ("/usr/bin/osascript", "-e", 'tell application "Terminal" to quit'),
        ("/usr/bin/open", "-a", "-n"),
        ("/usr/bin/open", "-a", "../Spotify"),
        ("/usr/bin/open", "-a", "Spotify; id"),
        ("/usr/bin/open", "-g", "Spotify"),
    ],
)
async def test_run_static_subprocess_rejects_non_allowlisted_commands(
    bad_argv: tuple[str, ...],
) -> None:
    with pytest.raises(ValueError):
        await run_static_subprocess(bad_argv)


def test_media_and_apps_module_has_zero_bare_asserts_and_zero_shell_invocation() -> None:
    mod_path = pathlib.Path(__file__).resolve().parent.parent / "core" / "media_and_apps.py"
    source = mod_path.read_text(encoding="utf-8")
    assert ("shell" + "=True") not in source
    assert ("os." + "system(") not in source
    tree = ast.parse(source, filename=str(mod_path))
    asserts = [node for node in ast.walk(tree) if isinstance(node, ast.Assert)]
    assert asserts == []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "create_subprocess_exec"
        ):
            assert not any(isinstance(arg, ast.Starred) for arg in node.args)
