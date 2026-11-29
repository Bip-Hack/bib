"""Linux AT-SPI backend serving the same contract as the macOS `plov-ax` helper.

`run_command(args)` accepts the exact `plov-ax` CLI arguments (`status`, `dump`,
`click`, `type`, `hotkey`, `scroll`) and returns `(exit_code, json_dict)` with the
same keys `ax_helper.swift` (and `ax_windows.py`) print, so `server.run_ax_command`
and `AgentDesktopAdapter` need no other changes on Linux.

Capture is a bounded BFS (default 150 nodes) over the AT-SPI tree of the active
window (`gi.repository.Atspi`). AT-SPI has no batched multi-attribute call, so the
budget is enforced per node and per child list: children of containers that manage
their own descendants (Chromium/GTK tables, huge lists) are capped, and invisible or
off-window children are dropped before they are queued. Rects are screen pixels from
`Component.get_extents(SCREEN)`. Password fields (role PASSWORD_TEXT or the
`is-password` attribute) are labelled "Password" and their text is never read.

libatspi is not thread-safe and has no main loop here, so every AT-SPI call runs on one
worker thread, each capture clears the client-side cache of the target window first (no
stale names/states), and D-Bus calls time out after 2 s so one hung app cannot stall BIP.
On Wayland, toolkits that cannot know their global position report window-relative or
zero extents; the BFS then skips the window clip test instead of dropping the tree.

Actions use the Action interface (click/press/activate) and EditableText first, then
`xdotool` (X11) or `ydotool` (Wayland) for pointer and keyboard. Defense in depth:
destructive clicks, typed commands and hotkeys are refused here unless `--confirmed`
is passed, on top of the engine's own guard and 2FA gate.
"""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import subprocess
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Protocol

# --- AT-SPI role names (Atspi.Role.get_name, lower-case) -> macOS AX roles ---
ROLE_TO_AX: dict[str, str] = {
    "push button": "AXButton",
    "button": "AXButton",
    "toggle button": "AXCheckBox",
    "check box": "AXCheckBox",
    "check menu item": "AXMenuItem",
    "radio button": "AXRadioButton",
    "radio menu item": "AXMenuItem",
    "combo box": "AXComboBox",
    "text": "AXTextField",
    "entry": "AXTextField",
    "password text": "AXSecureTextField",
    "spin button": "AXIncrementor",
    "slider": "AXSlider",
    "link": "AXLink",
    "menu item": "AXMenuItem",
    "menu": "AXMenuButton",
    "menu button": "AXMenuButton",
    "search box": "AXSearchField",
    "menu bar": "AXMenuBar",
    "page tab": "AXTab",
    "page tab list": "AXTabGroup",
    "list item": "AXRow",
    "table row": "AXRow",
    "tree item": "AXRow",
    "table cell": "AXCell",
    "label": "AXStaticText",
    "static": "AXStaticText",
    "heading": "AXHeading",
    "image": "AXImage",
    "icon": "AXImage",
    "list": "AXList",
    "list box": "AXList",
    "tree": "AXOutline",
    "tree table": "AXOutline",
    "table": "AXTable",
    "tool bar": "AXToolbar",
    "document web": "AXWebArea",
    "document frame": "AXWebArea",
    "frame": "AXWindow",
    "window": "AXWindow",
    "dialog": "AXWindow",
}

# Same emitted role sets as ax_helper.swift / ax_windows.py.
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
# the node budget for the rest of the window (Chromium/Electron stay fast).
_NO_EXPAND_AX = {
    "AXButton", "AXLink", "AXTextField", "AXSecureTextField", "AXCheckBox",
    "AXRadioButton", "AXStaticText", "AXHeading", "AXImage", "AXSlider",
    "AXIncrementor", "AXMenuItem", "AXComboBox",
}
# Chromium exposes every row of a long list/grid; a capped slice keeps the BFS bounded.
MAX_CHILDREN_PER_NODE = 60
MANAGES_DESCENDANTS_CHILD_CAP = 30

