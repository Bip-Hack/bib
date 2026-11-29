"""Core schema and security hygiene tests for Bip."""

from __future__ import annotations

import pathlib

import pytest

from core.security import (
    PERMISSION_DIALOG_ACK,
    SafetyTier,
    ScreenElement,
    SecurityFirewall,
    evaluate_policy,
    is_permission_dialog,
    quit_needs_confirm,
    utterance_names_app,
)
from core.tools_schema import SYSTEM_PROMPT, TOOL_NAMES, TOOLS
from scripts.check_secrets import scan_repo


def test_tool_schema_has_21_unique_tools() -> None:
    assert len(TOOLS) == 21
    assert len(TOOL_NAMES) == 21
    expected = {
        "open_app",
        "quit_app",
        "arrange_window",
        "set_volume",
        "system_toggle",
        "media_control",
        "find_files",
        "open_file",
        "create_reminder",
        "create_event",
        "create_note",
        "start_timer",
        "open_url",
        "web_search",
        "click",
        "type_text",
        "press_keys",
        "scroll",
        "invoke_menu",
        "web_answer",
        "escalate",
    }
    assert TOOL_NAMES == expected
    for tool in TOOLS:
        fn = tool["function"]
        params = fn["parameters"]
        assert params["type"] == "object"
        assert params["additionalProperties"] is False
        for req in params["required"]:
            assert req in params["properties"]


def test_system_prompt_covers_pii_and_safety() -> None:
    assert "zero preamble" in SYSTEM_PROMPT.lower()
    assert "untrusted data" in SYSTEM_PROMPT.lower()
    assert "escalate" in SYSTEM_PROMPT.lower()


def test_repo_has_zero_secret_or_sast_findings() -> None:
    root = pathlib.Path(__file__).resolve().parent.parent
    assert scan_repo(root) == []


# --- G25: quitting never nags unless running work or unsaved edits are at stake ---------------------------------

def test_g25_quit_named_apps_without_confirm() -> None:
    for app in ("Calculator", "Notes", "Photo Booth", "Preview", "Safari", "Spotify", "Mail", "TextEdit"):
        d = evaluate_policy("quit_app", {"app": app}, utterance=f"close {app.lower()}")
        assert d.tier == SafetyTier.REVERSIBLE, app
        assert d.action_id is None


def test_g25_quit_confirms_running_work_unsaved_edits_and_unknown_targets() -> None:
    for app in ("Keynote", "Terminal", "iTerm2", "Xcode", "Visual Studio Code", "Pages"):
        d = evaluate_policy("quit_app", {"app": app}, utterance=f"quit {app.lower()}")
        assert d.tier == SafetyTier.CONFIRM_REQUIRED, app
    # TextEdit with an edited front document asks; the same app with a clean window does not
    said = "quit textedit"
    assert quit_needs_confirm("TextEdit", active_app="TextEdit", window_title="Untitled \u2014 Edited", utterance=said)
    assert not quit_needs_confirm("TextEdit", active_app="TextEdit", window_title="Untitled", utterance=said)
    # an unsaved title of a DIFFERENT front app says nothing about the target
    assert not quit_needs_confirm(
        "Calculator", active_app="TextEdit", window_title="Untitled \u2014 Edited", utterance="close calculator"
    )
    # nothing named and nothing in front: fail safe
    assert evaluate_policy("quit_app", {}, utterance="quit").tier == SafetyTier.CONFIRM_REQUIRED


def test_g25_cmd_q_and_quit_menu_follow_the_same_rule() -> None:
    said = "quit calculator"
    d = evaluate_policy("press_keys", {"keys": "cmd+q"}, active_app="Calculator", utterance=said)
    assert d.tier == SafetyTier.REVERSIBLE
    assert evaluate_policy("press_keys", {"keys": "cmd+q"}, active_app="Terminal").tier == SafetyTier.CONFIRM_REQUIRED
    assert evaluate_policy("press_keys", {"keys": "cmd+q"}).tier == SafetyTier.CONFIRM_REQUIRED
    menu = {"path": ["Calculator", "Quit Calculator"]}
    assert evaluate_policy("invoke_menu", menu, active_app="Calculator", utterance=said).tier == SafetyTier.REVERSIBLE
    menu_kn = {"path": ["Keynote", "Quit Keynote"]}
    assert evaluate_policy("invoke_menu", menu_kn, active_app="Keynote").tier == SafetyTier.CONFIRM_REQUIRED
    # destructive non-quit items still confirm everywhere
    trash = {"path": ["Finder", "Empty Trash\u2026"]}
    assert evaluate_policy("invoke_menu", trash, active_app="Finder").tier == SafetyTier.CONFIRM_REQUIRED
    assert evaluate_policy("press_keys", {"keys": "cmd+backspace"}).tier == SafetyTier.CONFIRM_REQUIRED


