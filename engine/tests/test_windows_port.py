"""Windows port: UIA tree -> Contract v2 mapping, native guards and platform switches.

The UIA tree is mocked, so the mapping tests run anywhere; tests that exercise the
win32 branches of `server.py` / `voice.py` are skipped on other platforms.
"""

from __future__ import annotations

import asyncio
import io
import sys
import wave
from pathlib import Path
from typing import Any

import numpy as np
import pytest

ENGINE_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = ENGINE_DIR.parent
for path in (ENGINE_DIR, REPO_ROOT / "windows"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import ax_windows as ax  # noqa: E402
import voice_windows  # noqa: E402
from agent_desktop import _normalize_plov_ax_snapshot  # noqa: E402

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="exercises the win32 branch")


class FakeNode:
    """Stand-in for a cached IUIAutomationElement."""

    def __init__(self, control_type: int, name: str = "", rect=(0, 0, 0, 0), *, children=None,
                 enabled: bool = True, password: bool = False, offscreen: bool = False,
                 value: str = "", automation_id: str = "", help_text: str = "") -> None:
        self.control_type = control_type
        self.name = name
        self.rect = rect
        self.enabled = enabled
        self.is_password = password
        self.offscreen = offscreen
        self.automation_id = automation_id
        self.help_text = help_text
        self._value = value
        self._children = children or []
        self.value_reads = 0

    def children(self) -> list["FakeNode"]:
        return self._children

    def value(self) -> str:
        if self.is_password:
            raise AssertionError("password field value must never be read")
        self.value_reads += 1
        return self._value


def explorer_like_tree() -> tuple[FakeNode, FakeNode]:
    password = FakeNode(ax.UIA_EDIT, "", (300, 60, 500, 90), password=True)
    toolbar = FakeNode(ax.UIA_TOOLBAR, "Command Bar", (0, 40, 1000, 100), children=[
        FakeNode(ax.UIA_BUTTON, "New", (10, 50, 80, 90)),
        FakeNode(ax.UIA_BUTTON, "Delete", (90, 50, 160, 90)),
        FakeNode(ax.UIA_BUTTON, "", (170, 50, 200, 90)),  # unlabelled button: dropped
        password,
        FakeNode(ax.UIA_EDIT, "", (520, 60, 700, 90), value="notes.txt"),
    ])
    nav = FakeNode(ax.UIA_TREE, "Navigation Pane", (0, 100, 200, 700), children=[
        # Zero-size XAML tree root that still holds visible children.
        FakeNode(ax.UIA_TREEITEM, "Desktop", (0, 0, 0, 0), children=[
            FakeNode(ax.UIA_TREEITEM, "Downloads (pinned)", (20, 300, 180, 330)),
        ]),
    ])
    files = FakeNode(ax.UIA_LIST, "Items View", (200, 100, 1000, 700), children=[
        FakeNode(ax.UIA_LISTITEM, "report.pdf", (210, 110, 990, 140)),
        FakeNode(ax.UIA_LISTITEM, "scrolled-away.png", (210, 900, 990, 930), offscreen=True),
        FakeNode(ax.UIA_LISTITEM, "outside-window.png", (1200, 110, 1500, 140)),
        FakeNode(ax.UIA_TEXT, "", (210, 150, 400, 170)),  # empty static text: dropped
        FakeNode(ax.UIA_TEXT, "2 items", (210, 650, 300, 670)),
    ])
    window = FakeNode(ax.UIA_WINDOW, "Home - File Explorer", (0, 0, 1000, 700), children=[toolbar, nav, files])
    return window, password


def test_uia_tree_maps_to_plov_ax_elements() -> None:
    root, _password = explorer_like_tree()
    elements, visited = ax.collect_elements(root, max_nodes=150, max_elements=60)
    titles = [(el["role"], el["title"]) for el in elements]

    assert ("AXButton", "New") in titles
    assert ("AXButton", "Delete") in titles
    assert ("AXSecureTextField", "Password") in titles
    assert ("AXTextField", "notes.txt") in titles
    assert ("AXRow", "Downloads (pinned)") in titles
    assert ("AXRow", "report.pdf") in titles
    assert ("AXStaticText", "2 items") in titles
    for dropped in ("scrolled-away.png", "outside-window.png", "Home - File Explorer", "Desktop"):
        assert dropped not in [t for _r, t in titles]
    assert [el["id"] for el in elements] == list(range(1, len(elements) + 1))
    assert set(elements[0]) == {"id", "role", "title", "x", "y", "w", "h", "enabled"}
    new_button = next(el for el in elements if el["title"] == "New")
    assert (new_button["x"], new_button["y"], new_button["w"], new_button["h"]) == (10, 50, 70, 40)
    assert visited <= 150


