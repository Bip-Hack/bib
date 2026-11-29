"""Bib browser mode: drive Safari and Chrome on macOS through AppleScript + the AXWebArea tree.

Navigation (open URL, tabs, back/forward, reload) goes through each browser's AppleScript
dictionary because it is exact and needs no page access. Everything that touches page
content (reading text, finding, clicking, filling) goes through the browser's own
accessibility tree via `plov-ax web-dump` / `plov-ax web-act`, because Chrome and Safari
ship with "Allow JavaScript from Apple Events" switched off and Bib must work without
asking people to flip developer settings.

Policy lives here too, so the server and tests share one source of truth:
- Opening sites and searching need the network and are labelled online.
- Reading, summarising, finding, scrolling and tab switching work on already loaded pages
  without the network and are labelled offline.
- Clicks, field fills and form submits always wait for the approval card. Payments,
  sending, destructive actions and credential submits additionally require 2FA.
- Bib never types into password, code or card fields, confirmed or not.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import socket
import subprocess
import time
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable, Literal

ENGINE_DIR = Path(__file__).resolve().parent
DEFAULT_PLOV_AX_BIN = ENGINE_DIR / "bin" / "plov-ax"

BrowserDialect = Literal["chrome", "safari"]
IntentKind = Literal[
    "open",
    "search",
    "summarize",
    "read",
    "scroll",
    "back",
    "forward",
    "reload",
    "new_tab",
    "switch_tab",
    "list_tabs",
    "find",
    "click",
    "fill",
    "submit",
    "guide",
]
RiskLevel = Literal["safe", "approval", "high_2fa"]

@dataclass(frozen=True)
class BrowserSpec:
    bundle_id: str
    app_name: str
    dialect: BrowserDialect


BROWSERS: dict[str, BrowserSpec] = {
    spec.bundle_id: spec
    for spec in (
        BrowserSpec("com.google.Chrome", "Google Chrome", "chrome"),
        BrowserSpec("com.google.Chrome.canary", "Google Chrome Canary", "chrome"),
        BrowserSpec("org.chromium.Chromium", "Chromium", "chrome"),
        BrowserSpec("com.brave.Browser", "Brave Browser", "chrome"),
        BrowserSpec("com.microsoft.edgemac", "Microsoft Edge", "chrome"),
        BrowserSpec("com.apple.Safari", "Safari", "safari"),
        BrowserSpec("com.apple.SafariTechnologyPreview", "Safari Technology Preview", "safari"),
    )
}
_BROWSER_BY_SPOKEN_NAME: dict[str, str] = {
    "chrome": "com.google.Chrome",
    "google chrome": "com.google.Chrome",
    "safari": "com.apple.Safari",
    "brave": "com.brave.Browser",
    "edge": "com.microsoft.edgemac",
}


# ---------------------------------------------------------------------------
# Sites and search templates
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SiteSpec:
    key: str
    label: str
    home_url: str
    search_url: str | None = None


_SITES: tuple[tuple[tuple[str, ...], SiteSpec], ...] = (
    (("google flights", "flights"), SiteSpec("google_flights", "Google Flights", "https://www.google.com/travel/flights", "https://www.google.com/travel/flights?q={q}")),
    (("google maps", "maps"), SiteSpec("google_maps", "Google Maps", "https://www.google.com/maps", "https://www.google.com/maps/search/{q}")),
    (("google news",), SiteSpec("google_news", "Google News", "https://news.google.com/", "https://news.google.com/search?q={q}")),
    (("google drive", "drive"), SiteSpec("google_drive", "Google Drive", "https://drive.google.com/", "https://drive.google.com/drive/search?q={q}")),
    (("google docs",), SiteSpec("google_docs", "Google Docs", "https://docs.google.com/", None)),
    (("google calendar",), SiteSpec("google_calendar", "Google Calendar", "https://calendar.google.com/", None)),
    (("google translate", "translate"), SiteSpec("google_translate", "Google Translate", "https://translate.google.com/", "https://translate.google.com/?text={q}")),
    (("gmail", "google mail"), SiteSpec("gmail", "Gmail", "https://mail.google.com/", "https://mail.google.com/mail/u/0/#search/{q}")),
    (("google", "the web", "web", "internet", "the internet", "online"), SiteSpec("google", "Google", "https://www.google.com/", "https://www.google.com/search?q={q}")),
    (("youtube", "yt"), SiteSpec("youtube", "YouTube", "https://www.youtube.com/", "https://www.youtube.com/results?search_query={q}")),
    (("wikipedia", "wiki"), SiteSpec("wikipedia", "Wikipedia", "https://en.wikipedia.org/", "https://en.wikipedia.org/w/index.php?search={q}")),
    (("github",), SiteSpec("github", "GitHub", "https://github.com/", "https://github.com/search?q={q}")),
    (("amazon",), SiteSpec("amazon", "Amazon", "https://www.amazon.de/", "https://www.amazon.de/s?k={q}")),
    (("reddit",), SiteSpec("reddit", "Reddit", "https://www.reddit.com/", "https://www.reddit.com/search/?q={q}")),
    (("hacker news", "hn"), SiteSpec("hacker_news", "Hacker News", "https://news.ycombinator.com/", "https://hn.algolia.com/?q={q}")),
    (("duckduckgo", "ddg"), SiteSpec("duckduckgo", "DuckDuckGo", "https://duckduckgo.com/", "https://duckduckgo.com/?q={q}")),
    (("bing",), SiteSpec("bing", "Bing", "https://www.bing.com/", "https://www.bing.com/search?q={q}")),
    (("stack overflow", "stackoverflow"), SiteSpec("stack_overflow", "Stack Overflow", "https://stackoverflow.com/", "https://stackoverflow.com/search?q={q}")),
    (("linkedin",), SiteSpec("linkedin", "LinkedIn", "https://www.linkedin.com/", "https://www.linkedin.com/search/results/all/?keywords={q}")),
    (("twitter", "x.com"), SiteSpec("x", "X", "https://x.com/", "https://x.com/search?q={q}")),
    (("outlook", "outlook web"), SiteSpec("outlook", "Outlook", "https://outlook.live.com/", None)),
    (("whatsapp web",), SiteSpec("whatsapp_web", "WhatsApp Web", "https://web.whatsapp.com/", None)),
    (("netflix",), SiteSpec("netflix", "Netflix", "https://www.netflix.com/", "https://www.netflix.com/search?q={q}")),
    (("booking", "booking.com"), SiteSpec("booking", "Booking.com", "https://www.booking.com/", "https://www.booking.com/searchresults.html?ss={q}")),
    (("ebay",), SiteSpec("ebay", "eBay", "https://www.ebay.de/", "https://www.ebay.de/sch/i.html?_nkw={q}")),
)
_SITE_BY_ALIAS: dict[str, SiteSpec] = {alias: spec for aliases, spec in _SITES for alias in aliases}
# Longest aliases first so "google flights" wins over "google".
_SITE_ALIASES_LONGEST_FIRST: tuple[str, ...] = tuple(sorted(_SITE_BY_ALIAS, key=len, reverse=True))
# Aliases that also name native apps or generic words only count as sites next to "website"/"in the browser".
_AMBIGUOUS_SITE_ALIASES: frozenset[str] = frozenset({"maps", "drive", "translate", "web", "internet", "the web", "the internet", "online", "flights", "wiki", "yt", "hn"})

_WEB_TLDS = (
    "com|org|net|de|io|ai|dev|app|co|uk|fr|eu|edu|gov|me|tv|info|us|ch|at|nl|es|it|be|se|no|dk|fi|pl|"
    "cz|jp|ca|au|in|br|ru|xyz|tech|site|online|store|news|blog|page|cloud|so|gg|ly|fm|to|sh|tr"
)
_URL_RE = re.compile(
    r"(?P<url>(?:https?://)?(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+(?:" + _WEB_TLDS + r")(?::\d{2,5})?(?:/[^\s]*)?)",
    re.IGNORECASE,
)
_EXPLICIT_URL_RE = re.compile(r"(?P<url>(?:https?|file)://[^\s]+|localhost:\d{2,5}(?:/[^\s]*)?|127\.0\.0\.1:\d{2,5}(?:/[^\s]*)?)", re.IGNORECASE)


def known_sites() -> tuple[SiteSpec, ...]:
    return tuple(spec for _aliases, spec in _SITES)


def resolve_site(name: str) -> SiteSpec | None:
    cleaned = re.sub(r"\s+", " ", name.strip().lower()).strip(" .!?\"'")
    cleaned = re.sub(r"^(?:the|my)\s+", "", cleaned)
    cleaned = re.sub(r"\s+(?:website|site|homepage|page|webseite|web app)$", "", cleaned)
    return _SITE_BY_ALIAS.get(cleaned)


def extract_url(text: str) -> str | None:
    """Return a normalised URL when `text` names one (`gmail.com`, `https://x.y/z`, `localhost:3000`)."""
    match = _EXPLICIT_URL_RE.search(text) or _URL_RE.search(text)
    if not match:
        return None
    raw = match.group("url").rstrip(".,!?)\"'")
    if not re.match(r"^(?:https?|file)://", raw, re.IGNORECASE):
        prefix = "http://" if raw.startswith(("localhost", "127.0.0.1")) else "https://"
        raw = prefix + raw
    return raw


def build_search_url(query: str, site: SiteSpec | None = None) -> str:
    spec = site if site is not None and site.search_url else _SITE_BY_ALIAS["google"]
    assert spec.search_url is not None
    return spec.search_url.format(q=urllib.parse.quote_plus(query.strip()))


def site_domain(host: str) -> str:
    """Last two host labels ("mail.google.com" -> "google.com"); enough to recognise same-site redirects."""
    parts = [part for part in host.split(".") if part]
    return ".".join(parts[-2:]) if len(parts) >= 2 else host


def url_host(url: str | None) -> str:
    if not url:
        return ""
    try:
        return (urllib.parse.urlparse(url).hostname or "").lower()
    except ValueError:
        return ""


# ---------------------------------------------------------------------------
# Intent parsing (deterministic: the local decision model's contract stays frozen)
# ---------------------------------------------------------------------------


@dataclass
class BrowserIntent:
    kind: IntentKind
    # True when the prompt itself names the web, a site or a URL, so it routes to the
    # browser even while another app is frontmost.
    explicit_web: bool = False
    url: str | None = None
    site: SiteSpec | None = None
    query: str | None = None
    label: str | None = None
    role_hint: str | None = None
    text: str | None = None
    field: str | None = None
    direction: str | None = None
    amount: str | None = None
    tab_index: int | None = None
    tab_query: str | None = None
    new_tab: bool = False
    guide_goal: str | None = None
    preferred_bundle_id: str | None = None
    use_profile: bool = False


_POLITE_PREFIX_RE = re.compile(
    r"^(?:(?:hey|ok|okay)\s+(?:bip|bib)[,\s]+|(?:bip|bib)[,\s]+)?(?:(?:can|could|would|will)\s+you\s+|please\s+|pls\s+|kannst du\s+|bitte\s+)*",
    re.IGNORECASE,
)
_TRAILING_POLITE_RE = re.compile(r"[\s,]*(?:please|pls|bitte|for me|thanks|thank you)?[\s.!?]*$", re.IGNORECASE)
_BROWSER_SUFFIX_RE = re.compile(
    r"\s+(?:in|with|using|on|im|mit)\s+(?:the\s+|my\s+|dem\s+)?(?P<browser>google chrome|chrome|safari|brave|edge|browser)(?:\s+browser)?\s*$",
    re.IGNORECASE,
)
_NEW_TAB_SUFFIX_RE = re.compile(r"\s+in\s+(?:a\s+)?new\s+tab\s*$|\s+in\s+(?:einem\s+)?neuen\s+tab\s*$", re.IGNORECASE)
_FOLLOW_UP_SPLIT_RE = re.compile(r"\s*(?:,\s*(?:and\s+)?(?:then\s+)?|\s+and\s+(?:then\s+)?|\s+then\s+|\s+und\s+(?:dann\s+)?|\s*&\s*)", re.IGNORECASE)
_WEB_CONTEXT_RE = re.compile(
    r"\b(?:website|web\s*site|webpage|web\s*page|webseite|homepage|browser|chrome|safari|online|on the web|im internet|url|link)\b",
    re.IGNORECASE,
)
_PAGE_CONTEXT_RE = re.compile(r"\b(?:this|the|current|that|diese[rsnm]?|der|die)\s+(?:page|website|site|web\s*page|article|tab|seite|webseite|artikel)\b", re.IGNORECASE)

_OPEN_VERB_RE = re.compile(
    r"^(?:open(?:\s+up)?|go\s+to|goto|navigate\s+to|visit|browse\s+to|take\s+me\s+to|bring\s+up|pull\s+up|load|"
    r"öffne|oeffne|geh(?:e)?\s+(?:zu|auf)|besuche|ruf(?:e)?)\s+(?P<rest>.+)$",
    re.IGNORECASE,
)
_SEARCH_ON_SITE_RE = re.compile(
    r"^(?:search|look\s+up|lookup|find|check|such(?:e)?|finde)\s+(?:for\s+|nach\s+)?(?P<query>.+?)\s+(?:on|in|at|using|via|auf|bei|in der)\s+(?P<site>[a-z0-9 .]+?)\s*$",
    re.IGNORECASE,
)
_SEARCH_SITE_FOR_RE = re.compile(
    r"^(?:search|such(?:e)?)\s+(?P<site>[a-z0-9 .]+?)\s+(?:for|nach)\s+(?P<query>.+)$",
    re.IGNORECASE,
)
_GOOGLE_IT_RE = re.compile(r"^(?:google|googel|googl(?:e)?\s+for)\s+(?P<query>.+)$", re.IGNORECASE)
_SEARCH_WEB_RE = re.compile(
    r"^(?:search|look\s+up|lookup|such(?:e)?)\s+(?:the\s+(?:web|internet)|online|im\s+internet)\s+(?:for\s+|nach\s+)?(?P<query>.+)$",
    re.IGNORECASE,
)
_SEARCH_GENERIC_RE = re.compile(r"^(?:search|look\s+up|lookup|such(?:e)?)\s+(?:for\s+|nach\s+)?(?P<query>.+)$", re.IGNORECASE)
_FLIGHTS_RE = re.compile(
    r"^(?:find|search|look\s+up|show(?:\s+me)?|check|get(?:\s+me)?|book)\s+(?:for\s+)?(?:cheap\s+|the\s+cheapest\s+)?(?P<query>flights?\s+.+)$",
    re.IGNORECASE,
)

_SUMMARIZE_RE = re.compile(
    r"\b(?:summari[sz]e|summary\s+of|sum\s+up|tl;?\s?dr|recap|zusammenfass\w*|fass\w*\s+.*zusammen|"
    r"what(?:'s|\s+is)\s+(?:this|the|that)\s+(?:page|article|site|website|tab|post)\s+about|"
    r"worum\s+geht\s+es)",
    re.IGNORECASE,
)
_READ_RE = re.compile(
    r"^(?:read|lies)\s+(?:me\s+|mir\s+)?(?:out\s+)?(?:this|the|that|die(?:se)?)\s+(?:page|article|post|seite|artikel)(?:\s+(?:out\s+loud|aloud|vor))?$",
    re.IGNORECASE,
)
_SCROLL_RE = re.compile(
    r"^(?:scroll|page|swipe|scrolle?)\s*(?P<dir>down|up|to\s+the\s+top|to\s+the\s+bottom|to\s+top|to\s+bottom|top|bottom|"
    r"runter|hoch|nach\s+unten|nach\s+oben|ganz\s+nach\s+unten|ganz\s+nach\s+oben)?(?:\s+(?P<amount>a\s+(?:little|bit)|a\s+lot|more|a\s+page|one\s+page|ein\s+bisschen|etwas))?"
    r"(?:\s+(?:on|in)\s+(?:this|the)\s+(?:page|site|tab))?$",
    re.IGNORECASE,
)
_BACK_RE = re.compile(r"^(?:go\s+)?back(?:\s+(?:a\s+page|one\s+page|to\s+the\s+previous\s+page))?$|^(?:previous\s+page|zurück|geh\s+zurück)$", re.IGNORECASE)
_FORWARD_RE = re.compile(r"^(?:go\s+)?forward(?:\s+(?:a\s+page|one\s+page))?$|^(?:next\s+page|vorwärts)$", re.IGNORECASE)
_RELOAD_RE = re.compile(r"^(?:reload|refresh|neu\s+laden|aktualisier\w*)(?:\s+(?:the|this)\s+(?:page|tab|site))?(?:\s+neu)?$", re.IGNORECASE)
_NEW_TAB_RE = re.compile(
    r"^(?:open\s+|make\s+|create\s+|öffne\s+)?(?:a\s+|einen\s+)?new\s+tab(?:\s+(?:with|for|to|and\s+go\s+to|and\s+open)\s+(?P<target>.+))?$|"
    r"^(?:open\s+|öffne\s+)?(?:einen\s+)?neuen\s+tab(?:\s+mit\s+(?P<target_de>.+))?$",
    re.IGNORECASE,
)
_ORDINALS: dict[str, int] = {
    "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9,
    "1st": 1, "2nd": 2, "3rd": 3, "4th": 4, "5th": 5, "erste": 1, "erster": 1, "zweite": 2, "zweiter": 2, "dritte": 3, "dritter": 3,
}
_SWITCH_TAB_RE = re.compile(
    r"^(?:switch|go|change|jump|move|wechsel\w*|geh\w*)\s+(?:back\s+)?(?:to|zu|zum|in)\s+(?:the\s+|den\s+)?"
    r"(?:tab\s+(?:number\s+)?(?P<num>\d+)|(?P<ord>\w+)\s+tab|(?P<named>.+?)\s+tab|tab\s+(?P<named2>.+))$",
    re.IGNORECASE,
)
_NEXT_TAB_RE = re.compile(r"^(?:(?:go\s+to\s+(?:the\s+)?)?(?P<which>next|previous|last)\s+tab|nächster\s+tab|vorheriger\s+tab)$", re.IGNORECASE)
_LIST_TABS_RE = re.compile(r"\b(?:what|which|list|show(?:\s+me)?|welche)\b.*\btabs?\b.*(?:open|offen|have|habe)?|^list\s+tabs$", re.IGNORECASE)
_FIND_RE = re.compile(
    r"^(?:find|search\s+for|look\s+for|locate|highlight|where\s+(?:is|does\s+it\s+say|do\s+they\s+mention)|finde|suche?\s+nach|wo\s+steht)\s+"
    r"[\"'“‘]?(?P<text>.+?)[\"'”’]?\s+(?:on|in|auf)\s+(?:this|the|that|diese[rn]?|der)\s+(?:page|site|website|article|tab|seite|webseite)$",
    re.IGNORECASE,
)
_FIND_QUOTED_RE = re.compile(r"^(?:find|highlight|finde)\s+[\"'“‘](?P<text>.+?)[\"'”’]$", re.IGNORECASE)
_CLICK_RE = re.compile(
    r"^(?:click|press|tap|hit|select|choose|klick(?:e)?|drück(?:e)?|tippe?)\s+(?:on\s+|auf\s+)?(?:the\s+|den\s+|die\s+|das\s+)?"
    r"[\"'“‘]?(?P<label>.+?)[\"'”’]?(?:\s+(?P<role>button|link|tab|checkbox|knopf|schaltfläche|menu|option))?"
    r"(?:\s+(?:on|in|auf)\s+(?:this|the|der|dieser)\s+(?:page|site|seite))?$",
    re.IGNORECASE,
)
_FILL_FORM_RE = re.compile(
    r"^(?:fill|complete|populate|füll\w*)\s+(?:in\s+|out\s+)?(?:this|the|that|das|dieses|my)?\s*(?:form|formular|fields)(?:\s+(?:out|in|aus))?"
    r"(?:\s+(?:with|mit)\s+(?P<what>.+?))?(?:\s+aus)?$",
    re.IGNORECASE,
)
_FILL_FIELD_RE = re.compile(
    r"^(?:fill|set|füll\w*)\s+(?:in\s+|out\s+)?(?:the\s+|das\s+)?(?P<field>.+?)(?:\s+(?:field|box|feld))?\s+(?:with|to|mit)\s+[\"'“‘]?(?P<value>.+?)[\"'”’]?(?:\s+aus)?$",
    re.IGNORECASE,
)
_TYPE_INTO_RE = re.compile(
    r"^(?:type|enter|write|put|tippe?|schreib\w*|gib)\s+[\"'“‘]?(?P<value>.+?)[\"'”’]?\s+(?:into|in|in\s+to|ins|in\s+das|in\s+die)\s+(?:the\s+|das\s+|die\s+)?(?P<field>.+?)(?:\s+(?:field|box|bar|feld))?(?:\s+ein)?$",
    re.IGNORECASE,
)
_SUBMIT_RE = re.compile(
    r"^(?:submit|send|absenden|abschicken|schick\w*)\s+(?:this|the|that|das|dieses)?\s*(?:form|formular)(?:\s+(?:off|ab))?$|^(?:submit\s+it|absenden)$",
    re.IGNORECASE,
)
_SHOW_HOW_RE = re.compile(
    r"^(?:show\s+me\s+how\s+(?:to|do\s+i|i\s+can)|how\s+do\s+i|how\s+can\s+i|how\s+to|teach\s+me\s+(?:how\s+)?to|"
    r"zeig(?:e)?\s+mir\s+wie\s+(?:ich|man)?|wie\s+(?:kann\s+ich|mache\s+ich))\s+(?P<goal>.+?)(?:\s+(?:in|on|auf)\s+(?P<site>[a-z0-9 .]+?))?$",
    re.IGNORECASE,
)
_PROFILE_HINT_RE = re.compile(r"\b(?:my|me|mein\w*)\b.*\b(?:name|email|e-mail|details|info|data|daten)\b|^(?:my\s+)?(?:name|details)$", re.IGNORECASE)


def _clean_prompt(prompt: str) -> str:
    text = re.sub(r"\s+", " ", (prompt or "").strip())
    text = _POLITE_PREFIX_RE.sub("", text)
    text = _TRAILING_POLITE_RE.sub("", text)
    return text.strip()


def _strip_browser_suffix(text: str) -> tuple[str, str | None]:
    match = _BROWSER_SUFFIX_RE.search(text)
    if not match:
        return text, None
    spoken = match.group("browser").lower()
    return text[: match.start()].strip(), _BROWSER_BY_SPOKEN_NAME.get(spoken)


def _resolve_open_target(target: str, *, web_context: bool) -> tuple[str | None, SiteSpec | None]:
    """Map 'gmail', 'gmail.com', 'the YouTube website' to a URL. Unknown names only resolve with web context."""
    url = extract_url(target)
    if url:
        return url, None
    site = resolve_site(target)
    if site is not None:
        cleaned = re.sub(r"\s+(?:website|site|homepage|page|webseite)$", "", target.strip().lower())
        cleaned = re.sub(r"^(?:the|my)\s+", "", cleaned)
        if cleaned in _AMBIGUOUS_SITE_ALIASES and not web_context:
            return None, None
        return site.home_url, site
    if web_context:
        name = re.sub(r"\s+(?:website|site|homepage|page|webseite)$", "", target.strip(), flags=re.IGNORECASE)
        name = re.sub(r"^(?:the|my)\s+", "", name, flags=re.IGNORECASE)
        if name:
            return build_search_url(name), None
    return None, None


def _parse_follow_up(rest: str, site: SiteSpec | None) -> BrowserIntent | None:
    """Parse the clause after 'open X and ...' relative to the site that was just opened."""
    rest = _clean_prompt(rest)
    if not rest:
        return None
    how = _SHOW_HOW_RE.match(rest)
    if how:
        return BrowserIntent(kind="guide", explicit_web=True, site=site, guide_goal=how.group("goal").strip())
    for pattern in (_SEARCH_GENERIC_RE,):
        match = pattern.match(rest)
        if match and site is not None and site.search_url:
            return BrowserIntent(kind="search", explicit_web=True, site=site, query=match.group("query").strip())
    nested = parse_browser_intent(rest)
    if nested is not None:
        nested.explicit_web = True
        return nested
    # Anything else after opening a site is a "help me do X here" request.
    return BrowserIntent(kind="guide", explicit_web=True, site=site, guide_goal=rest)


def parse_browser_intent(prompt: str) -> BrowserIntent | None:
    """Deterministically map a prompt to a browser intent, or None when it is not about the browser."""
    text = _clean_prompt(prompt)
    if not text or len(text) > 400:
        return None
    text, preferred_browser = _strip_browser_suffix(text)
    web_context = bool(_WEB_CONTEXT_RE.search(prompt or "")) or preferred_browser is not None
    page_context = bool(_PAGE_CONTEXT_RE.search(prompt or ""))

    def finish(intent: BrowserIntent) -> BrowserIntent:
        intent.preferred_bundle_id = intent.preferred_bundle_id or preferred_browser
        if preferred_browser is not None:
            intent.explicit_web = True
        return intent

    # --- Page-relative commands first: they never load anything new. ---
    if _SUMMARIZE_RE.search(text) and (page_context or web_context or len(text.split()) <= 4):
        return finish(BrowserIntent(kind="summarize", explicit_web=page_context and web_context))
    if _READ_RE.match(text):
        return finish(BrowserIntent(kind="read"))
    match = _SCROLL_RE.match(text)
    if match:
        raw_dir = (match.group("dir") or "down").lower()
        if any(token in raw_dir for token in ("top", "oben", "hoch", "up")):
            direction = "top" if any(token in raw_dir for token in ("top", "ganz")) else "up"
        else:
            direction = "bottom" if any(token in raw_dir for token in ("bottom", "ganz")) else "down"
        raw_amount = (match.group("amount") or "").lower()
        amount = "small" if any(t in raw_amount for t in ("little", "bit", "bisschen", "etwas")) else ("large" if raw_amount in {"a lot"} else "page")
        return finish(BrowserIntent(kind="scroll", direction=direction, amount=amount))
    if _BACK_RE.match(text):
        return finish(BrowserIntent(kind="back"))
    if _FORWARD_RE.match(text):
        return finish(BrowserIntent(kind="forward"))
    if _RELOAD_RE.match(text):
        return finish(BrowserIntent(kind="reload"))
    match = _NEW_TAB_RE.match(text)
    if match:
        target = (match.group("target") or match.group("target_de") or "").strip()
        url, site = _resolve_open_target(target, web_context=True) if target else (None, None)
        return finish(BrowserIntent(kind="new_tab", explicit_web=bool(target), url=url, site=site, new_tab=True))
    match = _NEXT_TAB_RE.match(text)
    if match:
        which = (match.group("which") or ("next" if "nächst" in text.lower() else "previous")).lower()
        return finish(BrowserIntent(kind="switch_tab", tab_query=f"@{which}"))
    match = _SWITCH_TAB_RE.match(text)
    if match:
        if match.group("num"):
            return finish(BrowserIntent(kind="switch_tab", tab_index=int(match.group("num"))))
        ordinal = (match.group("ord") or "").lower()
        if ordinal in _ORDINALS:
            return finish(BrowserIntent(kind="switch_tab", tab_index=_ORDINALS[ordinal]))
        if ordinal in {"last", "next", "previous"}:
            return finish(BrowserIntent(kind="switch_tab", tab_query=f"@{ordinal}"))
        named = (match.group("named") or match.group("named2") or ordinal or "").strip()
        if named:
            return finish(BrowserIntent(kind="switch_tab", tab_query=named))
    if _LIST_TABS_RE.search(text) and "tab" in text.lower():
        return finish(BrowserIntent(kind="list_tabs"))
    match = _FIND_RE.match(text) or _FIND_QUOTED_RE.match(text)
    if match:
        return finish(BrowserIntent(kind="find", text=match.group("text").strip()))
    if _SUBMIT_RE.match(text):
        return finish(BrowserIntent(kind="submit"))
    match = _FILL_FORM_RE.match(text)
    if match:
        what = (match.group("what") or "").strip()
        return finish(BrowserIntent(kind="fill", use_profile=True, text=what or None))
    match = _TYPE_INTO_RE.match(text)
    if match:
        return finish(BrowserIntent(kind="fill", field=match.group("field").strip(), text=match.group("value").strip()))
    match = _FILL_FIELD_RE.match(text)
    if match:
        value = match.group("value").strip()
        intent = BrowserIntent(kind="fill", field=match.group("field").strip(), text=value)
        if _PROFILE_HINT_RE.search(value):
            intent.use_profile = True
        return finish(intent)

    # --- Navigation: open / search / flights / "open X and show me how to Y". ---
    match = _OPEN_VERB_RE.match(text)
    if match:
        rest = match.group("rest").strip()
        new_tab = False
        head, follow_up = rest, None
        # Split "gmail and show me how to make a filter" at the first connector after the target.
        parts = _FOLLOW_UP_SPLIT_RE.split(rest, maxsplit=1)
        if len(parts) == 2:
            head, follow_up = parts[0].strip(), parts[1].strip()
        browser_app = _BROWSER_BY_SPOKEN_NAME.get(re.sub(r"^(?:the\s+)?|\s+(?:app|browser)$", "", head.lower()).strip())
        if browser_app is not None:
            # "open Safari" launches the app (desktop pipeline); "open Safari and go to x.com" runs the
            # follow-up in that browser.
            nested = parse_browser_intent(follow_up) if follow_up else None
            if nested is None:
                return None
            nested.preferred_bundle_id = browser_app
            nested.explicit_web = True
            return finish(nested)
        if _NEW_TAB_SUFFIX_RE.search(head):
            head = _NEW_TAB_SUFFIX_RE.sub("", head).strip()
            new_tab = True
        head, head_browser = _strip_browser_suffix(head)
        url, site = _resolve_open_target(head, web_context=web_context)
        if url is None and follow_up is not None:
            # "open the gmail and ..." where the split was wrong: retry on the whole clause.
            url, site = _resolve_open_target(rest, web_context=web_context)
            follow_up = None if url else follow_up
        if url is not None:
            intent = BrowserIntent(
                kind="open", explicit_web=True, url=url, site=site, new_tab=new_tab,
                preferred_bundle_id=head_browser,
            )
            if follow_up:
                nested = _parse_follow_up(follow_up, site)
                if nested is not None and nested.kind == "search":
                    intent = BrowserIntent(
                        kind="search", explicit_web=True, site=nested.site or site, query=nested.query,
                        new_tab=new_tab, preferred_bundle_id=head_browser,
                    )
                elif nested is not None:
                    # "go to apple.com and click Store": open, then point at the target on the loaded
                    # page. The click itself stays a separate, approval-gated command.
                    intent.guide_goal = nested.guide_goal if nested.kind == "guide" else follow_up
            return finish(intent)
        return None

    for pattern in (_SEARCH_ON_SITE_RE, _SEARCH_SITE_FOR_RE):
        match = pattern.match(text)
        if match:
            site = resolve_site(match.group("site"))
            if site is not None:
                return finish(BrowserIntent(kind="search", explicit_web=True, site=site, query=match.group("query").strip()))
    match = _FLIGHTS_RE.match(text)
    if match:
        return finish(BrowserIntent(kind="search", explicit_web=True, site=_SITE_BY_ALIAS["google flights"], query=match.group("query").strip()))
    match = _GOOGLE_IT_RE.match(text) or _SEARCH_WEB_RE.match(text)
    if match:
        return finish(BrowserIntent(kind="search", explicit_web=True, site=_SITE_BY_ALIAS["google"], query=match.group("query").strip()))

    match = _SHOW_HOW_RE.match(text)
    if match and match.group("site"):
        site = resolve_site(match.group("site"))
        if site is not None:
            return finish(BrowserIntent(kind="guide", explicit_web=True, site=site, guide_goal=match.group("goal").strip()))

    match = _CLICK_RE.match(text)
    if match:
        role_word = (match.group("role") or "").lower()
        role_hint = {"button": "AXButton", "knopf": "AXButton", "schaltfläche": "AXButton", "link": "AXLink", "tab": "AXTab", "checkbox": "AXCheckBox"}.get(role_word)
        return finish(BrowserIntent(kind="click", label=match.group("label").strip(), role_hint=role_hint))

    match = _SEARCH_GENERIC_RE.match(text)
    if match:
        # Plain "search for X" only drives the browser when one is frontmost (explicit_web=False).
        return finish(BrowserIntent(kind="search", explicit_web=web_context, site=_SITE_BY_ALIAS["google"], query=match.group("query").strip()))
    return None


# ---------------------------------------------------------------------------
# Safety policy
# ---------------------------------------------------------------------------

_LOGIN_RE = re.compile(r"\b(?:sign\s*in|log\s*in|login|anmelden|einloggen|continue\s+with\s+(?:google|apple|facebook|microsoft))\b", re.IGNORECASE)
_PAYMENT_RE = re.compile(
    r"\b(?:pay|payment|buy|purchase|checkout|check\s+out|place\s+(?:your\s+)?order|order\s+now|complete\s+order|submit\s+order|confirm\s+order|subscribe|"
    r"add\s+(?:a\s+)?card|book\s+now|reserve|donate|bezahlen|kaufen|jetzt\s+kaufen|bestellen|zahlungspflichtig|abonnieren|spenden)\b",
    re.IGNORECASE,
)
_SEND_RE = re.compile(r"\b(?:send|post|publish|tweet|reply|reply\s+all|share|forward|senden|absenden|veröffentlichen|antworten|teilen)\b", re.IGNORECASE)
_DESTRUCTIVE_WEB_RE = re.compile(
    r"\b(?:delete|remove|erase|trash|discard|archive\s+all|unsubscribe|deactivate|close\s+account|cancel\s+(?:subscription|membership|order)|"
    r"revoke|reset|wipe|sign\s*out|log\s*out|löschen|entfernen|kündigen|abmelden)\b",
    re.IGNORECASE,
)
_ACCOUNT_SECURITY_RE = re.compile(r"\b(?:change\s+password|security|two-?factor|2fa|recovery|passkey|api\s+key|token)\b", re.IGNORECASE)
_SUBMIT_LABEL_RE = re.compile(
    r"^(?:submit|send|continue|next|save|done|ok|go|search|sign\s*in|log\s*in|sign\s*up|register|create(?:\s+account)?|confirm|apply|"
    r"absenden|senden|weiter|speichern|fertig|suchen|anmelden|registrieren|bestätigen|order|place\s+order|pay|buy|checkout|post)\b",
    re.IGNORECASE,
)
_SENSITIVE_FIELD_RE = re.compile(
    r"\b(?:password|passwort|kennwort|passcode|pin|cvv|cvc|csc|security\s+code|card\s+number|credit\s+card|kartennummer|iban|bic|"
    r"one-?time\s+code|verification\s+code|2fa|otp|social\s+security|ssn|steuer-?id|tax\s+id)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class RiskVerdict:
    level: RiskLevel
    reason: str | None = None
    category: str | None = None

    @property
    def requires_2fa(self) -> bool:
        return self.level == "high_2fa"


def is_sensitive_field(element: dict[str, Any]) -> bool:
    role = str(element.get("role") or "")
    subrole = str(element.get("subrole") or "")
    if element.get("secure") or role == "AXSecureTextField" or subrole == "AXSecureTextField":
        return True
    haystack = " ".join(str(element.get(key) or "") for key in ("title", "placeholder", "dom_id"))
    return bool(_SENSITIVE_FIELD_RE.search(haystack))


def classify_click(label: str, *, page_has_credentials: bool = False, page_has_payment: bool = False) -> RiskVerdict:
    """Every web click needs approval; payments, sending, destructive and credential submits need 2FA."""
    text = label or ""
    if _PAYMENT_RE.search(text):
        return RiskVerdict("high_2fa", f"payment:{_PAYMENT_RE.search(text).group(0).lower()}", "payment")
    if _SEND_RE.search(text):
        return RiskVerdict("high_2fa", f"send_message:{_SEND_RE.search(text).group(0).lower()}", "send")
    if _DESTRUCTIVE_WEB_RE.search(text):
        return RiskVerdict("high_2fa", f"destructive:{_DESTRUCTIVE_WEB_RE.search(text).group(0).lower()}", "destructive")
    if _ACCOUNT_SECURITY_RE.search(text):
        return RiskVerdict("high_2fa", f"account_security:{_ACCOUNT_SECURITY_RE.search(text).group(0).lower()}", "account")
    if _LOGIN_RE.search(text):
        if page_has_credentials:
            return RiskVerdict("high_2fa", "credential_submit", "login")
        return RiskVerdict("approval", "login", "login")
    if page_has_payment and _SUBMIT_LABEL_RE.search(text):
        return RiskVerdict("high_2fa", "payment_form_submit", "payment")
    if page_has_credentials and _SUBMIT_LABEL_RE.search(text):
        return RiskVerdict("high_2fa", "credential_submit", "login")
    if _SUBMIT_LABEL_RE.search(text):
        return RiskVerdict("approval", "form_submit", "submit")
    return RiskVerdict("approval", "web_click", "click")


def page_field_flags(elements: list[dict[str, Any]]) -> tuple[bool, bool]:
    """Return (has_credential_field, has_payment_field) for the captured page."""
    has_credentials = False
    has_payment = False
    for element in elements:
        if str(element.get("role") or "") not in {"AXTextField", "AXSecureTextField", "AXTextArea", "AXComboBox"}:
            continue
        haystack = " ".join(str(element.get(key) or "") for key in ("title", "placeholder", "dom_id")).lower()
        if element.get("secure") or re.search(r"\b(?:password|passwort|kennwort|passcode)\b", haystack):
            has_credentials = True
        if re.search(r"\b(?:card|cvv|cvc|iban|expiry|expiration|karte|ablauf)\b", haystack):
            has_payment = True
    return has_credentials, has_payment


# ---------------------------------------------------------------------------
# Matching helpers
# ---------------------------------------------------------------------------

_CLICKABLE_ROLES = {
    "AXButton", "AXLink", "AXCheckBox", "AXRadioButton", "AXPopUpButton", "AXMenuButton", "AXTab", "AXMenuItem",
    "AXDisclosureTriangle", "AXComboBox",
}
FILLABLE_ROLES = {"AXTextField", "AXTextArea", "AXSearchField", "AXComboBox"}


def _norm(text: str | None) -> str:
    lowered = re.sub(r"\be[\s-]?mail\b", "email", (text or "").lower())
    return re.sub(r"[^\w]+", " ", lowered, flags=re.UNICODE).strip()


def element_label(element: dict[str, Any]) -> str:
    for key in ("title", "placeholder", "value", "dom_id"):
        value = str(element.get(key) or "").strip()
        if value and value != str(element.get("role") or ""):
            return value
    return ""


def label_score(candidate: str, wanted: str) -> float:
    lhs, rhs = _norm(candidate), _norm(wanted)
    if not lhs or not rhs:
        return 0.0
    if lhs == rhs:
        return 1.0
    if lhs.startswith(rhs) or rhs.startswith(lhs):
        return 0.8 if len(rhs) >= 3 else 0.4
    if re.search(r"\b" + re.escape(rhs) + r"\b", lhs):
        return 0.7
    lhs_tokens, rhs_tokens = set(lhs.split()), set(rhs.split())
    overlap = len(lhs_tokens & rhs_tokens)
    if overlap:
        return 0.3 + 0.3 * overlap / max(len(rhs_tokens), 1)
    if rhs in lhs:
        return 0.25
    return 0.0


def match_element(
    elements: list[dict[str, Any]],
    wanted: str,
    *,
    roles: set[str] | None = None,
    role_hint: str | None = None,
    min_score: float = 0.5,
) -> dict[str, Any] | None:
    """Pick the best element for a spoken label. Visible, enabled, role-hinted, topmost wins ties."""
    best: tuple[float, int, int, dict[str, Any]] | None = None
    for element in elements:
        role = str(element.get("role") or "")
        if roles is not None and role not in roles:
            continue
        label = " ".join(str(element.get(key) or "") for key in ("title", "placeholder", "dom_id") if element.get(key))
        score = max(label_score(str(element.get("title") or ""), wanted), label_score(label, wanted) * 0.95)
        if score <= 0:
            continue
        if role_hint and role == role_hint:
            score += 0.15
        if element.get("visible", True):
            score += 0.05
        if element.get("enabled", True) is False:
            score -= 0.3
        candidate = (score, -int(element.get("y") or 0), -int(element.get("x") or 0), element)
        if best is None or candidate[:3] > best[:3]:
            best = candidate
    if best is None or best[0] < min_score:
        return None
    return best[3]


def find_text_block(blocks: list[dict[str, Any]], wanted: str) -> dict[str, Any] | None:
    needle = _norm(wanted)
    if not needle:
        return None
    for block in blocks:
        if needle in _norm(str(block.get("text") or "")):
            return block
    return None


def rect_of(element: dict[str, Any] | None) -> dict[str, int] | None:
    if not element:
        return None
    try:
        rect = {"x": int(element["x"]), "y": int(element["y"]), "w": int(element["w"]), "h": int(element["h"])}
    except (KeyError, TypeError, ValueError):
        return None
    return rect if rect["w"] > 0 and rect["h"] > 0 else None


def union_rect(rects: list[dict[str, int]]) -> dict[str, int] | None:
    rects = [r for r in rects if r]
    if not rects:
        return None
    x0 = min(r["x"] for r in rects)
    y0 = min(r["y"] for r in rects)
    x1 = max(r["x"] + r["w"] for r in rects)
    y1 = max(r["y"] + r["h"] for r in rects)
    return {"x": x0, "y": y0, "w": x1 - x0, "h": y1 - y0}


# ---------------------------------------------------------------------------
# Local profile + form fill planning
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class LocalProfile:
    """The person's own details for form filling, read only from this Mac (never from the model)."""

    full_name: str | None
    email: str | None = None

    @property
    def first_name(self) -> str | None:
        if not self.full_name:
            return None
        return self.full_name.split()[0]

    @property
    def last_name(self) -> str | None:
        if not self.full_name or len(self.full_name.split()) < 2:
            return None
        return self.full_name.split()[-1]


