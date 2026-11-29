"""BIP Linux shell: buddy panel, click-through overlay and push-to-talk.

- Panel: borderless, always-on-top pywebview (GTK/WebKit2) window titled "BIP" showing
  main's buddy-ui `?mode=overlay` when its dev server is up, else a minimal built-in
  prompt box (it talks to the engine through pywebview's js_api, so no CORS). It does not
  take focus on start.
- Overlay: full-screen click-through GTK window (overlay_gtk.py) drawing the pointer
  ring, Teach Mode arrows and the red safety freeze from the engine WebSocket. It shares
  pywebview's GTK main loop.
- Push-to-talk: hold Ctrl+Alt+Space (pynput) on X11. Wayland compositors do not hand
  global keys to clients, so there SIGUSR1 toggles recording; bind a desktop shortcut to
  `kill -USR1 $(cat $XDG_RUNTIME_DIR/bip-linux/shell.pid)` (docs/LINUX.md). Speech-to-text
  is local faster-whisper in the engine.

All work runs off the GTK thread (recording, STT, /api/command); GTK calls go back
through GLib.idle_add. Everything talks to 127.0.0.1 only.
"""

from __future__ import annotations

import io
import json
import os
import signal
import sys
import threading
import time
import urllib.error
import urllib.request
import wave
from pathlib import Path

if not sys.platform.startswith("linux"):
    raise SystemExit("bip_linux.py is the Linux shell; on macOS use ./start-sample.sh")

import numpy as np  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from overlay_gtk import Overlay  # noqa: E402

ENGINE_URL = os.environ.get("BIB_ENGINE_URL", "http://127.0.0.1:8765").rstrip("/")
WS_URL = ENGINE_URL.replace("http", "ws", 1) + "/ws"
UI_URL = os.environ.get("BIB_UI_URL", "http://127.0.0.1:5173/?mode=overlay")
PANEL_TITLE = "BIP"
PANEL_W, PANEL_H = 400, 440
SAMPLE_RATE = 16000
TAP_SEC = 0.3
MAX_RECORD_SEC = 15.0
STATE_DIR = Path(os.environ.get("XDG_RUNTIME_DIR") or Path.home() / ".local" / "state") / "bip-linux"
PID_FILE = STATE_DIR / "shell.pid"

FALLBACK_PANEL = """<!doctype html><html><body style="margin:0;background:#050506;color:#F4F1EA;
font:15px system-ui;display:flex;flex-direction:column;gap:12px;padding:20px;box-sizing:border-box;height:100vh">
<b style="font-size:18px">BIP</b><div id="s" style="opacity:.7">buddy-ui is not running
(npm ci in buddy-ui, then restart). Type a request:</div>
<input id="q" style="background:#141418;color:inherit;border:1px solid #2a2a30;border-radius:10px;padding:10px"
 placeholder="Ask BIP" autofocus>
<script>
q.onkeydown = async (e) => { if (e.key !== 'Enter' || !q.value.trim()) return;
  s.textContent = 'Thinking...'; const prompt = q.value; q.value = '';
  try { s.textContent = await window.pywebview.api.ask(prompt); }
  catch (err) { s.textContent = 'Engine unreachable: ' + err; } };
</script></body></html>"""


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


def send_ws(message: dict) -> None:
    """Fire-and-forget WebSocket message (listening state) to the engine."""
    try:
        from websockets.sync.client import connect

        with connect(WS_URL, open_timeout=2, close_timeout=1) as ws:
            ws.recv(timeout=2)  # hello event
            ws.send(json.dumps(message))
    except Exception as exc:
        print(f"[bip-linux] ws send failed: {exc}")


def pcm_to_wav(pcm: np.ndarray) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        wav.writeframes(pcm.astype("<i2").tobytes())
    return buffer.getvalue()


def ask_engine(text: str) -> dict:
    t0 = time.perf_counter()
    result = http_json("/api/command", {"prompt": text}, timeout=120)
    print(f"[bip-linux] command {round((time.perf_counter() - t0) * 1000)} ms: "
          f"{result.get('action')} -> {result.get('target_label')!r} (freeze={result.get('requires_confirmation')})")
    return result


class PanelApi:
    """js_api for the built-in panel: the page calls window.pywebview.api.ask(prompt)."""

    def ask(self, prompt: str) -> str:
        result = ask_engine(str(prompt)[:2000])
        return str(result.get("speech") or result.get("action") or "Done.")


