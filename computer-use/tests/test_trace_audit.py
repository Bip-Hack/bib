"""Unit and CLI tests for the Live Trace Forensic Auditor (`scripts/trace_audit.py`)."""

from __future__ import annotations

import json
import pathlib
import subprocess
import sys
from typing import Any

import pytest

from scripts import trace_audit


def _write_jsonl(path: pathlib.Path, rows: list[dict[str, Any] | str]) -> pathlib.Path:
    lines = [row if isinstance(row, str) else json.dumps(row) for row in rows]
    path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    return path


def _session_start(
    ts: str = "2026-11-29T00:10:00.000+00:00",
    *,
    socket: str = "/Users/andrii/Library/Caches/Bip/ui.sock",
    native_socket: str = "/Users/andrii/Library/Caches/Bip/native.sock",
    model_path: str = "/Users/andrii/models/distil_iter3_qwen35_2b/mlx/q8-g64",
    model_label: str = "distil_iter3_qwen35_2b/q8-g64",
    mode: str = "auto",
    offline: bool = False,
    no_mic: bool = False,
    no_tts: bool = False,
) -> dict[str, Any]:
    return {
        "ts": ts,
        "event_type": "session_start",
        "socket": socket,
        "native_socket": native_socket,
        "model_path": model_path,
        "model_label": model_label,
        "mode": mode,
        "offline": offline,
        "voice_id": "CUBXfiuKCI89YAL4",
        "no_mic": no_mic,
        "no_tts": no_tts,
    }


def _turn(
    *,
    ts: str = "2026-11-29T00:10:05.000+00:00",
    turn_id: str = "t_001",
    utterance: str = "open Safari",
    stt_ms: float = 120.0,
    ax_ms: float = 12.5,
    llm_ms: float = 240.0,
    exec_ms: float = 45.0,
    tts_ttfb_ms: float = 180.0,
    total_ms: float = 520.0,
    front_app: str = "Finder",
    screen_elements_count: int = 10,
    steps: list[dict[str, Any]] | None = None,
    status: str = "ok",
    awaiting_confirm: bool = False,
    offline: bool = False,
    model_label: str = "distil_iter3_qwen35_2b/q8-g64",
) -> dict[str, Any]:
    if steps is None:
        steps = [
            {
                "step": 1,
                "tool": "open_app",
                "args": {"app": "Safari"},
                "validation_ok": True,
                "validation_error": "",
                "safety_tier": "SAFE",
                "decision_reason": "Safe tool",
                "alerts": [],
                "outcome": "ok",
                "exec_ms": exec_ms,
                "detail": "native:open_app",
                "bytes_uploaded": 0,
                "redacted_pii_boxes": 0,
            }
        ]
    return {
        "ts": ts,
        "event_type": "turn",
        "turn_id": turn_id,
        "utterance_raw": utterance,
        "utterance_resolved": utterance,
        "stt_ms": stt_ms,
        "context": {
            "front_app": front_app,
            "window_id": 100,
            "window_title": "Main",
            "active_url": "",
            "snapshot_id": "snap_1",
            "ax_ms": ax_ms,
            "context_line": f"front_app={front_app}",
            "recent_apps": [front_app],
            "screen_elements_count": screen_elements_count,
            "screen_elements": [],
        },
        "model": {
            "label": model_label,
            "offline": offline,
            "llm_ms": llm_ms,
            "prefill_hidden_ms": 0.0,
            "cache_hit": False,
            "raw_output": "",
            "plain_text": "",
            "parsed_tool_calls": [
                {"name": s["tool"], "arguments": s.get("args", {})} for s in steps
            ],
        },
        "steps": steps,
        "spoken_ack": "Done.",
        "tts_ttfb_ms": tts_ttfb_ms,
        "exec_ms": exec_ms,
        "total_post_release_ms": total_ms,
        "bytes_uploaded": 0,
        "redacted_pii_boxes": 0,
        "status": status,
        "awaiting_confirm": awaiting_confirm,
    }


