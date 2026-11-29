"""core/agent_mode.py: triggers, plan parsing, execution through the normal path, re-plan once, caps, abort,
escalation only on blocked / failed, 0 brain calls for normal commands (fake brain, fake turn runner)."""

from __future__ import annotations

import asyncio
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from core import agent_mode as am
from core import chat_brain as cb


@pytest.fixture(autouse=True)
def _reset():
    cb.install(None)
    am._STATE.running = False
    am._STATE.abort = None
    yield
    cb.install(None)
    am._STATE.running = False


class FakePlanner:
    """generate_fn for ChatBrain: the first call returns `plan`, a call with RESULTS returns `replan`."""

    def __init__(self, plan: str, replan: str = "SAY: Fixed it.", chat: str = "Hi!") -> None:
        self.plan, self.replan, self.chat = plan, replan, chat
        self.calls: list[list[dict[str, str]]] = []

    def __call__(self, messages, deadline, cancel: threading.Event) -> str:
        self.calls.append(messages)
        if messages[0]["content"] != am.PLANNER:
            return self.chat
        return self.replan if any("RESULTS:" in m["content"] for m in messages) else self.plan


class FakeDaemon:
    def __init__(self) -> None:
        self.spoken: list[str] = []
        self.statuses: list[str] = []
        self.events: list[dict] = []
        self.traces: list[tuple[str, dict]] = []
        self._context = SimpleNamespace(front_app="Finder", window_title="Desktop")
        self.wake_engine = SimpleNamespace(enabled=False)
        self.ipc = SimpleNamespace(broadcast=self._broadcast)
        self.trace = SimpleNamespace(record=lambda t, p: self.traces.append((t, p)))
        self.logs: list[str] = []

    def _log(self, m: str) -> None:
        self.logs.append(m)

    async def _broadcast(self, ev: dict) -> None:
        self.events.append(ev)

    async def _emit_status(self, state: str, **_kw: Any) -> None:
        self.statuses.append(state)

    async def _speak_line(self, text: str, *, emit_speaking: bool = True) -> float:
        self.spoken.append(text)
        return 1.0

    def _prune_recent_turns(self) -> list:
        return []


def runner_from(results: dict[str, dict], seen: list[str]):
    async def run(cmd: str) -> dict:
        seen.append(cmd)
        return results.get(cmd, {"status": "ok", "spoken_ack": ""})

    return run


PIZZA = ("<think>maps</think>STEP: open google chrome\nSTEP: search for best pizza near me on google maps\n"
         "STEP: click on the first result\nSAY: Here's a top pizza place near you.")


# -- triggers ---------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("utt", [
    "find a good pizza place nearby and open it in maps",
    "figure out how to turn on dark mode",
    "compare the iPhone 17 and the Pixel 10",
    "which laptop is best for coding",
    "help me write an email to my landlord",
    "can you handle my downloads folder",
    "hey bip, find the cheapest flight to Lisbon",
    "look up lofi music and then play it",
    "search for the weather in Berlin and open the first result",
])
def test_wants_agent(utt: str) -> None:
    assert am.wants_agent(utt), utt


@pytest.mark.parametrize("utt", [
    "open Slack", "close all windows", "play music", "take a screenshot", "search for cats on youtube",
    "find my resume", "tell me a joke", "why is the sky blue", "what's on my screen", "type hello",
    "set a timer for five minutes", "open a window, one more, close all of them", "",
])
def test_normal_commands_never_trigger_agent(utt: str) -> None:
    assert not am.wants_agent(utt), utt


def test_parse_plan() -> None:
    steps, say = am.parse_plan("1. STEP: open Safari.\n- step 2: 'search for pizza'\nnoise\nSAY: Done, pizza time!")
    assert steps == ["open Safari", "search for pizza"] and say == "Done, pizza time!"
    steps, _ = am.parse_plan("\n".join(f"STEP: s{i}" for i in range(9)))
    assert steps == [f"s{i}" for i in range(am.MAX_STEPS)]
    assert am.parse_plan('STEP: search for "iPhone 17 vs Pixel 10')[0] == ["search for iPhone 17 vs Pixel 10"]
    assert am.parse_plan("SAY: I can't do that offline.") == ([], "I can't do that offline.")


# -- execution --------------------------------------------------------------------------------------------------------

