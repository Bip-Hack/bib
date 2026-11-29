"""Deterministic sub-100 ms macOS application launcher for BIP.

Resolves natural spoken and typed app-launch commands ('open', 'launch', 'start',
'switch to', 'go to', aliases like 'chrome', 'vs code', 'final cut', 'premiere',
and common typos) against installed bundles in /Applications, ~/Applications,
/System/Applications, CoreServices, and Spotlight — BEFORE any LLM call.

When the target application is installed, launches or activates it via NSWorkspace
(`plov-ax app-open`, with `/usr/bin/open -a` fallback). When not installed, returns
a crisp single-line message immediately without invoking any model.
"""

from __future__ import annotations

import asyncio
import difflib
import json
import os
import plistlib
import re
import subprocess
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Coroutine, Literal

try:
    from .intent import strip_wake_name
    from .system_control import NativeToolClient
except ImportError:
    from intent import strip_wake_name  # type: ignore[no-redef]
    from system_control import NativeToolClient  # type: ignore[no-redef]

ENGINE_DIR = Path(__file__).resolve().parent
DEFAULT_AX_BIN = ENGINE_DIR / "bin" / "plov-ax"

LaunchVerbKind = Literal["open", "switch"]


@dataclass(frozen=True)
class KnownAppSpec:
    canonical_name: str
    bundle_ids: tuple[str, ...]
    aliases: tuple[str, ...]


