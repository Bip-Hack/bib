"""Turn display text into words Bib's local TTS reads cleanly.

Phonon (`gradium/phonon-31m-en`) is a 31M-parameter English voice: it guesses badly
at digits, units, symbols, acronyms, paths and URLs. Every line Bib speaks passes
through `normalize_for_speech` right before synthesis (`voice._clean_text_for_tts`);
the text shown in the UI is left as written.

The pass is deterministic, offline and idempotent, so normalizing twice is harmless.
English only: the voice model is English only too.
"""

from __future__ import annotations

import re
import unicodedata

_ONES = (
    "zero one two three four five six seven eight nine ten eleven twelve thirteen "
    "fourteen fifteen sixteen seventeen eighteen nineteen"
).split()
_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()
_SCALES = ((10**12, "trillion"), (10**9, "billion"), (10**6, "million"), (1000, "thousand"))
_ORDINAL_SUFFIX_WORDS = {
    "one": "first",
    "two": "second",
    "three": "third",
    "five": "fifth",
    "eight": "eighth",
    "nine": "ninth",
    "twelve": "twelfth",
}


def number_to_words(value: int) -> str:
    """Spell an integer the way it is said aloud: 1203 -> 'one thousand two hundred three'."""
    if value < 0:
        return "minus " + number_to_words(-value)
    if value < 20:
        return _ONES[value]
    if value < 100:
        tens, rest = divmod(value, 10)
        return _TENS[tens] + (f"-{_ONES[rest]}" if rest else "")
    if value < 1000:
        hundreds, rest = divmod(value, 100)
        return f"{_ONES[hundreds]} hundred" + (f" {number_to_words(rest)}" if rest else "")
    for scale, name in _SCALES:
        if value >= scale:
            head, rest = divmod(value, scale)
            return f"{number_to_words(head)} {name}" + (f" {number_to_words(rest)}" if rest else "")
    return str(value)


def ordinal_to_words(value: int) -> str:
    """21 -> 'twenty-first'."""
    head, space, last_word = number_to_words(value).rpartition(" ")
    prefix, dash, last = last_word.rpartition("-")
    if last in _ORDINAL_SUFFIX_WORDS:
        last = _ORDINAL_SUFFIX_WORDS[last]
    elif last.endswith("y"):
        last = last[:-1] + "ieth"
    else:
        last += "th"
    return f"{head}{space}{prefix}{dash}{last}"


def _year_to_words(value: int) -> str:
    high, low = divmod(value, 100)
    return f"{number_to_words(high)} {number_to_words(low)}"


def _digits_to_words(digits: str) -> str:
    return " ".join(_ONES[int(d)] for d in digits)


# ---------------------------------------------------------------------------
# Markdown, links, paths
# ---------------------------------------------------------------------------

_MARKDOWN_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"```.*?```", re.S), " "),
    (re.compile(r"```"), " "),
    (re.compile(r"`([^`]*)`"), r"\1"),
    (re.compile(r"!\[([^\]]*)\]\([^)]*\)"), r"\1"),
    (re.compile(r"\[([^\]]+)\]\([^)]*\)"), r"\1"),
    (re.compile(r"\*\*(.+?)\*\*"), r"\1"),
    (re.compile(r"__(.+?)__"), r"\1"),
    (re.compile(r"~~(.+?)~~"), r"\1"),
    (re.compile(r"(?<!\w)\*(?!\s)(.+?)(?<!\s)\*(?!\w)"), r"\1"),
    (re.compile(r"(?<!\w)_(?!\s)(.+?)(?<!\s)_(?!\w)"), r"\1"),
    (re.compile(r"^\s{0,3}#{1,6}\s+", re.M), ""),
    (re.compile(r"^\s{0,3}>\s?", re.M), ""),
    (re.compile(r"^\s*[-*+•]\s+", re.M), ""),
    (re.compile(r"^\s*\d{1,2}[.)]\s+(?=[A-Za-z])", re.M), ""),
)

