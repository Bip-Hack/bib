"""Tests for User-to-AI Spatial Lasso AX bounding-box matching and progressive voice-synced Teach Mode."""

from __future__ import annotations

import atexit
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

_PYTEST_CHDB_DIR = tempfile.mkdtemp(prefix="plov_pytest_lasso_chdb_")
os.environ.setdefault("PLOV_CHDB_DIR", _PYTEST_CHDB_DIR)
os.environ.setdefault("PLOV_CHDB_PATH", _PYTEST_CHDB_DIR)
atexit.register(lambda: shutil.rmtree(_PYTEST_CHDB_DIR, ignore_errors=True))

ENGINE_DIR = Path(__file__).resolve().parent.parent
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

import agent_desktop  # noqa: E402
import lasso  # noqa: E402
import server  # noqa: E402
import teach  # noqa: E402
from telemetry import TelemetryStore  # noqa: E402
from voice import HybridVoiceDaemon  # noqa: E402

SAMPLE_AX_ELEMENTS: list[dict[str, Any]] = [
    # Huge enclosing container that a naive overlap check might erroneously prefer
    {"id": 1, "role": "AXScrollArea", "title": "Main Content", "x": 40, "y": 60, "w": 1100, "h": 760, "enabled": True},
    {"id": 2, "role": "AXButton", "title": "Share", "x": 510, "y": 112, "w": 84, "h": 32, "enabled": True},
    {"id": 3, "role": "AXButton", "title": "Export as PDF", "x": 620, "y": 112, "w": 132, "h": 32, "enabled": True},
    {"id": 4, "role": "AXButton", "title": "Save", "x": 780, "y": 112, "w": 76, "h": 32, "enabled": True},
    {"id": 5, "role": "AXButton", "title": "Hidden Zero", "x": 510, "y": 112, "w": 0, "h": 0, "enabled": True},
]


def test_match_lasso_prefers_specific_circled_button_over_enclosing_container() -> None:
    # Loose hand-drawn circle roughly around "Export as PDF" (620..752, 112..144)
    drawn_lasso = {"x": 598, "y": 96, "w": 178, "h": 68}
    match = lasso.match_lasso_to_ax_elements(drawn_lasso, SAMPLE_AX_ELEMENTS)
    assert match is not None
    assert match["target_id"] == 3
    assert match["target_label"] == "Export as PDF"
    assert match["target_rect"] == {"x": 620, "y": 112, "w": 132, "h": 32}

    hint = lasso.format_lasso_prompt_hint(match)
    assert "#3" in hint
    assert "Export as PDF" in hint


def test_match_lasso_falls_back_to_nearest_control_when_slightly_offset() -> None:
    # User circled just below "Share" without direct pixel overlap
    near_lasso = {"x": 520, "y": 156, "w": 64, "h": 40}
    match = lasso.match_lasso_to_ax_elements(near_lasso, SAMPLE_AX_ELEMENTS)
    assert match is not None
    assert match["target_id"] == 2
    assert match["target_label"] == "Share"