async def test_plan_runs_through_the_runner_in_order_and_speaks_one_line() -> None:
    planner = FakePlanner(PIZZA)
    cb.install(cb.ChatBrain(generate_fn=planner))
    d, seen = FakeDaemon(), []
    res = await am.run(d, "find a good pizza place nearby and open it in maps", runner=runner_from({}, seen))
    assert seen == ["open google chrome", "search for best pizza near me on google maps", "click on the first result"]
    assert res is not None and res["status"] == "ok" and res["agent"]["model_calls"] == 1
    # the plan's SAY ("Here's a top pizza place") is never trusted: the line is built from the steps that ran
    assert d.spoken == [("I opened google chrome, searched for best pizza near me on google maps and clicked on the "
                         "first result.")]
    assert d.statuses[0] == "thinking" and d.statuses[-1] == "idle"
    assert d.traces[-1][1]["agent_mode"]["plan"] == seen
    assert not am.is_running()


async def test_failure_replans_once_with_results_then_stops() -> None:
    planner = FakePlanner(PIZZA, replan="STEP: open maps.google.com\nSAY: Opened Maps instead.")
    cb.install(cb.ChatBrain(generate_fn=planner))
    d, seen = FakeDaemon(), []
    fail = {"status": "error", "spoken_ack": "Hmm, I couldn't find that."}
    res = await am.run(d, "find a good pizza place nearby", runner=runner_from(
        {"search for best pizza near me on google maps": fail}, seen))
    assert seen == ["open google chrome", "search for best pizza near me on google maps", "open maps.google.com"]
    results_msg = planner.calls[1][-1]["content"]
    assert "- open google chrome: ok" in results_msg and "FAILED - Hmm, I couldn't find that." in results_msg
    assert res["agent"]["replanned"] and res["agent"]["model_calls"] == 2
    assert d.spoken == ["The search didn't work, so I opened maps.google.com instead."]

    # a second failure after the one re-plan ends it honestly, no third model call
    planner2 = FakePlanner(PIZZA, replan="STEP: open maps.google.com\nSAY: Opened Maps instead.")
    cb.install(cb.ChatBrain(generate_fn=planner2))
    d2, seen2 = FakeDaemon(), []
    res2 = await am.run(d2, "find a good pizza place nearby", runner=runner_from(
        {"open google chrome": fail, "open maps.google.com": fail}, seen2))
    assert seen2 == ["open google chrome", "open maps.google.com"]
    assert res2["status"] == "failed" and len(planner2.calls) == 2
    assert d2.spoken == ["Opening google chrome didn't work."]  # the FIRST failed step, in plain words


async def test_caps_steps_and_time() -> None:
    planner = FakePlanner("\n".join(f"STEP: s{i}" for i in range(9)) + "\nSAY: ok")
    cb.install(cb.ChatBrain(generate_fn=planner))
    seen: list[str] = []
    await am.run(FakeDaemon(), "help me with nine things", runner=runner_from({}, seen))
    assert len(seen) == am.MAX_STEPS

    # re-plan may only fill up to MAX_STEPS in total
    planner = FakePlanner("STEP: a\nSTEP: b\nSTEP: c\nSTEP: d",
                          replan="\n".join(f"STEP: r{i}" for i in range(5)) + "\nSAY: x")
    cb.install(cb.ChatBrain(generate_fn=planner))
    seen = []
    await am.run(FakeDaemon(), "help me", runner=runner_from({"d": {"status": "error"}}, seen))
    assert seen == ["a", "b", "c", "d", "r0"]

    # 20 s budget: a fake clock jumps 15 s per step, so only two steps run
    now = [0.0]

    def clock() -> float:
        return now[0]

    async def slow(cmd: str) -> dict:
        seen2.append(cmd)
        now[0] += 15.0
        return {"status": "ok"}

    seen2: list[str] = []
    cb.install(cb.ChatBrain(generate_fn=FakePlanner(PIZZA)))
    res = await am.run(FakeDaemon(), "help me", runner=slow, clock=clock)
    assert len(seen2) == 2 and res["status"] == "capped"


async def test_stop_aborts_between_steps() -> None:
    cb.install(cb.ChatBrain(generate_fn=FakePlanner(PIZZA)))
    lane = SimpleNamespace(aborted=0)
    lane.abort = lambda: setattr(lane, "aborted", lane.aborted + 1)
    seen: list[str] = []

    async def run(cmd: str) -> dict:
        seen.append(cmd)
        assert am.try_abort("open slack", lane) is None  # only stop words abort
        assert am.try_abort("stop", lane)["status"] == "aborted"
        return {"status": "ok"}

    d = FakeDaemon()
    res = await am.run(d, "find a good pizza place nearby", runner=run)
    assert seen == ["open google chrome"] and res["status"] == "aborted" and lane.aborted == 1
    assert d.spoken == ["Okay, stopped."]
    assert am.try_abort("stop") is None  # nothing running any more


