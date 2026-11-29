"""core.browser_route: "open (google) chrome" and "open <service> in chrome / in my browser" (v1.0.4).

Runs in ui_intents.try_quick_op on the RAW utterance (the lane's `turn_utterance`): the daemon's web-service typo
repair turns "google chrome" into "google drive" before any later route sees it.
- "open chrome": BipNative open_app "Google Chrome" (the main Chrome by pid, the personal profile when it starts).
- "open <service> in chrome": `open -na "Google Chrome" --args --profile-directory=<profile> https://<service>`
  (core.chrome_profile; never Default, never a --user-data-dir Chrome).
- "open <service>" for a known web service with no installed app: the same profile launcher.
0 model calls.
"""

from __future__ import annotations

import asyncio
import pathlib
import re
from collections.abc import Mapping
from typing import Any

from core import chrome_profile

_LEAD = r"^(?:(?:hey|ok(?:ay)?|so|um+|uh+)\s+)*(?:(?:hey\s+)?bip[\s,]+)?(?:(?:please|can\s+you|could\s+you|would\s+you|will\s+you)\s+)*(?:please\s+)?"
_OPEN = r"(?:open|launch|start|bring\s+up|pull\s+up|go\s+to|show\s+me)"
_CHROME_ONLY_RE = re.compile(
    _LEAD + _OPEN + r"\s+(?:up\s+)?(?:the\s+|my\s+)?(?:google\s+)?(?:chrome|krome|crome)(?:\s+(?:browser|app|please))*\s*$",
    re.IGNORECASE,
)
_IN_BROWSER_RE = re.compile(
    _LEAD + _OPEN + r"\s+(?:the\s+|my\s+)?(?P<svc>[a-z0-9][a-z0-9 .'-]{1,30}?)\s+"
    r"(?:in|on|with|using|via)\s+(?:the\s+|my\s+)?(?:google\s+chrome|chrome|browser|web\s+browser|web)(?:\s+please)?\s*$",
    re.IGNORECASE,
)
_BARE_OPEN_RE = re.compile(
    _LEAD + _OPEN + r"\s+(?:the\s+|my\s+)?(?P<svc>[a-z0-9][a-z0-9 .'-]{1,30}?)(?:\s+(?:app|please|website|site))*\s*$",
    re.IGNORECASE,
)

SERVICES: dict[str, str] = {
    "discord": "https://discord.com/app",
    "notion": "https://www.notion.so",
    "figma": "https://www.figma.com",
    "chatgpt": "https://chatgpt.com",
    "chat gpt": "https://chatgpt.com",
    "claude": "https://claude.ai",
    "linear": "https://linear.app",
    "gmail": "https://mail.google.com/mail/u/0/#inbox",
    "google mail": "https://mail.google.com/mail/u/0/#inbox",
    "youtube": "https://www.youtube.com",
    "whatsapp": "https://web.whatsapp.com",
    "whats app": "https://web.whatsapp.com",
    "slack": "https://app.slack.com",
    "spotify": "https://open.spotify.com",
    "telegram": "https://web.telegram.org",
    "github": "https://github.com",
    "linkedin": "https://www.linkedin.com",
    "twitter": "https://x.com",
    "x": "https://x.com",
    "reddit": "https://www.reddit.com",
    "google": "https://www.google.com",
    "google drive": "https://drive.google.com",
    "google docs": "https://docs.google.com",
    "google calendar": "https://calendar.google.com",
    "google maps": "https://www.google.com/maps",
    "maps": "https://www.google.com/maps",
    "netflix": "https://www.netflix.com",
    "instagram": "https://www.instagram.com",
    "facebook": "https://www.facebook.com",
    "perplexity": "https://www.perplexity.ai",
    "miro": "https://miro.com",
    "trello": "https://trello.com",
    "zoom": "https://app.zoom.us",
    "teams": "https://teams.microsoft.com",
    "outlook": "https://outlook.live.com",
}
# The native app that would serve the bare "open <service>" (only when it is NOT installed do we go to the web).
_APP_NAMES: dict[str, str] = {
    "discord": "Discord", "notion": "Notion", "figma": "Figma", "chatgpt": "ChatGPT", "chat gpt": "ChatGPT",
    "claude": "Claude", "linear": "Linear", "whatsapp": "WhatsApp", "whats app": "WhatsApp", "slack": "Slack",
    "spotify": "Spotify", "telegram": "Telegram", "zoom": "zoom.us", "teams": "Microsoft Teams",
    "outlook": "Microsoft Outlook", "miro": "Miro", "trello": "Trello", "perplexity": "Perplexity",
}
_WEB_ONLY = frozenset({"gmail", "google mail", "youtube", "github", "linkedin", "twitter", "reddit", "google drive",
                       "google docs", "google calendar", "netflix", "instagram", "facebook"})


