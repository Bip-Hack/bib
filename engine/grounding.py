"""Deterministic target grounding and verification for Bib UI actions.

The 2B decision model sees up to 60 `{id, role, title}` elements and picks `target_id`.
Small models regularly pick a neighbour ("Documents" for "Downloads"), miss a control
whose title is in another language (German macOS shows "Hintergrundbild" for
"Wallpaper"), or click when the user asked something vague like "click the button".

This module adds a cheap, explainable layer around the model:
- `extract_target_phrase` pulls the object the user named out of the request.
- `rank_candidates` scores visible elements against that phrase with EN/DE aliases.
- `ground_decision` keeps the model's pick when it agrees, repairs it when one element
  is an unambiguous exact match the model missed, and asks a clarifying question when
  several elements match equally well or the referent is missing entirely.
- `labels_match` verifies after execution that the element actually pressed is the one
  Bib announced, so a mis-hit is reported instead of claimed as success.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

# English request word -> titles macOS shows on a German or English system.
UI_ALIASES: dict[str, tuple[str, ...]] = {
    "downloads": ("downloads",),
    "documents": ("dokumente", "documents"),
    "desktop": ("schreibtisch", "desktop"),
    "applications": ("programme", "applications", "apps"),
    "apps": ("programme", "applications"),
    "pictures": ("bilder", "pictures"),
    "music": ("musik", "music"),
    "movies": ("filme", "movies"),
    "home": ("benutzerordner", "home", "privat"),
    "recents": ("zuletzt benutzt", "recents"),
    "airdrop": ("airdrop",),
    "icloud": ("icloud drive", "icloud"),
    "trash": ("papierkorb", "trash"),
    "wallpaper": ("hintergrundbild", "wallpaper"),
    "background": ("hintergrundbild", "wallpaper"),
    "bluetooth": ("bluetooth",),
    "wifi": ("wlan", "wi-fi", "wifi"),
    "wi-fi": ("wlan", "wi-fi"),
    "network": ("netzwerk", "network"),
    "battery": ("batterie", "energie", "battery"),
    "energy": ("energie", "energy"),
    "general": ("allgemein", "general"),
    "accessibility": ("bedienungshilfen", "accessibility"),
    "displays": ("displays", "monitore"),
    "display": ("displays", "monitore"),
    "appearance": ("erscheinungsbild", "appearance"),
    "dark mode": ("erscheinungsbild", "appearance"),
    "sound": ("ton", "sound"),
    "notifications": ("mitteilungen", "notifications"),
    "focus": ("fokus", "focus"),
    "screen time": ("bildschirmzeit", "screen time"),
    "lock screen": ("bildschirm sperren", "sperrbildschirm", "lock screen"),
    "privacy": ("datenschutz & sicherheit", "datenschutz", "privacy"),
    "security": ("datenschutz & sicherheit", "sicherheit", "security"),
    "keyboard": ("tastatur", "keyboard"),
    "mouse": ("maus", "mouse"),
    "trackpad": ("trackpad",),
    "dock": ("schreibtisch & dock", "dock"),
    "menu bar": ("menüleiste", "menu bar"),
    "siri": ("siri",),
    "spotlight": ("spotlight",),
    "users": ("benutzer:innen & gruppen", "benutzer", "users"),
    "passwords": ("passwörter", "passwords"),
    "new note": ("neue notiz", "new note"),
    "note": ("neue notiz", "notiz", "note"),
    "new tab": ("neuer tab", "new tab"),
    "tab": ("neuer tab", "tab"),
    "new folder": ("neuer ordner", "new folder"),
    "share": ("teilen", "share"),
    "search": ("suchen", "suche", "search", "intelligentes suchfeld", "suchfeld"),
    "address bar": ("intelligentes suchfeld", "adressfeld", "address", "smart search field"),
    "url bar": ("intelligentes suchfeld", "adressfeld"),
    "back": ("zurück", "back"),
    "forward": ("weiter", "vorwärts", "forward"),
    "continue": ("fortfahren", "weiter", "continue"),
    "cancel": ("abbrechen", "cancel"),
    "help": ("hilfe", "help"),
    "close": ("schließen", "close"),
    "sidebar": ("seitenleiste", "sidebar"),
    "bookmarks": ("lesezeichen", "bookmarks"),
    "bookmark": ("lesezeichen", "bookmark"),
    "checklist": ("checkliste", "checklist"),
    "table": ("tabelle", "table"),
    "format": ("format",),
    "list view": ("listendarstellung", "list"),
    "icon view": ("symboldarstellung", "icons"),
    "column view": ("spaltendarstellung", "columns"),
    "gallery view": ("galeriedarstellung", "gallery"),
    "tags": ("tags bearbeiten", "tags"),
    "compose": ("neue e-mail", "new message", "verfassen"),
    "reply": ("antworten", "reply"),
    "inbox": ("eingang", "posteingang", "inbox"),
    "settings": ("einstellungen", "settings"),
    "pdf": ("als pdf exportieren", "export as pdf", "export pdf", "pdf"),
    "export": ("als pdf exportieren", "exportieren", "export as pdf", "export"),
    "export pdf": ("als pdf exportieren", "export as pdf", "export pdf"),
    "export as pdf": ("als pdf exportieren", "export as pdf", "export pdf"),
    "file": ("ablage", "datei", "file"),
    "keychain": ("schlüsselbund", "keychain"),
    "wlan": ("wlan", "wi-fi", "wifi"),
    "hintergrundbild": ("hintergrundbild", "wallpaper"),
    "neuer tab": ("neuer tab", "new tab"),
    "neuen tab": ("neuer tab", "new tab"),
    "neue notiz": ("neue notiz", "new note"),
    "papierkorb": ("papierkorb", "trash"),
}

# Where a task starts when its own control is not on screen yet (teach-mode entry points).
TASK_ENTRY_POINTS: dict[str, tuple[str, ...]] = {
    "bookmark": ("teilen", "share", "lesezeichen", "seitenleiste einblenden", "sidebar"),
    "lesezeichen": ("teilen", "share", "seitenleiste einblenden"),
    "new folder": ("aktion", "action", "neuer ordner"),
    "neuer ordner": ("aktion", "action"),
    "rename": ("aktion", "action"),
    "share": ("teilen", "share"),
    "tag": ("tags bearbeiten", "tags"),
    "dark mode": ("erscheinungsbild", "appearance"),
    "turn on bluetooth": ("bluetooth",),
    "bluetooth": ("bluetooth",),
    "wifi": ("wlan", "wi-fi"),
    "wlan": ("wlan", "wi-fi"),
    "screen saver": ("bildschirmschoner", "hintergrundbild"),
    "hintergrundbild": ("hintergrundbild", "wallpaper"),
    "wallpaper": ("hintergrundbild", "wallpaper"),
    "pdf": ("als pdf exportieren", "export as pdf", "ablage", "file", "teilen", "share"),
    "export": ("als pdf exportieren", "export as pdf", "ablage", "file", "teilen", "share"),
    "checklist": ("checkliste", "checklist"),
    "table": ("tabelle", "table"),
}


def task_entry_candidates(prompt: str, elements: list[dict[str, Any]], limit: int = 3) -> list[dict[str, Any]]:
    """Visible controls where a described task usually starts (e.g. Safari bookmarks -> Share)."""
    folded = fold(prompt)
    wanted: list[str] = []
    for task, entries in TASK_ENTRY_POINTS.items():
        if re.search(r"\b" + re.escape(task), folded):
            wanted.extend(e for e in entries if e not in wanted)
    if not wanted:
        return []
    out: list[dict[str, Any]] = []
    for entry in wanted:
        for el in elements:
            if fold(str(el.get("title") or "")) == entry and el not in out:
                out.append(el)
        if len(out) >= limit:
            break
    return out[:limit]

_LEADING_PHRASE_RE = re.compile(
    r"^\s*(?:(?:please|can you|could you|would you|kannst du|bitte)\s+)?"
    r"(?:double[\s-]?click(?: on)?|click(?: on)?|press|tap(?: on)?|hit|open(?: up)?|launch|select|choose|pick|"
    r"toggle|go to|navigate to|show me(?: where)?|point (?:at|to)|highlight|where(?:'s| is| are| can i find| do i| should i)|"
    r"find|focus(?: on)?|switch to|turn on|turn off|enable|disable|klick(?:e)?(?: auf)?|öffne|oeffne|zeig mir|wo ist)\s+",
    re.IGNORECASE,
)
_FILLER_WORDS = {
    "the", "my", "a", "an", "this", "that", "please", "for", "me", "now", "up", "on", "in", "to", "as",
    "button", "folder", "settings", "setting", "pane", "page", "menu", "icon", "tab's", "option",
    "options", "section", "panel", "app", "window", "item", "den", "die", "das", "der", "mein",
    "meine", "einen", "eine", "ein", "ordner", "einstellungen", "bitte", "is", "are", "where", "it", "of",
}
_TOKEN_RE = re.compile(r"[a-z0-9äöüß][a-z0-9äöüß.+\-]*", re.IGNORECASE)

# Roles a user would plausibly mean when they ask to click/open something.
_CLICKABLE_ROLES = {
    "AXButton", "AXLink", "AXRow", "AXCell", "AXMenuItem", "AXMenuButton", "AXPopUpButton",
    "AXRadioButton", "AXCheckBox", "AXTab", "AXToolbarButton", "AXDockItem", "AXDisclosureTriangle",
    "AXSegmentedControl", "AXMenuBarItem", "AXSwitch",
}
_TEXT_INPUT_ROLES = {"AXTextField", "AXSearchField", "AXTextArea", "AXComboBox"}


def fold(text: str) -> str:
    """Lowercase, strip accents except German umlauts kept as-is, collapse whitespace."""
    lowered = unicodedata.normalize("NFKC", text or "").lower()
    lowered = lowered.replace("­", "")  # soft hyphen (System­einstellungen)
    lowered = lowered.replace("…", "").rstrip(".")
    return re.sub(r"\s+", " ", lowered).strip()


def tokens(text: str) -> list[str]:
    return [t for t in _TOKEN_RE.findall(fold(text)) if t]


def extract_target_phrase(prompt: str) -> str:
    """Return the object the user named: "open the wallpaper settings" -> "wallpaper"."""
    text = fold(prompt).rstrip(" .!?")
    text = re.sub(r"^(?:hey|hi|ok|okay)?\s*(?:bib|big|bip)[,\s]+", "", text)
    text = _LEADING_PHRASE_RE.sub("", text, count=1)
    text = re.sub(r"\b(?:for me|right now|please|bitte|in (?:finder|safari|notes|mail|settings))\b", " ", text)
    words = [w for w in tokens(text) if w not in _FILLER_WORDS]
    return " ".join(words).strip()


def _alias_targets(phrase: str) -> list[str]:
    targets = [phrase] if phrase else []
    if phrase in UI_ALIASES:
        targets.extend(UI_ALIASES[phrase])
    for key, aliases in UI_ALIASES.items():
        if " " in key and key in phrase:
            targets.extend(aliases)
    for word in phrase.split():
        if word in UI_ALIASES:
            targets.extend(UI_ALIASES[word])
    seen: list[str] = []
    for t in targets:
        if t and t not in seen:
            seen.append(t)
    return seen


@dataclass
class Candidate:
    element: dict[str, Any]
    score: float
    reason: str


def _score_title(title: str, targets: list[str], phrase_tokens: list[str]) -> tuple[float, str]:
    folded = fold(title)
    if not folded:
        return 0.0, ""
    best = 0.0
    why = ""
    for target in targets:
        if folded == target:
            return 1.0, f"exact:{target}"
        if re.search(r"(^|[^a-z0-9äöüß])" + re.escape(target) + r"($|[^a-z0-9äöüß])", folded):
            # Whole-word containment; shorter titles are more specific.
            score = 0.8 if len(folded) <= len(target) + 14 else 0.6
            if score > best:
                best, why = score, f"contains:{target}"
    if best == 0.0 and phrase_tokens:
        title_tokens = set(tokens(folded))
        overlap = [t for t in phrase_tokens if t in title_tokens]
        if overlap:
            best = 0.35 * len(overlap) / len(phrase_tokens)
            why = f"tokens:{'+'.join(overlap)}"
    return best, why


def rank_candidates(prompt: str, elements: list[dict[str, Any]], *, want_text_input: bool = False) -> list[Candidate]:
    phrase = extract_target_phrase(prompt)
    if not phrase:
        return []
    targets = _alias_targets(phrase)
    phrase_tokens = [t for t in tokens(phrase) if t not in _FILLER_WORDS]
    ranked: list[Candidate] = []
    for el in elements:
        role = str(el.get("role") or "")
        title = str(el.get("title") or el.get("name") or "")
        if not title or title == role:
            continue
        score, why = _score_title(title, targets, phrase_tokens)
        if score <= 0:
            continue
        if want_text_input:
            score += 0.15 if role in _TEXT_INPUT_ROLES else -0.3
        elif role in _CLICKABLE_ROLES:
            score += 0.1
        elif role in {"AXStaticText", "AXHeading", "AXImage"}:
            score -= 0.25
        ranked.append(Candidate(el, round(score, 3), why))
    ranked.sort(key=lambda c: (-c.score, int(c.element.get("id") or 0)))
    return ranked


@dataclass
class GroundingResult:
    decision: dict[str, Any]
    status: str  # agreed | repaired | filled | clarify | untouched
    note: str = ""
    options: list[str] = field(default_factory=list)


_UI_TARGET_ACTIONS = {"click", "double_click", "point", "highlight"}


def _distinct_titles(cands: list[Candidate], limit: int = 3) -> list[str]:
    out: list[str] = []
    for c in cands:
        title = str(c.element.get("title") or "").strip()
        if title and title not in out:
            out.append(title)
        if len(out) >= limit:
            break
    return out


def ground_decision(
    decision: dict[str, Any],
    prompt: str,
    elements: list[dict[str, Any]],
) -> GroundingResult:
    """Cross-check the model's target against what the user literally named on screen."""
    action = str(decision.get("action") or "")
    if action not in _UI_TARGET_ACTIONS and action != "type":
        return GroundingResult(decision, "untouched")
    if decision.get("risk") == "high_2fa" or action == "confirm_2fa":
        return GroundingResult(decision, "untouched")

    by_id = {int(el["id"]): el for el in elements if "id" in el}
    want_input = action == "type"
    if want_input:
        return _ground_type_target(decision, prompt, elements, by_id)
    ranked = rank_candidates(prompt, elements, want_text_input=want_input)
    if not ranked:
        return GroundingResult(decision, "untouched")

    top = ranked[0]
    model_id = decision.get("target_id")
    model_el = by_id.get(model_id) if isinstance(model_id, int) else None
    model_score = next((c.score for c in ranked if c.element is model_el), 0.0) if model_el is not None else 0.0

    strong = [c for c in ranked if c.score >= 0.75]
    if model_el is not None and model_score >= max(0.75, top.score - 0.05):
        return GroundingResult(decision, "agreed", f"model target matches ({model_score})")

    if strong:
        # Exact title hits are all aliases of the same thing the user named ("Programme" and
        # "Applications" are both the Applications folder), so the first one in reading order wins.
        exact = [c for c in strong if c.reason.startswith("exact:")]
        if exact:
            top = min(exact, key=lambda c: (-round(c.score, 1), int(c.element.get("id") or 0)))
        same_title = {fold(str(c.element.get("title") or "")) for c in strong if c.score >= strong[0].score - 0.05}
        if not exact and len(same_title) > 1:
            return GroundingResult(
                decision,
                "clarify",
                "several equally good matches",
                options=_distinct_titles([c for c in strong if c.score >= strong[0].score - 0.05]),
            )
        repaired = dict(decision)
        repaired["target_id"] = int(top.element["id"])
        if action in {"point", "highlight"} and not re.search(r"\b(where|show|point|highlight|zeig|wo)\b", prompt, re.I):
            repaired["action"] = "click"
        status = "filled" if model_el is None else "repaired"
        return GroundingResult(repaired, status, f"{top.reason} beats model pick {model_id}")

    return GroundingResult(decision, "untouched", "no strong lexical match")


