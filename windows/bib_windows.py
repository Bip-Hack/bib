"""BIP Windows shell: buddy panel, click-through overlay and push-to-talk hotkey.

- Panel: borderless, always-on-top pywebview window titled "BIP" showing buddy-ui
  `?mode=overlay` when its dev server is up (else the built-in panel.html). It never
  steals focus; it is activated only when you tap the hotkey or a safety freeze needs
  the 2FA code typed.
- Overlay: full-screen click-through Tk layer (overlay_tk.py) drawing the pointer ring,
  Teach Mode arrows and the red safety freeze from the engine WebSocket.
- Hotkey: hold Ctrl+Alt+Space to talk (local faster-whisper in the engine), release to
  send; a quick tap brings the panel forward for typing.

All work runs off the GUI thread (hotkey callback, recording, STT, /api/command), so the
panel never freezes. Everything talks to 127.0.0.1 only.
"""

from __future__ import annotations

import ctypes
import io
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
import wave
from ctypes import wintypes
from pathlib import Path

if sys.platform != "win32":
    raise SystemExit("bib_windows.py is the Windows shell; on macOS use ./start-sample.sh")

# Physical pixels everywhere, matching the engine's UIA rects (set before any window exists).
try:
    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except Exception:
    pass

import keyboard  # noqa: E402
import numpy as np  # noqa: E402
import sounddevice as sd  # noqa: E402
import webview  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from overlay_tk import Overlay  # noqa: E402

HERE = Path(__file__).resolve().parent
ENGINE_URL = os.environ.get("BIB_ENGINE_URL", "http://127.0.0.1:8765").rstrip("/")
WS_URL = ENGINE_URL.replace("http", "ws", 1) + "/ws"
UI_URL = os.environ.get("BIB_UI_URL", "http://127.0.0.1:5173/?mode=overlay")
HOTKEY = os.environ.get("BIB_HOTKEY", "ctrl+alt+space")
PANEL_TITLE = "BIP"
PANEL_W, PANEL_H = 400, 440
SAMPLE_RATE = 16000
TAP_SEC = 0.3
MAX_RECORD_SEC = 15.0

user32 = ctypes.windll.user32
user32.FindWindowW.restype = wintypes.HWND
user32.GetForegroundWindow.restype = wintypes.HWND
VK_MENU, KEYEVENTF_KEYUP = 0x12, 0x0002
SM_CXSCREEN, SM_CYSCREEN = 0, 1
DWMWA_WINDOW_CORNER_PREFERENCE, DWMWCP_ROUND = 33, 2


def http_json(path: str, payload: dict | None = None, *, data: bytes | None = None,
              content_type: str = "application/json", timeout: float = 90.0) -> dict:
    body = data if data is not None else json.dumps(payload or {}).encode("utf-8")
    request = urllib.request.Request(ENGINE_URL + path, data=body, method="POST",
                                     headers={"Content-Type": content_type})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def url_is_up(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=1.5) as response:
            return response.status < 500
    except (urllib.error.URLError, OSError, ValueError):
        return False


def page_html(name: str, config: dict) -> str:
    """Inline a windows/*.html page with its config (pywebview mangles file:// URLs with queries)."""
    html = (HERE / name).read_text(encoding="utf-8")
    return html.replace("<script>", f"<script>window.BIB_CONFIG = {json.dumps(config)};", 1)


def foreground_pid() -> int | None:
    """PID of the app the user is looking at, or None if it is one of BIP's windows."""
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    title = ctypes.create_unicode_buffer(256)
    user32.GetWindowTextW(hwnd, title, 256)
    if title.value in (PANEL_TITLE, "BIP Overlay"):
        return None
    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value) or None


def dip_scale() -> float:
    """pywebview positions windows in DIPs; cursor and screen metrics here are physical."""
    try:
        return user32.GetDpiForSystem() / 96.0
    except Exception:
        return 1.0


def panel_origin_near_cursor() -> tuple[int, int]:
    """Top-left (in DIPs) that keeps the panel next to the cursor and fully on screen."""
    point = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(point))
    scale = dip_scale()
    screen_w = user32.GetSystemMetrics(SM_CXSCREEN) / scale
    screen_h = user32.GetSystemMetrics(SM_CYSCREEN) / scale
    x, y = point.x / scale + 24, point.y / scale + 24
    return int(max(0, min(x, screen_w - PANEL_W))), int(max(0, min(y, screen_h - PANEL_H - 48)))


def activate_panel() -> None:
    """Bring the no-activate panel forward so the user can type (prompt or 2FA code)."""
    hwnd = user32.FindWindowW(None, PANEL_TITLE)
    if not hwnd:
        return
    # A background process may only take the foreground right after a key event.
    user32.keybd_event(VK_MENU, 0, 0, 0)
    user32.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0)
    user32.SetForegroundWindow(hwnd)


def settle_panel(previous_foreground: int | None) -> None:
    """Round the panel corners and hand focus back to the app the user was in."""
    for _ in range(100):
        hwnd = user32.FindWindowW(None, PANEL_TITLE)
        if hwnd:
            break
        time.sleep(0.05)
    else:
        return
    pref = ctypes.c_int(DWMWCP_ROUND)
    ctypes.windll.dwmapi.DwmSetWindowAttribute(
        hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, ctypes.byref(pref), ctypes.sizeof(pref))
    time.sleep(0.4)  # WebView2 focuses itself once on first show
    if previous_foreground and user32.GetForegroundWindow() == hwnd:
        user32.SetForegroundWindow(previous_foreground)


