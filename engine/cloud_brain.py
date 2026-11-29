"""Optional Cloud Brain (Gemini / Anthropic) with explicit Brain modes and offline handoff.

Core contract:
- Local offline models handle all tasks by default (`brain_mode="offline"`, `enabled=False`).
- Three explicit Brain modes:
  - `offline`: Local 2B/8B only (default, 0 cloud bytes).
  - `gemini`: Online — Gemini 3.5 Flash for decisions/answers, Gemini 4 Neon for hard cases.
  - `auto`: Local first; uses Gemini when Wi-Fi is on and the task is hard or local confidence is low.
- Private/PII prompts, voice turns, lasso, and Teach Mode ALWAYS stay 100% local.
- Safety approvals and 2FA freeze ALWAYS stay local in host code and ALWAYS apply.
- API keys live only in process memory (pushed from macOS Keychain over 127.0.0.1) or local
  gitignored `.env` — never written to disk, never logged, never returned in GET responses,
  and never placed in URLs.
- When Wi-Fi drops or a cloud call cannot reach the network, BIP immediately falls back to
  local models (`handoff_status="offline_fallback"`) with zero crash, and automatically
  resumes Cloud Brain (`handoff_status="resumed_online"`) the moment Wi-Fi returns.
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass
from typing import Any, Literal

import httpx

BrainMode = Literal["offline", "gemini", "auto"]
CloudProvider = Literal["anthropic", "gemini"]
CloudRoutingMode = Literal["auto_reasoning", "explicit_only"]
CloudHandoffState = Literal[
    "disabled",
    "unconfigured",
    "cloud_ready",
    "cloud_online",
    "offline_fallback",
    "resumed_online",
]

DEFAULT_ANTHROPIC_MODEL = "claude-opus-5-5"
DEFAULT_GEMINI_FAST_MODEL = "gemini-3.5-flash"
DEFAULT_GEMINI_HARD_MODEL = "gemini-4-neon"

ANTHROPIC_MESSAGES_URL = os.environ.get(
    "ANTHROPIC_API_URL", "https://api.anthropic.com/v1/messages"
)
ANTHROPIC_VERSION = "2023-06-01"

GEMINI_API_BASE = os.environ.get(
    "GEMINI_API_BASE", "https://generativelanguage.googleapis.com/v1beta/models"
)
GEMINI_FALLBACK_CHAIN: tuple[str, ...] = (
    "gemini-3.5-flash",
    "gemini-3.1-flash-lite",
)

ANTHROPIC_MODEL_LABELS: dict[str, str] = {
    "claude-opus-5-5": "Claude Opus 5.5",
    "claude-sonnet-4-5": "Claude Sonnet 4.5",
}

GEMINI_MODEL_LABELS: dict[str, str] = {
    "gemini-3.5-flash": "Gemini 3.5 Flash",
    "gemini-4-neon": "Gemini 4 Neon",
    "gemini-3.1-flash-lite": "Gemini 3.1 Flash-Lite",
}

# Frozen Contract v2 decision schema in Gemini OpenAPI responseSchema format.
_GEMINI_DECISION_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "action": {
            "type": "STRING",
            "enum": [
                "click",
                "type",
                "hotkey",
                "scroll",
                "point",
                "answer",
                "web_search",
                "confirm_2fa",
                "done",
            ],
        },
        "target_id": {"type": "INTEGER", "nullable": True},
        "text": {"type": "STRING", "nullable": True},
        "keys": {"type": "STRING", "nullable": True},
        "query": {"type": "STRING", "nullable": True},
        "risk": {"type": "STRING", "enum": ["safe", "high_2fa"]},
    },
    "required": ["action", "target_id", "text", "keys", "query", "risk"],
}

_ALLOWED_DECISION_ACTIONS = frozenset(
    {"click", "type", "hotkey", "scroll", "point", "answer", "web_search", "confirm_2fa", "done"}
)

# Explicit opt-in triggers where the user directly asks the cloud model.
_EXPLICIT_CLOUD_RE = re.compile(
    r"(?:^\s*(?:ask\s+(?:claude|opus|cloud|gemini)|use\s+(?:cloud|claude|opus|gemini)|"
    r"claude\s*:|opus\s*:|cloud\s*:|gemini\s*:|frag\s+(?:claude|opus|gemini|die\s+cloud))\b"
    r"|\b(?:ask\s+claude\s+opus|using\s+claude|with\s+claude\s+opus|via\s+cloud\s+brain)\b)",
    re.IGNORECASE,
)

# Strip leading explicit prefixes before sending the user's actual question.
_EXPLICIT_PREFIX_STRIP_RE = re.compile(
    r"^\s*(?:please\s+)?(?:ask\s+(?:claude(?:\s+opus(?:\s+5\.5)?)?|opus|cloud(?:\s+brain)?|gemini)|"
    r"use\s+(?:cloud(?:\s+brain)?|claude|opus|gemini)|"
    r"frag\s+(?:claude|opus|gemini|die\s+cloud)|"
    r"(?:claude|opus|cloud|gemini)\s*:)\s*(?:to\s+|about\s+)?",
    re.IGNORECASE,
)

# Desktop UI / fast computer-use actions that MUST stay local on Apple Silicon.
_LOCAL_COMPUTER_USE_RE = re.compile(
    r"\b(?:click|double[\s-]?click|press|tap|type\s+|enter\s+|hotkey|shortcut|scroll|"
    r"point\s+(?:at|to)|highlight|show\s+me\s+(?:where|the\s+button|the\s+menu|the\s+tab)|"
    r"where\s+is\s+(?:the\s+)?(?:button|menu|tab|search|export|send|settings|icon|field|close|save)|"
    r"open\s+(?:finder|safari|chrome|terminal|xcode|settings|mail|notes|slack|figma)|"
    r"switch\s+to|close\s+(?:this\s+)?(?:tab|window)|minimize|maximize|screenshot|"
    r"teach\s+me\s+how\s+to\s+(?:click|export|use\s+this)|chess|stockfish|empty\s+trash|"
    r"klick(?:e|en)?\s+auf|zeig(?:e)?\s+mir\s+(?:den\s+button|das\s+menü))\b",
    re.IGNORECASE,
)

# Private / sensitive / PII content that MUST stay 100% local and never reach any cloud API.
_PRIVATE_OR_PII_RE = re.compile(
    r"(?:\b(?:tvly|sk|ghp|gho|xox[baprs]|AIza|AQ\.[A-Za-z0-9_-]{8,})[-_A-Za-z0-9]{6,}\b"
    r"|\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"
    r"|\b[A-Z]{2}\d{2}(?:[\s-]?[A-Z0-9]{4}){3,6}\b"
    r"|\b(?:\d[\s-]?){13,19}\b"
    r"|\b(?:password|passwort|pin\s+code|secret\s+key|private\s+key|seed\s+phrase|"
    r"bank\s+account|kontonummer|steuer|tax\s+return|medical\s+record|arztbrief|diagnosis|"
    r"befund|patient|salary|gehalt|ssn|social\s+security|confidential|ndas?|keep\s+(?:this\s+)?private|locally\s+only)\b)",
    re.IGNORECASE,
)

# Deep / long reasoning signals eligible for Cloud Brain in `auto_reasoning` mode.
_LONG_REASONING_RE = re.compile(
    r"\b(?:architect(?:ure)?|trade[\s-]?offs?|in[\s-]?depth|deep\s+dive|comprehensive|"
    r"compare\s+and\s+contrast|critique|proof|theorem|derive|formal\s+verification|"
    r"system\s+design|design\s+doc|rfc|strategy|essay|write\s+a\s+detailed|"
    r"explain\s+(?:in\s+detail|the\s+nuances|the\s+implications)|analyze\s+the\s+(?:pros|cons|risks)|"
    r"ausführlich|tiefgehend|architektur|vergleich(?:e)?\s+ausführlich)\b",
    re.IGNORECASE,
)

LONG_REASONING_WORD_THRESHOLD = 18


def default_gemini_model() -> str:
    """Read Gemini hard/primary model name from GEMINI_MODEL env var."""
    raw = os.environ.get("GEMINI_MODEL", "").strip()
    return raw or DEFAULT_GEMINI_HARD_MODEL


def default_gemini_hard_model() -> str:
    """Hard-case Gemini model (Neon by default, overridable via GEMINI_MODEL)."""
    return default_gemini_model()


def display_name_for_model(provider: CloudProvider, model: str) -> str:
    cleaned = (model or "").strip()
    if provider == "anthropic":
        return ANTHROPIC_MODEL_LABELS.get(cleaned, cleaned or "Claude Opus 5.5")
    return GEMINI_MODEL_LABELS.get(cleaned, cleaned or "Gemini 3.5 Flash")


@dataclass(frozen=True)
class CloudRouteDecision:
    should_use_cloud: bool
    reason: str
    explicit_ask: bool = False


@dataclass
class CloudAnswerResult:
    ok: bool
    answer: str
    provider: CloudProvider
    model: str
    model_label: str
    source_mode: Literal["online", "local"]
    source_label: str
    latency_ms: float
    bytes_sent_cloud: int
    handoff_status: CloudHandoffState
    fallback_to_local: bool = False
    error: str | None = None
    rate_limited: bool = False


@dataclass
class CloudDecisionResult:
    ok: bool
    decision: dict[str, Any] | None
    provider: CloudProvider
    model: str
    model_label: str
    source_mode: Literal["online", "local"]
    source_label: str
    latency_ms: float
    bytes_sent_cloud: int
    handoff_status: CloudHandoffState
    fallback_to_local: bool = False
    error: str | None = None
    rate_limited: bool = False


class CloudBrainClient:
    """Optional cloud reasoning & decision client with strict local-first guardrails and Wi-Fi handoff."""

    def __init__(self) -> None:
        self.brain_mode: BrainMode = "offline"
        self.enabled: bool = False
        self.provider: CloudProvider = "gemini"
        self.model: str = DEFAULT_GEMINI_FAST_MODEL
        self.routing_mode: CloudRoutingMode = "auto_reasoning"
        self.allow_screen_context: bool = False
        self.offline_only: bool = False

        # In-memory API keys pushed from macOS Keychain over 127.0.0.1 (never persisted to disk).
        self._memory_keys: dict[str, str] = {}

        # Live offline/online handoff state.
        self._network_online: bool = True
        self._handoff_status: CloudHandoffState = "disabled"
        self._last_handoff_reason: str = "cloud_disabled_by_default"
        self._last_handoff_at: float = time.time()
        self._fallback_count: int = 0
        self._cloud_answers_count: int = 0
        self._recompute_handoff_state(reason="init")

    # ------------------------------------------------------------------
    # Key management (in-memory + env fallback; never persisted or logged)
    # ------------------------------------------------------------------

    def set_api_key(self, provider: CloudProvider, api_key: str) -> dict[str, Any]:
        cleaned = (api_key or "").strip()
        if cleaned:
            self._memory_keys[provider] = cleaned
        else:
            self._memory_keys.pop(provider, None)
        self._recompute_handoff_state(reason="key_updated")
        return self.get_status()

    def clear_api_key(self, provider: CloudProvider) -> dict[str, Any]:
        self._memory_keys.pop(provider, None)
        self._recompute_handoff_state(reason="key_cleared")
        return self.get_status()

    def _resolve_api_key(self, provider: CloudProvider | None = None) -> str:
        target = provider or self.provider
        mem_key = self._memory_keys.get(target, "").strip()
        if mem_key:
            return mem_key
        if target == "anthropic":
            return os.environ.get("ANTHROPIC_API_KEY", "").strip()
        return os.environ.get("GEMINI_API_KEY", "").strip()

    def has_api_key(self, provider: CloudProvider | None = None) -> bool:
        return bool(self._resolve_api_key(provider))

    # ------------------------------------------------------------------
    # Configuration & Offline/Online Handoff transitions
    # ------------------------------------------------------------------

    def configure(
        self,
        *,
        brain_mode: BrainMode | None = None,
        enabled: bool | None = None,
        provider: CloudProvider | None = None,
        model: str | None = None,
        routing_mode: CloudRoutingMode | None = None,
        allow_screen_context: bool | None = None,
        offline_only: bool | None = None,
        network_online: bool | None = None,
    ) -> tuple[dict[str, Any], bool]:
        """Update cloud configuration; returns `(status, handoff_changed)`."""
        prev_handoff = self._handoff_status

        if brain_mode in ("offline", "gemini", "auto"):
            self.brain_mode = brain_mode
            self.enabled = brain_mode != "offline"
            if brain_mode in ("gemini", "auto") and provider is None:
                if self.provider != "gemini":
                    self.provider = "gemini"
                    if model is None:
                        self.model = DEFAULT_GEMINI_FAST_MODEL
        elif enabled is not None:
            self.enabled = bool(enabled)
            if not self.enabled:
                self.brain_mode = "offline"
            elif self.brain_mode == "offline":
                self.brain_mode = "auto"

        if provider in ("anthropic", "gemini"):
            if provider != self.provider and model is None:
                self.model = (
                    DEFAULT_ANTHROPIC_MODEL
                    if provider == "anthropic"
                    else DEFAULT_GEMINI_FAST_MODEL
                )
            self.provider = provider
        if model is not None and model.strip():
            self.model = model.strip()
        if routing_mode in ("auto_reasoning", "explicit_only"):
            self.routing_mode = routing_mode
        if allow_screen_context is not None:
            self.allow_screen_context = bool(allow_screen_context)
        if offline_only is not None:
            self.offline_only = bool(offline_only)

        if network_online is not None:
            self.set_network_online(bool(network_online), reason="settings_sync")
        else:
            self._recompute_handoff_state(reason="settings_updated")

        return self.get_status(), (self._handoff_status != prev_handoff)

    def set_network_online(
        self,
        online: bool,
        *,
        reason: str = "network_change",
    ) -> tuple[dict[str, Any], bool]:
        """Notify Cloud Brain of macOS Wi-Fi / network reachability changes."""
        prev_online = self._network_online
        prev_handoff = self._handoff_status
        self._network_online = bool(online)

        if not self.enabled or self.offline_only:
            self._handoff_status = "disabled"
            self._last_handoff_reason = "offline_only" if self.offline_only else "cloud_disabled"
        elif not self.has_api_key():
            self._handoff_status = "unconfigured"
            self._last_handoff_reason = "missing_api_key"
        elif not self._network_online:
            if prev_online or prev_handoff in ("cloud_ready", "cloud_online", "resumed_online"):
                self._fallback_count += 1
            self._handoff_status = "offline_fallback"
            self._last_handoff_reason = reason
        else:
            if not prev_online or prev_handoff == "offline_fallback":
                self._handoff_status = "resumed_online"
                self._last_handoff_reason = "wifi_returned_auto_resumed"
            else:
                self._handoff_status = "cloud_ready"
                self._last_handoff_reason = reason

        if self._handoff_status != prev_handoff:
            self._last_handoff_at = time.time()

        return self.get_status(), (self._handoff_status != prev_handoff)

    def _recompute_handoff_state(self, *, reason: str) -> None:
        prev = self._handoff_status
        if not self.enabled or self.offline_only:
            self._handoff_status = "disabled"
            self._last_handoff_reason = "offline_only" if self.offline_only else "cloud_disabled"
        elif not self.has_api_key():
            self._handoff_status = "unconfigured"
            self._last_handoff_reason = "missing_api_key"
        elif not self._network_online:
            self._handoff_status = "offline_fallback"
            self._last_handoff_reason = reason
        elif prev == "offline_fallback":
            self._handoff_status = "resumed_online"
            self._last_handoff_reason = "cloud_resumed"
        elif prev not in ("cloud_online", "resumed_online"):
            self._handoff_status = "cloud_ready"
            self._last_handoff_reason = reason

        if self._handoff_status != prev:
            self._last_handoff_at = time.time()

    def get_status(self) -> dict[str, Any]:
        active_model = self.resolved_model
        effective_brain: BrainMode = (
            "offline" if (self.offline_only or not self.enabled) else self.brain_mode
        )
        return {
            "brain_mode": effective_brain,
            "configured_brain_mode": self.brain_mode,
            "enabled": self.enabled,
            "effective_enabled": self.enabled and not self.offline_only,
            "offline_only": self.offline_only,
            "provider": self.provider,
            "model": active_model,
            "model_label": display_name_for_model(self.provider, active_model),
            "gemini_hard_model": default_gemini_hard_model(),
            "routing_mode": self.routing_mode,
            "allow_screen_context": self.allow_screen_context,
            "has_api_key": self.has_api_key(),
            "has_anthropic_key": self.has_api_key("anthropic"),
            "has_gemini_key": self.has_api_key("gemini"),
            "network_online": self._network_online,
            "handoff_status": self._handoff_status,
            "last_handoff_reason": self._last_handoff_reason,
            "last_handoff_at": self._last_handoff_at,
            "fallback_count": self._fallback_count,
            "cloud_answers_count": self._cloud_answers_count,
        }

    @property
    def resolved_model(self) -> str:
        if self.provider == "gemini":
            return self.model.strip() or DEFAULT_GEMINI_FAST_MODEL
        return self.model.strip() or DEFAULT_ANTHROPIC_MODEL

    def select_gemini_model(self, *, is_hard: bool = False) -> str:
        """Pick Gemini 3.5 Flash for normal decisions/answers and Neon for hard cases."""
        selected = self.model.strip() or DEFAULT_GEMINI_FAST_MODEL
        if not selected.startswith("gemini"):
            selected = DEFAULT_GEMINI_FAST_MODEL
        if is_hard:
            hard_model = default_gemini_hard_model()
            # When user picked Flash or Flash-Lite (or default), escalate hard cases to Neon.
            if selected != hard_model:
                return hard_model
        return selected

    def _gemini_candidate_chain(self, primary: str, *, is_hard: bool = False) -> list[str]:
        """Build ordered 503 fallback chain without duplicates."""
        candidates: list[str] = [primary]
        selected = self.model.strip()
        if selected.startswith("gemini") and selected not in candidates:
            candidates.append(selected)
        for fallback in GEMINI_FALLBACK_CHAIN:
            if fallback not in candidates:
                candidates.append(fallback)
        hard = default_gemini_hard_model()
        if not is_hard and hard not in candidates:
            candidates.append(hard)
        return candidates

    def is_hard_task(
        self,
        prompt: str,
        *,
        routed_tier: str = "2B",
        routing_reason: str = "",
    ) -> bool:
        """Return True when a prompt qualifies as a hard reasoning/multi-step case."""
        if routed_tier == "8B" or routing_reason in {"multi_step_task", "complex_goal", "teach_mode"}:
            return True
        cleaned = (prompt or "").strip()
        if not cleaned:
            return False
        words = cleaned.split()
        return len(words) >= LONG_REASONING_WORD_THRESHOLD or bool(_LONG_REASONING_RE.search(cleaned))

    # ------------------------------------------------------------------
    # Local-First Privacy & Routing Policy
    # ------------------------------------------------------------------

    def should_route_to_cloud(
        self,
        prompt: str,
        *,
        is_voice_turn: bool = False,
        has_lasso: bool = False,
        teach_mode: bool = False,
        is_hard: bool = False,
    ) -> CloudRouteDecision:
        """Decide whether a prompt should go directly to Cloud Brain for an answer.

        Local offline models ALWAYS handle:
        - Voice turns (STT/TTS) and spatial lasso / Teach Mode
        - Any private / PII / secret-bearing prompt
        - Fast computer-use commands (those go through AX capture + safety guard)
        """
        cleaned = (prompt or "").strip()
        if not cleaned:
            return CloudRouteDecision(False, "empty_prompt")
        if self.offline_only:
            return CloudRouteDecision(False, "offline_only")
        if not self.enabled or self.brain_mode == "offline":
            return CloudRouteDecision(False, "cloud_disabled")
        if is_voice_turn:
            return CloudRouteDecision(False, "voice_stays_local")
        if has_lasso or teach_mode:
            return CloudRouteDecision(False, "computer_use_stays_local")
        if _PRIVATE_OR_PII_RE.search(cleaned):
            return CloudRouteDecision(False, "private_or_pii_stays_local")
        if _LOCAL_COMPUTER_USE_RE.search(cleaned):
            return CloudRouteDecision(False, "computer_use_stays_local")

        explicit = bool(_EXPLICIT_CLOUD_RE.search(cleaned))

        # Explicit Gemini Brain mode: answers use Gemini online (Flash for normal, Neon for hard).
        if self.brain_mode == "gemini":
            hard_flag = is_hard or self.is_hard_task(cleaned)
            return CloudRouteDecision(
                True,
                "gemini_brain_hard" if hard_flag else "gemini_brain",
                explicit_ask=explicit,
            )

        if explicit:
            return CloudRouteDecision(True, "explicit_cloud_ask", explicit_ask=True)

        if self.routing_mode == "explicit_only":
            return CloudRouteDecision(False, "explicit_only_mode")

        if is_hard or self.is_hard_task(cleaned):
            return CloudRouteDecision(True, "long_reasoning", explicit_ask=False)

        return CloudRouteDecision(False, "local_default")

    def should_use_gemini_for_decision(
        self,
        prompt: str,
        *,
        is_hard: bool = False,
        low_local_confidence: bool = False,
        has_lasso: bool = False,
        teach_mode: bool = False,
    ) -> CloudRouteDecision:
        """Decide whether Gemini should propose the Contract v2 UI decision.

        Every returned decision still passes through the host safety guard,
        Approval Card, and 2FA freeze locally before any OS action can run.
        """
        cleaned = (prompt or "").strip()
        if not cleaned:
            return CloudRouteDecision(False, "empty_prompt")
        if self.offline_only or not self.enabled or self.brain_mode == "offline":
            return CloudRouteDecision(False, "offline_mode")
        if self.provider != "gemini":
            return CloudRouteDecision(False, "non_gemini_provider")
        if has_lasso or teach_mode:
            return CloudRouteDecision(False, "computer_use_stays_local")
        if _PRIVATE_OR_PII_RE.search(cleaned):
            return CloudRouteDecision(False, "private_or_pii_stays_local")

        if self.brain_mode == "gemini":
            return CloudRouteDecision(
                True,
                "gemini_decision_hard" if is_hard else "gemini_decision",
            )

        # Auto mode: local first; only call Gemini when Wi-Fi is on, key is set,
        # and the task is hard or local 2B confidence was low.
        if not self._network_online:
            return CloudRouteDecision(False, "auto_offline_local")
        if not self.has_api_key("gemini"):
            return CloudRouteDecision(False, "auto_missing_gemini_key")
        if low_local_confidence:
            return CloudRouteDecision(True, "auto_low_confidence_gemini")
        if is_hard:
            return CloudRouteDecision(True, "auto_hard_task_gemini")
        return CloudRouteDecision(False, "auto_local_first")

    # ------------------------------------------------------------------
    # Cloud Execution with Automatic Offline Fallback
    # ------------------------------------------------------------------

    def _build_user_content(
        self,
        prompt: str,
        *,
        screen_context: str | None = None,
    ) -> str:
        cleaned = _EXPLICIT_PREFIX_STRIP_RE.sub("", (prompt or "").strip()).strip()
        if not cleaned:
            cleaned = (prompt or "").strip()
        # NEVER send screen or AX data unless the user explicitly enabled it.
        if self.allow_screen_context and screen_context and screen_context.strip():
            bounded_ctx = screen_context.strip()[:1200]
            return f"Screen context (user-approved):\n{bounded_ctx}\n\nQuestion: {cleaned}"
        return cleaned

    async def ask(
        self,
        prompt: str,
        *,
        system_prompt: str,
        screen_context: str | None = None,
        is_hard: bool = False,
        model_override: str | None = None,
        client: httpx.AsyncClient | None = None,
        timeout_sec: float = 18.0,
    ) -> CloudAnswerResult:
        """Query the configured cloud model, falling back cleanly to local if offline."""
        provider = self.provider
        if model_override and model_override.strip():
            model = model_override.strip()
        elif provider == "gemini":
            model = self.select_gemini_model(is_hard=is_hard)
        else:
            model = self.resolved_model
        model_label = display_name_for_model(provider, model)

        if self.offline_only or not self.enabled:
            return CloudAnswerResult(
                ok=False,
                answer="",
                provider=provider,
                model=model,
                model_label=model_label,
                source_mode="local",
                source_label="On this Mac",
                latency_ms=0.0,
                bytes_sent_cloud=0,
                handoff_status="disabled",
                fallback_to_local=True,
                error="cloud_disabled",
            )

        api_key = self._resolve_api_key(provider)
        if not api_key:
            self._recompute_handoff_state(reason="missing_api_key")
            return CloudAnswerResult(
                ok=False,
                answer="",
                provider=provider,
                model=model,
                model_label=model_label,
                source_mode="local",
                source_label="On this Mac",
                latency_ms=0.0,
                bytes_sent_cloud=0,
                handoff_status="unconfigured",
                fallback_to_local=True,
                error="missing_api_key",
            )

        if not self._network_online:
            self.set_network_online(False, reason="network_offline_before_call")
            return CloudAnswerResult(
                ok=False,
                answer="",
                provider=provider,
                model=model,
                model_label=model_label,
                source_mode="local",
                source_label="On this Mac · Offline fallback",
                latency_ms=0.0,
                bytes_sent_cloud=0,
                handoff_status="offline_fallback",
                fallback_to_local=True,
                error="offline_fallback",
            )

        user_content = self._build_user_content(prompt, screen_context=screen_context)
        bytes_sent = len(user_content.encode("utf-8")) + len(system_prompt.encode("utf-8"))
        t0 = time.perf_counter()

        owns_client = client is None
        http = client or httpx.AsyncClient(timeout=timeout_sec)
        try:
            if provider == "anthropic":
                answer, used_model, rate_limited, err = await self._call_anthropic(
                    http=http,
                    api_key=api_key,
                    model=model,
                    system_prompt=system_prompt,
                    user_content=user_content,
                    timeout_sec=timeout_sec,
                )
            else:
                answer, used_model, rate_limited, err = await self._call_gemini(
                    http=http,
                    api_key=api_key,
                    model=model,
                    system_prompt=system_prompt,
                    user_content=user_content,
                    is_hard=is_hard,
                    timeout_sec=timeout_sec,
                )
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout, httpx.NetworkError, OSError):
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            self.set_network_online(False, reason="cloud_unreachable_auto_fallback")
            return CloudAnswerResult(
                ok=False,
                answer="",
                provider=provider,
                model=model,
                model_label=model_label,
                source_mode="local",
                source_label="On this Mac · Offline fallback",
                latency_ms=elapsed_ms,
                bytes_sent_cloud=0,
                handoff_status="offline_fallback",
                fallback_to_local=True,
                error="offline_fallback",
            )
        finally:
            if owns_client:
                await http.aclose()

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        used_label = display_name_for_model(provider, used_model)

        if answer:
            was_offline = not self._network_online or self._handoff_status == "offline_fallback"
            self._network_online = True
            self._cloud_answers_count += 1
            self._handoff_status = "resumed_online" if was_offline else "cloud_online"
            self._last_handoff_reason = "cloud_answered"
            self._last_handoff_at = time.time()
            return CloudAnswerResult(
                ok=True,
                answer=answer.strip(),
                provider=provider,
                model=used_model,
                model_label=used_label,
                source_mode="online",
                source_label=f"Online · {used_label}",
                latency_ms=elapsed_ms,
                bytes_sent_cloud=bytes_sent,
                handoff_status=self._handoff_status,
                fallback_to_local=False,
            )

        return CloudAnswerResult(
            ok=False,
            answer="",
            provider=provider,
            model=used_model,
            model_label=used_label,
            source_mode="local",
            source_label="On this Mac · Local fallback",
            latency_ms=elapsed_ms,
            bytes_sent_cloud=0,
            handoff_status=self._handoff_status,
            fallback_to_local=True,
            error=err or "cloud_empty_response",
            rate_limited=rate_limited,
        )

    async def decide(
        self,
        *,
        system_prompt: str,
        ax_summary: str,
        is_hard: bool = False,
        client: httpx.AsyncClient | None = None,
        timeout_sec: float = 12.0,
    ) -> CloudDecisionResult:
        """Ask Gemini for a strict 6-key Contract v2 JSON decision.

        Safety approvals and 2FA freeze remain enforced locally in host code.
        """
        provider: CloudProvider = "gemini"
        model = self.select_gemini_model(is_hard=is_hard)
        model_label = display_name_for_model(provider, model)

        if self.offline_only or not self.enabled or self.brain_mode == "offline":
            return CloudDecisionResult(
                ok=False,
                decision=None,
                provider=provider,
                model=model,
                model_label=model_label,
                source_mode="local",
                source_label="On this Mac",
                latency_ms=0.0,
                bytes_sent_cloud=0,
                handoff_status="disabled",
                fallback_to_local=True,
                error="cloud_disabled",
            )

        api_key = self._resolve_api_key("gemini")
        if not api_key:
            self._recompute_handoff_state(reason="missing_api_key")
            return CloudDecisionResult(
                ok=False,
                decision=None,
                provider=provider,
                model=model,
                model_label=model_label,
                source_mode="local",
                source_label="On this Mac",
                latency_ms=0.0,
                bytes_sent_cloud=0,
                handoff_status="unconfigured",
                fallback_to_local=True,
                error="missing_api_key",
            )

        if not self._network_online:
            self.set_network_online(False, reason="network_offline_before_decision")
            return CloudDecisionResult(
                ok=False,
                decision=None,
                provider=provider,
                model=model,
                model_label=model_label,
                source_mode="local",
                source_label="On this Mac · Offline fallback",
                latency_ms=0.0,
                bytes_sent_cloud=0,
                handoff_status="offline_fallback",
                fallback_to_local=True,
                error="offline_fallback",
            )

        bytes_sent = len(ax_summary.encode("utf-8")) + len(system_prompt.encode("utf-8"))
        t0 = time.perf_counter()
        owns_client = client is None
        http = client or httpx.AsyncClient(timeout=timeout_sec)
        try:
            raw_text, used_model, rate_limited, err = await self._call_gemini(
                http=http,
                api_key=api_key,
                model=model,
                system_prompt=system_prompt,
                user_content=ax_summary,
                is_hard=is_hard,
                timeout_sec=timeout_sec,
                json_schema=_GEMINI_DECISION_SCHEMA,
                temperature=0.0,
                max_output_tokens=256,
            )
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout, httpx.NetworkError, OSError):
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            self.set_network_online(False, reason="cloud_unreachable_auto_fallback")
            return CloudDecisionResult(
                ok=False,
                decision=None,
                provider=provider,
                model=model,
                model_label=model_label,
                source_mode="local",
                source_label="On this Mac · Offline fallback",
                latency_ms=elapsed_ms,
                bytes_sent_cloud=0,
                handoff_status="offline_fallback",
                fallback_to_local=True,
                error="offline_fallback",
            )
        finally:
            if owns_client:
                await http.aclose()

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        used_label = display_name_for_model(provider, used_model)

        parsed = self._parse_decision_json(raw_text)
        if parsed is not None:
            was_offline = not self._network_online or self._handoff_status == "offline_fallback"
            self._network_online = True
            self._cloud_answers_count += 1
            self._handoff_status = "resumed_online" if was_offline else "cloud_online"
            self._last_handoff_reason = "cloud_decided"
            self._last_handoff_at = time.time()
            return CloudDecisionResult(
                ok=True,
                decision=parsed,
                provider=provider,
                model=used_model,
                model_label=used_label,
                source_mode="online",
                source_label=f"Online · {used_label}",
                latency_ms=elapsed_ms,
                bytes_sent_cloud=bytes_sent,
                handoff_status=self._handoff_status,
                fallback_to_local=False,
            )

        return CloudDecisionResult(
            ok=False,
            decision=None,
            provider=provider,
            model=used_model,
            model_label=used_label,
            source_mode="local",
            source_label="On this Mac · Local fallback",
            latency_ms=elapsed_ms,
            bytes_sent_cloud=0,
            handoff_status=self._handoff_status,
            fallback_to_local=True,
            error=err or "gemini_invalid_decision_json",
            rate_limited=rate_limited,
        )

    @staticmethod
    def _parse_decision_json(raw: str) -> dict[str, Any] | None:
        text = (raw or "").strip()
        if not text:
            return None
        if text.startswith("```"):
            text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE).strip()
        try:
            obj = json.loads(text)
        except json.JSONDecodeError:
            return None
        if not isinstance(obj, dict):
            return None
        action = str(obj.get("action") or "").strip().lower()
        if action not in _ALLOWED_DECISION_ACTIONS:
            return None
        target_id = obj.get("target_id")
        if target_id is not None:
            try:
                target_id = int(target_id)
            except (TypeError, ValueError):
                target_id = None
        risk = str(obj.get("risk") or "safe").strip().lower()
        if risk not in {"safe", "high_2fa"}:
            risk = "high_2fa" if "high" in risk or "2fa" in risk else "safe"
        return {
            "action": action,
            "target_id": target_id,
            "text": str(obj["text"]) if isinstance(obj.get("text"), str) else None,
            "keys": str(obj["keys"]) if isinstance(obj.get("keys"), str) else None,
            "query": str(obj["query"]) if isinstance(obj.get("query"), str) else None,
            "risk": risk,
        }

    async def test_connection(
        self,
        *,
        provider: CloudProvider | None = None,
        model: str | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> dict[str, Any]:
        """Verify Cloud Brain readiness with a minimal request (respects offline & 429 limits)."""
        target_provider: CloudProvider = provider if provider in ("anthropic", "gemini") else self.provider
        if self.offline_only:
            return {
                "ok": False,
                "online": False,
                "error": "offline_only_enabled",
                "message": "Offline-Only Mode is ON. Turn it off in Privacy & Partners to test Gemini.",
                "status": self.get_status(),
            }
        if not self.has_api_key(target_provider):
            provider_name = "Gemini" if target_provider == "gemini" else "Anthropic"
            return {
                "ok": False,
                "online": self._network_online,
                "error": "missing_api_key",
                "message": f"Add a {provider_name} API key in macOS Keychain first.",
                "status": self.get_status(),
            }
        if not self._network_online:
            return {
                "ok": False,
                "online": False,
                "error": "offline",
                "message": "Mac is currently offline. Local models are active; Gemini will auto-resume when Wi-Fi returns.",
                "status": self.get_status(),
            }

        prev_enabled = self.enabled
        prev_provider = self.provider
        self.enabled = True
        self.provider = target_provider
        try:
            result = await self.ask(
                "Reply with OK in two words.",
                system_prompt="Reply concisely with 'Cloud ready.'",
                model_override=model,
                client=client,
                timeout_sec=10.0,
            )
        finally:
            self.enabled = prev_enabled
            self.provider = prev_provider
            if not prev_enabled:
                self._recompute_handoff_state(reason="test_finished")

        return {
            "ok": result.ok,
            "online": result.source_mode == "online",
            "provider": result.provider,
            "model": result.model,
            "model_label": result.model_label,
            "latency_ms": result.latency_ms,
            "error": result.error,
            "rate_limited": result.rate_limited,
            "message": (
                f"Connected to {result.model_label} ({result.latency_ms:.0f} ms)."
                if result.ok
                else (
                    "Spend cap / rate limit reached (HTTP 429). Staying on local models."
                    if result.rate_limited
                    else f"Cloud unavailable ({result.error}); local models remain active."
                )
            ),
            "status": self.get_status(),
        }

    # ------------------------------------------------------------------
    # Provider HTTP Implementations
    # ------------------------------------------------------------------

    async def _call_anthropic(
        self,
        *,
        http: httpx.AsyncClient,
        api_key: str,
        model: str,
        system_prompt: str,
        user_content: str,
        timeout_sec: float,
    ) -> tuple[str, str, bool, str | None]:
        payload = {
            "model": model,
            "max_tokens": 512,
            "system": system_prompt,
            "messages": [{"role": "user", "content": user_content}],
        }
        headers = {
            "x-api-key": api_key,
            "anthropic-version": ANTHROPIC_VERSION,
            "content-type": "application/json",
        }
        resp = await http.post(
            ANTHROPIC_MESSAGES_URL,
            headers=headers,
            json=payload,
            timeout=timeout_sec,
        )
        if resp.status_code == 429:
            return "", model, True, "anthropic_rate_limited_429"
        if resp.status_code >= 400:
            return "", model, False, f"anthropic_http_{resp.status_code}"

        data = resp.json()
        blocks = data.get("content") or []
        parts = [
            str(block.get("text") or "").strip()
            for block in blocks
            if isinstance(block, dict) and block.get("type") == "text"
        ]
        text = "\n".join(part for part in parts if part).strip()
        used_model = str(data.get("model") or model)
        return text, used_model, False, (None if text else "anthropic_empty")

    async def _call_gemini(
        self,
        *,
        http: httpx.AsyncClient,
        api_key: str,
        model: str,
        system_prompt: str,
        user_content: str,
        is_hard: bool = False,
        timeout_sec: float = 18.0,
        json_schema: dict[str, Any] | None = None,
        temperature: float = 0.4,
        max_output_tokens: int = 512,
    ) -> tuple[str, str, bool, str | None]:
        candidates = self._gemini_candidate_chain(model, is_hard=is_hard)

        last_err: str | None = None
        for candidate in candidates:
            url = f"{GEMINI_API_BASE}/{candidate}:generateContent"
            headers = {
                "x-goog-api-key": api_key,
                "content-type": "application/json",
            }
            generation_config: dict[str, Any] = {
                "maxOutputTokens": max_output_tokens,
                "temperature": temperature,
            }
            if json_schema is not None:
                generation_config["responseMimeType"] = "application/json"
                generation_config["responseSchema"] = json_schema

            payload = {
                "system_instruction": {"parts": [{"text": system_prompt}]},
                "contents": [{"role": "user", "parts": [{"text": user_content}]}],
                "generationConfig": generation_config,
            }
            resp = await http.post(url, headers=headers, json=payload, timeout=timeout_sec)
            if resp.status_code == 429:
                # Never retry on 429 (spend cap hit).
                return "", candidate, True, "gemini_spend_cap_429"
            if resp.status_code == 503:
                last_err = f"gemini_overloaded_503_{candidate}"
                continue
            if resp.status_code >= 400:
                return "", candidate, False, f"gemini_http_{resp.status_code}"

            data = resp.json()
            cands = data.get("candidates") or []
            if cands and isinstance(cands[0], dict):
                parts = (cands[0].get("content") or {}).get("parts") or []
                text = "\n".join(
                    str(p.get("text") or "").strip()
                    for p in parts
                    if isinstance(p, dict) and p.get("text") and not p.get("thought")
                ).strip()
                if text:
                    return text, candidate, False, None
            last_err = "gemini_empty"
            break

        return "", model, False, last_err or "gemini_failed"
