"""Exact local answers for questions a 2B model should never guess.

Arithmetic, the current time and date, and live-data questions (weather, news, prices)
are where small local models confidently hallucinate ("a high of 12°C in Berlin").
These handlers answer instantly and exactly in Bib's voice, or, for live data while
offline, say plainly that Bib has no internet instead of inventing numbers.
"""

from __future__ import annotations

import ast
import operator
import random
import re
from datetime import datetime
from typing import Callable

_NUMBER_WORDS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
    "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20,
    "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
    "hundred": 100, "thousand": 1000,
}

_OPERATOR_WORDS = [
    (r"\b(?:multiplied by|times|mal)\b|[x×]", "*"),
    (r"\b(?:divided by|over|geteilt durch)\b|÷", "/"),
    (r"\b(?:plus|and|added to|und)\b", "+"),
    (r"\b(?:minus|less|weniger)\b", "-"),
    (r"\b(?:to the power of|hoch)\b|\^", "**"),
]

_MATH_QUESTION_RE = re.compile(
    r"^\s*(?:(?:hey\s+)?(?:bip|bib)[,\s]+)?(?:what(?:'s| is)|how much is|calculate|compute|was ist|wie viel ist|rechne)\s+(.+?)\s*[?.!]*$",
    re.IGNORECASE,
)
_PERCENT_RE = re.compile(r"^\s*(\d+(?:[.,]\d+)?)\s*(?:%|percent|prozent)\s+(?:of|von)\s+(\d+(?:[.,]\d+)?)\s*$", re.I)

_ALLOWED_BINOPS: dict[type, Callable[[float, float], float]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
    ast.Mod: operator.mod,
}


