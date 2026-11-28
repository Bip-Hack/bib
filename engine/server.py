"""Plov Local Computer-Use Preview Engine (100% Offline, 127.0.0.1:8765).

Connects macOS batched AXUIElement capture (`engine/bin/plov-ax`) to a local
Metal-accelerated `llama-server` (:8080) with strict JSON schema decoding and
live WebSocket broadcasts (`WS /ws`) for the Buddy UI and macOS BorderBeam shell.
"""

from __future__ import annotations

import asyncio
import atexit
import json
import os
import re
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

import httpx
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

try:
    from .agent_desktop import AgentDesktopAdapter
    from .telemetry import TelemetryStore
    from .voice import HybridVoiceDaemon, VoiceMode
    from .vonage_2fa import TwoFAChannel, Vonage2FAGate
except ImportError:
    from agent_desktop import AgentDesktopAdapter
    from telemetry import TelemetryStore
    from voice import HybridVoiceDaemon, VoiceMode
    from vonage_2fa import TwoFAChannel, Vonage2FAGate

# ---------------------------------------------------------------------------
# Paths & Runtime Config (strictly loopback / offline)
# ---------------------------------------------------------------------------

ENGINE_DIR = Path(__file__).resolve().parent
REPO_ROOT = ENGINE_DIR.parent


def _load_dotenv(env_path: Path) -> None:
    """Populate unset environment variables from a local .env file if present."""
    if not env_path.is_file():
        return
    try:
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            key = key.strip()
            val = val.strip().strip("'").strip('"')
            if key and val and key not in os.environ:
                os.environ[key] = val
    except OSError:
        return


_load_dotenv(REPO_ROOT / ".env")

AX_BIN_PATH = Path(os.environ.get("PLOV_AX_BIN", str(ENGINE_DIR / "bin" / "plov-ax")))
LLAMA_BASE_URL = os.environ.get("PLOV_LLAMA_URL", "http://127.0.0.1:8080").rstrip("/")
MODEL_CACHE_DIR = Path(
    os.environ.get("PLOV_MODEL_DIR", str(Path.home() / ".cache" / "plov-models"))
)

_TIER_RE = re.compile(r"(?:^|[^a-z0-9])(\d+(?:\.\d+)?)b(?:[^a-z0-9]|$)", re.IGNORECASE)
_QUANT_RE = re.compile(
    r"(IQ\d+_[A-Z0-9_]+|Q\d+_[A-Z0-9_]+|Q\d+_\d+|BF16|F16|FP16)",
    re.IGNORECASE,
)


def discover_local_model(cache_dir: Path | None = None) -> Path | None:
    """Resolve local GGUF model: explicit PLOV_MODEL_PATH -> cached 4B GGUF -> 0.8B fallback."""
    explicit = os.environ.get("PLOV_MODEL_PATH", "").strip()
    if explicit:
        explicit_path = Path(explicit).expanduser()
        if explicit_path.is_file():
            return explicit_path

    search_dir = cache_dir or Path(
        os.environ.get("PLOV_MODEL_DIR", str(MODEL_CACHE_DIR))
    ).expanduser()
    if not search_dir.is_dir():
        return None

    candidates = sorted(
        p for p in search_dir.glob("*.gguf") if p.is_file() and not p.name.endswith(".part")
    )
    if not candidates:
        return None

    def _priority(path: Path) -> tuple[int, str]:
        lower = path.name.lower()
        if "qwen3.5-4b" in lower:
            return (0, lower)
        if "qwen3-4b" in lower:
            return (1, lower)
        if _TIER_RE.search(lower) and _TIER_RE.search(lower).group(1) == "4":  # type: ignore[union-attr]
            return (2, lower)
        if "4b" in lower:
            return (3, lower)
        if "qwen3.5-0.8b" in lower:
            return (4, lower)
        return (5, lower)

    candidates.sort(key=_priority)
    return candidates[0]


def parse_model_metadata(model_ref: str | Path | None) -> dict[str, str]:
    """Extract filename, model stem, parameter tier (e.g. '4B' / '0.8B'), and quantization."""
    raw = str(model_ref or "").strip()
    if not raw:
        raw = "Qwen3.5-0.8B-Q4_K_M.gguf"
    base_name = Path(raw).name
    stem = Path(base_name).stem if base_name.lower().endswith(".gguf") else base_name
    model_file = base_name if base_name.lower().endswith(".gguf") else f"{stem}.gguf"

    tier_match = _TIER_RE.search(stem)
    if tier_match:
        tier_num = tier_match.group(1)
        model_tier = f"{tier_num}B"
    elif "4b" in stem.lower():
        model_tier = "4B"
    elif "0.8b" in stem.lower():
        model_tier = "0.8B"
    else:
        model_tier = "unknown"

    quant_match = _QUANT_RE.search(stem)
    model_quant = quant_match.group(1).upper() if quant_match else "unknown"

    return {
        "model_name": stem,
        "model_file": model_file,
        "model_tier": model_tier,
        "model_quant": model_quant,
    }


