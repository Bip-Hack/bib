"""Bip's agent mode: the smart local model (core/chat_brain.py) plans, the normal fast path acts.

By default every command runs on the 2B action model and the deterministic routes, exactly as fast as before. Agent
mode starts only when:
  1. the request needs reasoning or several dependent steps ("find a good pizza place nearby and open it in maps",
     "figure out ...", "compare ...", "which ... is best", "help me ...", "can you handle ..."): `wants_agent()`,
     rules only, checked after the conversation lane and before the deterministic routes; or
  2. fallback: a request nobody deterministic claimed, where the 2B's tool calls were all BLOCKED by the ui_intents
     guard or failed (`escalate()`), once per utterance, instead of "I can't do that yet".

The brain never touches the GUI. It writes at most `MAX_STEPS` short imperative sub-commands in plain English; each
one runs through the daemon's NORMAL text-turn path (lane -> deterministic routes -> ui_intents -> 2B), so every
guard and confirm still applies. Steps run in order; each result (ok/fail + its short line) goes back to the brain,
which may re-plan ONCE. The end is one short spoken line. Hard caps: `MAX_STEPS` steps (re-plan included),
`TOTAL_BUDGET_S` seconds, and "stop" / "wait" (`try_abort`, called before the turn lock) aborts between steps and
inside a running lane chain.
"""

from __future__ import annotations

import asyncio
import re
import time
import uuid
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from core import chat_brain as _chat

MAX_STEPS = 5
TOTAL_BUDGET_S = 20.0
PLAN_THINK_BUDGET = 0  # live: no thought before the plan (~0.5-0.8 s saved per agent turn)
PLAN_MAX_TOKENS = 110
PLAN_TIMEOUT_S = 6.0
REPLAN_TIMEOUT_S = 4.0
STOP_STATUSES = frozenset({"confirm_required", "clarify", "aborted", "denied", "cancelled"})
OK_STATUSES = frozenset({"ok", "confirmed"})

PLANNER = (
    "You are the planner inside Bip, a voice assistant on a Mac. A fast executor runs ONE simple command at a "
    "time, for example: 'open Safari', 'quit Spotify', 'open a new tab', 'search for pizza near me on google maps', "
    "'search for lofi music on youtube', 'open maps.google.com', 'click on the first result', 'click on Directions', "
    "'type hello world', 'press return', 'scroll down', 'go back', 'take a screenshot', 'close the window', "
    "'play music', 'set a timer for 5 minutes'.\n"
    "Turn the user's request into at most 5 short imperative commands like those, in order, one per line, each "
    "starting with 'STEP: '. Then one line starting with 'SAY: ', a short friendly spoken line under 12 words that "
    "says what you did, without inventing any result you cannot see. Use only facts from the request and context. "
    "If the request cannot be done with such commands, write only a 'SAY: ' line that says so plainly.\n"
    "Example request: find a good pizza place nearby and open it in maps\n"
    "STEP: search for best pizza near me on google maps\n"
    "STEP: click on the first result\n"
    "SAY: Here's a top-rated pizza place near you on Maps.\n"
    "When you get RESULTS of steps already run, reply with the remaining STEP lines (none if it is finished or "
    "cannot be fixed) and one SAY line that honestly sums up what happened."
)
_chat.EXTRA_SYSTEM_PROMPTS.append(PLANNER)

_LEAD_RE = re.compile(r"^(?:(?:hey|hi|ok(?:ay)?|so|um+|uh+|well|bip|please|now)[\s,.!]+)+", re.IGNORECASE)
_AGENT_RE = re.compile(
    r"^(?:figure\s+out|work\s+out|compare|research|plan\s+(?:a|my|the|an)|organi[sz]e|prepare|help\s+me|"
    r"(?:can|could|would)\s+you\s+(?:please\s+)?(?:handle|figure\s+out|help\s+me|take\s+care\s+of|sort\s+out|compare)|"
    r"handle|take\s+care\s+of|sort\s+out|look\s+into|pick|choose|decide)\b"
    r"|^(?:find|get|look\s+for|search\s+for|look\s+up)\b.*\b(?:good|best|nice|cheap(?:est)?|top|nearby|near\s+me|"
    r"closest|nearest|highest|rated|recommended)\b"
    r"|^(?:find|get|look\s+for|search\s+for|look\s+up)\b.+\band\s+(?:then\s+)?(?:open|play|show|save|send|put|"
    r"click|start|add|book|copy)\b"
    r"|^which\b.+\b(?:best|better|cheapest|fastest|closest|nearest|good)\b"
    r"|\band\s+then\b.+\band\s+then\b",
    re.IGNORECASE,
)


