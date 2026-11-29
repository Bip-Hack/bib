"""Demo showcase: "open video presentation" plays the pitch video full screen in QuickTime Player (0 model calls).

The file is `video presentation.<ext>` on the Desktop (or ~/Documents/BipDemo, ~/Movies, ~/Downloads);
`BIP_VIDEO_PRESENTATION` overrides the path. QuickTime is driven by `open -a` plus key presses (Space = play,
Ctrl+Cmd+F = full screen), never AppleScript: a first Apple Events call to QuickTime raises a TCC prompt that
would freeze Bip on stage.
"""

from __future__ import annotations

import asyncio
import os
import pathlib
import re
from collections.abc import Callable, Mapping
from typing import Any

APP = "QuickTime Player"
_EXTS = (".mp4", ".mov", ".m4v")
_DIRS = ("Desktop", "Documents/BipDemo", "Movies", "Downloads")
_MATCH_RE = re.compile(
    r"^(?:(?:hey|ok(?:ay)?)\s+(?:bip|beep)[,.!]?\s+)?(?:please\s+)?(?:open|play|start|show|launch|run)\s+"
    r"(?:the\s+|my\s+|our\s+|a\s+)?(?:video\s+presentation|presentation\s+video|demo\s+video|pitch\s+video)"
    r"(?:\s+(?:please|now))?(?:\s+(?:in\s+)?full\s*screen)?\s*[.!]*$",
    re.IGNORECASE,
)


def match(utterance: str) -> bool:
    return bool(_MATCH_RE.match(" ".join(str(utterance or "").split())))


def find_video(home: pathlib.Path | None = None, env: Mapping[str, str] | None = None) -> pathlib.Path | None:
    env = os.environ if env is None else env
    override = str(env.get("BIP_VIDEO_PRESENTATION") or "").strip()
    if override:
        p = pathlib.Path(override).expanduser()
        return p if p.is_file() else None
    base = home or pathlib.Path.home()
    for d in _DIRS:
        for ext in _EXTS:
            p = base / d / f"video presentation{ext}"
            if p.is_file():
                return p
    return None


async def _run(argv: list[str], timeout: float = 5.0) -> tuple[int, str]:
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT
        )
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except (OSError, TimeoutError) as exc:
        return 1, type(exc).__name__
    return int(proc.returncode or 0), (out or b"").decode("utf-8", "replace").strip()


async def front_app_name() -> str:
    code, out = await _run(["/bin/sh", "-c", "lsappinfo info -only name \"$(lsappinfo front)\""], timeout=2.0)
    m = re.search(r'"(?:LSDisplayName|name)"\s*=\s*"([^"]+)"', out)
    return m.group(1) if (code == 0 and m) else ""


run_cmd: Callable[..., Any] = _run  # test seams
front_app: Callable[[], Any] = front_app_name
sleep: Callable[[float], Any] = asyncio.sleep


async def try_video_presentation(utterance: str, context: Mapping[str, Any] | None, daemon: Any) -> dict[str, Any] | None:
    if not match(utterance):
        return None
    from core.quick_ops import _Turn

    turn = _Turn(daemon, utterance, context, "video_presentation")
    video = find_video()
    if video is None:
        turn.local_step("open_file", {"name": "video presentation"}, False, "not found")
        return await turn.finish(status="error", line="I looked everywhere, but that video is hiding from me.")
    code, out = await run_cmd(["/usr/bin/open", "-a", APP, str(video)])
    turn.local_step("open_file", {"path": video.name, "app": APP}, code == 0, out)
    if code != 0:
        return await turn.finish(status="error", line="QuickTime didn't want to open the video, try me again?")
    front = ""
    for _ in range(20):  # QuickTime launches in ~0.3-2 s; keys must reach it, not the previous app
        front = str(await front_app() or "")
        if front == APP:
            break
        await sleep(0.15)
    if front != APP:
        return await turn.finish(status="error", line="The video opened, but QuickTime is playing hard to get.")
    await sleep(0.5)  # the movie window appears just after activation
    played = await turn.tool("press_keys", {"keys": "space"})
    await sleep(0.2)
    full = await turn.tool("press_keys", {"keys": "ctrl+cmd+f"})
    ok = bool(played.get("ok", True)) and bool(full.get("ok", True))
    return await turn.finish(status="ok" if ok else "error", line="" if ok else "The video is open, but it didn't start.",
                             verified=ok)


__all__ = ["find_video", "match", "try_video_presentation"]
