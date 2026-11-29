"""Quick deterministic ops (v1.0.4, Worker F): Notes typing, new notes, folders, "try again".

`try_quick_op(utterance, context, daemon)` runs before the ui_intents routes with 0 model calls:

* Notes typing: Notes is front (or the utterance names Notes) and the user says
  "type / write (down) / enter / jot X (in notes | in the note)" or "put / add X in the note".
  The note BODY gets the text, never a list cell: a fresh, goal-ranked BipNative snapshot finds the
  editor (AXTextArea, else the editor's AXWebArea). With the selection in the notes list (or no
  body at all) cmd+n opens a new note first; an empty open note is reused instead of a new one.
  The body is read back from a second snapshot. With no content ("type something") Bip asks
  "What should I write?" and the next utterance is the text (pending state on the daemon).
* New note: "make / create / start / take a (new) note (called T) (saying B)" -> activate Notes,
  cmd+n, type T, Return, B through the UI (no osascript to Notes: it timed out at 6 s), then verify.
* Folders: "create / make a (new) folder (on the desktop | in downloads | in documents | here)
  (called X)" -> os.mkdir in the target dir ("here" = Finder's front window folder), Finder-style
  unique names ("untitled folder", "untitled folder 2"), never overwriting, name sanitised,
  verified on disk. The folder becomes "it": "open it" and "rename it to Y" (no clobber) follow.
* "try again" / "do it again" / "again": re-runs this module's last op when it was the latest turn
  this module saw; "try again, <command>" runs the command. Anything else returns None.

Returns the same turn result shape as the daemon's deterministic routes (`turn_id`, `status`,
`action`, `sub_action`, `tools`, `latency`, ...) after broadcasting tool events and the latency
event and speaking the line (failures and questions only: silent on success).
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import pathlib
import re
import subprocess
import sys
import time
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from core.security import (
    DEFAULT_ALLOWED_FILE_ROOTS,
    PERMISSION_DIALOG_ACK,
    SafetyTier,
    ScreenElement,
    SecurityFirewall,
    is_permission_dialog,
)

# ---------------------------------------------------------------- tunables (tests patch these)

HOME: pathlib.Path | None = None  # None -> Path.home()
PENDING_TTL_SEC = 60.0
RETRY_TTL_SEC = 180.0
IT_TTL_SEC = 600.0
SNAPSHOT_TIMEOUT_SEC = 1.0
SNAPSHOT_MAX_ELEMENTS = 150
NEW_NOTE_SETTLE_SEC = 0.35
ACTIVATE_POLLS = 6
ACTIVATE_POLL_SEC = 0.25
FINDER_AS_TIMEOUT_SEC = 1.5
MAX_NAME_CHARS = 120
STATE_ATTR = "_quick_ops_state"


async def _sleep(sec: float) -> None:
    await asyncio.sleep(sec)


def _home() -> pathlib.Path:
    return HOME if HOME is not None else pathlib.Path.home()


def _clock() -> float:
    return time.monotonic()


# ---------------------------------------------------------------- state


@dataclass(slots=True)
class LastOp:
    kind: str  # type | ask | note | folder | rename | open
    params: dict[str, Any]
    ok: bool
    ts: float


@dataclass(slots=True)
class QuickOpsState:
    pending_write: float | None = None  # ts of "What should I write?"
    pending_app: str = "Notes"
    last: LastOp | None = None
    stale: bool = False  # another route handled a turn after `last`
    last_folder: pathlib.Path | None = None
    last_folder_ts: float = 0.0
    history: list[dict[str, Any]] = field(default_factory=list)


_FALLBACK_STATE = QuickOpsState()


def get_state(daemon: Any) -> QuickOpsState:
    st = getattr(daemon, STATE_ATTR, None)
    if isinstance(st, QuickOpsState):
        return st
    st = QuickOpsState()
    try:
        setattr(daemon, STATE_ATTR, st)
    except (AttributeError, TypeError):
        return _FALLBACK_STATE
    return st


# ---------------------------------------------------------------- text helpers

_WS_RE = re.compile(r"\s+")
_LEAD_FILLER_RE = re.compile(
    r"^(?:(?:yeah|yes|yep|ok(?:ay)?|great|cool|nice|good|so|and|now|then|alright|all\s+right|hey\s+bip|bip|"
    r"please|um+|uh+|well|right)\b[\s,.!]*)+",
    re.IGNORECASE,
)
_POLITE_RE = re.compile(
    r"^(?:(?:can|could|would|will)\s+you\s+(?:please\s+)?|please\s+|i\s+want\s+you\s+to\s+|i'd\s+like\s+you\s+to\s+|"
    r"let'?s\s+|go\s+ahead\s+and\s+|just\s+)+",
    re.IGNORECASE,
)
_TRAIL_POLITE_RE = re.compile(r"[\s,]*(?:please|for\s+me|now|thanks|thank\s+you)\s*[.!?]*$", re.IGNORECASE)


def _clean(utterance: str) -> str:
    text = _WS_RE.sub(" ", str(utterance or "")).strip()
    text = _LEAD_FILLER_RE.sub("", text).strip()
    text = _POLITE_RE.sub("", text).strip()
    while True:
        cut = _TRAIL_POLITE_RE.sub("", text).strip()
        if cut == text:
            break
        text = cut
    return text.strip(" ,")


def _norm(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", str(text or "").lower()))


def _strip_quotes(text: str) -> str:
    t = text.strip()
    m = re.match(r'^["“\'‘](.+?)["”\'’]?$', t)
    return m.group(1).strip() if m else t


# ---------------------------------------------------------------- retry

_RETRY_RE = re.compile(
    r"^(?:try(?:\s+it|\s+that)?\s+again|do\s+(?:it|that)\s+again|again|retry|one\s+more\s+time|"
    r"once\s+more|do\s+that\s+one\s+more\s+time)\b[\s,.!:;-]*(?P<rest>.*)$",
    re.IGNORECASE,
)


# ---------------------------------------------------------------- Notes typing

_NOTES_WORDS = r"(?:the\s+|my\s+|a\s+|this\s+|that\s+)?(?:new\s+)?(?:notes?(?:\s+app)?|apple\s+notes)"
_NOTES_LOC_TAIL_RE = re.compile(rf"\s+(?:in|into|to|on|inside)\s+(?:{_NOTES_WORDS}|it|there|here)\s*$", re.IGNORECASE)
_ANY_LOC_TAIL_RE = re.compile(r"\s+(?:in|into|inside)\s+(?:the\s+)?(?P<loc>[a-z][\w.'-]*(?:\s+[a-z][\w.'-]*)?)\s*$", re.IGNORECASE)
_TYPE_VERB_RE = re.compile(
    r"^(?P<verb>type(?:\s+out)?|write(?:\s+down)?|enter|jot(?:\s+down)?|note\s+down|dictate|put|add)\b\s*(?P<rest>.*)$",
    re.IGNORECASE,
)
_EMPTY_CONTENT = frozenset(
    {"", "something", "anything", "some text", "text", "stuff", "a note", "it", "that", "this", "a message",
     "message", "some words", "something there", "something here", "a line", "words", "something else"}
)
_NOTES_UI_NOUNS = frozenset(
    {"checklist", "a checklist", "table", "a table", "tag", "a tag", "folder", "a folder", "attachment",
     "link", "a link", "photo", "a photo", "picture", "a picture", "image", "an image", "file", "a file"}
)
_KNOWN_APPS = frozenset(
    {"slack", "telegram", "whatsapp", "messages", "mail", "chrome", "google chrome", "safari", "finder",
     "terminal", "spotify", "keynote", "pages", "numbers", "discord", "zoom", "teams", "word", "excel",
     "calendar", "reminders", "settings", "system settings", "textedit", "xcode", "cursor", "code",
     "notion", "obsidian", "arc", "firefox", "the browser", "browser", "youtube", "google", "gmail",
     "search", "the search", "the search bar", "search bar", "address bar", "the address bar", "terminal window"}
)


@dataclass(slots=True)
class TypeIntent:
    text: str  # "" -> ask
    names_notes: bool


def _is_other_app(loc: str, daemon: Any) -> bool:
    key = _norm(loc)
    if not key or re.fullmatch(r"(?:the\s+)?(?:new\s+)?(?:notes?|note app|notes app|apple notes)", key):
        return False
    if key in _KNOWN_APPS:
        return True
    resolver = getattr(daemon, "entity_resolver", None)
    match = getattr(resolver, "match_entity", None)
    if callable(match):
        try:
            hit = match(key, categories=("app",))
        except Exception:  # noqa: BLE001
            return False
        if hit is not None:
            name = str(getattr(hit, "canonical", "") or getattr(hit, "name", "") or getattr(hit, "value", "") or hit)
            return "notes" not in name.lower()
    return False


def parse_type(utterance: str, daemon: Any = None) -> TypeIntent | None:
    text = _clean(utterance)
    m = _TYPE_VERB_RE.match(text)
    if m is None:
        return None
    verb = m.group("verb").lower()
    rest = m.group("rest").strip()
    names_notes = bool(re.search(r"\bnotes?\b", rest, re.IGNORECASE))
    # "type in slack", "type in notes", "type something in"
    only_loc = re.fullmatch(r"(?:in|into|on|to|inside)\s+(?P<loc>.+)", rest, re.IGNORECASE)
    if only_loc:
        loc = only_loc.group("loc")
        if _NOTES_LOC_TAIL_RE.search(" in " + loc) or re.fullmatch(_NOTES_WORDS, loc.strip(), re.IGNORECASE):
            return TypeIntent(text="", names_notes=True)
        if rest.lower().startswith("in ") and verb.startswith("type") and not _is_other_app(loc, daemon):
            rest = loc  # "type in hello world": "type in" is the verb
        else:
            return None
    has_loc = False
    cut = _NOTES_LOC_TAIL_RE.sub("", rest)
    if cut != rest:
        has_loc = True
        rest = cut.strip()
    else:
        other = _ANY_LOC_TAIL_RE.search(rest)
        if other and _is_other_app(other.group("loc"), daemon):
            return None
    rest = re.sub(r"\s+(?:in|into|there|here)$", "", rest, flags=re.IGNORECASE).strip()
    rest = re.sub(r"^(?:that\s+says|saying|the\s+text|the\s+words?)\s+", "", rest, flags=re.IGNORECASE)
    rest = _strip_quotes(rest.strip(" ,:"))
    if verb in {"put", "add"} and not has_loc:
        return None  # "add a checklist": a Notes UI command, not text
    if verb in {"put", "add"} and _norm(rest) in {_norm(n) for n in _NOTES_UI_NOUNS}:
        return None
    if re.match(r"^(?:a\s+|an\s+)?(?:new\s+)?(?:folder|reminder|event|note|tab|window)\b", rest, re.IGNORECASE) and verb in {
        "put", "add", "write", "write down"
    } and not has_loc:
        return None
    body = rest
    if _norm(body) in _EMPTY_CONTENT or re.fullmatch(r"(?:something|anything)(?:\s+(?:in|into|there|here|nice|for me))*", body, re.IGNORECASE):
        body = ""
    elif body.endswith(".") and not body.endswith(".."):
        body = body[:-1]
    return TypeIntent(text=body, names_notes=names_notes or has_loc)


# ---------------------------------------------------------------- new note

_NEW_NOTE_RE = re.compile(
    r"^(?:make|create|start|add|take|write|begin)\s+(?:me\s+)?(?:a\s+|an\s+|another\s+)?(?:new\s+)?note"
    r"(?:\s+(?:in|on)\s+(?:the\s+)?notes(?:\s+app)?)?"
    r"(?:\s*[:,]?\s*(?:called|named|titled|with\s+(?:the\s+)?title)\s+(?P<title>.+?))?"
    r"(?:\s*[:,]?\s*(?:saying|that\s+says|which\s+says|with\s+(?:the\s+)?(?:text|body)|about|:)\s*(?P<body>.+))?\s*$",
    re.IGNORECASE,
)
_NEW_NOTE_BARE_RE = re.compile(r"^new\s+note(?:\s+(?:called|named|titled)\s+(?P<title>.+))?$", re.IGNORECASE)


@dataclass(slots=True)
class NoteIntent:
    title: str
    body: str


def parse_new_note(utterance: str) -> NoteIntent | None:
    text = _clean(utterance)
    m = _NEW_NOTE_RE.match(text) or _NEW_NOTE_BARE_RE.match(text)
    if m is None:
        return None
    title = _strip_quotes((m.groupdict().get("title") or "").strip(" .,"))
    body = _strip_quotes((m.groupdict().get("body") or "").strip(" ,"))
    if body.endswith(".") and not body.endswith(".."):
        body = body[:-1]
    return NoteIntent(title=title, body=body)


# ---------------------------------------------------------------- folders

_FOLDER_LOCS = {
    "desktop": "Desktop",
    "the desktop": "Desktop",
    "my desktop": "Desktop",
    "downloads": "Downloads",
    "the downloads": "Downloads",
    "my downloads": "Downloads",
    "downloads folder": "Downloads",
    "the downloads folder": "Downloads",
    "documents": "Documents",
    "my documents": "Documents",
    "the documents": "Documents",
    "documents folder": "Documents",
    "the documents folder": "Documents",
    "home": "",
    "my home folder": "",
    "home folder": "",
    "the home folder": "",
    "here": "@here",
    "this folder": "@here",
    "the current folder": "@here",
    "this window": "@here",
    "the finder": "@here",
    "finder": "@here",
}
_LOC_ALT = "|".join(sorted((re.escape(k) for k in _FOLDER_LOCS), key=len, reverse=True))
_CREATE_FOLDER_RE = re.compile(
    r"^(?:(?:create|make|add)\s+(?:me\s+)?(?:a\s+|an\s+|another\s+)?(?:new\s+)?|new\s+)folder\b(?P<rest>.*)$",
    re.IGNORECASE,
)
_FOLDER_LOC_RE = re.compile(rf"\s*\b(?:on|in|at|to|inside|into)\s+(?P<loc>{_LOC_ALT})\b|\s+(?P<here>here)\b", re.IGNORECASE)
_FOLDER_NAME_RE = re.compile(r"\s*\b(?:called|named|titled|with\s+the\s+name|name\s+it)\s+(?P<name>.+)$", re.IGNORECASE)
_RENAME_RE = re.compile(
    r"^(?:rename|call|name|retitle)\s+(?P<obj>it|that|this|the\s+(?:new\s+)?folder|that\s+folder|this\s+folder)\s+"
    r"(?:to\s+|as\s+|into\s+)?(?P<name>.+)$",
    re.IGNORECASE,
)
_OPEN_IT_RE = re.compile(
    r"^(?:open|show(?:\s+me)?|reveal)\s+(?P<obj>it|that|the\s+(?:new\s+)?folder|that\s+folder|this\s+folder)"
    r"(?:\s+(?:up|in\s+finder))?$",
    re.IGNORECASE,
)


@dataclass(slots=True)
class FolderIntent:
    loc: str  # "Desktop" | "Downloads" | "Documents" | "" (home) | "@here" | "@default"
    name: str


def parse_create_folder(utterance: str) -> FolderIntent | None:
    text = _clean(utterance)
    m = _CREATE_FOLDER_RE.match(text)
    if m is None:
        return None
    rest = m.group("rest")
    loc = "@default"
    lm = _FOLDER_LOC_RE.search(rest)
    if lm:
        key = (lm.group("loc") or lm.group("here") or "").lower()
        loc = _FOLDER_LOCS.get(_WS_RE.sub(" ", key), "@default")
        rest = (rest[: lm.start()] + " " + rest[lm.end():]).strip()
    name = ""
    nm = _FOLDER_NAME_RE.search(" " + rest)
    if nm:
        name = nm.group("name")
    elif rest.strip() and not re.fullmatch(r"[\s,.!?]*", rest):
        return None  # "make a folder of photos": not ours
    return FolderIntent(loc=loc, name=_strip_quotes(name.strip(" .,!?")))


_BAD_NAME_CHARS_RE = re.compile(r"[/:\x00-\x1f\x7f]")


def sanitize_name(raw: str, default: str = "untitled folder") -> str:
    name = _BAD_NAME_CHARS_RE.sub(" ", str(raw or ""))
    name = _WS_RE.sub(" ", name).strip().lstrip(".").strip()
    name = name[:MAX_NAME_CHARS].strip()
    if not name or name in {".", ".."}:
        return default
    return name


def make_unique_dir(parent: pathlib.Path, name: str) -> pathlib.Path:
    """Create `parent/name` (Finder style "name 2", "name 3" on collision); never overwrites."""
    for i in range(1, 1000):
        candidate = parent / (name if i == 1 else f"{name} {i}")
        try:
            os.mkdir(candidate)
        except FileExistsError:
            continue
        return candidate
    raise FileExistsError(f"no free name for {name}")


# ---------------------------------------------------------------- pending answer

_COMMAND_HEAD_RE = re.compile(
    r"^(?:open|close|quit|launch|start|switch|go|show|hide|search|find|look|play|pause|stop|resume|skip|scroll|"
    r"click|press|tap|hit|select|choose|undo|redo|create|make|delete|remove|trash|move|take|set|turn|mute|unmute|"
    r"maximize|minimize|full\s*screen|put|split|send|reply|message|call|text|email|remind|schedule|"
    r"what|which|where|who|how|why|when|is|are|do|does|did|can|could|would|will|cancel|never\s*mind|nevermind|"
    r"forget\s+it|nothing|no|nope)\b",
    re.IGNORECASE,
)
_CANCEL_RE = re.compile(r"^(?:cancel|never\s*mind|nevermind|forget\s+it|nothing|no|nope|stop)\b", re.IGNORECASE)


# ---------------------------------------------------------------- native adapter


def _ctx(context: Mapping[str, Any] | None, daemon: Any, key: str) -> Any:
    if isinstance(context, Mapping) and context.get(key) not in (None, ""):
        return context.get(key)
    dctx = getattr(daemon, "_context", None)
    return getattr(dctx, key, "") if dctx is not None else ""


async def _snapshot(daemon: Any, app: str | None, goal: str) -> dict[str, Any] | None:
    native = getattr(daemon, "native_client", None)
    if native is None:
        return None
    try:
        snap = await native.snapshot(app=app, goal=goal, max_elements=SNAPSHOT_MAX_ELEMENTS, timeout=SNAPSHOT_TIMEOUT_SEC)
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(snap, Mapping) or not snap.get("ok", True):
        return None
    return dict(snap)


def _el(e: Any, key: str, default: Any = None) -> Any:
    if isinstance(e, Mapping):
        if key == "label":
            return e.get("label", e.get("title", default))
        if key == "is_secure":
            return e.get("is_secure", e.get("secure", default))
        if key == "target_rect":
            return e.get("target_rect", e.get("rect", default))
        return e.get(key, default)
    if key == "label":
        return getattr(e, "label", getattr(e, "title", default))
    if key == "is_secure":
        return getattr(e, "is_secure", getattr(e, "secure", default))
    if key == "target_rect":
        return getattr(e, "target_rect", getattr(e, "rect", default))
    return getattr(e, key, default)


def _role(e: Any) -> str:
    return str(_el(e, "role", "") or "").strip().lower()


def _area(e: Any) -> float:
    r = _el(e, "target_rect") or {}
    try:
        return float(r.get("w", 0) or 0) * float(r.get("h", 0) or 0)
    except (AttributeError, TypeError, ValueError):
        return 0.0


_LIST_ROLES = frozenset({"axcell", "axrow", "axtable", "axoutline", "axlist"})


def find_note_body(elements: Sequence[Any]) -> Any | None:
    """The Notes editor: the focused or largest AXTextArea, else the editor's AXWebArea."""
    def ok(e: Any) -> bool:
        label = str(_el(e, "label", "") or "").lower()
        return bool(_el(e, "enabled", True)) and not bool(_el(e, "is_secure", False)) and "search" not in label

    areas = [e for e in elements if _role(e) == "axtextarea" and ok(e)]
    if not areas:
        areas = [e for e in elements if _role(e) == "axwebarea" and ok(e)]
    if not areas:
        return None
    areas.sort(key=lambda e: (bool(_el(e, "focused", False)), _area(e)), reverse=True)
    return areas[0]


