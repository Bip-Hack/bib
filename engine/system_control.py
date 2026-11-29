"""Truthful system control: Wi-Fi, Bluetooth, dark mode, Do Not Disturb, volume and timers.

A request such as "just turn off the Wi-Fi" must never reach the chat model, which once answered
"Wi-Fi's off" while Wi-Fi stayed on. This lane parses those requests deterministically into calls
of the Bip 21-tool schema (`bip/core/tools_schema.py`), passes each call through the Bip
deterministic firewall (`bip/core/security.py`), executes it with BipNative over `native.sock`,
then reads the real system state back and reports only what is true.

Follow-ups such as "it's still on" re-check the last change and retry it once.
"""

from __future__ import annotations

import asyncio
import importlib
import json
import os
import re
import shutil
import sys
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable

try:
    from .persona import render_tool_chain_speech, spicy_failure
except ImportError:
    from persona import render_tool_chain_speech, spicy_failure

BIP_ROOT = Path(__file__).resolve().parent.parent / "bip"
DEFAULT_NATIVE_SOCKET = Path.home() / "Library" / "Caches" / "Bip" / "native.sock"

VERIFY_TIMEOUT_SEC = 2.5
VERIFY_POLL_SEC = 0.15
FOLLOWUP_WINDOW_SEC = 180.0

# Settings whose on/off state can be read back. Others are reported as "sent, not verifiable".
_SETTING_LABELS = {
    "wifi": "Wi-Fi",
    "bluetooth": "Bluetooth",
    "dark_mode": "Dark mode",
    "dnd": "Do Not Disturb",
    "night_shift": "Night Shift",
}

_SETTING_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("wifi", re.compile(r"\b(?:wi-?\s?fi|wlan|wireless|internet)\b", re.IGNORECASE)),
    ("bluetooth", re.compile(r"\bblue\s?tooth\b", re.IGNORECASE)),
    ("dark_mode", re.compile(r"\b(?:dark\s*mode|dunkelmodus|dark\s+theme)\b", re.IGNORECASE)),
    ("light_mode", re.compile(r"\b(?:light\s*mode|hellmodus|light\s+theme)\b", re.IGNORECASE)),
    ("dnd", re.compile(r"\b(?:do\s+not\s+disturb|dnd|nicht\s+stören)\b", re.IGNORECASE)),
    ("night_shift", re.compile(r"\bnight\s*shift\b", re.IGNORECASE)),
)

_OFF_RE = re.compile(
    r"\b(?:off|disable|deactivate|disconnect|stop|kill|aus(?:schalten|machen)?|deaktivier\w*)\b", re.IGNORECASE
)
_ON_RE = re.compile(
    r"\b(?:on|enable|activate|connect|start|anschalten|anmachen|einschalten|aktivier\w*)\b", re.IGNORECASE
)
_TOGGLE_RE = re.compile(r"\b(?:toggle|flip|switch)\b(?!\s+(?:on|off|to)\b)", re.IGNORECASE)
_STATE_QUESTION_RE = re.compile(
    r"^\s*(?:is|are|ist)\s+(?:the\s+|my\s+)?(?P<what>.+?)\s+(?:on|off|enabled|disabled|an|aus)\s*\??\s*$"
    r"|^\s*(?:what(?:'s| is)\s+(?:the\s+)?(?:volume|state\s+of\s+.+))\s*\??\s*$",
    re.IGNORECASE,
)
_FOLLOWUP_RE = re.compile(
    r"^\s*(?:(?:no|nope|hm+|but|bro|dude|ugh)[,.!\s]+)*"
    r"(?:(?:it'?s|it\s+is|that'?s|its|wi-?fi\s+is|bluetooth\s+is|dark\s+mode\s+is)\s+(?:still\s+)?(?:on|off|there|enabled|not\s+(?:off|on))"
    r"|still\s+(?:on|off|there)"
    r"|(?:it\s+)?(?:did\s*n[o']?t|does\s*n[o']?t|did\s+not)\s+work"
    r"|nothing\s+(?:happened|changed)"
    r"|(?:it'?s\s+)?not\s+working"
    r"|try\s+again)\b",
    re.IGNORECASE,
)
_QUESTION_LEAD_RE = re.compile(r"^\s*(?:how|why|what|when|where|who|should|explain|tell me about|is|are|does|do(?!\s+not\s+disturb)|did|was|were|wie|warum|was)\b", re.IGNORECASE)

