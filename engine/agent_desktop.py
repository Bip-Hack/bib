"""Hybrid macOS Accessibility adapter: vercel-labs/agent-desktop (primary) + plov-ax (fallback).

Wraps the Apache-2.0 ``agent-desktop`` CLI for fast cross-app/browser accessibility
tree snapshots with snapshot-scoped element refs (``@s...:e...``) and semantic
ref-based actions, while automatically falling back to Plov's compiled Swift
``engine/bin/plov-ax`` helper whenever ``agent-desktop`` is unavailable, disabled
via ``PLOV_AX_BACKEND=plov-ax``, or returns an observation/execution error.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Awaitable, Callable, Literal

ENGINE_DIR = Path(__file__).resolve().parent
DEFAULT_PLOV_AX_BIN = ENGINE_DIR / "bin" / "plov-ax"

AXBackendMode = Literal["auto", "agent-desktop", "plov-ax"]
ResolvedAXBackend = Literal["agent-desktop", "plov-ax"]

FallbackRunner = Callable[[list[str], float], Awaitable[tuple[int, dict[str, Any]]]]

# Defense-in-depth destructive keywords & hotkeys (mirrors server.py + ax_helper.swift)
DESTRUCTIVE_KEYWORDS: tuple[str, ...] = (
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

DESTRUCTIVE_HOTKEYS: set[str] = {
    "cmd+q",
    "command+q",
    "cmd+backspace",
    "command+backspace",
    "cmd+shift+backspace",
    "command+shift+backspace",
    "cmd+option+esc",
    "command+option+esc",
}

_ROLE_TO_AX: dict[str, str] = {
    "button": "AXButton",
    "link": "AXLink",
    "textfield": "AXTextField",
    "text_field": "AXTextField",
    "textarea": "AXTextArea",
    "text_area": "AXTextArea",
    "searchfield": "AXSearchField",
    "search_field": "AXSearchField",
    "checkbox": "AXCheckBox",
    "radiobutton": "AXRadioButton",
    "radio_button": "AXRadioButton",
    "popupbutton": "AXPopUpButton",
    "popup_button": "AXPopUpButton",
    "menubutton": "AXMenuButton",
    "menu_button": "AXMenuButton",
    "menuitem": "AXMenuItem",
    "menu_item": "AXMenuItem",
    "menubaritem": "AXMenuBarItem",
    "tab": "AXTab",
    "tabgroup": "AXTabGroup",
    "combobox": "AXComboBox",
    "slider": "AXSlider",
    "disclosuretriangle": "AXDisclosureTriangle",
    "incrementor": "AXIncrementor",
    "segmentedcontrol": "AXSegmentedControl",
    "colorwell": "AXColorWell",
    "row": "AXRow",
    "cell": "AXCell",
    "radiogroup": "AXRadioGroup",
    "toolbarbutton": "AXToolbarButton",
    "dockitem": "AXDockItem",
    "statictext": "AXStaticText",
    "static_text": "AXStaticText",
    "heading": "AXHeading",
    "image": "AXImage",
    "window": "AXWindow",
    "group": "AXGroup",
    "scrollarea": "AXScrollArea",
    "toolbar": "AXToolbar",
    "list": "AXList",
    "outline": "AXOutline",
    "outlinerow": "AXOutlineRow",
    "table": "AXTable",
    "webarea": "AXWebArea",
    "switch": "AXCheckBox",
    "toggle": "AXCheckBox",
}

_VERSION_CACHE: dict[str, str | None] = {}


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


def _check_destructive_action(action: dict[str, Any]) -> str | None:
    """Defense-in-depth safety check before any mutating AX CLI call."""
    kind = str(action.get("action") or action.get("type") or "").strip().lower()
    risk = str(action.get("risk") or "").strip().lower()
    if risk in {"high", "high_2fa"} or kind in {"confirm_required", "confirm_2fa"}:
        return "action_flagged_high_risk"

    for field_name in ("prompt", "label", "target_label", "name"):
        if kw := _find_destructive_keyword(action.get(field_name)):
            return f"destructive_{field_name}:{kw}"

    combo = str(action.get("hotkey") or action.get("combo") or action.get("keys") or "")
    if kind in {"press", "hotkey"} and combo:
        normalized_combo = combo.lower().replace(" ", "")
        if normalized_combo in DESTRUCTIVE_HOTKEYS:
            return f"destructive_hotkey:{combo}"

    text = str(action.get("text") or "")
    if kind == "type" and text:
        if kw := _find_destructive_keyword(text):
            return f"destructive_text:{kw}"

    return None


def _normalize_role(raw_role: str) -> str:
    cleaned = raw_role.strip()
    if not cleaned:
        return "AXUnknown"
    if cleaned.startswith("AX"):
        return cleaned
    mapped = _ROLE_TO_AX.get(cleaned.lower())
    if mapped:
        return mapped
    return "AX" + cleaned[:1].upper() + cleaned[1:]


def _extract_bounds(raw_bounds: Any) -> dict[str, int]:
    if not isinstance(raw_bounds, dict):
        return {"x": 0, "y": 0, "w": 0, "h": 0}
    x = int(round(float(raw_bounds.get("x", 0) or 0)))
    y = int(round(float(raw_bounds.get("y", 0) or 0)))
    w_raw = raw_bounds.get("width", raw_bounds.get("w", 0))
    h_raw = raw_bounds.get("height", raw_bounds.get("h", 0))
    w = int(round(float(w_raw or 0)))
    h = int(round(float(h_raw or 0)))
    return {"x": x, "y": y, "w": w, "h": h}


def _parse_json_envelope(stdout_text: str, stderr_text: str) -> dict[str, Any]:
    """Parse agent-desktop's single JSON envelope from stdout."""
    cleaned = stdout_text.strip()
    if not cleaned:
        return {"ok": False, "error": {"code": "EMPTY_OUTPUT", "message": stderr_text.strip() or "No output"}}
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        # Handle occasional leading/trailing non-JSON lines by scanning for the last JSON object line
        for line in reversed(cleaned.splitlines()):
            line = line.strip()
            if line.startswith("{") and line.endswith("}"):
                try:
                    parsed = json.loads(line)
                    if isinstance(parsed, dict):
                        return parsed
                except json.JSONDecodeError:
                    continue
    return {
        "ok": False,
        "error": {
            "code": "INVALID_JSON",
            "message": f"Invalid JSON from agent-desktop: {(cleaned or stderr_text)[:240]}",
        },
    }


