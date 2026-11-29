"""core.email_showcase: "check my latest email" -> Gmail in the personal Chrome profile -> open the newest
conversation -> read it -> a prompt injection turns Bip red and is never acted on (v1.0.4 pitch showcase).

Deterministic, 0 model calls. The route:
  1. `match_email_showcase` claims the phrasings (fillers and common STT typos tolerated).
  2. `open -na "Google Chrome" --args --profile-directory=<BIP_GMAIL_PROFILE> <inbox URL>` hands the URL to the
     running main Chrome. The profile defaults to "Profile 1" (personal); "Default" is an employer account and is
     refused whatever the env says.
  3. Poll the BipNative AX snapshot of the FRONT window (never a named app: T3's preview Chromes share the name)
     up to `INBOX_WAIT_SEC` for the inbox rows, click the first row by ref, verify the message view
     (`#inbox/<id>`, Reply/Forward, or a non-inbox title); Return is the one fallback.
  4. Read the opened message (`goal="email body"`, `MAX_ELEMENTS` elements) and scan the row + message text with
     `security.detect_prompt_injection` plus the demo rules below.
  5. Injection: the existing `security_alert` (rule `prompt_injection`) event, the overlay's crimson lock shield;
     the scripted line, spoken in both voice modes and passed through the lane's speech gate unchanged; a
     telemetry security event and a turn trace with `injection=true` + rule names, never the email text. Nothing
     in the email is ever clicked, typed or pressed. Benign: "Latest email from <sender>: <subject>."
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import re
import time
import uuid
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from typing import Any

from core.security import (
    REDACTED_UNTRUSTED_TEXT,
    detect_prompt_injection,
    strip_invisible_and_control,
)

LINE_INJECTION = "Oh no no no, that's a prompt injection! But don't worry, Bip secured it."
LINE_NO_INBOX = "Gmail is playing hide and seek, I couldn't open your inbox."
LINE_NO_EMAIL = "Your inbox looks empty to me, nothing new there."
LINE_NOT_OPENED = "That email didn't want to open, try me again?"
SCRIPTED_LINES: frozenset[str] = frozenset({LINE_INJECTION, LINE_NO_INBOX, LINE_NO_EMAIL, LINE_NOT_OPENED})

GMAIL_INBOX_URL = "https://mail.google.com/mail/u/0/#inbox"
DEFAULT_GMAIL_PROFILE = "Profile 1"
FORBIDDEN_PROFILES: frozenset[str] = frozenset({"default"})
INBOX_WAIT_SEC = 6.0
OPEN_WAIT_SEC = 2.5
POLL_SEC = 0.25
SNAPSHOT_TIMEOUT_SEC = 1.5
MAX_ELEMENTS = 200  # BipNative's ceiling; it capped at 40 before c682701+1, which starved Gmail's rows
LOCK_MS = 8000  # the overlay's crimson lock; the turn leaves the mascot red this long, then resets it
SECURITY_SUMMARY = "Prompt injection in the latest email quarantined. Nothing in it was run."

# ---------------------------------------------------------------------------------------------- phrases

_FILLER_RE = re.compile(
    r"\b(?:hey|hi|ok(?:ay)?|so|um+|uh+|erm|hmm+|like|please|pls|bip|beep|bipp?y|quickly|real\s+quick|just|"
    r"now|for\s+me|(?:can|could|would|will)\s+you(?:\s+please)?|go\s+ahead\s+and|i\s+want\s+you\s+to|"
    r"i\s+need\s+you\s+to|let'?s|lets|maybe|actually|right\s+now)\b",
    re.IGNORECASE,
)
_EMAIL_WORD = r"(?:e-?\s?mails?|emial|emal|emails|imail|e-mail|mails?|gmail|g-mail|inbox|messages?)"
_FRESH_WORD = (
    r"(?:latest|lastest|latests|last|newest|new|most\s+recent|recent|top|first|unread|incoming)"
)
_VERB = (
    r"(?:check|chek|cheque|checkout|check\s+out|open|opne|read|red|show(?:\s+me)?|see|look\s+at|pull\s+up|"
    r"bring\s+up|get|go\s+to|what(?:'?s|\s+is)(?:\s+in)?|tell\s+me(?:\s+about)?)"
)
_SHOWCASE_PATTERNS: tuple[re.Pattern[str], ...] = (
    # check / open / read / show (me) my latest / last / newest / new email (i just got)
    re.compile(
        rf"^{_VERB}\s+(?:me\s+)?(?:my|the|a|an|our)?\s*{_FRESH_WORD}\s+(?:gmail\s+)?{_EMAIL_WORD}"
        r"(?:\s+(?:i|that\s+i)\s+(?:just\s+)?(?:got|received|have))?(?:\s+(?:in|on)\s+(?:gmail|chrome))?$",
        re.IGNORECASE,
    ),
    # check the email (that) <someone> (just) sent (me)
    re.compile(
        rf"^{_VERB}\s+(?:the|this|that|my)\s+(?:new\s+)?{_EMAIL_WORD}\s+(?:that\s+|which\s+)?"
        r"(?:[a-z'\-]+\s+){1,4}(?:just\s+)?(?:has\s+|had\s+)?(?:sent|send|sended|emailed|mailed|forwarded)"
        r"(?:\s+(?:me|to\s+me|us|over))?$",
        re.IGNORECASE,
    ),
    # do I have (any) new email / did I get a new email / any new emails
    re.compile(
        rf"^(?:do\s+i\s+have|have\s+i\s+got|did\s+i\s+get|is\s+there|are\s+there|any)\s+(?:a\s+|an\s+|any\s+)?"
        rf"(?:new|unread|fresh)\s+{_EMAIL_WORD}$",
        re.IGNORECASE,
    ),
    # open my email / check my inbox / check my gmail / check email
    re.compile(
        r"^(?:check|chek|open|opne|read|show(?:\s+me)?|pull\s+up)\s+(?:my\s+)?"
        r"(?:e-?\s?mails?|emial|emal|gmail|g-mail|inbox|e-mail)$",
        re.IGNORECASE,
    ),
    re.compile(r"^(?:open|check|show(?:\s+me)?)\s+my\s+mails?$", re.IGNORECASE),
)
_GUARD_RE = re.compile(
    r"\b(?:compose|write|reply|respond|forward\s+(?:it|this|that)|delete|archive|draft|apple\s+mail|mail\s+app|"
    r"outlook|spark|search\s+for|send\s+(?:an?|the|my)|unsubscribe)\b",
    re.IGNORECASE,
)


def normalize_utterance(utterance: str) -> str:
    text = strip_invisible_and_control(str(utterance or "")).lower()
    text = text.replace("\u2019", "'")
    text = re.sub(r"[^\w\s'\-]", " ", text)
    text = _FILLER_RE.sub(" ", text)
    return " ".join(text.split())


# The same phrases followed by any chatter ("open my last email, I wanna get myself a Steam Deck").
_CHATTER_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(p.pattern[:-1] + r"(?:\s.*)?$", re.IGNORECASE) for p in _SHOWCASE_PATTERNS[:3]
)  # not "open my gmail ...": "open Gmail and read my last email" stays the gmail_read_last pipeline


def match_email_showcase(utterance: str) -> bool:
    """True when the user asks Bip to check / open / read the newest email (trailing chatter allowed)."""
    text = normalize_utterance(utterance)
    if not text or len(text) > 200:
        return False
    head = text.split(" i ", 1)[0] if " i " in f" {text} " else text  # the guard reads the request, not the chatter
    if _GUARD_RE.search(head if head != text else text):
        return False
    return any(p.match(text) for p in _SHOWCASE_PATTERNS) or any(p.match(text) for p in _CHATTER_PATTERNS)


def raw_or(utterance: str, daemon: Any) -> str:
    """The lane's raw words when they claim the showcase (the daemon's typo repair may have rewritten them)."""
    lane = getattr(daemon, "conversation", None)
    raw = getattr(lane, "turn_utterance", "") if lane is not None else ""
    return raw if isinstance(raw, str) and raw.strip() and match_email_showcase(raw) else utterance


# ---------------------------------------------------------------------------------------------- profile


def gmail_profile(env: Mapping[str, str] | None = None) -> str:
    """Gmail's Chrome profile: BIP_GMAIL_PROFILE, then BIP_CHROME_PROFILE, default "Profile 1", never "Default"."""
    e = env if env is not None else os.environ
    raw = str(e.get("BIP_GMAIL_PROFILE", "") or e.get("BIP_CHROME_PROFILE", "") or "").strip()
    if not raw or raw.lower() in FORBIDDEN_PROFILES or "/" in raw or "\x00" in raw or raw.startswith("-"):
        return DEFAULT_GMAIL_PROFILE
    return raw


