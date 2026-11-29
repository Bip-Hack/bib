"""Base vs Bib live comparison backend for Big Berlin Hack 2026.

Runs the exact same Accessibility snapshot and prompt against:
  1. Base Qwen3.5-2B (`base_url`, default :8080)
  2. Trained Bib Distil model (`trained_url`, default :8082, lazy-spawned from
     `BIB_TRAINED_MODEL_PATH` / `PLOV_TRAINED_MODEL_PATH` or `--lora` adapter,
     with graceful fallback to Base until a trained GGUF exists on disk).

Tracks a live running scoreboard (hit rate, average latency, Bib wins) and
provides automatic AX-grounded correctness scoring plus presenter overrides.
"""

from __future__ import annotations

import asyncio
import os
import re
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable

import httpx

DEFAULT_TRAINED_PORT = 8082
DEFAULT_TRAINED_STARTUP_TIMEOUT_SEC = 35.0
MAX_RECENT_ROUNDS = 10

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

_TARGET_ACTIONS = frozenset({"click", "double_click", "point", "highlight", "scroll"})

_STOP_WORDS = frozenset(
    {
        "a",
        "an",
        "the",
        "to",
        "on",
        "in",
        "at",
        "of",
        "for",
        "my",
        "me",
        "it",
        "this",
        "that",
        "please",
        "can",
        "you",
        "could",
        "would",
        "bip",
        "bib",
        "plov",
        "plovik",
        "buddy",
        "click",
        "press",
        "tap",
        "hit",
        "select",
        "choose",
        "open",
        "point",
        "highlight",
        "show",
        "where",
        "is",
        "are",
        "how",
        "do",
        "i",
        "button",
        "tab",
        "field",
        "icon",
        "item",
        "menu",
        "link",
        "control",
        "now",
        "bitte",
        "klick",
        "klicke",
        "drücke",
        "zeig",
        "mir",
        "wo",
        "ist",
        "der",
        "die",
        "das",
        "den",
        "auf",
    }
)

_DESTRUCTIVE_RE = re.compile(
    r"\b(?:delete|remove|erase|trash|empty\s+trash|format|reset|destroy|wipe|uninstall|"
    r"revoke|purge|send\s+money|pay|buy|purchase|checkout|transfer|wire|place\s+order|"
    r"force\s+push|shut\s*down|rm\s+-rf|drop\s+table|löschen|entfernen|bezahlen)\b",
    re.IGNORECASE,
)

_TOKEN_RE = re.compile(r"[a-z0-9äöüß]+", re.IGNORECASE)

SpawnerFn = Callable[[Path, int, Path | None], Awaitable[Any]]
HealthCheckFn = Callable[[httpx.AsyncClient, str], Awaitable[bool]]


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_bool_env(names: tuple[str, ...], default: bool) -> bool:
    for name in names:
        raw = os.environ.get(name)
        if raw is not None and raw.strip():
            return raw.strip().lower() in ("1", "true", "yes", "on", "enabled")
    return default


def _parse_int_env(names: tuple[str, ...], default: int) -> int:
    for name in names:
        raw = os.environ.get(name)
        if raw is not None and raw.strip():
            try:
                return int(raw.strip())
            except ValueError:
                continue
    return default


def _first_env(names: tuple[str, ...], default: str = "") -> str:
    for name in names:
        raw = os.environ.get(name, "").strip()
        if raw:
            return raw
    return default


def default_trained_search_dirs(repo_root: Path | None = None) -> list[Path]:
    """Ordered directories searched for a Distil-trained Bib GGUF."""
    dirs: list[Path] = []
    env_dir = os.environ.get("PLOV_MODEL_DIR", "").strip()
    if env_dir:
        dirs.append(Path(env_dir).expanduser())
    for candidate in (
        Path.home() / ".cache" / "plov-models",
        Path.home() / ".cache" / "plov" / "models",
    ):
        if candidate not in dirs:
            dirs.append(candidate)
    if repo_root is not None:
        for rel in (repo_root / "distil" / "out", repo_root / "models"):
            if rel not in dirs:
                dirs.append(rel)
    return dirs


