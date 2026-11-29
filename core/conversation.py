"""Conversation lane: how Bip handles fast, casual speech (CHAINS.md R1-R3, GAPS G38-G41).

Four parts, all deterministic and cheap (no model call):

1. Speech policy (G38). Quiet by default: a successful action says nothing. Bip speaks one short line only to
   answer a question, to say what failed, to ask for a confirmation or for a choice. `BIP_VOICE_MODE=quiet`
   (default) or `talkative` (old behaviour); "be quiet" / "talk to me" switch it at runtime. Every turn's trace
   carries `speech_reason` = none | answer | failure | confirm | clarify.
2. Segmenter (G39). STT text arrives lowercase without punctuation, so an utterance is split on connectors
   (",", "then", "and" + verb), on action-verb boundaries and on repeat or correction phrases, without false
   splits on "buy milk and eggs", "tom and jerry" or "rock and roll playlist".
3. Grammar + working memory (G39, G40). Common segments (tabs, windows, repeats, groups, screenshot, open it,
   bigger, wallpaper and back, volume, scroll, apps, side by side, corrections) parse into actions with resolved
   references. Memory keeps the last action, a typed entity stack, burst groups ("one more" x N, "close all of
   them", "open them again") and previous values for inverses ("put the wallpaper back", "put it back").
4. Executor (G41). Sequential and effect-driven: after each action it polls the effect every 20 ms with a cap per
   action, never a fixed sleep; "stop" / "cancel" / "wait" aborts a running chain; per-segment timings go to the
   trace. Segments the grammar cannot parse go to the existing turn path (the 2B model) with resolved context.

The daemon integration is one small hook (`ConversationLane.install(daemon)` plus a call at the turn entry); the
native layer is reached through the `Effects` protocol so tests drive the lane with a recording fake.
"""

from __future__ import annotations

import asyncio
import copy
import ctypes
import os
import json
import pathlib
import re
import subprocess
import time
import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

# --------------------------------------------------------------------------------------------------------------
# R1 Speech policy (G38)
# --------------------------------------------------------------------------------------------------------------

VOICE_MODE_QUIET = "quiet"
VOICE_MODE_TALKATIVE = "talkative"
SPEECH_REASONS = ("none", "answer", "failure", "confirm", "clarify")
_SPEECH_PRIORITY = {"none": 0, "answer": 1, "clarify": 2, "failure": 3, "confirm": 4}


def default_voice_mode(env: Mapping[str, str] | None = None) -> str:
    raw = str((env if env is not None else os.environ).get("BIP_VOICE_MODE", "")).strip().lower()
    return VOICE_MODE_TALKATIVE if raw in {"talkative", "talk", "verbose", "chatty"} else VOICE_MODE_QUIET


_QUESTION_START_RE = re.compile(
    r"^(?:(?:hey\s+)?bip[\s,]+)?(?:please\s+)?(?:"
    r"what|what's|whats|when|where|who|whom|whose|why|how|which|"
    r"is|are|am|was|were|do|does|did|can|could|will|would|should|have|has|"
    r"can\s+you\s+tell|tell\s+me|read\s+me|read\s+(?:it|that|this|my)|show\s+me\s+what|"
    r"remind\s+me\s+what|any\s+idea|summari[sz]e|explain"
    r")\b",
    re.IGNORECASE,
)
# Requests phrased as polite questions are still commands ("can you open slack", "could you close it").
_POLITE_COMMAND_RE = re.compile(
    r"^(?:can|could|would|will)\s+you\s+(?:please\s+)?(?!tell\b|read\b|explain\b|summari[sz]e\b|check\b|see\b)\w+",
    re.IGNORECASE,
)
_RISKY_RE = re.compile(
    r"\b(?:send|delete|trash|buy|pay|purchase|order|quit|empty|erase|remove|transfer|post|publish|"
    r"submit|overwrite|discard|sure|confirm|proceed|allow)\b",
    re.IGNORECASE,
)
_FAILURE_RE = re.compile(
    r"(?:\b(?:can't|cannot|can not|couldn't|could not|unable|failed|fail|didn't|did not|doesn't|does not|"
    r"isn't|is not|wasn't|won't|blocked|offline|sorry|error|denied|not allowed|invalid|not found|"
    r"don't have|do not have|nothing to|no saved|missing|unavailable|not running|not open|timed out)\b"
    r"|^no\s+(?!problem|worries)\w+)",
    re.IGNORECASE,
)
_CLARIFY_HINT_RE = re.compile(r"\b(?:or|which one|which|go ahead|listening|say that again)\b", re.IGNORECASE)


def is_question(utterance: str) -> bool:
    text = " ".join(str(utterance or "").strip().split())
    if not text:
        return False
    if text.endswith("?"):
        return not _POLITE_COMMAND_RE.match(text)
    if _POLITE_COMMAND_RE.match(text):
        return False
    return bool(_QUESTION_START_RE.match(text))


_CONFIRM_HINT_RE = re.compile(
    r"\b(?:tap\s+yes|say\s+yes|yes\s+or\s+no|are\s+you\s+sure|really\s+want|okay\s+to|ok\s+to|shall\s+i|"
    r"should\s+i|want\s+me\s+to|confirm|approve)\b",
    re.IGNORECASE,
)


def classify_speech(utterance: str, line: str) -> str:
    """Why Bip would say `line` after `utterance`: none (narration of a success) | answer | failure | confirm | clarify."""
    text = " ".join(str(line or "").strip().split())
    if not text:
        return "none"
    if text.endswith("?"):
        if _RISKY_RE.search(text):
            return "confirm"
        return "clarify"
    if _CONFIRM_HINT_RE.search(text):
        return "confirm"
    if is_question(utterance):
        return "answer"
    if _FAILURE_RE.search(text):
        return "failure"
    if re.search(r"\b(?:go ahead|i'm listening|say that again)\b", text, re.IGNORECASE):
        return "clarify"
    return "none"


def merge_speech_reason(current: str, new: str) -> str:
    return new if _SPEECH_PRIORITY.get(new, 0) > _SPEECH_PRIORITY.get(current, 0) else current


_QUIET_TOGGLE_RE = re.compile(
    r"^(?:(?:ok(?:ay)?|hey|bip|please)\s+)*(?:be\s+quiet|quiet\s+mode|shh+|hush|stop\s+talking|"
    r"no\s+more\s+talking|silent\s+mode|be\s+silent|less\s+talking)(?:\s+(?:please|now|bip))*$",
    re.IGNORECASE,
)
_TALK_TOGGLE_RE = re.compile(
    r"^(?:(?:ok(?:ay)?|hey|bip|please)\s+)*(?:talk\s+to\s+me|talkative\s+mode|speak\s+up|"
    r"you\s+can\s+talk(?:\s+again)?|talk\s+again|tell\s+me\s+what\s+you(?:'re|\s+are)\s+doing|"
    r"narrate|voice\s+on)(?:\s+(?:please|now|bip|again))*$",
    re.IGNORECASE,
)


def parse_voice_mode_toggle(utterance: str) -> str | None:
    text = _normalize(utterance)
    if _QUIET_TOGGLE_RE.match(text):
        return VOICE_MODE_QUIET
    if _TALK_TOGGLE_RE.match(text):
        return VOICE_MODE_TALKATIVE
    return None


_STOP_RE = re.compile(
    r"^(?:(?:ok(?:ay)?|bip|hey|no)\s+)*(?:stop|cancel|wait|hold\s+on|stop\s+(?:it|that|now)|cancel\s+(?:it|that)|"
    r"abort|never\s*mind|forget\s+it)(?:\s+(?:please|now|bip|it|that))*$",
    re.IGNORECASE,
)


def is_stop_command(utterance: str) -> bool:
    return bool(_STOP_RE.match(_normalize(utterance)))


# --------------------------------------------------------------------------------------------------------------
# R2 Segmenter (G39)
# --------------------------------------------------------------------------------------------------------------

SPLIT_VERBS = frozenset(
    {
        "open", "close", "make", "put", "take", "set", "go", "show", "hide", "minimize", "maximize", "scroll",
        "type", "switch", "move", "mute", "unmute", "play", "pause", "undo", "redo", "restore", "reopen",
        "delete", "copy", "paste", "select", "zoom", "quit", "launch", "start", "turn", "volume", "swap",
        "capture", "screenshot", "bring", "create", "new", "resize", "center", "focus", "reload", "refresh",
    }
)
# Verbs that are a whole command alone ("reload minimize it" = two segments; but "open new tab" stays one).
_STANDALONE_VERBS = frozenset(
    {"reload", "refresh", "mute", "unmute", "undo", "redo", "minimize", "maximize", "pause", "paste", "hide"}
)
# After these heads the rest of the segment is free text: never split it on verbs.
_FREE_TEXT_HEADS = frozenset({"type", "write", "search", "say", "send", "text", "message", "remind", "note", "google"})
# A verb right after these is a noun or an infinitive ("make a copy", "the show", "how to play").
_NO_SPLIT_BEFORE_PREV = frozenset(
    {"a", "an", "the", "my", "your", "his", "her", "our", "their", "this", "that", "to", "of", "for", "please", "you",
     "i", "we", "and", "or", "it's", "go", "let's", "lets", "can", "could", "would", "will", "just", "dont", "don't",
     "not", "then", "last", "latest", "new", "same"}
)
_FILLER_TOKENS = frozenset(
    {"please", "ok", "okay", "now", "so", "um", "uh", "uhm", "hmm", "bip", "hey", "and", "then", "also", "right",
     "yeah", "can", "could", "would", "you"}
)
_REPEAT_SPLIT_PHRASES: tuple[tuple[str, ...], ...] = (
    ("one", "more", "time"),
    ("and", "another", "one"),
    ("same", "again"),
    ("do", "it", "again"),
    ("do", "that", "again"),
    ("one", "more"),
    ("another", "one"),
    ("and", "another"),
)
_CORRECTION_SPLIT_PHRASES: tuple[tuple[str, ...], ...] = (
    ("no", "no", "wait"),
    ("no", "wait"),
    ("wait", "no"),
    ("no", "no"),
    ("not", "that", "one"),
    ("no", "the", "other", "one"),
    ("i", "mean"),
    ("actually",),
)
_NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "a": 1, "an": 1, "couple": 2, "few": 3,
}
_QUESTION_HEADS = frozenset(
    {"what", "what's", "whats", "when", "where", "who", "why", "how", "which", "is", "are", "do", "does", "did",
     "tell", "read"}
)
_PUNCT_SPLIT_RE = re.compile(r"\s*[,;.!?]+\s*|\s+-\s+")


def _normalize(text: str) -> str:
    return " ".join(str(text or "").strip().lower().replace("’", "'").split())


def _match_phrase(tokens: Sequence[str], i: int, phrases: Sequence[tuple[str, ...]]) -> int:
    for phrase in phrases:
        n = len(phrase)
        if tuple(tokens[i : i + n]) == phrase:
            return n
    return 0


def _is_number_token(tok: str) -> bool:
    return tok.isdigit() or tok in _NUMBER_WORDS


def _clean_segment(tokens: list[str]) -> list[str]:
    toks = list(tokens)
    while toks and toks[0] in _FILLER_TOKENS and not (toks[0] in {"and"} and toks[1:2] == ["another"]):
        if toks[0] == "can" and toks[1:2] != ["you"]:
            break
        toks.pop(0)
    while toks and toks[-1] in {"please", "now", "and", "then", "ok", "okay", "bip"}:
        toks.pop()
    return toks


def segment_utterance(text: str) -> list[str]:
    """Split one utterance into action segments (works with and without punctuation)."""
    raw = str(text or "").strip()
    if not raw:
        return []
    # Punctuation first: each chunk is then split on spoken boundaries.
    chunks = [c for c in _PUNCT_SPLIT_RE.split(raw.lower().replace("’", "'")) if c.strip()]
    out: list[str] = []
    for chunk in chunks:
        out.extend(_segment_tokens(chunk.split()))
    return [s for s in out if s]


def _segment_tokens(tokens: list[str]) -> list[str]:
    segments: list[list[str]] = []
    cur: list[str] = []

    def flush() -> None:
        nonlocal cur
        cleaned = _clean_segment(cur)
        if cleaned:
            segments.append(cleaned)
        cur = []

    def mode_free_text() -> bool:
        head = _clean_segment(cur)
        return bool(head) and (head[0] in _FREE_TEXT_HEADS or head[0] in _QUESTION_HEADS)

    def cur_is_bare_verb() -> bool:
        head = _clean_segment(cur)
        return len(head) == 1 and head[0] in SPLIT_VERBS

    i = 0
    n = len(tokens)
    while i < n:
        tok = tokens[i]
        free = mode_free_text()
        # "then" is always a boundary.
        if tok == "then":
            flush()
            i += 1
            continue
        # Correction phrases start a new segment ("open slack no wait telegram").
        clen = _match_phrase(tokens, i, _CORRECTION_SPLIT_PHRASES)
        if clen and _clean_segment(cur) and not free:
            flush()
            cur.extend(tokens[i : i + clen])
            i += clen
            continue
        # Repeat phrases start a new segment unless the segment is a bare verb ("open one more").
        rlen = _match_phrase(tokens, i, _REPEAT_SPLIT_PHRASES)
        if rlen and _clean_segment(cur) and not cur_is_bare_verb() and not free:
            flush()
            cur.extend(tokens[i : i + rlen])
            i += rlen
            flush()
            continue
        # "<n> more" / "<n> more times" as its own segment.
        if (
            _is_number_token(tok)
            and tok not in {"a", "an"}
            and i + 1 < n
            and tokens[i + 1] == "more"
            and _clean_segment(cur)
            and not cur_is_bare_verb()
            and not free
        ):
            flush()
            take = 3 if i + 2 < n and tokens[i + 2] in {"times", "time"} else 2
            cur.extend(tokens[i : i + take])
            i += take
            flush()
            continue
        # "and" + verb is a boundary; "and" otherwise stays inside ("buy milk and eggs").
        if tok == "and" and i + 1 < n and (tokens[i + 1] in SPLIT_VERBS) and not free:
            flush()
            i += 1
            continue
        # Bare verb boundary.
        if tok in SPLIT_VERBS and _clean_segment(cur) and not free:
            prev = cur[-1] if cur else ""
            head = _clean_segment(cur)
            bare = len(head) == 1 and head[0] in SPLIT_VERBS and head[0] not in _STANDALONE_VERBS
            if prev not in _NO_SPLIT_BEFORE_PREV and not bare:
                flush()
        cur.append(tok)
        i += 1
    flush()
    return [" ".join(s) for s in segments]


# --------------------------------------------------------------------------------------------------------------
# R3 Working memory (G40)
# --------------------------------------------------------------------------------------------------------------

MEMORY_TTL_SEC = 600.0


@dataclass(slots=True)
class Entity:
    kind: str  # tab | window | app | file | screenshot | wallpaper | volume
    app: str = ""
    ref: str = ""  # window id, file path
    ts: float = 0.0
    group: int = 0
    closed: bool = False
    wall: float = field(default_factory=time.time)  # wall clock, compared with wallpaper_manager's last_photo.json


@dataclass(slots=True)
class Action:
    kind: str
    args: dict[str, Any] = field(default_factory=dict)
    count: int = 1

    def copy(self, **overrides: Any) -> Action:
        args = dict(self.args)
        args.update(overrides.pop("args", {}) or {})
        return Action(kind=overrides.get("kind", self.kind), args=args, count=int(overrides.get("count", self.count)))


@dataclass(slots=True)
class WorkingMemory:
    ttl_sec: float = MEMORY_TTL_SEC
    clock: Callable[[], float] = time.monotonic
    last_action: Action | None = None
    last_work_action: Action | None = None  # the last action that is not app navigation ("do the same there")
    volume_before_set: int | None = None
    last_ts: float = 0.0
    entities: list[Entity] = field(default_factory=list)
    burst: list[Entity] = field(default_factory=list)
    burst_kind: str = ""
    closed_group: list[Entity] = field(default_factory=list)
    group_seq: int = 0
    apps: list[str] = field(default_factory=list)  # most recent first
    wallpaper_changed: bool = False
    volume_anchor: int | None = None
    volume_prev: int | None = None
    volume_level: int | None = None
    frame_prev: dict[str, Any] | None = None
    frame_app: str = ""
    last_reversible: str = ""  # wallpaper | volume | frame | close
    timer_ask_ts: float = 0.0  # "For how long?" was asked (the next duration starts the timer)
    pair: list[str] = field(default_factory=list)  # apps put side by side, [left, right]
    choice: list[tuple[str, str]] = field(default_factory=list)  # pending clarify: (distinguishing word, path)
    choice_ts: float = 0.0

    def expire(self) -> None:
        if self.last_ts and self.clock() - self.last_ts > self.ttl_sec:
            self.reset()

    def reset(self) -> None:
        self.last_action = None
        self.last_work_action = None
        self.volume_before_set = None
        self.last_ts = 0.0
        self.entities.clear()
        self.burst.clear()
        self.burst_kind = ""
        self.closed_group.clear()
        self.apps.clear()
        self.wallpaper_changed = False
        self.volume_anchor = self.volume_prev = self.volume_level = None
        self.frame_prev = None
        self.frame_app = ""
        self.last_reversible = ""
        self.pair.clear()
        self.choice.clear()

    def touch(self) -> None:
        self.last_ts = self.clock()

    def push(self, ent: Entity) -> Entity:
        ent.ts = self.clock()
        self.entities.append(ent)
        del self.entities[:-64]
        self.touch()
        return ent

    def note_app(self, app: str) -> None:
        if not app:
            return
        self.apps = [app] + [a for a in self.apps if a.lower() != app.lower()]
        del self.apps[8:]
        self.push(Entity(kind="app", app=app))

    def latest(self, kinds: Sequence[str], *, include_closed: bool = False) -> Entity | None:
        for ent in reversed(self.entities):
            if ent.kind in kinds and (include_closed or not ent.closed):
                return ent
        return None

    def open_group(self) -> list[Entity]:
        return [e for e in self.burst if not e.closed]


# --------------------------------------------------------------------------------------------------------------
# Grammar (G39, G40): segment -> Action
# --------------------------------------------------------------------------------------------------------------

_DET = r"(?:the|a|an|this|that|my|new|another|one\s+more|a\s+new|another\s+new|the\s+new)"
_PRON = r"(?:it|that|this|this\s+one|that\s+one)"
_GROUP = (
    r"(?:all\s+of\s+them|all\s+of\s+those|all\s+them|them\s+all|all|them|those|these|both|both\s+of\s+them|"
    r"the\s+(?:last\s+)?(?:two|three|four|five|\d+)(?:\s+(?:windows|tabs|ones))?|all\s+(?:the\s+)?(?:new\s+)?"
    r"(?:windows|tabs|ones)|the\s+new\s+(?:windows|tabs|ones))"
)
_AMOUNT_RE = re.compile(r"\b(?:a\s+lot|lots|way|much|a\s+ton|really)\b")
_SMALL_RE = re.compile(r"\b(?:a\s+(?:bit|little|tad)|slightly|little)\b")
_BROWSERS = ("Google Chrome", "Safari", "Arc", "Firefox", "Brave Browser", "Microsoft Edge", "Chromium")
_NON_TARGET_FRONT = frozenset({"", "unknown", "bip", "bipoverlay", "bipnative", "loginwindow", "dock"})
_APP_ALIASES = {
    "chrome": "Google Chrome", "google chrome": "Google Chrome", "the browser": "Google Chrome",
    "browser": "Google Chrome", "vs code": "Visual Studio Code", "vscode": "Visual Studio Code",
    "text edit": "TextEdit", "textedit": "TextEdit", "calculator": "Calculator", "notes": "Notes",
    "finder": "Finder", "files": "Finder", "file manager": "Finder", "file browser": "Finder", "preview": "Preview", "slack": "Slack", "telegram": "Telegram", "safari": "Safari",
    "spotify": "Spotify", "mail": "Mail", "music": "Music", "terminal": "Terminal", "calendar": "Calendar",
    "reminders": "Reminders", "messages": "Messages", "keynote": "Keynote", "photo booth": "Photo Booth",
}


_KEY_GRAMMAR: tuple[tuple[str, str, str], ...] = (
    (r"(?:go\s+to\s+(?:the\s+)?)?next\s+tab|(?:switch\s+to\s+)?(?:the\s+)?next\s+tab|tab\s+(?:right|forward)", "ctrl+tab", "browser"),
    (r"(?:go\s+to\s+(?:the\s+)?)?(?:previous|prev|last)\s+tab|(?:switch\s+to\s+)?(?:the\s+)?previous\s+tab|tab\s+(?:left|back)", "ctrl+shift+tab", "browser"),
    (r"go\s+back|back|(?:go\s+to\s+(?:the\s+)?)?previous\s+page|page\s+back", "cmd+[", "browser"),
    (r"go\s+forward|forward|(?:go\s+to\s+(?:the\s+)?)?next\s+page|page\s+forward", "cmd+]", "browser"),
    (r"(?:reload|refresh)(?:\s+(?:it|the\s+page|this\s+page|the\s+tab|this))?", "cmd+r", "browser"),
    (r"zoom\s+in(?:\s+(?:on\s+)?(?:the\s+page|it|this))?|make\s+(?:the\s+)?(?:text|page|font)\s+bigger", "cmd+=", "front"),
    (r"zoom\s+out(?:\s+(?:of\s+)?(?:the\s+page|it|this))?|make\s+(?:the\s+)?(?:text|page|font)\s+smaller", "cmd+-", "front"),
    (r"(?:reset\s+(?:the\s+)?zoom|actual\s+size)", "cmd+0", "front"),
    # Bare "fullscreen" stays on the legacy path (YouTube video full screen key, desktop_control).
    (r"(?:make\s+(?:it|this|that|the\s+window)|go|enter|toggle)\s+full\s*screen(?:\s+mode)?|(?:exit|leave)\s+full\s*screen", "ctrl+cmd+f", "front"),
    (r"hide(?:\s+(?:it|that|this|the\s+app|this\s+app))?", "cmd+h", "front"),
)


_NOT_FILE_WORDS = frozenset(
    {"desktop", "documents", "downloads", "applications", "apps", "home", "pictures", "photos", "music", "movies",
     "trash", "folder", "finder", "tab", "window", "browser", "inbox", "email", "mail", "messages", "calendar",
     "notes", "last", "camera", "screenshot", "wallpaper", "settings", "deck", "presentation", "it", "that", "this"}
)
_PANE_WORDS = (
    r"bluetooth|wi-?fi|wifi|vpn|network|sound|displays?|battery|general|privacy(?:\s+(?:and|&)\s+security)?|notifications|"
    r"keyboard|trackpad|mouse|appearance|accessibility|focus|screen\s+time|control\s+cent(?:er|re)|siri|spotlight|"
    r"lock\s+screen|login\s+items|users(?:\s+(?:and|&)\s+groups)?|passwords|internet\s+accounts|game\s+center|"
    r"desktop\s+(?:and|&)\s+dock|energy|time\s+machine|software\s+update|storage|sharing|date\s+(?:and|&)\s+time"
)
_SOCIAL_TOKENS = frozenset(
    {"thank", "thanks", "thx", "you", "great", "cool", "ok", "okay", "nice", "um", "uh", "uhm", "hmm", "perfect",
     "awesome", "good", "alright", "sure", "yeah", "yep", "wow", "lovely", "sweet", "cheers", "got", "it", "very",
     "much", "so", "bip", "beautiful", "amazing", "brilliant", "excellent", "fine", "right", "oh", "ah", "job", "work",
     "well", "done", "that's", "thats", "is", "was", "really", "super", "fantastic", "the", "a", "lot", "mate"}
)
_DISFLUENCY_TOKENS = _SOCIAL_TOKENS | frozenset({"i", "mean", "actually", "like", "just", "please", "now", "and", "but", "then"})


def is_social(utterance: str) -> bool:
    """'thank you' / 'great. um. thank you' / 'cool' / 'ok': no action, no speech (Andrii 09:31: it pressed Enter)."""
    toks = re.findall(r"[a-z']+", _normalize(utterance))
    return bool(toks) and all(t in _SOCIAL_TOKENS for t in toks) and not set(toks) <= {"you", "it", "the", "a", "is", "was"}


def is_repetition_hallucination(utterance: str) -> bool:
    """STT loops ('tuesday tuesday tuesday ...', '1.5% 1.5% ...'): one token or bigram >= 4x in a row, or a unique-token
    ratio < 0.3 over >= 8 tokens. Real repeats ('one more one more ...', 'scroll down' x4) contain a command word."""
    toks = re.findall(r"[\w.%'-]+", _normalize(utterance))
    if len(toks) < 4:
        return False
    legit = SPLIT_VERBS | {"more", "again", "another", "louder", "quieter", "next", "back", "up", "down", "left", "right", "tab"}

    def _bad(unit: Sequence[str]) -> bool:
        return not (set(unit) & legit)

    for n in (1, 2):
        for i in range(len(toks) - n * 4 + 1):
            unit = toks[i : i + n]
            if all(toks[i + k * n : i + (k + 1) * n] == unit for k in range(4)) and _bad(unit):
                return True
    return len(toks) >= 8 and len(set(toks)) / len(toks) < 0.3 and _bad(set(toks))


