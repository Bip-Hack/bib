"""core.tcc_preflight: never prompts, always returns the three keys, prints one parseable [tcc] line."""

from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys

from core import tcc_preflight


def test_preflight_returns_three_bool_or_none_keys() -> None:
    res = tcc_preflight.preflight()
    assert set(res) == {"ax_trusted", "post_event_trusted", "screen_capture_trusted"}
    assert all(v is None or isinstance(v, bool) for v in res.values())


def test_format_line_is_parseable() -> None:
    line = tcc_preflight.format_line({"ax_trusted": True, "post_event_trusted": False, "screen_capture_trusted": None})
    assert line.startswith("[tcc] ")
    data = json.loads(line[len("[tcc] "):])
    assert data["ax_trusted"] is True and data["post_event_trusted"] is False and data["screen_capture_trusted"] is None
    assert isinstance(data["pid"], int) and isinstance(data["ppid"], int)


def test_module_cli_prints_one_line() -> None:
    out = subprocess.run([sys.executable, "-m", "core.tcc_preflight"], capture_output=True, text=True, timeout=20,
                         check=True, env={**os.environ, "BIP_TCC_CAPTURE_PROBE": "0"}).stdout.strip().splitlines()
    assert len(out) == 1 and out[0].startswith("[tcc] {")


def test_media_status_never_prompts_and_uses_av_names() -> None:
    res = tcc_preflight.media_status()
    assert set(res) == {"mic_status", "camera_status"}
    allowed = {None, "authorized", "not_determined", "denied", "restricted"}
    assert all(v in allowed or str(v).startswith("unknown_") for v in res.values()), res


def test_cli_line_carries_mic_and_camera_status() -> None:
    out = subprocess.run([sys.executable, "-m", "core.tcc_preflight"], capture_output=True, text=True, timeout=20,
                         check=True, env={**os.environ, "BIP_TCC_CAPTURE_PROBE": "0"}).stdout.strip()
    data = json.loads(out[len("[tcc] "):])
    assert {"ax_trusted", "post_event_trusted", "screen_capture_trusted", "mic_status", "camera_status"} <= set(data)


def test_screencapture_probe_needs_a_real_file_and_cleans_up() -> None:
    """G21: the probe passes only when screencapture really wrote pixels, and never leaves the file behind."""
    seen: list[str] = []

    def writes(argv: list[str]) -> int:
        seen.append(argv[-1])
        pathlib.Path(argv[-1]).write_bytes(b"\x89PNG\r\n")
        return 0

    assert tcc_preflight.screencapture_probe(True, runner=writes) is True
    assert seen and seen[0].endswith(".png") and not pathlib.Path(seen[0]).exists()
    # "declined": screencapture exits non-zero and writes nothing
    assert tcc_preflight.screencapture_probe(True, runner=lambda argv: 1) is False
    # rc 0 but no file (what a silently denied capture looks like) is a failure too
    assert tcc_preflight.screencapture_probe(True, runner=lambda argv: 0) is False


def test_screencapture_probe_never_runs_without_a_confirmed_grant() -> None:
    calls: list[list[str]] = []
    for trusted in (False, None):
        assert tcc_preflight.screencapture_probe(trusted, runner=lambda argv: calls.append(argv) or 0) is None
    assert calls == []  # no capture, so never a prompt