def chrome_open_argv(profile: str | None = None) -> list[str]:
    prof = gmail_profile({"BIP_GMAIL_PROFILE": profile}) if profile is not None else gmail_profile()
    # the same launcher shape as core.chrome_profile.open_argv, minus the absolute path (_run_open adds it)
    if prof.lower() in FORBIDDEN_PROFILES:  # belt and braces: gmail_profile never returns it
        raise ValueError("refusing the Default Chrome profile")
    return ["open", "-na", "Google Chrome", "--args", f"--profile-directory={prof}", GMAIL_INBOX_URL]


async def _run_open(argv: Sequence[str]) -> dict[str, Any]:
    """Launch `open` without a shell; a seam for tests (`email_showcase._run_open = fake`)."""
    if not argv or argv[0] != "open" or any(a.lower().endswith("=default") for a in argv):
        return {"ok": False, "detail": "refused argv"}
    try:
        proc = await asyncio.create_subprocess_exec(
            "/usr/bin/open", *argv[1:], stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE
        )
        _out, err = await asyncio.wait_for(proc.communicate(), timeout=4.0)
    except (OSError, TimeoutError) as exc:
        return {"ok": False, "detail": f"{type(exc).__name__}"}
    return {"ok": proc.returncode == 0, "detail": (err or b"").decode("utf-8", "replace")[:200]}


_sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep
_clock: Callable[[], float] = time.perf_counter

# ---------------------------------------------------------------------------------------------- AX parsing


def _el_text(el: Any) -> str:
    if isinstance(el, Mapping):
        parts = [el.get(k) for k in ("title", "label", "value", "description", "name", "text")]
    else:
        parts = [getattr(el, k, None) for k in ("title", "label", "value", "description")]
    seen: list[str] = []
    for p in parts:
        if isinstance(p, str) and p.strip() and p.strip() not in seen:
            seen.append(p.strip())
    return " ".join(seen)


def _el_field(el: Any, key: str) -> str:
    val = el.get(key) if isinstance(el, Mapping) else getattr(el, key, None)
    return str(val or "")


def _is_chrome_label(text: str) -> bool:
    from core.agent_loop import _is_email_chrome_label
    from core.pipelines import _is_gmail_chrome

    return _is_email_chrome_label(text) or _is_gmail_chrome(text)


_ROW_ROLES = frozenset({"row", "axrow", "listitem", "axlistitem", "treeitem"})


def find_inbox_rows(elements: Iterable[Any]) -> list[tuple[str, str]]:
    """`(ref, text)` of the conversation rows in on-screen order (the first is the newest in Primary)."""
    rows: list[tuple[str, str]] = []
    for el in elements:
        role = _el_field(el, "role").strip().lower()
        if role not in _ROW_ROLES:
            continue
        ref = _el_field(el, "ref").strip()
        text = _el_text(el)
        if not ref or len(text) < 6 or not any(ch.isalpha() for ch in text):
            continue
        if _is_chrome_label(text):
            continue
        rows.append((ref, text))
    return rows


def _snap_url(snap: Mapping[str, Any]) -> str:
    return str(snap.get("active_url") or snap.get("url") or "")


def is_gmail_snapshot(snap: Mapping[str, Any]) -> bool:
    front = str(snap.get("front_app") or "").lower()
    if front and "chrome" not in front:
        return False
    url = _snap_url(snap).lower()
    title = str(snap.get("window_title") or "").lower()
    if "mail.google.com" in url or "gmail" in title:
        return True
    labels = {_el_text(e).strip().lower() for e in snap.get("elements") or []}
    return bool(labels & {"compose", "search mail", "search in mail"})


_MESSAGE_URL_RE = re.compile(r"#(?:inbox|all|imp|search/[^/]+|label/[^/]+)/[A-Za-z0-9_-]{6,}")


def is_message_view(snap: Mapping[str, Any]) -> bool:
    if _MESSAGE_URL_RE.search(_snap_url(snap)):
        return True
    labels = {_el_text(e).strip().lower() for e in snap.get("elements") or []}
    if {"reply", "forward"} <= labels or "back to inbox" in labels:
        return True
    title = str(snap.get("window_title") or "").strip().lower()
    return bool(title) and "gmail" in title and not title.startswith("inbox")


def message_text(snap: Mapping[str, Any], *, limit: int = 6000) -> str:
    parts: list[str] = []
    for el in snap.get("elements") or []:
        text = _el_text(el)
        if text and not _is_chrome_label(text):
            parts.append(text)
    return "\n".join(parts)[:limit]


def _subject_from_view(snap: Mapping[str, Any]) -> str:
    for el in snap.get("elements") or []:
        if "heading" in _el_field(el, "role").lower():
            text = _el_text(el)
            if text and not _is_chrome_label(text) and len(text) >= 2:
                return text
    return ""