def dedupe_repeated_sentence(text: str) -> str:
    """'Can you please close the window? Can you please close the window' -> once (spans >= 4 words, >= 4 distinct)."""
    raw = str(text or "").split()
    norm = [re.sub(r"[^\w']", "", w.lower()) for w in raw]
    i = 0
    while i < len(norm):
        for k in range((len(norm) - i) // 2, 3, -1):
            span = norm[i : i + k]
            if len(set(span)) >= 4 and span == norm[i + k : i + 2 * k]:
                del raw[i + k : i + 2 * k]
                del norm[i + k : i + 2 * k]
                break
        else:
            i += 1
    return " ".join(raw)


# ---- Small talk and jokes (item 6, 10:07): one table, easy to edit. Always spoken, 0 model calls.
JOKES: tuple[str, ...] = (
    "Why did the Mac go to therapy? Too many unresolved windows.",
    "My cursor and I broke up. It kept pointing at other things.",
    "I live in your notch. My only natural enemy is a full-screen video.",
    "Why do hackers love dark mode? Light attracts bugs.",
    "I asked the Wi-Fi for commitment. It said it needed more space.",
    "A hackathon is a sleepover where the snacks are energy drinks and the ghost stories are bugs.",
    "Why did the window close itself? It needed some me-time.",
    "I'd tell you a joke about UDP, but you might not get it.",
    "There are ten kinds of people. Those who get binary and those who don't.",
    "My favorite workout? Dragging windows between two monitors.",
    "Why was the computer cold? It left its windows open.",
    "I'm two eyes and a lot of opinions. Basically a cloud that stayed home.",
    "The Mac fan just turned on. Even it thinks this demo is hot.",
    "I don't have bugs. I have surprise features.",
    "Undo is my favorite time machine. It works on everything except my jokes.",
    "Why did the cursor blink? It saw your code.",
    "My Wi-Fi password is 'incorrect'. So when you forget it, it tells you.",
    "Hackathon tip: sleep is just a bug in the human schedule.",
    "I tried to roll away from work. Turns out the Dock is very sticky.",
    "Why did the screenshot win an award? It really captured the moment.",
    "A tab walked into a bar. Forty more tabs opened behind it.",
    "Living in a notch is great. Every bad day, I just blink it away.",
    "Why did the developer go broke? He spent all his cache.",
    "The cloud is just someone else's computer. I'm just your computer, being cute.",
    "I asked Spotlight for the meaning of life. It found forty-two files.",
    "Why did the Wi-Fi and the router split up? Strong signal, zero connection.",
    "Judges love me. I'm small, offline, and I never crash during demos. Mostly.",
    "My cardio is spinning the beach ball. Fifteen seconds, every day.",
    "Why did the keyboard sleep so well? It had two shifts off.",
    "I put myself on airplane mode. Still here. Still judging your tabs.",
)
SMALL_TALK: tuple[tuple[str, str, tuple[str, str, str]], ...] = (
    # (key, regex over the normalized utterance, three playful variants <= 15 words)
    ("how_are_you", r"how\s+(?:are|r)\s+(?:you|u|ya)(?:\s+doing)?(?:\s+today)?|how(?:'s|\s+is)\s+it\s+going|how\s+do\s+you\s+feel",
     ("Living my best life in your notch. Free rent, great view. You?", "Honestly? Great. No Wi-Fi, no drama. How about you?", "Two eyes, zero bugs, one favorite human. Pretty good day!")),
    ("whats_up", r"what(?:'s|\s+is)\s+up|sup|wassup|what's\s+new",
     ("Just hovering here, waiting for your next idea.", "The cursor, mostly. What can I do?", "Not much, just keeping your windows in line.")),
    ("are_you_ok", r"are\s+you\s+(?:ok|okay|alright|all\s+right|fine|there|alive)",
     ("Totally fine. Just blinking professionally.", "All systems blinky!", "I'm great. Just counting your open tabs.")),
    ("like_me", r"do\s+you\s+(?:like|love)\s+me|you\s+like\s+me",
     ("Like you? You're my favorite human on this Mac.", "Obviously. You're the one who talks to me.", "More than I like closing windows. And I love that.")),
    ("who_are_you", r"who\s+are\s+you|what\s+are\s+you",
     ("I'm Bip. Two eyes in your notch, a tiny brain on your Mac, zero cloud.", "Bip! I run your Mac by voice, and I never phone home.", "Bip. Your Mac's tiny sidekick. I click so you don't have to.")),
    ("name", r"what(?:'s|\s+is)\s+your\s+name|do\s+you\s+have\s+a\s+name",
     ("I'm Bip. Short name, big eyes.", "Bip. Like a beep, but with opinions.", "The name's Bip. Notch resident, part-time comedian.")),
    ("good_job", r"good\s+(?:job|work|boy|girl|bip)|well\s+done|nice\s+(?:job|work|one)|great\s+(?:job|work)|you(?:'re|\s+are)\s+(?:great|awesome|amazing|the\s+best)",
     ("Thanks! I'll be insufferable for at least a minute.", "Teamwork! You talk, I click.", "Stop it, my eyes are glowing.")),
    ("funny", r"you(?:'re|\s+are)\s+(?:so\s+|really\s+|very\s+)?funny|that(?:'s|\s+was)\s+(?:so\s+)?funny|lol|haha+",
     ("I try! My jokes run offline, so zero lag.", "Thanks, I've been practicing on the Trash.", "Comedy is all timing. And decent Wi-Fi.")),
    ("love_you", r"i\s+love\s+you|love\s+you(?:\s+bip)?",
     ("Aww, I love you too. In a strictly offline way.", "Careful, I might start purring.", "Right back at you, human.")),
    ("stupid", r"you(?:'re|\s+are)\s+(?:so\s+|really\s+)?(?:stupid|dumb|an?\s+idiot|useless)",
     ("Fair. My brain is two billion parameters of vibes. Wink.", "Hey, I'm two eyes with a to-do list. Be gentle. Wink.", "True, but I'm the cute kind of stupid. Wink.")),
    ("suck", r"you\s+suck|you(?:'re|\s+are)\s+(?:bad|terrible|the\s+worst)",
     ("Ouch! I'll sulk in the notch and improve.", "Noted. Filing that under feedback, gently.", "Harsh! Tell me what to fix and I'll try.")),
)
_JOKE_RE = re.compile(
    r"(?:(?:can|could|would)\s+you\s+)?(?:tell|make|say|give)\s+(?:me\s+|us\s+)?(?:a\s+|another\s+|one\s+more\s+|some\s+)?"
    r"(?:(?:good|funny|bad|new)\s+)?(?:joke|jokes|pun)|say\s+something\s+funny|make\s+me\s+laugh|be\s+funny|"
    r"(?:do\s+you\s+)?know\s+any\s+jokes|joke|a\s+joke"
)
_JOKE_AGAIN_RE = re.compile(r"(?:and\s+)?(?:another|one\s+more|more|again|another\s+one|tell\s+me\s+another(?:\s+one)?)")


class SmallTalk:
    """Rotating jokes (no repeat until the list is used up) and playful replies, from the tables above."""

    def __init__(self, seed: int | None = None) -> None:
        import random

        self._rng = random.Random(seed)
        self._deck: list[int] = []
        self._turn: dict[str, int] = {}
        self.last_joke_ts = 0.0

    def joke(self) -> str:
        if not self._deck:
            self._deck = list(range(len(JOKES)))
            self._rng.shuffle(self._deck)
        self.last_joke_ts = time.monotonic()
        return JOKES[self._deck.pop()]

    @staticmethod
    def _key(utterance: str) -> str:
        s = re.sub(r"[?!.,;:]+", " ", _normalize(utterance))  # "How are you?" / "Who are you, Bip?"
        s = re.sub(r"\s+", " ", s).strip()
        s = re.sub(r"^(?:(?:hey|hi|so|um|uh|ok|okay|well|bip|and)\s+)+", "", s).strip()
        return re.sub(r"\s+(?:please|bip|now|again)$", "", s).strip()

    def is_joke_request(self, utterance: str) -> bool:
        """'tell me a joke' / 'another one' after a joke: the curated deck, never the chat model (instant, stage-safe)."""
        s = self._key(utterance)
        return bool(s) and bool(_JOKE_RE.fullmatch(s) or (self.recent_joke() and _JOKE_AGAIN_RE.fullmatch(s)))

    def reply(self, utterance: str) -> str | None:
        s = self._key(utterance)
        if not s:
            return None
        if self.is_joke_request(utterance):
            return self.joke()
        for key, rx, variants in SMALL_TALK:
            if re.fullmatch(rf"(?:{rx})(?:\s+(?:bip|today|right\s+now))?", s):
                i = self._turn.get(key, 0)
                self._turn[key] = i + 1
                return variants[i % len(variants)]
        return None

    def recent_joke(self, within: float = 120.0) -> bool:
        return bool(self.last_joke_ts) and time.monotonic() - self.last_joke_ts <= within


_KIND_FAIL_LINES = {
    "window_new": "Couldn't open another window.", "window_close": "Couldn't close the window.",
    "tab_new": "Couldn't open a new tab.", "tab_close": "Couldn't close the tab.", "close_group": "Couldn't close them.",
    "reopen_group": "Couldn't reopen them.", "reopen_closed": "Couldn't reopen it.", "open_app": "Couldn't open that app.",
    "quit_apps": "Couldn't close that app.", "screenshot": "Couldn't take the screenshot.",
}
# ---- v1.0.4 (10:54): hands-free follow-up utterances act only when they clearly address Bip
FOLLOWUP_COMMAND_VERBS = frozenset(
    {"open", "close", "quit", "make", "take", "put", "search", "find", "type", "write", "send", "scroll", "click", "go",
     "show", "turn", "set", "start", "stop", "undo", "crop", "save", "check", "play", "pause", "mute", "unmute",
     "launch", "minimize", "maximize", "reopen", "restore", "recover", "delete", "cancel", "tell", "read", "copy",
     "paste", "select", "press", "hit", "move", "resize", "lock", "switch", "skip", "resume", "hide", "bring",
     "change", "empty", "rename", "create", "zoom", "reload", "refresh", "volume", "louder", "quieter", "next",
     "previous", "screenshot", "snap", "kill", "exit", "revert", "add", "remove"}
)
_FOLLOWUP_FILLER_RE = re.compile(
    r"^(?:(?:yeah|yes|yep|ok|okay|so|um+|uh+|uhm|and|now|hey|hi|alright|well|just|oh|actually|please|right|then)[\s,.!]+)+"
)
_BIP_NAME_RE = re.compile(r"\b(?:bip|beep|bipp|beeb|bib)\b")
_ASK_BIP_RE = re.compile(r"^(?:can|could|would|will|do|did|are|is|have|what|what's|whats|how|who|where|when|why|which)\b")
_OTHER_PEOPLE_RE = re.compile(r"\b(?:we|we'll|we're|we've|us|our|they|them|their|he|she|his|her|i|i'm|i've|i'll|my|me)\b")


def addresses_bip(raw: str, *, awaiting_reply: bool = False, parses: Callable[[str], bool] | None = None) -> bool:
    """True when a hands-free utterance (no wake word, no push-to-talk) clearly talks to Bip.

    It names Bip; starts with a command verb; is a direct question to Bip ("can you ...", "what's your name",
    a short "what time is it"); is a short (<= 8 words) reply while Bip waits for one; or the lane's grammar
    parses it ("one more", "close it"). Anything else is ambient speech near Bip and is dropped silently.
    """
    text = " ".join(str(raw or "").lower().replace("\u2019", "'").split())
    if not text:
        return False
    if _BIP_NAME_RE.search(text):
        return True
    s = _FOLLOWUP_FILLER_RE.sub("", text).strip(" ,.!?")
    words = re.findall(r"[a-z0-9']+", s)
    if not words:
        return False
    if words[0] in FOLLOWUP_COMMAND_VERBS:
        return True
    if len(words) > 25:
        return False  # long run-on talk without "Bip" and without a command verb up front
    if awaiting_reply and len(words) <= 8:
        return True
    if _ASK_BIP_RE.match(s):
        if re.search(r"\b(?:you|your|you're|yours|ya|u)\b", s):
            return True
        if len(words) <= 8 and not _OTHER_PEOPLE_RE.search(s):
            return True  # "what time is it", "what's the date today", "is slack open"
    if parses is not None and len(words) <= 12:
        try:
            return bool(parses(s))
        except Exception:  # noqa: BLE001
            return False
    return False


_WINDOW_KIND_PREFIXES = ("window_", "tab_", "close_", "reopen_")
_PEOPLE_APPS = frozenset({"Slack", "Telegram", "WhatsApp", "Messages", "Discord", "Mail", "Signal", "Microsoft Teams"})
_SHORT_APPS = {"Google Chrome": "Chrome", "Visual Studio Code": "VS Code", "Microsoft Teams": "Teams", "System Settings": "Settings"}


def _remember_image(fx: Any, path: str) -> None:
    fn = getattr(fx, "remember_image", None)
    if fn is not None and path:
        try:
            fn(path)
        except Exception:  # noqa: BLE001 - the shared image memory is best effort
            pass


def _last_image(fx: Any) -> tuple[str, float] | None:
    fn = getattr(fx, "last_image", None)
    try:
        return fn() if fn is not None else None
    except Exception:  # noqa: BLE001
        return None


def _short_app(app: str) -> str:
    return _SHORT_APPS.get(app, app)


_FOLDER_WORDS = frozenset(
    {"downloads", "download", "documents", "docs", "desktop", "applications", "apps", "home", "trash", "bin", "recents",
     "recent", "pictures", "music", "movies", "videos", "icloud", "library", "airdrop", "computer", "network"}
)


def _is_folder_target(raw: str) -> bool:
    """'downloads', 'my home folder', 'the trash', 'icloud drive', 'the documents folder': Finder places, not apps."""
    t = re.sub(r"^(?:(?:the|my|our)\s+)+", "", _normalize(raw))
    t = re.sub(r"\s+(?:please|now|again)$", "", t).strip()
    if not t:
        return False
    if re.search(r"\b(?:folder|directory|dir|drive)\b", t):
        return True
    return t.split()[0] in _FOLDER_WORDS


_ORDINALS = {"first": 0, "1st": 0, "one": 0, "second": 1, "2nd": 1, "two": 1, "third": 2, "3rd": 2, "three": 2}


def _pick_choice(s: str, choice: Sequence[tuple[str, str]]) -> str:
    text = re.sub(r"^(?:the|no|um|uh|ok|okay|yes)\s+", "", s).strip()
    text = re.sub(r"\s+(?:one|file|please)$", "", text).strip()
    for word, path in choice:
        if text == word.lower() or text == f"the {word.lower()}":
            return path
    if text in _ORDINALS and _ORDINALS[text] < len(choice):
        return choice[_ORDINALS[text]][1]
    if text in {"last", "the last", "latest", "newest"}:
        return choice[-1][1]
    if text in {"other", "the other", "other one"} and len(choice) == 2:
        return choice[1][1]
    return ""


def distinguishing_words(names: Sequence[str]) -> list[str]:
    """['report-June.pdf', 'report-July.pdf'] -> ['June', 'July'] (the word each name has and the others lack)."""
    toks = [[t for t in re.split(r"[\s_.\-()]+", pathlib.Path(n).stem) if t] for n in names]
    common = set.intersection(*[{t.lower() for t in tk} for tk in toks]) if toks else set()
    out = []
    for tk, n in zip(toks, names, strict=True):
        diff = [t for t in tk if t.lower() not in common]
        out.append(" ".join(diff) if diff else pathlib.Path(n).stem)
    return out


def _count_from(text: str, default: int = 1) -> int:
    m = re.search(r"\b(\d+|one|two|three|four|five|six|seven|eight|nine|ten|couple|few)\s+(?:more|times|time)\b", text)
    if m:
        tok = m.group(1)
        return int(tok) if tok.isdigit() else _NUMBER_WORDS.get(tok, default)
    if re.search(r"\btwice\b", text):
        return 2
    if re.search(r"\bthrice\b", text):
        return 3
    return default


def _group_size(text: str) -> int | None:
    m = re.search(r"\bthe\s+(?:last\s+)?(two|three|four|five|\d+)\b", text)
    if m:
        tok = m.group(1)
        return int(tok) if tok.isdigit() else _NUMBER_WORDS.get(tok)
    if re.search(r"\bboth\b", text):
        return 2
    return None


@dataclass(slots=True)
class ParseContext:
    resolve_app: Callable[[str], str | None]
    looks_like_app: Callable[[str], bool] = lambda _name: False
    fuzzy_app: Callable[[str], str | None] = lambda _name: None


_NUM_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
              "nine": 9, "ten": 10, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "sixty": 60, "half": 0.5}


def _duration_sec(s: str) -> int:
    """'5 minutes' / 'on 5 minutes maybe' / 'ten seconds' / 'half an hour' / '1.5 hours' -> seconds (0 = none)."""
    if re.search(r"\bhalf\s+an?\s+hour\b", s):
        return 1800
    m = re.search(r"\b(\d+(?:\.\d+)?|a|an|one|two|three|four|five|six|seven|eight|nine|ten|fifteen|twenty|thirty|forty|sixty)"
                  r"\s*-?\s*(seconds?|secs?|minutes?|mins?|hours?|hrs?)\b", s)
    if not m:
        return 0
    n = float(m.group(1)) if m.group(1)[0].isdigit() else float(_NUM_WORDS[m.group(1)])
    unit = 1 if m.group(2).startswith("s") else (3600 if m.group(2).startswith("h") else 60)
    return max(1, min(86400, int(n * unit)))


def _resolve_app_name(raw: str, ctx: ParseContext) -> str | None:
    name = re.sub(r"^(?:the|my)\s+", "", raw.strip().lower())
    name = re.sub(r"\s+(?:app|application|again|please|now)$", "", name).strip()
    if not name or name in {"it", "that", "this", "them", "those", "a window", "a tab", "the tab", "the window"}:
        return None
    if name in _APP_ALIASES:
        return _APP_ALIASES[name]
    return ctx.resolve_app(name)