_URL_RE = re.compile(r"\b(?:https?://|www\.)[^\s<>()\"']+", re.I)
_EMAIL_RE = re.compile(r"\b([\w.+-]+)@([\w-]+(?:\.[\w-]+)+)\b")
_BARE_DOMAIN_RE = re.compile(
    r"\b((?:[a-z0-9-]+\.)+(?:com|org|net|io|ai|dev|app|de|co|edu|gov))(?:/[^\s]*[^\s.,;:!?])?(?![\w])",
    re.I,
)
_LOCALHOST_PORT_RE = re.compile(r"\blocalhost:\d+\b", re.I)
_POSIX_PATH_RE = re.compile(r"(?<![\w:/.])((?:~|\.\.?)?/(?:[\w.@+-]+/)*[\w.@+-]+/?)")
_WINDOWS_PATH_RE = re.compile(r"\b[A-Za-z]:\\(?:[^\\\s]+\\)*[^\\\s]*")

_SPOKEN_EXTENSIONS = {
    "pdf": "P D F",
    "png": "P N G",
    "jpg": "J peg",
    "jpeg": "J peg",
    "gif": "gif",
    "txt": "text",
    "csv": "C S V",
    "json": "Jason",
    "md": "markdown",
    "py": "Python",
    "js": "J S",
    "ts": "T S",
    "swift": "Swift",
    "zip": "zip",
    "dmg": "D M G",
    "mp3": "M P three",
    "mp4": "M P four",
    "mov": "mov",
    "wav": "wave",
    "html": "H T M L",
    "css": "C S S",
    "sh": "S H",
    "gguf": "G G U F",
    "docx": "doc X",
    "xlsx": "excel file",
    "pptx": "P P T X",
    "key": "keynote",
    "app": "app",
}
_FILENAME_RE = re.compile(
    r"\b([\w-]+)\.(" + "|".join(sorted(_SPOKEN_EXTENSIONS, key=len, reverse=True)) + r")\b",
    re.I,
)


def _speak_host(host: str) -> str:
    host = host.split("@")[-1].split(":")[0].lower()
    host = host[4:] if host.startswith("www.") else host
    if host in {"127.0.0.1", "localhost", "0.0.0.0", "::1"}:
        return "localhost"
    return " dot ".join(part for part in host.split(".") if part)


def _speak_url(match: re.Match[str]) -> str:
    raw = match.group(0)
    trailing = ""
    while raw and raw[-1] in ".,;:!?":
        trailing = raw[-1] + trailing
        raw = raw[:-1]
    without_scheme = re.sub(r"^https?://", "", raw, flags=re.I)
    host = re.split(r"[/?#]", without_scheme, maxsplit=1)[0]
    return _speak_host(host) + trailing


def _speak_filename(name: str) -> str:
    stem, dot, ext = name.rpartition(".")
    if not dot or not stem:
        return name.replace("_", " ")
    spoken_ext = _SPOKEN_EXTENSIONS.get(ext.lower(), ext)
    return f"{stem.replace('_', ' ')} dot {spoken_ext}"


def _speak_path(path: str) -> str:
    parts = [p for p in re.split(r"[\\/]", path) if p and p not in {"~", ".", ".."}]
    if not parts:
        return "home" if path.startswith("~") else ""
    return _speak_filename(parts[-1])


# ---------------------------------------------------------------------------
# Keyboard shortcuts
# ---------------------------------------------------------------------------