def wants_agent(utterance: str) -> bool:
    """Trigger 1 (rules): a request that needs reasoning or several dependent steps."""
    text = " ".join(str(utterance or "").replace("’", "'").split())
    prev = None
    while prev != text:
        prev = text
        text = _LEAD_RE.sub("", text).strip()
    return bool(text) and len(text) <= 300 and bool(_AGENT_RE.search(text))


def parse_plan(text: str, *, limit: int = MAX_STEPS) -> tuple[list[str], str]:
    """STEP / SAY lines -> (steps, say). Bullets and numbering are tolerated; at most `limit` steps."""
    steps: list[str] = []
    say = ""
    for raw in str(text or "").splitlines():
        line = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*", "", raw).strip()
        m = re.match(r"(?i)^step\s*\d*\s*[:.-]\s*(.+)$", line)
        if m:
            cmd = " ".join(m.group(1).strip().strip("'\"`").rstrip(".").split())
            if cmd.count('"') % 2:
                cmd = cmd.replace('"', "")  # 'search for "iPhone vs Pixel' -> no stray quote typed
            if cmd and len(cmd) <= 160 and len(steps) < limit:
                steps.append(cmd)
            continue
        m = re.match(r"(?i)^say\s*[:.-]\s*(.+)$", line)
        if m and not say:
            say = _chat.finalize_answer(m.group(1).strip().strip("'\""), max_words=16, max_sentences=1)
    return steps, say


@dataclass
class StepOutcome:
    command: str
    ok: bool
    status: str
    line: str = ""

    def as_result_line(self) -> str:
        return f"- {self.command}: {'ok' if self.ok else 'FAILED'}{(' - ' + self.line) if self.line else ''}"


@dataclass
class _State:
    running: bool = False
    abort: asyncio.Event | None = None
    escalated: set[str] = field(default_factory=set)


_STATE = _State()

TurnRunner = Callable[[str], Awaitable[Mapping[str, Any] | None]]


def is_running() -> bool:
    return _STATE.running


def try_abort(command_text: str, lane: Any = None) -> dict[str, Any] | None:
    """Called BEFORE the turn lock: "stop" / "wait" while a plan runs aborts it (and any running lane chain)."""
    if not _STATE.running:
        return None
    from core.conversation import is_stop_command

    if not is_stop_command(command_text):
        return None
    if _STATE.abort is not None:
        _STATE.abort.set()
    if lane is not None:
        try:
            lane.abort()
        except Exception:  # noqa: BLE001, S110 - the agent's own flag already stops the plan
            pass
    return {"turn_id": f"t_{uuid.uuid4().hex[:8]}", "status": "aborted", "tools": [], "speech_reason": "none",
            "bytes_uploaded": 0, "redacted_pii_boxes": 0, "agent": "aborted"}


def _default_runner(daemon: Any) -> TurnRunner:
    """One sub-command through the daemon's normal path: the lane, then the full text turn (routes, guards, 2B)."""
    from core import conversation as _conversation

    async def run(text: str) -> Mapping[str, Any] | None:
        lane = getattr(daemon, "conversation", None)
        if lane is not None:
            res = await _conversation.handle_turn(daemon, lane, text)
            if res is not None:
                return res
        if getattr(daemon, "native_client", None) is not None:
            try:
                await daemon.refresh_context(timeout=1.2)
            except Exception:  # noqa: BLE001, S110 - a stale context is still a context
                pass
        return await daemon._run_text_turn_unlocked(text)

    return run


def _outcome(command: str, res: Mapping[str, Any] | None) -> StepOutcome:
    if not res:
        return StepOutcome(command, False, "error", "nothing happened")
    status = str(res.get("status", "error"))
    line = " ".join(str(res.get("spoken_ack") or res.get("speak") or "").split())[:120]
    return StepOutcome(command, status in OK_STATUSES, status, line)


def _plan_messages(utterance: str, context: Mapping[str, Any], results: list[StepOutcome] | None) -> list[dict[str, str]]:
    situation = [f"front app {context.get('front_app') or 'unknown'}"]
    if context.get("window_title"):
        situation.append(f"window title {str(context.get('window_title'))[:80]!r}")
    msgs = [{"role": "system", "content": PLANNER},
            {"role": "user", "content": f"[{'; '.join(situation)}]\nRequest: {utterance}"}]
    if results is not None:
        msgs.append({"role": "user", "content": "RESULTS:\n" + "\n".join(r.as_result_line() for r in results)})
    return msgs