def test_validate_trace_path_errors(tmp_path: pathlib.Path) -> None:
    with pytest.raises(ValueError):
        trace_audit.validate_trace_path("")
    with pytest.raises(ValueError):
        trace_audit.validate_trace_path("bad\x00path.jsonl")
    with pytest.raises(ValueError):
        trace_audit.validate_trace_path("../etc/passwd")
    with pytest.raises(ValueError):
        trace_audit.validate_trace_path("/etc/hosts")
    with pytest.raises(ValueError):
        trace_audit.load_trace_events("/etc/hosts")
    with pytest.raises(FileNotFoundError):
        trace_audit.validate_trace_path(tmp_path / "does_not_exist.jsonl")
    with pytest.raises(ValueError):
        trace_audit.validate_trace_path(tmp_path)


def test_last_session_filters_tmp_pytest_sessions(tmp_path: pathlib.Path) -> None:
    trace_path = _write_jsonl(
        tmp_path / "live_traces.jsonl",
        [
            _session_start(ts="2026-11-29T00:01:00.000+00:00", model_label="old-real-model"),
            _turn(ts="2026-11-29T00:01:05.000+00:00", turn_id="t_old", utterance="old real turn"),
            _session_start(ts="2026-11-29T00:10:00.000+00:00", model_label="latest-real-model"),
            _turn(ts="2026-11-29T00:10:05.000+00:00", turn_id="t_real_1", utterance="open Notes"),
            _turn(ts="2026-11-29T00:10:15.000+00:00", turn_id="t_real_2", utterance="set volume to 50"),
            # Pytest /tmp sessions appended afterward must be ignored by default.
            _session_start(
                ts="2026-11-29T00:20:00.000+00:00",
                socket="/private/tmp/bip_boot_xyz/ui.sock",
                native_socket="/private/tmp/bip_boot_xyz/native.sock",
                model_path="/private/var/folders/xx/T/pytest-of-andrii/model",
                model_label="mock-rule-mode",
                mode="offline-forced",
                offline=True,
                no_mic=True,
                no_tts=True,
            ),
            _turn(ts="2026-11-29T00:20:01.000+00:00", turn_id="t_tmp", utterance="find files named Q3"),
        ],
    )

    report = trace_audit.audit_file(trace_path, last_session=True)
    assert report["scope"]["total_sessions"] == 3
    assert report["scope"]["real_sessions"] == 2
    assert report["scope"]["filtered_tmp_sessions"] == 1
    assert report["scope"]["fallback_tmp_session"] is False
    assert report["session"]["model_label"] == "latest-real-model"
    assert report["session"]["total_turns"] == 2
    assert [t["turn_id"] for t in report["turns"]] == ["t_real_1", "t_real_2"]

    all_real = trace_audit.audit_file(trace_path, last_session=False)
    assert all_real["scope"]["selected_sessions"] == 2
    assert all_real["session"]["total_turns"] == 3

    with_tmp = trace_audit.audit_file(trace_path, last_session=True, include_tmp=True)
    assert with_tmp["session"]["model_label"] == "mock-rule-mode"
    assert with_tmp["session"]["is_tmp_session"] is True


def test_tmp_only_file_falls_back_gracefully(tmp_path: pathlib.Path) -> None:
    trace_path = _write_jsonl(
        tmp_path / "tmp_only.jsonl",
        [
            _session_start(
                ts="2026-11-29T00:20:00.000+00:00",
                socket="/tmp/bip_test/ui.sock",
                model_label="tmp-model",
            ),
            _turn(ts="2026-11-29T00:20:01.000+00:00", turn_id="t_1"),
            "not valid json {{{",
            "12345",
        ],
    )
    report = trace_audit.audit_file(trace_path, last_session=True)
    assert report["scope"]["fallback_tmp_session"] is True
    assert report["scope"]["parse_errors"] == 2
    assert report["session"]["total_turns"] == 1
    rendered = trace_audit.format_report(report)
    assert "No non-/tmp sessions found" in rendered