_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
_UNITS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9}
_TEENS = {"zero": 0, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
          "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19, "hundred": 100, "a hundred": 100,
          "one hundred": 100, "max": 100, "full": 100}
_NUM_WORD = (
    r"(?:\d{1,3}|(?:a\s+|one\s+)?hundred|max|full|zero|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|"
    r"seventeen|eighteen|nineteen|(?:twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)(?:[\s-]+(?:one|two|three|"
    r"four|five|six|seven|eight|nine))?|one|two|three|four|five|six|seven|eight|nine)"
)
_VOLUME_SET_RE = re.compile(
    rf"\b(?:volume|lautstärke|sound)\s*(?:to|at|auf|=)?\s*({_NUM_WORD})\s*(?:%|percent|prozent)?(?!\w)",
    re.IGNORECASE,
)
_MUTE_RE = re.compile(r"^\s*(?:please\s+)?(?:mute|stumm)(?:\s+(?:it|the\s+(?:sound|volume|mac)|audio|sound))?\s*[.!]?\s*$", re.IGNORECASE)
_UNMUTE_RE = re.compile(r"^\s*(?:please\s+)?unmute(?:\s+(?:it|the\s+(?:sound|volume|mac)|audio|sound))?\s*[.!]?\s*$", re.IGNORECASE)

_NUMBER_WORDS = {
    "a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "fifteen": 15, "twenty": 20, "twenty-five": 25, "thirty": 30, "forty": 40,
    "forty-five": 45, "fifty": 50, "sixty": 60, "ninety": 90, "half": 0,
}
_TIMER_RE = re.compile(
    r"\b(?P<n>\d{1,3}|a|an|one|two|three|four|five|six|seven|eight|nine|ten|fifteen|twenty|twenty-five|thirty|"
    r"forty|forty-five|fifty|sixty|ninety)[\s-]+(?P<unit>sec(?:ond)?s?|min(?:ute)?s?|h(?:ou)?rs?|hours?)\b"
    r"(?=.*\b(?:timer|countdown|alarm)\b)"
    r"|\b(?:timer|countdown)\s+(?:for\s+)?(?P<n2>\d{1,3}|a|an|one|two|three|four|five|six|seven|eight|nine|ten|"
    r"fifteen|twenty|twenty-five|thirty|forty|forty-five|fifty|sixty|ninety)[\s-]+(?P<unit2>sec(?:ond)?s?|min(?:ute)?s?|h(?:ou)?rs?|hours?)\b",
    re.IGNORECASE,
)
_SEGMENT_SPLIT_RE = re.compile(r"\s*(?:,|;|\band then\b|\bthen\b|\band\b|\bund\b|\bdann\b)\s*", re.IGNORECASE)


@dataclass(frozen=True)
class ToolCall:
    tool: str
    args: dict[str, Any]


@dataclass
class StepOutcome:
    call: ToolCall
    executed: bool
    verified: bool | None
    observed: Any = None
    error: str | None = None
    ms: float = 0.0
    blocked_reason: str | None = None

    @property
    def truthful_ok(self) -> bool:
        """Executed and, where the state can be read back, confirmed by the real system."""
        return self.executed and self.verified is not False


@dataclass
class SystemControlOutcome:
    handled: bool
    speech: str
    steps: list[StepOutcome] = field(default_factory=list)
    kind: str = "action"  # action | state_query | followup | unavailable
    total_ms: float = 0.0

    @property
    def executed(self) -> bool:
        return any(step.executed for step in self.steps)

    @property
    def ok(self) -> bool:
        return bool(self.steps) and all(step.truthful_ok for step in self.steps)


def _number(word: str) -> int:
    """'25' / 'twenty-five' / 'twenty five' / 'a hundred' -> int (0 when unknown)."""
    clean = re.sub(r"[\s-]+", " ", word.strip().lower())
    if clean.isdigit():
        return int(clean)
    if clean in _TEENS:
        return _TEENS[clean]
    if clean in _NUMBER_WORDS:
        return _NUMBER_WORDS[clean]
    parts = clean.split(" ")
    if parts and parts[0] in _TENS:
        return _TENS[parts[0]] + (_UNITS.get(parts[1], 0) if len(parts) > 1 else 0)
    return _UNITS.get(clean, 0)


def _desired_state(segment: str) -> str:
    if _OFF_RE.search(segment):
        return "off"
    if _ON_RE.search(segment):
        return "on"
    if _TOGGLE_RE.search(segment):
        return "toggle"
    return ""


