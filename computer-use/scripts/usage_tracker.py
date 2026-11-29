#!/usr/bin/env python3
"""Read-only Usage, Credits & Resource Watcher for the Bip hackathon build.

Tracks:
  1. Distil Labs credits, burn rate ($/hr), datasets, teacher-evals, SLMs, deployments (via local Air CLI).
  2. External API usage (Gemini, Tavily vs chDB offline cache, Gradium WS vs offline ptts) from local artifacts.
  3. Hardware & compute load (disk, memory, loadavg, active Python/MLX/Swift/Distil processes) across
     `mbp` (marks `SLEEPING (expected)` when lid-closed), `ai2`, `ai3`, and local `air`.

Writes:
  - `runs/usage_report.md`
  - `runs/usage_snapshot.json`

Security:
  - Strictly read-only on all external services and telemetry stores.
  - Zero secrets accessed, logged, or written.
  - Strictly `shell=False` on all subprocess calls (passes `scripts/check_secrets.py`).
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import json
import os
import pathlib
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from collections.abc import Sequence
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parent.parent
RUNS_DIR = ROOT / "runs"
EVAL_DIR = ROOT / "out" / "eval"
REPORT_MD = RUNS_DIR / "usage_report.md"
SNAPSHOT_JSON = RUNS_DIR / "usage_snapshot.json"
DISTIL_BUDGET_JSON = RUNS_DIR / "distil_budget.json"
ESCALATED_TRACES_JSONL = RUNS_DIR / "escalated_traces.jsonl"
DEFAULT_LOCAL_TELEMETRY_DIR = pathlib.Path.home() / "Library" / "Caches" / "Bip" / "telemetry"


def _resolve_safe_read_path(
    raw_path: str | pathlib.Path,
    allowed_roots: Sequence[pathlib.Path] | None = None,
) -> pathlib.Path:
    """Validate and canonicalize a local file path against allowed roots to prevent path traversal."""
    raw_str = os.fspath(raw_path)
    if not raw_str or "\x00" in raw_str:
        raise ValueError("Invalid empty or null-byte path")
    candidate_raw = pathlib.Path(raw_str)
    if ".." in candidate_raw.parts:
        raise ValueError(f"Path traversal segment '..' rejected: {raw_str}")
    resolved = candidate_raw.expanduser().resolve()
    roots = (
        allowed_roots
        if allowed_roots is not None
        else (
            ROOT,
            pathlib.Path.cwd(),
            pathlib.Path(tempfile.gettempdir()),
            pathlib.Path(tempfile.gettempdir()).resolve(),
            pathlib.Path.home() / "Library" / "Caches" / "Bip",
            pathlib.Path.home() / "Documents" / "BipDemo",
        )
    )
    for root in roots:
        resolved_root = pathlib.Path(root).expanduser().resolve()
        try:
            if resolved.is_relative_to(resolved_root) and (
                os.path.commonpath([str(resolved_root), str(resolved)]) == str(resolved_root)
            ):
                return resolved
        except ValueError:
            continue
    raise ValueError(f"Path outside allowed roots: {resolved}")
LOCAL_DISTIL_BIN = pathlib.Path.home() / ".local" / "bin" / "distil"
SLEEP_EXPECTED_HOSTS = {"mbp"}

DEFAULT_STARTING_USD = 200.0
WARN_SPENT_USD = 100.0
CRIT_SPENT_USD = 140.0
RUNAWAY_BURN_USD_PER_HR = 40.0
RUNAWAY_CYCLE_DELTA_USD = 15.0

# Conservative rough cost estimates (USD per call) clearly labeled as estimates in reports
EST_GEMINI_EVAL_USD_PER_CALL = 0.0015
EST_GEMINI_ESCALATION_USD_PER_CALL = 0.0050

SSH_BASE = ["ssh", "-o", "ConnectTimeout=5", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new"]

# Remote read-only probe script executed via `python3 -c` over SSH (no secrets, shell=False locally)
_REMOTE_HW_PY = r"""
import json, os, re, shutil, subprocess

out = {"ok": True}
du = shutil.disk_usage("/")
out["disk"] = {
    "total_gb": round(du.total / (1024**3), 1),
    "used_gb": round(du.used / (1024**3), 1),
    "free_gb": round(du.free / (1024**3), 1),
    "pct_used": round((du.used / du.total) * 100.0, 1) if du.total else 0.0,
}

def _run(args):
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=8, check=False)
        return p.stdout if p.returncode == 0 else ""
    except Exception:
        return ""

mem_raw = _run(["sysctl", "-n", "hw.memsize"]).strip()
total_bytes = int(mem_raw) if mem_raw.isdigit() else 0
vm = _run(["vm_stat"])
page_sz = 16384
m_ps = re.search(r"page size of (\d+) bytes", vm)
if m_ps:
    page_sz = int(m_ps.group(1))
pages = {}
for ln in vm.splitlines():
    if ":" in ln:
        k, v = ln.split(":", 1)
        v = v.strip().rstrip(".")
        if v.isdigit():
            pages[k.strip()] = int(v)
free_pages = pages.get("Pages free", 0) + pages.get("Pages speculative", 0) + pages.get("Pages inactive", 0)
used_pages = pages.get("Pages active", 0) + pages.get("Pages wired down", 0) + pages.get("Pages occupied by compressor", 0)
out["memory"] = {
    "total_gb": round(total_bytes / (1024**3), 1) if total_bytes else 0.0,
    "used_gb": round((used_pages * page_sz) / (1024**3), 1),
    "avail_gb": round((free_pages * page_sz) / (1024**3), 1),
    "compressed_gb": round((pages.get("Pages occupied by compressor", 0) * page_sz) / (1024**3), 1),
}