def list_has_focus(elements: Sequence[Any], body: Any | None) -> bool:
    if body is not None and bool(_el(body, "focused", False)):
        return False
    return any(_role(e) in _LIST_ROLES and bool(_el(e, "focused", False)) for e in elements)


def _body_value(e: Any) -> str:
    return str(_el(e, "value", "") or "")


def text_in_elements(text: str, elements: Sequence[Any], body: Any | None = None) -> bool:
    want = _norm(text)
    if not want:
        return True
    pool = [body] if body is not None else []
    pool += list(elements)
    for e in pool:
        if e is None:
            continue
        if want in _norm(_body_value(e)) or want in _norm(str(_el(e, "label", "") or "")):
            return True
    return False


# ---------------------------------------------------------------- the turn runner


def _to_screen_elements(raw_elements: Iterable[Any] | None) -> list[ScreenElement]:
    if not raw_elements:
        return []
    out: list[ScreenElement] = []
    for item in raw_elements:
        if isinstance(item, ScreenElement):
            out.append(item)
        else:
            rect = _el(item, "target_rect")
            out.append(
                ScreenElement(
                    ref=str(_el(item, "ref", "") or ""),
                    role=str(_el(item, "role", "element") or "element"),
                    title=str(_el(item, "label", "") or ""),
                    focused=bool(_el(item, "focused", False)),
                    enabled=bool(_el(item, "enabled", True)),
                    secure=bool(_el(item, "is_secure", False)),
                    rect=dict(rect) if isinstance(rect, Mapping) else None,
                )
            )
    return out


