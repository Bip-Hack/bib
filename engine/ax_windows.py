"""Windows UI Automation backend serving the same contract as the macOS `plov-ax` helper.

`run_command(args)` accepts the exact `plov-ax` CLI arguments (`status`, `dump`,
`click`, `type`, `hotkey`, `scroll`) and returns `(exit_code, json_dict)` with the
same keys `ax_helper.swift` prints, so `server.run_ax_command` and
`AgentDesktopAdapter` need no other changes on Windows.

Capture is a bounded BFS (default 150 nodes) over the Control View of the
foreground window. Each expansion is one `FindAllBuildCache` call that returns all
children with their properties in a single cross-process round trip, the UIA
equivalent of batched `AXUIElementCopyMultipleAttributeValues`. Rects are physical
screen pixels (the process is made per-monitor DPI aware). Password fields are
labelled "Password" and their value is never read.

Defense in depth: destructive clicks, typed commands and hotkeys are refused here
unless `--confirmed` is passed, on top of the engine's own guard and 2FA gate.
"""

from __future__ import annotations

import asyncio
import ctypes
import re
import sys
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Protocol

# --- UIA control type ids -> macOS AX roles (the model contract speaks AX roles) ---
UIA_BUTTON = 50000
UIA_CHECKBOX = 50002
UIA_COMBOBOX = 50003
UIA_EDIT = 50004
UIA_HYPERLINK = 50005
UIA_IMAGE = 50006
UIA_LISTITEM = 50007
UIA_LIST = 50008
UIA_MENU = 50009
UIA_MENUBAR = 50010
UIA_MENUITEM = 50011
UIA_PROGRESSBAR = 50012
UIA_RADIOBUTTON = 50013
UIA_SCROLLBAR = 50014
UIA_SLIDER = 50015
UIA_SPINNER = 50016
UIA_TAB = 50018
UIA_TABITEM = 50019
UIA_TEXT = 50020
UIA_TOOLBAR = 50021
UIA_TOOLTIP = 50022
UIA_TREE = 50023
UIA_TREEITEM = 50024
UIA_GROUP = 50026
UIA_THUMB = 50027
UIA_DATAITEM = 50029
UIA_DOCUMENT = 50030
UIA_SPLITBUTTON = 50031
UIA_WINDOW = 50032
UIA_PANE = 50033
UIA_HEADERITEM = 50035
UIA_TITLEBAR = 50037
UIA_SEPARATOR = 50038

CONTROL_TYPE_TO_AX: dict[int, str] = {
    UIA_BUTTON: "AXButton",
    UIA_CHECKBOX: "AXCheckBox",
    UIA_COMBOBOX: "AXComboBox",
    UIA_EDIT: "AXTextField",
    UIA_HYPERLINK: "AXLink",
    UIA_IMAGE: "AXImage",
    UIA_LISTITEM: "AXRow",
    UIA_LIST: "AXList",
    UIA_MENU: "AXMenu",
    UIA_MENUBAR: "AXMenuBar",
    UIA_MENUITEM: "AXMenuItem",
    UIA_RADIOBUTTON: "AXRadioButton",
    UIA_SLIDER: "AXSlider",
    UIA_SPINNER: "AXIncrementor",
    UIA_TAB: "AXTabGroup",
    UIA_TABITEM: "AXTab",
    UIA_TEXT: "AXStaticText",
    UIA_TOOLBAR: "AXToolbar",
    UIA_TREE: "AXOutline",
    UIA_TREEITEM: "AXRow",
    UIA_DATAITEM: "AXRow",
    UIA_DOCUMENT: "AXWebArea",
    UIA_SPLITBUTTON: "AXMenuButton",
    UIA_WINDOW: "AXWindow",
    UIA_HEADERITEM: "AXButton",
}

# Same emitted role sets as ax_helper.swift.
INTERACTIVE_ROLES = {
    "AXButton", "AXLink", "AXTextField", "AXTextArea", "AXSearchField",
    "AXCheckBox", "AXRadioButton", "AXPopUpButton", "AXMenuButton",
    "AXMenuItem", "AXMenuBarItem", "AXTab", "AXComboBox", "AXSlider",
    "AXDisclosureTriangle", "AXIncrementor", "AXSegmentedControl",
    "AXColorWell", "AXRow", "AXCell", "AXRadioGroup", "AXToolbarButton",
    "AXDockItem", "AXSecureTextField",
}
CONTEXTUAL_ROLES = {"AXStaticText", "AXHeading", "AXImage", "AXTabGroup"}
_UNLABELLED_OK = {"AXTextField", "AXTextArea", "AXSearchField", "AXSlider", "AXSecureTextField"}