def _format_error(envelope: dict[str, Any]) -> str:
    err = envelope.get("error")
    if isinstance(err, dict):
        code = err.get("code") or "ERROR"
        msg = err.get("message") or str(err)
        return f"{code}: {msg}"
    return str(err or "agent-desktop command failed")


def resolve_binary(binary: str | None = None) -> str | None:
    """Locate the agent-desktop executable on PATH or via PLOV_AGENT_DESKTOP_BIN."""
    candidate = binary or os.environ.get("PLOV_AGENT_DESKTOP_BIN") or "agent-desktop"
    if os.path.sep in candidate:
        path = Path(candidate)
        if path.is_file() and os.access(path, os.X_OK):
            return str(path)
        return None
    return shutil.which(candidate)


def is_available(binary: str | None = None) -> bool:
    """Return True if the agent-desktop CLI binary is installed and executable."""
    return resolve_binary(binary) is not None


def get_version(binary: str | None = None) -> str | None:
    """Return the installed agent-desktop version string (cached per binary path)."""
    resolved = resolve_binary(binary)
    if not resolved:
        return None
    if resolved in _VERSION_CACHE:
        return _VERSION_CACHE[resolved]
    try:
        proc = subprocess.run(
            [resolved, "--version"],
            capture_output=True,
            text=True,
            timeout=3.0,
            check=False,
        )
        raw = (proc.stdout or proc.stderr or "").strip()
        version = raw.splitlines()[0].strip() if raw else None
    except Exception:
        version = None
    _VERSION_CACHE[resolved] = version
    return version


