"""core/chat_brain.py: routing, think-strip, length cap, history window, timeout, daemon hook (fake model)."""

from __future__ import annotations

import threading
import time
from types import SimpleNamespace
from typing import Any

import pytest

from core import chat_brain as cb


@pytest.fixture(autouse=True)
def _reset_state():
    cb.install(None)
    yield
    cb.install(None)


def _fake(reply: str, *, delay: float = 0.0, seen: list | None = None):
    def gen(messages, deadline, cancel: threading.Event) -> str:
        if seen is not None:
            seen.append(messages)
        end = time.monotonic() + delay
        while time.monotonic() < end:
            if cancel.is_set():
                return ""
            time.sleep(0.01)
        return reply

    return gen


# -- routing ----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("utt", [
    "why is the sky blue",
    "What do you think about Berlin?",
    "how are you",
    "who invented the telephone",
    "when did the Berlin wall fall",
    "do you like pizza",
    "tell me about black holes",
    "explain quantum computing",
    "tell me a joke",
    "hey bip, make a joke",
    "make a joke about cats",
    "can you tell me a joke",
    "say something funny",
    "you're so cute",
    "you are stupid",
    "I love you",
    "good job bip",
    "you suck",
    "what's the meaning of life",
    "is pluto a planet?",
    "erzähl mir einen Witz",
    "warum ist der Himmel blau",
    "what time is it",
])
def test_routes_to_chat(utt: str) -> None:
    assert cb.wants_chat(utt), utt


@pytest.mark.parametrize("utt", [
    "can you open Slack",
    "could you close the window",
    "would you please play some music",
    "open Slack",
    "close all windows",
    "take a screenshot",
    "make a new folder on the desktop",
    "make a note called groceries",
    "search for cats on youtube",
    "type hello world",
    "is Slack open",
    "is spotify running?",
    "what can you do",
    "what's on my screen",
    "which app is this",
    "how many windows are open",
    "how much time is left on my timer",
    "what's the volume",
    "where is my screenshot",
    "set a timer for five minutes",
    "read me this page",
    "summarize this page",
    "",
    "another one",  # no recent chat: an action follow-up, not a joke request
])
def test_does_not_route_to_chat(utt: str) -> None:
    assert not cb.wants_chat(utt), utt


def test_another_one_follows_a_recent_chat_answer() -> None:
    cb._STATE.last_chat_ts = time.monotonic()
    assert cb.wants_chat("another one")
    assert cb.wants_chat("one more please")
    cb._STATE.last_chat_ts = time.monotonic() - cb.FOLLOWUP_WINDOW_S - 5
    assert not cb.wants_chat("another one")


# -- post-processing --------------------------------------------------------------------------------------------------

def test_strip_thinking_variants() -> None:
    assert cb.strip_thinking("<think>hmm a pun</think>\n\nWhy not?").strip() == "Why not?"
    assert cb.strip_thinking("the template opened it, so only a close</think> Answer.").strip() == "Answer."
    assert cb.strip_thinking("Answer. <think>unclosed tail").strip() == "Answer."
    assert cb.strip_thinking("plain").strip() == "plain"


def test_finalize_caps_sentences_and_words() -> None:
    raw = "<think>x</think>One. Two! Three? Four."
    assert cb.finalize_answer(raw) == "One. Two!"
    long_one = " ".join(["word"] * 60)
    out = cb.finalize_answer(long_one)
    assert len(out.split()) <= cb.ANSWER_MAX_WORDS and out.endswith(".")
    # a second sentence that would cross the cap is dropped whole, never cut in half
    two = "Short setup here? " + " ".join(["punch"] * 30) + "."
    assert cb.finalize_answer(two) == "Short setup here?"
    assert cb.finalize_answer("**Bip:** Hi there 😄") == "Hi there."
    assert cb.finalize_answer("<think>only thought</think>") == ""


# -- prompt and history -----------------------------------------------------------------------------------------------

