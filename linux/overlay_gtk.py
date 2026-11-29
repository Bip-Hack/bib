"""Click-through screen overlay for BIP on Linux (GTK3 + cairo).

Draws the pointer ring, Teach Mode arrows, step badges and the red safety freeze from
the engine WebSocket, in BIP ink (design/BIP_DESIGN.md): one warm light, crimson only
for danger, and stillness while frozen. The window is an RGBA toplevel with an empty
input shape, so every click passes through to the app below (XShape on X11,
wl_surface.set_input_region on Wayland). It must live on the GTK main loop: the
WebSocket reader runs on a thread and hands events over with GLib.idle_add.

Engine rects are AT-SPI screen pixels. GTK draws in logical pixels, so rects are divided
by the monitor scale factor. Shortcut: primary monitor only.
"""

from __future__ import annotations

import json
import math
import threading
import time
from typing import Any, Callable

# BIP ink (design/BIP_DESIGN.md, app BeamPalette); RGB floats for cairo.
COLORS = {
    "ocean": (1.0, 0.788, 0.561),    # #FFC98F porcelain eye light
    "amber": (1.0, 0.71, 0.278),     # #FFB547 thinking
    "crimson": (1.0, 0.231, 0.29),   # #FF3B4A danger only
    "emerald": (0.357, 0.949, 0.651),  # #5BF2A6 done
}
GLOW = (1.0, 0.906, 0.784)          # #FFE7C8
INK0 = (0.02, 0.02, 0.024)          # #050506
POINT_ACTIONS = {"point", "highlight", "click", "double_click", "scroll", "teach", "teach_beat"}
IGNORED_EVENTS = {"voice_listening", "voice", "persona", "research", "compare_mode", "pong"}
HOLD_SEC = 7.0
TEACH_HOLD_SEC = 60.0


def scene_from_event(evt: dict[str, Any], scene: dict[str, Any], now: float) -> dict[str, Any]:
    """Pure reducer: engine WebSocket event -> what the overlay should draw (same as Windows)."""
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
        "color": "emerald" if beam == "done" else "ocean",
        "until": now + (TEACH_HOLD_SEC if teaching else HOLD_SEC),
    }


def rect_of(raw: dict[str, Any] | None, scale: float = 1.0,
            origin: tuple[float, float] = (0.0, 0.0)) -> tuple[float, float, float, float] | None:
    """Screen-pixel rect -> logical, window-local rect (monitor origin subtracted)."""
    if not raw:
        return None
    w = raw.get("w", raw.get("width", 0)) or 0
    h = raw.get("h", raw.get("height", 0)) or 0
    if w <= 0 or h <= 0:
        return None
    s = scale or 1.0
    return (float(raw.get("x", 0)) / s - origin[0], float(raw.get("y", 0)) / s - origin[1],
            float(w) / s, float(h) / s)


EMPTY_SCENE: dict[str, Any] = {"target": None, "annotations": [], "alert": False, "color": "ocean", "until": 0.0}