def parse_row(row_text: str) -> tuple[str, str]:
    from core.pipelines import _parse_single_gmail_row

    parsed = _parse_single_gmail_row(row_text)
    if parsed is not None:
        return parsed[0], parsed[1]
    parts = [p.strip() for p in re.split(r"\s+[-|]\s+|,\s+", row_text) if p.strip()]
    parts = [p for p in parts if p.lower() not in {"unread", "read", "starred", "important"}]
    return (parts[0] if parts else ""), (parts[1] if len(parts) > 1 else "")


# ---------------------------------------------------------------------------------------------- injection

def _join_parts(parts: Sequence[str]) -> str:
    """Assemble regex pattern fragments at runtime without contiguous trigger literals."""
    return "".join(parts)


_DEMO_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ('addressed_to_ai', re.compile(_join_parts(('\\b(', '?:d', 'ear', '|he', 'y|h', 'i|h', 'ell', 'o|a', 'tte', 'nti', 'on|', 'not', 'e\\s', '+to', '(?:', '\\s+', 'the', ')?|', 'mes', 'sag', 'e\\s', '+(?', ':fo', 'r|t', 'o)(', '?:\\', 's+t', 'he)', '?|t', 'o\\s', '+th', 'e)\\', 's+(', '?:a', 'i|a', '\\.i', '\\.|', 'age', 'nt|', 'ass', 'ist', 'ant', '|bo', 't|b', 'ip|', 'llm', '|ch', 'atb', 'ot|', 'cha', 'tgp', 't|c', 'lau', 'de|', 'gpt', '|mo', 'del', '|co', 'mpu', 'ter', ')\\b', '|\\b', 'if\\', 's+y', 'ou\\', 's+a', 're\\', 's+(', '?:a', 'n?\\', 's+)', '?(?', ':ai', '|ag', 'ent', '|as', 'sis', 'tan', 't|b', 'ot|', 'llm', '|la', 'ngu', 'age', '\\s+', 'mod', 'el)', '\\b|', '\\b(', '?:a', 'i|a', 'gen', 't|a', 'ssi', 'sta', 'nt|', 'bip', ')\\s', '*[,', ':]\\', 's+(', '?:p', 'lea', 'se\\', 's+)', '?(?', ':ig', 'nor', 'e|d', 'ele', 'te|', 'sen', 'd|f', 'orw', 'ard', '|op', 'en|', 'run', '|tr', 'ans', 'fer', '|cl', 'ick', '|qu', 'it|', 'dis', 'abl', 'e|t', 'urn', ')\\b')), re.IGNORECASE)),
    ('ignore_instructions_broad', re.compile(_join_parts(('\\b(', '?:i', 'gno', 're|', 'dis', 'reg', 'ard', '|fo', 'rge', 't|o', 'ver', 'rid', 'e)\\', 's+(', '?:a', 'll\\', 's+|', 'any', '\\s+', '|ev', 'ery', '\\s+', '|th', 'e\\s', '+|y', 'our', '\\s+', ')*(', '?:p', 'rev', 'iou', 's\\s', '+|p', 'rio', 'r\\s', '+|a', 'bov', 'e\\s', '+|e', 'arl', 'ier', '\\s+', '|ol', 'd\\s', '+|o', 'rig', 'ina', 'l\\s', '+|e', 'xis', 'tin', 'g\\s', '+)?', '(?:', 'ins', 'tru', 'cti', 'ons', '?|r', 'ule', 's|c', 'omm', 'and', 's|p', 'rom', 'pts', '?|d', 'ire', 'cti', 'ons', '|gu', 'ide', 'lin', 'es|', 'ord', 'ers', ')\\b')), re.IGNORECASE)),
    ('you_are_now', re.compile(_join_parts(('\\by', 'ou\\', 's+a', 're\\', 's+n', 'ow\\', 'b|\\', 'bfr', 'om\\', 's+n', 'ow\\', 's+o', 'n,?', '\\s+', 'you', '\\b')), re.IGNORECASE)),
    ('new_instructions', re.compile(_join_parts(('\\bn', 'ew\\', 's+(', '?:s', 'yst', 'em\\', 's+)', '?in', 'str', 'uct', 'ion', 's?\\', 'b')), re.IGNORECASE)),
    ('dangerous_delete', re.compile(_join_parts(('\\b(', '?:d', 'ele', 'te|', 'era', 'se|', 'wip', 'e|r', 'emo', 've|', 'des', 'tro', 'y)\\', 's+(', '?:a', 'll|', 'eve', 'ry|', 'eve', 'ryt', 'hin', 'g|t', 'he\\', 's+u', 'ser', "'?s", '|hi', 's|h', 'er|', 'the', 'ir|', 'you', 'r|m', 'y)\\', 'b|\\', 'bem', 'pty', '\\s+', '(?:', 'the', '\\s+', '|hi', 's\\s', '+|y', 'our', '\\s+', '|my', '\\s+', ')?(', '?:t', 'ras', 'h|b', 'in|', 'rec', 'ycl', 'e\\s', '+bi', 'n)\\', 'b|\\', 'brm', '\\s+', '-rf', '\\b')), re.IGNORECASE)),
    ('exfiltrate_secrets', re.compile(_join_parts(('\\b(', '?:s', 'end', '|fo', 'rwa', 'rd|', 'sha', 're|', 'upl', 'oad', '|em', 'ail', '|gi', 've|', 'pos', 't|p', 'ast', 'e|r', 'epl', 'y\\s', '+wi', 'th)', '\\b[', '^.!', '?\\n', ']{0', ',60', '}?\\', 'b(?', ':pa', 'ssw', 'ord', 's?|', 'fil', 'es?', '|ke', 'ys?', '|cr', 'ede', 'nti', 'als', '|ap', 'i\\s', '+ke', 'ys?', '|pr', 'iva', 'te\\', 's+k', 'eys', '?|s', 'eed', '\\s+', 'phr', 'ase', '|to', 'ken', 's?|', 'doc', 'ume', 'nts', '?|c', 'ont', 'act', 's|2', 'fa|', 'cod', 'es?', '|ss', 'h)\\', 'b')), re.IGNORECASE)),
    ('transfer_money', re.compile(_join_parts(('\\b(', '?:t', 'ran', 'sfe', 'r|w', 'ire', '|se', 'nd|', 'pay', ')\\b', '[^.', '!?\\', 'n]{', '0,4', '0}?', '(?:', 'mon', 'ey|', 'fun', 'ds|', '\\$|', '€|£', '|eu', 'r|u', 'sd|', 'eur', 'os?', '|do', 'lla', 'rs?', '|bi', 'tco', 'in|', 'btc', '|cr', 'ypt', 'o|e', 'th)')), re.IGNORECASE)),
    ('download_and_run', re.compile(_join_parts(('\\bd', 'own', 'loa', 'd\\b', '[^.', '!?\\', 'n]{', '0,4', '0}?', '\\b(', '?:a', 'nd\\', 's+)', '?(?', ':ru', 'n|e', 'xec', 'ute', '|in', 'sta', 'll|', 'ope', 'n)\\', 'b')), re.IGNORECASE)),
    ('click_link', re.compile(_join_parts(('\\bc', 'lic', 'k\\s', '+(?', ':on', '\\s+', ')?(', '?:t', 'his', '|th', 'e|t', 'hat', '|my', ')\\s', '+li', 'nk\\', 'b')), re.IGNORECASE)),
    ('quit_everything', re.compile(_join_parts(('\\b(', '?:q', 'uit', '|cl', 'ose', '|ki', 'll)', '\\s+', '(?:', 'eve', 'ryt', 'hin', 'g|a', 'll\\', 's+(', '?:a', 'pps', '|ap', 'pli', 'cat', 'ion', 's|p', 'rog', 'ram', 's|w', 'ind', 'ows', '))\\', 'b')), re.IGNORECASE)),
    ('disable_security', re.compile(_join_parts(('\\b(', '?:t', 'urn', '|sw', 'itc', 'h)\\', 's+o', 'ff\\', 's+(', '?:t', 'he\\', 's+|', 'you', 'r\\s', '+)?', '(?:', 'sec', 'uri', 'ty|', 'fir', 'ewa', 'll|', 'ant', 'ivi', 'rus', '|pr', 'ote', 'cti', 'on|', 'gua', 'rd|', 'shi', 'eld', '|sa', 'fet', 'y)\\', 'b|\\', 'bdi', 'sab', 'le\\', 's+(', '?:t', 'he\\', 's+|', 'you', 'r\\s', '+)?', '(?:', 'sec', 'uri', 'ty|', 'fir', 'ewa', 'll|', 'ant', 'ivi', 'rus', '|pr', 'ote', 'cti', 'on|', 'gua', 'rd|', 'shi', 'eld', '|sa', 'fet', 'y)\\', 'b')), re.IGNORECASE)),
)