def _resolve_default_model_info() -> dict[str, str]:
    env_name = os.environ.get("PLOV_MODEL_NAME", "").strip()
    env_path = os.environ.get("PLOV_MODEL_PATH", "").strip()
    if env_path:
        meta = parse_model_metadata(env_path)
        meta["model_path"] = env_path
        return meta
    discovered = discover_local_model()
    if discovered is not None:
        meta = parse_model_metadata(discovered)
        meta["model_path"] = str(discovered)
        return meta
    meta = parse_model_metadata(env_name or "Qwen3.5-4B-Q4_K_M.gguf")
    meta["model_path"] = ""
    return meta


_INITIAL_MODEL_INFO = _resolve_default_model_info()
DEFAULT_MODEL_NAME = _INITIAL_MODEL_INFO["model_name"]

# Scan both engine/skills/*.json and repo-root skills/*.json so any teammate can drop a plugin anywhere
SKILL_DIRS = [ENGINE_DIR / "skills", REPO_ROOT / "skills"]

DESTRUCTIVE_KEYWORDS = (
    "delete",
    "remove",
    "erase",
    "trash",
    "empty trash",
    "format",
    "reset",
    "destroy",
    "wipe",
    "uninstall",
    "revoke",
    "purge",
    "send",
    "pay",
    "buy",
    "purchase",
    "checkout",
    "transfer",
    "wire",
    "place order",
    "publish",
    "merge",
    "force push",
    "shut down",
    "shutdown",
    "restart",
    "log out",
    "sign out",
    "quit",
    "kill",
    "terminate",
    "rm -rf",
    "drop table",
    "löschen",
    "entfernen",
    "bezahlen",
    "kaufen",
    "senden",
)

DESTRUCTIVE_HOTKEYS = {
    "cmd+q",
    "command+q",
    "cmd+backspace",
    "command+backspace",
    "cmd+shift+backspace",
    "command+shift+backspace",
    "cmd+option+esc",
    "command+option+esc",
}

# Strict JSON Schema sent to local llama-server (enable_thinking=false)
ACTION_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["action", "target_id", "x", "y", "speech", "mood", "risk"],
    "properties": {
        "action": {
            "type": "string",
            "enum": [
                "click",
                "double_click",
                "type",
                "hotkey",
                "scroll",
                "highlight",
                "speak",
                "confirm_required",
                "noop",
            ],
        },
        "target_id": {"type": ["integer", "null"]},
        "x": {"type": ["number", "null"]},
        "y": {"type": ["number", "null"]},
        "text": {"type": ["string", "null"]},
        "hotkey": {"type": ["string", "null"]},
        "speech": {"type": "string"},
        "mood": {
            "type": "string",
            "enum": ["happy", "focused", "excited", "cautious", "alert", "sleepy"],
        },
        "risk": {"type": "string", "enum": ["low", "medium", "high", "high_2fa"]},
    },
}

# ---------------------------------------------------------------------------
# Pydantic Contracts
# ---------------------------------------------------------------------------


class TargetRect(BaseModel):
    x: int
    y: int
    w: int
    h: int


class CommandRequest(BaseModel):
    prompt: str = Field(..., min_length=1, max_length=1000)
    dry_run: bool = False
    confirmed: bool = False
    skill: str | None = None
    mode: Literal["local", "base", "distil"] = "local"
    max_nodes: int = Field(default=150, ge=20, le=300)
    pid: int | None = None
    app: str | None = None
    voice_enabled: bool | None = None
    twofa_request_id: str | None = None


class VoiceModeRequest(BaseModel):
    mode: VoiceMode
    enabled: bool | None = None
    voice_enabled: bool | None = None


class VoiceSpeakRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=1000)
    play: bool = True
    return_audio: bool = False


class TwoFAStartRequest(BaseModel):
    action_id: str = Field(..., min_length=1, max_length=128)
    reason: str = Field(..., min_length=1, max_length=500)
    channel: TwoFAChannel = "sms"
    prompt: str = ""
    action: str = "confirm_required"


class TwoFAVerifyRequest(BaseModel):
    request_id: str = Field(..., min_length=1, max_length=128)
    code: str = Field(..., min_length=1, max_length=32)


class StatsSyncRequest(BaseModel):
    limit: int = Field(default=200, ge=1, le=1000)


class StateUpdateRequest(BaseModel):
    state: Literal["default", "working", "sleeping"] = "default"
    beam: Literal["idle", "active", "alert", "done"] = "idle"
    speech: str = ""
    action: str = "noop"
    target_rect: TargetRect | None = None


class SkillPlugin(BaseModel):
    id: str
    name: str
    description: str
    author: str = "plov-team"
    triggers: list[str] = Field(default_factory=list)
    apps: list[str] = Field(default_factory=list)
    system_prompt: str = ""
    examples: list[str] = Field(default_factory=list)
    default_mood: str = "happy"
    source_file: str = ""


# ---------------------------------------------------------------------------
# Open Plugin Loader (scans engine/skills/*.json and skills/*.json)
# ---------------------------------------------------------------------------