# Mirrors ax_helper.swift / agent_desktop.py so the native layer refuses the same things.
DESTRUCTIVE_KEYWORDS: tuple[str, ...] = (
    "delete", "remove", "erase", "trash", "empty trash", "format",
    "reset", "destroy", "wipe", "uninstall", "revoke", "purge",
    "send", "pay", "buy", "purchase", "checkout", "transfer",
    "wire", "confirm payment", "place order", "submit order",
    "publish", "merge", "force push", "shut down", "shutdown",
    "restart", "log out", "sign out", "quit", "kill", "terminate",
    "drop table", "rm -rf", "löschen", "entfernen", "bezahlen", "kaufen", "senden",
    "move to trash", "power off",
)
DESTRUCTIVE_HOTKEYS = {
    "cmd+q", "command+q", "cmd+backspace", "command+backspace",
    "cmd+shift+backspace", "command+shift+backspace", "cmd+option+esc", "command+option+esc",
    # Linux equivalents: quit app, close window, delete / permanently delete in Files,
    # log out (GNOME/KDE), kill X server.
    "ctrl+q", "alt+f4", "delete", "del", "shift+delete", "shift+del",
    "ctrl+alt+delete", "ctrl+alt+del", "ctrl+alt+backspace",
}
DANGEROUS_TYPED = ("rm -rf", "sudo ", "mkfs", "dd if=", "shutdown", "drop table", "delete from",
                   "chmod -r", ":(){", "> /dev/sd", "systemctl poweroff", "reboot")
# Flag permutations and privilege / pipe-to-shell forms the plain substrings miss.
_DANGEROUS_TYPED_RE = re.compile(
    r"\brm(?=.*\s-\S*r)(?=.*\s-\S*f)\s|\brm\s+.*--recursive|"
    r"\b(sudo|pkexec|doas|su|poweroff|halt|reboot|shred|wipefs|mkfs\S*)\b|"
    r"\|\s*(ba|z|da|k)?sh\b|\bdd\s+if="
)


def find_dangerous_text(text: str) -> str | None:
    lower = re.sub(r"\s+", " ", (text or "").lower())
    hit = next((d for d in DANGEROUS_TYPED if d in lower), None)
    if hit:
        return hit
    match = _DANGEROUS_TYPED_RE.search(lower)
    return match.group(0).strip() if match else None

# Our own shell windows must never be captured as "the user's app".
SHELL_WINDOW_TITLES = {"BIP", "BIP Overlay"}
_SKIP_APP_NAMES = {"gnome-shell", "plasmashell", "xfce4-panel", "mutter-x11-frames", "bip_linux.py", "bip-shell"}
_WRAPPER_ROLES = {"panel", "filler", "scroll pane", "section", "grouping", "viewport", "layered pane", "split pane"}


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
# Pure tree -> elements mapping (unit-tested with fake nodes, no AT-SPI needed)
# ---------------------------------------------------------------------------


class AtspiNode(Protocol):
    """What the BFS reads from an AT-SPI accessible (properties + lazy children)."""

    role_name: str
    name: str
    description: str
    rect: tuple[int, int, int, int]  # left, top, right, bottom in screen pixels
    enabled: bool
    showing: bool
    is_password: bool
    manages_descendants: bool

    def children(self, limit: int) -> list["AtspiNode"]: ...

    def value(self) -> str: ...


def ax_role_for(node: AtspiNode) -> str:
    if node.is_password:
        return "AXSecureTextField"
    return ROLE_TO_AX.get(node.role_name, "AXGroup")


def collect_elements(
    root: AtspiNode, *, max_nodes: int = 150, max_elements: int = 60
) -> tuple[list[dict[str, Any]], int]:
    """Bounded BFS producing plov-ax style elements: id, role, title, x, y, w, h, enabled."""
    queue: deque[AtspiNode] = deque([root])
    visited = 0
    collected: list[dict[str, Any]] = []
    seen: set[str] = set()
    queued = 1
    try:
        clip = root.rect
    except Exception:
        return [], 0

    def _visible(child: AtspiNode) -> bool:
        try:
            if not child.showing:
                return False
            left, top, right, bottom = child.rect
        except Exception:
            return False
        if right <= left or bottom <= top:
            return True  # zero-size containers (GTK4 boxes, Chromium groups) can still hold visible children
        if clip[2] <= clip[0] or clip[3] <= clip[1]:
            return True  # Wayland: window extents unknown (0,0,0,0), so no clip test
        return not (right <= clip[0] or left >= clip[2] or bottom <= clip[1] or top >= clip[3])

    while queue and visited < max_nodes and len(collected) < max_elements:
        node = queue.popleft()
        visited += 1
        try:
            role = ax_role_for(node)
            left, top, right, bottom = node.rect
        except Exception:
            continue  # accessible vanished mid-capture (defunct object)

        if role not in _NO_EXPAND_AX and queued < max_nodes * 3:
            cap = MANAGES_DESCENDANTS_CHILD_CAP if node.manages_descendants else MAX_CHILDREN_PER_NODE
            try:
                for child in node.children(cap):
                    if not _visible(child):
                        continue
                    queue.append(child)
                    queued += 1
                    if queued >= max_nodes * 3:
                        break
            except Exception:
                pass

        if visited == 1 and role == "AXWindow":
            continue
        width, height = right - left, bottom - top
        if width < 4 or height < 4 or width > 10000 or height > 10000:
            continue

        is_interactive = role in INTERACTIVE_ROLES
        if not is_interactive and role not in CONTEXTUAL_ROLES:
            continue

        if role == "AXSecureTextField":
            raw_label = node.name or "Password"  # text is never read
        else:
            raw_label = node.name or node.description or ""
            if not raw_label and role == "AXTextField":
                raw_label = node.value()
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
# Live AT-SPI access (gi.repository.Atspi, only touched on Linux)
# ---------------------------------------------------------------------------