def test_contract_v2_pruning_matches_mac_shape() -> None:
    import server

    root, _password = explorer_like_tree()
    elements, visited = ax.collect_elements(root)
    dump = {"ok": True, "trusted": True, "capture_ms": 12.5, "nodes_visited": visited,
            "app": {"name": "File Explorer", "bundle_id": "explorer.exe", "pid": 42},
            "window": {"title": "Home - File Explorer", "x": 0, "y": 0, "w": 1000, "h": 700},
            "elements": elements, "error": None}
    snapshot = _normalize_plov_ax_snapshot(dump, latency_ms=12.5)
    pruned = server.prune_elements_contract_v2(snapshot["elements"])

    assert all(set(item) == {"id", "role", "title"} for item in pruned)
    assert {"role": "AXSecureTextField", "title": "Password"} in [
        {"role": p["role"], "title": p["title"]} for p in pruned
    ]
    contract = server.serialize_screen_contract_v2(snapshot, "where is my Downloads folder?")
    assert '"app_name":"File Explorer"' in contract
    assert "Downloads (pinned)" in contract


def test_bfs_budget_keeps_chromium_sized_trees_bounded() -> None:
    buttons = [FakeNode(ax.UIA_BUTTON, f"Link {i}", (10, 10 + i, 90, 30 + i)) for i in range(2000)]
    groups = [FakeNode(ax.UIA_GROUP, "", (0, 0, 1000, 3000), children=buttons[i::20]) for i in range(20)]
    root = FakeNode(ax.UIA_WINDOW, "Chrome", (0, 0, 1000, 3000), children=groups)
    elements, visited = ax.collect_elements(root, max_nodes=150, max_elements=60)
    assert len(elements) == 60
    assert visited <= 150


@pytest.mark.parametrize(
    "args",
    [
        ["hotkey", "alt+f4"],
        ["hotkey", "shift+delete"],
        ["hotkey", "cmd+q"],
        ["hotkey", "option+f4"],
        ["hotkey", "F4 + Alt"],
        ["hotkey", "Del+Shift"],
        ["hotkey", "control+q"],
        ["hotkey", "alt+f4+ctrl"],
        ["click", "10", "20", "--label", "--confirmed", "--label", "Delete"],
        ["type", "rm", "-rf", "/"],
        ["click", "10", "20", "--label", "Empty Recycle Bin"],
    ],
)
def test_native_layer_refuses_destructive_actions_without_confirmation(args: list[str]) -> None:
    code, out = ax.run_command_sync(args)
    assert code == 2
    assert out["blocked"] is True and out["ok"] is False
    assert set(out) >= {"ok", "action", "blocked", "reason", "matched_label", "duration_ms"}


def test_type_flags_match_plov_ax_contract() -> None:
    text, focus, replace, confirmed = ax.parse_type_args(
        ["type", "hello", "world", "--focus", "120", "48", "--pid", "4242", "--replace"])
    assert (text, focus, replace, confirmed) == ("hello world", (120.0, 48.0), True, False)
    code, out = ax.run_command_sync(["type", "rm -rf /", "--focus", "1", "2", "--pid", "7"])
    assert code == 2 and out["blocked"] is True


def test_flag_lookalikes_never_confirm() -> None:
    _text, _focus, _replace, confirmed = ax.parse_type_args(["type", "--confirmed"])
    assert confirmed is False
    assert ax.parse_type_args(["type", "rm -rf /", "--confirmed"])[3] is True
    code, out = ax.run_command_sync(["type", "rm -rf ~", "--focus", "--confirmed", "5"])
    assert code == 2 and out["blocked"] is True
    assert ax.canonical_combo("Option+F4") == ax.canonical_combo("alt+f4") == "alt+f4"
    assert ax.parse_chord("ctrl+a+delete") is None  # more than one key is refused, not guessed
    assert ax.parse_chord("ctrl+bogus") is None
    code, out = ax.run_command_sync(["hotkey", "ctrl+a+delete"])
    assert code == 1 and out["ok"] is False and out["blocked"] is False


def test_wav_decoder_rejects_hostile_headers() -> None:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(1000)
        wav.writeframes(bytes(20))
    with pytest.raises(ValueError):
        voice_windows.wav_to_float32_16k(buffer.getvalue())
    assert voice_windows.transcribe_audio(b"not a wav at all")["ok"] is False