# Leaf controls: their children are only text/glyph parts, so skipping them keeps
# the node budget for the rest of the window (Chrome/Electron stay fast).
_NO_EXPAND = {
    UIA_BUTTON, UIA_HYPERLINK, UIA_EDIT, UIA_CHECKBOX, UIA_RADIOBUTTON,
    UIA_LISTITEM, UIA_DATAITEM, UIA_TEXT, UIA_IMAGE, UIA_SLIDER, UIA_SPINNER,
    UIA_SCROLLBAR, UIA_THUMB, UIA_HEADERITEM, UIA_PROGRESSBAR, UIA_SEPARATOR,
    UIA_TOOLTIP, UIA_TITLEBAR, UIA_MENUITEM, UIA_COMBOBOX,
}

# Mirrors ax_helper.swift / agent_desktop.py so the native layer refuses the same things.
DESTRUCTIVE_KEYWORDS: tuple[str, ...] = (
    "delete", "remove", "erase", "trash", "empty trash", "format",
    "reset", "destroy", "wipe", "uninstall", "revoke", "purge",
    "send", "pay", "buy", "purchase", "checkout", "transfer",
    "wire", "confirm payment", "place order", "submit order",
    "publish", "merge", "force push", "shut down", "shutdown",
    "restart", "log out", "sign out", "quit", "kill", "terminate",
    "drop table", "rm -rf", "löschen", "entfernen", "bezahlen", "kaufen", "senden",
    "recycle bin",
)
DESTRUCTIVE_HOTKEYS = {
    "cmd+q", "command+q", "cmd+backspace", "command+backspace",
    "cmd+shift+backspace", "command+shift+backspace", "cmd+option+esc", "command+option+esc",
    # Windows equivalents: close app, delete / permanently delete in Explorer.
    "alt+f4", "delete", "del", "shift+delete", "shift+del", "ctrl+d", "ctrl+shift+delete",
}
DANGEROUS_TYPED = ("rm -rf", "sudo ", "mkfs", "dd if=", "shutdown", "drop table", "delete from",
                   "format c:", "rd /s", "rmdir /s", "del /f", "remove-item")

# Our own shell windows must never be captured as "the user's app".
SHELL_WINDOW_TITLES = {"Bib", "Bib Overlay"}
_SKIP_WINDOW_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"}

_FRIENDLY_APP_NAMES = {
    "explorer.exe": "File Explorer",
    "chrome.exe": "Google Chrome",
    "msedge.exe": "Microsoft Edge",
    "firefox.exe": "Firefox",
    "code.exe": "Visual Studio Code",
    "notepad.exe": "Notepad",
    "winword.exe": "Microsoft Word",
    "excel.exe": "Microsoft Excel",
    "powerpnt.exe": "Microsoft PowerPoint",
    "outlook.exe": "Outlook",
    "slack.exe": "Slack",
    "discord.exe": "Discord",
    "spotify.exe": "Spotify",
    "systemsettings.exe": "Settings",
    "windowsterminal.exe": "Terminal",
    "brave.exe": "Brave Browser",
}


def find_destructive_match(text: str | None) -> str | None:
    normalized = (text or "").lower().strip()
    if not normalized:
        return None
    for keyword in DESTRUCTIVE_KEYWORDS:
        if re.search(r"(^|[^a-z0-9])" + re.escape(keyword) + r"($|[^a-z0-9])", normalized):
            return keyword
    return None


def clean_label(raw: str, max_len: int = 120) -> str:
    single = re.sub(r"\s+", " ", (raw or "").replace("\n", " ").replace("\t", " ")).strip()
    return single if len(single) <= max_len else single[: max_len - 1] + "…"


# ---------------------------------------------------------------------------
# Pure tree -> elements mapping (unit-tested with fake nodes, no COM needed)
# ---------------------------------------------------------------------------


class UiaNode(Protocol):
    """What the BFS reads from a UIA element (cached properties + lazy children)."""

    control_type: int
    name: str
    rect: tuple[int, int, int, int]  # left, top, right, bottom in physical pixels
    enabled: bool
    is_password: bool
    offscreen: bool
    automation_id: str
    help_text: str

    def children(self) -> list["UiaNode"]: ...

    def value(self) -> str: ...


def ax_role_for(node: UiaNode) -> str:
    if node.control_type == UIA_EDIT and node.is_password:
        return "AXSecureTextField"
    return CONTROL_TYPE_TO_AX.get(node.control_type, "AXGroup")