def _parse_segment(segment: str) -> ToolCall | None:
    text = segment.strip()
    if not text:
        return None
    for setting, pattern in _SETTING_PATTERNS:
        if not pattern.search(text):
            continue
        state = _desired_state(pattern.sub(" ", text))
        if setting == "light_mode":
            return ToolCall("system_toggle", {"setting": "dark_mode", "state": "off" if state != "off" else "on"})
        if setting == "dark_mode" and not state:
            state = "on"  # "dark mode" on its own is a request to turn it on
        if not state:
            return None
        return ToolCall("system_toggle", {"setting": setting, "state": state})
    if _MUTE_RE.match(text):
        return ToolCall("set_volume", {"muted": True})
    if _UNMUTE_RE.match(text):
        return ToolCall("set_volume", {"muted": False})
    volume = _VOLUME_SET_RE.search(text)
    if volume:
        return ToolCall("set_volume", {"level": max(0, min(100, _number(volume.group(1))))})
    timer = _TIMER_RE.search(text)
    if timer:
        amount = _number(timer.group("n") or timer.group("n2") or "")
        unit = (timer.group("unit") or timer.group("unit2") or "").lower()
        factor = 1 if unit.startswith("s") else 3600 if unit.startswith("h") else 60
        if amount > 0:
            return ToolCall("start_timer", {"duration_sec": amount * factor})
    return None


def parse_system_command(prompt: str) -> list[ToolCall]:
    """Every segment must be a system command; otherwise the whole prompt belongs to another lane."""
    text = (prompt or "").strip()
    if not text or _QUESTION_LEAD_RE.match(text) or _STATE_QUESTION_RE.match(text):
        return []
    segments = [seg for seg in _SEGMENT_SPLIT_RE.split(text) if seg and seg.strip()]
    calls: list[ToolCall] = []
    for segment in segments:
        call = _parse_segment(segment)
        if call is None:
            # "turn off the wifi and the bluetooth": a bare noun inherits the previous segment's state
            if calls and calls[-1].tool == "system_toggle":
                for setting, pattern in _SETTING_PATTERNS:
                    if setting != "light_mode" and pattern.search(segment):
                        call = ToolCall("system_toggle", {"setting": setting, "state": calls[-1].args["state"]})
                        break
            if call is None:
                return []
        calls.append(call)
    return calls


def parse_state_question(prompt: str) -> list[str]:
    """`is wifi on?` -> ["wifi"]; empty when the prompt is not a state question about a known setting."""
    text = (prompt or "").strip()
    if not _STATE_QUESTION_RE.match(text):
        return []
    found = [setting for setting, pattern in _SETTING_PATTERNS if setting != "light_mode" and pattern.search(text)]
    if not found and re.search(r"\bvolume\b", text, re.IGNORECASE):
        found = ["volume"]
    return found


def is_followup(prompt: str) -> bool:
    return bool(_FOLLOWUP_RE.match(prompt or ""))


def is_system_control_request(prompt: str) -> bool:
    """Cheap check used by intent classification: this turn must act (or read state), never chat."""
    return bool(parse_system_command(prompt) or parse_state_question(prompt))


# ---------------------------------------------------------------------------
# State read-back (the source of truth for what BIP says)
# ---------------------------------------------------------------------------

Runner = Callable[[list[str]], Awaitable[tuple[int, str]]]


async def _run(cmd: list[str], timeout: float = 2.0) -> tuple[int, str]:
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT
        )
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        return proc.returncode or 0, out.decode("utf-8", errors="replace").strip()
    except (OSError, asyncio.TimeoutError) as exc:
        return 127, str(exc)