_KEY_SYMBOLS = {
    "⌘": "Command",
    "⇧": "Shift",
    "⌥": "Option",
    "⌃": "Control",
    "⎋": "Escape",
    "⏎": "Return",
    "↩": "Return",
    "↵": "Return",
    "⌫": "Delete",
    "⌦": "Forward Delete",
    "⇥": "Tab",
    "␣": "Space",
    "⇪": "Caps Lock",
}
_ARROW_KEYS = {"←": "Left Arrow", "→": "Right Arrow", "↑": "Up Arrow", "↓": "Down Arrow"}
_KEY_NAMES = {
    "cmd": "Command",
    "command": "Command",
    "ctrl": "Control",
    "control": "Control",
    "shift": "Shift",
    "opt": "Option",
    "option": "Option",
    "alt": "Option",
    "fn": "Fn",
    "space": "Space",
    "tab": "Tab",
    "enter": "Return",
    "return": "Return",
    "esc": "Escape",
    "escape": "Escape",
    "delete": "Delete",
    "backspace": "Delete",
    "del": "Delete",
    "up": "Up Arrow",
    "down": "Down Arrow",
    "left": "Left Arrow",
    "right": "Right Arrow",
    "home": "Home",
    "end": "End",
    "pageup": "Page Up",
    "pagedown": "Page Down",
    ",": "Comma",
    ".": "Period",
    "/": "Slash",
    "-": "Minus",
    "=": "Equals",
    ";": "Semicolon",
    "`": "Backtick",
    "[": "Left Bracket",
    "]": "Right Bracket",
}
_MODIFIER_WORDS = r"(?:cmd|command|ctrl|control|shift|opt|option|alt|fn)"
_KEY_WORDS = (
    r"(?:f\d{1,2}|space|tab|enter|return|escape|esc|delete|backspace|del|up|down|left|right|"
    r"home|end|pageup|pagedown|[a-z0-9]|[,./\-=;`\[\]])"
)
_PLUS_COMBO_RE = re.compile(
    rf"(?<![\w+]){_MODIFIER_WORDS}(?:\s*\+\s*{_MODIFIER_WORDS})*\s*\+\s*{_KEY_WORDS}(?![\w])",
    re.I,
)
_SYMBOL_COMBO_RE = re.compile(
    r"([⌘⇧⌥⌃]+)\s*(F\d{1,2}|[A-Za-z0-9]|[←→↑↓⏎↩↵⌫⌦⎋⇥␣]|Space|Tab|Return|Enter|Delete|Esc(?:ape)?)?(?![a-z])"
)


def _key_name(token: str) -> str:
    token = token.strip()
    lowered = token.lower()
    if lowered in _KEY_NAMES:
        return _KEY_NAMES[lowered]
    if token in _KEY_SYMBOLS:
        return _KEY_SYMBOLS[token]
    if token in _ARROW_KEYS:
        return _ARROW_KEYS[token]
    if re.fullmatch(r"f\d{1,2}", lowered):
        return "F" + lowered[1:]
    return token.upper() if len(token) == 1 else token.capitalize()


def _speak_plus_combo(match: re.Match[str]) -> str:
    parts = [p for p in re.split(r"\s*\+\s*", match.group(0)) if p]
    return " ".join(_key_name(p) for p in parts)


def _speak_symbol_combo(match: re.Match[str]) -> str:
    names = [_KEY_SYMBOLS[ch] for ch in match.group(1)]
    if match.group(2):
        names.append(_key_name(match.group(2)))
    return " " + " ".join(names) + " "


def spoken_shortcut(keys: str) -> str:
    """'cmd+shift+n' or '⌘⇧N' -> 'Command Shift N'; other text is returned trimmed."""
    spoken = _SYMBOL_COMBO_RE.sub(_speak_symbol_combo, (keys or "").strip())
    spoken = _PLUS_COMBO_RE.sub(_speak_plus_combo, spoken)
    return re.sub(r"\s+", " ", spoken).strip()


# ---------------------------------------------------------------------------
# Terms, symbols, units
# ---------------------------------------------------------------------------

