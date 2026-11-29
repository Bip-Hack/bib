"""System Settings panes: deterministic route (0 model calls), pane URL, verified window title."""

from __future__ import annotations

import asyncio
import pathlib
import re
from typing import Any

import pytest

from core.desktop_control import (
    SETTINGS_PANES,
    EpisodicContext,
    detect_desktop_intent,
    execute_desktop_intent,
    match_settings_pane,
    settings_pane_url,
    settings_title_matches,
)

# Every pane id verified read-only on macOS 26.5.2 (ExtensionKit CFBundleIdentifier + Sidebar.plist).
VERIFIED_IDS = {
    "Bluetooth": "com.apple.BluetoothSettings",
    "Wi-Fi": "com.apple.wifi-settings-extension",
    "VPN": "com.apple.NetworkExtensionSettingsUI.NESettingsUIExtension",
    "Network": "com.apple.Network-Settings.extension",
    "Battery": "com.apple.Battery-Settings.extension",
    "Sound": "com.apple.Sound-Settings.extension",
    "Displays": "com.apple.Displays-Settings.extension",
    "Notifications": "com.apple.Notifications-Settings.extension",
    "Focus": "com.apple.Focus-Settings.extension",
    "Privacy & Security": "com.apple.settings.PrivacySecurity.extension",
    "Appearance": "com.apple.Appearance-Settings.extension",
    "Desktop & Dock": "com.apple.Desktop-Settings.extension",
    "Wallpaper": "com.apple.Wallpaper-Settings.extension",
    "Keyboard": "com.apple.Keyboard-Settings.extension",
    "Trackpad": "com.apple.Trackpad-Settings.extension",
    "Mouse": "com.apple.Mouse-Settings.extension",
    "General": "com.apple.systempreferences.GeneralSettings",
    "Software Update": "com.apple.Software-Update-Settings.extension",
    "Storage": "com.apple.settings.Storage",
    "Lock Screen": "com.apple.Lock-Screen-Settings.extension",
    "Control Center": "com.apple.ControlCenter-Settings.extension",
    "Users & Groups": "com.apple.Users-Groups-Settings.extension",
    "Screen Time": "com.apple.Screen-Time-Settings.extension",
    "Siri": "com.apple.Siri-Settings.extension",
    "Accessibility": "com.apple.Accessibility-Settings.extension",
    "Login Items": "com.apple.LoginItems-Settings.extension",
    "Date & Time": "com.apple.Date-Time-Settings.extension",
    "Sharing": "com.apple.Sharing-Settings.extension",
}


def test_pane_table_matches_verified_ids() -> None:
    assert {name: pid for name, pid, _a, _w in SETTINGS_PANES} == VERIFIED_IDS
    for _name, pid, _a, _w in SETTINGS_PANES:
        assert re.fullmatch(r"[A-Za-z0-9.\-]+", pid)
        assert settings_pane_url(pid) == f"x-apple.systempreferences:{pid}"


@pytest.mark.parametrize(
    ("utterance", "front", "pane"),
    [
        ("open bluetooth", "", "Bluetooth"),
        ("open Bluetooth settings", "Finder", "Bluetooth"),
        ("Bluetooth.", "", "Bluetooth"),
        ("bluetooth", "Google Chrome", "Bluetooth"),
        ("can you open wifi settings please", "", "Wi-Fi"),
        ("open Wi-Fi", "", "Wi-Fi"),
        ("go to the VPN", "System Settings", "VPN"),
        ("go to VPN", "System Settings", "VPN"),
        ("show battery", "System Settings", "Battery"),
        ("open sound settings", "", "Sound"),
        ("open keyboard", "System Settings", "Keyboard"),
        ("open wallpaper settings", "", "Wallpaper"),
        ("open privacy & security", "", "Privacy & Security"),
        ("open date and time", "", "Date & Time"),
        ("open the battery settings", "Slack", "Battery"),
        ("settings for bluetooth", "", "Bluetooth"),
        ("open general settings", "", "General"),
        ("go to screen time settings", "Finder", "Screen Time"),
        ("hey bip open login items", "", "Login Items"),
        ("open lock screen settings", "", "Lock Screen"),
    ],
)
def test_pane_utterances_route_to_settings_pane(utterance: str, front: str, pane: str) -> None:
    intent = detect_desktop_intent(utterance, front_app=front)
    assert intent is not None and intent.action == "settings_pane", utterance
    assert intent.params["pane"] == pane
    assert intent.params["url"] == f"x-apple.systempreferences:{VERIFIED_IDS[pane]}"