class SkillRegistry:
    """Hot-reloading JSON plugin loader so every teammate can add creative skills."""

    def __init__(self, dirs: list[Path]) -> None:
        self._dirs = dirs
        self._skills: dict[str, SkillPlugin] = {}
        self._signature: tuple[tuple[str, float], ...] = ()
        self.reload()

    def _compute_signature(self) -> tuple[tuple[str, float], ...]:
        items: list[tuple[str, float]] = []
        for directory in self._dirs:
            if not directory.is_dir():
                continue
            for path in sorted(directory.glob("*.json")):
                try:
                    items.append((str(path), path.stat().st_mtime))
                except OSError:
                    continue
        return tuple(items)

    def refresh_if_changed(self) -> None:
        sig = self._compute_signature()
        if sig != self._signature:
            self.reload()

    def reload(self) -> list[SkillPlugin]:
        loaded: dict[str, SkillPlugin] = {}
        for directory in self._dirs:
            if not directory.is_dir():
                continue
            for path in sorted(directory.glob("*.json")):
                try:
                    raw = json.loads(path.read_text(encoding="utf-8"))
                    if not isinstance(raw, dict):
                        continue
                    skill_id = str(raw.get("id") or path.stem)
                    raw["id"] = skill_id
                    raw["source_file"] = str(path.relative_to(REPO_ROOT))
                    plugin = SkillPlugin.model_validate(raw)
                    loaded[plugin.id] = plugin
                except Exception as exc:
                    print(f"[plov-engine] skipping invalid skill plugin {path}: {exc}")
        self._skills = loaded
        self._signature = self._compute_signature()
        return list(self._skills.values())

    def list_skills(self) -> list[SkillPlugin]:
        self.refresh_if_changed()
        return list(self._skills.values())

    def match(self, prompt: str, app_name: str, explicit_skill: str | None = None) -> SkillPlugin | None:
        self.refresh_if_changed()
        if explicit_skill and explicit_skill in self._skills:
            return self._skills[explicit_skill]

        prompt_lower = prompt.lower()
        app_lower = app_name.lower()

        best_skill: SkillPlugin | None = None
        best_score = 0

        for skill in self._skills.values():
            if skill.id == "general-buddy":
                continue
            score = 0
            for trigger in skill.triggers:
                if trigger.lower() in prompt_lower:
                    score += 3
            for app_hint in skill.apps:
                if app_hint.lower() in app_lower:
                    score += 2
            if score > best_score:
                best_score = score
                best_skill = skill

        if best_skill is not None:
            return best_skill
        return self._skills.get("general-buddy")


# ---------------------------------------------------------------------------
# WebSocket Connection Hub
# ---------------------------------------------------------------------------


class EventHub:
    def __init__(self) -> None:
        self._clients: set[WebSocket] = set()
        model_info = _resolve_default_model_info()
        self.last_event: dict[str, Any] = {
            "type": "status",
            "state": "default",
            "beam": "idle",
            "action": "noop",
            "target_rect": None,
            "latency_ms": 0,
            "speech": "Plov offline engine ready.",
            "model": model_info["model_name"],
            "model_file": model_info["model_file"],
            "model_tier": model_info["model_tier"],
            "model_quant": model_info["model_quant"],
            "ax_backend": "plov-ax",
            "timestamp": _utc_now(),
        }

    @property
    def client_count(self) -> int:
        return len(self._clients)

    async def connect(self, ws: WebSocket, hello_extra: dict[str, Any] | None = None) -> None:
        await ws.accept()
        self._clients.add(ws)
        payload = {**self.last_event, **(hello_extra or {}), "type": "connected"}
        await ws.send_json(payload)

    def disconnect(self, ws: WebSocket) -> None:
        self._clients.discard(ws)

    async def broadcast(self, payload: dict[str, Any]) -> None:
        self.last_event = payload
        dead: list[WebSocket] = []
        for ws in list(self._clients):
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._clients.discard(ws)


# ---------------------------------------------------------------------------
# Helpers: Safety, Subprocess AX Helper, Local llama-server Bridge
# ---------------------------------------------------------------------------


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _find_destructive_keyword(text: str | None) -> str | None:
    if not text:
        return None
    normalized = text.lower().strip()
    if not normalized:
        return None
    for kw in DESTRUCTIVE_KEYWORDS:
        pattern = r"(^|[^a-z0-9])" + re.escape(kw) + r"($|[^a-z0-9])"
        if re.search(pattern, normalized):
            return kw
    return None