class PushToTalk:
    """Hold-to-talk (key down/up) or toggle (SIGUSR1); one session at a time."""

    def __init__(self, panel: object) -> None:
        self.panel = panel
        self._busy = threading.Lock()
        self._stop = threading.Event()

    def start(self) -> None:
        # Taken here, not in the thread: X11 key auto-repeat must not queue duplicate sessions.
        if not self._busy.acquire(blocking=False):
            return
        self._stop.clear()
        threading.Thread(target=self._session, name="bip-ptt", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()

    def toggle(self) -> bool:
        if self._busy.locked():
            self.stop()
        else:
            self.start()
        return True  # keep the GLib signal source installed

    def _record(self) -> np.ndarray:
        import sounddevice as sd

        chunks: list[np.ndarray] = []

        def _callback(indata, _frames, _time, _status) -> None:
            chunks.append(indata.copy())

        started = time.monotonic()
        with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="int16", callback=_callback):
            while not self._stop.is_set() and time.monotonic() - started < MAX_RECORD_SEC:
                time.sleep(0.02)
        return np.concatenate(chunks).reshape(-1) if chunks else np.zeros(0, dtype=np.int16)

    def _session(self) -> None:
        try:
            pressed_at = time.monotonic()
            threading.Thread(target=send_ws, args=({"type": "voice_listening", "listening": True},),
                             daemon=True).start()
            try:
                pcm = self._record()
            except Exception as exc:
                send_ws({"type": "voice_listening", "listening": False, "transcript": f"Mic error: {exc}"})
                return
            if time.monotonic() - pressed_at < TAP_SEC or pcm.size < SAMPLE_RATE * TAP_SEC:
                send_ws({"type": "voice_listening", "listening": False})
                self.show_panel()  # tap: type instead of talk
                return
            self._ask_by_voice(pcm)
        finally:
            self._busy.release()

    def show_panel(self) -> None:
        from gi.repository import GLib

        def _show() -> bool:
            try:
                self.panel.show()  # type: ignore[attr-defined]
            except Exception:
                pass
            return False

        GLib.idle_add(_show)

    def _ask_by_voice(self, pcm: np.ndarray) -> None:
        t0 = time.perf_counter()
        try:
            stt = http_json("/api/voice/transcribe", data=pcm_to_wav(pcm), content_type="audio/wav", timeout=30)
        except Exception as exc:
            stt = {"ok": False, "error": str(exc)}
        text = str(stt.get("text") or "").strip()
        print(f"[bip-linux] stt {round((time.perf_counter() - t0) * 1000)} ms: {text!r} ({stt.get('error', 'ok')})")
        send_ws({"type": "voice_listening", "listening": False,
                 "transcript": text or "Sorry, I did not catch that."})
        if text:
            try:
                ask_engine(text)
            except Exception as exc:
                print(f"[bip-linux] command failed: {exc}")


def start_hold_hotkey(ptt: PushToTalk) -> object | None:
    """Ctrl+Alt+Space hold-to-talk via pynput on X11. None on Wayland or without pynput."""
    if os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland":
        return None  # XWayland would only see keys typed into X11 apps: use the SIGUSR1 shortcut
    try:
        from pynput import keyboard
    except Exception as exc:
        print(f"[bip-linux] global hotkey unavailable ({exc})")
        return None
    held: set[str] = set()
    names = {keyboard.Key.ctrl: "ctrl", keyboard.Key.ctrl_l: "ctrl", keyboard.Key.ctrl_r: "ctrl",
             keyboard.Key.alt: "alt", keyboard.Key.alt_l: "alt", keyboard.Key.alt_r: "alt",
             keyboard.Key.alt_gr: "alt", keyboard.Key.space: "space"}

    def on_press(key: object) -> None:
        name = names.get(key)  # type: ignore[call-overload]
        if name:
            held.add(name)
            if held >= {"ctrl", "alt", "space"}:
                ptt.start()

    def on_release(key: object) -> None:
        name = names.get(key)  # type: ignore[call-overload]
        if name:
            held.discard(name)
            ptt.stop()  # releasing any key of the chord ends the recording

    listener = keyboard.Listener(on_press=on_press, on_release=on_release)
    listener.daemon = True
    listener.start()
    return listener


def main() -> None:
    from gi.repository import GLib

    GLib.set_prgname("bip-shell")  # AT-SPI app name, so the engine never captures BIP itself
    import webview

    STATE_DIR.mkdir(parents=True, exist_ok=True)
    PID_FILE.write_text(str(os.getpid()))
    use_buddy_ui = url_is_up(UI_URL)
    page = {"url": UI_URL} if use_buddy_ui else {"html": FALLBACK_PANEL}
    panel = webview.create_window(
        PANEL_TITLE, **page, js_api=PanelApi(), width=PANEL_W, height=PANEL_H, x=40, y=40,
        frameless=True, on_top=True, focus=False, easy_drag=True, resizable=False, background_color="#050506",
    )
    ptt = PushToTalk(panel)

    def _after_start() -> None:
        # pywebview's GTK loop is running now; GTK objects must be created on it.
        GLib.idle_add(lambda: Overlay(WS_URL, on_alert=lambda alert: alert and ptt.show_panel()).start())
        GLib.idle_add(lambda: GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR1, ptt.toggle) and False)
        hotkey = start_hold_hotkey(ptt)
        how = "hold Ctrl+Alt+Space" if hotkey else f"bind a shortcut to: kill -USR1 $(cat {PID_FILE})"
        print(f"[bip-linux] ready ({os.environ.get('XDG_SESSION_TYPE', 'x11')}): {how} to talk, "
              f"panel={'buddy-ui' if use_buddy_ui else 'built-in'}")

    try:
        webview.start(_after_start, gui="gtk")
    finally:
        PID_FILE.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