@pytest.mark.parametrize(
    ("utterance", "front"),
    [
        ("open settings", ""),  # plain Settings keeps opening System Settings
        ("open system settings", ""),
        ("turn bluetooth off", ""),  # toggles stay on system_toggle
        ("turn on wifi", ""),
        ("bluetooth off", ""),
        ("enable bluetooth", "System Settings"),
        ("disconnect vpn", ""),
        ("open sound", "Finder"),  # ambiguous panes need Settings in front or the word "settings"
        ("open keyboard", ""),
        ("open general", ""),
        ("go to network", "Google Chrome"),  # "go to" outside Settings is a browser/page verb
        ("set the wallpaper", ""),
        ("open bluetooth file exchange", ""),
        ("lock screen", ""),  # locks the screen (shortcut_action), not the pane
        ("open lock screen", "Finder"),
    ],
)
def test_non_pane_utterances_do_not_route(utterance: str, front: str) -> None:
    intent = detect_desktop_intent(utterance, front_app=front)
    assert intent is None or intent.action != "settings_pane", utterance


def test_other_desktop_routes_unchanged() -> None:
    assert detect_desktop_intent("open downloads").action == "open_folder"  # type: ignore[union-attr]
    assert detect_desktop_intent("take a screenshot").action == "take_screenshot"  # type: ignore[union-attr]


def test_title_matching_handles_macos_variants() -> None:
    assert settings_title_matches("Wi-Fi", "Wi\u2011Fi")
    assert settings_title_matches("Privacy & Security", "Privacy & Security")
    assert settings_title_matches("Siri", "Apple Intelligence & Siri")
    assert settings_title_matches("Login Items", "Login Items & Extensions")
    assert not settings_title_matches("VPN", "Battery")
    assert not settings_title_matches("VPN", "")


class _FakeRunner:
    def __init__(self, front_windows: list[str], open_rc: int = 0) -> None:
        self.calls: list[tuple[str, ...]] = []
        self.front_windows = list(front_windows)
        self.open_rc = open_rc

    def __call__(self, argv: tuple[str, ...], timeout: float = 0.0) -> tuple[int, str, str]:
        self.calls.append(tuple(argv))
        if argv[0] == "/usr/bin/open":
            return (self.open_rc, "", "" if self.open_rc == 0 else "boom")
        if argv[0] == "/usr/bin/osascript":
            out = self.front_windows.pop(0) if len(self.front_windows) > 1 else self.front_windows[0]
            return (0, out, "")
        raise AssertionError(f"unexpected argv {argv!r}")


def _run(intent: Any, runner: _FakeRunner, tmp_path: pathlib.Path) -> dict[str, Any]:
    ep = EpisodicContext(tmp_path / "ep.json")
    return asyncio.run(
        execute_desktop_intent(intent, episodic=ep, runner=runner, sleep_fn=lambda _s: None)
    )


def test_execute_opens_pane_url_and_verifies_title(tmp_path: pathlib.Path) -> None:
    intent = detect_desktop_intent("go to the VPN", front_app="System Settings")
    runner = _FakeRunner(["System Settings\nBattery", "System Settings\nVPN"])
    res = _run(intent, runner, tmp_path)
    assert res["ok"] is True and res["verified"] is True
    assert runner.calls[0] == (
        "/usr/bin/open",
        "--",
        "x-apple.systempreferences:com.apple.NetworkExtensionSettingsUI.NESettingsUIExtension",
    )
    assert res["window_title"] == "VPN"
    assert res["tools"] and res["tools"][0]["tool"] == "open"


def test_execute_fails_when_pane_never_shows(tmp_path: pathlib.Path) -> None:
    intent = detect_desktop_intent("open bluetooth")
    runner = _FakeRunner(["Finder\nDownloads"])
    res = _run(intent, runner, tmp_path)
    assert res["ok"] is False and res["verified"] is False
    assert res["spoken_ack"] == "Couldn't open Bluetooth settings."
    assert "Available" not in res["detail"]


def test_execute_reports_open_failure(tmp_path: pathlib.Path) -> None:
    intent = detect_desktop_intent("open bluetooth settings")
    res = _run(intent, _FakeRunner(["System Settings\nBluetooth"], open_rc=1), tmp_path)
    assert res["ok"] is False
    assert res["spoken_ack"] == "Couldn't open Bluetooth settings."


def test_match_settings_pane_direct() -> None:
    assert match_settings_pane("open bluetooth") == ("Bluetooth", "com.apple.BluetoothSettings")
    assert match_settings_pane("go to the vpn", front_app="System Settings") == (
        "VPN",
        "com.apple.NetworkExtensionSettingsUI.NESettingsUIExtension",
    )
    assert match_settings_pane("go to the vpn", front_app="Finder") is None
    assert match_settings_pane("turn wifi off") is None
