"""Offline end-to-end tests for BIP's `make_reel` video editing & animated captions skill."""

from __future__ import annotations

import asyncio
import json
import math
import subprocess
import sys
import wave
from pathlib import Path
from unittest.mock import AsyncMock, patch

import numpy as np
import pytest
from fastapi.testclient import TestClient

ENGINE_DIR = Path(__file__).resolve().parents[1]
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

import intent as intent_mod  # noqa: E402
import make_reel  # noqa: E402
import server  # noqa: E402


def _make_synthetic_clip(path: Path, *, color: str, duration: float = 3.0, tone_hz: int = 440) -> Path:
    """Create a tiny synthetic 640x360 H.264+AAC clip offline using ffmpeg."""
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"color=c={color}:s=640x360:d={duration:.2f}:r=24",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency={tone_hz}:duration={duration:.2f}:sample_rate=48000",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "96k",
            "-shortest",
            str(path),
        ],
        check=True,
    )
    return path


def _make_click_track_wav(path: Path, *, bpm: float = 120.0, duration: float = 8.0, sr: int = 22050) -> Path:
    """Generate a clean percussive 120 BPM click track WAV for deterministic beat-detector tests."""
    n_samples = int(duration * sr)
    buf = np.zeros(n_samples, dtype=np.float32)
    step = int(round((60.0 / bpm) * sr))
    burst_len = int(0.035 * sr)
    t = np.arange(burst_len, dtype=np.float32) / sr
    pulse = np.sin(2.0 * math.pi * 160.0 * t) * np.exp(-t * 60.0) * 0.85
    for pos in range(step // 2, n_samples - burst_len, step):
        buf[pos : pos + burst_len] += pulse
    pcm = np.clip(buf * 32767.0, -32767, 32767).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    return path


class TestReelPromptParsing:
    def test_recognizes_core_reel_and_caption_prompts(self) -> None:
        positives = [
            "BIP, cut my Miami trip into a 30-second reel with captions",
            "Make a 20s vacation reel with bold captions",
            "Add captions to my Miami trip video",
            "Trim my reel to 15 seconds",
            "Make it shorter",
            "Edit my beach clips into a highlight video",
        ]
        for prompt in positives:
            assert make_reel.is_reel_prompt(prompt), f"Expected reel prompt: {prompt!r}"
            classified = intent_mod.classify_turn(prompt)
            assert classified.kind == "action"
            assert classified.reason == "make_reel_skill"

    def test_ignores_normal_text_clipboard_commands(self) -> None:
        negatives = [
            "cut and paste this sentence into my email",
            "copy and paste the address",
            "open Safari",
            "what time is it",
        ]
        for prompt in negatives:
            assert not make_reel.is_reel_prompt(prompt), f"Unexpected reel match: {prompt!r}"

    def test_extracts_duration_captions_and_aspects(self) -> None:
        p1 = make_reel.parse_reel_prompt("BIP, cut my Miami trip into a 30-second reel with captions")
        assert p1.target_duration == 30.0
        assert p1.captions is True
        assert p1.aspects == ("9:16", "16:9")
        assert p1.topic == "Miami Trip"

        p2 = make_reel.parse_reel_prompt("Trim it to 12 seconds without captions and export only 9:16")
        assert p2.target_duration == 12.0
        assert p2.captions is False
        assert p2.aspects == ("9:16",)

        p3 = make_reel.parse_reel_prompt("Make it shorter")
        assert p3.target_duration == 15.0
        assert p3.shorter_requested is True


class TestBeatDetectionAndCaptionChunking:
    def test_detect_audio_beats_estimates_tempo(self, tmp_path: Path) -> None:
        wav = _make_click_track_wav(tmp_path / "click_120bpm.wav", bpm=120.0, duration=8.0)
        beats, bpm = make_reel.detect_audio_beats(wav, max_duration=8.0)
        assert len(beats) >= 10
        assert bpm is not None
        assert 112.0 <= bpm <= 128.0

    def test_group_words_flushes_at_cut_boundaries_and_tags_keywords(self) -> None:
        words = [
            make_reel.WordTimestamp("Look", 0.1, 0.4),
            make_reel.WordTimestamp("at", 0.4, 0.6),
            make_reel.WordTimestamp("Miami", 0.6, 1.0),
            make_reel.WordTimestamp("Best", 1.1, 1.4),
            make_reel.WordTimestamp("night", 1.4, 1.8),
            make_reel.WordTimestamp("ever!", 1.8, 2.2),
        ]
        chunks = make_reel.group_words_into_chunks(words, cut_boundaries=[1.05])
        assert len(chunks) == 2
        assert [w.text for w in chunks[0].words] == ["Look", "at", "Miami"]
        assert [w.text for w in chunks[1].words] == ["Best", "night", "ever!"]
        assert any(w.keyword for w in chunks[0].words)
        assert any(w.keyword for w in chunks[1].words)


class TestEndToEndOfflineReel:
    def test_make_reel_exports_both_aspects_with_captions_and_progress(self, tmp_path: Path) -> None:
        clips_dir = tmp_path / "clips"
        clips_dir.mkdir()
        _make_synthetic_clip(clips_dir / "01_miami_beach.mp4", color="0x2288cc", duration=3.0, tone_hz=440)
        _make_synthetic_clip(clips_dir / "02_ocean_drive_neon.mp4", color="0xcc2288", duration=3.0, tone_hz=520)
        _make_synthetic_clip(clips_dir / "03_neon_causeway_chase.mp4", color="0x112244", duration=3.0, tone_hz=600)

        music_wav = _make_click_track_wav(clips_dir / "synth_bed.wav", bpm=120.0, duration=8.0)
        out_dir = tmp_path / "out"

        progress_events: list[tuple[float, str]] = []

        async def _cb(pct: float, stage: str, _detail: str) -> None:
            progress_events.append((pct, stage))

        req = make_reel.ReelRequest(
            source_dir=str(clips_dir),
            output_dir=str(out_dir),
            target_duration=6.0,
            captions=True,
            music_path=str(music_wav),
            aspects=("9:16", "16:9"),
            open_result=False,
            language="en",
            title="Miami Trip",
            use_whisper=False,
        )
        res = asyncio.run(make_reel.run_make_reel(req, progress_cb=_cb))

        assert res.ok is True
        assert res.clips_found == 3
        assert res.clips_used == 3
        assert 5.4 <= res.actual_duration <= 6.6
        assert res.music_used == str(music_wav.resolve())
        assert res.beats_detected >= 10
        assert res.words_count >= 3
        assert res.srt_path and Path(res.srt_path).is_file()
        assert res.captions_json_path and Path(res.captions_json_path).is_file()

        # Verify monotonic notch progress events
        assert len(progress_events) >= 5
        assert progress_events[0][0] < progress_events[-1][0]
        assert progress_events[-1][0] == 1.0

        # Verify both 9:16 and 16:9 outputs with ffprobe
        v9 = make_reel.probe_clip(Path(res.outputs["9:16"]))
        v16 = make_reel.probe_clip(Path(res.outputs["16:9"]))
        assert (v9.width, v9.height) == (1080, 1920)
        assert (v16.width, v16.height) == (1920, 1080)
        assert v9.has_audio is True
        assert v16.has_audio is True


class TestServerMakeReelRouting:
    def test_skills_registry_lists_make_reel(self) -> None:
        with TestClient(server.app) as client:
            resp = client.get("/api/skills")
            assert resp.status_code == 200
            skills = resp.json().get("skills", [])
            ids = {s.get("id") for s in skills}
            assert "make-reel" in ids

    def test_api_skills_make_reel_dry_run_broadcasts_progress(self, tmp_path: Path) -> None:
        clips_dir = tmp_path / "clips"
        clips_dir.mkdir()
        _make_synthetic_clip(clips_dir / "01_miami_beach.mp4", color="0x2288cc", duration=3.0)
        _make_synthetic_clip(clips_dir / "02_rooftop_pool.mp4", color="0xee8833", duration=3.0)

        broadcasted: list[dict] = []

        async def _capture(payload: dict, *, update_last_event: bool = True) -> None:
            broadcasted.append(payload)

        with patch.object(server.hub, "broadcast", new=AsyncMock(side_effect=_capture)):
            with TestClient(server.app) as client:
                resp = client.post(
                    "/api/skills/make-reel",
                    json={
                        "prompt": "BIP, cut my Miami trip into a 5-second reel with captions",
                        "source_dir": str(clips_dir),
                        "output_dir": str(tmp_path / "out"),
                        "dry_run": True,
                        "open_result": False,
                        "voice_enabled": False,
                    },
                )
        assert resp.status_code == 200
        body = resp.json()
        assert body["ok"] is True
        assert body["action"] == "make_reel"
        assert body["skill"] == "make-reel"
        assert body["reel"]["clips_found"] == 2
        assert any(evt.get("type") == "reel_progress" for evt in broadcasted)
        assert any(evt.get("type") == "result" and evt.get("action") == "make_reel" for evt in broadcasted)

    def test_command_endpoint_routes_reel_prompt_offline(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        clips_dir = tmp_path / "clips"
        clips_dir.mkdir()
        _make_synthetic_clip(clips_dir / "01_miami_beach.mp4", color="0x2288cc", duration=3.0)
        monkeypatch.setenv("BIP_REEL_FOOTAGE_DIR", str(clips_dir))

        with TestClient(server.app) as client:
            resp = client.post(
                "/api/command",
                json={
                    "prompt": "BIP, cut my Miami trip into a 30-second reel with captions",
                    "dry_run": True,
                    "voice_enabled": False,
                },
            )
        assert resp.status_code == 200
        body = resp.json()
        assert body["ok"] is True
        assert body["action"] == "make_reel"
        assert body["routing_reason"] == "skill:make_reel"
        assert body["bytes_sent_cloud"] == 0