_SEARCH_BUTTON_RE = re.compile(r"^(?:suchen|search|suche)$", re.IGNORECASE)


def _ground_type_target(
    decision: dict[str, Any],
    prompt: str,
    elements: list[dict[str, Any]],
    by_id: dict[int, dict[str, Any]],
) -> GroundingResult:
    """Keystrokes must land in a text input: retarget, or open the search field first."""
    model_id = decision.get("target_id")
    model_el = by_id.get(model_id) if isinstance(model_id, int) else None
    inputs = [el for el in elements if str(el.get("role") or "") in _TEXT_INPUT_ROLES]
    if model_el is not None and str(model_el.get("role") or "") in _TEXT_INPUT_ROLES:
        return GroundingResult(decision, "agreed", "model picked a text input")
    ranked_inputs = [c for c in rank_candidates(prompt, inputs, want_text_input=True) if c.score >= 0.6]
    if ranked_inputs:
        repaired = {**decision, "target_id": int(ranked_inputs[0].element["id"])}
        return GroundingResult(repaired, "repaired", f"typed into named input {ranked_inputs[0].reason}")
    if len(inputs) == 1:
        repaired = {**decision, "target_id": int(inputs[0]["id"])}
        return GroundingResult(repaired, "repaired", "only text input on screen")
    if not inputs and re.search(r"\b(?:search|such)", prompt or "", re.IGNORECASE):
        button = next((el for el in elements if _SEARCH_BUTTON_RE.match(str(el.get("title") or "").strip())), None)
        if button is not None:
            return GroundingResult(
                decision,
                "needs_search_field",
                "open the search field first",
                options=[str(button.get("title") or "")],
            )
    # Never "type into" a button or row: fall back to whatever input has focus.
    untargeted = {**decision, "target_id": None}
    return GroundingResult(untargeted, "untouched", "no text input target; typing into focus")