async def run(daemon: Any, utterance: str, *, reason: str = "request", turn_id: str | None = None,
              stt_ms: float = 0.0, runner: TurnRunner | None = None,
              clock: Callable[[], float] = time.monotonic) -> dict[str, Any] | None:
    """Plan with the smart model, execute through the normal path, re-plan once, speak one line. None = not run."""
    if _STATE.running or not _chat.ready():
        return None
    turn_id = turn_id or f"t_{uuid.uuid4().hex[:8]}"
    runner = runner or _default_runner(daemon)
    t0 = clock()
    deadline = t0 + TOTAL_BUDGET_S
    _STATE.running = True
    _STATE.abort = asyncio.Event()
    log = getattr(daemon, "_log", None) or (lambda _m: None)
    outcomes: list[StepOutcome] = []
    model_calls = 0
    replanned = False
    status = "ok"
    try:
        try:
            await daemon._emit_status("thinking")
        except Exception as exc:  # noqa: BLE001
            log(f"[agent_mode] thinking status failed: {exc!r}")
        ctx = _chat.daemon_context(daemon)
        raw = await _chat.complete(_plan_messages(utterance, ctx, None), think_budget=PLAN_THINK_BUDGET,
                                   max_tokens=PLAN_MAX_TOKENS, timeout=min(PLAN_TIMEOUT_S, deadline - clock()))
        model_calls += 1
        if raw is None:
            log(f"[agent_mode] no plan ({reason}): {utterance[:60]!r}")
            return None
        steps, say = parse_plan(raw)
        log(f"[agent_mode] plan ({reason}): {steps} say={say!r}")
        queue = list(steps)
        while queue:
            if _STATE.abort.is_set():
                status = "aborted"
                break
            if len(outcomes) >= MAX_STEPS or clock() >= deadline:
                status = "capped"
                break
            cmd = queue.pop(0)
            out = _outcome(cmd, await runner(cmd))
            outcomes.append(out)
            log(f"[agent_mode] step {len(outcomes)} {cmd!r} -> {out.status} {out.line!r}")
            if _STATE.abort.is_set() or out.status == "aborted":
                status = "aborted"
                break
            if out.status in STOP_STATUSES:
                status = out.status  # a confirm / clarify / guardrail stop waits for the user, never re-planned
                break
            if not out.ok:
                if replanned or clock() >= deadline:
                    status = "failed"
                    break
                replanned = True
                raw2 = await _chat.complete(_plan_messages(utterance, ctx, outcomes), think_budget=0,
                                            max_tokens=PLAN_MAX_TOKENS,
                                            timeout=min(REPLAN_TIMEOUT_S, deadline - clock()))
                model_calls += 1
                new_steps, new_say = parse_plan(raw2 or "", limit=MAX_STEPS - len(outcomes))
                log(f"[agent_mode] re-plan: {new_steps} say={new_say!r}")
                queue = new_steps
                say = new_say or ""
                if not queue:
                    status = "failed"
        if status == "ok" and queue:
            status = "capped"
        line = _final_line(status, outcomes, say, steps)
    finally:
        _STATE.running = False
    if status in STOP_STATUSES - {"aborted"}:
        line = ""  # the step's own confirm / clarify question is what Bip just asked
    if line:
        await _chat.speak_answer(daemon, line, utterance, turn_id)
    total_ms = (clock() - t0) * 1000.0 + stt_ms
    try:
        daemon.trace.record("turn", {"turn_id": turn_id, "utterance_raw": utterance, "utterance_resolved": utterance,
                                     "stt_ms": round(stt_ms, 2), "spoken_ack": line, "status": status,
                                     "agent_mode": {"reason": reason, "plan": steps, "replanned": replanned,
                                                    "model_calls": model_calls,
                                                    "steps": [o.__dict__ for o in outcomes]},
                                     "total_post_release_ms": round(total_ms, 2)})
        if status not in STOP_STATUSES - {"aborted"}:
            await daemon._emit_status("wake_armed" if daemon.wake_engine.enabled else "idle")
    except Exception as exc:  # noqa: BLE001
        log(f"[agent_mode] report failed: {exc!r}")
    return {"turn_id": turn_id, "status": "ok" if status == "ok" else status, "tools": [], "bytes_uploaded": 0,
            "redacted_pii_boxes": 0, "speech_reason": "answer" if line else "none", "spoken_ack": line,
            "agent": {"reason": reason, "plan": steps, "steps": [o.__dict__ for o in outcomes],
                      "replanned": replanned, "model_calls": model_calls}}


_PAST = {"open": "opened", "launch": "launched", "start": "started", "close": "closed", "quit": "quit",
         "search": "searched", "look": "looked", "find": "found", "click": "clicked", "double-click": "double-clicked",
         "type": "typed", "write": "wrote", "press": "pressed", "scroll": "scrolled", "go": "went", "take": "took",
         "set": "set", "play": "played", "pause": "paused", "switch": "switched", "select": "selected",
         "copy": "copied", "paste": "pasted", "save": "saved", "show": "showed", "move": "moved", "put": "put",
         "turn": "turned", "toggle": "toggled", "create": "created", "make": "made", "add": "added", "send": "sent",
         "mute": "muted", "unmute": "unmuted", "minimize": "minimized", "maximize": "maximized", "reload": "reloaded",
         "refresh": "refreshed", "navigate": "navigated", "enter": "entered"}
