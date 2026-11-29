"""Windows backend for the Bip 21-tool harness (`bip/`, by Andrii Boiko).

On macOS the engine talks to the Bip daemon over `ui.sock` (MLX executor + BipNative). Neither runs
on Windows, so this module plays both roles in-process:

- Screen: the foreground window's UI Automation tree (`ax_windows`) rendered in the exact `[screen]`
  vocabulary the Bip executor was trained on (`e1 button "Back"`: the macOS AX role, lowercased,
  without the `AX` prefix), behind the same Layer-1 firewall (`bip/core/security.py`).
- Brain: any llama.cpp server with the 21-tool schema (`bip/core/tools_schema.py`), by default the
  deep tier on :8081 (`BIP_WIN_LLM_URL`).
- Hands: Windows implementations of the 21 tools (Start menu, File Explorer, Settings URIs, taskbar
  snapping, media and volume keys, WinRT radios, UIA clicks and typing), each call checked by the
  Bip firewall first. A call the firewall wants confirmed becomes a confirm card, never an action.

`WindowsBipHarness.exchange()` returns the same `BipTurnResult` the socket client builds, so
`server.py` renders Windows turns exactly like Mac turns.
"""

from __future__ import annotations

import asyncio
import ctypes
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import webbrowser
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus

import httpx

try:
    from . import ax_windows
    from .bip_executor import BipToolStep, BipTurnResult
    from .system_control import BIP_ROOT, load_bip_firewall
except ImportError:
    import ax_windows
    from bip_executor import BipToolStep, BipTurnResult
    from system_control import BIP_ROOT, load_bip_firewall

if str(BIP_ROOT) not in sys.path:  # `core.security` / `core.tools_schema` live in bip/core
    sys.path.append(str(BIP_ROOT))

DEFAULT_LLM_URL = "http://127.0.0.1:8081/v1"
MAX_SCREEN_ELEMENTS = 45
MAX_TOOL_CALLS = 6
MAX_ROUNDS = 3

# Tools that only answer: when the model picks one of these, the engine's own brain answers instead.
_ANSWER_ONLY = {"web_answer", "escalate"}
_APP_CHANGING = {"open_app", "open_url", "web_search", "open_file", "quit_app"}
# open_file opens documents, media and folders only (allowlist): anything else could run code
# (.exe, .lnk, .ps1, .jar, .chm, .iso, macro documents...), and a prompt injection must not launch it.
_OPENABLE_SUFFIXES = {
    ".pdf", ".txt", ".md", ".rtf", ".csv", ".log", ".json",
    ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".odt", ".ods", ".odp", ".pages", ".numbers", ".key",
    ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".heic", ".tif", ".tiff",
    ".mp3", ".wav", ".m4a", ".flac", ".ogg", ".mp4", ".mov", ".mkv", ".avi", ".webm", ".zip",
}

_WEB_SEARCH = {
    "google": "https://www.google.com/search?q={q}",
    "youtube": "https://www.youtube.com/results?search_query={q}",
    "maps": "https://www.google.com/maps/search/{q}",
    "amazon": "https://www.amazon.de/s?k={q}",
    "wikipedia": "https://en.wikipedia.org/w/index.php?search={q}",
    "github": "https://github.com/search?q={q}",
}

# Mac app names the model knows, and Windows names people say, mapped to something `start` opens.
_APP_TARGETS = {
    "settings": "ms-settings:", "system settings": "ms-settings:", "system preferences": "ms-settings:",
    "control panel": "control", "file explorer": "explorer", "explorer": "explorer", "finder": "explorer",
    "this pc": "explorer", "notepad": "notepad", "textedit": "notepad", "notes": "notepad",
    "edge": "msedge", "microsoft edge": "msedge", "safari": "msedge", "browser": "msedge",
    "calculator": "calc", "terminal": "wt", "windows terminal": "wt", "command prompt": "cmd",
    "powershell": "powershell", "task manager": "taskmgr", "activity monitor": "taskmgr",
    "paint": "mspaint", "photos": "ms-photos:", "camera": "microsoft.windows.camera:",
    "calendar": "outlookcal:", "mail": "outlookmail:", "maps": "bingmaps:", "store": "ms-windows-store:",
    "app store": "ms-windows-store:", "clock": "ms-clock:", "snipping tool": "ms-screenclip:",
    "recycle bin": "shell:RecycleBinFolder", "trash": "shell:RecycleBinFolder",
    "downloads": "shell:Downloads", "documents": "shell:Personal", "desktop": "shell:Desktop",
    "pictures": "shell:My Pictures", "music": "shell:My Music", "videos": "shell:My Video",
    "visual studio code": "code", "vs code": "code", "spotify": "spotify:", "files": "explorer",
    **{f"{page} settings": f"ms-settings:{uri}" for page, uri in (
        ("bluetooth", "bluetooth"), ("wifi", "network-wifi"), ("wi-fi", "network-wifi"), ("network", "network"),
        ("display", "display"), ("sound", "sound"), ("notification", "notifications"), ("notifications", "notifications"),
        ("night light", "nightlight"), ("privacy", "privacy"), ("update", "windowsupdate"), ("windows update", "windowsupdate"),
        ("apps", "appsfeatures"), ("personalization", "personalization"), ("colors", "colors"), ("mouse", "mousetouchpad"),
        ("keyboard", "typing"), ("battery", "batterysaver"), ("power", "powersleep"), ("storage", "storagesense"),
        ("taskbar", "taskbar"), ("background", "personalization-background"), ("accounts", "yourinfo"))},
}