def parse_segment(segment: str, mem: WorkingMemory, ctx: ParseContext) -> Action | None:
    """Parse one segment into an Action using working memory, or None (hand to the model path)."""
    s = _normalize(segment)
    s = re.sub(r"\b([a-z']+)(?:\s+\1\b)+", r"\1", s) if not re.search(r"\b(?:more|again)\b", s) else s  # "can can you"
    s = re.sub(r"^(?:(?:yeah|yes|yep|ok|okay|so|um|uh|well|hey|bip|actually|i\s+mean|alright|and|now)\s+)+(?=\S+\s+\S)", "", s).strip()
    s = re.sub(r"^(?:please\s+|can\s+you\s+|could\s+you\s+|would\s+you\s+|will\s+you\s+)+", "", s).strip()
    s = re.sub(r"\s+(?:please|for\s+me|now)$", "", s).strip()
    if not s:
        return None

    # --- Bip's own HUD timers / alarms (09:44 f): never the model, never a file delete
    if re.fullmatch(r"(?:delete|cancel|stop|remove|kill|clear|turn\s+off|dismiss|end)\s+(?:the\s+|my\s+|that\s+|this\s+|those\s+)?"
                    r"(all\s+(?:of\s+)?(?:the\s+|my\s+)?)?(?:alarms?|timers?|countdowns?)(?:\s+.*)?", s):
        return Action("timer_cancel", {"all": bool(re.search(r"\ball\b|\b(?:alarms|timers|countdowns)\b", s))})
    sec = _duration_sec(s)
    if mem.timer_ask_ts and mem.clock() - mem.timer_ask_ts <= 90.0 and sec and len(s.split()) <= 6:
        mem.timer_ask_ts = 0.0
        return Action("timer_start", {"sec": sec})
    if re.search(r"\b(?:alarm|timer|countdown)\b", s) and re.match(r"(?:set|put|start|make|create|add|give\s+me|i\s+need|\d+|a\s|an?\s|one|two|three|five|ten)", s):
        if sec:
            return Action("timer_start", {"sec": sec})
        if re.match(r"(?:set|put|start|make|create|add|give\s+me|i\s+need)\b", s):
            return Action("timer_ask")

    if is_stop_command(s):
        return Action("stop")

    # --- a pending choice ("June or July?") -> "july" / "the july one" / "the second one" / "the other one"
    if mem.choice and mem.clock() - mem.choice_ts <= 120.0:
        picked = _pick_choice(s, mem.choice)
        if picked:
            return Action("choose", {"path": picked})

    # --- answers from working memory
    if re.fullmatch(r"what\s+(?:did|have)\s+i\s+(?:just\s+)?(?:typed?|written|write|wrote|entered)(?:\s+(?:just\s+)?now)?|what\s+was\s+(?:that|the\s+last\s+thing)\s+i\s+typed|read\s+(?:me\s+)?(?:back\s+)?what\s+i\s+(?:just\s+)?typed", s):
        return Action("answer_typed")
    if s in {"new topic", "forget that", "start over", "fresh start"}:
        return Action("forget")

    # --- corrections: "no wait telegram", "actually slack", "i mean the other one"
    m = re.match(r"^(?:no\s+no\s+wait|no\s+wait|wait\s+no|no\s+no|actually|i\s+mean|no)\s+(?:it's\s+|i\s+meant\s+)?(.+)$", s)
    if m and not s.startswith("no more"):
        rest = m.group(1).strip()
        rest = re.sub(r"^(?:open|launch|go\s+to|switch\s+to)\s+", "", rest)
        if re.fullmatch(r"(?:the\s+)?other\s+one|the\s+second(?:\s+one)?|the\s+first(?:\s+one)?", rest):
            return None  # candidate choice: the model path owns clarify flows today
        app = _resolve_app_name(rest, ctx)
        if app:
            return Action("open_app", {"app": app, "correction": True})
        rest2 = re.sub(r"^(?:(?:can|could|would)\s+)+(?:you\s+)?(?:please\s+)?", "", m.group(1).strip())
        return parse_segment(rest2, mem, ctx) if rest2 and rest2 != s else None

    # --- repeats: "one more", "another one", "again", "3 more", "twice", "more", "a lot more"
    if re.fullmatch(
        r"(?:(?:open|make|do|add|give\s+me)\s+)?(?:one\s+more(?:\s+time)?|another(?:\s+one)?|and\s+another(?:\s+one)?|"
        r"same\s+again|again|do\s+it\s+again|do\s+that\s+again|repeat(?:\s+that)?|once\s+more|"
        r"(?:\d+|two|three|four|five|six|seven|eight|nine|ten|couple|few)\s+more(?:\s+times?)?|twice|thrice|"
        r"(?:\d+|two|three|four|five)\s+times)",
        s,
    ):
        if mem.last_action is None:
            return None
        count = _count_from(s, 1)
        return mem.last_action.copy(count=count, args={"repeat": True})
    if re.fullmatch(r"(?:a\s+(?:bit|little)\s+|a\s+lot\s+|much\s+|way\s+|some\s+|lots\s+)?more", s):
        last = mem.last_action
        if last is None:
            return None
        if last.kind == "scroll":
            amt = 5 if _AMOUNT_RE.search(s) else (1 if _SMALL_RE.search(s) else int(last.args.get("amount", 3)))
            return last.copy(args={"amount": amt, "repeat": True})
        if last.kind == "volume_step":
            step = 25 if _AMOUNT_RE.search(s) else 10
            sign = 1 if int(last.args.get("delta", 10)) >= 0 else -1
            return last.copy(args={"delta": sign * step, "repeat": True})
        return last.copy(args={"repeat": True})

    # --- "do the same for slack" / "do the same there" / "same for telegram"
    m = re.fullmatch(r"(?:do\s+)?(?:the\s+)?same(?:\s+thing)?(?:\s+(?:for|in|on|with|to)\s+(.+?)|\s+(there|here))?", s)
    if m and (mem.last_work_action or mem.last_action) is not None:
        target = m.group(1)
        app = _resolve_app_name(target, ctx) if target else (mem.apps[0] if mem.apps else None)
        base = mem.last_work_action or mem.last_action
        if base is None:
            return None
        act = base.copy(args={"repeat": True})
        if app:
            act.args["app"] = app
            act.args["target_app"] = app
        return act

    # --- voice volume
    m = re.fullmatch(r"(?:set\s+|turn\s+|put\s+)?(?:the\s+)?(?:volume|sound)\s+(?:to\s+|at\s+)?(\d{1,3})(?:\s*(?:percent|%))?", s) or re.fullmatch(
        r"(?:set|turn|put)\s+(?:the\s+)?(?:volume|sound)\s+(?:to|at)\s+(\d{1,3})(?:\s*(?:percent|%))?", s
    )
    if m:
        return Action("volume_set", {"level": max(0, min(100, int(m.group(1))))})
    if re.fullmatch(r"(?:mute|mute\s+(?:it|the\s+sound|the\s+volume|audio|sound)|silence)", s):
        return Action("volume_mute", {"muted": True})
    if re.fullmatch(r"unmute(?:\s+(?:it|the\s+sound|the\s+volume|audio|sound))?", s):
        return Action("volume_mute", {"muted": False})
    up = re.fullmatch(
        r"(?:(?:a\s+(?:bit|little|tad)|a\s+lot|much|way)\s+)?(?:louder|turn\s+(?:it|the\s+volume|the\s+sound)\s+up(?:\s+.*)?|"
        r"volume\s+up(?:\s+.*)?|turn\s+up\s+the\s+(?:volume|sound)|make\s+it\s+louder|too\s+quiet|"
        r"(?:a\s+(?:bit|little)\s+)?more\s+volume|i\s+can't\s+hear(?:\s+it)?)(?:\s+(?:a\s+(?:bit|little)|a\s+lot|please))?",
        s,
    )
    down = re.fullmatch(
        r"(?:(?:a\s+(?:bit|little|tad)|a\s+lot|much|way)\s+)?(?:quieter|softer|turn\s+(?:it|the\s+volume|the\s+sound)\s+down(?:\s+.*)?|"
        r"volume\s+down(?:\s+.*)?|turn\s+down\s+the\s+(?:volume|sound)|make\s+it\s+quieter|too\s+loud|"
        r"(?:a\s+(?:bit|little|lot)\s+)?less\s+(?:volume|loud))(?:\s+(?:a\s+(?:bit|little)|a\s+lot|please))?",
        s,
    )
    if up or down:
        step = 25 if _AMOUNT_RE.search(s) else 10
        return Action("volume_step", {"delta": step if up else -step})

    # --- capabilities and yes/no app questions: answered locally, never the web (v1.0.4 b, c)
    if re.fullmatch(r"(?:so\s+)?what\s+(?:else\s+)?(?:can|could)\s+you\s+(?:do|help\s+(?:me\s+)?with)(?:\s+for\s+me)?|"
                    r"what\s+are\s+you\s+able\s+to\s+do|what\s+do\s+you\s+do|what\s+can\s+i\s+(?:ask|say|tell)(?:\s+you)?", s):
        return Action("answer_capabilities")
    m = re.fullmatch(r"(?:can\s+you\s+|do\s+you\s+)?see\s+(?:that\s+|if\s+)?(?:the\s+|my\s+)?(.+?)(?:\s+app)?\s+(?:is\s+)?(?:open|opened|running|up)"
                     r"(?:\s+(?:now|right\s+now|already))?|is\s+(?:the\s+|my\s+)?(.+?)(?:\s+app)?\s+(?:open|opened|running|up)(?:\s+(?:now|already))?|"
                     r"do\s+i\s+have\s+(?:the\s+|my\s+)?(.+?)(?:\s+app)?\s+(?:open|opened|running)", s)
    if m:
        name = next(g for g in m.groups() if g)
        app = _resolve_app_name(name, ctx)
        if app:
            return Action("answer_app_open", {"app": app})
    m = re.fullmatch(r"(?:(?:can|do)\s+you\s+)?see\s+(?:the\s+|my\s+)?(.+?)(?:\s+app|\s+window)?(?:\s+(?:now|on\s+(?:the|my)\s+screen))?", s)
    if m and _resolve_app_name(m.group(1), ctx):
        return Action("answer_app_open", {"app": _resolve_app_name(m.group(1), ctx)})

    # --- send what is in the composer (any app; v1.0.4 a)
    if re.fullmatch(
        r"(?:(?:you|i)\s+)?(?:can|could|should|need\s+to|have\s+to|must|just|now|go\s+ahead\s+and)?\s*(?:you\s+)?(?:can\s+)?"
        r"(?:send|press\s+send|hit\s+send|press\s+(?:on\s+)?(?:the\s+)?(?:button\s+)?send(?:\s+button)?|"
        r"hit\s+(?:enter|return)|press\s+(?:enter|return))"
        r"(?:\s+(?:it|this|that|the|a|my|this\s+one))?(?:\s+(?:message|text|reply))?(?:\s+(?:now|please|already))*", s,
    ):
        return Action("send_composer")

    # --- chat channels / DMs through the app's quick switcher (Slack, Discord: cmd+k)
    m = re.fullmatch(r"(?:open|go\s+to|choose|select|switch\s+to|jump\s+to|show(?:\s+me)?)\s+(?:the\s+|that\s+|this\s+|my\s+|our\s+)?"
                     r"#?([a-z0-9][a-z0-9 _-]{0,30}?)\s+channel(?:\s+(?:in|on)\s+(slack|discord))?", s) or re.fullmatch(
        r"(?:open|go\s+to|switch\s+to|jump\s+to)\s+(?:the\s+)?#?([a-z0-9][a-z0-9 _-]{0,30}?)\s+(?:in|on)\s+(slack|discord)", s)
    if m:
        return Action("chat_switch", {"name": m.group(1).strip(), "app": (m.group(2) or "").title()})
    m = re.fullmatch(r"(?:message|dm|text|write\s+to)\s+([a-z0-9][a-z0-9 _-]{0,30}?)\s+(?:in|on)\s+(slack|discord)", s)
    if m:
        return Action("chat_switch", {"name": m.group(1).strip(), "app": m.group(2).title()})

    # --- typing: only the words after "type" / "write" (v1.0.4 M5)
    m = re.fullmatch(r"(?:type|write|enter)\s+(?!in\b|into\b|to\b|it\b|that\b)(.+)", s)
    if m:
        return Action("type_text", {"text": m.group(1)})

    # --- the Trash (C2) and recovering from it (M9)
    if re.fullmatch(r"(?:open|show(?:\s+me)?|go\s+to)\s+(?:the\s+|my\s+)?(?:trash\s+(?:bin|can)|recycle\s+bin|bin|garbage(?:\s+bin)?|rubbish\s+bin)", s):
        return Action("open_trash")
    if re.fullmatch(r"(?:recover|restore|put\s+back|bring\s+back|undelete|get\s+back)\s+(?:the\s+)?(?:it|that|this|(?:first|last|latest|deleted)\s+(?:file|one|item)|file)"
                    r"(?:\s+(?:from|in)\s+the\s+(?:trash|bin))?|put\s+(?:it|that|the\s+(?:first\s+)?file)\s+back\s+from\s+the\s+(?:trash|bin)", s):
        return Action("trash_restore")

    # --- inverses: wallpaper back (every phrasing), put it back, undo that
    if re.search(r"\b(?:wall\s*pap+ers?|walpapers?|wallpappers?|background|desktop\s+(?:picture|background))\b", s) and re.search(
        r"\b(?:back|previous|old|original|before|restore|reset|undo|revert)\b", s
    ) and not re.search(r"\b(?:screenshot|photo|picture\s+of|image)\b", s):
        return Action("wallpaper_restore")
    if re.fullmatch(r"(?:put|set|change|turn|switch)\s+(?:it|that|this)\s+back(?:\s+(?:please|now))?|undo(?:\s+(?:that|it|this))?|"
                    r"revert(?:\s+(?:that|it|this))?|go\s+back\s+to\s+how\s+it\s+was|restore\s+(?:it|that)|put\s+back\s+(?:it|that)", s):
        kind = mem.last_reversible
        if kind == "wallpaper":
            return Action("wallpaper_restore")
        if kind == "volume":
            return Action("volume_restore")
        if kind == "frame":
            return Action("frame_restore")
        if kind == "close":
            return Action("reopen_group" if len(mem.closed_group) > 1 else "reopen_closed", {"count": max(1, len(mem.closed_group))})
        return Action("undo_unknown")  # resolved at run time (a wallpaper backup from before a restart), never the model

    # --- wallpaper set: "put it as wallpaper", "set it as my background", "make it the wallpaper"
    m = re.fullmatch(
        r"(?:put|set|make|use)\s+(it|that|this|the\s+screenshot|this\s+screenshot|the\s+photo|the\s+picture|the\s+image)\s+"
        r"(?:as\s+|to\s+|for\s+)?(?:the\s+|my\s+|a\s+)?(?:wallpaper|background|desktop(?:\s+picture|\s+background)?)",
        s,
    ) or re.fullmatch(r"(?:set|make)\s+(?:the\s+|my\s+)?(?:wallpaper|background)\s+(?:to\s+)?(it|that|this|the\s+screenshot)", s)
    if m:
        return Action("wallpaper_set", {"source": "screenshot"} if "screenshot" in m.group(1) else {})
    m = re.fullmatch(r"(?:put|set|make|use)\s+(?:the\s+|my\s+|this\s+|that\s+)?(?:last\s+|latest\s+|new\s+)?screen\s*shot\s+"
                     r"(?:as\s+|to\s+|for\s+|into\s+)?(?:the\s+|my\s+|a\s+)?(?:wallpaper|background|desktop(?:\s+picture)?)", s)
    if m:
        return Action("wallpaper_set", {"source": "screenshot"})

    # --- screenshot
    if re.fullmatch(
        r"(?:make|take|grab|do|capture|snap)\s+(?:a\s+|another\s+|the\s+)?(?:screenshot|screen\s*shot|screen\s+capture|capture\s+of\s+(?:the\s+)?screen)|"
        r"screenshot(?:\s+(?:it|this|that|the\s+screen))?|capture\s+(?:the\s+|my\s+)?screen",
        s,
    ):
        return Action("screenshot")

    # --- tabs
    if re.fullmatch(rf"(?:open|make|add|create)\s+(?:{_DET}\s+)?(?:new\s+)?tab|new\s+tab|(?:open\s+)?another\s+tab", s):
        return Action("tab_new")
    if re.fullmatch(rf"close\s+(?:the\s+|this\s+|that\s+|my\s+)?(?:(?:last|current|new)\s+)?tab|close\s+{_PRON}\s+tab", s):
        return Action("tab_close")
    if re.fullmatch(r"(?:reopen|bring\s+back|restore)\s+(?:the\s+)?(?:last\s+)?(?:closed\s+)?tab|(?:open|bring)\s+(?:the|that)\s+tab\s+(?:again|back)", s):
        return Action("reopen_closed", {"count": 1})

    # --- windows
    if re.fullmatch(rf"(?:open|make|create)\s+(?:{_DET}\s+)?(?:new\s+)?window|new\s+window|(?:open\s+)?another\s+window", s):
        return Action("window_new")
    # "open a new one" / "open another" / "new one": the kind of the last created entity.
    if re.fullmatch(r"(?:open|make|create|add)\s+(?:a\s+new\s+one|another\s+one|another|a\s+new|one\s+more|new\s+one)|new\s+one|another\s+new\s+one", s):
        last = mem.last_action
        if last is not None and last.kind in {"tab_new", "window_new"}:
            return Action(last.kind)
        if mem.burst_kind in {"tab", "window"}:
            return Action(f"{mem.burst_kind}_new")
        return Action("window_new")
    if re.fullmatch(rf"close\s+(?:the\s+|this\s+|that\s+)?(?:(?:last|current|new)\s+)?window|close\s+{_PRON}\s+window", s):
        return Action("window_close", {"count": 1})

    # --- groups: "close all of them", "close both", "close the last two"
    m = re.fullmatch(r"(?:close|shut)\s+all\s+(?:of\s+)?(?:the\s+|my\s+)?windows(?:\s+(?:in|of|for|from)\s+(?:the\s+)?(.+?))?(?:\s+app)?", s) or \
        re.fullmatch(r"(?:close|shut)\s+(?:all\s+(?:of\s+)?|every\s+)(?:the\s+|my\s+)?(.+?)\s+windows?", s)
    if m:
        app = _resolve_app_name(m.group(1), ctx) if m.group(1) else ""
        if m.group(1) and (not app or app not in _BROWSERS):
            return None  # "close all finder windows": the existing route (N32)
        return Action("close_app_windows", {"app": app or ""})
    m = re.fullmatch(rf"(?:close|shut)\s+({_GROUP})(?:\s+(?:windows|tabs|apps|ones))?", s)
    if m:
        size = _group_size(m.group(1))
        group = mem.open_group()
        window_group = bool(group) and mem.burst_kind in {"window", "tab"}
        if window_group:
            return Action("close_group", {"size": size})
        # G50: quitting by pronoun only for apps Bip itself opened as a pair or an app burst, never a browser.
        apps = list(mem.pair) if mem.pair else ([e.app for e in group] if mem.burst_kind == "app" else [])
        apps = [x for x in apps if x and x not in _BROWSERS]
        if len(apps) >= 2 or (apps and size in {None, 1}):
            return Action("quit_apps", {"apps": apps[-size:] if size else apps})
        return Action("close_group", {"size": size})
    m = re.fullmatch(
        rf"(?:open|bring)\s+({_GROUP})\s+(?:again|back)|reopen\s+({_GROUP})|(?:bring|get)\s+({_GROUP})\s+back|(?:open|reopen)\s+(?:all\s+)?(?:the\s+)?closed\s+(?:windows|tabs|ones)",
        s,
    )
    if m:
        return Action("reopen_group", {"count": max(1, len(mem.closed_group))})

    # --- "open it" / "show it": the newest file-like entity (screenshot first)
    if re.fullmatch(rf"(?:open|show|view|preview)\s+(?:{_PRON}|the\s+screenshot|my\s+screenshot|the\s+last\s+screenshot|the\s+file)(?:\s+(?:again|up))?", s):
        ent = mem.latest(("screenshot", "file"))
        if ent is not None:
            return Action("open_file", {"path": ent.ref})
        closed = mem.latest(("tab", "window"), include_closed=True)
        if closed is not None and closed.closed:
            return Action("reopen_closed", {"count": 1})
        return None

    # --- bigger / smaller
    if re.fullmatch(
        rf"(?:make|get)\s+(?:{_PRON}|the\s+window|this\s+window|the\s+preview|preview)\s+(?:bigger|larger|huge|full\s+size|fill\s+the\s+screen|as\s+big\s+as\s+possible)|"
        rf"(?:maximi[sz]e|enlarge|expand|blow\s+up)(?:\s+(?:{_PRON}|the\s+window|this\s+window))?|zoom\s+(?:the|this)\s+window|bigger|fill\s+the\s+screen",
        s,
    ):
        return Action("window_bigger")
    if re.fullmatch(rf"(?:make|get)\s+(?:{_PRON}|the\s+window|this\s+window)\s+(?:smaller|small|normal\s+size)|smaller|shrink(?:\s+{_PRON})?", s):
        return Action("window_smaller")

    # --- side by side / swap
    if re.fullmatch(r"(?:put|place|arrange|show|tile)\s+(?:them|those|both|these|the\s+two)(?:\s+(?:apps|windows))?\s+side\s+by\s+side|side\s+by\s+side|split\s+(?:the\s+)?screen", s):
        return Action("side_by_side")
    m = re.fullmatch(r"(?:make|get)\s+the\s+(left|right)(?:\s+one|\s+window|\s+side)?\s+(bigger|wider|larger|smaller|narrower)", s)
    if m:
        grow = m.group(2) in {"bigger", "wider", "larger"}
        return Action("resize_side", {"side": m.group(1), "grow": grow})
    if re.fullmatch(r"swap\s+(?:them|those|the\s+two|sides|the\s+sides|places)|switch\s+sides|flip\s+them", s):
        return Action("swap_sides")

    # --- scroll
    m = re.fullmatch(r"(?:(?:a\s+(?:bit|little)|a\s+lot)\s+)?scroll\s+(up|down|left|right)(?:\s+(.*))?|(?:go\s+)?(?:page\s+)?(up|down)\s+a\s+(?:bit|lot)", s)
    if m:
        direction = m.group(1) or m.group(3)
        tail = s
        amt = 5 if _AMOUNT_RE.search(tail) else (1 if _SMALL_RE.search(tail) else 3)
        return Action("scroll", {"direction": direction, "amount": amt})

    if re.fullmatch(rf"minimi[sz]e(?:\s+(?:{_PRON}|the\s+window|this\s+window|that\s+window|the\s+app))?|(?:put|send)\s+(?:it|this|that)\s+(?:in|to)\s+the\s+dock", s):
        return Action("minimize")

    # --- plain chords: browser tab/history navigation, window minimize/hide, page zoom
    for pattern, keys, scope in _KEY_GRAMMAR:
        if re.fullmatch(pattern, s):
            return Action("keys", {"keys": keys, "scope": scope})

    # --- "close it": newest closable entity
    if re.fullmatch(rf"(?:close|quit|kill|exit|shut)\s+{_PRON}(?:\s+(?:down|now))?", s):
        ent = mem.latest(("window", "tab", "app"))
        if ent is None:
            return None
        if ent.kind == "window" and ent.app and ent.ref:
            return Action("close_entity_window", {"app": ent.app, "id": ent.ref})
        if ent.kind == "window" and ent.app:
            return Action("close_front_window", {"app": ent.app})
        if ent.kind == "tab":
            return Action("tab_close")
        return Action("quit_apps", {"apps": [ent.app]})

    # --- System Settings panes belong to the settings route (Worker B): never claimed here
    if re.search(r"\b(?:settings|preferences)\b", s) or re.fullmatch(
        rf"(?:open|go\s+to|show(?:\s+me)?|switch\s+to)\s+(?:the\s+|my\s+)?(?:{_PANE_WORDS})(?:\s+(?:pane|page|section))?", s
    ):
        return None

    # --- apps: open / switch / go back to / quit
    m = re.fullmatch(
        r"(?:(?:switch|go|jump|flip|change|get|come|head)\s+(?:back\s+)?(?:over\s+)?to|back\s+to|bring\s+up|focus(?:\s+on)?)"
        r"\s+(?:the\s+)?(.+?)(?:\s+(?:app|window|again|please|now))*",
        s,
    )
    if m and not re.match(r"(?:the\s+)?(?:top|bottom|next|previous|last|first)\b", m.group(1)):
        # G59: a known app switch never reaches the model. v1.0.1: a target that is not an app (a folder such as
        # "downloads" / "my home folder", or an unknown name) is never failed here; it goes to the legacy path,
        # where desktop_control's open_folder route owns Finder navigation (G4/G5/G20).
        if _is_folder_target(m.group(1)):
            return None
        app = _resolve_app_name(m.group(1), ctx) or ctx.fuzzy_app(m.group(1))
        return Action("open_app", {"app": app}) if app else None
    m = re.fullmatch(r"(?:open|launch|start|show)\s+(.+)", s)
    if m:
        if _is_folder_target(m.group(1)):
            return None
        app = _resolve_app_name(m.group(1), ctx)
        if app:
            return Action("open_app", {"app": app})
        # "open my report" / "open the invoice pdf": a file by name (Spotlight), never a folder or a web service.
        f = re.fullmatch(
            r"(?:open|show)\s+(?:(my)|the)\s+(?:last\s+|latest\s+)?([a-z0-9][a-z0-9 _.-]{1,40}?)(\s+(?:file|document|doc|pdf)|\.[a-z0-9]{2,4})?", s
        )
        if (
            f
            and (f.group(1) or f.group(3))  # "my X" or "the X file/pdf/.ext"; a bare "the X" stays legacy (typo recovery)
            and f.group(2).split()[0] not in _NOT_FILE_WORDS
            and not ctx.looks_like_app(f.group(2))
        ):
            return Action("open_named_file", {"name": f.group(2).strip()})
        return None
    m = re.fullmatch(r"(?:quit|close|kill|exit)\s+(.+)", s)
    if m:
        target = m.group(1)
        parts = [p for p in re.split(r"\s+and\s+", target) if p]
        apps = [a for a in (_resolve_app_name(p, ctx) for p in parts) if a]
        if apps and len(apps) == len(parts):
            return Action("quit_apps", {"apps": apps})
        return None
    return None


# --------------------------------------------------------------------------------------------------------------
# Effects: what the executor needs from the native layer (the daemon adapter, or a recording fake in tests)
# --------------------------------------------------------------------------------------------------------------


@dataclass(slots=True)
class BrowserState:
    windows: int
    tabs: int  # tabs of the front window
    front_id: str = ""
    ids: tuple[str, ...] = ()
    fullscreen: tuple[str, ...] = ()  # ids in native full screen (own Space)


class Effects(Protocol):
    async def front_app(self) -> str: ...
    async def tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]: ...
    async def browser_state(self, app: str) -> BrowserState | None: ...
    async def raise_window(self, app: str, window_id: str) -> bool: ...
    async def running_apps(self) -> list[str]: ...
    async def take_screenshot(self) -> str: ...
    async def file_exists(self, path: str) -> bool: ...
    async def set_wallpaper(self, path: str) -> dict[str, Any]: ...
    async def restore_wallpaper(self) -> dict[str, Any]: ...
    async def volume(self) -> tuple[int, bool] | None: ...
    async def window_frame(self, app: str) -> dict[str, Any] | None: ...
    async def desktop(self, phrase: str) -> dict[str, Any] | None: ...


POLL_SEC = 0.02
CAP_KEYS = 0.6  # browser tab/window counts after a chord
CAP_WINDOW = 1.5
CAP_APP = 1.5
CAP_FRAME = 0.6


async def wait_for(check: Callable[[], Awaitable[bool]], cap: float, *, poll: float = POLL_SEC) -> bool:
    """Poll `check` every `poll` s until it holds or `cap` s pass (effect-driven, never a fixed sleep)."""
    deadline = time.perf_counter() + cap
    while True:
        try:
            if await check():
                return True
        except Exception:
            pass
        if time.perf_counter() >= deadline:
            return False
        await asyncio.sleep(poll)


class ChainAborted(Exception):
    pass


class ActionFailed(Exception):
    def __init__(self, line: str, *, reason: str = "failure") -> None:
        super().__init__(line)
        self.line = line
        self.reason = reason


class NeedsModel(Exception):
    """The grammar parsed the segment but the action must go through the full turn path (confirmations)."""

    def __init__(self, text: str) -> None:
        super().__init__(text)
        self.text = text


@dataclass(slots=True)
class SegmentResult:
    text: str
    kind: str
    args: dict[str, Any]
    route: str  # grammar | model | control
    ok: bool = True
    tools: list[dict[str, Any]] = field(default_factory=list)
    ms: float = 0.0
    line: str = ""
    speech_reason: str = "none"
    verified: bool | None = None
    resolved_text: str = ""
    context: dict[str, Any] = field(default_factory=dict)

    def to_trace(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "kind": self.kind,
            "args": {k: v for k, v in self.args.items() if k != "repeat"},
            "route": self.route,
            "ok": self.ok,
            "verified": self.verified,
            "tools": self.tools,
            "ms": round(self.ms, 1),
            "line": self.line,
            "speech_reason": self.speech_reason,
            **({"resolved_text": self.resolved_text} if self.resolved_text else {}),
            **({"context": self.context} if self.context else {}),
        }


