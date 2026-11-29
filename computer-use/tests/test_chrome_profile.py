"""core.chrome_profile: every Chrome open goes to the personal profile in the MAIN Chrome; never Default, never a
--user-data-dir (T3 preview) Chrome, and no Apple Event to Chrome by name while several Chromes run (v1.0.4)."""

from __future__ import annotations

import pytest

from core import chrome_profile as cp
from core import desktop_control as dc
from core import email_showcase as es
from core import media_and_apps as ma

PS_MAIN_AND_TEMP = """
  501 /Applications/Google Chrome.app/Contents/MacOS/Google Chrome --user-data-dir=/var/folders/xy/T/t3-preview-1 --no-first-run
  502 /Applications/Google Chrome.app/Contents/Frameworks/Google Chrome Framework.framework/Helpers/Google Chrome Helper --type=renderer
  777 /Applications/Google Chrome.app/Contents/MacOS/Google Chrome
  903 /Applications/Google Chrome.app/Contents/MacOS/Google Chrome --user-data-dir=/tmp/t3-preview-2
  904 /usr/bin/python3 -m core.daemon
"""
PS_ONLY_TEMP = "\n".join(line for line in PS_MAIN_AND_TEMP.splitlines() if " 777 " not in line)
PROFILE_OPEN = ("/usr/bin/open", "-na", "Google Chrome", "--args", "--profile-directory=Profile 1")


def test_main_pid_skips_temp_instances_and_helpers() -> None:
    assert cp.chrome_processes(PS_MAIN_AND_TEMP) == [(501, True), (777, False), (903, True)]
    assert cp.main_chrome_pid(PS_MAIN_AND_TEMP) == 777
    assert cp.main_chrome_pid(PS_ONLY_TEMP) is None
    assert cp.is_users_chrome(777, PS_MAIN_AND_TEMP)
    assert not cp.is_users_chrome(501, PS_MAIN_AND_TEMP) and not cp.is_users_chrome(903, PS_MAIN_AND_TEMP)
    assert cp.has_multiple_chromes(PS_MAIN_AND_TEMP) and not cp.has_multiple_chromes("")


def test_profile_never_default(monkeypatch: pytest.MonkeyPatch) -> None:
    assert cp.chrome_profile({}) == "Profile 1"
    for bad in ("Default", " default ", "", "../x", "--user-data-dir=/tmp/x", "a/b"):
        assert cp.chrome_profile({"BIP_CHROME_PROFILE": bad}) == "Profile 1", bad
    assert cp.chrome_profile({"BIP_CHROME_PROFILE": "Profile 3"}) == "Profile 3"
    assert cp.open_argv("https://www.youtube.com", profile="Default") == PROFILE_OPEN + ("https://www.youtube.com",)
    assert cp.is_profile_open_argv(PROFILE_OPEN) and cp.is_profile_open_argv(PROFILE_OPEN + ("https://x.example",))
    assert not cp.is_profile_open_argv(PROFILE_OPEN[:4] + ("--profile-directory=Default",))
    assert not cp.is_profile_open_argv(PROFILE_OPEN + ("file:///etc/passwd",))
    # Gmail falls back to the one Chrome value
    assert es.gmail_profile({"BIP_CHROME_PROFILE": "Profile 4"}) == "Profile 4"
    assert es.gmail_profile({"BIP_GMAIL_PROFILE": "Profile 2", "BIP_CHROME_PROFILE": "Profile 4"}) == "Profile 2"
    assert es.gmail_profile({"BIP_CHROME_PROFILE": "Default"}) == "Profile 1"


def _runner(seen: list[tuple[str, ...]], windows: str = "1"):
    def run(argv: tuple[str, ...], timeout: float = 4.0) -> tuple[int, str, str]:
        seen.append(tuple(argv))
        return (0, windows if argv[0] == "/usr/bin/osascript" else "", "")

    return run


def _no_temp_or_default(seen: list[tuple[str, ...]]) -> None:
    flat = " ".join(" ".join(a) for a in seen)
    assert "Default" not in flat and "user-data-dir" not in flat and "501" not in flat and "903" not in flat