def collect_elements(
    root: UiaNode, *, max_nodes: int = 150, max_elements: int = 60
) -> tuple[list[dict[str, Any]], int]:
    """Bounded BFS producing plov-ax style elements: id, role, title, x, y, w, h, enabled."""
    queue: deque[UiaNode] = deque([root])
    visited = 0
    collected: list[dict[str, Any]] = []
    seen: set[str] = set()
    queued = 1
    try:
        clip = root.rect
    except Exception:
        return [], 0

    def _visible(child: UiaNode) -> bool:
        # Checked before queueing (properties are already cached), so hundreds of
        # scrolled-away list rows never crowd out the navigation pane or toolbar.
        try:
            if child.offscreen:
                return False
            left, top, right, bottom = child.rect
        except Exception:
            return False
        if right <= left or bottom <= top:
            return True  # zero-size containers (XAML tree roots) can still hold visible children
        return not (right <= clip[0] or left >= clip[2] or bottom <= clip[1] or top >= clip[3])

    while queue and visited < max_nodes and len(collected) < max_elements:
        node = queue.popleft()
        visited += 1
        try:
            control_type = node.control_type
            left, top, right, bottom = node.rect
        except Exception:
            continue  # element vanished mid-capture

        if control_type not in _NO_EXPAND and queued < max_nodes * 3:
            try:
                for child in node.children():
                    if not _visible(child):
                        continue
                    queue.append(child)
                    queued += 1
                    if queued >= max_nodes * 3:
                        break
            except Exception:
                pass

        if visited == 1 and control_type == UIA_WINDOW:
            continue
        width, height = right - left, bottom - top
        if width < 4 or height < 4 or width > 10000 or height > 10000:
            continue

        role = ax_role_for(node)
        is_interactive = role in INTERACTIVE_ROLES
        if not is_interactive and role not in CONTEXTUAL_ROLES:
            continue

        if role == "AXSecureTextField":
            raw_label = node.name or "Password"  # value is never read
        else:
            raw_label = node.name or node.help_text or ""
            if not raw_label and control_type == UIA_EDIT:
                raw_label = node.value()
            raw_label = raw_label or node.automation_id
        label = clean_label(raw_label)

        enabled = bool(node.enabled)
        if not enabled and not label:
            continue
        if not is_interactive and not label:
            continue
        if is_interactive and not label and role not in _UNLABELLED_OK:
            continue

        dedup_key = f"{role}|{label}|{left}|{top}|{width}|{height}"
        if dedup_key in seen:
            continue
        seen.add(dedup_key)
        collected.append(
            {
                "id": len(collected) + 1,
                "role": role,
                "title": label or role,
                "x": int(left),
                "y": int(top),
                "w": int(width),
                "h": int(height),
                "enabled": enabled,
            }
        )
    return collected, visited


# ---------------------------------------------------------------------------
# Win32 helpers (only touched on Windows)
# ---------------------------------------------------------------------------

if sys.platform == "win32":
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.GetWindow.restype = wintypes.HWND
    _user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    _user32.GetTopWindow.restype = wintypes.HWND
    _user32.GetTopWindow.argtypes = [wintypes.HWND]
    _user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _user32.IsWindowVisible.argtypes = [wintypes.HWND]
    _user32.IsIconic.argtypes = [wintypes.HWND]
    _user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    _user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.GetAncestor.restype = wintypes.HWND
    _user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    _user32.VkKeyScanW.restype = ctypes.c_short
    try:
        # Physical-pixel rects everywhere; the overlay divides by devicePixelRatio.
        _user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        pass

    class _KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class _MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class _INPUTUNION(ctypes.Union):
        _fields_ = [("ki", _KEYBDINPUT), ("mi", _MOUSEINPUT)]

    class _INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]

GW_HWNDNEXT = 2
GA_ROOT = 2
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


