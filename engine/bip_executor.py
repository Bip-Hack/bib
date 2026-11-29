"""Bridge from the engine's `/api/command` to the imported Bip execution harness in `bip/`.

The Bip daemon (`bip/core/daemon.py`, by Andrii Boiko, https://github.com/B0yko/bip) owns the
21-tool schema, the deterministic firewall, the Distil Iter 5 2B MLX executor and the BipNative
native actions over `native.sock`. It runs as its own process in its own venv (`bip/.venv`, which
carries MLX, Silero VAD and Whisper MLX) and takes NDJSON commands on `ui.sock`.

This module sends one `text_command`, collects that turn's events, and hands back a summary that
the engine renders in the notch UI and speaks in BIP's own voice. The daemon runs with `--no-tts`,
so the only voice the user hears is ours.

End of turn: the daemon awaits each command of one connection in order, so a read-only
`query_telemetry` sent right after the `text_command` is answered only once the turn finished.
Its `telemetry_snapshot` reply is the end-of-turn marker; no timing guesses.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_CACHE_DIR = Path.home() / "Library" / "Caches" / "Bip"
DEFAULT_UI_SOCKET = DEFAULT_CACHE_DIR / "ui.sock"
DEFAULT_NATIVE_SOCKET = DEFAULT_CACHE_DIR / "native.sock"

# Turns that chain several tools ("dark mode, volume 25, five minute timer") run well under this.
DEFAULT_TURN_TIMEOUT_SEC = 25.0
_STREAM_LIMIT_BYTES = 4 * 1024 * 1024

EXECUTOR_MODES = ("auto", "bip", "plov")
# Shown in the notch UI and health: the action model is Andrii's Distil Iter 5 2B, not BIP's own 2B.
BIP_EXECUTOR_LABEL = "Bip Iter5 2B (MLX executor)"

# Tool calls that changed something on the Mac. `web_answer`/`find_files` only read.
_MUTATING_TOOLS = frozenset(
    {
        "open_app",
        "quit_app",
        "arrange_window",
        "set_volume",
        "system_toggle",
        "media_control",
        "open_file",
        "create_reminder",
        "create_event",
        "create_note",
        "start_timer",
        "open_url",
        "web_search",
        "click",
        "type_text",
        "press_keys",
        "scroll",
        "invoke_menu",
    }
)

# Commands the Bip harness executes better than the engine's Contract v2 loop: everything its
# 21 tools and deterministic routes cover (system toggles, volume, timers, screenshots, wallpaper,
# Settings panes, folders, media, notes/reminders/events, windows, app launch and quit).
_BIP_COMMAND_RE = re.compile(
    r"\b(?:"
    r"dark\s*mode|light\s*mode|night\s*shift|do\s*not\s*disturb|dnd|focus\s+mode|wi-?fi|bluetooth|"
    r"volume|mute|unmute|louder|quieter|"
    r"timer|stopwatch|alarm|remind(?:ers?)?|calendar\s+event|events?|meetings?|notes?|inbox|"
    r"write|type|dump|create|add|save|search|scroll|click|press|minimi[sz]e|hide|"
    r"screenshot|screen\s*shot|wallpaper|desktop\s+background|"
    r"settings|preferences|einstellungen|"
    r"downloads|documents|desktop\s+folder|applications\s+folder|"
    r"play|pause|next\s+(?:song|track)|previous\s+(?:song|track)|skip|spotify|music|"
    r"left\s+half|right\s+half|maximi[sz]e|tile|center\s+(?:the\s+)?window|next\s+display|"
    r"open|launch|start|quit|close|switch\s+to|go\s+to|"
    r"öffne|starte|schließe|lauter|leiser|dunkelmodus"
    r")\b",
    re.IGNORECASE,
)

# Windows only: the harness also takes typing, keys, scrolling, web searches and Windows places,
# which on the Mac stay with the engine loop.
_WINDOWS_EXTRA_RE = re.compile(
    r"\b(?:type|write|press|scroll|search|google|youtube|wikipedia|github|snap|minimi[sz]e|new\s+tab|"
    r"file\s+explorer|explorer|notepad|edge|start\s+menu|taskbar|folder|find\s+(?:my\s+)?files?)\b",
    re.IGNORECASE,
)

_CONFIRM_YES_RE =re.compile(r"^\s*(?:yes|yeah|yep|confirm|do it|go ahead|ok(?:ay)?|ja|mach)\b", re.IGNORECASE)
_CONFIRM_NO_RE = re.compile(r"^\s*(?:no|nope|cancel|stop|don'?t|nein|abbrechen)\b", re.IGNORECASE)


def resolve_executor_mode(raw: str | None = None) -> str:
    """`PLOV_EXECUTOR`: auto (Bip harness when it is up, else engine loop) | bip | plov."""
    value = (raw if raw is not None else os.environ.get("PLOV_EXECUTOR", "auto")).strip().lower()
    return value if value in EXECUTOR_MODES else "auto"


def wants_bip_executor(prompt: str) -> bool:
    """True when the command is one the Bip 21-tool harness should run."""
    return bool(_BIP_COMMAND_RE.search(prompt or ""))


def parse_confirmation(prompt: str) -> bool | None:
    """Spoken/typed answer to a pending Bip confirmation: True (yes), False (no), None (neither)."""
    text = prompt or ""
    if _CONFIRM_YES_RE.match(text):
        return True
    if _CONFIRM_NO_RE.match(text):
        return False
    return None


@dataclass
class BipToolStep:
    tool: str
    args: dict[str, Any]
    status: str
    detail: str
    ms: float
    target_rect: dict[str, Any] | None = None

    @property
    def ok(self) -> bool:
        return self.status == "ok"


@dataclass
class BipTurnResult:
    """Everything one Bip turn produced, in arrival order."""

    ok: bool
    error: str | None = None
    turn_id: str | None = None
    transcript: str = ""
    steps: list[BipToolStep] = field(default_factory=list)
    spoken: list[str] = field(default_factory=list)
    answers: list[dict[str, Any]] = field(default_factory=list)
    confirm: dict[str, Any] | None = None
    security_alerts: list[dict[str, Any]] = field(default_factory=list)
    latency: dict[str, Any] | None = None
    timers: list[dict[str, Any]] = field(default_factory=list)
    wall_ms: float = 0.0

    @property
    def executed_steps(self) -> list[BipToolStep]:
        """Steps that really ran (deduplicated: the daemon reports `running` then `ok`)."""
        return [step for step in self.steps if step.ok]

    @property
    def mutated(self) -> bool:
        return any(step.tool in _MUTATING_TOOLS for step in self.executed_steps)

    @property
    def handled(self) -> bool:
        """The harness did something the user can see: ran a tool, answered, blocked or asks to confirm."""
        return bool(
            self.executed_steps
            or self.answers
            or self.confirm is not None
            or any(a.get("blocked") for a in self.security_alerts)
            or any(step.status == "denied" for step in self.steps)
        )


class BipExecutor:
    """Client for the Bip daemon's `ui.sock`, one connection per turn, turns serialized."""

    def __init__(
        self,
        *,
        ui_socket: Path | str | None = None,
        native_socket: Path | str | None = None,
        turn_timeout_sec: float = DEFAULT_TURN_TIMEOUT_SEC,
        mode: str | None = None,
    ) -> None:
        self.ui_socket = Path(ui_socket or os.environ.get("BIP_UI_SOCK") or DEFAULT_UI_SOCKET)
        self.native_socket = Path(
            native_socket or os.environ.get("BIP_NATIVE_SOCK") or DEFAULT_NATIVE_SOCKET
        )
        self.turn_timeout_sec = float(turn_timeout_sec)
        self.mode = resolve_executor_mode(mode)
        # Windows has no Bip daemon or BipNative: an in-process harness plays both (bip_windows.py).
        self._windows: Any = None
        if sys.platform == "win32" and self.enabled and ui_socket is None and not os.environ.get("BIP_UI_SOCK"):
            try:
                from .bip_windows import WindowsBipHarness
            except ImportError:
                from bip_windows import WindowsBipHarness
            self._windows = WindowsBipHarness()
        self._lock = asyncio.Lock()
        self.pending_confirm: dict[str, Any] | None = None
        self.last_error: str | None = None

    @property
    def enabled(self) -> bool:
        return self.mode != "plov"

    def set_mode(self, mode: str) -> str:
        """auto: Bip harness when it is up | bip: always | plov: BIP's own trained models only."""
        self.mode = resolve_executor_mode(mode)
        return self.mode

    def sockets_present(self) -> bool:
        if self._windows is not None:
            return self._windows.available()
        return self.ui_socket.exists() and self.native_socket.exists()

    def status(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "enabled": self.enabled,
            "backend": "windows-harness" if self._windows is not None else "bip-daemon",
            "ui_socket": str(self.ui_socket),
            "native_socket": str(self.native_socket),
            "ui_socket_present": self.ui_socket.exists(),
            "native_socket_present": self.native_socket.exists(),
            "pending_confirm": self.pending_confirm,
            "last_error": self.last_error,
        }

    def should_route(self, prompt: str) -> bool:
        """Route this command to the Bip harness? Pending confirmations always go back to it."""
        if not self.enabled or not self.sockets_present():
            return False
        if self.pending_confirm is not None and parse_confirmation(prompt) is not None:
            return True
        if self._windows is not None and _WINDOWS_EXTRA_RE.search(prompt or ""):
            return True
        return self.mode == "bip" or wants_bip_executor(prompt)

    async def run_turn(self, text: str, *, timeout_sec: float | None = None) -> BipTurnResult:
        """Send one text command and collect its events until the end-of-turn marker."""
        async with self._lock:
            result = await self._run_turn_unlocked(text, timeout_sec or self.turn_timeout_sec)
        self.last_error = result.error
        if result.confirm is not None:
            self.pending_confirm = result.confirm
        elif result.ok:
            self.pending_confirm = None
        return result

    async def reply_confirm(self, action_id: str, approved: bool) -> BipTurnResult:
        """Answer a Bip confirmation card from the notch UI's Approve / Cancel buttons."""
        async with self._lock:
            result = await self._exchange(
                [{"type": "confirm_reply", "action_id": action_id, "approved": bool(approved)}],
                self.turn_timeout_sec,
            )
        self.pending_confirm = None
        return result

    async def _run_turn_unlocked(self, text: str, timeout_sec: float) -> BipTurnResult:
        return await self._exchange([{"type": "text_command", "text": text}], timeout_sec)

    async def _exchange(self, commands: list[dict[str, Any]], timeout_sec: float) -> BipTurnResult:
        if self._windows is not None:
            return await self._windows.exchange(commands, timeout_sec)
        started = time.perf_counter()
        result = BipTurnResult(ok=False)
        # The Bip daemon speaks over a Unix socket; Windows asyncio has no open_unix_connection.
        if not hasattr(asyncio, "open_unix_connection"):
            result.error = f"bip daemon unreachable on {self.ui_socket}: Unix sockets are not available here"
            return result
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_unix_connection(str(self.ui_socket), limit=_STREAM_LIMIT_BYTES),
                timeout=1.0,
            )
        except (OSError, asyncio.TimeoutError, AttributeError) as exc:  # AttributeError: no Unix sockets on Windows
            result.error = f"bip daemon unreachable on {self.ui_socket}: {exc}"
            return result

        try:
            for command in commands:
                writer.write((json.dumps(command) + "\n").encode("utf-8"))
            # Read-only marker answered only after the commands above completed.
            writer.write(b'{"type":"query_telemetry","query_id":"overview"}\n')
            await writer.drain()
            await asyncio.wait_for(self._collect(reader, result), timeout=timeout_sec)
            result.ok = True
        except asyncio.TimeoutError:
            result.error = f"bip turn timed out after {timeout_sec:.0f}s"
        except (OSError, ConnectionError) as exc:
            result.error = f"bip daemon connection failed: {exc}"
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except (OSError, ConnectionError):
                pass
            result.wall_ms = round((time.perf_counter() - started) * 1000.0, 2)
        return result

    async def _collect(self, reader: asyncio.StreamReader, result: BipTurnResult) -> None:
        steps_by_key: dict[tuple[str, int, str], BipToolStep] = {}
        while True:
            line = await reader.readline()
            if not line:
                raise ConnectionError("bip daemon closed ui.sock mid-turn")
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(event, dict):
                continue
            etype = event.get("type")
            if etype == "telemetry_snapshot":
                return
            if etype == "transcript":
                result.turn_id = str(event.get("turn_id") or result.turn_id or "")
                result.transcript = str(event.get("text") or "")
            elif etype == "tool_event":
                key = (str(event.get("turn_id") or ""), int(event.get("step") or 0), str(event.get("tool") or ""))
                step = BipToolStep(
                    tool=str(event.get("tool") or ""),
                    args=dict(event.get("args") or {}),
                    status=str(event.get("status") or ""),
                    detail=str(event.get("detail") or ""),
                    ms=float(event.get("ms") or 0.0),
                    target_rect=event.get("target_rect") if isinstance(event.get("target_rect"), dict) else None,
                )
                if key in steps_by_key:
                    result.steps[result.steps.index(steps_by_key[key])] = step
                else:
                    result.steps.append(step)
                steps_by_key[key] = step
            elif etype == "status":
                say = str(event.get("say") or "").strip()
                if say and say not in result.spoken:
                    result.spoken.append(say)
            elif etype == "answer_card":
                result.answers.append(event)
            elif etype == "confirm_request":
                result.confirm = event
            elif etype in {"security_alert", "guardrail"}:
                result.security_alerts.append(event)
            elif etype == "latency":
                result.latency = event
            elif etype == "timer_update":
                result.timers.append(event)