def clarify_options_for_vague(elements: list[dict[str, Any]], limit: int = 3) -> list[str]:
    """Pick a few visible, nameable controls to offer when the user said "click it"."""
    out: list[str] = []
    for el in elements:
        role = str(el.get("role") or "")
        title = str(el.get("title") or "").strip()
        if role not in _CLICKABLE_ROLES or not title or title == role or title.startswith("AX"):
            continue
        if len(title) > 32 or title in out:
            continue
        out.append(title)
        if len(out) >= limit:
            break
    return out


def labels_match(announced: str, pressed: str | None) -> bool:
    """True when the element actually pressed is the one Bib announced (tolerant of truncation)."""
    if not pressed:
        return True  # backend could not read a label back; nothing contradicts the plan
    a = fold(announced)
    p = fold(pressed)
    if not a:
        return True
    return a == p or a in p or p in a or bool(set(tokens(a)) & set(tokens(p)))


_BROWSER_APPS = ("safari", "google chrome", "chrome", "arc", "firefox", "brave", "microsoft edge", "edge", "orion")
_BROWSER_SEARCH_RE = re.compile(
    r"^\s*(?:(?:please|can you|could you)\s+)?(?:search(?: the web)?(?: for)?|look up|google|go to|open|navigate to|visit|"
    r"such(?:e)?(?: nach)?|geh(?:e)? (?:auf|zu))\s+(?P<query>.+?)\s*[.!?]*$",
    re.IGNORECASE,
)
_URLISH_RE = re.compile(r"^[\w-]+(?:\.[\w-]+)+(?:/\S*)?$")
_ADDRESS_FIELD_RE = re.compile(r"such|search|address|adress|url|smart", re.IGNORECASE)