def test_session_summary_status_counts_and_latency_percentiles(tmp_path: pathlib.Path) -> None:
    rows: list[dict[str, Any]] = [
        _session_start(ts="2026-11-29T00:15:00.000+00:00", mode="auto", offline=False),
        {"ts": "2026-11-29T00:15:02.000+00:00", "event_type": "connectivity", "online": False, "source": "auto"},
        {"ts": "2026-11-29T00:15:03.000+00:00", "event_type": "audio", "message": "vad speech_end"},
        _turn(
            ts="2026-11-29T00:15:05.000+00:00",
            turn_id="t_1",
            utterance="open Safari",
            stt_ms=100.0,
            ax_ms=10.0,
            llm_ms=200.0,
            exec_ms=20.0,
            tts_ttfb_ms=150.0,
            total_ms=500.0,
            status="ok",
        ),
        _turn(
            ts="2026-11-29T00:15:15.000+00:00",
            turn_id="t_2",
            utterance="click delete",
            stt_ms=200.0,
            ax_ms=20.0,
            llm_ms=300.0,
            exec_ms=40.0,
            tts_ttfb_ms=200.0,
            total_ms=700.0,
            steps=[
                {
                    "step": 1,
                    "tool": "click",
                    "args": {"ref": "e9"},
                    "validation_ok": True,
                    "outcome": "confirm_required",
                    "action_id": "act_1",
                    "detail": "",
                }
            ],
            status="ok",
            awaiting_confirm=True,
        ),
        {
            "ts": "2026-11-29T00:15:18.000+00:00",
            "event_type": "confirm_reply",
            "action_id": "act_1",
            "turn_id": "t_2",
            "tool": "click",
            "args": {"ref": "e9"},
            "approved": True,
            "exec_ok": True,
            "exec_ms": 35.0,
            "detail": "confirmed",
        },
        _turn(
            ts="2026-11-29T00:15:25.000+00:00",
            turn_id="t_3",
            utterance="run rm rf",
            stt_ms=300.0,
            ax_ms=30.0,
            llm_ms=400.0,
            exec_ms=10.0,
            tts_ttfb_ms=250.0,
            total_ms=900.0,
            steps=[
                {
                    "step": 1,
                    "tool": "type_text",
                    "args": {"text": "rm -rf /"},
                    "validation_ok": False,
                    "outcome": "denied",
                    "detail": "Blocked by firewall",
                }
            ],
            status="denied",
        ),
        _turn(
            ts="2026-11-29T00:15:35.000+00:00",
            turn_id="t_4",
            utterance="click broken button",
            stt_ms=400.0,
            ax_ms=40.0,
            llm_ms=500.0,
            exec_ms=80.0,
            tts_ttfb_ms=300.0,
            total_ms=1100.0,
            steps=[
                {
                    "step": 1,
                    "tool": "click",
                    "args": {"ref": "e2"},
                    "validation_ok": True,
                    "outcome": "error",
                    "exec_ms": 80.0,
                    "detail": "AXPress failed (-25204)",
                }
            ],
            status="error",
        ),
    ]
    trace_path = _write_jsonl(tmp_path / "summary.jsonl", rows)
    report = trace_audit.audit_file(trace_path)

    sess = report["session"]
    assert sess["start_ts"] == "2026-11-29T00:15:00.000+00:00"
    assert sess["mode"] == "auto"
    assert sess["offline"] is True  # updated by connectivity event
    assert sess["total_turns"] == 4
    assert sess["counts"] == {"ok": 1, "error": 1, "denied": 1, "confirm": 1, "incomplete": 0}
    assert sess["success_rate_pct"] == 25.0
    assert sess["confirm_replies"] == {"total": 1, "approved": 1, "exec_ok": 1, "exec_error": 0}
    assert sess["events"]["connectivity"] == 1
    assert sess["events"]["audio"] == 1

    # Percentiles for [100, 200, 300, 400]: p50=250.0, p95=385.0, max=400.0
    assert report["latency_ms"]["stt_ms"]["p50"] == 250.0
    assert report["latency_ms"]["stt_ms"]["p95"] == 385.0
    assert report["latency_ms"]["stt_ms"]["max"] == 400.0
    assert report["latency_ms"]["ax_ms"]["p50"] == 25.0
    assert report["latency_ms"]["llm_ms"]["p50"] == 350.0
    assert report["latency_ms"]["exec_ms"]["max"] == 80.0
    assert report["latency_ms"]["tts_ttfb_ms"]["max"] == 300.0
    assert report["latency_ms"]["total_post_release_ms"]["p50"] == 800.0


