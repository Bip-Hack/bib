"""Bip's second local brain: a small chat model for questions, small talk and jokes (fully offline).

The distilled action model (core/mlx_brain.py) turns one utterance into tool calls and cannot chat. This module keeps a
second MLX model resident for everything that is talk, not action: "why is the sky blue", "tell me a joke",
"another one", "you're cute", "what do you think about Berlin". Actions never come here.

- Model: the first of `CHAT_MODEL_CANDIDATES` present under the repo's `models/chat/` (override: BIP_CHAT_MODEL, a
  path; BIP_CHAT=off disables the module). Loaded once on a dedicated worker thread at daemon start (`start_warmup`),
  never on the event loop; every generation runs on that same thread (MLX state stays on one thread).
- Each answer may think briefly (Qwen3 thinking mode, at most `THINK_BUDGET` tokens; the thought is stripped and
  never spoken), then gives a final answer of at most 2 sentences and `ANSWER_MAX_WORDS` words.
- `answer()` returns None on timeout (`ANSWER_TIMEOUT_S` for the whole answer), error or a model that is not ready;
  the caller falls back to a canned line.
- `wants_chat(utterance)` is the router: questions and chat with no action intent, jokes, compliments and insults;
  never action requests phrased as questions ("can you open Slack") or screen-state questions the lane answers.
- `handle(daemon, utterance, turn_id=...)` is the daemon hook: thinking status, answer, speech through the daemon's
  gated `_speak_line` (speech_reason "answer", spoken in quiet mode too), answer card, trace, result dict.

Public API for other modules: `ready()`, `answer(utterance, context, history)`, `wants_chat(utterance)`.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import copy
import os
import re
import threading
import time
import uuid
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
CHAT_MODEL_CANDIDATES: tuple[str, ...] = (
    "models/chat/qwen3-4b-4bit",
    "models/chat/qwen35-4b-mlx-4bit",
)
THINK_BUDGET = 0  # live: thinking off (64 thought tokens cost ~0.6-1 s on the M5 Pro for no audible gain)
ANSWER_MAX_TOKENS = 64
ANSWER_MAX_WORDS = 25  # the lane gate speaks <= 2 sentences / 25 words; longer loses the punchline
ANSWER_MAX_SENTENCES = 2
ANSWER_TIMEOUT_S = 4.0
HISTORY_TURNS = 6
EXTRA_SYSTEM_PROMPTS: list[str] = []  # other static system prompts to KV-cache at load (core/agent_mode.py's planner)
FOLLOWUP_WINDOW_S = 120.0  # a bare "another one" is a joke request only this soon after a chat answer

PERSONA = (
    "You are Bip, two glowing eyes who live in the notch of the user's Mac: playful, cheeky, warm and quick. "
    "You talk out loud, so you answer in at most two short sentences, under 25 words, plain words, no lists, "
    "no emoji, no markdown. When asked for a joke you tell one good short joke; you banter back when teased "
    "and take compliments with charm in one line, no joke unless asked. Sound like a witty friend, never like a manual: no 'As an AI', no 'How can I assist you'. You never claim to have done anything on the computer (another part of "
    "you does actions), you never describe the screen beyond the context given, and when you don't know "
    "something you say so plainly. You are offline, so you have no news, weather or web. "
    "Answer in English unless the user speaks German, then in German."
)

# --------------------------------------------------------------------------------------------------------------------
# Routing
# --------------------------------------------------------------------------------------------------------------------

_FILLER_RE = re.compile(r"^(?:(?:hey|hi|ok(?:ay)?|so|um+|uh+|well|and|bip|please|oh)[\s,.!]+)+", re.IGNORECASE)

_JOKE_RE = re.compile(
    r"\b(?:jokes?|joking|pun|make\s+me\s+laugh|say\s+something\s+funny|something\s+funny|funny\s+story|"
    r"witz|witze)\b",
    re.IGNORECASE,
)
_ANOTHER_RE = re.compile(r"^(?:(?:another|one\s+more|again)(?:\s+one)?|tell\s+me\s+another(?:\s+one)?|more)"
                         r"(?:\s+please)?[.!?]*$", re.IGNORECASE)

_SOCIAL_RE = re.compile(
    r"^(?:you(?:'re|\s+are|\s+r)\s+(?:so\s+|really\s+|very\s+|such\s+an?\s+|an?\s+|the\s+)*"
    r"(?:cute|funny|smart|clever|great|awesome|amazing|best|adorable|sweet|nice|cool|lovely|fluffy|good|"
    r"stupid|dumb|useless|annoying|slow|lazy|boring|weird|crazy|terrible|bad|idiot|silly|rude|ugly|mean|"
    r"genius|hilarious|legend|beautiful|brilliant|wonderful|fantastic|helpful|kind|"
    r"ball|robot|bot|blue)\b"
    r"|i\s+(?:really\s+)?(?:love|like|hate|adore|miss)\s+you\b"
    r"|good\s+(?:job|boy|bot|bip|work)\b|well\s+done\b|nice\s+(?:work|job|one)\b|you\s+(?:suck|rock|rule)\b"
    r"|how\s+are\s+you\b|how(?:'s|\s+is)\s+it\s+going\b|how\s+do\s+you\s+feel\b|what(?:'s|\s+is)\s+up\b"
    r"|good\s+(?:morning|evening|night|afternoon)\b|nice\s+to\s+meet\s+you\b"
    r"|let(?:'s|\s+us)\s+(?:chat|talk)\b|talk\s+to\s+me\s+about\b|i(?:'m|\s+am)\s+(?:bored|sad|tired|happy|hungry)\b)",
    re.IGNORECASE,
)

_QUESTION_RE = re.compile(
    r"^(?:what|what's|whats|why|how|who|who's|whom|whose|when|where|which|"
    r"do\s+you|does\s+it|did\s+you|are\s+you|were\s+you|have\s+you|would\s+you\s+rather|"
    r"tell\s+me\s+(?:about|something|a\s+(?:story|fact|riddle))|explain|describe|define|"
    r"is\s+it\s+true|should\s+i|could\s+i|can\s+i|do\s+i\s+need|"
    r"was|warum|wieso|weshalb|wie|wer|wann|wo|welche[rsn]?|erz[äa]hl|erkl[äa]r)\b",
    re.IGNORECASE,
)

# Requests phrased as questions are still commands: "can you open slack", "could you close the window".
_CHAT_VERBS = (r"tell|explain|describe|hear|understand|think|feel|sing|talk|speak|joke|believe|imagine|guess|"
               r"answer|dance|laugh|dream|love|like|be")
_POLITE_COMMAND_RE = re.compile(
    rf"^(?:can|could|would|will|wo?n't)\s+(?:you|u)\s+(?:please\s+|just\s+|quickly\s+)*(?!(?:{_CHAT_VERBS})\b)[a-z]+",
    re.IGNORECASE,
)
_ACTION_START_RE = re.compile(
    r"^(?:open|close|quit|exit|kill|launch|start|play|pause|stop|resume|skip|next|previous|type|write|enter|click|"
    r"double|right|press|tap|hit|scroll|search|google|find|look\s+up|go\s+(?:to|back|forward)|navigate|show|hide|"
    r"minimi[sz]e|maximi[sz]e|move|drag|resize|split|switch|turn|set|mute|unmute|take|create|new|delete|trash|"
    r"remove|rename|save|copy|paste|cut|send|reply|call|email|mail|message|text|book|order|buy|crop|put|select|"
    r"zoom|empty|restore|recover|undo|redo|reopen|refresh|reload|download|upload|install|share|print|lock|"
    r"restart|reboot|shut|log\s+out|record|remind|add|schedule|cancel|focus|bring|fill|submit|sign|mark|pin|"
    r"read|summari[sz]e|translate|use|try|do\s+it|again|"
    r"öffne|schlie(?:ß|ss)e|starte|spiel|such|mach\s+(?:auf|zu))\b",
    re.IGNORECASE,
)
_MAKE_ACTION_RE = re.compile(r"^make\s+(?:a|an|the|me\s+a)?\s*(?!joke|pun)\w+", re.IGNORECASE)
# Screen-state questions the lane or the local screen reader answer: never invent them here.
_SCREEN_STATE_RE = re.compile(
    r"^(?:is|are)\s+.+\s+(?:open|running|on|playing|muted|closed|active|visible|there)\??$"
    r"|\bwhat\s+can\s+you\s+do\b|\bwhat\s+are\s+you\s+able\b|\bwhat\s+(?:apps?|windows?|tabs?)\b"
    r"|\b(?:which|what)(?:'s|\s+is)?\s+(?:app|window|tab|song|track|page|site|file|folder)\b"
    r"|\bon\s+(?:my|the|this)\s+screen\b|\bwhat(?:'s|\s+is)\s+(?:open|playing|this|that|here|in\s+front)\b"
    r"|\bhow\s+many\s+(?:windows?|tabs?|apps?|files?|notes?)\b|\bdo\s+i\s+have\b|\bwhere\s+am\s+i\b"
    r"|\b(?:timers?|time\s+left|remaining|volume|brightness|battery|wi-?fi|bluetooth)\b"
    r"|\bwhere(?:'s|\s+is|\s+are)\s+(?:my|the)\s+(?:file|folder|window|tab|download|screenshot|photo|picture)s?\b"
    r"|\bwhat\s+did\s+(?:i|you)\s+(?:just\s+)?(?:do|open|close|type|say)\b",
    re.IGNORECASE,
)


def _clean(utterance: str) -> str:
    text = " ".join(str(utterance or "").replace("’", "'").split()).strip()
    prev = None
    while prev != text:
        prev = text
        text = _FILLER_RE.sub("", text).strip()
    return text


def wants_chat(utterance: str, *, now: float | None = None) -> bool:
    """True for talk with no action intent (questions, small talk, jokes, compliments, insults)."""
    text = _clean(utterance)
    if not text or len(text) > 300:
        return False
    low = text.lower().rstrip(" .!")
    if _ANOTHER_RE.match(low):
        t = time.monotonic() if now is None else now
        return _STATE.last_chat_ts > 0 and (t - _STATE.last_chat_ts) <= FOLLOWUP_WINDOW_S
    if _JOKE_RE.search(low) and not _ACTION_START_RE.match(low) or re.match(r"^(?:make|tell|say)\b.*\bjoke", low):
        return True
    if _SOCIAL_RE.match(low):
        return True
    if _SCREEN_STATE_RE.search(low):
        return False
    if _POLITE_COMMAND_RE.match(low):
        return False
    if _ACTION_START_RE.match(low) or _MAKE_ACTION_RE.match(low):
        return False
    if re.match(rf"^(?:can|could|would|will)\s+you\s+(?:please\s+)?(?:{_CHAT_VERBS})\b", low):
        return True
    if _QUESTION_RE.match(low):
        return True
    # "is pluto a planet?" / "does a fish sleep?": a yes/no question that is not about the screen
    return low.endswith("?") or bool(re.match(r"^(?:is|are|does|do|did|can|will|has|have)\s+\w+", low) and "?" in text)


# --------------------------------------------------------------------------------------------------------------------
# Answer post-processing
# --------------------------------------------------------------------------------------------------------------------

_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.DOTALL)
_EMOJI_RE = re.compile("[\U0001f300-\U0001faff\U00002600-\U000027bf\U0001f000-\U0001f2ff\u200d\ufe0f]")
_SENT_RE = re.compile(r"[^.!?]+(?:[.!?]+[\"')\]]*|$)")


def strip_thinking(text: str) -> str:
    """Drop the thought: a closed <think> block, everything before a lone </think>, or an unclosed <think> tail."""
    out = _THINK_BLOCK_RE.sub("", str(text or ""))
    if "</think>" in out:
        out = out.rsplit("</think>", 1)[1]
    if "<think>" in out:
        out = out.split("<think>", 1)[0]
    return out


def finalize_answer(raw: str, *, max_words: int = ANSWER_MAX_WORDS, max_sentences: int = ANSWER_MAX_SENTENCES) -> str:
    """Spoken form: no thought, no markdown or emoji, at most `max_sentences` sentences and `max_words` words."""
    text = strip_thinking(raw)
    text = _EMOJI_RE.sub("", text)
    text = re.sub(r"[*_`#>]+", "", text)
    text = re.sub(r"^\s*(?:Bip|Assistant)\s*:\s*", "", text, flags=re.IGNORECASE)
    text = " ".join(text.replace("\n", " ").split()).strip().strip('"').strip()
    if not text:
        return ""
    sents = [s.strip() for s in _SENT_RE.findall(text) if s.strip()][:max_sentences] or [text]
    out_words: list[str] = []
    kept: list[str] = []
    for s in sents:
        words = s.split()
        if out_words and len(out_words) + len(words) > max_words:
            break
        if len(words) > max_words - len(out_words):
            words = words[: max_words - len(out_words)]
            s = " ".join(words).rstrip(",;:-") + "."
        out_words.extend(words)
        kept.append(s)
    out = " ".join(kept).strip()
    if out and out[-1] not in ".!?\"')":
        out += "."
    return out


# --------------------------------------------------------------------------------------------------------------------
# Prompt
# --------------------------------------------------------------------------------------------------------------------


def _ctx(context: Mapping[str, Any], key: str) -> str:
    return " ".join(str(context.get(key) or "").split())[:120]


def build_messages(utterance: str, context: Mapping[str, Any], history: Sequence[Any]) -> list[dict[str, str]]:
    """Static persona (its KV cache is prefilled once), the last `HISTORY_TURNS` turns, then the situation + utterance."""
    now = context.get("now")
    stamp = now if isinstance(now, str) and now else time.strftime("%A %d %B %Y, %H:%M")
    situation = [f"local time {stamp}"]
    if _ctx(context, "front_app"):
        situation.append(f"front app {_ctx(context, 'front_app')}")
    if _ctx(context, "window_title"):
        situation.append(f"window title {_ctx(context, 'window_title')!r}")
    msgs: list[dict[str, str]] = [{"role": "system", "content": PERSONA}]
    for turn in list(history)[-HISTORY_TURNS:]:
        user, bip = _turn_pair(turn)
        if user:
            msgs.append({"role": "user", "content": user[:200]})
            msgs.append({"role": "assistant", "content": (bip or "(did it)")[:200]})
    said = " ".join(str(utterance).split())[:300]
    msgs.append({"role": "user", "content": f"[{'; '.join(situation)}]\n{said}"})
    return msgs


def _turn_pair(turn: Any) -> tuple[str, str]:
    if isinstance(turn, Mapping):
        return str(turn.get("user") or turn.get("utterance") or ""), str(turn.get("bip") or turn.get("said") or "")
    if isinstance(turn, (tuple, list)) and len(turn) >= 2:
        return str(turn[0] or ""), str(turn[1] or "")
    return "", ""


# --------------------------------------------------------------------------------------------------------------------
# Model
# --------------------------------------------------------------------------------------------------------------------


def resolve_chat_model_path(root: Path = REPO_ROOT, env: Mapping[str, str] | None = None) -> Path | None:
    env = os.environ if env is None else env
    override = str(env.get("BIP_CHAT_MODEL", "")).strip()
    if override:
        p = Path(override).expanduser()
        p = p if p.is_absolute() else root / p
        return p if (p / "config.json").is_file() else None
    for rel in CHAT_MODEL_CANDIDATES:
        p = root / rel
        if (p / "config.json").is_file() and any(p.glob("*.safetensors")):
            return p
    return None


class ChatBrain:
    """One resident chat model on its own worker thread. `generate_fn(prompt_messages, deadline, cancel) -> str`
    can be injected (tests); the default uses mlx_lm with a thinking budget."""

    def __init__(self, model_path: str | os.PathLike[str] | None = None, *,
                 generate_fn: Callable[[list[dict[str, str]], float, threading.Event], str] | None = None,
                 log: Callable[[str], None] | None = None) -> None:
        self.model_path = str(model_path) if model_path else ""
        self._generate_fn = generate_fn
        self._log = log or (lambda _m: None)
        self._pool = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="bip-chat")
        self._ready = threading.Event()
        self._failed = False
        self._model: Any = None
        self._tokenizer: Any = None
        self._sampler: Any = None
        self._prefixes: list[tuple[str, Any]] = []  # (rendered system prefix, its KV cache), prefilled once at load
        self.load_ms = 0.0
        self.last_stats: dict[str, float] = {}
        if generate_fn is not None:
            self._ready.set()

    # -- lifecycle ----------------------------------------------------------------------------------------------------
    def ready(self) -> bool:
        return self._ready.is_set() and not self._failed

    def start_warmup(self) -> concurrent.futures.Future[Any]:
        return self._pool.submit(self._load_and_warm)

    def _load_and_warm(self) -> None:
        if self._ready.is_set() or not self.model_path:
            return
        try:
            t0 = time.perf_counter()
            import mlx_lm
            from mlx_lm.sample_utils import make_sampler

            self._model, self._tokenizer = mlx_lm.load(self.model_path)
            self._sampler = make_sampler(temp=0.7, top_p=0.9)
            for system in (PERSONA, *EXTRA_SYSTEM_PROMPTS):
                self._init_prefix_cache(system)
            self._generate_mlx([{"role": "user", "content": "hi"}], time.monotonic() + 30.0, threading.Event(),
                               think_budget=4, answer_tokens=4)
            self.load_ms = (time.perf_counter() - t0) * 1000.0
            self._ready.set()
            self._log(f"[chat] Loaded chat model {self.model_path} ({self.load_ms:.0f} ms incl. warm-up)")
        except Exception as exc:  # noqa: BLE001 - a missing or broken chat model must never stop the daemon
            self._failed = True
            self._log(f"[chat] Chat model unavailable ({exc!r}); canned lines only")

    # -- generation ---------------------------------------------------------------------------------------------------
    def _render(self, messages: list[dict[str, str]], *, thinking: bool) -> str:
        tok = self._tokenizer
        try:
            return tok.apply_chat_template(messages, add_generation_prompt=True, tokenize=False,
                                           enable_thinking=thinking)
        except TypeError:
            return tok.apply_chat_template(messages, add_generation_prompt=True, tokenize=False)

    def _init_prefix_cache(self, system: str) -> None:
        """Prefill a static system prompt once; each request deep-copies it and feeds only the rest (~5x faster)."""
        import mlx.core as mx
        from mlx_lm.models.cache import make_prompt_cache

        probe = self._render([{"role": "system", "content": system}, {"role": "user", "content": "x"}],
                             thinking=True)
        cut = probe.find("<|im_start|>user")
        if cut <= 0:
            return
        sys_text = probe[:cut]
        cache = make_prompt_cache(self._model)
        self._model(mx.array([self._encode(sys_text)]), cache=cache)
        mx.eval([c.state for c in cache])
        self._prefixes.append((sys_text, cache))

    def _encode(self, text: str) -> list[int]:
        try:
            ids = self._tokenizer.encode(text, add_special_tokens=False)
        except TypeError:
            ids = self._tokenizer.encode(text)
        return list(ids)

    def _stream(self, prompt: str, max_tokens: int, deadline: float, cancel: threading.Event,
                stop: str | None = None) -> tuple[str, int, bool]:
        """(text, tokens, hit_stop): stops at `stop`, max_tokens, the deadline or cancel."""
        import mlx_lm

        kwargs: dict[str, Any] = {"max_tokens": max_tokens, "sampler": self._sampler}
        feed: Any = prompt
        for sys_text, base in self._prefixes:
            if prompt.startswith(sys_text):
                kwargs["prompt_cache"] = copy.deepcopy(base)
                feed = self._encode(prompt[len(sys_text):])
                break
        text, n = "", 0
        t0 = time.perf_counter()
        for resp in mlx_lm.stream_generate(self._model, self._tokenizer, feed, **kwargs):
            if n == 0:
                self.last_stats.setdefault("first_token_ms", (time.perf_counter() - t0) * 1000.0)
            text += resp.text
            n += 1
            if stop and stop in text:
                return text, n, True
            if cancel.is_set() or time.monotonic() >= deadline:
                break
        return text, n, False

    def _generate_mlx(self, messages: list[dict[str, str]], deadline: float, cancel: threading.Event, *,
                      think_budget: int = THINK_BUDGET, answer_tokens: int = ANSWER_MAX_TOKENS) -> str:
        self.last_stats = {}
        t0 = time.perf_counter()
        if think_budget <= 0:  # no thought at all (plans after results, summaries)
            prompt = self._render(messages, thinking=False)
            out, n_ans, _ = self._stream(prompt, answer_tokens, deadline, cancel)
            self.last_stats.update(think_tokens=0.0, answer_tokens=float(n_ans),
                                   total_ms=(time.perf_counter() - t0) * 1000.0)
            return "" if cancel.is_set() else out
        prompt = self._render(messages, thinking=True)
        opened = prompt.rstrip().endswith("<think>")
        # Phase 1: think (the template may already have opened <think>); stop at </think> or the budget.
        text, n_think, closed = self._stream(prompt, think_budget + (0 if opened else 2), deadline, cancel,
                                             stop="</think>")
        if "<think>" not in text and not opened and n_think and not closed:
            # the model skipped thinking and is answering directly: keep going in the same text
            more, _, _ = self._stream(prompt + text, answer_tokens, deadline, cancel)
            self.last_stats.update(think_tokens=0, total_ms=(time.perf_counter() - t0) * 1000.0)
            return text + more
        head = text.split("</think>", 1)[0]
        self.last_stats["think_tokens"] = float(n_think)
        self.last_stats["think_ms"] = (time.perf_counter() - t0) * 1000.0
        if cancel.is_set() or time.monotonic() >= deadline:
            return ""
        # Phase 2: the answer, with the thought closed by force when the budget ran out.
        prompt2 = prompt + head.rstrip() + "\n</think>\n\n"
        answer, n_ans, _ = self._stream(prompt2, answer_tokens, deadline, cancel)
        self.last_stats.update(answer_tokens=float(n_ans), total_ms=(time.perf_counter() - t0) * 1000.0)
        if cancel.is_set():
            return ""
        return answer

    def _run(self, messages: list[dict[str, str]], deadline: float, cancel: threading.Event,
             think_budget: int = THINK_BUDGET, answer_tokens: int = ANSWER_MAX_TOKENS) -> str:
        if self._generate_fn is not None:
            return self._generate_fn(messages, deadline, cancel)
        return self._generate_mlx(messages, deadline, cancel, think_budget=think_budget, answer_tokens=answer_tokens)

    async def complete(self, messages: list[dict[str, str]], *, think_budget: int, max_tokens: int,
                       timeout: float) -> str | None:
        """Raw completion (thought stripped) for other modules, e.g. core/agent_mode.py's planner; None on timeout."""
        if not self.ready() or timeout <= 0:
            return None
        cancel = threading.Event()
        deadline = time.monotonic() + timeout
        fut = asyncio.get_running_loop().run_in_executor(self._pool, self._run, messages, deadline, cancel,
                                                         think_budget, max_tokens)
        try:
            raw = await asyncio.wait_for(asyncio.shield(fut), timeout=timeout)
        except TimeoutError:
            cancel.set()
            self._log(f"[chat] completion timed out after {timeout:.1f} s")
            return None
        except Exception as exc:  # noqa: BLE001
            self._log(f"[chat] completion failed: {exc!r}")
            return None
        return None if cancel.is_set() else strip_thinking(raw or "").strip()

    async def answer(self, utterance: str, context: Mapping[str, Any], history: Sequence[Any], *,
                     timeout: float = ANSWER_TIMEOUT_S) -> str | None:
        if not self.ready() or not str(utterance or "").strip():
            return None
        messages = build_messages(utterance, context, history)
        cancel = threading.Event()
        deadline = time.monotonic() + timeout
        loop = asyncio.get_running_loop()
        fut = loop.run_in_executor(self._pool, self._run, messages, deadline, cancel)
        try:
            raw = await asyncio.wait_for(asyncio.shield(fut), timeout=timeout)
        except TimeoutError:
            cancel.set()
            self._log(f"[chat] timed out after {timeout:.1f} s: {utterance[:60]!r}")
            return None
        except Exception as exc:  # noqa: BLE001
            self._log(f"[chat] generation failed: {exc!r}")
            return None
        if cancel.is_set() or time.monotonic() > deadline + 0.05:
            return None
        out = finalize_answer(raw or "")
        return out or None