def send_ws(message: dict) -> None:
    """Fire-and-forget WebSocket message (listening state) to the engine."""
    try:
        from websockets.sync.client import connect

        with connect(WS_URL, open_timeout=2, close_timeout=1) as ws:
            ws.recv(timeout=2)  # hello event
            ws.send(json.dumps(message))
    except Exception as exc:
        print(f"[bip-windows] ws send failed: {exc}")


ECHO_TAIL_SEC = 0.2  # speaker buffer plus room reverb after BIP stops talking


def echo_guard_seconds(ms_since_audio: float) -> float:
    """Mic audio to discard at the start of a push-to-talk so BIP does not hear its own voice."""
    return max(0.0, ECHO_TAIL_SEC - ms_since_audio / 1000.0)


def pcm_to_wav(pcm: np.ndarray) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        wav.writeframes(pcm.astype("<i2").tobytes())
    return buffer.getvalue()


class PushToTalk:
    def __init__(self, panel: webview.Window) -> None:
        self.panel = panel
        self._busy = threading.Lock()

    def on_hotkey(self) -> None:
        if self._busy.locked():
            return
        threading.Thread(target=self._session, name="bib-ptt", daemon=True).start()

    def _move_panel_near_cursor(self) -> None:
        try:
            self.panel.move(*panel_origin_near_cursor())
        except Exception:
            pass

    @staticmethod
    def _barge_in() -> float:
        """Silence BIP the moment the hotkey goes down; returns seconds of mic to drop (echo guard)."""
        try:
            status = http_json("/api/voice/stop", {}, timeout=2)
        except Exception:
            return 0.0
        return echo_guard_seconds(float(status.get("ms_since_audio", 1e9)))

    def _record_while_held(self) -> np.ndarray:
        chunks: list[np.ndarray] = []
        skip_samples = int(self._barge_in() * SAMPLE_RATE)

        def _callback(indata, _frames, _time, _status) -> None:
            chunks.append(indata.copy())

        started = time.monotonic()
        with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="int16", callback=_callback):
            while keyboard.is_pressed(HOTKEY) and time.monotonic() - started < MAX_RECORD_SEC:
                time.sleep(0.02)
        pcm = np.concatenate(chunks).reshape(-1) if chunks else np.zeros(0, dtype=np.int16)
        return pcm[skip_samples:]

    def _session(self) -> None:
        with self._busy:
            pid = foreground_pid()
            self._move_panel_near_cursor()
            pressed_at = time.monotonic()
            threading.Thread(target=send_ws, args=({"type": "voice_listening", "listening": True},),
                             daemon=True).start()
            try:
                pcm = self._record_while_held()
            except Exception as exc:
                send_ws({"type": "voice_listening", "listening": False, "transcript": f"Mic error: {exc}"})
                return
            if time.monotonic() - pressed_at < TAP_SEC or pcm.size < SAMPLE_RATE * TAP_SEC:
                send_ws({"type": "voice_listening", "listening": False})
                activate_panel()  # tap: type instead of talk
                return
            self.ask_by_voice(pcm, pid)

    def ask_by_voice(self, pcm: np.ndarray, pid: int | None) -> None:
        t0 = time.perf_counter()
        try:
            stt = http_json("/api/voice/transcribe", data=pcm_to_wav(pcm), content_type="audio/wav", timeout=30)
        except Exception as exc:
            stt = {"ok": False, "error": str(exc)}
        text = str(stt.get("text") or "").strip()
        print(f"[bip-windows] stt {round((time.perf_counter() - t0) * 1000)} ms: {text!r} "
              f"({stt.get('error', 'ok')})")
        # Off the critical path: the command (and BIP's reply) must not wait on this socket.
        threading.Thread(target=send_ws, args=({"type": "voice_listening", "listening": False,
                                                "transcript": text or "Sorry, I did not catch that."},),
                         daemon=True).start()
        if text:
            self.ask(text, pid)

    def ask(self, text: str, pid: int | None) -> None:
        payload: dict = {"prompt": text}
        if pid:
            payload["pid"] = pid
        t0 = time.perf_counter()
        try:
            result = http_json("/api/command", payload, timeout=120)
            print(f"[bip-windows] command {round((time.perf_counter() - t0) * 1000)} ms: "
                  f"{result.get('action')} -> {result.get('target_label')!r} "
                  f"(ax {result.get('ax_ms')} ms, llm {result.get('llm_ms')} ms, "
                  f"freeze={result.get('requires_confirmation')})")
        except Exception as exc:
            print(f"[bip-windows] command failed: {exc}")


def main() -> None:
    previous_foreground = user32.GetForegroundWindow()
    use_buddy_ui = url_is_up(UI_URL)
    page = {"url": UI_URL} if use_buddy_ui else {"html": page_html("panel.html", {"engine": ENGINE_URL})}
    x, y = panel_origin_near_cursor()
    panel = webview.create_window(
        PANEL_TITLE, **page, width=PANEL_W, height=PANEL_H, x=x, y=y, frameless=True, on_top=True, focus=False, easy_drag=True,
        resizable=False, background_color="#050506",
    )
    ptt = PushToTalk(panel)
    Overlay(WS_URL, on_alert=lambda alert: alert and activate_panel()).start()

    def _after_start() -> None:
        settle_panel(previous_foreground)
        keyboard.add_hotkey(HOTKEY, ptt.on_hotkey, suppress=True, trigger_on_release=False)
        print(f"[bip-windows] ready: hold {HOTKEY} to talk, panel={'buddy-ui' if use_buddy_ui else 'built-in'}")

    webview.start(_after_start)
    keyboard.unhook_all()


if __name__ == "__main__":
    main()