def browser_search_decision(prompt: str, app_name: str, elements: list[dict[str, Any]]) -> dict[str, Any] | None:
    """In a browser, "search for X" / "go to apple.com" means: type X into the address field, press Return.

    Returns a Contract v2 `type` decision (text ends with a newline, which plov-ax sends as Return),
    or None when the frontmost app is not a browser or the request names a visible control instead.
    """
    if not any(name in fold(app_name) for name in _BROWSER_APPS):
        return None
    match = _BROWSER_SEARCH_RE.match(prompt or "")
    if not match:
        return None
    query = match.group("query").strip().strip("'\"")
    if not query:
        return None
    verb = fold(prompt).split(" ", 1)[0]
    if verb in {"open", "visit", "navigate"} and not _URLISH_RE.match(query):
        # "open a new tab" / "open Downloads" are UI requests, not navigation.
        return None
    field_el = next(
        (
            el
            for el in elements
            if str(el.get("role") or "") in {"AXTextField", "AXSearchField", "AXComboBox"}
            and _ADDRESS_FIELD_RE.search(str(el.get("title") or ""))
        ),
        None,
    )
    if field_el is None:
        return None
    return {
        "action": "type",
        "target_id": int(field_el["id"]),
        "text": f"{query}\n",
        "keys": None,
        "query": None,
        "risk": "safe",
    }