def test_run_command_async_wrapper_and_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ax, "run_command_sync", lambda args: (0, {"ok": True, "echo": args}))
    code, out = asyncio.run(ax.run_command(["dump", "--max-nodes", "150"]))
    assert code == 0 and out["echo"] == ["dump", "--max-nodes", "150"]

    import time as _time

    monkeypatch.setattr(ax, "run_command_sync", lambda args: (_time.sleep(0.5), (0, {}))[1])
    code, out = asyncio.run(ax.run_command(["hotkey", "ctrl+c"], timeout_sec=0.05))
    assert code == 124 and out["ok"] is False


@windows_only
def test_server_routes_ax_commands_to_uia_on_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    import server

    calls: list[list[str]] = []

    async def fake_run(args: list[str], timeout_sec: float = 5.0) -> tuple[int, dict[str, Any]]:
        calls.append(args)
        return 0, {"ok": True, "trusted": True, "app": {"name": "File Explorer"}}

    monkeypatch.setattr(ax, "run_command", fake_run)
    code, out = asyncio.run(server.run_ax_command(["status"]))
    assert code == 0 and out["app"]["name"] == "File Explorer"
    assert calls == [["status"]]
    assert "alt+f4" in server.DESTRUCTIVE_HOTKEYS
    assert server._find_destructive_keyword("empty the recycle bin") == "recycle bin"


@windows_only
def test_voice_uses_sapi_when_phonon_is_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    import voice

    spoken: list[str] = []

    def fake_speak(text: str, is_cancelled) -> bool:
        spoken.append(text)
        return True

    monkeypatch.setattr(voice, "ptts", None)
    # The SAPI layer is faked below, so the real comtypes package is not needed.
    monkeypatch.setattr(voice_windows, "sapi_available", lambda: True)
    monkeypatch.setattr(voice.HybridVoiceDaemon, "online_configured", property(lambda _self: False))
    monkeypatch.setattr(voice_windows, "speak_blocking", fake_speak)
    daemon = voice.HybridVoiceDaemon(enabled=True)
    result = asyncio.run(daemon.speak("Downloads is right here."))
    assert result["played"] is True
    assert spoken == ["Downloads is right here."]
    assert daemon.get_status()["offline_ready"] is True


@windows_only
def test_sapi_playback_honours_barge_in(monkeypatch: pytest.MonkeyPatch) -> None:
    import time as _time

    import voice

    def slow_speak(text: str, is_cancelled) -> bool:
        while not is_cancelled():
            _time.sleep(0.01)
        return False

    monkeypatch.setattr(voice, "ptts", None)
    # The SAPI layer is faked below, so the real comtypes package is not needed.
    monkeypatch.setattr(voice_windows, "sapi_available", lambda: True)
    monkeypatch.setattr(voice.HybridVoiceDaemon, "online_configured", property(lambda _self: False))
    monkeypatch.setattr(voice_windows, "speak_blocking", slow_speak)
    daemon = voice.HybridVoiceDaemon(enabled=True)

    async def scenario() -> dict[str, Any]:
        task = asyncio.create_task(daemon.speak("A long sentence that gets interrupted."))
        await asyncio.sleep(0.1)
        daemon.stop_playback()
        return await task

    result = asyncio.run(scenario())
    assert result["played"] is False and result["cancelled"] is True


@windows_only
def test_transcribe_uses_faster_whisper_without_whisper_cli(monkeypatch: pytest.MonkeyPatch) -> None:
    import voice

    monkeypatch.setattr(voice, "discover_whisper_cli", lambda: (None, None))
    monkeypatch.setattr(voice_windows, "transcribe_audio",
                        lambda audio, language="auto": {"ok": True, "provider": "faster_whisper", "text": "hi"})
    daemon = voice.HybridVoiceDaemon(enabled=False)
    result = asyncio.run(daemon.transcribe_local_whisper(b"RIFFxxxxWAVE"))
    assert result == {"ok": True, "provider": "faster_whisper", "text": "hi"}


def test_wav_decoder_downmixes_and_resamples() -> None:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(48000)
        wav.writeframes(np.full((48000, 2), 16384, dtype="<i2").tobytes())
    audio = voice_windows.wav_to_float32_16k(buffer.getvalue())
    assert audio.dtype == np.float32
    assert abs(audio.size - 16000) <= 1
    assert np.allclose(audio, 0.5, atol=1e-3)


def test_most_natural_voice_wins() -> None:
    names = ["Microsoft David Desktop", "Microsoft Zira", "Microsoft Mark", "Microsoft Aria (Natural)"]
    assert min(names, key=voice_windows.voice_score) == "Microsoft Aria (Natural)"
    assert min(names[:3], key=voice_windows.voice_score) == "Microsoft Mark"
    assert min(names, key=lambda n: voice_windows.voice_score(n, "zira")) == "Microsoft Zira"