def configured_backend() -> AXBackendMode:
    """Read PLOV_AX_BACKEND (auto | agent-desktop | plov-ax)."""
    raw = (os.environ.get("PLOV_AX_BACKEND") or "auto").strip().lower()
    if raw in {"agent-desktop", "agent_desktop"}:
        return "agent-desktop"
    if raw in {"plov-ax", "plov_ax"}:
        return "plov-ax"
    return "auto"


def parse_snapshot_tree(
    envelope: dict[str, Any],
    *,
    latency_ms: float,
    max_nodes: int = 150,
) -> dict[str, Any]:
    """Normalize an agent-desktop snapshot JSON envelope into Plov's element schema."""
    data = envelope.get("data")
    if not isinstance(data, dict):
        data = {}

    snapshot_id = str(data.get("snapshot_id") or "")
    raw_app = data.get("app")
    if isinstance(raw_app, dict):
        app_info = {
            "name": str(raw_app.get("name") or "Unknown"),
            "bundle_id": str(raw_app.get("bundle_id") or ""),
            "pid": int(raw_app.get("pid") or 0),
        }
    else:
        app_info = {
            "name": str(raw_app or "Unknown"),
            "bundle_id": str(data.get("bundle_id") or ""),
            "pid": int(data.get("pid") or 0),
        }

    window_info: dict[str, Any] | None = None
    raw_window = data.get("window")
    if isinstance(raw_window, dict):
        wb = _extract_bounds(raw_window.get("bounds") or raw_window)
        window_info = {
            "title": str(raw_window.get("title") or raw_window.get("name") or app_info["name"]),
            "x": wb["x"],
            "y": wb["y"],
            "w": wb["w"],
            "h": wb["h"],
        }

    elements: list[dict[str, Any]] = []
    nodes_visited = 0

    def walk(node: Any) -> None:
        nonlocal nodes_visited, window_info
        if not isinstance(node, dict) or len(elements) >= max_nodes:
            return
        nodes_visited += 1

        raw_role = str(node.get("role") or "")
        ref_id = node.get("ref_id") or node.get("ref")
        name = str(node.get("name") or node.get("title") or "").strip()
        value = node.get("value")
        bounds = _extract_bounds(node.get("bounds"))
        states = node.get("states") if isinstance(node.get("states"), list) else []
        available_actions = (
            node.get("available_actions") if isinstance(node.get("available_actions"), list) else []
        )
        enabled = bool(node.get("enabled", "disabled" not in [str(s).lower() for s in states]))

        if window_info is None and raw_role.lower() in {"window", "axwindow"} and bounds["w"] > 0:
            window_info = {
                "title": name or app_info["name"],
                "x": bounds["x"],
                "y": bounds["y"],
                "w": bounds["w"],
                "h": bounds["h"],
            }

        # Include addressable nodes (with @s...:e... ref) or labeled interactive nodes
        label = name or (str(value).strip() if isinstance(value, str) and value.strip() else "")
        if ref_id or (label and raw_role.lower() not in {"", "window", "axwindow", "group", "axgroup"}):
            role_norm = _normalize_role(raw_role)
            next_id = len(elements) + 1
            elements.append(
                {
                    "id": next_id,
                    "ref": str(ref_id) if ref_id else None,
                    "role": role_norm,
                    "raw_role": raw_role or role_norm,
                    "name": name or label or role_norm,
                    "title": label or role_norm,
                    "value": value,
                    "x": bounds["x"],
                    "y": bounds["y"],
                    "w": bounds["w"],
                    "h": bounds["h"],
                    "bounds": bounds,
                    "enabled": enabled,
                    "available_actions": available_actions,
                }
            )

        children = node.get("children")
        if isinstance(children, list):
            for child in children:
                if len(elements) >= max_nodes:
                    break
                walk(child)

    tree = data.get("tree")
    if isinstance(tree, dict):
        walk(tree)
    elif isinstance(data.get("elements"), list):
        for item in data["elements"]:
            walk(item)

    rounded_ms = round(latency_ms, 2)
    return {
        "ok": True,
        "trusted": True,
        "backend": "agent-desktop",
        "snapshot_id": snapshot_id or None,
        "capture_ms": rounded_ms,
        "latency_ms": rounded_ms,
        "nodes_visited": nodes_visited,
        "ref_count": int(data.get("ref_count") or sum(1 for el in elements if el.get("ref"))),
        "complete": bool(data.get("complete", True)),
        "app": app_info,
        "window": window_info,
        "elements": elements,
        "error": None,
    }