_DIRECT_VERB_RE = re.compile(
    r"^\s*(?:(?:please|can you|could you|bitte)\s+)?(?:click(?: on)?|press|tap|hit|open|create|select|choose|switch to|go to|"
    r"show me|where(?:'s| is| are| can i find| do i)|point (?:at|to)|highlight|"
    r"klick(?:e)?(?: auf)?|öffne|oeffne|erstell(?:e)?|zeig mir|wo (?:ist|finde ich|kann ich))\b",
    re.IGNORECASE,
)
_POINT_VERB_RE = re.compile(r"\b(?:where|show me|point|highlight|zeig mir|wo (?:ist|finde ich|kann ich))\b", re.IGNORECASE)


def direct_decision(prompt: str, elements: list[dict[str, Any]]) -> dict[str, Any] | None:
    """"Open Bluetooth" with a visible "Bluetooth" control needs no model call at all.

    Only fires for a short imperative whose whole object phrase exactly names one visible
    concept (aliases included); everything else goes to the decision model.
    """
    if not _DIRECT_VERB_RE.match(prompt or "") or len((prompt or "").split()) > 8:
        return None
    phrase = extract_target_phrase(prompt)
    if not phrase or len(phrase.split()) > 3:
        return None
    exact = [c for c in rank_candidates(prompt, elements) if c.reason.startswith("exact:") and c.score >= 1.0]
    if not exact:
        return None
    top = min(exact, key=lambda c: int(c.element.get("id") or 0))
    return {
        "action": "point" if _POINT_VERB_RE.search(prompt) else "click",
        "target_id": int(top.element["id"]),
        "text": None,
        "keys": None,
        "query": None,
        "risk": "safe",
    }


# Standard commands whose keyboard shortcut is more reliable than clicking their toolbar button
# (Safari's "New Tab" item exposes no AXPress, and window-top clicks can land on overlays).
_COMMAND_SHORTCUTS: dict[str, tuple[tuple[str, ...], str]] = {
    "new tab": (("safari", "google chrome", "chrome", "arc", "firefox", "brave browser"), "cmd+t"),
    "neuer tab": (("safari", "google chrome", "chrome", "arc", "firefox", "brave browser"), "cmd+t"),
    "new note": (("notes", "notizen"), "cmd+n"),
    "neue notiz": (("notes", "notizen"), "cmd+n"),
    "new folder": (("finder",), "cmd+shift+n"),
    "neuer ordner": (("finder",), "cmd+shift+n"),
    "suchen": (("finder",), "cmd+f"),
    "search": (("finder",), "cmd+f"),
}


def command_shortcut(app_name: str, label: str) -> str | None:
    """Keyboard shortcut for a well-known command button in this app, if one exists."""
    entry = _COMMAND_SHORTCUTS.get(fold(label).strip())
    if entry is None:
        return None
    apps, keys = entry
    return keys if fold(app_name).strip() in apps else None