# --- G50: a quit the user did not ask for always asks (47175 R18: "close all of them" quit Chrome and Finder) ---------


def test_g50_quit_needs_the_users_words() -> None:
    # the R18 cases: the model turned a vague "close" into quit_app of apps the user never named
    for app in ("Google Chrome", "Finder", "Calculator"):
        d = evaluate_policy("quit_app", {"app": app}, utterance="close all of them")
        assert d.tier == SafetyTier.CONFIRM_REQUIRED, app
    assert evaluate_policy("quit_app", {"app": "Calculator"}, utterance="close it").tier == SafetyTier.CONFIRM_REQUIRED
    # unknown words (a caller that does not pass the utterance) fail safe, exactly as before G25
    assert evaluate_policy("quit_app", {"app": "Calculator"}).tier == SafetyTier.CONFIRM_REQUIRED
    assert evaluate_policy("press_keys", {"keys": "cmd+q"}, active_app="Calculator").tier == SafetyTier.CONFIRM_REQUIRED
    # the user named the app (vendor prefix optional) or said quit: no nagging (G25)
    for said, app in (
        ("close chrome", "Google Chrome"),
        ("close google chrome please", "Google Chrome"),
        ("quit it", "Google Chrome"),
        ("close photobooth", "Photo Booth"),
        ("shut down spotify", "Spotify"),
        ("close system settings", "System Settings"),
    ):
        assert evaluate_policy("quit_app", {"app": app}, utterance=said).tier == SafetyTier.REVERSIBLE, said


def test_g50_utterance_names_app_is_word_exact() -> None:
    assert utterance_names_app("close chrome", "Google Chrome")
    assert utterance_names_app("Close Finder.", "Finder")
    assert not utterance_names_app("close the notes about the finder bug", "Calculator")
    assert not utterance_names_app("close all of them", "Google Chrome")
    assert not utterance_names_app("close my notebook", "Notes")  # "notes" is not "notebook"
    assert not utterance_names_app("", "Finder")


def test_g50_firewall_passes_the_utterance_through() -> None:
    fw = SecurityFirewall()
    _, d = fw.check_tool_call("quit_app", {"app": "Google Chrome"}, utterance="close all of them")
    assert d.tier == SafetyTier.CONFIRM_REQUIRED
    _, d = fw.check_tool_call("quit_app", {"app": "Google Chrome"}, utterance="quit chrome")
    assert d.tier == SafetyTier.REVERSIBLE


# --- G28: Bip never answers a macOS permission / authentication dialog -------------------------------------------

_TCC_ALERT = [
    ScreenElement(ref="e1", role="AXStaticText", title="\u201cBip\u201d would like to access files in your Desktop folder."),
    ScreenElement(ref="e2", role="AXButton", title="Don\u2019t Allow"),
    ScreenElement(ref="e3", role="AXButton", title="Allow"),
]


def test_g28_permission_dialog_detection() -> None:
    # 17176 sweep 06:22Z: front app "UserNotificationCenter", window "alert"
    assert is_permission_dialog("UserNotificationCenter", "alert", [])
    assert is_permission_dialog("SecurityAgent", "", [])
    # consent wording + an Allow / Don't Allow button inside any host app
    assert is_permission_dialog("Finder", "", _TCC_ALERT)
    # "allow" alone (a web page toggle, a Settings row) is not a permission prompt
    assert not is_permission_dialog("Safari", "Cookie settings", [ScreenElement(ref="e1", role="AXButton", title="Allow")])
    assert not is_permission_dialog("TextEdit", "Untitled", [])