# --------------------------------------------------------------------------------------------------------------------
# Module singleton, history and the daemon hook
# --------------------------------------------------------------------------------------------------------------------


class _State:
    def __init__(self) -> None:
        self.brain: ChatBrain | None = None
        self.history: deque[tuple[float, str, str]] = deque(maxlen=HISTORY_TURNS)
        self.last_chat_ts = 0.0


_STATE = _State()


def enabled(env: Mapping[str, str] | None = None) -> bool:
    env = os.environ if env is None else env
    return str(env.get("BIP_CHAT", "on")).strip().lower() not in {"off", "0", "false", "no"}


def install(brain: ChatBrain | None) -> ChatBrain | None:
    """Set (or clear) the module's brain; tests inject a ChatBrain with a fake `generate_fn`."""
    _STATE.brain = brain
    _STATE.history.clear()
    _STATE.last_chat_ts = 0.0
    return brain


def start_warmup(root: Path = REPO_ROOT, log: Callable[[str], None] | None = None) -> ChatBrain | None:
    """Daemon start: pick the model and load it on the chat worker thread; returns at once (never blocks the loop)."""
    if not enabled():
        return None
    path = resolve_chat_model_path(root)
    if path is None:
        if log:
            log(f"[chat] No chat model under {root / 'models/chat'}: questions and jokes use canned lines")
        return None
    brain = ChatBrain(path, log=log)
    install(brain)
    brain.start_warmup()
    return brain


