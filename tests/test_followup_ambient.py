"""v1.0.4 (10:54 stage P0): in the hands-free follow-up window (no wake word, no push-to-talk) Bip acts only on speech
that clearly addresses it; people talking near Bip are ignored silently: no tool, no speech, no escalation."""

from __future__ import annotations

from typing import Any

import pytest

from core import conversation as conv
from core.daemon import BipDaemon
from core.voice import FOLLOWUP_WINDOW_SEC, WakeWordEngine
from tests.test_conversation import CHAINS, FakeMac, make_lane, run, say

AMBIENT_LIVE = [
    "We'll be selling it as a grandma helper We also need the video We'll talk about it later",
    "of the training on these two apps. Yeah, also with the GLM.11? Yeah, that one",
    "I'm from the",
    "10.30.12-29 at 09.30.12.12-29 at 09.30.12.12-29 at",
    "Good job Good job my man",
    "so yeah we were thinking about the budget for the next quarter and then he said it was fine "
    "but I do not really know what the others think about it honestly it is a lot",
]
ADDRESSED = ["open slack", "make it bigger", "bip what time is it", "Beep, open Slack", "can you close the window please",
             "Yeah, can you close the window please", "what's the date today", "what's your name", "take a screenshot"]


@pytest.mark.parametrize("utt", AMBIENT_LIVE)
def test_live_ambient_samples_do_not_address_bip(utt: str) -> None:
    assert not conv.addresses_bip(utt)


@pytest.mark.parametrize("utt", ADDRESSED)
def test_commands_questions_and_bip_by_name_address_bip(utt: str) -> None:
    assert conv.addresses_bip(utt)


def test_short_reply_only_while_bip_waits() -> None:
    assert not conv.addresses_bip("yes")
    assert conv.addresses_bip("yes", awaiting_reply=True)
    assert conv.addresses_bip("the second one", awaiting_reply=True)
    assert not conv.addresses_bip("we will probably go with the second one after lunch I think", awaiting_reply=True)


def test_long_run_on_needs_bip_or_a_leading_command_verb() -> None:
    long_tail = " ".join(["word"] * 30)
    assert not conv.addresses_bip("can you believe " + long_tail)
    assert conv.addresses_bip("open notes and " + long_tail)
    assert conv.addresses_bip("bip " + long_tail)


def test_chain_a_rapid_followups_all_pass_the_gate_and_run() -> None:
    mac = FakeMac()
    lane, model, *_ = make_lane(mac)
    for step in CHAINS["CHAIN-A"]["steps"]:
        utt = step["utterance"]
        ok = conv.addresses_bip(utt, awaiting_reply=lane.awaiting_reply(),
                                parses=lambda t: bool(lane.plan(t)) and lane.plan(t)[0].action is not None)
        assert ok, utt
        assert run(say(lane, utt)) is not None
    assert model.texts == []


def test_lane_awaiting_reply_after_a_question() -> None:
    mac = FakeMac()
    lane, *_ = make_lane(mac)
    assert not lane.awaiting_reply()
    lane.note_spoken("For how long?")
    assert lane.awaiting_reply()


# ---- the daemon entry: hands-free transcripts are gated, wake word / push-to-talk are untouched


class _Wake:
    enabled = True
    always_listen = False

    def __init__(self) -> None:
        self.opened: list[float] = []

    def open_followup_window(self, sec: float) -> None:
        self.opened.append(sec)


class _Trace:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []

    def record(self, ev: str, payload: dict[str, Any]) -> None:
        self.events.append((ev, payload))


class _D:
    """Just what BipDaemon.handle_heard / _addresses_bip touch."""

    def __init__(self, *, pending: bool = False) -> None:
        self._pending_turn_meta = {"a1": {"tool": "quit_app"}} if pending else {}
        self._state = "idle"
        self.logs: list[str] = []
        self.trace = _Trace()
        self.wake_engine = _Wake()
        self.ran: list[str] = []
        self.statuses: list[str] = []
        mac = FakeMac()
        self.conversation, *_ = make_lane(mac)

    def _log(self, m: str) -> None:
        self.logs.append(m)

    async def _emit_status(self, state: str, **_k: Any) -> None:
        self.statuses.append(state)

    async def handle_utterance(self, text: str, *, stt_ms: float = 0.0) -> dict[str, Any]:
        self.ran.append(text)
        return {"status": "ok"}

    _addresses_bip = BipDaemon._addresses_bip
    handle_heard = BipDaemon.handle_heard


@pytest.mark.parametrize("utt", AMBIENT_LIVE)
def test_daemon_drops_ambient_followup_speech_silently(utt: str) -> None:
    d = _D()
    assert run(d.handle_heard(utt, stt_ms=150.0, source="hands_free", raw=utt)) is None
    assert d.ran == [] and any("[followup] ignored ambient speech" in m for m in d.logs)
    assert d.trace.events[-1][0] == "ambient"


@pytest.mark.parametrize("utt", AMBIENT_LIVE)
def test_wake_word_and_push_to_talk_turns_are_unchanged(utt: str) -> None:
    for source in ("wake", "ptt", "enter", "ipc"):
        d = _D()
        run(d.handle_heard(utt, source=source, raw=utt))
        assert d.ran == [utt]


@pytest.mark.parametrize("utt", ["open slack", "make it bigger"])
def test_daemon_runs_followup_commands(utt: str) -> None:
    d = _D()
    run(d.handle_heard(utt, source="hands_free", raw=utt))
    assert d.ran == [utt]


def test_daemon_runs_bip_by_name_with_the_raw_text_before_the_wake_strip() -> None:
    d = _D()
    run(d.handle_heard("what time is it", source="hands_free", raw="Bip, what time is it"))
    assert d.ran == ["what time is it"]


def test_daemon_yes_to_a_pending_confirm_runs_in_followup() -> None:
    d = _D(pending=True)
    run(d.handle_heard("yes", source="hands_free", raw="yes"))
    assert d.ran == ["yes"]
    d2 = _D()
    run(d2.handle_heard("yes", source="hands_free", raw="yes"))
    assert d2.ran == []


def test_followup_window_is_about_six_seconds() -> None:
    assert FOLLOWUP_WINDOW_SEC <= 6.0
    clock = [100.0]
    eng = WakeWordEngine(enabled=False, clock=lambda: clock[0])
    exp = eng.open_followup_window()
    assert exp - 100.0 == pytest.approx(FOLLOWUP_WINDOW_SEC)