def test_history_window_and_context() -> None:
    hist = [(f"u{i}", f"b{i}") for i in range(10)]
    msgs = cb.build_messages("tell me a joke", {"front_app": "Safari", "window_title": "Berlin - Wikipedia",
                                                "now": "Sunday 29 November 2026, 10:00"}, hist)
    assert msgs[0] == {"role": "system", "content": cb.PERSONA}  # static: its KV cache is reused
    last = msgs[-1]["content"]
    assert "Safari" in last and "Berlin - Wikipedia" in last and "Sunday 29 November 2026, 10:00" in last
    users = [m["content"] for m in msgs[1:-1] if m["role"] == "user"]
    assert users == [f"u{i}" for i in range(4, 10)]
    assert last.endswith("\ntell me a joke")


def test_daemon_history_merges_chat_and_action_turns() -> None:
    now = time.monotonic()
    cb.note_turn("tell me a joke", "Why did the cat sit on the laptop? To keep an eye on the mouse.", ts=now - 5)
    turns = [SimpleNamespace(timestamp=time.time() - 10, utterance="open slack", tools=[("open_app", {"app": "Slack"})])]
    daemon = SimpleNamespace(_prune_recent_turns=lambda: turns)
    hist = cb.daemon_history(daemon)
    assert hist[0] == ("open slack", "(did: open_app)")
    assert hist[1][0] == "tell me a joke"


# -- answer() ---------------------------------------------------------------------------------------------------------

async def test_answer_returns_capped_line_and_records_history() -> None:
    seen: list = []
    cb.install(cb.ChatBrain(generate_fn=_fake("<think>cats</think>Why do cats love laptops? They're warm. Also mice.",
                                              seen=seen)))
    assert cb.ready()
    out = await cb.answer("tell me a joke", {"front_app": "Finder"}, [])
    assert out == "Why do cats love laptops? They're warm."
    assert seen and seen[0][-1]["content"].endswith("tell me a joke")
    assert cb._STATE.history[-1][1:] == ("tell me a joke", out)
    assert cb.wants_chat("another one")


async def test_answer_timeout_returns_none() -> None:
    brain = cb.ChatBrain(generate_fn=_fake("too late", delay=1.0))
    t0 = time.perf_counter()
    assert await brain.answer("why is the sky blue", {}, [], timeout=0.2) is None
    assert time.perf_counter() - t0 < 0.6


async def test_answer_error_and_not_ready_return_none() -> None:
    def boom(*_a: Any) -> str:
        raise RuntimeError("metal")

    assert await cb.ChatBrain(generate_fn=boom).answer("why", {}, []) is None
    assert await cb.ChatBrain(model_path="").answer("why", {}, []) is None  # never loaded
    assert not cb.ready()
    assert await cb.answer("why", {}, []) is None


def test_resolve_chat_model_path(tmp_path, monkeypatch) -> None:
    assert cb.resolve_chat_model_path(tmp_path, env={}) is None
    m = tmp_path / cb.CHAT_MODEL_CANDIDATES[0]
    m.mkdir(parents=True)
    (m / "config.json").write_text("{}")
    (m / "model.safetensors").write_bytes(b"")
    assert cb.resolve_chat_model_path(tmp_path, env={}) == m
    assert cb.resolve_chat_model_path(tmp_path, env={"BIP_CHAT_MODEL": "nope"}) is None


def test_start_warmup_without_model_or_disabled(tmp_path, monkeypatch) -> None:
    assert cb.start_warmup(tmp_path) is None
    monkeypatch.setenv("BIP_CHAT", "off")
    assert cb.start_warmup() is None


# -- daemon hook ------------------------------------------------------------------------------------------------------

class _FakeDaemon:
    def __init__(self) -> None:
        self.events: list[dict] = []
        self.statuses: list[str] = []
        self.spoken: list[str] = []
        self.traces: list[tuple[str, dict]] = []
        self._context = SimpleNamespace(front_app="Safari", window_title="Home")
        self.wake_engine = SimpleNamespace(enabled=False)
        self.ipc = SimpleNamespace(broadcast=self._broadcast)
        self.trace = SimpleNamespace(record=lambda t, p: self.traces.append((t, p)))

    async def _broadcast(self, ev: dict) -> None:
        self.events.append(ev)

    async def _emit_status(self, state: str, **_kw: Any) -> None:
        self.statuses.append(state)

    async def _speak_line(self, text: str, *, emit_speaking: bool = True) -> float:
        self.spoken.append(text)
        return 12.0

    def _prune_recent_turns(self) -> list:
        return []