def ready() -> bool:
    return _STATE.brain is not None and _STATE.brain.ready()


def note_turn(user: str, bip: str, *, ts: float | None = None) -> None:
    """Remember one exchange (user utterance + Bip's spoken line or action summary) for the next prompt."""
    if str(user or "").strip():
        _STATE.history.append((time.monotonic() if ts is None else ts, str(user).strip(), str(bip or "").strip()))


async def answer(utterance: str, context: Mapping[str, Any], history: Sequence[Any]) -> str | None:
    """The chat answer for `utterance` (<= 2 sentences, <= 35 words) or None (not ready, timeout, error)."""
    brain = _STATE.brain
    if brain is None:
        return None
    out = await brain.answer(utterance, context, history)
    if out:
        _STATE.last_chat_ts = time.monotonic()
        note_turn(utterance, out)
    return out


async def complete(messages: list[dict[str, str]], *, think_budget: int, max_tokens: int,
                   timeout: float) -> str | None:
    brain = _STATE.brain
    if brain is None:
        return None
    return await brain.complete(messages, think_budget=think_budget, max_tokens=max_tokens, timeout=timeout)


def daemon_history(daemon: Any) -> list[tuple[str, str]]:
    """The last HISTORY_TURNS exchanges: chat answers from this module merged with the daemon's action turns."""
    items: list[tuple[float, str, str]] = list(_STATE.history)
    offset = time.monotonic() - time.time()
    try:
        turns = daemon._prune_recent_turns()
    except Exception:  # noqa: BLE001
        turns = []
    chat_users = {u for _, u, _ in items}
    for t in turns:
        utt = str(getattr(t, "utterance", "") or "")
        if not utt or utt in chat_users:
            continue
        tools = ", ".join(str(name) for name, _ in list(getattr(t, "tools", []) or [])[:3])
        ts = float(getattr(t, "timestamp", 0.0) or 0.0)
        ts = ts + offset if ts > 1e9 else ts  # wall-clock stamps -> monotonic
        items.append((ts, utt, f"(did: {tools})" if tools else "(did it)"))
    items.sort(key=lambda x: x[0])
    return [(u, b) for _, u, b in items[-HISTORY_TURNS:]]