# Deterministic routes (like the Bip daemon's quick ops): no model call for the commonest Windows asks.
_FOLDER_ROUTE_RE = re.compile(
    r"^\s*(?:please\s+)?(?:open\s+(?:file\s+)?explorer\s+(?:and|then)\s+)?"
    r"(?:go\s+to|open|show(?:\s+me)?|take\s+me\s+to)\s+(?:the\s+|my\s+)?"
    r"(downloads|documents|desktop|pictures|music|videos|recycle\s+bin)(?:\s+folder)?\s*[.!?]?\s*$", re.I)
_SETTINGS_ROUTE_RE = re.compile(
    r"^\s*(?:please\s+)?(?:go\s+to|open|show(?:\s+me)?)\s+(?:the\s+|my\s+)?([a-z -]+?)\s+settings(?:\s+page)?\s*[.!?]?\s*$", re.I)


def quick_route(text: str) -> list[dict[str, Any]] | None:
    """Tool calls for commands that need no model, or None."""
    if match := _FOLDER_ROUTE_RE.match(text or ""):
        return [{"name": "open_app", "arguments": {"app": " ".join(match.group(1).split()).title()}}]
    if (match := _SETTINGS_ROUTE_RE.match(text or "")) and f"{match.group(1).lower()} settings" in _APP_TARGETS:
        return [{"name": "open_app", "arguments": {"app": f"{match.group(1).strip().capitalize()} settings"}}]
    return None

_SETTINGS_PAGES = {
    "wifi": "ms-settings:network-wifi", "bluetooth": "ms-settings:bluetooth",
    "dnd": "ms-settings:notifications", "night_shift": "ms-settings:nightlight",
    "dark_mode": "ms-settings:colors",
}

_KNOWN_FOLDERS = {
    "downloads": "Downloads", "documents": "Documents", "desktop": "Desktop",
    "pictures": "Pictures", "music": "Music", "videos": "Videos", "movies": "Videos",
}

_VK_LWIN, _VK_RETURN = 0x5B, 0x0D
_VK_MEDIA = {"play": 0xB3, "pause": 0xB3, "toggle": 0xB3, "next": 0xB0, "previous": 0xB1}
_VK_VOLUME_MUTE, _VK_VOLUME_DOWN, _VK_VOLUME_UP = 0xAD, 0xAE, 0xAF
_KEYUP = 0x0002
_EDITABLE = {"textfield", "searchfield", "textarea", "combobox", "securetextfield"}
_PERSONALIZE = r"HKCU:\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"

_RADIO_PS = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, $type) { $t = $asTask.MakeGenericMethod($type).Invoke($null, @($op)); $t.Wait(-1) | Out-Null; $t.Result }
[Windows.Devices.Radios.Radio,Windows.System.Devices,ContentType=WindowsRuntime] | Out-Null
[Windows.Devices.Radios.RadioAccessStatus,Windows.System.Devices,ContentType=WindowsRuntime] | Out-Null
[Windows.Devices.Radios.RadioState,Windows.System.Devices,ContentType=WindowsRuntime] | Out-Null
Await ([Windows.Devices.Radios.Radio]::RequestAccessAsync()) ([Windows.Devices.Radios.RadioAccessStatus]) | Out-Null
$radios = Await ([Windows.Devices.Radios.Radio]::GetRadiosAsync()) ([System.Collections.Generic.IReadOnlyList[Windows.Devices.Radios.Radio]])
$r = $radios | Where-Object { $_.Kind -eq '__KIND__' } | Select-Object -First 1
if (-not $r) { Write-Output 'none'; exit 0 }
if ('__STATE__' -ne 'read') { Await ($r.SetStateAsync('__STATE__')) ([Windows.Devices.Radios.RadioAccessStatus]) | Out-Null }
Write-Output $r.State
"""


def windows_role(ax_role: str) -> str:
    """`AXButton` -> `button`: the Bip executor's [screen] role vocabulary."""
    role = str(ax_role or "AXGroup")
    return (role[2:] if role.startswith("AX") else role).lower() or "group"