def test_lasso_voice_stream_turn_emits_lasso_matched_and_grounded_reply(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PLOV_AX_BACKEND", "plov-ax")
    test_store = TelemetryStore(db_dir=tmp_path / "lasso_voice_chdb", database="plov_test_lasso")
    test_voice = HybridVoiceDaemon(mode="offline_phonon", enabled=False)

    class _StubAXAdapter(agent_desktop.AgentDesktopAdapter):
        async def snapshot_async(self, **_kwargs: Any) -> dict[str, Any]:
            return {
                "ok": True,
                "trusted": True,
                "backend": "plov-ax",
                "capture_ms": 14.0,
                "app": {"name": "Preview", "pid": 4242},
                "window": {"title": "Pitch.pdf", "x": 40, "y": 60, "w": 1100, "h": 760},
                "elements": SAMPLE_AX_ELEMENTS,
            }

    captured_contexts: list[str | None] = []

    async def _fake_voice_tokens(
        _client: Any, _prompt: str, *, screen_context: str | None = None, **_kwargs: Any
    ):
        captured_contexts.append(screen_context)
        yield "That's the Export as PDF button. "
        yield "Click it to save locally."

    monkeypatch.setattr(server, "telemetry_store", test_store)
    monkeypatch.setattr(server, "voice_daemon", test_voice)
    monkeypatch.setattr(server, "ax_adapter", _StubAXAdapter())
    monkeypatch.setattr(server, "iter_local_voice_tokens", _fake_voice_tokens)

    try:
        with TestClient(server.app) as client:
            resp = client.post(
                "/api/voice/stream-turn",
                json={
                    "prompt": "What is this button over here?",
                    "lasso_rect": {"x": 604, "y": 100, "w": 168, "h": 60},
                    "play": False,
                    "stream": True,
                },
            )
            assert resp.status_code == 200
            events = [
                json.loads(line.removeprefix("data:").strip())
                for line in resp.text.splitlines()
                if line.startswith("data:")
            ]
            lasso_evts = [e for e in events if e.get("type") == "lasso_matched"]
            assert len(lasso_evts) == 1
            assert lasso_evts[0]["target_label"] == "Export as PDF"
            assert lasso_evts[0]["target_rect"] == {"x": 620, "y": 112, "w": 132, "h": 32}

            done_evt = next(e for e in events if e.get("type") == "done")
            assert done_evt["target_label"] == "Export as PDF"
            assert "Export as PDF" in done_evt["text"]
            assert captured_contexts and "Export as PDF" in (captured_contexts[0] or "")
    finally:
        test_store.close()


def test_teach_progressive_voice_sync_emits_beat_by_beat_ws_events(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PLOV_AX_BACKEND", "plov-ax")
    test_store = TelemetryStore(db_dir=tmp_path / "teach_beat_chdb", database="plov_test_beats")

    class _FakeStreamingSession:
        def __init__(self, on_audio_start: Any) -> None:
            self._on_audio_start = on_audio_start
            self.enqueued: list[str] = []

        def enqueue(self, sentence: str) -> bool:
            self.enqueued.append(sentence)
            return True

        def finish(self) -> None:
            for idx, sentence in enumerate(self.enqueued):
                if self._on_audio_start is not None:
                    self._on_audio_start(idx, sentence, "offline_phonon", 42.0)

    class _FakeVoiceDaemon(HybridVoiceDaemon):
        def __init__(self) -> None:
            super().__init__(mode="offline_phonon", enabled=True)
            self.sessions: list[_FakeStreamingSession] = []

        def begin_streaming_session(
            self,
            *,
            play: bool = True,
            on_audio_start: Any = None,
        ) -> Any:
            sess = _FakeStreamingSession(on_audio_start)
            self.sessions.append(sess)
            return sess

        def speak_nonblocking(self, text: str, *, play: bool = True) -> Any:
            return None

    class _StubAXAdapter(agent_desktop.AgentDesktopAdapter):
        async def snapshot_async(self, **_kwargs: Any) -> dict[str, Any]:
            return {
                "ok": True,
                "trusted": True,
                "backend": "plov-ax",
                "capture_ms": 12.0,
                "app": {"name": "Preview", "pid": 4242},
                "window": {"title": "Pitch.pdf", "x": 40, "y": 60, "w": 1100, "h": 760},
                "elements": SAMPLE_AX_ELEMENTS,
            }

    async def _fake_teach_llm(
        _client: Any, _prompt: str, _ax_data: dict[str, Any], max_steps: int = 4
    ) -> tuple[dict[str, Any], float, str]:
        return (
            {
                "goal_summary": "Share and save PDF",
                "steps": [
                    {"target_id": 2, "verb": "Click", "label": "Share", "kind": "ring"},
                    {"target_id": 3, "verb": "Choose", "label": "Export as PDF", "kind": "spotlight"},
                    {"target_id": 4, "verb": "Click", "label": "Save", "kind": "ring"},
                ][:max_steps],
            },
            120.0,
            "Qwen3.5-2B-Q4_K_M",
        )

    fake_voice = _FakeVoiceDaemon()
    monkeypatch.setattr(server, "telemetry_store", test_store)
    monkeypatch.setattr(server, "voice_daemon", fake_voice)
    monkeypatch.setattr(server, "ax_adapter", _StubAXAdapter())
    monkeypatch.setattr(server, "query_local_llm_teach", _fake_teach_llm)
    server.teach_sessions.clear()

    try:
        with TestClient(server.app) as client:
            with client.websocket_connect("/ws") as ws:
                hello = ws.receive_json()
                assert hello["type"] == "connected"

                resp = client.post(
                    "/api/teach",
                    json={"prompt": "How do I share and export as PDF?", "voice_enabled": True},
                )
                assert resp.status_code == 200
                body = resp.json()
                assert body["progressive_reveal"] is True
                assert body["revealed_beat_count"] == 1
                assert body["narration_beat"] == 0
                assert all("beat_index" in ann and "reveal_delay_ms" in ann for ann in body["annotations"])

                # WS emits: teach_planning -> teach (beat 0) -> teach_beat 0, 1, 2 synced to spoken sentences!
                received = [ws.receive_json() for _ in range(5)]
                actions = [m.get("action") for m in received]
                assert actions[0] == "teach_planning"
                assert actions[1] == "teach"
                beat_msgs = [m for m in received if m.get("action") == "teach_beat"]
                assert len(beat_msgs) == 3
                assert [m["narration_beat"] for m in beat_msgs] == [0, 1, 2]
                assert [m["revealed_beat_count"] for m in beat_msgs] == [1, 2, 3]
                assert [m["target_label"] for m in beat_msgs] == ["Share", "Export as PDF", "Save"]
                assert fake_voice.sessions and len(fake_voice.sessions[0].enqueued) == 3
    finally:
        server.teach_sessions.clear()
        test_store.close()