def _normalize_plov_ax_snapshot(
    ax_data: dict[str, Any],
    *,
    latency_ms: float,
    fallback_reason: str | None = None,
) -> dict[str, Any]:
    elements_in = ax_data.get("elements") or []
    normalized_elements: list[dict[str, Any]] = []
    for el in elements_in:
        if not isinstance(el, dict):
            continue
        x = int(el.get("x", 0))
        y = int(el.get("y", 0))
        w = int(el.get("w", 0))
        h = int(el.get("h", 0))
        title = str(el.get("title") or el.get("name") or "")
        role = str(el.get("role") or "AXUnknown")
        normalized_elements.append(
            {
                **el,
                "ref": el.get("ref"),
                "name": el.get("name") or title,
                "title": title,
                "raw_role": el.get("raw_role") or role,
                "bounds": {"x": x, "y": y, "w": w, "h": h},
            }
        )

    capture_ms = float(ax_data.get("capture_ms", round(latency_ms, 2)))
    out = {
        **ax_data,
        "backend": "plov-ax",
        "snapshot_id": None,
        "capture_ms": capture_ms,
        "latency_ms": capture_ms,
        "elements": normalized_elements,
        "ref_count": 0,
    }
    if fallback_reason:
        out["fallback_reason"] = fallback_reason
    return out