# Canonical macOS apps + bundle identifiers + spoken/typed aliases.
# Allows both instant alias resolution when installed AND accurate canonical
# naming ("Final Cut Pro isn't installed on this Mac.") when absent.
KNOWN_MAC_APPS: tuple[KnownAppSpec, ...] = (
    KnownAppSpec("Spotify", ("com.spotify.client",), ("spotify", "spotify desktop", "spotify music")),
    KnownAppSpec("Safari", ("com.apple.Safari",), ("safari", "apple safari", "safari browser")),
    KnownAppSpec("Finder", ("com.apple.finder",), ("finder", "mac finder")),
    KnownAppSpec(
        "Google Chrome",
        ("com.google.Chrome", "com.google.Chrome.canary"),
        ("chrome", "google chrome", "chrome browser", "gchrome"),
    ),
    KnownAppSpec(
        "Visual Studio Code",
        ("com.microsoft.VSCode", "com.microsoft.VSCodeInsiders", "com.visualstudio.code.oss"),
        ("vs code", "vscode", "visual studio code", "vsc", "code editor", "ms code"),
    ),
    KnownAppSpec(
        "Final Cut Pro",
        ("com.apple.FinalCut", "com.apple.FinalCutTrial"),
        ("final cut", "final cut pro", "final cut pro x", "fcp", "fcpx"),
    ),
    KnownAppSpec(
        "Adobe Premiere Pro",
        ("com.adobe.PremierePro.25", "com.adobe.PremierePro.24", "com.adobe.PremierePro.23", "com.adobe.PremierePro"),
        ("premiere", "premiere pro", "adobe premiere", "adobe premiere pro"),
    ),
    KnownAppSpec(
        "Adobe After Effects",
        ("com.adobe.AfterEffects",),
        ("after effects", "adobe after effects"),
    ),
    KnownAppSpec(
        "Adobe Photoshop",
        ("com.adobe.Photoshop",),
        ("photoshop", "adobe photoshop"),
    ),
    KnownAppSpec(
        "Adobe Illustrator",
        ("com.adobe.illustrator",),
        ("illustrator", "adobe illustrator"),
    ),
    KnownAppSpec(
        "Adobe Lightroom",
        ("com.adobe.lightroomCC", "com.adobe.LightroomClassicCC7"),
        ("lightroom", "adobe lightroom"),
    ),
    KnownAppSpec(
        "DaVinci Resolve",
        ("com.blackmagic-design.DaVinciResolve",),
        ("davinci", "davinci resolve", "blackmagic davinci resolve"),
    ),
    KnownAppSpec("CapCut", ("com.lemon.lvoverseas",), ("capcut", "cap cut")),
    KnownAppSpec("Logic Pro", ("com.apple.logic10",), ("logic", "logic pro", "logic pro x")),
    KnownAppSpec("GarageBand", ("com.apple.garageband10",), ("garageband", "garage band")),
    KnownAppSpec("Firefox", ("org.mozilla.firefox",), ("firefox", "mozilla firefox", "firefox browser")),
    KnownAppSpec("Arc", ("company.thebrowser.Browser",), ("arc", "arc browser")),
    KnownAppSpec("Brave Browser", ("com.brave.Browser",), ("brave", "brave browser")),
    KnownAppSpec("Microsoft Edge", ("com.microsoft.edgemac",), ("edge", "microsoft edge", "ms edge", "edge browser")),
    KnownAppSpec("Zen Browser", ("app.zen-browser.zen",), ("zen", "zen browser")),
    KnownAppSpec("Opera", ("com.operasoftware.Opera",), ("opera", "opera browser")),
    KnownAppSpec("Vivaldi", ("com.vivaldi.Vivaldi",), ("vivaldi", "vivaldi browser")),
    KnownAppSpec("Cursor", ("com.todesktop.230313mzl4w4u92",), ("cursor", "cursor ide", "cursor editor")),
    KnownAppSpec("Zed", ("dev.zed.Zed",), ("zed", "zed editor")),
    KnownAppSpec("Windsurf", ("com.exafunction.windsurf",), ("windsurf", "windsurf editor")),
    KnownAppSpec("Xcode", ("com.apple.dt.Xcode",), ("xcode", "apple xcode")),
    KnownAppSpec("Terminal", ("com.apple.Terminal",), ("terminal", "mac terminal", "apple terminal")),
    KnownAppSpec("iTerm", ("com.googlecode.iterm2",), ("iterm", "iterm2", "iterm 2")),
    KnownAppSpec("Ghostty", ("com.mitchellh.ghostty",), ("ghostty",)),
    KnownAppSpec("WezTerm", ("com.github.wez.wezterm",), ("wezterm", "wez term")),
    KnownAppSpec("Warp", ("dev.warp.Warp-Stable",), ("warp", "warp terminal")),
    KnownAppSpec("Alacritty", ("org.alacritty",), ("alacritty",)),
    KnownAppSpec("Slack", ("com.tinyspeck.slackmacgap",), ("slack",)),
    KnownAppSpec("Discord", ("com.hnc.Discord",), ("discord",)),
    KnownAppSpec("Telegram", ("ru.keepcoder.Telegram", "org.telegram.desktop"), ("telegram",)),
    KnownAppSpec("WhatsApp", ("net.whatsapp.WhatsApp", "desktop.WhatsApp"), ("whatsapp", "whats app")),
    KnownAppSpec("Signal", ("org.whispersystems.signal-desktop",), ("signal",)),
    KnownAppSpec("zoom.us", ("us.zoom.xos",), ("zoom", "zoom.us", "zoom meeting", "zoom app")),
    KnownAppSpec("Microsoft Teams", ("com.microsoft.teams2", "com.microsoft.teams"), ("teams", "microsoft teams", "ms teams")),
    KnownAppSpec("Messages", ("com.apple.MobileSMS",), ("messages", "imessage", "imessages", "apple messages", "nachrichten")),
    KnownAppSpec("FaceTime", ("com.apple.FaceTime",), ("facetime", "face time")),
    KnownAppSpec("Mail", ("com.apple.mail",), ("mail", "apple mail", "mail app", "email", "e mail", "apple email")),
    KnownAppSpec("Calendar", ("com.apple.iCal",), ("calendar", "ical", "apple calendar", "kalender")),
    KnownAppSpec("Notes", ("com.apple.Notes",), ("notes", "apple notes", "notes app", "notizen")),
    KnownAppSpec("Reminders", ("com.apple.reminders",), ("reminders", "apple reminders", "erinnerungen")),
    KnownAppSpec("Contacts", ("com.apple.AddressBook",), ("contacts", "address book", "kontakte", "adressbuch")),
    KnownAppSpec(
        "System Settings",
        ("com.apple.systempreferences",),
        ("system settings", "settings", "system preferences", "preferences", "sys settings", "settings app", "mac settings", "systemeinstellungen", "einstellungen"),
    ),
    KnownAppSpec(
        "Activity Monitor",
        ("com.apple.ActivityMonitor",),
        ("activity monitor", "task manager", "aktivitätsanzeige", "aktivitaetsanzeige"),
    ),
    KnownAppSpec(
        "Disk Utility",
        ("com.apple.DiskUtility",),
        ("disk utility", "festplattendienstprogramm"),
    ),
    KnownAppSpec(
        "Keychain Access",
        ("com.apple.keychainaccess",),
        ("keychain access", "schlüsselbundverwaltung", "schluesselbundverwaltung"),
    ),
    KnownAppSpec("Calculator", ("com.apple.calculator",), ("calculator", "calc", "taschenrechner", "rechner")),
    KnownAppSpec("Preview", ("com.apple.Preview",), ("preview", "apple preview", "vorschau")),
    KnownAppSpec("Photos", ("com.apple.Photos",), ("photos", "apple photos", "fotos", "apple fotos")),
    KnownAppSpec("Photo Booth", ("com.apple.PhotoBooth",), ("photo booth", "photobooth")),
    KnownAppSpec(
        "QuickTime Player",
        ("com.apple.QuickTimePlayerX",),
        ("quicktime", "quicktime player", "quick time", "quick time player"),
    ),
    KnownAppSpec("App Store", ("com.apple.AppStore",), ("app store", "appstore", "mac app store")),
    KnownAppSpec("Passwords", ("com.apple.Passwords",), ("passwords", "passwords app", "apple passwords", "passwörter", "passwoerter")),
    KnownAppSpec("Weather", ("com.apple.weather",), ("weather", "weather app", "wetter")),
    KnownAppSpec("Clock", ("com.apple.clock",), ("clock", "clock app", "uhr", "wecker")),
    KnownAppSpec("Maps", ("com.apple.Maps",), ("maps", "apple maps", "karten", "apple karten")),
    KnownAppSpec("Books", ("com.apple.iBooksX",), ("books", "apple books", "ibooks", "bücher", "buecher")),
    KnownAppSpec("Podcasts", ("com.apple.podcasts",), ("podcasts", "apple podcasts")),
    KnownAppSpec("TV", ("com.apple.TV",), ("tv", "apple tv", "tv app")),
    KnownAppSpec("Music", ("com.apple.Music",), ("music", "apple music", "itunes", "musik", "apple musik")),
    KnownAppSpec("Freeform", ("com.apple.freeform",), ("freeform",)),
    KnownAppSpec("Shortcuts", ("com.apple.shortcuts",), ("shortcuts", "apple shortcuts", "kurzbefehle")),
    KnownAppSpec("TextEdit", ("com.apple.TextEdit",), ("textedit", "text edit", "text editor", "texteditor")),
    KnownAppSpec("Stickies", ("com.apple.Stickies",), ("stickies", "notizzettel")),
    KnownAppSpec("Pages", ("com.apple.iWork.Pages",), ("pages", "apple pages")),
    KnownAppSpec("Numbers", ("com.apple.iWork.Numbers",), ("numbers", "apple numbers")),
    KnownAppSpec("Keynote", ("com.apple.iWork.Keynote",), ("keynote", "apple keynote")),
    KnownAppSpec("Dictionary", ("com.apple.Dictionary",), ("dictionary", "lexikon", "wörterbuch", "woerterbuch")),
    KnownAppSpec("Font Book", ("com.apple.FontBook",), ("font book", "schriftsammlung")),
    KnownAppSpec("Chess", ("com.apple.Chess",), ("chess", "chess app", "schach")),
    KnownAppSpec("Voice Memos", ("com.apple.VoiceMemos",), ("voice memos", "voicememos", "sprachmemos")),
    KnownAppSpec("Stocks", ("com.apple.stocks",), ("stocks", "stocks app", "aktien")),
    KnownAppSpec("News", ("com.apple.news",), ("apple news", "news app")),
    KnownAppSpec("Home", ("com.apple.Home",), ("home app", "apple home")),
    KnownAppSpec("Journal", ("com.apple.Journal",), ("journal", "apple journal")),
    KnownAppSpec("Find My", ("com.apple.findmy",), ("find my", "findmy", "wo ist")),
    KnownAppSpec("iPhone Mirroring", ("com.apple.ScreenContinuity",), ("iphone mirroring",)),
    KnownAppSpec("Screenshot", ("com.apple.screencaptureui",), ("screenshot app",)),
    KnownAppSpec("Console", ("com.apple.Console",), ("console", "console app", "konsole")),
    KnownAppSpec("Script Editor", ("com.apple.ScriptEditor2",), ("script editor", "skripteditor")),
    KnownAppSpec("Automator", ("com.apple.Automator",), ("automator",)),
    KnownAppSpec("System Information", ("com.apple.SystemProfiler",), ("system information", "systeminformationen")),
    KnownAppSpec("Notion", ("notion.id",), ("notion",)),
    KnownAppSpec("Obsidian", ("md.obsidian",), ("obsidian",)),
    KnownAppSpec("Linear", ("com.linear",), ("linear",)),
    KnownAppSpec("Figma", ("com.figma.Desktop",), ("figma", "figma desktop")),
    KnownAppSpec("Sketch", ("com.bohemiancoding.sketch3",), ("sketch",)),
    KnownAppSpec("Blender", ("org.blenderfoundation.blender",), ("blender",)),
    KnownAppSpec("FreeCAD", ("org.freecad.FreeCAD", "org.freecadweb.FreeCAD"), ("freecad", "free cad")),
    KnownAppSpec("Docker", ("com.docker.docker",), ("docker", "docker desktop")),
    KnownAppSpec("Postman", ("com.postmanlabs.mac",), ("postman",)),
    KnownAppSpec("TablePlus", ("com.tinyapp.TablePlus",), ("tableplus", "table plus")),
    KnownAppSpec("1Password", ("com.1password.1password",), ("1password", "one password")),
    KnownAppSpec("Bitwarden", ("com.bitwarden.desktop",), ("bitwarden",)),
    KnownAppSpec("Raycast", ("com.raycast.macos",), ("raycast",)),
    KnownAppSpec("Alfred", ("com.runningwithcrayons.Alfred",), ("alfred",)),
    KnownAppSpec("ChatGPT", ("com.openai.chat",), ("chatgpt", "chat gpt")),
    KnownAppSpec("Claude", ("com.anthropic.claudefordesktop",), ("claude", "claude desktop")),
    KnownAppSpec("VLC", ("org.videolan.vlc",), ("vlc", "vlc player", "vlc media player")),
    KnownAppSpec("IINA", ("com.colliderli.iina",), ("iina",)),
    KnownAppSpec("OBS", ("com.obsproject.obs-studio",), ("obs", "obs studio")),
    KnownAppSpec("Steam", ("com.valvesoftware.steam",), ("steam",)),
    KnownAppSpec("Microsoft Word", ("com.microsoft.Word",), ("word", "microsoft word", "ms word")),
    KnownAppSpec("Microsoft Excel", ("com.microsoft.Excel",), ("excel", "microsoft excel", "ms excel")),
    KnownAppSpec("Microsoft PowerPoint", ("com.microsoft.Powerpoint",), ("powerpoint", "microsoft powerpoint", "ms powerpoint")),
    KnownAppSpec("Tailscale", ("io.tailscale.ipn.macsys", "io.tailscale.ipn.macos"), ("tailscale",)),
)