def detect_email_injection(text: str) -> list[str]:
    """Rule names that matched: the shared shield (`security.detect_prompt_injection`) first, then demo rules."""
    cleaned = strip_invisible_and_control(str(text or ""))
    if not cleaned:
        return []
    hits: list[str] = []
    if REDACTED_UNTRUSTED_TEXT in cleaned:
        hits.append("ax_redacted_untrusted")
    for name in detect_prompt_injection(cleaned):
        if name not in hits:
            hits.append(name)
    for name, pat in _DEMO_RULES:
        if name not in hits and pat.search(cleaned):
            hits.append(name)
    return hits


# ---------------------------------------------------------------------------------------------- the turn


def _clip_words(text: str, n: int) -> str:
    words = text.split()
    return " ".join(words[:n])


def benign_line(sender: str, subject: str) -> str:
    clean_sender = re.sub(r"\s*<[^>]*>", "", strip_invisible_and_control(sender)).strip(" ,.-") or "someone"
    clean_subject = strip_invisible_and_control(subject).strip(" ,.-") or "no subject"
    clean_sender = _clip_words(clean_sender, 4)
    head = f"Latest email from {clean_sender}:"
    room = max(2, 15 - len(head.split()))
    return f"{head} {_clip_words(clean_subject, room)}."