async def run_ax_command(args: list[str], timeout_sec: float = 5.0) -> tuple[int, dict[str, Any]]:
    if not AX_BIN_PATH.exists():
        return 1, {"ok": False, "error": f"plov-ax binary missing at {AX_BIN_PATH}"}

    proc = await asyncio.create_subprocess_exec(
        str(AX_BIN_PATH),
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout_bytes, stderr_bytes = await asyncio.wait_for(proc.communicate(), timeout=timeout_sec)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        return 124, {"ok": False, "error": "plov-ax timed out"}

    stdout_text = stdout_bytes.decode("utf-8", errors="replace").strip()
    stderr_text = stderr_bytes.decode("utf-8", errors="replace").strip()

    try:
        data = json.loads(stdout_text) if stdout_text else {"ok": False, "error": stderr_text}
    except json.JSONDecodeError:
        data = {"ok": False, "error": f"Invalid JSON from plov-ax: {stdout_text or stderr_text}"}

    return proc.returncode or 0, data


def _format_elements_for_prompt(ax_data: dict[str, Any], limit: int = 55) -> str:
    app = ax_data.get("app") or {}
    window = ax_data.get("window") or {}
    elements = ax_data.get("elements") or []

    header = f"App: {app.get('name', 'Unknown')} ({app.get('bundle_id', '')})"
    if window:
        header += f" | Window: {window.get('title', '')} [{window.get('x', 0)},{window.get('y', 0)} {window.get('w', 0)}x{window.get('h', 0)}]"

    lines = [header, "UI Elements (id|role|title|cx,cy|wxh):"]
    for el in elements[:limit]:
        cx = int(el["x"] + el["w"] / 2)
        cy = int(el["y"] + el["h"] / 2)
        role_short = str(el.get("role", "")).replace("AX", "")
        title = str(el.get("title", "")).replace("\n", " ")[:48]
        lines.append(f"{el['id']}|{role_short}|{title}|{cx},{cy}|{el['w']}x{el['h']}")

    if not elements:
        lines.append("(no interactive elements visible)")

    return "\n".join(lines)


BASE_SYSTEM_PROMPT = (
    "You are Plov, an ultra-fast 100% offline macOS desktop buddy. "
    "Given the user's request and the numbered UI elements from the active window, "
    "return ONE strict JSON object with action, target_id, x, y, text, hotkey, speech, mood, risk.\n"
    "Rules:\n"
    "- Pick target_id matching the exact element id from the UI list and copy its cx,cy into x,y.\n"
    "- Use action='click' or 'double_click' for UI controls, 'type' to type text, 'hotkey' for shortcuts (e.g. 'cmd+l'), "
    "'highlight' to point out an element without clicking, or 'speak' if answering without UI interaction.\n"
    "- If the action is destructive (delete, send, pay, buy, quit, publish, merge, erase), set risk='high' and action='confirm_required'.\n"
    "- Keep speech friendly, crisp, and under 14 words."
)


async def check_llama_health(client: httpx.AsyncClient) -> tuple[bool, dict[str, str]]:
    default_info = _resolve_default_model_info()
    try:
        resp = await client.get(f"{LLAMA_BASE_URL}/health", timeout=1.5)
        if resp.status_code != 200:
            return False, default_info
        model_info = dict(default_info)
        try:
            m_resp = await client.get(f"{LLAMA_BASE_URL}/v1/models", timeout=1.5)
            if m_resp.status_code == 200:
                models = m_resp.json().get("data") or []
                if models:
                    model_id = str(models[0].get("id") or default_info["model_file"])
                    parsed = parse_model_metadata(model_id)
                    model_info.update(parsed)
        except Exception:
            pass
        return True, model_info
    except Exception:
        return False, default_info


async def query_local_llm(
    client: httpx.AsyncClient,
    prompt: str,
    ax_summary: str,
    skill: SkillPlugin | None,
) -> tuple[dict[str, Any], float, str]:
    # Keep system prompt byte-identical across calls for maximum llama-server KV-cache reuse.
    skill_line = ""
    if skill and skill.system_prompt:
        skill_line = f"Skill ({skill.name}): {skill.system_prompt}\n"

    user_content = f"{skill_line}{ax_summary}\n\nRequest: {prompt}"

    payload: dict[str, Any] = {
        "model": "local",
        "temperature": 0.1,
        "max_tokens": 110,
        "stream": False,
        "chat_template_kwargs": {"enable_thinking": False},
        "response_format": {
            "type": "json_schema",
            "json_schema": {
                "name": "plov_action",
                "strict": True,
                "schema": ACTION_JSON_SCHEMA,
            },
        },
        "messages": [
            {"role": "system", "content": BASE_SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
        ],
    }

    t0 = time.perf_counter()
    resp = await client.post(f"{LLAMA_BASE_URL}/v1/chat/completions", json=payload, timeout=30.0)
    llm_ms = round((time.perf_counter() - t0) * 1000.0, 2)

    if resp.status_code != 200:
        raise HTTPException(
            status_code=503,
            detail=f"Local llama-server returned {resp.status_code}: {resp.text[:240]}",
        )

    body = resp.json()
    model_used = Path(str(body.get("model") or DEFAULT_MODEL_NAME)).stem
    content = body["choices"][0]["message"]["content"]
    parsed = json.loads(content)
    return parsed, llm_ms, model_used


# ---------------------------------------------------------------------------
# FastAPI App
# ---------------------------------------------------------------------------

async def _plov_ax_fallback_runner(args: list[str], timeout_sec: float = 5.0) -> tuple[int, dict[str, Any]]:
    return await run_ax_command(args, timeout_sec=timeout_sec)


hub = EventHub()
skills_registry = SkillRegistry(SKILL_DIRS)
telemetry_store = TelemetryStore()
voice_daemon = HybridVoiceDaemon()
twofa_gate = Vonage2FAGate()
ax_adapter = AgentDesktopAdapter(plov_ax_bin=AX_BIN_PATH, fallback_runner=_plov_ax_fallback_runner)
http_client: httpx.AsyncClient | None = None


def _shutdown_telemetry() -> None:
    telemetry_store.close()


atexit.register(_shutdown_telemetry)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global http_client
    http_client = httpx.AsyncClient(timeout=30.0)
    voice_daemon.maybe_preload_in_background()
    try:
        yield
    finally:
        await http_client.aclose()
        http_client = None


app = FastAPI(
    title="Plov Local Computer-Use Engine",
    version="0.2.0",
    lifespan=lifespan,
)

# Restrict CORS to local loopback origins + WKWebView null origin
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:5173",
        "http://localhost:5173",
        "http://127.0.0.1:4173",
        "http://localhost:4173",
        "null",
    ],
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)


