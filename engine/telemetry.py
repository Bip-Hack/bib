"""ClickHouse chDB persistent offline telemetry, security log, and Distil trace store.

Keeps ``chdb`` imported once inside the persistent FastAPI daemon so local MergeTree
inserts and SQL aggregations execute in a few milliseconds with zero network traffic.
Falls back cleanly to SQLite only if ``chdb`` cannot be imported in a test environment.
"""

from __future__ import annotations

import json
import math
import os
import re
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

import httpx

# Import chdb once at module load to amortize startup cost inside the persistent engine.
try:
    from chdb import session as _chdb_session  # type: ignore[import-not-found]
except Exception:
    _chdb_session = None

ENGINE_DIR = Path(__file__).resolve().parent
DEFAULT_CHDB_DIR = Path(
    os.environ.get("PLOV_CHDB_PATH")
    or os.environ.get("PLOV_CHDB_DIR")
    or str(ENGINE_DIR / ".plov_chdb")
)
CLOUD_BASELINE_MS = 3000

# chDB 26.11 EmbeddedServer is a process-wide singleton bound to a single data directory.
_ACTIVE_CHDB_DIR: Path | None = None
_ACTIVE_CHDB_LOCK = threading.Lock()
_SAFE_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _utc_ts_chdb(ts: datetime | str | None = None) -> str:
    """Format a UTC timestamp compatible with ClickHouse DateTime64(3)."""
    if isinstance(ts, str) and ts.strip():
        cleaned = ts.strip().replace("T", " ").rstrip("Z")
        if "+" in cleaned:
            cleaned = cleaned.split("+", 1)[0]
        return cleaned[:23]
    dt = ts if isinstance(ts, datetime) else datetime.now(timezone.utc)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt.strftime("%Y-%m-%d %H:%M:%S.") + f"{dt.microsecond // 1000:03d}"


def _safe_float(value: Any, default: float = 0.0) -> float:
    if value is None:
        return default
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return default
    if math.isnan(parsed) or math.isinf(parsed):
        return default
    return parsed


def _safe_int(value: Any, default: int = 0) -> int:
    if value is None:
        return default
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _to_json_str(value: Any) -> str:
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _percentile(sorted_values: list[float], fraction: float) -> float:
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return sorted_values[0]
    pos = (len(sorted_values) - 1) * fraction
    low = int(math.floor(pos))
    high = int(math.ceil(pos))
    if low == high:
        return sorted_values[low]
    weight = pos - low
    return sorted_values[low] * (1.0 - weight) + sorted_values[high] * weight


