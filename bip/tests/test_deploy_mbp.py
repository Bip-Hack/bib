"""Static checks of scripts/deploy_mbp.sh (no SSH, no mbp): argument guards and that every remote
script body parses under macOS /bin/bash 3.2, the shell `ssh mbp bash -s` actually runs there."""

from __future__ import annotations

import os
import pathlib
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time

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


def test_help_lists_force() -> None:
    out = _run("--help").stdout
    assert "--force " in out and "--force-ungated" in out and "Exit codes" in out


@pytest.mark.skipif(sys.platform != "darwin", reason="the lock step runs on macOS (stat -f, ps -o)")
def test_lock_step_is_a_noop_only_for_the_same_live_deploy() -> None:
    """801a 08:02: aca5953 and c685196 were each deployed twice, and every extra restart killed a live sweep."""
    body = re.findall(r"<<'REMOTE'\n(.*?)\nREMOTE\n", SCRIPT.read_text(), re.DOTALL)[0]
    home = pathlib.Path(tempfile.mkdtemp(dir="/tmp", prefix="a222dep"))  # short: AF_UNIX paths max 104 bytes
    procs: list[subprocess.Popen[bytes]] = []
    try:
        step = home / "lock_step.sh"
        step.write_text(body)
        cache = home / "Library/Caches/Bip"
        cache.mkdir(parents=True)
        model = home / "Projects/bip/models/m"
        model.mkdir(parents=True)
        (model / "config.json").write_text("{}")
        (home / "Projects/bip/core").mkdir()
        # a fake Bip.app whose BipNative spawns a fake `python -m core.daemon` child, like app mode does
        pkg = home / "pkg/core"
        pkg.mkdir(parents=True)
        (pkg / "__init__.py").write_text("")
        (pkg / "daemon.py").write_text("import time\ntime.sleep(120)\n")
        (home / "bin").mkdir()
        (home / "bin/python").symlink_to(sys.executable)
        native = home / "Bip.app/Contents/MacOS/BipNative"
        native.parent.mkdir(parents=True)
        native.write_text(f'#!/bin/bash\ncd "{home}/pkg" || exit 1\n"{home}/bin/python" -m core.daemon &\n'
                          f'echo $! > "{home}/dpid"\nwait\n')  # a plain command, so $! is python itself
        native.chmod(0o755)
        procs.append(subprocess.Popen([str(native)]))
        for _ in range(100):
            if (home / "dpid").exists() and (home / "dpid").read_text().strip():
                break
            time.sleep(0.05)
        dpid = (home / "dpid").read_text().strip()
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.bind(str(cache / "ui.sock"))
        sock.close()  # the socket file stays, as a live daemon's would
        sha = "a" * 40
        (home / "Projects/bip/DEPLOYED").write_text(
            f"sha={sha} at=x model={model} bipnative_cdhash=c daemon_pid={dpid} gate=pass launch=app-mode "
            f"responsible=Bip.app flags=--no-mic,--no-tts ents=none capture=ok verify=ok tcc=x "
            f"subject=Fix sha=bogus model=bogus\n")
        lock = cache / "deploy.lock"

        def run(force: str = "0", flags: str = "--no-mic --no-tts", ref: str = sha) -> str:
            res = subprocess.run([BASH, str(step), ref[:7], ref, force, flags, "models/m"], capture_output=True,
                                 text=True, timeout=20, check=False, env={**os.environ, "HOME": str(home)})
            assert res.returncode == 0, res.stderr
            return res.stdout

        out = run()
        assert out.startswith("NOOP ") and dpid in out, out
        assert not lock.exists() and not (cache / "deploy_backup").exists()
        for kwargs in ({"force": "1"}, {"ref": "b" * 40}, {"flags": ""}, {"flags": "--no-mic"}):
            out = run(**kwargs)
            assert "LOCKED" in out and "NOOP" not in out, kwargs
            assert lock.is_dir() and (cache / "deploy_backup/core").is_dir()
            shutil.rmtree(lock)
        # a stamp whose smoke failed (daemon alive but not answering, 17176 08:49) is never trusted
        deployed = home / "Projects/bip/DEPLOYED"
        deployed.write_text(deployed.read_text().replace("verify=ok", "verify=fail"))
        assert "LOCKED" in run()
        shutil.rmtree(lock)
        deployed.write_text(deployed.read_text().replace("verify=fail", "verify=ok"))
        assert run().startswith("NOOP ")
        os.kill(int(dpid), signal.SIGTERM)  # the recorded daemon died: redeploy
        time.sleep(0.3)
        assert "LOCKED" in run()
    finally:
        for p in procs:
            p.terminate()
        shutil.rmtree(home, ignore_errors=True)


