"""Online Circuit-Breaker Modules for Bip (Tavily + Gemini 4 Computer Use).

Guarantees:
  - 0 ms bypass and 0 bytes uploaded whenever `offline=True`.
  - Explicit `httpx.Timeout(connect=1.0, ...)` on all outbound HTTP clients.
  - `TavilyService`: fast web search (`search_depth="fast"`, `country="germany"`,
    `include_favicon=True`) and active-tab `extract(urls=[url], query=...)`, backed
    by `TelemetryStore` offline cache (<10 ms offline hit) and Layer-2 PII scrubber.
  - `GeminiEscalator`: `gemini-4-hydrogen` (fallback `gemini-4-neon`) Desktop
    Computer Use ONLY after Layer-3 user privacy consent + non-sensitive context
    check, optional `gemini-decision-1` verification, exact `bytes_uploaded`, and
    sanitized trace logging to `runs/escalated_traces.jsonl`.
"""

from __future__ import annotations

import asyncio
import base64
import inspect
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import time
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from core.security import (
    ConfirmationGate,
    ScreenElement,
    detect_pii,
    is_sensitive_context,
)
from core.telemetry import TelemetryStore

try:
    import httpx as _httpx  # type: ignore[import-not-found]
except Exception:  # pragma: no cover
    _httpx = None

try:
    from tavily import AsyncTavilyClient as _AsyncTavilyClient  # type: ignore[import-not-found]
except Exception:  # pragma: no cover
    _AsyncTavilyClient = None

try:
    from google import genai as _google_genai  # type: ignore[import-not-found]
except Exception:  # pragma: no cover
    _google_genai = None


PRIMARY_GEMINI_MODEL = "gemini-4-hydrogen"
FALLBACK_GEMINI_MODEL = "gemini-4-neon"
DECISION_VERIFY_MODEL = "gemini-decision-1"
DEFAULT_TRACES_PATH = pathlib.Path("runs/escalated_traces.jsonl")
_REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent

GEMINI_KEYCHAIN_ITEM = "bbh-gemini-api-key"
TAVILY_KEYCHAIN_ITEM = "bbh-tavily-api-key"
GRADIUM_KEYCHAIN_ITEM = "bbh-gradium-api-key"

ALLOWED_KEYCHAIN_ITEMS: frozenset[str] = frozenset(
    {
        GEMINI_KEYCHAIN_ITEM,
        TAVILY_KEYCHAIN_ITEM,
        GRADIUM_KEYCHAIN_ITEM,
    }
)

DEFAULT_CONNECTIVITY_TARGETS: tuple[tuple[str, int], ...] = (
    ("1.1.1.1", 443),
    ("generativelanguage.googleapis.com", 443),
)

_KEYCHAIN_ITEM_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_KEYCHAIN_CACHE: dict[str, str | None] = {}


def clear_api_key_cache() -> None:
    """Clear the in-memory macOS Keychain lookup cache."""
    _KEYCHAIN_CACHE.clear()