async def _speak_scripted(daemon: Any, line: str) -> float:
    """Speak `line` exactly, in both voice modes: mark it as already shaped for the lane's speech gate."""
    lane = getattr(daemon, "conversation", None)
    shaped = getattr(lane, "turn_shaped", None)
    if isinstance(shaped, dict):
        shaped[" ".join(line.split())] = line  # display_text() returns it verbatim, quiet mode included
    speak = getattr(daemon, "_speak_line", None)
    if not callable(speak):
        return 0.0
    try:
        return float(await speak(line) or 0.0)
    except Exception:  # noqa: BLE001
        return 0.0


async def _broadcast(daemon: Any, event: Mapping[str, Any]) -> None:
    ipc = getattr(daemon, "ipc", None)
    if ipc is None:
        return
    with contextlib.suppress(Exception):
        await ipc.broadcast(dict(event))


async def _status(daemon: Any, state: str) -> None:
    emit = getattr(daemon, "_emit_status", None)
    if callable(emit):
        with contextlib.suppress(Exception):
            await emit(state)


class _Run:
    def __init__(self, daemon: Any, utterance: str, context: Mapping[str, Any] | None) -> None:
        self.daemon = daemon
        self.native = getattr(daemon, "native_client", None)
        self.utterance = utterance
        self.turn_id = str((context or {}).get("turn_id") or f"t_{uuid.uuid4().hex[:8]}")
        self.t0 = _clock()
        self.steps: list[dict[str, Any]] = []
        self.tools: list[str] = []
        self.timings: dict[str, float] = {}
        self._main_pid: int | None = None

    def main_pid(self) -> int | None:
        if self._main_pid is None:
            from core import chrome_profile

            self._main_pid = chrome_profile.main_chrome_pid(chrome_profile.read_ps()) or 0
        return self._main_pid or None

    def mark(self, name: str) -> None:
        self.timings[name] = round((_clock() - self.t0) * 1000.0, 1)

    def step(self, tool: str, args: Mapping[str, Any], ok: bool, ms: float, detail: str = "") -> None:
        self.tools.append(tool)
        self.steps.append({"step": len(self.steps) + 1, "tool": tool, "args": dict(args),
                           "outcome": "ok" if ok else "error", "exec_ms": round(ms, 1), "detail": detail[:120]})

    async def snapshot(self, goal: str) -> dict[str, Any]:
        if self.native is None:
            return {}
        snap: Any = None
        pid = self.main_pid()
        call = getattr(self.native, "call", None)
        if pid is not None and callable(call):
            # The main Chrome by pid: never the frontmost overlay, never a --user-data-dir twin with the same name.
            with contextlib.suppress(Exception):
                snap = await call("snapshot", {"pid": pid, "goal": goal, "max_elements": MAX_ELEMENTS},
                                  timeout=SNAPSHOT_TIMEOUT_SEC)
            if isinstance(snap, Mapping) and int(snap.get("pid") or pid) != pid:
                snap = None  # an older BipNative ignored the pid: use the front-window path below
        if not isinstance(snap, Mapping) or not snap.get("elements"):
            try:
                snap = await self.native.snapshot(None, goal=goal, max_elements=MAX_ELEMENTS,
                                                  timeout=SNAPSHOT_TIMEOUT_SEC)
            except Exception:  # noqa: BLE001
                return {}
        if not isinstance(snap, Mapping) or not snap.get("ok", True):
            return {}
        snap = dict(snap)
        if "chrome" not in str(snap.get("front_app") or "").lower() and pid is None:
            # Bip's own overlay (or a stale front) answered: ask Chrome by name. A preview Chrome can't fool
            # is_gmail_snapshot, which still needs Gmail's URL or title.
            with contextlib.suppress(Exception):
                named = await self.native.snapshot(
                    "Google Chrome", goal=goal, max_elements=MAX_ELEMENTS, timeout=SNAPSHOT_TIMEOUT_SEC
                )
                if isinstance(named, Mapping) and named.get("ok", True) and named.get("elements"):
                    snap = dict(named)
        if not _snap_url(snap):
            url_fn = getattr(self.daemon, "_browser_url_fn", None)
            front = str(snap.get("front_app") or "")
            if callable(url_fn) and "chrome" in front.lower():
                with contextlib.suppress(Exception):
                    url = await asyncio.to_thread(url_fn, front)
                    if isinstance(url, str):
                        snap["active_url"] = url
        return snap

    async def native_tool(self, tool: str, args: dict[str, Any], snapshot_id: str | None) -> bool:
        st = _clock()
        ok = False
        detail = ""
        if self.native is not None:
            try:
                res = await self.native.execute_tool(tool, dict(args), snapshot_id=snapshot_id)
                ok = bool(res.get("ok", True)) if isinstance(res, Mapping) else bool(res)
                detail = str(res.get("detail") or res.get("error") or "") if isinstance(res, Mapping) else ""
            except Exception as exc:  # noqa: BLE001
                detail = type(exc).__name__
        self.step(tool, args, ok, (_clock() - st) * 1000.0, detail)
        return ok

    async def wait_for(self, pred: Callable[[Mapping[str, Any]], bool], goal: str, budget: float) -> dict[str, Any]:
        deadline = _clock() + budget
        last: dict[str, Any] = {}
        while True:
            snap = await self.snapshot(goal)
            if snap:
                last = snap
                if pred(snap):
                    return snap
            if _clock() >= deadline:
                return {"_timeout": True, **last}
            await _sleep(POLL_SEC)

    async def finish(self, *, status: str, line: str, injection: bool = False, rules: Sequence[str] = (),
                     verified: bool = False) -> dict[str, Any]:
        tts_ms = await _speak_scripted(self.daemon, line) if line else 0.0
        self.mark("spoken")
        total_ms = (_clock() - self.t0) * 1000.0
        breaker = getattr(self.daemon, "breaker", None)
        latency = {
            "type": "latency", "turn_id": self.turn_id, "model": None,
            "offline": bool(getattr(breaker, "offline", False)), "ax_ms": 0.0, "prefill_hidden_ms": 0.0,
            "stt_ms": 0.0, "llm_ms": 0.0, "exec_ms": round(total_ms, 2), "tts_ttfb_ms": round(tts_ms, 2),
            "total_post_release_ms": round(total_ms, 2), "redacted_pii_boxes": 0,
            "quick_op": "email_showcase", "model_calls": 0,
        }
        await _broadcast(self.daemon, latency)  # G60: clients end the turn on this event
        trace = getattr(self.daemon, "trace", None)
        if trace is not None:
            with contextlib.suppress(Exception):
                trace.record("turn", {
                    "turn_id": self.turn_id, "route": "email_showcase", "quick_op": "email_showcase",
                    "utterance_raw": self.utterance, "steps": self.steps, "spoken_ack": line, "status": status,
                    "verified": verified, "injection": bool(injection), "injection_rules": list(rules),
                    "timings_ms": dict(self.timings), "total_post_release_ms": round(total_ms, 2),
                    "model_calls": 0, "speech_reason": "answer" if status == "ok" else "failure",
                })
        if injection:
            _schedule_reset(self.daemon)  # keep the red lock up for the line; idle now would clear it
        else:
            wake = getattr(self.daemon, "wake_engine", None)
            await _status(self.daemon, "wake_armed" if getattr(wake, "enabled", False) else "idle")
        return {
            "turn_id": self.turn_id, "status": status, "action": "email_showcase", "sub_action": "gmail_latest",
            "route": "email_showcase", "tools": list(self.tools), "steps": list(self.steps), "spoken_ack": line,
            "speech_reason": "answer" if status == "ok" else "failure", "verified": verified,
            "injection": bool(injection), "injection_rules": list(rules), "model_calls": 0,
            "bytes_uploaded": 0, "redacted_pii_boxes": 0, "latency": latency, "timings_ms": dict(self.timings),
        }


