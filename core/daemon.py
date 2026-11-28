"""Bip Offline-First Core Daemon & Turn Orchestrator.

Coordinates:
  - `IPCServer` (`~/Library/Caches/Bip/ui.sock` NDJSON)
  - `SecurityFirewall` (4-layer sanitization, validation, policy & confirmation gate)
  - `MLXBrain` (key-down speculative prefill + streaming tool-call execution)
  - `EntityResolver`, `WakeWordEngine`, `OfflineSTT`, `VoiceOut`
  - `BrowserController` (Chrome CDP viewport)
  - `OnlineCircuitBreaker`, `TavilyService`, `GeminiEscalator`
  - `TelemetryStore` (embedded chDB ArrowSession + Tavily offline cache)
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import datetime as dt
import json
import pathlib
import time
import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

from core.browser import BrowserController
from core.ipc import DEFAULT_SOCKET_PATH, IPCServer
from core.mlx_brain import MLXBrain, ParsedToolCall
from core.online import GeminiEscalator, OnlineCircuitBreaker, TavilyService
from core.security import (
    REDACTED_SECURE_FIELD,
    REDACTED_UNTRUSTED_TEXT,
    SafetyTier,
    ScreenElement,
    SecurityFirewall,
    format_screen_block,
)
from core.telemetry import (
    AgentRunRecord,
    SecurityEventRecord,
    TelemetryStore,
)
from core.voice import (
    FAST_TEMPLATES,
    EntityResolver,
    OfflineSTT,
    VoiceOut,
    WakeWordEngine,
    format_cache_replay_ack,
    format_compound_ack,
    format_escalate_ack,
    format_security_ack,
    format_tool_ack,
    resolve_voice_persona,
)

ToolExecutor = Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]]
CaptureWindowFn = Callable[[int], Awaitable[dict[str, Any]]]

DEFAULT_NATIVE_SOCKET_PATH = pathlib.Path.home() / "Library" / "Caches" / "Bip" / "native.sock"
_NATIVE_STREAM_LIMIT = 16 * 1024 * 1024  # 16 MiB for base64 1280px PNG captures

_SETTING_LABELS: dict[str, str] = {
    "dark_mode": "Dark Mode",
    "dnd": "Do Not Disturb",
    "wifi": "Wi-Fi",
    "bluetooth": "Bluetooth",
    "night_shift": "Night Shift",
}

_LAYOUT_LABELS: dict[str, str] = {
    "left_half": "Snap Left Half",
    "right_half": "Snap Right Half",
    "maximize": "Maximize Window",
    "center": "Center Window",
    "next_display": "Next Display",
}

_MEDIA_LABELS: dict[str, str] = {
    "play": "Play Media",
    "pause": "Pause Media",
    "toggle": "Toggle Media",
    "next": "Next Track",
    "previous": "Previous Track",
}


def _coerce_window_id(value: int | str | None) -> int:
    if isinstance(value, int) and not isinstance(value, bool):
        return max(0, value)
    if isinstance(value, str):
        try:
            return max(0, int(value.strip()))
        except ValueError:
            return 0
    return 0


def _format_duration_badge(duration_sec: int) -> str:
    sec = max(0, int(duration_sec))
    hours, rem = divmod(sec, 3600)
    mins, secs = divmod(rem, 60)
    if hours > 0:
        return f"Timer {hours}:{mins:02d}:{secs:02d}"
    return f"Timer {mins}:{secs:02d}"


def infer_visual_mode(
    tool: str,
    *,
    executed_actions: Sequence[Mapping[str, Any]] | None = None,
) -> str:
    """Map every Bip tool (and Gemini coordinate sub-action) to its BipOverlay visual mode."""
    if tool == "click":
        return "click"
    if tool in {"type_text", "type_raw"}:
        return "type"
    if tool == "scroll":
        return "scroll"
    if tool == "arrange_window":
        return "snap"
    if tool == "click_point":
        return "gemini_click"
    if tool == "drag_points":
        return "gemini_drag"
    if tool == "escalate":
        if executed_actions and any(str(a.get("type", "")).lower() == "drag" for a in executed_actions):
            return "gemini_drag"
        return "gemini_click"
    return "badge"


def format_tool_badge(
    tool: str,
    args: Mapping[str, Any],
    *,
    elements_by_ref: Mapping[str, ScreenElement] | None = None,
    redacted_pii_boxes: int = 0,
) -> str:
    """Build a concise human-readable pill label for BipOverlay across all 21 tools."""
    if tool == "system_toggle":
        setting = _SETTING_LABELS.get(str(args.get("setting", "")), str(args.get("setting", "Setting")))
        state = str(args.get("state", "toggle")).upper()
        return f"{setting} {state}"

    if tool == "set_volume":
        if args.get("muted") is True:
            return "Audio Muted"
        if args.get("muted") is False and "level" not in args:
            return "Audio Unmuted"
        return f"Volume {args.get('level', 50)}%"

    if tool == "media_control":
        return _MEDIA_LABELS.get(str(args.get("action", "")), "Media Control")

    if tool == "open_app":
        return f"Opening {args.get('app', 'App')}"

    if tool == "quit_app":
        return f"Quitting {args.get('app', 'App')}"

    if tool == "arrange_window":
        return _LAYOUT_LABELS.get(str(args.get("layout", "")), "Arrange Window")

    if tool == "click":
        ref = str(args.get("ref", ""))
        el = elements_by_ref.get(ref) if elements_by_ref else None
        if el is not None and el.title and el.title not in {REDACTED_UNTRUSTED_TEXT, REDACTED_SECURE_FIELD}:
            label = el.title[:28]
            return f"Clicking {label}"
        return f"Clicking {ref or 'element'}"

    if tool == "type_text":
        return "Typing..."

    if tool == "scroll":
        direction = str(args.get("direction", "down")).lower()
        return f"Scrolling {direction}"

    if tool == "press_keys":
        return f"Shortcut: {args.get('keys', '')}"

    if tool == "invoke_menu":
        path = args.get("path") or []
        leaf = str(path[-1]) if isinstance(path, Sequence) and not isinstance(path, str) and path else "Menu"
        return f"Menu: {leaf[:28]}"

    if tool == "create_reminder":
        title = str(args.get("title", "Reminder")).strip()
        return f"Reminder: {title[:28]}"

    if tool == "create_event":
        title = str(args.get("title", "Event")).strip()
        return f"Event: {title[:28]}"

    if tool == "create_note":
        title = str(args.get("title", "Note")).strip()
        return f"Note: {title[:28]}"

    if tool == "start_timer":
        return _format_duration_badge(int(args.get("duration_sec", 60)))

    if tool == "find_files":
        query = str(args.get("query", "")).strip()
        return f"Finding: {query[:24]}" if query else "Finding Files"

    if tool == "open_file":
        raw_path = str(args.get("path", "")).strip()
        name = pathlib.Path(raw_path).name if raw_path else "File"
        return f"Opening {name[:28]}"

    if tool == "open_url":
        raw_url = str(args.get("url", "")).strip()
        host = urlparse(raw_url).netloc or raw_url[:28]
        return f"Opening {host}"

    if tool == "web_search":
        site = str(args.get("site", "web")).title()
        query = str(args.get("query", "")).strip()
        return f"{site}: {query[:22]}"

    if tool == "web_answer":
        query = str(args.get("query", "")).strip()
        return f"Web Answer: {query[:22]}" if query else "Web Answer"

    if tool == "escalate":
        if redacted_pii_boxes > 0:
            noun = "box" if redacted_pii_boxes == 1 else "boxes"
            return f"{redacted_pii_boxes} PII {noun} redacted -> Gemini 4"
        return "Gemini 4 Vision"

    if tool == "click_point":
        x = int(round(float(args.get("x", 0))))
        y = int(round(float(args.get("y", 0))))
        return f"Gemini click ({x}, {y})"

    if tool == "drag_points":
        fx = int(round(float(args.get("from_x", 0))))
        fy = int(round(float(args.get("from_y", 0))))
        tx = int(round(float(args.get("to_x", 0))))
        ty = int(round(float(args.get("to_y", 0))))
        return f"Gemini drag ({fx},{fy}) -> ({tx},{ty})"

    if tool == "type_raw":
        return "Gemini typing..."

    return tool.replace("_", " ").title()


class NativeUDSClient:
    """Async NDJSON RPC client connecting BipDaemon <-> BipNative (`native.sock`)."""

    def __init__(
        self,
        socket_path: pathlib.Path | str = DEFAULT_NATIVE_SOCKET_PATH,
        *,
        connect_timeout: float = 1.0,
        read_timeout: float = 5.0,
    ) -> None:
        self.socket_path = pathlib.Path(socket_path).expanduser()
        self.connect_timeout = float(connect_timeout)
        self.read_timeout = float(read_timeout)
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._lock = asyncio.Lock()

    @property
    def is_connected(self) -> bool:
        return self._writer is not None and not self._writer.is_closing()

    async def _close_unlocked(self) -> None:
        writer = self._writer
        self._reader = None
        self._writer = None
        if writer is not None:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass

    async def close(self) -> None:
        async with self._lock:
            await self._close_unlocked()

    async def _ensure_connected_unlocked(self) -> None:
        if self.is_connected:
            return
        await self._close_unlocked()
        reader, writer = await asyncio.wait_for(
            asyncio.open_unix_connection(str(self.socket_path), limit=_NATIVE_STREAM_LIMIT),
            timeout=self.connect_timeout,
        )
        self._reader = reader
        self._writer = writer

    async def _send_and_recv_unlocked(
        self,
        req_id: str,
        payload_bytes: bytes,
        timeout: float,
    ) -> dict[str, Any]:
        if self._writer is None or self._reader is None:
            raise RuntimeError("Native UDS client streams are not connected")
        self._writer.write(payload_bytes)
        await asyncio.wait_for(self._writer.drain(), timeout=self.connect_timeout)

        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"Timed out waiting for native UDS response ({req_id})")
            line = await asyncio.wait_for(self._reader.readline(), timeout=remaining)
            if not line:
                raise ConnectionResetError("Native UDS socket closed by peer")
            text = line.decode("utf-8", errors="replace").strip()
            if not text:
                continue
            try:
                msg = json.loads(text)
            except json.JSONDecodeError:
                continue
            if not isinstance(msg, dict):
                continue
            # Match RPC response by req_id (or error with id=None); skip unsolicited event pushes.
            if msg.get("id") == req_id or (msg.get("id") is None and "ok" in msg):
                return msg

    async def call(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        req_id = f"rpc_{uuid.uuid4().hex[:10]}"
        envelope: dict[str, Any] = {
            "id": req_id,
            "method": method,
            "params": params if params is not None else {},
        }
        payload_bytes = (json.dumps(envelope, separators=(",", ":")) + "\n").encode("utf-8")
        effective_timeout = self.read_timeout if timeout is None else float(timeout)

        async with self._lock:
            last_exc: Exception | None = None
            for attempt in range(2):
                try:
                    await self._ensure_connected_unlocked()
                    resp = await self._send_and_recv_unlocked(req_id, payload_bytes, effective_timeout)
                    if not resp.get("ok", False):
                        return {
                            "ok": False,
                            "error": str(resp.get("error") or f"native RPC '{method}' failed"),
                        }
                    result = resp.get("result")
                    if isinstance(result, dict):
                        if "ok" not in result:
                            return {"ok": True, **result}
                        return result
                    return {"ok": True, "result": result}
                except (FileNotFoundError, ConnectionRefusedError) as exc:
                    await self._close_unlocked()
                    return {"ok": False, "error": f"native_uds_unavailable: {exc}"}
                except (ConnectionResetError, BrokenPipeError, OSError) as exc:
                    last_exc = exc
                    await self._close_unlocked()
                    if attempt == 0:
                        continue
                except TimeoutError as exc:
                    await self._close_unlocked()
                    return {"ok": False, "error": f"native_uds_timeout: {exc}"}
                except Exception as exc:
                    await self._close_unlocked()
                    return {"ok": False, "error": f"native_uds_error: {exc}"}

            return {"ok": False, "error": f"native_uds_disconnected: {last_exc}"}

    async def health(self) -> dict[str, Any]:
        return await self.call("health", {})

    async def network_state(self) -> dict[str, Any]:
        return await self.call("network_state", {})

    async def snapshot(
        self,
        app: str | None = None,
        goal: str | None = None,
        max_elements: int = 40,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"max_elements": int(max_elements)}
        if app is not None:
            params["app"] = app
        if goal is not None:
            params["goal"] = goal
        return await self.call("snapshot", params)

    async def execute_tool(
        self,
        tool: str,
        args: dict[str, Any],
        snapshot_id: str | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"tool": tool, "args": dict(args)}
        if snapshot_id is not None:
            params["snapshot_id"] = snapshot_id
        return await self.call("execute_tool", params)

    async def capture_window(
        self,
        window_id: int,
        max_dimension: int = 1280,
        include_base64: bool = True,
        output_path: str | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "window_id": int(window_id),
            "max_dimension": int(max_dimension),
            "include_base64": bool(include_base64),
        }
        if output_path is not None:
            params["output_path"] = output_path
        return await self.call("capture_window", params, timeout=max(self.read_timeout, 10.0))


@dataclass(slots=True)
class TurnContext:
    front_app: str = ""
    window_id: int | str = 0
    window_title: str = ""
    active_url: str = ""
    snapshot_id: str | None = None
    screen_elements: list[ScreenElement] = field(default_factory=list)
    ax_ms: float = 0.0
    prefill_hidden_ms: float = 0.0


class BipDaemon:
    """Top-level offline-first Bip orchestrator connected to Swift HUD via ui.sock."""

    def __init__(
        self,
        *,
        socket_path: pathlib.Path | str = DEFAULT_SOCKET_PATH,
        telemetry: TelemetryStore | None = None,
        firewall: SecurityFirewall | None = None,
        brain: MLXBrain | None = None,
        entity_resolver: EntityResolver | None = None,
        wake_engine: WakeWordEngine | None = None,
        stt: OfflineSTT | None = None,
        voice_out: VoiceOut | None = None,
        voice_persona: str | None = None,
        browser: BrowserController | None = None,
        breaker: OnlineCircuitBreaker | None = None,
        tavily: TavilyService | None = None,
        escalator: GeminiEscalator | None = None,
        native_client: NativeUDSClient | None = None,
        capture_window_fn: CaptureWindowFn | None = None,
        tool_executor: ToolExecutor | None = None,
        model_label: str = "distil-qwen35-2b-q4",
        offline: bool = True,
    ) -> None:
        self.telemetry = telemetry or TelemetryStore()
        self.firewall = firewall or SecurityFirewall()
        self.brain = brain
        self.entity_resolver = entity_resolver or EntityResolver()
        self.wake_engine = wake_engine or WakeWordEngine(enabled=True)
        self.stt = stt
        self.voice_out = voice_out
        self._voice_persona_override = voice_persona
        self.browser = browser
        self.breaker = breaker or OnlineCircuitBreaker(offline=offline)
        self.tavily = tavily or TavilyService(telemetry=self.telemetry, breaker=self.breaker)
        self.escalator = escalator or GeminiEscalator(
            breaker=self.breaker,
            confirm_gate=self.firewall.confirm_gate,
            auto_escalate=self.firewall.auto_escalate,
        )
        self.native_client = native_client
        self._capture_window_fn = capture_window_fn
        self._tool_executor = tool_executor
        self.model_label = model_label

        self.ipc = IPCServer(socket_path=socket_path, on_command=self.handle_ipc_command)
        self._context = TurnContext()
        self._active_turn_task: asyncio.Task[Any] | None = None
        self._timer_tasks: dict[str, asyncio.Task[Any]] = {}
        self._pending_turn_meta: dict[str, dict[str, Any]] = {}
        self._state = "idle"

    @property
    def voice_persona(self) -> str:
        return resolve_voice_persona(self._voice_persona_override)

    async def _speak_line(self, text: str, *, emit_speaking: bool = True) -> float:
        if self.voice_out is None or not text.strip():
            return 0.0
        if emit_speaking:
            await self._emit_status("speaking")
        speak_res = await self.voice_out.speak(text, offline=self.breaker.offline)
        return speak_res.ttfb_ms

    async def start(self) -> None:
        await self.ipc.start()
        await self._emit_status("wake_armed" if self.wake_engine.enabled else "idle")

    async def stop(self) -> None:
        if self._active_turn_task is not None and not self._active_turn_task.done():
            self._active_turn_task.cancel()
        for task in list(self._timer_tasks.values()):
            task.cancel()
        self._timer_tasks.clear()
        await self.ipc.stop()
        if self.native_client is not None:
            await self.native_client.close()
        if self.browser is not None:
            await self.browser.close()
        self.telemetry.flush()

    async def _emit_status(self, state: str, *, audio_rms: float = 0.0) -> None:
        self._state = state
        await self.ipc.broadcast(
            {
                "type": "status",
                "state": state,
                "offline": self.breaker.offline,
                "wake_word_enabled": self.wake_engine.enabled,
                "audio_rms": round(float(audio_rms), 4),
            }
        )

    def update_screen_snapshot(
        self,
        elements: Sequence[ScreenElement | dict[str, Any]],
        *,
        front_app: str | None = None,
        window_id: int | str | None = None,
        window_title: str | None = None,
        active_url: str | None = None,
        snapshot_id: str | None = None,
        ax_ms: float = 0.0,
        turn_id: str = "",
    ) -> list[dict[str, Any]]:
        """Run Layer-1 sanitization on fresh AX/DOM elements and refresh EntityResolver."""
        normalized_inputs: list[ScreenElement | dict[str, Any]] = []
        for item in elements:
            if isinstance(item, ScreenElement):
                normalized_inputs.append(item)
            elif isinstance(item, Mapping):
                normalized_inputs.append(
                    {
                        "ref": item.get("ref", ""),
                        "role": item.get("role", item.get("compact_role", "element")),
                        "title": item.get("title", item.get("label", "")),
                        "focused": item.get("focused", False),
                        "enabled": item.get("enabled", True),
                        "secure": item.get("secure", item.get("is_secure", False)),
                        "rect": item.get("rect", item.get("target_rect")),
                    }
                )

        sanitized, alerts = self.firewall.sanitize_screen(normalized_inputs)
        if front_app is not None:
            self._context.front_app = front_app
        if window_id is not None:
            self._context.window_id = window_id
        if window_title is not None:
            self._context.window_title = window_title
        if active_url is not None:
            self._context.active_url = active_url
        if snapshot_id is not None:
            self._context.snapshot_id = snapshot_id
        self._context.screen_elements = sanitized
        self._context.ax_ms = ax_ms
        self.entity_resolver.update_screen_labels([el.title for el in sanitized if el.title])

        ipc_alerts: list[dict[str, Any]] = []
        for alert in alerts:
            self.telemetry.record_security_event(
                SecurityEventRecord(
                    turn_id=turn_id or "snapshot",
                    rule=alert.rule,
                    summary=alert.summary,
                    tool="screen_snapshot",
                    blocked=alert.blocked,
                    front_app=self._context.front_app,
                )
            )
            ipc_alerts.append(alert.to_ipc_event(turn_id or "snapshot"))
        return ipc_alerts

    def _elements_by_ref(self) -> dict[str, ScreenElement]:
        return {el.ref: el for el in self._context.screen_elements}

    def _resolve_ref_rect(self, args: Mapping[str, Any]) -> dict[str, float] | None:
        ref = str(args.get("ref", "")).strip()
        if not ref:
            return None
        el = self._elements_by_ref().get(ref)
        if el is not None and el.rect:
            return dict(el.rect)
        return None

    def _build_tool_event(
        self,
        *,
        turn_id: str,
        step: int,
        tool: str,
        args: Mapping[str, Any],
        target_rect: dict[str, float] | None,
        status: str,
        ms: float,
        detail: str,
        visual_mode: str | None = None,
        badge_text: str | None = None,
        drag_from: dict[str, float] | None = None,
        drag_to: dict[str, float] | None = None,
        redacted_pii_boxes: int | None = None,
        executed_actions: Sequence[Mapping[str, Any]] | None = None,
    ) -> dict[str, Any]:
        elems_by_ref = self._elements_by_ref()
        resolved_rect = target_rect if target_rect is not None else self._resolve_ref_rect(args)
        resolved_mode = visual_mode or infer_visual_mode(tool, executed_actions=executed_actions)
        pii_count = int(redacted_pii_boxes or 0)
        resolved_badge = badge_text or format_tool_badge(
            tool,
            args,
            elements_by_ref=elems_by_ref,
            redacted_pii_boxes=pii_count,
        )
        event: dict[str, Any] = {
            "type": "tool_event",
            "turn_id": turn_id,
            "step": step,
            "tool": tool,
            "args": dict(args),
            "target_rect": resolved_rect,
            "status": status,
            "ms": ms,
            "detail": detail,
            "badge_text": resolved_badge,
            "visual_mode": resolved_mode,
        }
        if drag_from is not None:
            event["drag_from"] = dict(drag_from)
        if drag_to is not None:
            event["drag_to"] = dict(drag_to)
        if tool == "escalate" or (redacted_pii_boxes is not None and redacted_pii_boxes > 0):
            event["redacted_pii_boxes"] = pii_count
        return event

    def _build_context_line(self) -> str:
        now_iso = dt.datetime.now().strftime("%Y-%m-%dT%H:%M")
        online_flag = "no" if self.breaker.offline else "yes"
        win = f' window="{self._context.window_title}"' if self._context.window_title else ""
        return (
            f"now={now_iso} front_app={self._context.front_app or 'Unknown'}"
            f"{win} online={online_flag}"
        )

    # ------------------------------------------------------------------
    # IPC Command Router (UI -> Core)
    # ------------------------------------------------------------------

    async def handle_ipc_command(self, cmd: dict[str, Any]) -> None:
        ctype = str(cmd.get("type", ""))

        if ctype == "ptt_down":
            front_app = str(cmd.get("front_app", self._context.front_app))
            window_id = cmd.get("window_id", self._context.window_id)
            window_title = str(cmd.get("window_title", self._context.window_title))
            snapshot_id = cmd.get("snapshot_id")
            self._context.front_app = front_app
            self._context.window_id = window_id
            self._context.window_title = window_title
            if isinstance(snapshot_id, str) and snapshot_id:
                self._context.snapshot_id = snapshot_id

            alert_events: list[dict[str, Any]] = []
            if "screen_elements" in cmd and isinstance(cmd["screen_elements"], list):
                alert_events = self.update_screen_snapshot(
                    cmd["screen_elements"],
                    front_app=front_app,
                    window_id=window_id,
                    window_title=window_title,
                    snapshot_id=str(snapshot_id) if snapshot_id else None,
                )
                for ev in alert_events:
                    await self.ipc.broadcast(ev)
            elif self.native_client is not None:
                snap = await self.native_client.snapshot(app=front_app or None)
                if snap.get("ok", False) and isinstance(snap.get("elements"), list):
                    alert_events = self.update_screen_snapshot(
                        snap["elements"],
                        front_app=str(snap.get("front_app") or front_app),
                        window_id=snap.get("window_id", window_id),
                        window_title=str(snap.get("window_title") or window_title),
                        snapshot_id=str(snap.get("snapshot_id") or "") or None,
                        ax_ms=float(snap.get("ax_ms", 0.0) or 0.0),
                    )
                    for ev in alert_events:
                        await self.ipc.broadcast(ev)

            blocked_snap_alert = next((ev for ev in alert_events if ev.get("blocked")), None)
            if blocked_snap_alert is not None and self.voice_out is not None:
                await self._speak_line(
                    format_security_ack(
                        str(blocked_snap_alert.get("rule", "ax_prompt_injection")),
                        str(blocked_snap_alert.get("summary", "")),
                        persona=self.voice_persona,
                    ),
                    emit_speaking=False,
                )

            await self._emit_status("prefilling", audio_rms=0.15)
            if self.brain is not None:
                screen_text = format_screen_block(self._context.screen_elements)
                self._context.prefill_hidden_ms = self.brain.begin_speculative_prefill(
                    self._build_context_line(),
                    screen_text,
                    window_id,
                )
            await self._emit_status("listening", audio_rms=0.25)

        elif ctype == "ptt_up":
            await self._emit_status("thinking")

        elif ctype == "text_command":
            text = str(cmd.get("text", "")).strip()
            if text:
                await self.run_text_turn(text)

        elif ctype == "confirm_reply":
            action_id = str(cmd.get("action_id", ""))
            approved = bool(cmd.get("approved", False))
            await self._handle_confirm_reply(action_id, approved=approved)

        elif ctype == "toggle_wake_word":
            enabled = bool(cmd.get("enabled", True))
            self.wake_engine.set_enabled(enabled)
            await self._emit_status("wake_armed" if enabled else "idle")

        elif ctype == "network_state":
            offline = bool(cmd.get("offline", True))
            self.breaker.set_offline(offline)
            await self._emit_status(self._state)

        elif ctype == "cancel_turn":
            if self._active_turn_task is not None and not self._active_turn_task.done():
                self._active_turn_task.cancel()
            await self._emit_status("idle")

        elif ctype == "query_telemetry":
            query_id = str(cmd.get("query_id", "overview"))
            await self._handle_telemetry_query(query_id)

    async def _handle_telemetry_query(self, query_id: str) -> None:
        if query_id == "per_app":
            summary = self.telemetry.query_per_app_reliability()
            sec = self.telemetry.query_security_summary()["recent"]
        elif query_id == "security":
            sec_data = self.telemetry.query_security_summary()
            summary = sec_data["by_rule"]
            sec = sec_data["recent"]
        else:
            summary = [self.telemetry.query_latency_overview()]
            sec = self.telemetry.query_security_summary()["recent"]

        await self.ipc.broadcast(
            {
                "type": "telemetry_snapshot",
                "summary": summary,
                "security_events": sec,
            }
        )

    # ------------------------------------------------------------------
    # Full Turn Execution Pipeline
    # ------------------------------------------------------------------

    async def run_text_turn(
        self,
        command_text: str,
        *,
        stt_ms: float = 0.0,
    ) -> dict[str, Any]:
        """Execute a complete voice/text turn through EntityResolver, MLXBrain, Security, and Tools."""
        turn_id = f"t_{uuid.uuid4().hex[:8]}"
        t_start = time.perf_counter()

        resolved = self.entity_resolver.resolve_command(command_text)
        clean_command = resolved.resolved_text

        await self.ipc.broadcast(
            {
                "type": "transcript",
                "turn_id": turn_id,
                "text": clean_command,
                "is_final": True,
                "stt_ms": round(stt_ms, 2),
            }
        )
        await self._emit_status("thinking")

        screen_text = format_screen_block(self._context.screen_elements)
        valid_refs = [el.ref for el in self._context.screen_elements]

        tool_calls: list[ParsedToolCall] = []
        plain_text = ""
        llm_ms = 0.0
        prefill_hidden_ms = self._context.prefill_hidden_ms

        if self.brain is not None:
            gen_result = self.brain.generate_tool_calls(
                clean_command,
                self._context.window_id,
                valid_refs=valid_refs,
                context=self._build_context_line(),
                screen_text=screen_text,
            )
            tool_calls = gen_result.tool_calls
            plain_text = gen_result.plain_text
            llm_ms = gen_result.llm_ms
            if gen_result.prefill_hidden_ms > 0:
                prefill_hidden_ms = gen_result.prefill_hidden_ms
        else:
            plain_text = "No local model loaded."

        exec_t0 = time.perf_counter()
        bytes_uploaded = 0
        turn_redacted_pii_boxes = 0
        executed_tools: list[str] = []
        ok_calls: list[tuple[str, dict[str, Any], dict[str, Any], float]] = []
        turn_status = "ok"
        security_ack = ""
        awaiting_confirm = False
        spoken_ack = ""

        if tool_calls:
            await self._emit_status("acting")

        for step, call in enumerate(tool_calls, start=1):
            executed_tools.append(call.name)
            validation, decision = self.firewall.check_tool_call(
                call.name,
                call.arguments,
                active_app=self._context.front_app,
                window_title=self._context.window_title,
                screen_elements=self._context.screen_elements,
                turn_id=turn_id,
                enforce_snapshot_refs=bool(self._context.screen_elements),
            )
            effective_rect = decision.target_rect or self._resolve_ref_rect(call.arguments)

            # Log and broadcast security alerts (attaching target_rect whenever a ref is involved)
            for alert in decision.alerts:
                self.telemetry.record_security_event(
                    SecurityEventRecord(
                        turn_id=turn_id,
                        rule=alert.rule,
                        summary=alert.summary,
                        tool=call.name,
                        blocked=alert.blocked,
                        front_app=self._context.front_app,
                    )
                )
                if alert.blocked:
                    alert_ev = alert.to_ipc_event(turn_id)
                    if "target_rect" not in alert_ev and effective_rect is not None:
                        alert_ev["target_rect"] = dict(effective_rect)
                    await self.ipc.broadcast(alert_ev)

            if not validation.ok or decision.tier == SafetyTier.BLOCKED:
                turn_status = "denied"
                await self.ipc.broadcast(
                    self._build_tool_event(
                        turn_id=turn_id,
                        step=step,
                        tool=call.name,
                        args=call.arguments,
                        target_rect=effective_rect,
                        status="denied",
                        ms=0,
                        detail=decision.reason,
                    )
                )
                blocked_alert = next((a for a in decision.alerts if a.blocked), None)
                sec_rule = blocked_alert.rule if blocked_alert is not None else (decision.risk or "blocked")
                sec_summary = blocked_alert.summary if blocked_alert is not None else decision.reason
                security_ack = format_security_ack(sec_rule, sec_summary, persona=self.voice_persona)
                continue

            if decision.tier == SafetyTier.CONFIRM_REQUIRED and decision.action_id is not None:
                awaiting_confirm = True
                self._pending_turn_meta[decision.action_id] = {
                    "turn_id": turn_id,
                    "step": step,
                    "tool": call.name,
                    "args": dict(call.arguments),
                    "target_rect": effective_rect,
                }
                await self._emit_status("confirm")
                await self.ipc.broadcast(
                    {
                        "type": "confirm_request",
                        "action_id": decision.action_id,
                        "turn_id": turn_id,
                        "risk": decision.risk or "DESTRUCTIVE",
                        "tool": call.name,
                        "target_rect": effective_rect,
                        "summary": decision.summary,
                        "expires_ms": decision.expires_ms,
                    }
                )
                security_ack = format_security_ack(
                    decision.risk or "confirm_required",
                    decision.summary,
                    persona=self.voice_persona,
                )
                continue

            step_t0 = time.perf_counter()
            step_res = await self._execute_tool(turn_id, call.name, call.arguments, step=step)
            step_ms = round((time.perf_counter() - step_t0) * 1000.0, 2)
            bytes_uploaded += int(step_res.get("bytes_uploaded", 0) or 0)
            step_pii = int(step_res.get("redacted_pii_boxes", 0) or 0)
            turn_redacted_pii_boxes += step_pii
            ok = bool(step_res.get("ok", True))
            if ok:
                ok_calls.append((call.name, dict(call.arguments), step_res, step_ms))
            else:
                turn_status = "error"

            await self.ipc.broadcast(
                self._build_tool_event(
                    turn_id=turn_id,
                    step=step,
                    tool=call.name,
                    args=call.arguments,
                    target_rect=step_res.get("target_rect", effective_rect),
                    status="ok" if ok else "error",
                    ms=step_ms,
                    detail=str(step_res.get("detail", "")),
                    visual_mode=step_res.get("visual_mode"),
                    badge_text=step_res.get("badge_text"),
                    drag_from=step_res.get("drag_from"),
                    drag_to=step_res.get("drag_to"),
                    redacted_pii_boxes=step_pii if call.name == "escalate" or step_pii > 0 else None,
                    executed_actions=step_res.get("executed_actions"),
                )
            )

        if security_ack:
            spoken_ack = security_ack
        elif len(ok_calls) >= 2:
            spoken_ack = format_compound_ack(
                [name for name, _, _, _ in ok_calls],
                persona=self.voice_persona,
            )
        elif len(ok_calls) == 1:
            t_name, t_args, t_res, t_ms = ok_calls[0]
            if t_name == "web_answer" and t_res.get("detail") == "tavily_cache":
                cache_ms = float(t_res.get("cache_ms") if t_res.get("cache_ms") is not None else t_ms)
                spoken_ack = format_cache_replay_ack(cache_ms, persona=self.voice_persona)
            elif t_name == "escalate":
                spoken_ack = format_escalate_ack(
                    int(t_res.get("redacted_pii_boxes", 0) or 0),
                    persona=self.voice_persona,
                )
            else:
                spoken_ack = format_tool_ack(t_name, t_args, persona=self.voice_persona)
        elif tool_calls and turn_status == "error":
            spoken_ack = FAST_TEMPLATES["error"]

        if not tool_calls and plain_text:
            spoken_ack = plain_text
            await self.ipc.broadcast(
                {
                    "type": "answer_card",
                    "turn_id": turn_id,
                    "source": "local",
                    "text": plain_text,
                    "cached_age_sec": 0,
                    "citations": [],
                }
            )

        exec_ms = (time.perf_counter() - exec_t0) * 1000.0
        tts_ttfb_ms = await self._speak_line(spoken_ack)
        if awaiting_confirm and self.voice_out is not None and spoken_ack:
            await self._emit_status("confirm")

        total_post_release_ms = (time.perf_counter() - t_start) * 1000.0 + stt_ms

        self.telemetry.record_run(
            AgentRunRecord(
                turn_id=turn_id,
                front_app=self._context.front_app,
                model=self.model_label,
                offline=self.breaker.offline,
                tool_count=len(tool_calls),
                tools=executed_tools,
                status=turn_status,
                ax_ms=self._context.ax_ms,
                prefill_hidden_ms=prefill_hidden_ms,
                stt_ms=stt_ms,
                llm_ms=llm_ms,
                exec_ms=exec_ms,
                tts_ttfb_ms=tts_ttfb_ms,
                total_ms=total_post_release_ms,
                bytes_uploaded=bytes_uploaded,
            ),
            auto_flush=True,
        )

        latency_event = {
            "type": "latency",
            "turn_id": turn_id,
            "model": self.model_label,
            "offline": self.breaker.offline,
            "ax_ms": round(self._context.ax_ms, 2),
            "prefill_hidden_ms": round(prefill_hidden_ms, 2),
            "stt_ms": round(stt_ms, 2),
            "llm_ms": round(llm_ms, 2),
            "exec_ms": round(exec_ms, 2),
            "tts_ttfb_ms": round(tts_ttfb_ms, 2),
            "total_post_release_ms": round(total_post_release_ms, 2),
            "redacted_pii_boxes": turn_redacted_pii_boxes,
        }
        await self.ipc.broadcast(latency_event)
        if self._state != "confirm":
            await self._emit_status("wake_armed" if self.wake_engine.enabled else "idle")

        return {
            "turn_id": turn_id,
            "status": turn_status,
            "tools": executed_tools,
            "bytes_uploaded": bytes_uploaded,
            "redacted_pii_boxes": turn_redacted_pii_boxes,
            "latency": latency_event,
        }

    async def _handle_confirm_reply(self, action_id: str, *, approved: bool) -> None:
        meta = self._pending_turn_meta.pop(action_id, None)
        pending = self.firewall.confirm_gate.resolve(action_id, approved=approved)
        turn_id = meta["turn_id"] if meta else (pending.turn_id if pending else "unknown")
        step = int(meta["step"]) if meta else 1
        tool = meta["tool"] if meta else (pending.tool if pending else "unknown")
        args = meta["args"] if meta else (pending.args if pending else {})
        target_rect = meta["target_rect"] if meta else (pending.target_rect if pending else None)

        if not approved or pending is None:
            await self.ipc.broadcast(
                self._build_tool_event(
                    turn_id=turn_id,
                    step=step,
                    tool=tool,
                    args=args,
                    target_rect=target_rect,
                    status="denied",
                    ms=0,
                    detail="Confirmation denied or expired",
                )
            )
            await self._emit_status("wake_armed" if self.wake_engine.enabled else "idle")
            return

        t0 = time.perf_counter()
        res = await self._execute_tool(turn_id, tool, args, approved_action_id=action_id, step=step)
        ms = round((time.perf_counter() - t0) * 1000.0, 2)
        step_pii = int(res.get("redacted_pii_boxes", 0) or 0)
        await self.ipc.broadcast(
            self._build_tool_event(
                turn_id=turn_id,
                step=step,
                tool=tool,
                args=args,
                target_rect=res.get("target_rect", target_rect),
                status="ok" if res.get("ok", True) else "error",
                ms=ms,
                detail=str(res.get("detail", "confirmed")),
                visual_mode=res.get("visual_mode"),
                badge_text=res.get("badge_text"),
                drag_from=res.get("drag_from"),
                drag_to=res.get("drag_to"),
                redacted_pii_boxes=step_pii if tool == "escalate" or step_pii > 0 else None,
                executed_actions=res.get("executed_actions"),
            )
        )
        if res.get("ok", True) and self.voice_out is not None:
            confirm_ack = (
                format_escalate_ack(step_pii, persona=self.voice_persona)
                if tool == "escalate"
                else format_tool_ack(tool, args, persona=self.voice_persona)
            )
            await self._speak_line(confirm_ack)
        await self._emit_status("wake_armed" if self.wake_engine.enabled else "idle")

    async def _dispatch_native_tool(self, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        if self._tool_executor is not None:
            return await self._tool_executor(tool, args)
        if self.native_client is not None:
            return await self.native_client.execute_tool(
                tool,
                args,
                snapshot_id=self._context.snapshot_id,
            )
        return {"ok": True, "detail": f"executed:{tool}", "bytes_uploaded": 0}

    async def _capture_active_window(self) -> dict[str, Any]:
        wid = _coerce_window_id(self._context.window_id)
        if self._capture_window_fn is not None:
            return await self._capture_window_fn(wid)
        if self.native_client is not None:
            return await self.native_client.capture_window(wid)
        if self._tool_executor is not None:
            return await self._tool_executor("capture_window_png", {"window_id": wid})
        return {}

    async def _execute_gemini_actions(
        self,
        *,
        turn_id: str,
        base_step: int,
        actions: Sequence[Mapping[str, Any]],
        redacted_pii_boxes: int,
    ) -> dict[str, Any]:
        executed: list[dict[str, Any]] = []
        last_rect: dict[str, float] | None = None
        last_drag_from: dict[str, float] | None = None
        last_drag_to: dict[str, float] | None = None
        all_ok = True

        for idx, action in enumerate(actions, start=1):
            atype = str(action.get("type", "")).lower()
            native_tool = ""
            native_args: dict[str, Any] = {}
            action_rect: dict[str, float] | None = None
            drag_from: dict[str, float] | None = None
            drag_to: dict[str, float] | None = None

            if atype == "click":
                x = float(action.get("x", 0.0))
                y = float(action.get("y", 0.0))
                button = str(action.get("button", "left"))
                native_tool = "click_point"
                native_args = {"x": x, "y": y, "button": button}
                action_rect = {"x": x, "y": y, "w": 1.0, "h": 1.0}
            elif atype == "drag":
                fx = float(action.get("from_x", 0.0))
                fy = float(action.get("from_y", 0.0))
                tx = float(action.get("to_x", 0.0))
                ty = float(action.get("to_y", 0.0))
                native_tool = "drag_points"
                native_args = {"from_x": fx, "from_y": fy, "to_x": tx, "to_y": ty}
                drag_from = {"x": fx, "y": fy}
                drag_to = {"x": tx, "y": ty}
                action_rect = {"x": fx, "y": fy, "w": 1.0, "h": 1.0}
                last_drag_from = drag_from
                last_drag_to = drag_to
            elif atype == "type":
                native_tool = "type_raw"
                native_args = {
                    "text": str(action.get("text", "")),
                    "submit": bool(action.get("submit", False)),
                }
            elif atype == "key":
                native_tool = "press_keys"
                native_args = {"keys": str(action.get("keys", ""))}
            elif atype == "scroll":
                native_tool = "scroll"
                native_args = {
                    "direction": str(action.get("direction", "down")),
                    "amount": int(action.get("amount", 3)),
                }
            else:
                continue

            t0 = time.perf_counter()
            res = await self._dispatch_native_tool(native_tool, native_args)
            ms = round((time.perf_counter() - t0) * 1000.0, 2)
            ok = bool(res.get("ok", True))
            if not ok:
                all_ok = False
            resolved_rect = res.get("target_rect") or action_rect
            if resolved_rect is not None:
                last_rect = resolved_rect

            executed.append({"type": atype, "tool": native_tool, "args": native_args, "ok": ok})
            await self.ipc.broadcast(
                self._build_tool_event(
                    turn_id=turn_id,
                    step=base_step * 100 + idx,
                    tool=native_tool,
                    args=native_args,
                    target_rect=resolved_rect,
                    status="ok" if ok else "error",
                    ms=ms,
                    detail=str(res.get("detail", f"gemini:{atype}")),
                    visual_mode=infer_visual_mode(native_tool),
                    drag_from=drag_from,
                    drag_to=drag_to,
                    redacted_pii_boxes=redacted_pii_boxes if redacted_pii_boxes > 0 else None,
                )
            )

        return {
            "ok": all_ok,
            "executed_actions": executed,
            "target_rect": last_rect,
            "drag_from": last_drag_from,
            "drag_to": last_drag_to,
        }

    async def _execute_tool(
        self,
        turn_id: str,
        tool: str,
        args: dict[str, Any],
        *,
        approved_action_id: str | None = None,
        step: int = 1,
    ) -> dict[str, Any]:
        # Built-in online/cached web_answer
        if tool == "web_answer":
            t_ans = time.perf_counter()
            card = await self.tavily.answer(
                str(args.get("query", "")),
                use_active_tab=bool(args.get("use_active_tab", False)),
                active_url=self._context.active_url,
            )
            ans_ms = round((time.perf_counter() - t_ans) * 1000.0, 2)
            await self.ipc.broadcast(card.to_ipc_event(turn_id))
            return {
                "ok": not bool(card.error),
                "detail": card.source,
                "bytes_uploaded": card.bytes_uploaded,
                "cache_ms": ans_ms if card.source == "tavily_cache" else None,
            }

        # Built-in HUD countdown timer
        if tool == "start_timer":
            duration_sec = int(args.get("duration_sec", 60))
            label = str(args.get("label", "Timer"))
            timer_id = f"tm_{uuid.uuid4().hex[:6]}"
            await self.ipc.broadcast(
                {
                    "type": "timer_update",
                    "timer_id": timer_id,
                    "label": label,
                    "remaining_sec": duration_sec,
                    "state": "running",
                }
            )
            return {"ok": True, "detail": f"{timer_id}:{duration_sec}s", "bytes_uploaded": 0}

        # Built-in browser CDP actions when browser controller is attached
        if self.browser is not None and self.browser.is_connected:
            if tool == "click":
                return await self.browser.click_ref(str(args["ref"]))
            if tool == "type_text":
                return await self.browser.type_ref(
                    str(args["ref"]),
                    str(args["text"]),
                    submit=bool(args.get("submit", False)),
                )
            if tool == "scroll":
                return await self.browser.scroll(
                    str(args["direction"]),
                    amount=int(args.get("amount", 3)),
                )
            if tool == "open_url":
                return await self.browser.open_url(str(args["url"]))

        # Built-in Gemini escalation (single-window capture + local PII redaction + coordinate execution)
        if tool == "escalate":
            capture = await self._capture_active_window()
            png_bytes = b""
            raw_bytes = capture.get("png_bytes")
            raw_b64 = capture.get("png_base64")
            if isinstance(raw_bytes, (bytes, bytearray)) and raw_bytes:
                png_bytes = bytes(raw_bytes)
            elif isinstance(raw_b64, str) and raw_b64:
                try:
                    png_bytes = base64.b64decode(raw_b64)
                except Exception:
                    png_bytes = b""

            redacted_pii_boxes = int(capture.get("redacted_pii_boxes", 0) or 0)
            redaction_ms = float(capture.get("redaction_ms", 0.0) or 0.0)

            esc = await self.escalator.escalate(
                goal=str(args.get("goal", "")),
                reason=str(args.get("reason", "complex_visual")),
                window_png=png_bytes,
                action_id=approved_action_id,
                active_app=self._context.front_app,
                window_title=self._context.window_title,
                screen_elements=self._context.screen_elements,
                redacted_pii_boxes=redacted_pii_boxes,
                redaction_ms=redaction_ms,
                auto_escalate=self.firewall.auto_escalate,
            )

            if esc.ok or esc.redacted_pii_boxes > 0:
                self.telemetry.record_security_event(
                    SecurityEventRecord(
                        turn_id=turn_id,
                        rule="local_pii_redaction",
                        summary=(
                            f"Redacted {esc.redacted_pii_boxes} PII box(es) locally "
                            f"in {round(esc.redaction_ms, 2)} ms before Gemini 4 upload "
                            f"({esc.bytes_uploaded} B)"
                        ),
                        tool="escalate",
                        blocked=False,
                        front_app=self._context.front_app,
                    )
                )

            action_exec: dict[str, Any] = {
                "ok": esc.ok,
                "executed_actions": [],
                "target_rect": None,
                "drag_from": None,
                "drag_to": None,
            }
            if esc.ok:
                if esc.summary:
                    await self.ipc.broadcast(
                        {
                            "type": "answer_card",
                            "turn_id": turn_id,
                            "source": "gemini",
                            "text": esc.summary,
                            "cached_age_sec": 0,
                            "citations": [],
                        }
                    )
                if esc.actions:
                    action_exec = await self._execute_gemini_actions(
                        turn_id=turn_id,
                        base_step=step,
                        actions=esc.actions,
                        redacted_pii_boxes=esc.redacted_pii_boxes,
                    )

            return {
                "ok": esc.ok and action_exec["ok"],
                "detail": esc.summary or esc.blocked_reason,
                "bytes_uploaded": esc.bytes_uploaded,
                "redacted_pii_boxes": esc.redacted_pii_boxes,
                "visual_mode": infer_visual_mode("escalate", executed_actions=esc.actions),
                "target_rect": action_exec["target_rect"],
                "drag_from": action_exec["drag_from"],
                "drag_to": action_exec["drag_to"],
                "executed_actions": esc.actions,
            }

        # Delegate native macOS tools to injected executor or NativeUDSClient
        return await self._dispatch_native_tool(tool, args)


async def _run_daemon_forever(socket_path: str, offline: bool) -> None:
    daemon = BipDaemon(socket_path=socket_path, offline=offline)
    await daemon.start()
    print(f"Bip core daemon listening on {daemon.ipc.socket_path} (offline={offline})")
    try:
        while True:
            await asyncio.sleep(3600)
    except asyncio.CancelledError:
        pass
    finally:
        await daemon.stop()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Bip offline-first macOS voice agent daemon")
    parser.add_argument("--socket", default=str(DEFAULT_SOCKET_PATH), help="Unix socket path")
    parser.add_argument("--online", action="store_true", help="Start with online features enabled")
    args = parser.parse_args(argv)
    try:
        asyncio.run(_run_daemon_forever(socket_path=args.socket, offline=not args.online))
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