async def test_handle_thinks_speaks_and_reports() -> None:
    cb.install(cb.ChatBrain(generate_fn=_fake("Why was the Mac calm? It had good cache flow.")))
    d = _FakeDaemon()
    res = await cb.handle(d, "tell me a joke", turn_id="t_1")
    assert res is not None and res["speech_reason"] == "answer" and res["tools"] == []
    assert d.statuses[0] == "thinking" and d.statuses[-1] == "idle"
    assert d.spoken == ["Why was the Mac calm? It had good cache flow."]
    assert any(e.get("type") == "answer_card" for e in d.events)
    assert d.traces[-1][1]["speech_reason"] == "answer"


async def test_handle_skips_actions_not_ready_and_timeouts() -> None:
    d = _FakeDaemon()
    assert await cb.handle(d, "tell me a joke") is None  # not ready
    cb.install(cb.ChatBrain(generate_fn=_fake("hi")))
    assert await cb.handle(d, "can you open Slack") is None
    assert d.spoken == [] and d.statuses == []


async def test_handle_timeout_falls_back_to_the_lanes_canned_line() -> None:
    from core.conversation import SmallTalk, SpeechShaper

    brain = cb.ChatBrain(generate_fn=_fake("late", delay=1.0))
    cb.install(brain)
    d = _FakeDaemon()
    d.conversation = SimpleNamespace(shaper=SpeechShaper(), turn_shaped={}, turn_speech_reason="none",
                                     small_talk=SmallTalk(seed=1))
    orig = brain.answer

    async def short(*a: Any, **kw: Any) -> Any:
        return await orig(*a, **{**kw, "timeout": 0.1})

    brain.answer = short  # type: ignore[method-assign]
    res = await cb.handle(d, "tell me a joke")
    assert res is not None and res["chat"] == "canned" and d.spoken
    d.spoken.clear()
    assert await cb.handle(d, "why is the sky blue") is None  # no canned line: the caller's path goes on
    assert d.spoken == []


async def test_handle_marks_answer_for_quiet_gate() -> None:
    """In quiet mode the lane's gate stays silent on non-questions ('you're cute'); the hook pre-shapes it as an answer."""
    from core.conversation import SpeechShaper

    lane = SimpleNamespace(shaper=SpeechShaper(), turn_shaped={}, turn_speech_reason="none")
    cb.install(cb.ChatBrain(generate_fn=_fake("Aww, stop it, you'll make my fluff blush.")))
    d = _FakeDaemon()
    d.conversation = lane
    res = await cb.handle(d, "you're so cute")
    assert res is not None
    assert lane.turn_shaped["Aww, stop it, you'll make my fluff blush."]
    assert lane.turn_speech_reason == "answer"


# -- the real model (optional) ----------------------------------------------------------------------------------------

@pytest.mark.skipif(cb.resolve_chat_model_path() is None, reason="no local chat model under models/chat")
async def test_real_model_tells_a_joke_under_4s() -> None:
    brain = cb.ChatBrain(cb.resolve_chat_model_path())
    brain.start_warmup().result(timeout=120)
    assert brain.ready()
    t0 = time.perf_counter()
    out = await brain.answer("tell me a joke", {"front_app": "Finder"}, [])
    dt = time.perf_counter() - t0
    assert out, brain.last_stats
    assert dt < 4.0
    assert len(out.split()) <= cb.ANSWER_MAX_WORDS


# -- daemon integration (fake chat model, stub action model) ----------------------------------------------------------

