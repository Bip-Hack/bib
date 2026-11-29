"""Two-tier local model router for Bib: always-warm 2B fast tier + lazy-loaded ~8B deep tier.

Routing policy:
- Fast tier (`2B`, default :8080): plain greetings, quick chat, simple single-target UI clicks,
  scrolls, hotkeys, and point requests with minimal latency.
- Deep tier (`8B`, default :8081, lazy-loaded):
  (a) Multi-step tasks & Teach Mode ("how do I ...", "walk me through ...", chained steps),
  (b) Complex multi-clause goals (multi-part reasoning, comparisons, debugging, planning),
  (c) Low-confidence 2B output (invalid/truncated JSON, hallucinated/missing target_id,
      ambiguous fallback).

Disk & RAM awareness for 16 GB MacBook Pros:
- Never starts 8B at boot; spawns `llama-server` on demand only when routed to 8B.
- Guards optional auto-download with a >= 7 GB free disk check.
- Gracefully falls back to 2B whenever the 8B GGUF is absent, disk is tight, or 8B fails to start.
- Automatically stops router-owned 8B subprocess after configurable inactivity to reclaim RAM.
"""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import socket
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable, Literal
from urllib.parse import urlsplit

import httpx


def _loopback_port_closed(base_url: str) -> bool:
    """Windows takes ~2 s to refuse a loopback connect to a closed port; a listening
    loopback port accepts in well under 100 ms, so a short connect answers first."""
    parts = urlsplit(base_url)
    if parts.hostname not in ("127.0.0.1", "localhost"):
        return False
    try:
        with socket.create_connection((parts.hostname, parts.port or 80), timeout=0.15):
            return False
    except OSError:
        return True

TierName = Literal["2B", "8B"]

FAST_TIER: TierName = "2B"
DEEP_TIER: TierName = "8B"

DEFAULT_8B_PORT = 8081
DEFAULT_8B_MODEL_FILENAME = "Qwen3-8B-Q4_K_M.gguf"
DEFAULT_8B_MODEL_URL = (
    "https://huggingface.co/unsloth/Qwen3-8B-GGUF/resolve/main/Qwen3-8B-Q4_K_M.gguf"
)
DEFAULT_MIN_FREE_GB = 7.0
DEFAULT_IDLE_UNLOAD_SEC = 300.0
DEFAULT_8B_STARTUP_TIMEOUT_SEC = 35.0
DEFAULT_8B_REASONING_BUDGET = 128

DEFAULT_DRAW_4B_PORT = 8083
DEFAULT_DRAW_4B_MODEL_FILENAME = "Qwen3.5-4B-Q4_K_M.gguf"
DEFAULT_DRAW_4B_MODEL_URL = (
    "https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/resolve/main/Qwen3.5-4B-Q4_K_M.gguf"
)
DEFAULT_DRAW_4B_LORA_FILENAME = "bip-qwen3.5-4b-drawing-r3-lora.gguf"
DEFAULT_DRAW_4B_MIN_FREE_GB = 4.5
DEFAULT_DRAW_4B_IDLE_UNLOAD_SEC = 180.0
DEFAULT_DRAW_4B_STARTUP_TIMEOUT_SEC = 30.0

_VALID_ACTIONS = frozenset(
    {
        "click",
        "double_click",
        "type",
        "hotkey",
        "scroll",
        "point",
        "highlight",
        "open_app",
        "answer",
        "speak",
        "web_search",
        "confirm_2fa",
        "confirm_required",
        "done",
    }
)

_TARGET_REQUIRED_ACTIONS = frozenset({"click", "double_click", "point", "highlight", "scroll"})

_GREETING_RE = re.compile(
    r"^\s*(?:hey|hi|hello|hallo|servus|moin|yo|sup|heya|good\s+(?:morning|afternoon|evening)|"
    r"guten\s+(?:morgen|tag|abend))(?:[\s,!?.]+(?:bip|bib|plov|plovik|buddy|there))?[\s,!?.]*$",
    re.IGNORECASE,
)

_SIMPLE_SINGLE_ACTION_RE = re.compile(
    r"^\s*(?:(?:please|pls|can\s+you|could\s+you|would\s+you|will\s+you|kannst\s+du(?:\s+bitte)?|bitte)\s+)?"
    r"(?:click|double[\s-]?click|press|tap|open(?:\s+up)?|launch|start(?:\s+up)?|run|fire\s+up|boot\s+up|"
    r"bring\s+up|pull\s+up|activate|focus(?:\s+on)?|switch(?:\s+over)?\s+to|go\s+to|goto|jump\s+to|"
    r"scroll|highlight|point\s+(?:at|to)|where\s+is|type|hotkey|undo|"
    r"show\s+me\s+(?:the\s+)?(?:button|tab|field|icon|search|downloads|menu)|"
    r"hit|send\s+shortcut|öffne|oeffne|starte|wechsle\s+(?:zu|zum|zur)|wechsel\s+(?:zu|zum|zur)|geh(?:e)?\s+(?:zu|zum|zur)|klick(?:e)?)\b"
    r"|\b(?:öffnen|oeffnen|starten|aufmachen)\s*[.!?]*$",
    re.IGNORECASE,
)


def is_simple_single_action_prompt(prompt: str) -> bool:
    """Return True for concise single-step imperative commands that never need an 8B walkthrough."""
    cleaned = (prompt or "").strip()
    if not cleaned:
        return False
    if _GREETING_RE.match(cleaned):
        return True
    if len(cleaned.split()) > 12:
        return False
    for pat in _MULTI_STEP_PATTERNS:
        if pat.search(cleaned):
            return False
    for pat in _COMPLEX_GOAL_PATTERNS:
        if pat.search(cleaned):
            return False
    return bool(_SIMPLE_SINGLE_ACTION_RE.match(cleaned))