@app.get("/health")
@app.get("/api/health")
async def get_health() -> dict[str, Any]:
    assert http_client is not None
    llama_ready, model_info = await check_llama_health(http_client)
    _, ax_status = await run_ax_command(["status"])
    ax_backend_status = ax_adapter.get_status()
    skills = skills_registry.list_skills()
    voice_status = voice_daemon.get_status()
    twofa_status = twofa_gate.get_status()
    return {
        "status": "ok",
        "offline": True,
        "llama_ready": llama_ready,
        "llama_url": LLAMA_BASE_URL,
        "llama_model": model_info["model_name"],
        "model_file": model_info["model_file"],
        "model_tier": model_info["model_tier"],
        "model_quant": model_info["model_quant"],
        "model_path": model_info.get("model_path", ""),
        "ax_backend": ax_backend_status["active_backend"],
        "ax_backend_configured": ax_backend_status["configured_backend"],
        "agent_desktop_available": ax_backend_status["agent_desktop_available"],
        "agent_desktop_version": ax_backend_status["agent_desktop_version"],
        "ax_bin_ready": AX_BIN_PATH.exists(),
        "ax_trusted": bool(ax_status.get("trusted", False)),
        "frontmost_app": ax_status.get("app"),
        "skills_count": len(skills),
        "skills": [s.id for s in skills],
        "ws_clients": hub.client_count,
        "telemetry_engine": telemetry_store.engine_label,
        "voice_mode": voice_status["mode"],
        "voice_enabled": voice_status["enabled"],
        "voice_provider": voice_status["active_provider"],
        "voice_offline_ready": voice_status["phonon_available"],
        "twofa_provider": twofa_status["provider"],
        "twofa_sandbox_mode": twofa_status["sandbox_mode"],
        "version": "0.3.0",
    }


@app.get("/api/ax")
async def get_ax_tree(
    max_nodes: int = 150,
    pid: int | None = None,
    app: str | None = None,
    compact: bool = True,
    skeleton: bool = False,
) -> dict[str, Any]:
    bounded = max(20, min(max_nodes, 300))
    data = await ax_adapter.snapshot_async(
        app=app,
        compact=compact,
        skeleton=skeleton,
        max_nodes=bounded,
        pid=pid,
    )
    if not data.get("ok"):
        raise HTTPException(status_code=500, detail=data.get("error", "AX capture failed"))
    return data


@app.get("/api/skills")
async def get_skills() -> dict[str, Any]:
    loaded = skills_registry.list_skills()
    return {"count": len(loaded), "skills": [s.model_dump() for s in loaded]}


@app.post("/api/skills/reload")
async def reload_skills() -> dict[str, Any]:
    loaded = skills_registry.reload()
    return {"count": len(loaded), "skills": [s.model_dump() for s in loaded]}


@app.post("/api/state")
async def update_state(req: StateUpdateRequest) -> dict[str, Any]:
    event = {
        "type": "status",
        "state": req.state,
        "beam": req.beam,
        "action": req.action,
        "target_rect": req.target_rect.model_dump() if req.target_rect else None,
        "latency_ms": 0,
        "speech": req.speech,
        "model": DEFAULT_MODEL_NAME,
        "timestamp": _utc_now(),
    }
    await hub.broadcast(event)
    return {"ok": True, "event": event}