def render_screen(elements: list[dict[str, Any]], firewall: Any | None) -> tuple[str, dict[str, dict[str, Any]]]:
    """UIA elements -> sanitized `[screen]` lines and a ref -> element map for click/type."""
    try:
        from core.security import ScreenElement, format_screen_block  # bip/ is on sys.path via the firewall
    except ImportError:
        ScreenElement = None  # type: ignore[assignment]
    by_ref: dict[str, dict[str, Any]] = {}
    raw: list[Any] = []
    for index, el in enumerate(elements[:MAX_SCREEN_ELEMENTS], start=1):
        ref = f"e{index}"
        role = windows_role(el.get("role", ""))
        by_ref[ref] = {**el, "ref": ref, "bip_role": role}
        rect = {"x": el.get("x", 0), "y": el.get("y", 0), "w": el.get("w", 0), "h": el.get("h", 0)}
        if ScreenElement is not None:
            raw.append(ScreenElement(ref=ref, role=role, title=str(el.get("title") or ""),
                                     enabled=bool(el.get("enabled", True)),
                                     secure=role == "securetextfield", rect=rect))
    if ScreenElement is None or firewall is None:
        lines = [f'{ref} {e["bip_role"]} "{str(e.get("title") or "").replace(chr(34), chr(39))}"' for ref, e in by_ref.items()]
        return "\n".join(lines), by_ref
    sanitized, _alerts = firewall.sanitize_screen(raw)
    return format_screen_block(sanitized), by_ref


def windows_system_prompt() -> str:
    from core.tools_schema import SYSTEM_PROMPT

    # Exactly the prompt the Distil Windows run trains on (bip/distil/windows/distil_data/job_description.json).
    return SYSTEM_PROMPT.replace("macOS", "Windows")


def windows_tools() -> list[dict[str, Any]]:
    from core.tools_schema import TOOLS

    text = json.dumps(TOOLS)
    for mac, win in (("macOS application", "Windows app"), ("macOS system setting", "Windows setting"),
                     ("default macOS application", "default Windows app"), ("Apple Reminders", "Windows Calendar"),
                     ("Apple Calendar", "Windows Calendar"), ("Create a note in Apple Notes.", "Save a new text note with a title and body (not for opening apps)."),
                     ("using Spotlight", "using Windows Search"), ("macOS keyboard shortcut", "Windows keyboard shortcut"),
                     ("macOS app menu-bar item", "app menu item"), ("cmd+k, cmd+shift+p", "ctrl+l, ctrl+shift+p, win+e")):
        text = text.replace(mac, win)
    text = text.replace("macOS", "Windows")
    return json.loads(text)


def parse_text_tool_calls(content: str) -> list[dict[str, Any]]:
    """Fallback for servers without --jinja tool parsing: `<tool_call>{json}</tool_call>` blocks."""
    calls: list[dict[str, Any]] = []
    for body in re.findall(r"<tool_call>\s*(.*?)\s*</tool_call>", content or "", re.S):
        try:
            data = json.loads(body)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict) and data.get("name"):
            calls.append({"name": str(data["name"]), "arguments": data.get("arguments") or {}})
    return calls


def _press(vk: int) -> None:
    user32 = ctypes.windll.user32
    user32.keybd_event(vk, 0, 0, 0)
    time.sleep(0.01)
    user32.keybd_event(vk, 0, _KEYUP, 0)


def _start(target: str) -> None:
    """`start "" <target>`: exe names on PATH, App Paths, URIs and shell: folders all resolve."""
    subprocess.Popen(["cmd", "/c", "start", "", target], creationflags=0x08000000)  # CREATE_NO_WINDOW


def _start_menu_launch(name: str) -> None:
    _press(_VK_LWIN)
    time.sleep(0.55)
    ax_windows._send_unicode(name)
    time.sleep(0.75)
    _press(_VK_RETURN)


def _run_ps(script: str, timeout: float = 12.0) -> tuple[int, str]:
    proc = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                          capture_output=True, text=True, timeout=timeout, creationflags=0x08000000)
    return proc.returncode, (proc.stdout or "").strip()


def read_dark_mode() -> bool | None:
    code, out = _run_ps(f"(Get-ItemProperty '{_PERSONALIZE}').AppsUseLightTheme")
    return None if code != 0 or out not in {"0", "1"} else out == "0"


def set_dark_mode(on: bool) -> None:
    value = 0 if on else 1
    _run_ps(f"Set-ItemProperty '{_PERSONALIZE}' AppsUseLightTheme {value}; Set-ItemProperty '{_PERSONALIZE}' SystemUsesLightTheme {value}")


def radio(kind: str, state: str = "read") -> bool | None:
    """WinRT radio state (WiFi / Bluetooth): True on, False off, None when there is no such radio."""
    code, out = _run_ps(_RADIO_PS.replace("__KIND__", kind).replace("__STATE__", state), timeout=15.0)
    last = out.splitlines()[-1].strip().lower() if out else ""
    return None if code != 0 or last not in {"on", "off"} else last == "on"


def execute_windows_tool(tool: str, args: dict[str, Any], *, element: dict[str, Any] | None = None,
                         confirmed: bool = False) -> dict[str, Any]:
    """Run one Bip tool on Windows. Returns {ok, detail, blocked?, target_rect?}. Blocking; call in a thread."""
    try:
        return _execute(tool, args, element, confirmed)
    except Exception as exc:  # noqa: BLE001 - one failed tool is reported, it must not kill the turn
        return {"ok": False, "detail": f"{tool} failed: {exc}"}