def load_local_profile() -> LocalProfile:
    """`BIB_USER_NAME` / `BIB_USER_EMAIL` from `.env`, else the macOS account's full name (`id -F`)."""
    full_name = (os.environ.get("BIB_USER_NAME") or "").strip() or None
    if full_name is None:
        try:
            out = subprocess.run(["id", "-F"], capture_output=True, text=True, timeout=2.0)
            candidate = out.stdout.strip()
            if out.returncode == 0 and candidate:
                full_name = candidate
        except (OSError, subprocess.SubprocessError):
            full_name = None
    email = (os.environ.get("BIB_USER_EMAIL") or "").strip() or None
    return LocalProfile(full_name=full_name, email=email)


_FIELD_KIND_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("first_name", re.compile(r"\b(?:first|given|fore)\s*-?name\b|\bvorname\b|\bfname\b|first_name|firstname|given-name", re.IGNORECASE)),
    ("last_name", re.compile(r"\b(?:last|family|sur)\s*-?name\b|\bsurname\b|\bnachname\b|\blname\b|last_name|lastname|family-name", re.IGNORECASE)),
    ("email", re.compile(r"\be-?mail\b|\bemail\s*address\b|e-mail-adresse", re.IGNORECASE)),
    ("full_name", re.compile(r"\b(?:full\s+name|your\s+name|customer\s+name|name|vollständiger\s+name|ihr\s+name|dein\s+name|contact\s+name)\b|^name$", re.IGNORECASE)),
)
_NOT_A_PERSON_NAME_RE = re.compile(r"\b(?:user\s*name|username|company|firma|file|project|team|domain|card|cardholder|search|suche)\b", re.IGNORECASE)