def _app_installed(name: str) -> bool:
    for root in (pathlib.Path("/Applications"), pathlib.Path.home() / "Applications", pathlib.Path("/System/Applications")):
        if (root / f"{name}.app").exists():
            return True
    return False


app_installed = _app_installed  # test seam


def _svc_key(raw: str) -> str:
    return re.sub(r"\s+", " ", str(raw or "").strip().lower().strip(".!?'"))


def plan(utterance: str) -> tuple[str, str] | None:
    """`("open_chrome", "")`, `("open_url", url)` or None."""
    text = re.sub(r"[,.!?]+(?=\s|$)", " ", str(utterance or "")).strip()
    text = re.sub(r"\s+", " ", text)
    if not text or len(text) > 90:
        return None
    if _CHROME_ONLY_RE.match(text):
        return ("open_chrome", "")
    m = _IN_BROWSER_RE.match(text)
    if m is not None:
        key = _svc_key(m.group("svc"))
        if key in SERVICES:
            return ("open_url", SERVICES[key])
        if re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+", key):
            return ("open_url", f"https://{key}")
        return None
    m = _BARE_OPEN_RE.match(text)
    if m is not None:
        key = _svc_key(m.group("svc"))
        app = _APP_NAMES.get(key)
        if app is not None and key in SERVICES and not app_installed(app):
            return ("open_url", SERVICES[key])
    return None


async def _run_profile_open(url: str) -> dict[str, Any]:
    argv = chrome_profile.open_argv(url)
    if not chrome_profile.is_profile_open_argv(argv):
        return {"ok": False, "detail": "refused argv"}
    try:
        proc = await asyncio.create_subprocess_exec(
            "/usr/bin/open", "-na", chrome_profile.APP_NAME, "--args", argv[4], argv[5],
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
        )
        _o, err = await asyncio.wait_for(proc.communicate(), timeout=5.0)
    except (OSError, TimeoutError) as exc:
        return {"ok": False, "detail": type(exc).__name__}
    return {"ok": proc.returncode == 0, "detail": (err or b"").decode("utf-8", "replace")[:160]}


run_profile_open = _run_profile_open  # test seam


def raw_utterance(utterance: str, daemon: Any) -> str:
    """The words the user said (the lane saw them before the daemon's typo repair rewrote them)."""
    lane = getattr(daemon, "conversation", None)
    raw = getattr(lane, "turn_utterance", "") if lane is not None else ""
    return raw if isinstance(raw, str) and raw.strip() else utterance


async def try_browser_route(utterance: str, context: Mapping[str, Any] | None, daemon: Any) -> dict[str, Any] | None:
    raw = raw_utterance(utterance, daemon)
    step = plan(raw) or plan(utterance)
    if step is None:
        return None
    from core.quick_ops import _Turn

    turn = _Turn(daemon, raw, context, "browser_route")
    if step[0] == "open_chrome":
        res = await turn.tool("open_app", {"app": chrome_profile.APP_NAME})
        ok = bool(res.get("ok", False))
        line = "" if ok else "Chrome is being shy right now, try me again?"
        return await turn.finish(status="ok" if ok else "error", line=line, verified=ok)
    res = await run_profile_open(step[1])
    ok = bool(res.get("ok"))
    turn.local_step("open_url", {"url": step[1], "profile": chrome_profile.chrome_profile()}, ok, str(res.get("detail", "")))
    line = "" if ok else "That page didn't want to open, try me again?"
    return await turn.finish(status="ok" if ok else "error", line=line, verified=ok)


__all__ = ["SERVICES", "plan", "raw_utterance", "try_browser_route"]