def _rect(element: dict[str, Any] | None) -> dict[str, int] | None:
    if not element:
        return None
    return {k: int(element.get(k, 0)) for k in ("x", "y", "w", "h")}


def _execute(tool: str, args: dict[str, Any], element: dict[str, Any] | None, confirmed: bool) -> dict[str, Any]:
    if tool == "open_app":
        app = str(args.get("app") or "").strip()
        target = _APP_TARGETS.get(app.lower())
        if target:
            _start(target)
        else:
            _start_menu_launch(app)
        return {"ok": True, "detail": f"Opened {app}"}
    if tool == "quit_app":
        app = str(args.get("app") or "").strip()
        closed = _close_app_windows(app)
        return {"ok": closed > 0, "detail": f"Closed {closed} {app} window(s)" if closed else f"No open {app} window"}
    if tool == "arrange_window":
        layout = str(args.get("layout"))
        chord = {"left_half": "win+left", "right_half": "win+right", "maximize": "win+up",
                 "next_display": "win+shift+right"}.get(layout)
        if chord:
            code, out = ax_windows.run_command_sync(["hotkey", chord])
            return {"ok": code == 0, "detail": out.get("detail") or out.get("reason") or layout}
        return {"ok": _center_foreground(), "detail": "Centered the window"}
    if tool == "set_volume":
        if "muted" in args:
            _press(_VK_VOLUME_MUTE)
            return {"ok": True, "detail": "Sent the mute key"}
        level = max(0, min(int(args.get("level", 0)), 100))
        for _ in range(50):
            _press(_VK_VOLUME_DOWN)
        for _ in range(round(level / 2)):
            _press(_VK_VOLUME_UP)
        return {"ok": True, "detail": f"Volume set to {level}"}
    if tool == "system_toggle":
        return _system_toggle(str(args.get("setting")), str(args.get("state")))
    if tool == "media_control":
        _press(_VK_MEDIA.get(str(args.get("action")), 0xB3))
        return {"ok": True, "detail": f"Media {args.get('action')}"}
    if tool == "find_files":
        hits = _find_files(str(args.get("query") or ""), str(args.get("folder") or ""))
        return {"ok": True, "detail": ("Found " + ", ".join(p.name for p in hits[:5])) if hits else "No matching files",
                "answer": [str(p) for p in hits[:10]]}
    if tool == "open_file":
        path = _resolve_path(str(args.get("path") or ""))
        if path is None or not path.exists():
            return {"ok": False, "detail": f"Can't find {args.get('path')}"}
        if path.is_file() and path.suffix.lower() not in _OPENABLE_SUFFIXES:
            return {"ok": False, "detail": f"I only open documents, media and folders; open {path.name} yourself if you trust it."}
        os.startfile(str(path))  # noqa: S606 - document or folder inside the user's home folder
        return {"ok": True, "detail": f"Opened {path.name}"}
    if tool in {"create_event", "create_reminder"}:
        return _open_ics(tool, args)
    if tool == "create_note":
        notes = Path.home() / "Documents" / "BIP Notes"
        notes.mkdir(parents=True, exist_ok=True)
        safe = re.sub(r"[^\w\- ]+", "", str(args.get("title") or "Note")).strip() or "Note"
        path = notes / f"{safe}.txt"
        path.write_text(f"{args.get('title', '')}\n\n{args.get('body', '')}\n", encoding="utf-8")
        subprocess.Popen(["notepad", str(path)])
        return {"ok": True, "detail": f"Saved note {path.name} and opened it in Notepad"}
    if tool == "start_timer":
        seconds = int(args.get("duration_sec", 60))
        threading.Timer(seconds, _timer_done, args=(str(args.get("label") or "Timer"),)).start()
        return {"ok": True, "detail": f"Timer set for {seconds} s"}
    if tool == "open_url":
        url = str(args.get("url") or "")
        if not url.startswith(("http://", "https://")):
            return {"ok": False, "detail": "Only http and https links"}
        webbrowser.open(url)
        return {"ok": True, "detail": f"Opened {url}"}
    if tool == "web_search":
        template = _WEB_SEARCH.get(str(args.get("site")), _WEB_SEARCH["google"])
        webbrowser.open(template.format(q=quote_plus(str(args.get("query") or ""))))
        return {"ok": True, "detail": f"Searched {args.get('site')} for {args.get('query')}"}
    if tool == "click":
        if element is None:
            return {"ok": False, "detail": f"No element {args.get('ref')} on screen"}
        cx, cy = element["x"] + element["w"] / 2, element["y"] + element["h"] / 2
        cmd = ["click", str(cx), str(cy), "--label", str(element.get("title") or "")]
        code, out = ax_windows.run_command_sync(cmd + (["--confirmed"] if confirmed else []))
        return {"ok": code == 0, "blocked": code == 2, "target_rect": _rect(element),
                "detail": out.get("detail") or out.get("reason") or "click"}
    if tool == "type_text":
        cmd = ["type", str(args.get("text") or "")]
        if element is not None:
            cmd += ["--focus", str(element["x"] + element["w"] / 2), str(element["y"] + element["h"] / 2)]
            if element.get("bip_role") in _EDITABLE:
                cmd.append("--replace")
        code, out = ax_windows.run_command_sync(cmd + (["--confirmed"] if confirmed else []))
        if code == 0 and args.get("submit"):
            ax_windows.run_command_sync(["hotkey", "enter"])
        return {"ok": code == 0, "blocked": code == 2, "target_rect": _rect(element),
                "detail": out.get("detail") or out.get("reason") or "type"}
    if tool == "press_keys":
        keys = str(args.get("keys") or "").lower().replace(" ", "")
        if keys in {"win", "windows", "start"}:
            _press(_VK_LWIN)
            return {"ok": True, "detail": "Opened Start"}
        code, out = ax_windows.run_command_sync(["hotkey", keys] + (["--confirmed"] if confirmed else []))
        return {"ok": code == 0, "blocked": code == 2, "detail": out.get("detail") or out.get("reason") or keys}
    if tool == "scroll":
        hwnd = ax_windows.resolve_target_window(None)
        left, top, right, bottom = ax_windows._window_rect(hwnd) if hwnd else (0, 0, 1280, 800)
        amount = int(args.get("amount", 3))
        direction = str(args.get("direction"))
        dy = {"up": amount * 3, "down": -amount * 3}.get(direction, 0)
        dx = {"right": amount * 3, "left": -amount * 3}.get(direction, 0)
        code, out = ax_windows.run_command_sync(["scroll", str((left + right) / 2), str((top + bottom) / 2), str(dy), str(dx)])
        return {"ok": code == 0, "detail": out.get("detail") or "scroll"}
    if tool == "invoke_menu":
        return _invoke_menu([str(p) for p in args.get("path") or []])
    return {"ok": False, "detail": f"{tool} is not available on Windows yet"}


