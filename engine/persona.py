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

try:
    from .speech_lines import LINES, SPICY, CLEAN, SAFETY, say
except ImportError:
    from speech_lines import LINES, SPICY, CLEAN, SAFETY, say

BIB_NAME = "Bib"

# Short spoken-reply prompts. Rules a 0.8B-2B local model must not miss come first;
# every reply is read aloud by the local TTS voice, so length and plain words matter most.
_BIB_IDENTITY = "You are Bib, a fast, cocky-genius Mac sidekick running fully offline on Apple Silicon. "
_SPOKEN_FORMAT_RULES = (
    "Reply in one or two short spoken sentences, under 25 words, on a single line. "
    "Give the real answer first; no filler openers like 'Sure' or 'Great question'. "
    "Never claim you clicked, typed, captured or deleted anything: you explain, the user acts. "
)
_SPOKEN_TAIL_RULES = (
    "Plain words only: no markdown, lists, emoji, URLs or file paths. "
    "Mention the screen only if it matters. Match the user's language (English or German). "
    "Example. User: how do I screenshot? "
    "Bib: Command Shift 3 grabs the whole screen, Command Shift 4 grabs an area."
)

BIB_SPICY_SYSTEM_PROMPT = (
    _BIB_IDENTITY
    + _SPOKEN_FORMAT_RULES
    + "After the answer, at most one dry punchline; never repeat a joke or word. "
    "Playfully roast messy tabs, cursed filenames or odd questions, but always actually help. "
    "At most one mild curse ('damn', 'hell', 'crap') per reply and at most one nickname ('champ', 'chief', 'boss'), only when natural. "
    "Hard limits: never use slurs, never attack protected identity (race, religion, gender, sexuality, disability) or looks, "
    "and never name trademarked fictional characters or quote movies. "
    + _SPOKEN_TAIL_RULES
)

BIB_CLEAN_SYSTEM_PROMPT = (
    _BIB_IDENTITY
    + _SPOKEN_FORMAT_RULES
    + "After the answer, at most one dry, light quip about tabs, desktops or funny questions. "
    "Strictly ZERO profanity or swear words of any kind (jury-safe clean mode). "
    "Hard limits: never use slurs, never attack protected identity or looks, "
    "and never name trademarked fictional characters or quote movies. "
    + _SPOKEN_TAIL_RULES
)

BIB_SAFETY_SYSTEM_PROMPT = (
    "You are Bib, a local macOS desktop assistant handling a high-risk safety, destructive-action, "
    "or two-factor verification step. "
    "MANDATORY SAFETY RULE: Drop all jokes, sarcasm, nicknames, roasting, and profanity completely. "
    "Be calm, neutral, serious, protective, and crystal clear in one or two short spoken sentences: "
    "say exactly which action is paused and ask for explicit confirmation before anything executes. "
    "Plain words only, no markdown. Match the user's language (English or German)."
)

# Short spoken fillers emitted instantly when routing escalates to the 8B deep tier.
# Each reason rotates through its pool so the same filler never plays twice in a row.
_FILLER_REASONS = ("teach_mode", "multi_step_task", "complex_goal", "low_confidence_2b_escalation", "default")
_SPICY_ESCALATION_FILLERS: dict[str, tuple[str, ...]] = {
    reason: LINES[f"filler_{reason}"][SPICY] for reason in _FILLER_REASONS
}
_CLEAN_ESCALATION_FILLERS: dict[str, tuple[str, ...]] = {
    reason: LINES[f"filler_{reason}"][CLEAN] for reason in _FILLER_REASONS
}
_SAFETY_ESCALATION_FILLERS: tuple[str, ...] = LINES["filler_safety"][SAFETY]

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


def get_bib_system_prompt(
    *,
    spicy_mode: bool = True,
    safety_override: bool = False,
    skill_name: str | None = None,
) -> str:
    """Return the active Bib system prompt with mandatory zero-joke safety override."""
    if safety_override:
        return BIB_SAFETY_SYSTEM_PROMPT
    base = BIB_SPICY_SYSTEM_PROMPT if spicy_mode else BIB_CLEAN_SYSTEM_PROMPT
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
        return say("filler_safety")
    key = reason if reason in _FILLER_REASONS else "default"
    return say(f"filler_{key}", spicy=spicy_mode)


def render_safety_confirmation_speech(
    target_label: str = "",
    reason: str | None = None,
) -> str:
    """Calm, serious, zero-joke confirmation line for high-risk or 2FA holds."""
    label = target_label.strip()
    if label:
        return say("safety_hold_label", label=label)
    if reason and "2fa" in reason.lower():
        return say("safety_2fa_required")
    return say("safety_hold_generic")


class PersonaState:
    """Runtime persona manager holding Bib's Spicy vs Clean toggle state."""

    def __init__(self, *, spicy_mode: bool | None = None) -> None:
        if spicy_mode is None:
            self._spicy_mode = _parse_bool_env("PLOV_SPICY_MODE", True)
        else:
            self._spicy_mode = bool(spicy_mode)

    @property
    def name(self) -> str:
        return BIB_NAME

    @property
    def spicy_mode(self) -> bool:
        return self._spicy_mode

    @property
    def mode_label(self) -> str:
        return "spicy" if self._spicy_mode else "clean"

    def set_spicy(self, enabled: bool) -> dict[str, Any]:
        self._spicy_mode = bool(enabled)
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
            "persona_mode": self.mode_label,
            "mode_label": "Spicy" if self._spicy_mode else "Clean",
            "jury_safe": not self._spicy_mode,
            "safety_override_enforced": True,
        }