_atspi_module: Any = None
_atspi_error: str | None = None


def _atspi() -> Any:
    """Import Atspi lazily so the module (and its tests) load on any OS."""
    global _atspi_module, _atspi_error
    if _atspi_module is None and _atspi_error is None:
        try:
            import gi

            gi.require_version("Atspi", "2.0")
            from gi.repository import Atspi

            Atspi.init()
            Atspi.set_timeout(800, 2000)  # ms: a hung app costs at most 2 s, never 25 s
            _atspi_module = Atspi
        except Exception as exc:  # python3-gi / gir1.2-atspi-2.0 missing
            _atspi_error = f"AT-SPI unavailable ({exc}); install python3-gi gir1.2-atspi-2.0"
    if _atspi_module is None:
        raise RuntimeError(_atspi_error or "AT-SPI unavailable")
    return _atspi_module


class _LiveNode:
    """AtspiNode over a real Atspi.Accessible; each property is read once and cached."""

    __slots__ = ("acc", "_cache")

    def __init__(self, acc: Any) -> None:
        self.acc = acc
        self._cache: dict[str, Any] = {}

    def _states(self) -> Any:
        if "states" not in self._cache:
            states = self.acc.get_state_set()
            if states.contains(_atspi().StateType.DEFUNCT):
                raise ValueError("defunct accessible")  # collect_elements skips it
            self._cache["states"] = states
        return self._cache["states"]

    def _has(self, state_name: str) -> bool:
        Atspi = _atspi()
        try:
            return bool(self._states().contains(getattr(Atspi.StateType, state_name)))
        except Exception:
            return False

    @property
    def role_name(self) -> str:
        if "role" not in self._cache:
            self._cache["role"] = (self.acc.get_role_name() or "").lower()
        return self._cache["role"]

    @property
    def name(self) -> str:
        if "name" not in self._cache:
            self._cache["name"] = self.acc.get_name() or ""
        return self._cache["name"]

    @property
    def description(self) -> str:
        if "description" not in self._cache:
            try:
                self._cache["description"] = self.acc.get_description() or ""
            except Exception:
                self._cache["description"] = ""
        return self._cache["description"]

    @property
    def rect(self) -> tuple[int, int, int, int]:
        if "rect" not in self._cache:
            Atspi = _atspi()
            component = self.acc.get_component_iface()
            if component is None:
                raise ValueError("no component")
            ext = component.get_extents(Atspi.CoordType.SCREEN)
            self._cache["rect"] = (ext.x, ext.y, ext.x + ext.width, ext.y + ext.height)
        return self._cache["rect"]

    @property
    def enabled(self) -> bool:
        return self._has("ENABLED") or self._has("SENSITIVE")

    @property
    def showing(self) -> bool:
        # GTK4/Qt wrapper containers can be VISIBLE without SHOWING; the clip test still applies.
        if self.role_name in _WRAPPER_ROLES:
            return self._has("VISIBLE") or self._has("SHOWING")
        return self._has("SHOWING")

    @property
    def manages_descendants(self) -> bool:
        return self._has("MANAGES_DESCENDANTS")

    @property
    def is_password(self) -> bool:
        if "password" not in self._cache:
            secret = self.role_name == "password text"
            if not secret and self.role_name in ("entry", "text", "combo box"):
                try:  # Chromium/GTK mark <input type=password> with an attribute on an "entry"
                    attrs = self.acc.get_attributes() or {}
                    secret = (str(attrs.get("is-password", "")).lower() == "true"
                              or "password" in (attrs.get("input-type"), attrs.get("text-input-type")))
                except Exception:
                    secret = True  # cannot tell: never read its text
            self._cache["password"] = secret
        return self._cache["password"]

    def children(self, limit: int) -> list["_LiveNode"]:
        try:
            count = min(self.acc.get_child_count(), limit)  # can be negative for huge sheets
        except Exception:
            return []
        out: list[_LiveNode] = []
        for index in range(max(0, count)):
            child = self.acc.get_child_at_index(index)
            if child is not None:
                out.append(_LiveNode(child))
        return out

    def value(self) -> str:
        if self.is_password:
            return ""
        try:
            text = self.acc.get_text_iface()
            if text is not None:
                return text.get_text(0, min(text.get_character_count(), 120)) or ""
        except Exception:
            pass
        return ""


