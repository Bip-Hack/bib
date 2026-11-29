"""Click-through screen overlay for BIP on Windows (Tk, runs on its own thread).

WebView2 cannot render a transparent top-level window, so the pointer ring, Teach Mode
arrows and the red safety freeze are drawn on a Tk canvas whose background colour is
keyed out (`-transparentcolor`) and whose window ignores the mouse (WS_EX_TRANSPARENT).
Engine rects are physical screen pixels; the process is per-monitor DPI aware, so they
map 1:1 onto the primary monitor.
"""

from __future__ import annotations

import ctypes
import json
import math
import queue
import threading
import time
import tkinter as tk
from typing import Any, Callable

KEY_COLOR = "#010203"
# BIP ink (design/BIP_DESIGN.md, app BeamPalette): one light, the porcelain eye color; crimson only for danger.
COLORS = {"ocean": "#FFC98F", "amber": "#FFB547", "crimson": "#FF3B4A", "emerald": "#5BF2A6"}
GLOW = "#FFE7C8"
INK0 = "#050506"
POINT_ACTIONS = {"point", "highlight", "click", "double_click", "scroll", "teach", "teach_beat"}
IGNORED_EVENTS = {"voice_listening", "voice", "persona", "research", "compare_mode", "pong"}
HOLD_SEC = 7.0
TEACH_HOLD_SEC = 60.0
GWL_EXSTYLE = -20
WS_EX_LAYERED, WS_EX_TRANSPARENT = 0x00080000, 0x00000020
WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x00000080, 0x08000000


def scene_from_event(evt: dict[str, Any], scene: dict[str, Any], now: float) -> dict[str, Any]:
    """Pure reducer: engine WebSocket event -> what the overlay should draw."""
    kind = evt.get("type")
    if kind in IGNORED_EVENTS:
        return scene
    beam = evt.get("beam") or "idle"
    if kind == "status" and beam == "idle":
        return {**scene, "alert": False, "until": 0.0}
    if kind == "twofa":
        alert = bool(evt.get("requires_confirmation"))
        return {**scene, "alert": alert, "until": now + HOLD_SEC if alert else 0.0}
    if kind == "teach_beat":
        return scene  # beats only re-announce a step already drawn from the result event
    alert = bool(evt.get("requires_confirmation")) or beam == "alert"
    action = str(evt.get("action") or "").lower()
    annotations = evt.get("annotations") if isinstance(evt.get("annotations"), list) else []
    has_target = bool(evt.get("target_rect")) and (action in POINT_ACTIONS or alert)
    if not has_target and not annotations and not alert:
        if beam == "idle" or kind == "connected":
            return {**scene, "alert": False, "until": 0.0}
        return scene
    teaching = bool(evt.get("teach_session_id")) and not evt.get("teach_completed")
    return {
        "target": evt.get("target_rect"),
        "annotations": annotations,
        "alert": alert,
        "color": COLORS["emerald"] if beam == "done" else COLORS["ocean"],
        "until": now + (TEACH_HOLD_SEC if teaching else HOLD_SEC),
    }


def _rect(raw: dict[str, Any] | None) -> tuple[float, float, float, float] | None:
    if not raw:
        return None
    w = raw.get("w", raw.get("width", 0)) or 0
    h = raw.get("h", raw.get("height", 0)) or 0
    if w <= 0 or h <= 0:
        return None
    return float(raw.get("x", 0)), float(raw.get("y", 0)), float(w), float(h)


