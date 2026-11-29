#!/usr/bin/env python3
"""Live Trace Forensic Auditor CLI for Bip (`runs/live_traces.jsonl`).

Parses structured JSONL trace logs produced by `core/daemon.py` (`session_start`,
`turn`, `confirm_reply`, `trigger`, `audio`, `connectivity`) and produces an
instant engineering diagnosis:

  1. Session summary (start time, model, mode, counts, success rate %)
  2. Latency breakdown (p50 / p95 / max across stt/ax/llm/exec/tts_ttfb/total)
  3. Automatic failure root-cause classification (7 diagnostic classes)
  4. Compact per-turn table (`# | utt | model_ms | exec_ms | total_ms | tools | status | flags`)
  5. `--json` output mode and `--last-session` (default True, skips `/tmp` pytest runs)
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import pathlib
import re
import sys
import tempfile
from collections.abc import Mapping, Sequence
from typing import Any

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
DEFAULT_TRACE_LOG_PATH = REPO_ROOT / "runs" / "live_traces.jsonl"

LATENCY_FIELDS: tuple[str, ...] = (
    "stt_ms",
    "ax_ms",
    "llm_ms",
    "exec_ms",
    "tts_ttfb_ms",
    "total_post_release_ms",
)

ROOT_CAUSE_CODES: tuple[str, ...] = (
    "XPC_HELPER_ACTIVATION",
    "NO_VISIBLE_WINDOW",
    "VAD_MID_SENTENCE_CUTOFF",
    "AUTOMATION_TIMEOUT",
    "MENU_OR_APP_MISHEAR",
    "TTS_TURN_BLOCKING",
    "OTHER_TOOL_ERROR",
)

RAPID_PTT_THRESHOLD_SEC = 3.0
MEDIA_TIMEOUT_MS = 2000.0
TTS_BLOCKING_OVERHEAD_MS = 1500.0

_XPC_HELPER_RE = re.compile(r"(?:UIService|Helper|Agent|XPC)", re.IGNORECASE)
_NO_WINDOW_RE = re.compile(r"(?:no accessible window|no visible window|\belements=0\b)", re.IGNORECASE)
_MENU_NOT_FOUND_RE = re.compile(r"top-level menu not found", re.IGNORECASE)
_APP_NOT_FOUND_RE = re.compile(r"application not found", re.IGNORECASE)
_TIMEOUT_HINT_RE = re.compile(r"(?:timeout|timed out|\brc=124\b|\bexit(?:\s+code)?\s*124\b)", re.IGNORECASE)
_AUTOMATION_HINT_RE = re.compile(r"(?:spotify|osascript|applescript|automation)", re.IGNORECASE)
_TMP_PATH_PREFIX_RE = re.compile(r"^/(?:private/)?(?:tmp|var/folders)/")

# Phrases that are clear VAD mid-sentence cutoffs or pure filler/prefixes without an action.
_INCOMPLETE_UTTERANCE_EXACT: frozenset[str] = frozenset(
    {
        "ok",
        "okay",
        "alright",
        "all right",
        "hey",
        "hi",
        "hello",
        "bip",
        "hey bip",
        "hi bip",
        "um",
        "uh",
        "hmm",
        "hm",
        "so",
        "well",
        "please",
        "can you",
        "could you",
        "would you",
        "will you",
        "can you please",
        "could you please",
        "would you please",
        "will you please",
        "please can you",
        "i want to",
        "i need to",
        "i would like to",
        "i'd like to",
        "let me",
        "go ahead",
        "go ahead and",
        "and then",
        "wait",
        "hold on",
        "one second",
        "never mind",
        "sorry",
        "excuse me",
        "actually",
        "just",
    }
)

# Trailing words that signify a truncated utterance when total word count is <= 4.
_DANGLING_TAIL_WORDS: frozenset[str] = frozenset(
    {
        "the",
        "a",
        "an",
        "to",
        "for",
        "of",
        "in",
        "on",
        "at",
        "with",
        "and",
        "or",
        "but",
        "my",
        "your",
        "our",
        "this",
        "that",
        "these",
        "those",
        "into",
        "from",
        "about",
    }
)

# Single-word verbs that require an object and cannot stand alone as a complete command.
_DANGLING_SINGLE_VERBS: frozenset[str] = frozenset(
    {
        "open",
        "launch",
        "start",
        "close",
        "quit",
        "click",
        "press",
        "type",
        "search",
        "find",
        "create",
        "make",
        "set",
        "turn",
        "move",
        "send",
        "show",
        "tell",
        "ask",
        "go",
        "can",
        "could",
        "would",
    }
)

_STEP_EXPLAINED_CODES: frozenset[str] = frozenset(
    {
        "XPC_HELPER_ACTIVATION",
        "NO_VISIBLE_WINDOW",
        "AUTOMATION_TIMEOUT",
        "MENU_OR_APP_MISHEAR",
    }
)


def _default_allowed_roots() -> tuple[pathlib.Path, ...]:
    """Allowlisted canonical roots for Bip trace log files."""
    home = pathlib.Path.home()
    tmp_dir = tempfile.gettempdir()
    return (
        REPO_ROOT,
        pathlib.Path.cwd(),
        pathlib.Path(tmp_dir).resolve(),
        pathlib.Path(os.path.realpath(tmp_dir)),
        pathlib.Path("/private/tmp"),
        home / "Library" / "Caches" / "Bip",
        home / "Library" / "Logs" / "Bip",
        home / "Projects",
    )


def validate_trace_path(
    raw_path: str | pathlib.Path,
    allowed_roots: Sequence[pathlib.Path] | None = None,
) -> pathlib.Path:
    """Validate and resolve a trace log path safely with strict root containment."""
    text = os.fspath(raw_path)
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Trace path must be a non-empty file path.")
    if "\x00" in text:
        raise ValueError("Trace path contains an invalid NUL byte.")

    raw_candidate = pathlib.Path(text)
    if ".." in raw_candidate.parts:
        raise ValueError(f"Path traversal ('..') not allowed in trace path: {text}")

    candidate = raw_candidate.expanduser()
    try:
        resolved = candidate.resolve(strict=False)
    except (OSError, RuntimeError) as exc:
        raise ValueError(f"Unable to resolve trace path: {text}") from exc

    resolved_str = os.path.realpath(str(resolved))
    roots = allowed_roots if allowed_roots is not None else _default_allowed_roots()
    contained = False
    for root in roots:
        try:
            root_res = root.expanduser().resolve()
            root_str = os.path.realpath(str(root_res))
            if (
                resolved.is_relative_to(root_res)
                and os.path.commonpath([root_str, resolved_str]) == root_str
            ):
                contained = True
                break
        except (OSError, ValueError):
            continue
    if not contained:
        raise ValueError(f"Trace path outside allowed roots: {resolved}")

    if not resolved.exists():
        raise FileNotFoundError(f"Trace file not found: {resolved}")
    if not resolved.is_file():
        raise ValueError(f"Trace path is not a regular file: {resolved}")
    if not os.access(resolved, os.R_OK):
        raise PermissionError(f"Trace file is not readable: {resolved}")
    return resolved


def parse_timestamp(raw: Any) -> dt.datetime | None:
    """Parse an ISO-8601 timestamp into an aware UTC datetime, or None on failure."""
    if not isinstance(raw, str) or not raw.strip():
        return None
    text = raw.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = dt.datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=dt.UTC)
    return parsed.astimezone(dt.UTC)


def _as_float(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        fval = float(value)
        return fval if math.isfinite(fval) else None
    if isinstance(value, str):
        try:
            fval = float(value.strip())
        except ValueError:
            return None
        return fval if math.isfinite(fval) else None
    return None


def _as_int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and math.isfinite(value):
        return int(value)
    return None


def percentile(values: Sequence[float], pct: float) -> float | None:
    """Compute linear-interpolated percentile in pure Python."""
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return round(ordered[0], 2)
    clamped = min(100.0, max(0.0, float(pct)))
    rank = (clamped / 100.0) * (len(ordered) - 1)
    lo = math.floor(rank)
    hi = math.ceil(rank)
    if lo == hi:
        return round(ordered[lo], 2)
    frac = rank - lo
    return round(ordered[lo] + frac * (ordered[hi] - ordered[lo]), 2)


def summarize_series(values: Sequence[float]) -> dict[str, Any]:
    """Compute count/min/p50/p95/max/mean summary for a latency series."""
    if not values:
        return {
            "count": 0,
            "min": None,
            "p50": None,
            "p95": None,
            "max": None,
            "mean": None,
        }
    return {
        "count": len(values),
        "min": round(min(values), 2),
        "p50": percentile(values, 50.0),
        "p95": percentile(values, 95.0),
        "max": round(max(values), 2),
        "mean": round(sum(values) / len(values), 2),
    }


def _looks_like_tmp_path(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    text = value.strip()
    if not text:
        return False
    if _TMP_PATH_PREFIX_RE.match(text):
        return True
    lowered = text.lower()
    return "/pytest-" in lowered or "pytest-of-" in lowered


def is_tmp_session(session_start: Mapping[str, Any] | None) -> bool:
    """Return True if a session_start belongs to an ephemeral `/tmp` or pytest run."""
    if not isinstance(session_start, Mapping):
        return False
    for key in ("socket", "native_socket", "model_path"):
        if _looks_like_tmp_path(session_start.get(key)):
            return True
    return False


def load_trace_events(
    path: str | pathlib.Path,
    *,
    allowed_roots: Sequence[pathlib.Path] | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """Read a JSONL trace file line by line after validating containment."""
    resolved = validate_trace_path(path, allowed_roots=allowed_roots)
    events: list[dict[str, Any]] = []
    parse_errors = 0
    with resolved.open("r", encoding="utf-8", errors="replace") as fh:
        for raw_line in fh:
            line = raw_line.strip()
            if not line:
                continue
            try:
                parsed = json.loads(line)
            except json.JSONDecodeError:
                parse_errors += 1
                continue
            if not isinstance(parsed, dict):
                parse_errors += 1
                continue
            events.append(parsed)
    return events, parse_errors


def split_sessions(events: Sequence[Mapping[str, Any]]) -> list[list[dict[str, Any]]]:
    """Partition flat event stream into sessions delimited by `session_start` events."""
    sessions: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    for ev in events:
        ev_dict = dict(ev)
        if ev_dict.get("event_type") == "session_start":
            if current:
                sessions.append(current)
            current = [ev_dict]
        else:
            current.append(ev_dict)
    if current:
        sessions.append(current)
    return sessions


def _session_header(session_events: Sequence[Mapping[str, Any]]) -> Mapping[str, Any] | None:
    if session_events and session_events[0].get("event_type") == "session_start":
        return session_events[0]
    return None


def _normalize_utterance(text: str) -> str:
    collapsed = re.sub(r"\s+", " ", text.strip().lower())
    return collapsed.strip(" .,!?;:\"'`()[]{}-")


def detect_incomplete_utterance(
    utterance: str,
    *,
    has_ok_tool: bool = False,
) -> str | None:
    """Return a diagnostic reason if the utterance looks like a VAD mid-sentence cutoff."""
    norm = _normalize_utterance(utterance)
    if not norm:
        return "empty utterance"
    if norm in _INCOMPLETE_UTTERANCE_EXACT:
        return f'ultra-short incomplete utterance "{utterance.strip()}"'
    words = norm.split()
    if len(words) == 1 and words[0] in _DANGLING_SINGLE_VERBS and not has_ok_tool:
        return f'truncated single-word verb "{utterance.strip()}"'
    if 1 <= len(words) <= 4 and words[-1] in _DANGLING_TAIL_WORDS:
        return f'incomplete trailing phrase "{utterance.strip()}"'
    return None


def _extract_screen_elements_count(context: Mapping[str, Any]) -> int | None:
    raw_count = _as_int(context.get("screen_elements_count"))
    if raw_count is not None:
        return raw_count
    elements = context.get("screen_elements")
    if isinstance(elements, list):
        return len(elements)
    return None


def _classify_turn_status(turn: Mapping[str, Any]) -> str:
    raw_status = str(turn.get("status", "ok") or "ok").strip().lower()
    if raw_status == "incomplete":
        return "incomplete"
    if raw_status == "error":
        return "error"
    if raw_status == "denied":
        return "denied"
    if bool(turn.get("awaiting_confirm")) or raw_status == "confirm":
        return "confirm"
    steps = turn.get("steps")
    if isinstance(steps, list) and any(
        isinstance(s, Mapping) and s.get("outcome") == "confirm_required" for s in steps
    ):
        return "confirm"
    return "ok" if raw_status == "ok" else "error"


def _extract_turn_tools(turn: Mapping[str, Any]) -> list[str]:
    tools: list[str] = []
    steps = turn.get("steps")
    if isinstance(steps, list) and steps:
        for step in steps:
            if isinstance(step, Mapping):
                name = str(step.get("tool", "") or "").strip()
                if name:
                    tools.append(name)
    if tools:
        return tools
    model = turn.get("model")
    if isinstance(model, Mapping):
        parsed = model.get("parsed_tool_calls")
        if isinstance(parsed, list):
            for call in parsed:
                if isinstance(call, Mapping):
                    name = str(call.get("name", "") or "").strip()
                    if name:
                        tools.append(name)
    return tools


def _find_rapid_ptt_events(
    events: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Detect consecutive `trigger` events less than `RAPID_PTT_THRESHOLD_SEC` apart."""
    rapid: list[dict[str, Any]] = []
    prev_ts: dt.datetime | None = None
    prev_idx: int | None = None
    for idx, ev in enumerate(events):
        if ev.get("event_type") != "trigger":
            continue
        cur_ts = parse_timestamp(ev.get("ts"))
        if cur_ts is not None and prev_ts is not None and prev_idx is not None:
            delta = (cur_ts - prev_ts).total_seconds()
            if 0.0 <= delta < RAPID_PTT_THRESHOLD_SEC:
                rapid.append(
                    {
                        "prev_event_idx": prev_idx,
                        "event_idx": idx,
                        "ts": str(ev.get("ts", "")),
                        "delta_sec": round(delta, 2),
                        "kind": str(ev.get("kind", "trigger") or "trigger"),
                    }
                )
        prev_ts = cur_ts
        prev_idx = idx
    return rapid


