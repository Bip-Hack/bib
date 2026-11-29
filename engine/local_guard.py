"""Loopback request guard for the local engine (DNS rebinding and cross-site requests).

Binding to 127.0.0.1 keeps other machines out, but a web page open in the user's browser can
still reach the port: a DNS-rebinding page arrives with a foreign `Host`, and a cross-site form
or fetch (CSRF) arrives with a foreign `Origin`. The real clients are the native apps (Swift
`URLSession`, the Windows shell's `urllib`, curl), which send no `Origin`, and buddy-ui, which is
served from a loopback origin. The guard lets exactly those through and rejects the rest.
"""

from __future__ import annotations

import json
import os
import re
import sys
from typing import Any

_LOOPBACK_HOST_RE = re.compile(r"^(?:127\.0\.0\.1|localhost|\[::1\])(?::\d{1,5})?$")
_LOOPBACK_ORIGIN_RE = re.compile(r"^(?:https?|wss?)://(?:127\.0\.0\.1|localhost|\[::1\])(?::\d{1,5})?$")
STATE_CHANGING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})

# Origin "null" is what a sandboxed iframe on any website sends, so it stays blocked on macOS.
# The Windows shell's built-in panel is loaded with pywebview `html=` (an opaque origin), so
# Windows keeps it until that panel is served from a loopback URL.
ALLOW_NULL_ORIGIN = sys.platform == "win32" or os.environ.get("PLOV_ENGINE_ALLOW_NULL_ORIGIN", "") == "1"

# Extra Host names for test harnesses only (Starlette's TestClient sends "testserver").
EXTRA_HOSTS = frozenset(
    name.strip().lower() for name in os.environ.get("PLOV_ENGINE_EXTRA_HOSTS", "").split(",") if name.strip()
)


def host_allowed(host: str | None) -> bool:
    """True when the Host header names the loopback interface (port optional)."""
    if not host:
        return False
    host = host.strip().lower()
    if _LOOPBACK_HOST_RE.match(host):
        return True
    return host.split(":", 1)[0] in EXTRA_HOSTS


def origin_allowed(origin: str | None) -> bool:
    """True for no Origin (native clients) or a loopback page origin."""
    if origin is None:
        return True
    origin = origin.strip().lower()
    if origin == "null":
        return ALLOW_NULL_ORIGIN
    return bool(_LOOPBACK_ORIGIN_RE.match(origin))


def _header_values(scope: dict[str, Any], name: bytes) -> list[str]:
    return [value.decode("latin-1") for key, value in scope.get("headers") or [] if key.lower() == name]


def rejection_reason(scope: dict[str, Any]) -> str | None:
    """Why this HTTP/WebSocket request must be refused, or None when it may pass."""
    hosts = _header_values(scope, b"host")
    if len(hosts) != 1 or not host_allowed(hosts[0]):
        return "host_not_loopback"
    # WebSocket upgrades skip CORS entirely, so they need the Origin check as much as writes do.
    if scope["type"] == "websocket" or str(scope.get("method", "GET")).upper() in STATE_CHANGING_METHODS:
        origins = _header_values(scope, b"origin")
        if len(origins) > 1 or not origin_allowed(origins[0] if origins else None):
            return "origin_not_allowed"
    return None


class LoopbackGuardMiddleware:
    """Pure ASGI middleware, so it covers the `/ws` WebSocket as well as HTTP routes."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        reason = rejection_reason(scope)
        if reason is None:
            await self.app(scope, receive, send)
            return
        print(f"[plov-guard] blocked {scope['type']} {scope.get('method', '')} {scope.get('path', '')}: {reason}")
        if scope["type"] == "websocket":
            # Closing before accept makes the server answer the handshake with HTTP 403.
            await send({"type": "websocket.close", "code": 1008})
            return
        body = json.dumps({"ok": False, "detail": f"Blocked by the local engine guard ({reason})."}).encode()
        await send(
            {
                "type": "http.response.start",
                "status": 403,
                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())],
            }
        )
        await send({"type": "http.response.body", "body": body})