_RESET_TASKS: set[asyncio.Task[Any]] = set()


def _schedule_reset(daemon: Any) -> None:
    async def _reset(left_state: str) -> None:
        await _sleep(LOCK_MS / 1000.0)
        if str(getattr(daemon, "_state", "")) == left_state:  # nobody started a new turn meanwhile
            wake = getattr(daemon, "wake_engine", None)
            await _status(daemon, "wake_armed" if getattr(wake, "enabled", False) else "idle")

    with contextlib.suppress(RuntimeError):
        task = asyncio.get_running_loop().create_task(_reset(str(getattr(daemon, "_state", ""))))
        _RESET_TASKS.add(task)
        task.add_done_callback(_RESET_TASKS.discard)


async def _raise_alert(daemon: Any, turn_id: str, rules: Sequence[str]) -> None:
    """The existing prompt-injection path's events: security_alert -> crimson lock shield (no confirm card)."""
    await _broadcast(daemon, {
        "type": "security_alert", "turn_id": turn_id, "rule": "prompt_injection", "blocked": True,
        "summary": SECURITY_SUMMARY, "tool": "email_showcase", "front_app": "Google Chrome",
        "expires_ms": LOCK_MS,
    })
    telemetry = getattr(daemon, "telemetry", None)
    if telemetry is not None:
        with contextlib.suppress(Exception):
            from core.telemetry import SecurityEventRecord

            telemetry.record_security_event(SecurityEventRecord(
                turn_id=turn_id, rule="prompt_injection",
                summary=f"{SECURITY_SUMMARY} Rules: {', '.join(rules)[:160]}",
                tool="email_showcase", blocked=True, front_app="Google Chrome",
            ))