def _system_toggle(setting: str, state: str) -> dict[str, Any]:
    if setting == "dark_mode":
        current = read_dark_mode()
        want = (not current) if state == "toggle" and current is not None else state == "on"
        set_dark_mode(want)
        return {"ok": read_dark_mode() == want, "detail": f"Dark mode {'on' if want else 'off'}"}
    if setting in {"wifi", "bluetooth"}:
        kind = "WiFi" if setting == "wifi" else "Bluetooth"
        current = radio(kind)
        if current is None:
            _start(_SETTINGS_PAGES[setting])
            return {"ok": False, "detail": f"I couldn't reach the {kind} radio, so I opened its Settings page"}
        want = (not current) if state == "toggle" else state == "on"
        observed = radio(kind, "On" if want else "Off")
        return {"ok": observed == want, "detail": f"{kind} {'on' if want else 'off'}"}
    _start(_SETTINGS_PAGES.get(setting, "ms-settings:"))
    return {"ok": False, "detail": f"Windows has no switch I can flip for {setting.replace('_', ' ')}; I opened its Settings page"}


def _close_app_windows(app: str) -> int:
    """Post WM_CLOSE to visible top-level windows whose process or title matches `app`."""
    user32 = ctypes.windll.user32
    wanted = app.lower().replace(" ", "")
    exe_alias = {"fileexplorer": "explorer", "finder": "explorer", "microsoftedge": "msedge", "edge": "msedge"}
    wanted = exe_alias.get(wanted, wanted)
    hits: list[int] = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def _each(hwnd: int, _lparam: int) -> bool:
        if not user32.IsWindowVisible(hwnd) or not ax_windows._is_capturable_window(hwnd):
            return True
        exe = Path(ax_windows._process_exe(ax_windows._window_pid(hwnd)) or "").stem.lower()
        title = ax_windows._window_text(hwnd).lower().replace(" ", "")
        if exe == wanted or (len(wanted) > 3 and wanted in title):
            hits.append(hwnd)
        return True

    user32.EnumWindows(_each, 0)
    for hwnd in hits:
        user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE: the app still asks about unsaved work
    return len(hits)