def _app_info(app: Any) -> dict[str, Any]:
    name = ""
    pid = 0
    try:
        name = app.get_name() or ""
        pid = int(app.get_process_id() or 0)
    except Exception:
        pass
    exe = ""
    if pid > 2:  # Flatpak apps report their sandbox PID (often 2); /proc would name a host process
        try:
            exe = os.path.basename(os.readlink(f"/proc/{pid}/exe"))
        except OSError:
            exe = ""
    friendly = name or exe or "Unknown"
    return {"name": friendly[:1].upper() + friendly[1:], "bundle_id": exe or name, "pid": pid}


def resolve_target_window(pid: int | None = None) -> tuple[Any, Any] | None:
    """(application, window) of the active window, skipping BIP's own windows.

    AT-SPI marks the focused top-level with STATE_ACTIVE on both X11 and Wayland. When
    nothing is active (e.g. BIP's panel had focus) the first showing window wins."""
    Atspi = _atspi()
    desktop = Atspi.get_desktop(0)
    fallback: tuple[Any, Any] | None = None
    try:
        app_count = desktop.get_child_count()
    except Exception:
        return None
    for app_index in range(app_count):
        app = desktop.get_child_at_index(app_index)
        if app is None:
            continue
        try:
            app_name = (app.get_name() or "").lower()
            app_pid = int(app.get_process_id() or 0)
        except Exception:
            continue  # defunct application
        if app_name in _SKIP_APP_NAMES or app_pid == os.getpid():
            continue
        if pid is not None and app_pid != pid:
            continue
        try:
            win_count = min(app.get_child_count(), 20)
        except Exception:
            continue
        for win_index in range(win_count):
            win = app.get_child_at_index(win_index)
            if win is None:
                continue
            try:
                title = win.get_name() or ""
                states = win.get_state_set()
            except Exception:
                continue
            if title in SHELL_WINDOW_TITLES:
                continue
            if states.contains(Atspi.StateType.ACTIVE):
                return app, win
            if fallback is None and states.contains(Atspi.StateType.SHOWING):
                fallback = (app, win)
    # Nothing active (BIP's panel has focus): the window of the last capture beats an
    # arbitrary showing window, since AT-SPI has no z-order.
    if pid is None and _last_target is not None:
        try:
            if not _last_target[1].get_state_set().contains(Atspi.StateType.DEFUNCT):
                return _last_target
        except Exception:
            pass
    return fallback


_last_target: tuple[Any, Any] | None = None  # window of the latest capture, for type/hotkey
_last_elements: list[dict[str, Any]] = []  # its elements, for the click guard when hit-testing fails


def _dump_sync(max_nodes: int, max_elements: int, pid: int | None) -> dict[str, Any]:
    t0 = time.perf_counter()

    def _ms() -> float:
        return round((time.perf_counter() - t0) * 1000.0, 2)

    try:
        target = resolve_target_window(pid)
    except RuntimeError as exc:
        return {"ok": False, "trusted": False, "capture_ms": _ms(), "nodes_visited": 0,
                "app": None, "window": None, "elements": [], "error": str(exc)}
    if not target:
        return {"ok": False, "trusted": True, "capture_ms": _ms(), "nodes_visited": 0,
                "app": None, "window": None, "elements": [],
                "error": "No active accessible window found (is the app exposing AT-SPI?)."}
    global _last_target, _last_elements
    _last_target = target
    app, win = target
    try:
        win.clear_cache()  # no main loop delivers invalidation signals, so drop stale data
    except Exception:
        pass
    root = _LiveNode(win)
    info = _app_info(app)
    try:
        left, top, right, bottom = root.rect
    except Exception:
        left = top = right = bottom = 0
    window = {
        "title": clean_label(root.name or info["name"], 100),
        "x": left, "y": top, "w": right - left, "h": bottom - top,
    }
    elements, visited = collect_elements(root, max_nodes=max_nodes, max_elements=max_elements)
    _last_elements = elements
    return {"ok": True, "trusted": True, "capture_ms": _ms(), "nodes_visited": visited,
            "app": info, "window": window, "elements": elements, "error": None}