class ChainExecutor:
    """Runs Actions against Effects and keeps WorkingMemory current."""

    def __init__(self, effects: Effects, mem: WorkingMemory, *, default_browser: str = "Google Chrome") -> None:
        self.fx = effects
        self.mem = mem
        self.default_browser = default_browser
        self.abort = asyncio.Event()
        self._tools: list[dict[str, Any]] = []
        self.new_ids: list[str] = []
        self.norm_index = 0
        self.seg_ctx: dict[str, Any] = {}  # per-segment ground truth for the trace (front app, window ids, mute)
        self.segment_text = ""
        self.typed_in_turn = False  # Bip typed text in this utterance (a people app then confirms before sending)
        self.pending_send = False

    # ---- helpers
    def _check_abort(self) -> None:
        if self.abort.is_set():
            raise ChainAborted()

    async def _tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        self._check_abort()
        t0 = time.perf_counter()
        res = await self.fx.tool(name, dict(args))
        rec = {"tool": name, "args": dict(args), "ok": bool(res.get("ok", True)), "ms": round((time.perf_counter() - t0) * 1000.0, 1)}
        self._tools.append(rec)
        if str(res.get("status", "")) == "needs_confirm":
            raise NeedsModel(f"{name}")
        return res

    async def _browser_target(self, *, must_exist: bool, what: str) -> str:
        """The app a tab/window verb applies to: the entity's app, the real front app, or the running browser."""
        ent = self.mem.latest(("window", "tab"), include_closed=True)
        front = (await self.fx.front_app()).strip()
        running: list[str] | None = None
        if front in _BROWSERS:
            target = front
        elif ent is not None and ent.app in _BROWSERS and ent.app in (running := await self.fx.running_apps()):
            target = ent.app
        else:
            running = running if running is not None else await self.fx.running_apps()
            target = next((b for b in _BROWSERS if b in running), "")
            if not target:
                if must_exist:
                    raise ActionFailed(f"No browser {what} open.")
                target = self.default_browser
        if front != target:
            await self._activate(target)
        return target

    async def _activate(self, app: str) -> None:
        res = await self._tool("open_app", {"app": app})
        if not res.get("ok", True):
            raise ActionFailed(f"Couldn't open {app}.")

        async def _front_is() -> bool:
            return (await self.fx.front_app()).lower() == app.lower()

        await wait_for(_front_is, CAP_APP)
        self.mem.note_app(app)

    async def _chord_with_count_effect(
        self, app: str, keys: str, *, field_name: str, delta: int, cap: float, fail_line: str = "That didn't work."
    ) -> BrowserState | None:
        before = await self.fx.browser_state(app)
        active = getattr(self.fx, "active_app", None)
        if active is not None:
            self.seg_ctx["active_app_before"] = await active()  # the app that really gets the keys (Bip panels too)
        await self._tool("press_keys", {"keys": keys})
        if before is not None:
            self.seg_ctx.update({"app": app, "windows_before": before.windows, "front_window_before": before.front_id})
        if before is None or getattr(before, field_name) < 0:
            return None  # no ground truth for this field (tabs via CGWindowList): unverified, silent, go on
        target = getattr(before, field_name) + delta

        async def _done() -> bool:
            st = await self.fx.browser_state(app)
            return st is not None and getattr(st, field_name) == target

        ok = await wait_for(_done, cap)
        if not ok and delta > 0:
            # A creation chord that landed on nothing (17176: a 2nd cmd+n ~100 ms later added no window): check once
            # more that nothing appeared, then press once again and wait for the effect.
            mid = await self.fx.browser_state(app)
            if mid is not None and getattr(mid, field_name) == getattr(before, field_name):
                self.seg_ctx["retried"] = True
                if active is not None:
                    self.seg_ctx["active_app_retry"] = await active()
                await self._tool("press_keys", {"keys": keys})

                async def _grew() -> bool:
                    st = await self.fx.browser_state(app)
                    return st is not None and getattr(st, field_name) >= target

                ok = await wait_for(_grew, cap)
        after = await self.fx.browser_state(app)
        self.new_ids = [i for i in (after.ids if after is not None else ()) if i not in set(before.ids)]
        if after is not None:
            self.seg_ctx.update({"app": app, "windows_before": before.windows, "windows_after": after.windows,
                                 "front_window_before": before.front_id, "front_window_after": after.front_id,
                                 "new_window_ids": list(self.new_ids)})
        if not ok:
            raise ActionFailed(fail_line)
        return after

    # ---- actions
    async def run(self, act: Action) -> bool | None:
        """Execute one Action `act.count` times. Returns verified (True/False) or None when unverifiable."""
        verified: bool | None = None
        target = str(act.args.get("target_app") or "")
        if target and act.kind not in {"open_app", "quit_apps"}:
            if (await self.fx.front_app()).lower() != target.lower():
                await self._activate(target)
        try:
            for _ in range(max(1, int(act.count))):
                self._check_abort()
                verified = await self._run_once(act)
        finally:
            self._remember(act)  # a failed "open a window" still makes "one more" mean a window (G40)
        return verified

    def _remember(self, act: Action) -> None:
        if act.kind in {"stop", "forget"}:
            return
        base = act.copy(count=1)
        base.args.pop("repeat", None)
        base.args.pop("correction", None)
        self.mem.last_action = base
        if base.kind not in {"open_app", "quit_apps"}:
            self.mem.last_work_action = base
        self.mem.touch()

    async def _run_once(self, act: Action) -> bool | None:
        k = act.kind
        a = act.args
        mem = self.mem
        if k == "tab_new":
            app = await self._browser_target(must_exist=False, what="tab")
            st = await self._chord_with_count_effect(app, "cmd+t", field_name="tabs", delta=1, cap=CAP_KEYS, fail_line="Couldn't open a new tab.")
            self._burst_add(Entity(kind="tab", app=app, ref=""))
            return True if st is not None else None
        if k == "tab_close":
            app = await self._browser_target(must_exist=True, what="tab")
            before = await self.fx.browser_state(app)
            if before is not None and before.windows == 0:
                raise ActionFailed("No browser tab open.")
            if before is not None and 0 <= before.tabs <= 1:
                # Closing the last tab closes its window: count windows instead.
                st = await self._chord_with_count_effect(app, "cmd+w", field_name="windows", delta=-1, cap=CAP_WINDOW, fail_line="Couldn't close the tab.")
            else:
                st = await self._chord_with_count_effect(app, "cmd+w", field_name="tabs", delta=-1, cap=CAP_KEYS, fail_line="Couldn't close the tab.")
            ent = mem.latest(("tab",))
            if ent is not None:
                ent.closed = True
            mem.closed_group = [ent] if ent is not None else [Entity(kind="tab", app=app, closed=True)]
            mem.last_reversible = "close"
            return True if st is not None else None
        if k == "window_new":
            app = await self._browser_target(must_exist=False, what="window")
            more = any(e.kind == "window" and not e.closed for e in mem.burst)
            st = await self._chord_with_count_effect(
                app, "cmd+n", field_name="windows", delta=1, cap=CAP_WINDOW,
                fail_line="Couldn't open another window." if more else "Couldn't open a new window.",
            )
            if st is not None:
                await self._normalize_new(app, st, self.new_ids)
            ref = self.new_ids[-1] if (st is not None and self.new_ids) else (st.front_id if st else "")
            self._burst_add(Entity(kind="window", app=app, ref=ref))
            return True if st is not None else None
        if k == "window_close":
            app = await self._browser_target(must_exist=True, what="window")
            st = await self._close_front_window(app)
            ent = mem.latest(("window",))
            if ent is not None and ent.app == app:
                ent.closed = True
                mem.closed_group = [ent]
            mem.last_reversible = "close"
            return st
        if k == "close_group":
            # Only windows/tabs Bip created; an app entity is never closed by a chord (G50: it sent cmd+w to Chrome).
            group = [e for e in mem.open_group() if e.kind in {"window", "tab"}]
            size = a.get("size")
            if size:
                group = group[-int(size) :]
            if not group:
                raise ActionFailed("Nothing to close.")
            # G50: a group closes ONLY its own windows/tabs with chords; never quit_app, never a window outside it.
            verified_all: bool | None = True
            for ent in reversed(group):
                self._check_abort()
                if ent.kind == "window":
                    closer = getattr(self.fx, "close_window", None)
                    if ent.ref and closer is not None:
                        st = await self.fx.browser_state(ent.app)
                        if st is not None and ent.ref not in st.ids:
                            ent.closed = True
                            continue
                        # v1.0.3: close THIS window by id, in whatever Space it is (no raise, no chord).
                        if await closer(ent.app, ent.ref):

                            async def _gone(e: Entity = ent) -> bool:
                                s2 = await self.fx.browser_state(e.app)
                                return s2 is not None and e.ref not in s2.ids

                            if await wait_for(_gone, CAP_WINDOW):
                                self._tools.append({"tool": "close_window", "args": {"id": ent.ref}, "ok": True, "ms": 0.0})
                                ent.closed = True
                                continue
                    if ent.ref:
                        st = await self.fx.browser_state(ent.app)
                        if st is not None and ent.ref not in st.ids:
                            ent.closed = True
                            continue
                        if st is not None and st.front_id != ent.ref:
                            await self.fx.raise_window(ent.app, ent.ref)
                            st = await self.fx.browser_state(ent.app)
                            if st is not None and st.front_id != ent.ref:
                                raise ActionFailed("Couldn't reach those windows.")
                    elif (await self.fx.front_app()).lower() != ent.app.lower():
                        await self._activate(ent.app)
                    ok = await self._close_front_window(ent.app)
                else:
                    ok = await self._close_tab_in(ent.app)
                verified_all = None if ok is None or verified_all is None else (verified_all and bool(ok))
                ent.closed = True
            mem.closed_group = list(group)
            mem.last_reversible = "close"
            return verified_all
        if k in {"reopen_group", "reopen_closed"}:
            group = list(mem.closed_group)
            count = len(group) if (k == "reopen_group" and group) else int(a.get("count", 1) or 1)
            app = group[0].app if group and group[0].app else await self._browser_target(must_exist=True, what="window")
            front = await self.fx.front_app()
            if front.lower() != app.lower():
                await self._activate(app)
            if not group:
                raise ActionFailed("Nothing to reopen.")
            new_burst: list[Entity] = []
            for ent in group[:count]:
                self._check_abort()
                before = await self.fx.browser_state(app)
                await self._tool("press_keys", {"keys": "cmd+shift+t"})
                observable = before is not None and (ent.kind == "window" or before.tabs >= 0)
                if observable and before is not None:

                    async def _changed(b: BrowserState = before) -> bool:
                        st = await self.fx.browser_state(app)
                        return st is not None and (st.windows, st.tabs) != (b.windows, b.tabs)

                    if not await wait_for(_changed, CAP_WINDOW):
                        raise ActionFailed("Couldn't reopen them.")
                st = await self.fx.browser_state(app)
                fresh = [i for i in (st.ids if st is not None else ()) if before is None or i not in set(before.ids)]
                await self._normalize_new(app, st, fresh)
                new_burst.append(Entity(kind=ent.kind, app=app, ref=fresh[-1] if fresh else (st.front_id if st else "")))
            for ent in new_burst:
                mem.push(ent)
            mem.burst = new_burst
            mem.burst_kind = new_burst[0].kind if new_burst else ""
            mem.closed_group = []
            mem.last_reversible = ""
            return True
        if k == "screenshot":
            path = await self.fx.take_screenshot()
            if not path:
                raise ActionFailed("Couldn't take the screenshot.")

            async def _exists() -> bool:
                return await self.fx.file_exists(path)

            ok = await wait_for(_exists, CAP_APP)
            mem.push(Entity(kind="screenshot", ref=path))
            _remember_image(self.fx, path)  # CHAIN-P: one current image for every route
            self._tools.append({"tool": "take_screenshot", "args": {"path": path}, "ok": ok, "ms": 0.0})
            return ok
        if k == "open_file":
            return await self._open_path(str(a.get("path", "")))
        return await self._run_once_rest(act)

    async def _open_path(self, path: str) -> bool | None:
        mem = self.mem
        if not path:
            raise ActionFailed("Nothing to open.")
        res = await self._tool("open_file", {"path": path})
        if not res.get("ok", True):
            raise ActionFailed("Couldn't open it.")
        app = "Preview" if path.lower().endswith((".png", ".jpg", ".jpeg", ".heic", ".pdf", ".gif", ".tiff")) else ""

        async def _front_shows() -> bool:
            return not app or (await self.fx.front_app()) == app

        ok = await wait_for(_front_shows, CAP_APP)
        front = app or await self.fx.front_app()
        mem.push(Entity(kind="file", ref=path))
        mem.push(Entity(kind="window", app=front, ref=""))
        if front:
            mem.apps = [front] + [x for x in mem.apps if x != front]
        return ok

    async def _run_once_rest(self, act: Action) -> bool | None:  # noqa: C901
        k = act.kind
        a = act.args
        mem = self.mem
        if k in {"window_bigger", "window_smaller"}:
            ent = mem.latest(("window", "app"))
            app = ent.app if ent is not None and ent.app else await self.fx.front_app()
            if not app or app.lower() in _NON_TARGET_FRONT:
                raise ActionFailed("No window to resize.")
            layout = "maximize" if k == "window_bigger" else "smaller"
            if k == "window_smaller" and mem.frame_prev is not None and mem.frame_app == app:
                layout = "center"  # back from maximized to a normal centered window
            before = await self.fx.window_frame(app)
            res = await self._tool("arrange_window", {"app": app, "layout": layout})
            if not res.get("ok", True):
                raise ActionFailed("Couldn't resize it.")

            async def _frame_changed() -> bool:
                return before is None or (await self.fx.window_frame(app)) != before

            ok = await wait_for(_frame_changed, CAP_FRAME)
            mem.frame_prev = before if k == "window_bigger" else None
            mem.frame_app = app
            mem.last_reversible = "frame" if k == "window_bigger" else ""
            return ok if before is not None else None
        if k == "frame_restore":
            if mem.frame_prev is None:
                raise ActionFailed("Nothing to put back.")
            res = await self._tool("arrange_window", {"app": mem.frame_app, "layout": "center"})
            mem.frame_prev = None
            if not res.get("ok", True):
                raise ActionFailed("Couldn't resize it.")
            return None
        if k == "wallpaper_set":
            ent = mem.latest(("screenshot",) if a.get("source") == "screenshot" else ("screenshot", "file"))
            last = _last_image(self.fx) if a.get("source") != "screenshot" else None
            if last is not None and (ent is None or (last[0] != ent.ref and last[1] > ent.wall + 0.2)):
                ent = Entity(kind="file", ref=last[0])  # a newer photo or crop (CHAIN-P) is the picture "it" means
            if (ent is None or not ent.ref) and a.get("source") == "screenshot":
                latest = getattr(self.fx, "latest_screenshot", None)
                path = await latest() if latest is not None else ""
                ent = Entity(kind="screenshot", ref=path) if path else None
            if ent is None or not ent.ref:
                raise ActionFailed("No picture to use.")
            res = await self.fx.set_wallpaper(ent.ref)
            self._tools.append({"tool": "set_wallpaper", "args": {"path": ent.ref}, "ok": bool(res.get("ok")), "ms": 0.0})
            if not res.get("ok"):
                raise ActionFailed("Couldn't set the wallpaper.")
            mem.wallpaper_changed = True
            mem.last_reversible = "wallpaper"
            mem.push(Entity(kind="wallpaper", ref=ent.ref))
            return True
        if k == "wallpaper_restore":
            res = await self.fx.restore_wallpaper()
            self._tools.append({"tool": "restore_wallpaper", "args": {}, "ok": bool(res.get("ok")), "ms": 0.0})
            if not res.get("ok"):
                raise ActionFailed("I don't remember your old wallpaper, sorry!")
            mem.wallpaper_changed = False
            if mem.last_reversible == "wallpaper":
                mem.last_reversible = ""
            return True
        if k == "volume_set":
            cur = await self.fx.volume()
            level = int(a["level"])
            mem.volume_before_set = cur[0] if cur is not None else mem.volume_level
            await self._set_volume(level, cur)
            mem.volume_anchor = level
            return True
        if k == "volume_step":
            cur = await self.fx.volume()
            base = cur[0] if cur is not None else (mem.volume_level if mem.volume_level is not None else 50)
            # G54 (Andrii's rule): a level step NEVER unmutes; only the words "unmute" / "sound on" do.
            level = max(0, min(100, int(round((base + int(a.get("delta", 10))) / 5.0) * 5)))
            if mem.volume_anchor is None:
                mem.volume_anchor = base
            await self._set_volume(level, cur)
            return True
        if k == "volume_restore":
            target = mem.volume_anchor if mem.volume_anchor is not None else mem.volume_prev
            if target is not None and target == mem.volume_level:
                target = mem.volume_before_set if mem.volume_before_set is not None else mem.volume_prev
            if target is None:
                raise ActionFailed("Nothing to put back.")
            await self._set_volume(int(target), await self.fx.volume())
            return True
        if k == "volume_mute":
            await self._tool("set_volume", {"muted": bool(a.get("muted"))})

            async def _muted_ok() -> bool:
                v = await self.fx.volume()
                return v is None or v[1] == bool(a.get("muted"))

            return await wait_for(_muted_ok, CAP_FRAME)
        if k == "scroll":
            direction = str(a.get("direction", "down"))
            amount = int(a.get("amount", 3))
            phrase = f"scroll {direction}" + (" a lot" if amount >= 5 else (" a bit" if amount <= 1 else ""))
            res = await self.fx.desktop(phrase)
            if res is None:
                await self._tool("scroll", {"direction": direction, "amount": amount})
                return None
            self._tools.append({"tool": "smart_scroll", "args": {"direction": direction, "amount": amount}, "ok": bool(res.get("ok", True)), "ms": 0.0})
            if not res.get("ok", True):
                raise ActionFailed("Couldn't scroll there.")
            return None
        if k == "open_app":
            app = str(a.get("app", ""))
            await self._activate(app)
            mem.burst = [e for e in mem.burst if e.kind == "app"] if mem.burst_kind == "app" else []
            self._burst_add(Entity(kind="app", app=app), push=False)
            return (await self.fx.front_app()).lower() == app.lower()
        if k == "quit_apps":
            apps = [x for x in a.get("apps", []) if x]
            if not apps:
                raise ActionFailed("Nothing to close.")
            for app in apps:
                res = await self._tool("quit_app", {"app": app})
                if not res.get("ok", True):
                    raise ActionFailed(f"Couldn't close {app}.")
            running_after: list[str] = []

            async def _gone() -> bool:
                nonlocal running_after
                running_after = await self.fx.running_apps()
                return not any(x in running_after for x in apps)

            ok = await wait_for(_gone, CAP_APP)
            mem.apps = [x for x in mem.apps if x not in apps]
            mem.pair = [x for x in mem.pair if x not in apps]
            for ent in mem.entities:
                if ent.app in apps:
                    ent.closed = True
            return ok
        if k == "close_entity_window" or k == "close_front_window":
            app = str(a.get("app", ""))
            front = await self.fx.front_app()
            if front.lower() != app.lower():
                await self._activate(app)
            ok = await self._close_front_window(app, keys="cmd+w")
            ent = mem.latest(("window",))
            if ent is not None:
                ent.closed = True
            return ok
        if k == "side_by_side":
            apps = self._two_apps()
            if len(apps) < 2:
                raise ActionFailed("I need two apps for that.")
            left, right = apps[1], apps[0]  # older app left, newer app right
            await self._place(left, "left_half")
            await self._place(right, "right_half")
            mem.pair = [left, right]
            return True
        if k == "swap_sides":
            if len(mem.pair) != 2:
                apps = self._two_apps()
                if len(apps) < 2:
                    raise ActionFailed("Nothing to swap.")
                mem.pair = [apps[1], apps[0]]
            left, right = mem.pair[1], mem.pair[0]
            await self._place(left, "left_half")
            await self._place(right, "right_half")
            mem.pair = [left, right]
            return True
        if k == "close_app_windows":
            return await self._close_app_windows(str(a.get("app", "")))
        if k == "answer_capabilities":
            raise ActionFailed("I open apps, click, type, search, juggle windows, screenshots, wallpaper and volume. Try me!",
                               reason="answer")
        if k == "answer_app_open":
            app = str(a.get("app", ""))
            running = await self.fx.running_apps()
            front = await self.fx.front_app()
            short = _short_app(app)
            if app == front:
                raise ActionFailed(f"Yep, {short} is right in front.", reason="answer")
            if any(x.lower() == app.lower() for x in running):
                raise ActionFailed(f"Yep, {short} is open.", reason="answer")
            raise ActionFailed(f"Nope, {short} isn't open.", reason="answer")
        if k == "type_text":
            text = str(a.get("text", ""))
            res = await self._tool("type_raw", {"text": text, "submit": False})
            if not res.get("ok", True):
                raise ActionFailed("Couldn't type that.")
            self.typed_in_turn = True
            mem.push(Entity(kind="text", ref=text))
            return None
        if k == "send_composer":
            return await self._send_composer(confirmed=bool(a.get("confirmed")))
        if k == "chat_switch":
            app = str(a.get("app") or "")
            front = await self.fx.front_app()
            if not app:
                app = front if front in {"Slack", "Discord"} else "Slack"
            if front != app:
                await self._activate(app)
            await self._tool("press_keys", {"keys": "cmd+k"})
            res = await self._tool("type_raw", {"text": str(a.get("name", "")), "submit": False})
            if not res.get("ok", True):
                raise ActionFailed(f"Couldn't find {a.get('name', 'that')}.")
            await self._tool("press_keys", {"keys": "return"})
            return None
        if k in {"open_trash", "trash_restore"}:
            phrase = "open the trash" if k == "open_trash" else (
                "restore the first file from the trash" if re.search(r"\bfirst\b", self.segment_text) else "recover the file from the trash")
            res = await self.fx.desktop(phrase)
            self._tools.append({"tool": "desktop_control", "args": {"phrase": phrase}, "ok": bool(res and res.get("ok")), "ms": 0.0})
            if not res or not res.get("ok"):
                raise ActionFailed("Couldn't open the Trash." if k == "open_trash" else "Nothing to put back from the Trash.")
            return None
        if k == "undo_unknown":
            has = getattr(self.fx, "has_wallpaper_backup", None)
            if has is not None and await has():
                return await self._run_once_rest(Action("wallpaper_restore"))
            raise ActionFailed("Nothing to undo yet.")
        if k == "timer_ask":
            mem.timer_ask_ts = mem.clock()
            raise ActionFailed("For how long?", reason="clarify")
        if k == "timer_start":
            sec = int(a.get("sec", 60))
            res = await self._tool("start_timer", {"duration_sec": sec, "label": "Timer"})
            if not res.get("ok", True):
                raise ActionFailed("Couldn't start the timer.")
            mem.timer_ask_ts = 0.0
            return True
        if k == "timer_cancel":
            cancel = getattr(self.fx, "cancel_timers", None)
            n = await cancel(every=bool(a.get("all"))) if cancel is not None else 0
            self._tools.append({"tool": "cancel_timer", "args": {"all": bool(a.get("all"))}, "ok": n > 0, "ms": 0.0})
            if not n:
                raise ActionFailed("No timer running.")
            return True
        if k == "app_unknown":
            raise ActionFailed(f"I don't see {str(a.get('name', 'that app')).strip()}.")
        if k == "minimize":
            return await self._minimize()
        if k == "answer_typed":
            ent = mem.latest(("text",))
            if ent is None or not ent.ref:
                raise ActionFailed("You haven't typed anything yet.", reason="answer")
            txt = ent.ref.strip()
            raise ActionFailed((txt[:1].upper() + txt[1:]).rstrip(".") + ".", reason="answer")
        if k == "open_named_file":
            name = str(a.get("name", ""))
            res = await self._tool("find_files", {"query": name})
            files = res.get("files") or (res.get("data") or {}).get("files") or []
            key = re.sub(r"[\s_-]+", "", name.lower())
            hits = [str(f) for f in files if key in re.sub(r"[\s_-]+", "", pathlib.Path(str(f)).name.lower())
                    and "/Library/" not in str(f) and ".app/" not in str(f)]
            if not hits:
                raise ActionFailed(f"I couldn't find your {name}.")
            if len(hits) > 1:
                hits = hits[:3]
                words = distinguishing_words([pathlib.Path(h).name for h in hits])
                mem.choice = list(zip(words, hits, strict=True))
                mem.choice_ts = mem.clock()
                line = (", ".join(words[:-1]) + " or " + words[-1] + "?") if len(words) > 1 else f"{words[0]}?"
                raise ActionFailed(line[:1].upper() + line[1:], reason="clarify")
            return await self._open_path(hits[0])
        if k == "choose":
            mem.choice = []
            return await self._open_path(str(a.get("path", "")))
        if k == "keys":
            if a.get("scope") == "browser":
                app = await self._browser_target(must_exist=True, what="window")
            else:
                ent = mem.latest(("window", "app"))
                app = ent.app if ent is not None and ent.app else ""
                front = await self.fx.front_app()
                if app and front.lower() != app.lower() and app in await self.fx.running_apps():
                    await self._activate(app)
            res = await self._tool("press_keys", {"keys": str(a["keys"])})
            if not res.get("ok", True):
                raise ActionFailed(f"Couldn't press {a['keys']}.")
            return None
        if k == "resize_side":
            if len(mem.pair) != 2:
                raise ActionFailed("Nothing side by side.")
            left, right = mem.pair
            target = left if a.get("side") == "left" else right
            before = await self.fx.window_frame(target)
            res = await self._tool("arrange_window", {"app": target, "layout": "bigger" if a.get("grow", True) else "smaller"})
            if not res.get("ok", True):
                raise ActionFailed("Couldn't resize it.")
            after = await self.fx.window_frame(target)
            if before is None or after is None:
                return None
            return (after["w"] > before["w"]) == bool(a.get("grow", True))
        raise ActionFailed("I can't do that yet.")

    async def _close_app_windows(self, app: str) -> bool | None:
        """M8/h: close EVERY window of one app (the front app when none named) by AX id; chord per window as fallback."""
        app = app or await self.fx.front_app()
        if not app or app == "Finder" and not await self.fx.window_count(app):
            raise ActionFailed("No windows to close.")
        st = await self.fx.browser_state(app)
        closer = getattr(self.fx, "close_window", None)
        if st is not None and st.windows == 0:
            raise ActionFailed(f"No {_short_app(app)} windows open.")
        left = st.windows if st is not None else None
        if st is not None and st.ids and closer is not None:
            for wid in list(st.ids):
                ok = await closer(app, wid)
                if ok:
                    self._tools.append({"tool": "close_window", "args": {"app": app, "id": wid}, "ok": True, "ms": 0.0})
            s1 = await self.fx.browser_state(app)
            left = s1.windows if s1 is not None else left
        if left is None or left > 0:
            # No AX (or some ids would not close): one chord per remaining window, as before v1.0.3.
            n = (left if left is not None else await self.fx.window_count(app)) or 1
            if (await self.fx.front_app()) != app:
                await self._activate(app)
            for _ in range(min(int(n), 12)):
                await self._tool("press_keys", {"keys": "cmd+shift+w" if app in _BROWSERS else "cmd+w"})

        async def _none_left() -> bool:
            if app in _BROWSERS:
                s2 = await self.fx.browser_state(app)
                return s2 is not None and s2.windows == 0
            c = await self.fx.window_count(app)
            return c == 0

        ok = await wait_for(_none_left, CAP_WINDOW)
        for ent in self.mem.entities:
            if ent.kind in {"window", "tab"} and ent.app == app:
                ent.closed = True
        self.mem.burst = []
        self.mem.last_reversible = ""
        if not ok and st is not None:
            raise ActionFailed(f"Some {_short_app(app)} windows wouldn't close.")
        return True if ok else None

    async def _send_composer(self, *, confirmed: bool) -> bool | None:
        """'send it' in ANY app: Return in the focused text field when it holds text, verified by the field emptying."""
        read = getattr(self.fx, "focused_field", None)
        front = await self.fx.front_app()
        foc = await read(front) if read is not None else None
        if foc is None:
            # The field cannot be read (no AX): a plain Return, reported unverified, never a guess either way.
            res = await self._tool("press_keys", {"keys": "return"})
            if not res.get("ok", True):
                raise ActionFailed("Couldn't send it.")
            return None
        if not foc.get("editable") or not str(foc.get("value", "")).strip():
            raise ActionFailed("Couldn't send it.")
        if front in _PEOPLE_APPS and self.typed_in_turn and not confirmed:
            self.pending_send = True
            raise ActionFailed("Send it?", reason="confirm")
        self.pending_send = False
        res = await self._tool("press_keys", {"keys": "return"})
        if not res.get("ok", True):
            raise ActionFailed("Couldn't send it.")
        before = str(foc.get("value", ""))

        async def _emptied() -> bool:
            f2 = await read(front)
            return f2 is not None and str(f2.get("value", "")).strip() != before.strip() and not str(f2.get("value", "")).strip()

        if not await wait_for(_emptied, CAP_WINDOW):
            raise ActionFailed("Couldn't send it.")
        return True

    async def _minimize(self) -> bool | None:
        """G62: Window > Minimize through the native AX menu (no Apple Event); cmd+m only if the menu fails.

        Verified by the app's window count in the CG on-screen list dropping.
        """
        ent = self.mem.latest(("window", "app"))
        front = await self.fx.front_app()
        app = front if front and front.lower() not in _NON_TARGET_FRONT else (ent.app if ent is not None else "")
        if not app:
            raise ActionFailed("No window to minimize.")
        count = getattr(self.fx, "window_count", None)
        before = await count(app) if count is not None else None
        res = await self._tool("invoke_menu", {"app": app, "path": ["Window", "Minimize"]})
        if not res.get("ok", True):
            res = await self._tool("press_keys", {"keys": "cmd+m"})
        if before is None:
            return None

        async def _gone() -> bool:
            n = await count(app)
            return n is not None and n < before

        if not await wait_for(_gone, CAP_WINDOW):
            raise ActionFailed(f"Couldn't minimize {app}.")
        self.seg_ctx.update({"app": app, "windows_before": before})
        return True

    async def _normalize_new(self, app: str, after: BrowserState | None, new_ids: Sequence[str]) -> None:
        """v1.0.3: every window Bip creates ends up NORMAL; only `new_ids` (never the user's windows) are touched."""
        norm = getattr(self.fx, "normalize_window", None)
        if after is None or norm is None:
            return
        for wid in new_ids:
            if wid in after.fullscreen:
                self.norm_index += 1
                ok = await norm(app, wid, self.norm_index)
                self.seg_ctx.setdefault("normalized", []).append({"id": wid, "ok": bool(ok)})

    def _two_apps(self) -> list[str]:
        if self.mem.burst_kind == "app" and len(self.mem.burst) >= 2:
            return [e.app for e in reversed(self.mem.burst[-2:])]
        return list(self.mem.apps[:2])

    async def _place(self, app: str, layout: str) -> None:
        res = await self._tool("arrange_window", {"app": app, "layout": layout})
        if not res.get("ok", True):
            raise ActionFailed(f"Couldn't move {app}.")

    async def _set_volume(self, level: int, cur: tuple[int, bool] | None) -> None:
        if cur is not None:
            self.mem.volume_prev = cur[0]
            self.seg_ctx["muted_before"] = cur[1]
        await self._tool("set_volume", {"level": int(level)})

        async def _at_level() -> bool:
            v = await self.fx.volume()
            return v is None or abs(v[0] - int(level)) <= 1

        await wait_for(_at_level, CAP_FRAME)
        after = await self.fx.volume()
        if after is not None:
            self.seg_ctx["muted_after"] = after[1]
            self.seg_ctx["volume_after"] = after[0]
        self.mem.volume_level = int(level)
        self.mem.last_reversible = "volume"

    async def _close_front_window(self, app: str, *, keys: str = "cmd+shift+w") -> bool:
        before = await self.fx.browser_state(app)
        if before is not None and before.windows == 0:
            raise ActionFailed("No window to close.")
        if before is None:
            res = await self._tool("press_keys", {"keys": "cmd+w" if keys == "cmd+shift+w" else keys})
            return bool(res.get("ok", True))
        await self._chord_with_count_effect(app, keys, field_name="windows", delta=-1, cap=CAP_WINDOW, fail_line="Couldn't close the window.")
        return True

    async def _close_tab_in(self, app: str) -> bool | None:
        st = await self._chord_with_count_effect(app, "cmd+w", field_name="tabs", delta=-1, cap=CAP_KEYS, fail_line="Couldn't close the tab.")
        return True if st is not None else None

    def _burst_add(self, ent: Entity, *, push: bool = True) -> None:
        mem = self.mem
        last = mem.last_action
        continuing = (
            mem.burst
            and mem.burst_kind == ent.kind
            and last is not None
            and last.kind in {"tab_new", "window_new", "open_app"}
            and (mem.burst[-1].app == ent.app or ent.kind == "app")
            and mem.burst[-1].kind == ent.kind
        )
        if not continuing:
            mem.group_seq += 1
            mem.burst = []
            mem.burst_kind = ent.kind
        ent.group = mem.group_seq
        mem.burst.append(ent)
        if push:
            mem.push(ent)
        else:
            mem.touch()