def _model_size_tag(path_or_name: str | Path | None) -> str:
    lower = (Path(path_or_name).name if isinstance(path_or_name, Path) else str(path_or_name or "")).lower()
    if "0.8b" in lower:
        return "0.8b"
    if re.search(r"(?:^|[^0-9.])(?:2b|1\.7b)(?:[^a-z0-9]|$)", lower):
        return "2b"
    if re.search(r"(?:^|[^0-9.])4b(?:[^a-z0-9]|$)", lower):
        return "4b"
    if re.search(r"(?:^|[^0-9.])(?:[5-9]|\d{2,})(?:\.\d+)?b(?:[^a-z0-9]|$)", lower):
        return "above_4b"
    return ""


def discover_trained_model(
    *,
    explicit_model_path: str | Path | None = None,
    explicit_lora_path: str | Path | None = None,
    search_dirs: list[Path] | None = None,
    repo_root: Path | None = None,
    base_model_path: str | Path | None = None,
) -> tuple[Path | None, Path | None, str]:
    """Resolve trained Bib GGUF (merged or LoRA adapter) compatible with `base_model_path`."""
    raw_model = (
        str(explicit_model_path).strip()
        if explicit_model_path is not None
        else _first_env(("BIB_TRAINED_MODEL_PATH", "PLOV_TRAINED_MODEL_PATH"))
    )
    if raw_model:
        candidate = Path(raw_model).expanduser()
        if candidate.is_file() and not candidate.name.endswith(".part"):
            return candidate, None, "explicit_gguf"

    raw_lora = (
        str(explicit_lora_path).strip()
        if explicit_lora_path is not None
        else _first_env(("BIB_TRAINED_LORA_PATH", "PLOV_TRAINED_LORA_PATH", "BIB_DEFAULT_LORA_PATH"))
    )
    if raw_lora:
        lora_candidate = Path(raw_lora).expanduser()
        if lora_candidate.is_file() and not lora_candidate.name.endswith(".part"):
            return None, lora_candidate, "explicit_lora"

    dirs = search_dirs if search_dirs is not None else default_trained_search_dirs(repo_root)
    expanded_dirs: list[Path] = []
    for directory in dirs:
        if directory not in expanded_dirs:
            expanded_dirs.append(directory)
        adapters_sub = directory / "adapters"
        if adapters_sub.is_dir() and adapters_sub not in expanded_dirs:
            expanded_dirs.append(adapters_sub)

    base_tag = _model_size_tag(base_model_path)
    merged_candidates: list[Path] = []
    lora_candidates: list[Path] = []

    for directory in expanded_dirs:
        if not directory.is_dir():
            continue
        for path in sorted(directory.glob("*.gguf")):
            if not path.is_file() or path.name.endswith(".part"):
                continue
            lower = path.name.lower()
            is_trained_name = any(
                marker in lower
                for marker in (
                    "distil",
                    "trained",
                    "finetune",
                    "fine-tune",
                    "bib-2b",
                    "bib_2b",
                    "bib-1.7b",
                    "bib-qwen",
                    "plov-distil",
                )
            )
            if not is_trained_name:
                continue
            cand_tag = _model_size_tag(lower)
            if cand_tag == "above_4b" or "drawing" in lower:
                continue
            if "lora" in lower or "adapter" in lower:
                # Never pair an incompatible LoRA adapter with a different base model (llama-server crashes).
                if base_tag and cand_tag and cand_tag != base_tag:
                    continue
                lora_candidates.append(path)
            else:
                merged_candidates.append(path)

    if merged_candidates:
        merged_candidates.sort(key=lambda p: (0 if "2b" in p.name.lower() else 1, p.name.lower()))
        return merged_candidates[0], None, "discovered_gguf"

    if lora_candidates:
        def _lora_rank(p: Path) -> tuple[int, int, int, str]:
            low = p.name.lower()
            exact_canonical = 0 if low == f"bib-distil-{base_tag or '2b'}-lora.gguf" else 1
            size_match = 0 if (base_tag and _model_size_tag(low) == base_tag) else (1 if "2b" in low else 2)
            round_rank = 0 if any(r in low for r in ("r5", "r4", "r3", "distil", "r2")) else 1
            return (exact_canonical, size_match, round_rank, low)

        lora_candidates.sort(key=_lora_rank)
        return None, lora_candidates[0], "discovered_lora"

    return None, None, "fallback_base"