def _status_sync() -> dict[str, Any]:
    try:
        target = resolve_target_window(None)
    except RuntimeError as exc:
        return {"ok": False, "trusted": False, "app": None, "error": str(exc)}
    return {"ok": True, "trusted": True, "app": _app_info(target[0]) if target else None}


# ---------------------------------------------------------------------------
# Input injection: xdotool (X11) / ydotool (Wayland)
# ---------------------------------------------------------------------------


def session_type() -> str:
    """"wayland" or "x11" (XDG_SESSION_TYPE, falling back to which display is set)."""
    kind = os.environ.get("XDG_SESSION_TYPE", "").lower()
    if kind in ("wayland", "x11"):
        return kind
    return "wayland" if os.environ.get("WAYLAND_DISPLAY") else "x11"


def input_tool() -> str | None:
    """Which injector to use: xdotool on X11 (and XWayland apps), ydotool on Wayland."""
    preferred = ("ydotool", "xdotool") if session_type() == "wayland" else ("xdotool", "ydotool")
    for tool in preferred:
        if shutil.which(tool):
            return tool
    return None


_MODIFIERS = {
    "cmd": "ctrl", "command": "ctrl", "meta": "ctrl", "ctrl": "ctrl", "control": "ctrl",
    "shift": "shift", "alt": "alt", "opt": "alt", "option": "alt",
    "win": "super", "windows": "super", "super": "super",
}
_KEY_ALIASES = {"del": "delete", "esc": "escape", "return": "enter"}
_XDOTOOL_KEYS = {
    "enter": "Return", "tab": "Tab", "space": "space", "backspace": "BackSpace", "delete": "Delete",
    "escape": "Escape", "left": "Left", "right": "Right", "up": "Up", "down": "Down",
    "home": "Home", "end": "End", "pageup": "Prior", "pagedown": "Next",
    **{f"f{i}": f"F{i}" for i in range(1, 13)},
    "-": "minus", "=": "equal", "plus": "plus", "/": "slash", ".": "period", ",": "comma",
    ";": "semicolon", "'": "apostrophe", "`": "grave", "\\": "backslash", "[": "bracketleft",
    "]": "bracketright",
}
# Linux input-event-codes for ydotool's raw `key code:state` syntax.
_EVDEV = {
    "-": 12, "=": 13, "[": 26, "]": 27, ";": 39, "'": 40, "`": 41, "\\": 43, ",": 51, ".": 52, "/": 53,
    "ctrl": 29, "shift": 42, "alt": 56, "super": 125, "enter": 28, "tab": 15, "space": 57,
    "backspace": 14, "delete": 111, "escape": 1, "left": 105, "right": 106, "up": 103,
    "down": 108, "home": 102, "end": 107, "pageup": 104, "pagedown": 109,
    **{f"f{i}": code for i, code in zip(range(1, 11), range(59, 69))}, "f11": 87, "f12": 88,
    **dict(zip("1234567890", range(2, 12))),
    **dict(zip("qwertyuiop", range(16, 26))), **dict(zip("asdfghjkl", range(30, 39))),
    **dict(zip("zxcvbnm", range(44, 51))),
}


def canonical_combo(combo: str) -> str:
    """One spelling per chord (aliases resolved, modifiers sorted) so the denylist cannot
    be dodged with "option+f4", "f4+alt" or "Del+Shift"."""
    normalized = combo.lower().replace(" ", "")
    if normalized.endswith("++") or normalized == "+":
        normalized = normalized[:-1] + "plus"  # "ctrl++" is Ctrl and the plus key
    parts = [part for part in normalized.split("+") if part]
    modifiers = sorted({_MODIFIERS[part] for part in parts if part in _MODIFIERS})
    keys = [_KEY_ALIASES.get(part, part) for part in parts if part not in _MODIFIERS]
    return "+".join(modifiers + keys)


def parse_chord(combo: str) -> tuple[frozenset[str], str] | None:
    """(modifier names, key name) for a chord, or None for unknown parts / more than one key."""
    canonical = canonical_combo(combo)
    if not canonical:
        return None
    parts = canonical.split("+")
    modifiers = frozenset(part for part in parts if part in _MODIFIERS.values())
    keys = [part for part in parts if part not in modifiers]
    if len(keys) != 1:
        return None
    key = keys[0]
    if key not in _XDOTOOL_KEYS and not (len(key) == 1 and key.isalnum()):
        return None
    return modifiers, key