async def test_confirm_step_stops_and_stays_quiet() -> None:
    cb.install(cb.ChatBrain(generate_fn=FakePlanner(PIZZA)))
    seen: list[str] = []
    d = FakeDaemon()
    res = await am.run(d, "help me", runner=runner_from(
        {"open google chrome": {"status": "confirm_required", "spoken_ack": "Send it?"}}, seen))
    assert seen == ["open google chrome"] and res["status"] == "confirm_required" and d.spoken == []


async def test_no_plan_or_not_ready_returns_none() -> None:
    assert await am.run(FakeDaemon(), "help me", runner=runner_from({}, [])) is None  # no brain

    def slow(messages, deadline, cancel):
        cancel.wait(10)
        return ""

    brain = cb.ChatBrain(generate_fn=slow)
    cb.install(brain)
    am.PLAN_TIMEOUT_S, old = 0.2, am.PLAN_TIMEOUT_S
    try:
        assert await am.run(FakeDaemon(), "help me", runner=runner_from({}, [])) is None
    finally:
        am.PLAN_TIMEOUT_S = old
    assert not am.is_running()


async def test_escalate_only_outside_a_plan_and_never_for_chat() -> None:
    planner = FakePlanner("STEP: open maps\nSAY: Opened Maps.")
    cb.install(cb.ChatBrain(generate_fn=planner))
    seen: list[str] = []
    assert await am.escalate(FakeDaemon(), "why is the sky blue", reason="failed", runner=runner_from({}, seen)) is None
    am._STATE.running = True
    assert await am.escalate(FakeDaemon(), "show me maps", reason="failed", runner=runner_from({}, seen)) is None
    am._STATE.running = False
    res = await am.escalate(FakeDaemon(), "show me maps", reason="blocked", runner=runner_from({}, seen))
    assert res["agent"]["reason"] == "blocked" and seen == ["open maps"]


# -- daemon integration -----------------------------------------------------------------------------------------------

def _daemon(tmp_path: Path, short_dir: str, brain: Any, exec_fn: Any):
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

    telemetry = TelemetryStore(db_path=tmp_path / "tel.sqlite3")
    voice = Voice()
    d = BipDaemon(socket_path=Path(short_dir) / "ui.sock", telemetry=telemetry,
                  episodic=EpisodicContext(tmp_path / "ep.json"), brain=brain, tool_executor=exec_fn,
                  voice_out=voice, offline=True)
    return d, voice, telemetry


class StubBrain:
    def __init__(self, calls_for: dict[str, list]) -> None:
        self.calls_for = calls_for
        self.commands: list[str] = []

    def begin_speculative_prefill(self, *_a: Any) -> float:
        return 0.0

    def generate_tool_calls(self, command_text: str, window_id: Any, **_kw: Any) -> Any:
        from core.mlx_brain import GenerationResult

        self.commands.append(command_text)
        return GenerationResult(tool_calls=list(self.calls_for.get(command_text, [])), llm_ms=5.0)


async def test_daemon_normal_command_makes_zero_smart_calls_and_failure_escalates(tmp_path) -> None:
    from core.mlx_brain import ParsedToolCall

    planner = FakePlanner("STEP: open maps\nSAY: Opened Maps for you.")
    cb.install(cb.ChatBrain(generate_fn=planner))
    open_app = [ParsedToolCall(name="open_app", arguments={"app": "Maps"})]
    brain = StubBrain({"bring up maps": open_app, "open maps": open_app,
                       "show me the map thing": [ParsedToolCall(name="do_magic", arguments={})]})
    executed: list[str] = []

    async def ok_exec(tool: str, args: dict[str, Any]) -> dict[str, Any]:
        executed.append(tool)
        return {"ok": True, "detail": f"ok:{tool}", "bytes_uploaded": 0}

    with tempfile.TemporaryDirectory(dir="/tmp", prefix="bip_agent_") as short_dir:
        d, voice, tel = _daemon(tmp_path, short_dir, brain, ok_exec)
        await d.start()
        try:
            await d.run_text_turn("bring up maps")
            assert planner.calls == []  # a plain command that worked: 0 smart-model calls
            res = await d.run_text_turn("show me the map thing")  # 2B emits an unsupported tool -> escalate once
            assert res.get("agent", {}).get("reason") == "failed", res
            assert len(planner.calls) == 1 and "open maps" in brain.commands
            assert voice.spoken[-1] == "I opened maps."
            res = await d.run_text_turn("find a good pizza place nearby and open it in maps")  # trigger 1
            assert res.get("agent", {}).get("reason") == "request"
            assert not am.is_running()
        finally:
            await d.stop()
            tel.close()


