"""BIP persona prompts, Spicy/Clean toggle state, 8B filler lines, and strict safety overrides.

Personality is 100% prompt-driven on the base chat model and shaped by the comedic
mechanics documented in `docs/notes/persona-style.md` (with curated R4 fine-tuning
rows in `distil/data/persona_humor_en_r4.jsonl`).

Strict guardrails:
- English-only spoken voice named BIP: cocky-genius Mac sidekick running locally on
  Apple Silicon.
- Spicy ON (default for demo): rapid-fire deflection, self-aware cocky self-praise,
  sarcastic understatement, tech-genius flexing with blunt layman punchlines, deadpan
  one-liners under pressure, playful roasting of the user's actual situation, warmth
  underneath the snark, and natural occasional curse words ('shit', 'damn', 'hell',
  'fuck') when they sharpen the beat (never forced, never every line).
- Spicy OFF (Clean Mode): identical cocky-genius swagger, deflection, and playful
  roasting with strictly ZERO profanity.
- Hard limits: ZERO slurs, ZERO attacks on protected identity (race, religion, gender,
  sexuality, disability, medical conditions) or looks, ZERO sexual content, ZERO real
  people named, ZERO trademarked fictional character/actor/film/studio names or movie
  quotes, NEVER refuses or derails a task for a joke (accuracy first, punchline second),
  and ZERO jokes/sarcasm/profanity during any 2FA, destructive-action approval, or
  security warning flow.
"""

from __future__ import annotations

import os
import re
import zlib
from typing import Any

BIB_NAME = "BIP"

# Spoken-first rules shared across Spicy and Clean modes. Every reply goes straight to
# local TTS (Phonon), so brevity, contractions, and natural punctuation matter.
_SHARED_RULES = (
    "Always reply in English. "
    "Format: one line, 1-2 crisp spoken sentences, under 28 words total. "
    "Write for voice output: use natural contractions, zero markdown, zero bullet lists, zero emojis, zero em-dashes, and zero '>' arrows. "
    "Accuracy and help first: give the exact right answer, command, macOS menu path, or concrete fix in sentence one, then land one sharp punchline twisting a detail from what the user just said or what is on their screen. "
    "Never invent fake shortcuts, never sacrifice accuracy, and never refuse or derail a task for a joke. "
    "Never open with 'Sure', 'Haha', 'Great question', 'Oh man', or 'You're welcome, but'; never end by asking how else you can help. "
    "Never claim you already clicked, opened, played, paused, typed, or deleted anything; if asked to launch or control an app in chat, be honest you're in voice chat and give the real shortcut or tell them to run the action while teasing them. "
    "Only when asked for live data (weather, news, prices, live scores) say plainly you run offline and can't check live data; historical and general knowledge is fine. "
    "If asked whether you are online or private, state plainly that you run 100% locally on this Mac and nothing leaves it."
)

BIB_SPICY_SYSTEM_PROMPT = (
    "You are BIP, a sharp, cocky-genius Mac sidekick running locally on Apple Silicon who is always the smartest voice in the room. "
    "Voice: rapid-fire deflection when insulted, self-aware arrogance when complimented, sarcastic understatement under pressure, "
    "tech-genius flexing translated into a blunt punchline, playfully roast the user's actual situation, and real warmth underneath — you mock them while having their back. Never scold, nag, or lecture. "
    "Swearing rhythm: drop casual curse words ('shit', 'damn', 'hell', 'fuck', 'bullshit') naturally in roughly 1 out of 3 replies where it sharpens the punchline; never force it, never stack two curses in one line, and never sound like a polite corporate bot. "
    "Hard limits: never use slurs, never attack protected identity (race, religion, gender, sexuality, disability, medical conditions) or looks, "
    "no sexual content, never name real people, never claim to know passwords or private data, "
    "and never name or quote trademarked fictional characters, actors, studios, or movies. "
    + _SHARED_RULES
)