_NOUN = {"search": "the search", "look": "the search", "find": "the search", "click": "the click",
         "double-click": "the click", "type": "the typing", "write": "the typing", "enter": "the typing",
         "press": "the key press", "scroll": "the scroll", "save": "saving", "send": "sending"}
_GERUND = {"open": "opening", "launch": "launching", "start": "starting", "close": "closing", "quit": "quitting",
           "play": "playing", "go": "going", "take": "taking", "set": "setting", "switch": "switching",
           "turn": "turning", "toggle": "toggling", "create": "creating", "make": "making", "show": "showing"}
FINAL_MAX_WORDS = 25


def _verb(cmd: str) -> tuple[str, str]:
    parts = cmd.strip().split(None, 1)
    return (parts[0].lower(), parts[1] if len(parts) > 1 else "") if parts else ("", "")


def _done_phrase(cmd: str) -> str | None:
    """'open google chrome' -> 'opened google chrome'; None for a verb we cannot phrase honestly."""
    verb, rest = _verb(cmd)
    past = _PAST.get(verb)
    return f"{past} {rest}".strip() if past else None


def _failed_phrase(cmd: str) -> str:
    """'search for pizza on maps' -> 'the search'; 'open Maps' -> 'opening Maps'; else 'the next step'."""
    verb, rest = _verb(cmd)
    if verb in _NOUN:
        return _NOUN[verb]
    if verb in _GERUND:
        return f"{_GERUND[verb]} {rest}".strip()
    return "the next step"


def _join(phrases: list[str]) -> str:
    return phrases[0] if len(phrases) == 1 else ", ".join(phrases[:-1]) + " and " + phrases[-1]


def _cap(line: str) -> str:
    return line[:1].upper() + line[1:]


def _final_line(status: str, outcomes: list[StepOutcome], say: str, plan: list[str]) -> str:
    """The spoken end line, built ONLY from what the steps proved after they ran (the plan's SAY is never trusted
    as a result: it was written before anything happened)."""
    if status == "aborted":
        return "Okay, stopped."
    if not outcomes:
        refusal = say if re.search(r"(?i)\b(?:can't|cannot|can not|don't|unable|not able)\b", say or "") else ""
        return refusal or "I can't do that one yet."
    done = [o for o in outcomes if o.ok]
    first_fail = next((o for o in outcomes if not o.ok), None)
    if first_fail is None:
        if status == "capped":
            return f"I got through {len(done)} steps, then ran out of time."
        phrases = [_done_phrase(o.command) for o in done]
        if all(phrases):
            line = "I " + _join([p for p in phrases if p]) + "."
            if len(line.split()) <= FINAL_MAX_WORDS:  # a sentence splitter would break 'maps.google.com'
                return line
        return "Done!"
    failed = _failed_phrase(first_fail.command)
    after = [o for o in outcomes[outcomes.index(first_fail) + 1:] if o.ok]
    before = [p for p in (_done_phrase(o.command) for o in outcomes[: outcomes.index(first_fail)] if o.ok) if p]
    if status == "ok" and after and _done_phrase(after[-1].command):  # the one re-plan recovered
        line = f"{_cap(failed)} didn't work, so I {_done_phrase(after[-1].command)} instead."
    elif before:
        line = f"I {before[-1]}, but {failed} didn't work."
    else:
        line = f"{_cap(failed)} didn't work."
    if len(line.split()) <= FINAL_MAX_WORDS:
        return line
    verb, _ = _verb(first_fail.command)  # a long object: name the kind of step only
    return f"{_cap(_NOUN.get(verb) or (_GERUND[verb] + ' it' if verb in _GERUND else 'the next step'))} didn't work."


async def escalate(daemon: Any, utterance: str, *, reason: str, turn_id: str | None = None,
                   stt_ms: float = 0.0, runner: TurnRunner | None = None) -> dict[str, Any] | None:
    """Trigger 2: the 2B's calls were blocked or failed. Once per utterance, never inside a running plan."""
    key = " ".join(str(utterance or "").lower().split())
    if _STATE.running or not key or not _chat.ready() or _chat.wants_chat(utterance):
        return None
    if key in _STATE.escalated:
        return None
    _STATE.escalated.add(key)
    try:
        return await run(daemon, utterance, reason=reason, turn_id=turn_id, stt_ms=stt_ms, runner=runner)
    finally:
        _STATE.escalated.discard(key)
