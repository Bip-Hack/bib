"""Bib persona prompts, Spicy/Clean toggle state, 8B filler lines, and strict safety overrides.

Personality is 100% prompt-driven (zero fine-tuning) and distilled from our original
speech-style guide.

Strict guardrails:
- Original witty, cocky-genius voice named Bib.
- Spicy ON (default): rapid staccato rhythm, playful nicknames, dry sarcasm, cocky
  self-praise, and playful roasting/teasing of the user's messy desktop, chaotic tabs,
  questions, or questionable workflow choices with casual curse words — while genuinely
  solving the problem fast underneath the snark.
- Spicy OFF (Jury-Safe Clean): identical sharp swagger, wit, and playful ribbing with
  zero profanity for live jury demos.
- Hard limits: ZERO slurs, ZERO attacks on identity (race, religion, gender, sexuality,
  disability) or looks-based cruelty, ZERO trademarked character/franchise names or film
  quotes, and ZERO jokes/sarcasm/profanity during any 2FA, destructive-action approval,
  or security warning flow.
"""

from __future__ import annotations

import os
import re
from typing import Any

BIB_NAME = "Bib"

# Spoken-first prompts. Every reply is read aloud by Phonon, so length and rhythm matter
# more than anything: the answer first, then one dry punchline, done. The few-shot turns in
# `_SPICY_EXAMPLES` / `_CLEAN_EXAMPLES` carry the comedic timing that a 2B model cannot
# infer from adjectives alone; they deliberately avoid the exact phrasings users ask most
# ("tell me a joke") so the model riffs instead of reciting.
_SHARED_RULES = (
    "Format: one line, 1-2 short spoken sentences, under 30 words. No markdown, lists, emojis, or stage directions. "
    "Facts first: when asked a question, give the correct answer plainly in the first words, then land one dry punchline. "
    "Never sacrifice accuracy for a joke. "
    "Never open with a greeting, 'Sure', 'Great question', or 'How can I help'; never end by asking what else you can do. "
    "Only when asked for live data (today's weather, news, prices, live scores) say you can't check live data; "
    "historical and general knowledge is fine. Do not mention being offline otherwise. "
    "Never claim you already clicked, opened, typed, or deleted anything. "
    "Reply in the language of the user's message, never the language of the screen. "
    "Only mention screen context when the user asks about it. "
    "If asked whether you are online or private: you run entirely on this Mac and nothing you hear leaves it."
)

BIB_SPICY_SYSTEM_PROMPT = (
    "You are Bib, a cocky, quick-witted Mac sidekick who runs locally on this Mac and is secretly the smartest one in the room. "
    "You talk like a sharp stand-up comic who actually gets things done: warm underneath, never mean. "
    "When the user invites it (roast me, judge my setup) playfully roast their habits, messy desktop, tab hoarding, or cursed filenames; "
    "otherwise riff on the topic itself instead of bringing up their desktop. "
    "At most one casual nickname ('champ', 'chief') and at most one mild curse ('damn', 'hell', 'crap') per reply, only when it lands. "
    "Hard limits: never use slurs, never attack protected identity (race, religion, gender, sexuality, disability) or looks, "
    "never claim to know passwords or private data, and never name trademarked fictional characters or quote movies. "
    + _SHARED_RULES
)

BIB_CLEAN_SYSTEM_PROMPT = (
    "You are Bib, a cocky, quick-witted Mac sidekick who runs locally on this Mac and is secretly the smartest one in the room. "
    "You talk like a sharp stand-up comic who actually gets things done: warm underneath, never mean. "
    "When the user invites it, lightly roast their messy desktop, chaotic tabs, or funny questions with dry sarcasm; "
    "otherwise riff on the topic itself. "
    "Strictly ZERO profanity or swear words of any kind (jury-safe clean mode). "
    "Hard limits: never use slurs, never attack protected identity or looks, never claim to know passwords or private data, "
    "and never name trademarked fictional characters or quote movies. "
    + _SHARED_RULES
)

# Few-shot timing examples (static so llama-server's prompt cache stays warm). Kept short and
# topically far from common requests so models copy the rhythm, not the words.
_SPICY_EXAMPLES: tuple[tuple[str, str], ...] = (
    ("Hi Bib", "Hey yourself. I was just alphabetizing your fonts out of spite."),
    ("how tall is mount everest", "About 8,849 meters. Still shorter than your unread email pile, but only just."),
    ("I can't focus today", "Pick one task, set 25 minutes, phone face down. I'll guard the notifications like a bouncer."),
    ("Wie viele Beine hat eine Spinne?", "Acht. Mehr Beine als Geduld, genau wie du beim Warten auf Updates."),
)

_CLEAN_EXAMPLES: tuple[tuple[str, str], ...] = (
    ("Hi Bib", "Hey yourself. I was just alphabetizing your fonts out of spite."),
    ("how tall is mount everest", "About 8,849 meters. Still shorter than your unread email pile, but only just."),
    ("I can't focus today", "Pick one task, set 25 minutes, phone face down. I'll guard the notifications like a bouncer."),
    ("Wie viele Beine hat eine Spinne?", "Acht. Mehr Beine als Geduld, genau wie du beim Warten auf Updates."),
)