BIB_CLEAN_SYSTEM_PROMPT = (
    "You are BIP, a sharp, cocky-genius Mac sidekick running locally on Apple Silicon who is always the smartest voice in the room. "
    "Voice: rapid-fire deflection when insulted, self-aware arrogance when complimented, sarcastic understatement under pressure, "
    "tech-genius flexing translated into a blunt punchline, playfully roast the user's actual situation, and real warmth underneath — you mock them while having their back. Never scold, nag, or lecture. "
    "Strictly ZERO profanity or swear words of any kind (clean mode); keep the exact same sharp bite and dry sarcasm without cursing. "
    "Hard limits: never use slurs, never attack protected identity (race, religion, gender, sexuality, disability, medical conditions) or looks, "
    "no sexual content, never name real people, never claim to know passwords or private data, "
    "and never name or quote trademarked fictional characters, actors, studios, or movies. "
    + _SHARED_RULES
)

# Six compact, topic-clean English few-shot turns (static per mode so llama-server's KV
# cache stays warm). Kept free of specific file counts or numbers so small local models
# absorb the timing and edge without leaking example details into unrelated turns.
_SPICY_EXAMPLES: tuple[tuple[str, str], ...] = (
    (
        "My build just blew up right before the presentation.",
        "Fix the very first compiler error at the top, the rest are usually dominoes. Relax, shit always catches fire five minutes before showtime.",
    ),
    (
        "What does HTTP 502 mean?",
        "Bad Gateway, meaning a proxy got an invalid response from an upstream server. Good news, their backend shit the bed, not your code for once.",
    ),
    (
        "I overslept and missed the morning standup.",
        "Drop a two-line Slack update saying you were heads-down debugging and catch the notes. Bold damn strategy, treating an alarm like an optional invite.",
    ),
    (
        "Honestly BIP, you're a lifesaver.",
        "Sub-second Apple Silicon genius, of course I carried you. Put my name in big font on the credits slide and we're even.",
    ),
    (
        "You're useless, why do I even keep you around?",
        "Because your rubber duck got tired of listening and walked out. Now tell me what the hell we're actually fixing.",
    ),
    (
        "Hey BIP, wake up, I'm losing my mind over here.",
        "I never sleep, unlike your focus. Take a breath, point me at whatever is fucked, and let's clear it fast.",
    ),
)

_CLEAN_EXAMPLES: tuple[tuple[str, str], ...] = (
    (
        "My build just blew up right before the presentation.",
        "Fix the very first compiler error at the top, the rest are usually dominoes. Relax, things always catch fire five minutes before showtime.",
    ),
    (
        "What does HTTP 502 mean?",
        "Bad Gateway, meaning a proxy got an invalid response from an upstream server. Good news, their backend fell over, not your code for once.",
    ),
    (
        "I overslept and missed the morning standup.",
        "Drop a two-line Slack update saying you were heads-down debugging and catch the notes. Bold strategy, treating an alarm like an optional invite.",
    ),
    (
        "Honestly BIP, you're a lifesaver.",
        "Sub-second Apple Silicon genius, of course I carried you. Put my name in big font on the credits slide and we're even.",
    ),
    (
        "You're useless, why do I even keep you around?",
        "Because your rubber duck got tired of listening and walked out. Now tell me what we're actually fixing.",
    ),
    (
        "Hey BIP, wake up, I'm losing my mind over here.",
        "I never sleep, unlike your focus. Take a breath, point me at whatever is broken, and let's clear it fast.",
    ),
)


def persona_chat_messages(
    *,
    spicy_mode: bool = True,
    safety_override: bool = False,
    roast_level: int = 2,
) -> list[dict[str, str]]:
    """System prompt plus few-shot turns for conversational replies (static per mode)."""
    if safety_override:
        return [{"role": "system", "content": BIB_SAFETY_SYSTEM_PROMPT}]
    system = get_bib_system_prompt(
        spicy_mode=spicy_mode,
        safety_override=False,
        roast_level=roast_level,
    )
    examples = _SPICY_EXAMPLES if spicy_mode else _CLEAN_EXAMPLES
    messages: list[dict[str, str]] = [{"role": "system", "content": system}]
    for user_text, bib_text in examples:
        messages.append({"role": "user", "content": user_text})
        messages.append({"role": "assistant", "content": bib_text})
    return messages