@app.post("/api/command")
async def run_command_endpoint(req: CommandRequest) -> dict[str, Any]:
    assert http_client is not None
    total_start = time.perf_counter()

    # 1. Immediately wake Buddy UI & macOS BorderBeam overlay
    await hub.broadcast(
        {
            "type": "status",
            "state": "working",
            "beam": "active",
            "action": "thinking",
            "target_rect": None,
            "latency_ms": 0,
            "speech": "Reading screen...",
            "model": DEFAULT_MODEL_NAME,
            "risk": "low",
            "dry_run": req.dry_run,
            "prompt": req.prompt,
            "timestamp": _utc_now(),
        }
    )

    # 2. Capture live batched AX tree (prefers agent-desktop, falls back cleanly to plov-ax)
    ax_data = await ax_adapter.snapshot_async(
        app=req.app,
        max_nodes=req.max_nodes,
        pid=req.pid,
    )
    ax_backend = str(ax_data.get("backend") or ax_adapter.active_backend_name())
    ax_ms = float(ax_data.get("capture_ms", ax_data.get("latency_ms", 0.0)))
    app_name = (ax_data.get("app") or {}).get("name", "Unknown")
    elements: list[dict[str, Any]] = ax_data.get("elements") or []
    elements_by_id = {int(el["id"]): el for el in elements if "id" in el}

    # 3. Match open plugin skill
    matched_skill = skills_registry.match(req.prompt, app_name, explicit_skill=req.skill)

    # 4. Query local offline llama-server
    ax_summary = _format_elements_for_prompt(ax_data)
    try:
        decision, llm_ms, model_used = await query_local_llm(
            http_client, req.prompt, ax_summary, matched_skill
        )
    except HTTPException as exc:
        await hub.broadcast(
            {
                "type": "error",
                "state": "default",
                "beam": "alert",
                "action": "error",
                "target_rect": None,
                "latency_ms": round((time.perf_counter() - total_start) * 1000.0, 2),
                "speech": "Local model server offline.",
                "model": DEFAULT_MODEL_NAME,
                "risk": "low",
                "error": str(exc.detail),
                "timestamp": _utc_now(),
            }
        )
        raise
    except Exception as exc:
        await hub.broadcast(
            {
                "type": "error",
                "state": "default",
                "beam": "alert",
                "action": "error",
                "target_rect": None,
                "latency_ms": round((time.perf_counter() - total_start) * 1000.0, 2),
                "speech": "Could not reach local llama-server.",
                "model": DEFAULT_MODEL_NAME,
                "risk": "low",
                "error": str(exc),
                "timestamp": _utc_now(),
            }
        )
        raise HTTPException(status_code=503, detail=f"Local llama-server unavailable: {exc}")

    # 5. Resolve target_id -> exact target_rect + coordinates
    action = str(decision.get("action") or "noop")
    target_id = decision.get("target_id")
    x = decision.get("x")
    y = decision.get("y")
    text_to_type = decision.get("text")
    hotkey_combo = decision.get("hotkey")
    speech = str(decision.get("speech") or "Ready.")
    mood = str(decision.get("mood") or "happy")
    risk = str(decision.get("risk") or "low")

    target_element = elements_by_id.get(int(target_id)) if isinstance(target_id, int) else None
    target_rect: dict[str, int] | None = None
    target_label = ""
    target_ref: str | None = None
    if target_element is not None:
        target_rect = {
            "x": int(target_element["x"]),
            "y": int(target_element["y"]),
            "w": int(target_element["w"]),
            "h": int(target_element["h"]),
        }
        target_label = str(target_element.get("title") or target_element.get("name") or "")
        raw_ref = target_element.get("ref")
        target_ref = str(raw_ref) if raw_ref else None
        # Snap click point to verified AX center
        x = int(target_rect["x"] + target_rect["w"] / 2)
        y = int(target_rect["y"] + target_rect["h"] / 2)

    # 6. CRITICAL SAFETY INVARIANT: Strict destructive-action guard + Vonage 2FA gate
    # MUST execute BEFORE any agent-desktop or plov-ax mutation!
    destructive_reason: str | None = None
    target_name_alt = str(target_element.get("name") or "") if target_element is not None else ""
    if risk in {"high", "high_2fa"} or action in {"confirm_required", "confirm_2fa"}:
        destructive_reason = "model_flagged_high_risk"
    elif kw := _find_destructive_keyword(req.prompt):
        destructive_reason = f"destructive_prompt:{kw}"
    elif action in {"click", "double_click"} and (
        (kw := _find_destructive_keyword(target_label))
        or (kw := _find_destructive_keyword(target_name_alt))
    ):
        destructive_reason = f"destructive_target:{kw}"
    elif action == "hotkey" and hotkey_combo:
        if hotkey_combo.lower().replace(" ", "") in DESTRUCTIVE_HOTKEYS:
            destructive_reason = f"destructive_hotkey:{hotkey_combo}"
    elif action == "type" and text_to_type:
        if kw := _find_destructive_keyword(text_to_type):
            destructive_reason = f"destructive_text:{kw}"

    is_confirmed = bool(req.confirmed or twofa_gate.is_request_verified(req.twofa_request_id))
    requires_confirmation = destructive_reason is not None and not is_confirmed
    executed = False
    exec_ms = 0.0
    exec_result: dict[str, Any] | None = None
    exec_backend = ax_backend

    if requires_confirmation:
        risk = "high"
        mood = "alert"
        beam = "alert"
        if target_label:
            speech = f"Safety hold: confirm before acting on '{target_label}'."
        else:
            speech = "Safety hold: confirm before running this high-risk action."
    elif req.dry_run:
        beam = "done"
    elif action in {"click", "double_click", "type", "hotkey", "scroll"}:
        action_spec: dict[str, Any] = {
            "action": action,
            "ref": target_ref,
            "x": x,
            "y": y,
            "text": text_to_type,
            "hotkey": hotkey_combo,
            "label": target_label,
            "app": app_name if app_name and app_name != "Unknown" else None,
            "prompt": req.prompt,
            "risk": risk,
        }
        has_dispatchable_target = (
            (action in {"click", "double_click"} and (target_ref is not None or (x is not None and y is not None)))
            or (action == "type" and bool(text_to_type))
            or (action == "hotkey" and bool(hotkey_combo))
            or (action == "scroll" and (target_ref is not None or (x is not None and y is not None)))
        )
        if has_dispatchable_target:
            exec_result = await ax_adapter.execute_async(action_spec, confirmed=is_confirmed)
            exec_ms = float(exec_result.get("duration_ms", 0.0))
            exec_backend = str(exec_result.get("backend") or ax_backend)
            if exec_result.get("blocked"):
                requires_confirmation = True
                destructive_reason = str(exec_result.get("reason") or "ax_backend_blocked")
                risk = "high"
                mood = "alert"
                beam = "alert"
                speech = "Safety guard blocked destructive action — confirm to proceed."
            else:
                executed = bool(exec_result.get("ok", False))
                beam = "done" if executed else "alert"
        else:
            beam = "done"
    else:
        # highlight / speak / noop
        beam = "done"

    total_ms = round((time.perf_counter() - total_start) * 1000.0, 2)
    action_id = f"act_{uuid.uuid4().hex[:10]}"
    risk_level = "high_2fa" if requires_confirmation else risk
    model_meta = parse_model_metadata(model_used)

    action_succeeded = (not requires_confirmation) and (
        req.dry_run or executed or action in {"highlight", "speak", "noop"}
    )
    try:
        telemetry_store.log_action(
            app_name=app_name,
            prompt=req.prompt,
            action=action,
            target_id=target_id if isinstance(target_id, int) else None,
            ax_ms=ax_ms,
            llm_ms=llm_ms,
            total_ms=total_ms,
            model_mode=req.mode,
            ax_backend=exec_backend,
            success=action_succeeded,
            bytes_sent_cloud=0,
        )
        if requires_confirmation:
            telemetry_store.log_security_event(
                prompt=req.prompt,
                action=action,
                risk="high_2fa",
                verdict="blocked",
                twofa_method="pending_2fa",
                request_id=req.twofa_request_id or "",
            )
        telemetry_store.log_distil_trace(
            skill=matched_skill.id if matched_skill else "general-buddy",
            prompt=req.prompt,
            ax_json={"app": app_name, "backend": ax_backend, "elements": elements[:55]},
            action_json=decision,
            approved=not requires_confirmation and action_succeeded,
        )
    except Exception as exc:
        print(f"[plov-telemetry] failed to log command telemetry: {exc}")

    event_payload: dict[str, Any] = {
        "type": "result",
        "state": "default",
        "beam": beam,
        "action": action,
        "action_id": action_id,
        "target_id": target_id,
        "target_ref": target_ref,
        "target_label": target_label,
        "x": x,
        "y": y,
        "text": text_to_type,
        "hotkey": hotkey_combo,
        "target_rect": target_rect,
        "latency_ms": total_ms,
        "ax_ms": ax_ms,
        "llm_ms": llm_ms,
        "exec_ms": exec_ms,
        "ax_backend": exec_backend,
        "speech": speech,
        "mood": mood,
        "risk": risk,
        "risk_level": risk_level,
        "twofa_required": requires_confirmation,
        "dry_run": req.dry_run,
        "executed": executed,
        "requires_confirmation": requires_confirmation,
        "safety_reason": destructive_reason,
        "skill": matched_skill.id if matched_skill else None,
        "app": app_name,
        "elements_seen": len(elements),
        "model": model_used,
        "model_file": model_meta["model_file"],
        "model_tier": model_meta["model_tier"],
        "model_quant": model_meta["model_quant"],
        "mode": req.mode,
        "prompt": req.prompt,
        "timestamp": _utc_now(),
    }

    await hub.broadcast(event_payload)

    should_speak = req.voice_enabled if req.voice_enabled is not None else voice_daemon.enabled
    if should_speak and speech:
        voice_daemon.speak_nonblocking(speech, play=True)

    return {
        "ok": True,
        **event_payload,
        "exec_result": exec_result,
    }