@pytest.mark.parametrize("ps", [PS_MAIN_AND_TEMP, PS_ONLY_TEMP, ""])
def test_desktop_control_url_opens_use_the_profile_launcher(monkeypatch: pytest.MonkeyPatch, ps: str) -> None:
    monkeypatch.setattr(cp, "read_ps", lambda: ps)
    seen: list[tuple[str, ...]] = []
    rc, _o, _e = dc._run_cmd(("/usr/bin/open", "-a", "Google Chrome", "--", "https://www.youtube.com"),
                             runner=_runner(seen))
    assert rc == 0 and seen == [PROFILE_OPEN + ("https://www.youtube.com",)]
    _no_temp_or_default(seen)


def test_open_chrome_activates_the_main_pid_without_an_extra_window(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cp, "read_ps", lambda: PS_MAIN_AND_TEMP)
    seen: list[tuple[str, ...]] = []
    rc, out, _e = dc._run_cmd(("/usr/bin/open", "-a", "Google Chrome"), runner=_runner(seen, windows="2"))
    assert rc == 0 and out == "Activated Google Chrome"
    assert seen == [("/usr/bin/osascript", "-e", cp.ACTIVATE_PID_AS, "--", "777")]
    assert 'tell application "Google Chrome"' not in cp.ACTIVATE_PID_AS


def test_windowless_main_chrome_gets_one_profile_window(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cp, "read_ps", lambda: PS_MAIN_AND_TEMP)
    seen: list[tuple[str, ...]] = []
    dc._run_cmd(("/usr/bin/open", "-a", "Google Chrome"), runner=_runner(seen, windows="0"))
    assert seen == [("/usr/bin/osascript", "-e", cp.ACTIVATE_PID_AS, "--", "777"), PROFILE_OPEN]


def test_open_chrome_with_only_temp_instances_launches_the_profile(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cp, "read_ps", lambda: PS_ONLY_TEMP)
    seen: list[tuple[str, ...]] = []
    dc._run_cmd(("/usr/bin/open", "-a", "chrome"), runner=_runner(seen))
    assert seen == [PROFILE_OPEN]
    _no_temp_or_default(seen)


def test_other_apps_unchanged() -> None:
    seen: list[tuple[str, ...]] = []
    dc._run_cmd(("/usr/bin/open", "-a", "Notes"), runner=_runner(seen))
    assert seen == [("/usr/bin/open", "-a", "Notes")]


def test_no_apple_event_to_chrome_by_name_while_several_chromes_run(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[str, ...]] = []
    monkeypatch.setattr(cp, "read_ps", lambda: PS_MAIN_AND_TEMP)
    rc, _o, err = dc._run_static_osascript(dc._CHROME_SCROLL_TOP_AS, runner=_runner(seen))
    assert rc != 0 and seen == [] and "Chrome" in err
    monkeypatch.setattr(cp, "read_ps", lambda: PS_MAIN_AND_TEMP.replace("501", "x501").replace("903", "x903"))
    rc, _o, _e = dc._run_static_osascript(dc._CHROME_SCROLL_TOP_AS, runner=_runner(seen))
    assert rc == 0 and len(seen) == 1


async def test_reopen_app_window_chrome_uses_the_main_pid_or_the_profile(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[str, ...]] = []

    async def runner(argv: tuple[str, ...]) -> tuple[int, str, str]:
        seen.append(tuple(argv))
        return (0, "1" if argv[0] == "/usr/bin/osascript" else "", "")

    monkeypatch.setattr(cp, "read_ps", lambda: PS_MAIN_AND_TEMP)
    res = await ma.reopen_app_window("chrome", runner=runner)
    assert res["ok"] and seen == [("/usr/bin/osascript", "-e", cp.ACTIVATE_PID_AS, "--", "777")]
    seen.clear()
    monkeypatch.setattr(cp, "read_ps", lambda: PS_ONLY_TEMP)
    res = await ma.reopen_app_window("google chrome", runner=runner)
    assert res["ok"] and seen == [PROFILE_OPEN]
    _no_temp_or_default(seen)


async def test_static_subprocess_shapes_accept_only_safe_chrome_argv() -> None:
    with pytest.raises(ValueError):
        await ma.run_static_subprocess(("/usr/bin/open", "-na", "Google Chrome", "--args", "--profile-directory=Default"))
    with pytest.raises(ValueError):
        await ma.run_static_subprocess(("/usr/bin/osascript", "-e", cp.ACTIVATE_PID_AS, "--", "7; rm"))
    with pytest.raises(ValueError):
        dc._run_cmd(("/usr/bin/open", "-na", "Google Chrome", "--args", "--profile-directory=Default"))