_TERMS: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(pattern), spoken)
    for pattern, spoken in (
        (r"\b2FA\b", "two F A"),
        (r"\bMFA\b", "M F A"),
        (r"\bchDB\b", "C H D B"),
        (r"\bmacOS\b", "Mac O S"),
        (r"\biPadOS\b", "iPad O S"),
        (r"\biOS\b", "i O S"),
        (r"\bAX(?=[A-Z][a-z])", "A X "),
        (r"\bAX\b", "A X"),
        (r"\bLLMs\b", "L L Ms"),
        (r"\bLLM\b", "L L M"),
        (r"\bSLM\b", "S L M"),
        (r"\bGGUF\b", "G G U F"),
        (r"\bTTS\b", "T T S"),
        (r"\bSTT\b", "S T T"),
        (r"\bASR\b", "A S R"),
        (r"\bOTP\b", "O T P"),
        (r"\bUI\b", "U I"),
        (r"\bAI\b", "A I"),
        (r"\bAPIs\b", "A P Is"),
        (r"\bAPI\b", "A P I"),
        (r"\bURLs\b", "U R Ls"),
        (r"\bURL\b", "U R L"),
        (r"\bCPU\b", "C P U"),
        (r"\bGPU\b", "G P U"),
        (r"\bNPU\b", "N P U"),
        (r"\bMLX\b", "M L X"),
        (r"\bPDFs\b", "P D Fs"),
        (r"\bPDF\b", "P D F"),
        (r"\bCLI\b", "C L I"),
        (r"\bSDK\b", "S D K"),
        (r"\bJSON\b", "Jason"),
        (r"\bSQL\b", "sequel"),
        (r"\bQ&A\b", "Q and A"),
        (r"\bOK\b", "okay"),
        (r"\bp50\b", "median"),
        (r"(?<!\w)e\.g\.", "for example"),
        (r"(?<!\w)i\.e\.", "that is"),
        (r"\betc\.", "et cetera"),
        (r"\bvs\.?(?=\s)", "versus"),
    )
)

_UNIT_WORDS = {
    "ms": ("millisecond", "milliseconds"),
    "s": ("second", "seconds"),
    "sec": ("second", "seconds"),
    "secs": ("second", "seconds"),
    "min": ("minute", "minutes"),
    "mins": ("minute", "minutes"),
    "h": ("hour", "hours"),
    "hr": ("hour", "hours"),
    "hrs": ("hour", "hours"),
    "tb": ("terabyte", "terabytes"),
    "gb": ("gigabyte", "gigabytes"),
    "mb": ("megabyte", "megabytes"),
    "kb": ("kilobyte", "kilobytes"),
    "ghz": ("gigahertz", "gigahertz"),
    "mhz": ("megahertz", "megahertz"),
    "khz": ("kilohertz", "kilohertz"),
    "hz": ("hertz", "hertz"),
    "fps": ("frame per second", "frames per second"),
    "tok/s": ("token per second", "tokens per second"),
    "t/s": ("token per second", "tokens per second"),
    "px": ("pixel", "pixels"),
    "db": ("decibel", "decibels"),
}
_NUMBER = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?"
_UNIT_RE = re.compile(
    rf"(?<![\w.])({_NUMBER})\s?(ms|secs?|s|mins?|hrs?|h|TB|GB|MB|KB|kB|GHz|MHz|kHz|Hz|fps|tok/s|t/s|px|dB)(?![\w/])"
)
_SCALE_SUFFIX_RE = re.compile(rf"(?<![\w.])({_NUMBER})(k|M)(?![\w])")
_MULTIPLIER_RE = re.compile(rf"(?<![\w.])({_NUMBER})\s?[x×](?!\w)")
_CURRENCY_RE = re.compile(rf"([$€£])\s?({_NUMBER})")
_CURRENCY_WORDS = {"$": "dollars", "€": "euros", "£": "pounds"}
_ORDINAL_RE = re.compile(r"\b(\d+)(st|nd|rd|th)\b", re.I)
_CLOCK_RE = re.compile(r"\b([01]?\d|2[0-3]):([0-5]\d)\b")
_VERSION_RE = re.compile(r"\b\d+(?:\.\d+){2,}\b")
_YEAR_CUE_RE = re.compile(r"\b(?:in|since|by|from|until|till|of|before|after|around|circa)\s+$", re.I)
_NUMBER_RE = re.compile(r"(?<![\w.])(-?)(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d+))?(?!\d)")