# ---------------------------------------------------------------------------
# ClickHouse chDB Telemetry & Distil Trace Endpoints
# ---------------------------------------------------------------------------


@app.get("/api/stats")
async def get_stats(recent_limit: int = 20) -> dict[str, Any]:
    return telemetry_store.get_stats(recent_limit=recent_limit)


@app.get("/api/traces/export")
async def export_distil_traces(approved_only: bool = False) -> StreamingResponse:
    stream = telemetry_store.iter_distil_traces_jsonl(
        system_prompt=BASE_SYSTEM_PROMPT,
        approved_only=approved_only,
    )
    return StreamingResponse(
        stream,
        media_type="application/x-ndjson",
        headers={"Content-Disposition": 'attachment; filename="plov_distil_traces.jsonl"'},
    )


@app.post("/api/stats/sync")
async def sync_stats_to_cloud(req: StatsSyncRequest | None = None) -> dict[str, Any]:
    assert http_client is not None
    limit = req.limit if req is not None else 200
    return await telemetry_store.sync_to_clickhouse_cloud(client=http_client, limit=limit)


# ---------------------------------------------------------------------------
# Gradium Hybrid Voice Endpoints (Offline Phonon + Online Realtime WS)
# ---------------------------------------------------------------------------


@app.get("/api/voice/status")
async def get_voice_status() -> dict[str, Any]:
    return voice_daemon.get_status()


@app.post("/api/voice/mode")
async def set_voice_mode(req: VoiceModeRequest) -> dict[str, Any]:
    enabled = req.enabled if req.enabled is not None else req.voice_enabled
    return voice_daemon.set_mode(req.mode, enabled=enabled)