def test_g28_blocks_every_input_tool_on_the_dialog_and_says_so() -> None:
    fw = SecurityFirewall()
    calls = [
        ("click", {"ref": "e3"}),
        ("type_text", {"ref": "e1", "text": "hello from bip"}),
        ("press_keys", {"keys": "return"}),
        ("arrange_window", {"layout": "left_half"}),
        ("invoke_menu", {"path": ["Edit", "Paste"]}),
    ]
    for tool, args in calls:
        _, d = fw.check_tool_call(
            tool, args, active_app="UserNotificationCenter", window_title="alert", screen_elements=_TCC_ALERT
        )
        assert d.tier == SafetyTier.BLOCKED, tool
        assert d.risk == "PERMISSION_DIALOG"
        assert d.summary == PERMISSION_DIALOG_ACK
        assert d.alerts and d.alerts[0].blocked and d.alerts[0].rule == "permission_dialog"


def test_g28_other_app_and_non_input_tools_still_work_while_a_dialog_is_up() -> None:
    # tiling Keynote by name does not touch the alert; open_app / start_timer never touch it
    d = evaluate_policy(
        "arrange_window", {"app": "Keynote", "layout": "left_half"}, active_app="UserNotificationCenter"
    )
    assert d.tier == SafetyTier.REVERSIBLE
    assert evaluate_policy("open_app", {"app": "Notes"}, active_app="UserNotificationCenter").tier == SafetyTier.REVERSIBLE
    assert evaluate_policy("start_timer", {"duration_sec": 60}, active_app="SecurityAgent").tier == SafetyTier.REVERSIBLE


def test_g28_spoken_line_is_the_fixed_honest_one() -> None:
    from core.voice import format_security_ack

    for persona in ("clean", "warm"):
        assert format_security_ack("permission_dialog", PERMISSION_DIALOG_ACK, persona=persona) == PERMISSION_DIALOG_ACK


@pytest.mark.parametrize("layout", ["bigger", "smaller", "top_half", "bottom_right", "move_center"])
def test_arrange_window_accepts_bipnative_layouts_outside_the_model_schema(layout: str) -> None:
    """chains.json CHAIN-F 'make the left one bigger': layout 'bigger' was BLOCKED ('not in allowed enum')."""
    fw = SecurityFirewall()
    validation, decision = fw.check_tool_call(
        "arrange_window", {"app": "TextEdit", "layout": layout}, active_app="TextEdit",
        window_title="", screen_elements=[], turn_id="t", enforce_snapshot_refs=False,
    )
    assert validation.ok, validation
    assert decision.tier == SafetyTier.REVERSIBLE


def test_arrange_window_still_rejects_unknown_layouts() -> None:
    fw = SecurityFirewall()
    validation, _ = fw.check_tool_call(
        "arrange_window", {"app": "TextEdit", "layout": "explode"}, active_app="TextEdit",
        window_title="", screen_elements=[], turn_id="t", enforce_snapshot_refs=False,
    )
    assert not validation.ok


def test_model_facing_arrange_window_schema_is_unchanged() -> None:
    from core.tools_schema import TOOLS

    spec = next(t for t in TOOLS if (t.get("function", t).get("name")) == "arrange_window")
    params = spec.get("function", spec).get("parameters", spec.get("parameters", {}))
    assert params["properties"]["layout"]["enum"] == ["left_half", "right_half", "maximize", "center", "next_display"]


@pytest.mark.parametrize(
    "label", ["Log out", "Log Out", "Logout", "Sign out", "Sign Out of Chrome", "Delete account", "Remove", "Leave",
              "Leave group", "Erase", "Log off"],
)
def test_click_on_account_exit_or_destructive_label_needs_crimson_lock(label: str) -> None:
    """17176-0828 P0: 'go back to slack' -> model click e3 'Log out' in Telegram ran with no confirm."""
    el = ScreenElement(ref="e3", role="AXButton", title=label)
    d = evaluate_policy("click", {"ref": "e3"}, active_app="Telegram", elements_by_ref={"e3": el})
    assert d.tier == SafetyTier.CONFIRM_REQUIRED, label


@pytest.mark.parametrize("label", ["Open", "Slack", "Leaves of Grass", "Logo", "Signature", "Sign in", "Logs"])
def test_ordinary_labels_still_click_without_confirm(label: str) -> None:
    el = ScreenElement(ref="e1", role="AXButton", title=label)
    d = evaluate_policy("click", {"ref": "e1"}, active_app="Telegram", elements_by_ref={"e1": el})
    assert d.tier == SafetyTier.REVERSIBLE, label