class Overlay:
    def __init__(self, ws_url: str, on_alert: Callable[[bool], None] | None = None) -> None:
        self.ws_url = ws_url
        self.on_alert = on_alert
        self.events: queue.Queue[dict[str, Any]] = queue.Queue()
        self.scene: dict[str, Any] = {"target": None, "annotations": [], "alert": False,
                                      "color": COLORS["ocean"], "until": 0.0}
        self._drawn_key: Any = None

    def start(self) -> None:
        threading.Thread(target=self._ws_loop, name="bib-overlay-ws", daemon=True).start()
        threading.Thread(target=self._tk_loop, name="bib-overlay-tk", daemon=True).start()

    def _ws_loop(self) -> None:
        from websockets.sync.client import connect

        while True:
            try:
                with connect(self.ws_url, open_timeout=3) as ws:
                    for raw in ws:
                        try:
                            self.events.put(json.loads(raw))
                        except (TypeError, ValueError):
                            continue
            except Exception:
                time.sleep(1.5)

    def _tk_loop(self) -> None:
        # pythonnet/WinForms can leave new threads DPI-unaware; Tk must see physical pixels.
        ctypes.windll.user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        root = tk.Tk()
        root.title("BIP Overlay")
        root.overrideredirect(True)
        width, height = root.winfo_screenwidth(), root.winfo_screenheight()
        root.geometry(f"{width}x{height}+0+0")  # shortcut: primary monitor only
        root.configure(bg=KEY_COLOR)
        root.attributes("-transparentcolor", KEY_COLOR)
        root.attributes("-topmost", True)
        self.canvas = tk.Canvas(root, bg=KEY_COLOR, highlightthickness=0, width=width, height=height)
        self.canvas.pack(fill="both", expand=True)
        root.update_idletasks()
        hwnd = int(root.wm_frame(), 16)
        user32 = ctypes.windll.user32
        ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE,
                              ex | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE)
        self.root = root
        self._tick()
        root.mainloop()

    def _tick(self) -> None:
        now = time.monotonic()
        while True:
            try:
                evt = self.events.get_nowait()
            except queue.Empty:
                break
            was_alert = self.scene["alert"]
            self.scene = scene_from_event(evt, self.scene, now)
            if self.on_alert and self.scene["alert"] != was_alert:
                self.on_alert(self.scene["alert"])
        visible = self.scene["alert"] or now < self.scene["until"]
        if visible:
            self._draw(now)
        elif self._drawn_key is not None:
            self.canvas.delete("all")
            self._drawn_key = None
        self.root.after(40 if visible else 250, self._tick)  # idle: 4 wakeups/s, no spinning

    # --- drawing -----------------------------------------------------------------

    def _round_rect(self, x: float, y: float, w: float, h: float, r: float, **kw: Any) -> None:
        pts = [x + r, y, x + w - r, y, x + w, y, x + w, y + r, x + w, y + h - r, x + w, y + h,
               x + w - r, y + h, x + r, y + h, x, y + h, x, y + h - r, x, y + r, x, y]
        self.canvas.create_polygon(pts, smooth=True, fill="", **kw)

    def _ring(self, rect: tuple[float, float, float, float], color: str, pulse: float) -> None:
        x, y, w, h = rect
        grow = 8 + 4 * pulse
        for extra, width, tint in ((6, 1, GLOW), (3, 1, GLOW), (0, 3, color)):  # cheap glow without alpha
            g = grow + extra
            self._round_rect(x - g, y - g, w + 2 * g, h + 2 * g, 14, outline=tint, width=width)

    def _arrow(self, src: tuple[float, ...], dst: tuple[float, ...], color: str) -> None:
        fx, fy = src[0] + src[2] / 2, src[1] + src[3] / 2
        tx, ty = dst[0] + dst[2] / 2, dst[1] + dst[3] / 2
        mx, my = (fx + tx) / 2 - (ty - fy) * 0.25, (fy + ty) / 2 + (tx - fx) * 0.25
        self.canvas.create_line(fx, fy, mx, my, tx, ty, smooth=True, fill=color, width=3,
                                capstyle="round", arrow="last", arrowshape=(16, 19, 7))

    def _badge(self, rect: tuple[float, ...], step: int, color: str) -> None:
        cx, cy = rect[0] - 6, rect[1] - 6
        self.canvas.create_oval(cx - 15, cy - 15, cx + 15, cy + 15, fill=color, outline="")
        self.canvas.create_text(cx, cy, text=str(step), fill=INK0, font=("Segoe UI Semibold", 13))

    def _freeze(self, pulse: float) -> None:
        width, height = self.root.winfo_width(), self.root.winfo_height()
        thickness = int(10 + 8 * pulse)
        for color, inset in ((COLORS["crimson"], 0), ("#7A0F18", thickness)):
            t = thickness if inset == 0 else 3
            self.canvas.create_rectangle(inset, inset, width - inset, height - inset,
                                         outline=color, width=t)

    def _draw(self, now: float) -> None:
        # Danger is stillness: no pulse while the safety freeze is up.
        pulse = 1.0 if self.scene["alert"] else 0.5 + 0.5 * math.sin(now * 4.0)
        self.canvas.delete("all")
        self._drawn_key = True
        scene = self.scene
        if scene["alert"]:
            self._freeze(pulse)
        badges: dict[int, tuple[tuple[float, ...], str]] = {}
        for ann in scene["annotations"]:
            rect = _rect(ann.get("rect"))
            if rect is None:
                continue
            color = COLORS.get(ann.get("color") or "ocean", COLORS["ocean"])
            kind = ann.get("type")
            if kind == "arrow" and ann.get("from_rect"):
                src = _rect(ann["from_rect"])
                if src:
                    self._arrow(src, rect, color)
            elif kind in ("ring", "circle"):
                self._ring(rect, color, pulse)
            elif kind in ("spotlight", "highlight"):
                self._round_rect(rect[0] - 4, rect[1] - 4, rect[2] + 8, rect[3] + 8, 10, outline=color, width=1)
            elif kind == "step_badge" and ann.get("step"):
                badges[int(ann["step"])] = (rect, color)
        for step, (rect, color) in badges.items():
            self._badge(rect, step, color)
        target = _rect(scene["target"])
        if target and not scene["annotations"]:
            self._ring(target, COLORS["crimson"] if scene["alert"] else scene["color"], pulse)