_SAFE_TIERS = (SafetyTier.READ_ONLY, SafetyTier.REVERSIBLE)


class _Turn:
    def __init__(self, daemon: Any, utterance: str, context: Mapping[str, Any] | None, kind: str) -> None:
        self.daemon = daemon
        self.utterance = utterance
        self.context = context
        self.kind = kind
        self.turn_id = str((context or {}).get("turn_id") or f"t_{uuid.uuid4().hex[:8]}")
        self.t0 = time.perf_counter()
        self.steps: list[dict[str, Any]] = []
        self.tools: list[str] = []
        self.snapshot_id: str | None = None
        self.last_snapshot: dict[str, Any] | None = None

    def _firewall_deny(self, tool: str, call_args: dict[str, Any], status_str: str, reason: str, st: float) -> dict[str, Any]:
        ms = round((time.perf_counter() - st) * 1000.0, 2)
        self.tools.append(tool)
        self.steps.append({
            "step": len(self.steps) + 1,
            "tool": tool,
            "args": _trace_args(call_args),
            "outcome": status_str,
            "exec_ms": ms,
            "detail": reason[:200],
        })
        return {"ok": False, "status": status_str, "detail": reason, "error": reason, "_ms": ms}

    async def tool(self, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        st = time.perf_counter()
        call_args = dict(args)
        snap = self.last_snapshot or {}
        dctx = getattr(self.daemon, "_context", None)
        active_app = str(snap.get("front_app") or _ctx(self.context, self.daemon, "front_app") or "")
        window_title = str(snap.get("window_title") or _ctx(self.context, self.daemon, "window_title") or "")
        raw_elems = snap.get("elements") if "elements" in snap else getattr(dctx, "screen_elements", None)
        screen_elements = _to_screen_elements(raw_elems)
        firewall = getattr(self.daemon, "firewall", None) or SecurityFirewall()

        try:
            if tool == "type_raw" and isinstance(firewall, SecurityFirewall):
                raw_text = call_args.get("text")
                raw_submit = call_args.get("submit", False)
                if (
                    not isinstance(raw_text, str)
                    or not raw_text
                    or len(raw_text) > 2000
                    or not isinstance(raw_submit, bool)
                ):
                    denied = self._firewall_deny(tool, call_args, "denied", "Invalid type_raw arguments", st)
                    await self._tool_event(tool, call_args, "denied", denied.pop("_ms"), denied["detail"])
                    return denied
                if is_permission_dialog(active_app, window_title, screen_elements):
                    denied = self._firewall_deny(tool, call_args, "denied", PERMISSION_DIALOG_ACK, st)
                    await self._tool_event(tool, call_args, "denied", denied.pop("_ms"), denied["detail"])
                    return denied
                if any(el.focused and el.is_secure_field for el in screen_elements):
                    denied = self._firewall_deny(
                        tool, call_args, "needs_confirm", "type_raw targeting secure field blocked", st
                    )
                    await self._tool_event(tool, call_args, "needs_confirm", denied.pop("_ms"), denied["detail"])
                    return denied
            else:
                validation, decision = firewall.check_tool_call(
                    tool,
                    call_args,
                    active_app=active_app,
                    window_title=window_title,
                    screen_elements=screen_elements,
                    turn_id=self.turn_id,
                    enforce_snapshot_refs=bool(screen_elements and tool in {"click", "type_text"}),
                    utterance=self.utterance,
                )
                if not validation.ok or decision.tier not in _SAFE_TIERS:
                    status_str = (
                        "denied"
                        if (not validation.ok or decision.tier == SafetyTier.BLOCKED)
                        else "needs_confirm"
                    )
                    reason = str(decision.reason or validation.reason or "Blocked by security firewall")
                    denied = self._firewall_deny(tool, call_args, status_str, reason, st)
                    await self._tool_event(tool, call_args, status_str, denied.pop("_ms"), denied["detail"])
                    return denied
        except Exception as exc:  # noqa: BLE001 - fail closed if firewall raises
            denied = self._firewall_deny(tool, call_args, "denied", f"firewall: {exc}", st)
            await self._tool_event(tool, call_args, "denied", denied.pop("_ms"), denied["detail"])
            return denied

        native = getattr(self.daemon, "native_client", None)
        executor = getattr(self.daemon, "_tool_executor", None)
        try:
            if native is not None:
                res = await native.execute_tool(tool, call_args, snapshot_id=self.snapshot_id)
            elif callable(executor):
                res = await executor(tool, call_args)
            else:
                res = {"ok": False, "error": "no native client"}
        except Exception as exc:  # noqa: BLE001
            res = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        if not isinstance(res, Mapping):
            res = {"ok": bool(res)}
        res = dict(res)
        ok = bool(res.get("ok", True))
        ms = round((time.perf_counter() - st) * 1000.0, 2)
        detail = str(res.get("detail") or res.get("error") or "")
        self.tools.append(tool)
        self.steps.append({"step": len(self.steps) + 1, "tool": tool, "args": _trace_args(call_args), "outcome": "ok" if ok else "error",
                           "exec_ms": ms, "detail": detail[:200]})
        await self._tool_event(tool, call_args, "ok" if ok else "error", ms, detail)
        return res

    def local_step(self, tool: str, args: dict[str, Any], ok: bool, detail: str) -> None:
        self.tools.append(tool)
        self.steps.append({"step": len(self.steps) + 1, "tool": tool, "args": _trace_args(args), "outcome": "ok" if ok else "error",
                           "exec_ms": 0.0, "detail": detail[:200]})

    async def _tool_event(self, tool: str, args: Mapping[str, Any], status: str, ms: float, detail: str) -> None:
        build = getattr(self.daemon, "_build_tool_event", None)
        ipc = getattr(self.daemon, "ipc", None)
        if not callable(build) or ipc is None:
            return
        with contextlib.suppress(Exception):
            event = build(turn_id=self.turn_id, step=len(self.steps), tool=tool, args=_trace_args(args),
                          target_rect=None, status=status, ms=ms, detail=detail[:200])
            await ipc.broadcast(event)

    async def finish(self, *, status: str, line: str = "", verified: bool = False, **extra: Any) -> dict[str, Any]:
        exec_ms = (time.perf_counter() - self.t0) * 1000.0
        tts_ms = 0.0
        speak = getattr(self.daemon, "_speak_line", None)
        if line and callable(speak):
            try:
                tts_ms = float(await speak(line) or 0.0)
            except Exception:  # noqa: BLE001
                tts_ms = 0.0
        total_ms = (time.perf_counter() - self.t0) * 1000.0
        breaker = getattr(self.daemon, "breaker", None)
        latency = {
            "type": "latency",
            "turn_id": self.turn_id,
            "model": None,
            "offline": bool(getattr(breaker, "offline", False)),
            "ax_ms": 0.0,
            "prefill_hidden_ms": 0.0,
            "stt_ms": 0.0,
            "llm_ms": 0.0,
            "exec_ms": round(exec_ms, 2),
            "tts_ttfb_ms": round(tts_ms, 2),
            "total_post_release_ms": round(total_ms, 2),
            "redacted_pii_boxes": 0,
            "quick_op": self.kind,
            "model_calls": 0,
        }
        ipc = getattr(self.daemon, "ipc", None)
        if ipc is not None:
            with contextlib.suppress(Exception):
                await ipc.broadcast(latency)  # G60: clients end the turn on this event
        trace = getattr(self.daemon, "trace", None)
        if trace is not None:
            with contextlib.suppress(Exception):
                trace.record("turn", {
                    "turn_id": self.turn_id, "quick_op": self.kind, "utterance_raw": self.utterance,
                    "steps": self.steps, "spoken_ack": line, "status": status, "verified": verified,
                    "exec_ms": round(exec_ms, 2), "total_post_release_ms": round(total_ms, 2), "model_calls": 0,
                })
        emit = getattr(self.daemon, "_emit_status", None)
        if callable(emit):
            wake = getattr(self.daemon, "wake_engine", None)
            with contextlib.suppress(Exception):
                await emit("wake_armed" if getattr(wake, "enabled", False) else "idle")
        out: dict[str, Any] = {
            "turn_id": self.turn_id,
            "status": status,
            "action": "quick_op",
            "sub_action": self.kind,
            "route": "quick_ops",
            "tools": list(self.tools),
            "steps": list(self.steps),
            "spoken_ack": line,
            "speech_reason": ("confirm" if line.endswith("?") else "failure") if line else "none",
            "verified": verified,
            "model_calls": 0,
            "bytes_uploaded": 0,
            "redacted_pii_boxes": 0,
            "latency": latency,
        }
        out.update(extra)
        return out


def _trace_args(args: Mapping[str, Any]) -> dict[str, Any]:
    out = dict(args)
    if isinstance(out.get("text"), str) and len(out["text"]) > 120:
        out["text"] = out["text"][:120] + "…"
    return out


# ---------------------------------------------------------------- op implementations


async def _ensure_notes_front(turn: _Turn, front: str) -> bool:
    if front.lower() == "notes":
        return True
    res = await turn.tool("open_app", {"app": "Notes"})
    if not res.get("ok", True):
        return False
    for _ in range(ACTIVATE_POLLS):
        snap = await _snapshot(turn.daemon, None, "note body")
        if snap is not None and str(snap.get("front_app", "")).strip().lower() == "notes":
            return True
        await _sleep(ACTIVATE_POLL_SEC)
    return False


async def _notes_snapshot(turn: _Turn) -> tuple[list[Any], Any | None]:
    snap = await _snapshot(turn.daemon, "Notes", "note body text")
    if snap is None:
        turn.last_snapshot = None
        return [], None
    turn.last_snapshot = snap
    sid = snap.get("snapshot_id")
    turn.snapshot_id = str(sid) if isinstance(sid, str) else None
    elements = list(snap.get("elements") or [])
    return elements, find_note_body(elements)


async def _type_into_body(turn: _Turn, body: Any | None, text: str) -> dict[str, Any]:
    if body is not None and _el(body, "ref"):
        return await turn.tool("type_text", {"ref": str(_el(body, "ref")), "text": text, "submit": False})
    return await turn.tool("type_raw", {"text": text, "submit": False})


async def _verify_body(turn: _Turn, text: str, type_res: Mapping[str, Any]) -> bool:
    first = next((ln for ln in text.splitlines() if ln.strip()), text)
    elements, body = await _notes_snapshot(turn)
    if elements and text_in_elements(first, elements, body):
        return True
    data = type_res.get("data") if isinstance(type_res.get("data"), Mapping) else {}
    return bool(type_res.get("verified") or (data or {}).get("verified"))


async def op_type_in_notes(turn: _Turn, text: str, front: str) -> dict[str, Any]:
    if not await _ensure_notes_front(turn, front):
        return await turn.finish(status="error", line="Notes didn't come up, sorry.")
    elements, body = await _notes_snapshot(turn)
    new_note = False
    if body is None or (list_has_focus(elements, body) and _body_value(body).strip()):
        res = await turn.tool("press_keys", {"keys": "cmd+n"})
        if not res.get("ok", True):
            return await turn.finish(status="error", line="I couldn't open a new note.")
        new_note = True
        await _sleep(NEW_NOTE_SETTLE_SEC)
        elements, body = await _notes_snapshot(turn)
    res = await _type_into_body(turn, body, text)
    if not res.get("ok", True):
        return await turn.finish(status="error", line="I couldn't get that into the note.", new_note=new_note)
    verified = await _verify_body(turn, text, res)
    if not verified:
        return await turn.finish(status="unverified", line="I typed it, but I can't see it in the note.",
                                 new_note=new_note)
    return await turn.finish(status="ok", verified=True, new_note=new_note, typed=text)


async def op_new_note(turn: _Turn, title: str, body_text: str, front: str) -> dict[str, Any]:
    if not await _ensure_notes_front(turn, front):
        return await turn.finish(status="error", line="Notes didn't come up, sorry.")
    res = await turn.tool("press_keys", {"keys": "cmd+n"})
    if not res.get("ok", True):
        return await turn.finish(status="error", line="I couldn't open a new note.")
    await _sleep(NEW_NOTE_SETTLE_SEC)
    elements, body = await _notes_snapshot(turn)
    text = "\n".join(p for p in (title, body_text) if p)
    if not text:
        ok = body is not None or bool(elements)
        return await turn.finish(status="ok" if ok else "unverified", verified=ok, new_note=True)
    res = await _type_into_body(turn, body, text)
    if not res.get("ok", True):
        return await turn.finish(status="error", line="I couldn't write into the new note.", new_note=True)
    verified = await _verify_body(turn, text, res)
    if not verified:
        return await turn.finish(status="unverified", line="I made the note, but I can't see the text.", new_note=True)
    return await turn.finish(status="ok", verified=True, new_note=True, typed=text)


_FINDER_FRONT_AS = (
    'tell application "Finder"\n'
    "    if (count of Finder windows) is 0 then return POSIX path of (desktop as alias)\n"
    "    return POSIX path of (target of front Finder window as alias)\n"
    "end tell"
)


def _finder_front_folder_via_as() -> pathlib.Path | None:
    try:
        p = subprocess.run(["/usr/bin/osascript", "-e", _FINDER_FRONT_AS], capture_output=True, text=True,
                           timeout=FINDER_AS_TIMEOUT_SEC, check=False)
    except (subprocess.TimeoutExpired, OSError):
        return None
    out = (p.stdout or "").strip()
    if p.returncode != 0 or not out.startswith("/"):
        return None
    path = pathlib.Path(out)
    return path if path.is_dir() else None


def finder_front_folder(window_title: str, daemon: Any = None) -> pathlib.Path | None:
    """Resolve Finder's front window folder: by its title (no IPC) first, then one Finder Apple Event."""
    home = _home()
    title = str(window_title or "").strip()
    key = title.lower()
    known = {"desktop": home / "Desktop", "downloads": home / "Downloads", "documents": home / "Documents",
             "pictures": home / "Pictures", "movies": home / "Movies", "music": home / "Music",
             home.name.lower(): home, "home": home, "applications": pathlib.Path("/Applications")}
    if key in known and known[key].is_dir():
        return known[key]
    if title and "/" not in title and (home / title).is_dir():
        return home / title
    episodic = getattr(daemon, "episodic", None)
    for rec in reversed(list(getattr(episodic, "recent_actions", []) or [])):
        data = rec.get("data") if isinstance(rec, Mapping) else None
        path = (data or {}).get("path") if isinstance(data, Mapping) else None
        if path and pathlib.Path(path).name.lower() == key and pathlib.Path(path).is_dir():
            return pathlib.Path(path)
    return FINDER_RESOLVER()


FINDER_RESOLVER = _finder_front_folder_via_as


def _open_path(path: pathlib.Path) -> bool:
    try:
        p = subprocess.run(["/usr/bin/open", "--", str(path)], capture_output=True, timeout=3.0, check=False)
    except (subprocess.TimeoutExpired, OSError):
        return False
    return p.returncode == 0


OPENER = _open_path


def _reveal_path(path: pathlib.Path) -> bool:
    try:
        p = subprocess.run(["/usr/bin/open", "-R", "--", str(path)], capture_output=True, timeout=3.0, check=False)
    except (subprocess.TimeoutExpired, OSError):
        return False
    return p.returncode == 0


REVEALER = _reveal_path


def _record_folder(daemon: Any, path: pathlib.Path, summary: str) -> None:
    episodic = getattr(daemon, "episodic", None)
    if episodic is None:
        return
    with contextlib.suppress(Exception):
        episodic.record_created_file(path, kind="folder")
    with contextlib.suppress(Exception):
        episodic.record_action("create_folder", summary, {"path": str(path)})


def _allowed_folder_roots(daemon: Any) -> tuple[pathlib.Path, ...]:
    fw = getattr(daemon, "firewall", None)
    raw_roots = getattr(fw, "allowed_roots", None) or DEFAULT_ALLOWED_FILE_ROOTS
    out: list[pathlib.Path] = []
    for root in raw_roots:
        r_str = str(root)
        if HOME is not None and (r_str == "~" or r_str.startswith("~/")):
            mapped = (_home() / r_str[2:]) if r_str.startswith("~/") else _home()
        else:
            mapped = pathlib.Path(root).expanduser()
        try:
            out.append(mapped.resolve())
        except (OSError, RuntimeError, ValueError):
            continue
    return tuple(out)


def _is_allowed_folder_path(raw_path: pathlib.Path, daemon: Any) -> bool:
    """True when `raw_path` resolves inside `firewall.allowed_roots` and outside dot-dirs / `~/Library`."""
    try:
        raw_str = os.fspath(raw_path)
    except TypeError:
        return False
    if not raw_str or "\x00" in raw_str:
        return False
    candidate = pathlib.Path(raw_str)
    if ".." in candidate.parts or candidate.is_symlink():
        return False
    try:
        resolved = candidate.expanduser().resolve()
        home_res = _home().expanduser().resolve()
    except (OSError, RuntimeError, ValueError):
        return False
    lib_res = (home_res / "Library").resolve()
    if resolved == lib_res or resolved.is_relative_to(lib_res):
        return False
    if resolved.is_relative_to(home_res):
        rel_home = resolved.relative_to(home_res).parts
        if any(part.startswith(".") for part in rel_home):
            return False
    for root_res in _allowed_folder_roots(daemon):
        try:
            if (resolved == root_res or resolved.is_relative_to(root_res)) and (
                os.path.commonpath([str(root_res), str(resolved)]) == str(root_res)
            ):
                rel_parts = resolved.relative_to(root_res).parts
                if any(part.startswith(".") for part in rel_parts):
                    return False
                return True
        except ValueError:
            continue
    return False


def _run_finder_folder_create(parent: pathlib.Path, name: str, daemon: Any) -> pathlib.Path:
    if not _is_allowed_folder_path(parent, daemon):
        raise PermissionError(f"Folder target outside allowed roots: {parent}")
    if not parent.is_dir():
        raise FileNotFoundError(str(parent))
    path = make_unique_dir(parent, name)
    if not _is_allowed_folder_path(path, daemon):
        raise PermissionError(f"Created path outside allowed roots: {path}")
    return path


def _run_finder_rename(src: pathlib.Path, dest: pathlib.Path, daemon: Any) -> None:
    if not _is_allowed_folder_path(src, daemon) or not _is_allowed_folder_path(dest, daemon):
        raise PermissionError(f"Rename path outside allowed roots: {src} -> {dest}")
    parent_real = os.path.realpath(src.parent)
    src_real = os.path.realpath(src)
    dest_real = os.path.join(parent_real, dest.name)
    if (
        os.path.commonpath([parent_real, src_real]) != parent_real
        or os.path.commonpath([parent_real, dest_real]) != parent_real
    ):
        raise PermissionError("Rename escaped parent directory")
    os.rename(src_real, dest_real)


async def op_create_folder(turn: _Turn, intent: FolderIntent, front: str, window_title: str,
                           state: QuickOpsState) -> dict[str, Any]:
    home = _home()
    loc = intent.loc
    parent: pathlib.Path | None
    where = loc
    if loc == "@default":
        if front.lower() == "finder":
            parent = await asyncio.to_thread(finder_front_folder, window_title, turn.daemon)
            parent = parent or home / "Desktop"
        else:
            parent = home / "Desktop"
    elif loc == "@here":
        parent = await asyncio.to_thread(finder_front_folder, window_title, turn.daemon) if front.lower() == "finder" else home / "Desktop"
        if parent is None:
            turn.local_step("create_folder", {"loc": "here"}, False, "finder folder unresolved")
            return await turn.finish(status="error", line="I can't tell which folder this is.")
    else:
        parent = home / loc if loc else home
    where = parent.name or str(parent)
    name = sanitize_name(intent.name)
    if not _is_allowed_folder_path(parent, turn.daemon):
        turn.local_step("create_folder", {"parent": str(parent), "name": name}, False, "path outside allowed roots")
        return await turn.finish(status="error", line="I couldn't make that folder, sorry.")
    try:
        path = await asyncio.to_thread(_run_finder_folder_create, parent, name, turn.daemon)
    except OSError as exc:
        turn.local_step("create_folder", {"parent": str(parent), "name": name}, False, str(exc))
        return await turn.finish(status="error", line="I couldn't make that folder, sorry.")
    ok = path.is_dir()
    turn.local_step("create_folder", {"parent": str(parent), "name": path.name}, ok, str(path))
    if not ok:
        return await turn.finish(status="error", line="I couldn't make that folder, sorry.")
    state.last_folder = path
    state.last_folder_ts = _clock()
    _record_folder(turn.daemon, path, f"Created folder {path.name} in {where}")
    if loc in {"Downloads", "Documents", ""}:
        revealed = await asyncio.to_thread(REVEALER, path)
        turn.local_step("reveal", {"path": str(path)}, revealed, "")
    return await turn.finish(status="ok", verified=True, path=str(path), folder=path.name)


async def op_rename_it(turn: _Turn, new_raw: str, state: QuickOpsState) -> dict[str, Any]:
    src = state.last_folder
    if src is None or not src.is_dir():
        turn.local_step("rename_folder", {}, False, "missing")
        return await turn.finish(status="error", line="Hmm, I can't find that folder anymore.")
    name = sanitize_name(new_raw, default="")
    if not name:
        return await turn.finish(status="error", line="What should I call it?")
    dest = src.parent / name
    if not _is_allowed_folder_path(src, turn.daemon) or not _is_allowed_folder_path(dest, turn.daemon):
        turn.local_step("rename_folder", {"from": src.name, "to": name}, False, "path outside allowed roots")
        return await turn.finish(status="error", line="I couldn't rename it, sorry.")
    if dest.exists() and not _same_file(src, dest):
        turn.local_step("rename_folder", {"from": src.name, "to": name}, False, "exists")
        return await turn.finish(status="error", line=f"There's already a {name[:40]} there.")
    try:
        await asyncio.to_thread(_run_finder_rename, src, dest, turn.daemon)
    except OSError as exc:
        turn.local_step("rename_folder", {"from": src.name, "to": name}, False, str(exc))
        return await turn.finish(status="error", line="I couldn't rename it, sorry.")
    ok = dest.is_dir() and (not src.exists() or _same_file(src, dest))
    turn.local_step("rename_folder", {"from": src.name, "to": dest.name}, ok, str(dest))
    if not ok:
        return await turn.finish(status="error", line="I couldn't rename it, sorry.")
    state.last_folder = dest
    state.last_folder_ts = _clock()
    _record_folder(turn.daemon, dest, f"Renamed folder to {dest.name}")
    return await turn.finish(status="ok", verified=True, path=str(dest), folder=dest.name)


def _same_file(a: pathlib.Path, b: pathlib.Path) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


async def op_open_it(turn: _Turn, state: QuickOpsState) -> dict[str, Any]:
    path = state.last_folder
    if path is None or not path.is_dir() or not _is_allowed_folder_path(path, turn.daemon):
        turn.local_step("open_folder", {}, False, "missing")
        return await turn.finish(status="error", line="Hmm, I can't find that folder anymore.")
    ok = await asyncio.to_thread(OPENER, path)
    turn.local_step("open_folder", {"path": str(path)}, ok, "")
    if not ok:
        return await turn.finish(status="error", line="That folder won't open, sorry.")
    return await turn.finish(status="ok", verified=True, path=str(path))


# ---------------------------------------------------------------- dispatcher


def _remember(state: QuickOpsState, kind: str, params: dict[str, Any], result: Mapping[str, Any]) -> None:
    state.last = LastOp(kind=kind, params=dict(params), ok=str(result.get("status")) == "ok", ts=_clock())
    state.stale = False
    state.history = (state.history + [{"kind": kind, "status": result.get("status")}])[-10:]


def _it_live(state: QuickOpsState, obj: str) -> bool:
    if state.last_folder is None or _clock() - state.last_folder_ts > IT_TTL_SEC:
        return False
    if "folder" in obj.lower():
        return True
    return not state.stale


async def _run(kind: str, params: dict[str, Any], *, utterance: str, context: Mapping[str, Any] | None,
               daemon: Any, state: QuickOpsState) -> dict[str, Any]:
    front = str(_ctx(context, daemon, "front_app") or "")
    title = str(_ctx(context, daemon, "window_title") or "")
    turn = _Turn(daemon, utterance, context, kind)
    if kind == "ask":
        state.pending_write = _clock()
        result = await turn.finish(status="awaiting_input", line="What should I write?")
    elif kind == "type":
        state.pending_write = None
        result = await op_type_in_notes(turn, params["text"], front)
    elif kind == "note":
        state.pending_write = None
        result = await op_new_note(turn, params.get("title", ""), params.get("body", ""), front)
    elif kind == "folder":
        result = await op_create_folder(turn, FolderIntent(loc=params["loc"], name=params.get("name", "")), front, title, state)
    elif kind == "rename":
        result = await op_rename_it(turn, params["name"], state)
    elif kind == "open":
        result = await op_open_it(turn, state)
    else:  # pragma: no cover
        raise ValueError(kind)
    _remember(state, kind, params, result)
    return result


def _classify(text: str, *, front: str, daemon: Any, state: QuickOpsState) -> tuple[str, dict[str, Any]] | None:
    m = _OPEN_IT_RE.match(text)
    if m and _it_live(state, m.group("obj")):
        return "open", {}
    m = _RENAME_RE.match(text)
    if m and _it_live(state, m.group("obj")):
        return "rename", {"name": _strip_quotes(m.group("name").strip(" .,!?"))}
    folder = parse_create_folder(text)
    if folder is not None:
        return "folder", {"loc": folder.loc, "name": folder.name}
    note = parse_new_note(text)
    if note is not None:
        return "note", {"title": note.title, "body": note.body}
    typed = parse_type(text, daemon)
    if typed is not None and (front.lower() == "notes" or typed.names_notes):
        if not typed.text:
            return "ask", {}
        return "type", {"text": typed.text}
    return None


async def try_quick_op(utterance: str, context: Mapping, daemon) -> dict | None:
    """Run a quick deterministic op for `utterance`, or return None when it isn't ours."""
    # Seam: `from core import quick_ops` binds the package attribute, so a test that swaps
    # sys.modules["core.quick_ops"] for a fake would otherwise still reach this module.
    swapped = sys.modules.get(__name__, _SELF)
    if swapped is not _SELF:
        fn = getattr(swapped, "try_quick_op", None)
        return await fn(utterance, context, daemon) if fn is not None else None
    state = get_state(daemon)
    raw = _WS_RE.sub(" ", str(utterance or "")).strip()
    text = _clean(raw)
    if not text:
        return None
    front = str(_ctx(context, daemon, "front_app") or "")
    now = _clock()

    # 1. "try again" / "do it again" (+ an optional command after it)
    rm = _RETRY_RE.match(text)
    if rm is not None:
        rest = _clean(rm.group("rest"))
        if rest:
            hit = _classify(rest, front=front, daemon=daemon, state=state)
            if hit is None:
                state.stale = True
                return None
            return await _run(hit[0], hit[1], utterance=raw, context=context, daemon=daemon, state=state)
        last = state.last
        if last is None or state.stale or now - last.ts > RETRY_TTL_SEC:
            state.stale = True
            return None
        return await _run(last.kind, last.params, utterance=raw, context=context, daemon=daemon, state=state)

    # 2. our commands
    hit = _classify(text, front=front, daemon=daemon, state=state)
    if hit is not None:
        return await _run(hit[0], hit[1], utterance=raw, context=context, daemon=daemon, state=state)

    # 3. the answer to "What should I write?"
    if state.pending_write is not None and now - state.pending_write <= PENDING_TTL_SEC:
        if _CANCEL_RE.match(text):
            state.pending_write = None
            turn = _Turn(daemon, raw, context, "cancel")
            result = await turn.finish(status="cancelled")
            state.stale = True
            return result
        if not _COMMAND_HEAD_RE.match(text):
            answer = _strip_quotes(raw.strip())
            answer = answer[:-1] if answer.endswith(".") and not answer.endswith("..") else answer
            return await _run("type", {"text": answer}, utterance=raw, context=context, daemon=daemon, state=state)
    state.pending_write = None
    state.stale = True
    return None


_SELF = sys.modules[__name__]

__all__ = [
    "QuickOpsState",
    "find_note_body",
    "get_state",
    "make_unique_dir",
    "parse_create_folder",
    "parse_new_note",
    "parse_type",
    "sanitize_name",
    "try_quick_op",
]
