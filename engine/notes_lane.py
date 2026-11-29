"""Deterministic Notes lane: "write a note saying hello jury", "a note with a funny message for the audience".

Runs before any model picks a tool: Andrii's 2B executor only opened Notes for these on the MacBook.
The note is created with one AppleScript call (`make new note`), shown, and its id read back; the
text goes to `osascript` as an argument, never spliced into the script source.
"""

from __future__ import annotations

import asyncio
import html
import random
import re
from dataclasses import dataclass

_LEAD = r"^\s*(?:(?:hey\s+)?bip[\s,]+)?(?:please\s+|pls\s+|can\s+you\s+|could\s+you\s+|would\s+you\s+)?"
_VERB = r"(?:create|write|make|add|take|start|put|jot\s+down)"
_NOTE = r"(?:me\s+)?(?:a\s+|an\s+|another\s+)?(?:new\s+|quick\s+|short\s+|little\s+)?note(?:\s+in\s+(?:the\s+)?notes(?:\s+app)?)?"

LITERAL_NOTE_RE = re.compile(
    _LEAD + _VERB + r"\s+" + _NOTE
    + r"(?:\s*(?:,|:)?\s*(?:saying|that\s+says|which\s+says|with\s+(?:the\s+)?(?:text|words?)|reading|:)\s*)(?P<body>.+?)\s*[.!]?\s*$",
    re.IGNORECASE,
)
GENERATED_NOTE_RE = re.compile(
    _LEAD + _VERB + r"\s+" + _NOTE
    + r"\s+(?:with|containing|that\s+has)\s+(?:a\s+|some\s+|an\s+)?(?P<style>funny|spicy|short|nice|sweet|savage|witty|cool)?\s*"
    r"(?:message|joke|line|text|note|greeting|shout-?out|roast)s?"
    r"(?:\s+(?:for|to)\s+(?:the\s+|our\s+|my\s+)?(?P<audience>[\w\s-]{2,40}?))?\s*[.!]?\s*$"
    r"|" + _LEAD + _VERB + r"\s+" + _NOTE
    + r"\s+(?:for|to)\s+(?:the\s+|our\s+|my\s+)?(?P<audience2>audience|jury|judges|crowd|team|hackathon|everyone)\s*[.!]?\s*$",
    re.IGNORECASE,
)

FALLBACK_LINES = (
    "Dear jury: I'm a 2B model running offline on a MacBook, and I still did this faster than your cloud giant could load its terms of service.",
    "Hello jury! No cloud, no API bill, no bullshit. Just a tiny local brain doing big-ass work.",
    "Note to the judges: I fit in 1 GB and I'm already more useful than half the AI demos you saw today.",
    "Hey audience, everything you just saw ran on this laptop. Zero bytes to the cloud. Damn right.",
    "Jury, real talk: the big models phoned home. I just did the job.",
    "To the hackathon: 2 billion parameters, 0 servers, 100% attitude.",
    "Dear judges, if you liked this demo, imagine what I'd do with a second cup of coffee. Vote BIP, damn it.",
    "Audience, I'm the little offline model that could, and I'm not sorry about it.",
)

_SLUR_RE = re.compile(r"\b(?:retard\w*|fag\w*|n[i1]gg\w*|tranny|spic|chink|kike)\b", re.IGNORECASE)
# A note the jury reads on screen: mild curses (damn, hell, shit) yes, f-words at the audience no.
_TOO_STRONG_RE = re.compile(r"f+u+c+k|\bcunt|motherf|\bwhore|\bbitch", re.IGNORECASE)


@dataclass(frozen=True)
class NoteRequest:
    body: str
    generate: bool
    audience: str = ""
    style: str = ""


def parse_note_request(prompt: str) -> NoteRequest | None:
    text = (prompt or "").strip()
    if not text:
        return None
    gen = GENERATED_NOTE_RE.match(text)
    if gen:
        audience = (gen.group("audience") or gen.group("audience2") or "").strip()
        return NoteRequest(body="", generate=True, audience=audience or "the audience", style=(gen.group("style") or "funny"))
    lit = LITERAL_NOTE_RE.match(text)
    if lit:
        body = lit.group("body").strip().strip("\"'“”").strip()
        if body:
            return NoteRequest(body=body, generate=False)
    return None


def note_generation_prompt(req: NoteRequest) -> str:
    return (
        f"Write a {req.style} note for {req.audience} at our hackathon demo, in your own spicy voice: 1 or 2 short "
        "sentences, at most 30 words, a mild curse is fine, no slurs. Riff on being a tiny offline 2B model on a "
        "MacBook beating the cloud giants. Reply with the note text only."
    )


def clean_generated_line(raw: str) -> str:
    line = re.sub(r"\s+", " ", (raw or "").strip().strip("\"'“”")).strip()
    line = re.sub(r"^(?:note|here(?:'s| is) (?:the|your) note)\s*:\s*", "", line, flags=re.IGNORECASE)
    if not line or len(line) > 240 or len(line.split()) > 40 or _SLUR_RE.search(line) or _TOO_STRONG_RE.search(line):
        return ""
    return line


def fallback_line(seed: str = "") -> str:
    rng = random.Random(seed or None)
    return rng.choice(FALLBACK_LINES)


def note_title(req: NoteRequest, body: str) -> str:
    if req.generate:
        return f"For {req.audience[:1].upper()}{req.audience[1:]}" if req.audience else "From BIP"
    words = body.split()
    return " ".join(words[:6]) + ("..." if len(words) > 6 else "")


_APPLESCRIPT = """on run argv
    set noteBody to item 1 of argv
    tell application "Notes"
        set newNote to make new note with properties {body:noteBody}
        activate
        show newNote
        return id of newNote
    end tell
end run"""


async def create_note(title: str, body: str, *, timeout_sec: float = 12.0) -> tuple[bool, str]:
    """Make the note in Notes and show it. Returns (ok, note id or error)."""
    note_html = f"<h1>{html.escape(title)}</h1><div>{html.escape(body)}</div>"
    try:
        proc = await asyncio.create_subprocess_exec(
            "osascript", "-e", _APPLESCRIPT, note_html,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        out, err = await asyncio.wait_for(proc.communicate(), timeout=timeout_sec)
    except (OSError, asyncio.TimeoutError) as exc:
        return False, f"osascript failed: {exc}"
    if proc.returncode != 0:
        return False, (err or b"").decode("utf-8", "replace").strip()[:200]
    note_id = (out or b"").decode("utf-8", "replace").strip()
    return bool(note_id), note_id or "no note id"