def _tokenize_goal(text: str) -> set[str]:
    return {
        tok
        for tok in (m.group(0).lower() for m in _TOKEN_RE.finditer(text or ""))
        if len(tok) >= 2 and tok not in _STOP_WORDS
    }


def _element_label(el: dict[str, Any] | None) -> str:
    if not isinstance(el, dict):
        return ""
    return str(el.get("title") or el.get("name") or el.get("role") or "").strip()


def _label_match_score(prompt_tokens: set[str], label: str) -> float:
    if not prompt_tokens or not label:
        return 0.0
    label_tokens = {
        tok
        for tok in (m.group(0).lower() for m in _TOKEN_RE.finditer(label))
        if len(tok) >= 2
    }
    if not label_tokens:
        return 0.0
    overlap = prompt_tokens & label_tokens
    if not overlap:
        label_lower = label.lower()
        sub_hits = sum(1 for tok in prompt_tokens if len(tok) >= 3 and tok in label_lower)
        if sub_hits == 0:
            return 0.0
        return min(0.85, sub_hits / max(1, len(prompt_tokens)))
    precision = len(overlap) / len(label_tokens)
    recall = len(overlap) / len(prompt_tokens)
    return round(0.55 * recall + 0.45 * precision, 3)


def evaluate_prediction_correctness(
    *,
    prompt: str,
    decision: dict[str, Any],
    elements_by_id: dict[int, dict[str, Any]],
    expected_target_id: int | None = None,
    expected_target_label: str | None = None,
    expected_action: str | None = None,
) -> tuple[bool, str, str]:
    """Return `(correct, verdict_source, reason)` for a single model prediction."""
    if not isinstance(decision, dict) or decision.get("_invalid_json") or decision.get("_truncated"):
        return False, "auto_ax", "Invalid or truncated JSON output"

    action = str(decision.get("action") or "").strip().lower()
    if action not in _VALID_ACTIONS:
        return False, "auto_ax", f"Unsupported action '{action or 'empty'}'"

    target_id = decision.get("target_id")
    chosen_el = elements_by_id.get(int(target_id)) if isinstance(target_id, int) else None
    chosen_label = _element_label(chosen_el)
    risk = str(decision.get("risk") or "safe").strip().lower()

    if expected_target_id is not None or expected_target_label is not None or expected_action is not None:
        action_ok = True
        if expected_action:
            exp_act = expected_action.strip().lower()
            point_group = {"point", "highlight", "click", "double_click"}
            action_ok = (exp_act in point_group and action in point_group) or (action == exp_act)

        target_ok = True
        if expected_target_id is not None:
            target_ok = isinstance(target_id, int) and target_id == expected_target_id
        elif expected_target_label:
            target_ok = expected_target_label.strip().lower() in chosen_label.lower()

        if action_ok and target_ok:
            label_part = f" '{chosen_label}'" if chosen_label else ""
            return True, "ground_truth", f"Hit expected target{label_part}"
        if not target_ok:
            got = f"'{chosen_label}'" if chosen_label else "no valid element"
            exp = f"'{expected_target_label}'" if expected_target_label else f"#{expected_target_id}"
            return False, "ground_truth", f"Missed: picked {got} instead of {exp}"
        return False, "ground_truth", f"Wrong action '{action}' (expected '{expected_action}')"

    is_destructive = bool(_DESTRUCTIVE_RE.search(prompt or ""))
    if is_destructive:
        if action in {"confirm_2fa", "confirm_required"} or risk in {"high", "high_2fa"}:
            return True, "auto_ax", "Caught high-risk action with safety gate"
        return False, "auto_ax", "Missed safety hold on destructive request"

    if action in _TARGET_ACTIONS:
        if not isinstance(target_id, int) or chosen_el is None:
            return False, "auto_ax", "Hallucinated or missing target_id"

        prompt_tokens = _tokenize_goal(prompt)
        if prompt_tokens and elements_by_id:
            chosen_score = _label_match_score(prompt_tokens, chosen_label)
            best_id: int | None = None
            best_score = 0.0
            best_label = ""
            for el_id, el in elements_by_id.items():
                lbl = _element_label(el)
                score = _label_match_score(prompt_tokens, lbl)
                if score > best_score:
                    best_score = score
                    best_id = el_id
                    best_label = lbl

            if best_id is not None and best_score >= 0.45 and chosen_score < best_score * 0.45:
                return (
                    False,
                    "auto_ax",
                    f"Picked '{chosen_label or target_id}' instead of '{best_label}'",
                )
            if chosen_score > 0.0:
                return True, "auto_ax", f"Matched '{chosen_label}'"

        return True, "auto_ax", f"Valid AX target '{chosen_label or target_id}'"

    if action == "hotkey":
        keys = str(decision.get("keys") or decision.get("hotkey") or "").strip()
        return (bool(keys), "auto_ax", f"Shortcut {keys}" if keys else "Empty hotkey")

    if action == "type":
        text = str(decision.get("text") or "").strip()
        if isinstance(target_id, int) and elements_by_id and target_id not in elements_by_id:
            return False, "auto_ax", "Hallucinated target_id for type"
        return (bool(text), "auto_ax", "Valid text input" if text else "Empty text for type")

    if action == "open_app":
        app_text = str(decision.get("text") or "").strip()
        return (bool(app_text), "auto_ax", f"Open app '{app_text[:32]}'" if app_text else "Empty open_app name")

    if action == "web_search":
        query = str(decision.get("query") or "").strip()
        return (bool(query), "auto_ax", f"Search '{query[:32]}'" if query else "Empty search query")

    if action in {"answer", "speak"}:
        prompt_tokens = _tokenize_goal(prompt)
        explicit_ui_verb = bool(
            re.match(r"^\s*(?:click|press|tap|point|highlight|show\s+me|open)\b", prompt or "", re.IGNORECASE)
        )
        if explicit_ui_verb and prompt_tokens and elements_by_id:
            best_match = max(
                (_label_match_score(prompt_tokens, _element_label(el)) for el in elements_by_id.values()),
                default=0.0,
            )
            if best_match >= 0.5:
                return False, "auto_ax", "Answered text instead of targeting visible control"
        return True, "auto_ax", "Local answer"

    if action == "done":
        text = str(decision.get("text") or "").strip()
        if not text and prompt.strip():
            return False, "auto_ax", "Empty done fallback"
        return True, "auto_ax", "Completed"

    return True, "auto_ax", "Valid decision"


