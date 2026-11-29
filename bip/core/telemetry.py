"""Embedded ClickHouse chDB telemetry, security audit & Tavily offline cache store.

Uses singleton `chdb.arrow.connect(db_path)` (`ArrowSession`) with `MergeTree`
tables (`agent_runs`, `security_events`, `tavily_cache`), turn-buffered `deque`
flushing via `session.insert_arrow()`, and parameterized `{name:Type}` SQL queries
(zero f-string SQL). Gracefully falls back to SQLite ONLY when `chdb` / `pyarrow`
are not installed in a dev Python environment.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import pathlib
import sqlite3
import tempfile
import threading
import time
from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

try:
    import chdb as _chdb_pkg  # type: ignore[import-not-found]

    # chdb==4.5.1 chdb/arrow.py imports g_arrow_stream_active from package root,
    # which __init__.py omits; initialize it cleanly before importing chdb.arrow.
    if not hasattr(_chdb_pkg, "g_arrow_stream_active"):
        _chdb_pkg.g_arrow_stream_active = threading.Event()  # type: ignore[attr-defined]

    import chdb.arrow as _chdb_arrow  # type: ignore[import-not-found]
    import pyarrow as _pa  # type: ignore[import-not-found]

    HAS_CHDB = True
except Exception:  # pragma: no cover - fallback when chdb/pyarrow absent in minimal env
    _chdb_arrow = None
    _pa = None
    HAS_CHDB = False


DEFAULT_TELEMETRY_DIR = pathlib.Path.home() / "Library" / "Caches" / "Bip" / "telemetry"
_REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


def _resolve_safe_read_path(
    raw_path: str | pathlib.Path,
    allowed_roots: Sequence[pathlib.Path] | None = None,
) -> pathlib.Path:
    """Validate and canonicalize a local path against allowed roots to prevent path traversal."""
    raw_str = os.fspath(raw_path)
    if not raw_str or "\x00" in raw_str:
        raise ValueError("Invalid empty or null-byte path")
    candidate_raw = pathlib.Path(raw_str)
    if ".." in candidate_raw.parts:
        raise ValueError(f"Path traversal segment '..' rejected: {raw_str}")
    resolved = candidate_raw.expanduser().resolve()
    tmp_dir = tempfile.gettempdir()
    roots = (
        allowed_roots
        if allowed_roots is not None
        else (
            _REPO_ROOT,
            pathlib.Path.cwd(),
            pathlib.Path(tmp_dir).resolve(),
            pathlib.Path(os.path.realpath(tmp_dir)),
            pathlib.Path("/private/tmp"),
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

# ---------------------------------------------------------------------------
# Static chDB DDL & Parameterized Query Constants (zero f-string SQL)
# ---------------------------------------------------------------------------

_CHDB_DDL_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS agent_runs (
        ts DateTime64(3, 'UTC'),
        turn_id String,
        front_app String,
        model String,
        offline UInt8,
        tool_count UInt16,
        tools_csv String,
        status String,
        ax_ms Float64,
        prefill_hidden_ms Float64,
        stt_ms Float64,
        llm_ms Float64,
        exec_ms Float64,
        tts_ttfb_ms Float64,
        total_ms Float64,
        bytes_uploaded UInt64
    ) ENGINE = MergeTree()
    ORDER BY (ts, turn_id)
    """,
    """
    CREATE TABLE IF NOT EXISTS security_events (
        ts DateTime64(3, 'UTC'),
        turn_id String,
        rule String,
        tool String,
        blocked UInt8,
        summary String,
        front_app String
    ) ENGINE = MergeTree()
    ORDER BY (ts, rule)
    """,
    """
    CREATE TABLE IF NOT EXISTS tavily_cache (
        query_hash String,
        query String,
        url String,
        answer String,
        citations_json String,
        cached_at DateTime64(3, 'UTC'),
        ttl_sec UInt32
    ) ENGINE = MergeTree()
    ORDER BY (query_hash, cached_at)
    """,
)