@dataclass(frozen=True)
class InstalledApp:
    name: str
    bundle_id: str
    path: Path
    aliases: tuple[str, ...] = ()


@dataclass(frozen=True)
class ParsedAppLaunch:
    verb_kind: LaunchVerbKind
    raw_target: str
    cleaned_target: str
    explicit_app_word: bool
    unambiguous_verb: bool
    had_leading_article: bool = False


@dataclass(frozen=True)
class AppLaunchResolution:
    canonical_name: str
    installed: bool
    verb_kind: LaunchVerbKind
    app_path: Path | None = None
    bundle_id: str | None = None
    match_kind: str = "exact"


@dataclass(frozen=True)
class AppLaunchOutcome:
    ok: bool
    executed: bool
    not_installed: bool
    canonical_name: str
    bundle_id: str | None
    app_path: str | None
    pid: int | None
    speech: str
    verb_kind: LaunchVerbKind
    duration_ms: float
    delivery: str | None = None


def _norm(text: str) -> str:
    lowered = unicodedata.normalize("NFKC", text or "").lower()
    lowered = lowered.replace("­", "")
    lowered = re.sub(r"['’`]", "", lowered)
    lowered = re.sub(r"[-_/]+", " ", lowered)
    lowered = re.sub(r"[^a-z0-9äöüß. ]+", " ", lowered)
    return re.sub(r"\s+", " ", lowered).strip()


_KNOWN_BY_ALIAS: dict[str, KnownAppSpec] = {}
_KNOWN_BY_BUNDLE_ID: dict[str, KnownAppSpec] = {}
for _spec in KNOWN_MAC_APPS:
    _KNOWN_BY_ALIAS[_norm(_spec.canonical_name)] = _spec
    for _alias in _spec.aliases:
        _KNOWN_BY_ALIAS[_norm(_alias)] = _spec
    for _bid in _spec.bundle_ids:
        _KNOWN_BY_BUNDLE_ID[_bid.lower()] = _spec


# Finder folders, System Settings panes, menu items, and generic UI targets that must stay
# in the normal Accessibility / Browser pipeline rather than being treated as app names.
_NON_APP_EXACT_TARGETS: frozenset[str] = frozenset(
    {
        "it",
        "this",
        "that",
        "this one",
        "that one",
        "this thing",
        "that thing",
        "the thing",
        "something",
        "here",
        "there",
        "downloads",
        "documents",
        "dokumente",
        "desktop",
        "schreibtisch",
        "applications",
        "programme",
        "apps",
        "pictures",
        "bilder",
        "movies",
        "filme",
        "recents",
        "zuletzt benutzt",
        "airdrop",
        "icloud",
        "icloud drive",
        "trash",
        "empty trash",
        "papierkorb",
        "file",
        "ablage",
        "datei",
        "edit",
        "bearbeiten",
        "view",
        "darstellung",
        "window",
        "fenster",
        "help",
        "hilfe",
        "search",
        "suche",
        "find",
        "get info",
        "info",
        "new tab",
        "a new tab",
        "neuer tab",
        "neuen tab",
        "einen neuen tab",
        "new window",
        "a new window",
        "neues fenster",
        "new folder",
        "a new folder",
        "neuer ordner",
        "new note",
        "a new note",
        "neue notiz",
        "next tab",
        "previous tab",
        "last tab",
        "first tab",
        "second tab",
        "third tab",
        "nächster tab",
        "vorheriger tab",
        "bluetooth",
        "wifi",
        "wi fi",
        "wlan",
        "network",
        "netzwerk",
        "wallpaper",
        "hintergrundbild",
        "background",
        "display",
        "displays",
        "monitore",
        "sound",
        "ton",
        "battery",
        "batterie",
        "energy",
        "energie",
        "privacy",
        "datenschutz",
        "security",
        "sicherheit",
        "accessibility",
        "bedienungshilfen",
        "notifications",
        "mitteilungen",
        "appearance",
        "erscheinungsbild",
        "dark mode",
        "light mode",
        "dock",
        "menu bar",
        "menüleiste",
        "trackpad",
        "keyboard",
        "tastatur",
        "mouse",
        "maus",
        "siri",
        "spotlight",
        "keychain",
        "schlüsselbund",
        "flagged",
        "today",
        "inbox",
        "posteingang",
        "eingang",
        "sent",
        "drafts",
        "bookmarks",
        "lesezeichen",
        "history",
        "verlauf",
        "sidebar",
        "seitenleiste",
        "lyrics",
        "queue",
        "fullscreen",
        "full screen",
        "captions",
        "subtitles",
        "inspector",
    }
)

# Pure websites handled by Browser Mode unless the user explicitly asks for "... app" / ".app"
# or has a standalone native desktop bundle installed outside Chrome PWA stubs.
_WEB_SITE_TARGETS: frozenset[str] = frozenset(
    {
        "gmail",
        "google mail",
        "google",
        "google flights",
        "flights",
        "google maps",
        "google news",
        "google translate",
        "translate",
        "google docs",
        "google drive",
        "drive",
        "google sheets",
        "google slides",
        "google calendar",
        "youtube",
        "yt",
        "wikipedia",
        "wiki",
        "github",
        "amazon",
        "reddit",
        "hacker news",
        "hn",
        "duckduckgo",
        "ddg",
        "bing",
        "stack overflow",
        "stackoverflow",
        "linkedin",
        "twitter",
        "x",
        "x.com",
        "outlook",
        "outlook web",
        "whatsapp web",
        "netflix",
        "booking",
        "booking.com",
        "ebay",
        "the web",
        "web",
        "internet",
        "the internet",
        "online",
    }
)

# Trailing nouns that indicate an in-window UI element or file rather than an application.
_UI_OBJECT_SUFFIX_RE = re.compile(
    r"\b(?:folder|ordner|file|datei|document|dokument|report|bericht|tab|tabs|"
    r"window|fenster|panel|pane|menu|menü|link|button|knopf|schaltfläche|"
    r"channel|kanal|slide|folie|frame|inspector|sidebar|seitenleiste|dropdown|"
    r"bar|leiste|conversation|unterhaltung|chat|huddle|note|notiz|video|clip|reel|"
    r"page|seite|website|webseite|site|homepage|article|artikel|form|formular|"
    r"field|feld|sheet|dialog|playlist|song|track|album|meeting|event|termin|"
    r"section|option|options|checkbox|switch|toggle)\s*$",
    re.IGNORECASE,
)