def classify_field(element: dict[str, Any]) -> str | None:
    if is_sensitive_field(element):
        return "sensitive"
    haystack = " ".join(str(element.get(key) or "") for key in ("title", "placeholder", "dom_id")).strip()
    if not haystack:
        return None
    for kind, pattern in _FIELD_KIND_PATTERNS:
        if pattern.search(haystack):
            if kind == "full_name" and _NOT_A_PERSON_NAME_RE.search(haystack):
                return None
            return kind
    return None


@dataclass
class FillPlanItem:
    path: str
    role: str
    label: str
    value: str
    kind: str
    rect: dict[str, int] | None


@dataclass
class FillPlan:
    items: list[FillPlanItem] = field(default_factory=list)
    skipped_sensitive: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)


def plan_profile_fill(elements: list[dict[str, Any]], profile: LocalProfile, *, want: str | None = None) -> FillPlan:
    """Map visible form fields to the local profile. Sensitive fields are reported, never filled."""
    plan = FillPlan()
    want_lower = (want or "").lower()
    only_name = bool(want_lower) and "name" in want_lower and "mail" not in want_lower and "details" not in want_lower
    values = {
        "full_name": profile.full_name,
        "first_name": profile.first_name,
        "last_name": profile.last_name,
        "email": None if only_name else profile.email,
    }
    seen_kinds: set[str] = set()
    for element in elements:
        if str(element.get("role") or "") not in FILLABLE_ROLES | {"AXSecureTextField"}:
            continue
        kind = classify_field(element)
        label = element_label(element) or str(element.get("role") or "field")
        if kind == "sensitive":
            plan.skipped_sensitive.append(label)
            continue
        if kind is None or kind in seen_kinds:
            continue
        value = values.get(kind)
        if not value:
            if kind == "email" and not only_name:
                plan.missing.append("email (set BIB_USER_EMAIL in .env)")
            continue
        if str(element.get("value") or "").strip() == value:
            seen_kinds.add(kind)
            continue
        seen_kinds.add(kind)
        plan.items.append(
            FillPlanItem(
                path=str(element.get("path") or ""),
                role=str(element.get("role") or ""),
                label=label,
                value=value,
                kind=kind,
                rect=rect_of(element),
            )
        )
    if not profile.full_name:
        plan.missing.append("name (set BIB_USER_NAME in .env)")
    return plan