la = _run(["sysctl", "-n", "vm.loadavg"]).strip().strip("{}").strip()
out["loadavg"] = la

ps_out = _run(["ps", "-axo", "pid,ppid,pcpu,pmem,rss,etime,command"])
pat = re.compile(r"(python|mlx|swift|distil|bip|omlx|vllm|llama)", re.I)
ignore = re.compile(r"(usage_tracker\.py|sync\.py|chrome-headless|CrashReporter|grep|ssh -o|python3?\s+-\s*$|/bin/bash -c|distil\s+(billing|slm|dataset|teacher-evaluation|training-dataset|deployment)\s+(balance|list|show))", re.I)
my_pids = {str(os.getpid()), str(os.getppid())}
procs = []
for ln in ps_out.splitlines()[1:]:
    parts = ln.strip().split(None, 6)
    if len(parts) < 7:
        continue
    pid, ppid, pcpu, pmem, rss, etime, cmd = parts
    if pid in my_pids or ppid in my_pids:
        continue
    if not pat.search(cmd) or ignore.search(cmd):
        continue
    try:
        rss_mb = round(int(rss) / 1024.0, 1)
    except ValueError:
        rss_mb = 0.0
    procs.append({
        "pid": int(pid) if pid.isdigit() else pid,
        "cpu_pct": float(pcpu) if pcpu.replace(".", "", 1).isdigit() else 0.0,
        "mem_pct": float(pmem) if pmem.replace(".", "", 1).isdigit() else 0.0,
        "rss_mb": rss_mb,
        "etime": etime,
        "cmd": cmd[:120],
    })