def test_classifier_all_seven_root_causes(tmp_path: pathlib.Path) -> None:
    rows: list[dict[str, Any]] = [
        _session_start(ts="2026-11-29T00:30:00.000+00:00"),
        # 1. XPC_HELPER_ACTIVATION via open_app detail
        _turn(
            ts="2026-11-29T00:30:10.000+00:00",
            turn_id="t_xpc_detail",
            utterance="open Notes",
            steps=[
                {
                    "step": 1,
                    "tool": "open_app",
                    "args": {"app": "Notes"},
                    "outcome": "ok",
                    "exec_ms": 40.0,
                    "detail": "Activated LinkedNotesUIService",
                }
            ],
        ),
        # 2. XPC_HELPER_ACTIVATION via front_app helper with 0 elements
        _turn(
            ts="2026-11-29T00:30:20.000+00:00",
            turn_id="t_xpc_front",
            utterance="create a new note",
            front_app="CoreServicesUIAgent",
            screen_elements_count=0,
            steps=[
                {
                    "step": 1,
                    "tool": "create_note",
                    "args": {"title": "Todo"},
                    "outcome": "ok",
                    "exec_ms": 25.0,
                    "detail": "ok",
                }
            ],
        ),
        # 3. NO_VISIBLE_WINDOW via "No accessible window"
        _turn(
            ts="2026-11-29T00:30:30.000+00:00",
            turn_id="t_no_win_msg",
            utterance="tile Notes left",
            steps=[
                {
                    "step": 1,
                    "tool": "arrange_window",
                    "args": {"position": "left"},
                    "outcome": "error",
                    "exec_ms": 15.0,
                    "detail": "No accessible window for Notes",
                }
            ],
            status="error",
        ),
        # 4a + 4b. NO_VISIBLE_WINDOW via elements=0 after prior open_app
        _turn(
            ts="2026-11-29T00:30:40.000+00:00",
            turn_id="t_open_safari",
            utterance="open Safari",
            front_app="Finder",
            screen_elements_count=12,
            steps=[
                {
                    "step": 1,
                    "tool": "open_app",
                    "args": {"app": "Safari"},
                    "outcome": "ok",
                    "exec_ms": 30.0,
                    "detail": "native:open_app",
                }
            ],
        ),
        _turn(
            ts="2026-11-29T00:30:48.000+00:00",
            turn_id="t_no_win_after",
            utterance="scroll down",
            front_app="Safari",
            screen_elements_count=0,
            steps=[
                {
                    "step": 1,
                    "tool": "scroll",
                    "args": {"direction": "down"},
                    "outcome": "ok",
                    "exec_ms": 10.0,
                    "detail": "native:scroll",
                }
            ],
        ),
        # 5. VAD_MID_SENTENCE_CUTOFF via ultra-short incomplete utterance
        _turn(
            ts="2026-11-29T00:31:00.000+00:00",
            turn_id="t_vad_utt",
            utterance="Can you please",
            steps=[],
        ),
        # 6. VAD_MID_SENTENCE_CUTOFF via rapid double-PTT triggers (< 3s apart)
        {"ts": "2026-11-29T00:31:10.000+00:00", "event_type": "trigger", "kind": "ptt_ipc", "front_app": "Safari"},
        {"ts": "2026-11-29T00:31:11.400+00:00", "event_type": "trigger", "kind": "ptt_ipc", "front_app": "Safari"},
        _turn(
            ts="2026-11-29T00:31:12.500+00:00",
            turn_id="t_vad_ptt",
            utterance="open Calendar",
            steps=[
                {
                    "step": 1,
                    "tool": "open_app",
                    "args": {"app": "Calendar"},
                    "outcome": "ok",
                    "exec_ms": 30.0,
                    "detail": "native:open_app",
                }
            ],
        ),
        # 7. AUTOMATION_TIMEOUT via media_control exec_ms > 2000ms
        _turn(
            ts="2026-11-29T00:31:25.000+00:00",
            turn_id="t_auto_slow",
            utterance="pause music",
            exec_ms=2650.0,
            total_ms=3050.0,
            steps=[
                {
                    "step": 1,
                    "tool": "media_control",
                    "args": {"action": "pause"},
                    "outcome": "ok",
                    "exec_ms": 2650.0,
                    "detail": "spotify:osascript",
                }
            ],
        ),
        # 8. AUTOMATION_TIMEOUT via Spotify osascript timeout
        _turn(
            ts="2026-11-29T00:31:35.000+00:00",
            turn_id="t_auto_spotify",
            utterance="next track",
            exec_ms=1200.0,
            total_ms=1600.0,
            steps=[
                {
                    "step": 1,
                    "tool": "media_control",
                    "args": {"action": "next"},
                    "outcome": "error",
                    "exec_ms": 1200.0,
                    "detail": "Spotify osascript timeout (rc=124)",
                }
            ],
            status="error",
        ),
        # 9. MENU_OR_APP_MISHEAR via invoke_menu "Top-level menu not found"
        _turn(
            ts="2026-11-29T00:31:45.000+00:00",
            turn_id="t_menu_miss",
            utterance="open format sidebar",
            steps=[
                {
                    "step": 1,
                    "tool": "invoke_menu",
                    "args": {"path": ["Vew", "Sidebar"]},
                    "outcome": "error",
                    "exec_ms": 18.0,
                    "detail": "Top-level menu not found: Vew",
                }
            ],
            status="error",
        ),
        # 10. TTS_TURN_BLOCKING via total - (stt + llm + exec) > 1500ms
        _turn(
            ts="2026-11-29T00:31:55.000+00:00",
            turn_id="t_tts_block",
            utterance="set volume to 40",
            stt_ms=150.0,
            llm_ms=250.0,
            exec_ms=50.0,
            tts_ttfb_ms=2200.0,
            total_ms=2700.0,  # overhead = 2700 - 450 = 2250 > 1500
            steps=[
                {
                    "step": 1,
                    "tool": "set_volume",
                    "args": {"level": 40},
                    "outcome": "ok",
                    "exec_ms": 50.0,
                    "detail": "native:set_volume",
                }
            ],
        ),
        # 11. OTHER_TOOL_ERROR via unexplained step error
        _turn(
            ts="2026-11-29T00:32:05.000+00:00",
            turn_id="t_other_err",
            utterance="search weather in Berlin",
            steps=[
                {
                    "step": 1,
                    "tool": "web_search",
                    "args": {"query": "weather Berlin"},
                    "outcome": "error",
                    "exec_ms": 110.0,
                    "detail": "Tavily HTTP 503 service unavailable",
                }
            ],
            status="error",
        ),
    ]

    trace_path = _write_jsonl(tmp_path / "all_causes.jsonl", rows)
    report = trace_audit.audit_file(trace_path)
    by_id = {t["turn_id"]: t["flags"] for t in report["turns"]}

    assert by_id["t_xpc_detail"] == ["XPC_HELPER_ACTIVATION"]
    assert by_id["t_xpc_front"] == ["XPC_HELPER_ACTIVATION"]
    assert by_id["t_no_win_msg"] == ["NO_VISIBLE_WINDOW"]
    assert by_id["t_open_safari"] == []
    assert by_id["t_no_win_after"] == ["NO_VISIBLE_WINDOW"]
    assert by_id["t_vad_utt"] == ["VAD_MID_SENTENCE_CUTOFF"]
    assert by_id["t_vad_ptt"] == ["VAD_MID_SENTENCE_CUTOFF"]
    assert by_id["t_auto_slow"] == ["AUTOMATION_TIMEOUT"]
    assert by_id["t_auto_spotify"] == ["AUTOMATION_TIMEOUT"]
    assert by_id["t_menu_miss"] == ["MENU_OR_APP_MISHEAR"]
    assert by_id["t_tts_block"] == ["TTS_TURN_BLOCKING"]
    assert by_id["t_other_err"] == ["OTHER_TOOL_ERROR"]

    counts = report["root_causes"]["counts"]
    assert counts == {
        "XPC_HELPER_ACTIVATION": 2,
        "NO_VISIBLE_WINDOW": 2,
        "VAD_MID_SENTENCE_CUTOFF": 2,
        "AUTOMATION_TIMEOUT": 2,
        "MENU_OR_APP_MISHEAR": 1,
        "TTS_TURN_BLOCKING": 1,
        "OTHER_TOOL_ERROR": 1,
    }
    assert report["root_causes"]["total_findings"] == sum(counts.values())