async def test_daemon_stop_aborts_a_running_plan(tmp_path) -> None:
    cb.install(cb.ChatBrain(generate_fn=FakePlanner("STEP: open maps\nSTEP: open notes\nSTEP: open music\nSAY: ok")))
    from core.mlx_brain import ParsedToolCall

    brain = StubBrain({c: [ParsedToolCall(name="open_app", arguments={"app": c.split()[-1]})]
                       for c in ("open maps", "open notes", "open music")})
    gate = asyncio.Event()

    async def exec_fn(tool: str, args: dict[str, Any]) -> dict[str, Any]:
        gate.set()
        await asyncio.sleep(0.2)
        return {"ok": True, "detail": "ok", "bytes_uploaded": 0}

    with tempfile.TemporaryDirectory(dir="/tmp", prefix="bip_agent2_") as short_dir:
        d, _voice, tel = _daemon(tmp_path, short_dir, brain, exec_fn)
        await d.start()
        try:
            task = asyncio.create_task(d.run_text_turn("help me open my apps"))
            await asyncio.wait_for(gate.wait(), 5)
            stop = await d.run_text_turn("stop")
            assert stop["status"] == "aborted"
            res = await asyncio.wait_for(task, 5)
            assert res["status"] == "aborted" and len(res["agent"]["steps"]) == 1
        finally:
            await d.stop()
            tel.close()


# -- the final line comes from the step results, never from the plan's SAY ---------------------------------------

@pytest.mark.parametrize(("outcomes", "status", "say", "expected"), [
    ([("open Maps", True), ("search for pizza near me", False)], "failed", "Found pizza!",
     "I opened Maps, but the search didn't work."),
    ([("open System Settings", True), ("click on Accessibility", True), ("toggle Dark Mode on", False)], "failed",
     "Dark Mode is now enabled.", "I clicked on Accessibility, but toggling Dark Mode on didn't work."),
    ([("open System Settings", True), ("click on Appearance", True)], "ok", "Dark Mode is now enabled.",
     "I opened System Settings and clicked on Appearance."),
    ([("frobnicate the widget", True)], "ok", "Widget frobnicated!", "Done!"),
    ([("open Safari", True)] * 2 + [("click on the first result", True)] * 3, "ok", "",
     ("I opened Safari, opened Safari, clicked on the first result, clicked on the first result and clicked on the "
      "first result.")),
    ([("open Safari", True), ("open Notes", True)], "capped", "All set!", "I got through 2 steps, then ran out of time."),
    ([], "ok", "Dark mode is a system-wide setting.", "I can't do that one yet."),
    ([], "ok", "I can't send faxes from here.", "I can't send faxes from here."),
    ([("type hello", False)], "failed", "", "The typing didn't work."),
])
def test_final_line_is_built_only_from_step_results(outcomes, status, say, expected) -> None:
    outs = [am.StepOutcome(cmd, ok, "ok" if ok else "error") for cmd, ok in outcomes]
    line = am._final_line(status, outs, say, [c for c, _ in outcomes])
    assert line == expected
    assert len(line.split()) <= am.FINAL_MAX_WORDS
    if say and say != expected:
        assert say not in line


def test_final_line_word_cap_falls_back() -> None:
    long = "open " + " ".join(["thing"] * 30)
    assert am._final_line("ok", [am.StepOutcome(long, True, "ok")], "", [long]) == "Done!"
    line = am._final_line("failed", [am.StepOutcome("open x", True, "ok"), am.StepOutcome("click " + "y " * 30, False,
                                                                                         "error")], "", [])
    assert line == "I opened x, but the click didn't work."
    line = am._final_line("failed", [am.StepOutcome("open x", True, "ok"), am.StepOutcome(long, False, "error")], "", [])
    assert line == "Opening it didn't work."
