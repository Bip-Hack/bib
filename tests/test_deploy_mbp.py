"""Static checks of scripts/deploy_mbp.sh (no SSH, no mbp): argument guards and that every remote
script body parses under macOS /bin/bash 3.2, the shell `ssh mbp bash -s` actually runs there."""

from __future__ import annotations

import pathlib
import re
import shutil
import subprocess

import pytest

REPO = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "deploy_mbp.sh"
BASH = "/bin/bash" if pathlib.Path("/bin/bash").exists() else (shutil.which("bash") or "bash")


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([BASH, str(SCRIPT), *args], capture_output=True, text=True, timeout=20, check=False)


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