_EMOJI_EXTRAS = {"\u200d", "\ufe0f", "\ufe0e", "\u20e3"}


def _speak_unit(match: re.Match[str]) -> str:
    number, unit = match.group(1), match.group(2)
    singular, plural = _UNIT_WORDS[unit.lower()]
    return f"{number} {singular if number == '1' else plural}"


def _speak_clock(match: re.Match[str]) -> str:
    hours, minutes = int(match.group(1)), int(match.group(2))
    if minutes == 0:
        return f"{number_to_words(hours)} o'clock"
    minute_words = f"oh {_ONES[minutes]}" if minutes < 10 else number_to_words(minutes)
    return f"{number_to_words(hours)} {minute_words}"


def _speak_number(match: re.Match[str], text: str) -> str:
    sign, integer_part, decimals = match.group(1), match.group(2), match.group(3)
    plain = integer_part.replace(",", "")
    if "," not in integer_part and decimals is None and (
        (len(plain) > 1 and plain.startswith("0")) or len(plain) >= 8
    ):
        spoken = _digits_to_words(plain)
    else:
        value = int(plain)
        if (
            not sign
            and decimals is None
            and "," not in integer_part
            and 1990 <= value <= 2039
            and not 2000 <= value <= 2009
            and _YEAR_CUE_RE.search(text[: match.start()])
        ):
            spoken = _year_to_words(value)
        else:
            spoken = number_to_words(value)
        if decimals is not None:
            spoken += " point " + _digits_to_words(decimals)
    return ("minus " if sign else "") + spoken


def _strip_emoji(text: str) -> str:
    kept = []
    for ch in text:
        if ch in _EMOJI_EXTRAS or 0x1F3FB <= ord(ch) <= 0x1F3FF:
            continue
        if unicodedata.category(ch) in ("So", "Cs", "Co"):
            continue
        kept.append(ch)
    return "".join(kept)


_SENTENCE_END_RE = re.compile(r"[.!?]+[\"')\]]*(?=\s|$)")
_ABBREVIATIONS = frozenset("mr mrs ms dr prof sr jr st vs etc e.g i.e no fig approx".split())


def trim_to_sentences(text: str, max_sentences: int = 2) -> str:
    """Keep the first `max_sentences` sentences of a spoken reply, on one line."""
    flat = re.sub(r"\s+", " ", text or "").strip()
    count = 0
    for match in _SENTENCE_END_RE.finditer(flat):
        words = flat[: match.start()].split()
        if words and words[-1].lower().rstrip(".") in _ABBREVIATIONS and flat[match.start()] == ".":
            continue
        count += 1
        if count == max_sentences:
            return flat[: match.end()].strip()
    return flat