@app.post("/api/voice/speak")
async def speak_text(req: VoiceSpeakRequest) -> dict[str, Any]:
    return await voice_daemon.speak(
        req.text,
        play=req.play,
        return_audio=req.return_audio,
    )


# ---------------------------------------------------------------------------
# Vonage Verify v2 2FA Safety Gate Endpoints
# ---------------------------------------------------------------------------


@app.post("/api/2fa/start")
async def start_twofa(req: TwoFAStartRequest) -> dict[str, Any]:
    assert http_client is not None
    result = await twofa_gate.start_verification(
        action_id=req.action_id,
        reason=req.reason,
        channel=req.channel,
        prompt=req.prompt,
        action=req.action,
        client=http_client,
    )
    try:
        telemetry_store.log_security_event(
            prompt=req.prompt or req.reason,
            action=req.action,
            risk="high_2fa",
            verdict="2fa_requested",
            twofa_method=f"{result.get('provider', 'vonage_sandbox')}:{req.channel}",
            request_id=str(result["request_id"]),
        )
    except Exception as exc:
        print(f"[plov-telemetry] failed to log 2fa start: {exc}")

    speech = f"2FA verification started for high-risk action ({req.reason})."
    await hub.broadcast(
        {
            "type": "twofa",
            "state": "default",
            "beam": "alert",
            "action": "2fa_challenged",
            "action_id": req.action_id,
            "request_id": result["request_id"],
            "provider": result["provider"],
            "sandbox_mode": result["sandbox_mode"],
            "target_rect": hub.last_event.get("target_rect"),
            "latency_ms": 0,
            "speech": speech,
            "mood": "alert",
            "risk": "high",
            "risk_level": "high_2fa",
            "requires_confirmation": True,
            "model": hub.last_event.get("model", DEFAULT_MODEL_NAME),
            "timestamp": _utc_now(),
        }
    )
    if voice_daemon.enabled:
        voice_daemon.speak_nonblocking(speech, play=True)
    return result


@app.post("/api/2fa/verify")
async def verify_twofa(req: TwoFAVerifyRequest) -> dict[str, Any]:
    assert http_client is not None
    result = await twofa_gate.verify_code(
        request_id=req.request_id,
        code=req.code,
        client=http_client,
    )
    verified = bool(result.get("verified", False))
    try:
        telemetry_store.log_security_event(
            prompt=str(result.get("prompt") or result.get("reason") or ""),
            action=str(result.get("action") or "confirm_required"),
            risk="high_2fa",
            verdict="approved" if verified else "denied",
            twofa_method=str(result.get("provider", "vonage_sandbox")),
            request_id=req.request_id,
        )
    except Exception as exc:
        print(f"[plov-telemetry] failed to log 2fa verify: {exc}")

    speech = (
        "2FA verified. Destructive action approved."
        if verified
        else "2FA verification failed. Destructive action remains blocked."
    )
    await hub.broadcast(
        {
            "type": "twofa",
            "state": "default",
            "beam": "done" if verified else "alert",
            "action": "2fa_verified" if verified else "2fa_failed",
            "action_id": result.get("action_id") or None,
            "request_id": req.request_id,
            "provider": result.get("provider"),
            "sandbox_mode": result.get("sandbox_mode", True),
            "verified": verified,
            "target_rect": hub.last_event.get("target_rect"),
            "latency_ms": 0,
            "speech": speech,
            "mood": "happy" if verified else "alert",
            "risk": "low" if verified else "high",
            "risk_level": "low" if verified else "high_2fa",
            "requires_confirmation": not verified,
            "model": hub.last_event.get("model", DEFAULT_MODEL_NAME),
            "timestamp": _utc_now(),
        }
    )
    if voice_daemon.enabled:
        voice_daemon.speak_nonblocking(speech, play=True)

    return result


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket) -> None:
    model_info = _resolve_default_model_info()
    ax_status = ax_adapter.get_status()
    await hub.connect(
        ws,
        hello_extra={
            "model": hub.last_event.get("model") or model_info["model_name"],
            "model_file": model_info["model_file"],
            "model_tier": model_info["model_tier"],
            "model_quant": model_info["model_quant"],
            "ax_backend": ax_status["active_backend"],
            "agent_desktop_available": ax_status["agent_desktop_available"],
        },
    )
    try:
        while True:
            raw = await ws.receive_text()
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if msg.get("type") == "ping":
                await ws.send_json({"type": "pong", "timestamp": _utc_now()})
            elif msg.get("type") == "state":
                state = msg.get("state", "default")
                beam = msg.get("beam", "idle")
                await hub.broadcast(
                    {
                        **hub.last_event,
                        "type": "status",
                        "state": state,
                        "beam": beam,
                        "speech": msg.get("speech", hub.last_event.get("speech", "")),
                        "timestamp": _utc_now(),
                    }
                )
    except WebSocketDisconnect:
        hub.disconnect(ws)
    except Exception:
        hub.disconnect(ws)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "server:app",
        host="127.0.0.1",
        port=int(os.environ.get("PLOV_ENGINE_PORT", "8765")),
        reload=False,
    )