def _add_turn_finding(
    turn_flags: list[str],
    turn_evidence_by_code: dict[str, list[str]],
    code: str,
    evidence: str,
) -> None:
    if code not in turn_flags:
        turn_flags.append(code)
    bucket = turn_evidence_by_code.setdefault(code, [])
    if evidence not in bucket:
        bucket.append(evidence)


def audit_events(
    events: Sequence[Mapping[str, Any]],
    *,
    last_session: bool = True,
    include_tmp: bool = False,
    source_path: str = "",
    parse_errors: int = 0,
) -> dict[str, Any]:
    """Audit a sequence of trace events and return a structured forensic report dict."""
    sessions = split_sessions(events)
    real_sessions = [s for s in sessions if not is_tmp_session(_session_header(s))]
    tmp_sessions_count = len(sessions) - len(real_sessions)
    fallback_tmp_session = False

    if not sessions:
        selected_sessions: list[list[dict[str, Any]]] = []
    elif last_session:
        if include_tmp:
            selected_sessions = [sessions[-1]]
        elif real_sessions:
            selected_sessions = [real_sessions[-1]]
        else:
            selected_sessions = [sessions[-1]]
            fallback_tmp_session = True
    else:
        if include_tmp or not real_sessions:
            selected_sessions = sessions
            fallback_tmp_session = bool(sessions and not real_sessions and not include_tmp)
        else:
            selected_sessions = real_sessions

    selected_tmp_count = sum(1 for s in selected_sessions if is_tmp_session(_session_header(s)))
    filtered_tmp_sessions = max(0, tmp_sessions_count - selected_tmp_count)

    selected_events: list[dict[str, Any]] = [
        ev for session in selected_sessions for ev in session
    ]

    # Map confirm_reply events by turn_id and accumulate counts.
    confirm_replies_by_turn: dict[str, list[dict[str, Any]]] = {}
    confirm_stats = {"total": 0, "approved": 0, "exec_ok": 0, "exec_error": 0}
    event_counts = {"trigger": 0, "audio": 0, "connectivity": 0, "confirm_reply": 0}
    last_connectivity_online: bool | None = None

    for ev in selected_events:
        etype = str(ev.get("event_type", "") or "")
        if etype in event_counts:
            event_counts[etype] += 1
        if etype == "connectivity" and isinstance(ev.get("online"), bool):
            last_connectivity_online = bool(ev["online"])
        elif etype == "confirm_reply":
            confirm_stats["total"] += 1
            approved = bool(ev.get("approved", False))
            if approved:
                confirm_stats["approved"] += 1
                if bool(ev.get("exec_ok", False)):
                    confirm_stats["exec_ok"] += 1
                else:
                    confirm_stats["exec_error"] += 1
            tid = str(ev.get("turn_id", "") or "")
            if tid:
                confirm_replies_by_turn.setdefault(tid, []).append(ev)

    # Detect rapid double-PTT triggers within each selected session independently.
    turn_positions: dict[int, int] = {}
    turn_events_list: list[tuple[int, dict[str, Any]]] = []
    for ev_idx, ev in enumerate(selected_events):
        if ev.get("event_type") == "turn":
            turn_positions[ev_idx] = len(turn_events_list) + 1
            turn_events_list.append((ev_idx, ev))

    rapid_ptt_by_turn_idx: dict[int, list[str]] = {}
    orphan_findings: list[dict[str, Any]] = []
    offset = 0
    for session in selected_sessions:
        for hit in _find_rapid_ptt_events(session):
            global_prev = offset + hit["prev_event_idx"]
            global_cur = offset + hit["event_idx"]
            reason = (
                f"Rapid double-PTT trigger ({hit['delta_sec']:.2f}s apart < "
                f"{RAPID_PTT_THRESHOLD_SEC:.1f}s, kind={hit['kind']})"
            )
            # Attach to a turn between the two triggers, or the next turn right after the second trigger.
            attached_turn: int | None = None
            for ev_idx, _turn_ev in turn_events_list:
                if global_prev < ev_idx < global_cur:
                    attached_turn = turn_positions[ev_idx]
                    break
            if attached_turn is None:
                cur_ts = parse_timestamp(hit["ts"])
                for ev_idx, turn_ev in turn_events_list:
                    if ev_idx > global_cur:
                        turn_ts = parse_timestamp(turn_ev.get("ts"))
                        if cur_ts is None or turn_ts is None or (turn_ts - cur_ts).total_seconds() <= 10.0:
                            attached_turn = turn_positions[ev_idx]
                        break
            if attached_turn is not None:
                rapid_ptt_by_turn_idx.setdefault(attached_turn, []).append(reason)
            else:
                orphan_findings.append(
                    {
                        "code": "VAD_MID_SENTENCE_CUTOFF",
                        "turn_index": None,
                        "turn_id": None,
                        "ts": hit["ts"],
                        "evidence": reason,
                    }
                )
        offset += len(session)

    # Per-turn metrics & root-cause classification.
    latency_buckets: dict[str, list[float]] = {field: [] for field in LATENCY_FIELDS}
    status_counts = {"ok": 0, "error": 0, "denied": 0, "confirm": 0, "incomplete": 0}
    root_cause_counts: dict[str, int] = {code: 0 for code in ROOT_CAUSE_CODES}
    findings: list[dict[str, Any]] = list(orphan_findings)
    for item in orphan_findings:
        root_cause_counts[item["code"]] += 1

    turns_out: list[dict[str, Any]] = []
    prev_turn_had_open_app = False
    prev_session_id = -1

    # Track which session index each global event belongs to so open_app state does not bleed across sessions.
    event_session_map: dict[int, int] = {}
    pos = 0
    for s_idx, session in enumerate(selected_sessions):
        for i in range(len(session)):
            event_session_map[pos + i] = s_idx
        pos += len(session)

    for turn_index, (ev_idx, turn) in enumerate(turn_events_list, start=1):
        cur_session_id = event_session_map.get(ev_idx, 0)
        if cur_session_id != prev_session_id:
            prev_turn_had_open_app = False
            prev_session_id = cur_session_id

        turn_id = str(turn.get("turn_id", "") or f"turn_{turn_index}")
        turn_ts = str(turn.get("ts", "") or "")
        utterance = str(turn.get("utterance_raw") or turn.get("utterance_resolved") or "")

        context = turn.get("context") if isinstance(turn.get("context"), Mapping) else {}
        model = turn.get("model") if isinstance(turn.get("model"), Mapping) else {}
        steps = turn.get("steps") if isinstance(turn.get("steps"), list) else []

        front_app = str(context.get("front_app", "") or "")
        screen_elements_count = _extract_screen_elements_count(context)

        stt_ms = _as_float(turn.get("stt_ms"))
        ax_ms = _as_float(context.get("ax_ms"))
        llm_ms = _as_float(model.get("llm_ms"))
        exec_ms = _as_float(turn.get("exec_ms"))
        tts_ttfb_ms = _as_float(turn.get("tts_ttfb_ms"))
        total_ms = _as_float(turn.get("total_post_release_ms"))

        for field, val in (
            ("stt_ms", stt_ms),
            ("ax_ms", ax_ms),
            ("llm_ms", llm_ms),
            ("exec_ms", exec_ms),
            ("tts_ttfb_ms", tts_ttfb_ms),
            ("total_post_release_ms", total_ms),
        ):
            if val is not None:
                latency_buckets[field].append(val)

        status = _classify_turn_status(turn)
        if status in status_counts:
            status_counts[status] += 1

        tools = _extract_turn_tools(turn)
        replies = confirm_replies_by_turn.get(turn_id, [])

        turn_flags: list[str] = []
        turn_evidence_by_code: dict[str, list[str]] = {}

        # 1. Inspect steps for XPC_HELPER_ACTIVATION, NO_VISIBLE_WINDOW,
        #    AUTOMATION_TIMEOUT, MENU_OR_APP_MISHEAR, OTHER_TOOL_ERROR.
        has_open_app = False
        opened_apps: set[str] = set()
        has_ok_tool = False
        seen_open_app_step = False
        any_step_error = False

        for step in steps:
            if not isinstance(step, Mapping):
                continue
            s_tool = str(step.get("tool", "") or "")
            s_outcome = str(step.get("outcome", "") or "").lower()
            s_detail = str(step.get("detail", "") or "")
            s_val_err = str(step.get("validation_error", "") or "")
            s_exec_ms = _as_float(step.get("exec_ms"))
            step_failed = s_outcome == "error"
            if s_outcome == "ok":
                has_ok_tool = True
            if step_failed:
                any_step_error = True
            if s_tool == "open_app":
                has_open_app = True
                s_args = step.get("args")
                if isinstance(s_args, Mapping):
                    app_arg = str(s_args.get("app", "") or "").strip().lower()
                    if app_arg:
                        opened_apps.add(app_arg)

            step_codes: set[str] = set()

            if s_tool == "open_app" and _XPC_HELPER_RE.search(s_detail):
                _add_turn_finding(
                    turn_flags,
                    turn_evidence_by_code,
                    "XPC_HELPER_ACTIVATION",
                    f"open_app detail matched helper: {s_detail}",
                )
                step_codes.add("XPC_HELPER_ACTIVATION")

            combined_detail = f"{s_detail} {s_val_err}".strip()
            if _NO_WINDOW_RE.search(combined_detail):
                _add_turn_finding(
                    turn_flags,
                    turn_evidence_by_code,
                    "NO_VISIBLE_WINDOW",
                    f"{s_tool}: {combined_detail}",
                )
                step_codes.add("NO_VISIBLE_WINDOW")

            if s_tool == "media_control":
                effective_media_ms = s_exec_ms
                if effective_media_ms is None and len(steps) == 1:
                    effective_media_ms = exec_ms
                if effective_media_ms is not None and effective_media_ms > MEDIA_TIMEOUT_MS:
                    _add_turn_finding(
                        turn_flags,
                        turn_evidence_by_code,
                        "AUTOMATION_TIMEOUT",
                        f"media_control took {effective_media_ms:.1f}ms (> {MEDIA_TIMEOUT_MS:.0f}ms)",
                    )
                    step_codes.add("AUTOMATION_TIMEOUT")
                elif _TIMEOUT_HINT_RE.search(s_detail):
                    _add_turn_finding(
                        turn_flags,
                        turn_evidence_by_code,
                        "AUTOMATION_TIMEOUT",
                        f"media_control timeout: {s_detail}",
                    )
                    step_codes.add("AUTOMATION_TIMEOUT")
            elif _TIMEOUT_HINT_RE.search(s_detail) and _AUTOMATION_HINT_RE.search(s_detail):
                _add_turn_finding(
                    turn_flags,
                    turn_evidence_by_code,
                    "AUTOMATION_TIMEOUT",
                    f"{s_tool} automation timeout: {s_detail}",
                )
                step_codes.add("AUTOMATION_TIMEOUT")

            if s_tool == "invoke_menu" and (step_failed or not bool(step.get("validation_ok", True))):
                if _MENU_NOT_FOUND_RE.search(combined_detail):
                    _add_turn_finding(
                        turn_flags,
                        turn_evidence_by_code,
                        "MENU_OR_APP_MISHEAR",
                        f"invoke_menu failed: {combined_detail}",
                    )
                    step_codes.add("MENU_OR_APP_MISHEAR")
            elif s_tool == "open_app" and step_failed and _APP_NOT_FOUND_RE.search(combined_detail):
                _add_turn_finding(
                    turn_flags,
                    turn_evidence_by_code,
                    "MENU_OR_APP_MISHEAR",
                    f"open_app failed: {combined_detail}",
                )
                step_codes.add("MENU_OR_APP_MISHEAR")

            if step_failed and not (step_codes & _STEP_EXPLAINED_CODES):
                reason = combined_detail or s_outcome or "step failed"
                _add_turn_finding(
                    turn_flags,
                    turn_evidence_by_code,
                    "OTHER_TOOL_ERROR",
                    f"{s_tool} failed: {reason}",
                )

            if s_tool == "open_app":
                seen_open_app_step = True

        # Check confirm_reply failures tied to this turn.
        for rep in replies:
            if bool(rep.get("approved", False)) and not bool(rep.get("exec_ok", True)):
                r_tool = str(rep.get("tool", "") or "confirm")
                r_detail = str(rep.get("detail", "") or "confirmed step failed")
                r_exec_ms = _as_float(rep.get("exec_ms"))
                rep_codes: set[str] = set()
                if r_tool == "invoke_menu" and _MENU_NOT_FOUND_RE.search(r_detail):
                    _add_turn_finding(
                        turn_flags,
                        turn_evidence_by_code,
                        "MENU_OR_APP_MISHEAR",
                        f"confirm_reply {r_tool}: {r_detail}",
                    )
                    rep_codes.add("MENU_OR_APP_MISHEAR")
                elif _NO_WINDOW_RE.search(r_detail):
                    _add_turn_finding(
                        turn_flags,
                        turn_evidence_by_code,
                        "NO_VISIBLE_WINDOW",
                        f"confirm_reply {r_tool}: {r_detail}",
                    )
                    rep_codes.add("NO_VISIBLE_WINDOW")
                elif (
                    (r_tool == "media_control" and ((r_exec_ms or 0.0) > MEDIA_TIMEOUT_MS or _TIMEOUT_HINT_RE.search(r_detail)))
                    or (_TIMEOUT_HINT_RE.search(r_detail) and _AUTOMATION_HINT_RE.search(r_detail))
                ):
                    _add_turn_finding(
                        turn_flags,
                        turn_evidence_by_code,
                        "AUTOMATION_TIMEOUT",
                        f"confirm_reply {r_tool}: {r_detail}",
                    )
                    rep_codes.add("AUTOMATION_TIMEOUT")
                if not rep_codes:
                    _add_turn_finding(
                        turn_flags,
                        turn_evidence_by_code,
                        "OTHER_TOOL_ERROR",
                        f"confirm_reply {r_tool} failed: {r_detail}",
                    )

        # 2. Context-based XPC_HELPER_ACTIVATION & NO_VISIBLE_WINDOW checks.
        if front_app and screen_elements_count == 0 and _XPC_HELPER_RE.search(front_app):
            _add_turn_finding(
                turn_flags,
                turn_evidence_by_code,
                "XPC_HELPER_ACTIVATION",
                f'front_app="{front_app}" with screen_elements_count=0',
            )

        if screen_elements_count == 0 and "NO_VISIBLE_WINDOW" not in turn_flags:
            front_low = front_app.strip().lower()
            if seen_open_app_step and (len(steps) >= 2 or (front_low and front_low in opened_apps)):
                _add_turn_finding(
                    turn_flags,
                    turn_evidence_by_code,
                    "NO_VISIBLE_WINDOW",
                    f'elements=0 after open_app (front_app="{front_app}")',
                )
            elif prev_turn_had_open_app and not _XPC_HELPER_RE.search(front_app):
                _add_turn_finding(
                    turn_flags,
                    turn_evidence_by_code,
                    "NO_VISIBLE_WINDOW",
                    f'elements=0 after prior open_app (front_app="{front_app}")',
                )

        # 3. VAD_MID_SENTENCE_CUTOFF checks (utterance & rapid double-PTT).
        utt_cutoff_reason = detect_incomplete_utterance(utterance, has_ok_tool=has_ok_tool)
        if utt_cutoff_reason is not None:
            _add_turn_finding(
                turn_flags,
                turn_evidence_by_code,
                "VAD_MID_SENTENCE_CUTOFF",
                utt_cutoff_reason,
            )
        for ptt_reason in rapid_ptt_by_turn_idx.get(turn_index, []):
            _add_turn_finding(
                turn_flags,
                turn_evidence_by_code,
                "VAD_MID_SENTENCE_CUTOFF",
                ptt_reason,
            )

        # 4. TTS_TURN_BLOCKING check: total_post_release_ms - (stt_ms + llm_ms + exec_ms) > 1500ms.
        if total_ms is not None:
            overhead_ms = total_ms - ((stt_ms or 0.0) + (llm_ms or 0.0) + (exec_ms or 0.0))
            if overhead_ms > TTS_BLOCKING_OVERHEAD_MS:
                _add_turn_finding(
                    turn_flags,
                    turn_evidence_by_code,
                    "TTS_TURN_BLOCKING",
                    (
                        f"unaccounted overhead={overhead_ms:.1f}ms (> {TTS_BLOCKING_OVERHEAD_MS:.0f}ms; "
                        f"total={total_ms:.1f} - stt={(stt_ms or 0.0):.1f} "
                        f"- llm={(llm_ms or 0.0):.1f} - exec={(exec_ms or 0.0):.1f})"
                    ),
                )

        # 5. Catch turn-level error when no step was marked error and no error code matched.
        if status == "error" and not any_step_error and not (set(turn_flags) & _STEP_EXPLAINED_CODES):
            _add_turn_finding(
                turn_flags,
                turn_evidence_by_code,
                "OTHER_TOOL_ERROR",
                "turn status=error with no failed step detail",
            )

        for code in turn_flags:
            findings.append(
                {
                    "code": code,
                    "turn_index": turn_index,
                    "turn_id": turn_id,
                    "ts": turn_ts,
                    "evidence": "; ".join(turn_evidence_by_code[code]),
                }
            )
            root_cause_counts[code] += 1

        confirm_summary: dict[str, Any] | None = None
        if replies:
            last_rep = replies[-1]
            confirm_summary = {
                "approved": bool(last_rep.get("approved", False)),
                "exec_ok": bool(last_rep.get("exec_ok", False)),
                "tool": str(last_rep.get("tool", "") or ""),
                "exec_ms": _as_float(last_rep.get("exec_ms")),
            }

        turns_out.append(
            {
                "index": turn_index,
                "turn_id": turn_id,
                "ts": turn_ts,
                "utterance": utterance,
                "front_app": front_app,
                "screen_elements_count": screen_elements_count,
                "stt_ms": stt_ms,
                "ax_ms": ax_ms,
                "llm_ms": llm_ms,
                "exec_ms": exec_ms,
                "tts_ttfb_ms": tts_ttfb_ms,
                "total_post_release_ms": total_ms,
                "tools": tools,
                "status": status,
                "awaiting_confirm": bool(turn.get("awaiting_confirm", False)),
                "confirm_reply": confirm_summary,
                "flags": turn_flags,
            }
        )

        prev_turn_had_open_app = has_open_app

    # Session header metadata (from the latest selected session_start, or fallback to turns).
    active_header: Mapping[str, Any] | None = None
    for session in reversed(selected_sessions):
        hdr = _session_header(session)
        if hdr is not None:
            active_header = hdr
            break

    first_ts = str(selected_events[0].get("ts", "")) if selected_events else None
    last_ts = str(selected_events[-1].get("ts", "")) if selected_events else None
    start_ts = str(active_header.get("ts", "")) if active_header else first_ts

    model_label = ""
    if active_header is not None:
        model_label = str(active_header.get("model_label", "") or "")
    if not model_label and turn_events_list:
        first_model = turn_events_list[0][1].get("model")
        if isinstance(first_model, Mapping):
            model_label = str(first_model.get("label", "") or "")

    mode = str(active_header.get("mode", "") or "unknown") if active_header else "unknown"
    offline: bool | None = None
    if active_header is not None and isinstance(active_header.get("offline"), bool):
        offline = bool(active_header["offline"])
    if last_connectivity_online is not None:
        offline = not last_connectivity_online
    elif offline is None and turn_events_list:
        first_model = turn_events_list[0][1].get("model")
        if isinstance(first_model, Mapping) and isinstance(first_model.get("offline"), bool):
            offline = bool(first_model["offline"])

    total_turns = len(turns_out)
    success_rate_pct = round(100.0 * status_counts["ok"] / total_turns, 1) if total_turns > 0 else 0.0

    latency_summary = {field: summarize_series(latency_buckets[field]) for field in LATENCY_FIELDS}

    return {
        "file": source_path,
        "scope": {
            "last_session": bool(last_session),
            "include_tmp": bool(include_tmp),
            "total_events_in_file": len(events),
            "selected_events": len(selected_events),
            "parse_errors": int(parse_errors),
            "total_sessions": len(sessions),
            "real_sessions": len(real_sessions),
            "filtered_tmp_sessions": filtered_tmp_sessions,
            "selected_sessions": len(selected_sessions),
            "fallback_tmp_session": fallback_tmp_session,
        },
        "session": {
            "start_ts": start_ts,
            "end_ts": last_ts,
            "model_label": model_label or "unknown",
            "mode": mode,
            "offline": offline,
            "socket": str(active_header.get("socket", "")) if active_header else "",
            "no_mic": bool(active_header.get("no_mic")) if active_header else None,
            "no_tts": bool(active_header.get("no_tts")) if active_header else None,
            "is_tmp_session": is_tmp_session(active_header),
            "total_turns": total_turns,
            "counts": status_counts,
            "success_rate_pct": success_rate_pct,
            "confirm_replies": confirm_stats,
            "events": event_counts,
        },
        "latency_ms": latency_summary,
        "root_causes": {
            "counts": root_cause_counts,
            "total_findings": len(findings),
            "findings": findings,
        },
        "turns": turns_out,
    }


