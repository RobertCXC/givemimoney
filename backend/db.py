"""SQLite persistence layer for screening runs and candidate results."""

from __future__ import annotations

import csv
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import threading
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "screener.db"


class Database:
    """Thread-safe lightweight SQLite wrapper for storing screening history."""

    def __init__(self, db_path: Path | str = DEFAULT_DB_PATH) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA journal_mode = WAL;")
        return conn

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    market TEXT NOT NULL,
                    strategy TEXT NOT NULL,
                    status TEXT NOT NULL,
                    params_json TEXT NOT NULL,
                    stats_json TEXT NOT NULL DEFAULT '{}',
                    data_source TEXT,
                    result_count INTEGER NOT NULL DEFAULT 0,
                    duration_sec REAL NOT NULL DEFAULT 0.0,
                    error_message TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS run_results (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id INTEGER NOT NULL,
                    rank INTEGER NOT NULL,
                    symbol TEXT NOT NULL,
                    name TEXT NOT NULL DEFAULT '',
                    pattern_tag TEXT NOT NULL DEFAULT '',
                    close REAL,
                    change_pct REAL,
                    rs_score REAL,
                    row_json TEXT NOT NULL,
                    FOREIGN KEY (run_id) REFERENCES runs(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_run_results_run_id ON run_results(run_id, rank);
                """
            )

    def create_run(
        self,
        market: str,
        strategy: str,
        params: dict[str, Any],
        status: str = "completed",
        stats: dict[str, Any] | None = None,
        data_source: str | None = None,
        duration_sec: float = 0.0,
        results: list[dict[str, Any]] | None = None,
        error_message: str | None = None,
        created_at: str | None = None,
    ) -> int:
        ts = created_at or datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
        rows = results or []
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO runs (
                    market, strategy, status, params_json, stats_json,
                    data_source, result_count, duration_sec, error_message, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    market,
                    strategy,
                    status,
                    json.dumps(params, ensure_ascii=False),
                    json.dumps(stats or {}, ensure_ascii=False),
                    data_source,
                    len(rows),
                    round(duration_sec, 2),
                    error_message,
                    ts,
                ),
            )
            run_id = int(cur.lastrowid)
            if rows:
                records = []
                for idx, item in enumerate(rows, start=1):
                    sym = str(item.get("code") or item.get("symbol") or "")
                    records.append(
                        (
                            run_id,
                            idx,
                            sym,
                            str(item.get("name") or ""),
                            str(item.get("pattern_tag") or ""),
                            item.get("close"),
                            item.get("change_pct"),
                            item.get("rs_score"),
                            json.dumps(item, ensure_ascii=False),
                        )
                    )
                conn.executemany(
                    """
                    INSERT INTO run_results (
                        run_id, rank, symbol, name, pattern_tag,
                        close, change_pct, rs_score, row_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    records,
                )
            conn.commit()
            return run_id

    def list_runs(self, limit: int = 50, market: str | None = None) -> list[dict[str, Any]]:
        query = "SELECT * FROM runs"
        params: list[Any] = []
        if market:
            query += " WHERE market = ?"
            params.append(market)
        query += " ORDER BY id DESC LIMIT ?"
        params.append(limit)

        with self._lock, self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
            return [self._row_to_summary(r) for r in rows]

    def get_run_detail(self, run_id: int) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            run_row = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
            if run_row is None:
                return None
            result_rows = conn.execute(
                "SELECT row_json FROM run_results WHERE run_id = ? ORDER BY rank ASC",
                (run_id,),
            ).fetchall()

        summary = self._row_to_summary(run_row)
        stats_blob = json.loads(run_row["stats_json"] or "{}")
        results = [json.loads(r["row_json"]) for r in result_rows]

        funnel_steps = stats_blob.get("funnel_steps") or []
        pattern_counts = stats_blob.get("pattern_counts") or self._compute_pattern_counts(results)
        raw_stats = {
            k: v
            for k, v in stats_blob.items()
            if k not in ("funnel_steps", "pattern_counts")
        }

        return {
            **summary,
            "stats": raw_stats,
            "funnel_steps": funnel_steps,
            "pattern_counts": pattern_counts,
            "results": results,
        }

    def delete_run(self, run_id: int) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM runs WHERE id = ?", (run_id,))
            conn.commit()
            return cur.rowcount > 0

    def count_runs(self) -> int:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM runs").fetchone()
            return int(row["cnt"]) if row else 0

    def seed_from_existing_csv(self, csv_path: Path | None = None) -> int | None:
        """If the database is empty and ashare_candidates.csv exists, import it as an initial record."""
        if self.count_runs() > 0:
            return None
        target = csv_path or (PROJECT_ROOT / "ashare_candidates.csv")
        if not target.is_file():
            return None

        rows: list[dict[str, Any]] = []
        numeric_fields = {
            "close",
            "change_pct",
            "rs_score",
            "perf_3m_pct",
            "perf_6m_pct",
            "perf_1y_pct",
            "pct_from_52w_high",
            "pct_above_52w_low",
            "relative_volume_10d",
            "turnover_pct",
            "amount_20d_avg_yi",
            "market_cap_yi",
            "SMA10",
            "SMA50",
            "SMA150",
            "SMA200",
            "dist_ma5_pct",
            "dist_sma10_pct",
            "sma200_1m_chg_pct",
            "vol_contraction_ratio",
            "vol_5_30_ratio",
            "stop_loss_7pct",
        }
        int_fields = {"aligned_days"}

        try:
            with target.open("r", encoding="utf-8-sig", newline="") as f:
                reader = csv.DictReader(f)
                for raw in reader:
                    parsed: dict[str, Any] = {}
                    for k, v in raw.items():
                        if v is None or v == "":
                            parsed[k] = None
                        elif k in int_fields:
                            try:
                                parsed[k] = int(float(v))
                            except ValueError:
                                parsed[k] = None
                        elif k in numeric_fields:
                            try:
                                parsed[k] = float(v)
                            except ValueError:
                                parsed[k] = None
                        else:
                            parsed[k] = v
                    if parsed.get("code"):
                        rows.append(parsed)
        except Exception:
            return None

        if not rows:
            return None

        pattern_counts = self._compute_pattern_counts(rows)
        stats = {
            "imported_from_csv": target.name,
            "funnel_steps": [
                {"name": "历史 CSV 导入", "count": len(rows), "dropped": 0, "note": target.name},
                {"name": "最终命中标的", "count": len(rows), "dropped": 0, "note": "来自本地已有结果"},
            ],
            "pattern_counts": pattern_counts,
        }
        return self.create_run(
            market="ashare",
            strategy="stage2",
            params={"source": "imported_csv", "file": target.name},
            status="completed",
            stats=stats,
            data_source="本地 CSV 导入",
            duration_sec=0.0,
            results=rows,
        )

    @staticmethod
    def _compute_pattern_counts(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
        counts: dict[str, int] = {}
        for row in results:
            tag = str(row.get("pattern_tag") or "未分类")
            counts[tag] = counts.get(tag, 0) + 1
        return [
            {"tag": tag, "count": cnt}
            for tag, cnt in sorted(counts.items(), key=lambda kv: kv[1], reverse=True)
        ]

    @staticmethod
    def _row_to_summary(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": int(row["id"]),
            "market": row["market"],
            "strategy": row["strategy"],
            "status": row["status"],
            "params": json.loads(row["params_json"] or "{}"),
            "data_source": row["data_source"],
            "result_count": int(row["result_count"]),
            "duration_sec": float(row["duration_sec"]),
            "error_message": row["error_message"],
            "created_at": row["created_at"],
        }