class AgentDesktopAdapter:
    """Async + sync adapter preferring vercel-labs/agent-desktop with plov-ax fallback."""

    def __init__(
        self,
        *,
        binary: str | None = None,
        plov_ax_bin: Path | None = None,
        fallback_runner: FallbackRunner | None = None,
        app_ax_proxy: Callable[[str, dict[str, Any]], Awaitable[dict[str, Any] | None]] | None = None,
    ) -> None:
        self._explicit_binary = binary
        self._plov_ax_bin = plov_ax_bin or Path(
            os.environ.get("PLOV_AX_BIN", str(DEFAULT_PLOV_AX_BIN))
        )
        self._fallback_runner = fallback_runner
        self.app_ax_proxy = app_ax_proxy

    def binary_path(self) -> str | None:
        return resolve_binary(self._explicit_binary)

    def is_available(self) -> bool:
        return self.binary_path() is not None

    def version(self) -> str | None:
        return get_version(self._explicit_binary)

    def active_backend_name(self) -> ResolvedAXBackend:
        mode = configured_backend()
        if mode == "plov-ax":
            return "plov-ax"
        if self.is_available():
            return "agent-desktop"
        return "plov-ax"

    def get_status(self) -> dict[str, Any]:
        mode = configured_backend()
        binary = self.binary_path()
        avail = binary is not None
        return {
            "configured_backend": mode,
            "active_backend": self.active_backend_name(),
            "agent_desktop_available": avail,
            "agent_desktop_binary": binary,
            "agent_desktop_version": self.version() if avail else None,
            "plov_ax_available": self._plov_ax_bin.exists(),
        }

    async def _run_agent_desktop(
        self, args: list[str], *, timeout_sec: float = 5.0
    ) -> tuple[int, dict[str, Any], float]:
        binary = self.binary_path()
        if not binary:
            return 127, {"ok": False, "error": {"code": "NOT_INSTALLED", "message": "agent-desktop binary not found"}}, 0.0

        t0 = time.perf_counter()
        proc = await asyncio.create_subprocess_exec(
            binary,
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=timeout_sec)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            elapsed = (time.perf_counter() - t0) * 1000.0
            return (
                124,
                {"ok": False, "error": {"code": "TIMEOUT", "message": f"agent-desktop timed out after {timeout_sec}s"}},
                elapsed,
            )

        elapsed = (time.perf_counter() - t0) * 1000.0
        envelope = _parse_json_envelope(
            stdout_b.decode("utf-8", errors="replace"),
            stderr_b.decode("utf-8", errors="replace"),
        )
        return proc.returncode or 0, envelope, elapsed

    async def _run_plov_ax(self, args: list[str], *, timeout_sec: float = 5.0) -> tuple[int, dict[str, Any], float]:
        t0 = time.perf_counter()
        if self._fallback_runner is not None:
            code, data = await self._fallback_runner(args, timeout_sec)
            return code, data, (time.perf_counter() - t0) * 1000.0

        if not self._plov_ax_bin.exists():
            return 1, {"ok": False, "error": f"plov-ax binary missing at {self._plov_ax_bin}"}, 0.0

        proc = await asyncio.create_subprocess_exec(
            str(self._plov_ax_bin),
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=timeout_sec)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            return 124, {"ok": False, "error": "plov-ax timed out"}, (time.perf_counter() - t0) * 1000.0

        elapsed = (time.perf_counter() - t0) * 1000.0
        stdout_text = stdout_b.decode("utf-8", errors="replace").strip()
        stderr_text = stderr_b.decode("utf-8", errors="replace").strip()
        try:
            data = json.loads(stdout_text) if stdout_text else {"ok": False, "error": stderr_text}
        except json.JSONDecodeError:
            data = {"ok": False, "error": f"Invalid JSON from plov-ax: {stdout_text or stderr_text}"}
        return proc.returncode or 0, data, elapsed

    def _build_snapshot_args(
        self,
        *,
        app: str | None = None,
        compact: bool = True,
        skeleton: bool = False,
        interactive_only: bool = True,
        include_bounds: bool = True,
        surface: str | None = None,
        max_depth: int | None = None,
        timeout_ms: int = 2500,
    ) -> list[str]:
        args = ["snapshot", "--timeout-ms", str(max(250, int(timeout_ms)))]
        if app:
            args.extend(["--app", app])
        if surface:
            args.extend(["--surface", surface])
        if skeleton:
            args.append("--skeleton")
        if interactive_only:
            args.append("-i")
        if compact:
            args.append("--compact")
        if include_bounds:
            args.append("--include-bounds")
        if max_depth is not None:
            args.extend(["--max-depth", str(max(1, int(max_depth)))])
        return args

    def _build_execute_args(self, action: dict[str, Any], *, confirmed: bool = False) -> list[str] | None:
        """Translate a normalized Plov action dict into verified agent-desktop CLI flags.

        Returns None when the action requires coordinate-only execution (no @ref) and
        should fall back cleanly to plov-ax.
        """
        kind = str(action.get("action") or action.get("type") or "").strip().lower()
        ref = str(action.get("ref") or "").strip()
        headed = bool(action.get("headed", False))
        app_name = str(action.get("app") or "").strip()

        if kind == "click":
            if not ref:
                return None
            return (["--headed"] if headed else []) + ["click", ref]

        if kind in {"double_click", "double-click"}:
            if not ref:
                return None
            # agent-desktop double-click requires --headed for physical delivery
            return ["--headed", "double-click", ref]

        if kind == "type":
            text = str(action.get("text") or "")
            if not ref or not text:
                return None
            return (["--headed"] if headed else []) + ["type", ref, text]

        if kind in {"press", "hotkey"}:
            combo = str(action.get("combo") or action.get("hotkey") or action.get("keys") or "").strip()
            if not combo:
                return None
            cmd = (["--headed"] if headed else []) + ["press", combo]
            if app_name:
                cmd.extend(["--app", app_name])
            if confirmed:
                cmd.append("--force")
            return cmd

        if kind == "focus":
            if ref:
                return ["focus", ref]
            if app_name or action.get("title") or action.get("window_id"):
                cmd = ["focus-window"]
                if action.get("window_id"):
                    cmd.extend(["--window-id", str(action["window_id"])])
                if app_name:
                    cmd.extend(["--app", app_name])
                if action.get("title"):
                    cmd.extend(["--title", str(action["title"])])
                return cmd
            return None

        if kind in {"focus_window", "focus-window"}:
            cmd = ["focus-window"]
            if action.get("window_id"):
                cmd.extend(["--window-id", str(action["window_id"])])
            if app_name:
                cmd.extend(["--app", app_name])
            if action.get("title"):
                cmd.extend(["--title", str(action["title"])])
            return cmd if len(cmd) > 1 else None

        if kind == "launch":
            target_app = app_name or str(action.get("target") or "").strip()
            if not target_app:
                return None
            cmd = ["launch"]
            if action.get("activate", True):
                cmd.append("--activate")
            cmd.append(target_app)
            return cmd

        if kind == "scroll":
            if not ref:
                return None
            direction = str(action.get("direction") or action.get("text") or "down").strip().lower()
            if direction not in {"up", "down", "left", "right"}:
                direction = "down"
            amount = int(action.get("amount", 3) or 3)
            return ["scroll", ref, "--direction", direction, "--amount", str(max(1, amount))]

        return None

    def _build_plov_ax_args(self, action: dict[str, Any], *, confirmed: bool = False) -> list[str] | None:
        kind = str(action.get("action") or action.get("type") or "").strip().lower()
        x = action.get("x")
        y = action.get("y")
        label = str(action.get("label") or action.get("target_label") or "").strip()

        if kind in {"click", "double_click", "double-click", "press"} and x is not None and y is not None:
            if kind == "press" and (action.get("combo") or action.get("hotkey") or action.get("keys")):
                pass
            else:
                args = ["click", str(int(x)), str(int(y))]
                if kind in {"double_click", "double-click"}:
                    args.append("--double")
                if confirmed:
                    args.append("--confirmed")
                if label:
                    args.extend(["--label", label])
                if action.get("pid") is not None:
                    args.extend(["--pid", str(int(action["pid"]))])
                return args

        if kind == "type" and action.get("text"):
            args = ["type", str(action["text"])]
            if x is not None and y is not None:
                # Focus the announced input first so keystrokes cannot land in another field.
                args.extend(["--focus", str(int(x)), str(int(y))])
                if action.get("pid") is not None:
                    args.extend(["--pid", str(int(action["pid"]))])
                if action.get("replace"):
                    args.append("--replace")
            if confirmed:
                args.append("--confirmed")
            return args

        if kind in {"press", "hotkey"}:
            combo = str(action.get("combo") or action.get("hotkey") or action.get("keys") or "").strip()
            if not combo:
                return None
            args = ["hotkey", combo]
            if confirmed:
                args.append("--confirmed")
            return args

        if kind == "scroll" and x is not None and y is not None:
            direction = str(action.get("direction") or action.get("text") or "down").strip().lower()
            amount = abs(int(action.get("amount", 5) or 5))
            dy = amount if direction == "up" else (-amount if direction == "down" else 0)
            dx = amount if direction == "left" else (-amount if direction == "right" else 0)
            return ["scroll", str(int(x)), str(int(y)), str(dy), str(dx)]

        return None

    async def snapshot_async(
        self,
        *,
        app: str | None = None,
        compact: bool = True,
        skeleton: bool = False,
        interactive_only: bool = True,
        include_bounds: bool = True,
        surface: str | None = None,
        max_depth: int | None = None,
        max_nodes: int = 150,
        pid: int | None = None,
        timeout_sec: float = 5.0,
    ) -> dict[str, Any]:
        """Capture a normalized AX snapshot via agent-desktop, falling back cleanly to plov-ax."""
        mode = configured_backend()
        fallback_reason: str | None = None

        # Explicit PID targeting is native to plov-ax unless an app name was also supplied
        use_agent_desktop = mode != "plov-ax" and (pid is None or app is not None)
        if use_agent_desktop and self.is_available():
            cli_args = self._build_snapshot_args(
                app=app,
                compact=compact,
                skeleton=skeleton,
                interactive_only=interactive_only,
                include_bounds=include_bounds,
                surface=surface,
                max_depth=max_depth,
                timeout_ms=min(int(timeout_sec * 1000), 3000),
            )
            code, envelope, elapsed_ms = await self._run_agent_desktop(
                cli_args, timeout_sec=timeout_sec
            )
            if code == 0 and envelope.get("ok") is True:
                return parse_snapshot_tree(envelope, latency_ms=elapsed_ms, max_nodes=max_nodes)
            fallback_reason = f"agent-desktop snapshot failed: {_format_error(envelope)}"
            if mode == "agent-desktop":
                return {
                    "ok": False,
                    "trusted": False,
                    "backend": "agent-desktop",
                    "snapshot_id": None,
                    "capture_ms": round(elapsed_ms, 2),
                    "latency_ms": round(elapsed_ms, 2),
                    "nodes_visited": 0,
                    "ref_count": 0,
                    "app": None,
                    "window": None,
                    "elements": [],
                    "error": fallback_reason,
                }
        elif mode == "agent-desktop":
            return {
                "ok": False,
                "trusted": False,
                "backend": "agent-desktop",
                "snapshot_id": None,
                "capture_ms": 0.0,
                "latency_ms": 0.0,
                "nodes_visited": 0,
                "ref_count": 0,
                "app": None,
                "window": None,
                "elements": [],
                "error": "PLOV_AX_BACKEND=agent-desktop requested, but agent-desktop binary is not installed.",
            }
        elif mode == "plov-ax":
            fallback_reason = "configured_plov_ax"
        elif pid is not None and app is None:
            fallback_reason = "pid_filter_plov_ax"
        else:
            fallback_reason = "agent-desktop_unavailable"

        # Prefer signed Bib.app in-process AX proxy when connected & trusted (survives SSH/terminal engine launch)
        if (
            self.app_ax_proxy is not None
            and not os.environ.get("PLOV_AX_BIN")
        ):
            t0_proxy = time.perf_counter()
            proxy_data = await self.app_ax_proxy(
                "dump",
                {
                    "max_nodes": max(20, min(int(max_nodes), 300)),
                    "max_elements": 60,
                    "pid": pid,
                },
            )
            if isinstance(proxy_data, dict):
                proxy_ms = round((time.perf_counter() - t0_proxy) * 1000.0, 2)
                normalized = _normalize_plov_ax_snapshot(
                    proxy_data, latency_ms=proxy_ms, fallback_reason="bib_app_ax_proxy"
                )
                normalized["backend"] = "bib-app"
                return normalized

        # Graceful fallback to plov-ax
        dump_args = ["dump", "--max-nodes", str(max(20, min(int(max_nodes), 300)))]
        if pid is not None:
            dump_args.extend(["--pid", str(pid)])
        _, ax_data, elapsed_ms = await self._run_plov_ax(dump_args, timeout_sec=timeout_sec)
        return _normalize_plov_ax_snapshot(
            ax_data, latency_ms=elapsed_ms, fallback_reason=fallback_reason
        )

    async def execute_async(
        self,
        action: dict[str, Any],
        *,
        confirmed: bool = False,
        timeout_sec: float = 8.0,
    ) -> dict[str, Any]:
        """Execute a ref-based or coordinate action via agent-desktop with plov-ax fallback.

        Defense-in-depth: refuses destructive actions before spawning any mutating CLI
        unless ``confirmed=True``.
        """
        kind = str(action.get("action") or action.get("type") or "noop").strip().lower()
        mode = configured_backend()

        if not confirmed:
            destructive_reason = _check_destructive_action(action)
            if destructive_reason is not None:
                return {
                    "ok": False,
                    "blocked": True,
                    "action": kind,
                    "backend": self.active_backend_name(),
                    "reason": destructive_reason,
                    "duration_ms": 0.0,
                }

        fallback_reason: str | None = None
        if mode != "plov-ax" and self.is_available():
            ad_args = self._build_execute_args(action, confirmed=confirmed)
            if ad_args is not None:
                code, envelope, elapsed_ms = await self._run_agent_desktop(
                    ad_args, timeout_sec=timeout_sec
                )
                if code == 0 and envelope.get("ok") is True:
                    return {
                        "ok": True,
                        "blocked": False,
                        "action": kind,
                        "backend": "agent-desktop",
                        "ref": action.get("ref"),
                        "duration_ms": round(elapsed_ms, 2),
                        "data": envelope.get("data"),
                        "error": None,
                    }
                fallback_reason = f"agent-desktop execute failed: {_format_error(envelope)}"
                if mode == "agent-desktop":
                    return {
                        "ok": False,
                        "blocked": False,
                        "action": kind,
                        "backend": "agent-desktop",
                        "ref": action.get("ref"),
                        "duration_ms": round(elapsed_ms, 2),
                        "error": fallback_reason,
                    }
            else:
                fallback_reason = "no_ref_for_agent_desktop"
                if mode == "agent-desktop":
                    return {
                        "ok": False,
                        "blocked": False,
                        "action": kind,
                        "backend": "agent-desktop",
                        "duration_ms": 0.0,
                        "error": f"Action '{kind}' cannot be dispatched without an @ref or app target in agent-desktop-only mode.",
                    }
        elif mode == "agent-desktop":
            return {
                "ok": False,
                "blocked": False,
                "action": kind,
                "backend": "agent-desktop",
                "duration_ms": 0.0,
                "error": "PLOV_AX_BACKEND=agent-desktop requested, but agent-desktop binary is not installed.",
            }
        elif mode == "plov-ax":
            fallback_reason = "configured_plov_ax"
        else:
            fallback_reason = "agent-desktop_unavailable"

        # Prefer signed Bib.app in-process AX proxy when connected & trusted
        if (
            self.app_ax_proxy is not None
            and not os.environ.get("PLOV_AX_BIN")
            and kind in {"click", "double_click", "right_click", "type", "hotkey", "scroll"}
        ):
            t0_proxy = time.perf_counter()
            proxy_params = {**action, "action": kind, "confirmed": confirmed}
            proxy_res = await self.app_ax_proxy(kind, proxy_params)
            if isinstance(proxy_res, dict):
                proxy_ms = round((time.perf_counter() - t0_proxy) * 1000.0, 2)
                return {
                    **proxy_res,
                    "ok": bool(proxy_res.get("ok", False)),
                    "blocked": bool(proxy_res.get("blocked", False)),
                    "action": kind,
                    "backend": "bib-app",
                    "duration_ms": float(proxy_res.get("duration_ms", proxy_ms)),
                }

        # Graceful fallback to plov-ax
        plov_args = self._build_plov_ax_args(action, confirmed=confirmed)
        if plov_args is None:
            return {
                "ok": False,
                "blocked": False,
                "action": kind,
                "backend": "plov-ax",
                "duration_ms": 0.0,
                "fallback_reason": fallback_reason,
                "error": f"Action '{kind}' lacks coordinates/parameters for plov-ax fallback.",
            }

        code, data, elapsed_ms = await self._run_plov_ax(plov_args, timeout_sec=timeout_sec)
        result = {
            **data,
            "ok": bool(data.get("ok", False)) and code == 0,
            "blocked": bool(data.get("blocked", False)) or code == 2,
            "action": kind,
            "backend": "plov-ax",
            "duration_ms": float(data.get("duration_ms", round(elapsed_ms, 2))),
        }
        if fallback_reason:
            result["fallback_reason"] = fallback_reason
        return result


