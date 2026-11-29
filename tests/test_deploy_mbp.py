"""Static checks of scripts/deploy_mbp.sh (no SSH, no mbp): argument guards and that every remote
script body parses under macOS /bin/bash 3.2, the shell `ssh mbp bash -s` actually runs there."""

from __future__ import annotations

import os
import pathlib
import re
import shutil
import subprocess

import pytest

REPO = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "deploy_mbp.sh"
BASH = "/bin/bash" if pathlib.Path("/bin/bash").exists() else (shutil.which("bash") or "bash")


def _run(*args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [BASH, str(SCRIPT), *args], capture_output=True, text=True, timeout=20, check=False,
        env={**os.environ, **(env or {})},
    )


def test_script_parses() -> None:
    assert subprocess.run([BASH, "-n", str(SCRIPT)], check=False).returncode == 0


def test_remote_bodies_parse_under_system_bash(tmp_path: pathlib.Path) -> None:
    bodies = re.findall(r"<<'REMOTE'\n(.*?)\nREMOTE\n", SCRIPT.read_text(), re.S)
    assert len(bodies) == 2, "lock step + build/sign/restart step"
    for i, body in enumerate(bodies):
        f = tmp_path / f"remote_{i}.sh"
        f.write_text(body)
        res = subprocess.run([BASH, "-n", str(f)], capture_output=True, text=True, check=False)
        assert res.returncode == 0, res.stderr


def test_help_and_bad_args() -> None:
    assert _run("--help").returncode == 0
    assert "Usage:" in _run("--help").stdout
    assert _run("--bogus").returncode == 2
    assert _run("--model", "../../etc").returncode == 2
    assert _run("--host", "bad host;rm").returncode == 2
    assert _run("--lock-wait", "soon").returncode == 2
    assert _run("--daemon-flags", "--model /tmp/x").returncode == 2
    assert _run("--daemon-flags").returncode == 2


@pytest.mark.skipif(not (REPO / ".git").exists(), reason="needs the git checkout (mbp copy has no .git)")
def test_unknown_ref_is_refused_before_any_ssh() -> None:
    res = _run("--ref", "no-such-ref-xyz", "--host", "unreachable-host-for-test")
    assert res.returncode == 2
    assert "unknown ref" in res.stderr


def test_daemon_pattern_never_matches_tools_that_mention_it() -> None:
    m = re.search(r"DPAT='([^']+)'", SCRIPT.read_text())
    assert m is not None
    pat = re.compile(m.group(1))
    assert pat.search("/Users/x/Projects/bip/.venv/bin/python -u core/daemon.py --model m --no-mic")
    assert pat.search("/usr/bin/python3.12 -m core.daemon --socket s")
    assert not pat.search("grep -n core/daemon.py scripts/x")
    assert not pat.search("bash -s -- abc123 models/m 300 Fix core daemon routing")


@pytest.mark.skipif(not (REPO / ".git").exists(), reason="needs the git checkout (mbp copy has no .git)")
def test_ungated_commit_is_refused_before_any_ssh(tmp_path: pathlib.Path) -> None:
    gates = {"BIP_GATES_DIR": str(tmp_path)}
    res = _run("--ref", "HEAD", "--host", "unreachable-host-for-test", env=gates)
    assert res.returncode == 1
    assert "no gate PASS" in res.stderr
    sha7 = subprocess.run(["git", "-C", str(REPO), "rev-parse", "--short=7", "HEAD"],
                          capture_output=True, text=True, check=True).stdout.strip()
    (tmp_path / f"{sha7}.PASS").write_text("ok\n")
    passed = _run("--ref", "HEAD", "--host", "unreachable-host-for-test", env=gates)
    assert passed.returncode == 1 and "unreachable" in passed.stderr  # gate passed, then the host check stops it
    forced = _run("--ref", "HEAD", "--host", "unreachable-host-for-test", "--force-ungated",
                  env={"BIP_GATES_DIR": str(tmp_path / "empty")})
    assert "--force-ungated" in forced.stdout and "unreachable" in forced.stderr


def test_restart_launches_app_mode_never_an_ssh_daemon() -> None:
    body = SCRIPT.read_text()
    assert 'open -g -n -a /Applications/Bip.app "${envs[@]}" --args --app' in body
    assert "nohup .venv/bin/python" not in body, "an SSH-launched daemon gets sshd's TCC identity"
    assert "is not a child of BipNative" in body


def test_default_is_silent_and_stage_is_explicit() -> None:
    body = SCRIPT.read_text()
    assert 'else FLAGS_STR="--no-mic --no-tts"; fi' in body
    assert '--stage) DFLAGS=""; DFLAGS_SET=1' in body
    assert 'for f in --no-mic --no-tts --offline --online; do case " $OLD_CMD "' not in body, "never inherit flags"