def normalize_for_speech(text: str) -> str:
    """Rewrite text so a small TTS voice reads it naturally. Safe to call twice."""
    if not text:
        return ""
    spoken = text.replace("\u2019", "'").replace("\u2018", "'").replace("\u2026", "...")

    for pattern, replacement in _MARKDOWN_RULES:
        spoken = pattern.sub(replacement, spoken)
    # A line break after a word is a spoken pause, not a run-on.
    spoken = re.sub(r"(?<=[\w)])[ \t]*\n+\s*", ". ", spoken)

    spoken = _URL_RE.sub(_speak_url, spoken)
    spoken = _LOCALHOST_PORT_RE.sub("localhost", spoken)
    spoken = _EMAIL_RE.sub(lambda m: f"{m.group(1)} at {_speak_host(m.group(2))}", spoken)
    spoken = _WINDOWS_PATH_RE.sub(lambda m: _speak_path(m.group(0)), spoken)
    spoken = _POSIX_PATH_RE.sub(lambda m: _speak_path(m.group(1)), spoken)
    spoken = _FILENAME_RE.sub(lambda m: _speak_filename(m.group(0)), spoken)
    spoken = _BARE_DOMAIN_RE.sub(lambda m: _speak_host(m.group(1)), spoken)

    spoken = _SYMBOL_COMBO_RE.sub(_speak_symbol_combo, spoken)
    spoken = _PLUS_COMBO_RE.sub(_speak_plus_combo, spoken)
    for symbol, name in _KEY_SYMBOLS.items():
        spoken = spoken.replace(symbol, f" {name} ")
    spoken = re.sub(r"\s*(?:->|=>|→)\s*", ", then ", spoken)
    spoken = re.sub(r"[←↑↓]", " ", spoken)

    spoken = _UNIT_RE.sub(_speak_unit, spoken)
    spoken = re.sub(r"(?<=\d)\s?°C\b", " degrees Celsius", spoken)
    spoken = re.sub(r"(?<=\d)\s?°F\b", " degrees Fahrenheit", spoken)
    spoken = spoken.replace("°", " degrees")
    spoken = _strip_emoji(spoken)

    for pattern, replacement in _TERMS:
        spoken = pattern.sub(replacement, spoken)

    spoken = _CURRENCY_RE.sub(lambda m: f"{m.group(2)} {_CURRENCY_WORDS[m.group(1)]}", spoken)
    spoken = re.sub(r"(?<=\d)\s?%", " percent", spoken)
    spoken = spoken.replace("%", " percent")
    spoken = _MULTIPLIER_RE.sub(r"\1 times", spoken)
    spoken = _SCALE_SUFFIX_RE.sub(lambda m: f"{m.group(1)} {'thousand' if m.group(2) == 'k' else 'million'}", spoken)
    spoken = re.sub(r"(?<!\w)[~≈]\s?", "about ", spoken)
    spoken = spoken.replace("±", " plus or minus ")
    spoken = re.sub(r"\s*&\s*", " and ", spoken)
    spoken = re.sub(r"\band/or\b", "and or", spoken)
    spoken = re.sub(r"(?<=\d)\s*\+\s*(?=\d)", " plus ", spoken)
    spoken = re.sub(r"#(?=\d)", "number ", spoken)
    spoken = re.sub(r"(?<=\d)\s?–\s?(?=\d)", " to ", spoken)
    spoken = re.sub(r"\s*[—–]\s*", ", ", spoken)
    spoken = re.sub(r"\s*[·•|]\s*", ", ", spoken)
    spoken = re.sub(r"(?<=\s)@(?=\s)", "at", spoken)
    spoken = re.sub(r"[()\[\]{}]", ", ", spoken)

    spoken = _CLOCK_RE.sub(_speak_clock, spoken)
    spoken = _ORDINAL_RE.sub(lambda m: ordinal_to_words(int(m.group(1))), spoken)
    spoken = _VERSION_RE.sub(lambda m: m.group(0).replace(".", " point "), spoken)
    spoken = re.sub(r"(?<=[A-Za-z0-9])-(?=\d)", " ", spoken)
    spoken = re.sub(r"(?<=[A-Za-z])(?=\d)|(?<=\d)(?=[A-Za-z])", " ", spoken)
    spoken = _NUMBER_RE.sub(lambda m: _speak_number(m, spoken), spoken)

    spoken = re.sub(r"[\"“”„«»]", "", spoken)
    spoken = re.sub(r"(?<!\w)'([^'\n]{1,80})'(?!\w)", r"\1", spoken)
    spoken = re.sub(r"[*_#`<>^\\]", " ", spoken)
    spoken = re.sub(r"\s+", " ", spoken)
    spoken = re.sub(r"\s+([,.!?;:])", r"\1", spoken)
    spoken = re.sub(r",(?:\s*,)+", ",", spoken)
    spoken = re.sub(r",\s*([.!?;:])", r"\1", spoken)
    spoken = re.sub(r"([.!?;:])\s*,", r"\1", spoken)
    return spoken.strip(" ,;:")
