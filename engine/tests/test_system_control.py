"""Truthful system control: BIP only says a setting changed after reading the real state back.

Regression for a live bug: "just turn off the Wi-Fi settings" went to the chat model, which replied
"Wi-Fi's off" while Wi-Fi stayed on, and "It's still on" only got more banter.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from intent import classify_turn  # noqa: E402
from persona import ChatHonestyGuard, claims_completed_action  # noqa: E402
from system_control import (  # noqa: E402
    SystemControl,
    SystemStateReader,
    ToolCall,
    is_followup,
    load_bip_firewall,
    parse_state_question,
    parse_system_command,
)


class FakeMac:
    """State the fake native executor changes and the fake reader reports."""

    def __init__(self, **state: Any) -> None:
        self.state: dict[str, Any] = {"wifi": True, "bluetooth": True, "dark_mode": False, "volume": 50, "muted": False}
        self.state.update(state)
        self.executed: list[tuple[str, dict[str, Any]]] = []
        self.ignore_changes = False  # macOS refusing the change (the live bug's failure mode)


class FakeNative:
    def __init__(self, mac: FakeMac, *, available: bool = True, error: str | None = None) -> None:
        self.mac = mac
        self._available = available
        self._error = error

    def available(self) -> bool:
        return self._available

    async def execute(self, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        self.mac.executed.append((tool, dict(args)))
        if self._error:
            return {"ok": False, "error": self._error}
        if not self.mac.ignore_changes:
            if tool == "system_toggle":
                setting, state = args["setting"], args["state"]
                if setting in self.mac.state:
                    self.mac.state[setting] = (not self.mac.state[setting]) if state == "toggle" else state == "on"
            elif tool == "set_volume":
                if "muted" in args:
                    self.mac.state["muted"] = bool(args["muted"])
                else:
                    self.mac.state["volume"] = int(args["level"])
        return {"ok": True, "tool": tool, "status": "ok", "detail": "fake"}


class FakeReader:
    def __init__(self, mac: FakeMac) -> None:
        self.mac = mac

    async def read(self, setting: str) -> Any:
        return self.mac.state.get(setting)


def _lane(mac: FakeMac, **native_kw: Any) -> SystemControl:
    clock = {"now": 1000.0}

    async def _no_sleep(_sec: float) -> None:
        clock["now"] += 0.5

    return SystemControl(
        native=FakeNative(mac, **native_kw),
        reader=FakeReader(mac),
        firewall=load_bip_firewall(),
        clock=lambda: clock["now"],
        sleep=_no_sleep,
    )


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


# --- parsing and routing -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("prompt", "calls"),
    [
        ("just turn off the Wi-Fi settings", [("system_toggle", {"setting": "wifi", "state": "off"})]),
        ("turn wifi off", [("system_toggle", {"setting": "wifi", "state": "off"})]),
        ("wlan ausschalten", [("system_toggle", {"setting": "wifi", "state": "off"})]),
        ("turn on bluetooth", [("system_toggle", {"setting": "bluetooth", "state": "on"})]),
        ("dark mode", [("system_toggle", {"setting": "dark_mode", "state": "on"})]),
        ("light mode", [("system_toggle", {"setting": "dark_mode", "state": "off"})]),
        ("do not disturb on", [("system_toggle", {"setting": "dnd", "state": "on"})]),
        ("volume 25", [("set_volume", {"level": 25})]),
        ("mute", [("set_volume", {"muted": True})]),
        ("five minute timer", [("start_timer", {"duration_sec": 300})]),
        (
            "dark mode, volume twenty-five, five minute timer",
            [
                ("system_toggle", {"setting": "dark_mode", "state": "on"}),
                ("set_volume", {"level": 25}),
                ("start_timer", {"duration_sec": 300}),
            ],
        ),
        (
            "turn off the wifi and bluetooth",
            [
                ("system_toggle", {"setting": "wifi", "state": "off"}),
                ("system_toggle", {"setting": "bluetooth", "state": "off"}),
            ],
        ),
    ],
)
def test_parses_system_commands_into_bip_tool_calls(prompt: str, calls: list[tuple[str, dict[str, Any]]]) -> None:
    assert parse_system_command(prompt) == [ToolCall(tool, args) for tool, args in calls]


@pytest.mark.parametrize(
    "prompt",
    ["how do I turn off wifi", "tell me a joke", "search the internet for cats", "open spotify", "is there an issue with wifi"],
)
def test_leaves_questions_and_other_commands_alone(prompt: str) -> None:
    assert parse_system_command(prompt) == []


def test_wifi_request_is_an_action_never_chat() -> None:
    intent = classify_turn("just turn off the Wi-Fi settings")
    assert intent.kind == "action"
    assert intent.reason == "system_control"
    assert classify_turn("is wifi on?").kind == "action"


def test_state_questions_and_followups_are_recognized() -> None:
    assert parse_state_question("is wifi on?") == ["wifi"]
    assert parse_state_question("Is bluetooth off") == ["bluetooth"]
    for text in ("It's still on", "it is still on.", "no, it's still on", "didn't work", "nothing happened"):
        assert is_followup(text), text
    assert not is_followup("tell me a joke")


# --- execution with read-back --------------------------------------------------------------------


def test_wifi_off_is_executed_verified_and_reported() -> None:
    mac = FakeMac(wifi=True)
    lane = _lane(mac)
    outcome = _run(lane.handle("just turn off the Wi-Fi settings", spicy=False))
    assert mac.executed == [("system_toggle", {"setting": "wifi", "state": "off"})]
    assert mac.state["wifi"] is False
    assert outcome.ok and outcome.steps[0].verified is True
    assert outcome.speech == "Wi-Fi off."


def test_wifi_that_stays_on_is_reported_as_still_on() -> None:
    mac = FakeMac(wifi=True)
    mac.ignore_changes = True
    outcome = _run(_lane(mac).handle("turn off the wifi", spicy=False))
    assert not outcome.ok
    assert outcome.steps[0].executed and outcome.steps[0].verified is False
    assert "still on" in outcome.speech
    assert not claims_completed_action(outcome.speech.replace("still on", ""))


def test_still_on_followup_rechecks_and_retries_once() -> None:
    mac = FakeMac(wifi=True)
    mac.ignore_changes = True
    lane = _lane(mac)
    _run(lane.handle("turn off the wifi", spicy=False))
    mac.ignore_changes = False  # the retry goes through
    assert lane.owns("It's still on")
    outcome = _run(lane.handle("It's still on", spicy=False))
    assert outcome.kind == "followup"
    assert mac.executed[-1] == ("system_toggle", {"setting": "wifi", "state": "off"})
    assert mac.state["wifi"] is False
    assert outcome.speech == "Checked again: Wi-Fi off."


def test_followup_when_already_done_does_not_flip_it_back() -> None:
    mac = FakeMac(wifi=True)
    lane = _lane(mac)
    _run(lane.handle("wifi off", spicy=False))
    count = len(mac.executed)
    outcome = _run(lane.handle("it's still on", spicy=False))
    assert len(mac.executed) == count
    assert mac.state["wifi"] is False
    assert outcome.speech == "Checked again: Wi-Fi off."


def test_followup_without_recent_change_is_not_owned() -> None:
    assert not _lane(FakeMac()).owns("it's still on")


def test_missing_native_executor_says_nothing_changed() -> None:
    mac = FakeMac(wifi=True)
    outcome = _run(_lane(mac, available=False).handle("turn off the wifi", spicy=False))
    assert outcome.kind == "unavailable"
    assert mac.executed == []
    assert "didn't change anything" in outcome.speech


def test_native_error_is_reported_plainly() -> None:
    mac = FakeMac(wifi=True)
    outcome = _run(_lane(mac, error="CoreWLAN setPower failed").handle("turn off the wifi", spicy=False))
    assert not outcome.executed
    assert outcome.speech.startswith("I couldn't change Wi-Fi.")


def test_demo_chain_runs_every_step_with_read_back() -> None:
    mac = FakeMac(dark_mode=False, volume=60)
    outcome = _run(_lane(mac).handle("dark mode, volume twenty-five, five minute timer", spicy=False))
    assert [tool for tool, _ in mac.executed] == ["system_toggle", "set_volume", "start_timer"]
    assert mac.state["dark_mode"] is True and mac.state["volume"] == 25
    assert outcome.ok
    assert outcome.speech == "Dark mode on. Volume at 25. 5 minute timer, running."


def test_unverifiable_toggle_is_reported_as_sent_not_done() -> None:
    outcome = _run(_lane(FakeMac()).handle("do not disturb on", spicy=False))
    assert outcome.steps[0].executed and outcome.steps[0].verified is None
    assert outcome.speech == "Sent the Do Not Disturb switch, but I can't check it from here."


def test_state_question_reads_real_state() -> None:
    outcome = _run(_lane(FakeMac(wifi=False)).handle("is wifi on?", spicy=False))
    assert outcome.kind == "state_query"
    assert outcome.speech == "Wi-Fi is off right now."


def test_reader_parses_networksetup_output() -> None:
    calls: list[list[str]] = []

    async def runner(cmd: list[str]) -> tuple[int, str]:
        calls.append(cmd)
        if cmd[1] == "-listallhardwareports":
            return 0, "Hardware Port: Ethernet\nDevice: en0\n\nHardware Port: Wi-Fi\nDevice: en1\nEthernet Address: x"
        return 0, "Wi-Fi Power (en1): Off"

    reader = SystemStateReader(runner=runner)
    assert asyncio.run(reader.read("wifi")) is False
    assert calls[-1] == ["/usr/sbin/networksetup", "-getairportpower", "en1"]


# --- chat honesty ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "sentence",
    [
        "Wi-Fi's off, your brain's still on.",
        "Done, Wi-Fi is now off.",
        "I've turned off the Wi-Fi for you.",
        "Just switched it off, chief.",
        "Bluetooth is disabled.",
        "Volume's up, enjoy.",
    ],
)
def test_chat_claims_of_completed_actions_are_caught(sentence: str) -> None:
    assert claims_completed_action(sentence)


@pytest.mark.parametrize(
    "sentence",
    ["That's on you, chief.", "Your brain's still on.", "Wi-Fi is a radio standard.", "Say turn Wi-Fi off and I'll do it."],
)
def test_ordinary_chat_is_left_alone(sentence: str) -> None:
    assert not claims_completed_action(sentence)


def test_honesty_guard_replaces_the_first_claim_and_drops_the_rest() -> None:
    guard = ChatHonestyGuard(spicy_mode=False)
    text = guard.filter_text("Wi-Fi's off. I've also muted the volume. Anything else?")
    assert text == "I didn't change anything. Say it as a command and I'll do it. Anything else?"


def test_followup_after_a_chain_never_restarts_the_timer() -> None:
    mac = FakeMac(dark_mode=False, volume=60)
    lane = _lane(mac)
    _run(lane.handle("dark mode, volume twenty-five, five minute timer", spicy=False))
    outcome = _run(lane.handle("it's still on", spicy=False))
    assert [tool for tool, _ in mac.executed].count("start_timer") == 1
    assert outcome.speech == "Checked again: Dark mode on. Volume at 25."
    assert len(lane.last_calls) == 3  # the remembered request stays whole for the next follow-up


def test_spicy_mode_keeps_the_facts_and_adds_bips_attitude() -> None:
    mac = FakeMac(wifi=True)
    done = _run(_lane(mac).handle("turn off the wifi", spicy=True))
    assert done.speech.startswith("Wi-Fi off. ")
    assert any(word in done.speech.lower() for word in ("damn", "hell"))
    mac.ignore_changes = True
    mac.state["wifi"] = True
    failed = _run(_lane(mac).handle("turn off the wifi", spicy=True))
    assert "Wi-Fi is still on" in failed.speech
    assert failed.speech.split(" ")[0] in {"Damn.", "Shit.", "Ugh,"}


@pytest.mark.parametrize(
    "sentence",
    [
        "Got it, I'll dump the messy notes into your inbox in a second.",
        "I'll open Notes for you.",
        "On it, boss.",
        "I will write that note right away.",
    ],
)
def test_chat_promises_count_as_claims(sentence: str) -> None:
    from persona import claims_completed_action

    assert claims_completed_action(sentence)


def test_honest_offer_lines_are_not_claims() -> None:
    from persona import HONEST_NO_ACTION_LINE_CLEAN, HONEST_NO_ACTION_LINE_SPICY, claims_completed_action

    assert not claims_completed_action(HONEST_NO_ACTION_LINE_CLEAN)
    assert not claims_completed_action(HONEST_NO_ACTION_LINE_SPICY)


@pytest.mark.parametrize(
    "sentence",
    ["Screenshot taken. Wallpaper set.", "Already did, you just didn't notice.", "Your note is saved."],
)
def test_past_tense_results_count_as_claims(sentence: str) -> None:
    from persona import claims_completed_action

    assert claims_completed_action(sentence)