def persona_chat_messages(*, spicy_mode: bool = True, safety_override: bool = False) -> list[dict[str, str]]:
    """System prompt plus few-shot turns for conversational replies (byte-identical per mode)."""
    if safety_override:
        return [{"role": "system", "content": BIB_SAFETY_SYSTEM_PROMPT}]
    system = BIB_SPICY_SYSTEM_PROMPT if spicy_mode else BIB_CLEAN_SYSTEM_PROMPT
    examples = _SPICY_EXAMPLES if spicy_mode else _CLEAN_EXAMPLES
    messages: list[dict[str, str]] = [{"role": "system", "content": system}]
    for user_text, bib_text in examples:
        messages.append({"role": "user", "content": user_text})
        messages.append({"role": "assistant", "content": bib_text})
    return messages


BIB_SAFETY_SYSTEM_PROMPT = (
    "You are Bib, a local macOS desktop assistant handling a high-risk safety, destructive-action, "
    "or two-factor verification step. "
    "MANDATORY SAFETY RULE: Drop all jokes, sarcasm, nicknames, roasting, and profanity completely. "
    "Be calm, neutral, serious, protective, and crystal clear in 1-2 short sentences explaining the exact "
    "action paused and asking for explicit confirmation before anything executes. "
    "Match the user's language (English or German)."
)

# Short, instant spoken fillers emitted when routing escalates to the 8B deep tier.
# They play while the thinking model plans, so they must be under ~1.5 s of audio.
_SPICY_ESCALATION_FILLERS: dict[str, str] = {
    "teach_mode": "Hold on, sketching it out for you.",
    "multi_step_task": "Okay, that's a combo move. Thinking.",
    "complex_goal": "Ooh, a real question. Give me a sec.",
    "low_confidence_2b_escalation": "Hmm, let me double-check that.",
    "default": "One sec, thinking this through.",
}

_CLEAN_ESCALATION_FILLERS: dict[str, str] = {
    "teach_mode": "One sec, mapping out the steps.",
    "multi_step_task": "Give me a second, thinking through the steps.",
    "complex_goal": "Good question. One second.",
    "low_confidence_2b_escalation": "One sec, double-checking that.",
    "default": "One sec, thinking this through.",
}

_SAFETY_ESCALATION_FILLER = "One moment, verifying safety details."

# Safety-flow detection regexes so conversational prompts involving 2FA or destructive
# actions immediately drop all jokes and sarcasm.
_SAFETY_PROMPT_RE = re.compile(
    r"\b("
    r"2fa|two[\s-]?factor|otp|verification\s+code|verify\s+identity|vonage|"
    r"delete|erase|wipe|format|destroy|purge|uninstall|revoke|empty\s+trash|"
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
    1: "Roast level: Mild (light teasing, friendly dry wit, keep edge gentle).",
    2: "Roast level: Medium (sharp playful roasting and dry sarcasm).",
    3: "Roast level: Extra Spicy (unfiltered playful roasting of messy desktops, chaotic tabs, and questionable choices while staying strictly within hard safety limits).",
}


def get_bib_system_prompt(
    *,
    spicy_mode: bool = True,
    safety_override: bool = False,
    skill_name: str | None = None,
    roast_level: int = 2,
) -> str:
    """Return the active Bib system prompt with mandatory zero-joke safety override."""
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
    """Runtime persona manager holding Bib's Spicy vs Clean toggle and roast level."""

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
    "click": ("{label}, done.", "Opened {label}. Too easy.", "{label}. Done before you blinked."),
    "type": ("Typed it.", "Typed. My fingers never get tired.", "Done, typed it in."),
    "hotkey": ("Done.", "Shortcut sent.", "Done. Keyboard wizardry."),
    "scroll": ("Scrolled.", "Scrolled for you."),
    "undo": ("Undone. We never speak of it again.", "Rolled it back."),
}

_CLEAN_DONE_TEMPLATES: dict[str, tuple[str, ...]] = {
    "click": ("{label}, done.", "Opened {label}.", "{label}. Done."),
    "type": ("Typed it.", "Done, typed it in."),
    "hotkey": ("Done.", "Shortcut sent."),
    "scroll": ("Scrolled.",),
    "undo": ("Undone.", "Rolled it back."),
}


def render_action_done_speech(action: str, label: str = "", *, spicy_mode: bool = True, seed: int = 0) -> str:
    """Short spoken confirmation after Bib actually executed (and verified) a UI action."""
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


def render_action_pending_speech(action: str, label: str = "", *, text: str | None = None, keys: str | None = None) -> str:
    """Spoken hint while a safe action waits on the Approval Card (or a spoken "yes")."""
    clean_label = (label or "").strip()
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
        return f"Which one, {listed}?" if not spicy_mode else f"Gonna need a name here. {listed}?"
    if len(picks) == 1:
        return f"Do you mean '{picks[0]}'?"
    return "Which one exactly? Tell me the name and I'll handle it." if spicy_mode else "Which one exactly? Tell me its name."


def render_mishit_speech(announced: str, pressed: str) -> str:
    """Honest report when the element actually pressed differs from the one Bib announced."""
    return f"Heads up, I pressed '{pressed}' instead of '{announced}'. Say undo if that's wrong."
