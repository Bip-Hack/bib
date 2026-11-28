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
import datetime as dt
import pathlib
import time
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from core.browser import BrowserController
from core.ipc import DEFAULT_SOCKET_PATH, IPCServer
from core.mlx_brain import MLXBrain, ParsedToolCall
from core.online import GeminiEscalator, OnlineCircuitBreaker, TavilyService
from core.security import (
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
    format_tool_ack,
)

ToolExecutor = Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]]


@dataclass(slots=True)
class TurnContext:
    front_app: str = ""
    window_id: int | str = 0
    window_title: str = ""
    active_url: str = ""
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
        browser: BrowserController | None = None,
        breaker: OnlineCircuitBreaker | None = None,
        tavily: TavilyService | None = None,
        escalator: GeminiEscalator | None = None,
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
        self.browser = browser
        self.breaker = breaker or OnlineCircuitBreaker(offline=offline)
        self.tavily = tavily or TavilyService(telemetry=self.telemetry, breaker=self.breaker)
        self.escalator = escalator or GeminiEscalator(
            breaker=self.breaker,
            confirm_gate=self.firewall.confirm_gate,
        )
        self._tool_executor = tool_executor
        self.model_label = model_label

        self.ipc = IPCServer(socket_path=socket_path, on_command=self.handle_ipc_command)
        self._context = TurnContext()
        self._active_turn_task: asyncio.Task[Any] | None = None
        self._timer_tasks: dict[str, asyncio.Task[Any]] = {}
        self._pending_turn_meta: dict[str, dict[str, Any]] = {}
        self._state = "idle"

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
        ax_ms: float = 0.0,
        turn_id: str = "",
    ) -> list[dict[str, Any]]:
        """Run Layer-1 sanitization on fresh AX/DOM elements and refresh EntityResolver."""
        sanitized, alerts = self.firewall.sanitize_screen(elements)
        if front_app is not None:
            self._context.front_app = front_app
        if window_id is not None:
            self._context.window_id = window_id
        if window_title is not None:
            self._context.window_title = window_title
        if active_url is not None:
            self._context.active_url = active_url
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
            self._context.front_app = front_app
            self._context.window_id = window_id
            self._context.window_title = window_title

            if "screen_elements" in cmd and isinstance(cmd["screen_elements"], list):
                alert_events = self.update_screen_snapshot(
                    cmd["screen_elements"],
                    front_app=front_app,
                    window_id=window_id,
                    window_title=window_title,
                )
                for ev in alert_events:
                    await self.ipc.broadcast(ev)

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
        executed_tools: list[str] = []
        turn_status = "ok"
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

            # Log and broadcast security alerts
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
                    await self.ipc.broadcast(alert.to_ipc_event(turn_id))

            if not validation.ok or decision.tier == SafetyTier.BLOCKED:
                turn_status = "denied"
                await self.ipc.broadcast(
                    {
                        "type": "tool_event",
                        "turn_id": turn_id,
                        "step": step,
                        "tool": call.name,
                        "args": call.arguments,
                        "target_rect": decision.target_rect,
                        "status": "denied",
                        "ms": 0,
                        "detail": decision.reason,
                    }
                )
                spoken_ack = (
                    FAST_TEMPLATES["privacy_blocked"]
                    if decision.risk == "PRIVACY_BLOCKED"
                    else FAST_TEMPLATES["blocked"]
                )
                continue

            if decision.tier == SafetyTier.CONFIRM_REQUIRED and decision.action_id is not None:
                self._pending_turn_meta[decision.action_id] = {
                    "turn_id": turn_id,
                    "step": step,
                    "tool": call.name,
                    "args": dict(call.arguments),
                    "target_rect": decision.target_rect,
                }
                await self._emit_status("confirm")
                await self.ipc.broadcast(
                    {
                        "type": "confirm_request",
                        "action_id": decision.action_id,
                        "turn_id": turn_id,
                        "risk": decision.risk or "DESTRUCTIVE",
                        "tool": call.name,
                        "target_rect": decision.target_rect,
                        "summary": decision.summary,
                        "expires_ms": decision.expires_ms,
                    }
                )
                spoken_ack = FAST_TEMPLATES["confirm"]
                continue

            step_t0 = time.perf_counter()
            step_res = await self._execute_tool(turn_id, call.name, call.arguments)
            step_ms = round((time.perf_counter() - step_t0) * 1000.0, 2)
            bytes_uploaded += int(step_res.get("bytes_uploaded", 0))
            ok = bool(step_res.get("ok", True))
            if not ok:
                turn_status = "error"

            await self.ipc.broadcast(
                {
                    "type": "tool_event",
                    "turn_id": turn_id,
                    "step": step,
                    "tool": call.name,
                    "args": call.arguments,
                    "target_rect": step_res.get("target_rect", decision.target_rect),
                    "status": "ok" if ok else "error",
                    "ms": step_ms,
                    "detail": str(step_res.get("detail", "")),
                }
            )
            spoken_ack = format_tool_ack(call.name, call.arguments)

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
        tts_ttfb_ms = 0.0
        if self.voice_out is not None and spoken_ack:
            await self._emit_status("speaking")
            speak_res = await self.voice_out.speak(spoken_ack, offline=self.breaker.offline)
            tts_ttfb_ms = speak_res.ttfb_ms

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
        }
        await self.ipc.broadcast(latency_event)
        if self._state != "confirm":
            await self._emit_status("wake_armed" if self.wake_engine.enabled else "idle")

        return {
            "turn_id": turn_id,
            "status": turn_status,
            "tools": executed_tools,
            "bytes_uploaded": bytes_uploaded,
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
                {
                    "type": "tool_event",
                    "turn_id": turn_id,
                    "step": step,
                    "tool": tool,
                    "args": args,
                    "target_rect": target_rect,
                    "status": "denied",
                    "ms": 0,
                    "detail": "Confirmation denied or expired",
                }
            )
            await self._emit_status("wake_armed" if self.wake_engine.enabled else "idle")
            return

        t0 = time.perf_counter()
        res = await self._execute_tool(turn_id, tool, args, approved_action_id=action_id)
        ms = round((time.perf_counter() - t0) * 1000.0, 2)
        await self.ipc.broadcast(
            {
                "type": "tool_event",
                "turn_id": turn_id,
                "step": step,
                "tool": tool,
                "args": args,
                "target_rect": res.get("target_rect", target_rect),
                "status": "ok" if res.get("ok", True) else "error",
                "ms": ms,
                "detail": str(res.get("detail", "confirmed")),
            }
        )
        await self._emit_status("wake_armed" if self.wake_engine.enabled else "idle")

    async def _execute_tool(
        self,
        turn_id: str,
        tool: str,
        args: dict[str, Any],
        *,
        approved_action_id: str | None = None,
    ) -> dict[str, Any]:
        # Built-in online/cached web_answer
        if tool == "web_answer":
            card = await self.tavily.answer(
                str(args.get("query", "")),
                use_active_tab=bool(args.get("use_active_tab", False)),
                active_url=self._context.active_url,
            )
            await self.ipc.broadcast(card.to_ipc_event(turn_id))
            return {
                "ok": not bool(card.error),
                "detail": card.source,
                "bytes_uploaded": card.bytes_uploaded,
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

        # Built-in Gemini escalation (strictly requires approved Layer-3 consent token)
        if tool == "escalate":
            png_bytes = b""
            if self._tool_executor is not None:
                snap = await self._tool_executor("capture_window_png", {})
                png_bytes = bytes(snap.get("png_bytes", b""))
            esc = await self.escalator.escalate(
                goal=str(args.get("goal", "")),
                reason=str(args.get("reason", "complex_visual")),
                window_png=png_bytes,
                action_id=approved_action_id,
                active_app=self._context.front_app,
                window_title=self._context.window_title,
                screen_elements=self._context.screen_elements,
            )
            if esc.ok:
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
            return {
                "ok": esc.ok,
                "detail": esc.summary or esc.blocked_reason,
                "bytes_uploaded": esc.bytes_uploaded,
            }

        # Delegate native macOS tools to injected Swift/OS executor
        if self._tool_executor is not None:
            return await self._tool_executor(tool, args)

        return {"ok": True, "detail": f"executed:{tool}", "bytes_uploaded": 0}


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