def test_overlay_scene_reducer() -> None:
    pytest.importorskip("tkinter")
    from overlay_tk import scene_from_event

    empty = {"target": None, "annotations": [], "alert": False, "color": "", "until": 0.0}
    point = scene_from_event({"type": "result", "beam": "done", "action": "point",
                              "target_rect": {"x": 1, "y": 2, "w": 3, "h": 4}}, empty, now=100.0)
    assert point["target"] == {"x": 1, "y": 2, "w": 3, "h": 4} and point["until"] > 100.0

    frozen = scene_from_event({"type": "result", "beam": "alert", "action": "confirm_2fa",
                               "requires_confirmation": True}, point, now=101.0)
    assert frozen["alert"] is True

    verified = scene_from_event({"type": "twofa", "requires_confirmation": False, "verified": True},
                                frozen, now=102.0)
    assert verified["alert"] is False

    teach = scene_from_event({"type": "result", "beam": "active", "action": "teach", "teach_session_id": "t1",
                              "annotations": [{"type": "ring", "rect": {"x": 0, "y": 0, "width": 9, "height": 9}}]},
                             empty, now=0.0)
    assert teach["annotations"] and teach["until"] >= 60.0
    assert scene_from_event({"type": "voice_listening", "listening": True}, teach, now=1.0) is teach


def _wav_bytes(seconds: float = 0.5, rate: int = 24000) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(bytes(int(seconds * rate) * 2))
    return buffer.getvalue()


def test_streaming_wav_header_is_repaired_before_playback() -> None:
    # Gradium Realtime streams WAV with "unknown length" sizes (0xFFFFFFFF).
    streamed = bytearray(_wav_bytes(0.5))
    streamed[4:8] = (0xFFFFFFFF).to_bytes(4, "little")
    streamed[40:44] = (0xFFFFFFFF).to_bytes(4, "little")
    fixed, seconds = voice_windows.normalize_wav(bytes(streamed))
    assert abs(seconds - 0.5) < 1e-3
    with wave.open(io.BytesIO(fixed), "rb") as wav:
        assert wav.getnframes() == 12000


@windows_only
def test_gradium_realtime_is_the_primary_windows_voice(monkeypatch: pytest.MonkeyPatch) -> None:
    import voice

    played: list[int] = []
    monkeypatch.setattr(voice.HybridVoiceDaemon, "online_configured", property(lambda _self: True))
    monkeypatch.setattr(voice_windows, "play_wav_blocking", lambda wav, cancelled: played.append(len(wav)) or True)
    monkeypatch.setattr(voice_windows, "speak_blocking",
                        lambda text, cancelled: pytest.fail("SAPI must not speak when Gradium works"))
    daemon = voice.HybridVoiceDaemon(mode="auto", enabled=True)

    async def fake_gradium(text: str, **_kw: Any) -> bytes:
        return _wav_bytes(0.2)

    monkeypatch.setattr(daemon, "_synth_gradium_realtime", fake_gradium)
    result = asyncio.run(daemon.speak("Downloads is right here."))
    assert result["provider"] == "online_gradium" and result["played"] is True
    assert played and daemon.get_status()["active_provider"] == "online_gradium"


@windows_only
def test_sapi_is_last_resort_and_logged(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    import voice

    spoken: list[str] = []
    monkeypatch.setattr(voice, "ptts", None)
    # The SAPI layer is faked below, so the real comtypes package is not needed.
    monkeypatch.setattr(voice_windows, "sapi_available", lambda: True)
    monkeypatch.setattr(voice.HybridVoiceDaemon, "online_configured", property(lambda _self: True))
    monkeypatch.setattr(voice_windows, "_sapi_fallback_logged", False)
    monkeypatch.setattr(voice_windows, "_thread_voice", lambda: _FakeSapi(spoken))
    daemon = voice.HybridVoiceDaemon(mode="auto", enabled=True)

    async def offline_gradium(text: str, **_kw: Any) -> bytes:
        raise OSError("network unreachable")

    monkeypatch.setattr(daemon, "_synth_gradium_realtime", offline_gradium)
    result = asyncio.run(daemon.speak("Safety hold."))
    assert result["played"] is True and spoken == ["Safety hold."]
    assert "last-resort fallback" in capsys.readouterr().out


class _FakeSapi:
    def __init__(self, spoken: list[str]) -> None:
        self.spoken = spoken

    def Speak(self, text: str, _flags: int) -> None:  # noqa: N802 (COM casing)
        if text:
            self.spoken.append(text)

    def WaitUntilDone(self, _ms: int) -> bool:  # noqa: N802
        return True