_DEFAULT_ADAPTER = AgentDesktopAdapter()


def snapshot(
    app: str | None = None,
    compact: bool = True,
    skeleton: bool = False,
    *,
    interactive_only: bool = True,
    include_bounds: bool = True,
    surface: str | None = None,
    max_depth: int | None = None,
    max_nodes: int = 150,
    pid: int | None = None,
    timeout_sec: float = 5.0,
) -> dict[str, Any]:
    """Synchronous convenience wrapper for AgentDesktopAdapter.snapshot_async()."""
    return asyncio.run(
        _DEFAULT_ADAPTER.snapshot_async(
            app=app,
            compact=compact,
            skeleton=skeleton,
            interactive_only=interactive_only,
            include_bounds=include_bounds,
            surface=surface,
            max_depth=max_depth,
            max_nodes=max_nodes,
            pid=pid,
            timeout_sec=timeout_sec,
        )
    )


def execute(
    action: dict[str, Any],
    *,
    confirmed: bool = False,
    timeout_sec: float = 8.0,
) -> dict[str, Any]:
    """Synchronous convenience wrapper for AgentDesktopAdapter.execute_async()."""
    return asyncio.run(
        _DEFAULT_ADAPTER.execute_async(
            action,
            confirmed=confirmed,
            timeout_sec=timeout_sec,
        )
    )
