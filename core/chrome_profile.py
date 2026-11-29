"""core.chrome_profile: every Chrome open goes to the user's personal profile in the MAIN Chrome (v1.0.4).

- One config value: BIP_CHROME_PROFILE (default "Profile 1"). "Default" is an employer account and is never
  opened; '/', NUL and a leading '-' fall back to the default too.
- `open -na "Google Chrome" --args --profile-directory=<profile> [url]` hands off to the running main Chrome or
  starts it. Chromes started with a temporary `--user-data-dir` (T3's preview browsers) are never the user's.
- The Swift twin is swift/Sources/BipNativeCore/ChromeProfile.swift (open_url, web_search, open_app, window chords).
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Mapping, Sequence

APP_NAME = "Google Chrome"
BUNDLE_ID = "com.google.Chrome"
DEFAULT_PROFILE = "Profile 1"
_MAIN_BINARY = "/Google Chrome.app/Contents/MacOS/Google Chrome"


def _safe(raw: str) -> str:
    raw = str(raw or "").strip()
    if not raw or raw.lower() == "default" or "/" in raw or "\x00" in raw or raw.startswith("-"):
        return ""
    return raw


def chrome_profile(env: Mapping[str, str] | None = None) -> str:
    e = env if env is not None else os.environ
    return _safe(e.get("BIP_CHROME_PROFILE", "")) or DEFAULT_PROFILE


def open_argv(url: str | None = None, profile: str | None = None) -> tuple[str, ...]:
    prof = _safe(profile or "") or chrome_profile()
    argv: tuple[str, ...] = ("/usr/bin/open", "-na", APP_NAME, "--args", f"--profile-directory={prof}")
    return argv + ((url,) if url else ())


def is_chrome_name(app: str) -> bool:
    return str(app or "").strip().lower() in {"google chrome", "chrome", BUNDLE_ID.lower()}


def rewrite_open_argv(argv: Sequence[str]) -> tuple[str, ...]:
    """`/usr/bin/open -a "Google Chrome" [-- url]` -> the profile launcher; anything else unchanged."""
    a = tuple(argv)
    if len(a) >= 3 and a[0] == "/usr/bin/open" and a[1] == "-a" and is_chrome_name(a[2]):
        if len(a) == 3:
            return open_argv(None)
        if len(a) == 5 and a[3] == "--":
            return open_argv(a[4])
    return a


def is_profile_open_argv(argv: Sequence[str]) -> bool:
    a = tuple(argv)
    return (
        len(a) in (5, 6)
        and a[:4] == ("/usr/bin/open", "-na", APP_NAME, "--args")
        and a[4].startswith("--profile-directory=")
        and bool(_safe(a[4].split("=", 1)[1]))
        and (len(a) == 5 or a[5].startswith(("https://", "http://")))
    )


def chrome_processes(ps_output: str) -> list[tuple[int, bool]]:
    """`(pid, is_temp)` of Chrome main processes in `ps -axo pid=,command=` output (helpers excluded)."""
    out: list[tuple[int, bool]] = []
    for line in str(ps_output or "").splitlines():
        line = line.strip()
        pid_s, _, cmd = line.partition(" ")
        if not pid_s.isdigit():
            continue
        idx = cmd.find(_MAIN_BINARY)
        if idx < 0:
            continue
        rest = cmd[idx + len(_MAIN_BINARY):]
        if rest[:1] not in ("", " ") or "--type=" in rest:
            continue
        out.append((int(pid_s), "--user-data-dir" in rest))
    return out


def main_chrome_pid(ps_output: str) -> int | None:
    return next((pid for pid, temp in chrome_processes(ps_output) if not temp), None)


def is_users_chrome(pid: int, ps_output: str) -> bool:
    """False for a --user-data-dir (temp) Chrome: it is never the user's Chrome."""
    return main_chrome_pid(ps_output) == int(pid)


# Brings one process to the front by unix id (System Events, never an Apple Event to Chrome by name) and returns
# its window count, so a windowless main Chrome gets one new window in the profile and nothing more.
ACTIVATE_PID_AS = (
    "on run argv\n"
    "    set targetPid to (item 1 of argv) as integer\n"
    '    tell application "System Events"\n'
    "        set p to first process whose unix id is targetPid\n"
    "        set frontmost of p to true\n"
    "        return (count of windows of p) as text\n"
    "    end tell\n"
    "end run"
)


def is_open_a_chrome(argv: Sequence[str]) -> bool:
    a = tuple(argv)
    return len(a) >= 3 and a[0] == "/usr/bin/open" and a[1] == "-a" and is_chrome_name(a[2]) and (
        len(a) == 3 or (len(a) == 5 and a[3] == "--")
    )


def plan_chrome_open(argv: Sequence[str], ps_output: str) -> tuple[str, ...]:
    """`open -a Chrome` -> activate the MAIN Chrome's pid when it runs (no URL), else the profile launcher."""
    a = tuple(argv)
    url = a[4] if len(a) == 5 else None
    pid = main_chrome_pid(ps_output)
    if url is None and pid is not None:
        return ("/usr/bin/osascript", "-e", ACTIVATE_PID_AS, "--", str(int(pid)))
    return open_argv(url)


def has_multiple_chromes(ps_output: str) -> bool:
    """Main + temp (--user-data-dir) Chromes: an Apple Event to "Google Chrome" by name may hit the wrong one."""
    return len(chrome_processes(ps_output)) > 1


CHROME_TELL = 'tell application "Google Chrome"'


def read_ps() -> str:
    try:
        res = subprocess.run(["/bin/ps", "-axo", "pid=,command="], capture_output=True, text=True, timeout=2.0,
                             check=False)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return res.stdout or ""


__all__ = [
    "ACTIVATE_PID_AS",
    "APP_NAME",
    "DEFAULT_PROFILE",
    "chrome_processes",
    "chrome_profile",
    "has_multiple_chromes",
    "is_open_a_chrome",
    "is_profile_open_argv",
    "is_users_chrome",
    "main_chrome_pid",
    "open_argv",
    "plan_chrome_open",
    "rewrite_open_argv",
]
