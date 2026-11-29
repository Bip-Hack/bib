"""Deterministic UI intents and model tool-call guards (v1.0.4, audit 29.11 M1-M3, M7, M10, M11).

Runs in the model path of `BipDaemon._run_text_turn_unlocked`, after the conversation lane,
desktop_control, pipelines, dual split and recipes have declined, and BEFORE the 2B model:

* `plan_turn` claims four utterance families with 0 model calls:
  - search  : "search (for) X (on <site>)", "look up X", "find X on youtube"
              -> web_search(site, X) on a known site, else type X + Return into the page's
              search field, or into the System Settings search field.
  - write   : "write (down) X", "type X", "note X", "message X", "say X", "ask X"
              -> type_text into the focused field or the app's composer (never sends).
  - click   : "press / click / tap / hit / choose / select / open / go to <label>"
              -> click the unique best label match, re-snapshotting with goal=<label> first;
              a hard verb (press/click/tap/hit) with no match says "I don't see <label>."
  - calendar: "go to / choose / show <date>" in Calendar -> "I can't pick dates yet." (safe).
* `guard_tool_calls` filters every model tool call before execution: no container or
  unlabeled clicks, no click/press/type for a question, no click for a write intent, no
  type_text without an explicit typing intent or with text that is the utterance itself.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any
from urllib.parse import unquote_plus, urlparse

from core.mlx_brain import ParsedToolCall
from core.tools_schema import TOOL_NAMES

CONTAINER_ROLES = frozenset(
    {
        "axoutline",
        "axlist",
        "axtable",
        "axgroup",
        "axscrollarea",
        "axsplitgroup",
        "axwebarea",
        "axbrowser",
        "axwindow",
        "axtoolbar",
        "axtabgroup",
        "axlayoutarea",
    }
)
TEXT_ROLES = frozenset({"axtextfield", "axtextarea", "axcombobox", "axsearchfield"})
ACTIONABLE_ROLES = frozenset(
    {
        "axbutton",
        "axlink",
        "axcheckbox",
        "axradiobutton",
        "axmenuitem",
        "axmenubutton",
        "axpopupbutton",
        "axcell",
        "axrow",
        "axtab",
        "axdisclosuretriangle",
        "axmenubaritem",
    }
)
BROWSERS = frozenset(
    {"google chrome", "safari", "arc", "firefox", "brave browser", "microsoft edge", "chromium", "orion"}
)
SITES = ("youtube", "google", "maps", "amazon", "wikipedia", "github")
_SITE_ALIASES = {
    "youtube": "youtube",
    "you tube": "youtube",
    "google maps": "maps",
    "maps": "maps",
    "google": "google",
    "amazon": "amazon",
    "wikipedia": "wikipedia",
    "github": "github",
    "git hub": "github",
}
_SITE_ALT = "|".join(sorted((re.escape(k) for k in _SITE_ALIASES), key=len, reverse=True))

STOP_WORDS = frozenset(
    {
        "the", "a", "an", "on", "to", "of", "for", "please", "that", "this", "it", "button", "tab",
        "link", "item", "option", "icon", "menu", "you", "can", "me", "my", "now", "just", "and",
        "in", "at", "there", "here", "one", "thing", "called", "named", "with", "is",
    }
)
# Generic words that appear on many controls ("Show all", "New message"): they count less.
WEAK_WORDS = frozenset({"all", "more", "new", "show", "see", "view", "go", "open", "ok"})
CLICK_THRESHOLD = 0.45
CLICK_MARGIN = 0.12
RESNAPSHOT_MAX_ELEMENTS = 200  # web pages: toolbar, tabs and bookmarks alone fill 80

_WORD_RE = re.compile(r"[a-z0-9]+")


def _norm(text: str) -> str:
    return " ".join(_WORD_RE.findall(str(text or "").lower()))


def similarity(a: str, b: str) -> float:
    """Normalized character similarity of two texts (0..1)."""
    na, nb = _norm(a), _norm(b)
    if not na or not nb:
        return 0.0
    return SequenceMatcher(None, na, nb).ratio()


def _tokens(text: str) -> list[str]:
    return [t for t in _WORD_RE.findall(str(text or "").lower()) if t not in STOP_WORDS]


def _el_role(el: Any) -> str:
    return str(getattr(el, "role", "") or "").strip().lower()


def _el_title(el: Any) -> str:
    return " ".join(str(getattr(el, "title", "") or "").split())


def _el_enabled(el: Any) -> bool:
    return bool(getattr(el, "enabled", True))


def _front(front_app: str | None) -> str:
    return str(front_app or "").strip().lower()


def is_system_settings(front_app: str | None) -> bool:
    return _front(front_app) in {"system settings", "system preferences"}


def is_browser(front_app: str | None) -> bool:
    return _front(front_app) in BROWSERS


# ---------------------------------------------------------------- questions / intents

_QUESTION_HEAD_RE = re.compile(
    r"^\s*(?:(?:ok(?:ay)?|so|and|but|hmm|um|well|wait)[,\s]+)*"
    r"(?:which|what|what's|whats|where|where's|who|whose|whom|when|why|how(?!\s+about)|"
    r"was\s+(?:it|that)|is\s+(?:it|that|this|there)|are\s+(?:there|they|those)|"
    r"did\s+(?:you|it|i)|do\s+you\s+(?:know|see|think))\b",
    re.IGNORECASE,
)


def is_question(utterance: str) -> bool:
    """A question never clicks, presses or types (M10 "which one was it")."""
    text = str(utterance or "").strip()
    if not text:
        return False
    if text.endswith("?"):
        # "Can you please close the window?" is a polite command, not a question.
        return not re.match(r"^\s*(?:can|could|would|will)\s+you\b", text, re.IGNORECASE)
    return bool(_QUESTION_HEAD_RE.match(text))


_TYPING_INTENT_RE = re.compile(
    r"\b(?:type|typing|write|writing|enter|put|fill(?:\s+in)?|search\s+for|search|look\s+up|"
    r"reply|respond|answer\s+with|message|note\s+down|jot|say|ask|input|insert|paste|dictate)\b",
    re.IGNORECASE,
)


def has_typing_intent(utterance: str) -> bool:
    return bool(_TYPING_INTENT_RE.search(str(utterance or "")))


_WRITE_VERB_RE = re.compile(r"\b(?:write|type|message|note|say|ask|reply|text)\b", re.IGNORECASE)


# ---------------------------------------------------------------- search

_SEARCH_RE = re.compile(
    r"(?:\b(?:search(?:\s+for)?|look\s+up)|^google)\s+(?P<q>.+?)"
    rf"(?:\s+(?:on|in|at|using|with)\s+(?P<site>{_SITE_ALT}))?\s*[.!?]*$",
    re.IGNORECASE,
)
_FIND_ON_SITE_RE = re.compile(
    rf"(?:^|\b)find\s+(?P<q>.+?)\s+(?:on|in)\s+(?P<site>{_SITE_ALT})\s*[.!?]*$",
    re.IGNORECASE,
)
_QUERY_TRAIL_RE = re.compile(r"\s+(?:please|for\s+me|now|again)\s*$", re.IGNORECASE)
_QUERY_HEAD_RE = re.compile(r"^(?:for\s+|the\s+web\s+for\s+)", re.IGNORECASE)


@dataclass(slots=True)
class SearchIntent:
    query: str
    site: str | None  # named in the utterance


def parse_search(utterance: str) -> SearchIntent | None:
    text = " ".join(str(utterance or "").split())
    m = _SEARCH_RE.search(text) or _FIND_ON_SITE_RE.search(text)
    if m is None:
        return None
    query = m.group("q").strip(" .,!?\"'")
    query = _QUERY_HEAD_RE.sub("", query)
    while True:
        cut = _QUERY_TRAIL_RE.sub("", query)
        if cut == query:
            break
        query = cut
    query = query.strip(" .,!?\"'")
    if not query or _norm(query) in {"it", "that", "this", "something", "again", "it again"}:
        return None
    site_raw = (m.group("site") or "").strip().lower()
    site = _SITE_ALIASES.get(" ".join(site_raw.split())) if site_raw else None
    return SearchIntent(query=query, site=site)


def site_from_url(url: str | None) -> str | None:
    raw = str(url or "").strip()
    if not raw:
        return None
    try:
        parsed = urlparse(raw if "://" in raw else f"https://{raw}")
    except ValueError:
        return None
    host = (parsed.hostname or "").lower()
    path = parsed.path or ""
    if host.endswith("youtube.com") or host == "youtu.be":
        return "youtube"
    if host.startswith("maps.google.") or (".google." in f".{host}" and path.startswith("/maps")):
        return "maps"
    if re.search(r"(?:^|\.)google\.[a-z.]+$", host):
        return "google"
    if re.search(r"(?:^|\.)amazon\.[a-z.]+$", host):
        return "amazon"
    if host.endswith("wikipedia.org"):
        return "wikipedia"
    if host.endswith("github.com"):
        return "github"
    return None


def _is_address_bar(el: Any) -> bool:
    title = _el_title(el).lower()
    return "address" in title or "search or type" in title or "search or enter" in title or "url" in title


def find_search_field(elements: Sequence[Any], *, allow_address_bar: bool = False) -> Any | None:
    best: Any | None = None
    best_rank = -1
    for el in elements:
        role = _el_role(el)
        if role not in TEXT_ROLES or not _el_enabled(el) or getattr(el, "secure", False):
            continue
        title = _el_title(el).lower()
        if _is_address_bar(el) and not allow_address_bar:
            continue
        if role == "axsearchfield":
            rank = 3
        elif "search" in title:
            rank = 2
        else:
            continue
        if bool(getattr(el, "focused", False)):
            rank += 1
        if rank > best_rank:
            best, best_rank = el, rank
    return best


# ---------------------------------------------------------------- click by label

_HARD_CLICK = r"press(?:\s+on)?|click(?:\s+on)?|tap(?:\s+on)?|hit"
_SOFT_CLICK = r"choose|select|pick|open|go\s+to|switch\s+to"
_CLICK_RE = re.compile(rf"\b(?P<verb>{_HARD_CLICK}|{_SOFT_CLICK})\s+(?P<label>.+?)\s*[.!?]*$", re.IGNORECASE)
_KEY_WORDS = frozenset(
    {
        "enter", "return", "escape", "esc", "tab", "space", "spacebar", "delete", "backspace",
        "cmd", "command", "control", "ctrl", "shift", "option", "alt", "up", "down", "left",
        "right", "home", "end", "pageup", "pagedown", "fn",
    }
    | {f"f{i}" for i in range(1, 13)}
)


_SOFT_DENY = frozenset(
    {"window", "windows", "tab", "tabs", "app", "apps", "application", "file", "files", "folder",
     "folders", "finder", "document", "documents", "downloads", "desktop", "trash", "settings"}
)


@dataclass(slots=True)
class ClickIntent:
    label: str
    hard: bool  # press/click/tap/hit: a miss says "I don't see X."
    raw: str = ""  # the label before "button/tab/link" stripping


def parse_click(utterance: str) -> ClickIntent | None:
    text = " ".join(str(utterance or "").split())
    for m in reversed(list(_CLICK_RE.finditer(text))):
        label = raw = m.group("label").strip(" .,!?\"'")
        label = re.sub(r"^(?:on\s+)?(?:the\s+)?(?:button|tab|link|option|item)\s+", "", label, flags=re.IGNORECASE)
        label = re.sub(r"\s+(?:button|tab|link|option|item|icon)$", "", label, flags=re.IGNORECASE)
        label = re.sub(r"^(?:the|a|an|on|that|this)\s+", "", label, flags=re.IGNORECASE).strip()
        words = _tokens(label)
        if not words:
            continue
        if all(w in _KEY_WORDS or len(w) == 1 for w in words):
            return None  # "press enter", "press cmd k": a key chord, not a label
        verb = m.group("verb").lower().split()[0]
        return ClickIntent(label=label, hard=verb in {"press", "click", "tap", "hit"}, raw=raw)
    return None


def _tok_match(a: str, b: str) -> bool:
    if a == b:
        return True
    if len(a) >= 3 and len(b) >= 3 and (a.startswith(b) or b.startswith(a)):
        return True
    return len(a) >= 4 and len(b) >= 4 and SequenceMatcher(None, a, b).ratio() >= 0.8


def score_label(label: str, title: str) -> float:
    """Score an element title against a spoken label (0..1+)."""
    nl, nt = _norm(label), _norm(title)
    if not nl or not nt:
        return 0.0
    if nl == nt:
        return 1.2
    lt = _tokens(label) or nl.split()
    tt = _tokens(title) or nt.split()
    if not lt or not tt:
        return 0.0
    weight = {w: (0.3 if w in WEAK_WORDS else 1.0) for w in lt}
    total = sum(weight.values())
    covered = sum(weight[w] for w in lt if any(_tok_match(w, t) for t in tt))
    coverage = covered / total if total else 0.0
    if coverage <= 0.0:
        return 0.0
    hit_title = sum(1 for t in tt if any(_tok_match(w, t) for w in lt))
    precision = hit_title / len(tt)
    score = 0.75 * coverage + 0.25 * precision
    if nt.startswith(nl):
        score += 0.1
    return score


def best_label_match(label: str, elements: Sequence[Any]) -> tuple[Any | None, float, bool]:
    """Return (element, score, unique) of the best clickable match above the threshold."""
    scored: list[tuple[float, Any]] = []
    for el in elements:
        role = _el_role(el)
        title = _el_title(el)
        if role in CONTAINER_ROLES or not title or not _el_enabled(el) or getattr(el, "secure", False):
            continue
        s = score_label(label, title)
        if s <= 0.0:
            continue
        if role in ACTIONABLE_ROLES:
            s += 0.05
        scored.append((s, el))
    if not scored:
        return None, 0.0, False
    scored.sort(key=lambda p: p[0], reverse=True)
    best_s, best_el = scored[0]
    if best_s < CLICK_THRESHOLD:
        return None, best_s, False
    unique = len(scored) == 1 or (best_s - scored[1][0]) >= CLICK_MARGIN
    return best_el, best_s, unique


# ---------------------------------------------------------------- write / type

_WRITE_RE = re.compile(
    r"(?:^|[,.;!?]\s*|\b(?:in|into|to)\s+[\w .'-]{1,40}?\s+|\b(?:please|now|and|then|just|cool|ok|okay)\s+)"
    r"(?P<verb>write(?:\s+down)?|type(?:\s+in)?|note(?:\s+down)?|message|say|ask|reply(?:\s+with)?)\s+"
    r"(?P<text>.+?)\s*$",
    re.IGNORECASE,
)
_CREATE_NOTE_RE = re.compile(r"\b(?:make|create|new|add|start)\s+(?:a\s+|an\s+)?(?:new\s+)?note\b", re.IGNORECASE)
_COMPOSER_WORDS = ("message", "reply", "write", "ask", "prompt", "chat", "compose", "comment", "type", "send")


def parse_write(utterance: str) -> str | None:
    text = " ".join(str(utterance or "").split())
    if not text or _CREATE_NOTE_RE.search(text):
        return None
    m = _WRITE_RE.search(text)
    if m is None:
        return None
    body = m.group("text").strip()
    quoted = re.match(r'^["“\'](.+?)["”\']?[.!?]?$', body)
    if quoted:
        body = quoted.group(1)
    body = re.sub(r"^(?:that|this|the\s+text|the\s+words?)\s+(?=\S)", "", body, flags=re.IGNORECASE)
    body = re.sub(r"\s+(?:please|for\s+me)\s*[.!?]*$", "", body, flags=re.IGNORECASE).strip(" ,")
    if not _norm(body) or _norm(body) in {"it", "that", "this", "something", "a message", "message"}:
        return None
    verb = m.group("verb").lower()
    if verb.startswith(("say", "ask", "message")) and re.match(r"^(?:to|me|you)\b", body, re.IGNORECASE):
        return None
    return body.rstrip(".") if not body.endswith(("?", "!")) else body


def find_composer(elements: Sequence[Any]) -> Any | None:
    best: Any | None = None
    best_rank = -1
    text_fields = [
        el for el in elements
        if _el_role(el) in TEXT_ROLES and _el_enabled(el) and not getattr(el, "secure", False)
        and not _is_address_bar(el)
    ]
    for el in text_fields:
        role = _el_role(el)
        title = _el_title(el).lower()
        rank = 0
        if bool(getattr(el, "focused", False)):
            rank += 10
        if role == "axtextarea":
            rank += 3
        if any(w in title for w in _COMPOSER_WORDS):
            rank += 2
        if "search" in title or role == "axsearchfield":
            rank -= 4
        if rank > best_rank:
            best, best_rank = el, rank
    if best is None:
        return None
    if best_rank < 0 and len(text_fields) > 1:
        return None
    return best


# ---------------------------------------------------------------- calendar

_MONTHS = (
    "january|february|march|april|may|june|july|august|september|october|november|december|"
    "jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec"
)
_DATE_RE = re.compile(
    rf"\b(?:go\s+to|choose|show(?:\s+me)?|pick|select|open|jump\s+to)\b.*?"
    rf"(?:\b(?:{_MONTHS})\b\.?\s+\d{{1,2}}|\b\d{{1,2}}(?:st|nd|rd|th)?\s+(?:of\s+)?(?:{_MONTHS})\b|"
    rf"\b(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b)",
    re.IGNORECASE,
)


def parse_calendar_date(utterance: str) -> bool:
    return bool(_DATE_RE.search(str(utterance or "")))


# ---------------------------------------------------------------- "click on it": the element Bip touched last

_LAST_LABEL: dict[str, Any] = {"label": "", "ts": 0.0}
LABEL_MEMORY_TTL_SEC = 300.0
_DEICTIC_CLICK_RE = re.compile(
    rf"\b(?:{_HARD_CLICK}|choose|select|pick)\s+(?:on\s+)?(?P<det>it|that|this|that\s+one|this\s+one|the\s+same(?:\s+one)?)"
    r"(?:\s+again)?\s*(?:please)?\s*[.!?]*$",
    re.IGNORECASE,
)


def note_clicked_label(label: str, now: float) -> None:
    """Remember the label of the element Bip found or clicked last (re-resolved by label later)."""
    lab = " ".join(str(label or "").split())
    if lab:
        _LAST_LABEL["label"], _LAST_LABEL["ts"] = lab, float(now)


def last_clicked_label(now: float) -> str:
    lab = str(_LAST_LABEL.get("label") or "")
    if lab and (float(now) - float(_LAST_LABEL.get("ts", 0.0))) <= LABEL_MEMORY_TTL_SEC:
        return lab
    return ""


# ---------------------------------------------------------------- meta talk and stale queries

_META_RE = re.compile(
    r"\bor\s+what\b|^\s*(?:i|we)\s+(?:wanted|want(?:ed)?\s+to\s+do|meant|said|was\s+(?:going|trying)|didn'?t|did\s+not|"
    r"don'?t\s+want)\b|\bwhy\s+did\s+you\b|\byou\s+(?:didn'?t|did\s+not|never|keep|always)\b|"
    r"\bthat'?s\s+not\s+(?:what|it|right)\b|\bnot\s+what\s+i\b|\bby\s+myself\b|\bstop\s+doing\b",
    re.IGNORECASE,
)


def is_meta_talk(utterance: str) -> bool:
    """Complaints and talk about Bip ("I wanted to do it by myself or what") get no tool."""
    return bool(_META_RE.search(str(utterance or "")))


def query_from_utterance(query: str, utterance: str) -> bool:
    """A web query must come from the current utterance: at least one of its words appears in it."""
    q = _tokens(query)
    if not q:
        return False
    u = _tokens(utterance)
    return any(any(_tok_match(w, t) for t in u) for w in q)


# ---------------------------------------------------------------- quick_ops (Worker F) hook


async def try_quick_op(utterance: str, context: Any, daemon: Any) -> dict[str, Any] | None:
    """Run core.quick_ops.try_quick_op first when that module exists; a missing module is a no-op."""
    import importlib
    import sys

    import core

    # v1.0.4 pitch showcase: "check my latest email" (Gmail, personal profile, prompt-injection shield). It needs
    # the daemon (IPC, speech, trace), which desktop_control's matcher has no handle on; 0 model calls.
    from core import email_showcase as _email_showcase
    from core import video_presentation as _video_presentation

    video_res = await _video_presentation.try_video_presentation(
        _email_showcase.raw_or(utterance, daemon), context, daemon
    )
    if video_res is not None:
        return video_res
    email_res = await _email_showcase.try_email_showcase(
        _email_showcase.raw_or(utterance, daemon), context, daemon
    )
    if email_res is not None:
        return email_res
    from core import browser_route as _browser_route

    browser_res = await _browser_route.try_browser_route(utterance, context, daemon)
    if browser_res is not None:
        return browser_res
    if "core.quick_ops" in sys.modules and sys.modules["core.quick_ops"] is None:
        return None  # explicitly absent
    # The package attribute first (a `monkeypatch.setattr(core, "quick_ops", fake)` seam), then the import
    # system (a sys.modules swap reaches the real module, which forwards to the swapped one).
    quick_ops = getattr(core, "quick_ops", None)
    if quick_ops is None:
        try:
            quick_ops = importlib.import_module("core.quick_ops")
        except ImportError:
            return None
    fn = getattr(quick_ops, "try_quick_op", None)
    if fn is None:
        return None
    res = await fn(utterance, context, daemon)
    return res if isinstance(res, dict) else None


# ---------------------------------------------------------------- bare query after a search site (item 8)

_LAST_SITE: dict[str, Any] = {"site": None, "ts": 0.0}
LAST_SITE_TTL_SEC = 90.0
_BARE_DENY = frozenset(
    {
        "open", "close", "play", "pause", "stop", "go", "scroll", "click", "press", "type", "quit", "show",
        "hide", "mute", "unmute", "next", "previous", "back", "forward", "skip", "like", "subscribe",
        "reload", "refresh", "yes", "no", "yeah", "yep", "nope", "ok", "okay", "thanks", "thank", "cancel",
        "hey", "hi", "hello", "bip", "louder", "quieter", "again", "more", "less", "up", "down",
        "maximize", "minimize", "fullscreen", "full", "great", "cool", "nice", "good", "perfect", "wait",
        "done", "sure", "right", "left", "it", "this", "that", "send", "delete", "undo", "redo", "save",
        "search", "find", "volume", "screenshot", "hmm", "um", "uh", "wow", "fine", "please", "try",
        "enter", "return", "escape", "home", "new", "exit", "and", "the", "a", "so", "now",
    }
)


def note_opened_url(url: str, now: float) -> None:
    """Remember that Bip just opened a site with search (youtube, google, ...)."""
    site = site_from_url(url)
    if site is not None:
        _LAST_SITE["site"], _LAST_SITE["ts"] = site, float(now)


def recent_site(now: float) -> str | None:
    site = _LAST_SITE.get("site")
    if site and (float(now) - float(_LAST_SITE.get("ts", 0.0))) <= LAST_SITE_TTL_SEC:
        return str(site)
    return None


_OPEN_THEN_RE = re.compile(r"^(?:open|launch|start|switch\s+to|go\s+to)\s+.+?\s+(?:and|then)\s+", re.IGNORECASE)
_VERBS_FOR_TYPOS = ("open", "launch", "close", "quit", "start", "show", "play", "switch")


def _verb_typo(word: str) -> bool:
    """'opne' / 'oepn' / 'lauch' / 'qiut': a misheard command verb, never a search query (M23)."""
    w = word.lower()
    return len(w) >= 4 and any(w != v and sorted(w) == sorted(v) for v in _VERBS_FOR_TYPOS)  # transposed letters only


def parse_bare_query(utterance: str) -> str | None:
    """A bare 1-3 word noun phrase ("Music", "lofi beats") is a search query on the front site."""
    text = str(utterance or "").strip().strip(".!")
    if not text or "?" in text or "," in text:
        return None
    words = _WORD_RE.findall(text.lower())
    if not 1 <= len(words) <= 3 or len(words) != len(text.split()):
        return None
    if len(words) >= 2 and _verb_typo(words[0]):
        return None
    if words[0] in _BARE_DENY or any(w in {"please", "it", "this", "that", "again", "me", "you"} for w in words):
        return None
    if all(w in _BARE_DENY or w.isdigit() for w in words):
        return None
    return text


# ---------------------------------------------------------------- open a file or folder by name (item 5)

_LOCATIONS = {"desktop": "Desktop", "downloads": "Downloads", "download": "Downloads", "documents": "Documents"}
_LOC_ALT = r"desktop|downloads|download|documents"
_OPEN_ITEM_RE = re.compile(
    r"\bopen\s+(?:up\s+)?(?:the\s+|a\s+|my\s+)?(?:(?P<kind>file|folder|document|page|directory)\s+)?"
    rf"(?:(?:on|in|from)\s+(?:my\s+|the\s+)?(?P<loc1>{_LOC_ALT})(?:\s+folder)?\s+)?"
    r"(?:(?:it\s+|that\s+|which\s+(?:is\s+)?|that\s+is\s+|it\s+is\s+|it's\s+)?(?:named|called)\s+)?"
    r"(?P<name>.+?)"
    rf"(?:\s+(?:on|in|from)\s+(?:my\s+|the\s+)?(?P<loc2>{_LOC_ALT})(?:\s+folder)?)?\s*[.!?]*$",
    re.IGNORECASE,
)
_DEICTIC_RE = re.compile(
    r"\bopen\s+(?:up\s+)?(?P<det>this|that|it|the\s+selected)(?:\s+(?P<kind>file|folder|document|page|one|item))?\s*"
    r"(?:please|for\s+me|again|now)?\s*[.!?]*$",
    re.IGNORECASE,
)
_DATE_TOKEN_RE = re.compile(r"\b\d{1,4}(?:[./-]\d{1,4}){1,2}\b")
_COMPANION_SUFFIX = "_files"
_PENDING: dict[str, Any] = {"options": [], "ts": 0.0}
_LAST_ITEM: dict[str, Any] = {"path": "", "ts": 0.0}
ITEM_MEMORY_TTL_SEC = 300.0
ITEM_MIN_SCORE = 0.72
ITEM_MARGIN = 0.06


@dataclass(slots=True)
class OpenItemIntent:
    name: str  # "" for "open this / that / it"
    kind: str  # "file" | "folder" | ""
    location: str  # "Desktop" | "Downloads" | "Documents" | ""
    deictic: bool = False


def parse_open_item(utterance: str) -> OpenItemIntent | None:
    text = " ".join(str(utterance or "").split())
    d = _DEICTIC_RE.search(text)
    if d is not None:
        k = (d.group("kind") or "").lower()
        return OpenItemIntent(name="", kind=_kind_word(k), location="", deictic=True)
    m = _OPEN_ITEM_RE.search(text)
    if m is None:
        return None
    name = m.group("name").strip(" .,!?\"'")
    name = re.sub(r"^(?:the|a|my)\s+", "", name, flags=re.IGNORECASE)
    kind = (m.group("kind") or "").lower()
    tail = re.search(r"\s+(file|folder|document|page|directory)$", name, flags=re.IGNORECASE)
    if tail is not None:
        kind = kind or tail.group(1).lower()
        name = name[: tail.start()].strip()
    loc = (m.group("loc1") or m.group("loc2") or "").lower()
    if not _norm(name):
        return None
    return OpenItemIntent(name=name, kind=_kind_word(kind), location=_LOCATIONS.get(loc, ""))


def _kind_word(k: str) -> str:
    if k in {"folder", "directory"}:
        return "folder"
    if k in {"file", "document", "page"}:
        return "file"
    return ""


def item_tokens(name: str) -> list[str]:
    """Item name -> comparable tokens: no extension, dates, numbers, underscores or "_files"."""
    raw = str(name or "")
    raw = raw.removesuffix(_COMPANION_SUFFIX)
    raw = re.sub(r"\.[A-Za-z0-9]{1,5}$", "", raw)
    raw = _DATE_TOKEN_RE.sub(" ", raw)
    return [t for t in _WORD_RE.findall(raw.lower().replace("_", " ")) if not t.isdigit() and t not in STOP_WORDS]


def score_item(query: str, name: str) -> float:
    """Token overlap with per-token edit distance ("genetic" ~ "agentic"); every query token must match."""
    q = item_tokens(query)
    c = item_tokens(name)
    if not q or not c:
        return 0.0
    total = 0.0
    for qt in q:
        best = max(
            (1.0 if qt == ct else (0.9 if len(qt) >= 3 and ct.startswith(qt) else SequenceMatcher(None, qt, ct).ratio()))
            for ct in c
        )
        if best < 0.75:
            return 0.0
        total += best
    coverage = total / len(q)
    # Items whose name is mostly the query rank higher than long names that merely contain it.
    used = min(1.0, len(q) / len(c))
    return 0.85 * coverage + 0.15 * used


def _is_companion(path: Any) -> bool:
    return bool(path.is_dir() and path.name.endswith(_COMPANION_SUFFIX))


def list_items(home: Any, location: str, extra_dirs: Sequence[Any] = ()) -> list[Any]:
    import pathlib

    base = pathlib.Path(home)
    dirs = [base / location] if location else [base / "Desktop", base / "Downloads", base / "Documents"]
    out: list[Any] = []
    seen: set[str] = set()
    for d in [*extra_dirs, *dirs]:
        try:
            children = sorted(pathlib.Path(d).iterdir())
        except OSError:
            continue
        for child in children:
            if child.name.startswith(".") or str(child) in seen:
                continue
            seen.add(str(child))
            out.append(child)
    return out


def match_items(query: str, kind: str, items: Sequence[Any]) -> list[tuple[float, Any]]:
    scored = [(score_item(query, it.name), it) for it in items]
    scored = [(sc, it) for sc, it in scored if sc >= ITEM_MIN_SCORE]
    if kind == "folder" and any(it.is_dir() for _, it in scored):
        scored = [(sc, it) for sc, it in scored if it.is_dir()]
    elif kind == "folder":
        pass
    else:
        stems = {item_tokens(it.name).__repr__() for _, it in scored if not it.is_dir()}
        scored = [
            (sc, it) for sc, it in scored
            if not (_is_companion(it) and item_tokens(it.name).__repr__() in stems)
        ]
        if kind == "file" and any(not it.is_dir() for _, it in scored):
            scored = [(sc, it) for sc, it in scored if not it.is_dir()]
    scored.sort(key=lambda p: p[0], reverse=True)
    return scored


def remember_item(path: str, now: float) -> None:
    _LAST_ITEM["path"], _LAST_ITEM["ts"] = str(path), float(now)


def _choice_question(a: Any, b: Any) -> str:
    if a.is_dir() != b.is_dir():
        return "The page or the folder?"
    return "The first or the second one?"


def _resolve_pending(text: str, now: float) -> Any | None:
    opts = list(_PENDING.get("options") or [])
    if not opts or (now - float(_PENDING.get("ts", 0.0))) > ITEM_MEMORY_TTL_SEC:
        return None
    low = _norm(text)
    words = set(low.split())
    pick = None
    if words & {"folder", "directory"}:
        pick = next((o for o in opts if o.is_dir()), None)
    elif words & {"page", "file", "document", "html"}:
        pick = next((o for o in opts if not o.is_dir()), None)
    elif words & {"first", "1st", "one"} and not words & {"second"}:
        pick = opts[0]
    elif words & {"second", "2nd", "two", "other"}:
        pick = opts[1] if len(opts) > 1 else None
    _PENDING["options"] = []  # the answer must come in the very next turn
    return pick


def plan_open_item(
    utterance: str,
    *,
    front_app: str | None,
    home: Any,
    elements: Sequence[Any] = (),
    now: float = 0.0,
    finder_dirs: Sequence[Any] = (),
) -> UIPlan | None:
    """Open a Finder item by fuzzy name, by "this/that", or by the answer to "The page or the folder?"."""
    import pathlib

    text = " ".join(str(utterance or "").split())
    picked = _resolve_pending(text, now)
    if picked is not None:
        remember_item(str(picked), now)
        return UIPlan(kind="open_item", tool_calls=[_call("open_file", path=str(picked))])
    intent = parse_open_item(text)
    if intent is None:
        return None
    finder_front = _front(front_app) == "finder"
    if intent.deictic:
        if not finder_front:
            return None
        sel = next((el for el in elements if bool(getattr(el, "focused", False)) and _el_title(el)), None)
        items = list_items(home, "", finder_dirs)
        if sel is not None:
            hits = [it for it in items if it.name == _el_title(sel) or score_item(_el_title(sel), it.name) >= 0.95]
            if hits:
                remember_item(str(hits[0]), now)
                return UIPlan(kind="open_item", tool_calls=[_call("open_file", path=str(hits[0]))])
        last = str(_LAST_ITEM.get("path") or "")
        if last and (now - float(_LAST_ITEM.get("ts", 0.0))) <= ITEM_MEMORY_TTL_SEC and pathlib.Path(last).exists():
            return UIPlan(kind="open_item", tool_calls=[_call("open_file", path=last)])
        return UIPlan(kind="open_item", say="Which one should I open?")
    # A named item: only in Finder, or when the utterance says file / folder / a location.
    if not (finder_front or intent.kind or intent.location):
        return None
    items = list_items(home, intent.location, finder_dirs if finder_front else ())
    ranked = match_items(intent.name, intent.kind, items)
    if not ranked:
        if finder_front and not (intent.kind or intent.location):
            return None  # "open Slack" from Finder: the app routes decide
        return UIPlan(kind="open_item", say=f"I don't see {_speakable(intent.name)}.")
    if len(ranked) > 1 and ranked[0][0] - ranked[1][0] < ITEM_MARGIN:
        a, b = ranked[0][1], ranked[1][1]
        _PENDING["options"], _PENDING["ts"] = [a, b], float(now)
        return UIPlan(kind="open_item", say=_choice_question(a, b))
    best = ranked[0][1]
    remember_item(str(best), now)
    return UIPlan(kind="open_item", tool_calls=[_call("open_file", path=str(best))])


def note_item_mention(utterance: str, *, front_app: str | None, home: Any, now: float) -> None:
    """A bare item name said in Finder ("Agentic Hackathon") becomes "this" for the next turn."""
    if _front(front_app) != "finder":
        return
    words = _WORD_RE.findall(str(utterance or "").lower())
    if not 1 <= len(words) <= 5:
        return
    ranked = match_items(str(utterance), "", list_items(home, ""))
    if ranked and (len(ranked) == 1 or ranked[0][0] - ranked[1][0] >= ITEM_MARGIN):
        remember_item(str(ranked[0][1]), now)


def finder_click_to_open(
    utterance: str, calls: Sequence[ParsedToolCall], elements: Sequence[Any], *, front_app: str | None, home: Any,
    now: float = 0.0,
) -> list[ParsedToolCall]:
    """Rule 3: a model click on a Finder AXImage / AXCell under an "open" intent opens the item by path."""
    if _front(front_app) != "finder" or not re.search(r"\bopen\b", str(utterance or ""), re.IGNORECASE):
        return list(calls)
    by_ref = {str(getattr(el, "ref", "")): el for el in elements or ()}
    items: list[Any] | None = None
    out: list[ParsedToolCall] = []
    for call in calls:
        el = by_ref.get(str(call.arguments.get("ref", ""))) if call.name == "click" else None
        if el is not None and _el_role(el) in {"aximage", "axcell", "axrow", "axstatictext", "axtextfield"} and _el_title(el):
            if items is None:
                items = list_items(home, "")
            title = _el_title(el)
            hit = next((it for it in items if it.name == title), None)
            if hit is None:
                ranked = match_items(title, "", items)
                hit = ranked[0][1] if ranked and ranked[0][0] >= 0.95 else None
            if hit is not None:
                remember_item(str(hit), now)
                out.append(_call("open_file", path=str(hit)))
                continue
        out.append(call)
    return out


# ---------------------------------------------------------------- plan

ResnapshotFn = Callable[[str, int], Awaitable[Sequence[Any] | None]]


@dataclass(slots=True)
class UIPlan:
    kind: str
    tool_calls: list[ParsedToolCall] = field(default_factory=list)
    say: str = ""
    query: str = ""
    expect_url_change: bool = False


def _call(name: str, **args: Any) -> ParsedToolCall:
    return ParsedToolCall(name=name, arguments=dict(args), raw="ui_intents", format="ui_intents")


def _speakable(label: str) -> str:
    words = label.strip(" .,!?\"'").split()
    return " ".join(words[:5]) or "that"


async def _resnap(resnapshot: ResnapshotFn | None, goal: str) -> Sequence[Any] | None:
    if resnapshot is None:
        return None
    try:
        return await resnapshot(goal, RESNAPSHOT_MAX_ELEMENTS)
    except Exception:  # noqa: BLE001
        return None


async def plan_turn(
    utterance: str,
    *,
    front_app: str | None,
    active_url: str | None,
    elements: Sequence[Any],
    resnapshot: ResnapshotFn | None = None,
    last_site: str | None = None,
    home: Any = None,
    now: float = 0.0,
) -> UIPlan | None:
    """Return a deterministic plan for the utterance, or None to let the model decide.

    `last_site` is a search site Bip opened in the last `LAST_SITE_TTL_SEC` seconds.
    """
    text = " ".join(str(utterance or "").split())
    if not text or is_question(text):
        return None
    front = _front(front_app)
    elements = list(elements or ())

    # M7: dates in Calendar never become clicks on "Day" / "Month".
    if front == "calendar" and parse_calendar_date(text):
        return UIPlan(kind="calendar", say="I can't pick dates yet.")

    # 0. item 5: open a file or folder by fuzzy name / "this folder" / the answer to "The page or the folder?"
    if home is not None:
        item_plan = plan_open_item(text, front_app=front_app, home=home, elements=elements, now=now)
        if item_plan is not None:
            return item_plan

    # 1. search
    search = parse_search(text)
    if search is not None:
        cur_site = site_from_url(active_url) if is_browser(front_app) else None
        site = search.site or cur_site
        if site is not None:
            return UIPlan(
                kind="search",
                tool_calls=[_call("web_search", site=site, query=search.query)],
                query=search.query,
                expect_url_change=True,
            )
        if is_system_settings(front_app):
            fld = find_search_field(elements)
            if fld is None:
                fresh = await _resnap(resnapshot, "search")
                fld = find_search_field(fresh or ())
            if fld is None:
                return UIPlan(kind="search", say="I don't see the search field.")
            return UIPlan(
                kind="search",
                tool_calls=[_call("type_text", ref=fld.ref, text=search.query, submit=False)],
                query=search.query,
            )
        if is_browser(front_app):
            fld = find_search_field(elements)
            if fld is None:
                fresh = await _resnap(resnapshot, "search")
                fld = find_search_field(fresh or ())
            if fld is not None:
                return UIPlan(
                    kind="search",
                    tool_calls=[_call("type_text", ref=fld.ref, text=search.query, submit=True)],
                    query=search.query,
                    expect_url_change=True,
                )
            # Only the address bar (or nothing): a Google results URL does the same, verified.
            return UIPlan(
                kind="search",
                tool_calls=[_call("web_search", site="google", query=search.query)],
                query=search.query,
                expect_url_change=True,
            )
        # Another app (Finder, Mail, ...): its own search semantics stay with the model.
        return None

    # 1b. item 8: "Music" right after Bip opened YouTube, or while a search site is front
    bare = parse_bare_query(text)
    if bare is not None:
        front_site = site_from_url(active_url) if is_browser(front_app) else None
        site = front_site or (last_site if (is_browser(front_app) or not front) else None)
        if site is not None:
            return UIPlan(
                kind="search",
                tool_calls=[_call("web_search", site=site, query=bare)],
                query=bare,
                expect_url_change=True,
            )

    # 2. write / type into the front app's field (supervisor 09:36 cases)
    if front not in {"notes", ""} and not _OPEN_THEN_RE.match(text):  # "open notes and write X": the compound route
        body = parse_write(text)
        if body is not None:
            fld = find_composer(elements)
            fresh = None
            if fld is None:
                fresh = await _resnap(resnapshot, "message text field")
                fld = find_composer(fresh or ())
            if fld is None:
                if not elements and not fresh:
                    return None  # no snapshot at all: the focused-typing path decides
                return UIPlan(kind="type", say="I don't see a text field.")
            return UIPlan(kind="type", tool_calls=[_call("type_text", ref=fld.ref, text=body, submit=False)])

    # 3a. "click on it": re-resolve the element Bip found or clicked last, by label, in a fresh snapshot
    if _DEICTIC_CLICK_RE.search(text):
        last = last_clicked_label(now)
        if not last:
            return UIPlan(kind="click", say="Which one?")
        fresh = await _resnap(resnapshot, last)
        pool = list(fresh) if fresh else elements
        el, _score, unique = best_label_match(last, pool)
        if el is not None and unique:
            return UIPlan(kind="click", tool_calls=[_call("click", ref=el.ref)])
        return UIPlan(kind="click", say=f"I don't see {_speakable(last)}.")

    # 3. click by label
    click = parse_click(text)
    if click is None:
        if home is not None:
            note_item_mention(text, front_app=front_app, home=home, now=now)
        return None
    if is_system_settings(front_app) and not click.hard:
        return None  # panes ("go to VPN", "open Bluetooth") belong to the desktop_control route
    if not click.hard and front in {"finder", ""}:
        return None  # Finder folders and "open <app>" stay with their routes
    if not click.hard and set(_WORD_RE.findall((click.raw or click.label).lower())) & _SOFT_DENY:
        return None  # "open a window one more", "open a new tab": window/app routes
    el, _score, unique = best_label_match(click.label, elements)
    fresh = None
    if el is None or not unique:
        fresh = await _resnap(resnapshot, click.label)
        if fresh:
            el, _score, unique = best_label_match(click.label, fresh)
    if not elements and not fresh:
        return None  # no snapshot at all: nothing to ground a label in
    if el is not None and unique:
        return UIPlan(kind="click", tool_calls=[_call("click", ref=el.ref)])
    if click.hard:
        return UIPlan(kind="click", say=f"I don't see {_speakable(click.label)}.")
    return None  # soft verb ("open Slack"): the model or app routes decide


def verify_plan(plan: UIPlan, *, before_url: str, after_url: str, elements: Sequence[Any]) -> bool:
    """Search effect check: the URL changed (or carries the query), or a field holds the query."""
    if not plan.query:
        return True
    q = _norm(plan.query)
    if after_url and after_url != before_url:
        return True
    if q and q in _norm(unquote_plus(after_url or "")):
        return True
    for el in elements or ():
        if _el_role(el) in TEXT_ROLES and q and q in _norm(_el_title(el)):
            return True
    return not plan.expect_url_change


# ---------------------------------------------------------------- guards

__all__ = ["TOOL_NAMES", "GuardResult", "UIPlan", "guard_tool_calls", "plan_turn", "verify_plan"]


@dataclass(slots=True)
class GuardResult:
    calls: list[ParsedToolCall]
    line: str = ""
    blocked: list[tuple[str, str]] = field(default_factory=list)  # (tool, reason)


def _chord_mentioned(keys: str, utterance: str) -> bool:
    words = set(_WORD_RE.findall(utterance.lower()))
    parts = [p for p in re.split(r"[+\s-]+", keys.lower()) if p]
    alias = {"cmd": {"cmd", "command"}, "ctrl": {"ctrl", "control"}, "alt": {"alt", "option"},
             "opt": {"option", "alt"}, "esc": {"esc", "escape"}, "return": {"return", "enter"},
             "enter": {"enter", "return"}}
    return any(words & alias.get(p, {p}) for p in parts)


def guard_tool_calls(
    utterance: str,
    calls: Sequence[ParsedToolCall],
    elements: Sequence[Any],
    *,
    front_app: str | None = None,
    home: Any = None,
    now: float = 0.0,
) -> GuardResult:
    """Drop unsafe model tool calls; when anything is dropped and nothing is left, say one line."""
    text = " ".join(str(utterance or "").split())
    if home is not None:  # item 5 rule 3: a Finder item is opened by path, never by a click
        calls = finder_click_to_open(text, calls, elements, front_app=front_app, home=home, now=now)
    by_ref = {str(getattr(el, "ref", "")): el for el in elements or ()}
    question = is_question(text)
    typing = has_typing_intent(text)
    write_intent = parse_write(text) is not None or bool(
        re.match(r"^\s*(?:(?:cool|ok|okay|so|now|please)[,\s]+)*(?:write|type|message|note|say|ask|reply)\b", text, re.IGNORECASE)
    )
    click_intent = parse_click(text)
    meta = is_meta_talk(text)
    bare = parse_bare_query(text) is not None and len(_WORD_RE.findall(text)) <= 2
    kept: list[ParsedToolCall] = []
    blocked: list[tuple[str, str]] = []
    for call in calls:
        name = call.name
        args = dict(call.arguments or {})
        reason = ""
        if meta:
            reason = "meta_talk"
        elif (
            name in {"web_answer", "web_search"}
            and len(calls) <= 2
            and not query_from_utterance(str(args.get("query", "")), text)
        ):
            reason = "stale_query"
        elif bare and name in {"click", "invoke_menu", "press_keys", "type_text", "scroll"}:
            reason = "bare_word"
        elif question and name in {"click", "press_keys", "type_text", "scroll"}:
            reason = "question"
        elif name == "click":
            el = by_ref.get(str(args.get("ref", "")))
            if write_intent:
                reason = "write_intent"
            elif el is not None and _el_role(el) in CONTAINER_ROLES:
                reason = "container"
            elif el is not None and not _el_title(el):
                reason = "empty_label"
            elif el is not None and click_intent is not None and score_label(click_intent.label, _el_title(el)) <= 0.0:
                reason = "label_mismatch"
        elif name == "type_text":
            typed = str(args.get("text", ""))
            if not typing and len(calls) <= 2:  # the 2B model's one-shot picks (M5, M11)
                reason = "no_typing_intent"
            elif similarity(typed, text) >= 0.7:
                reason = "meta_utterance"
        elif name == "press_keys":
            keys = str(args.get("keys", ""))
            if click_intent is not None and click_intent.hard and not _chord_mentioned(keys, text):
                reason = "label_not_chord"
        if reason:
            blocked.append((name, reason))
        else:
            kept.append(call)
    line = ""
    if blocked and not kept:
        reasons = {r for _, r in blocked}
        if "meta_talk" in reasons:
            line = "Got it."
        elif "bare_word" in reasons:
            line = "What should I do with that?"
        elif "stale_query" in reasons:
            line = "What should I look up?"
        elif "question" in reasons:
            line = "I'm not sure."
        elif reasons & {"no_typing_intent", "meta_utterance"}:
            line = "What should I type?"
        elif "write_intent" in reasons:
            line = "I don't see a text field."
        elif click_intent is not None:
            line = f"I don't see {_speakable(click_intent.label)}."
        else:
            line = "I don't see that."
    return GuardResult(calls=kept, line=line, blocked=blocked)