def test_classifier_negative_cases_avoid_false_positives(tmp_path: pathlib.Path) -> None:
    rows: list[dict[str, Any]] = [
        _session_start(ts="2026-11-29T00:40:00.000+00:00"),
        # Normal PTT triggers spaced >= 3s apart
        {"ts": "2026-11-29T00:40:01.000+00:00", "event_type": "trigger", "kind": "ptt_ipc"},
        {"ts": "2026-11-29T00:40:05.000+00:00", "event_type": "trigger", "kind": "ptt_ipc"},
        # Valid 1-word command with ok tool
        _turn(
            ts="2026-11-29T00:40:06.000+00:00",
            turn_id="t_pause",
            utterance="Pause",
            stt_ms=100.0,
            llm_ms=200.0,
            exec_ms=1800.0,  # <= 2000ms threshold
            total_ms=2200.0,  # overhead = 100ms <= 1500ms
            steps=[
                {
                    "step": 1,
                    "tool": "media_control",
                    "args": {"action": "pause"},
                    "outcome": "ok",
                    "exec_ms": 1800.0,
                    "detail": "spotify:osascript",
                }
            ],
        ),
        # Complete polite command ending in "please"
        _turn(
            ts="2026-11-29T00:40:15.000+00:00",
            turn_id="t_polite",
            utterance="Open Safari please",
            front_app="Finder",
            screen_elements_count=0,  # previous app Finder had 0 elements before opening Safari
            stt_ms=100.0,
            llm_ms=200.0,
            exec_ms=50.0,
            total_ms=1850.0,  # overhead == 1500.0 (not strictly > 1500)
            steps=[
                {
                    "step": 1,
                    "tool": "open_app",
                    "args": {"app": "Safari"},
                    "outcome": "ok",
                    "exec_ms": 50.0,
                    "detail": "native:open_app",
                }
            ],
        ),
    ]
    trace_path = _write_jsonl(tmp_path / "clean.jsonl", rows)
    report = trace_audit.audit_file(trace_path)
    assert report["root_causes"]["total_findings"] == 0
    assert all(t["flags"] == [] for t in report["turns"])
    assert "Clean session" in trace_audit.format_report(report)