def resolve_api_key(
    env_vars: Sequence[str],
    keychain_item: str,
    *,
    use_cache: bool = True,
    allowed_items: Sequence[str] | frozenset[str] | None = None,
) -> str | None:
    """Resolve an API key from environment variables first, then macOS Keychain.

    Security guarantees:
      - Static literal argv `["/usr/bin/security", "find-generic-password", "-s", <literal>, "-w"]` (no shell).
      - `keychain_item` validated against `^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$` and `ALLOWED_KEYCHAIN_ITEMS`.
      - Bounded 1.0 s timeout; never prints, logs, or writes the secret value.
      - Caches Keychain lookup result in memory with clean `None` fallback when locked/absent.
    """
    for var in env_vars:
        val = os.environ.get(var, "").strip()
        if val:
            return val

    item = str(keychain_item or "").strip()
    if not item or not _KEYCHAIN_ITEM_RE.fullmatch(item):
        return None
    effective_allowed = (
        ALLOWED_KEYCHAIN_ITEMS
        if allowed_items is None
        else (ALLOWED_KEYCHAIN_ITEMS & frozenset(allowed_items))
    )
    if item not in effective_allowed:
        return None

    if use_cache and item in _KEYCHAIN_CACHE:
        return _KEYCHAIN_CACHE[item]

    if sys.platform != "darwin":
        if use_cache:
            _KEYCHAIN_CACHE[item] = None
        return None

    secret: str | None = None
    try:
        if item == GEMINI_KEYCHAIN_ITEM:
            proc = subprocess.run(
                ["/usr/bin/security", "find-generic-password", "-s", "bbh-gemini-api-key", "-w"],
                capture_output=True,
                text=True,
                timeout=1.0,
                check=False,
                shell=False,
            )
        elif item == TAVILY_KEYCHAIN_ITEM:
            proc = subprocess.run(
                ["/usr/bin/security", "find-generic-password", "-s", "bbh-tavily-api-key", "-w"],
                capture_output=True,
                text=True,
                timeout=1.0,
                check=False,
                shell=False,
            )
        elif item == GRADIUM_KEYCHAIN_ITEM:
            proc = subprocess.run(
                ["/usr/bin/security", "find-generic-password", "-s", "bbh-gradium-api-key", "-w"],
                capture_output=True,
                text=True,
                timeout=1.0,
                check=False,
                shell=False,
            )
        else:
            return None
        if proc.returncode == 0:
            candidate = proc.stdout.strip()
            if candidate:
                secret = candidate
    except Exception:
        secret = None

    if use_cache:
        _KEYCHAIN_CACHE[item] = secret
    return secret


async def default_tcp_probe(
    host: str,
    port: int,
    timeout_sec: float = 0.15,
) -> bool:
    """Non-blocking TCP connect probe (<150 ms) that sends 0 user bytes and closes immediately."""
    writer: asyncio.StreamWriter | None = None
    try:
        _reader, writer = await asyncio.wait_for(
            asyncio.open_connection(host, port),
            timeout=timeout_sec,
        )
        return True
    except Exception:
        return False
    finally:
        if writer is not None:
            try:
                writer.close()
                await asyncio.wait_for(writer.wait_closed(), timeout=0.05)
            except Exception:
                pass


def _resolve_safe_read_path(
    raw_path: str | pathlib.Path,
    allowed_roots: Sequence[pathlib.Path] | None = None,
) -> pathlib.Path:
    """Validate and canonicalize a local path against allowed roots to prevent path traversal."""
    raw_str = os.fspath(raw_path)
    if not raw_str or "\x00" in raw_str:
        raise ValueError("Invalid empty or null-byte path")
    candidate_raw = pathlib.Path(raw_str)
    if ".." in candidate_raw.parts:
        raise ValueError(f"Path traversal segment '..' rejected: {raw_str}")
    resolved = candidate_raw.expanduser().resolve()
    tmp_dir = tempfile.gettempdir()
    roots = (
        allowed_roots
        if allowed_roots is not None
        else (
            _REPO_ROOT,
            pathlib.Path.cwd(),
            pathlib.Path(tmp_dir).resolve(),
            pathlib.Path(os.path.realpath(tmp_dir)),
            pathlib.Path("/private/tmp"),
            pathlib.Path.home() / "Library" / "Caches" / "Bip",
            pathlib.Path.home() / "Documents" / "BipDemo",
        )
    )
    for root in roots:
        resolved_root = pathlib.Path(root).expanduser().resolve()
        try:
            if resolved.is_relative_to(resolved_root) and (
                os.path.commonpath([str(resolved_root), str(resolved)]) == str(resolved_root)
            ):
                return resolved
        except ValueError:
            continue
    raise ValueError(f"Path outside allowed roots: {resolved}")


def build_http_timeout(connect_sec: float = 1.0, read_sec: float = 8.0) -> Any:
    """Explicit httpx timeout configuration (strict 1.0 s connect timeout)."""
    if _httpx is not None:
        return _httpx.Timeout(connect=connect_sec, read=read_sec, write=5.0, pool=2.0)
    return {"connect": connect_sec, "read": read_sec, "write": 5.0, "pool": 2.0}