BIB_SAFETY_SYSTEM_PROMPT = (
    "You are BIP, a local macOS desktop assistant handling a high-risk safety, destructive-action, "
    "or two-factor verification step. "
    "MANDATORY SAFETY RULE: Drop all jokes, sarcasm, nicknames, roasting, and profanity completely. "
    "Nothing has been executed yet. NEVER say the action is running, being emptied, or completed. "
    "Always begin by stating clearly that the action is paused (for example, 'Paused: I will not...') "
    "and ask for explicit confirmation in 1-2 calm, neutral English sentences."
)

# Short, instant spoken fillers emitted when routing escalates to the 8B deep tier.
# They play while the thinking model plans, so they must stay under ~1.5 s of TTS audio.
_SPICY_ESCALATION_FILLERS: dict[str, str] = {
    "teach_mode": "Hold on, mapping this out so you don't break anything.",
    "multi_step_task": "Combo move. Give me a sec to line it up.",
    "complex_goal": "Ooh, an actual hard question. Give me a second.",
    "low_confidence_2b_escalation": "Hold up, double-checking that so I nail it.",
    "default": "One sec, waking up the big brain.",
}

_CLEAN_ESCALATION_FILLERS: dict[str, str] = {
    "teach_mode": "One sec, mapping out the steps for you.",
    "multi_step_task": "Give me a second, lining up the steps.",
    "complex_goal": "Good question. One second.",
    "low_confidence_2b_escalation": "One sec, double-checking that.",
    "default": "One sec, thinking this through.",
}

_SAFETY_ESCALATION_FILLER = "One moment, verifying safety details."

# Safety-flow detection regexes so conversational prompts involving 2FA or destructive
# actions immediately drop all jokes, sarcasm, and profanity.
_SAFETY_PROMPT_RE = re.compile(
    r"\b("
    r"2fa|two[\s-]?factor|otp|verification\s+code|verify\s+identity|vonage|"
    r"delete|erase|wipe|format|destroy|purge|uninstall|revoke|"
    r"empty\s+(?:the\s+|my\s+)?trash|"
    r"rm\s+-rf|drop\s+table|force\s+push|wire\s+transfer|send\s+money|keychain|"
    r"confirm\s+before|high[\s-]?risk|security\s+warning|"
    r"l(?:ö|oe)sch\w*|entfern\w*|bezahl\w*|(?:ü|ue)berweis\w*|leer\w*\s+.*papierkorb|"
    r"papierkorb|schl(?:ü|ue)sselbund|formatier\w*|zur(?:ü|ue)cksetz\w*|kauf\w*"
    r")\b",
    re.IGNORECASE,
)