# --------------------------------------------------------------------------------------------------------------
# Planner + lane
# --------------------------------------------------------------------------------------------------------------


@dataclass(slots=True)
class PlannedSegment:
    text: str
    action: Action | None


_FILE_VERB_RE = re.compile(r"^(?:please\s+)?(?:send|share|attach|mail|email|forward|rename|print|upload|airdrop)\s+(?:it|that|this)\b")
_TYPED_RE = re.compile(r"^(?:type|write|enter)\s+(?!in\b|into\b|it\b|that\b)(.+)$")
_PRONOUN_IN_TEXT_RE = re.compile(r"\b(it|that|them|there)\b")
# A single segment of these kinds stays on the existing turn path, which owns richer behaviour for it (Spotify
# routing, G1 snapshot refresh after open_app, quit confirmations, smart scroll, screenshot episodic records). The
# lane only learns from it (`observe`), so "one more", "do the same there" and "open it" still resolve.
LEGACY_SINGLE_KINDS = frozenset(
    {"open_app", "quit_apps", "screenshot", "scroll", "volume_set", "volume_mute", "wallpaper_set", "wallpaper_restore",
     "type_text"}  # a single "type X" keeps the legacy focused-field safety (G2/G14)
)
_OK_TURN_STATUSES = frozenset({"ok", "verified", "unverified"})


# --------------------------------------------------------------------------------------------------------------
# v1.0.4 speech choke point: every line that reaches TTS or the bubble is short, natural and never a system error
# --------------------------------------------------------------------------------------------------------------

FAILURE_MAX_WORDS = 10
CONFIRM_MAX_WORDS = 10
ANSWER_MAX_WORDS = 25
ACK_MAX_WORDS = 4

# Anything that smells like a system error never reaches Andrii's ears (it stays in daemon.log / live_traces).
_RAW_ERROR_RE = re.compile(
    r"(?i)osascript|apple\s*script|apple\s*event|\bax[a-z]*\b|\bref\s+e?\d+|\be\d+\b|\b\d+(?:\.\d+)?\s*(?:s|ms|sec|secs|seconds?)\b|"
    r"timed?\s*out|timeout|failed\s+to|\berror\b|exception|traceback|errno|\.app\b|/|:|\bavailable\b|\bnull\b|"
    r"cmd\+|ctrl\+|opt\+|\bnative\b|\btool\b|snapshot|\bpid\b|socket|exit(?:ed)?\s+(?:with\s+)?code|stderr|[{}\[\]_<>|]"
)
_GENERIC_FAILURE_RE = re.compile(
    r"(?i)^(?:that didn't work|i can't do that yet|i couldn't do that|something went wrong|i don't see .+|"
    r"couldn't find .+|could not find .+|.+ not found.*|unsupported.*|not supported.*)\.?$"
)
_OPEN_APP_FAILURE_RE = re.compile(r"^(?:[Cc]ouldn't|[Cc]ould not) (?:open|launch|start) [A-Z]")  # case-sensitive: app names
_MODEL_ACK_RE = re.compile(
    r"(?i)^(?:haha+|hah|ooh+|oh+|hey+|boom|yay+|woo+h?o*|whoa+|wow+|nice|sweet|awesome|yes+|ta-?da+|voila|bam|zap|"
    r"easy|done and done|all set|there you go|here you go|on it|you got it|got it)\b[\s,!.]*"
)
_HARD_FAILURE_RE = re.compile(
    r"(?i)\b(?:can't|cannot|couldn't|could not|unable|failed|not found|don't see|no such|denied|blocked|not allowed)\b"
)
_STATUS_TAIL_RE = re.compile(r"(?i)\s*\b(?:still|i'm|i am|we're)\s+(?:offline|online)(?:\s+right\s+now)?[.!]*\s*$")
_SENTENCE_RE = re.compile(r"[^.!?]+[.!?]*")
_SMALL_WORDS = frozenset({"the", "my", "a", "an", "of", "and", "in", "on", "to", "for", "it", "me"})
_FRIENDLY_NAMES = {
    "visual studio code": "VS Code", "google chrome": "Chrome", "system settings": "Settings",
    "system preferences": "Settings", "microsoft word": "Word", "microsoft excel": "Excel",
}

_VARIANTS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    # category: (with {t}, without a target)
    "slow": (
        ("Hmm, {t} is dragging its feet. Try again?", "{t} is taking its sweet time. Try again?",
         "{t} is being slow. One more try?"),
        ("Hmm, that's dragging its feet. Try again?", "That's taking forever. Try again?",
         "Slow going there. One more try?"),
    ),
    "menu": (
        ("I looked everywhere, no {t} menu here.", "Can't spot a {t} menu here.", "No {t} menu anywhere, sorry."),
        ("I looked everywhere, no such menu here.", "Can't spot that menu here.", "That menu is playing hide and seek."),
    ),
    "notfound": (
        ("I looked everywhere, no {t} here.", "Can't spot {t} on this screen.", "{t}? Not anywhere I can see."),
        ("I looked everywhere and came up empty.", "Can't spot that on this screen.", "Hmm, I can't find that anywhere."),
    ),
    "open": (
        ("Hmm, {t} won't open for me. Try again?", "{t} won't budge. Want me to try again?",
         "{t} is ignoring me. One more try?"),
        ("Hmm, that won't open for me. Try again?", "That won't budge. Want me to try again?",
         "No luck opening that. One more try?"),
    ),
    "permission": (
        (), ("macOS won't let me do that yet.", "macOS says no to that, for now.", "I need macOS's okay for that first."),
    ),
    "network": ((), ("The internet's hiding from me.", "No internet right now, sorry.", "The web isn't answering me.")),
    "security": (
        (), ("That looked fishy, so I left it alone.", "Something smelled off, so I didn't touch it.",
             "Nope, that looked like a trap."),
    ),
    "cant": (
        (), ("That one's beyond my paws for now.", "My paws can't reach that one yet.", "Not a trick I know yet, sorry."),
    ),
    "unknown": (
        (), ("Oops, that didn't work. Want me to try again?", "Hmm, no luck there. Try again?",
             "That fizzled. Want me to try again?"),
    ),
}


def _words(text: str) -> int:
    return len(text.split())


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE_RE.findall(text) if s.strip(" .!?")]


def _end(text: str, mark: str = ".") -> str:
    t = text.strip().rstrip(",;:-")
    return t if t.endswith((".", "!", "?")) else t + mark


def _cap_words(text: str, n: int, mark: str = ".") -> str:
    toks = text.split()
    if len(toks) <= n:
        return _end(text, mark)
    return _end(" ".join(toks[:n]).rstrip(".!?,;:"), mark)


def _plain_name(raw: str) -> str:
    """A target in plain words: no path, no '.app', no quotes, at most 4 words; '' when it is not presentable."""
    t = str(raw or "").strip().strip("'\"`“”‘’ ")
    if "/" in t:
        t = t.rstrip("/").rsplit("/", 1)[-1]
    t = re.sub(r"(?i)\.app\b", "", t).strip(" .,:;")
    if not t or _RAW_ERROR_RE.search(t) or _words(t) > 4:
        return ""
    friendly = _FRIENDLY_NAMES.get(t.lower())
    if friendly:
        return friendly
    if t.islower():
        t = " ".join(w.upper() if len(w) <= 3 and w not in _SMALL_WORDS else w.capitalize() for w in t.split())
    return t


_TARGET_PATTERNS = (
    re.compile(r"(?i)\bmenu\s+(?:item\s+)?'([^']{1,40})'"),
    re.compile(r"(?i)\bcalled\s+'?([A-Za-z0-9][\w .&+'-]{0,40}?)'?(?:[.:,;]|$)"),
    re.compile(r"(?i)\bopening\s+([\w .&+-]{1,40}?)\.app\b"),
    re.compile(r"(?:[Cc]ouldn't|[Cc]ould not|[Cc]an't|[Cc]annot|[Ff]ailed to|[Uu]nable to)\s+(?:open|find|launch|start|quit|close|reach)\s+"
               r"([A-Z][\w .&+-]{0,40}?)(?:[.:,;]|$)"),
    re.compile(r"(?i)\bi\s+(?:don't|do not|can't)\s+see\s+([\w .&+-]{1,40}?)(?:[.:,;!?]|$)"),
    re.compile(r"'([^']{1,40})'"),
)


_ROLE_NAME_RE = re.compile(
    r"(?i)^(?:a|an|the|any|some)\s|\bax[a-z]+\b|^ax|\b(?:text\s*field|text\s*area|button|checkbox|combo\s*box|"
    r"search\s*field|element|static\s*text|row|cell|ref|e\d+)\b"
)


def _target_from(raw: str, utterance: str) -> str:
    for pat in _TARGET_PATTERNS:
        m = pat.search(raw)
        if m:
            name = _plain_name(m.group(1))
            if name and name.lower() not in {"it", "that", "this", "the app", "app"} and not _ROLE_NAME_RE.search(name):
                return name
            if name:
                return ""  # "a text field", "AXButton", "the window": a role, never spoken as if it were a name
    u = _normalize(utterance)
    u = re.sub(r"^(?:(?:hey|ok(?:ay)?|bip|yeah|please|so|now)\s+)*(?:can|could|would)\s+you\s+(?:please\s+)?", "", u)
    m = re.match(r"(?:open|launch|start|quit|close|go\s+to|switch\s+to|show\s+me|show|find)\s+(?:the\s+|my\s+)?"
                 r"([a-z0-9][a-z0-9 .&+-]{0,30}?)(?:\s+(?:app|please|now))?$", u)
    return _plain_name(m.group(1)) if m else ""


def failure_category(raw: str) -> str:
    t = raw.lower()
    if re.search(r"inject|quarantin|blocked|suspicious|unsafe|safety", t):
        return "security"
    if re.search(r"permission|not authori[sz]ed|unauthori[sz]ed|not allowed|denied|\btcc\b|privacy|accessibility", t):
        return "permission"
    if re.search(r"offline|network|internet|connection|unreachable|\bdns\b|no route to host|\bssl\b|\bhttp", t):
        return "network"
    if re.search(r"timed?\s*out|timeout|took too long|not responding|hung|still launching", t):
        return "slow"
    if re.search(r"\bmenu\b", t) and re.search(r"not found|no such|doesn't exist|does not exist|missing", t):
        return "menu"
    if re.search(r"not found|couldn't find|could not find|can't find|cannot find|no such|doesn't exist|"
                 r"does not exist|i don't see|i do not see|no accessible|nothing matches|no match", t):
        return "notfound"
    if re.search(r"unsupported|not supported|can't do|cannot do|no route|not a tool|unknown tool|"
                 r"can't do that|beyond", t):
        return "cant"
    if re.search(r"(?:couldn't|could not|failed to|unable to|can't)\s+(?:open|launch|start)", t):
        return "open"
    return "unknown"


class SpeechShaper:
    """Turns any line into what Bip may say: failure <= 10 words natural (never a raw error), answer <= 2 sentences
    and <= 25 words, confirm/clarify <= 10 words. Variants rotate so the same line is not said back to back."""

    def __init__(self) -> None:
        self._rot: dict[str, int] = {}
        self.last_line = ""

    def _pick(self, category: str, target: str) -> str:
        with_t, without = _VARIANTS.get(category, _VARIANTS["unknown"])
        pool = [v.format(t=target) for v in with_t] if (target and with_t) else list(without)
        pool = [p for p in pool if _words(p) <= FAILURE_MAX_WORDS] or list(without) or list(_VARIANTS["unknown"][1])
        i = self._rot.get(category, 0)
        line = pool[i % len(pool)]
        if line == self.last_line and len(pool) > 1:
            i += 1
            line = pool[i % len(pool)]
        self._rot[category] = i + 1
        self.last_line = line
        return line

    def failure(self, raw: str, utterance: str = "") -> str:
        text = dedupe_sentences(" ".join(str(raw or "").split()), set()) or " ".join(str(raw or "").split())
        first = _sentences(text)[0] if _sentences(text) else text
        clean = not _RAW_ERROR_RE.search(text) and _words(text) <= FAILURE_MAX_WORDS and len(_sentences(text)) <= 1
        cat = failure_category(text)
        if (clean and not _GENERIC_FAILURE_RE.match(first) and not _OPEN_APP_FAILURE_RE.match(first)
                and cat not in {"network", "permission", "security", "slow"}):
            return _end(text)
        target = "" if cat in {"permission", "network", "security", "cant", "unknown"} else _target_from(text, utterance)
        return self._pick(cat, target)

    @staticmethod
    def _sanitize(text: str) -> str:
        t = re.sub(r"(?:~|/)[\w .\-/]*/([\w .\-]+)", r"\1", text)  # paths -> basename
        return re.sub(r"(?i)\.app\b", "", t)

    def answer(self, raw: str) -> str:
        text = self._sanitize(" ".join(str(raw or "").split()))
        text = _MODEL_ACK_RE.sub("", text, count=1).strip() or text
        sents = _sentences(text)[:2] or [text]
        out = " ".join(_end(s) for s in sents)
        if _words(out) > ANSWER_MAX_WORDS:
            out = _end(sents[0]) if _words(sents[0]) <= ANSWER_MAX_WORDS else _cap_words(sents[0], ANSWER_MAX_WORDS)
        return out

    def question(self, raw: str) -> str:
        text = self._sanitize(" ".join(str(raw or "").split()))
        sents = _sentences(text) or [text]
        asks = [s for s in sents if s.endswith("?") or _CONFIRM_HINT_RE.search(s)]
        pick = (asks or sents)[-1]
        pick = _MODEL_ACK_RE.sub("", pick, count=1).strip() or pick
        pick = pick[:1].upper() + pick[1:]
        if _words(pick) <= CONFIRM_MAX_WORDS:
            return _end(pick, "?")
        return _cap_words(pick, CONFIRM_MAX_WORDS, "?")

    def shape(self, raw: str, reason: str, utterance: str = "") -> str:
        if reason == "failure":
            return self.failure(raw, utterance)
        if reason in {"confirm", "clarify"}:
            return self.question(raw)
        return self.answer(raw)


def is_model_ack(line: str, utterance: str = "") -> bool:
    """'Haha, knocked every one out!' / 'Ooh, app is up!' / 'Hey, pulled that app right up!' (never spoken)."""
    text = _STATUS_TAIL_RE.sub("", " ".join(str(line or "").split()))
    if not _MODEL_ACK_RE.match(text) or is_question(utterance):
        return False
    return not _HARD_FAILURE_RE.search(text)


def dedupe_sentences(text: str, seen: set[str]) -> str:
    """Drop sentences already said this turn (and repeats inside `text`)."""
    out = []
    for s in _sentences(text):
        key = re.sub(r"[^a-z0-9 ]", "", s.lower()).strip()
        if key and key not in seen:
            seen.add(key)
            out.append(s)
    return " ".join(out)


def _predict(mem: WorkingMemory, act: Action) -> None:
    """Cheap plan-time model of what `act` will add to memory (no effects)."""
    k = act.kind
    if k in {"tab_new", "window_new"}:
        kind = "tab" if k == "tab_new" else "window"
        ent = Entity(kind=kind, app="")
        if mem.burst_kind != kind or mem.last_action is None or mem.last_action.kind != k:
            mem.burst = []
            mem.burst_kind = kind
        mem.burst.append(ent)
        mem.push(ent)
    elif k == "close_group":
        for ent in mem.burst:
            ent.closed = True
        mem.closed_group = list(mem.burst)
        mem.last_reversible = "close"
    elif k in {"tab_close", "window_close"}:
        mem.closed_group = [Entity(kind="tab" if k == "tab_close" else "window", closed=True)]
        mem.last_reversible = "close"
    elif k == "screenshot":
        mem.push(Entity(kind="screenshot", ref="(pending)"))
    elif k == "open_file":
        mem.push(Entity(kind="window", app="Preview"))
    elif k == "open_app":
        mem.note_app(str(act.args.get("app", "")))
    elif k == "wallpaper_set":
        mem.last_reversible = "wallpaper"
    elif k in {"volume_set", "volume_step"}:
        mem.last_reversible = "volume"
    elif k == "window_bigger":
        mem.last_reversible = "frame"
    base = act.copy(count=1)
    mem.last_action = base
    if k not in {"open_app", "quit_apps"}:
        mem.last_work_action = base


_PRODUCERS = frozenset({"screenshot", "open_file", "open_named_file", "choose", "open_app", "window_new", "tab_new"})
# Which earlier failures a segment cannot survive: it needs that segment's result ("open it" needs the screenshot).
_DEPENDS: dict[str, frozenset[str]] = {
    "open_file": frozenset({"screenshot"}),
    "wallpaper_set": frozenset({"screenshot", "open_named_file", "choose"}),
    "wallpaper_restore": frozenset({"wallpaper_set"}),
    "window_bigger": frozenset({"open_file", "open_named_file", "choose"}),
    "window_smaller": frozenset({"open_file", "open_named_file", "choose"}),
    "frame_restore": frozenset({"window_bigger"}),
    "side_by_side": frozenset({"open_app"}),
    "swap_sides": frozenset({"side_by_side"}),
    "resize_side": frozenset({"side_by_side"}),
    "volume_restore": frozenset({"volume_set", "volume_step"}),
    "close_entity_window": frozenset({"open_file", "open_app"}),
}