def test_bip_app_is_signed_with_the_tcc_entitlements() -> None:
    """17176 08:12 (G53, root cause of G37): hardened runtime without entitlements = mic/Photos/AppleEvents denied."""
    import plistlib

    ents = plistlib.loads((REPO / "scripts/bip_app.entitlements").read_bytes())
    for key in ("device.audio-input", "device.camera", "automation.apple-events",
                "personal-information.photos-library"):
        assert ents.get(f"com.apple.security.{key}") is True, key
    installer = (REPO / "scripts/install_bip_app.sh").read_text()
    assert installer.count('--entitlements "${ENTITLEMENTS}"') == 2, "both the BipDevSign and the ad-hoc path"
    assert "--options runtime --entitlements" in installer
    assert "has no com.apple.security.device.audio-input entitlement" in installer


def test_mic_on_deploy_checks_entitlement_and_authorization() -> None:
    body = SCRIPT.read_text()
    assert 'case " $FLAGS_STR " in *" --no-mic "*) MIC_ON=0;; *) MIC_ON=1;; esac' in body
    assert "signed WITHOUT com.apple.security.device.audio-input" in body  # stops before any restart
    assert body.index("signed WITHOUT") < body.index('log "[6/8] restart')
    assert "MIC NOT AUTHORIZED for Bip.app" in body and '[ "$MIC_STATUS" != "authorized" ]' in body
    assert "ents=%s" in body and '"mic_status")' in body


def test_real_capture_probe_after_restart_with_one_retry() -> None:
    """G21 (17176 08:22 F3): preflight true + every capture "declined" for a whole BipNative life; the stamp lied."""
    body = SCRIPT.read_text()
    assert "c.capture_window(wid, max_dimension=64, include_base64=False)" in body  # metadata only, no pixels
    assert 'snap.get("bundle_id") == "dev.plovhack.bip"' in body  # never Bip's own window (needs no TCC)
    assert body.count("capture_probe; capture_state") == 2, "probe, and re-probe after the one restart"
    assert 'if [ "$CAPTURE" = "fail" ]; then' in body and "restarting the stack once (G21)" in body
    assert "capture=%s" in body and '"capture": {"state": capture' in body
    assert body.index("capture_probe; capture_state") < body.index('MIC_STATUS="$(printf')  # final [tcc] line


def test_bip_repo_override_runs_a_private_copy(tmp_path: pathlib.Path) -> None:
    copy = tmp_path / "deploy_copy.sh"
    copy.write_text(SCRIPT.read_text())
    res = subprocess.run([BASH, str(copy), "--ref", "no-such-ref-xyz"], capture_output=True, text=True, timeout=20,
                         check=False, env={**os.environ, "BIP_REPO": str(REPO)})
    assert res.returncode == 2 and "unknown ref" in res.stderr  # resolved against REPO, not the copy's folder


def test_null_smoke_is_stamped_and_fails_loudly() -> None:
    """17176 08:49: 58fe291 and 60b6d45 (voice on) were stamped DEPLOYED with smoke_total_ms null."""
    body = SCRIPT.read_text()
    assert body.index("VERIFY_STATE=fail;; esac") < body.index('python3 - "$ROOT/DEPLOYED.json"')  # before both records
    assert "verify=%s" in body and '"$VERIFY_STATE" "$TCC_SHORT"' in body and '"verify_state": vstate' in body
    assert "verify=$VERIFY_STATE model=" in body  # deploy.log line
    assert 'echo "deploy: SMOKE FAILED (daemon not answering)" >&2' in body
    assert body.index("SMOKE FAILED (daemon not answering)") < body.index("MIC NOT AUTHORIZED for Bip.app")
    assert "Do NOT redeploy or relaunch Bip.app" in body and '&& [ "$d_verify" = ok ]' in body
    assert body.rstrip().endswith('[ "$FAIL" = 0 ] && exit 0\nexit 1\nREMOTE\nlog "done: ${HOST} runs ${SHORT} (record: ${RROOT}/DEPLOYED.json)"')


@pytest.mark.parametrize(
    ("verify", "state"),
    [
        ('{"native_pid": 1, "accessibility": true, "screen_recording": true, "smoke_total_ms": 233.97, "smoke_model": "m"}',
         "ok"),
        ('{"native_pid": 1, "accessibility": true, "screen_recording": true, "smoke_total_ms": null, "smoke_model": null}',
         "fail"),  # 58fe291 / 60b6d45: daemon blocked on the mic prompt
        ('{"error":"verify script failed"}', "fail"),
        ('{"native_pid": 1, "accessibility": false, "screen_recording": true, "smoke_total_ms": 200, "smoke_model": "m"}',
         "fail"),
    ],
)
def test_verify_verdict_line_runs(verify: str, state: str) -> None:
    line = next(ln for ln in SCRIPT.read_text().splitlines() if ln.startswith('case "$VERIFY" in'))
    res = subprocess.run([BASH, "-c", f'{line}\necho "$VERIFY_STATE"'], capture_output=True, text=True, timeout=10,
                         check=True, env={**os.environ, "VERIFY": verify})
    assert res.stdout.strip() == state