_DESTRUCTIVE_CANONICAL = {canonical_combo(combo) for combo in DESTRUCTIVE_HOTKEYS}
_DESTRUCTIVE_CHORDS = {chord for chord in map(parse_chord, DESTRUCTIVE_HOTKEYS) if chord}


def is_destructive_chord(combo: str) -> bool:
    chord = parse_chord(combo)
    if chord is None:
        return canonical_combo(combo) in _DESTRUCTIVE_CANONICAL
    # Extra modifiers do not make a destructive chord safe (Ctrl+Alt+F4 still holds Alt+F4).
    return any(chord[1] == key and chord[0] >= mods for mods, key in _DESTRUCTIVE_CHORDS)


def hotkey_argv(tool: str, chord: tuple[frozenset[str], str]) -> list[str]:
    modifiers, key = chord
    if tool == "xdotool":
        name = _XDOTOOL_KEYS.get(key, key)
        return ["xdotool", "key", "--clearmodifiers", "+".join([*sorted(modifiers), name])]
    codes = [_EVDEV[m] for m in sorted(modifiers)] + [_EVDEV.get(key, -1)]
    if -1 in codes:
        raise ValueError(f"ydotool has no keycode for {key!r}")
    return ["ydotool", "key", *[f"{c}:1" for c in codes], *[f"{c}:0" for c in reversed(codes)]]


def _run_tool(argv: list[str], timeout: float = 4.0) -> bool:
    try:
        return subprocess.run(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              timeout=timeout, check=False).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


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


# ---------------------------------------------------------------------------
# Actions: AT-SPI interfaces first, xdotool/ydotool fallback
# ---------------------------------------------------------------------------


def _element_at(x: float, y: float) -> Any | None:
    """Deepest accessible at screen point (x, y) inside the last captured window."""
    Atspi = _atspi()
    target = _last_target or resolve_target_window(None)
    if not target:
        return None
    node = target[1]
    for _ in range(48):  # Chromium/Electron DOM trees run 25-40 levels deep
        component = node.get_component_iface() if node is not None else None
        if component is None:
            break
        try:
            child = component.get_accessible_at_point(int(x), int(y), Atspi.CoordType.SCREEN)
        except Exception:
            child = None
        if child is None or child == node:
            break
        node = child
    return node if node is not target[1] else None


def _labels_of(acc: Any) -> str:
    """Name and description of the hit node and up to 3 ancestors (icon buttons keep their
    meaning in the description; Chromium puts it on a wrapper)."""
    labels: list[str] = []
    node = acc
    for _ in range(4):
        if node is None:
            break
        try:
            labels += [node.get_name() or "", node.get_description() or ""]
            node = node.get_parent()
        except Exception:
            break
    return " ".join(label for label in labels if label)


def last_dump_label_at(x: float, y: float) -> str:
    """Title of the smallest element of the last capture containing (x, y)."""
    hits = [el for el in _last_elements
            if el["x"] <= x <= el["x"] + el["w"] and el["y"] <= y <= el["y"] + el["h"]]
    return min(hits, key=lambda el: el["w"] * el["h"])["title"] if hits else ""


def _destructive_label_at(x: float, y: float) -> str | None:
    """Live AT-SPI hit-test, else the last capture: the label to refuse, or None."""
    try:
        hit = _element_at(x, y)
        live = _labels_of(hit) if hit is not None else ""
    except Exception:
        live = ""
    live = live or last_dump_label_at(x, y)
    return clean_label(live, 60) if live and find_destructive_match(live) else None


_CLICK_ACTION_NAMES = ("click", "press", "activate", "jump", "toggle", "open")


def _try_action_click(x: float, y: float, double: bool, confirmed: bool) -> tuple[str | None, str | None]:
    """Run the accessible's default action at (x, y) or on one of its 2 ancestors.

    Each candidate is checked against the destructive list right before its action runs,
    so an ancestor the hit-test did not see can never be pressed unconfirmed."""
    if double:
        return None, None  # AT-SPI has no double-click action; the pointer path handles it
    acc = _element_at(x, y)
    for _ in range(3):
        if acc is None:
            break
        try:
            label = acc.get_name() or None
            if not confirmed and find_destructive_match(_labels_of(acc)):
                return "blocked", clean_label(_labels_of(acc), 60)
            action = acc.get_action_iface()
            if action is not None:
                names = [(action.get_action_name(i) or "").lower() for i in range(action.get_n_actions())]
                for wanted in _CLICK_ACTION_NAMES:
                    if wanted in names and action.do_action(names.index(wanted)):
                        return f"atspi_{wanted}", label
            acc = acc.get_parent()
        except Exception:
            break
    return None, None


