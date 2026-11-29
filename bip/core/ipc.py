"""Unix-domain NDJSON IPC Server, Client, and Mock Event Replayer (`ui.sock`).

Transport: Newline-delimited JSON (NDJSON) over Unix domain socket:
  `~/Library/Caches/Bip/ui.sock` (directory 0o700, socket 0o600, zero TCP ports).

Run mock replayer for immediate UI testing:
  `python -m core.ipc --mock`
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import pathlib
import stat
from collections.abc import Awaitable, Callable
from typing import Any

DEFAULT_SOCKET_DIR = pathlib.Path.home() / "Library" / "Caches" / "Bip"
DEFAULT_SOCKET_PATH = DEFAULT_SOCKET_DIR / "ui.sock"

VALID_INCOMING_TYPES: frozenset[str] = frozenset(
    {
        "ptt_down",
        "ptt_up",
        "text_command",
        "confirm_reply",
        "toggle_wake_word",
        "network_state",
        "cancel_turn",
        "query_telemetry",
    }
)

CommandHandler = Callable[[dict[str, Any]], Awaitable[None]]


def encode_ndjson(payload: dict[str, Any]) -> bytes:
    return (json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")


def prepare_socket_path(socket_path: pathlib.Path | str) -> pathlib.Path:
    """Ensure parent dir exists with 0o700 and remove stale socket file safely."""
    path = pathlib.Path(socket_path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)  # nosemgrep: python.lang.security.audit.insecure-file-permissions.insecure-file-permissions - 0o700 owner-only private dir
    if path.exists() or path.is_symlink():
        st = path.lstat()
        if stat.S_ISSOCK(st.st_mode):
            path.unlink()
        else:
            raise RuntimeError(f"Refusing to overwrite non-socket file at {path}")
    return path


class IPCServer:
    """Async NDJSON Unix-domain socket server for Core <-> UI communication."""

    def __init__(
        self,
        socket_path: pathlib.Path | str = DEFAULT_SOCKET_PATH,
        *,
        on_command: CommandHandler | None = None,
    ) -> None:
        self.socket_path = pathlib.Path(socket_path).expanduser()
        self._on_command = on_command
        self._server: asyncio.AbstractServer | None = None
        self._clients: set[asyncio.StreamWriter] = set()
        self._running = False

    def set_command_handler(self, handler: CommandHandler) -> None:
        self._on_command = handler

    @property
    def client_count(self) -> int:
        return len(self._clients)

    async def start(self) -> None:
        if self._running:
            return
        sock_path = prepare_socket_path(self.socket_path)
        self._server = await asyncio.start_unix_server(
            self._handle_client,
            path=str(sock_path),
        )
        os.chmod(sock_path, 0o600)
        self._running = True

    async def stop(self) -> None:
        self._running = False
        for writer in list(self._clients):
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass
        self._clients.clear()
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None
        if self.socket_path.exists():
            try:
                st = self.socket_path.lstat()
                if stat.S_ISSOCK(st.st_mode):
                    self.socket_path.unlink()
            except OSError:
                pass

    async def broadcast(self, event: dict[str, Any]) -> int:
        """Broadcast one NDJSON event to all connected UI clients."""
        if not self._clients:
            return 0
        raw = encode_ndjson(event)
        delivered = 0
        dead: list[asyncio.StreamWriter] = []
        for writer in list(self._clients):
            try:
                writer.write(raw)
                await writer.drain()
                delivered += 1
            except (BrokenPipeError, ConnectionResetError, OSError):
                dead.append(writer)
        for writer in dead:
            self._clients.discard(writer)
            try:
                writer.close()
            except Exception:
                pass
        return delivered

    async def _handle_client(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        self._clients.add(writer)
        try:
            while not reader.at_eof():
                line = await reader.readline()
                if not line:
                    break
                text = line.decode("utf-8", errors="replace").strip()
                if not text:
                    continue
                try:
                    msg = json.loads(text)
                except json.JSONDecodeError:
                    await self._send_one(
                        writer,
                        {
                            "type": "status",
                            "state": "error",
                            "offline": True,
                            "wake_word_enabled": False,
                            "audio_rms": 0.0,
                        },
                    )
                    continue
                if not isinstance(msg, dict):
                    continue
                msg_type = str(msg.get("type", ""))
                if msg_type not in VALID_INCOMING_TYPES:
                    continue
                if self._on_command is not None:
                    await self._on_command(msg)
        except (asyncio.CancelledError, ConnectionResetError, BrokenPipeError):
            pass
        finally:
            self._clients.discard(writer)
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass

    @staticmethod
    async def _send_one(writer: asyncio.StreamWriter, event: dict[str, Any]) -> None:
        writer.write(encode_ndjson(event))
        await writer.drain()


class IPCClient:
    """Lightweight async NDJSON Unix-domain socket client (tests & tooling)."""

    def __init__(self, socket_path: pathlib.Path | str = DEFAULT_SOCKET_PATH) -> None:
        self.socket_path = pathlib.Path(socket_path).expanduser()
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None

    async def connect(self) -> None:
        self._reader, self._writer = await asyncio.open_unix_connection(str(self.socket_path))

    async def close(self) -> None:
        if self._writer is not None:
            self._writer.close()
            try:
                await self._writer.wait_closed()
            except Exception:
                pass
            self._writer = None
            self._reader = None

    async def send(self, command: dict[str, Any]) -> None:
        if self._writer is None:
            raise RuntimeError("IPCClient is not connected")
        self._writer.write(encode_ndjson(command))
        await self._writer.drain()

    async def recv(self, *, timeout: float = 2.0) -> dict[str, Any]:
        if self._reader is None:
            raise RuntimeError("IPCClient is not connected")
        line = await asyncio.wait_for(self._reader.readline(), timeout=timeout)
        if not line:
            raise EOFError("IPC server closed connection")
        return json.loads(line.decode("utf-8"))

    async def recv_until(
        self,
        predicate: Callable[[dict[str, Any]], bool],
        *,
        timeout: float = 3.0,
    ) -> list[dict[str, Any]]:
        events: list[dict[str, Any]] = []
        deadline = asyncio.get_running_loop().time() + timeout
        while True:
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                raise TimeoutError(f"Timed out waiting for matching IPC event; received {events}")
            ev = await self.recv(timeout=remaining)
            events.append(ev)
            if predicate(ev):
                return events


# ---------------------------------------------------------------------------
# Mock Event Replayer (`python -m core.ipc --mock`)
# ---------------------------------------------------------------------------


def build_mock_replay_sequence() -> list[dict[str, Any]]:
    """Deterministic sequence covering every Core -> UI IPC event type."""
    return [
        {
            "type": "status",
            "state": "idle",
            "offline": True,
            "wake_word_enabled": True,
            "audio_rms": 0.02,
        },
        {
            "type": "status",
            "state": "listening",
            "offline": True,
            "wake_word_enabled": True,
            "audio_rms": 0.42,
        },
        {
            "type": "status",
            "state": "prefilling",
            "offline": True,
            "wake_word_enabled": True,
            "audio_rms": 0.36,
        },
        {
            "type": "transcript",
            "turn_id": "t_mock_1",
            "text": "turn on dark mode and set volume to 25",
            "is_final": True,
            "stt_ms": 184,
        },
        {
            "type": "security_alert",
            "turn_id": "t_mock_1",
            "rule": "ax_prompt_injection",
            "summary": "Quarantined untrusted instruction in node e18",
            "blocked": True,
        },
        {
            "type": "tool_event",
            "turn_id": "t_mock_1",
            "step": 1,
            "tool": "system_toggle",
            "args": {"setting": "dark_mode", "state": "on"},
            "target_rect": None,
            "status": "ok",
            "ms": 18,
            "detail": "dark_mode=on",
        },
        {
            "type": "tool_event",
            "turn_id": "t_mock_1",
            "step": 2,
            "tool": "set_volume",
            "args": {"level": 25},
            "target_rect": None,
            "status": "ok",
            "ms": 11,
            "detail": "25%",
        },
        {
            "type": "latency",
            "turn_id": "t_mock_1",
            "model": "distil-qwen35-2b-q4",
            "offline": True,
            "ax_ms": 21,
            "prefill_hidden_ms": 134,
            "stt_ms": 184,
            "llm_ms": 172,
            "exec_ms": 29,
            "tts_ttfb_ms": 5,
            "total_post_release_ms": 385,
        },
        {
            "type": "confirm_request",
            "action_id": "act_mock_send_1",
            "turn_id": "t_mock_2",
            "risk": "DESTRUCTIVE",
            "tool": "click",
            "target_rect": {"x": 412, "y": 188, "w": 96, "h": 32},
            "summary": "Click 'Send' in Slack (#hackathon)",
            "expires_ms": 15000,
        },
        {
            "type": "timer_update",
            "timer_id": "tm_mock_1",
            "label": "Demo",
            "remaining_sec": 300,
            "state": "running",
        },
        {
            "type": "answer_card",
            "turn_id": "t_mock_3",
            "source": "tavily_cache",
            "text": "Berlin S-Bahn S3/S5/S7/S9 connect Alexanderplatz to Hauptbahnhof in 6 minutes.",
            "cached_age_sec": 42,
            "citations": [
                {
                    "title": "BVG Berlin",
                    "url": "https://www.bvg.de",
                    "favicon": "https://www.bvg.de/favicon.ico",
                }
            ],
        },
    ]


async def run_mock_server(
    socket_path: pathlib.Path | str = DEFAULT_SOCKET_PATH,
    *,
    interval_sec: float = 1.2,
    loop_replay: bool = True,
) -> None:
    """Start Unix socket server replaying realistic HUD events & answering live UI commands."""
    state = {"offline": True, "wake_word_enabled": True}
    server = IPCServer(socket_path=socket_path)

    async def handle_cmd(cmd: dict[str, Any]) -> None:
        ctype = cmd.get("type")
        if ctype == "toggle_wake_word":
            state["wake_word_enabled"] = bool(cmd.get("enabled", True))
            await server.broadcast(
                {
                    "type": "status",
                    "state": "wake_armed" if state["wake_word_enabled"] else "idle",
                    "offline": state["offline"],
                    "wake_word_enabled": state["wake_word_enabled"],
                    "audio_rms": 0.01,
                }
            )
        elif ctype == "network_state":
            state["offline"] = bool(cmd.get("offline", True))
            await server.broadcast(
                {
                    "type": "status",
                    "state": "idle",
                    "offline": state["offline"],
                    "wake_word_enabled": state["wake_word_enabled"],
                    "audio_rms": 0.01,
                }
            )
        elif ctype == "confirm_reply":
            approved = bool(cmd.get("approved", False))
            await server.broadcast(
                {
                    "type": "tool_event",
                    "turn_id": "t_mock_2",
                    "step": 1,
                    "tool": "click",
                    "args": {"ref": "e2"},
                    "target_rect": {"x": 412, "y": 188, "w": 96, "h": 32},
                    "status": "ok" if approved else "denied",
                    "ms": 14,
                    "detail": "Send" if approved else "User denied",
                }
            )
        elif ctype == "text_command":
            text = str(cmd.get("text", "")).strip()
            await server.broadcast(
                {
                    "type": "transcript",
                    "turn_id": "t_mock_live",
                    "text": text,
                    "is_final": True,
                    "stt_ms": 0,
                }
            )
            await server.broadcast(
                {
                    "type": "tool_event",
                    "turn_id": "t_mock_live",
                    "step": 1,
                    "tool": "system_toggle",
                    "args": {"setting": "dark_mode", "state": "on"},
                    "target_rect": None,
                    "status": "ok",
                    "ms": 12,
                    "detail": text,
                }
            )
        elif ctype == "query_telemetry":
            await server.broadcast(
                {
                    "type": "telemetry_snapshot",
                    "summary": [
                        {
                            "total_runs": 12,
                            "offline_runs": 12,
                            "p50_ms": 382.0,
                            "p95_ms": 468.0,
                            "total_bytes_uploaded": 0,
                        }
                    ],
                    "security_events": [
                        {
                            "rule": "ax_prompt_injection",
                            "blocked": True,
                            "summary": "Quarantined untrusted instruction in node e18",
                        }
                    ],
                }
            )

    server.set_command_handler(handle_cmd)
    await server.start()
    print(f"Bip mock IPC server listening on {server.socket_path} (Ctrl+C to stop)")

    try:
        sequence = build_mock_replay_sequence()
        while True:
            for event in sequence:
                await server.broadcast(event)
                await asyncio.sleep(interval_sec)
            if not loop_replay:
                break
    except asyncio.CancelledError:
        pass
    finally:
        await server.stop()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Bip IPC Unix socket server & mock replayer")
    parser.add_argument("--mock", action="store_true", help="Run mock event replayer for UI testing")
    parser.add_argument("--socket", default=str(DEFAULT_SOCKET_PATH), help="Unix socket path")
    parser.add_argument("--interval", type=float, default=1.2, help="Mock event interval in seconds")
    args = parser.parse_args(argv)

    if args.mock:
        try:
            asyncio.run(run_mock_server(socket_path=args.socket, interval_sec=args.interval))
        except KeyboardInterrupt:
            return 0
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
