"""core.tcc_preflight: never prompts, always returns the three keys, prints one parseable [tcc] line."""

from __future__ import annotations

import json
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
                         check=True).stdout.strip().splitlines()
    assert len(out) == 1 and out[0].startswith("[tcc] {")