def resolve_profile_value(text: str | None, profile: LocalProfile) -> str | None:
    """Turn 'my name' / 'my email' into the profile value; plain text passes through."""
    if not text:
        return None
    lower = text.lower()
    if re.search(r"\bmy\s+(?:first\s+name|vorname)\b|\bmeinem?\s+vornamen\b", lower):
        return profile.first_name
    if re.search(r"\bmy\s+(?:last\s+name|surname|nachname)\b|\bmeinem?\s+nachnamen\b", lower):
        return profile.last_name
    if re.search(r"\bmy\s+(?:full\s+)?name\b|\bmeinem?\s+namen\b", lower):
        return profile.full_name
    if re.search(r"\bmy\s+e-?mail\b|\bmeine[rm]?\s+e-?mail\b", lower):
        return profile.email
    return text


# ---------------------------------------------------------------------------
# Web guides (curated, demo-reliable "show me how" recipes)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class GuideStep:
    labels: tuple[str, ...]
    instruction: str
    roles: tuple[str, ...] = ()


@dataclass(frozen=True)
class WebGuide:
    key: str
    site_key: str
    hosts: tuple[str, ...]
    goal_patterns: tuple[str, ...]
    title: str
    steps: tuple[GuideStep, ...]

    def matches(self, goal: str, host: str, site_key: str | None) -> bool:
        """A recipe only applies on its own site; `site_key` narrows it when the person named a site."""
        if not any(host == h or host.endswith("." + h) for h in self.hosts):
            return False
        if site_key is not None and site_key != self.site_key:
            return False
        return any(re.search(pattern, goal, re.IGNORECASE) for pattern in self.goal_patterns)