# Compound / multi-step connectors that mean the prompt does more than just launch an app.
_COMPOUND_CLAUSE_RE = re.compile(
    r"\b(?:and\s+then|and\s+(?:go|open|search|show|click|type|find|make|create|play|check|export|save|tidy|sort)|"
    r"then\s+\w+|und\s+dann|danach|so\s+(?:i|that)\s+can|in\s+a\s+new\s+tab|in\s+(?:einem\s+)?neuen\s+tab|"
    r"with\s+the\s+shortcut|for\s+the\s+selected)\b|->|→",
    re.IGNORECASE,
)

# Prepositions inside the target ("search in spotify", "trim bar in QuickTime", "gmail in safari").
_INNER_PREPOSITION_RE = re.compile(
    r"\b(?:in|into|inside|within|from|on|at|for|with|mit|auf|aus|im|in\s+der|in\s+dem)\b",
    re.IGNORECASE,
)

_URL_OR_FILE_RE = re.compile(
    r"(?:^(?:https?|file)://|localhost:\d+|127\.0\.0\.1:\d+|"
    r"\.(?:com|org|net|de|io|ai|dev|co|uk|fr|eu|edu|gov|tv|me|gg|fm|sh|"
    r"ts|tsx|js|jsx|py|swift|rs|go|java|kt|c|cpp|h|hpp|md|txt|pdf|json|yaml|yml|"
    r"toml|xml|html|css|csv|xlsx|xls|docx|doc|pptx|ppt|png|jpg|jpeg|gif|webp|svg|"
    r"mp4|mov|mkv|mp3|wav|zip|tar|gz|dmg|pkg)$)",
    re.IGNORECASE,
)

_POLITE_PREFIX_RE = re.compile(
    r"^\s*(?:(?:please|pls|can\s+you|could\s+you|would\s+you|will\s+you|"
    r"kannst\s+du(?:\s+mir)?(?:\s+mal)?(?:\s+bitte)?|"
    r"könntest\s+du(?:\s+mir)?(?:\s+mal)?(?:\s+bitte)?|"
    r"koenntest\s+du(?:\s+mir)?(?:\s+mal)?(?:\s+bitte)?|"
    r"würdest\s+du(?:\s+mir)?(?:\s+mal)?(?:\s+bitte)?|"
    r"wuerdest\s+du(?:\s+mir)?(?:\s+mal)?(?:\s+bitte)?|"
    r"machst\s+du(?:\s+mir)?(?:\s+mal)?(?:\s+bitte)?|"
    r"bitte(?:\s+mal)?|mal\s+kurz|mal)\s+)*",
    re.IGNORECASE,
)

_POLITE_SUFFIX_RE = re.compile(
    r"(?:\s+(?:please|pls|bitte|for\s+me|right\s+now|now|jetzt|kurz|mal|thanks|thank\s+you|danke))+\s*$",
    re.IGNORECASE,
)

# Launch verbs + natural keyboard/STT typos.
_OPEN_VERB_PATTERN = (
    r"(?:"
    r"open(?:\s+up)?|opne(?:\s+up)?|oepn(?:\s+up)?|opeen(?:\s+up)?|opn(?:\s+up)?|openup|"
    r"launch|lauch|luanch|lanuch|lunch|launc|lanch|"
    r"start(?:\s+up)?|strat(?:\s+up)?|satrt(?:\s+up)?|strt(?:\s+up)?|startup|"
    r"run|fire\s+up|boot\s+up|bring\s+up|brign\s+up|pull\s+up|spin\s+up|"
    r"activate|actviate|focus(?:\s+on)?|focs(?:\s+on)?|"
    r"öffne|oeffne|starte"
    r")"
)

_UNAMBIGUOUS_LAUNCH_VERB_RE = re.compile(
    r"^(?:launch|lauch|luanch|lanuch|lunch|launc|lanch|fire\s+up|boot\s+up|spin\s+up|activate|actviate|starte)\b",
    re.IGNORECASE,
)

_SWITCH_VERB_PATTERN = (
    r"(?:"
    r"switch(?:\s+over)?\s+to|swich(?:\s+over)?\s+to|swtich(?:\s+over)?\s+to|"
    r"swith(?:\s+over)?\s+to|swithc(?:\s+over)?\s+to|scitch(?:\s+over)?\s+to|"
    r"go(?:\s+over)?\s+to|goto|got\s+o|go\s+ot|"
    r"jump\s+to|jmp\s+to|hop\s+to|change\s+to|swap\s+to|move\s+to|"
    r"wechsle\s+(?:zu|zum|zur)|wechsel\s+(?:zu|zum|zur)|geh(?:e)?\s+(?:zu|zum|zur)"
    r")"
)

_OPEN_CMD_RE = re.compile(r"^" + _OPEN_VERB_PATTERN + r"\s+(?P<target>.+)$", re.IGNORECASE)
_SWITCH_CMD_RE = re.compile(r"^" + _SWITCH_VERB_PATTERN + r"\s+(?P<target>.+)$", re.IGNORECASE)
_BRING_FRONT_RE = re.compile(
    r"^(?:bring|put)\s+(?P<target>.+?)\s+(?:to\s+(?:the\s+)?front|in\s+front|forward)$",
    re.IGNORECASE,
)
_GERMAN_AUFMACHEN_RE = re.compile(
    r"^(?:mach(?:e)?)\s+(?:mir\s+)?(?:mal\s+)?(?:kurz\s+)?(?:bitte\s+)?(?P<target>.+?)\s+auf$",
    re.IGNORECASE,
)
_GERMAN_VERB_FINAL_RE = re.compile(
    r"^(?:mir\s+)?(?:mal\s+)?(?:kurz\s+)?(?:bitte\s+)?(?P<target>.+?)\s+(?:bitte\s+)?(?:öffnen|oeffnen|starten|aufmachen)$",
    re.IGNORECASE,
)
_GERMAN_SWITCH_FINAL_RE = re.compile(
    r"^(?:zu|zum|zur)\s+(?P<target>.+?)\s+(?:wechseln|gehen)$",
    re.IGNORECASE,
)