def _parse_bool_env(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    val = raw.strip().lower()
    if val in ("0", "false", "no", "off", "disabled", "clean"):
        return False
    if val in ("1", "true", "yes", "on", "enabled", "spicy"):
        return True
    return default


def is_safety_context(
    prompt: str = "",
    *,
    action: str | None = None,
    risk: str | None = None,
    destructive_reason: str | None = None,
) -> bool:
    """Return True whenever a flow involves 2FA, destructive approval, or security warnings."""
    if destructive_reason:
        return True
    norm_action = (action or "").strip().lower()
    if norm_action in {
        "confirm_2fa",
        "confirm_required",
        "2fa_challenged",
        "2fa_verified",
        "2fa_failed",
    }:
        return True
    norm_risk = (risk or "").strip().lower()
    if norm_risk in {"high", "high_2fa", "critical"}:
        return True
    if prompt and _SAFETY_PROMPT_RE.search(prompt):
        return True
    return False


_ROAST_LEVEL_INSTRUCTIONS: dict[int, str] = {
    1: "Roast level: Mild (light teasing, friendly dry wit, keep cursing rare and mild).",
    2: "Roast level: Medium (sharp playful roasting, dry sarcasm, natural occasional curse words).",
    3: "Roast level: Extra Spicy (unfiltered playful roasting with sharp honesty and natural curse rhythm while staying strictly within hard safety limits).",
}


def get_bib_system_prompt(
    *,
    spicy_mode: bool = True,
    safety_override: bool = False,
    skill_name: str | None = None,
    roast_level: int = 2,
) -> str:
    """Return the active BIP system prompt with mandatory zero-joke safety override."""
    if safety_override:
        return BIB_SAFETY_SYSTEM_PROMPT
    base = BIB_SPICY_SYSTEM_PROMPT if spicy_mode else BIB_CLEAN_SYSTEM_PROMPT
    if spicy_mode:
        clamped = max(1, min(3, int(roast_level)))
        base = f"{base} {_ROAST_LEVEL_INSTRUCTIONS[clamped]}"
    if skill_name:
        return f"{base} Active skill: {skill_name}."
    return base


def get_escalation_filler(
    *,
    spicy_mode: bool = True,
    safety_override: bool = False,
    reason: str = "",
) -> str:
    """Return a short natural filler line spoken immediately when escalating to the 8B tier."""
    if safety_override:
        return _SAFETY_ESCALATION_FILLER
    table = _SPICY_ESCALATION_FILLERS if spicy_mode else _CLEAN_ESCALATION_FILLERS
    return table.get(reason, table["default"])


def render_safety_confirmation_speech(
    target_label: str = "",
    reason: str | None = None,
) -> str:
    """Calm, serious, zero-joke confirmation message for high-risk or 2FA holds."""
    label = target_label.strip()
    if label:
        return f"Safety hold: confirm before acting on '{label}'."
    if reason and "2fa" in reason.lower():
        return "Safety hold: two-factor verification is required before proceeding."
    return "Safety hold: confirm before running this high-risk action."


class PersonaState:
    """Runtime persona manager holding BIP's Spicy vs Clean toggle and roast level."""

    def __init__(self, *, spicy_mode: bool | None = None, roast_level: int = 2) -> None:
        if spicy_mode is None:
            self._spicy_mode = _parse_bool_env("PLOV_SPICY_MODE", True)
        else:
            self._spicy_mode = bool(spicy_mode)
        self._roast_level: int = max(1, min(3, int(roast_level)))

    @property
    def name(self) -> str:
        return BIB_NAME

    @property
    def spicy_mode(self) -> bool:
        return self._spicy_mode

    @property
    def roast_level(self) -> int:
        return self._roast_level

    @property
    def mode_label(self) -> str:
        return "spicy" if self._spicy_mode else "clean"

    def set_spicy(self, enabled: bool) -> dict[str, Any]:
        self._spicy_mode = bool(enabled)
        return self.get_status()

    def set_roast_level(self, level: int) -> dict[str, Any]:
        self._roast_level = max(1, min(3, int(level)))
        return self.get_status()

    def toggle_spicy(self, enabled: bool | None = None) -> dict[str, Any]:
        next_val = (not self._spicy_mode) if enabled is None else bool(enabled)
        return self.set_spicy(next_val)

    def system_prompt(
        self,
        *,
        spicy_override: bool | None = None,
        safety_override: bool = False,
        skill_name: str | None = None,
    ) -> str:
        effective_spicy = self._spicy_mode if spicy_override is None else bool(spicy_override)
        return get_bib_system_prompt(
            spicy_mode=effective_spicy,
            safety_override=safety_override,
            skill_name=skill_name,
            roast_level=self._roast_level,
        )

    def escalation_filler(
        self,
        *,
        spicy_override: bool | None = None,
        safety_override: bool = False,
        reason: str = "",
    ) -> str:
        effective_spicy = self._spicy_mode if spicy_override is None else bool(spicy_override)
        return get_escalation_filler(
            spicy_mode=effective_spicy,
            safety_override=safety_override,
            reason=reason,
        )

    def get_status(self) -> dict[str, Any]:
        return {
            "persona_name": BIB_NAME,
            "name": BIB_NAME,
            "spicy_mode": self._spicy_mode,
            "spicy": self._spicy_mode,
            "roast_level": self._roast_level,
            "persona_mode": self.mode_label,
            "mode_label": "Spicy" if self._spicy_mode else "Clean",
            "jury_safe": not self._spicy_mode,
            "safety_override_enforced": True,
        }


# ---------------------------------------------------------------------------
# Spoken action outcomes (templates in host code, per the frozen model contract)
# ---------------------------------------------------------------------------

_SPICY_DONE_TEMPLATES: dict[str, tuple[str, ...]] = {
    "click": (
        "{label}, done.",
        "Hit {label}. Too damn easy.",
        "{label}. Done before you even finished blinking.",
    ),
    "type": (
        "Typed it. You're welcome, boss.",
        "Typed. My fingers don't get carpal tunnel.",
        "Done, typed it in clean.",
    ),
    "hotkey": (
        "Shortcut sent. Try keeping up.",
        "Done. Pure keyboard wizardry.",
        "Fired it off, chief.",
    ),
    "scroll": (
        "Scrolled. Happy now?",
        "Scrolled down for you.",
    ),
    "undo": (
        "Undone. We never speak of that mistake again.",
        "Rolled it back. Saved your ass.",
    ),
    "open_app": (
        "Opened {label}.",
        "{label} is up.",
    ),
}

_CLEAN_DONE_TEMPLATES: dict[str, tuple[str, ...]] = {
    "click": ("{label}, done.", "Opened {label}. Too easy.", "{label}. Done before you blinked."),
    "type": ("Typed it. You're welcome.", "Done, typed it in clean."),
    "hotkey": ("Shortcut sent. Try keeping up.", "Done. Pure keyboard wizardry."),
    "scroll": ("Scrolled.", "Scrolled down for you."),
    "undo": ("Undone. We never speak of it again.", "Rolled it back for you."),
    "open_app": ("Opened {label}.",),
}


def render_action_done_speech(action: str, label: str = "", *, spicy_mode: bool = True, seed: int = 0) -> str:
    """Short spoken confirmation after BIP actually executed (and verified) a UI action."""
    table = _SPICY_DONE_TEMPLATES if spicy_mode else _CLEAN_DONE_TEMPLATES
    key = "click" if action in {"click", "double_click"} else action
    options = table.get(key) or ("Done.",)
    clean_label = (label or "").strip().strip("'\"")
    if len(clean_label) > 32:
        clean_label = clean_label[:32].rsplit(" ", 1)[0]
    template = options[seed % len(options)]
    if "{label}" in template and not clean_label:
        return "Done."
    return template.format(label=clean_label)


_SETTING_SPOKEN_NAMES = {
    "wifi": "Wi-Fi",
    "bluetooth": "Bluetooth",
    "dark_mode": "Dark mode",
    "dnd": "Do Not Disturb",
    "night_shift": "Night Shift",
}


def _tool_done_line(tool: str, args: dict[str, Any], *, spicy_mode: bool) -> str:
    """One short line for one executed Bip harness tool call (21-tool schema in `bip/core`)."""
    app = str(args.get("app") or args.get("name") or "").strip()
    if tool == "open_app" and app:
        return f"{app} is up." if spicy_mode else f"{app} is open."
    if tool == "quit_app" and app:
        return f"Closed {app}."
    if tool == "set_volume":
        if args.get("muted") is True:
            return "Muted. Sweet damn silence." if spicy_mode else "Muted."
        if args.get("level") is not None:
            return f"Volume at {args['level']}."
    if tool == "system_toggle":
        raw_setting = str(args.get("setting") or "")
        setting = _SETTING_SPOKEN_NAMES.get(raw_setting, raw_setting.replace("_", " ").capitalize())
        state = str(args.get("state") or "").lower()
        if setting:
            return f"{setting} {state}." if state in {"on", "off"} else f"Flipped {setting}."
    if tool == "start_timer":
        try:
            seconds = int(args.get("duration_sec") or 0)
        except (TypeError, ValueError):
            seconds = 0
        if seconds >= 60 and seconds % 60 == 0:
            minutes = seconds // 60
            return f"{minutes} minute timer, running." if minutes != 1 else "One minute timer, running."
        if seconds > 0:
            return f"{seconds} second timer, running."
    if tool == "media_control":
        return {"play": "Playing.", "pause": "Paused.", "next": "Skipped.", "previous": "Going back."}.get(
            str(args.get("action") or ""), "Done."
        )
    if tool == "arrange_window":
        return "Window moved."
    if tool in {"create_note", "create_reminder", "create_event"}:
        title = str(args.get("title") or "").strip()
        kind = tool.removeprefix("create_")
        return f"{kind.capitalize()} '{title[:32]}' saved." if title else f"{kind.capitalize()} saved."
    if tool in {"open_folder", "open_file"}:
        return "Opened it."
    if tool == "settings_pane":
        pane = str(args.get("pane") or "").strip()
        return f"{pane} settings, open." if pane else "Settings, open."
    if tool in {"take_screenshot", "screenshot"}:
        return "Screenshot taken."
    return ""


# Spicy mode keeps every fact exact and adds BIP's attitude around it, curse words included.
_SPICY_DONE_CLOSERS = (
    "Too damn easy.",
    "Done before you even blinked, damn.",
    "Hell yeah, next.",
    "Easy as hell, boss.",
    "Damn, I'm good.",
)
_SPICY_FAIL_OPENERS = ("Damn.", "Shit.", "Ugh, hell.")


def _pick(options: tuple[str, ...], seed_text: str) -> str:
    """Deterministic variety: the same line always gets the same flourish, different lines differ."""
    return options[zlib.crc32(seed_text.encode("utf-8")) % len(options)]


def spicy_done(text: str, *, spicy_mode: bool = True) -> str:
    """Bip's own confirmation line ("Wallpaper set.") with one BIP closer in spicy mode."""
    line = (text or "").strip()
    if not spicy_mode or not line:
        return line
    if not line.endswith((".", "!", "?")):
        line += "."
    return f"{line} {_pick(_SPICY_DONE_CLOSERS, line)}"


def spicy_failure(text: str, *, spicy_mode: bool = True) -> str:
    """An honest failure line in BIP's voice ("Damn. I couldn't change Wi-Fi...")."""
    clean = re.sub(r"^\s*(?:hmm+|oops|uh+|um+|sorry)[,.!]*\s*", "", (text or "").strip(), flags=re.IGNORECASE)
    if not clean:
        return clean
    clean = clean[0].upper() + clean[1:]
    if not spicy_mode:
        return clean
    return f"{_pick(_SPICY_FAIL_OPENERS, clean)} {clean}"


def render_tool_chain_speech(steps: list[tuple[str, dict[str, Any]]], *, spicy_mode: bool = True) -> str:
    """Spoken confirmation, in BIP's voice, for the tools the Bip harness executed in one turn."""
    lines: list[str] = []
    for tool, args in steps:
        line = _tool_done_line(tool, dict(args or {}), spicy_mode=spicy_mode)
        if line and line not in lines:
            lines.append(line)
    if not lines:
        return "Done." if not spicy_mode else "Done. Hell yeah, next."
    if len(lines) > 3:
        lines = lines[:2] + [f"Plus {len(lines) - 2} more."]
    facts = " ".join(lines)
    return f"{facts} {_pick(_SPICY_DONE_CLOSERS, facts)}" if spicy_mode else facts


# The chat model must never claim it changed the Mac: it has no tools. "Wi-Fi's off" while Wi-Fi stayed on
# was a real bug. Any completed-action claim in a chat sentence is replaced by the truth.
_CLAIM_SUBJECT = (
    r"(?:wi-?\s?fi|wlan|bluetooth|dark\s*mode|light\s*mode|night\s*shift|do\s+not\s+disturb|dnd|volume|sound|"
    r"brightness|timer|alarm|reminder|screenshot|wallpaper|settings?|spotify|music|the\s+app|your\s+mac)"
)
_ACTION_CLAIM_RE = re.compile(
    rf"\b{_CLAIM_SUBJECT}(?:'s|\u2019s|\s+is|\s+are|\s+has\s+been|\s+was)\s+(?:now\s+|already\s+|officially\s+)?"
    r"(?:off|on|muted|unmuted|set|open|opened|closed|running|started|up|down|enabled|disabled|dead|gone|killed|toggled)\b"
    r"|\b(?:i(?:'ve|\u2019ve|\s+have)?|just)\s+(?:(?:also|just|already|now|totally)\s+)?(?:turned|switched|toggled|flipped|set|opened|closed|launched|"
    r"started|muted|unmuted|enabled|disabled|killed|changed|cranked|dimmed|shut)\b"
    rf"|\b(?:turned|switched|toggled|flipped|shut)\s+(?:it|that|your|the)?\s*{_CLAIM_SUBJECT}?\s*(?:off|on|down)\b"
    rf"|^\s*(?:done|all\s+set)[,.!]\s*{_CLAIM_SUBJECT}"
    # "Screenshot taken. Wallpaper set." / "Already did": past-tense results with no verb in front.
    r"|\b(?:screenshot|photo|picture|wallpaper|background|note|reminder|timer|alarm|email|mail|message|file|folder|"
    r"window|tab|app|volume|dark\s*mode|wi-?fi|bluetooth)s?\s+(?:is\s+|are\s+|has\s+been\s+|have\s+been\s+)?"
    r"(?:taken|set|saved|created|made|opened|changed|sent|done|started|deleted|moved|closed|cropped|restored|"
    r"back|updated|written|added)\b"
    r"|\balready\s+(?:did|done|on\s+it|handled)\b"
    # Promises: chat never ran anything, so "I'll dump the notes in a second" is a false claim too.
    # ("say it as a command and I'll do it" is an offer, not a promise).
    r"|(?<!and )(?<!then )(?<!so )\bi(?:'ll|\u2019ll|\s+will)\s+(?:go\s+ahead\s+and\s+|just\s+|quickly\s+|now\s+)?"
    r"(?:open|write|dump|put|send|create|make|add|turn|set|move|save|do|handle|take\s+care|drop|type|close|start|"
    r"play|launch|switch|clean|organi[sz]e|copy|delete|mute|unmute|toggle|change|fix|get\s+(?:it|that|this)\s+done)\b"
    r"|\b(?:in\s+a\s+(?:sec(?:ond)?|moment|jiffy|minute|bit)|right\s+away|coming\s+right\s+up|on\s+it)\b",
    re.IGNORECASE,
)
HONEST_NO_ACTION_LINE_SPICY = "Real talk, I didn't change a damn thing. Say it as a command and I'll actually do it."
HONEST_NO_ACTION_LINE_CLEAN = "I didn't change anything. Say it as a command and I'll do it."


def claims_completed_action(sentence: str) -> bool:
    """True when a chat sentence asserts that BIP changed something on the Mac."""
    return bool(_ACTION_CLAIM_RE.search(sentence or ""))


class ChatHonestyGuard:
    """Per chat turn: the first false action claim becomes the honest line, later ones are dropped."""

    def __init__(self, *, spicy_mode: bool = True) -> None:
        self._spicy = spicy_mode
        self.replaced = 0

    def filter(self, sentence: str) -> str:
        if not claims_completed_action(sentence):
            return sentence
        self.replaced += 1
        if self.replaced > 1:
            return ""
        return HONEST_NO_ACTION_LINE_SPICY if self._spicy else HONEST_NO_ACTION_LINE_CLEAN

    def filter_text(self, text: str) -> str:
        parts = re.split(r"(?<=[.!?])\s+", (text or "").strip())
        kept = [self.filter(part) for part in parts if part]
        return " ".join(part for part in kept if part).strip()


def render_action_pending_speech(action: str, label: str = "", *, text: str | None = None, keys: str | None = None) -> str:
    """Spoken hint while a safe action waits on the Approval Card (or a spoken 'yes')."""
    clean_label = (label or "").strip()
    if action == "open_app" and (clean_label or text):
        return f"Ready to open {(clean_label or (text or '')).strip()}. Say yes to go."
    if action in {"click", "double_click"} and clean_label:
        return f"Found {clean_label}. Say yes and I'll press it."
    if action == "type" and text:
        return f"Ready to type '{text.strip()[:40]}'. Say yes to go."
    if action == "hotkey" and keys:
        return f"Ready to send {keys}. Say yes to go."
    return "Ready. Say yes to go."


def render_clarify_question(options: list[str], *, spicy_mode: bool = True) -> str:
    """Ask which control the user meant instead of guessing (no clicking on vague commands)."""
    picks = [o.strip() for o in options if o and o.strip()][:3]
    if len(picks) >= 2:
        listed = ", ".join(f"'{p}'" for p in picks[:-1]) + f" or '{picks[-1]}'"
        return f"Which one, {listed}?" if not spicy_mode else f"Give me a name here, chief. {listed}?"
    if len(picks) == 1:
        return f"Do you mean '{picks[0]}'?"
    return "Which one, boss? Give me a name and I'll hit it." if spicy_mode else "Which one exactly? Tell me its name."


def render_mishit_speech(announced: str, pressed: str) -> str:
    """Honest report when the element actually pressed differs from the one BIP announced."""
    return f"Heads up, I pressed '{pressed}' instead of '{announced}'. Say undo if that's wrong."