class ConversationLane:
    """Plans and runs one utterance: grammar segments here, the rest through `fallback` (the model turn path)."""

    def __init__(
        self,
        effects: Effects,
        *,
        fallback: Callable[[str], Awaitable[dict[str, Any]]] | None = None,
        speak: Callable[[str], Awaitable[float]] | None = None,
        record_trace: Callable[[str, Mapping[str, Any]], None] | None = None,
        context_fn: Callable[[], dict[str, Any]] | None = None,
        resolve_app: Callable[[str], str | None] | None = None,
        looks_like_app: Callable[[str], bool] | None = None,
        fuzzy_app: Callable[[str], str | None] | None = None,
        voice_mode: str | None = None,
        clock: Callable[[], float] = time.monotonic,
        log: Callable[[str], None] | None = None,
        on_start: Callable[[], Awaitable[Any]] | None = None,
    ) -> None:
        self.mem = WorkingMemory(clock=clock)
        self._on_start = on_start
        self._context_fn = context_fn
        self.executor = ChainExecutor(effects, self.mem)
        self.fx = effects
        self._fallback = fallback
        self._speak = speak
        self._record = record_trace
        self._resolve_app = resolve_app or (lambda _name: None)
        self._looks_like_app = looks_like_app or (lambda _name: False)
        self._fuzzy_app = fuzzy_app or (lambda _name: None)
        self.voice_mode = voice_mode or default_voice_mode()
        self._log = log or (lambda _m: None)
        self.running = False
        self.model_calls = 0
        # Per-turn speech bookkeeping for the quiet gate (filled by `gate_speech`).
        self.turn_utterance = ""
        self.turn_speech_reason = "none"
        self.turn_suppressed: list[str] = []
        self.turn_spoken: list[str] = []
        self.turn_shaped: dict[str, str] = {}
        self.turn_seen: set[str] = set()
        self.shaper = SpeechShaper()
        self.small_talk = SmallTalk()
        self.last_spoken: tuple[str, float] = ("", 0.0)
        self.quick_state: Callable[[], Any] = lambda: None  # install(): quick_ops.get_state(daemon)
        self.shaping = os.environ.get("BIP_SPEECH_SHAPING", "on").strip().lower() not in {"off", "0", "false", "no"}
        self.pending_observe: Action | None = None
        self.confirm_pending: Callable[[], bool] = lambda: False
        self.latest_screenshot: Callable[[], str] = lambda: ""

    # ---- G38 gate
    @property
    def quiet(self) -> bool:
        return self.voice_mode == VOICE_MODE_QUIET

    def begin_turn(self, utterance: str) -> None:
        self.pending_observe = None
        self.turn_utterance = utterance
        self.turn_speech_reason = "none"
        self.turn_suppressed = []
        self.turn_spoken = []
        self.turn_shaped = {}
        self.turn_seen = set()
        ex = getattr(self, "executor", None)
        if ex is not None:
            ex.typed_in_turn = False

    def speech_reason_of(self, line: str) -> str:
        text = _STATUS_TAIL_RE.sub("", " ".join(str(line or "").split()))
        if not text or is_model_ack(text, self.turn_utterance):
            return "confirm" if (text and self.confirm_pending()) else "none"
        reason = classify_speech(self.turn_utterance, text)
        if reason == "none" and self.confirm_pending():
            reason = "confirm"  # R31: whatever Bip says while it waits for a yes IS the question; never silent
        cat = failure_category(text)
        if reason in {"none", "answer"} and _RAW_ERROR_RE.search(text) and (
            cat != "unknown" or re.search(r"(?i)error|exception|traceback|failed|errno|refused", text)
        ):
            reason = "failure"  # a raw system error is never an answer or a narration
        elif reason == "none" and _HARD_FAILURE_RE.search(text):
            reason = "failure"
        elif reason == "answer" and _HARD_FAILURE_RE.search(text) and cat in {"network", "permission", "slow", "security", "cant"}:
            reason = "failure"
        return reason

    def deterministic_ack(self) -> str:
        """Talkative acks: <= 4 words, never model-written ('Opened Slack.', 'Closed Spotify.', 'Done.')."""
        u = _normalize(self.turn_utterance)
        m = re.search(r"\b(open|launch|start|quit|close|kill|exit)\s+(?:the\s+|my\s+)?([a-z0-9 .&+-]{2,30}?)(?:\s+(?:app|please|now))?$", u)
        if m:
            app = self._resolve_app(m.group(2))
            if app and _words(app) <= 3:
                return f"{'Opened' if m.group(1) in {'open', 'launch', 'start'} else 'Closed'} {app}."
        return "Done."

    def display_text(self, line: str) -> str:
        """What Bip may show or say for `line` ('' = nothing). Cached per turn so bubble and voice match."""
        raw = " ".join(str(line or "").split())
        if not raw:
            return ""
        if raw in self.turn_shaped:
            return self.turn_shaped[raw]
        if not self.shaping:
            # BIP_SPEECH_SHAPING=off (legacy test suites only): the pre-v1.0.4 gate, raw lines in talkative mode.
            out = raw if (not self.quiet or self.speech_reason_of(raw) != "none") else ""
            self.turn_shaped[raw] = out
            return out
        reason = self.speech_reason_of(raw)
        if reason == "none":
            out = "" if self.quiet else self.deterministic_ack()
        else:
            out = self.shaper.shape(_STATUS_TAIL_RE.sub("", raw) or raw, reason, self.turn_utterance)
        if out != raw:
            self._log(f"[speech] {reason}: {raw[:200]!r} -> {out!r}")
        self.turn_shaped[raw] = out
        return out

    def prepare_speech(self, line: str) -> str:
        """The single choke point before TTS: shaped, natural, deduped within the turn; '' = stay silent."""
        raw = " ".join(str(line or "").split())
        out = self.display_text(raw)
        if not out:
            if raw:
                self.turn_suppressed.append(raw)
                self._log(f"[quiet] suppressed: {raw[:80]}")
            return ""
        out = dedupe_sentences(out, self.turn_seen)
        if not out:
            return ""
        self.turn_speech_reason = merge_speech_reason(self.turn_speech_reason, self.speech_reason_of(raw))
        self.turn_spoken.append(out)
        return out

    def gate_speech(self, line: str) -> bool:
        """True when `line` may be spoken (and shown). Quiet mode drops narration of successes."""
        return bool(self.prepare_speech(line))

    def observe(self, status: str) -> None:
        """Learn from a turn the existing path ran (a single legacy-owned segment) once it reports success."""
        act = self.pending_observe
        self.pending_observe = None
        if act is None or str(status) not in _OK_TURN_STATUSES:
            return
        mem = self.mem
        if act.kind == "typed":
            mem.push(Entity(kind="text", ref=str(act.args.get("text", ""))))
            return
        if act.kind == "open_app":
            mem.note_app(str(act.args.get("app", "")))
        elif act.kind == "quit_apps":
            apps = list(act.args.get("apps", []))
            mem.apps = [a for a in mem.apps if a not in apps]
            for ent in mem.entities:
                if ent.app in apps:
                    ent.closed = True
        elif act.kind == "screenshot":
            path = self.latest_screenshot()
            if path:
                mem.push(Entity(kind="screenshot", ref=path))
                _remember_image(self.fx, path)
        elif act.kind == "wallpaper_set":
            mem.wallpaper_changed = True
            mem.last_reversible = "wallpaper"
        elif act.kind == "wallpaper_restore":
            mem.wallpaper_changed = False
            if mem.last_reversible == "wallpaper":
                mem.last_reversible = ""
        elif act.kind == "volume_set":
            mem.volume_before_set = mem.volume_level
            mem.volume_level = mem.volume_anchor = int(act.args.get("level", 0))
            mem.last_reversible = "volume"
        self.executor._remember(act)

    def annotate_turn_trace(self, payload: dict[str, Any]) -> dict[str, Any]:
        if self.pending_observe is not None:
            self.observe(str(payload.get("status", "")))
        out = dict(payload)
        out.setdefault("speech_reason", self.turn_speech_reason)
        out.setdefault("voice_mode", self.voice_mode)
        ack = " ".join(str(out.get("spoken_ack", "") or "").split())
        if ack and ack in self.turn_suppressed:
            out["suppressed_ack"] = ack
            out["spoken_ack"] = ""
        elif ack and ack in self.turn_shaped and self.turn_shaped[ack] != ack:
            out["raw_ack"] = ack  # the raw line stays in the trace only
            out["spoken_ack"] = self.turn_shaped[ack]
        return out

    # ---- planning
    def plan(self, utterance: str) -> list[PlannedSegment]:
        self.mem.expire()
        ctx = ParseContext(resolve_app=self._resolve_app, looks_like_app=self._looks_like_app, fuzzy_app=self._fuzzy_app)
        segments = segment_utterance(utterance)
        kept = [x for x in segments if not set(re.findall(r"[a-z']+", _normalize(x))) <= _DISFLUENCY_TOKENS]
        if kept and len(kept) < len(segments):
            segments = kept  # "i mean, put back the wallpaper" / "I actually ...": the filler is not a command
        planned: list[PlannedSegment] = []
        # Plan against a shadow memory so repeats and pronouns in later segments see the earlier segments'
        # predicted entities ("make a screenshot open it"); execution re-parses against the live memory.
        shadow = copy.deepcopy(self.mem)
        for seg in segments:
            act = parse_segment(seg, shadow, ctx)
            planned.append(PlannedSegment(text=seg, action=act))
            if act is not None:
                _predict(shadow, act)
        return planned

    def resolve_for_model(self, text: str) -> str:
        """Give the model the resolved context of earlier segments ("close it" -> "close Notes")."""
        app = self.mem.apps[0] if self.mem.apps else ""
        file_resolved = self.resolve_file_pronoun(text)
        if file_resolved != text:
            return file_resolved
        if not app:
            return text
        return _PRONOUN_IN_TEXT_RE.sub(lambda m: app if m.group(1) in {"it", "there"} else m.group(1), text, count=1)

    def resolve_file_pronoun(self, text: str) -> str:
        """'send it to mom' after opening report-July.pdf -> 'send report-July to mom' (file verbs only)."""
        last = self.mem.latest(("file", "screenshot", "window", "app"))
        if last is None or last.kind not in {"file", "screenshot"} or not last.ref:
            last = self.mem.latest(("file", "screenshot"))
            if last is None or self.mem.latest(("window",)) is None:
                return text
        if not _FILE_VERB_RE.search(text):
            return text
        return re.sub(r"\b(?:it|that|this)\b", pathlib.Path(last.ref).stem, text, count=1)

    def abort(self) -> None:
        self.executor.abort.set()

    def _quick_ops_owns(self, utterance: str) -> bool:
        """'again' / 'do it again' / 'open it' belong to Worker F's quick_ops when its last op is newer than ours."""
        try:
            st = self.quick_state()
            if st is None or st.last is None or st.stale:
                return False
            from core import quick_ops as _qo

            text = _qo._clean(utterance)
            if not (_qo._RETRY_RE.match(text) or _qo._OPEN_IT_RE.match(text)):
                return False
            ours = max([self.mem.last_ts] + [e.ts for e in self.mem.entities])
            return float(st.last.ts) > ours
        except Exception:  # noqa: BLE001 - never block the lane on another module's state
            return False

    def _mark_quick_ops_stale(self) -> None:
        try:
            st = self.quick_state()
            if st is not None and st.last is not None:
                st.stale = True  # the lane acted after quick_ops' last op: its "again" / "open it" is no longer current
        except Exception:  # noqa: BLE001
            pass

    async def _front(self) -> str:
        try:
            return await self.fx.front_app()
        except Exception:  # noqa: BLE001
            return ""

    # ---- running
    async def handle(self, utterance: str, *, stt_ms: float = 0.0, force: bool = False) -> dict[str, Any] | None:
        """Run `utterance` if the lane owns it; None hands the whole utterance to the existing turn path."""
        if self.turn_utterance != utterance:
            self.begin_turn(utterance)
        t_in = time.perf_counter()
        if not force:
            try:
                from core import email_showcase as _email_showcase
            except ImportError:
                _email_showcase = None  # type: ignore[assignment]
            if _email_showcase is not None and _email_showcase.match_email_showcase(utterance):
                return None  # v1.0.4 pitch: core/email_showcase.py owns these
        waiting = self.confirm_pending() or bool(self.mem.choice) or self.executor.pending_send
        if is_repetition_hallucination(utterance):
            self._log(f"[stt] dropped repetition: {utterance[:80]!r}")
            return self._finish(utterance, [SegmentResult(text=utterance, kind="dropped", args={}, route="control")], t0=t_in, stt_ms=stt_ms)
        from core import chat_brain as _chat_brain

        if not waiting and _chat_brain.ready() and _chat_brain.wants_chat(utterance) and not self.small_talk.is_joke_request(utterance):
            return None  # the daemon's chat_brain hook answers with the local model; jokes stay on the curated deck
        chat = None if waiting else self.small_talk.reply(utterance)
        if chat:
            # Item 6: the user asked for an answer, so Bip always speaks it (both modes), verbatim, 0 model calls.
            res = SegmentResult(text=utterance, kind="small_talk", args={}, route="control", line=chat, speech_reason="answer")
            out = self._finish(utterance, [res], t0=t_in, stt_ms=stt_ms)
            out["verbatim"] = True
            return out
        if is_social(utterance) and not waiting:
            # "thank you" / "great. um. thank you": no action (09:31 it pressed Enter); quiet = silent, talkative = one word
            talk = self.voice_mode == VOICE_MODE_TALKATIVE or self.small_talk.recent_joke()
            res = SegmentResult(text=utterance, kind="social", args={}, route="control",
                                line="Anytime!" if talk else "", speech_reason="answer" if talk else "none")
            return self._finish(utterance, [res], t0=t_in, stt_ms=stt_ms)
        if self.executor.pending_send:
            self.executor.pending_send = False
            if re.fullmatch(r"(?:yes|yeah|yep|sure|ok|okay|do it|go ahead|send it|send)(?:\s+(?:please|send it|do it))?", _normalize(utterance)):
                return await self.run_plan(utterance, [PlannedSegment(text=utterance, action=Action("send_composer", {"confirmed": True}))], stt_ms=stt_ms)
        if self._quick_ops_owns(utterance):
            self._log(f"[conversation] quick_ops' last op is newer: handing over {utterance[:60]!r}")
            return None
        deduped = dedupe_repeated_sentence(utterance)
        if deduped != utterance:
            self._log(f"[stt] deduped repeated sentence: {utterance[:80]!r}")
            utterance = deduped
            self.turn_utterance = utterance
        toggle = parse_voice_mode_toggle(utterance)
        if toggle is not None:
            self.voice_mode = toggle
            return self._finish(
                utterance,
                [SegmentResult(text=utterance, kind="voice_mode", args={"mode": toggle}, route="control")],
                t0=time.perf_counter(),
                stt_ms=stt_ms,
            )
        planned = self.plan(utterance)
        if not planned:
            return None
        if not force and not any(p.action is not None for p in planned):
            typed = _TYPED_RE.match(_normalize(planned[0].text)) if len(planned) == 1 else None
            if typed:
                self.pending_observe = Action("typed", {"text": typed.group(1)})
            if len(planned) == 1 and self.resolve_file_pronoun(planned[0].text) != planned[0].text:
                return await self.run_plan(utterance, planned, stt_ms=stt_ms)  # model gets the resolved file
            return None  # nothing for the grammar: the existing path owns it untouched
        if not self.running and all(p.action is not None and p.action.kind == "stop" for p in planned):
            return None  # an idle "stop" keeps its old meaning (media, timers) on the existing path
        n_parsed = sum(1 for p in planned if p.action is not None)
        if (not force and len(planned) == 1 and planned[0].action is not None and planned[0].action.kind == "send_composer"
                and re.search(r"\b(?:enter|return)\b", _normalize(planned[0].text))):
            return None  # "press enter" stays the legacy shortcut (M20): the same Return, its own trace
        if not force and len(planned) == 1 and planned[0].action is not None and planned[0].action.kind == "undo_unknown":
            has = getattr(self.fx, "has_wallpaper_backup", None)
            if has is None or not await has():
                return None  # nothing of Bip's to undo: the existing route presses cmd+z in the front app (M18/N10/N18)
        if not force and [p.action.kind if p.action else "" for p in planned] == ["open_app", "type_text"]:
            return None  # "open slack and type hello": the existing compound waits for the composer
        if not force and len(planned) > 1 and n_parsed == 1:
            return None  # "open spotify and play daft punk", "open slack and type hello": the existing compounds
        live = bool(getattr(self.fx, "live", True))
        if (
            not force
            and len(planned) == 1
            and self._legacy_owns(planned[0].action, self.mem if live else None)
            and not (planned[0].action is not None and planned[0].action.kind == "open_app"
                     and (not re.match(r"(?:open|launch|start)\b", _normalize(planned[0].text))
                          or re.match(r"(?:open|launch|start)\s+(?:up\s+)?(?:the|my)\s+", _normalize(planned[0].text))))
        ):
            self.pending_observe = planned[0].action
            if planned[0].action is not None and planned[0].action.kind == "type_text":
                self.pending_observe = Action("typed", {"text": str(planned[0].action.args.get("text", ""))})
            if planned[0].action is not None and planned[0].action.kind == "volume_set":
                cur = await self.fx.volume()  # "put it back" after a legacy volume change knows where it was
                if cur is not None:
                    self.mem.volume_before_set = self.mem.volume_prev = int(cur[0])
            return None
        return await self.run_plan(utterance, planned, stt_ms=stt_ms)

    async def run_plan(self, utterance: str, planned: list[PlannedSegment], *, stt_ms: float = 0.0) -> dict[str, Any]:
        t0 = time.perf_counter()
        unpin = getattr(self.fx, "unpin", None)
        if unpin is not None:
            unpin()  # each utterance re-pins the browser process that owns the front window
        results: list[SegmentResult] = []
        self.running = True
        if self._on_start is not None:
            try:
                await self._on_start()  # silent mascot cue: "acting" status, no bubble
            except Exception as exc:  # noqa: BLE001 - a UI cue must never break the chain
                self._log(f"[conversation] status cue failed: {exc}")
        self.executor.abort.clear()
        ctx = ParseContext(resolve_app=self._resolve_app, looks_like_app=self._looks_like_app, fuzzy_app=self._fuzzy_app)
        failed_kinds: set[str] = set()
        try:
            for idx, seg in enumerate(planned):
                # Re-parse against live memory: earlier segments change what "it" / "one more" mean.
                action = parse_segment(seg.text, self.mem, ctx) if idx > 0 or seg.action is None else seg.action
                st = time.perf_counter()
                if self.executor.abort.is_set():
                    results.append(SegmentResult(text=seg.text, kind="aborted", args={}, route="control", ok=False))
                    continue
                if action is not None and action.kind == "stop":
                    self.abort()
                    results.append(SegmentResult(text=seg.text, kind="stop", args={}, route="control"))
                    continue
                if action is not None and action.kind == "forget":
                    self.mem.reset()
                    results.append(SegmentResult(text=seg.text, kind="forget", args={}, route="control"))
                    continue
                if action is not None and _DEPENDS.get(action.kind, frozenset()) & failed_kinds:
                    # Only segments that need a failed one's result are skipped (CHAINS.md R2); the rest still run.
                    results.append(SegmentResult(text=seg.text, kind="skipped", args={"needs": sorted(_DEPENDS[action.kind] & failed_kinds)}, route="control", ok=False))
                    failed_kinds.add(action.kind)
                    continue
                if action is None and failed_kinds & _PRODUCERS and _PRONOUN_IN_TEXT_RE.search(_normalize(seg.text)):
                    # "open it" after a failed screenshot: "it" does not exist; never guess through the model.
                    results.append(SegmentResult(text=seg.text, kind="skipped", args={"needs": sorted(failed_kinds & _PRODUCERS)}, route="control", ok=False))
                    failed_kinds.add("open_file" if re.match(r"(?:open|show|view|preview)\b", _normalize(seg.text)) else "pronoun")
                    continue
                if action is None:
                    results.append(await self._run_model_segment(seg.text, st))
                    continue
                self.executor._tools = []
                self.executor.segment_text = _normalize(seg.text)
                self.executor.seg_ctx = {"front_before": await self._front()}
                res = SegmentResult(text=seg.text, kind=action.kind, args=dict(action.args) | ({"count": action.count} if action.count > 1 else {}), route="grammar")
                try:
                    res.verified = await self.executor.run(action)
                except ChainAborted:
                    res.ok = False
                    res.kind = "aborted"
                except ActionFailed as exc:
                    res.line = exc.line
                    res.speech_reason = exc.reason
                    # answer: spoken, the chain goes on; clarify/confirm: spoken, waits for the user; failure: stops.
                    res.ok = exc.reason in {"answer", "clarify", "confirm"}
                    if exc.reason in {"clarify", "confirm"}:
                        res.tools = list(self.executor._tools)
                        res.ms = (time.perf_counter() - st) * 1000.0
                        results.append(res)
                        for rest in planned[idx + 1 :]:
                            results.append(SegmentResult(text=rest.text, kind="skipped", args={}, route="control", ok=False))
                        break
                except NeedsModel:
                    results.append(await self._run_model_segment(self._as_command(action, seg.text), st, original=seg.text))
                    continue
                except Exception as exc:  # never let one segment kill the daemon turn
                    res.ok = False
                    res.line = _KIND_FAIL_LINES.get(action.kind, "Oops, that didn't work. Want me to try again?")
                    res.speech_reason = "failure"
                    self._log(f"[conversation] segment '{seg.text}' error: {exc}")
                res.tools = list(self.executor._tools)
                res.ms = (time.perf_counter() - st) * 1000.0
                res.context = dict(self.executor.seg_ctx) | {"front_after": await self._front()}
                results.append(res)
                if not res.ok and res.kind != "aborted":
                    failed_kinds.add(action.kind)
        finally:
            self.running = False
        return self._finish(utterance, results, t0=t0, stt_ms=stt_ms)

    @staticmethod
    def _legacy_owns(action: Action | None, mem: WorkingMemory | None = None) -> bool:
        if action is None or action.kind not in LEGACY_SINGLE_KINDS:
            return False
        if mem is not None:
            # The lane's wallpaper path sends no Apple Events (G49): keep it whenever the lane knows the picture
            # (a screenshot or file it recorded) or holds the backup to restore.
            if action.kind == "wallpaper_set" and mem.latest(("screenshot", "file")) is not None:
                return False
            if action.kind == "wallpaper_restore":
                return False  # v1.0.4: every restore phrasing stays here (09:31 the model skipped a track instead)
            if action.kind == "wallpaper_set" and action.args.get("source") == "screenshot":
                return False
        return not any(action.args.get(k) for k in ("repeat", "correction", "target_app"))

    def _as_command(self, action: Action, text: str) -> str:
        if action.kind == "quit_apps" and action.args.get("apps"):
            return "quit " + " and ".join(action.args["apps"])
        return text

    async def _run_model_segment(self, text: str, st: float, *, original: str = "") -> SegmentResult:
        resolved = self.resolve_for_model(text)
        res = SegmentResult(text=original or text, kind="model", args={}, route="model", resolved_text=resolved if resolved != text else "")
        if self._fallback is None:
            res.ok = False
            res.line = "I can't do that yet."
            res.speech_reason = "failure"
            return res
        self.model_calls += 1
        before_reason = self.turn_speech_reason
        try:
            out = await self._fallback(resolved)
        except Exception as exc:
            self._log(f"[conversation] model segment '{text}' error: {exc}")
            out = {"status": "error"}
        res.ok = str(out.get("status", "ok")) in {"ok", "awaiting_confirm", "confirm_required", "pending"}
        typed = _TYPED_RE.match(_normalize(text))
        if res.ok and typed:
            self.mem.push(Entity(kind="text", ref=typed.group(1)))
        res.tools = [{"tool": t} for t in out.get("tools", [])] if isinstance(out.get("tools"), list) else []
        res.ms = (time.perf_counter() - st) * 1000.0
        # The model path spoke through the gate already; take its reason for this segment.
        res.speech_reason = self.turn_speech_reason if self.turn_speech_reason != before_reason else "none"
        for tool in out.get("tools", []) or []:
            if tool == "open_app":
                pass
        return res

    def _finish(self, utterance: str, results: list[SegmentResult], *, t0: float, stt_ms: float) -> dict[str, Any]:
        total_ms = (time.perf_counter() - t0) * 1000.0
        lines = [r.line for r in results if r.line]
        if len(lines) > 1:
            lines = [" ".join(lines)]
        reason = self.turn_speech_reason
        for r in results:
            reason = merge_speech_reason(reason, r.speech_reason)
        grammar = [r for r in results if r.route == "grammar"]
        for r in grammar:
            if r.ok and not r.tools and not r.line and r.kind.startswith(_WINDOW_KIND_PREFIXES):
                # A window intent never ends silent with no tool (09:36 e): say it plainly instead.
                r.ok, r.line, r.speech_reason = False, "Hmm, nothing happened there. Try again?", "failure"
                lines = [x.line for x in results if x.line]
                if len(lines) > 1:
                    lines = [" ".join(lines)]
        status = "ok" if all(r.ok or (r.kind == "skipped" and reason in {"clarify", "confirm"}) for r in results) else "error"
        if reason == "clarify" and status == "ok":
            status = "clarify"
        if any(r.kind == "aborted" for r in results):
            status = "aborted"
        turn_id = f"t_{uuid.uuid4().hex[:8]}"
        out = {
            "turn_id": turn_id,
            "status": status,
            "tools": [t["tool"] for r in results for t in r.tools],
            "steps": [{"tool": t["tool"], "args": dict(t.get("args") or {}), "ok": t.get("ok", True),
                       "outcome": "ok" if t.get("ok", True) else "error", "segment": r.kind} for r in results for t in r.tools],
            "segments": [r.to_trace() for r in results],
            "speech_reason": reason,
            "speak": lines[0] if lines else "",
            "model_calls": sum(1 for r in results if r.route == "model"),
            "grammar_segments": len(grammar),
            "total_ms": round(total_ms, 1),
            "stt_ms": round(stt_ms, 1),
            "bytes_uploaded": 0,
            "redacted_pii_boxes": 0,
        }
        return out

    def _safe_context(self) -> dict[str, Any]:
        try:
            return dict(self._context_fn()) if self._context_fn is not None else {}
        except Exception:  # noqa: BLE001
            return {}

    def awaiting_reply(self) -> bool:
        """Bip asked something and waits for the answer (a confirm, a choice, 'For how long?', 'Send it?', a '?')."""
        now = time.monotonic()
        if self.confirm_pending() or self.executor.pending_send:
            return True
        if self.mem.choice and self.mem.clock() - self.mem.choice_ts <= 120.0:
            return True
        if self.mem.timer_ask_ts and self.mem.clock() - self.mem.timer_ask_ts <= 90.0:
            return True
        line, ts = self.last_spoken
        return bool(line) and line.rstrip().endswith("?") and now - ts <= 20.0

    def note_spoken(self, line: str) -> None:
        if line:
            self.last_spoken = (line, time.monotonic())

    async def speak_result(self, out: dict[str, Any]) -> None:
        raw_line = str(out.get("speak", "") or "")
        line = ""
        if raw_line and self._speak is not None:
            # The lane's own lines go through the same choke point (natural, short, deduped).
            reason = str(out.get("speech_reason", "failure"))
            if out.get("verbatim"):
                line = raw_line  # jokes and small talk: written for speech already, never reshaped as a failure
            else:
                shaped = " ".join(self.shaper.shape(s, self.speech_reason_of(s) if self.speech_reason_of(s) != "none" else reason,
                                                    self.turn_utterance) for s in [raw_line])
                line = dedupe_sentences(shaped, self.turn_seen)
            self.turn_speech_reason = merge_speech_reason(self.turn_speech_reason, reason)
            if line:
                self.note_spoken(line)
                await self._speak(line)
        if self.voice_mode == VOICE_MODE_TALKATIVE and not raw_line and self._speak is not None and out.get("grammar_segments"):
            line = self.deterministic_ack()
            self.note_spoken(line)
            await self._speak(line)
        if self._record is not None:
            self._record(
                "turn",
                {
                    "turn_id": out["turn_id"],
                    "utterance_raw": self.turn_utterance,
                    "conversation_lane": True,
                    **({"context": self._safe_context()} if self._context_fn is not None else {}),
                    "segments": out["segments"],
                    "speech_reason": out["speech_reason"],
                    "spoken_ack": line,
                    "voice_mode": self.voice_mode,
                    "model_calls": out["model_calls"],
                    "grammar_segments": out["grammar_segments"],
                    "total_post_release_ms": round(out["total_ms"] + out["stt_ms"], 1),
                    "stt_ms": out["stt_ms"],
                    "status": out["status"],
                    "tools": out["tools"],
                    "steps": out.get("steps", []),
                },
            )