WEB_GUIDES: tuple[WebGuide, ...] = (
    WebGuide(
        key="gmail-create-filter",
        site_key="gmail",
        hosts=("mail.google.com",),
        goal_patterns=(r"\bfilters?\b", r"\bfilter\w*\b", r"\brules?\b", r"\bregeln?\b"),
        title="Create a Gmail filter",
        steps=(
            GuideStep(
                labels=("Show search options", "Advanced search options", "Suchoptionen anzeigen", "Erweiterte Suchoptionen"),
                instruction="Open the search options with the sliders button at the right end of the search bar.",
                roles=("AXButton",),
            ),
            GuideStep(
                labels=("From", "Von"),
                instruction="Type the sender or the words the filter should match.",
                roles=("AXTextField", "AXComboBox"),
            ),
            GuideStep(
                labels=("Create filter", "Filter erstellen"),
                instruction="Press Create filter, choose an action such as Skip the Inbox or Apply the label, then press Create filter again.",
                roles=("AXButton", "AXLink"),
            ),
        ),
    ),
    WebGuide(
        key="gmail-compose",
        site_key="gmail",
        hosts=("mail.google.com",),
        goal_patterns=(r"\b(?:write|compose|new|send)\b.*\b(?:mail|email|message)\b", r"\bcompose\b", r"\bschreib\w*\b.*\bmail\b"),
        title="Write a new email in Gmail",
        steps=(
            GuideStep(labels=("Compose", "Schreiben"), instruction="Press Compose at the top left.", roles=("AXButton",)),
            GuideStep(labels=("To", "An", "Recipients", "Empfänger"), instruction="Add the recipient, a subject and your message.", roles=("AXTextField", "AXComboBox")),
            GuideStep(labels=("Send", "Senden"), instruction="Press Send when you are ready. BIP will not send it for you without 2FA.", roles=("AXButton",)),
        ),
    ),
    WebGuide(
        key="youtube-search",
        site_key="youtube",
        hosts=("youtube.com",),
        goal_patterns=(r"\bsearch\b", r"\bfind\b.*\bvideo", r"\bsuch\w*\b"),
        title="Search YouTube",
        steps=(
            GuideStep(labels=("Search", "Suchen"), instruction="Click the search box at the top, type what you want and press Return.", roles=("AXComboBox", "AXTextField", "AXSearchField")),
        ),
    ),
)