def _window_text(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(512)
    _user32.GetWindowTextW(hwnd, buf, 512)
    return buf.value


def _window_class(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    _user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def _window_pid(hwnd: int) -> int:
    pid = wintypes.DWORD(0)
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


def _window_rect(hwnd: int) -> tuple[int, int, int, int]:
    rect = wintypes.RECT()
    _user32.GetWindowRect(hwnd, ctypes.byref(rect))
    return rect.left, rect.top, rect.right, rect.bottom


def _process_exe(pid: int) -> str:
    handle = _kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(1024)
        buf = ctypes.create_unicode_buffer(1024)
        if _kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return buf.value
        return ""
    finally:
        _kernel32.CloseHandle(handle)


def _app_info(hwnd: int) -> dict[str, Any]:
    pid = _window_pid(hwnd)
    exe_path = _process_exe(pid)
    exe_name = Path(exe_path).name if exe_path else ""
    friendly = _FRIENDLY_APP_NAMES.get(exe_name.lower()) or (Path(exe_name).stem or "Unknown")
    return {"name": friendly, "bundle_id": exe_name, "pid": pid}


def _is_capturable_window(hwnd: int, pid_filter: int | None = None) -> bool:
    if not hwnd or not _user32.IsWindowVisible(hwnd) or _user32.IsIconic(hwnd):
        return False
    if _user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TOOLWINDOW:
        return False
    if _window_class(hwnd) in _SKIP_WINDOW_CLASSES:
        return False
    title = _window_text(hwnd)
    if not title or title in SHELL_WINDOW_TITLES:
        return False
    if pid_filter is not None and _window_pid(hwnd) != pid_filter:
        return False
    left, top, right, bottom = _window_rect(hwnd)
    return right - left >= 80 and bottom - top >= 80


def resolve_target_window(pid: int | None = None) -> int | None:
    """Foreground window (skipping Bib's own windows), or the top window of `pid`."""
    fg = _user32.GetForegroundWindow()
    if fg:
        fg = _user32.GetAncestor(fg, GA_ROOT) or fg
    if fg and _is_capturable_window(fg, pid):
        return int(fg)
    # Walk z-order from the top for the next eligible window.
    hwnd = _user32.GetTopWindow(None)
    while hwnd:
        if _is_capturable_window(hwnd, pid):
            return int(hwnd)
        hwnd = _user32.GetWindow(hwnd, GW_HWNDNEXT)
    return None


# ---------------------------------------------------------------------------
# COM / UIA access (one dedicated MTA worker thread for captures)
# ---------------------------------------------------------------------------

UIA_PROPS = {
    "control_type": 30003,
    "name": 30005,
    "rect": 30001,
    "enabled": 30010,
    "is_password": 30019,
    "offscreen": 30022,
    "automation_id": 30011,
    "help_text": 30013,
}
UIA_VALUE_VALUE = 30045
UIA_INVOKE = 10000
UIA_SELECTION_ITEM = 10010
UIA_TOGGLE = 10015
UIA_EXPAND_COLLAPSE = 10005
TREE_SCOPE_CHILDREN = 2

_thread_state = threading.local()
_last_target_hwnd: int | None = None  # window of the latest capture, for type/hotkey


def _uia() -> Any:
    """Per-thread IUIAutomation + cache request (COM objects are apartment bound)."""
    state = getattr(_thread_state, "uia", None)
    if state is not None:
        return state
    import comtypes
    import comtypes.client

    try:
        comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
    except OSError:
        pass  # already initialised on this thread
    core = comtypes.client.GetModule("UIAutomationCore.dll")
    automation = comtypes.client.CreateObject(
        "{ff48dba4-60ef-4201-aa87-54103eef594e}", interface=core.IUIAutomation
    )
    cache = automation.CreateCacheRequest()
    for prop_id in UIA_PROPS.values():
        cache.AddProperty(prop_id)
    state = (automation, cache, core)
    _thread_state.uia = state
    return state


class _ComNode:
    """UiaNode over a cached IUIAutomationElement."""

    __slots__ = ("_el", "_automation", "_cache")

    def __init__(self, element: Any, automation: Any, cache: Any) -> None:
        self._el = element
        self._automation = automation
        self._cache = cache

    @property
    def control_type(self) -> int:
        return int(self._el.CachedControlType)

    @property
    def name(self) -> str:
        return self._el.CachedName or ""

    @property
    def rect(self) -> tuple[int, int, int, int]:
        r = self._el.CachedBoundingRectangle
        return int(r.left), int(r.top), int(r.right), int(r.bottom)

    @property
    def enabled(self) -> bool:
        return bool(self._el.CachedIsEnabled)

    @property
    def is_password(self) -> bool:
        return bool(self._el.CachedIsPassword)

    @property
    def offscreen(self) -> bool:
        return bool(self._el.CachedIsOffscreen)

    @property
    def automation_id(self) -> str:
        return self._el.CachedAutomationId or ""

    @property
    def help_text(self) -> str:
        return self._el.CachedHelpText or ""

    def value(self) -> str:
        if self.is_password:
            return ""
        try:
            raw = self._el.GetCurrentPropertyValue(UIA_VALUE_VALUE)
            return raw if isinstance(raw, str) else ""
        except Exception:
            return ""

    def children(self) -> list["_ComNode"]:
        arr = self._el.FindAllBuildCache(
            TREE_SCOPE_CHILDREN, self._automation.ControlViewCondition, self._cache
        )
        if arr is None:
            return []
        return [_ComNode(arr.GetElement(i), self._automation, self._cache) for i in range(arr.Length)]


def _dump_sync(max_nodes: int, max_elements: int, pid: int | None) -> dict[str, Any]:
    t0 = time.perf_counter()

    def _ms() -> float:
        return round((time.perf_counter() - t0) * 1000.0, 2)

    hwnd = resolve_target_window(pid)
    if not hwnd:
        return {"ok": False, "trusted": True, "capture_ms": _ms(), "nodes_visited": 0,
                "app": None, "window": None, "elements": [], "error": "No foreground window found."}

    global _last_target_hwnd
    _last_target_hwnd = hwnd
    automation, cache, _core = _uia()
    root_el = automation.ElementFromHandleBuildCache(hwnd, cache)
    root = _ComNode(root_el, automation, cache)
    app = _app_info(hwnd)
    left, top, right, bottom = root.rect
    window = {
        "title": clean_label(root.name or _window_text(hwnd) or app["name"], 100),
        "x": left, "y": top, "w": right - left, "h": bottom - top,
    }
    elements, visited = collect_elements(root, max_nodes=max_nodes, max_elements=max_elements)
    return {"ok": True, "trusted": True, "capture_ms": _ms(), "nodes_visited": visited,
            "app": app, "window": window, "elements": elements, "error": None}


def _status_sync() -> dict[str, Any]:
    hwnd = resolve_target_window(None)
    return {"ok": True, "trusted": True, "app": _app_info(hwnd) if hwnd else None}


# ---------------------------------------------------------------------------
# Actions: UIA patterns first, SendInput fallback
# ---------------------------------------------------------------------------

MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP = 0x0002, 0x0004
MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP = 0x0008, 0x0010
MOUSEEVENTF_WHEEL, MOUSEEVENTF_HWHEEL = 0x0800, 0x01000
KEYEVENTF_KEYUP, KEYEVENTF_UNICODE = 0x0002, 0x0004
INPUT_KEYBOARD = 1

_VK = {
    "return": 0x0D, "enter": 0x0D, "tab": 0x09, "space": 0x20, "backspace": 0x08,
    "delete": 0x2E, "del": 0x2E, "esc": 0x1B, "escape": 0x1B, "left": 0x25, "up": 0x26,
    "right": 0x27, "down": 0x28, "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22,
    **{f"f{i}": 0x6F + i for i in range(1, 13)},
}
# The model was trained on macOS combos; map them to their Windows meaning.
_MODIFIERS = {
    "cmd": 0x11, "command": 0x11, "meta": 0x11, "ctrl": 0x11, "control": 0x11,
    "shift": 0x10, "alt": 0x12, "opt": 0x12, "option": 0x12,
    "win": 0x5B, "windows": 0x5B, "super": 0x5B,
}
_MODIFIER_NAMES = {0x11: "ctrl", 0x10: "shift", 0x12: "alt", 0x5B: "win"}
_KEY_ALIASES = {"del": "delete", "esc": "escape", "return": "enter"}


def parse_chord(combo: str) -> tuple[frozenset[int], int] | None:
    """(modifier VKs, key VK) for a chord, or None for unknown parts / more than one key."""
    modifiers: set[int] = set()
    key_vk: int | None = None
    for part in combo.lower().replace(" ", "").split("+"):
        if part in _MODIFIERS:
            modifiers.add(_MODIFIERS[part])
            continue
        if part in _VK:
            vk = _VK[part]
        elif len(part) == 1 and sys.platform == "win32":
            scan = _user32.VkKeyScanW(ord(part))
            vk = scan & 0xFF if scan != -1 else None
        elif len(part) == 1 and part.isalnum():
            vk = ord(part.upper())
        else:
            vk = None
        if vk is None or key_vk is not None:
            return None
        key_vk = vk
    return (frozenset(modifiers), key_vk) if key_vk is not None else None


def canonical_combo(combo: str) -> str:
    """One spelling per key chord (aliases resolved, modifiers sorted) so the denylist
    cannot be dodged with "option+f4", "f4+alt" or "Del+Shift"."""
    parts = [part for part in combo.lower().replace(" ", "").split("+") if part]
    modifiers = sorted({_MODIFIER_NAMES[_MODIFIERS[part]] for part in parts if part in _MODIFIERS})
    keys = [_KEY_ALIASES.get(part, part) for part in parts if part not in _MODIFIERS]
    return "+".join(modifiers + keys)


_DESTRUCTIVE_CANONICAL = {canonical_combo(combo) for combo in DESTRUCTIVE_HOTKEYS}
_DESTRUCTIVE_CHORDS = {chord for chord in map(parse_chord, DESTRUCTIVE_HOTKEYS) if chord}


def _flags(args: list[str], start: int, valued: dict[str, int]) -> tuple[set[str], dict[str, list[str]], list[str]]:
    """Positional argv parse: values of `valued` flags are consumed, so a label or text that
    happens to read "--confirmed" can never act as the confirmation flag."""
    flags: set[str] = set()
    values: dict[str, list[str]] = {}
    rest: list[str] = []
    idx = start
    while idx < len(args):
        arg = args[idx]
        if arg in valued and idx + valued[arg] < len(args):
            values[arg] = args[idx + 1: idx + 1 + valued[arg]]
            idx += 1 + valued[arg]
        elif arg.startswith("--"):
            flags.add(arg)
            idx += 1
        else:
            rest.append(arg)
            idx += 1
    return flags, values, rest


def _action_out(action: str, ok: bool, *, blocked: bool = False, reason: str | None = None,
                matched_label: str | None = None, x: float | None = None, y: float | None = None,
                detail: str | None = None, t0: float, delivery: str | None = None) -> dict[str, Any]:
    return {"ok": ok, "action": action, "blocked": blocked, "reason": reason,
            "matched_label": matched_label, "x": x, "y": y, "detail": detail,
            "duration_ms": round((time.perf_counter() - t0) * 1000.0, 2), "delivery": delivery}


def _element_at(x: float, y: float) -> Any | None:
    automation, _cache, core = _uia()
    try:
        return automation.ElementFromPoint(core.tagPOINT(int(x), int(y)))
    except Exception:
        return None


def _hit_test_label(x: float, y: float) -> str | None:
    element = _element_at(x, y)
    if element is None:
        return None
    labels: list[str] = []
    try:
        labels += [element.CurrentName or "", element.CurrentAutomationId or ""]
        automation, _cache, _core = _uia()
        parent = automation.ControlViewWalker.GetParentElement(element)
        if parent is not None:
            labels.append(parent.CurrentName or "")
    except Exception:
        pass
    joined = " ".join(s for s in labels if s)
    return joined or None


def _try_pattern_click(x: float, y: float, double: bool, confirmed: bool) -> tuple[str | None, str | None]:
    """Invoke/select/toggle the element at (x, y) or one of its 2 ancestors.

    Each candidate is checked against the destructive list right before it would be
    invoked, so an ancestor the hit-test did not see can never be pressed unconfirmed."""
    element = _element_at(x, y)
    if element is None:
        return None, None
    automation, _cache, core = _uia()
    for _ in range(3):
        try:
            label = element.CurrentName or None
            if not confirmed:
                names = f"{label or ''} {element.CurrentAutomationId or ''}"
                if find_destructive_match(names):
                    return "blocked", clean_label(names, 60)
            control_type = int(element.CurrentControlType)
            single_select = (not double) and control_type in (UIA_LISTITEM, UIA_TREEITEM, UIA_TABITEM, UIA_DATAITEM)
            if single_select:
                pattern = element.GetCurrentPattern(UIA_SELECTION_ITEM)
                if pattern:
                    pattern.QueryInterface(core.IUIAutomationSelectionItemPattern).Select()
                    return "uia_select", label
            pattern = element.GetCurrentPattern(UIA_INVOKE)
            if pattern:
                pattern.QueryInterface(core.IUIAutomationInvokePattern).Invoke()
                return "uia_invoke", label
            if not double:
                pattern = element.GetCurrentPattern(UIA_TOGGLE)
                if pattern:
                    pattern.QueryInterface(core.IUIAutomationTogglePattern).Toggle()
                    return "uia_toggle", label
                pattern = element.GetCurrentPattern(UIA_EXPAND_COLLAPSE)
                if pattern:
                    pattern.QueryInterface(core.IUIAutomationExpandCollapsePattern).Expand()
                    return "uia_expand", label
            element = automation.ControlViewWalker.GetParentElement(element)
            if element is None:
                break
        except Exception:
            break
    return None, None


def _click(args: list[str]) -> dict[str, Any]:
    t0 = time.perf_counter()
    x, y = float(args[1]), float(args[2])
    flags, values, _rest = _flags(args, 3, {"--label": 1, "--pid": 1})
    double, right = "--double" in flags, "--right" in flags
    confirmed = "--confirmed" in flags
    label_hint = (values.get("--label") or [None])[0]
    action = "right_click" if right else ("double_click" if double else "click")

    if not confirmed:
        if label_hint and (kw := find_destructive_match(label_hint)):
            return _action_out(action, False, blocked=True, reason="destructive_action_requires_confirmation",
                               matched_label=f"{kw} (hint: {label_hint})", x=x, y=y, t0=t0,
                               detail="Pass --confirmed to execute destructive click.")
        live = _hit_test_label(x, y)
        if live and (kw := find_destructive_match(live)):
            return _action_out(action, False, blocked=True, reason="destructive_action_requires_confirmation",
                               matched_label=f"{kw} (uia: {clean_label(live, 60)})", x=x, y=y, t0=t0,
                               detail="Hit-test detected destructive UI element. Pass --confirmed to proceed.")

    if not right and "--cgevent-only" not in flags:
        delivery, label = _try_pattern_click(x, y, double, confirmed)
        if delivery == "blocked":
            return _action_out(action, False, blocked=True, reason="destructive_action_requires_confirmation",
                               matched_label=f"{find_destructive_match(label)} (uia: {label})", x=x, y=y, t0=t0,
                               detail="Pattern target is destructive. Pass --confirmed to proceed.")
        if delivery:
            return _action_out(action, True, matched_label=label or label_hint, x=x, y=y, t0=t0,
                               detail=f"Performed {delivery} at ({int(x)}, {int(y)})", delivery=delivery)

    _user32.SetCursorPos(int(x), int(y))
    time.sleep(0.015)
    down, up = (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP) if right else (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP)
    for click_num in range(2 if double else 1):
        _user32.mouse_event(down, 0, 0, 0, 0)
        time.sleep(0.012)
        _user32.mouse_event(up, 0, 0, 0, 0)
        if double and click_num == 0:
            time.sleep(0.03)
    return _action_out(action, True, matched_label=label_hint, x=x, y=y, t0=t0,
                       detail=f"Sent mouse click at ({int(x)}, {int(y)})", delivery="sendinput")


def _ensure_target_foreground() -> None:
    """Keys must reach the captured app, not Bib's panel (e.g. after typing a 2FA code)."""
    fg = _user32.GetForegroundWindow()
    root = _user32.GetAncestor(fg, GA_ROOT) if fg else None
    if _last_target_hwnd and (not root or _window_text(root) in SHELL_WINDOW_TITLES):
        _user32.keybd_event(0x12, 0, 0, 0)  # Alt tap lets a background process take the foreground
        _user32.keybd_event(0x12, 0, KEYEVENTF_KEYUP, 0)
        _user32.SetForegroundWindow(_last_target_hwnd)
        time.sleep(0.05)


def _send_unicode(text: str) -> None:
    for ch in text:
        if ch == "\n":
            _user32.keybd_event(0x0D, 0, 0, 0)
            _user32.keybd_event(0x0D, 0, KEYEVENTF_KEYUP, 0)
            continue
        for unit in (ch.encode("utf-16-le")[i:i + 2] for i in range(0, len(ch.encode("utf-16-le")), 2)):
            code = int.from_bytes(unit, "little")
            events = (_INPUT * 2)()
            for idx, flags in enumerate((KEYEVENTF_UNICODE, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)):
                events[idx].type = INPUT_KEYBOARD
                events[idx].u.ki = _KEYBDINPUT(0, code, flags, 0, 0)
            _user32.SendInput(2, events, ctypes.sizeof(_INPUT))
        time.sleep(0.004)


def parse_type_args(args: list[str]) -> tuple[str, tuple[float, float] | None, bool, bool]:
    """Same flags as `plov-ax type`: <text> [--focus <x> <y>] [--pid <pid>] [--replace] [--confirmed].

    The engine always passes the text as args[1], so that slot is never read as a flag."""
    text = args[1] if len(args) > 1 else ""
    flags, values, rest = _flags(args, 2, {"--focus": 2, "--pid": 1})
    focus: tuple[float, float] | None = None
    try:
        if "--focus" in values:
            focus = (float(values["--focus"][0]), float(values["--focus"][1]))
    except ValueError:
        focus = None
    return " ".join([text, *rest]), focus, "--replace" in flags, "--confirmed" in flags


def _focus_at(x: float, y: float) -> str | None:
    """Put the caret in the field at (x, y): UIA SetFocus, else a real click."""
    element = _element_at(x, y)
    try:
        if element is not None:
            element.SetFocus()
            return element.CurrentName or None
    except Exception:
        pass
    _user32.SetCursorPos(int(x), int(y))
    _user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
    time.sleep(0.012)
    _user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
    return None


def _type(args: list[str]) -> dict[str, Any]:
    t0 = time.perf_counter()
    text, focus, replace, confirmed = parse_type_args(args)
    if not confirmed:
        lower = text.lower()
        hit = next((d for d in DANGEROUS_TYPED if d in lower), None)
        if hit:
            return _action_out("type", False, blocked=True, reason="destructive_text_requires_confirmation",
                               matched_label=hit, t0=t0,
                               detail="Pass --confirmed to type potentially destructive command.")
    _ensure_target_foreground()
    focused_label = None
    if focus is not None:
        focused_label = _focus_at(*focus)
        time.sleep(0.06)
        if replace:  # select the old text so the new text replaces it (address/search bars)
            _user32.keybd_event(0x11, 0, 0, 0)
            _user32.keybd_event(0x41, 0, 0, 0)
            _user32.keybd_event(0x41, 0, KEYEVENTF_KEYUP, 0)
            _user32.keybd_event(0x11, 0, KEYEVENTF_KEYUP, 0)
            time.sleep(0.04)
    _send_unicode(text)
    return _action_out("type", True, matched_label=focused_label, t0=t0, detail=f"Typed {len(text)} characters")


def _hotkey(args: list[str]) -> dict[str, Any]:
    t0 = time.perf_counter()
    combo = args[1]
    normalized = combo.lower().replace(" ", "")
    confirmed = "--confirmed" in _flags(args, 2, {})[0]
    chord = parse_chord(normalized)
    if chord is None:
        return _action_out("hotkey", False, reason=f"unknown_key_{combo}", t0=t0)
    # Extra modifiers do not make a destructive chord safe (Ctrl+Alt+F4 still holds Alt+F4).
    dangerous = any(chord[1] == key and chord[0] >= mods for mods, key in _DESTRUCTIVE_CHORDS)
    if not confirmed and (dangerous or canonical_combo(normalized) in _DESTRUCTIVE_CANONICAL):
        return _action_out("hotkey", False, blocked=True, reason="destructive_hotkey_requires_confirmation",
                           matched_label=normalized, t0=t0,
                           detail=f"Pass --confirmed to send destructive hotkey {normalized}.")
    # Send exactly the chord that was checked.
    modifiers, key_vk = sorted(chord[0]), chord[1]
    _ensure_target_foreground()
    for vk in modifiers:
        _user32.keybd_event(vk, 0, 0, 0)
    _user32.keybd_event(key_vk, 0, 0, 0)
    time.sleep(0.012)
    _user32.keybd_event(key_vk, 0, KEYEVENTF_KEYUP, 0)
    for vk in reversed(modifiers):
        _user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)
    return _action_out("hotkey", True, t0=t0, detail=f"Sent hotkey {normalized}")


def _scroll(args: list[str]) -> dict[str, Any]:
    t0 = time.perf_counter()
    x, y, dy = float(args[1]), float(args[2]), int(args[3])
    dx = int(args[4]) if len(args) >= 5 else 0
    _user32.SetCursorPos(int(x), int(y))
    time.sleep(0.01)
    if dy:
        _user32.mouse_event(MOUSEEVENTF_WHEEL, 0, 0, ctypes.c_uint32(dy * 120).value, 0)
    if dx:
        _user32.mouse_event(MOUSEEVENTF_HWHEEL, 0, 0, ctypes.c_uint32(-dx * 120).value, 0)
    return _action_out("scroll", True, x=x, y=y, t0=t0, detail=f"Scrolled dy={dy} dx={dx}")


def _int_flag(args: list[str], flag: str, default: int | None, lo: int, hi: int) -> int | None:
    if flag in args:
        idx = args.index(flag)
        try:
            return max(lo, min(int(args[idx + 1]), hi))
        except (IndexError, ValueError):
            return default
    return default


def run_command_sync(args: list[str]) -> tuple[int, dict[str, Any]]:
    """Execute one plov-ax command synchronously on the calling thread."""
    command = args[0] if args else "dump"
    try:
        if command == "status":
            return 0, _status_sync()
        if command == "dump":
            out = _dump_sync(
                _int_flag(args, "--max-nodes", 150, 10, 500) or 150,
                _int_flag(args, "--max-elements", 60, 1, 200) or 60,
                _int_flag(args, "--pid", None, 0, 2**31 - 1) or None,
            )
            return (0 if out["ok"] else 1), out
        if command in {"click", "press"} and len(args) >= 3:
            out = _click(args)
        elif command == "type" and len(args) >= 2:
            out = _type(args)
        elif command == "hotkey" and len(args) >= 2:
            out = _hotkey(args)
        elif command == "scroll" and len(args) >= 4:
            out = _scroll(args)
        else:
            return 1, {"ok": False, "error": "Usage: plov-ax <dump|status|click|type|hotkey|scroll> [args...]"}
    except Exception as exc:
        return 1, {"ok": False, "error": f"windows-uia {command} failed: {exc}"}
    return (0 if out["ok"] else (2 if out["blocked"] else 1)), out


# Captures share one warm worker (its COM objects stay alive). Actions run on their
# own short-lived thread: a UIA Invoke that opens a modal dialog can block until the
# dialog closes, and that must never stall the next capture.
_capture_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="bib-uia")


def _run_in_action_thread(args: list[str]) -> "asyncio.Future[tuple[int, dict[str, Any]]]":
    loop = asyncio.get_running_loop()
    future: asyncio.Future[tuple[int, dict[str, Any]]] = loop.create_future()

    def _worker() -> None:
        result = run_command_sync(args)
        try:
            loop.call_soon_threadsafe(lambda: future.done() or future.set_result(result))
        except RuntimeError:
            pass  # loop already closed (timed out and shut down): nobody is waiting

    threading.Thread(target=_worker, name="bib-uia-action", daemon=True).start()
    return future


async def run_command(args: list[str], timeout_sec: float = 5.0) -> tuple[int, dict[str, Any]]:
    """Async plov-ax drop-in: same args, same `(exit_code, json)` result."""
    command = args[0] if args else "dump"
    if command in {"status", "dump"}:
        loop = asyncio.get_running_loop()
        pending: Any = loop.run_in_executor(_capture_pool, run_command_sync, args)
    else:
        pending = _run_in_action_thread(args)
    try:
        return await asyncio.wait_for(pending, timeout=timeout_sec)
    except asyncio.TimeoutError:
        return 124, {"ok": False, "error": "windows-uia timed out"}
