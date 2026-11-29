"""core.tcc_warmup (G42): one harmless Apple Event per installed app, hidden launch, quit only what it launched."""

from __future__ import annotations

import os
import subprocess
import sys

from core import tcc_preflight, tcc_warmup
from core.tcc_warmup import Ran


class FakeMac:
    """Records argv; `installed` / `running` / `answers` drive the replies."""

    def __init__(self, installed: set[str], running: set[str], answers: dict[str, Ran]) -> None:
        self.installed, self.running, self.answers = installed, set(running), answers
        self.calls: list[list[str]] = []

    def __call__(self, argv: list[str], timeout: float) -> Ran:
        self.calls.append(argv)
        tool = argv[0].rsplit("/", 1)[-1]
        if tool == "mdfind":
            bid = argv[1].split("'")[1]
            return Ran(0, f"/Applications/{bid}.app" if bid in self.installed else "", "")
        if tool == "lsappinfo":
            return Ran(0, '"pid"=1' if argv[-1] in self.running else "", "")
        if tool == "open":
            self.running.add(argv[-1])
            return Ran(0, "", "")
        if tool == "osascript":
            bid = argv[2].split('"')[1]
            if argv[2].endswith("to quit"):
                self.running.discard(bid)
                return Ran(0, "", "")
            return self.answers.get(bid, Ran(0, "name", ""))
        raise AssertionError(argv)


def test_only_installed_apps_get_one_harmless_event() -> None:
    mac = FakeMac(installed={"com.apple.finder", "com.apple.Notes"}, running={"com.apple.finder"}, answers={})
    summary = tcc_warmup.warm_all(run=mac, log=lambda line: None)
    events = [c[2] for c in mac.calls if c[0].endswith("osascript")]
    assert 'tell application id "com.apple.finder" to get name' in events
    assert 'tell application id "com.apple.Notes" to get name' in events
    assert all(e.endswith(("to get name", "to quit")) for e in events)  # nothing else is ever sent
    assert summary["granted"] == ["Finder", "Notes"]
    assert "Spotify" in summary["not_installed"] and "Google Chrome" in summary["not_installed"]


def test_hidden_launch_and_quit_only_what_it_launched() -> None:
    mac = FakeMac(installed={"com.apple.Notes", "com.apple.finder", "com.apple.systemevents"},
                  running=set(), answers={})
    notes = tcc_warmup.warm_one("Notes", "com.apple.Notes", mac, sleep=lambda s: None)
    assert ["/usr/bin/open", "-g", "-j", "-b", "com.apple.Notes"] in mac.calls  # hidden, background
    assert notes == {"app": "Notes", "result": "granted", "launched": "yes", "quit": "ok"}
    # Finder / System Events are never quit, even when the warm-up had to launch them
    for name, bid in (("Finder", "com.apple.finder"), ("System Events", "com.apple.systemevents")):
        out = tcc_warmup.warm_one(name, bid, mac, sleep=lambda s: None)
        assert "quit" not in out
    # an app that was already running is never quit
    mac2 = FakeMac(installed={"com.apple.Notes"}, running={"com.apple.Notes"}, answers={})
    out = tcc_warmup.warm_one("Notes", "com.apple.Notes", mac2, sleep=lambda s: None)
    assert out["launched"] == "no" and "quit" not in out
    assert not [c for c in mac2.calls if c[0].endswith("open")]


def test_denied_and_timeout_are_reported_not_hidden() -> None:
    denied = Ran(1, "", "execution error: Not authorized to send Apple events to Notes. (-1743)")
    mac = FakeMac(installed={"com.apple.Notes", "com.apple.Safari"}, running={"com.apple.Notes", "com.apple.Safari"},
                  answers={"com.apple.Notes": denied, "com.apple.Safari": Ran(124, "", "timeout")})
    assert tcc_warmup.warm_one("Notes", "com.apple.Notes", mac)["result"] == "denied"
    assert tcc_warmup.warm_one("Safari", "com.apple.Safari", mac)["result"] == "timeout"
    assert tcc_warmup.classify(Ran(1, "", "weird")) == "error"


def test_preflight_spawns_the_warmup_once_per_bipnative(tmp_path) -> None:  # type: ignore[no-untyped-def]
    spawned: list[list[str]] = []

    def popen(argv: list[str], **kw: object) -> None:
        spawned.append(argv)
        assert kw["start_new_session"] is True and "BIP_TCC_WARMUP" not in kw["env"]  # type: ignore[operator]

    marker = str(tmp_path / "tcc_warmup.spawned")
    assert tcc_preflight.spawn_warmup(popen=popen, marker=marker) == "spawned"
    assert tcc_preflight.spawn_warmup(popen=popen, marker=marker) == "already_ran"  # same parent (BipNative)
    assert len(spawned) == 1 and spawned[0][-2:] == ["-m", "core.tcc_warmup"]


def test_preflight_never_warms_up_unless_asked(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(tcc_preflight, "spawn_warmup", lambda **kw: (_ for _ in ()).throw(AssertionError("spawned")))
    env = {k: v for k, v in os.environ.items() if k != "BIP_TCC_WARMUP"}
    out = subprocess.run([sys.executable, "-m", "core.tcc_preflight"], capture_output=True,
                         text=True, timeout=20, check=True, env={**env, "BIP_TCC_CAPTURE_PROBE": "0"}).stdout
    assert '"warmup"' not in out


def test_deploy_warmup_is_explicit_and_one_launch_only() -> None:
    from pathlib import Path

    body = (Path(__file__).resolve().parent.parent / "scripts" / "deploy_mbp.sh").read_text()
    assert "--warmup) WARMUP=1; FORCE=1; shift ;;" in body
    assert '[ "$WARMUP" = 1 ] && envs+=(--env "BIP_TCC_WARMUP=1")' in body
    assert "ONLY while Andrii is at the Mac" in body
