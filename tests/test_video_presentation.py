"""'Open video presentation': QuickTime, play, full screen; 0 model calls, no AppleScript."""

from __future__ import annotations

import asyncio
import pathlib
from typing import Any

import pytest

from core import video_presentation as vp


@pytest.mark.parametrize("text", ["Open video presentation", "open the video presentation.", "Hey Bip, play video presentation",
                                  "start the presentation video", "open video presentation in full screen"])
def test_matches(text: str) -> None:
    assert vp.match(text)


@pytest.mark.parametrize("text", ["open presentation", "open video", "make a video presentation about cats",
                                  "open keynote presentation"])
def test_does_not_match(text: str) -> None:
    assert not vp.match(text)


def test_find_video_on_desktop_and_override(tmp_path: pathlib.Path) -> None:
    assert vp.find_video(tmp_path, env={}) is None
    (tmp_path / "Desktop").mkdir()
    f = tmp_path / "Desktop" / "video presentation.mp4"
    f.write_bytes(b"x")
    assert vp.find_video(tmp_path, env={}) == f
    other = tmp_path / "pitch.mov"
    other.write_bytes(b"x")
    assert vp.find_video(tmp_path, env={"BIP_VIDEO_PRESENTATION": str(other)}) == other


class _Native:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def execute_tool(self, tool: str, args: dict[str, Any], snapshot_id: str | None = None) -> dict[str, Any]:
        self.calls.append((tool, args))
        return {"ok": True}


class _Daemon:
    def __init__(self) -> None:
        self.native_client = _Native()
        self.spoken: list[str] = []

    async def _speak_line(self, line: str) -> float:
        self.spoken.append(line)
        return 0.0


def test_opens_in_quicktime_then_plays_and_goes_full_screen(monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path) -> None:
    video = tmp_path / "video presentation.mp4"
    video.write_bytes(b"x")
    monkeypatch.setenv("BIP_VIDEO_PRESENTATION", str(video))
    ran: list[list[str]] = []

    async def fake_run(argv: list[str], timeout: float = 5.0) -> tuple[int, str]:
        ran.append(argv)
        return 0, ""

    fronts = iter(["Finder", "QuickTime Player"])

    async def fake_front() -> str:
        return next(fronts, "QuickTime Player")

    async def no_sleep(_s: float) -> None:
        return None

    monkeypatch.setattr(vp, "run_cmd", fake_run)
    monkeypatch.setattr(vp, "front_app", fake_front)
    monkeypatch.setattr(vp, "sleep", no_sleep)
    d = _Daemon()
    res = asyncio.run(vp.try_video_presentation("Open video presentation", {}, d))
    assert res is not None
    assert ran == [["/usr/bin/open", "-a", "QuickTime Player", str(video)]]
    assert d.native_client.calls == [("press_keys", {"keys": "space"}), ("press_keys", {"keys": "ctrl+cmd+f"})]
    assert d.spoken == []  # quiet on success


def test_missing_video_says_so_warmly(monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path) -> None:
    monkeypatch.setenv("BIP_VIDEO_PRESENTATION", str(tmp_path / "nope.mp4"))
    d = _Daemon()
    asyncio.run(vp.try_video_presentation("open video presentation", {}, d))
    assert d.native_client.calls == [] and d.spoken and "/" not in d.spoken[0]


def test_other_utterances_pass_through() -> None:
    assert asyncio.run(vp.try_video_presentation("open slack", {}, _Daemon())) is None