def _pointer_click(x: float, y: float, double: bool, right: bool) -> str | None:
    tool = input_tool()
    if tool == "xdotool":
        button = "3" if right else "1"
        argv = ["xdotool", "mousemove", "--sync", str(int(x)), str(int(y)), "click"]
        argv += ["--repeat", "2", "--delay", "40", button] if double else [button]
        return "xdotool" if _run_tool(argv) else None
    if tool == "ydotool":
        # ydotool moves in absolute device units only after a reset to 0,0.
        if not _run_tool(["ydotool", "mousemove", "--absolute", "-x", str(int(x)), "-y", str(int(y))]):
            return None
        code = "0xC1" if right else "0xC0"
        argv = ["ydotool", "click", *(["--repeat", "2"] if double else []), code]
        return "ydotool" if _run_tool(argv) else None
    return None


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
        if live := _destructive_label_at(x, y):
            return _action_out(action, False, blocked=True, reason="destructive_action_requires_confirmation",
                               matched_label=f"{find_destructive_match(live)} (atspi: {live})", x=x, y=y, t0=t0,
                               detail="Hit-test detected destructive UI element. Pass --confirmed to proceed.")

    if not right and "--cgevent-only" not in flags:
        try:
            delivery, label = _try_action_click(x, y, double, confirmed)
        except Exception:
            delivery, label = None, None
        if delivery == "blocked":
            return _action_out(action, False, blocked=True, reason="destructive_action_requires_confirmation",
                               matched_label=f"{find_destructive_match(label)} (atspi: {label})", x=x, y=y, t0=t0,
                               detail="Action target is destructive. Pass --confirmed to proceed.")
        if delivery:
            return _action_out(action, True, matched_label=label or label_hint, x=x, y=y, t0=t0,
                               detail=f"Performed {delivery} at ({int(x)}, {int(y)})", delivery=delivery)

    delivery = _pointer_click(x, y, double, right)
    if not delivery:
        return _action_out(action, False, reason="no_input_tool", x=x, y=y, t0=t0,
                           detail="No AT-SPI action and no working xdotool/ydotool for a pointer click.")
    return _action_out(action, True, matched_label=label_hint, x=x, y=y, t0=t0,
                       detail=f"Sent pointer click at ({int(x)}, {int(y)})", delivery=delivery)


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


def _editable_insert(acc: Any, text: str, replace: bool) -> bool:
    """Insert through EditableText at the caret (no keyboard, works on Wayland)."""
    editable = acc.get_editable_text_iface() if acc is not None else None
    text_iface = acc.get_text_iface() if acc is not None else None
    if editable is None or text_iface is None:
        return False
    if replace:
        return bool(editable.set_text_contents(text))
    caret = text_iface.get_caret_offset()
    if caret < 0:  # no caret exposed: append rather than prepend
        caret = text_iface.get_character_count()
    return bool(editable.insert_text(caret, text, len(text.encode("utf-8"))))


def _type_keys(text: str) -> str | None:
    tool = input_tool()
    if tool == "xdotool":
        return "xdotool" if _run_tool(["xdotool", "type", "--clearmodifiers", "--delay", "4", "--", text], 15) else None
    if tool == "ydotool":
        return "ydotool" if _run_tool(["ydotool", "type", "--", text], 15) else None
    return None


def _type(args: list[str]) -> dict[str, Any]:
    t0 = time.perf_counter()
    text, focus, replace, confirmed = parse_type_args(args)
    if not confirmed:
        if hit := find_dangerous_text(text):
            return _action_out("type", False, blocked=True, reason="destructive_text_requires_confirmation",
                               matched_label=hit, t0=t0,
                               detail="Pass --confirmed to type potentially destructive command.")
        # Focusing clicks too, and Enter/space would press a focused destructive button.
        if focus is not None and (live := _destructive_label_at(*focus)):
            return _action_out("type", False, blocked=True, reason="destructive_action_requires_confirmation",
                               matched_label=f"{find_destructive_match(live)} (atspi: {live})", t0=t0,
                               detail="Focus target is destructive. Pass --confirmed to proceed.")
    focused_label = None
    target = None
    if focus is not None:
        try:
            target = _element_at(*focus)
            if target is not None:
                component = target.get_component_iface()
                if component is not None:
                    component.grab_focus()
                focused_label = target.get_name() or None
        except Exception:
            target = None
        if target is None:
            _pointer_click(focus[0], focus[1], False, False)
        time.sleep(0.06)
    try:
        if target is not None and _editable_insert(target, text, replace):
            return _action_out("type", True, matched_label=focused_label, t0=t0,
                               detail=f"Typed {len(text)} characters", delivery="atspi_editable")
    except Exception:
        pass
    if replace and (tool := input_tool()):
        try:
            _run_tool(hotkey_argv(tool, (frozenset({"ctrl"}), "a")))
        except ValueError:
            pass
    delivery = _type_keys(text)
    if not delivery:
        return _action_out("type", False, reason="no_input_tool", t0=t0,
                           detail="Field is not AT-SPI editable and no xdotool/ydotool is available.")
    return _action_out("type", True, matched_label=focused_label, t0=t0,
                       detail=f"Typed {len(text)} characters", delivery=delivery)