class SystemStateReader:
    """Reads real macOS state with stock tools: networksetup, defaults, blueutil, osascript."""

    def __init__(self, runner: Runner | None = None) -> None:
        self._run = runner or _run
        self._wifi_device: str | None = None

    async def wifi_device(self) -> str | None:
        if self._wifi_device:
            return self._wifi_device
        code, out = await self._run(["/usr/sbin/networksetup", "-listallhardwareports"])
        if code != 0:
            return None
        match = re.search(r"Hardware Port:\s*(?:Wi-Fi|AirPort)\s*\nDevice:\s*(\S+)", out)
        self._wifi_device = match.group(1) if match else None
        return self._wifi_device

    async def read(self, setting: str) -> Any:
        """True/False for on/off settings, an int for volume, None when the state cannot be read."""
        if setting == "wifi":
            device = await self.wifi_device()
            if not device:
                return None
            code, out = await self._run(["/usr/sbin/networksetup", "-getairportpower", device])
            if code != 0:
                return None
            return out.rstrip().lower().endswith(": on")
        if setting == "dark_mode":
            code, out = await self._run(["/usr/bin/defaults", "read", "-g", "AppleInterfaceStyle"])
            return code == 0 and out.strip().lower() == "dark"
        if setting == "bluetooth":
            blueutil = shutil.which("blueutil") or next(
                (p for p in ("/opt/homebrew/bin/blueutil", "/usr/local/bin/blueutil") if Path(p).exists()), None
            )
            if not blueutil:
                return None
            code, out = await self._run([blueutil, "-p"])
            return None if code != 0 else out.strip() == "1"
        if setting in {"volume", "muted"}:
            code, out = await self._run(["/usr/bin/osascript", "-e", "get volume settings"])
            if code != 0:
                return None
            level = re.search(r"output volume:(\d+)", out)
            muted = re.search(r"output muted:(true|false)", out)
            if setting == "muted":
                return None if muted is None else muted.group(1) == "true"
            return None if level is None else int(level.group(1))
        return None


# ---------------------------------------------------------------------------
# Firewall + native execution (Bip harness)
# ---------------------------------------------------------------------------


def load_bip_firewall() -> Any | None:
    """The Bip deterministic firewall (stdlib-only module) from the imported `bip/` tree."""
    root = str(BIP_ROOT)
    if not (BIP_ROOT / "core" / "security.py").is_file():
        return None
    if root not in sys.path:
        sys.path.append(root)
    try:
        security = importlib.import_module("core.security")
    except Exception as exc:  # noqa: BLE001 - a broken import must disable execution, not crash the engine
        print(f"[bip-firewall] unavailable: {exc}")
        return None
    return security.SecurityFirewall()