def find_guide(goal: str, host: str, site_key: str | None) -> WebGuide | None:
    for guide in WEB_GUIDES:
        if guide.matches(goal, host, site_key):
            return guide
    return None


# ---------------------------------------------------------------------------
# Network probe
# ---------------------------------------------------------------------------


class NetworkProbe:
    """Cheap TCP reachability check (no DNS, no payload) cached for a few seconds."""

    def __init__(
        self,
        targets: tuple[tuple[str, int], ...] = (("1.1.1.1", 443), ("8.8.8.8", 53)),
        ttl_sec: float = 8.0,
        policy: Callable[[], str | None] | None = None,
    ) -> None:
        self.targets = targets
        self.ttl_sec = ttl_sec
        self._cached: tuple[float, bool] | None = None
        override = (os.environ.get("BIB_BROWSER_NETWORK") or "").strip().lower()
        self.override: bool | None = {"online": True, "offline": False}.get(override)
        # Settings can keep browser mode offline: "offline_only" (user switch) or "offline" (macOS path monitor).
        self.policy = policy
        self.block_reason: str | None = None

    async def is_online(self) -> bool:
        self.block_reason = self.policy() if self.policy is not None else None
        if self.block_reason:
            return False
        if self.override is not None:
            return self.override
        now = time.monotonic()
        if self._cached is not None and now - self._cached[0] < self.ttl_sec:
            return self._cached[1]
        online = False
        for host, port in self.targets:
            try:
                _reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout=0.8)
                writer.close()
                online = True
                break
            except (OSError, asyncio.TimeoutError, socket.gaierror):
                continue
        self._cached = (now, online)
        return online


# ---------------------------------------------------------------------------
# Controller: AppleScript navigation + plov-ax page access
# ---------------------------------------------------------------------------

CommandRunner = Callable[[list[str], float], Awaitable[tuple[int, str, str]]]


async def _default_runner(args: list[str], timeout_sec: float) -> tuple[int, str, str]:
    try:
        proc = await asyncio.create_subprocess_exec(
            *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, stdin=asyncio.subprocess.DEVNULL
        )
    except OSError as exc:
        # Missing plov-ax build or osascript: browser mode reports "no browser" instead of crashing.
        return 127, "", f"{args[0]}: {exc}"
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout_sec)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        return 124, "", f"timeout after {timeout_sec:.1f}s"
    return proc.returncode or 0, stdout.decode("utf-8", "replace"), stderr.decode("utf-8", "replace")