def test_orphan_rapid_ptt_and_failed_confirm_reply(tmp_path: pathlib.Path) -> None:
    rows: list[dict[str, Any]] = [
        _session_start(ts="2026-11-29T00:50:00.000+00:00"),
        # Rapid double-PTT with no turn following -> session-level finding
        {"ts": "2026-11-29T00:50:01.000+00:00", "event_type": "trigger", "kind": "ptt_ipc"},
        {"ts": "2026-11-29T00:50:02.100+00:00", "event_type": "trigger", "kind": "ptt_ipc"},
        # Confirm turn whose confirm_reply fails later
        _turn(
            ts="2026-11-29T00:50:30.000+00:00",
            turn_id="t_conf_fail",
            utterance="quit Finder",
            steps=[
                {
                    "step": 1,
                    "tool": "quit_app",
                    "args": {"app": "Finder"},
                    "outcome": "confirm_required",
                    "action_id": "act_9",
                }
            ],
            status="ok",
            awaiting_confirm=True,
        ),
        {
            "ts": "2026-11-29T00:50:32.000+00:00",
            "event_type": "confirm_reply",
            "action_id": "act_9",
            "turn_id": "t_conf_fail",
            "tool": "quit_app",
            "args": {"app": "Finder"},
            "approved": True,
            "exec_ok": False,
            "exec_ms": 22.0,
            "detail": "App refused termination",
        },
    ]
    trace_path = _write_jsonl(tmp_path / "orphan_and_confirm.jsonl", rows)
    report = trace_audit.audit_file(trace_path)
    assert report["root_causes"]["counts"]["VAD_MID_SENTENCE_CUTOFF"] == 1
    assert report["root_causes"]["counts"]["OTHER_TOOL_ERROR"] == 1
    assert report["session"]["confirm_replies"]["exec_error"] == 1
    orphan = [f for f in report["root_causes"]["findings"] if f["turn_index"] is None]
    assert len(orphan) == 1
    assert orphan[0]["code"] == "VAD_MID_SENTENCE_CUTOFF"