async def test_daemon_routes_chat_to_chat_brain_and_actions_to_the_action_model(tmp_path) -> None:
    import tempfile

    from core.daemon import BipDaemon
    from core.desktop_control import EpisodicContext
    from core.mlx_brain import GenerationResult, ParsedToolCall
    from core.telemetry import TelemetryStore
    from core.voice import DEFAULT_GRADIUM_VOICE_ID, SpeakResult

    class Voice:
        def __init__(self) -> None:
            self.spoken: list[str] = []

        async def speak(self, text: str, *, offline: bool = True, wait: bool = True) -> SpeakResult:
            self.spoken.append(text)
            return SpeakResult(mode="ptts_offline", voice_id=DEFAULT_GRADIUM_VOICE_ID, ttfb_ms=2.0, chunks_played=1)

    class Brain:
        def __init__(self) -> None:
            self.commands: list[str] = []

        def begin_speculative_prefill(self, *_a: Any) -> float:
            return 0.0

        def generate_tool_calls(self, command_text: str, window_id: Any, **_kw: Any) -> GenerationResult:
            self.commands.append(command_text)
            return GenerationResult(tool_calls=[ParsedToolCall(name="open_app", arguments={"app": "Slack"})], llm_ms=5.0)

    seen: list = []
    cb.install(cb.ChatBrain(generate_fn=_fake("<think>rayleigh</think>Sunlight scatters off air, and blue scatters most. "
                                              "So the sky shows off in blue.", seen=seen)))
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="bip_chat_") as short_dir:
        from pathlib import Path

        telemetry = TelemetryStore(db_path=tmp_path / "tel.sqlite3")
        voice, brain = Voice(), Brain()
        daemon = BipDaemon(socket_path=Path(short_dir) / "ui.sock", telemetry=telemetry,
                           episodic=EpisodicContext(tmp_path / "ep.json"), brain=brain,  # type: ignore[arg-type]
                           voice_out=voice, offline=True)
        await daemon.start()
        try:
            res = await daemon.run_text_turn("why is the sky blue")
            assert res.get("chat") == "chat_model", res
            assert brain.commands == []  # the action model never saw the question
            assert voice.spoken and "blue" in voice.spoken[-1]
            assert "<think>" not in voice.spoken[-1] and len(voice.spoken[-1].split()) <= 25
            n = len(voice.spoken)
            res2 = await daemon.run_text_turn("you're so cute")  # quiet mode, not a question: still spoken
            assert res2.get("chat") == "chat_model" and len(voice.spoken) == n + 1
            await daemon.run_text_turn("could you open slack")
            assert len(seen) == 2  # the polite command went to the action path, not the chat model
            assert seen[1][-3]["content"] == "why is the sky blue"  # history carries the earlier exchange
        finally:
            await daemon.stop()
            telemetry.close()


# -- the lane hands chat to the model, but keeps the curated joke deck ------------------------------------------------

def test_lane_hands_small_talk_to_the_model_but_keeps_jokes() -> None:
    from core.conversation import ConversationLane, SmallTalk

    st = SmallTalk(seed=3)
    assert st.is_joke_request("tell me a joke") and st.is_joke_request("bip make a joke please")
    assert not st.is_joke_request("how are you") and not st.is_joke_request("another one")  # no joke yet
    st.joke()
    assert st.is_joke_request("another one")
    assert ConversationLane.handle  # the hook lives in handle(); exercised end to end below


async def test_lane_handoff_end_to_end(tmp_path) -> None:
    import tempfile
    from pathlib import Path

    from core.conversation import JOKES
    from core.daemon import BipDaemon
    from core.desktop_control import EpisodicContext
    from core.telemetry import TelemetryStore
    from core.voice import DEFAULT_GRADIUM_VOICE_ID, SpeakResult

    class Voice:
        def __init__(self) -> None:
            self.spoken: list[str] = []

        async def speak(self, text: str, *, offline: bool = True, wait: bool = True) -> SpeakResult:
            self.spoken.append(text)
            return SpeakResult(mode="ptts_offline", voice_id=DEFAULT_GRADIUM_VOICE_ID, ttfb_ms=2.0, chunks_played=1)

    seen: list = []
    cb.install(cb.ChatBrain(generate_fn=_fake("Fluffy and fully charged, thanks for asking.", seen=seen)))
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="bip_lane_") as short_dir:
        tel = TelemetryStore(db_path=tmp_path / "tel.sqlite3")
        voice = Voice()
        d = BipDaemon(socket_path=Path(short_dir) / "ui.sock", telemetry=tel,
                      episodic=EpisodicContext(tmp_path / "ep.json"), voice_out=voice, offline=True)
        await d.start()
        try:
            res = await d.run_text_turn("how are you")  # canned table entry, but the model answers now
            assert res.get("chat") == "chat_model" and len(seen) == 1
            assert voice.spoken[-1] == "Fluffy and fully charged, thanks for asking."
            await d.run_text_turn("tell me a joke")  # curated deck: instant, 0 model calls
            assert len(seen) == 1 and voice.spoken[-1] in JOKES
            await d.run_text_turn("another one")
            assert len(seen) == 1 and voice.spoken[-1] in JOKES
        finally:
            await d.stop()
            tel.close()