class NativeToolClient:
    """One-shot JSON-RPC to BipNative's `execute_tool` over `native.sock`."""

    def __init__(self, socket_path: Path | str | None = None, timeout_sec: float = 6.0) -> None:
        self.socket_path = Path(socket_path or os.environ.get("BIP_NATIVE_SOCK") or DEFAULT_NATIVE_SOCKET)
        self.timeout_sec = timeout_sec

    def available(self) -> bool:
        return self.socket_path.exists()

    async def execute(self, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        return await self.call("execute_tool", {"tool": tool, "args": args})

    async def call(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        """One JSON-RPC request (`execute_tool`, `snapshot`, ...); the result dict or {"ok": False, "error"}."""
        req_id = f"rpc_{uuid.uuid4().hex[:10]}"
        envelope = {"id": req_id, "method": method, "params": params}
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_unix_connection(str(self.socket_path), limit=4 * 1024 * 1024), timeout=1.0
            )
        except (OSError, asyncio.TimeoutError) as exc:
            return {"ok": False, "error": f"BipNative unreachable: {exc}"}
        try:
            writer.write((json.dumps(envelope, separators=(",", ":")) + "\n").encode("utf-8"))
            await writer.drain()
            deadline = time.monotonic() + self.timeout_sec
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return {"ok": False, "error": "BipNative timed out"}
                line = await asyncio.wait_for(reader.readline(), timeout=remaining)
                if not line:
                    return {"ok": False, "error": "BipNative closed the socket"}
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(msg, dict) and (msg.get("id") == req_id or (msg.get("id") is None and "ok" in msg)):
                    if not msg.get("ok", False):
                        return {"ok": False, "error": str(msg.get("error") or "BipNative error")}
                    result = msg.get("result")
                    return result if isinstance(result, dict) else {"ok": True}
        except (OSError, asyncio.TimeoutError, ConnectionError) as exc:
            return {"ok": False, "error": f"BipNative failed: {exc}"}
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except (OSError, ConnectionError):
                pass


# ---------------------------------------------------------------------------
# Lane
# ---------------------------------------------------------------------------


def _expected(call: ToolCall, before: Any) -> tuple[str, Any] | None:
    """(setting to read back, expected value) for a call, or None when it cannot be verified."""
    if call.tool == "system_toggle":
        setting = str(call.args.get("setting"))
        if setting not in {"wifi", "bluetooth", "dark_mode"}:
            return None
        state = str(call.args.get("state"))
        if state == "toggle":
            return (setting, None if before is None else not before)
        return (setting, state == "on")
    if call.tool == "set_volume":
        if "muted" in call.args:
            return ("muted", bool(call.args["muted"]))
        return ("volume", int(call.args.get("level", 0)))
    return None


def _matches(setting: str, observed: Any, wanted: Any) -> bool:
    if observed is None:
        return False
    if setting == "volume":
        # macOS stores output volume in 1/16 steps, so 25 reads back as 25 +/- 1.
        return abs(int(observed) - int(wanted)) <= 2
    return observed == wanted


def _state_word(setting: str, value: Any) -> str:
    if setting == "volume":
        return f"at {value}"
    return "on" if value else "off"


def _label(setting: str) -> str:
    return _SETTING_LABELS.get(setting, "Volume" if setting in {"volume", "muted"} else setting.replace("_", " "))


class SystemControl:
    def __init__(
        self,
        *,
        native: NativeToolClient | None = None,
        reader: SystemStateReader | None = None,
        firewall: Any | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        # Windows: act through bip_windows unless a BipNative socket is pinned (tests pin a dead one).
        if sys.platform == "win32" and (native is None or reader is None) and not os.environ.get("BIP_NATIVE_SOCK"):
            try:
                from .bip_windows import WindowsNativeClient, WindowsStateReader
            except ImportError:
                from bip_windows import WindowsNativeClient, WindowsStateReader
            native = native or WindowsNativeClient()
            reader = reader or WindowsStateReader()
        self.native = native or NativeToolClient()
        self.reader = reader or SystemStateReader()
        self._firewall = firewall
        self._firewall_loaded = firewall is not None
        self._clock = clock
        self._sleep = sleep
        self.last_calls: list[ToolCall] = []
        self.last_ts: float = 0.0

    @property
    def firewall(self) -> Any | None:
        if not self._firewall_loaded:
            self._firewall = load_bip_firewall()
            self._firewall_loaded = True
        return self._firewall

    def owns(self, prompt: str) -> bool:
        if parse_system_command(prompt) or parse_state_question(prompt):
            return True
        return is_followup(prompt) and bool(self.last_calls) and self._clock() - self.last_ts <= FOLLOWUP_WINDOW_SEC

    async def handle(self, prompt: str, *, spicy: bool = True) -> SystemControlOutcome | None:
        started = time.perf_counter()
        calls = parse_system_command(prompt)
        if calls:
            outcome = await self._run_calls(calls, spicy=spicy)
        elif parse_state_question(prompt):
            outcome = await self._answer_state(parse_state_question(prompt))
        elif is_followup(prompt) and self.last_calls and self._clock() - self.last_ts <= FOLLOWUP_WINDOW_SEC:
            outcome = await self._recheck_and_retry(spicy=spicy)
        else:
            return None
        outcome.total_ms = round((time.perf_counter() - started) * 1000.0, 2)
        return outcome

    async def _answer_state(self, settings: list[str]) -> SystemControlOutcome:
        parts: list[str] = []
        for setting in settings:
            value = await self.reader.read(setting)
            if value is None:
                parts.append(f"I can't read {_label(setting)} on this Mac.")
            else:
                parts.append(f"{_label(setting)} is {_state_word(setting, value)} right now.")
        return SystemControlOutcome(handled=True, speech=" ".join(parts), kind="state_query")

    async def _recheck_and_retry(self, *, spicy: bool) -> SystemControlOutcome:
        """'It's still on': read the state again; retry the last change once if it really did not stick.

        Only settings with a readable state are retried: a timer must never start twice, and an
        unverifiable toggle could flip back.
        """
        retryable = [call for call in self.last_calls if _expected(call, None) is not None]
        if not retryable:
            return SystemControlOutcome(
                handled=True,
                kind="followup",
                speech=spicy_failure("I can't read that one back on this Mac, so tell me what to switch.", spicy_mode=spicy),
            )
        last_calls = self.last_calls
        outcome = await self._run_calls(retryable, spicy=spicy, retry=True)
        self.last_calls = last_calls
        outcome.kind = "followup"
        return outcome

    async def _run_calls(self, calls: list[ToolCall], *, spicy: bool, retry: bool = False) -> SystemControlOutcome:
        self.last_calls = list(calls)
        self.last_ts = self._clock()
        if not self.native.available():
            return SystemControlOutcome(
                handled=True,
                kind="unavailable",
                speech=spicy_failure("My Mac controls aren't running right now, so I didn't change anything.", spicy_mode=spicy),
            )
        firewall = self.firewall
        if firewall is None:
            return SystemControlOutcome(
                handled=True,
                kind="unavailable",
                speech=spicy_failure("My safety check isn't loaded, so I didn't change anything.", spicy_mode=spicy),
            )
        steps: list[StepOutcome] = []
        for call in calls:
            steps.append(await self._run_one(call, firewall, retry=retry))
        return SystemControlOutcome(handled=True, speech=self._speech(steps, spicy=spicy, retry=retry), steps=steps)

    async def _run_one(self, call: ToolCall, firewall: Any, *, retry: bool) -> StepOutcome:
        started = time.perf_counter()
        validation, decision = firewall.check_tool_call(call.tool, call.args, enforce_snapshot_refs=False)
        tier = str(getattr(getattr(decision, "tier", None), "value", getattr(decision, "tier", "")))
        if not getattr(validation, "ok", False) or tier.upper().startswith("BLOCK"):
            return StepOutcome(call, executed=False, verified=None, blocked_reason=str(decision.reason or "blocked"))
        if getattr(decision, "requires_confirmation", False):
            return StepOutcome(call, executed=False, verified=None, blocked_reason="needs confirmation")

        before_setting = _expected(call, None)
        before = await self.reader.read(before_setting[0]) if before_setting else None
        expectation = _expected(call, before)
        if retry and expectation is not None and expectation[1] is not None and before == expectation[1]:
            # Already in the requested state: report the truth, do not flip it again.
            return StepOutcome(call, executed=True, verified=True, observed=before,
                               ms=round((time.perf_counter() - started) * 1000.0, 2))

        result = await self.native.execute(call.tool, call.args)
        if not result.get("ok", False):
            return StepOutcome(call, executed=False, verified=None,
                               error=str(result.get("error") or result.get("detail") or "failed"),
                               ms=round((time.perf_counter() - started) * 1000.0, 2))
        if expectation is None or expectation[1] is None:
            return StepOutcome(call, executed=True, verified=None,
                               ms=round((time.perf_counter() - started) * 1000.0, 2))
        setting, wanted = expectation
        observed = await self._poll(setting, wanted)
        return StepOutcome(call, executed=True, verified=(observed == wanted) if observed is not None else None,
                           observed=observed, ms=round((time.perf_counter() - started) * 1000.0, 2))

    async def _poll(self, setting: str, wanted: Any) -> Any:
        """Read the state until it matches or the timeout passes; returns the last observation."""
        deadline = self._clock() + VERIFY_TIMEOUT_SEC
        observed = await self.reader.read(setting)
        while not _matches(setting, observed, wanted) and self._clock() < deadline:
            await self._sleep(VERIFY_POLL_SEC)
            observed = await self.reader.read(setting)
        return wanted if _matches(setting, observed, wanted) else observed

    def _speech(self, steps: list[StepOutcome], *, spicy: bool, retry: bool) -> str:
        # A toggle whose state cannot be read back is reported as sent, never as done.
        unverifiable = [s for s in steps if s.truthful_ok and s.verified is None and s.call.tool == "system_toggle"]
        confirmed = [s for s in steps if s.truthful_ok and s not in unverifiable]
        lines: list[str] = []
        if confirmed:
            done = render_tool_chain_speech([(s.call.tool, s.call.args) for s in confirmed], spicy_mode=spicy)
            lines.append(("Checked again: " if retry else "") + done)
        for step in unverifiable:
            lines.append(f"Sent the {_label(str(step.call.args.get('setting')))} switch, but I can't check it from here.")
        failures: list[str] = []
        for step in steps:
            if step.truthful_ok:
                continue
            setting = str(step.call.args.get("setting") or ("volume" if step.call.tool == "set_volume" else step.call.tool))
            name = _label(setting)
            if step.blocked_reason:
                failures.append(f"I didn't touch {name}: {step.blocked_reason}.")
            elif step.error:
                failures.append(f"I couldn't change {name}. {step.error.rstrip('.')}.")
            elif step.verified is False:
                failures.append(f"I tried, but {name} is still {_state_word(setting, step.observed)}. macOS didn't take it.")
        if failures:
            lines.append(spicy_failure(" ".join(failures), spicy_mode=spicy))
        return " ".join(line for line in lines if line).strip() or spicy_failure("I didn't change anything.", spicy_mode=spicy)