_CHDB_QUERY_OVERVIEW = """
SELECT
    count() AS total_runs,
    countIf(offline = 1) AS offline_runs,
    countIf(status = 'ok') AS ok_runs,
    quantilesExact(0.50, 0.95)(total_ms) AS latency_q,
    avg(ax_ms) AS avg_ax_ms,
    avg(prefill_hidden_ms) AS avg_prefill_hidden_ms,
    avg(stt_ms) AS avg_stt_ms,
    avg(llm_ms) AS avg_llm_ms,
    avg(exec_ms) AS avg_exec_ms,
    avg(tts_ttfb_ms) AS avg_tts_ttfb_ms,
    sum(bytes_uploaded) AS total_bytes_uploaded
FROM agent_runs
WHERE ts >= now64(3) - toIntervalHour({window_hours:UInt32})
"""

_CHDB_QUERY_PER_APP = """
SELECT
    front_app,
    count() AS runs,
    countIf(status = 'ok') AS ok_runs,
    quantilesExact(0.50, 0.95)(total_ms) AS latency_q,
    sum(bytes_uploaded) AS bytes_uploaded
FROM agent_runs
GROUP BY front_app
ORDER BY runs DESC
LIMIT {limit:UInt32}
"""

_CHDB_QUERY_SECURITY_COUNTS = """
SELECT
    rule,
    count() AS total_events,
    countIf(blocked = 1) AS blocked_events
FROM security_events
GROUP BY rule
ORDER BY total_events DESC
LIMIT {limit:UInt32}
"""

_CHDB_QUERY_SECURITY_RECENT = """
SELECT
    ts,
    turn_id,
    rule,
    tool,
    blocked,
    summary,
    front_app
FROM security_events
ORDER BY ts DESC
LIMIT {limit:UInt32}
"""

_CHDB_QUERY_TAVILY_LOOKUP = """
SELECT
    query,
    url,
    answer,
    citations_json,
    toUnixTimestamp64Milli(cached_at) AS cached_at_ms,
    ttl_sec
FROM tavily_cache
WHERE query_hash = {query_hash:String}
ORDER BY cached_at DESC
LIMIT 1
"""

# ---------------------------------------------------------------------------
# Static SQLite Fallback DDL & Parameterized Query Constants
# ---------------------------------------------------------------------------