def parse_app_launch_intent(prompt: str) -> ParsedAppLaunch | None:
    """Parse a single-step app launch/switch prompt, or return None if not an app launch."""
    if not prompt or not prompt.strip():
        return None
    cleaned = strip_wake_name(prompt).strip()
    cleaned = re.sub(r"[\s.!?]+$", "", cleaned).strip()
    if not cleaned or len(cleaned) > 120:
        return None

    if _COMPOUND_CLAUSE_RE.search(cleaned):
        return None

    cleaned = _POLITE_PREFIX_RE.sub("", cleaned).strip()
    if not cleaned:
        return None

    verb_kind: LaunchVerbKind = "open"
    unambiguous_verb = False
    raw_target = ""

    m_switch = _SWITCH_CMD_RE.match(cleaned)
    if m_switch:
        verb_kind = "switch"
        unambiguous_verb = not cleaned.lower().startswith(("go ", "goto", "got ", "geh"))
        raw_target = m_switch.group("target").strip()
    else:
        m_front = _BRING_FRONT_RE.match(cleaned)
        if m_front:
            verb_kind = "switch"
            unambiguous_verb = True
            raw_target = m_front.group("target").strip()
        else:
            m_de = _GERMAN_AUFMACHEN_RE.match(cleaned)
            if m_de:
                verb_kind = "open"
                raw_target = m_de.group("target").strip()
            else:
                m_sw_final = _GERMAN_SWITCH_FINAL_RE.match(cleaned)
                if m_sw_final:
                    verb_kind = "switch"
                    unambiguous_verb = True
                    raw_target = m_sw_final.group("target").strip()
                else:
                    m_de_final = _GERMAN_VERB_FINAL_RE.match(cleaned)
                    if m_de_final:
                        verb_kind = "open"
                        unambiguous_verb = m_de_final.group(0).lower().endswith("starten")
                        raw_target = m_de_final.group("target").strip()
                    else:
                        m_open = _OPEN_CMD_RE.match(cleaned)
                        if not m_open:
                            return None
                        verb_kind = "open"
                        unambiguous_verb = bool(_UNAMBIGUOUS_LAUNCH_VERB_RE.match(cleaned))
                        raw_target = m_open.group("target").strip()

    raw_target = _POLITE_SUFFIX_RE.sub("", raw_target).strip(" .!?\"'“”‘’")
    if not raw_target:
        return None

    # Strip German casual particles right after the verb ("open mal kurz Spotify" -> "Spotify").
    raw_target = re.sub(r"^(?:mir\s+)?(?:mal\s+)?(?:kurz\s+)?(?:bitte\s+)?", "", raw_target, flags=re.IGNORECASE).strip()
    if not raw_target:
        return None

    # Tab-switching ("switch to tab 2") belongs to Browser Mode.
    if re.match(r"^(?:the\s+)?(?:tab\s+\d+|\d+(?:st|nd|rd|th)\s+tab)$", raw_target, re.IGNORECASE):
        return None

    if _INNER_PREPOSITION_RE.search(raw_target):
        return None

    explicit_dot_app = raw_target.lower().endswith(".app")
    if explicit_dot_app:
        raw_target = raw_target[:-4].strip()

    # Reject URLs and filenames (exceptzoom.us).
    if not explicit_dot_app and raw_target.lower() != "zoom.us" and _URL_OR_FILE_RE.search(raw_target):
        return None

    had_leading_article = bool(
        re.match(r"^(?:the|my|a|an|die|den|das|dem|der|mein(?:e|en|em|er)?)\s+", raw_target, re.IGNORECASE)
    )
    target_no_article = re.sub(
        r"^(?:the|my|a|an|die|den|das|dem|der|mein(?:e|en|em|er)?)\s+",
        "",
        raw_target,
        flags=re.IGNORECASE,
    ).strip()

    explicit_app_word = explicit_dot_app
    if re.search(r"\s+(?:app|application|programm|desktop\s+app)$", target_no_article, re.IGNORECASE):
        stripped_app = re.sub(
            r"\s+(?:app|application|programm|desktop\s+app)$",
            "",
            target_no_article,
            flags=re.IGNORECASE,
        ).strip()
        if stripped_app and _norm(target_no_article) not in _KNOWN_BY_ALIAS:
            target_no_article = stripped_app
        explicit_app_word = True

    if not target_no_article or len(target_no_article.split()) > 5:
        return None

    # Reject phrases with trailing UI nouns ("budget file", "Q4 report", "Lyrics panel", "Work Projects folder")
    # unless explicitly marked with ".app" / "app".
    if not explicit_app_word and _UI_OBJECT_SUFFIX_RE.search(target_no_article):
        return None

    norm_target = _norm(target_no_article)
    if not norm_target:
        return None

    if not explicit_app_word and norm_target in _NON_APP_EXACT_TARGETS:
        return None

    return ParsedAppLaunch(
        verb_kind=verb_kind,
        raw_target=raw_target,
        cleaned_target=target_no_article,
        explicit_app_word=explicit_app_word,
        unambiguous_verb=unambiguous_verb,
        had_leading_article=had_leading_article,
    )


def _damerau_levenshtein(a: str, b: str) -> int:
    """Optimal string alignment distance (handles adjacent transpositions like 'opne'/'chorme')."""
    if a == b:
        return 0
    la, lb = len(a), len(b)
    if la == 0:
        return lb
    if lb == 0:
        return la
    prev2: list[int] = []
    prev1 = list(range(lb + 1))
    curr = [0] * (lb + 1)
    for i in range(1, la + 1):
        curr[0] = i
        ca = a[i - 1]
        for j in range(1, lb + 1):
            cb = b[j - 1]
            cost = 0 if ca == cb else 1
            val = min(prev1[j] + 1, curr[j - 1] + 1, prev1[j - 1] + cost)
            if i > 1 and j > 1 and ca == b[j - 2] and a[i - 2] == cb:
                val = min(val, prev2[j - 2] + 1)
            curr[j] = val
        prev2 = prev1
        prev1 = list(curr)
    return prev1[lb]


def _fuzzy_similarity(query: str, candidate: str) -> float:
    """Whole-phrase similarity score in 0..1 combining transposition edit distance and SequenceMatcher."""
    if not query or not candidate:
        return 0.0
    if query == candidate:
        return 1.0
    max_len = max(len(query), len(candidate))
    if abs(len(query) - len(candidate)) > max(3, int(max_len * 0.35)):
        return 0.0
    dist = _damerau_levenshtein(query, candidate)
    max_edits = 1 if max_len <= 5 else (2 if max_len <= 12 else 3)
    if dist > max_edits:
        return 0.0
    edit_score = 1.0 - (dist / max_len)
    seq_score = difflib.SequenceMatcher(None, query, candidate).ratio()
    return max(edit_score, seq_score)