procs.sort(key=lambda x: (-x["cpu_pct"], -x["rss_mb"]))
out["processes"] = procs[:12]
print(json.dumps(out))
"""

def _resolve_local_distil_bin() -> str:
    if LOCAL_DISTIL_BIN.exists():
        return str(LOCAL_DISTIL_BIN)
    return shutil.which("distil") or str(LOCAL_DISTIL_BIN)


def _run_local_distil(args: list[str], timeout: int = 15) -> Any:
    distil_bin = _resolve_local_distil_bin()
    rc, stdout, stderr = _run_cmd([distil_bin] + args, timeout=timeout)
    if rc != 0:
        return {"_error": (stderr or stdout or f"rc={rc}").strip()[:240]}
    txt = stdout.strip()
    if not txt:
        return []
    try:
        return json.loads(txt)
    except json.JSONDecodeError:
        return {"_raw": txt[:240]}


def _utc_now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _parse_iso(ts: str | None) -> dt.datetime | None:
    if not ts:
        return None
    try:
        return dt.datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None


def _fmt_duration(seconds: float | None) -> str:
    if seconds is None or seconds < 0:
        return "-"
    s = int(seconds)
    if s < 60:
        return f"{s}s"
    m, s = divmod(s, 60)
    if m < 60:
        return f"{m}m{s:02d}s"
    h, m = divmod(m, 60)
    return f"{h}h{m:02d}m"


def _run_cmd(cmd: list[str], timeout: int = 25, stdin_text: str | None = None) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            cmd,
            input=stdin_text,
            capture_output=True,
            text=True,
            timeout=timeout,
            shell=False,
            check=False,
        )
        return proc.returncode, proc.stdout, proc.stderr
    except subprocess.TimeoutExpired:
        return 124, "", "timeout"
    except Exception as exc:
        return 1, "", str(exc)


# ---------------------------------------------------------------------------
# 1. Distil Labs Credits & Jobs
# ---------------------------------------------------------------------------


def _classify_status(raw_status: str | None) -> str:
    st = (raw_status or "").strip().upper()
    if not st:
        return "unknown"
    if any(tok in st for tok in ("FAIL", "ERROR")):
        return "failed"
    if "CANCEL" in st:
        return "cancelled"
    if any(tok in st for tok in ("SUCCESS", "COMPLETE", "READY", "DONE")):
        return "succeeded"
    if any(tok in st for tok in ("QUEUE", "PENDING", "WAIT", "CREATED")):
        return "queued"
    if any(tok in st for tok in ("RUN", "PROGRESS", "START", "TRAIN", "EVAL", "DEPLOY", "UPLOAD", "PROCESS")):
        return "active"
    return "active"


def poll_distil_local(starting_usd: float, prev_history: list[dict[str, Any]]) -> dict[str, Any]:
    now = _utc_now()
    error: str | None = None
    balance_usd: float | None = None
    jobs: list[dict[str, Any]] = []
    datasets_count = 0

    kinds: dict[str, tuple[str, bool]] = {
        "slm": ("slm", True),
        "teacher_evaluation": ("teacher-evaluation", True),
        "dataset": ("dataset", True),
        "training_dataset": ("training-dataset", False),
        "deployment": ("deployment", True),
    }

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        f_bal = pool.submit(_run_local_distil, ["billing", "balance", "--output", "json"], 15)
        f_lists = {
            key: pool.submit(_run_local_distil, [cli_name, "list", "--output", "json"], 15)
            for key, (cli_name, _has_show) in kinds.items()
        }
        bal = f_bal.result()
        raw_lists = {key: fut.result() for key, fut in f_lists.items()}

    if isinstance(bal, dict):
        if "_error" in bal:
            error = bal["_error"]
        elif "balance" in bal and isinstance(bal["balance"], dict) and "usd" in bal["balance"]:
            balance_usd = float(bal["balance"]["usd"])
        elif "balance_cents" in bal:
            balance_usd = float(bal["balance_cents"]) / 100.0

    # Collect items needing `show` for exact status and fetch them in parallel
    pending_items: list[tuple[str, str, dict[str, Any], bool]] = []
    for key, (cli_name, has_show) in kinds.items():
        listing = raw_lists.get(key)
        if isinstance(listing, dict) and "_error" in listing:
            if error is None:
                error = f"{cli_name} list: {listing['_error']}"
            continue
        items = listing if isinstance(listing, list) else listing.get("items", []) if isinstance(listing, dict) else []
        if key == "dataset":
            datasets_count = len(items)
        for item in items[:20]:
            if isinstance(item, dict):
                pending_items.append((key, cli_name, dict(item), has_show))

    def _enrich(entry: tuple[str, str, dict[str, Any], bool]) -> tuple[str, dict[str, Any]]:
        key, cli_name, row, has_show = entry
        if has_show and "status" not in row and row.get("id"):
            detail = _run_local_distil([cli_name, "show", str(row["id"]), "--output", "json"], timeout=10)
            if isinstance(detail, dict) and "_error" not in detail:
                row.update(detail)
        return key, row

    enriched_rows: list[tuple[str, dict[str, Any]]] = []
    if pending_items:
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            enriched_rows = list(pool.map(_enrich, pending_items))

    for kind, item in enriched_rows:
        jid = str(item.get("id", "?"))
        raw_status = str(item.get("status", "") or ("READY" if kind == "training_dataset" else ""))
        bucket = _classify_status(raw_status)
        created_at = item.get("created_at")
        created_dt = _parse_iso(created_at)
        updated_dt = _parse_iso(item.get("updated_at") or item.get("completed_at"))
        if updated_dt and created_dt:
            runtime_sec = max(0.0, (updated_dt - created_dt).total_seconds())
        elif created_dt:
            runtime_sec = max(0.0, (now - created_dt).total_seconds())
        else:
            runtime_sec = None
        jobs.append(
            {
                "kind": kind,
                "id": jid,
                "status": raw_status or "UNKNOWN",
                "bucket": bucket,
                "created_at": created_at,
                "runtime_sec": round(runtime_sec, 1) if runtime_sec is not None else None,
                "runtime_human": _fmt_duration(runtime_sec),
                "operation": item.get("operation") or item.get("dataset_id") or item.get("model_name") or "",
            }
        )

    if balance_usd is None and DISTIL_BUDGET_JSON.exists():
        try:
            safe_budget = _resolve_safe_read_path(DISTIL_BUDGET_JSON, (ROOT,))
            fb = json.loads(safe_budget.read_text(encoding="utf-8"))
            if fb.get("total_balance_usd") is not None:
                balance_usd = float(fb["total_balance_usd"])
        except Exception:
            pass

    spent_usd = round(starting_usd - balance_usd, 2) if balance_usd is not None else None

    # Update rolling balance history (max 288 points = 24h at 5-min interval)
    history = list(prev_history[-287:])
    cycle_delta_usd = 0.0
    if spent_usd is not None:
        if history and history[-1].get("spent_usd") is not None:
            cycle_delta_usd = round(spent_usd - float(history[-1]["spent_usd"]), 2)
        history.append({"ts": now.isoformat(timespec="seconds"), "spent_usd": spent_usd, "balance_usd": balance_usd})

    # Compute burn rate ($/hr): prefer last ~60 min window, fallback to full tracked span
    burn_rate_usd_per_hr = 0.0
    if len(history) >= 2 and spent_usd is not None:
        cutoff = now - dt.timedelta(hours=1)
        ref = history[0]
        for pt in history:
            pt_dt = _parse_iso(pt.get("ts"))
            if pt_dt and pt_dt >= cutoff:
                ref = pt
                break
        ref_dt = _parse_iso(ref.get("ts"))
        if ref_dt:
            elapsed_hr = (now - ref_dt).total_seconds() / 3600.0
            delta_usd = spent_usd - float(ref.get("spent_usd", spent_usd))
            if elapsed_hr >= (1.0 / 60.0) and delta_usd > 0:
                burn_rate_usd_per_hr = round(delta_usd / elapsed_hr, 2)

    counts = {"active": 0, "queued": 0, "succeeded": 0, "failed": 0, "cancelled": 0, "unknown": 0}
    for j in jobs:
        counts[j["bucket"]] = counts.get(j["bucket"], 0) + 1

    # Cross-check runs/distil_budget.json if present
    budget_file_info: dict[str, Any] | None = None
    if DISTIL_BUDGET_JSON.exists():
        try:
            safe_budget = _resolve_safe_read_path(DISTIL_BUDGET_JSON, (ROOT,))
            bd = json.loads(safe_budget.read_text(encoding="utf-8"))
            budget_file_info = {
                "checked_at": bd.get("checked_at"),
                "total_spent_usd": bd.get("total_spent_usd"),
                "total_balance_usd": bd.get("total_balance_usd"),
                "accounts": len(bd.get("accounts", [])),
            }
        except Exception:
            pass

    return {
        "host": "air (local CLI)",
        "starting_usd": starting_usd,
        "balance_usd": balance_usd,
        "spent_usd": spent_usd,
        "cycle_delta_usd": cycle_delta_usd,
        "burn_rate_usd_per_hr": burn_rate_usd_per_hr,
        "datasets_count": datasets_count,
        "job_counts": counts,
        "jobs": jobs,
        "budget_file": budget_file_info,
        "history": history,
        "error": error,
    }


# ---------------------------------------------------------------------------
# 2. External API Usage (Gemini, Tavily, Gradium) — Read-Only Artifacts
# ---------------------------------------------------------------------------


def _scan_sqlite_telemetry(db_path: pathlib.Path) -> dict[str, Any]:
    """Read-only inspection of a SQLite telemetry fallback DB (if present)."""
    stats: dict[str, Any] = {
        "agent_runs": 0,
        "offline_runs": 0,
        "bytes_uploaded": 0,
        "tavily_live_calls": 0,
        "tavily_cache_rows": 0,
        "tavily_offline_hits": 0,
        "gemini_runs": 0,
        "gemini_bytes": 0,
        "gradium_online_calls": 0,
        "ptts_offline_calls": 0,
    }
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=2.0)
    except Exception:
        return stats
    try:
        cur = conn.cursor()
        tables = {r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if "agent_runs" in tables:
            row = cur.execute(
                "SELECT COUNT(*), SUM(CASE WHEN offline=1 THEN 1 ELSE 0 END), COALESCE(SUM(bytes_uploaded),0) FROM agent_runs"
            ).fetchone()
            if row:
                stats["agent_runs"] = int(row[0] or 0)
                stats["offline_runs"] = int(row[1] or 0)
                stats["bytes_uploaded"] = int(row[2] or 0)
            for model, offline, tools_csv, b_up in cur.execute(
                "SELECT model, offline, tools_csv, bytes_uploaded FROM agent_runs"
            ):
                m_low = str(model or "").lower()
                t_low = str(tools_csv or "").lower()
                is_off = int(offline or 0) == 1
                b_int = int(b_up or 0)
                if "gemini" in m_low or "escalate" in t_low:
                    stats["gemini_runs"] += 1
                    stats["gemini_bytes"] += b_int
                if "web_search" in t_low or "tavily" in t_low or "extract" in t_low:
                    if is_off or b_int == 0:
                        stats["tavily_offline_hits"] += 1
                    else:
                        stats["tavily_live_calls"] += 1
                if is_off:
                    stats["ptts_offline_calls"] += 1
                else:
                    stats["gradium_online_calls"] += 1
        if "tavily_cache" in tables:
            row = cur.execute("SELECT COUNT(*) FROM tavily_cache").fetchone()
            if row:
                stats["tavily_cache_rows"] = int(row[0] or 0)
    except Exception:
        pass
    finally:
        conn.close()
    return stats


def _scan_jsonl_telemetry_file(path: pathlib.Path, api: dict[str, Any]) -> None:
    try:
        safe_path = _resolve_safe_read_path(path)
        lines = safe_path.read_text(encoding="utf-8", errors="ignore").splitlines()
    except (OSError, ValueError):
        return
    for ln in lines:
        ln = ln.strip()
        if not ln:
            continue
        try:
            obj = json.loads(ln)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict):
            continue
        src = str(obj.get("source", "") or "").lower()
        mode = str(obj.get("tts_mode", obj.get("mode", "")) or "").lower()
        model = str(obj.get("model", "") or "").lower()
        b_up = int(obj.get("bytes_uploaded", 0) or 0)
        if src == "tavily":
            api["tavily"]["live_calls"] += 1
            api["tavily"]["bytes_uploaded"] += b_up
        elif src == "tavily_cache":
            api["tavily"]["cache_hits"] += 1
        if mode == "gradium_online" or "gradium" in mode:
            api["gradium"]["realtime_ws_calls"] += 1
        elif mode == "ptts_offline" or "ptts" in mode or "phonon" in mode:
            api["gradium"]["offline_phonon_calls"] += 1
        if "gemini" in model and path != ESCALATED_TRACES_JSONL:
            api["gemini"]["telemetry_calls"] += 1
            api["gemini"]["bytes_uploaded"] += b_up


def collect_external_api_usage() -> dict[str, Any]:
    api: dict[str, Any] = {
        "gemini": {
            "eval_calls": 0,
            "eval_errors": 0,
            "eval_files": [],
            "escalation_calls": 0,
            "telemetry_calls": 0,
            "verified_calls": 0,
            "bytes_uploaded": 0,
            "models": {},
            "est_cost_usd": 0.0,
        },
        "tavily": {
            "live_calls": 0,
            "cache_hits": 0,
            "chdb_cached_entries": 0,
            "bytes_uploaded": 0,
        },
        "gradium": {
            "realtime_ws_calls": 0,
            "offline_phonon_calls": 0,
        },
        "telemetry_sources_scanned": [],
    }

    # 1. Escalated traces (Gemini Computer Use)
    if ESCALATED_TRACES_JSONL.exists():
        api["telemetry_sources_scanned"].append(str(ESCALATED_TRACES_JSONL.relative_to(ROOT)))
        try:
            safe_traces = _resolve_safe_read_path(ESCALATED_TRACES_JSONL, (ROOT,))
            for ln in safe_traces.read_text(encoding="utf-8", errors="ignore").splitlines():
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    entry = json.loads(ln)
                except json.JSONDecodeError:
                    continue
                if not isinstance(entry, dict):
                    continue
                api["gemini"]["escalation_calls"] += 1
                api["gemini"]["bytes_uploaded"] += int(entry.get("bytes_uploaded", 0) or 0)
                model = str(entry.get("model", "unknown"))
                api["gemini"]["models"][model] = api["gemini"]["models"].get(model, 0) + 1
                if entry.get("verified") is True:
                    api["gemini"]["verified_calls"] += 1
        except OSError:
            pass

    # 2. Eval JSON scorecards in out/eval/*.json
    eval_cost_usd = 0.0
    seen_eval_keys: set[tuple[str, Any]] = set()
    if EVAL_DIR.exists():
        for jp in sorted(EVAL_DIR.glob("*.json")):
            api["telemetry_sources_scanned"].append(str(jp.relative_to(ROOT)))
            try:
                safe_jp = _resolve_safe_read_path(jp, (EVAL_DIR,))
                data = json.loads(safe_jp.read_text(encoding="utf-8", errors="ignore"))
            except Exception:
                continue
            rows = data if isinstance(data, list) else [data] if isinstance(data, dict) else []
            for row in rows:
                if not isinstance(row, dict):
                    continue
                backend = str(row.get("backend", "") or "").lower()
                mname = str(row.get("model_name", "") or "")
                total_rows = int(row.get("total_rows", 0) or 0)
                if total_rows <= 0:
                    continue
                if backend == "gemini" or "gemini" in mname.lower():
                    dedup_key = (mname, row.get("evaluated_at_epoch"))
                    if dedup_key in seen_eval_keys:
                        continue
                    seen_eval_keys.add(dedup_key)
                    err_rate = float(row.get("error_rate", 0.0) or 0.0)
                    api["gemini"]["eval_calls"] += total_rows
                    api["gemini"]["eval_errors"] += round(total_rows * err_rate)
                    api["gemini"]["eval_files"].append(jp.name)
                    if mname:
                        api["gemini"]["models"][mname] = api["gemini"]["models"].get(mname, 0) + total_rows
                    b_per_turn = int(row.get("bytes_uploaded_per_turn", 0) or 0)
                    if b_per_turn > 0:
                        api["gemini"]["bytes_uploaded"] += b_per_turn * total_rows
                    if row.get("eval_run_cost_usd") is not None:
                        eval_cost_usd += float(row["eval_run_cost_usd"])
                    elif row.get("cost_per_1k_turns_usd") is not None:
                        eval_cost_usd += (float(row["cost_per_1k_turns_usd"]) * total_rows) / 1000.0
                    else:
                        eval_cost_usd += total_rows * EST_GEMINI_EVAL_USD_PER_CALL

    # 3. Telemetry files in runs/telemetry* and ~/Library/Caches/Bip/telemetry
    candidate_paths: list[pathlib.Path] = []
    if RUNS_DIR.exists():
        for p in sorted(RUNS_DIR.glob("telemetry*")):
            candidate_paths.append(p)
        for p in sorted(RUNS_DIR.glob("*tts*.jsonl")):
            candidate_paths.append(p)
        for p in sorted(RUNS_DIR.glob("*voice*.jsonl")):
            candidate_paths.append(p)
    if DEFAULT_LOCAL_TELEMETRY_DIR.exists():
        for p in sorted(DEFAULT_LOCAL_TELEMETRY_DIR.rglob("*")):
            if p.is_file():
                candidate_paths.append(p)

    seen: set[pathlib.Path] = set()
    for p in candidate_paths:
        if p in seen or not p.exists():
            continue
        seen.add(p)
        if p.is_dir():
            for child in sorted(p.rglob("*")):
                if child.is_file() and child.suffix in {".db", ".sqlite", ".sqlite3", ".jsonl", ".json"}:
                    candidate_paths.append(child)
            continue
        label = str(p.relative_to(ROOT)) if p.is_relative_to(ROOT) else str(p)
        api["telemetry_sources_scanned"].append(label)
        if p.suffix in {".db", ".sqlite", ".sqlite3"}:
            st = _scan_sqlite_telemetry(p)
            api["tavily"]["live_calls"] += st["tavily_live_calls"]
            api["tavily"]["cache_hits"] += st["tavily_offline_hits"]
            api["tavily"]["chdb_cached_entries"] += st["tavily_cache_rows"]
            api["gemini"]["telemetry_calls"] += st["gemini_runs"]
            api["gemini"]["bytes_uploaded"] += st["gemini_bytes"]
            api["gradium"]["realtime_ws_calls"] += st["gradium_online_calls"]
            api["gradium"]["offline_phonon_calls"] += st["ptts_offline_calls"]
        elif p.suffix in {".jsonl", ".log"}:
            _scan_jsonl_telemetry_file(p, api)
        elif p.suffix == ".json":
            try:
                safe_p = _resolve_safe_read_path(p)
                obj = json.loads(safe_p.read_text(encoding="utf-8", errors="ignore"))
                if isinstance(obj, dict):
                    if "tavily_live_calls" in obj:
                        api["tavily"]["live_calls"] += int(obj.get("tavily_live_calls", 0) or 0)
                    if "tavily_cache_hits" in obj:
                        api["tavily"]["cache_hits"] += int(obj.get("tavily_cache_hits", 0) or 0)
                    if "gradium_online_calls" in obj:
                        api["gradium"]["realtime_ws_calls"] += int(obj.get("gradium_online_calls", 0) or 0)
                    if "ptts_offline_calls" in obj:
                        api["gradium"]["offline_phonon_calls"] += int(obj.get("ptts_offline_calls", 0) or 0)
                    if "total_bytes_uploaded" in obj:
                        api["gemini"]["bytes_uploaded"] += int(obj.get("total_bytes_uploaded", 0) or 0)
            except Exception:
                pass

    # Measured eval cost + conservative escalation cost estimate
    est_cost = eval_cost_usd + api["gemini"]["escalation_calls"] * EST_GEMINI_ESCALATION_USD_PER_CALL
    api["gemini"]["est_cost_usd"] = round(est_cost, 4)
    return api


# ---------------------------------------------------------------------------
# 3. Hardware & Compute Usage (local air, mbp, ai2, ai3)
# ---------------------------------------------------------------------------


def poll_local_hw() -> dict[str, Any]:
    rc, stdout, stderr = _run_cmd([sys.executable, "-c", _REMOTE_HW_PY], timeout=12)
    if rc == 0 and stdout.strip():
        try:
            data = json.loads(stdout.strip())
            data["host"] = "air (local)"
            data["role"] = "orchestrator (24 GB)"
            return data
        except json.JSONDecodeError as exc:
            return {"host": "air (local)", "role": "orchestrator (24 GB)", "ok": False, "error": str(exc)}
    return {
        "host": "air (local)",
        "role": "orchestrator (24 GB)",
        "ok": False,
        "error": (stderr or f"rc={rc}").strip()[:160],
    }


def poll_remote_hw(host: str, role: str) -> dict[str, Any]:
    cmd = SSH_BASE + [host, "PATH=/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin python3 -"]
    rc, stdout, stderr = _run_cmd(cmd, timeout=15, stdin_text=_REMOTE_HW_PY)
    if rc == 0 and stdout.strip():
        try:
            data = json.loads(stdout.strip())
            data["host"] = host
            data["role"] = role
            return data
        except json.JSONDecodeError as exc:
            return {"host": host, "role": role, "ok": False, "error": f"json error: {exc}"}
    is_sleep_expected = host in SLEEP_EXPECTED_HOSTS
    return {
        "host": host,
        "role": role,
        "ok": False,
        "sleeping": is_sleep_expected,
        "status_label": "SLEEPING (expected)" if is_sleep_expected else "UNREACHABLE",
        "error": (stderr or stdout or f"ssh rc={rc}").strip()[:160],
    }


def poll_all_hardware() -> list[dict[str, Any]]:
    targets = [
        ("mbp", "demo M5 Pro (24 GB)"),
        ("ai2", "M5 Ultra (512 GB)"),
        ("ai3", "M5 Ultra (512 GB)"),
    ]
    results: dict[str, dict[str, Any]] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        futs = {"air": pool.submit(poll_local_hw)}
        for host, role in targets:
            futs[host] = pool.submit(poll_remote_hw, host, role)
        for key, fut in futs.items():
            try:
                results[key] = fut.result(timeout=20)
            except Exception as exc:
                results[key] = {"host": key, "role": "", "ok": False, "error": str(exc)}
    return [results["mbp"], results["ai2"], results["ai3"], results["air"]]


# ---------------------------------------------------------------------------
# 4. Alert Evaluation, Markdown Dashboard & Atomic Persistence
# ---------------------------------------------------------------------------


def evaluate_alerts(distil: dict[str, Any], hardware: list[dict[str, Any]]) -> tuple[str, list[dict[str, str]]]:
    alerts: list[dict[str, str]] = []

    spent = distil.get("spent_usd")
    burn = float(distil.get("burn_rate_usd_per_hr", 0.0) or 0.0)
    delta = float(distil.get("cycle_delta_usd", 0.0) or 0.0)
    failed_cnt = int(distil.get("job_counts", {}).get("failed", 0) or 0)

    if spent is not None:
        if spent >= CRIT_SPENT_USD:
            alerts.append({"level": "CRITICAL", "msg": f"Distil spend ${spent:.2f} >= ${CRIT_SPENT_USD:.2f} critical cap"})
        elif spent >= WARN_SPENT_USD:
            alerts.append({"level": "WARN", "msg": f"Distil spend ${spent:.2f} >= ${WARN_SPENT_USD:.2f} warning threshold"})

    if delta >= RUNAWAY_CYCLE_DELTA_USD or burn >= RUNAWAY_BURN_USD_PER_HR:
        alerts.append(
            {
                "level": "CRITICAL",
                "msg": f"Potential runaway Distil burn: +${delta:.2f}/cycle, rate=${burn:.2f}/hr",
            }
        )

    if failed_cnt > 0:
        failed_ids = [f"{j['kind']}:{j['id'][:8]}" for j in distil.get("jobs", []) if j.get("bucket") == "failed"]
        alerts.append({"level": "WARN", "msg": f"{failed_cnt} Distil job(s) FAILED ({', '.join(failed_ids[:5])})"})

    if distil.get("error"):
        alerts.append({"level": "WARN", "msg": f"Distil poll error (local Air CLI): {distil['error']}"})

    for hw in hardware:
        h = hw.get("host", "?")
        if not hw.get("ok"):
            if hw.get("sleeping"):
                continue
            alerts.append({"level": "WARN", "msg": f"Host {h} unreachable: {hw.get('error', 'unknown')}"})
            continue
        free_gb = float(hw.get("disk", {}).get("free_gb", 999.0))
        avail_mem = float(hw.get("memory", {}).get("avail_gb", 999.0))
        total_mem = float(hw.get("memory", {}).get("total_gb", 0.0))
        if free_gb < 10.0:
            alerts.append({"level": "CRITICAL", "msg": f"Host {h} disk critically low: {free_gb:.1f} GiB free"})
        elif free_gb < 25.0:
            alerts.append({"level": "WARN", "msg": f"Host {h} disk low: {free_gb:.1f} GiB free"})
        mem_warn_floor = 32.0 if total_mem >= 256.0 else 2.5
        if total_mem > 0 and avail_mem < mem_warn_floor:
            alerts.append({"level": "WARN", "msg": f"Host {h} memory tight: {avail_mem:.1f}/{total_mem:.0f} GiB avail"})

    severity = "OK"
    if any(a["level"] == "CRITICAL" for a in alerts):
        severity = "CRITICAL"
    elif any(a["level"] == "WARN" for a in alerts):
        severity = "WARN"
    return severity, alerts


def render_markdown(snap: dict[str, Any]) -> str:
    ts = snap["checked_at"]
    sev = snap["severity"]
    alerts = snap["alerts"]
    d = snap["distil"]
    api = snap["external_apis"]
    hw_list = snap["hardware"]

    lines: list[str] = [
        "# Bip Usage, Credits & Resource Dashboard",
        "",
        f"- **Updated (UTC):** `{ts}`",
        f"- **Status:** **{sev}**",
        "",
    ]

    if alerts:
        lines.append("## Alert Banner")
        lines.append("")
        for a in alerts:
            lines.append(f"- **[{a['level']}]** {a['msg']}")
        lines.append("")
    else:
        lines.append("> **ALL CLEAR (OK)** — Distil credits within budget, 0 failed jobs, all monitored hosts healthy.")
        lines.append("")

    # Section 1: Distil Labs
    bal_str = f"${d['balance_usd']:.2f}" if d["balance_usd"] is not None else "ERR"
    spent_str = f"${d['spent_usd']:.2f}" if d["spent_usd"] is not None else "ERR"
    jc = d["job_counts"]
    lines.extend(
        [
            "## 1. Distil Labs Credits & Jobs (local Air CLI)",
            "",
            "| Metric | Value |",
            "|---|---|",
            f"| Starting Balance | ${d['starting_usd']:.2f} |",
            f"| Spent | {spent_str} (last cycle delta: +${d['cycle_delta_usd']:.2f}) |",
            f"| Remaining | {bal_str} |",
            f"| Burn Rate | ${d['burn_rate_usd_per_hr']:.2f}/hr |",
            f"| Thresholds | WARN >= ${WARN_SPENT_USD:.2f} / CRITICAL >= ${CRIT_SPENT_USD:.2f} |",
            f"| Jobs Summary | active={jc['active']}, queued={jc['queued']}, succeeded={jc['succeeded']}, failed={jc['failed']}, datasets={d['datasets_count']} |",
            "",
        ]
    )
    if d["jobs"]:
        lines.extend(
            [
                "| Kind | ID | Status | Created (UTC) | Age / Runtime | Notes |",
                "|---|---|---|---|---|---|",
            ]
        )
        for j in d["jobs"][:20]:
            created_short = (j.get("created_at") or "-")[:19].replace("T", " ")
            lines.append(
                f"| `{j['kind']}` | `{j['id']}` | `{j['status']}` | `{created_short}` | {j['runtime_human']} | `{str(j.get('operation', ''))[:36]}` |"
            )
        lines.append("")
    else:
        lines.append("_No Distil jobs/datasets found yet._")
        lines.append("")

    # Section 2: External APIs
    gem = api["gemini"]
    tav = api["tavily"]
    gra = api["gradium"]
    gem_models = ", ".join(f"{k}:{v}" for k, v in sorted(gem["models"].items())) or "none"
    lines.extend(
        [
            "## 2. External API Usage (Local Telemetry & Eval Artifacts)",
            "",
            "| Provider | Calls | Offline / Cache | Bytes Uploaded | Est. Cost / Notes |",
            "|---|---|---|---:|---|",
            f"| **Gemini** (`bbh-gemini-api-key`) | eval={gem['eval_calls']} (err={gem['eval_errors']}), esc={gem['escalation_calls']} | - | {gem['bytes_uploaded']:,} B | ~${gem['est_cost_usd']:.4f} est ({gem_models}) |",
            f"| **Tavily** (`bbh-tavily-api-key*`) | live={tav['live_calls']} | chDB cache_hits={tav['cache_hits']} (0 B), cached_rows={tav['chdb_cached_entries']} | {tav['bytes_uploaded']:,} B | Zero-byte offline bypass active |",
            f"| **Gradium** (`bbh-gradium-api-key`) | realtime_ws={gra['realtime_ws_calls']} | offline_phonon={gra['offline_phonon_calls']} | 0 B | Dual-mode shared voice_id |",
            "",
        ]
    )

    # Section 3: Hardware
    lines.extend(
        [
            "## 3. Hardware & Compute Load (`mbp`, `ai2`, `ai3`, `air`)",
            "",
            "| Host | Role | Status | Disk Free / Total | Mem Avail / Total (Comp) | Load Avg | Active AI/Build Procs |",
            "|---|---|---|---|---|---|---:|",
        ]
    )
    for hw in hw_list:
        host = hw.get("host", "?")
        role = hw.get("role", "")
        if not hw.get("ok"):
            label = hw.get("status_label", "UNREACHABLE")
            cell = f"_{label}_" if hw.get("sleeping") else f"**{label}**"
            lines.append(f"| `{host}` | {role} | {cell} | - | - | - | - |")
            continue
        dk = hw["disk"]
        mm = hw["memory"]
        procs = hw.get("processes", [])
        lines.append(
            f"| `{host}` | {role} | OK | {dk['free_gb']:.1f} / {dk['total_gb']:.0f} GiB ({dk['pct_used']:.0f}% used) "
            f"| {mm['avail_gb']:.1f} / {mm['total_gb']:.0f} GiB ({mm['compressed_gb']:.1f}G comp) "
            f"| `{hw.get('loadavg', '-')}` | {len(procs)} |"
        )
    lines.append("")

    active_proc_rows: list[str] = []
    for hw in hw_list:
        for pr in hw.get("processes", [])[:5]:
            active_proc_rows.append(
                f"| `{hw['host']}` | `{pr['pid']}` | {pr['cpu_pct']:.1f}% | {pr['rss_mb']:.0f} MB | `{pr['etime']}` | `{pr['cmd'][:90]}` |"
            )
    if active_proc_rows:
        lines.extend(
            [
                "### Active Relevant Processes (Python / MLX / Swift / Distil / Bip)",
                "",
                "| Host | PID | CPU% | RSS | Elapsed | Command |",
                "|---|---:|---:|---:|---|---|",
            ]
            + active_proc_rows
            + [""]
        )

    # Concise 3-line footer (also readable by coordinator file tail watchers)
    hw_brief = ", ".join(
        f"{h['host'].split()[0]}:{h['disk']['free_gb']:.0f}G/{h['memory']['avail_gb']:.0f}G"
        if h.get("ok")
        else (f"{h['host'].split()[0]}:SLEEPING" if h.get("sleeping") else f"{h['host'].split()[0]}:ERR")
        for h in hw_list
    )
    lines.extend(
        [
            "---",
            f"STATUS={sev} | UTC={ts} | Distil spent={spent_str} rem={bal_str} burn=${d['burn_rate_usd_per_hr']:.2f}/hr jobs(act={jc['active']},q={jc['queued']},ok={jc['succeeded']},fail={jc['failed']})",
            f"APIs: Gemini(eval={gem['eval_calls']},esc={gem['escalation_calls']},{gem['bytes_uploaded']}B,~${gem['est_cost_usd']:.3f}) | Tavily(live={tav['live_calls']},cache={tav['cache_hits']}) | Gradium(ws={gra['realtime_ws_calls']},ptts={gra['offline_phonon_calls']})",
            f"HW(diskFree/memAvail): {hw_brief} | alerts={len(alerts)}",
            "",
        ]
    )
    return "\n".join(lines)


def format_summary_line(snap: dict[str, Any]) -> str:
    sev = snap["severity"]
    ts = snap["checked_at"]
    d = snap["distil"]
    api = snap["external_apis"]
    jc = d["job_counts"]
    spent_s = f"${d['spent_usd']:.2f}" if d["spent_usd"] is not None else "ERR"
    rem_s = f"${d['balance_usd']:.2f}" if d["balance_usd"] is not None else "ERR"
    hw_s = " ".join(
        f"{h['host'].split()[0]}={h['disk']['free_gb']:.0f}Gd/{h['memory']['avail_gb']:.0f}Gm({len(h.get('processes',[]))}p)"
        if h.get("ok")
        else (f"{h['host'].split()[0]}=SLEEPING" if h.get("sleeping") else f"{h['host'].split()[0]}=ERR")
        for h in snap["hardware"]
    )
    alert_s = f" | ALERTS: {'; '.join(a['msg'] for a in snap['alerts'][:3])}" if snap["alerts"] else ""
    return (
        f"{sev} {ts} | Distil spent={spent_s} rem={rem_s} burn=${d['burn_rate_usd_per_hr']:.2f}/hr "
        f"jobs(act={jc['active']} q={jc['queued']} ok={jc['succeeded']} fail={jc['failed']}) | "
        f"Gem(eval={api['gemini']['eval_calls']} esc={api['gemini']['escalation_calls']} {api['gemini']['bytes_uploaded']}B) "
        f"Tav(live={api['tavily']['live_calls']} cache={api['tavily']['cache_hits']}) "
        f"Grad(ws={api['gradium']['realtime_ws_calls']} ptts={api['gradium']['offline_phonon_calls']}) | "
        f"{hw_s}{alert_s}"
    )


def _atomic_write(path: pathlib.Path, content: str) -> None:
    safe_path = _resolve_safe_read_path(path, (ROOT,))
    safe_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = _resolve_safe_read_path(safe_path.with_suffix(safe_path.suffix + ".tmp"), (ROOT,))
    tmp.write_text(content, encoding="utf-8")
    os.replace(tmp, safe_path)


def load_prev_history() -> list[dict[str, Any]]:
    if not SNAPSHOT_JSON.exists():
        return []
    try:
        safe_snap = _resolve_safe_read_path(SNAPSHOT_JSON, (ROOT,))
        prev = json.loads(safe_snap.read_text(encoding="utf-8"))
        hist = prev.get("distil", {}).get("history", [])
        return hist if isinstance(hist, list) else []
    except Exception:
        return []


def collect_snapshot(starting_usd: float, prev_history: list[dict[str, Any]]) -> dict[str, Any]:
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        f_distil = pool.submit(poll_distil_local, starting_usd, prev_history)
        f_api = pool.submit(collect_external_api_usage)
        f_hw = pool.submit(poll_all_hardware)
        distil = f_distil.result()
        external_apis = f_api.result()
        hardware = f_hw.result()

    severity, alerts = evaluate_alerts(distil, hardware)
    return {
        "checked_at": _utc_now().isoformat(timespec="seconds"),
        "severity": severity,
        "alerts": alerts,
        "distil": distil,
        "external_apis": external_apis,
        "hardware": hardware,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Bip Usage, Credits & Resource Watcher")
    parser.add_argument("--interval", type=int, default=300, help="Polling interval in seconds (default 300 = 5 min)")
    parser.add_argument("--starting-balance", type=float, default=DEFAULT_STARTING_USD, help="Starting Distil USD balance")
    parser.add_argument("--once", action="store_true", help="Collect one snapshot and exit")
    args = parser.parse_args(argv)

    history = load_prev_history()
    while True:
        snap = collect_snapshot(args.starting_balance, history)
        history = snap["distil"]["history"]
        _atomic_write(SNAPSHOT_JSON, json.dumps(snap, indent=2, ensure_ascii=False) + "\n")
        _atomic_write(REPORT_MD, render_markdown(snap))
        print(format_summary_line(snap), flush=True)
        if args.once:
            return 0
        time.sleep(max(10, args.interval))


if __name__ == "__main__":
    raise SystemExit(main())