def _hotkey(args: list[str]) -> dict[str, Any]:
    t0 = time.perf_counter()
    combo = args[1]
    normalized = combo.lower().replace(" ", "")
    confirmed = "--confirmed" in _flags(args, 2, {})[0]
    chord = parse_chord(normalized)
    if chord is None:
        return _action_out("hotkey", False, reason=f"unknown_key_{combo}", t0=t0)
    if not confirmed and is_destructive_chord(normalized):
        return _action_out("hotkey", False, blocked=True, reason="destructive_hotkey_requires_confirmation",
                           matched_label=normalized, t0=t0,
                           detail=f"Pass --confirmed to send destructive hotkey {normalized}.")
    tool = input_tool()
    if not tool:
        return _action_out("hotkey", False, reason="no_input_tool", t0=t0,
                           detail="Install xdotool (X11) or ydotool (Wayland) for hotkeys.")
    try:
        ok = _run_tool(hotkey_argv(tool, chord))  # exactly the chord that was checked
    except ValueError as exc:
        return _action_out("hotkey", False, reason="unknown_key", detail=str(exc), t0=t0)
    return _action_out("hotkey", ok, t0=t0, detail=f"Sent hotkey {normalized}", delivery=tool)


def _scroll(args: list[str]) -> dict[str, Any]:
    t0 = time.perf_counter()
    x, y = float(args[1]), float(args[2])
    dy = max(-25, min(int(args[3]), 25))  # wheel ticks, not pixels
    dx = max(-25, min(int(args[4]) if len(args) >= 5 else 0, 25))
    tool = input_tool()
    ok = not dx and not dy
    if tool == "xdotool":
        argv = ["xdotool", "mousemove", "--sync", str(int(x)), str(int(y))]
        if dy:  # X11 buttons 4/5 = wheel up/down, 6/7 = left/right
            argv += ["click", "--repeat", str(abs(dy)), "4" if dy > 0 else "5"]
        if dx:
            argv += ["click", "--repeat", str(abs(dx)), "7" if dx > 0 else "6"]
        ok = _run_tool(argv)
    elif tool == "ydotool" and (dx or dy):
        if _run_tool(["ydotool", "mousemove", "--absolute", "-x", str(int(x)), "-y", str(int(y))]):
            ok = _run_tool(["ydotool", "mousemove", "--wheel", "-x", str(dx), "-y", str(dy)])
    return _action_out("scroll", ok, x=x, y=y, t0=t0, detail=f"Scrolled dy={dy} dx={dx}", delivery=tool)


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
            out = _status_sync()
            return (0 if out["ok"] else 1), out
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
        return 1, {"ok": False, "error": f"linux-atspi {command} failed: {exc}"}
    return (0 if out["ok"] else (2 if out["blocked"] else 1)), out


# libatspi keeps one global D-Bus connection and an unsynchronized object cache, so every
# command (capture and action) runs on this one thread. Atspi.set_timeout bounds how long
# a hung app or an action that opens a modal dialog can hold it.
_atspi_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="bip-atspi")


async def run_command(args: list[str], timeout_sec: float = 5.0) -> tuple[int, dict[str, Any]]:
    """Async plov-ax drop-in: same args, same `(exit_code, json)` result."""
    pending = asyncio.get_running_loop().run_in_executor(_atspi_pool, run_command_sync, args)
    try:
        return await asyncio.wait_for(pending, timeout=timeout_sec)
    except asyncio.TimeoutError:
        return 124, {"ok": False, "error": "linux-atspi timed out"}


if __name__ == "__main__":  # `python3 engine/ax_linux.py dump` prints what the engine would see
    import json
    import sys

    code, payload = run_command_sync(sys.argv[1:] or ["dump"])
    print(json.dumps(payload, indent=2, ensure_ascii=False))
    raise SystemExit(code)