class AppCatalog:
    """Fast mtime-cached index of installed macOS `.app` bundles."""

    _CORE_SERVICES_USER_APPS: tuple[str, ...] = (
        "/System/Library/CoreServices/Finder.app",
        "/System/Library/CoreServices/Applications/Keychain Access.app",
        "/System/Library/CoreServices/Applications/Screen Sharing.app",
        "/System/Library/CoreServices/Applications/Archive Utility.app",
    )

    def __init__(
        self,
        *,
        search_dirs: list[Path] | None = None,
        enable_spotlight: bool = True,
        cache_ttl_sec: float = 12.0,
    ) -> None:
        self._explicit_dirs = search_dirs
        self._enable_spotlight = enable_spotlight
        self._cache_ttl_sec = cache_ttl_sec
        self._cached_at: float = 0.0
        self._cached_sig: tuple[Any, ...] = ()
        self._apps: list[InstalledApp] = []
        self._by_norm_alias: dict[str, InstalledApp] = {}
        self._by_bundle_id: dict[str, InstalledApp] = {}
        self._plist_cache: dict[tuple[str, float], tuple[str, str, tuple[str, ...], bool]] = {}
        self._spotlight_cached_at: float = -1e9
        self._spotlight_paths: list[Path] = []
        self._ls_bundle_cache: dict[str, tuple[float, InstalledApp | None]] = {}

    def _effective_search_dirs(self) -> tuple[list[Path], bool]:
        """Return (directories, strict_override). When PLOV_APP_SEARCH_DIRS or explicit dirs are set,
        only those directories are scanned so tests and controlled verifications are deterministic."""
        if self._explicit_dirs is not None:
            return list(self._explicit_dirs), True
        env_raw = os.environ.get("PLOV_APP_SEARCH_DIRS", "").strip()
        if env_raw:
            paths = [Path(p).expanduser() for p in env_raw.split(":") if p.strip()]
            return paths, True
        dirs = [
            Path("/Applications"),
            Path.home() / "Applications",
            Path("/System/Applications"),
            Path("/System/Applications/Utilities"),
            Path("/System/Cryptexes/App/System/Applications"),
            Path("/System/Volumes/Preboot/Cryptexes/App/System/Applications"),
        ]
        return dirs, False

    def _read_bundle_metadata(self, app_path: Path) -> tuple[str, str, tuple[str, ...], bool]:
        """Return (display_name, bundle_id, aliases, is_background_only)."""
        stem = app_path.stem
        info_plist = app_path / "Contents" / "Info.plist"
        try:
            mtime = info_plist.stat().st_mtime
        except OSError:
            return stem, "", (stem,), False

        cache_key = (str(app_path), mtime)
        cached = self._plist_cache.get(cache_key)
        if cached is not None:
            return cached

        display_name = stem
        bundle_id = ""
        aliases: list[str] = [stem]
        bg_only = False
        try:
            with info_plist.open("rb") as fp:
                plist = plistlib.load(fp)
            if isinstance(plist, dict):
                bg_only = bool(plist.get("LSBackgroundOnly"))
                bundle_id = str(plist.get("CFBundleIdentifier") or "").strip()
                disp = str(plist.get("CFBundleDisplayName") or "").strip()
                bname = str(plist.get("CFBundleName") or "").strip()
                exe = str(plist.get("CFBundleExecutable") or "").strip()
                if disp:
                    display_name = disp
                    aliases.append(disp)
                elif bname:
                    display_name = bname
                if bname and bname not in aliases:
                    aliases.append(bname)
                if exe and len(exe) >= 3 and exe not in aliases:
                    aliases.append(exe)
                if bundle_id:
                    tail = bundle_id.rsplit(".", 1)[-1]
                    if len(tail) >= 3 and tail.lower() not in {"app", "client", "desktop", "macos", "mac"} and tail not in aliases:
                        aliases.append(tail)
        except Exception:
            pass

        result = (display_name, bundle_id, tuple(aliases), bg_only)
        self._plist_cache[cache_key] = result
        return result

    def _collect_dir_bundles(self, root: Path) -> list[Path]:
        found: list[Path] = []
        if not root.is_dir():
            return found
        try:
            with os.scandir(root) as it:
                for entry in it:
                    name = entry.name
                    if name.startswith("."):
                        continue
                    if name.endswith(".app") and (entry.is_dir(follow_symlinks=True)):
                        found.append(Path(entry.path))
                    elif entry.is_dir(follow_symlinks=True) and not name.endswith(".framework"):
                        # One nested level (e.g. /Applications/Utilities, ~/Applications/Home Manager Apps).
                        try:
                            with os.scandir(entry.path) as sub_it:
                                for sub in sub_it:
                                    if not sub.name.startswith(".") and sub.name.endswith(".app") and sub.is_dir(follow_symlinks=True):
                                        found.append(Path(sub.path))
                        except OSError:
                            continue
        except OSError:
            return found
        return found

    def _query_spotlight_bundles(self) -> list[Path]:
        now = time.monotonic()
        if (now - self._spotlight_cached_at) < 60.0:
            return self._spotlight_paths
        self._spotlight_cached_at = now
        scope_args: list[str] = []
        for candidate_dir in (Path("/Applications"), Path.home() / "Applications", Path("/System/Applications")):
            if candidate_dir.is_dir():
                scope_args.extend(["-onlyin", str(candidate_dir)])
        if not scope_args:
            self._spotlight_paths = []
            return []
        try:
            proc = subprocess.run(
                ["mdfind", *scope_args, 'kMDItemContentType == "com.apple.application-bundle"'],
                capture_output=True,
                text=True,
                timeout=0.25,
                check=False,
            )
            if proc.returncode != 0:
                self._spotlight_paths = []
                return []
            out: list[Path] = []
            for raw_line in proc.stdout.splitlines():
                line = raw_line.strip()
                if not line or not line.endswith(".app"):
                    continue
                lower = line.lower()
                if (
                    "/deriveddata/" in lower
                    or "/.trash/" in lower
                    or "iphonesimulator" in lower
                    or ".app/contents/" in lower
                    or "updater.app" in lower
                    or "helper.app" in lower
                ):
                    continue
                p = Path(line)
                if p.is_dir():
                    out.append(p)
            self._spotlight_paths = out
            return out
        except Exception:
            self._spotlight_paths = []
            return []

    def _resolve_via_launch_services(self, bundle_ids: tuple[str, ...], canonical_name: str) -> InstalledApp | None:
        """Query LaunchServices (`plov-ax app-open --bundle ... --resolve-only`) for bundles outside standard dirs."""
        if not bundle_ids:
            return None
        cache_key = "|".join(bundle_ids)
        now = time.monotonic()
        cached = self._ls_bundle_cache.get(cache_key)
        if cached is not None and (now - cached[0]) < 30.0:
            return cached[1]
        ax_bin = Path(os.environ.get("PLOV_AX_BIN", str(DEFAULT_AX_BIN)))
        if not (ax_bin.is_file() and os.access(ax_bin, os.X_OK)):
            self._ls_bundle_cache[cache_key] = (now, None)
            return None
        cmd = [str(ax_bin), "app-open"]
        for bid in bundle_ids:
            cmd.extend(["--bundle", bid])
        cmd.append("--resolve-only")
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=0.25,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                data = json.loads(proc.stdout.strip())
                raw_path = str(data.get("path") or "").strip()
                resolved_bid = str((data.get("app") or {}).get("bundle_id") or bundle_ids[0])
                if data.get("ok") and raw_path and "/.trash/" not in raw_path.lower():
                    app_entry = InstalledApp(
                        name=canonical_name,
                        bundle_id=resolved_bid,
                        path=Path(raw_path),
                        aliases=(canonical_name,),
                    )
                    self._ls_bundle_cache[cache_key] = (now, app_entry)
                    return app_entry
        except Exception:
            pass
        self._ls_bundle_cache[cache_key] = (now, None)
        return None

    def refresh_if_needed(self, *, include_spotlight: bool = False) -> list[InstalledApp]:
        dirs, strict_override = self._effective_search_dirs()
        now = time.monotonic()
        dir_mtimes: list[tuple[str, float]] = []
        for d in dirs:
            try:
                dir_mtimes.append((str(d), d.stat().st_mtime))
            except OSError:
                dir_mtimes.append((str(d), -1.0))
        sig = (tuple(dir_mtimes), strict_override, include_spotlight)
        if (
            self._apps
            and sig == self._cached_sig
            and (now - self._cached_at) < self._cache_ttl_sec
        ):
            return self._apps

        bundle_paths: list[Path] = []
        seen_real: set[str] = set()

        def _add_path(p: Path) -> None:
            key = str(p)
            if key in seen_real:
                return
            seen_real.add(key)
            bundle_paths.append(p)

        for d in dirs:
            for b in self._collect_dir_bundles(d):
                _add_path(b)

        if not strict_override:
            for cs in self._CORE_SERVICES_USER_APPS:
                csp = Path(cs)
                if csp.is_dir():
                    _add_path(csp)
            if include_spotlight and self._enable_spotlight:
                for sp in self._query_spotlight_bundles():
                    _add_path(sp)

        apps: list[InstalledApp] = []
        by_alias: dict[str, InstalledApp] = {}
        by_bundle: dict[str, InstalledApp] = {}

        for bp in bundle_paths:
            display_name, bundle_id, raw_aliases, bg_only = self._read_bundle_metadata(bp)
            if bg_only:
                continue
            known = _KNOWN_BY_BUNDLE_ID.get(bundle_id.lower()) if bundle_id else None
            canonical = known.canonical_name if known else display_name
            merged_aliases = list(raw_aliases)
            if known:
                merged_aliases.append(known.canonical_name)
                merged_aliases.extend(known.aliases)
            app_entry = InstalledApp(
                name=canonical,
                bundle_id=bundle_id,
                path=bp,
                aliases=tuple(dict.fromkeys(merged_aliases)),
            )
            apps.append(app_entry)
            if bundle_id and bundle_id.lower() not in by_bundle:
                by_bundle[bundle_id.lower()] = app_entry
            for al in app_entry.aliases:
                na = _norm(al)
                if na and na not in by_alias:
                    by_alias[na] = app_entry

        self._apps = apps
        self._by_norm_alias = by_alias
        self._by_bundle_id = by_bundle
        self._cached_sig = sig
        self._cached_at = now
        return apps

    def _is_chrome_pwa_stub(self, app: InstalledApp) -> bool:
        return app.bundle_id.lower().startswith("com.google.chrome.app.") or "chrome apps" in str(app.path).lower()

    def resolve(self, parsed: ParsedAppLaunch) -> AppLaunchResolution | None:
        """Resolve a parsed launch request against installed apps and known macOS aliases."""
        query = _norm(parsed.cleaned_target)
        if not query:
            return None

        # Pure web destinations ("open gmail", "open wikipedia", "open github") stay in Browser Mode
        # unless the user explicitly asked for "... app" / ".app" or installed a real non-PWA bundle.
        is_web_site_name = query in _WEB_SITE_TARGETS and not parsed.explicit_app_word

        self.refresh_if_needed(include_spotlight=False)

        # 1. Exact match on installed apps
        exact_installed = self._by_norm_alias.get(query)
        if exact_installed is not None:
            if is_web_site_name and self._is_chrome_pwa_stub(exact_installed):
                return None
            return AppLaunchResolution(
                canonical_name=exact_installed.name,
                installed=True,
                verb_kind=parsed.verb_kind,
                app_path=exact_installed.path,
                bundle_id=exact_installed.bundle_id or None,
                match_kind="exact_installed",
            )

        if is_web_site_name:
            return None

        # 2. Exact match on known macOS app alias -> check bundle ID or Spotlight if outside /Applications
        known_spec = _KNOWN_BY_ALIAS.get(query)
        if known_spec is not None:
            found = self._find_known_installed(known_spec)
            if found is not None:
                return AppLaunchResolution(
                    canonical_name=known_spec.canonical_name,
                    installed=True,
                    verb_kind=parsed.verb_kind,
                    app_path=found.path,
                    bundle_id=found.bundle_id or (known_spec.bundle_ids[0] if known_spec.bundle_ids else None),
                    match_kind="alias_installed",
                )
            return AppLaunchResolution(
                canonical_name=known_spec.canonical_name,
                installed=False,
                verb_kind=parsed.verb_kind,
                bundle_id=known_spec.bundle_ids[0] if known_spec.bundle_ids else None,
                match_kind="alias_not_installed",
            )

        # 3. Refresh with Spotlight before fuzzy matching so Spotlight-only apps are found exact first.
        _, strict_override = self._effective_search_dirs()
        if not strict_override and self._enable_spotlight:
            self.refresh_if_needed(include_spotlight=True)
            spot_exact = self._by_norm_alias.get(query)
            if spot_exact is not None:
                return AppLaunchResolution(
                    canonical_name=spot_exact.name,
                    installed=True,
                    verb_kind=parsed.verb_kind,
                    app_path=spot_exact.path,
                    bundle_id=spot_exact.bundle_id or None,
                    match_kind="spotlight_installed",
                )

        # 4. Fuzzy typo match against installed apps AND known macOS app aliases (requires len >= 4).
        min_fuzzy = 0.84 if (parsed.had_leading_article and not parsed.explicit_app_word) else 0.78
        if len(query) >= 4:
            best_installed: tuple[float, InstalledApp] | None = None
            for alias_norm, inst_app in self._by_norm_alias.items():
                if is_web_site_name and self._is_chrome_pwa_stub(inst_app):
                    continue
                score = _fuzzy_similarity(query, alias_norm)
                if score >= min_fuzzy and (best_installed is None or score > best_installed[0]):
                    best_installed = (score, inst_app)

            best_known: tuple[float, KnownAppSpec] | None = None
            for alias_norm, spec in _KNOWN_BY_ALIAS.items():
                score = _fuzzy_similarity(query, alias_norm)
                if score >= min_fuzzy and (best_known is None or score > best_known[0]):
                    best_known = (score, spec)

            if best_installed is not None and (best_known is None or best_installed[0] >= best_known[0]):
                inst = best_installed[1]
                return AppLaunchResolution(
                    canonical_name=inst.name,
                    installed=True,
                    verb_kind=parsed.verb_kind,
                    app_path=inst.path,
                    bundle_id=inst.bundle_id or None,
                    match_kind="fuzzy_installed",
                )

            if best_known is not None:
                spec = best_known[1]
                found = self._find_known_installed(spec)
                if found is not None:
                    return AppLaunchResolution(
                        canonical_name=spec.canonical_name,
                        installed=True,
                        verb_kind=parsed.verb_kind,
                        app_path=found.path,
                        bundle_id=found.bundle_id or (spec.bundle_ids[0] if spec.bundle_ids else None),
                        match_kind="fuzzy_alias_installed",
                    )
                return AppLaunchResolution(
                    canonical_name=spec.canonical_name,
                    installed=False,
                    verb_kind=parsed.verb_kind,
                    bundle_id=spec.bundle_ids[0] if spec.bundle_ids else None,
                    match_kind="fuzzy_alias_not_installed",
                )

        # 5. Unambiguous app-launch phrasing ("launch SuperCollider", "open FooBar app", "switch to FooBar")
        # where the app is simply not installed on this Mac -> report cleanly in one line instead of guessing.
        # Phrases with a generic article ("open the quarterly report") fall through unless marked with "app".
        if parsed.explicit_app_word or (parsed.unambiguous_verb and not parsed.had_leading_article):
            display = parsed.cleaned_target.strip()
            if display and display[0].islower():
                display = display.title()
            return AppLaunchResolution(
                canonical_name=display,
                installed=False,
                verb_kind=parsed.verb_kind,
                match_kind="uninstalled_unknown",
            )

        return None

    def _find_known_installed(self, spec: KnownAppSpec) -> InstalledApp | None:
        for bid in spec.bundle_ids:
            hit = self._by_bundle_id.get(bid.lower())
            if hit is not None:
                return hit
        for al in (spec.canonical_name, *spec.aliases):
            hit = self._by_norm_alias.get(_norm(al))
            if hit is not None and not self._is_chrome_pwa_stub(hit):
                return hit
        _, strict_override = self._effective_search_dirs()
        if not strict_override and self._enable_spotlight:
            self.refresh_if_needed(include_spotlight=True)
            for bid in spec.bundle_ids:
                hit = self._by_bundle_id.get(bid.lower())
                if hit is not None:
                    return hit
            ls_hit = self._resolve_via_launch_services(spec.bundle_ids, spec.canonical_name)
            if ls_hit is not None:
                return ls_hit
        return None