def daemon_context(daemon: Any) -> dict[str, str]:
    ctx = getattr(daemon, "_context", None)
    return {
        "front_app": str(getattr(ctx, "front_app", "") or ""),
        "window_title": str(getattr(ctx, "window_title", "") or ""),
        "now": time.strftime("%A %d %B %Y, %H:%M"),
    }


def _dlog(daemon: Any, msg: str) -> None:
    log = getattr(daemon, "_log", None)
    if callable(log):
        log(msg)


async def speak_answer(daemon: Any, line: str, utterance: str, turn_id: str) -> float:
    """Card + speech through the daemon's gated `_speak_line`, marked as an answer so quiet mode speaks it too."""
    lane = getattr(daemon, "conversation", None)
    if lane is not None:
        try:  # the lane's gate speaks it as an answer (quiet mode too), shaped to <= 2 sentences / 25 words
            shaped = lane.shaper.shape(line, "answer", utterance)
            lane.turn_shaped[" ".join(line.split())] = shaped
            lane.turn_speech_reason = "answer"
        except Exception as exc:  # noqa: BLE001
            _dlog(daemon, f"[chat] speech gate hint failed: {exc!r}")
    try:
        await daemon.ipc.broadcast({"type": "answer_card", "turn_id": turn_id, "source": "local", "text": line,
                                    "cached_age_sec": 0, "citations": []})
    except Exception as exc:  # noqa: BLE001
        _dlog(daemon, f"[chat] answer card failed: {exc!r}")
    return float(await daemon._speak_line(line) or 0.0)


