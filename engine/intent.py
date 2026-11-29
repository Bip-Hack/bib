"""Fast deterministic turn-intent classifier for Bib voice and typed turns.

Push-to-talk turns arrive as plain transcripts. Before this module every voice turn was
pure chat, so "open Downloads" or "empty the trash" by voice never reached the action
pipeline or the safety gate. `classify_turn` decides in well under a millisecond whether a
transcript is chat, a UI action, a teach request, an approval reply, an undo, or a vague
command that needs a clarifying question, so the voice path can hand actions to the same
grounded, 2FA-gated command pipeline the Command HUD uses.

Precision over recall: anything that is not clearly an imperative UI request stays chat.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

try:
    from .drawing_dsl import is_draw_prompt
    from .make_reel import is_reel_prompt
    from .system_actions import is_action_still_failed_followup, parse_system_action
    from .system_control import is_system_control_request
except ImportError:
    from drawing_dsl import is_draw_prompt
    from make_reel import is_reel_prompt
    from system_actions import is_action_still_failed_followup, parse_system_action
    from system_control import is_system_control_request

TurnKind = Literal["chat", "action", "teach", "draw", "approve", "reject", "undo", "clarify"]

# Whisper and Apple STT regularly hear the wake name "Bib" as one of these.
_WAKE_NAME_RE = re.compile(
    r"^\s*(?:(?:hey|hi|hallo|ok|okay|yo)[\s,]+)?(?:bib|big|bip|bibb|bibi|bob|pip|beep|bieb|viv)\b[\s,.!?:]*",
    re.IGNORECASE,
)
_GREETING_ONLY_RE = re.compile(
    r"^\s*(?:hey|hi|hello|hallo|servus|moin|yo|sup|heya)[\s,.!?]*(?:bib|big|bip|bob|pip|beep|viv|there|buddy)?[\s,.!?]*$",
    re.IGNORECASE,
)

_APPROVE_WORDS = (
    r"yes|yeah|yep|yup|sure|ok|okay|do it|go|go ahead|go for it|confirm|confirmed|approve|approved|"
    r"press it|click it now|send it|ja|jawohl|mach|mach das|mach es|los|passt|genau|please|bitte|bip|bib|thanks|now"
)
_REJECT_WORDS = (
    r"no|nope|nah|cancel|cancel that|cancel it|stop|abort|never ?mind|forget it|don'?t|wait|nein|stopp|"
    r"abbrechen|lass|lass es|please|bitte|bip|bib|thanks|that|it"
)
# Whole utterance must consist only of approval (or rejection) words, so "yes, and also delete X"
# never counts as a bare approval.
_APPROVE_RE = re.compile(r"^\s*(?:(?:" + _APPROVE_WORDS + r")(?:[\s,.!]+|$))+$", re.IGNORECASE)
_REJECT_RE = re.compile(r"^\s*(?:(?:" + _REJECT_WORDS + r")(?:[\s,.!]+|$))+$", re.IGNORECASE)
_APPROVE_LEAD_RE = re.compile(r"^\s*(?:yes|yeah|yep|yup|sure|ok|okay|do it|go|confirm|approve|ja|mach|los)\b", re.IGNORECASE)
_REJECT_LEAD_RE = re.compile(r"^\s*(?:no|nope|nah|cancel|stop|abort|never ?mind|forget it|don'?t|nein|stopp|abbrechen)\b", re.IGNORECASE)
_UNDO_RE = re.compile(
    r"^\s*(?:please\s+)?(?:undo|revert|take (?:that|it) back|go back one step|rückgängig|mach (?:das|es) rückgängig)"
    r"(?:\s+(?:that|it|this|the last (?:thing|step|action)|please|bitte))*[\s.!]*$",
    re.IGNORECASE,
)

_TEACH_RE = re.compile(
    r"\b(?:how (?:do|can|would|should) i|how to|show me how|teach me|walk me through|guide me|"
    r"what are the steps|step by step|"
    r"wie (?:kann|mache|ändere|aendere|exportiere|schalte|erstelle|füge|fuege|speichere|öffne|oeffne|"
    r"stelle|benutze|aktiviere|deaktiviere) ich|"
    r"zeig mir wie|erklär mir wie|erklaer mir wie|führ mich durch|fuehr mich durch|schritt für schritt)\b",
    re.IGNORECASE,
)

# Imperative UI verbs at the start of the (wake-name stripped) transcript.
_ACTION_START_RE = re.compile(
    r"^\s*(?:(?:please|pls|can you|could you|would you|will you|kannst du(?:\s+bitte)?|bitte)\s+)?"
    r"(?:(?:just|now|actually|simply|quickly|go ahead and|try to)\s+)*"
    r"(?:click|double[\s-]?click|press|tap|hit|"
    r"open(?:\s+up)?|opne|oepn|opeen|opn|openup|"
    r"launch|lauch|luanch|lanuch|lunch|launc|lanch|"
    r"start(?:\s+up)?|strat|satrt|strt|startup|"
    r"run|fire\s+up|boot\s+up|bring\s+up|brign\s+up|pull\s+up|spin\s+up|activate|actviate|"
    r"close|focus(?:\s+on)?|focs|select|choose|pick|toggle|enable|"
    r"disable|turn (?:on|off)|"
    r"switch (?:on|off|(?:over )?to)|swich (?:over )?to|swtich (?:over )?to|swith (?:over )?to|swithc (?:over )?to|scitch (?:over )?to|"
    r"scroll|type|write|enter|fill in|search(?: for)?|find|"
    r"go(?:\s+over)? to|goto|got o|go ot|jump to|jmp to|hop to|change to|swap to|"
    r"navigate to|show me|point (?:at|to)|highlight|where(?:'s| is| are| can i find| do i)|create|make a new|add|"
    r"delete|remove|erase|empty|trash|wipe|format|reset|quit|kill|send|pay|buy|transfer|move|rename|"
    r"copy|paste|save|export|share|bookmark|mute|unmute|follow|bring\b.+\bto (?:the )?front|"
    r"klick(?:e)?|drück(?:e)?|drueck(?:e)?|öffne|oeffne|starte|wechsle\s+zu|wechsel\s+zu|schließ(?:e)?|schliess(?:e)?|"
    r"tipp(?:e)?|schreib(?:e)?|such(?:e)?|geh(?:e)?\s+(?:auf|zu)|navigier(?:e)?\s+zu|"
    r"zeig(?:e)? mir|wo (?:ist|sind|finde ich|kann ich)|lösch(?:e)?|loesch(?:e)?|"
    r"erstell(?:e)?|mach(?:e)?|leer(?:e)?|beend(?:e)?|send(?:e)?|"
    r"überweis(?:e)?|ueberweis(?:e)?|bezahl(?:e)?|kauf(?:e)?|teil(?:e)?|"
    r"änder(?:e)?|aender(?:e)?|schalt(?:e)?|exportier(?:e)?|speicher(?:e)?|führ(?:e)?)\b",
    re.IGNORECASE,
)

# Objects that only point at something without naming it.
_VAGUE_OBJECT_RE = re.compile(
    r"^\s*(?:(?:please|can you|could you|kannst du(?:\s+bitte)?|bitte)\s+)?"
    r"(?:(?:click|press|tap|hit|open|close|select|delete|remove|do|"
    r"klick(?:e)?|öffne|oeffne|drück(?:e)?|drueck(?:e)?|mach(?:e)?)\s+"
    r"(?:(?:mal|auf|on)\s+)*"
    r"(?:it|this|that|this one|that one|that thing|this thing|the thing|there|here|"
    r"(?:the|a|this|that)\s+(?:button|icon|link|item|tab|option)|"
    r"something|das|dies|den da|das da|hier|da|"
    r"das ding|den knopf|den button|das teil|drauf|da drauf)"
    r"(?:\s+(?:over|right)\s+(?:there|here))?(?:\s+auf)?)\s*[.!?]*$",
    re.IGNORECASE,
)

# Requests that obviously read the screen but are conversational (summaries, explanations).
_SCREEN_QUESTION_RE = re.compile(
    r"\b(?:what(?:'s| is) (?:this|on my screen|on screen)|summari[sz]e|explain this|read this|"
    r"what does this (?:say|mean|window want)|was steht hier)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class TurnIntent:
    kind: TurnKind
    prompt: str
    reason: str


def strip_wake_name(transcript: str) -> str:
    """Remove a leading wake name ("Hey Bib,", and common STT mishears like "Hey big")."""
    text = (transcript or "").strip()
    if _GREETING_ONLY_RE.match(text):
        return text
    stripped = _WAKE_NAME_RE.sub("", text, count=1).strip()
    return stripped or text


def normalize_greeting(transcript: str) -> str:
    """Map a misheard greeting ("Hey big." / "Hey Viv.") back to "Hey BIP" so persona replies stay on-name."""
    text = (transcript or "").strip()
    if _GREETING_ONLY_RE.match(text):
        return re.sub(r"\b(?:bib|big|bip|bob|pip|beep|viv)\b", "BIP", text, flags=re.IGNORECASE)
    return text


def is_vague_reference(prompt: str) -> bool:
    return bool(_VAGUE_OBJECT_RE.match(prompt or ""))


def classify_turn(transcript: str, *, has_pending_action: bool = False) -> TurnIntent:
    """Classify one user turn. Deterministic and cheap enough to run on every keystroke."""
    raw = normalize_greeting(transcript)
    prompt = strip_wake_name(raw)
    if not prompt:
        return TurnIntent("chat", raw, "empty")

    if _GREETING_ONLY_RE.match(prompt):
        return TurnIntent("chat", prompt, "greeting")

    if has_pending_action:
        if _APPROVE_RE.match(prompt) and _APPROVE_LEAD_RE.match(prompt):
            return TurnIntent("approve", prompt, "pending_action_approved")
        if _REJECT_RE.match(prompt) and _REJECT_LEAD_RE.match(prompt):
            return TurnIntent("reject", prompt, "pending_action_rejected")

    if _UNDO_RE.match(prompt):
        return TurnIntent("undo", prompt, "undo_request")

    if is_vague_reference(prompt):
        return TurnIntent("clarify", prompt, "vague_reference")

    if is_draw_prompt(prompt):
        return TurnIntent("draw", prompt, "draw_request")

    if _TEACH_RE.search(prompt):
        return TurnIntent("teach", prompt, "teach_request")

    if is_reel_prompt(prompt):
        return TurnIntent("action", prompt, "make_reel_skill")

    if parse_system_action(prompt) is not None:
        return TurnIntent("action", prompt, "system_control")

    if is_action_still_failed_followup(prompt):
        return TurnIntent("action", prompt, "retry_followup")

    if _SCREEN_QUESTION_RE.search(prompt):
        return TurnIntent("chat", prompt, "screen_question")

    # Wi-Fi, Bluetooth, dark mode, volume, timers ("just turn off the Wi-Fi", "is wifi on?") must act or
    # read the real state; the chat model once claimed "Wi-Fi's off" while it stayed on.
    if is_system_control_request(prompt):
        return TurnIntent("action", prompt, "system_control")

    if _ACTION_START_RE.match(prompt):
        return TurnIntent("action", prompt, "imperative_ui_verb")

    # German verb-final / infinitive app launches ("Taschenrechner öffnen", "Kannst du Einstellungen aufmachen?")
    if re.search(r"\b(?:öffnen|oeffnen|starten|aufmachen|wechseln)\s*[.!?]*$", prompt, re.IGNORECASE):
        return TurnIntent("action", prompt, "german_verb_final_action")

    return TurnIntent("chat", prompt, "conversation")


_SCREEN_REFERENCE_RE = re.compile(
    r"\b(?:roast|judge|rate)\b|\b(?:my|this|the|meine?n?|dieser?)\s+(?:desktop|screen|tabs?|window|files|downloads|"
    r"folder|setup|mess|bildschirm|schreibtisch|fenster|ordner)\b",
    re.IGNORECASE,
)

_GERMAN_MARKERS_RE = re.compile(
    r"\b(?:ich|du|der|die|das|ist|nicht|und|mir|mein|meine|wie|was|wer|warum|bitte|einen|eine|erzähl|"
    r"mach|zeig|kannst|hast|bist|heute|gibt|schon|noch)\b|[äöüß]",
    re.IGNORECASE,
)


def needs_screen_context(prompt: str) -> bool:
    """Chat turns that reference the user's own screen ("roast my desktop") get a cheap AX snapshot."""
    return bool(_SCREEN_REFERENCE_RE.search(prompt or ""))


def detect_language(prompt: str) -> str:
    """Return "de" or "en". Small models follow the screen's language unless told explicitly."""
    text = prompt or ""
    german_hits = len(_GERMAN_MARKERS_RE.findall(text))
    words = max(1, len(text.split()))
    return "de" if german_hits >= 2 or (german_hits >= 1 and words <= 4) else "en"


_QUESTION_START_RE = re.compile(
    r"^\s*(?:who|what|when|why|how|which|whose|whom|are you|is it|is there|do you|did you|can you tell|"
    r"could you tell|would you|tell me|explain|describe|define|should i|wer|was|wann|warum|wieso|wie|welche[rs]?|"
    r"bist du|kannst du mir sagen|erklär|erzähl)\b",
    re.IGNORECASE,
)


def is_conversational_question(prompt: str) -> bool:
    """A chat turn phrased as a question ("are you smarter than siri") needs no UI decision call."""
    text = strip_wake_name(prompt)
    if parse_system_action(text) is not None or is_action_still_failed_followup(text):
        return False
    return (
        bool(_QUESTION_START_RE.match(text))
        and not _ACTION_START_RE.match(text)
        and not _TEACH_RE.search(text)
        and not is_draw_prompt(text)
    )