# AppleScript is only a fallback: it addresses a browser by bundle id, which is ambiguous when
# several processes share one (headless automation Chromes next to the person's own Chrome).
# Scripts take user data through argv, never through string interpolation.
_FALLBACK_SCRIPTS: dict[BrowserDialect, dict[str, str]] = {
    "chrome": {
        "open": """on run argv
  tell application id "{bundle}"
    if (count of windows) is 0 then make new window
    set URL of active tab of front window to (item 1 of argv)
  end tell
  return "ok"
end run""",
        "new_tab": """on run argv
  tell application id "{bundle}"
    if (count of windows) is 0 then make new window
    tell front window to make new tab with properties {{URL:(item 1 of argv)}}
  end tell
  return "ok"
end run""",
    },
    "safari": {
        "open": """on run argv
  tell application id "{bundle}"
    if (count of windows) is 0 then make new document
    set URL of current tab of front window to (item 1 of argv)
  end tell
  return "ok"
end run""",
        "new_tab": """on run argv
  tell application id "{bundle}"
    if (count of windows) is 0 then make new document
    tell front window to set current tab to (make new tab with properties {{URL:(item 1 of argv)}})
  end tell
  return "ok"
end run""",
    },
}


@dataclass
class BrowserTab:
    index: int
    title: str
    url: str
    active: bool


@dataclass
class ResolvedBrowser:
    spec: BrowserSpec
    pid: int | None
    frontmost: bool
    # Number of processes running this bundle id; AppleScript is only trusted when it is 1.
    instances: int = 1


def _strip_browser_suffix_from_title(title: str, spec: BrowserSpec) -> str:
    for suffix in (f" - {spec.app_name}", f" – {spec.app_name}"):
        if title.endswith(suffix):
            return title[: -len(suffix)].strip()
    return title