async def handle(daemon: Any, utterance: str, *, turn_id: str | None = None, stt_ms: float = 0.0) -> dict[str, Any] | None:
    """Daemon hook: None unless `utterance` is chat and the chat model is ready; else think, answer, speak, report."""
    if not ready() or not wants_chat(utterance):
        return None
    turn_id = turn_id or f"t_{uuid.uuid4().hex[:8]}"
    t0 = time.perf_counter()
    try:
        await daemon._emit_status("thinking")  # the mascot shows it is thinking
    except Exception as exc:  # noqa: BLE001
        _dlog(daemon, f"[chat] thinking status failed: {exc!r}")
    line = await answer(utterance, daemon_context(daemon), daemon_history(daemon))
    lane = getattr(daemon, "conversation", None)
    source = "chat_model"
    if not line:
        # timeout / error: the lane's canned joke or small-talk line, else the caller's own path continues
        try:
            line = lane.small_talk.reply(utterance) if lane is not None else None
        except Exception:  # noqa: BLE001
            line = None
        if not line:
            return None
        source = "canned"
    llm_ms = (time.perf_counter() - t0) * 1000.0
    tts_ttfb_ms = await speak_answer(daemon, line, utterance, turn_id)
    total_ms = (time.perf_counter() - t0) * 1000.0 + stt_ms
    stats = dict(getattr(_STATE.brain, "last_stats", {}) or {})
    latency = {"type": "latency", "turn_id": turn_id, "model": "chat", "offline": True,
               "llm_ms": round(llm_ms, 2), "tts_ttfb_ms": round(float(tts_ttfb_ms or 0.0), 2),
               "total_post_release_ms": round(total_ms, 2), "redacted_pii_boxes": 0}
    try:
        await daemon.ipc.broadcast(latency)
        daemon.trace.record("turn", {"turn_id": turn_id, "utterance_raw": utterance, "utterance_resolved": utterance,
                                     "stt_ms": round(stt_ms, 2), "spoken_ack": line, "speech_reason": "answer",
                                     "chat_brain": {"source": source,
                                                    **{k: round(v, 1) for k, v in stats.items()}},
                                     "total_post_release_ms": round(total_ms, 2), "status": "ok"})
        await daemon._emit_status("wake_armed" if daemon.wake_engine.enabled else "idle")
    except Exception as exc:  # noqa: BLE001
        _dlog(daemon, f"[chat] turn report failed: {exc!r}")
    return {"turn_id": turn_id, "status": "ok", "tools": [], "bytes_uploaded": 0, "redacted_pii_boxes": 0,
            "speech_reason": "answer", "chat": source, "spoken_ack": line, "latency": latency}