def test_cli_json_and_compact_20_turn_table(tmp_path: pathlib.Path) -> None:
    rows: list[dict[str, Any]] = [_session_start(ts="2026-11-29T01:00:00.000+00:00")]
    for i in range(1, 21):
        rows.append(
            _turn(
                ts=f"2026-11-29T01:00:{i:02d}.000+00:00",
                turn_id=f"t_{i:02d}",
                utterance=f"open app number {i}" if i != 10 else "Okay",
                stt_ms=100.0 + i * 5,
                ax_ms=10.0 + i,
                llm_ms=200.0 + i * 10,
                exec_ms=30.0 + i * 2,
                tts_ttfb_ms=150.0 + i * 3,
                total_ms=400.0 + i * 20,
            )
        )
    trace_path = _write_jsonl(tmp_path / "twenty_turns.jsonl", rows)

    script_path = pathlib.Path(__file__).resolve().parent.parent / "scripts" / "trace_audit.py"

    # Human-readable CLI check
    proc_txt = subprocess.run(
        [sys.executable, str(script_path), str(trace_path), "--last-session"],
        capture_output=True,
        text=True,
        timeout=5.0,
        check=False,
    )
    assert proc_txt.returncode == 0, proc_txt.stderr
    assert "[1] SESSION SUMMARY" in proc_txt.stdout
    assert "[2] LATENCY BREAKDOWN (ms)" in proc_txt.stdout
    assert "[3] FAILURE ROOT-CAUSE DIAGNOSIS" in proc_txt.stdout
    assert "[4] PER-TURN TIMELINE" in proc_txt.stdout
    assert "model_ms | exec_ms | total_ms | tools" in proc_txt.stdout
    assert "VAD_MID_SENTENCE_CUTOFF" in proc_txt.stdout
    assert "20 | open app number 20" in proc_txt.stdout

    # JSON CLI check
    proc_json = subprocess.run(
        [sys.executable, str(script_path), str(trace_path), "--last-session", "--json"],
        capture_output=True,
        text=True,
        timeout=5.0,
        check=False,
    )
    assert proc_json.returncode == 0, proc_json.stderr
    payload = json.loads(proc_json.stdout)
    assert payload["session"]["total_turns"] == 20
    assert len(payload["turns"]) == 20
    assert payload["root_causes"]["counts"]["VAD_MID_SENTENCE_CUTOFF"] == 1

    # Missing file CLI exit code check
    proc_err = subprocess.run(
        [sys.executable, str(script_path), str(tmp_path / "missing.jsonl")],
        capture_output=True,
        text=True,
        timeout=5.0,
        check=False,
    )
    assert proc_err.returncode == 2
    assert "trace_audit error" in proc_err.stderr


def test_incomplete_turn_bucket_not_counted_as_error_or_other_tool_error(tmp_path: pathlib.Path) -> None:
    rows: list[dict[str, Any]] = [
        _session_start(ts="2026-11-29T01:10:00.000+00:00"),
        _turn(
            ts="2026-11-29T01:10:05.000+00:00",
            turn_id="t_incomplete",
            utterance="Can you please",
            stt_ms=110.0,
            llm_ms=0.0,
            exec_ms=0.0,
            tts_ttfb_ms=2.0,
            total_ms=125.0,
            steps=[],
            status="incomplete",
        ),
        _turn(
            ts="2026-11-29T01:10:15.000+00:00",
            turn_id="t_ok",
            utterance="open Notes",
            status="ok",
        ),
    ]
    trace_path = _write_jsonl(tmp_path / "incomplete_turn.jsonl", rows)
    report = trace_audit.audit_file(trace_path)

    assert report["session"]["total_turns"] == 2
    assert report["session"]["counts"] == {
        "ok": 1,
        "error": 0,
        "denied": 0,
        "confirm": 0,
        "incomplete": 1,
    }
    assert report["root_causes"]["counts"]["OTHER_TOOL_ERROR"] == 0
    assert report["root_causes"]["counts"]["VAD_MID_SENTENCE_CUTOFF"] == 1

    inc_turn = report["turns"][0]
    assert inc_turn["turn_id"] == "t_incomplete"
    assert inc_turn["status"] == "incomplete"
    assert inc_turn["flags"] == ["VAD_MID_SENTENCE_CUTOFF"]

    rendered = trace_audit.format_report(report)
    assert "Error=0" in rendered
    assert "Incomplete=1" in rendered
    assert "INCOMPLETE" in rendered
    assert "OTHER_TOOL_ERROR" not in rendered
    assert "VAD_MID_SENTENCE_CUTOFF" in rendered