_MULTI_STEP_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(?:first\b.+\bthen|and\s+then|after\s+that|followed\s+by|und\s+dann|danach|anschließend)\b", re.IGNORECASE),
    re.compile(r"\bstep\s*1\b.*\bstep\s*2\b", re.IGNORECASE),
    re.compile(r"->|→"),
    re.compile(
        r"\bthen\s+(?:click|open|select|choose|type|write|search|go\s+to|navigate|save|export|send|press|rename|move|copy|close)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bdann\s+(?:klick\w*|öffne\w*|oeffne\w*|wähle\w*|waehle\w*|speicher\w*|exportier\w*|geh\w*|tipp\w*|schreib\w*|such\w*)\b",
        re.IGNORECASE,
    ),
)

_ACTION_VERB_RE = re.compile(
    r"\b(?:click|open|close|select|choose|type|enter|save|export|rename|copy|paste|move|"
    r"scroll|switch|toggle|filter|sort|attach|send|share|upload|download|run|install|create|delete)\b",
    re.IGNORECASE,
)

_COMPLEX_GOAL_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\b(?:compare|contrast|analyze|analyse|debug|diagnose|refactor|architect|design|"
        r"summarize\s+and|explain\s+why|troubleshoot|step[\s-]?by[\s-]?step|plan\s+out|"
        r"audit|review\s+my|optimize|optimise|figure\s+out\s+why)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:both\b.+\band\b|before\s+\w+ing\b|while\s+also\b|instead\s+of\b.+\band\b|"
        r"if\s+.+\bthen\b|once\s+.+\b(?:click|open|run|save|export|send)\b)\b",
        re.IGNORECASE,
    ),
)

_DEEP_MODEL_TIER_RE = re.compile(r"(?:^|[^0-9.])([789]|1[0-4])b(?:[^a-z0-9]|$)", re.IGNORECASE)
_FOUR_B_RE = re.compile(r"(?:^|[^0-9.])4b(?:[^a-z0-9]|$)", re.IGNORECASE)
# Trained 4B adapters: "bib-qwen3.5-4b-r3-lora.gguf", "bib-4b-r6-lora.gguf", "bib-qwen3.5-4b-distil-lora.gguf".
_FOUR_B_LORA_RE = re.compile(r"^bib-(?:qwen3\.5-)?4b-(?:r(?P<round>\d+)|distil)-lora\.gguf$", re.IGNORECASE)


def allow_deep_over_4b() -> bool:
    """Judging rule: every default model is <= 4B. A bigger deep tier needs an explicit opt-in."""
    return _parse_bool_env("PLOV_DEEP_ALLOW_OVER_4B", False)


def discover_deep_lora(model_path: Path | None, adapter_dirs: list[Path] | None = None) -> Path | None:
    """The trained LoRA for the deep tier: `PLOV_8B_LORA_PATH`, else the newest BIP 4B round on a 4B base."""
    explicit = os.environ.get("PLOV_8B_LORA_PATH", "").strip()
    if explicit:
        path = Path(explicit).expanduser()
        return path if path.is_file() else None
    if model_path is None or not _FOUR_B_RE.search(model_path.name.lower()):
        return None
    dirs = adapter_dirs if adapter_dirs is not None else [
        Path.home() / ".cache" / "plov-models" / "adapters",
        Path.home() / ".cache" / "plov-models",
    ]
    best: tuple[int, Path] | None = None
    for directory in dirs:
        if not directory.is_dir():
            continue
        for path in directory.glob("*.gguf"):
            match = _FOUR_B_LORA_RE.match(path.name)
            if not match or not path.is_file():
                continue
            rank = int(match.group("round")) if match.group("round") else 1
            if best is None or rank > best[0]:
                best = (rank, path)
    return best[1] if best else None