_SQLITE_DDL_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS agent_runs (
        ts_ms INTEGER NOT NULL,
        turn_id TEXT NOT NULL,
        front_app TEXT NOT NULL,
        model TEXT NOT NULL,
        offline INTEGER NOT NULL,
        tool_count INTEGER NOT NULL,
        tools_csv TEXT NOT NULL,
        status TEXT NOT NULL,
        ax_ms REAL NOT NULL,
        prefill_hidden_ms REAL NOT NULL,
        stt_ms REAL NOT NULL,
        llm_ms REAL NOT NULL,
        exec_ms REAL NOT NULL,
        tts_ttfb_ms REAL NOT NULL,
        total_ms REAL NOT NULL,
        bytes_uploaded INTEGER NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS security_events (
        ts_ms INTEGER NOT NULL,
        turn_id TEXT NOT NULL,
        rule TEXT NOT NULL,
        tool TEXT NOT NULL,
        blocked INTEGER NOT NULL,
        summary TEXT NOT NULL,
        front_app TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS tavily_cache (
        query_hash TEXT NOT NULL,
        query TEXT NOT NULL,
        url TEXT NOT NULL,
        answer TEXT NOT NULL,
        citations_json TEXT NOT NULL,
        cached_at_ms INTEGER NOT NULL,
        ttl_sec INTEGER NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_tavily_cache_hash ON tavily_cache (query_hash, cached_at_ms DESC)",
)

_SQLITE_INSERT_RUN = """
INSERT INTO agent_runs (
    ts_ms, turn_id, front_app, model, offline, tool_count, tools_csv, status,
    ax_ms, prefill_hidden_ms, stt_ms, llm_ms, exec_ms, tts_ttfb_ms, total_ms, bytes_uploaded
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
"""

_SQLITE_INSERT_SECURITY = """
INSERT INTO security_events (
    ts_ms, turn_id, rule, tool, blocked, summary, front_app
) VALUES (?, ?, ?, ?, ?, ?, ?)
"""

_SQLITE_INSERT_CACHE = """
INSERT INTO tavily_cache (
    query_hash, query, url, answer, citations_json, cached_at_ms, ttl_sec
) VALUES (?, ?, ?, ?, ?, ?, ?)
"""

_SQLITE_SELECT_RUNS_WINDOW = """
SELECT front_app, offline, status, ax_ms, prefill_hidden_ms, stt_ms, llm_ms, exec_ms, tts_ttfb_ms, total_ms, bytes_uploaded
FROM agent_runs
WHERE ts_ms >= ?
"""

_SQLITE_SELECT_ALL_RUNS = """
SELECT front_app, status, total_ms, bytes_uploaded
FROM agent_runs
"""

_SQLITE_SELECT_SEC_COUNTS = """
SELECT rule, COUNT(*) AS total_events, SUM(CASE WHEN blocked = 1 THEN 1 ELSE 0 END) AS blocked_events
FROM security_events
GROUP BY rule
ORDER BY total_events DESC
LIMIT ?
"""

_SQLITE_SELECT_SEC_RECENT = """
SELECT ts_ms, turn_id, rule, tool, blocked, summary, front_app
FROM security_events
ORDER BY ts_ms DESC
LIMIT ?
"""

_SQLITE_SELECT_TAVILY_LOOKUP = """
SELECT query, url, answer, citations_json, cached_at_ms, ttl_sec
FROM tavily_cache
WHERE query_hash = ?
ORDER BY cached_at_ms DESC
LIMIT 1
"""


# ---------------------------------------------------------------------------
# Record Dataclasses
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class AgentRunRecord:
    turn_id: str
    front_app: str = ""
    model: str = "distil-qwen35-2b-q4"
    offline: bool = True
    tool_count: int = 0
    tools: list[str] = field(default_factory=list)
    status: str = "ok"
    ax_ms: float = 0.0
    prefill_hidden_ms: float = 0.0
    stt_ms: float = 0.0
    llm_ms: float = 0.0
    exec_ms: float = 0.0
    tts_ttfb_ms: float = 0.0
    total_ms: float = 0.0
    bytes_uploaded: int = 0
    ts_ms: int = field(default_factory=lambda: int(time.time() * 1000))


@dataclass(slots=True)
class SecurityEventRecord:
    turn_id: str
    rule: str
    summary: str
    tool: str = ""
    blocked: bool = True
    front_app: str = ""
    ts_ms: int = field(default_factory=lambda: int(time.time() * 1000))


@dataclass(slots=True)
class TavilyCacheEntry:
    query: str
    answer: str
    citations: list[dict[str, str]]
    url: str = ""
    cached_at_ms: int = field(default_factory=lambda: int(time.time() * 1000))
    ttl_sec: int = 86_400
    cached_age_sec: int = 0


def compute_tavily_cache_key(query: str, url: str = "") -> str:
    norm_q = " ".join(query.strip().lower().split())
    norm_u = url.strip().lower()
    digest = hashlib.sha256(f"{norm_q}\n{norm_u}".encode("utf-8")).hexdigest()
    return digest


def _exact_quantile(sorted_vals: Sequence[float], q: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return float(sorted_vals[0])
    idx = int(math.floor(q * (len(sorted_vals) - 1)))
    return float(sorted_vals[max(0, min(idx, len(sorted_vals) - 1))])


def _ms_to_utc_dt(ts_ms: int) -> datetime:
    return datetime.fromtimestamp(ts_ms / 1000.0, tz=UTC)


class TelemetryStore:
    """Turn-buffered embedded ClickHouse (chDB ArrowSession) telemetry & cache store."""

    def __init__(
        self,
        db_path: pathlib.Path | str | None = None,
        *,
        flush_threshold: int = 32,
        arrow_session: Any | None = None,
        pyarrow_module: Any | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._flush_threshold = max(1, flush_threshold)
        self._run_buffer: deque[AgentRunRecord] = deque()
        self._security_buffer: deque[SecurityEventRecord] = deque()
        self._cache_buffer: deque[tuple[str, TavilyCacheEntry]] = deque()
        self._hot_tavily_cache: dict[str, TavilyCacheEntry] = {}

        if db_path is None:
            base = _resolve_safe_read_path(DEFAULT_TELEMETRY_DIR)
        else:
            base = _resolve_safe_read_path(db_path)
        self._db_path = base
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self._db_path.parent.chmod(0o700)
        except OSError:
            pass

        self._pa = pyarrow_module if pyarrow_module is not None else _pa
        self._chdb_session: Any | None = None
        self._sqlite_conn: sqlite3.Connection | None = None
        self._backend: str = "sqlite"

        if arrow_session is not None:
            self._chdb_session = arrow_session
            self._backend = "chdb"
            self._init_chdb()
        elif HAS_CHDB and _chdb_arrow is not None:
            self._db_path.mkdir(parents=True, exist_ok=True)
            try:
                self._db_path.chmod(0o700)
            except OSError:
                pass
            self._chdb_session = _chdb_arrow.connect(str(self._db_path))
            self._backend = "chdb"
            self._init_chdb()
        else:
            sqlite_file = (
                self._db_path / "telemetry.sqlite3"
                if self._db_path.suffix != ".sqlite3"
                else self._db_path
            )
            sqlite_file.parent.mkdir(parents=True, exist_ok=True)
            self._sqlite_conn = sqlite3.connect(str(sqlite_file), check_same_thread=False)
            self._sqlite_conn.row_factory = sqlite3.Row
            self._backend = "sqlite"
            self._init_sqlite()

    @property
    def backend(self) -> str:
        return self._backend

    def _init_chdb(self) -> None:
        if self._chdb_session is None:
            raise RuntimeError("chDB session is not initialized")
        for ddl in _CHDB_DDL_STATEMENTS:
            self._chdb_session.query(ddl)

    def _init_sqlite(self) -> None:
        if self._sqlite_conn is None:
            raise RuntimeError("SQLite telemetry connection is not initialized")
        with self._sqlite_conn:
            for ddl in _SQLITE_DDL_STATEMENTS:
                self._sqlite_conn.execute(ddl)

    # ------------------------------------------------------------------
    # Turn-Buffered Writes (deque -> session.insert_arrow() on flush)
    # ------------------------------------------------------------------

    def record_run(self, record: AgentRunRecord, *, auto_flush: bool = False) -> None:
        with self._lock:
            self._run_buffer.append(record)
            if auto_flush or len(self._run_buffer) >= self._flush_threshold:
                self.flush()

    def record_security_event(
        self,
        event: SecurityEventRecord,
        *,
        auto_flush: bool = False,
    ) -> None:
        with self._lock:
            self._security_buffer.append(event)
            if auto_flush or len(self._security_buffer) >= self._flush_threshold:
                self.flush()

    def put_tavily_cache(
        self,
        query: str,
        answer: str,
        citations: list[dict[str, str]],
        *,
        url: str = "",
        ttl_sec: int = 86_400,
    ) -> str:
        key = compute_tavily_cache_key(query, url)
        entry = TavilyCacheEntry(
            query=query,
            answer=answer,
            citations=list(citations),
            url=url,
            cached_at_ms=int(time.time() * 1000),
            ttl_sec=ttl_sec,
            cached_age_sec=0,
        )
        with self._lock:
            self._hot_tavily_cache[key] = entry
            self._cache_buffer.append((key, entry))
            self.flush()
        return key

    def flush(self) -> dict[str, int]:
        """Flush all turn-buffered records in batched Arrow tables (zero single-row inserts)."""
        with self._lock:
            runs = list(self._run_buffer)
            sec_events = list(self._security_buffer)
            cache_items = list(self._cache_buffer)
            self._run_buffer.clear()
            self._security_buffer.clear()
            self._cache_buffer.clear()

            if self._backend == "chdb":
                self._flush_chdb(runs, sec_events, cache_items)
            else:
                self._flush_sqlite(runs, sec_events, cache_items)

            return {
                "agent_runs": len(runs),
                "security_events": len(sec_events),
                "tavily_cache": len(cache_items),
            }

    def _build_arrow_table(self, columns: dict[str, list[Any]]) -> Any:
        if self._pa is not None:
            return self._pa.table(columns)
        # Lightweight column-dict representation when testing with mocked ArrowSession without pyarrow
        return columns

    def _flush_chdb(
        self,
        runs: list[AgentRunRecord],
        sec_events: list[SecurityEventRecord],
        cache_items: list[tuple[str, TavilyCacheEntry]],
    ) -> None:
        if self._chdb_session is None:
            raise RuntimeError("chDB session is not initialized")
        if runs:
            table = self._build_arrow_table(
                {
                    "ts": [_ms_to_utc_dt(r.ts_ms) for r in runs],
                    "turn_id": [r.turn_id for r in runs],
                    "front_app": [r.front_app for r in runs],
                    "model": [r.model for r in runs],
                    "offline": [1 if r.offline else 0 for r in runs],
                    "tool_count": [int(r.tool_count) for r in runs],
                    "tools_csv": [",".join(r.tools) for r in runs],
                    "status": [r.status for r in runs],
                    "ax_ms": [float(r.ax_ms) for r in runs],
                    "prefill_hidden_ms": [float(r.prefill_hidden_ms) for r in runs],
                    "stt_ms": [float(r.stt_ms) for r in runs],
                    "llm_ms": [float(r.llm_ms) for r in runs],
                    "exec_ms": [float(r.exec_ms) for r in runs],
                    "tts_ttfb_ms": [float(r.tts_ttfb_ms) for r in runs],
                    "total_ms": [float(r.total_ms) for r in runs],
                    "bytes_uploaded": [int(max(0, r.bytes_uploaded)) for r in runs],
                }
            )
            self._chdb_session.insert_arrow("agent_runs", table)

        if sec_events:
            table = self._build_arrow_table(
                {
                    "ts": [_ms_to_utc_dt(e.ts_ms) for e in sec_events],
                    "turn_id": [e.turn_id for e in sec_events],
                    "rule": [e.rule for e in sec_events],
                    "tool": [e.tool for e in sec_events],
                    "blocked": [1 if e.blocked else 0 for e in sec_events],
                    "summary": [e.summary for e in sec_events],
                    "front_app": [e.front_app for e in sec_events],
                }
            )
            self._chdb_session.insert_arrow("security_events", table)

        if cache_items:
            table = self._build_arrow_table(
                {
                    "query_hash": [k for k, _ in cache_items],
                    "query": [e.query for _, e in cache_items],
                    "url": [e.url for _, e in cache_items],
                    "answer": [e.answer for _, e in cache_items],
                    "citations_json": [json.dumps(e.citations) for _, e in cache_items],
                    "cached_at": [_ms_to_utc_dt(e.cached_at_ms) for _, e in cache_items],
                    "ttl_sec": [int(e.ttl_sec) for _, e in cache_items],
                }
            )
            self._chdb_session.insert_arrow("tavily_cache", table)

    def _flush_sqlite(
        self,
        runs: list[AgentRunRecord],
        sec_events: list[SecurityEventRecord],
        cache_items: list[tuple[str, TavilyCacheEntry]],
    ) -> None:
        if self._sqlite_conn is None:
            raise RuntimeError("SQLite telemetry connection is not initialized")
        with self._sqlite_conn:
            if runs:
                self._sqlite_conn.executemany(
                    _SQLITE_INSERT_RUN,
                    [
                        (
                            r.ts_ms,
                            r.turn_id,
                            r.front_app,
                            r.model,
                            1 if r.offline else 0,
                            int(r.tool_count),
                            ",".join(r.tools),
                            r.status,
                            float(r.ax_ms),
                            float(r.prefill_hidden_ms),
                            float(r.stt_ms),
                            float(r.llm_ms),
                            float(r.exec_ms),
                            float(r.tts_ttfb_ms),
                            float(r.total_ms),
                            int(max(0, r.bytes_uploaded)),
                        )
                        for r in runs
                    ],
                )
            if sec_events:
                self._sqlite_conn.executemany(
                    _SQLITE_INSERT_SECURITY,
                    [
                        (
                            e.ts_ms,
                            e.turn_id,
                            e.rule,
                            e.tool,
                            1 if e.blocked else 0,
                            e.summary,
                            e.front_app,
                        )
                        for e in sec_events
                    ],
                )
            if cache_items:
                self._sqlite_conn.executemany(
                    _SQLITE_INSERT_CACHE,
                    [
                        (
                            key,
                            e.query,
                            e.url,
                            e.answer,
                            json.dumps(e.citations),
                            e.cached_at_ms,
                            int(e.ttl_sec),
                        )
                        for key, e in cache_items
                    ],
                )

    # ------------------------------------------------------------------
    # Analytical Queries (Parameterized)
    # ------------------------------------------------------------------

    def _chdb_query_rows(self, sql: str, params: Mapping[str, Any]) -> list[dict[str, Any]]:
        if self._chdb_session is None:
            raise RuntimeError("chDB session is not initialized")
        result = self._chdb_session.query(sql, "JSONEachRow", params=dict(params))
        if isinstance(result, list):
            return result
        text = str(result).strip()
        if not text:
            return []
        return [json.loads(line) for line in text.splitlines() if line.strip()]

    def query_latency_overview(self, *, window_hours: int = 24) -> dict[str, Any]:
        self.flush()
        with self._lock:
            if self._backend == "chdb":
                rows = self._chdb_query_rows(
                    _CHDB_QUERY_OVERVIEW, {"window_hours": max(1, int(window_hours))}
                )
                if not rows:
                    return {
                        "total_runs": 0,
                        "offline_runs": 0,
                        "ok_runs": 0,
                        "p50_ms": 0.0,
                        "p95_ms": 0.0,
                        "total_bytes_uploaded": 0,
                    }
                row = rows[0]
                q = row.get("latency_q") or [0.0, 0.0]
                return {
                    "total_runs": int(row.get("total_runs", 0)),
                    "offline_runs": int(row.get("offline_runs", 0)),
                    "ok_runs": int(row.get("ok_runs", 0)),
                    "p50_ms": float(q[0]) if len(q) > 0 else 0.0,
                    "p95_ms": float(q[1]) if len(q) > 1 else 0.0,
                    "avg_ax_ms": float(row.get("avg_ax_ms", 0.0)),
                    "avg_prefill_hidden_ms": float(row.get("avg_prefill_hidden_ms", 0.0)),
                    "avg_stt_ms": float(row.get("avg_stt_ms", 0.0)),
                    "avg_llm_ms": float(row.get("avg_llm_ms", 0.0)),
                    "avg_exec_ms": float(row.get("avg_exec_ms", 0.0)),
                    "avg_tts_ttfb_ms": float(row.get("avg_tts_ttfb_ms", 0.0)),
                    "total_bytes_uploaded": int(row.get("total_bytes_uploaded", 0)),
                }

            if self._sqlite_conn is None:
                raise RuntimeError("SQLite telemetry connection is not initialized")
            cutoff_ms = int((time.time() - max(1, window_hours) * 3600) * 1000)
            rows = self._sqlite_conn.execute(_SQLITE_SELECT_RUNS_WINDOW, (cutoff_ms,)).fetchall()
            if not rows:
                return {
                    "total_runs": 0,
                    "offline_runs": 0,
                    "ok_runs": 0,
                    "p50_ms": 0.0,
                    "p95_ms": 0.0,
                    "avg_ax_ms": 0.0,
                    "avg_prefill_hidden_ms": 0.0,
                    "avg_stt_ms": 0.0,
                    "avg_llm_ms": 0.0,
                    "avg_exec_ms": 0.0,
                    "avg_tts_ttfb_ms": 0.0,
                    "total_bytes_uploaded": 0,
                }
            totals = sorted(float(r["total_ms"]) for r in rows)
            n = len(rows)
            return {
                "total_runs": n,
                "offline_runs": sum(1 for r in rows if int(r["offline"]) == 1),
                "ok_runs": sum(1 for r in rows if str(r["status"]) == "ok"),
                "p50_ms": _exact_quantile(totals, 0.50),
                "p95_ms": _exact_quantile(totals, 0.95),
                "avg_ax_ms": sum(float(r["ax_ms"]) for r in rows) / n,
                "avg_prefill_hidden_ms": sum(float(r["prefill_hidden_ms"]) for r in rows) / n,
                "avg_stt_ms": sum(float(r["stt_ms"]) for r in rows) / n,
                "avg_llm_ms": sum(float(r["llm_ms"]) for r in rows) / n,
                "avg_exec_ms": sum(float(r["exec_ms"]) for r in rows) / n,
                "avg_tts_ttfb_ms": sum(float(r["tts_ttfb_ms"]) for r in rows) / n,
                "total_bytes_uploaded": sum(int(r["bytes_uploaded"]) for r in rows),
            }

    def query_per_app_reliability(self, *, limit: int = 20) -> list[dict[str, Any]]:
        self.flush()
        with self._lock:
            if self._backend == "chdb":
                rows = self._chdb_query_rows(_CHDB_QUERY_PER_APP, {"limit": max(1, int(limit))})
                out: list[dict[str, Any]] = []
                for row in rows:
                    runs = int(row.get("runs", 0))
                    ok_runs = int(row.get("ok_runs", 0))
                    q = row.get("latency_q") or [0.0, 0.0]
                    out.append(
                        {
                            "front_app": str(row.get("front_app", "")),
                            "runs": runs,
                            "ok_runs": ok_runs,
                            "success_rate": (ok_runs / runs) if runs else 0.0,
                            "p50_ms": float(q[0]) if len(q) > 0 else 0.0,
                            "p95_ms": float(q[1]) if len(q) > 1 else 0.0,
                            "bytes_uploaded": int(row.get("bytes_uploaded", 0)),
                        }
                    )
                return out

            if self._sqlite_conn is None:
                raise RuntimeError("SQLite telemetry connection is not initialized")
            rows = self._sqlite_conn.execute(_SQLITE_SELECT_ALL_RUNS).fetchall()
            grouped: dict[str, list[sqlite3.Row]] = {}
            for r in rows:
                grouped.setdefault(str(r["front_app"]), []).append(r)
            out = []
            for app, app_rows in grouped.items():
                runs = len(app_rows)
                ok_runs = sum(1 for r in app_rows if str(r["status"]) == "ok")
                latencies = sorted(float(r["total_ms"]) for r in app_rows)
                out.append(
                    {
                        "front_app": app,
                        "runs": runs,
                        "ok_runs": ok_runs,
                        "success_rate": ok_runs / runs if runs else 0.0,
                        "p50_ms": _exact_quantile(latencies, 0.50),
                        "p95_ms": _exact_quantile(latencies, 0.95),
                        "bytes_uploaded": sum(int(r["bytes_uploaded"]) for r in app_rows),
                    }
                )
            out.sort(key=lambda item: item["runs"], reverse=True)
            return out[: max(1, int(limit))]

    def query_security_summary(self, *, limit: int = 50) -> dict[str, Any]:
        self.flush()
        lim = max(1, int(limit))
        with self._lock:
            if self._backend == "chdb":
                counts = self._chdb_query_rows(_CHDB_QUERY_SECURITY_COUNTS, {"limit": lim})
                recent = self._chdb_query_rows(_CHDB_QUERY_SECURITY_RECENT, {"limit": lim})
                return {"by_rule": counts, "recent": recent}

            if self._sqlite_conn is None:
                raise RuntimeError("SQLite telemetry connection is not initialized")
            count_rows = self._sqlite_conn.execute(_SQLITE_SELECT_SEC_COUNTS, (lim,)).fetchall()
            recent_rows = self._sqlite_conn.execute(_SQLITE_SELECT_SEC_RECENT, (lim,)).fetchall()
            return {
                "by_rule": [
                    {
                        "rule": str(r["rule"]),
                        "total_events": int(r["total_events"]),
                        "blocked_events": int(r["blocked_events"]),
                    }
                    for r in count_rows
                ],
                "recent": [
                    {
                        "ts_ms": int(r["ts_ms"]),
                        "turn_id": str(r["turn_id"]),
                        "rule": str(r["rule"]),
                        "tool": str(r["tool"]),
                        "blocked": bool(r["blocked"]),
                        "summary": str(r["summary"]),
                        "front_app": str(r["front_app"]),
                    }
                    for r in recent_rows
                ],
            }

    def lookup_tavily_cache(
        self,
        query: str,
        *,
        url: str = "",
        max_age_sec: int | None = None,
    ) -> TavilyCacheEntry | None:
        """Fast (<10 ms) offline retrieval of cached Tavily answers."""
        key = compute_tavily_cache_key(query, url)
        now_ms = int(time.time() * 1000)

        with self._lock:
            hot = self._hot_tavily_cache.get(key)
            if hot is not None:
                age_sec = max(0, (now_ms - hot.cached_at_ms) // 1000)
                effective_ttl = hot.ttl_sec if max_age_sec is None else min(hot.ttl_sec, max_age_sec)
                if age_sec <= effective_ttl:
                    return TavilyCacheEntry(
                        query=hot.query,
                        answer=hot.answer,
                        citations=list(hot.citations),
                        url=hot.url,
                        cached_at_ms=hot.cached_at_ms,
                        ttl_sec=hot.ttl_sec,
                        cached_age_sec=age_sec,
                    )

            if self._backend == "chdb":
                rows = self._chdb_query_rows(_CHDB_QUERY_TAVILY_LOOKUP, {"query_hash": key})
                if not rows:
                    return None
                row = rows[0]
                cached_at_ms = int(row["cached_at_ms"])
                ttl_sec = int(row.get("ttl_sec", 86_400))
                age_sec = max(0, (now_ms - cached_at_ms) // 1000)
                effective_ttl = ttl_sec if max_age_sec is None else min(ttl_sec, max_age_sec)
                if age_sec > effective_ttl:
                    return None
                entry = TavilyCacheEntry(
                    query=str(row["query"]),
                    answer=str(row["answer"]),
                    citations=json.loads(str(row.get("citations_json", "[]"))),
                    url=str(row.get("url", "")),
                    cached_at_ms=cached_at_ms,
                    ttl_sec=ttl_sec,
                    cached_age_sec=age_sec,
                )
                self._hot_tavily_cache[key] = entry
                return entry

            if self._sqlite_conn is None:
                raise RuntimeError("SQLite telemetry connection is not initialized")
            row = self._sqlite_conn.execute(_SQLITE_SELECT_TAVILY_LOOKUP, (key,)).fetchone()
            if row is None:
                return None
            cached_at_ms = int(row["cached_at_ms"])
            ttl_sec = int(row["ttl_sec"])
            age_sec = max(0, (now_ms - cached_at_ms) // 1000)
            effective_ttl = ttl_sec if max_age_sec is None else min(ttl_sec, max_age_sec)
            if age_sec > effective_ttl:
                return None
            entry = TavilyCacheEntry(
                query=str(row["query"]),
                answer=str(row["answer"]),
                citations=json.loads(str(row["citations_json"])),
                url=str(row["url"]),
                cached_at_ms=cached_at_ms,
                ttl_sec=ttl_sec,
                cached_age_sec=age_sec,
            )
            self._hot_tavily_cache[key] = entry
            return entry

    def close(self) -> None:
        with self._lock:
            try:
                self.flush()
            except Exception:
                pass
            if self._sqlite_conn is not None:
                self._sqlite_conn.close()
                self._sqlite_conn = None
            if self._chdb_session is not None and hasattr(self._chdb_session, "close"):
                self._chdb_session.close()
                self._chdb_session = None


# ---------------------------------------------------------------------------
# Process-wide Singleton Accessor
# ---------------------------------------------------------------------------

_SINGLETON_LOCK = threading.Lock()
_SINGLETON_STORE: TelemetryStore | None = None


def get_telemetry_store(db_path: pathlib.Path | str | None = None) -> TelemetryStore:
    global _SINGLETON_STORE
    with _SINGLETON_LOCK:
        if _SINGLETON_STORE is None:
            _SINGLETON_STORE = TelemetryStore(db_path=db_path)
        return _SINGLETON_STORE


def reset_telemetry_store() -> None:
    global _SINGLETON_STORE
    with _SINGLETON_LOCK:
        if _SINGLETON_STORE is not None:
            _SINGLETON_STORE.close()
            _SINGLETON_STORE = None