def audit_file(
    path: str | pathlib.Path,
    *,
    last_session: bool = True,
    include_tmp: bool = False,
) -> dict[str, Any]:
    """Validate, load, and audit a JSONL live trace file."""
    resolved = validate_trace_path(path)
    events, parse_errors = load_trace_events(resolved)
    return audit_events(
        events,
        last_session=last_session,
        include_tmp=include_tmp,
        source_path=str(resolved),
        parse_errors=parse_errors,
    )


def _fmt_ms(val: float | None) -> str:
    if val is None:
        return "-"
    if abs(val) >= 100.0 or val == 0.0:
        return f"{val:.0f}"
    return f"{val:.1f}"


def _truncate(text: str, width: int) -> str:
    clean = re.sub(r"\s+", " ", text).strip()
    if not clean:
        return "-"
    if len(clean) <= width:
        return clean
    return clean[: max(1, width - 3)] + "..."


def format_report(report: Mapping[str, Any]) -> str:
    """Render a compact, scannable forensic diagnosis report for terminal inspection."""
    scope = report["scope"]
    sess = report["session"]
    counts = sess["counts"]
    lat = report["latency_ms"]
    rc = report["root_causes"]
    turns = report["turns"]

    lines: list[str] = []
    lines.append("=== BIP LIVE TRACE FORENSIC AUDIT ===")
    if report.get("file"):
        lines.append(f"File:    {report['file']}")

    scope_label = "last-session" if scope["last_session"] else "all-sessions"
    scope_note = (
        f"Scope:   {scope_label} "
        f"(selected {scope['selected_sessions']}/{scope['total_sessions']} sessions; "
        f"real={scope['real_sessions']}, tmp_skipped={scope['filtered_tmp_sessions']}"
    )
    if scope["parse_errors"]:
        scope_note += f", parse_errors={scope['parse_errors']}"
    scope_note += ")"
    lines.append(scope_note)
    if scope["fallback_tmp_session"]:
        lines.append("Note:    No non-/tmp sessions found; showing latest /tmp session.")

    # 1. Session Summary
    lines.append("")
    lines.append("[1] SESSION SUMMARY")
    offline_str = "offline" if sess["offline"] is True else ("online" if sess["offline"] is False else "unknown")
    lines.append(
        f"  Start:   {sess['start_ts'] or '-'}   |   Model: {sess['model_label']}   |   "
        f"Mode: {sess['mode']} ({offline_str})"
    )
    lines.append(
        f"  Turns:   {sess['total_turns']}   "
        f"(OK={counts['ok']}  Error={counts['error']}  Denied={counts['denied']}  "
        f"Confirm={counts['confirm']}  Incomplete={counts.get('incomplete', 0)})   |   "
        f"Success: {sess['success_rate_pct']:.1f}%"
    )
    ev_c = sess["events"]
    cr = sess["confirm_replies"]
    lines.append(
        f"  Events:  triggers={ev_c['trigger']}  audio={ev_c['audio']}  "
        f"connectivity={ev_c['connectivity']}  "
        f"confirm_replies={cr['total']} (ok={cr['exec_ok']}, err={cr['exec_error']})"
    )

    # 2. Latency Breakdown
    lines.append("")
    lines.append("[2] LATENCY BREAKDOWN (ms)")
    lines.append(f"  {'metric':<22} {'n':>4} {'p50':>8} {'p95':>8} {'max':>8}")
    lines.append(f"  {'-' * 22} {'-' * 4} {'-' * 8} {'-' * 8} {'-' * 8}")
    for field in LATENCY_FIELDS:
        stat = lat[field]
        lines.append(
            f"  {field:<22} {stat['count']:>4} "
            f"{_fmt_ms(stat['p50']):>8} {_fmt_ms(stat['p95']):>8} {_fmt_ms(stat['max']):>8}"
        )

    # 3. Root-Cause Diagnosis
    lines.append("")
    lines.append("[3] FAILURE ROOT-CAUSE DIAGNOSIS")
    active_codes = [(code, rc["counts"][code]) for code in ROOT_CAUSE_CODES if rc["counts"][code] > 0]
    if not active_codes:
        lines.append("  Clean session — 0 root-cause flags triggered.")
    else:
        for code, count in active_codes:
            lines.append(f"  - {code}: {count}")
            code_items = [f for f in rc["findings"] if f["code"] == code]
            for item in code_items[:5]:
                prefix = f"T{item['turn_index']}" if item["turn_index"] is not None else "SESSION"
                lines.append(f"      [{prefix}] {_truncate(item['evidence'], 96)}")
            if len(code_items) > 5:
                lines.append(f"      ... +{len(code_items) - 5} more")

    # 4. Per-Turn Compact Table
    lines.append("")
    lines.append("[4] PER-TURN TIMELINE")
    if not turns:
        lines.append("  (no turn events in selected scope)")
    else:
        header = (
            f"  {'#':>2} | {'utt':<32} | {'model_ms':>8} | {'exec_ms':>7} | "
            f"{'total_ms':>8} | {'tools':<22} | {'status':<10} | flags"
        )
        lines.append(header)
        lines.append(
            f"  {'-' * 2}-+-{'-' * 32}-+-{'-' * 8}-+-{'-' * 7}-+-"
            f"{'-' * 8}-+-{'-' * 22}-+-{'-' * 10}-+-{'-' * 20}"
        )
        for turn in turns:
            utt_s = _truncate(turn["utterance"], 32)
            tools_s = _truncate(",".join(turn["tools"]) if turn["tools"] else "-", 22)
            flags_s = ",".join(turn["flags"]) if turn["flags"] else "-"
            status_s = turn["status"].upper()
            lines.append(
                f"  {turn['index']:>2} | {utt_s:<32} | {_fmt_ms(turn['llm_ms']):>8} | "
                f"{_fmt_ms(turn['exec_ms']):>7} | {_fmt_ms(turn['total_post_release_ms']):>8} | "
                f"{tools_s:<22} | {status_s:<10} | {flags_s}"
            )

    return "\n".join(lines)


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="trace_audit.py",
        description="Fast forensic auditor for Bip live JSONL traces (runs/live_traces.jsonl).",
    )
    parser.add_argument(
        "path",
        nargs="?",
        default=str(DEFAULT_TRACE_LOG_PATH),
        help=f"Path to JSONL trace file (default: {DEFAULT_TRACE_LOG_PATH})",
    )
    parser.add_argument(
        "--last-session",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Focus on the latest real non-/tmp session (default: True; use --no-last-session for all).",
    )
    parser.add_argument(
        "--all-sessions",
        action="store_true",
        default=False,
        help="Audit all real sessions in the trace file (alias for --no-last-session).",
    )
    parser.add_argument(
        "--include-tmp",
        action="store_true",
        default=False,
        help="Include /tmp and pytest sessions instead of filtering them out.",
    )
    parser.add_argument(
        "--json",
        dest="json_output",
        action="store_true",
        default=False,
        help="Emit structured JSON report to stdout.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    last_session = False if args.all_sessions else bool(args.last_session)

    try:
        report = audit_file(
            args.path,
            last_session=last_session,
            include_tmp=bool(args.include_tmp),
        )
    except (FileNotFoundError, PermissionError, ValueError, OSError) as exc:
        print(f"trace_audit error: {exc}", file=sys.stderr)
        return 2

    if args.json_output:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(format_report(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