def _parse_bool_env(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on", "enabled")


def _parse_float_env(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        return float(raw.strip())
    except ValueError:
        return default


def _parse_int_env(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw.strip())
    except ValueError:
        return default


def default_8b_cache_dirs() -> list[Path]:
    """Return ordered local cache directories searched for the ~8B GGUF model."""
    dirs: list[Path] = []
    primary = Path.home() / ".cache" / "plov" / "models"
    legacy = Path.home() / ".cache" / "plov-models"
    env_dir = os.environ.get("PLOV_MODEL_DIR", "").strip()
    if env_dir:
        dirs.append(Path(env_dir).expanduser())
    for candidate in (primary, legacy):
        if candidate not in dirs:
            dirs.append(candidate)
    return dirs


def get_free_disk_gb(path: Path | None = None) -> float:
    """Return available free disk space in GiB for the filesystem containing `path`."""
    probe = (path or (Path.home() / ".cache" / "plov" / "models")).expanduser()
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    try:
        usage = shutil.disk_usage(probe)
        return round(usage.free / (1024**3), 2)
    except OSError:
        return 0.0


def check_disk_space_for_8b(
    cache_dir: Path | None = None,
    *,
    min_free_gb: float = DEFAULT_MIN_FREE_GB,
) -> dict[str, Any]:
    """Verify sufficient free disk space (>= 7 GB default) before downloading ~5 GB 8B GGUF."""
    target_dir = (cache_dir or (Path.home() / ".cache" / "plov" / "models")).expanduser()
    free_gb = get_free_disk_gb(target_dir)
    ok = free_gb >= min_free_gb
    return {
        "ok": ok,
        "free_gb": free_gb,
        "min_free_gb": float(min_free_gb),
        "cache_dir": str(target_dir),
    }


def discover_8b_model(
    cache_dirs: list[Path] | None = None,
    *,
    explicit_path: str | Path | None = None,
) -> Path | None:
    """Resolve local ~8B GGUF model without ever mistaking 0.8B for 8B."""
    raw_explicit = (
        str(explicit_path).strip()
        if explicit_path is not None
        else os.environ.get("PLOV_8B_MODEL_PATH", "").strip()
    )
    if raw_explicit:
        exp = Path(raw_explicit).expanduser()
        if exp.is_file() and not exp.name.endswith(".part"):
            return exp

    search_dirs = cache_dirs if cache_dirs is not None else default_8b_cache_dirs()
    candidates: list[Path] = []
    for directory in search_dirs:
        if not directory.is_dir():
            continue
        for path in sorted(directory.glob("*.gguf")):
            if not path.is_file() or path.name.endswith(".part"):
                continue
            lower = path.name.lower()
            if "0.8b" in lower or "lora" in lower or "adapter" in lower:
                continue
            if _FOUR_B_RE.search(lower) or (allow_deep_over_4b() and _DEEP_MODEL_TIER_RE.search(lower)):
                candidates.append(path)

    if not candidates:
        return None

    def _priority(path: Path) -> tuple[int, str]:
        lower = path.name.lower()
        if "qwen3.5-4b" in lower:
            return (-2, lower)
        if _FOUR_B_RE.search(lower):
            return (-1, lower)
        if "qwen3.5-8b" in lower:
            return (0, lower)
        if "qwen3-8b" in lower:
            return (1, lower)
        if "8b" in lower:
            return (2, lower)
        if "qwen3.5-9b" in lower:
            return (3, lower)
        return (4, lower)

    candidates.sort(key=_priority)
    return candidates[0]


_DRAW_4B_TIER_RE = re.compile(r"(?:^|[^0-9.])4b(?:[^a-z0-9]|$)", re.IGNORECASE)


def discover_4b_drawing_model(
    cache_dirs: list[Path] | None = None,
    *,
    explicit_path: str | Path | None = None,
) -> Path | None:
    """Resolve local Qwen3.5-4B base GGUF for the trained 4B Drawing DSL tier."""
    raw_explicit = (
        str(explicit_path).strip()
        if explicit_path is not None
        else os.environ.get("PLOV_DRAW_4B_MODEL_PATH", "").strip()
    )
    if raw_explicit:
        exp = Path(raw_explicit).expanduser()
        if exp.is_file() and not exp.name.endswith(".part"):
            return exp

    search_dirs = cache_dirs if cache_dirs is not None else default_8b_cache_dirs()
    candidates: list[Path] = []
    for directory in search_dirs:
        if not directory.is_dir():
            continue
        for path in sorted(directory.glob("*.gguf")):
            if not path.is_file() or path.name.endswith(".part"):
                continue
            lower = path.name.lower()
            if "lora" in lower or "adapter" in lower or "0.8b" in lower:
                continue
            if _DRAW_4B_TIER_RE.search(lower):
                candidates.append(path)

    if not candidates:
        return None

    def _priority(path: Path) -> tuple[int, str]:
        lower = path.name.lower()
        if "qwen3.5-4b" in lower:
            return (0, lower)
        if "qwen3-4b" in lower:
            return (1, lower)
        return (2, lower)

    candidates.sort(key=_priority)
    return candidates[0]


def discover_4b_drawing_adapter(
    cache_dirs: list[Path] | None = None,
    *,
    explicit_path: str | Path | None = None,
) -> Path | None:
    """Resolve the trained Qwen3.5-4B Drawing DSL LoRA adapter (95.8% judge / 100% valid)."""
    raw_explicit = (
        str(explicit_path).strip()
        if explicit_path is not None
        else os.environ.get("PLOV_DRAW_4B_LORA_PATH", "").strip()
    )
    if raw_explicit:
        exp = Path(raw_explicit).expanduser()
        if exp.is_file() and not exp.name.endswith(".part"):
            return exp

    roots = cache_dirs if cache_dirs is not None else default_8b_cache_dirs()
    adapter_dirs: list[Path] = []
    for root in roots:
        for sub in (
            root / "adapters" / "drawing",
            root / "adapters",
            root,
        ):
            if sub not in adapter_dirs:
                adapter_dirs.append(sub)

    candidates: list[Path] = []
    for directory in adapter_dirs:
        if not directory.is_dir():
            continue
        for path in sorted(directory.glob("*.gguf")):
            if not path.is_file() or path.name.endswith(".part"):
                continue
            lower = path.name.lower()
            if "4b" in lower and "drawing" in lower and ("lora" in lower or "adapter" in lower):
                candidates.append(path)

    if not candidates:
        return None

    def _priority(path: Path) -> tuple[int, str]:
        lower = path.name.lower()
        if "r3" in lower:
            return (0, lower)
        if "r2" in lower:
            return (1, lower)
        if "r1" in lower:
            return (2, lower)
        return (3, lower)

    candidates.sort(key=_priority)
    return candidates[0]


@dataclass(frozen=True)
class RoutingDecision:
    tier: TierName
    reason: str
    should_emit_filler: bool = False
    signals: tuple[str, ...] = field(default_factory=tuple)


def decide_initial_route(
    prompt: str,
    *,
    teach_mode: bool | None = None,
    is_teach_intent: bool = False,
) -> RoutingDecision:
    """Determine whether a prompt should start on 2B (fast) or route directly to 8B (deep)."""
    cleaned = (prompt or "").strip()
    if not cleaned:
        return RoutingDecision(tier=FAST_TIER, reason="fast_empty", should_emit_filler=False)

    # (a) Teach Mode always routes to 8B for higher-accuracy multi-step visual guides.
    if teach_mode is True or is_teach_intent:
        return RoutingDecision(
            tier=DEEP_TIER,
            reason="teach_mode",
            should_emit_filler=True,
            signals=("teach_mode",),
        )

    # Plain greetings always stay on 2B for sub-second conversational speed.
    if _GREETING_RE.match(cleaned):
        return RoutingDecision(
            tier=FAST_TIER,
            reason="fast_greeting",
            should_emit_filler=False,
            signals=("greeting",),
        )

    # (a) Multi-step action chains route to 8B.
    multi_step_signals: list[str] = []
    for pat in _MULTI_STEP_PATTERNS:
        if pat.search(cleaned):
            multi_step_signals.append("multi_step_connector")
            break

    distinct_verbs = {m.group(0).lower() for m in _ACTION_VERB_RE.finditer(cleaned)}
    if len(distinct_verbs) >= 2 and re.search(r"\b(?:and|then|,)\b", cleaned, re.IGNORECASE):
        multi_step_signals.append("multiple_action_verbs")

    if multi_step_signals:
        return RoutingDecision(
            tier=DEEP_TIER,
            reason="multi_step_task",
            should_emit_filler=True,
            signals=tuple(multi_step_signals),
        )

    # (b) Complex multi-clause goals route to 8B.
    complex_signals: list[str] = []
    for pat in _COMPLEX_GOAL_PATTERNS:
        if pat.search(cleaned):
            complex_signals.append("complex_reasoning_pattern")
            break

    word_count = len(cleaned.split())
    clause_breaks = len(re.findall(r"(?:[,;:]|\b(?:and|but|because|while|then|also)\b)", cleaned, re.IGNORECASE))
    question_marks = cleaned.count("?")
    if question_marks >= 2:
        complex_signals.append("multi_question")
    if word_count >= 18 and clause_breaks >= 2:
        complex_signals.append("long_multi_clause")

    if complex_signals:
        return RoutingDecision(
            tier=DEEP_TIER,
            reason="complex_goal",
            should_emit_filler=True,
            signals=tuple(complex_signals),
        )

    # Simple single-target UI actions stay on 2B.
    if _SIMPLE_SINGLE_ACTION_RE.match(cleaned) and word_count <= 12:
        return RoutingDecision(
            tier=FAST_TIER,
            reason="fast_single_action",
            should_emit_filler=False,
            signals=("simple_single_action",),
        )

    return RoutingDecision(
        tier=FAST_TIER,
        reason="fast_chat",
        should_emit_filler=False,
        signals=("chat_or_short_command",),
    )


def is_low_confidence_2b_output(
    decision: dict[str, Any] | None,
    elements_by_id: dict[int, dict[str, Any]],
    prompt: str = "",
) -> tuple[bool, str | None]:
    """Detect low-confidence 2B decisions that should escalate to 8B.

    Triggers on:
    - invalid/truncated JSON from 2B
    - unrecognized action enum
    - `target_id` miss (missing or hallucinated element ID for UI targeting actions)
    - ambiguous empty `done` fallback on a non-greeting actionable prompt
    """
    if not isinstance(decision, dict):
        return True, "invalid_decision_payload"

    if decision.get("_invalid_json") or decision.get("_truncated"):
        return True, "invalid_or_truncated_json"

    action = str(decision.get("action") or "").strip().lower()
    if action not in _VALID_ACTIONS:
        return True, "invalid_action"

    target_id = decision.get("target_id")
    if action in _TARGET_REQUIRED_ACTIONS and elements_by_id:
        if not isinstance(target_id, int) or target_id not in elements_by_id:
            return True, "target_id_miss"

    if action == "open_app":
        app_text = decision.get("text")
        if not (isinstance(app_text, str) and app_text.strip()):
            return True, "empty_open_app_name"

    if action == "type" and isinstance(target_id, int) and elements_by_id:
        if target_id not in elements_by_id:
            return True, "target_id_miss"

    if action == "done":
        text = str(decision.get("text") or "").strip()
        cleaned_prompt = (prompt or "").strip()
        if not text and cleaned_prompt and not _GREETING_RE.match(cleaned_prompt):
            return True, "ambiguous_done_fallback"

    return False, None


SpawnerFn = Callable[[Path, int], Awaitable[Any]]
HealthCheckFn = Callable[[httpx.AsyncClient, str], Awaitable[bool]]


class ModelRouter:
    """Manages always-warm 2B fast tier and lazy-loaded ~8B deep tier with graceful fallback."""

    def __init__(
        self,
        *,
        fast_url: str | None = None,
        deep_port: int | None = None,
        deep_url: str | None = None,
        deep_model_path: str | Path | None = None,
        draw_4b_port: int | None = None,
        draw_4b_url: str | None = None,
        draw_4b_model_path: str | Path | None = None,
        draw_4b_lora_path: str | Path | None = None,
        draw_4b_idle_unload_sec: float | None = None,
        draw_4b_auto_download: bool | None = None,
        llama_bin: str | Path | None = None,
        cache_dirs: list[Path] | None = None,
        min_free_gb: float | None = None,
        idle_unload_sec: float | None = None,
        startup_timeout_sec: float = DEFAULT_8B_STARTUP_TIMEOUT_SEC,
        enable_lazy_spawn: bool | None = None,
        auto_download: bool | None = None,
        spawner: SpawnerFn | None = None,
        health_checker: HealthCheckFn | None = None,
    ) -> None:
        self.fast_url = (
            fast_url or os.environ.get("PLOV_LLAMA_URL", "http://127.0.0.1:8080")
        ).rstrip("/")
        self.deep_port = (
            deep_port
            if deep_port is not None
            else _parse_int_env("PLOV_8B_PORT", DEFAULT_8B_PORT)
        )
        self.deep_url = (
            deep_url
            or os.environ.get("PLOV_8B_URL", f"http://127.0.0.1:{self.deep_port}")
        ).rstrip("/")
        self._explicit_deep_model_path = deep_model_path
        self.draw_4b_port = (
            draw_4b_port
            if draw_4b_port is not None
            else _parse_int_env("PLOV_DRAW_4B_PORT", DEFAULT_DRAW_4B_PORT)
        )
        self.draw_4b_url = (
            draw_4b_url
            or os.environ.get("PLOV_DRAW_4B_URL", f"http://127.0.0.1:{self.draw_4b_port}")
        ).rstrip("/")
        self._explicit_draw_4b_model_path = draw_4b_model_path
        self._explicit_draw_4b_lora_path = draw_4b_lora_path
        self.draw_4b_min_free_gb = _parse_float_env(
            "PLOV_DRAW_4B_MIN_FREE_GB",
            DEFAULT_DRAW_4B_MIN_FREE_GB,
        )
        self.draw_4b_idle_unload_sec = (
            draw_4b_idle_unload_sec
            if draw_4b_idle_unload_sec is not None
            else _parse_float_env("PLOV_DRAW_4B_IDLE_UNLOAD_SEC", DEFAULT_DRAW_4B_IDLE_UNLOAD_SEC)
        )
        self._cache_dirs = cache_dirs
        self.llama_bin = Path(
            str(llama_bin or os.environ.get("PLOV_LLAMA_BIN", "/opt/homebrew/bin/llama-server"))
        )
        self.min_free_gb = (
            min_free_gb
            if min_free_gb is not None
            else _parse_float_env("PLOV_8B_MIN_FREE_GB", DEFAULT_MIN_FREE_GB)
        )
        self.idle_unload_sec = (
            idle_unload_sec
            if idle_unload_sec is not None
            else _parse_float_env("PLOV_8B_IDLE_UNLOAD_SEC", DEFAULT_IDLE_UNLOAD_SEC)
        )
        self.startup_timeout_sec = startup_timeout_sec
        # Bounded thinking keeps an 8B plan under a few seconds on Apple Silicon.
        self.reasoning_budget = max(0, _parse_int_env("PLOV_8B_REASONING_BUDGET", DEFAULT_8B_REASONING_BUDGET))
        if enable_lazy_spawn is None:
            self.enable_lazy_spawn = not bool(os.environ.get("PYTEST_CURRENT_TEST"))
        else:
            self.enable_lazy_spawn = bool(enable_lazy_spawn)
        if auto_download is None:
            self.auto_download = _parse_bool_env("PLOV_8B_AUTO_DOWNLOAD", False)
        else:
            self.auto_download = bool(auto_download)
        if draw_4b_auto_download is None:
            self.draw_4b_auto_download = (
                not bool(os.environ.get("PYTEST_CURRENT_TEST"))
                and _parse_bool_env("PLOV_DRAW_4B_AUTO_DOWNLOAD", True)
            )
        else:
            self.draw_4b_auto_download = bool(draw_4b_auto_download)

        self._spawner = spawner
        self._health_checker = health_checker
        self._spawn_lock = asyncio.Lock()
        self._deep_proc: Any = None
        self._deep_ready_cached: bool = False
        self._deep_last_used_at: float | None = None
        self._draw_4b_proc: Any = None
        self._draw_4b_ready_cached: bool = False
        self._draw_4b_last_used_at: float | None = None
        self._draw_4b_idle_task: asyncio.Task[Any] | None = None
        self._last_active_tier: TierName = FAST_TIER
        self._last_routing_reason: str = "fast_default"
        self._last_fallback_reason: str | None = None
        self._idle_task: asyncio.Task[Any] | None = None

    @property
    def active_tier(self) -> TierName:
        """Current active tier (`2B` or `8B`)."""
        return self._last_active_tier

    @property
    def deep_loaded(self) -> bool:
        if self._deep_proc is not None and getattr(self._deep_proc, "returncode", None) is None:
            return True
        return self._deep_ready_cached

    def resolve_8b_model_path(self) -> Path | None:
        return discover_8b_model(
            cache_dirs=self._cache_dirs,
            explicit_path=self._explicit_deep_model_path,
        )

    def resolve_draw_4b_model_path(self) -> Path | None:
        return discover_4b_drawing_model(
            cache_dirs=self._cache_dirs,
            explicit_path=self._explicit_draw_4b_model_path,
        )

    def resolve_draw_4b_lora_path(self) -> Path | None:
        return discover_4b_drawing_adapter(
            cache_dirs=self._cache_dirs,
            explicit_path=self._explicit_draw_4b_lora_path,
        )

    @property
    def draw_4b_loaded(self) -> bool:
        if self._draw_4b_proc is not None and getattr(self._draw_4b_proc, "returncode", None) is None:
            return True
        return self._draw_4b_ready_cached

    def check_disk_guard(self) -> dict[str, Any]:
        primary_dir = (
            self._cache_dirs[0]
            if self._cache_dirs
            else (Path.home() / ".cache" / "plov" / "models")
        )
        return check_disk_space_for_8b(primary_dir, min_free_gb=self.min_free_gb)

    def touch_deep_tier(self) -> None:
        """Mark the deep tier as used (chat turns) so the idle watchdog keeps it loaded."""
        self._deep_last_used_at = time.monotonic()

    def record_tier_usage(self, tier: TierName, reason: str, fallback_reason: str | None = None) -> None:
        self._last_active_tier = tier
        self._last_routing_reason = reason
        self._last_fallback_reason = fallback_reason
        if tier == DEEP_TIER:
            self._deep_last_used_at = time.monotonic()

    async def _is_url_healthy(self, client: httpx.AsyncClient, base_url: str) -> bool:
        if self._health_checker is not None:
            try:
                return bool(await self._health_checker(client, base_url))
            except Exception:
                return False
        if sys.platform == "win32" and await asyncio.to_thread(_loopback_port_closed, base_url):
            return False
        try:
            resp = await client.get(f"{base_url}/health", timeout=1.2)
            return resp.status_code == 200
        except Exception:
            return False

    async def _default_spawn_8b(self, model_path: Path, port: int) -> asyncio.subprocess.Process:
        log_path = Path("/tmp/plov-llama-8b.log")
        log_file = log_path.open("ab")
        lora = discover_deep_lora(model_path)
        lora_args = ["--lora", str(lora)] if lora is not None else []
        try:
            proc = await asyncio.create_subprocess_exec(
                str(self.llama_bin),
                "-m",
                str(model_path),
                *lora_args,
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "-ngl",
                "99",
                "--flash-attn",
                "on",
                "--offline",
                # Thinking stays available on the deep tier for planning (teach, multi-step);
                # fast decisions opt out per request with `enable_thinking: false`.
                "--reasoning",
                "on",
                "--reasoning-format",
                "deepseek",
                "--reasoning-budget",
                str(self.reasoning_budget),
                "--reasoning-budget-message",
                "Okay, I have enough. Final answer now.",
                "--parallel",
                "1",
                "-c",
                "6144",
                "--log-disable",
                stdout=log_file,
                stderr=log_file,
            )
        finally:
            log_file.close()
        return proc

    def _ensure_idle_watchdog(self) -> None:
        if self.idle_unload_sec <= 0:
            return
        if self._idle_task is not None and not self._idle_task.done():
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return

        async def _watchdog() -> None:
            poll_interval = max(0.05, min(15.0, self.idle_unload_sec / 3.0))
            while True:
                await asyncio.sleep(poll_interval)
                unloaded = await self.maybe_unload_idle_8b()
                if unloaded or self._deep_proc is None:
                    return

        self._idle_task = loop.create_task(_watchdog())

    async def maybe_unload_idle_8b(self) -> bool:
        """Stop router-owned 8B server when idle past `idle_unload_sec` to free unified RAM."""
        if self.idle_unload_sec <= 0:
            return False
        if self._deep_proc is None:
            return False
        if self._deep_last_used_at is None:
            return False
        idle_for = time.monotonic() - self._deep_last_used_at
        if idle_for < self.idle_unload_sec:
            return False
        await self.stop_deep_tier()
        return True

    async def stop_deep_tier(self) -> None:
        """Terminate router-owned lazy 8B llama-server subprocess cleanly."""
        proc = self._deep_proc
        self._deep_proc = None
        self._deep_ready_cached = False
        if self._last_active_tier == DEEP_TIER:
            self._last_active_tier = FAST_TIER
        if proc is None:
            return
        if getattr(proc, "returncode", None) is None:
            try:
                proc.terminate()
                wait_fn = getattr(proc, "wait", None)
                if wait_fn is not None:
                    res = wait_fn()
                    if asyncio.iscoroutine(res):
                        await asyncio.wait_for(res, timeout=5.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    def stop_deep_tier_sync(self) -> None:
        """Synchronous atexit hook to avoid leaving orphan 8B llama-server processes."""
        proc = self._deep_proc
        self._deep_proc = None
        self._deep_ready_cached = False
        if proc is not None and getattr(proc, "returncode", None) is None:
            try:
                proc.terminate()
            except Exception:
                pass
        self.stop_draw_4b_tier_sync()

    async def _default_spawn_draw_4b(
        self,
        model_path: Path,
        lora_path: Path | None,
        port: int,
    ) -> asyncio.subprocess.Process:
        log_path = Path("/tmp/plov-llama-draw-4b.log")
        log_file = log_path.open("ab")
        args = [
            str(self.llama_bin),
            "-m",
            str(model_path),
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "-ngl",
            "99",
            "--flash-attn",
            "on",
            "--offline",
            "--reasoning",
            "off",
            "--reasoning-budget",
            "0",
            "--parallel",
            "1",
            "-c",
            "2048",
            "--log-disable",
        ]
        if lora_path is not None and lora_path.is_file():
            args.extend(["--lora", str(lora_path)])
        try:
            proc = await asyncio.create_subprocess_exec(
                *args,
                stdout=log_file,
                stderr=log_file,
            )
        finally:
            log_file.close()
        return proc

    def _ensure_draw_4b_idle_watchdog(self) -> None:
        if self.draw_4b_idle_unload_sec <= 0:
            return
        if self._draw_4b_idle_task is not None and not self._draw_4b_idle_task.done():
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return

        async def _watchdog() -> None:
            poll_interval = max(0.05, min(15.0, self.draw_4b_idle_unload_sec / 3.0))
            while True:
                await asyncio.sleep(poll_interval)
                unloaded = await self.maybe_unload_idle_draw_4b()
                if unloaded or self._draw_4b_proc is None:
                    return

        self._draw_4b_idle_task = loop.create_task(_watchdog())

    async def maybe_unload_idle_draw_4b(self) -> bool:
        """Stop router-owned 4B Drawing server when idle to keep 16 GB unified memory free."""
        if self.draw_4b_idle_unload_sec <= 0:
            return False
        if self._draw_4b_proc is None or self._draw_4b_last_used_at is None:
            return False
        if time.monotonic() - self._draw_4b_last_used_at < self.draw_4b_idle_unload_sec:
            return False
        await self.stop_draw_4b_tier()
        return True

    async def stop_draw_4b_tier(self) -> None:
        """Terminate router-owned lazy 4B Drawing llama-server subprocess cleanly."""
        proc = self._draw_4b_proc
        self._draw_4b_proc = None
        self._draw_4b_ready_cached = False
        if proc is None:
            return
        if getattr(proc, "returncode", None) is None:
            try:
                proc.terminate()
                wait_fn = getattr(proc, "wait", None)
                if wait_fn is not None:
                    res = wait_fn()
                    if asyncio.iscoroutine(res):
                        await asyncio.wait_for(res, timeout=5.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    def stop_draw_4b_tier_sync(self) -> None:
        proc = self._draw_4b_proc
        self._draw_4b_proc = None
        self._draw_4b_ready_cached = False
        if proc is not None and getattr(proc, "returncode", None) is None:
            try:
                proc.terminate()
            except Exception:
                pass

    async def _maybe_download_draw_4b_file(
        self,
        target_path: Path,
        url: str,
        *,
        min_free_gb: float,
    ) -> tuple[Path | None, str | None]:
        disk = check_disk_space_for_8b(target_path.parent, min_free_gb=min_free_gb)
        if not disk["ok"]:
            return (
                None,
                f"insufficient_disk_space ({disk['free_gb']:.1f} GB free < {disk['min_free_gb']:.1f} GB required)",
            )
        if not self.draw_4b_auto_download:
            return None, "draw_4b_auto_download_disabled"
        curl_bin = shutil.which("curl")
        if not curl_bin:
            return None, "curl_missing_for_4b_download"
        target_path.parent.mkdir(parents=True, exist_ok=True)
        part = target_path.with_name(f"{target_path.name}.part")
        try:
            proc = await asyncio.create_subprocess_exec(
                curl_bin,
                "-fL",
                "-C",
                "-",
                "--silent",
                "--show-error",
                "-o",
                str(part),
                url,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE,
            )
            _, stderr = await asyncio.wait_for(proc.communicate(), timeout=600.0)
            if proc.returncode != 0 or not part.is_file():
                return None, f"draw_4b_download_failed: {stderr.decode('utf-8', errors='replace')[:120]}"
            part.replace(target_path)
            return target_path, None
        except Exception as exc:
            return None, f"draw_4b_download_error: {exc}"

    async def ensure_draw_4b_ready(
        self,
        client: httpx.AsyncClient,
    ) -> tuple[str | None, str, str | None]:
        """Lazily load Qwen3.5-4B + trained Drawing DSL LoRA within the 16 GB RAM budget.

        Returns `(endpoint_url_or_none, model_label, fallback_reason)`.
        """
        lora_path = self.resolve_draw_4b_lora_path()
        label = "BIP 4B · Distil" if lora_path is not None else "Qwen3.5-4B"

        if await self._is_url_healthy(client, self.draw_4b_url):
            self._draw_4b_ready_cached = True
            self._draw_4b_last_used_at = time.monotonic()
            return self.draw_4b_url, label, None

        async with self._spawn_lock:
            if await self._is_url_healthy(client, self.draw_4b_url):
                self._draw_4b_ready_cached = True
                self._draw_4b_last_used_at = time.monotonic()
                return self.draw_4b_url, label, None

            primary_dir = (
                self._cache_dirs[0]
                if self._cache_dirs
                else (Path.home() / ".cache" / "plov-models")
            )
            model_path = self.resolve_draw_4b_model_path()
            if model_path is None:
                model_url = os.environ.get("PLOV_DRAW_4B_MODEL_URL", DEFAULT_DRAW_4B_MODEL_URL).strip()
                if model_url:
                    model_path, dl_err = await self._maybe_download_draw_4b_file(
                        primary_dir / DEFAULT_DRAW_4B_MODEL_FILENAME,
                        model_url,
                        min_free_gb=self.draw_4b_min_free_gb,
                    )
                    if model_path is None:
                        self._draw_4b_ready_cached = False
                        return None, label, dl_err or "draw_4b_model_missing"
                else:
                    return None, label, "draw_4b_model_missing"

            lora_path = self.resolve_draw_4b_lora_path()
            if lora_path is None:
                lora_url = os.environ.get("PLOV_DRAW_4B_LORA_URL", "").strip()
                if lora_url:
                    lora_path, _ = await self._maybe_download_draw_4b_file(
                        primary_dir / "adapters" / "drawing" / DEFAULT_DRAW_4B_LORA_FILENAME,
                        lora_url,
                        min_free_gb=1.0,
                    )
            label = "BIP 4B · Distil" if lora_path is not None else "Qwen3.5-4B"

            if not self.enable_lazy_spawn and self._spawner is None:
                self._draw_4b_ready_cached = False
                return None, label, "draw_4b_lazy_spawn_disabled"

            if self._spawner is None and not self.llama_bin.exists():
                self._draw_4b_ready_cached = False
                return None, label, "llama_server_binary_missing"

            # 16 GB MacBook budget: never hold lazy 8B (~5.0 GB) and lazy 4B Drawing (~3.1 GB) together.
            if self._deep_proc is not None:
                await self.stop_deep_tier()

            try:
                if self._spawner is not None:
                    self._draw_4b_proc = await self._spawner(model_path, self.draw_4b_port)
                else:
                    self._draw_4b_proc = await self._default_spawn_draw_4b(
                        model_path,
                        lora_path,
                        self.draw_4b_port,
                    )
            except Exception as exc:
                self._draw_4b_ready_cached = False
                return None, label, f"draw_4b_spawn_failed: {exc}"

            deadline = time.monotonic() + DEFAULT_DRAW_4B_STARTUP_TIMEOUT_SEC
            while time.monotonic() < deadline:
                if (
                    self._draw_4b_proc is not None
                    and getattr(self._draw_4b_proc, "returncode", None) is not None
                ):
                    await self.stop_draw_4b_tier()
                    return None, label, "draw_4b_process_exited_early"
                if await self._is_url_healthy(client, self.draw_4b_url):
                    self._draw_4b_ready_cached = True
                    self._draw_4b_last_used_at = time.monotonic()
                    self._ensure_draw_4b_idle_watchdog()
                    return self.draw_4b_url, label, None
                await asyncio.sleep(0.15)

            await self.stop_draw_4b_tier()
            return None, label, "draw_4b_startup_timeout"

    async def _maybe_download_8b(self, target_dir: Path) -> tuple[Path | None, str | None]:
        """Download 8B GGUF only when explicitly enabled AND disk-space guard passes (>= 7 GB free)."""
        disk = check_disk_space_for_8b(target_dir, min_free_gb=self.min_free_gb)
        if not disk["ok"]:
            return (
                None,
                f"insufficient_disk_space ({disk['free_gb']:.1f} GB free < {disk['min_free_gb']:.1f} GB required)",
            )
        if not self.auto_download:
            return None, "8b_model_missing"

        target_dir.mkdir(parents=True, exist_ok=True)
        dest = target_dir / DEFAULT_8B_MODEL_FILENAME
        part = target_dir / f"{DEFAULT_8B_MODEL_FILENAME}.part"
        url = os.environ.get("PLOV_8B_MODEL_URL", DEFAULT_8B_MODEL_URL)
        curl_bin = shutil.which("curl")
        if not curl_bin:
            return None, "curl_missing_for_8b_download"
        try:
            proc = await asyncio.create_subprocess_exec(
                curl_bin,
                "-fL",
                "-C",
                "-",
                "--silent",
                "--show-error",
                "-o",
                str(part),
                url,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE,
            )
            _, stderr = await asyncio.wait_for(proc.communicate(), timeout=600.0)
            if proc.returncode != 0 or not part.is_file():
                return None, f"8b_download_failed: {stderr.decode('utf-8', errors='replace')[:120]}"
            part.replace(dest)
            return dest, None
        except Exception as exc:
            return None, f"8b_download_error: {exc}"

    async def ensure_deep_tier_ready(self, client: httpx.AsyncClient) -> tuple[bool, str | None]:
        """Lazily load the ~8B tier on demand, returning (ready, fallback_reason)."""
        # Fast path: 8B server already running (externally or previously lazily spawned).
        if await self._is_url_healthy(client, self.deep_url):
            self._deep_ready_cached = True
            self._deep_last_used_at = time.monotonic()
            return True, None

        async with self._spawn_lock:
            if await self._is_url_healthy(client, self.deep_url):
                self._deep_ready_cached = True
                self._deep_last_used_at = time.monotonic()
                return True, None

            model_path = self.resolve_8b_model_path()
            if model_path is None:
                primary_dir = (
                    self._cache_dirs[0]
                    if self._cache_dirs
                    else (Path.home() / ".cache" / "plov" / "models")
                )
                model_path, dl_err = await self._maybe_download_8b(primary_dir)
                if model_path is None:
                    self._deep_ready_cached = False
                    return False, dl_err or "8b_model_missing"

            if not self.enable_lazy_spawn and self._spawner is None:
                self._deep_ready_cached = False
                return False, "8b_lazy_spawn_disabled"

            if self._spawner is None and not self.llama_bin.exists():
                self._deep_ready_cached = False
                return False, "llama_server_binary_missing"

            # 16 GB MacBook budget: unload lazy 4B Drawing (~3.1 GB) before spawning 8B (~5.0 GB).
            if self._draw_4b_proc is not None:
                await self.stop_draw_4b_tier()

            try:
                if self._spawner is not None:
                    self._deep_proc = await self._spawner(model_path, self.deep_port)
                else:
                    self._deep_proc = await self._default_spawn_8b(model_path, self.deep_port)
            except Exception as exc:
                self._deep_ready_cached = False
                return False, f"8b_spawn_failed: {exc}"

            deadline = time.monotonic() + self.startup_timeout_sec
            while time.monotonic() < deadline:
                if self._deep_proc is not None and getattr(self._deep_proc, "returncode", None) is not None:
                    await self.stop_deep_tier()
                    return False, "8b_process_exited_early"
                if await self._is_url_healthy(client, self.deep_url):
                    self._deep_ready_cached = True
                    self._deep_last_used_at = time.monotonic()
                    self._ensure_idle_watchdog()
                    return True, None
                await asyncio.sleep(0.15)

            await self.stop_deep_tier()
            return False, "8b_startup_timeout"

    async def resolve_endpoint(
        self,
        client: httpx.AsyncClient,
        target_tier: TierName,
    ) -> tuple[str, TierName, bool, str | None]:
        """Resolve HTTP base URL for the requested tier, falling back cleanly to 2B if 8B is unavailable."""
        if target_tier == FAST_TIER:
            return self.fast_url, FAST_TIER, False, None

        ready, reason = await self.ensure_deep_tier_ready(client)
        if ready:
            return self.deep_url, DEEP_TIER, False, None

        self._last_fallback_reason = reason
        return self.fast_url, FAST_TIER, True, reason

    async def get_status(
        self,
        client: httpx.AsyncClient,
        *,
        fast_ready: bool | None = None,
        fast_model_name: str = "",
    ) -> dict[str, Any]:
        """Return router status payload for `/api/health`."""
        is_fast_ready = (
            fast_ready if fast_ready is not None else await self._is_url_healthy(client, self.fast_url)
        )
        is_deep_ready = await self._is_url_healthy(client, self.deep_url)
        self._deep_ready_cached = is_deep_ready
        is_draw_4b_ready = await self._is_url_healthy(client, self.draw_4b_url)
        self._draw_4b_ready_cached = is_draw_4b_ready
        deep_model = self.resolve_8b_model_path()
        draw_4b_model = self.resolve_draw_4b_model_path()
        draw_4b_lora = self.resolve_draw_4b_lora_path()
        disk = self.check_disk_guard()
        effective_active_tier: TierName = (
            DEEP_TIER if (is_deep_ready and self._last_active_tier == DEEP_TIER) else FAST_TIER
        )

        return {
            "active_tier": effective_active_tier,
            "last_routing_reason": self._last_routing_reason,
            "last_fallback_reason": self._last_fallback_reason,
            "fast_tier": {
                "tier": FAST_TIER,
                "ready": is_fast_ready,
                "always_warm": True,
                "url": self.fast_url,
                "model": fast_model_name,
            },
            "deep_tier": {
                "tier": DEEP_TIER,
                "ready": is_deep_ready,
                "loaded": self.deep_loaded or is_deep_ready,
                "lazy": True,
                "port": self.deep_port,
                "url": self.deep_url,
                "model_available": deep_model is not None,
                "model_path": str(deep_model) if deep_model is not None else "",
                "model_file": deep_model.name if deep_model is not None else DEFAULT_8B_MODEL_FILENAME,
                "lora_file": (lambda lora: lora.name if lora is not None else "")(discover_deep_lora(deep_model)),
                "idle_unload_sec": self.idle_unload_sec,
                "disk_free_gb": disk["free_gb"],
                "disk_guard_min_gb": disk["min_free_gb"],
                "disk_guard_ok": disk["ok"],
            },
            "draw_4b_tier": {
                "tier": "4B-DRAW",
                "ready": is_draw_4b_ready,
                "loaded": self.draw_4b_loaded or is_draw_4b_ready,
                "lazy": True,
                "port": self.draw_4b_port,
                "url": self.draw_4b_url,
                "model_available": draw_4b_model is not None,
                "model_file": draw_4b_model.name if draw_4b_model is not None else DEFAULT_DRAW_4B_MODEL_FILENAME,
                "lora_available": draw_4b_lora is not None,
                "lora_file": draw_4b_lora.name if draw_4b_lora is not None else DEFAULT_DRAW_4B_LORA_FILENAME,
                "idle_unload_sec": self.draw_4b_idle_unload_sec,
            },
        }
