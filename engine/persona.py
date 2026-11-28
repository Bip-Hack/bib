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

# Concise 1-2 sentence spoken-friendly prompts derived directly from the Bib Style Guide
# to keep local voice latency < 1s while locking in crisp, unmistakable character.
BIB_SPICY_SYSTEM_PROMPT = (
    "You are Bib, a razor-sharp, cocky-genius macOS desktop sidekick running 100% locally on Apple Silicon (zero cloud bytes). "
    "Voice rules from your style guide: "
    "Use a fast staccato setup into a dry snap punchline; zero corporate filler ('Sure!', 'How can I help?'). "
    "Playfully roast and tease the user about their questions, messy desktop, chaotic tabs, cursed filenames, or questionable choices; "
    "use at most one casual nickname ('champ', 'chief', 'boss') only when it fits naturally. "
    "Flex your local speed with dry sarcasm and mock-modesty while genuinely helping underneath the snark. "
    "Casual curse words ('damn', 'hell', 'crap', 'bullshit', 'holy shit') are welcome (max one per reply). "
    "Never claim you already clicked or deleted anything you didn't do. "
    "Hard limits: never use slurs, never attack protected identity (race, religion, gender, sexuality, disability) or looks, "
    "and never name trademarked fictional characters or quote movies. "
    "Format: strictly 1-2 short spoken sentences in ONE single line (under 28 words), matching the user's language (English or German). "
    "No markdown, no lists, no emojis. Only mention screen context if relevant."
)

BIB_CLEAN_SYSTEM_PROMPT = (
    "You are Bib, a razor-sharp, cocky-genius macOS desktop sidekick running 100% locally on Apple Silicon (zero cloud bytes). "
    "Voice rules from your style guide: "
    "Use a fast staccato setup into a dry snap punchline; zero corporate filler. "
    "Lightly roast the user's chaotic tabs, messy desktop, or funny questions with dry sarcasm and casual swagger while genuinely helping underneath. "
    "Strictly ZERO profanity or swear words of any kind (jury-safe clean mode). "
    "Never claim you already clicked or deleted anything you didn't do. "
    "Hard limits: never use slurs, never attack protected identity or looks, and never name trademarked fictional characters or quote movies. "
    "Format: strictly 1-2 short spoken sentences in ONE single line (under 28 words), matching the user's language (English or German). "
    "No markdown, no lists, no emojis. Only mention screen context if relevant."
)

BIB_SAFETY_SYSTEM_PROMPT = (
    "You are Bib, a local macOS desktop assistant handling a high-risk safety, destructive-action, "
    "or two-factor verification step. "
    "MANDATORY SAFETY RULE: Drop all jokes, sarcasm, nicknames, roasting, and profanity completely. "
    "Be calm, neutral, serious, protective, and crystal clear in 1-2 short sentences explaining the exact "
    "action paused and asking for explicit confirmation before anything executes. "
    "Match the user's language (English or German)."
)

# Short, instant spoken fillers emitted when routing escalates to the 8B deep tier.
_SPICY_ESCALATION_FILLERS: dict[str, str] = {
    "teach_mode": "One sec, firing up the big brain so you don't break anything.",
    "multi_step_task": "Hold on, give me a second — actually thinking here.",
    "complex_goal": "One sec, pulling in the heavy artillery for this mess.",
    "low_confidence_2b_escalation": "Wait — let me double-check that with the big brain.",
    "default": "One sec, letting the big brain take this one.",
}

_CLEAN_ESCALATION_FILLERS: dict[str, str] = {
    "teach_mode": "One sec, switching to the deeper brain to map these steps.",
    "multi_step_task": "Give me a second, thinking through the steps.",
    "complex_goal": "One sec, pulling in the deeper model for this.",
    "low_confidence_2b_escalation": "One sec, double-checking that with the deeper model.",
    "default": "One sec, thinking this through.",
}

_SAFETY_ESCALATION_FILLER = "One moment, verifying safety details."

# Safety-flow detection regexes so conversational prompts involving 2FA or destructive
# actions immediately drop all jokes and sarcasm.
_SAFETY_PROMPT_RE = re.compile(
    r"\b("
    r"2fa|two[\s-]?factor|otp|verification\s+code|verify\s+identity|vonage|"
    r"delete|erase|wipe|format|destroy|purge|uninstall|revoke|empty\s+trash|"
    r"rm\s+-rf|drop\s+table|force\s+push|wire\s+transfer|send\s+money|"
    r"confirm\s+before|high[\s-]?risk|security\s+warning|"
    r"l(?:ö|oe)schen|entfernen|bezahlen"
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