class TelemetryStore:
    """Persistent ClickHouse chDB store with three MergeTree tables and SQLite fallback."""

    def __init__(
        self,
        db_dir: Path | str | None = None,
        *,
        database: str = "plov",
        force_sqlite: bool = False,
    ) -> None:
        if not _SAFE_IDENT_RE.match(database):
            raise ValueError(f"Invalid ClickHouse database identifier: {database!r}")
        self._db = database
        env_dir = os.environ.get("PLOV_CHDB_PATH") or os.environ.get("PLOV_CHDB_DIR")
        if db_dir is not None:
            self.db_dir = Path(db_dir)
        elif env_dir:
            self.db_dir = Path(env_dir)
        else:
            self.db_dir = DEFAULT_CHDB_DIR
        self.db_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._session: Any = None
        self._sqlite: sqlite3.Connection | None = None
        self._backend: str = "sqlite"
        self.engine_label: str = "sqlite-fallback"

        if not force_sqlite and _chdb_session is not None:
            try:
                self._init_chdb()
                return
            except Exception as exc:
                print(f"[plov-telemetry] chDB init failed ({exc}); falling back to SQLite.")
                self._session = None

        self._init_sqlite()

    @property
    def backend(self) -> str:
        return self._backend

    def _init_chdb(self) -> None:
        global _ACTIVE_CHDB_DIR
        assert _chdb_session is not None
        with _ACTIVE_CHDB_LOCK:
            session_dir = _ACTIVE_CHDB_DIR if _ACTIVE_CHDB_DIR is not None else self.db_dir
            session_dir.mkdir(parents=True, exist_ok=True)
            self._session = _chdb_session.Session(str(session_dir))
            if _ACTIVE_CHDB_DIR is None:
                _ACTIVE_CHDB_DIR = session_dir
            self.db_dir = session_dir
        self._backend = "chdb"

        version_raw = self._chdb_query("SELECT version()", fmt="TabSeparated").strip()
        parts = version_raw.split(".")
        if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
            self.engine_label = f"chDB {parts[0]}.{parts[1]}"
        elif version_raw:
            self.engine_label = f"chDB {version_raw}"
        else:
            self.engine_label = "chDB 26.11"

        db = self._db
        self._chdb_query(f"CREATE DATABASE IF NOT EXISTS {db}")
        self._chdb_query(
            f"""
            CREATE TABLE IF NOT EXISTS {db}.agent_actions (
                ts DateTime64(3),
                app_name String,
                prompt String,
                action String,
                target_id Nullable(Int32),
                ax_ms Float64,
                llm_ms Float64,
                total_ms Float64,
                model_mode String,
                ax_backend String DEFAULT 'plov-ax',
                success UInt8,
                bytes_sent_cloud UInt64
            ) ENGINE = MergeTree()
            ORDER BY ts
            """
        )
        # Forward-compatible schema evolution for pre-existing local chDB directories
        try:
            self._chdb_query(
                f"ALTER TABLE {db}.agent_actions ADD COLUMN IF NOT EXISTS ax_backend String DEFAULT 'plov-ax'"
            )
        except Exception:
            pass
        self._chdb_query(
            f"""
            CREATE TABLE IF NOT EXISTS {db}.security_events (
                ts DateTime64(3),
                prompt String,
                action String,
                risk String,
                verdict String,
                twofa_method String,
                request_id String
            ) ENGINE = MergeTree()
            ORDER BY ts
            """
        )
        self._chdb_query(
            f"""
            CREATE TABLE IF NOT EXISTS {db}.distil_traces (
                ts DateTime64(3),
                skill String,
                prompt String,
                ax_json String,
                action_json String,
                approved UInt8
            ) ENGINE = MergeTree()
            ORDER BY ts
            """
        )

    def _init_sqlite(self) -> None:
        sqlite_path = self.db_dir / "telemetry.sqlite3"
        conn = sqlite3.connect(str(sqlite_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS agent_actions (
                ts TEXT NOT NULL,
                app_name TEXT NOT NULL,
                prompt TEXT NOT NULL,
                action TEXT NOT NULL,
                target_id INTEGER,
                ax_ms REAL NOT NULL,
                llm_ms REAL NOT NULL,
                total_ms REAL NOT NULL,
                model_mode TEXT NOT NULL,
                ax_backend TEXT NOT NULL DEFAULT 'plov-ax',
                success INTEGER NOT NULL,
                bytes_sent_cloud INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS security_events (
                ts TEXT NOT NULL,
                prompt TEXT NOT NULL,
                action TEXT NOT NULL,
                risk TEXT NOT NULL,
                verdict TEXT NOT NULL,
                twofa_method TEXT NOT NULL,
                request_id TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS distil_traces (
                ts TEXT NOT NULL,
                skill TEXT NOT NULL,
                prompt TEXT NOT NULL,
                ax_json TEXT NOT NULL,
                action_json TEXT NOT NULL,
                approved INTEGER NOT NULL
            );
            """
        )
        conn.commit()
        cols = {row[1] for row in conn.execute("PRAGMA table_info(agent_actions)").fetchall()}
        if "ax_backend" not in cols:
            conn.execute("ALTER TABLE agent_actions ADD COLUMN ax_backend TEXT NOT NULL DEFAULT 'plov-ax'")
            conn.commit()
        self._sqlite = conn
        self._backend = "sqlite"
        self.engine_label = "sqlite-fallback"

    def _chdb_query(self, sql: str, fmt: str = "JSON") -> str:
        assert self._session is not None
        result = self._session.query(sql, fmt)
        if result is None:
            return ""
        raw = result.bytes()
        return raw.decode("utf-8", errors="replace") if raw else ""

    def _chdb_rows(self, sql: str) -> list[dict[str, Any]]:
        raw = self._chdb_query(sql, fmt="JSON").strip()
        if not raw:
            return []
        payload = json.loads(raw)
        data = payload.get("data")
        return list(data) if isinstance(data, list) else []

    def _chdb_insert_json(self, table: str, row: dict[str, Any]) -> None:
        line = json.dumps(row, ensure_ascii=False, separators=(",", ":"))
        self._chdb_query(f"INSERT INTO {table} FORMAT JSONEachRow\n{line}", fmt="TabSeparated")

    # ------------------------------------------------------------------
    # Write APIs
    # ------------------------------------------------------------------

    def log_action(
        self,
        *,
        app_name: str,
        prompt: str,
        action: str,
        target_id: int | None,
        ax_ms: float,
        llm_ms: float,
        total_ms: float,
        model_mode: str,
        success: bool,
        ax_backend: str = "plov-ax",
        bytes_sent_cloud: int = 0,
        ts: datetime | str | None = None,
    ) -> dict[str, Any]:
        row = {
            "ts": _utc_ts_chdb(ts),
            "app_name": str(app_name or "Unknown"),
            "prompt": str(prompt or ""),
            "action": str(action or "noop"),
            "target_id": int(target_id) if isinstance(target_id, int) else None,
            "ax_ms": round(_safe_float(ax_ms), 2),
            "llm_ms": round(_safe_float(llm_ms), 2),
            "total_ms": round(_safe_float(total_ms), 2),
            "model_mode": str(model_mode or "local"),
            "ax_backend": str(ax_backend or "plov-ax"),
            "success": 1 if success else 0,
            "bytes_sent_cloud": max(0, _safe_int(bytes_sent_cloud)),
        }
        with self._lock:
            if self._backend == "chdb":
                self._chdb_insert_json(f"{self._db}.agent_actions", row)
            else:
                assert self._sqlite is not None
                self._sqlite.execute(
                    """
                    INSERT INTO agent_actions (
                        ts, app_name, prompt, action, target_id,
                        ax_ms, llm_ms, total_ms, model_mode, ax_backend, success, bytes_sent_cloud
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        row["ts"],
                        row["app_name"],
                        row["prompt"],
                        row["action"],
                        row["target_id"],
                        row["ax_ms"],
                        row["llm_ms"],
                        row["total_ms"],
                        row["model_mode"],
                        row["ax_backend"],
                        row["success"],
                        row["bytes_sent_cloud"],
                    ),
                )
                self._sqlite.commit()
        return row

    def log_security_event(
        self,
        *,
        prompt: str,
        action: str,
        risk: str,
        verdict: str,
        twofa_method: str = "",
        request_id: str = "",
        ts: datetime | str | None = None,
    ) -> dict[str, Any]:
        row = {
            "ts": _utc_ts_chdb(ts),
            "prompt": str(prompt or ""),
            "action": str(action or "unknown"),
            "risk": str(risk or "high_2fa"),
            "verdict": str(verdict or "blocked"),
            "twofa_method": str(twofa_method or ""),
            "request_id": str(request_id or ""),
        }
        with self._lock:
            if self._backend == "chdb":
                self._chdb_insert_json(f"{self._db}.security_events", row)
            else:
                assert self._sqlite is not None
                self._sqlite.execute(
                    """
                    INSERT INTO security_events (
                        ts, prompt, action, risk, verdict, twofa_method, request_id
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        row["ts"],
                        row["prompt"],
                        row["action"],
                        row["risk"],
                        row["verdict"],
                        row["twofa_method"],
                        row["request_id"],
                    ),
                )
                self._sqlite.commit()
        return row

    def log_distil_trace(
        self,
        *,
        skill: str,
        prompt: str,
        ax_json: Any,
        action_json: Any,
        approved: bool = True,
        ts: datetime | str | None = None,
    ) -> dict[str, Any]:
        row = {
            "ts": _utc_ts_chdb(ts),
            "skill": str(skill or "general-buddy"),
            "prompt": str(prompt or ""),
            "ax_json": _to_json_str(ax_json),
            "action_json": _to_json_str(action_json),
            "approved": 1 if approved else 0,
        }
        with self._lock:
            if self._backend == "chdb":
                self._chdb_insert_json(f"{self._db}.distil_traces", row)
            else:
                assert self._sqlite is not None
                self._sqlite.execute(
                    """
                    INSERT INTO distil_traces (
                        ts, skill, prompt, ax_json, action_json, approved
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        row["ts"],
                        row["skill"],
                        row["prompt"],
                        row["ax_json"],
                        row["action_json"],
                        row["approved"],
                    ),
                )
                self._sqlite.commit()
        return row

    # ------------------------------------------------------------------
    # Read & Analytics APIs
    # ------------------------------------------------------------------

    def get_stats(self, recent_limit: int = 20) -> dict[str, Any]:
        bounded_limit = max(1, min(int(recent_limit), 100))
        with self._lock:
            if self._backend == "chdb":
                return self._get_stats_chdb(bounded_limit)
            return self._get_stats_sqlite(bounded_limit)

    def _get_stats_chdb(self, recent_limit: int) -> dict[str, Any]:
        db = self._db
        agg_rows = self._chdb_rows(
            f"""
            SELECT
                count() AS total_actions,
                quantile(0.5)(total_ms) AS p50_ms,
                quantile(0.95)(total_ms) AS p95_ms,
                avg(ax_ms) AS avg_ax_ms,
                avg(llm_ms) AS avg_llm_ms,
                sum(bytes_sent_cloud) AS bytes_sent_cloud
            FROM {db}.agent_actions
            """
        )
        agg = agg_rows[0] if agg_rows else {}

        sec_rows = self._chdb_rows(
            f"""
            SELECT count() AS blocked_high_risk
            FROM {db}.security_events
            WHERE verdict IN ('blocked', 'denied', 'hold')
            """
        )
        blocked_high_risk = _safe_int(sec_rows[0].get("blocked_high_risk")) if sec_rows else 0

        trace_rows = self._chdb_rows(
            f"SELECT count() AS traces_collected FROM {db}.distil_traces"
        )
        traces_collected = _safe_int(trace_rows[0].get("traces_collected")) if trace_rows else 0

        backend_rows = self._chdb_rows(
            f"""
            SELECT ax_backend, count() AS cnt
            FROM {db}.agent_actions
            GROUP BY ax_backend
            """
        )
        ax_backend_counts = {
            str(r.get("ax_backend") or "plov-ax"): _safe_int(r.get("cnt"))
            for r in backend_rows
        }

        recent_raw = self._chdb_rows(
            f"""
            SELECT
                ts, app_name, prompt, action, target_id,
                ax_ms, llm_ms, total_ms, model_mode, ax_backend, success, bytes_sent_cloud
            FROM {db}.agent_actions
            ORDER BY ts DESC
            LIMIT {recent_limit}
            """
        )
        recent_actions = [
            {
                "ts": row.get("ts"),
                "app_name": row.get("app_name"),
                "prompt": row.get("prompt"),
                "action": row.get("action"),
                "target_id": row.get("target_id"),
                "ax_ms": round(_safe_float(row.get("ax_ms")), 2),
                "llm_ms": round(_safe_float(row.get("llm_ms")), 2),
                "total_ms": round(_safe_float(row.get("total_ms")), 2),
                "model_mode": row.get("model_mode"),
                "ax_backend": row.get("ax_backend") or "plov-ax",
                "success": bool(_safe_int(row.get("success"))),
                "bytes_sent_cloud": _safe_int(row.get("bytes_sent_cloud")),
            }
            for row in recent_raw
        ]

        total_actions = _safe_int(agg.get("total_actions"))
        p50_ms = round(_safe_float(agg.get("p50_ms")), 2) if total_actions > 0 else 0.0
        p95_ms = round(_safe_float(agg.get("p95_ms")), 2) if total_actions > 0 else 0.0
        avg_ax_ms = round(_safe_float(agg.get("avg_ax_ms")), 2) if total_actions > 0 else 0.0
        avg_llm_ms = round(_safe_float(agg.get("avg_llm_ms")), 2) if total_actions > 0 else 0.0
        bytes_sent_cloud = _safe_int(agg.get("bytes_sent_cloud"))
        speedup_x = round(CLOUD_BASELINE_MS / p50_ms, 2) if p50_ms > 0 else 0.0

        return {
            "total_actions": total_actions,
            "p50_ms": p50_ms,
            "p95_ms": p95_ms,
            "avg_ax_ms": avg_ax_ms,
            "avg_llm_ms": avg_llm_ms,
            "cloud_baseline_ms": CLOUD_BASELINE_MS,
            "speedup_x": speedup_x,
            "bytes_sent_cloud": bytes_sent_cloud,
            "blocked_high_risk": blocked_high_risk,
            "traces_collected": traces_collected,
            "ax_backend_counts": ax_backend_counts,
            "recent_actions": recent_actions,
            "engine": self.engine_label,
        }

    def _get_stats_sqlite(self, recent_limit: int) -> dict[str, Any]:
        assert self._sqlite is not None
        rows = self._sqlite.execute(
            "SELECT ax_ms, llm_ms, total_ms, bytes_sent_cloud FROM agent_actions"
        ).fetchall()
        total_actions = len(rows)
        totals = sorted(_safe_float(r["total_ms"]) for r in rows)
        p50_ms = round(_percentile(totals, 0.50), 2) if total_actions else 0.0
        p95_ms = round(_percentile(totals, 0.95), 2) if total_actions else 0.0
        avg_ax_ms = (
            round(sum(_safe_float(r["ax_ms"]) for r in rows) / total_actions, 2)
            if total_actions
            else 0.0
        )
        avg_llm_ms = (
            round(sum(_safe_float(r["llm_ms"]) for r in rows) / total_actions, 2)
            if total_actions
            else 0.0
        )
        bytes_sent_cloud = sum(_safe_int(r["bytes_sent_cloud"]) for r in rows)

        blocked_high_risk = _safe_int(
            self._sqlite.execute(
                "SELECT COUNT(*) FROM security_events WHERE verdict IN ('blocked', 'denied', 'hold')"
            ).fetchone()[0]
        )
        traces_collected = _safe_int(
            self._sqlite.execute("SELECT COUNT(*) FROM distil_traces").fetchone()[0]
        )
        backend_rows = self._sqlite.execute(
            "SELECT ax_backend, COUNT(*) AS cnt FROM agent_actions GROUP BY ax_backend"
        ).fetchall()
        ax_backend_counts = {str(r["ax_backend"] or "plov-ax"): _safe_int(r["cnt"]) for r in backend_rows}

        recent_rows = self._sqlite.execute(
            """
            SELECT ts, app_name, prompt, action, target_id,
                   ax_ms, llm_ms, total_ms, model_mode, ax_backend, success, bytes_sent_cloud
            FROM agent_actions
            ORDER BY ts DESC
            LIMIT ?
            """,
            (recent_limit,),
        ).fetchall()
        recent_actions = [
            {
                "ts": r["ts"],
                "app_name": r["app_name"],
                "prompt": r["prompt"],
                "action": r["action"],
                "target_id": r["target_id"],
                "ax_ms": round(_safe_float(r["ax_ms"]), 2),
                "llm_ms": round(_safe_float(r["llm_ms"]), 2),
                "total_ms": round(_safe_float(r["total_ms"]), 2),
                "model_mode": r["model_mode"],
                "ax_backend": r["ax_backend"] or "plov-ax",
                "success": bool(r["success"]),
                "bytes_sent_cloud": _safe_int(r["bytes_sent_cloud"]),
            }
            for r in recent_rows
        ]
        speedup_x = round(CLOUD_BASELINE_MS / p50_ms, 2) if p50_ms > 0 else 0.0
        return {
            "total_actions": total_actions,
            "p50_ms": p50_ms,
            "p95_ms": p95_ms,
            "avg_ax_ms": avg_ax_ms,
            "avg_llm_ms": avg_llm_ms,
            "cloud_baseline_ms": CLOUD_BASELINE_MS,
            "speedup_x": speedup_x,
            "bytes_sent_cloud": bytes_sent_cloud,
            "blocked_high_risk": blocked_high_risk,
            "traces_collected": traces_collected,
            "ax_backend_counts": ax_backend_counts,
            "recent_actions": recent_actions,
            "engine": self.engine_label,
        }

    def list_security_events(self, limit: int = 100) -> list[dict[str, Any]]:
        bounded = max(1, min(int(limit), 500))
        with self._lock:
            if self._backend == "chdb":
                return self._chdb_rows(
                    f"""
                    SELECT ts, prompt, action, risk, verdict, twofa_method, request_id
                    FROM {self._db}.security_events
                    ORDER BY ts DESC
                    LIMIT {bounded}
                    """
                )
            assert self._sqlite is not None
            rows = self._sqlite.execute(
                """
                SELECT ts, prompt, action, risk, verdict, twofa_method, request_id
                FROM security_events
                ORDER BY ts DESC
                LIMIT ?
                """,
                (bounded,),
            ).fetchall()
            return [dict(r) for r in rows]

    def list_distil_traces(self, *, approved_only: bool = False, limit: int = 5000) -> list[dict[str, Any]]:
        bounded = max(1, min(int(limit), 50000))
        where_clause = "WHERE approved = 1" if approved_only else ""
        with self._lock:
            if self._backend == "chdb":
                return self._chdb_rows(
                    f"""
                    SELECT ts, skill, prompt, ax_json, action_json, approved
                    FROM {self._db}.distil_traces
                    {where_clause}
                    ORDER BY ts ASC
                    LIMIT {bounded}
                    """
                )
            assert self._sqlite is not None
            rows = self._sqlite.execute(
                f"""
                SELECT ts, skill, prompt, ax_json, action_json, approved
                FROM distil_traces
                {where_clause}
                ORDER BY ts ASC
                LIMIT ?
                """,
                (bounded,),
            ).fetchall()
            return [dict(r) for r in rows]

    def iter_distil_traces_jsonl(
        self,
        *,
        system_prompt: str,
        approved_only: bool = False,
    ) -> Iterator[str]:
        """Yield Distil Labs-compatible JSONL chat training records."""
        traces = self.list_distil_traces(approved_only=approved_only)
        for row in traces:
            skill = str(row.get("skill") or "general-buddy")
            prompt = str(row.get("prompt") or "")
            ax_json = str(row.get("ax_json") or "{}")
            action_json = str(row.get("action_json") or "{}")
            record = {
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {
                        "role": "user",
                        "content": f"Skill: {skill}\nAX Tree: {ax_json}\n\nRequest: {prompt}",
                    },
                    {"role": "assistant", "content": action_json},
                ]
            }
            yield json.dumps(record, ensure_ascii=False) + "\n"

    # ------------------------------------------------------------------
    # Optional ClickHouse Cloud Sync
    # ------------------------------------------------------------------

    def _export_table_rows(self, table: str, limit: int) -> list[dict[str, Any]]:
        bounded = max(1, min(int(limit), 5000))
        with self._lock:
            if self._backend == "chdb":
                return self._chdb_rows(f"SELECT * FROM {self._db}.{table} ORDER BY ts DESC LIMIT {bounded}")
            assert self._sqlite is not None
            rows = self._sqlite.execute(
                f"SELECT * FROM {table} ORDER BY ts DESC LIMIT ?", (bounded,)
            ).fetchall()
            return [dict(r) for r in rows]

    async def sync_to_clickhouse_cloud(
        self,
        *,
        client: httpx.AsyncClient | None = None,
        limit: int = 500,
    ) -> dict[str, Any]:
        """Push local telemetry batches to ClickHouse Cloud when configured; no-op offline."""
        url = os.environ.get("CLICKHOUSE_URL", "").strip().rstrip("/")
        password = os.environ.get("CLICKHOUSE_PASSWORD", "").strip()
        user = os.environ.get("CLICKHOUSE_USER", "default").strip() or "default"
        database = os.environ.get("CLICKHOUSE_DATABASE", "default").strip() or "default"

        empty_counts = {"agent_actions": 0, "security_events": 0, "distil_traces": 0}
        if not url or not password:
            return {
                "ok": True,
                "synced": False,
                "configured": False,
                "reason": "clickhouse_cloud_unconfigured",
                "rows_pushed": empty_counts,
                "engine": self.engine_label,
            }

        tables = ("agent_actions", "security_events", "distil_traces")
        batches = {tbl: self._export_table_rows(tbl, limit) for tbl in tables}
        pushed = dict(empty_counts)

        owns_client = client is None
        http = client or httpx.AsyncClient(timeout=10.0)
        try:
            for tbl in tables:
                rows = batches[tbl]
                if not rows:
                    continue
                ndjson = "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n"
                resp = await http.post(
                    f"{url}/",
                    params={"database": database, "query": f"INSERT INTO {tbl} FORMAT JSONEachRow"},
                    content=ndjson.encode("utf-8"),
                    headers={"Content-Type": "application/x-ndjson"},
                    auth=(user, password),
                    timeout=10.0,
                )
                if resp.status_code >= 400:
                    return {
                        "ok": True,
                        "synced": False,
                        "configured": True,
                        "reason": f"clickhouse_cloud_http_{resp.status_code}: {resp.text[:160]}",
                        "rows_pushed": pushed,
                        "engine": self.engine_label,
                    }
                pushed[tbl] = len(rows)
            return {
                "ok": True,
                "synced": True,
                "configured": True,
                "reason": "synced",
                "rows_pushed": pushed,
                "engine": self.engine_label,
            }
        except Exception as exc:
            return {
                "ok": True,
                "synced": False,
                "configured": True,
                "offline": True,
                "reason": f"clickhouse_cloud_unreachable: {exc}",
                "rows_pushed": pushed,
                "engine": self.engine_label,
            }
        finally:
            if owns_client:
                await http.aclose()

    def close(self) -> None:
        with self._lock:
            if self._session is not None:
                try:
                    self._session.close()
                except Exception:
                    pass
                self._session = None
            if self._sqlite is not None:
                try:
                    self._sqlite.close()
                except Exception:
                    pass
                self._sqlite = None