def _center_foreground() -> bool:
    hwnd = ax_windows.resolve_target_window(None)
    if not hwnd:
        return False
    user32 = ctypes.windll.user32
    sw, sh = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
    w, h = int(sw * 0.6), int(sh * 0.7)
    user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    return bool(user32.MoveWindow(hwnd, (sw - w) // 2, (sh - h) // 2, w, h, True))


def _resolve_path(raw: str) -> Path | None:
    text = raw.strip().strip('"')
    if not text:
        return None
    key = text.lower().strip("~/\\")
    if key in _KNOWN_FOLDERS:
        return Path.home() / _KNOWN_FOLDERS[key]
    path = Path(os.path.expanduser(text.replace("/", os.sep)))
    if not path.is_absolute():
        path = Path.home() / path
    path = path.resolve()
    home = Path.home().resolve()
    return path if path == home or home in path.parents else None


def _find_files(query: str, folder: str) -> list[Path]:
    roots = [Path.home() / _KNOWN_FOLDERS.get(folder.lower(), folder)] if folder else [
        Path.home() / f for f in ("Desktop", "Documents", "Downloads", "Pictures", "Music", "Videos")]
    words = [w for w in query.lower().split() if w]
    hits: list[Path] = []
    budget = 6000
    for root in roots:
        if not root.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            if dirpath.count(os.sep) - str(root).count(os.sep) >= 3:
                dirnames[:] = []
            for name in filenames + dirnames:
                budget -= 1
                if all(w in name.lower() for w in words):
                    hits.append(Path(dirpath) / name)
            if budget <= 0 or len(hits) >= 20:
                return hits
    return hits


def _open_ics(tool: str, args: dict[str, Any]) -> dict[str, Any]:
    raw = str(args.get("start_iso") or args.get("due_iso") or "")
    try:
        start = datetime.fromisoformat(raw) if raw else datetime.now() + timedelta(hours=1)
    except ValueError:
        start = datetime.now() + timedelta(hours=1)
    end = start + timedelta(minutes=int(args.get("duration_min", 30)))
    title = str(args.get("title") or "BIP")
    body = ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//BIP//Windows//EN\r\nBEGIN:VEVENT\r\n"
            f"UID:{uuid.uuid4()}@bip\r\nDTSTAMP:{datetime.utcnow():%Y%m%dT%H%M%SZ}\r\n"
            f"DTSTART:{start:%Y%m%dT%H%M%S}\r\nDTEND:{end:%Y%m%dT%H%M%S}\r\nSUMMARY:{title}\r\n"
            "END:VEVENT\r\nEND:VCALENDAR\r\n")
    path = Path(tempfile.gettempdir()) / f"bip-{uuid.uuid4().hex[:8]}.ics"
    path.write_text(body, encoding="utf-8")
    os.startfile(str(path))  # noqa: S606 - our own temp file
    kind = "event" if tool == "create_event" else "reminder"
    return {"ok": True, "detail": f"Opened the {kind} '{title}' for {start:%a %H:%M} in Calendar to save"}


def _timer_done(label: str) -> None:
    try:
        import winsound

        for _ in range(3):
            winsound.Beep(880, 220)
            time.sleep(0.12)
    except Exception:  # noqa: BLE001
        pass
    print(f"[bip-windows] timer done: {label}")


def _invoke_menu(path: list[str]) -> dict[str, Any]:
    """Open a menu path (File > Save as) with UIA: expand or invoke each menu item by name."""
    if len(path) < 2:
        return {"ok": False, "detail": "Menu path needs at least two items"}
    automation, _cache, _core = ax_windows._uia()
    hwnd = ax_windows.resolve_target_window(None)
    if not hwnd:
        return {"ok": False, "detail": "No window for the menu"}
    root = automation.ElementFromHandle(hwnd)
    for depth, name in enumerate(path):
        scope = root if depth == 0 else automation.GetRootElement()
        cond = automation.CreatePropertyCondition(30005, name)  # UIA_NamePropertyId
        item = scope.FindFirst(4, cond)  # TreeScope_Descendants
        if not item:
            return {"ok": False, "detail": f"No menu item '{name}'"}
        for pattern_id, method in ((10005, "Expand"), (10000, "Invoke")):
            pattern = item.GetCurrentPattern(pattern_id)
            if pattern:
                iface = pattern.QueryInterface(_core.IUIAutomationExpandCollapsePattern if pattern_id == 10005
                                               else _core.IUIAutomationInvokePattern)
                try:
                    getattr(iface, method)()
                    break
                except Exception:  # noqa: BLE001 - leaf items do not expand; try Invoke
                    continue
        time.sleep(0.35)
    return {"ok": True, "detail": " > ".join(path)}


class WindowsBipHarness:
    """In-process stand-in for the Bip daemon on Windows: same commands in, same `BipTurnResult` out."""

    def __init__(self, base_url: str | None = None, model: str | None = None) -> None:
        self.base_url = (base_url or os.environ.get("BIP_WIN_LLM_URL") or DEFAULT_LLM_URL).rstrip("/")
        self.model = model or os.environ.get("BIP_WIN_LLM_MODEL") or "bip-windows"
        self.firewall = load_bip_firewall()
        self._pending: dict[str, dict[str, Any]] = {}
        self._health: tuple[float, bool] = (0.0, False)
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=1.0))
        self.model_label = "windows-harness"

    def available(self) -> bool:
        """llama-server up and the firewall loaded (checked at most every 5 s)."""
        checked_at, ok = self._health
        if time.monotonic() - checked_at < 5.0:
            return ok
        ok = self.firewall is not None
        if ok:
            try:
                ok = httpx.get(self.base_url.rsplit("/v1", 1)[0] + "/health", timeout=0.6).status_code == 200
            except httpx.HTTPError:
                ok = False
        self._health = (time.monotonic(), ok)
        return ok

    async def exchange(self, commands: list[dict[str, Any]], timeout_sec: float) -> BipTurnResult:
        started = time.perf_counter()
        result = BipTurnResult(ok=False)
        try:
            for command in commands:
                if command.get("type") == "text_command":
                    await asyncio.wait_for(self._text_turn(str(command.get("text") or ""), result), timeout=timeout_sec)
                elif command.get("type") == "confirm_reply":
                    await self._confirm_reply(str(command.get("action_id") or ""), bool(command.get("approved")), result)
            result.ok = True
        except asyncio.TimeoutError:
            result.error = f"windows harness timed out after {timeout_sec:.0f}s"
        except (httpx.HTTPError, OSError, ValueError) as exc:
            result.error = f"windows harness failed: {exc}"
        result.wall_ms = round((time.perf_counter() - started) * 1000.0, 2)
        return result

    async def _capture(self) -> dict[str, Any]:
        _code, dump = await ax_windows.run_command(["dump", "--max-nodes", "220", "--max-elements", str(MAX_SCREEN_ELEMENTS)])
        return dump if dump.get("ok") else {"app": None, "window": None, "elements": []}

    def _user_content(self, text: str, dump: dict[str, Any], done: list[str]) -> tuple[str, dict[str, dict[str, Any]]]:
        app = (dump.get("app") or {}).get("name") or "Desktop"
        title = str((dump.get("window") or {}).get("title") or "").replace('"', "'")
        screen, by_ref = render_screen(dump.get("elements") or [], self.firewall)
        parts = [f'[context] now={datetime.now():%Y-%m-%dT%H:%M} front_app={app} window="{title}" online=no']
        if screen:
            parts.append(f"[screen]\n{screen}\n[/screen]")
        parts.append(f"[command] {text}")
        if done:
            parts.append("[progress] already done: " + "; ".join(done)
                         + ". Emit only the remaining tool calls for the command, or nothing if it is finished.")
        return "\n".join(parts), by_ref

    async def _ask(self, content: str) -> tuple[list[dict[str, Any]], str, float]:
        t0 = time.perf_counter()
        resp = await self._client.post(f"{self.base_url}/chat/completions", json={
            "model": self.model,
            "messages": [{"role": "system", "content": windows_system_prompt()}, {"role": "user", "content": content}],
            "tools": windows_tools(),
            "tool_choice": "auto",
            "temperature": 0.0,
            "max_tokens": 320,
            "cache_prompt": True,
            "chat_template_kwargs": {"enable_thinking": False},
        })
        resp.raise_for_status()
        msg = resp.json()["choices"][0]["message"]
        calls = []
        for call in msg.get("tool_calls") or []:
            fn = call.get("function") or {}
            raw_args = fn.get("arguments") or {}
            if isinstance(raw_args, str):
                try:
                    raw_args = json.loads(raw_args or "{}")
                except json.JSONDecodeError:
                    raw_args = {}
            calls.append({"name": str(fn.get("name") or ""), "arguments": raw_args if isinstance(raw_args, dict) else {}})
        text = str(msg.get("content") or "")
        if not calls:
            calls = parse_text_tool_calls(text)
        return calls[:MAX_TOOL_CALLS], re.sub(r"<tool_call>.*?</tool_call>", "", text, flags=re.S).strip(), (time.perf_counter() - t0) * 1000.0

    async def _text_turn(self, text: str, result: BipTurnResult) -> None:
        turn_id = uuid.uuid4().hex[:8]
        result.turn_id, result.transcript = turn_id, text
        done: list[str] = []
        seen: set[str] = set()
        llm_ms = 0.0
        step_no = 0
        for round_no in range(MAX_ROUNDS):
            dump = await self._capture()
            content, by_ref = self._user_content(text, dump, done)
            quick = quick_route(text) if round_no == 0 else None
            if quick is not None:
                calls, reply = quick, ""
            else:
                calls, reply, ms = await self._ask(content)
                llm_ms += ms
            calls = [c for c in calls if c["name"] not in _ANSWER_ONLY or round_no > 0]
            # Never run the same call twice in one turn (a second look must add steps, not repeat them).
            fresh = []
            for call in calls:
                if round_no > 0 and call["name"] in _APP_CHANGING:
                    continue  # the second look acts inside the window the first round opened
                key = f'{call["name"]}:{json.dumps(call["arguments"], sort_keys=True).lower()}'
                if key not in seen:
                    seen.add(key)
                    fresh.append(call)
            calls = fresh
            if not calls:
                if reply and round_no == 0:
                    result.spoken.append(reply)
                break
            app = (dump.get("app") or {}).get("name") or ""
            title = str((dump.get("window") or {}).get("title") or "")
            changed_app = False
            for call in calls:
                tool, args = call["name"], call["arguments"]
                if tool in _ANSWER_ONLY:
                    continue
                step_no += 1
                element = by_ref.get(str(args.get("ref") or ""))
                verdict = self._check(tool, args, app, title, by_ref, text)
                if verdict == "confirm":
                    action_id = uuid.uuid4().hex[:10]
                    self._pending[action_id] = {"tool": tool, "args": args, "element": element}
                    result.confirm = {"type": "confirm_request", "action_id": action_id, "tool": tool,
                                      "summary": _summary(tool, args, element), "target_rect": _rect(element)}
                    result.steps.append(BipToolStep(tool, args, "pending_confirmation", "needs your yes", 0.0, _rect(element)))
                    return
                if verdict != "ok":
                    result.steps.append(BipToolStep(tool, args, "denied", verdict, 0.0, _rect(element)))
                    result.spoken.append(f"I didn't do that: {verdict}.")
                    continue
                t0 = time.perf_counter()
                out = await asyncio.to_thread(execute_windows_tool, tool, args, element=element)
                status = "ok" if out.get("ok") else ("denied" if out.get("blocked") else "error")
                result.steps.append(BipToolStep(tool, args, status, str(out.get("detail") or ""),
                                                round((time.perf_counter() - t0) * 1000.0, 2), out.get("target_rect")))
                if status != "ok":
                    result.spoken.append(str(out.get("detail") or "That step didn't work."))
                    break
                done.append(f"{tool}({json.dumps(args, ensure_ascii=False)})")
                changed_app = changed_app or tool in _APP_CHANGING
            # A second look only when the first round moved to another app and the command asked for more.
            if quick is not None or not (changed_app and re.search(r"\b(and|then|und|dann)\b", text, re.I)) \
                    or any(s.status != "ok" for s in result.steps):
                break
            await asyncio.sleep(1.4)
        result.latency = {"model": self.model_label, "llm_ms": round(llm_ms, 1), "steps": step_no}

    def _check(self, tool: str, args: dict[str, Any], app: str, title: str,
               by_ref: dict[str, dict[str, Any]], utterance: str) -> str:
        """'ok', 'confirm', or the firewall's reason for blocking."""
        if self.firewall is None:
            return "my safety check isn't loaded"
        from core.security import ScreenElement

        elements = [ScreenElement(ref=r, role=e["bip_role"], title=str(e.get("title") or "")) for r, e in by_ref.items()]
        validation, decision = self.firewall.check_tool_call(
            tool, args, active_app=app, window_title=title, screen_elements=elements,
            enforce_snapshot_refs=tool in {"click", "type_text"}, utterance=utterance)
        tier = str(getattr(getattr(decision, "tier", None), "value", getattr(decision, "tier", "")))
        if not getattr(validation, "ok", False):
            return str(getattr(validation, "reason", "") or "the call didn't validate")
        if tier.upper().startswith("BLOCK"):
            return str(getattr(decision, "reason", "") or "blocked")
        if getattr(decision, "requires_confirmation", False):
            return "confirm"
        return "ok"

    async def _confirm_reply(self, action_id: str, approved: bool, result: BipTurnResult) -> None:
        pending = self._pending.pop(action_id, None)
        if pending is None or not approved:
            return
        out = await asyncio.to_thread(execute_windows_tool, pending["tool"], pending["args"],
                                      element=pending["element"], confirmed=True)
        result.steps.append(BipToolStep(pending["tool"], pending["args"], "ok" if out.get("ok") else "error",
                                        str(out.get("detail") or ""), 0.0, out.get("target_rect")))