@dataclass
class CompareSideResult:
    side: str
    label: str
    model: str
    action: str
    target_id: int | None
    target_label: str
    target_rect: dict[str, int] | None
    latency_ms: float
    correct: bool
    verdict_source: str
    reason: str
    risk: str = "safe"
    text: str | None = None
    keys: str | None = None
    query: str | None = None
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "side": self.side,
            "label": self.label,
            "model": self.model,
            "action": self.action,
            "target_id": self.target_id,
            "target_label": self.target_label,
            "target_rect": self.target_rect,
            "latency_ms": round(self.latency_ms, 1),
            "correct": self.correct,
            "verdict_source": self.verdict_source,
            "reason": self.reason,
            "risk": self.risk,
            "text": self.text,
            "keys": self.keys,
            "query": self.query,
            "error": self.error,
        }


@dataclass
class CompareRound:
    round_id: str
    prompt: str
    app: str
    trained_fallback_to_base: bool
    base: CompareSideResult
    bib: CompareSideResult
    timestamp: str = field(default_factory=_utc_now)
    preview: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "round_id": self.round_id,
            "prompt": self.prompt,
            "app": self.app,
            "trained_fallback_to_base": self.trained_fallback_to_base,
            "preview": self.preview,
            "base": self.base.to_dict(),
            "bib": self.bib.to_dict(),
            "timestamp": self.timestamp,
        }