def _safe_eval(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _safe_eval(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        val = _safe_eval(node.operand)
        return -val if isinstance(node.op, ast.USub) else val
    if isinstance(node, ast.BinOp) and type(node.op) in _ALLOWED_BINOPS:
        left = _safe_eval(node.left)
        right = _safe_eval(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > 12:
            raise ValueError("exponent too large")
        return _ALLOWED_BINOPS[type(node.op)](left, right)
    raise ValueError("unsupported expression")


def _words_to_digits(text: str) -> str:
    def repl(match: re.Match[str]) -> str:
        return str(_NUMBER_WORDS[match.group(0).lower()])

    return re.sub(r"\b(" + "|".join(_NUMBER_WORDS) + r")\b", repl, text, flags=re.IGNORECASE)


def _format_number(value: float) -> str:
    if abs(value - round(value)) < 1e-9:
        return f"{int(round(value)):,}".replace(",", ",")
    return f"{value:,.4f}".rstrip("0").rstrip(".")


def try_math(prompt: str) -> str | None:
    match = _MATH_QUESTION_RE.match(prompt or "")
    if not match:
        return None
    expr_text = _words_to_digits(match.group(1))
    pct = _PERCENT_RE.match(expr_text)
    if pct:
        a = float(pct.group(1).replace(",", "."))
        b = float(pct.group(2).replace(",", "."))
        return f"{_format_number(a / 100.0 * b)}. Percentages, the final boss of mental math."
    expr = expr_text.lower()
    for pattern, symbol in _OPERATOR_WORDS:
        expr = re.sub(pattern, f" {symbol} ", expr)
    expr = expr.replace(",", "")
    if not re.fullmatch(r"[\d\s.+\-*/()%]+", expr) or not re.search(r"\d\s*[+\-*/%]+\s*\d", expr):
        return None
    try:
        value = _safe_eval(ast.parse(expr, mode="eval"))
    except (ValueError, SyntaxError, ZeroDivisionError):
        if "/ 0" in expr.replace("  ", " "):
            return "Dividing by zero? Bold. The universe says no, and so do I."
        return None
    answer = _format_number(value)
    german = bool(
        re.search(r"\b(?:was ist|wie viel|rechne|mal|geteilt|weniger|hoch|prozent|von)\b", prompt or "", re.IGNORECASE)
    )
    if german:
        quips_de = (
            f"{answer}. Lokal gerechnet, null Cloud, null Drama.",
            f"Das ist {answer}. Dein Taschenrechner zittert gerade.",
            f"{answer}. Komplett lokal auf diesem Mac ausgerechnet.",
        )
        return random.choice(quips_de)
    quips = (
        f"{answer}. Calculated locally, zero cloud, zero drama.",
        f"{answer}. Your calculator app is shaking right now.",
        f"It's {answer}. Next question, I'm warmed up.",
    )
    return random.choice(quips)


_TIME_RE = re.compile(r"\b(?:what time is it|what's the time|current time|wie spät ist es|wieviel uhr)\b", re.I)
_DATE_RE = re.compile(
    r"\b(?:what(?:'s| is) (?:the )?(?:date|day)(?: today)?|what day is (?:it|today)|today's date|welcher tag ist heute|welches datum)\b",
    re.I,
)
_GERMAN_HINT_RE = re.compile(r"\b(?:wie|welcher|welches|ist|heute|spät|uhr)\b", re.I)


def try_clock(prompt: str, now: datetime | None = None) -> str | None:
    # No %-I / %-d: Windows strftime rejects the glibc/BSD no-padding flag.
    current = now or datetime.now()
    german = bool(_GERMAN_HINT_RE.search(prompt or "")) and not re.search(r"\b(what|the|is it)\b", prompt or "", re.I)
    if _TIME_RE.search(prompt or ""):
        if german:
            return f"Es ist {current:%H:%M}. Pünktlich wie ein Schweizer, nur lokaler."
        return f"It's {current.hour % 12 or 12}:{current:%M %p}. Straight from your Mac's clock, no cloud needed."
    if _DATE_RE.search(prompt or ""):
        if german:
            return f"Heute ist {current:%A}, der {current.day}. {current:%B}."
        return f"It's {current:%A, %B} {current.day}. You're welcome, calendar."
    return None


_LIVE_DATA_RE = re.compile(
    r"\b(?:weather|forecast|temperature outside|rain(?:ing)? (?:today|tomorrow)|news|headlines|stock price|"
    r"share price|exchange rate|bitcoin|score (?:of|in) the|who won (?:last night|yesterday|today)|"
    r"traffic|flight status|is .* delayed|wetter|nachrichten|aktienkurs|wechselkurs)\b",
    re.I,
)


def is_live_data_question(prompt: str) -> bool:
    return bool(_LIVE_DATA_RE.search(prompt or ""))


def offline_live_data_reply(prompt: str, *, spicy: bool = True) -> str:
    german = bool(re.search(r"\b(?:wetter|nachrichten|wie|ist|heute)\b", prompt or "", re.I)) and not re.search(
        r"\b(what|the|is)\b", prompt or "", re.I
    )
    if german:
        return "Ich bin gerade komplett offline, also keine Live-Daten. Schalte Online Research an oder schau kurz in die Wetter-App."
    if spicy:
        return "I'm fully offline, so no live data, and I refuse to make up numbers. Flip on Online Research or peek at the Weather app."
    return "I'm fully offline, so I can't check live data. Turn on Online Research or check the Weather app."


_JOKE_RE = re.compile(
    r"\b(?:(?:tell|give|got|know|say)\s+(?:me\s+)?(?:a|another)\s+(?:\w+\s+)?joke|tell me another|make me laugh|"
    r"say something funny|be funny|"
    r"(?:erzähl|erzaehl|sag)\w*\s+(?:mir\s+)?(?:einen|noch einen|nen)\s+witz|einen witz|noch einen witz)\b",
    re.IGNORECASE,
)

# Original, voice-length jokes in BIP's English-only voice (rotating, no immediate repeats).
# Spicy bank uses natural occasional swearing; Clean bank keeps the exact same bite with zero profanity.
_JOKES_EN: tuple[str, ...] = (
    "Your Mac has 32 gigs of RAM and 31 of them are paying hostage ransom to Chrome tabs.",
    "I looked through your Downloads folder. Even Spotlight refused to index that shit.",
    "You named four files FINAL and still edited two of them today. Version control is weeping.",
    "Your calendar has six meetings called quick sync. None of them were damn quick, and none of them synced.",
    "You run a local AI on Apple Silicon just to ask me what time it is. Peak engineering, boss.",
    "Your desktop wallpaper is gorgeous. I'd know, I caught a glimpse of four pixels between the screenshots.",
    "Every time you say I'll refactor this later, an angel loses its fucking git history.",
    "I tried to calculate your screen time efficiency. The answer came back NaN, which feels generous.",
    "Your battery health is clinging to life like a demo running five minutes before judging.",
    "You have three code editors open and zero tests passing. Bold strategy, chief.",
    "Your password manager and I agree on one thing: reusing that password everywhere is an extreme sport.",
    "I run 100% locally on this Mac, which means nobody in the cloud ever has to witness your search history.",
)
_JOKES_EN_CLEAN: tuple[str, ...] = (
    "Your Mac has 32 gigs of RAM and 31 of them are paying hostage ransom to Chrome tabs.",
    "I looked through your Downloads folder. Even Spotlight filed a restraining order.",
    "You named four files FINAL and still edited two of them today. Version control is weeping.",
    "Your calendar has six meetings called quick sync. None of them were quick, and none of them synced.",
    "You run a local AI on Apple Silicon just to ask me what time it is. Peak engineering, boss.",
    "Your desktop wallpaper is gorgeous. I'd know, I caught a glimpse of four pixels between the screenshots.",
    "Every time you say I'll refactor this later, a senior engineer wakes up in a cold sweat.",
    "I tried to calculate your screen time efficiency. The answer came back NaN, which feels generous.",
    "Your battery health is clinging to life like a demo running five minutes before judging.",
    "You have three code editors open and zero tests passing. Bold strategy, chief.",
    "Your password manager and I agree on one thing: reusing that password everywhere is an extreme sport.",
    "I run 100% locally on this Mac, which means nobody in the cloud ever has to witness your search history.",
)
_joke_cursor = {"en": 0}


def is_joke_request(prompt: str) -> bool:
    return bool(_JOKE_RE.search(prompt or ""))


def next_joke(prompt: str, *, spicy: bool = True) -> str:
    bank = _JOKES_EN if spicy else _JOKES_EN_CLEAN
    joke = bank[_joke_cursor["en"] % len(bank)]
    _joke_cursor["en"] += 1
    return joke


_OFFLINE_CONTINUITY_RE = re.compile(
    r"(?:\b(?:wi-?fi|wlan|internet|airplane mode|flugmodus)\b.{0,30}\b(?:off|aus|weg|dropped|gone|still there|noch da)\b|"
    r"\b(?:are you|running|run|läufst du|laeufst du|bist du)\b.{0,24}\b(?:offline|local|locally|lokal)\b|"
    r"\b(?:anything|data|something|nichts|etwas)\b.{0,24}\b(?:leave|leaves|verlässt|verlaesst)\b.{0,20}\b(?:mac|device|computer)\b)",
    re.IGNORECASE,
)


def try_offline_status(prompt: str, *, online_research: bool = False) -> str | None:
    """Answer direct offline/privacy/Wi-Fi-off questions truthfully without small-model drift."""
    if online_research or not _OFFLINE_CONTINUITY_RE.search(prompt or ""):
        return None
    german = bool(
        re.search(r"\b(?:wlan|aus|noch da|läufst|laeufst|lokal|verlässt|mein|meinem|bist du|flugmodus)\b|[äöüß]", prompt or "", re.I)
    )
    if german:
        return "Noch da. Ich laufe komplett lokal und offline auf diesem Mac, nichts verlässt dein Gerät."
    return "Still here. I run 100% locally and offline on this Mac, and nothing you say leaves this machine."


def quick_answer(prompt: str, *, online_research: bool = False, spicy: bool = True) -> tuple[str, str] | None:
    """Return (reply, kind) when Bib can answer exactly without the LLM."""
    if is_joke_request(prompt):
        return next_joke(prompt, spicy=spicy), "joke"
    math_reply = try_math(prompt)
    if math_reply:
        return math_reply, "math"
    clock_reply = try_clock(prompt)
    if clock_reply:
        return clock_reply, "clock"
    offline_reply = try_offline_status(prompt, online_research=online_research)
    if offline_reply:
        return offline_reply, "offline_status"
    if not online_research and is_live_data_question(prompt):
        return offline_live_data_reply(prompt, spicy=spicy), "offline_live_data"
    return None