def _summary(tool: str, args: dict[str, Any], element: dict[str, Any] | None) -> str:
    if tool == "click" and element:
        return f"Click {element.get('title') or 'that'}"
    if tool == "quit_app":
        return f"Quit {args.get('app')}"
    if tool == "type_text":
        return f"Type '{str(args.get('text'))[:40]}'"
    return f"Run {tool}"


class WindowsNativeClient:
    """`NativeToolClient` stand-in for `SystemControl` on Windows (Wi-Fi, Bluetooth, dark mode, volume, timers)."""

    def available(self) -> bool:
        return True

    async def execute(self, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        out = await asyncio.to_thread(execute_windows_tool, tool, dict(args))
        return {"ok": bool(out.get("ok")), "error": None if out.get("ok") else out.get("detail"), "detail": out.get("detail")}


class WindowsStateReader:
    """`SystemStateReader` stand-in: dark mode from the registry, Wi-Fi/Bluetooth from WinRT radios."""

    async def read(self, setting: str) -> Any:
        if setting == "dark_mode":
            return await asyncio.to_thread(read_dark_mode)
        if setting in {"wifi", "bluetooth"}:
            return await asyncio.to_thread(radio, "WiFi" if setting == "wifi" else "Bluetooth")
        return None  # volume/mute are sent as keys; Windows gives no cheap read-back here


if __name__ == "__main__":  # quick manual probe: python engine/bip_windows.py "open notepad"
    sys.path.insert(0, str(BIP_ROOT))
    harness = WindowsBipHarness()
    print("available:", harness.available())
    res = asyncio.run(harness.exchange([{"type": "text_command", "text": " ".join(sys.argv[1:]) or "open notepad"}], 30))
    print(json.dumps({"ok": res.ok, "error": res.error, "steps": [s.__dict__ for s in res.steps],
                      "spoken": res.spoken, "confirm": res.confirm, "latency": res.latency}, indent=2, default=str))