RunnerFn = Callable[[AppLaunchResolution], Coroutine[Any, Any, dict[str, Any]]]


async def _default_nsworkspace_open(resolution: AppLaunchResolution) -> dict[str, Any]:
    """Open or activate `resolution` via `plov-ax app-open` (NSWorkspace), falling back to `/usr/bin/open -a`."""
    ax_bin = Path(os.environ.get("PLOV_AX_BIN", str(DEFAULT_AX_BIN)))
    if ax_bin.is_file() and os.access(ax_bin, os.X_OK):
        args: list[str] = [str(ax_bin), "app-open"]
        if resolution.app_path is not None:
            args.extend(["--path", str(resolution.app_path)])
        if resolution.bundle_id:
            args.extend(["--bundle", resolution.bundle_id])
        proc = await asyncio.create_subprocess_exec(
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout_b, _ = await asyncio.wait_for(proc.communicate(), timeout=3.5)
            raw = stdout_b.decode("utf-8", errors="replace").strip()
            if raw:
                data = json.loads(raw)
                if isinstance(data, dict) and data.get("ok"):
                    return data
        except Exception:
            try:
                proc.kill()
            except ProcessLookupError:
                pass

    native_client = NativeToolClient()
    if native_client.available():
        t_nat = time.perf_counter()
        nat_res = await native_client.execute("open_app", {"app": resolution.canonical_name})
        if nat_res.get("ok", True) and not nat_res.get("error"):
            return {
                "ok": True,
                "action": "open_app",
                "app": {"name": resolution.canonical_name, "bundle_id": resolution.bundle_id or "", "pid": 0},
                "path": str(resolution.app_path) if resolution.app_path else None,
                "duration_ms": round((time.perf_counter() - t_nat) * 1000.0, 2),
                "delivery": "bip_native",
            }

    target_arg = str(resolution.app_path) if resolution.app_path is not None else resolution.canonical_name
    t0 = time.perf_counter()
    proc2 = await asyncio.create_subprocess_exec(
        "/usr/bin/open",
        "-a",
        target_arg,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    _, stderr_b = await asyncio.wait_for(proc2.communicate(), timeout=3.5)
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    if proc2.returncode == 0:
        return {
            "ok": True,
            "action": "open_app",
            "app": {"name": resolution.canonical_name, "bundle_id": resolution.bundle_id or "", "pid": 0},
            "path": str(resolution.app_path) if resolution.app_path else None,
            "duration_ms": elapsed_ms,
            "delivery": "open_cli",
        }
    return {
        "ok": False,
        "error": stderr_b.decode("utf-8", errors="replace").strip() or "open_failed",
        "duration_ms": elapsed_ms,
    }


class AppLauncher:
    """High-level deterministic app launcher used by `/api/command`, `/api/voice/stream-turn`, and `open_app` decisions."""

    def __init__(
        self,
        catalog: AppCatalog | None = None,
        runner: RunnerFn | None = None,
    ) -> None:
        self.catalog = catalog or AppCatalog()
        self._runner: RunnerFn = runner or _default_nsworkspace_open

    def resolve_prompt(self, prompt: str) -> AppLaunchResolution | None:
        parsed = parse_app_launch_intent(prompt)
        if parsed is None:
            return None
        return self.catalog.resolve(parsed)

    def resolve_app_name(self, app_name: str, *, verb_kind: LaunchVerbKind = "open") -> AppLaunchResolution:
        cleaned = (app_name or "").strip().strip("'\"")
        if cleaned.lower().endswith(".app"):
            cleaned = cleaned[:-4].strip()
        synthetic = ParsedAppLaunch(
            verb_kind=verb_kind,
            raw_target=cleaned,
            cleaned_target=cleaned,
            explicit_app_word=True,
            unambiguous_verb=True,
        )
        res = self.catalog.resolve(synthetic)
        if res is not None:
            return res
        return AppLaunchResolution(
            canonical_name=cleaned or "Application",
            installed=False,
            verb_kind=verb_kind,
            match_kind="uninstalled_unknown",
        )

    async def execute_resolution(
        self,
        resolution: AppLaunchResolution,
        *,
        dry_run: bool = False,
    ) -> AppLaunchOutcome:
        t0 = time.perf_counter()
        if not resolution.installed:
            return AppLaunchOutcome(
                ok=True,
                executed=False,
                not_installed=True,
                canonical_name=resolution.canonical_name,
                bundle_id=resolution.bundle_id,
                app_path=None,
                pid=None,
                speech=f"{resolution.canonical_name} isn't installed on this Mac.",
                verb_kind=resolution.verb_kind,
                duration_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                delivery=None,
            )

        if dry_run:
            verb_word = "switch to" if resolution.verb_kind == "switch" else "open"
            return AppLaunchOutcome(
                ok=True,
                executed=False,
                not_installed=False,
                canonical_name=resolution.canonical_name,
                bundle_id=resolution.bundle_id,
                app_path=str(resolution.app_path) if resolution.app_path else None,
                pid=None,
                speech=f"Dry run: would {verb_word} {resolution.canonical_name}.",
                verb_kind=resolution.verb_kind,
                duration_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                delivery=None,
            )

        res = await self._runner(resolution)
        duration_ms = float(res.get("duration_ms") or round((time.perf_counter() - t0) * 1000.0, 2))
        if res.get("ok"):
            app_info = res.get("app") if isinstance(res.get("app"), dict) else {}
            pid_val = int(app_info.get("pid") or 0) or None
            speech = (
                f"Switched to {resolution.canonical_name}."
                if resolution.verb_kind == "switch"
                else f"Opened {resolution.canonical_name}."
            )
            return AppLaunchOutcome(
                ok=True,
                executed=True,
                not_installed=False,
                canonical_name=resolution.canonical_name,
                bundle_id=str(app_info.get("bundle_id") or resolution.bundle_id or "") or None,
                app_path=str(res.get("path") or resolution.app_path or "") or None,
                pid=pid_val,
                speech=speech,
                verb_kind=resolution.verb_kind,
                duration_ms=duration_ms,
                delivery=str(res.get("delivery") or "nsworkspace"),
            )

        err = str(res.get("error") or "could not launch").splitlines()[0][:120]
        return AppLaunchOutcome(
            ok=False,
            executed=False,
            not_installed=False,
            canonical_name=resolution.canonical_name,
            bundle_id=resolution.bundle_id,
            app_path=str(resolution.app_path) if resolution.app_path else None,
            pid=None,
            speech=f"Couldn't open {resolution.canonical_name}: {err}.",
            verb_kind=resolution.verb_kind,
            duration_ms=duration_ms,
            delivery=None,
        )