class BrowserController:
    """Drives one specific browser process by pid: AX for pages, tabs and the address bar."""

    def __init__(
        self,
        plov_ax_bin: Path | str | None = None,
        runner: CommandRunner | None = None,
    ) -> None:
        self.plov_ax_bin = str(plov_ax_bin or os.environ.get("PLOV_AX_BIN") or DEFAULT_PLOV_AX_BIN)
        self.runner: CommandRunner = runner or _default_runner
        self._headless_by_pid: dict[int, bool] = {}

    # -- process + app resolution -------------------------------------------------

    async def _plov_ax(self, args: list[str], timeout_sec: float = 6.0) -> tuple[int, dict[str, Any]]:
        code, stdout, stderr = await self.runner([self.plov_ax_bin, *args], timeout_sec)
        try:
            data = json.loads(stdout.strip().splitlines()[-1]) if stdout.strip() else {}
        except (json.JSONDecodeError, IndexError):
            data = {}
        if not data:
            data = {"ok": False, "error": (stderr or stdout or "plov-ax produced no output").strip()[:300]}
        return code, data

    async def frontmost_app(self, pid: int | None = None) -> dict[str, Any] | None:
        args = ["status"] + (["--pid", str(pid)] if pid else [])
        _code, data = await self._plov_ax(args, timeout_sec=3.0)
        app = data.get("app")
        return app if isinstance(app, dict) else None

    async def _is_headless(self, pid: int) -> bool:
        if pid not in self._headless_by_pid:
            code, stdout, _stderr = await self.runner(["ps", "-o", "command=", "-p", str(pid)], 2.0)
            self._headless_by_pid[pid] = code == 0 and "--headless" in stdout
        return self._headless_by_pid[pid]

    async def pick_instance(self, spec: BrowserSpec) -> tuple[int | None, int, bool]:
        """Return (pid, instance_count, has_window) for the person's own instance of `spec`."""
        _code, data = await self._plov_ax(["browser-pick", "--bundle", spec.bundle_id], timeout_sec=2.0)
        instances = [item for item in data.get("instances") or [] if isinstance(item, dict)]
        usable = [item for item in instances if not await self._is_headless(int(item.get("pid") or 0))]
        if not usable:
            return None, len(instances), False
        usable.sort(key=lambda item: (int(item.get("windows") or 0) > 0, bool(item.get("frontmost")), int(item.get("windows") or 0)), reverse=True)
        best = usable[0]
        return int(best["pid"]), len(instances), int(best.get("windows") or 0) > 0

    async def resolve_browser(self, pid: int | None = None, preferred_bundle_id: str | None = None) -> ResolvedBrowser | None:
        """Frontmost browser wins; else the named or a running browser; else the system default."""
        front = await self.is_browser_frontmost(pid)
        if front is not None and (preferred_bundle_id is None or preferred_bundle_id == front.spec.bundle_id):
            return front
        candidates: list[str] = []
        if preferred_bundle_id and preferred_bundle_id in BROWSERS:
            candidates.append(preferred_bundle_id)
        else:
            for bid in ("com.google.Chrome", "com.apple.Safari", *BROWSERS.keys()):
                if bid not in candidates:
                    candidates.append(bid)
        for bundle_id in candidates:
            spec = BROWSERS[bundle_id]
            found_pid, count, _has_window = await self.pick_instance(spec)
            if found_pid is not None:
                return ResolvedBrowser(spec=spec, pid=found_pid, frontmost=False, instances=count)
            if preferred_bundle_id:
                break
        bundle_id = preferred_bundle_id or await self._default_browser_bundle() or "com.apple.Safari"
        spec = BROWSERS.get(bundle_id, BROWSERS["com.apple.Safari"])
        return await self._launch(spec)

    async def is_browser_frontmost(self, pid: int | None = None) -> ResolvedBrowser | None:
        front = await self.frontmost_app(pid)
        if not front or str(front.get("bundle_id")) not in BROWSERS:
            return None
        spec = BROWSERS[str(front["bundle_id"])]
        front_pid = int(front.get("pid") or 0) or None
        if front_pid is not None and await self._is_headless(front_pid):
            return None
        _picked, count, _has_window = await self.pick_instance(spec)
        return ResolvedBrowser(spec=spec, pid=front_pid, frontmost=True, instances=max(count, 1))

    async def _launch(self, spec: BrowserSpec) -> ResolvedBrowser | None:
        """Start the browser when none of its visible instances is running."""
        _pid, count, _has_window = await self.pick_instance(spec)
        # With only headless instances around, LaunchServices would reuse one of them; -n forces a real one.
        args = ["open", "-n", "-b", spec.bundle_id] if count else ["open", "-b", spec.bundle_id]
        code, _stdout, _stderr = await self.runner(args, 6.0)
        if code != 0:
            return None
        for _ in range(30):
            await asyncio.sleep(0.25)
            found_pid, found_count, _has_window = await self.pick_instance(spec)
            if found_pid is not None:
                return ResolvedBrowser(spec=spec, pid=found_pid, frontmost=False, instances=found_count)
        return None

    async def _default_browser_bundle(self) -> str | None:
        code, stdout, _stderr = await self.runner(
            ["defaults", "read", "com.apple.LaunchServices/com.apple.launchservices.secure", "LSHandlers"], 3.0
        )
        if code != 0:
            return None
        match = re.search(r'LSHandlerRoleAll = "([^"]+)";\s*LSHandlerURLScheme = https;', stdout)
        if not match:
            return None
        bundle = match.group(1)
        for known in BROWSERS:
            if known.lower() == bundle.lower():
                return known
        return None

    async def _ensure_pid(self, browser: ResolvedBrowser) -> int | None:
        if browser.pid is None:
            found_pid, count, _has_window = await self.pick_instance(browser.spec)
            browser.pid = found_pid
            browser.instances = max(count, 1)
        return browser.pid

    # -- navigation ---------------------------------------------------------------

    async def activate(self, browser: ResolvedBrowser) -> bool:
        pid = await self._ensure_pid(browser)
        if pid is None:
            return False
        _code, data = await self._plov_ax(["app-front", "--pid", str(pid)], timeout_sec=4.0)
        browser.frontmost = bool(data.get("frontmost"))
        return browser.frontmost

    async def _applescript_open(self, browser: ResolvedBrowser, url: str, *, new_tab: bool) -> tuple[bool, str]:
        if browser.instances != 1:
            return False, "applescript_ambiguous_instances"
        body = _FALLBACK_SCRIPTS[browser.spec.dialect]["new_tab" if new_tab else "open"]
        code, stdout, stderr = await self.runner(["osascript", "-e", body.format(bundle=browser.spec.bundle_id), url], 4.0)
        return code == 0, (stderr or stdout).strip()[:300]

    async def open_url(self, browser: ResolvedBrowser, url: str, *, new_tab: bool = False) -> dict[str, Any]:
        pid = await self._ensure_pid(browser)
        detail = "no_visible_browser_window"
        if pid is not None:
            args = ["web-nav", "--pid", str(pid), "--url", url] + (["--new-tab"] if new_tab else [])
            _code, data = await self._plov_ax(args, timeout_sec=8.0)
            if data.get("ok"):
                browser.frontmost = True
                return {"ok": True, "delivery": str(data.get("delivery") or "ax_address_bar"), "detail": data.get("field"), "url": url}
            detail = str(data.get("error") or "web_nav_failed")
        ok, script_detail = await self._applescript_open(browser, url, new_tab=new_tab)
        if ok:
            await self.activate(browser)
            return {"ok": True, "delivery": "applescript", "detail": detail, "url": url}
        return {"ok": False, "delivery": None, "detail": f"{detail}; {script_detail}", "url": url}

    async def history(self, browser: ResolvedBrowser, which: Literal["back", "forward", "reload"]) -> dict[str, Any]:
        pid = await self._ensure_pid(browser)
        if pid is None:
            return {"ok": False, "delivery": None, "detail": "no_visible_browser_window"}
        # The toolbar button works on every keyboard layout; Cmd+[ is "Cmd+ü" on a German keyboard.
        _code, data = await self._plov_ax(["web-history", "--pid", str(pid), "--action", which], timeout_sec=4.0)
        if not data.get("ok") and data.get("error") != "button_disabled":
            # Right after a tab switch the toolbar is still being rebuilt; one short retry covers it.
            await asyncio.sleep(0.35)
            _code, data = await self._plov_ax(["web-history", "--pid", str(pid), "--action", which], timeout_sec=4.0)
        if data.get("ok"):
            return {"ok": True, "delivery": "ax_toolbar_button", "detail": data.get("button")}
        if data.get("error") == "button_disabled":
            return {"ok": False, "delivery": None, "detail": "button_disabled"}
        if which == "reload" and await self.activate(browser):
            return await self.hotkey("cmd+r")
        return {"ok": False, "delivery": None, "detail": str(data.get("error") or "history_failed")}

    async def list_tabs(self, browser: ResolvedBrowser) -> tuple[list[BrowserTab], str | None]:
        pid = await self._ensure_pid(browser)
        if pid is None:
            return [], "no_visible_browser_window"
        _code, data = await self._plov_ax(["web-tabs", "--pid", str(pid)], timeout_sec=4.0)
        if not data.get("ok"):
            return [], str(data.get("error") or "no_tabs_found")
        tabs = [
            BrowserTab(
                index=int(item.get("index") or idx),
                title=_strip_tab_status(str(item.get("title") or "")),
                url="",
                active=bool(item.get("selected")),
            )
            for idx, item in enumerate(data.get("tabs") or [], start=1)
        ]
        return tabs, None

    async def switch_tab(self, browser: ResolvedBrowser, index: int) -> dict[str, Any]:
        pid = await self._ensure_pid(browser)
        if pid is None:
            return {"ok": False, "delivery": None, "detail": "no_visible_browser_window"}
        _code, data = await self._plov_ax(["web-tabs", "--pid", str(pid), "--select", str(index)], timeout_sec=4.0)
        if data.get("pressed"):
            await self.activate(browser)
            return {"ok": True, "delivery": "ax_press_tab", "detail": None}
        if 1 <= index <= 9 and await self.activate(browser):
            return await self.hotkey(f"cmd+{index}")
        return {"ok": False, "delivery": None, "detail": str(data.get("error") or "tab_not_pressed")}

    async def active_tab_info(self, browser: ResolvedBrowser) -> dict[str, Any]:
        """Title and URL straight from the AXWebArea of the browser's page window."""
        capture = await self.capture(browser, max_elements=1, max_text_chars=200, max_nodes=40)
        area = capture.get("web_area") if isinstance(capture.get("web_area"), dict) else {}
        if not area:
            return {}
        return {"title": _strip_browser_suffix_from_title(str(area.get("title") or ""), browser.spec), "url": str(area.get("url") or "")}

    async def wait_for_page(
        self, browser: ResolvedBrowser, *, expected_host: str | None, timeout_sec: float = 10.0
    ) -> dict[str, Any]:
        """Poll the AX tree until the page window shows the expected host with real content."""
        deadline = time.monotonic() + timeout_sec
        wanted = (expected_host or "").removeprefix("www.")
        last: dict[str, Any] = {}
        stable_hits = 0
        await asyncio.sleep(0.4)
        while time.monotonic() < deadline:
            capture = await self.capture(browser, max_elements=80, max_text_chars=600)
            last = capture
            area = capture.get("web_area") if isinstance(capture.get("web_area"), dict) else {}
            landed = url_host(area.get("url")).removeprefix("www.")
            # Same-site redirects (Gmail -> accounts/workspace.google.com when signed out) count as loaded.
            host_ok = not wanted or landed.endswith(wanted) or (bool(landed) and site_domain(landed) == site_domain(wanted))
            has_content = bool(capture.get("elements") or capture.get("text"))
            if capture.get("ok") and host_ok and has_content:
                stable_hits += 1
                # Two consecutive good reads: single-page apps keep painting after the first one.
                if stable_hits >= 2:
                    return capture
            else:
                stable_hits = 0
            await asyncio.sleep(0.35)
        return last or {"ok": False, "error": "page did not finish loading"}

    # -- page access (AX) -----------------------------------------------------------

    async def capture(
        self,
        browser: ResolvedBrowser | None,
        *,
        include_offscreen: bool = False,
        max_elements: int = 150,
        max_text_chars: int = 6000,
        max_nodes: int = 2500,
    ) -> dict[str, Any]:
        args = ["web-dump", "--max-elements", str(max_elements), "--max-text-chars", str(max_text_chars), "--max-nodes", str(max_nodes)]
        if browser is not None:
            pid = await self._ensure_pid(browser)
            if pid:
                args += ["--pid", str(pid)]
        if include_offscreen:
            args.append("--all")
        _code, data = await self._plov_ax(args, timeout_sec=8.0)
        if not data.get("ok") and "AXWebArea" in str(data.get("error") or ""):
            # Chromium rebuilds its page tree after navigation and find-bar use; one late retry covers it.
            await asyncio.sleep(0.4)
            _code, data = await self._plov_ax(args, timeout_sec=8.0)
        area = data.get("web_area") if isinstance(data.get("web_area"), dict) else None
        if browser is not None and area is not None:
            area["title"] = _strip_browser_suffix_from_title(str(area.get("title") or ""), browser.spec)
        for element in data.get("elements") or []:
            if isinstance(element, dict) and element.get("title"):
                # Form labels arrive as "Customer name:" or "Email *"; speak and show them without the punctuation.
                element["title"] = re.sub(r"[\s:*]+$", "", str(element["title"])).strip() or element["title"]
        return data

    async def act(
        self,
        browser: ResolvedBrowser | None,
        action: Literal["press", "focus", "set-value", "locate"],
        *,
        path: str | None,
        role: str | None,
        label: str | None,
        value: str | None = None,
        confirmed: bool = False,
    ) -> dict[str, Any]:
        args = ["web-act", "--action", action]
        if path is not None:
            args += ["--path", path]
        if role:
            args += ["--expect-role", role]
        if label:
            args += ["--expect-label", label]
        if value is not None:
            args += ["--value", value]
        if browser is not None:
            pid = await self._ensure_pid(browser)
            if pid:
                args += ["--pid", str(pid)]
        if confirmed:
            args.append("--confirmed")
        _code, data = await self._plov_ax(args, timeout_sec=8.0)
        return data

    async def hotkey(self, combo: str) -> dict[str, Any]:
        _code, data = await self._plov_ax(["hotkey", combo, "--confirmed"], timeout_sec=3.0)
        data.setdefault("delivery", "hotkey")
        return data

    async def type_text(self, text: str) -> dict[str, Any]:
        _code, data = await self._plov_ax(["type", text], timeout_sec=6.0)
        return data

    async def scroll(self, browser: ResolvedBrowser, web_area: dict[str, Any] | None, direction: str, amount: str) -> dict[str, Any]:
        await self.activate(browser)
        area = web_area or {}
        cx = int(area.get("x", 400)) + int(area.get("w", 800)) // 2
        cy = int(area.get("y", 300)) + int(area.get("h", 600)) // 2
        page_lines = max(6, int(int(area.get("h", 800)) * 0.8 / 40))
        lines = {"small": max(3, page_lines // 3), "page": page_lines, "large": page_lines * 3}.get(amount, page_lines)
        repeats = 1
        if direction in {"top", "bottom"}:
            lines, repeats = 600, 4
        sign = 1 if direction in {"up", "top"} else -1
        result: dict[str, Any] = {"ok": False}
        for _ in range(repeats):
            # Scroll wheel works whatever element has focus, unlike Page Down or Cmd+Arrow.
            _code, result = await self._plov_ax(["scroll", str(cx), str(cy), str(sign * lines)], timeout_sec=3.0)
            if repeats > 1:
                await asyncio.sleep(0.05)
        result["delivery"] = "scroll_wheel"
        return result


_TAB_STATUS_SUFFIX_RE = re.compile(r"\s+[–-]\s+(?:Arbeitsspeicher\w*|Memory usage|Speicher\w*)\b.*$", re.IGNORECASE)


def _strip_tab_status(title: str) -> str:
    """Chrome appends memory-saver notes to tab titles; keep only the page title."""
    return _TAB_STATUS_SUFFIX_RE.sub("", title).strip()