# --------------------------------------------------------------------------------------------------------------
# Daemon adapter: real Effects over BipNative, desktop_control and WallpaperManager
# --------------------------------------------------------------------------------------------------------------

_OSASCRIPT = "/usr/bin/osascript"
# Standard Additions only (no Apple Event to another app, so no Automation prompt).
_VOLUME_AS = "set s to get volume settings\nreturn ((output volume of s) as text) & \"|\" & ((output muted of s) as text)"
_WINDOW_APPS_NO_TABS = -1  # CGWindowList sees windows, not tabs: tab counts are unknown (segment stays unverified)
_IGNORED_OWNERS = frozenset(
    {"bipoverlay", "bipnative", "bip", "dock", "window server", "control center", "systemuiserver",
     "notification center", "wallpaper", "spotlight", "screenshot", "loginwindow"}
)


def _osascript(script: str, *args: str, timeout: float = 2.0) -> tuple[int, str]:
    argv = [_OSASCRIPT, "-e", script]
    if args:
        argv += ["--", *args]
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False)
        return proc.returncode, (proc.stdout or "").strip()
    except (OSError, subprocess.SubprocessError):
        return 1, ""


@dataclass(slots=True)
class CGWindow:
    owner: str
    wid: int
    x: int
    y: int
    w: int
    h: int
    pid: int = 0


def list_cg_windows(driver: Any | None = None) -> list[CGWindow]:
    """On-screen layer-0 app windows, front to back, via CGWindowListCopyWindowInfo (no TCC, no Apple Event).

    Reuses desktop_control's CoreGraphics loader; owner names and bounds need no Screen Recording grant.
    """
    import ctypes

    from core.desktop_control import CoreGraphicsScrollDriver, _CGRect

    drv = driver if driver is not None else _cg_driver()
    if drv is None or not drv._ensure_loaded():
        return []
    cg, cf = drv._cg, drv._cf
    enc = CoreGraphicsScrollDriver._UTF8_ENCODING
    keys = {n: cf.CFStringCreateWithCString(None, n.encode(), enc) for n in
            ("kCGWindowOwnerName", "kCGWindowLayer", "kCGWindowBounds", "kCGWindowNumber", "kCGWindowOwnerPID")}
    arr = cg.CGWindowListCopyWindowInfo(CoreGraphicsScrollDriver._K_CG_WINDOW_LIST_ON_SCREEN_NO_DESKTOP, 0)
    out: list[CGWindow] = []
    try:
        if not arr:
            return []
        buf = ctypes.create_string_buffer(256)
        for idx in range(min(int(cf.CFArrayGetCount(arr)), 200)):
            d = cf.CFArrayGetValueAtIndex(arr, idx)
            if not d:
                continue
            num = ctypes.c_int64(0)
            lv = cf.CFDictionaryGetValue(d, keys["kCGWindowLayer"])
            if lv:
                cf.CFNumberGetValue(lv, CoreGraphicsScrollDriver._K_CF_NUMBER_SINT64, ctypes.byref(num))
            if num.value != 0:
                continue
            ov = cf.CFDictionaryGetValue(d, keys["kCGWindowOwnerName"])
            owner = buf.value.decode("utf-8", "ignore").strip() if ov and cf.CFStringGetCString(ov, buf, 256, enc) else ""
            if not owner or owner.lower() in _IGNORED_OWNERS:
                continue
            rect = _CGRect()
            bv = cf.CFDictionaryGetValue(d, keys["kCGWindowBounds"])
            if not (bv and cg.CGRectMakeWithDictionaryRepresentation(bv, ctypes.byref(rect))):
                continue
            if rect.size.width < 100.0 or rect.size.height < 80.0:  # BipNative FrontmostUserAppFilter: no strips
                continue
            wid = ctypes.c_int64(0)
            nv = cf.CFDictionaryGetValue(d, keys["kCGWindowNumber"])
            if nv:
                cf.CFNumberGetValue(nv, CoreGraphicsScrollDriver._K_CF_NUMBER_SINT64, ctypes.byref(wid))
            pid = ctypes.c_int64(0)
            pv = cf.CFDictionaryGetValue(d, keys["kCGWindowOwnerPID"])
            if pv:
                cf.CFNumberGetValue(pv, CoreGraphicsScrollDriver._K_CF_NUMBER_SINT64, ctypes.byref(pid))
            out.append(CGWindow(owner, int(wid.value), int(rect.origin.x), int(rect.origin.y),
                                int(rect.size.width), int(rect.size.height), int(pid.value)))
        return out
    finally:
        if arr:
            cf.CFRelease(arr)
        for k in keys.values():
            if k:
                cf.CFRelease(k)


_CG_DRIVER: Any | None = None


def _cg_driver() -> Any | None:
    global _CG_DRIVER
    if _CG_DRIVER is None:
        try:
            from core.desktop_control import CoreGraphicsScrollDriver

            _CG_DRIVER = CoreGraphicsScrollDriver()
        except Exception:  # noqa: BLE001 - no CoreGraphics (Linux CI): every probe reads as unknown
            return None
    return _CG_DRIVER


def browser_state_from_windows(app: str, windows: Sequence[CGWindow], *, pid: int = 0) -> BrowserState:
    """Windows of ONE process: `pid`, else the process owning the topmost window of `app` (17176: mbp runs three
    Chrome processes, a windowless one and two T3 instances; counting by name mixed them into the QA counts)."""
    named = [w for w in windows if w.owner.lower() == app.lower()]
    if named and not pid:
        pid = named[0].pid
    mine = [w for w in named if not pid or not w.pid or w.pid == pid]
    return BrowserState(
        windows=len(mine),
        tabs=_WINDOW_APPS_NO_TABS,
        front_id=str(mine[0].wid) if mine else "",
        ids=tuple(str(w.wid) for w in mine),
    )


class _ObjC:
    """Minimal Objective-C runtime bridge over ctypes for NSWorkspace desktop pictures (no PyObjC, no TCC)."""

    def __init__(self) -> None:
        import ctypes

        self.c = ctypes
        self.objc = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
        ctypes.CDLL("/System/Library/Frameworks/AppKit.framework/AppKit")
        self.objc.objc_getClass.restype = ctypes.c_void_p
        self.objc.objc_getClass.argtypes = [ctypes.c_char_p]
        self.objc.sel_registerName.restype = ctypes.c_void_p
        self.objc.sel_registerName.argtypes = [ctypes.c_char_p]
        self._send = self.objc.objc_msgSend

    def send(self, obj: Any, sel: str, *args: Any, restype: Any = None, argtypes: Sequence[Any] = ()) -> Any:
        c = self.c
        self._send.restype = restype if restype is not None else c.c_void_p
        self._send.argtypes = [c.c_void_p, c.c_void_p, *argtypes]
        return self._send(obj, self.objc.sel_registerName(sel.encode()), *args)

    def cls(self, name: str) -> Any:
        return self.objc.objc_getClass(name.encode())

    def nsstring(self, text: str) -> Any:
        return self.send(self.cls("NSString"), "stringWithUTF8String:", text.encode(), argtypes=[self.c.c_char_p])

    def screens(self) -> list[Any]:
        arr = self.send(self.cls("NSScreen"), "screens")
        n = int(self.send(arr, "count", restype=self.c.c_ulong) or 0)
        return [self.send(arr, "objectAtIndex:", i, argtypes=[self.c.c_ulong]) for i in range(n)]

    def desktop_paths(self) -> list[str]:
        ws = self.send(self.cls("NSWorkspace"), "sharedWorkspace")
        out = []
        for scr in self.screens():
            url = self.send(ws, "desktopImageURLForScreen:", scr, argtypes=[self.c.c_void_p])
            path = self.send(url, "path") if url else None
            raw = self.send(path, "UTF8String", restype=self.c.c_char_p) if path else None
            out.append(raw.decode("utf-8", "ignore") if raw else "")
        return out

    def set_desktop(self, path: str) -> bool:
        c = self.c
        ws = self.send(self.cls("NSWorkspace"), "sharedWorkspace")
        url = self.send(self.cls("NSURL"), "fileURLWithPath:", self.nsstring(path), argtypes=[c.c_void_p])
        opts = self.send(self.cls("NSDictionary"), "dictionary")
        ok = True
        for scr in self.screens():
            err = c.c_void_p(0)
            res = self.send(
                ws, "setDesktopImageURL:forScreen:options:error:", url, scr, opts, c.byref(err),
                restype=c.c_bool, argtypes=[c.c_void_p, c.c_void_p, c.c_void_p, c.c_void_p],
            )
            ok = ok and bool(res)
        return ok


_AX_ERR_NO_VALUE = -25212


_WALL_BACKUP_PLIST = "conversation-wallpaper-Index.plist"
_WALL_BACKUP_JSON = "conversation-wallpaper.json"


def _write_private_file(path: pathlib.Path, data: bytes) -> None:
    if path.is_symlink():
        raise OSError(f"Refusing symlink backup target: {path}")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, data)
    finally:
        os.close(fd)
    os.chmod(path, 0o600)


def save_wallpaper_backup(root: pathlib.Path, plist: bytes | None, paths: Sequence[str]) -> None:
    """Persist the user's wallpaper before Bip's first change (next to wallpaper_manager's backup); best effort."""
    try:
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(root, 0o700)
        if plist is not None:
            _write_private_file(root / _WALL_BACKUP_PLIST, plist)
        payload = json.dumps({"paths": [str(x) for x in paths], "plist": plist is not None}).encode("utf-8")
        _write_private_file(root / _WALL_BACKUP_JSON, payload)
    except OSError:
        pass


def load_wallpaper_backup(root: pathlib.Path) -> tuple[bytes | None, list[str]]:
    try:
        meta = json.loads((root / _WALL_BACKUP_JSON).read_text())
    except (OSError, ValueError):
        return None, []
    plist = None
    pf = root / _WALL_BACKUP_PLIST
    if meta.get("plist") and pf.is_file() and not pf.is_symlink():
        plist = pf.read_bytes()
    return plist, [str(x) for x in meta.get("paths", []) if x]


def clear_wallpaper_backup(root: pathlib.Path) -> None:
    for name in (_WALL_BACKUP_PLIST, _WALL_BACKUP_JSON):
        try:
            (root / name).unlink()
        except OSError:
            pass


class _AXBridge:
    """Accessibility over ctypes (the daemon has Bip.app's AX grant; no Apple Event, no TCC prompt).

    v1.0.3: kAXWindows of ONE process lists its windows in every Space, full-screen and minimized included, so
    counts, new-window ids and closes no longer depend on what CGWindowList sees on the current Space.
    """

    def __init__(self) -> None:
        c = ctypes
        ax = c.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
        cf = c.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        ax.AXUIElementCreateApplication.restype = c.c_void_p
        ax.AXUIElementCreateApplication.argtypes = [c.c_int]
        ax.AXUIElementCopyAttributeValue.restype = c.c_int32
        ax.AXUIElementCopyAttributeValue.argtypes = [c.c_void_p, c.c_void_p, c.POINTER(c.c_void_p)]
        ax.AXUIElementSetAttributeValue.restype = c.c_int32
        ax.AXUIElementSetAttributeValue.argtypes = [c.c_void_p, c.c_void_p, c.c_void_p]
        ax.AXUIElementPerformAction.restype = c.c_int32
        ax.AXUIElementPerformAction.argtypes = [c.c_void_p, c.c_void_p]
        ax.AXUIElementSetMessagingTimeout.restype = c.c_int32
        ax.AXUIElementSetMessagingTimeout.argtypes = [c.c_void_p, c.c_float]
        ax._AXUIElementGetWindow.restype = c.c_int32
        ax._AXUIElementGetWindow.argtypes = [c.c_void_p, c.POINTER(c.c_uint32)]
        ax.AXValueGetValue.restype = c.c_bool
        ax.AXValueGetValue.argtypes = [c.c_void_p, c.c_int, c.c_void_p]
        ax.AXValueCreate.restype = c.c_void_p
        ax.AXValueCreate.argtypes = [c.c_int, c.c_void_p]
        cf.CFStringCreateWithCString.restype = c.c_void_p
        cf.CFStringCreateWithCString.argtypes = [c.c_void_p, c.c_char_p, c.c_uint32]
        cf.CFStringGetCString.restype = c.c_bool
        cf.CFStringGetCString.argtypes = [c.c_void_p, c.c_char_p, c.c_long, c.c_uint32]
        cf.CFArrayGetCount.restype = c.c_long
        cf.CFArrayGetCount.argtypes = [c.c_void_p]
        cf.CFArrayGetValueAtIndex.restype = c.c_void_p
        cf.CFArrayGetValueAtIndex.argtypes = [c.c_void_p, c.c_long]
        cf.CFBooleanGetValue.restype = c.c_bool
        cf.CFBooleanGetValue.argtypes = [c.c_void_p]
        cf.CFRelease.restype = None
        cf.CFRelease.argtypes = [c.c_void_p]
        self.c, self.ax, self.cf = c, ax, cf
        self._false = c.c_void_p.in_dll(cf, "kCFBooleanFalse")
        self._strs: dict[str, Any] = {}

    def _s(self, name: str) -> Any:
        if name not in self._strs:
            self._strs[name] = self.cf.CFStringCreateWithCString(None, name.encode(), 0x08000100)
        return self._strs[name]

    def _copy(self, el: Any, attr: str) -> tuple[int, Any]:
        out = self.c.c_void_p()
        err = int(self.ax.AXUIElementCopyAttributeValue(el, self._s(attr), self.c.byref(out)))
        return err, out.value

    def _string(self, el: Any, attr: str) -> str:
        err, v = self._copy(el, attr)
        if err != 0 or not v:
            return ""
        buf = self.c.create_string_buffer(128)
        ok = self.cf.CFStringGetCString(v, buf, 128, 0x08000100)
        self.cf.CFRelease(v)
        return buf.value.decode("utf-8", "ignore") if ok else ""

    def _bool(self, el: Any, attr: str) -> bool:
        err, v = self._copy(el, attr)
        if err != 0 or not v:
            return False
        res = bool(self.cf.CFBooleanGetValue(v))
        self.cf.CFRelease(v)
        return res

    def _wid(self, el: Any) -> int:
        wid = self.c.c_uint32(0)
        return int(wid.value) if self.ax._AXUIElementGetWindow(el, self.c.byref(wid)) == 0 else 0

    def _frame(self, el: Any) -> dict[str, int] | None:
        from core.desktop_control import _CGPoint, _CGSize

        pt, sz = _CGPoint(), _CGSize()
        for attr, typ, obj in (("AXPosition", 1, pt), ("AXSize", 2, sz)):
            err, v = self._copy(el, attr)
            if err != 0 or not v:
                return None
            ok = self.ax.AXValueGetValue(v, typ, self.c.byref(obj))
            self.cf.CFRelease(v)
            if not ok:
                return None
        return {"x": int(pt.x), "y": int(pt.y), "w": int(sz.width), "h": int(sz.height)}

    def _with_windows(self, pid: int, fn: Callable[[Any, list[Any]], Any]) -> Any:
        app = self.ax.AXUIElementCreateApplication(int(pid))
        if not app:
            return None
        try:
            self.ax.AXUIElementSetMessagingTimeout(app, 0.5)
            err, arr = self._copy(app, "AXWindows")
            if err == _AX_ERR_NO_VALUE:
                return fn(app, [])
            if err != 0 or not arr:
                return None
            try:
                els = [self.cf.CFArrayGetValueAtIndex(arr, i) for i in range(min(int(self.cf.CFArrayGetCount(arr)), 200))]
                return fn(app, [e for e in els if e and self._string(e, "AXSubrole") in {"AXStandardWindow", ""}])
            finally:
                self.cf.CFRelease(arr)
        finally:
            self.cf.CFRelease(app)

    def windows(self, pid: int) -> list[dict[str, Any]] | None:
        """[{id, fullscreen, minimized, frame, focused}] of `pid`, AX order (front first); None when AX fails."""

        def _list(app: Any, els: list[Any]) -> list[dict[str, Any]]:
            err, foc = self._copy(app, "AXFocusedWindow")
            focused = 0
            if err == 0 and foc:
                focused = self._wid(foc)
                self.cf.CFRelease(foc)
            out = []
            for el in els:
                wid = self._wid(el)
                if not wid:
                    continue
                out.append({"id": str(wid), "fullscreen": self._bool(el, "AXFullScreen"),
                            "minimized": self._bool(el, "AXMinimized"), "frame": self._frame(el),
                            "focused": wid == focused})
            return out

        return self._with_windows(pid, _list)

    def _on_window(self, pid: int, wid: str, fn: Callable[[Any], Any]) -> Any:
        def _find(_app: Any, els: list[Any]) -> Any:
            for el in els:
                if str(self._wid(el)) == str(wid):
                    return fn(el)
            return None

        return self._with_windows(pid, _find)

    def exit_fullscreen(self, pid: int, wid: str) -> bool:
        return bool(self._on_window(pid, wid, lambda el: self.ax.AXUIElementSetAttributeValue(
            el, self._s("AXFullScreen"), self._false) == 0))

    def is_fullscreen(self, pid: int, wid: str) -> bool | None:
        return self._on_window(pid, wid, lambda el: self._bool(el, "AXFullScreen"))

    def set_frame(self, pid: int, wid: str, frame: Mapping[str, int]) -> bool:
        from core.desktop_control import _CGPoint, _CGSize

        def _set(el: Any) -> bool:
            ok = True
            for attr, typ, obj in (("AXPosition", 1, _CGPoint(frame["x"], frame["y"])),
                                   ("AXSize", 2, _CGSize(frame["w"], frame["h"]))):
                v = self.ax.AXValueCreate(typ, self.c.byref(obj))
                if not v:
                    return False
                ok = ok and self.ax.AXUIElementSetAttributeValue(el, self._s(attr), v) == 0
                self.cf.CFRelease(v)
            return ok

        return bool(self._on_window(pid, wid, _set))

    def focused_field(self, pid: int) -> dict[str, Any] | None:
        """{role, editable, value} of the app's focused UI element (the chat composer, a text area); None = unknown."""
        app = self.ax.AXUIElementCreateApplication(int(pid))
        if not app:
            return None
        try:
            self.ax.AXUIElementSetMessagingTimeout(app, 0.5)
            err, el = self._copy(app, "AXFocusedUIElement")
            if err != 0 or not el:
                return None
            try:
                role = self._string(el, "AXRole")
                err2, v = self._copy(el, "AXValue")
                value = ""
                if err2 == 0 and v:
                    buf = self.c.create_string_buffer(8192)
                    if self.cf.CFStringGetCString(v, buf, 8192, 0x08000100):
                        value = buf.value.decode("utf-8", "ignore")
                    self.cf.CFRelease(v)
                editable = role in {"AXTextArea", "AXTextField", "AXComboBox", "AXSearchField"}
                return {"role": role, "editable": editable, "value": value}
            finally:
                self.cf.CFRelease(el)
        finally:
            self.cf.CFRelease(app)

    def close(self, pid: int, wid: str) -> bool:
        def _press(el: Any) -> bool:
            err, btn = self._copy(el, "AXCloseButton")
            if err != 0 or not btn:
                return False
            ok = self.ax.AXUIElementPerformAction(btn, self._s("AXPress")) == 0
            self.cf.CFRelease(btn)
            return ok

        return bool(self._on_window(pid, wid, _press))


_AX: Any | None = None


def _ax_bridge() -> Any | None:
    global _AX
    if _AX is None:
        try:
            _AX = _AXBridge()
        except Exception:  # noqa: BLE001 - AX is an enhancement, never a gate: the chord path runs without it
            _AX = False
    return _AX or None


def browser_state_from_ax(wins: Sequence[Mapping[str, Any]]) -> BrowserState:
    front = next((w["id"] for w in wins if w.get("focused")), wins[0]["id"] if wins else "")
    return BrowserState(
        windows=len(wins),
        tabs=_WINDOW_APPS_NO_TABS,
        front_id=str(front),
        ids=tuple(str(w["id"]) for w in wins),
        fullscreen=tuple(str(w["id"]) for w in wins if w.get("fullscreen")),
    )


def _under_test() -> bool:
    return bool(os.environ.get("PYTEST_CURRENT_TEST"))


def _is_live_daemon(daemon: Any) -> bool:
    """True only for the production daemon (real BipNative socket probe), never for test daemons."""
    try:
        from core.desktop_control import detect_real_frontmost_app

        return getattr(daemon, "_real_front_app_fn", None) is detect_real_frontmost_app and not _under_test()
    except Exception:  # noqa: BLE001
        return False