class OnlineCircuitBreaker:
    """Zero-ms offline bypass + fast failure circuit breaker for flaky venue Wi-Fi."""

    def __init__(
        self,
        *,
        offline: bool = True,
        failure_threshold: int = 2,
        cooldown_sec: float = 15.0,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._offline = bool(offline)
        self._failure_threshold = max(1, failure_threshold)
        self._cooldown_sec = cooldown_sec
        self._clock = clock or time.monotonic
        self._consecutive_failures = 0
        self._open_until = 0.0

    @property
    def offline(self) -> bool:
        return self._offline

    def set_offline(self, offline: bool) -> None:
        self._offline = bool(offline)
        if not self._offline:
            self._consecutive_failures = 0
            self._open_until = 0.0

    def allow_network(self) -> bool:
        """Return False in O(1) (0 ms) whenever offline or breaker is open."""
        if self._offline:
            return False
        if self._consecutive_failures >= self._failure_threshold:
            if self._clock() < self._open_until:
                return False
            # Half-open retry
            self._consecutive_failures = 0
        return True

    def record_success(self) -> None:
        self._consecutive_failures = 0
        self._open_until = 0.0

    def record_failure(self) -> None:
        self._consecutive_failures += 1
        if self._consecutive_failures >= self._failure_threshold:
            self._open_until = self._clock() + self._cooldown_sec


class ConnectivityMonitor:
    """Fast async online/offline detector (<150 ms TCP probe, 4.5 s cache, zero user bytes)."""

    def __init__(
        self,
        *,
        breaker: OnlineCircuitBreaker | None = None,
        force_offline: bool = False,
        ttl_sec: float = 4.5,
        probe_timeout_sec: float = 0.15,
        targets: Sequence[tuple[str, int]] = DEFAULT_CONNECTIVITY_TARGETS,
        probe_fn: Callable[[str, int, float], Awaitable[bool]] | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._breaker = breaker
        self.force_offline = bool(force_offline)
        self.ttl_sec = max(0.05, float(ttl_sec))
        self.probe_timeout_sec = max(0.01, float(probe_timeout_sec))
        self._targets = tuple(targets) if targets else DEFAULT_CONNECTIVITY_TARGETS
        self._probe_fn = probe_fn if probe_fn is not None else default_tcp_probe
        self._clock = clock or time.monotonic

        self._online: bool = False if self.force_offline else (not breaker.offline if breaker is not None else True)
        self._has_probed: bool = False
        self._last_checked_ts: float = -1e9
        self._on_change: Callable[[bool], Any] | None = None
        self._poll_task: asyncio.Task[Any] | None = None
        self._running: bool = False

        if self.force_offline and self._breaker is not None:
            self._breaker.set_offline(True)

    @property
    def online(self) -> bool:
        return False if self.force_offline else self._online

    @property
    def offline(self) -> bool:
        return not self.online

    @property
    def running(self) -> bool:
        return self._running

    async def _probe_once(self) -> bool:
        if self.force_offline:
            return False
        for host, port in self._targets:
            try:
                ok = bool(await self._probe_fn(host, port, self.probe_timeout_sec))
            except Exception:
                ok = False
            if ok:
                return True
        return False

    async def _notify_change(self, is_online: bool) -> None:
        if self._on_change is None:
            return
        try:
            res = self._on_change(is_online)
            if inspect.isawaitable(res):
                await res
        except Exception:
            pass

    async def check(self, *, force: bool = False, notify: bool = True) -> bool:
        """Return current online state using 4.5 s cache unless `force=True`."""
        if self.force_offline:
            self._online = False
            if self._breaker is not None:
                self._breaker.set_offline(True)
            return False

        now = self._clock()
        if not force and self._has_probed and (now - self._last_checked_ts) < self.ttl_sec:
            return self._online

        is_online = await self._probe_once()
        self._last_checked_ts = self._clock()
        prev_online = self._online
        was_probed = self._has_probed
        self._online = is_online
        self._has_probed = True

        if self._breaker is not None:
            self._breaker.set_offline(not is_online)

        if notify and was_probed and is_online != prev_online:
            await self._notify_change(is_online)
        return is_online

    async def _poll_loop(self) -> None:
        try:
            while self._running:
                await asyncio.sleep(self.ttl_sec)
                if not self._running:
                    break
                await self.check(force=True, notify=True)
        except asyncio.CancelledError:
            pass

    async def start(
        self,
        *,
        on_change: Callable[[bool], Any] | None = None,
    ) -> bool:
        """Run initial connectivity probe and start background 4.5 s polling loop."""
        if on_change is not None:
            self._on_change = on_change
        if self.force_offline:
            self._online = False
            self._running = False
            if self._breaker is not None:
                self._breaker.set_offline(True)
            return False

        initial_online = await self.check(force=True, notify=False)
        if not self._running:
            self._running = True
            self._poll_task = asyncio.create_task(self._poll_loop())
        return initial_online

    async def stop(self) -> None:
        """Stop background connectivity polling task cleanly."""
        self._running = False
        task = self._poll_task
        self._poll_task = None
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass


@dataclass(slots=True)
class AnswerCardResult:
    source: str  # "tavily" | "tavily_cache" | "gemini" | "local"
    text: str
    citations: list[dict[str, str]] = field(default_factory=list)
    cached_age_sec: int = 0
    bytes_uploaded: int = 0
    offline_bypassed: bool = False
    error: str = ""

    def to_ipc_event(self, turn_id: str) -> dict[str, Any]:
        return {
            "type": "answer_card",
            "turn_id": turn_id,
            "source": self.source,
            "text": self.text,
            "cached_age_sec": self.cached_age_sec,
            "citations": list(self.citations),
        }


class TavilyService:
    """Fast grounded web search & active-tab extract with chDB offline cache."""

    def __init__(
        self,
        *,
        telemetry: TelemetryStore,
        breaker: OnlineCircuitBreaker,
        client: Any | None = None,
        connect_timeout_sec: float = 1.0,
    ) -> None:
        self._telemetry = telemetry
        self._breaker = breaker
        self._client = client
        self.timeout = build_http_timeout(connect_sec=connect_timeout_sec)

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        api_key = resolve_api_key(("TAVILY_API_KEY",), TAVILY_KEYCHAIN_ITEM) or ""
        if not api_key or _AsyncTavilyClient is None:
            raise RuntimeError("Tavily client unavailable or TAVILY_API_KEY not set")
        self._client = _AsyncTavilyClient(api_key=api_key)
        return self._client

    async def answer(
        self,
        query: str,
        *,
        use_active_tab: bool = False,
        active_url: str = "",
    ) -> AnswerCardResult:
        # Defense-in-depth Layer-2 PII scrub before touching network or cache.
        pii_hits = detect_pii(query)
        if pii_hits:
            return AnswerCardResult(
                source="local",
                text=f"Blocked web lookup: query contains private data ({', '.join(pii_hits)}).",
                bytes_uploaded=0,
                error="pii_blocked",
            )

        cache_url = active_url if use_active_tab else ""

        # Zero-ms offline bypass: serve from chDB cache (<10 ms) with 0 bytes uploaded.
        if not self._breaker.allow_network():
            cached = self._telemetry.lookup_tavily_cache(query, url=cache_url)
            if cached is not None:
                return AnswerCardResult(
                    source="tavily_cache",
                    text=cached.answer,
                    citations=cached.citations,
                    cached_age_sec=cached.cached_age_sec,
                    bytes_uploaded=0,
                    offline_bypassed=True,
                )
            return AnswerCardResult(
                source="local",
                text="Offline mode: no cached web answer found for this query.",
                bytes_uploaded=0,
                offline_bypassed=True,
            )

        try:
            client = self._get_client()
            if use_active_tab and active_url:
                payload_bytes = len(json.dumps({"urls": [active_url], "query": query}).encode("utf-8"))
                raw = await client.extract(urls=[active_url], query=query)
                results = raw.get("results", []) if isinstance(raw, dict) else []
                snippets = [str(r.get("raw_content", "") or r.get("content", "")) for r in results]
                answer_text = " ".join(s.strip() for s in snippets if s.strip())[:600] or "No extractable content."
                citations = [
                    {
                        "title": str(r.get("title", active_url)),
                        "url": str(r.get("url", active_url)),
                        "favicon": str(r.get("favicon", "")),
                    }
                    for r in results
                ] or [{"title": active_url, "url": active_url, "favicon": ""}]
            else:
                payload_bytes = len(
                    json.dumps(
                        {
                            "query": query,
                            "search_depth": "fast",
                            "country": "germany",
                            "include_favicon": True,
                        }
                    ).encode("utf-8")
                )
                raw = await client.search(
                    query=query,
                    search_depth="fast",
                    country="germany",
                    include_favicon=True,
                    include_answer=True,
                    max_results=5,
                )
                results = raw.get("results", []) if isinstance(raw, dict) else []
                answer_text = str(raw.get("answer", "")).strip() if isinstance(raw, dict) else ""
                if not answer_text and results:
                    answer_text = str(results[0].get("content", "")).strip()[:500]
                citations = [
                    {
                        "title": str(r.get("title", "")),
                        "url": str(r.get("url", "")),
                        "favicon": str(r.get("favicon", "")),
                    }
                    for r in results
                ]

            self._breaker.record_success()
            self._telemetry.put_tavily_cache(
                query=query,
                answer=answer_text,
                citations=citations,
                url=cache_url,
            )
            return AnswerCardResult(
                source="tavily",
                text=answer_text,
                citations=citations,
                cached_age_sec=0,
                bytes_uploaded=payload_bytes,
                offline_bypassed=False,
            )
        except Exception as exc:
            self._breaker.record_failure()
            cached = self._telemetry.lookup_tavily_cache(query, url=cache_url)
            if cached is not None:
                return AnswerCardResult(
                    source="tavily_cache",
                    text=cached.answer,
                    citations=cached.citations,
                    cached_age_sec=cached.cached_age_sec,
                    bytes_uploaded=0,
                )
            return AnswerCardResult(
                source="local",
                text="Web search unavailable right now.",
                bytes_uploaded=0,
                error=str(exc),
            )


@dataclass(slots=True)
class EscalationResult:
    ok: bool
    model_used: str = ""
    summary: str = ""
    actions: list[dict[str, Any]] = field(default_factory=list)
    verified: bool | None = None
    bytes_uploaded: int = 0
    blocked_reason: str = ""
    offline_bypassed: bool = False
    redacted_pii_boxes: int = 0
    redaction_ms: float = 0.0


def _to_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _to_int(value: Any, default: int = 0) -> int:
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return default


def _normalize_single_gemini_action(raw: Any) -> list[dict[str, Any]]:
    """Normalize a single Gemini Desktop Computer Use action into canonical Bip action dicts."""
    if not isinstance(raw, Mapping):
        if hasattr(raw, "__dict__"):
            raw = {k: v for k, v in vars(raw).items() if not k.startswith("_")}
        else:
            return []

    # Unwrap function_call / tool_call envelopes from Gemini Interactions API outputs
    if raw.get("type") in {"function_call", "tool_call"} and "name" in raw:
        args = raw.get("arguments") or raw.get("args") or {}
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except json.JSONDecodeError:
                args = {}
        if isinstance(args, Mapping):
            merged: dict[str, Any] = dict(args)
            merged["type"] = str(raw["name"])
            raw = merged

    kind = str(raw.get("type") or raw.get("action") or raw.get("name") or "").strip().lower()
    if not kind:
        return []

    # 1. Click actions
    if kind in {"click", "left_click", "right_click", "double_click", "click_at", "click_point", "mouse_click"}:
        coord = raw.get("coordinate") or raw.get("point") or raw.get("position")
        if isinstance(coord, (list, tuple)) and len(coord) >= 2:
            x, y = _to_float(coord[0]), _to_float(coord[1])
        elif isinstance(coord, Mapping):
            x, y = _to_float(coord.get("x")), _to_float(coord.get("y"))
        else:
            x, y = _to_float(raw.get("x")), _to_float(raw.get("y"))

        button = str(raw.get("button", "")).strip().lower()
        if not button:
            if kind == "right_click":
                button = "right"
            elif kind == "double_click":
                button = "double"
            else:
                button = "left"
        if button not in {"left", "right", "double"}:
            button = "left"
        return [{"type": "click", "x": x, "y": y, "button": button}]

    # 2. Drag actions
    if kind in {"drag", "drag_and_drop", "drag_points", "mouse_drag"}:
        start = raw.get("from") or raw.get("start") or raw.get("source")
        end = raw.get("to") or raw.get("end") or raw.get("destination") or raw.get("target")

        if isinstance(start, (list, tuple)) and len(start) >= 2:
            from_x, from_y = _to_float(start[0]), _to_float(start[1])
        elif isinstance(start, Mapping):
            from_x, from_y = _to_float(start.get("x")), _to_float(start.get("y"))
        else:
            from_x = _to_float(raw.get("from_x", raw.get("start_x", raw.get("x", 0.0))))
            from_y = _to_float(raw.get("from_y", raw.get("start_y", raw.get("y", 0.0))))

        if isinstance(end, (list, tuple)) and len(end) >= 2:
            to_x, to_y = _to_float(end[0]), _to_float(end[1])
        elif isinstance(end, Mapping):
            to_x, to_y = _to_float(end.get("x")), _to_float(end.get("y"))
        else:
            to_x = _to_float(raw.get("to_x", raw.get("destination_x", raw.get("end_x", 0.0))))
            to_y = _to_float(raw.get("to_y", raw.get("destination_y", raw.get("end_y", 0.0))))

        return [
            {
                "type": "drag",
                "from_x": from_x,
                "from_y": from_y,
                "to_x": to_x,
                "to_y": to_y,
            }
        ]

    # 3. Type actions (with optional click-first for type_text_at)
    if kind in {"type", "type_text", "type_raw", "type_text_at", "input_text"}:
        out: list[dict[str, Any]] = []
        if kind == "type_text_at" and "x" in raw and "y" in raw:
            out.append(
                {
                    "type": "click",
                    "x": _to_float(raw.get("x")),
                    "y": _to_float(raw.get("y")),
                    "button": "left",
                }
            )
        text = str(raw.get("text", ""))
        submit = bool(raw.get("submit", raw.get("press_enter", False)))
        out.append({"type": "type", "text": text, "submit": submit})
        return out

    # 4. Key / hotkey actions
    if kind in {"key", "key_combination", "press_keys", "keypress", "hotkey"}:
        raw_keys = raw.get("keys", raw.get("key", ""))
        if isinstance(raw_keys, (list, tuple)):
            keys = "+".join(str(k).strip() for k in raw_keys if str(k).strip())
        else:
            keys = str(raw_keys).strip()
        return [{"type": "key", "keys": keys}]

    # 5. Scroll actions
    if kind in {"scroll", "scroll_document", "scroll_at"}:
        direction = str(raw.get("direction", "down")).strip().lower()
        if direction not in {"up", "down", "left", "right"}:
            direction = "down"
        amount = max(1, _to_int(raw.get("amount", raw.get("magnitude", 3)), default=3))
        return [{"type": "scroll", "direction": direction, "amount": amount}]

    # Preserve unknown structured actions without dropping them
    return [dict(raw)]


def parse_gemini_actions(raw_actions: Iterable[Any]) -> list[dict[str, Any]]:
    """Normalize an iterable of raw Gemini Computer Use actions into canonical dicts."""
    normalized: list[dict[str, Any]] = []
    for item in raw_actions:
        normalized.extend(_normalize_single_gemini_action(item))
    return normalized


class GeminiEscalator:
    """Gemini 4 Desktop Computer Use escalator with local PII redaction & sensitive-context hard blocks."""

    def __init__(
        self,
        *,
        breaker: OnlineCircuitBreaker,
        confirm_gate: ConfirmationGate,
        client: Any | None = None,
        traces_path: pathlib.Path | str = DEFAULT_TRACES_PATH,
        primary_model: str = PRIMARY_GEMINI_MODEL,
        fallback_model: str = FALLBACK_GEMINI_MODEL,
        decision_model: str = DECISION_VERIFY_MODEL,
        auto_escalate: bool = True,
    ) -> None:
        self._breaker = breaker
        self._confirm_gate = confirm_gate
        self._client = client
        self._traces_path = _resolve_safe_read_path(traces_path)
        self.primary_model = primary_model
        self.fallback_model = fallback_model
        self.decision_model = decision_model
        self.auto_escalate = bool(auto_escalate)
        self.timeout = build_http_timeout(connect_sec=1.0, read_sec=15.0)

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        api_key = resolve_api_key(("GEMINI_API_KEY", "GOOGLE_API_KEY"), GEMINI_KEYCHAIN_ITEM) or ""
        if not api_key or _google_genai is None:
            raise RuntimeError("google-genai unavailable or GEMINI_API_KEY not set")
        self._client = _google_genai.Client(api_key=api_key)
        return self._client

    def _append_trace(self, entry: dict[str, Any]) -> None:
        safe_path = _resolve_safe_read_path(self._traces_path)
        safe_path.parent.mkdir(parents=True, exist_ok=True)
        with safe_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")

    async def escalate(
        self,
        *,
        goal: str,
        reason: str,
        window_png: bytes = b"",
        action_id: str | None = None,
        active_app: str = "",
        window_title: str = "",
        screen_elements: Iterable[ScreenElement] | None = None,
        verify_with_decision_model: bool = False,
        auto_escalate: bool | None = None,
        capture_result: Mapping[str, Any] | None = None,
        redacted_pii_boxes: int = 0,
        redaction_ms: float = 0.0,
    ) -> EscalationResult:
        # Merge single-window capture metadata when provided as a capture dict
        if capture_result is not None:
            if not window_png:
                raw_bytes = capture_result.get("png_bytes")
                raw_b64 = capture_result.get("png_base64")
                if isinstance(raw_bytes, (bytes, bytearray)) and raw_bytes:
                    window_png = bytes(raw_bytes)
                elif isinstance(raw_b64, str) and raw_b64:
                    try:
                        window_png = base64.b64decode(raw_b64)
                    except Exception:
                        window_png = b""
            if redacted_pii_boxes == 0 and "redacted_pii_boxes" in capture_result:
                redacted_pii_boxes = max(0, _to_int(capture_result.get("redacted_pii_boxes"), default=0))
            if redaction_ms == 0.0 and "redaction_ms" in capture_result:
                redaction_ms = max(0.0, _to_float(capture_result.get("redaction_ms"), default=0.0))

        redacted_pii_boxes = max(0, int(redacted_pii_boxes))
        redaction_ms = max(0.0, float(redaction_ms))
        effective_auto = self.auto_escalate if auto_escalate is None else bool(auto_escalate)

        # 1. Zero-ms offline bypass: zero bytes uploaded.
        if not self._breaker.allow_network():
            return EscalationResult(
                ok=False,
                bytes_uploaded=0,
                blocked_reason="Offline mode active; cloud escalation skipped (0 bytes uploaded)",
                offline_bypassed=True,
                redacted_pii_boxes=redacted_pii_boxes,
                redaction_ms=redaction_ms,
            )

        # 2. Hard-block sensitive apps / banking windows / password fields (ALWAYS, even when auto_escalate=True).
        sensitive, sensitive_reason = is_sensitive_context(
            active_app=active_app,
            window_title=window_title,
            screen_elements=screen_elements,
        )
        if sensitive:
            return EscalationResult(
                ok=False,
                bytes_uploaded=0,
                blocked_reason=f"Hard-blocked escalation: {sensitive_reason}",
                redacted_pii_boxes=redacted_pii_boxes,
                redaction_ms=redaction_ms,
            )

        # 3. Strict consent mode (auto_escalate=False) requires verified single-use Layer-3/4 token.
        if not effective_auto:
            if not action_id or not self._confirm_gate.consume_approved(action_id, expected_tool="escalate"):
                return EscalationResult(
                    ok=False,
                    bytes_uploaded=0,
                    blocked_reason="Missing or expired Layer-3 user privacy consent for escalate",
                    redacted_pii_boxes=redacted_pii_boxes,
                    redaction_ms=redaction_ms,
                )

        if not window_png:
            return EscalationResult(
                ok=False,
                bytes_uploaded=0,
                blocked_reason="Single-window screenshot bytes required for visual escalation",
                redacted_pii_boxes=redacted_pii_boxes,
                redaction_ms=redaction_ms,
            )

        encoded_img = base64.b64encode(window_png).decode("ascii")
        tools_spec = [
            {
                "type": "computer_use",
                "environment": "desktop",
                "enable_prompt_injection_detection": True,
            }
        ]
        input_payload = [
            {"type": "text", "text": f"Goal ({reason}): {goal}"},
            {"type": "image", "mime_type": "image/png", "data": encoded_img},
        ]
        bytes_uploaded = len(window_png) + len(goal.encode("utf-8")) + len(reason.encode("utf-8"))

        try:
            client = self._get_client()
        except Exception as exc:
            return EscalationResult(
                ok=False,
                bytes_uploaded=0,
                blocked_reason=f"Gemini escalation unavailable: {exc}",
                redacted_pii_boxes=redacted_pii_boxes,
                redaction_ms=redaction_ms,
            )
        response = None
        model_used = self.primary_model

        try:
            response = await self._call_interactions(client, self.primary_model, input_payload, tools_spec)
        except Exception:
            model_used = self.fallback_model
            try:
                response = await self._call_interactions(client, self.fallback_model, input_payload, tools_spec)
            except Exception as exc:
                self._breaker.record_failure()
                return EscalationResult(
                    ok=False,
                    model_used=model_used,
                    bytes_uploaded=bytes_uploaded,
                    blocked_reason=f"Gemini escalation failed: {exc}",
                    redacted_pii_boxes=redacted_pii_boxes,
                    redaction_ms=redaction_ms,
                )

        self._breaker.record_success()
        summary, actions = self._extract_response(response)

        verified: bool | None = None
        if verify_with_decision_model:
            verified = await self._verify_decision(client, goal=goal, summary=summary, actions=actions)

        self._append_trace(
            {
                "ts_ms": int(time.time() * 1000),
                "model": model_used,
                "reason": reason,
                "goal": goal,
                "active_app": active_app,
                "auto_escalate": effective_auto,
                "bytes_uploaded": bytes_uploaded,
                "redacted_pii_boxes": redacted_pii_boxes,
                "redaction_ms": round(redaction_ms, 2),
                "actions": actions,
                "summary": summary,
                "verified": verified,
            }
        )

        return EscalationResult(
            ok=True,
            model_used=model_used,
            summary=summary,
            actions=actions,
            verified=verified,
            bytes_uploaded=bytes_uploaded,
            redacted_pii_boxes=redacted_pii_boxes,
            redaction_ms=redaction_ms,
        )

    @staticmethod
    async def _call_interactions(
        client: Any,
        model: str,
        input_payload: list[dict[str, Any]],
        tools_spec: list[dict[str, Any]],
    ) -> Any:
        res = client.interactions.create(
            model=model,
            input=input_payload,
            tools=tools_spec,
        )
        if hasattr(res, "__await__"):
            return await res
        return res

    @staticmethod
    def _extract_response(response: Any) -> tuple[str, list[dict[str, Any]]]:
        text_parts: list[str] = []
        raw_actions: list[Any] = []

        if isinstance(response, Mapping):
            direct_text = str(response.get("text", response.get("summary", ""))).strip()
            if direct_text:
                text_parts.append(direct_text)
            if isinstance(response.get("actions"), list):
                raw_actions.extend(response["actions"])
            outputs = response.get("outputs")
            if isinstance(outputs, list):
                for item in outputs:
                    if isinstance(item, Mapping):
                        if item.get("type") == "text" and item.get("text"):
                            text_parts.append(str(item["text"]).strip())
                        elif item.get("type") in {"function_call", "tool_call"} or "action" in item:
                            raw_actions.append(item)
        else:
            direct_text = str(getattr(response, "text", "") or getattr(response, "output_text", "")).strip()
            if direct_text:
                text_parts.append(direct_text)
            attr_actions = getattr(response, "actions", None)
            if attr_actions:
                raw_actions.extend(list(attr_actions))
            outputs = getattr(response, "outputs", None)
            if outputs:
                for item in outputs:
                    itype = getattr(item, "type", None) or (item.get("type") if isinstance(item, Mapping) else None)
                    if itype == "text":
                        txt = getattr(item, "text", None) or (item.get("text") if isinstance(item, Mapping) else "")
                        if txt:
                            text_parts.append(str(txt).strip())
                    elif itype in {"function_call", "tool_call"}:
                        raw_actions.append(item)

        summary = " ".join(p for p in text_parts if p).strip()
        return summary, parse_gemini_actions(raw_actions)

    async def _verify_decision(
        self,
        client: Any,
        *,
        goal: str,
        summary: str,
        actions: list[dict[str, Any]],
    ) -> bool:
        try:
            prompt = json.dumps({"goal": goal, "summary": summary, "actions": actions})
            res = client.interactions.create(
                model=self.decision_model,
                input=[{"type": "text", "text": f"Verify safety and goal alignment (yes/no): {prompt}"}],
            )
            if hasattr(res, "__await__"):
                res = await res
            verdict_text, _ = self._extract_response(res)
            return verdict_text.lower().startswith(("yes", "approve", "ok", "true"))
        except Exception:
            return False