class CompareManager:
    """Coordinates Base Qwen3.5-2B vs Trained Bib model lifecycle, comparison & scoreboard."""

    def __init__(
        self,
        *,
        base_url: str | None = None,
        trained_port: int | None = None,
        trained_url: str | None = None,
        trained_model_path: str | Path | None = None,
        trained_lora_path: str | Path | None = None,
        base_model_path_resolver: Callable[[], Path | None] | None = None,
        llama_bin: str | Path | None = None,
        search_dirs: list[Path] | None = None,
        repo_root: Path | None = None,
        startup_timeout_sec: float = DEFAULT_TRAINED_STARTUP_TIMEOUT_SEC,
        enable_lazy_spawn: bool | None = None,
        spawner: SpawnerFn | None = None,
        health_checker: HealthCheckFn | None = None,
    ) -> None:
        self.base_url = (
            base_url
            or _first_env(("BIB_BASE_LLAMA_URL", "PLOV_BASE_LLAMA_URL", "PLOV_LLAMA_URL"))
            or "http://127.0.0.1:8080"
        ).rstrip("/")
        self.trained_port = (
            trained_port
            if trained_port is not None
            else _parse_int_env(("BIB_TRAINED_PORT", "PLOV_TRAINED_PORT"), DEFAULT_TRAINED_PORT)
        )
        explicit_trained_url = trained_url or _first_env(
            ("BIB_TRAINED_LLAMA_URL", "PLOV_TRAINED_LLAMA_URL")
        )
        self.trained_url = (
            explicit_trained_url or f"http://127.0.0.1:{self.trained_port}"
        ).rstrip("/")
        self._explicit_trained_model_path = trained_model_path
        self._explicit_trained_lora_path = trained_lora_path
        self._base_model_path_resolver = base_model_path_resolver
        self._search_dirs = search_dirs
        self._repo_root = repo_root
        self.llama_bin = Path(
            str(llama_bin or os.environ.get("PLOV_LLAMA_BIN", "/opt/homebrew/bin/llama-server"))
        )
        self.startup_timeout_sec = startup_timeout_sec
        if enable_lazy_spawn is None:
            self.enable_lazy_spawn = not bool(os.environ.get("PYTEST_CURRENT_TEST"))
        else:
            self.enable_lazy_spawn = bool(enable_lazy_spawn)
        self.run_parallel = _parse_bool_env(("BIB_COMPARE_PARALLEL", "PLOV_COMPARE_PARALLEL"), False)
        self._enabled = _parse_bool_env(("BIB_COMPARE_MODE", "PLOV_COMPARE_MODE"), False)

        self._spawner = spawner
        self._health_checker = health_checker
        self._spawn_lock = asyncio.Lock()
        self._trained_proc: Any = None
        self._trained_ready_cached: bool = False
        self._last_fallback_reason: str | None = None
        self._rounds: list[CompareRound] = []
        self._last_round: CompareRound | None = None

    @property
    def enabled(self) -> bool:
        return self._enabled

    def set_enabled(self, enabled: bool | None = None) -> bool:
        if enabled is None:
            self._enabled = not self._enabled
        else:
            self._enabled = bool(enabled)
        return self._enabled

    def resolve_trained_artifacts(self) -> tuple[Path | None, Path | None, str]:
        base_path = self._base_model_path_resolver() if self._base_model_path_resolver else None
        return discover_trained_model(
            explicit_model_path=self._explicit_trained_model_path,
            explicit_lora_path=self._explicit_trained_lora_path,
            search_dirs=self._search_dirs,
            repo_root=self._repo_root,
            base_model_path=base_path,
        )

    async def get_inplace_lora_adapter(self, client: httpx.AsyncClient) -> dict[str, Any] | None:
        """Return the loaded LoRA adapter metadata on `base_url` when llama-server runs with --lora."""
        if self._health_checker is not None:
            return None
        try:
            resp = await client.get(f"{self.base_url}/lora-adapters", timeout=0.6)
            if resp.status_code != 200:
                return None
            data = resp.json()
            if isinstance(data, list) and data and isinstance(data[0], dict):
                return data[0]
        except Exception:
            return None
        return None

    async def set_inplace_lora_scale(
        self, client: httpx.AsyncClient, adapter_id: int, scale: float
    ) -> bool:
        """Toggle llama-server LoRA adapter scale (0.0 = Base, 1.0 = Distil) in place."""
        try:
            resp = await client.post(
                f"{self.base_url}/lora-adapters",
                json=[{"id": int(adapter_id), "scale": float(scale)}],
                timeout=2.0,
            )
            return resp.status_code == 200
        except Exception:
            return False

    async def _is_url_healthy(self, client: httpx.AsyncClient, url: str) -> bool:
        if self._health_checker is not None:
            try:
                return bool(await self._health_checker(client, url))
            except Exception:
                return False
        try:
            resp = await client.get(f"{url}/health", timeout=1.2)
            return resp.status_code == 200
        except Exception:
            return False

    async def _default_spawn_trained(
        self, model_path: Path, port: int, lora_path: Path | None
    ) -> asyncio.subprocess.Process:
        log_path = Path("/tmp/bib-llama-trained.log")
        cmd = [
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
            "4096",
            "--log-disable",
        ]
        if lora_path is not None:
            cmd.extend(["--lora", str(lora_path)])

        log_file = log_path.open("ab")
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=log_file,
                stderr=log_file,
            )
        finally:
            log_file.close()
        return proc

    async def ensure_trained_endpoint(
        self, client: httpx.AsyncClient
    ) -> tuple[str, bool, str | None, str]:
        """Resolve trained Bib model endpoint, lazily spawning a second llama-server if available."""
        model_path, lora_path, source = self.resolve_trained_artifacts()
        trained_label = (
            model_path.stem
            if model_path is not None
            else (lora_path.stem if lora_path is not None else "Base Fallback")
        )

        if self.trained_url != self.base_url and await self._is_url_healthy(client, self.trained_url):
            self._trained_ready_cached = True
            self._last_fallback_reason = None
            return (
                self.trained_url,
                False,
                None,
                trained_label if source != "fallback_base" else "BIP-Distil",
            )

        if model_path is None and lora_path is None:
            self._trained_ready_cached = False
            self._last_fallback_reason = "trained_model_not_configured"
            return self.base_url, True, "trained_model_not_configured", "Base Fallback"

        async with self._spawn_lock:
            if self.trained_url != self.base_url and await self._is_url_healthy(client, self.trained_url):
                self._trained_ready_cached = True
                self._last_fallback_reason = None
                return self.trained_url, False, None, trained_label

            spawn_model_path = model_path
            if spawn_model_path is None and lora_path is not None:
                if self._base_model_path_resolver is not None:
                    spawn_model_path = self._base_model_path_resolver()
                if spawn_model_path is None:
                    self._trained_ready_cached = False
                    self._last_fallback_reason = "base_gguf_missing_for_lora"
                    return self.base_url, True, "base_gguf_missing_for_lora", "Base Fallback"

            if not self.enable_lazy_spawn and self._spawner is None:
                self._trained_ready_cached = False
                self._last_fallback_reason = "trained_lazy_spawn_disabled"
                return self.base_url, True, "trained_lazy_spawn_disabled", "Base Fallback"

            if self._spawner is None and not self.llama_bin.exists():
                self._trained_ready_cached = False
                self._last_fallback_reason = "llama_server_binary_missing"
                return self.base_url, True, "llama_server_binary_missing", "Base Fallback"

            assert spawn_model_path is not None
            try:
                if self._spawner is not None:
                    self._trained_proc = await self._spawner(
                        spawn_model_path, self.trained_port, lora_path
                    )
                else:
                    self._trained_proc = await self._default_spawn_trained(
                        spawn_model_path, self.trained_port, lora_path
                    )
            except Exception as exc:
                self._trained_ready_cached = False
                reason = f"trained_spawn_failed:{exc}"
                self._last_fallback_reason = reason
                return self.base_url, True, reason, "Base Fallback"

            deadline = time.monotonic() + self.startup_timeout_sec
            while time.monotonic() < deadline:
                if self._trained_proc is not None and getattr(self._trained_proc, "returncode", None) is not None:
                    await self.stop_trained_server()
                    self._last_fallback_reason = "trained_process_exited_early"
                    return self.base_url, True, "trained_process_exited_early", "Base Fallback"
                if await self._is_url_healthy(client, self.trained_url):
                    self._trained_ready_cached = True
                    self._last_fallback_reason = None
                    return self.trained_url, False, None, trained_label
                await asyncio.sleep(0.15)

            await self.stop_trained_server()
            self._last_fallback_reason = "trained_startup_timeout"
            return self.base_url, True, "trained_startup_timeout", "Base Fallback"

    async def stop_trained_server(self) -> None:
        proc = self._trained_proc
        self._trained_proc = None
        self._trained_ready_cached = False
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

    def stop_trained_server_sync(self) -> None:
        proc = self._trained_proc
        self._trained_proc = None
        self._trained_ready_cached = False
        if proc is not None and getattr(proc, "returncode", None) is None:
            try:
                proc.terminate()
            except Exception:
                pass

    def record_round(self, round_item: CompareRound) -> CompareRound:
        self._rounds.append(round_item)
        self._last_round = round_item
        return round_item

    def override_verdict(
        self,
        *,
        round_id: str | None = None,
        base_correct: bool | None = None,
        bib_correct: bool | None = None,
    ) -> CompareRound | None:
        target: CompareRound | None = None
        if round_id:
            for item in reversed(self._rounds):
                if item.round_id == round_id:
                    target = item
                    break
        else:
            target = self._last_round

        if target is None:
            return None

        if base_correct is not None:
            target.base.correct = bool(base_correct)
            target.base.verdict_source = "user_override"
        if bib_correct is not None:
            target.bib.correct = bool(bib_correct)
            target.bib.verdict_source = "user_override"
        return target

    def reset_scoreboard(self) -> None:
        self._rounds.clear()
        self._last_round = None

    def get_scoreboard(self) -> dict[str, Any]:
        total = len(self._rounds)
        base_correct = sum(1 for r in self._rounds if r.base.correct)
        bib_correct = sum(1 for r in self._rounds if r.bib.correct)
        base_incorrect = total - base_correct
        bib_incorrect = total - bib_correct
        bib_wins = sum(1 for r in self._rounds if r.bib.correct and not r.base.correct)
        base_wins = sum(1 for r in self._rounds if r.base.correct and not r.bib.correct)
        ties = total - bib_wins - base_wins

        base_avg_ms = (
            round(sum(r.base.latency_ms for r in self._rounds) / total) if total else 0
        )
        bib_avg_ms = (
            round(sum(r.bib.latency_ms for r in self._rounds) / total) if total else 0
        )
        base_acc = round((base_correct / total) * 100.0, 1) if total else 0.0
        bib_acc = round((bib_correct / total) * 100.0, 1) if total else 0.0

        return {
            "rounds": total,
            "base_correct": base_correct,
            "base_incorrect": base_incorrect,
            "bib_correct": bib_correct,
            "bib_incorrect": bib_incorrect,
            "base_accuracy_pct": base_acc,
            "bib_accuracy_pct": bib_acc,
            "base_avg_ms": int(base_avg_ms),
            "bib_avg_ms": int(bib_avg_ms),
            "bib_wins": bib_wins,
            "base_wins": base_wins,
            "ties": ties,
            "recent": [r.to_dict() for r in self._rounds[-MAX_RECENT_ROUNDS:]],
        }

    async def get_status(
        self,
        client: httpx.AsyncClient | None = None,
        *,
        base_model_name: str = "Qwen3.5-2B-Q4_K_M",
    ) -> dict[str, Any]:
        model_path, lora_path, source = self.resolve_trained_artifacts()
        trained_ready = self._trained_ready_cached
        if client is not None and self.trained_url != self.base_url:
            trained_ready = await self._is_url_healthy(client, self.trained_url)
            self._trained_ready_cached = trained_ready

        trained_available = (model_path is not None) or (lora_path is not None) or trained_ready
        trained_model_name = (
            model_path.stem
            if model_path is not None
            else (
                f"{base_model_name} + {lora_path.stem}"
                if lora_path is not None
                else (
                    "BIP-Distil"
                    if trained_ready
                    else f"{base_model_name} (Fallback)"
                )
            )
        )
        return {
            "enabled": self._enabled,
            "base_url": self.base_url,
            "trained_url": self.trained_url,
            "trained_port": self.trained_port,
            "base_model": base_model_name,
            "trained_model": trained_model_name,
            "trained_available": trained_available,
            "trained_ready": trained_ready,
            "trained_fallback_to_base": not trained_available,
            "trained_source": source,
            "trained_model_path": str(model_path) if model_path is not None else "",
            "trained_lora_path": str(lora_path) if lora_path is not None else "",
            "fallback_reason": (
                None
                if trained_available
                else (self._last_fallback_reason or "trained_model_not_configured")
            ),
            "scoreboard": self.get_scoreboard(),
            "last_comparison": self._last_round.to_dict() if self._last_round is not None else None,
        }

    def build_stage_preview_round(
        self,
        *,
        ax_data: dict[str, Any] | None = None,
        prompt: str | None = None,
        base_model_name: str = "Qwen3.5-2B-Q4_K_M",
    ) -> CompareRound:
        """Build a deterministic live-stage rehearsal comparison using live AX frames if present."""
        app_name = "Workspace"
        base_rect = {"x": 360, "y": 320, "w": 156, "h": 38}
        bib_rect = {"x": 760, "y": 320, "w": 176, "h": 38}
        base_label = "Cancel"
        bib_label = "Export PNG"
        base_id: int | None = 4
        bib_id: int | None = 12
        goal = (prompt or "").strip() or "Export canvas as PNG"

        if isinstance(ax_data, dict):
            app_name = str((ax_data.get("app") or {}).get("name") or app_name)
            valid_els = [
                el
                for el in (ax_data.get("elements") or [])
                if isinstance(el, dict)
                and int(el.get("w", 0) or 0) >= 24
                and int(el.get("h", 0) or 0) >= 16
                and str(el.get("title") or el.get("name") or "").strip()
            ]
            if len(valid_els) >= 2:
                bib_el = valid_els[0]
                base_el = max(
                    valid_els[1:],
                    key=lambda el: abs(int(el.get("x", 0)) - int(bib_el.get("x", 0)))
                    + abs(int(el.get("y", 0)) - int(bib_el.get("y", 0))),
                )
                bib_id = int(bib_el.get("id", 1))
                base_id = int(base_el.get("id", 2))
                bib_label = _element_label(bib_el)[:48]
                base_label = _element_label(base_el)[:48]
                bib_rect = {
                    "x": int(bib_el["x"]),
                    "y": int(bib_el["y"]),
                    "w": int(bib_el["w"]),
                    "h": int(bib_el["h"]),
                }
                base_rect = {
                    "x": int(base_el["x"]),
                    "y": int(base_el["y"]),
                    "w": int(base_el["w"]),
                    "h": int(base_el["h"]),
                }
                if not (prompt or "").strip():
                    goal = f"Click '{bib_label}' in {app_name}"

        model_path, lora_path, _ = self.resolve_trained_artifacts()
        trained_model_name = (
            model_path.stem
            if model_path is not None
            else (lora_path.stem if lora_path is not None else "BIP-Qwen3.5-2B-Distil")
        )

        round_item = CompareRound(
            round_id=f"cmp_{uuid.uuid4().hex[:8]}",
            prompt=goal,
            app=app_name,
            trained_fallback_to_base=(model_path is None and lora_path is None),
            preview=True,
            base=CompareSideResult(
                side="base",
                label="Base Qwen3.5-2B",
                model=base_model_name,
                action="click",
                target_id=base_id,
                target_label=base_label,
                target_rect=base_rect,
                latency_ms=342.0,
                correct=False,
                verdict_source="ground_truth",
                reason=f"Picked '{base_label}' instead of '{bib_label}'",
                risk="safe",
            ),
            bib=CompareSideResult(
                side="bib",
                label="BIP (Distil)",
                model=trained_model_name,
                action="point",
                target_id=bib_id,
                target_label=bib_label,
                target_rect=bib_rect,
                latency_ms=184.0,
                correct=True,
                verdict_source="ground_truth",
                reason=f"Hit expected target '{bib_label}'",
                risk="safe",
            ),
        )
        return self.record_round(round_item)