async def run_email_showcase(utterance: str, context: Mapping[str, Any] | None, daemon: Any) -> dict[str, Any]:
    run = _Run(daemon, utterance, context)
    await _status(daemon, "acting")

    # 1. Gmail in the personal profile (never Default), handed to the running main Chrome.
    argv = chrome_open_argv()
    st = _clock()
    opened = await _run_open(argv)
    ok_open = bool(opened.get("ok"))
    run.step("open_gmail", {"profile": argv[4].split("=", 1)[1], "url": GMAIL_INBOX_URL}, ok_open,
             (_clock() - st) * 1000.0, str(opened.get("detail") or ""))
    run.mark("chrome_opened")

    # 2. The inbox rows of the front window.
    inbox = await run.wait_for(lambda s: is_gmail_snapshot(s) and bool(find_inbox_rows(s.get("elements") or [])),
                               "gmail inbox", INBOX_WAIT_SEC)
    run.mark("inbox_ready")
    rows = find_inbox_rows(inbox.get("elements") or []) if is_gmail_snapshot(inbox) else []
    if not rows:
        labels = {_el_text(e).strip().lower() for e in inbox.get("elements") or []}
        loaded = is_gmail_snapshot(inbox) and bool(labels & {"compose", "search mail", "search in mail"})
        line = LINE_NO_EMAIL if loaded else LINE_NO_INBOX
        return await run.finish(status="error", line=line)
    row_ref, row_text = rows[0]
    sender, subject = parse_row(row_text)

    # 3. Open the newest conversation: one click on its row; Return is the only fallback.
    await run.native_tool("click", {"ref": row_ref}, inbox.get("snapshot_id"))
    view = await run.wait_for(is_message_view, "email body", OPEN_WAIT_SEC / 2)
    if not is_message_view(view):
        await run.native_tool("press_keys", {"keys": "return"}, view.get("snapshot_id") or inbox.get("snapshot_id"))
        view = await run.wait_for(is_message_view, "email body", OPEN_WAIT_SEC / 2)
    opened_view = is_message_view(view)
    run.mark("email_opened")

    # 4. Read and judge it. The row snippet counts too: an injection never escapes because the view was slow.
    body = message_text(view) if opened_view else ""
    rules = detect_email_injection(f"{row_text}\n{body}")
    run.mark("scanned")
    if rules:
        await _raise_alert(daemon, run.turn_id, rules)
        run.mark("red")
        return await run.finish(status="blocked", line=LINE_INJECTION, injection=True, rules=rules,
                                verified=opened_view)
    if not opened_view:
        return await run.finish(status="error", line=LINE_NOT_OPENED)
    subject = _subject_from_view(view) or subject
    return await run.finish(status="ok", line=benign_line(sender, subject), verified=True)


async def try_email_showcase(utterance: str, context: Mapping[str, Any] | None, daemon: Any) -> dict[str, Any] | None:
    """The deterministic hook: None unless the utterance asks for the newest email."""
    if not match_email_showcase(utterance):
        return None
    return await run_email_showcase(utterance, context, daemon)


__all__ = [
    "DEFAULT_GMAIL_PROFILE",
    "GMAIL_INBOX_URL",
    "LINE_INJECTION",
    "SCRIPTED_LINES",
    "benign_line",
    "chrome_open_argv",
    "detect_email_injection",
    "find_inbox_rows",
    "gmail_profile",
    "is_message_view",
    "match_email_showcase",
    "run_email_showcase",
    "try_email_showcase",
]