class Overlay:
    """Create on the GTK main thread, then call start()."""

    def __init__(self, ws_url: str, on_alert: Callable[[bool], None] | None = None) -> None:
        import gi

        gi.require_version("Gtk", "3.0")
        from gi.repository import GLib, Gtk

        self.GLib, self.Gtk = GLib, Gtk
        self.ws_url = ws_url
        self.on_alert = on_alert
        self.scene = dict(EMPTY_SCENE)
        self._ticking = False

        win = Gtk.Window(type=Gtk.WindowType.TOPLEVEL, title="BIP Overlay")
        win.set_decorated(False)
        win.set_app_paintable(True)
        win.set_keep_above(True)
        win.set_skip_taskbar_hint(True)
        win.set_skip_pager_hint(True)
        win.set_accept_focus(False)
        win.set_focus_on_map(False)
        screen = win.get_screen()
        visual = screen.get_rgba_visual()
        if visual is not None and screen.is_composited():
            win.set_visual(visual)
        monitor = screen.get_display().get_primary_monitor() or screen.get_display().get_monitor(0)
        geo = monitor.get_geometry()
        self.scale = float(monitor.get_scale_factor() or 1)
        self.origin = (geo.x, geo.y)  # engine rects are screen-absolute; drawing is window-local
        win.move(geo.x, geo.y)
        win.set_default_size(geo.width, geo.height)
        self._use_layer_shell(win)
        win.connect("draw", self._on_draw)
        # Some WMs and Wayland compositors reset the input shape on map/resize: re-apply it.
        for event in ("realize", "map", "size-allocate"):
            win.connect(event, self._click_through)
        self.win = win

    @staticmethod
    def _use_layer_shell(win: Any) -> None:
        """Wayland (wlroots, KDE): a layer-shell OVERLAY surface is the only way to stay on top
        and span the screen. GNOME Mutter has no layer-shell; there the overlay is best effort."""
        import os

        if os.environ.get("XDG_SESSION_TYPE", "").lower() != "wayland":
            return
        try:
            import gi

            gi.require_version("GtkLayerShell", "0.1")
            from gi.repository import GtkLayerShell
        except (ImportError, ValueError):
            print("[bip-linux] gtk-layer-shell missing: overlay may not stay on top on Wayland")
            return
        if not GtkLayerShell.is_supported():
            print("[bip-linux] compositor has no layer-shell (GNOME): overlay is best effort")
            return
        GtkLayerShell.init_for_window(win)
        GtkLayerShell.set_layer(win, GtkLayerShell.Layer.OVERLAY)
        GtkLayerShell.set_keyboard_mode(win, GtkLayerShell.KeyboardMode.NONE)
        GtkLayerShell.set_exclusive_zone(win, -1)
        for edge in (GtkLayerShell.Edge.TOP, GtkLayerShell.Edge.BOTTOM, GtkLayerShell.Edge.LEFT, GtkLayerShell.Edge.RIGHT):
            GtkLayerShell.set_anchor(win, edge, True)

    @staticmethod
    def _click_through(win: Any, *_args: Any) -> None:
        import cairo

        win.input_shape_combine_region(cairo.Region())  # empty input region: fully click-through

    def start(self) -> None:
        self.win.show_all()
        threading.Thread(target=self._ws_loop, name="bip-overlay-ws", daemon=True).start()

    def _ws_loop(self) -> None:
        from websockets.sync.client import connect

        while True:
            try:
                with connect(self.ws_url, open_timeout=3) as ws:
                    for raw in ws:
                        try:
                            evt = json.loads(raw)
                        except (TypeError, ValueError):
                            continue
                        self.GLib.idle_add(self._apply, evt)
            except Exception:
                time.sleep(1.5)

    def _apply(self, evt: dict[str, Any]) -> bool:
        was_alert = self.scene["alert"]
        self.scene = scene_from_event(evt, self.scene, time.monotonic())
        if self.on_alert and self.scene["alert"] != was_alert:
            self.on_alert(self.scene["alert"])
        if not self._ticking:
            self._ticking = True
            self.GLib.timeout_add(40, self._tick)
        return False

    def _tick(self) -> bool:
        self.win.queue_draw()
        # Only the pulse animates. The freeze is still (one draw, then no timer) and idle
        # has no timer at all; the next event restarts it.
        animating = not self.scene["alert"] and time.monotonic() < self.scene["until"]
        self._ticking = animating
        return animating

    # --- drawing (cairo) ---------------------------------------------------------------

    @staticmethod
    def _round_rect(cr: Any, x: float, y: float, w: float, h: float, r: float) -> None:
        cr.new_sub_path()
        cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
        cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
        cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
        cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
        cr.close_path()

    def _ring(self, cr: Any, rect: tuple[float, ...], color: tuple[float, float, float], pulse: float) -> None:
        x, y, w, h = rect
        grow = 8 + 4 * pulse
        for extra, width, alpha, tint in ((7, 6, 0.18, GLOW), (3, 3, 0.35, GLOW), (0, 3, 1.0, color)):
            g = grow + extra
            self._round_rect(cr, x - g, y - g, w + 2 * g, h + 2 * g, 14)
            cr.set_source_rgba(*tint, alpha)
            cr.set_line_width(width)
            cr.stroke()

    def _arrow(self, cr: Any, src: tuple[float, ...], dst: tuple[float, ...], color: tuple[float, float, float]) -> None:
        fx, fy = src[0] + src[2] / 2, src[1] + src[3] / 2
        tx, ty = dst[0] + dst[2] / 2, dst[1] + dst[3] / 2
        mx, my = (fx + tx) / 2 - (ty - fy) * 0.25, (fy + ty) / 2 + (tx - fx) * 0.25
        cr.set_source_rgba(*color, 1.0)
        cr.set_line_width(3)
        cr.set_line_cap(1)  # round
        cr.move_to(fx, fy)
        cr.curve_to(mx, my, mx, my, tx, ty)
        cr.stroke()
        angle = math.atan2(ty - my, tx - mx)
        for side in (-1, 1):
            cr.move_to(tx, ty)
            cr.line_to(tx - 18 * math.cos(angle + side * 0.42), ty - 18 * math.sin(angle + side * 0.42))
        cr.stroke()

    def _badge(self, cr: Any, rect: tuple[float, ...], step: int, color: tuple[float, float, float]) -> None:
        cx, cy = rect[0] - 6, rect[1] - 6
        cr.arc(cx, cy, 15, 0, 2 * math.pi)
        cr.set_source_rgba(*color, 1.0)
        cr.fill()
        cr.set_source_rgba(*INK0, 1.0)
        cr.select_font_face("Sans", 0, 1)
        cr.set_font_size(14)
        ext = cr.text_extents(str(step))
        cr.move_to(cx - ext.width / 2 - ext.x_bearing, cy - ext.height / 2 - ext.y_bearing)
        cr.show_text(str(step))

    def _freeze(self, cr: Any, width: float, height: float) -> None:
        cr.set_source_rgba(*COLORS["crimson"], 1.0)
        cr.set_line_width(14)
        cr.rectangle(7, 7, width - 14, height - 14)
        cr.stroke()
        cr.set_source_rgba(0.478, 0.059, 0.094, 1.0)  # #7A0F18 inner edge
        cr.set_line_width(3)
        cr.rectangle(16, 16, width - 32, height - 32)
        cr.stroke()

    def _on_draw(self, win: Any, cr: Any) -> bool:
        cr.set_operator(0)  # CLEAR: transparent background
        cr.paint()
        cr.set_operator(2)  # OVER
        now = time.monotonic()
        scene = self.scene
        if not (scene["alert"] or now < scene["until"]):
            return False
        # Danger is stillness: no pulse while the safety freeze is up.
        pulse = 1.0 if scene["alert"] else 0.5 + 0.5 * math.sin(now * 4.0)
        if scene["alert"]:
            alloc = win.get_allocation()
            self._freeze(cr, alloc.width, alloc.height)
        badges: dict[int, tuple[tuple[float, ...], tuple[float, float, float]]] = {}
        for ann in scene["annotations"]:
            rect = rect_of(ann.get("rect"), self.scale, self.origin)
            if rect is None:
                continue
            color = COLORS.get(ann.get("color") or "ocean", COLORS["ocean"])
            kind = ann.get("type")
            if kind == "arrow" and ann.get("from_rect"):
                src = rect_of(ann["from_rect"], self.scale, self.origin)
                if src:
                    self._arrow(cr, src, rect, color)
            elif kind in ("ring", "circle"):
                self._ring(cr, rect, color, pulse)
            elif kind in ("spotlight", "highlight"):
                self._round_rect(cr, rect[0] - 4, rect[1] - 4, rect[2] + 8, rect[3] + 8, 10)
                cr.set_source_rgba(*color, 0.9)
                cr.set_line_width(1.5)
                cr.stroke()
            elif kind == "step_badge" and ann.get("step"):
                badges[int(ann["step"])] = (rect, color)
        for step, (rect, color) in badges.items():
            self._badge(cr, rect, step, color)
        target = rect_of(scene["target"], self.scale, self.origin)
        if target and not scene["annotations"]:
            self._ring(cr, target, COLORS["crimson"] if scene["alert"] else COLORS[scene["color"]], pulse)
        return False


if __name__ == "__main__":  # standalone: python3 linux/overlay_gtk.py
    import gi

    gi.require_version("Gtk", "3.0")
    from gi.repository import Gtk

    Overlay("ws://127.0.0.1:8765/ws").start()
    Gtk.main()