class DaemonEffects:
    """Effects over the running daemon with ZERO Apple Events to other apps (G49: Bip.app has no Automation grant).

    Window ground truth: CGWindowList. Actions: the guarded native tools (press_keys, open_app, arrange_window,
    open_file, set_volume). Desktop picture: NSWorkspace through the ObjC runtime, exact restore from an Index.plist
    snapshot. Volume read: Standard Additions. Whatever cannot be read leaves the segment unverified, never a prompt.
    """

    def __init__(self, daemon: Any) -> None:
        self.d = daemon
        self.turn_id = ""
        self._step = 0
        self.live = _is_live_daemon(daemon)
        self._pin_app = ""
        self._pin_pid = 0
        self._wall_prev: list[str] = []
        self._wall_plist: bytes | None = None
        self.timers: list[tuple[str, float, float]] = []  # (timer_id, started monotonic, duration s) Bip started
        self._objc: _ObjC | None = None

    async def front_app(self) -> str:
        fn = getattr(self.d, "_real_front_app_fn", None)
        if fn is None:
            return str(getattr(self.d._context, "front_app", "") or "")
        try:
            name, _rect = await asyncio.to_thread(fn)
            return str(name or "")
        except Exception:  # noqa: BLE001 - unknown front app reads as ""
            return ""

    async def tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        d = self.d
        self._step += 1
        try:
            from core.security import SafetyTier

            validation, decision = d.firewall.check_tool_call(
                name,
                dict(args),
                active_app=d._context.front_app,
                window_title=d._context.window_title,
                screen_elements=d._context.screen_elements,
                turn_id=self.turn_id,
                enforce_snapshot_refs=False,
            )
            if not validation.ok or decision.tier == SafetyTier.BLOCKED:
                return {"ok": False, "status": "denied", "detail": decision.reason}
            if decision.tier == SafetyTier.CONFIRM_REQUIRED:
                return {"ok": False, "status": "needs_confirm", "detail": decision.reason}
        except Exception as exc:  # noqa: BLE001 - a broken firewall denies
            return {"ok": False, "status": "denied", "detail": f"firewall: {exc}"}
        t0 = time.perf_counter()
        res = await d._execute_tool(self.turn_id, name, dict(args), step=self._step)
        try:
            await d.ipc.broadcast(
                d._build_tool_event(
                    turn_id=self.turn_id,
                    step=self._step,
                    tool=name,
                    args=dict(args),
                    target_rect=res.get("target_rect"),
                    status="ok" if res.get("ok", True) else "error",
                    ms=round((time.perf_counter() - t0) * 1000.0, 2),
                    detail=str(res.get("detail", "")),
                )
            )
        except Exception as exc:  # noqa: BLE001 - the overlay cue is best effort
            self.d._log(f"[conversation] tool_event broadcast failed: {exc}")
        return res

    async def _windows(self) -> list[CGWindow]:
        try:
            return await asyncio.to_thread(list_cg_windows)
        except Exception:  # noqa: BLE001 - unreadable reads as no ground truth
            return []

    async def browser_state(self, app: str) -> BrowserState | None:
        if app not in _BROWSERS:
            return None
        if _cg_driver() is None:
            return None
        wins = await self._windows()
        if self._pin_app != app:
            self._pin_app, self._pin_pid = app, 0
        if not self._pin_pid:
            # Pin the process the chord goes to: the frontmost app when it is `app`, else the owner of `app`'s
            # topmost on-screen window; later probes in this utterance keep counting that same process.
            self._pin_pid = await self._front_pid(app)
            if not self._pin_pid:
                named = [w for w in wins if w.owner.lower() == app.lower()]
                self._pin_pid = named[0].pid if named else 0
        ax = _ax_bridge() if self.live else None
        if ax is not None and self._pin_pid:
            try:
                ax_wins = await asyncio.to_thread(ax.windows, self._pin_pid)
            except Exception:  # noqa: BLE001 - AX timeout / broken bridge: the CGWindowList count below
                ax_wins = None
            if ax_wins is not None:  # v1.0.3: every Space, full screen and minimized included
                return browser_state_from_ax(ax_wins)
        return browser_state_from_windows(app, wins, pid=self._pin_pid)

    async def _front_pid(self, app: str) -> int:
        def _probe() -> int:
            try:
                o = self._objc or _ObjC()
                self._objc = o
                ws = o.send(o.cls("NSWorkspace"), "sharedWorkspace")
                fa = o.send(ws, "frontmostApplication")
                if not fa:
                    return 0
                name = o.send(o.send(fa, "localizedName"), "UTF8String", restype=o.c.c_char_p) or b""
                if name.decode("utf-8", "ignore").lower() != app.lower():
                    return 0
                return int(o.send(fa, "processIdentifier", restype=o.c.c_int) or 0)
            except Exception:  # noqa: BLE001 - fall back to the CG owner pid
                return 0

        return await asyncio.to_thread(_probe) if self.live else 0

    def _cascade_frame(self, index: int) -> dict[str, int]:
        drv = _cg_driver()
        x0, y0, sw, sh = drv.get_main_display_bounds() if drv is not None else (0.0, 0.0, 1440.0, 900.0)
        w, h = int(sw * 0.6), int(sh * 0.6)
        off = 30 * (index % 8)
        return {"x": int(x0 + sw * 0.12) + off, "y": int(y0 + sh * 0.12) + off, "w": w, "h": h}

    async def normalize_window(self, app: str, window_id: str, index: int = 0) -> bool:
        try:
            return await self._normalize_window(app, window_id, index)
        except Exception:  # noqa: BLE001 - the window stays as macOS made it; the chord already worked
            return False

    async def _normalize_window(self, app: str, window_id: str, index: int = 0) -> bool:
        """v1.0.3: a window Bip created in native full screen leaves it and gets a normal ~60% cascaded frame.

        Only ever called for ids Bip itself just created; the user's own windows are never touched.
        """
        ax = _ax_bridge() if self.live else None
        if ax is None or not self._pin_pid:
            return False
        pid = self._pin_pid
        if not await asyncio.to_thread(ax.exit_fullscreen, pid, window_id):
            return False

        async def _out() -> bool:
            return (await asyncio.to_thread(ax.is_fullscreen, pid, window_id)) is False

        if not await wait_for(_out, 2.0):
            return False
        frame = self._cascade_frame(index)

        async def _framed() -> bool:
            # The exit animation may override an early frame: set it until it sticks.
            await asyncio.to_thread(ax.set_frame, pid, window_id, frame)
            wins = await asyncio.to_thread(ax.windows, pid) or []
            cur = next((w.get("frame") for w in wins if w["id"] == window_id), None)
            return bool(cur) and abs(cur["w"] - frame["w"]) <= 4 and abs(cur["h"] - frame["h"]) <= 4

        return await wait_for(_framed, 1.5, poll=0.1)

    async def close_window(self, app: str, window_id: str) -> bool:
        """Close one window by id through its AX close button (works in any Space, full screen included)."""
        ax = _ax_bridge() if self.live else None
        if ax is None or not self._pin_pid:
            return False
        try:
            return bool(await asyncio.to_thread(ax.close, self._pin_pid, window_id))
        except Exception:  # noqa: BLE001 - the caller falls back to the chord
            return False

    def unpin(self) -> None:
        self._pin_app, self._pin_pid = "", 0

    async def raise_window(self, app: str, window_id: str) -> bool:
        """Bring one of `app`'s windows to the front with the system's cmd+` window cycle (a native chord)."""
        for _ in range(8):
            st = await self.browser_state(app)
            if st is None or window_id not in st.ids:
                return False
            if st.front_id == window_id:
                return True
            before = st.front_id
            await self.tool("press_keys", {"keys": "cmd+`"})

            async def _cycled(b: str = before) -> bool:
                s2 = await self.browser_state(app)
                return s2 is not None and s2.front_id != b

            await wait_for(_cycled, CAP_KEYS)
        st = await self.browser_state(app)
        return st is not None and st.front_id == window_id

    async def running_apps(self) -> list[str]:
        from core.desktop_control import list_running_user_apps

        try:
            return list(await asyncio.to_thread(list_running_user_apps))
        except Exception:  # noqa: BLE001
            return []

    def note_timer(self, event: Mapping[str, Any]) -> None:
        """Learn Bip's own HUD timers from the timer_update events the daemon broadcasts."""
        tid = str(event.get("timer_id", ""))
        state = str(event.get("state", ""))
        if not tid:
            return
        self.timers = [t for t in self.timers if t[0] != tid]
        if state == "running":
            self.timers.append((tid, time.monotonic(), float(event.get("remaining_sec", 0) or 0)))

    async def cancel_timers(self, *, every: bool) -> int:
        now = time.monotonic()
        live = [t for t in self.timers if now - t[1] < t[2] + 2.0]
        targets = live if every else live[-1:]
        for tid, _t, _dur in targets:
            await self.d.ipc.broadcast({"type": "timer_update", "timer_id": tid, "label": "Timer", "remaining_sec": 0, "state": "cancelled"})
        done = {t[0] for t in targets}
        self.timers = [t for t in live if t[0] not in done]
        return len(targets)

    async def focused_field(self, app: str) -> dict[str, Any] | None:
        ax = _ax_bridge() if self.live else None
        pid = await self._front_pid(app) if ax is not None else 0
        if ax is None or not pid:
            return None
        try:
            return await asyncio.to_thread(ax.focused_field, pid)
        except Exception:  # noqa: BLE001 - unknown field: send presses Return unverified
            return None

    async def latest_screenshot(self) -> str:
        """The newest screenshot file (Desktop, Pictures/Screenshots, Bip's own folder); '' when none."""

        def _scan() -> str:
            home = pathlib.Path.home()
            best: tuple[float, str] = (0.0, "")
            for root in (home / "Desktop", home / "Pictures" / "Screenshots", home / "Pictures" / "Bip"):
                try:
                    for f in root.iterdir():
                        n = f.name.lower()
                        if n.startswith(("screenshot", "screen shot", "bip-screenshot", "bip_screenshot")) and n.endswith((".png", ".jpg", ".jpeg")):
                            mt = f.stat().st_mtime
                            if mt > best[0]:
                                best = (mt, str(f))
                except OSError:
                    continue
            return best[1]

        return await asyncio.to_thread(_scan)

    def remember_image(self, path: str) -> None:
        """CHAIN-P: Bip's screenshots join the one current-image memory (wallpaper_manager last_photo.json)."""
        wm = getattr(self.d, "wallpaper_manager", None)
        if wm is not None and hasattr(wm, "save_last_photo"):
            wm.save_last_photo(path)

    def last_image(self) -> tuple[str, float] | None:
        wm = getattr(self.d, "wallpaper_manager", None)
        if wm is None or not hasattr(wm, "load_last_photo"):
            return None
        path = wm.load_last_photo()
        if path is None:
            return None
        data = wm._read_json_file(wm.last_photo_state_path) or {}
        return str(path), float(data.get("saved_at", 0.0) or 0.0)

    def _wall_backup_dir(self) -> pathlib.Path:
        wm = getattr(self.d, "wallpaper_manager", None)
        root = getattr(wm, "state_dir", None) if wm is not None else None
        return pathlib.Path(root) if root else pathlib.Path.home() / "Library" / "Caches" / "Bip"

    async def has_wallpaper_backup(self) -> bool:
        if self._wall_prev or self._wall_plist is not None:
            return True
        plist, prev = load_wallpaper_backup(self._wall_backup_dir())
        return plist is not None or bool(prev)

    async def take_screenshot(self) -> str:
        from core.desktop_control import detect_desktop_intent, execute_desktop_intent

        d = self.d
        intent = detect_desktop_intent("take a screenshot", episodic=d.episodic, front_app="", active_url="")
        if intent is None:
            return ""
        try:
            res = await execute_desktop_intent(
                intent,
                episodic=d.episodic,
                execute_tool_fn=self.tool,
                front_app=d._context.front_app,
                window_title=d._context.window_title,
                active_url=d._context.active_url,
                window_frame=d._context.window_rect,
                **d._desktop_control_opts,
            )
        except Exception as exc:  # noqa: BLE001 - fall back below
            res = {"ok": False, "detail": f"{type(exc).__name__}: {exc}"}
        path = str(res.get("path", "") or "") if res.get("ok") else ""
        if path:
            return path
        d._log(f"[conversation] desktop_control screenshot failed ({res.get('detail', '')}); direct screencapture")
        return await asyncio.to_thread(self._screencapture_direct)

    def _screencapture_direct(self) -> str:
        """Fallback: the same `/usr/sbin/screencapture -x` the legacy route runs, into ~/Desktop."""
        import datetime

        if not self.live or _under_test():
            return ""
        desk = pathlib.Path.home() / "Desktop"
        stamp = datetime.datetime.now().strftime("%Y-%m-%d at %H.%M.%S")
        out = desk / f"Screenshot {stamp}.png"
        n = 2
        while out.exists():
            out = desk / f"Screenshot {stamp} ({n}).png"
            n += 1
        try:
            proc = subprocess.run(["/usr/sbin/screencapture", "-x", str(out)], capture_output=True, timeout=6.0, check=False)
        except (OSError, subprocess.SubprocessError) as exc:
            self.d._log(f"[conversation] screencapture failed: {exc}")
            return ""
        if proc.returncode != 0 or not out.is_file():
            self.d._log(f"[conversation] screencapture rc={proc.returncode}")
            return ""
        try:
            self.d.episodic.record_created_file(str(out), kind="screenshot")
        except Exception as exc:  # noqa: BLE001
            self.d._log(f"[conversation] episodic record failed: {exc}")
        return str(out)

    async def file_exists(self, path: str) -> bool:
        return pathlib.Path(path).is_file()

    async def desktop(self, phrase: str) -> dict[str, Any] | None:
        """Run a deterministic desktop_control intent (smart scroll etc.) through the guarded tool path."""
        from core.desktop_control import detect_desktop_intent, execute_desktop_intent

        d = self.d
        front = await self.front_app()
        intent = detect_desktop_intent(phrase, episodic=d.episodic, front_app=front, active_url=d._context.active_url)
        if intent is None:
            return None
        return dict(
            await execute_desktop_intent(
                intent,
                episodic=d.episodic,
                execute_tool_fn=self.tool,
                front_app=front,
                window_title=d._context.window_title,
                active_url=d._context.active_url,
                window_frame=d._context.window_rect,
                **d._desktop_control_opts,
            )
        )

    def _index_plist(self) -> pathlib.Path:
        return pathlib.Path(self.d.wallpaper_manager._macos_wallpaper_index_plist)

    def _set_wallpaper_sync(self, path: str) -> dict[str, Any]:
        from core.camera_and_wallpaper import validate_image_path

        if not self.live or _under_test():
            return {"ok": False, "error": "not a live daemon: the real desktop picture is never touched"}
        safe = validate_image_path(path, allowed_roots=self.d.wallpaper_manager.allowed_roots)
        if self._objc is None:
            self._objc = _ObjC()
        if not self._wall_prev and self._wall_plist is None:
            # A backup from before a daemon restart wins: it holds the user's own wallpaper, not Bip's last one.
            self._wall_plist, self._wall_prev = load_wallpaper_backup(self._wall_backup_dir())
        if not self._wall_prev and self._wall_plist is None:
            self._wall_prev = self._objc.desktop_paths()
            plist = self._index_plist()
            if plist.is_file() and not plist.is_symlink():
                self._wall_plist = plist.read_bytes()
            save_wallpaper_backup(self._wall_backup_dir(), self._wall_plist, self._wall_prev)
        ok = self._objc.set_desktop(str(safe))
        return {"ok": ok, "image_path": str(safe), "previous_wallpapers": list(self._wall_prev)}

    def _restore_wallpaper_sync(self) -> dict[str, Any]:
        if not self.live or _under_test():
            return {"ok": False, "error": "not a live daemon: the real desktop picture is never touched"}
        if not self._wall_prev and self._wall_plist is None:
            self._wall_plist, self._wall_prev = load_wallpaper_backup(self._wall_backup_dir())  # survives a restart
        if not self._wall_prev and self._wall_plist is None:
            wm = getattr(self.d, "wallpaper_manager", None)
            if wm is not None:  # the legacy route's own backup (previous_wallpaper.json)
                return dict(wm.restore_wallpaper())
            return {"ok": False, "error": "No saved wallpaper to restore"}
        clear_wallpaper_backup(self._wall_backup_dir())
        if self._wall_plist is not None:
            plist = self._index_plist()
            if not plist.is_symlink():
                plist.write_bytes(self._wall_plist)
                self.d.wallpaper_manager._reload_wallpaper_agent()
                self._wall_plist = None
                self._wall_prev = []
                return {"ok": True, "restored": [str(plist)]}
        if self._objc is None:
            self._objc = _ObjC()
        prev = next((p for p in self._wall_prev if p), "")
        ok = bool(prev) and self._objc.set_desktop(prev)
        self._wall_prev = []
        return {"ok": ok, "restored": [prev] if ok else []}

    async def set_wallpaper(self, path: str) -> dict[str, Any]:
        try:
            return await asyncio.to_thread(self._set_wallpaper_sync, path)
        except Exception as exc:  # noqa: BLE001 - reported as a failure line
            return {"ok": False, "error": str(exc)}

    async def restore_wallpaper(self) -> dict[str, Any]:
        try:
            return await asyncio.to_thread(self._restore_wallpaper_sync)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)}

    async def volume(self) -> tuple[int, bool] | None:
        rc, out = await asyncio.to_thread(_osascript, _VOLUME_AS)
        if rc != 0 or "|" not in out:
            return None
        level, muted = out.split("|", 1)
        try:
            return int(level), muted.strip().lower() == "true"
        except ValueError:
            return None

    async def window_count(self, app: str) -> int | None:
        if _cg_driver() is None:
            return None
        return sum(1 for w in await self._windows() if w.owner.lower() == app.lower())

    async def active_app(self) -> str:
        """The app that really owns keyboard focus (lsappinfo front), Bip's own panels included; diagnosis only."""

        def _probe() -> str:
            try:
                r1 = subprocess.run(["/usr/bin/lsappinfo", "front"], capture_output=True, text=True, timeout=1.0, check=False)
                asn = (r1.stdout or "").strip().splitlines()[0] if r1.stdout else ""
                if not asn:
                    return ""
                r2 = subprocess.run(["/usr/bin/lsappinfo", "info", "-only", "name", asn], capture_output=True, text=True, timeout=1.0, check=False)
                m = re.search(r'"(?:LSDisplayName|name)"\s*=\s*"([^"]+)"', r2.stdout or "")
                return m.group(1) if m else ""
            except (OSError, subprocess.SubprocessError, IndexError):
                return ""

        return await asyncio.to_thread(_probe)

    async def window_frame(self, app: str) -> dict[str, Any] | None:
        for w in await self._windows():
            if w.owner.lower() == app.lower():
                return {"x": w.x, "y": w.y, "w": w.w, "h": w.h}
        return None


def install(daemon: Any) -> ConversationLane:
    """Attach the lane to a BipDaemon: quiet gate on `_speak_line`, answer cards and turn traces; returns the lane."""
    effects = DaemonEffects(daemon)

    def _resolve_app(name: str) -> str | None:
        try:
            by_name = getattr(daemon.entity_resolver, "resolve_app_name", None)  # v1.0.4: live mishearings ('swag')
            m = by_name(name) if by_name is not None else daemon.entity_resolver.match_entity(name, categories=("app",))
        except Exception:
            return None
        if m is None:
            return None
        return str(m.resolved) if float(getattr(m, "score", 0.0)) >= 90.0 else None

    def _fuzzy_app(name: str) -> str | None:
        try:
            by_name = getattr(daemon.entity_resolver, "resolve_app_name", None)
            m = by_name(name) if by_name is not None else daemon.entity_resolver.match_entity(name, categories=("app",))
        except Exception:  # noqa: BLE001
            return None
        return str(m.resolved) if m is not None else None

    def _looks_like_app(name: str) -> bool:
        """Any fuzzy app match at the resolver's own threshold ('nodes' ~ Notes): leave it to typo recovery."""
        try:
            return daemon.entity_resolver.match_entity(name, categories=("app",)) is not None
        except Exception:  # noqa: BLE001
            return False

    async def _fallback(text: str) -> dict[str, Any]:
        if daemon.native_client is not None:
            try:
                await daemon.refresh_context(timeout=1.2)
            except Exception:
                pass
        return await daemon._run_text_turn_unlocked(text)

    orig_speak = daemon._speak_line
    lane = ConversationLane(
        effects,
        fallback=_fallback,
        speak=orig_speak,
        record_trace=daemon.trace.record,
        resolve_app=_resolve_app,
        looks_like_app=_looks_like_app,
        fuzzy_app=_fuzzy_app,
        log=getattr(daemon, "_log", None),
        on_start=lambda: daemon._emit_status("acting"),
        context_fn=getattr(daemon, "_build_trace_context", None),
    )

    def _latest_screenshot() -> str:
        try:
            for rec in reversed(daemon.episodic.created_files):
                if rec.get("kind") == "screenshot":
                    return str(rec.get("path", ""))
        except (AttributeError, TypeError):
            return ""
        return ""

    lane.latest_screenshot = _latest_screenshot
    # R31: a confirm_required turn has issued its pending action before it speaks the prompt.
    lane.confirm_pending = lambda: bool(getattr(daemon, "_pending_turn_meta", None))

    async def _gated_speak(text: str, *, emit_speaking: bool = True) -> float:
        line = lane.prepare_speech(text)  # v1.0.4: the single choke point for every spoken line
        if not line:
            return 0.0
        lane.note_spoken(line)
        return await orig_speak(line, emit_speaking=emit_speaking)

    orig_record = daemon.trace.record

    def _annotated_record(event_type: str, payload: Mapping[str, Any]) -> None:
        if event_type == "turn" and not payload.get("conversation_lane"):
            payload = lane.annotate_turn_trace(dict(payload))
        orig_record(event_type, payload)

    orig_broadcast = daemon.ipc.broadcast

    async def _gated_broadcast(event: Mapping[str, Any]) -> Any:
        if isinstance(event, Mapping) and event.get("type") == "timer_update" and effects is not None:
            effects.note_timer(event)
        if isinstance(event, Mapping) and event.get("type") == "answer_card" and str(event.get("source", "")) == "local":
            shown = lane.display_text(str(event.get("text", "")))
            if not shown:
                return None
            event = {**event, "text": shown}
        elif (
            isinstance(event, Mapping)
            and event.get("type") == "status"
            and event.get("say")
            and str(event.get("say")) not in lane.turn_shaped.values()  # already shaped by the speech gate
        ):
            shown = lane.display_text(str(event.get("say", "")))
            event = {**event, "say": shown} if shown else {k: v for k, v in event.items() if k != "say"}
        return await orig_broadcast(event)

    lane._speak = orig_speak
    daemon._speak_line = _gated_speak
    daemon.trace.record = _annotated_record
    daemon.ipc.broadcast = _gated_broadcast
    lane.effects = effects  # type: ignore[attr-defined]

    def _quick_state() -> Any:
        from core import quick_ops as _qo

        return _qo.get_state(daemon)

    lane.quick_state = _quick_state
    return lane


def try_abort(lane: ConversationLane, command_text: str) -> dict[str, Any] | None:
    """Called BEFORE the turn lock: a stop word aborts a running chain at once instead of queueing behind it."""
    if not lane.running or not is_stop_command(command_text):
        return None
    lane.abort()
    return {"turn_id": f"t_{uuid.uuid4().hex[:8]}", "status": "aborted", "tools": [], "speech_reason": "none",
            "bytes_uploaded": 0, "redacted_pii_boxes": 0}


async def handle_turn(daemon: Any, lane: ConversationLane, command_text: str, *, stt_ms: float = 0.0) -> dict[str, Any] | None:
    """The daemon's turn-entry hook: run the lane, or return None so the existing path runs (with the gate armed)."""
    lane.begin_turn(command_text)
    effects = getattr(lane, "effects", None)
    if effects is not None:
        effects.turn_id = f"t_{uuid.uuid4().hex[:8]}"
        effects._step = 0
    out = await lane.handle(command_text, stt_ms=stt_ms)
    if out is None:
        return None
    if out.get("grammar_segments"):
        lane._mark_quick_ops_stale()
    await lane.speak_result(out)
    latency = {
        "type": "latency",
        "turn_id": out["turn_id"],
        "model": None,
        "offline": bool(getattr(getattr(daemon, "breaker", None), "offline", True)),
        "ax_ms": 0.0,
        "prefill_hidden_ms": 0.0,
        "stt_ms": out["stt_ms"],
        "llm_ms": 0.0,
        "exec_ms": out["total_ms"],
        "tts_ttfb_ms": 0.0,
        "total_post_release_ms": round(out["total_ms"] + out["stt_ms"], 1),
        "redacted_pii_boxes": 0,
        "conversation_lane": True,
        "model_calls": out["model_calls"],
    }
    out["latency"] = latency
    try:
        await daemon.ipc.broadcast(latency)  # G60: clients wait for this event to end the turn
    except Exception as exc:  # noqa: BLE001
        lane._log(f"[conversation] latency broadcast failed: {exc}")
    try:
        await daemon._emit_status("wake_armed" if daemon.wake_engine.enabled else "idle")
    except Exception:
        pass
    return out
