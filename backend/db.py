"""SQLite persistence layer for screening runs and candidate results."""

from __future__ import annotations

import csv
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import threading
from typing import Any

from backend.strategies.registry import get_strategy


PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "screener.db"
UNSET = object()


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def build_eastmoney_url(symbol: str, market: str) -> str | None:
    """Build Eastmoney web quote URL for CN stocks (e.g., 600519.SH -> sh600519.html)."""
    if market != "CN" or "." not in symbol:
        return None
    code, suffix = symbol.split(".", 1)
    prefix = suffix.strip().lower()
    if prefix not in ("sh", "sz"):
        return None
    return f"https://quote.eastmoney.com/{prefix}{code.strip()}.html"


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
                CREATE TABLE IF NOT EXISTS run_batches (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    market TEXT NOT NULL,
                    strategies_json TEXT NOT NULL,
                    status TEXT NOT NULL,
                    params_json TEXT NOT NULL,
                    data_source TEXT,
                    total_unique_count INTEGER NOT NULL DEFAULT 0,
                    resonance_count INTEGER NOT NULL DEFAULT 0,
                    duration_sec REAL NOT NULL DEFAULT 0.0,
                    error_message TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    market TEXT NOT NULL,
                    strategy TEXT NOT NULL,
                    batch_id INTEGER,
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

                CREATE TABLE IF NOT EXISTS stocks (
                    symbol TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    market TEXT NOT NULL CHECK (market IN ('CN', 'US')),
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS themes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    market TEXT NOT NULL CHECK (market IN ('CN', 'US')),
                    description TEXT NOT NULL DEFAULT '',
                    is_archived INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(name, market)
                );

                CREATE TABLE IF NOT EXISTS stock_themes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    symbol TEXT NOT NULL,
                    theme_id INTEGER NOT NULL,
                    sub_theme TEXT NOT NULL DEFAULT '',
                    relevance TEXT,
                    character TEXT,
                    recognition TEXT,
                    core_logic TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (symbol) REFERENCES stocks(symbol) ON DELETE CASCADE,
                    FOREIGN KEY (theme_id) REFERENCES themes(id) ON DELETE CASCADE,
                    UNIQUE(symbol, theme_id)
                );

                CREATE INDEX IF NOT EXISTS idx_stock_themes_theme_id ON stock_themes(theme_id);
                CREATE INDEX IF NOT EXISTS idx_stock_themes_symbol ON stock_themes(symbol);
                """
            )
            run_cols = {
                str(r["name"])
                for r in conn.execute("PRAGMA table_info(runs)").fetchall()
            }
            if "batch_id" not in run_cols:
                conn.execute("ALTER TABLE runs ADD COLUMN batch_id INTEGER")
                conn.commit()
            conn.execute("CREATE INDEX IF NOT EXISTS idx_runs_batch_id ON runs(batch_id)")

            cols = {
                str(r["name"])
                for r in conn.execute("PRAGMA table_info(stock_themes)").fetchall()
            }
            if "sub_theme" not in cols:
                conn.execute(
                    "ALTER TABLE stock_themes ADD COLUMN sub_theme TEXT NOT NULL DEFAULT ''"
                )
                conn.commit()

    def _insert_run_in_conn(
        self,
        conn: sqlite3.Connection,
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
        batch_id: int | None = None,
    ) -> int:
        ts = created_at or datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
        rows = results or []
        cur = conn.execute(
            """
            INSERT INTO runs (
                market, strategy, batch_id, status, params_json, stats_json,
                data_source, result_count, duration_sec, error_message, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                market,
                strategy,
                batch_id,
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
        return run_id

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
        batch_id: int | None = None,
    ) -> int:
        with self._lock, self._connect() as conn:
            run_id = self._insert_run_in_conn(
                conn=conn,
                market=market,
                strategy=strategy,
                params=params,
                status=status,
                stats=stats,
                data_source=data_source,
                duration_sec=duration_sec,
                results=results,
                error_message=error_message,
                created_at=created_at,
                batch_id=batch_id,
            )
            conn.commit()
            return run_id

    @staticmethod
    def _compute_resonance_results(
        run_details: list[dict[str, Any]],
    ) -> tuple[list[dict[str, Any]], int]:
        """Aggregate unique stocks across strategies in a batch and highlight multi-strategy resonance."""
        total_strategies = len(run_details)
        merged_by_key: dict[str, dict[str, Any]] = {}

        for run_detail in run_details:
            sid = str(run_detail["strategy"])
            spec = get_strategy(sid)
            sname = spec.short_name if spec else sid
            for rank_idx, row in enumerate(run_detail.get("results") or [], start=1):
                raw_sym = str(row.get("code") or row.get("symbol") or "").strip()
                if not raw_sym:
                    continue
                key = raw_sym.upper()
                tag = str(row.get("pattern_tag") or "").strip()

                existing = merged_by_key.get(key)
                if existing is None:
                    entry = dict(row)
                    entry["matched_strategies"] = [sid]
                    entry["matched_strategy_names"] = [sname]
                    entry["match_count"] = 1
                    entry["total_strategies"] = total_strategies
                    entry["strategy_patterns"] = {sid: tag} if tag else {}
                    entry["pattern_tags"] = [tag] if tag else []
                    entry["pattern_tag"] = tag
                    entry["best_rank"] = rank_idx
                    merged_by_key[key] = entry
                else:
                    # Enrich missing metric fields (e.g. rs_score / aligned_days from Stage 2)
                    for k, v in row.items():
                        if k in (
                            "matched_strategies",
                            "matched_strategy_names",
                            "match_count",
                            "total_strategies",
                            "strategy_patterns",
                            "pattern_tags",
                            "best_rank",
                        ):
                            continue
                        if existing.get(k) is None and v is not None:
                            existing[k] = v

                    if sid not in existing["matched_strategies"]:
                        existing["matched_strategies"].append(sid)
                        existing["matched_strategy_names"].append(sname)
                        existing["match_count"] = len(existing["matched_strategies"])
                    if tag:
                        existing["strategy_patterns"][sid] = tag
                        if tag not in existing["pattern_tags"]:
                            existing["pattern_tags"].append(tag)
                        if not existing.get("pattern_tag"):
                            existing["pattern_tag"] = tag
                    existing["best_rank"] = min(int(existing["best_rank"]), rank_idx)

        def _sort_key(item: dict[str, Any]) -> tuple[Any, ...]:
            rs = item.get("rs_score")
            rs_num = float(rs) if isinstance(rs, (int, float)) else -1e9
            rv = item.get("relative_volume_10d")
            rv_num = float(rv) if isinstance(rv, (int, float)) else -1e9
            return (
                -int(item.get("match_count") or 0),
                -rs_num,
                -rv_num,
                int(item.get("best_rank") or 999999),
            )

        merged_list = sorted(merged_by_key.values(), key=_sort_key)
        resonance_count = sum(1 for item in merged_list if int(item.get("match_count") or 0) >= 2)
        return merged_list, resonance_count

    def create_batch(
        self,
        market: str,
        strategies: list[str],
        params: dict[str, Any],
        run_payloads: list[dict[str, Any]],
        status: str = "completed",
        data_source: str | None = None,
        duration_sec: float = 0.0,
        error_message: str | None = None,
        created_at: str | None = None,
    ) -> tuple[int, list[int]]:
        """Persist a multi-strategy batch and all its child runs atomically."""
        ts = created_at or _now_iso()
        merged_list, resonance_count = self._compute_resonance_results(run_payloads)
        total_unique_count = len(merged_list)

        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO run_batches (
                    market, strategies_json, status, params_json, data_source,
                    total_unique_count, resonance_count, duration_sec, error_message, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    market,
                    json.dumps(strategies, ensure_ascii=False),
                    status,
                    json.dumps(params, ensure_ascii=False),
                    data_source,
                    total_unique_count,
                    resonance_count,
                    round(duration_sec, 2),
                    error_message,
                    ts,
                ),
            )
            batch_id = int(cur.lastrowid)
            run_ids: list[int] = []
            for payload in run_payloads:
                rid = self._insert_run_in_conn(
                    conn=conn,
                    market=payload["market"],
                    strategy=payload["strategy"],
                    params=payload["params"],
                    status=payload.get("status", "completed"),
                    stats=payload.get("stats"),
                    data_source=payload.get("data_source") or data_source,
                    duration_sec=float(payload.get("duration_sec") or duration_sec),
                    results=payload.get("results") or [],
                    error_message=payload.get("error_message"),
                    created_at=ts,
                    batch_id=batch_id,
                )
                run_ids.append(rid)
            conn.commit()
            return batch_id, run_ids

    def list_batches(self, limit: int = 50, market: str | None = None) -> list[dict[str, Any]]:
        query = "SELECT * FROM run_batches"
        params: list[Any] = []
        if market:
            query += " WHERE market = ?"
            params.append(market)
        query += " ORDER BY id DESC LIMIT ?"
        params.append(limit)

        with self._lock, self._connect() as conn:
            batch_rows = conn.execute(query, params).fetchall()
            if not batch_rows:
                return []
            batch_ids = [int(r["id"]) for r in batch_rows]
            placeholders = ",".join("?" for _ in batch_ids)
            child_rows = conn.execute(
                f"""
                SELECT id, batch_id, strategy, status, result_count, duration_sec, error_message
                FROM runs
                WHERE batch_id IN ({placeholders})
                ORDER BY id ASC
                """,
                batch_ids,
            ).fetchall()

        children_by_batch: dict[int, list[dict[str, Any]]] = {}
        for cr in child_rows:
            bid = int(cr["batch_id"])
            children_by_batch.setdefault(bid, []).append(
                {
                    "id": int(cr["id"]),
                    "strategy": cr["strategy"],
                    "status": cr["status"],
                    "result_count": int(cr["result_count"]),
                    "duration_sec": float(cr["duration_sec"]),
                    "error_message": cr["error_message"],
                }
            )

        return [
            self._row_to_batch_summary(r, children_by_batch.get(int(r["id"]), []))
            for r in batch_rows
        ]

    def get_batch_detail(self, batch_id: int) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            batch_row = conn.execute(
                "SELECT * FROM run_batches WHERE id = ?",
                (batch_id,),
            ).fetchone()
            if batch_row is None:
                return None
            run_rows = conn.execute(
                "SELECT * FROM runs WHERE batch_id = ? ORDER BY id ASC",
                (batch_id,),
            ).fetchall()
            run_ids = [int(r["id"]) for r in run_rows]
            results_by_run: dict[int, list[dict[str, Any]]] = {rid: [] for rid in run_ids}
            if run_ids:
                placeholders = ",".join("?" for _ in run_ids)
                res_rows = conn.execute(
                    f"""
                    SELECT run_id, row_json
                    FROM run_results
                    WHERE run_id IN ({placeholders})
                    ORDER BY run_id ASC, rank ASC
                    """,
                    run_ids,
                ).fetchall()
                for rr in res_rows:
                    results_by_run[int(rr["run_id"])].append(json.loads(rr["row_json"]))

        run_details: list[dict[str, Any]] = []
        child_briefs: list[dict[str, Any]] = []
        for rr in run_rows:
            rid = int(rr["id"])
            summary = self._row_to_summary(rr)
            stats_blob = json.loads(rr["stats_json"] or "{}")
            results = results_by_run.get(rid, [])
            funnel_steps = stats_blob.get("funnel_steps") or []
            pattern_counts = stats_blob.get("pattern_counts") or self._compute_pattern_counts(results)
            raw_stats = {
                k: v
                for k, v in stats_blob.items()
                if k not in ("funnel_steps", "pattern_counts")
            }
            run_details.append(
                {
                    **summary,
                    "stats": raw_stats,
                    "funnel_steps": funnel_steps,
                    "pattern_counts": pattern_counts,
                    "results": results,
                }
            )
            child_briefs.append(
                {
                    "id": rid,
                    "strategy": rr["strategy"],
                    "status": rr["status"],
                    "result_count": int(rr["result_count"]),
                    "duration_sec": float(rr["duration_sec"]),
                    "error_message": rr["error_message"],
                }
            )

        resonance_results, resonance_count = self._compute_resonance_results(run_details)
        summary_dict = self._row_to_batch_summary(batch_row, child_briefs)
        summary_dict["total_unique_count"] = len(resonance_results)
        summary_dict["resonance_count"] = resonance_count
        return {
            **summary_dict,
            "run_details": run_details,
            "resonance_results": resonance_results,
        }

    def delete_batch(self, batch_id: int) -> bool:
        with self._lock, self._connect() as conn:
            existing = conn.execute(
                "SELECT id FROM run_batches WHERE id = ?",
                (batch_id,),
            ).fetchone()
            if existing is None:
                return False
            conn.execute("DELETE FROM runs WHERE batch_id = ?", (batch_id,))
            conn.execute("DELETE FROM run_batches WHERE id = ?", (batch_id,))
            conn.commit()
            return True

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
            row = conn.execute(
                "SELECT id, batch_id FROM runs WHERE id = ?",
                (run_id,),
            ).fetchone()
            if row is None:
                return False
            batch_id = row["batch_id"]
            conn.execute("DELETE FROM runs WHERE id = ?", (run_id,))
            if batch_id is not None:
                siblings = conn.execute(
                    "SELECT id, strategy FROM runs WHERE batch_id = ? ORDER BY id ASC",
                    (batch_id,),
                ).fetchall()
                if not siblings:
                    conn.execute("DELETE FROM run_batches WHERE id = ?", (batch_id,))
                else:
                    sibling_ids = [int(s["id"]) for s in siblings]
                    placeholders = ",".join("?" for _ in sibling_ids)
                    res_rows = conn.execute(
                        f"SELECT run_id, row_json FROM run_results WHERE run_id IN ({placeholders}) ORDER BY run_id ASC, rank ASC",
                        sibling_ids,
                    ).fetchall()
                    by_run: dict[int, list[dict[str, Any]]] = {sid: [] for sid in sibling_ids}
                    for rr in res_rows:
                        by_run[int(rr["run_id"])].append(json.loads(rr["row_json"]))
                    pseudo_details = [
                        {"strategy": s["strategy"], "results": by_run.get(int(s["id"]), [])}
                        for s in siblings
                    ]
                    merged, resonance_cnt = self._compute_resonance_results(pseudo_details)
                    conn.execute(
                        """
                        UPDATE run_batches
                        SET strategies_json = ?, total_unique_count = ?, resonance_count = ?
                        WHERE id = ?
                        """,
                        (
                            json.dumps([str(s["strategy"]) for s in siblings], ensure_ascii=False),
                            len(merged),
                            resonance_cnt,
                            batch_id,
                        ),
                    )
            conn.commit()
            return True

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
        batch_id = row["batch_id"] if "batch_id" in row.keys() else None
        return {
            "id": int(row["id"]),
            "market": row["market"],
            "strategy": row["strategy"],
            "batch_id": int(batch_id) if batch_id is not None else None,
            "status": row["status"],
            "params": json.loads(row["params_json"] or "{}"),
            "data_source": row["data_source"],
            "result_count": int(row["result_count"]),
            "duration_sec": float(row["duration_sec"]),
            "error_message": row["error_message"],
            "created_at": row["created_at"],
        }

    @staticmethod
    def _row_to_batch_summary(
        row: sqlite3.Row,
        runs: list[dict[str, Any]],
    ) -> dict[str, Any]:
        return {
            "id": int(row["id"]),
            "market": row["market"],
            "strategies": json.loads(row["strategies_json"] or "[]"),
            "status": row["status"],
            "params": json.loads(row["params_json"] or "{}"),
            "data_source": row["data_source"],
            "total_unique_count": int(row["total_unique_count"]),
            "resonance_count": int(row["resonance_count"]),
            "duration_sec": float(row["duration_sec"]),
            "error_message": row["error_message"],
            "created_at": row["created_at"],
            "runs": runs,
        }

    # --- Theme & Stock Pool Management ---

    @staticmethod
    def _row_to_theme(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": int(row["id"]),
            "name": row["name"],
            "market": row["market"],
            "description": row["description"] or "",
            "is_archived": bool(row["is_archived"]),
            "stock_count": int(row["stock_count"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    @staticmethod
    def _row_to_theme_stock(
        row: sqlite3.Row,
        other_themes: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        symbol = str(row["symbol"])
        market = str(row["market"])
        return {
            "id": int(row["id"]),
            "theme_id": int(row["theme_id"]),
            "symbol": symbol,
            "name": row["name"],
            "market": market,
            "sub_theme": (row["sub_theme"] or "") if "sub_theme" in row.keys() else "",
            "relevance": row["relevance"],
            "character": row["character"],
            "recognition": row["recognition"],
            "core_logic": row["core_logic"] or "",
            "updated_at": row["updated_at"],
            "eastmoney_url": build_eastmoney_url(symbol, market),
            "other_themes": other_themes or [],
        }

    @staticmethod
    def _get_other_themes_map(
        conn: sqlite3.Connection,
        symbols: list[str],
        exclude_theme_id: int,
    ) -> dict[str, list[dict[str, Any]]]:
        if not symbols:
            return {}
        placeholders = ",".join("?" for _ in symbols)
        rows = conn.execute(
            f"""
            SELECT st.symbol, t.id AS theme_id, t.name AS theme_name
            FROM stock_themes st
            JOIN themes t ON t.id = st.theme_id
            WHERE st.symbol IN ({placeholders})
              AND st.theme_id != ?
              AND t.is_archived = 0
            ORDER BY t.name ASC
            """,
            [*symbols, exclude_theme_id],
        ).fetchall()
        mapping: dict[str, list[dict[str, Any]]] = {}
        for r in rows:
            mapping.setdefault(str(r["symbol"]), []).append(
                {"id": int(r["theme_id"]), "name": str(r["theme_name"])}
            )
        return mapping

    def _fetch_theme_stock_row(
        self,
        conn: sqlite3.Connection,
        link_id: int,
    ) -> dict[str, Any] | None:
        row = conn.execute(
            """
            SELECT st.*, s.name, s.market
            FROM stock_themes st
            JOIN stocks s ON s.symbol = st.symbol
            WHERE st.id = ?
            """,
            (link_id,),
        ).fetchone()
        if row is None:
            return None
        other_map = self._get_other_themes_map(
            conn, [str(row["symbol"])], int(row["theme_id"])
        )
        return self._row_to_theme_stock(row, other_map.get(str(row["symbol"]), []))

    def list_themes(
        self,
        market: str | None = None,
        include_archived: bool = False,
    ) -> list[dict[str, Any]]:
        conditions: list[str] = []
        params: list[Any] = []
        if market:
            conditions.append("t.market = ?")
            params.append(market)
        if not include_archived:
            conditions.append("t.is_archived = 0")

        where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        query = f"""
            SELECT t.*, COUNT(st.id) AS stock_count
            FROM themes t
            LEFT JOIN stock_themes st ON st.theme_id = t.id
            {where_clause}
            GROUP BY t.id
            ORDER BY t.is_archived ASC, t.updated_at DESC, t.id DESC
        """
        with self._lock, self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
            return [self._row_to_theme(r) for r in rows]

    def get_theme(self, theme_id: int) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                """
                SELECT t.*, COUNT(st.id) AS stock_count
                FROM themes t
                LEFT JOIN stock_themes st ON st.theme_id = t.id
                WHERE t.id = ?
                GROUP BY t.id
                """,
                (theme_id,),
            ).fetchone()
            return self._row_to_theme(row) if row is not None else None

    def create_theme(self, name: str, market: str, description: str = "") -> dict[str, Any]:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("主题名称不能为空")
        clean_desc = description.strip()
        now = _now_iso()
        with self._lock, self._connect() as conn:
            try:
                cur = conn.execute(
                    """
                    INSERT INTO themes (name, market, description, is_archived, created_at, updated_at)
                    VALUES (?, ?, ?, 0, ?, ?)
                    """,
                    (clean_name, market, clean_desc, now, now),
                )
            except sqlite3.IntegrityError as exc:
                raise ValueError(f"{market} 市场下已存在同名主题「{clean_name}」") from exc
            theme_id = int(cur.lastrowid)
            conn.commit()
            row = conn.execute(
                """
                SELECT t.*, COUNT(st.id) AS stock_count
                FROM themes t
                LEFT JOIN stock_themes st ON st.theme_id = t.id
                WHERE t.id = ?
                GROUP BY t.id
                """,
                (theme_id,),
            ).fetchone()
            assert row is not None
            return self._row_to_theme(row)

    def update_theme(
        self,
        theme_id: int,
        name: str | None = None,
        description: str | None = None,
        is_archived: bool | None = None,
    ) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            existing = conn.execute("SELECT * FROM themes WHERE id = ?", (theme_id,)).fetchone()
            if existing is None:
                return None

            sets: list[str] = []
            params: list[Any] = []
            if name is not None:
                clean_name = name.strip()
                if not clean_name:
                    raise ValueError("主题名称不能为空")
                sets.append("name = ?")
                params.append(clean_name)
            if description is not None:
                sets.append("description = ?")
                params.append(description.strip())
            if is_archived is not None:
                sets.append("is_archived = ?")
                params.append(1 if is_archived else 0)

            if sets:
                sets.append("updated_at = ?")
                params.append(_now_iso())
                params.append(theme_id)
                try:
                    conn.execute(
                        f"UPDATE themes SET {', '.join(sets)} WHERE id = ?",
                        params,
                    )
                    conn.commit()
                except sqlite3.IntegrityError as exc:
                    raise ValueError(f"{existing['market']} 市场下已存在同名主题") from exc

            row = conn.execute(
                """
                SELECT t.*, COUNT(st.id) AS stock_count
                FROM themes t
                LEFT JOIN stock_themes st ON st.theme_id = t.id
                WHERE t.id = ?
                GROUP BY t.id
                """,
                (theme_id,),
            ).fetchone()
            return self._row_to_theme(row) if row is not None else None

    def delete_theme(self, theme_id: int) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM themes WHERE id = ?", (theme_id,))
            if cur.rowcount == 0:
                return False
            conn.execute(
                "DELETE FROM stocks WHERE symbol NOT IN (SELECT DISTINCT symbol FROM stock_themes)"
            )
            conn.commit()
            return True

    def list_theme_stocks(
        self,
        theme_id: int,
        search: str | None = None,
        relevance: str | None = None,
        character: str | None = None,
        recognition: str | None = None,
    ) -> list[dict[str, Any]]:
        conditions = ["st.theme_id = ?"]
        params: list[Any] = [theme_id]
        if relevance:
            conditions.append("st.relevance = ?")
            params.append(relevance)
        if character:
            conditions.append("st.character = ?")
            params.append(character)
        if recognition:
            conditions.append("st.recognition = ?")
            params.append(recognition)
        if search and search.strip():
            kw = f"%{search.strip().lower()}%"
            conditions.append(
                "(LOWER(st.symbol) LIKE ? OR LOWER(s.name) LIKE ? OR LOWER(st.sub_theme) LIKE ? OR LOWER(st.core_logic) LIKE ?)"
            )
            params.extend([kw, kw, kw, kw])

        query = f"""
            SELECT st.*, s.name, s.market
            FROM stock_themes st
            JOIN stocks s ON s.symbol = st.symbol
            WHERE {' AND '.join(conditions)}
            ORDER BY st.updated_at DESC, st.id DESC
        """
        with self._lock, self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
            symbols = [str(r["symbol"]) for r in rows]
            other_map = self._get_other_themes_map(conn, symbols, theme_id)
            return [
                self._row_to_theme_stock(r, other_map.get(str(r["symbol"]), []))
                for r in rows
            ]

    def add_stock_to_theme(
        self,
        theme_id: int,
        symbol: str,
        name: str,
        market: str,
        sub_theme: str = "",
        relevance: str | None = None,
        character: str | None = None,
        recognition: str | None = None,
        core_logic: str = "",
    ) -> dict[str, Any]:
        now = _now_iso()
        clean_sub_theme = sub_theme.strip()
        clean_logic = core_logic.strip()
        with self._lock, self._connect() as conn:
            theme_row = conn.execute(
                "SELECT id, market FROM themes WHERE id = ?",
                (theme_id,),
            ).fetchone()
            if theme_row is None:
                raise LookupError("主题不存在")
            if theme_row["market"] != market:
                raise ValueError(
                    f"主题归属市场（{theme_row['market']}）与标的市场（{market}）不一致"
                )

            conn.execute(
                """
                INSERT INTO stocks (symbol, name, market, created_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(symbol) DO UPDATE SET name = excluded.name
                """,
                (symbol, name, market, now),
            )
            try:
                cur = conn.execute(
                    """
                    INSERT INTO stock_themes (
                        symbol, theme_id, sub_theme, relevance, character, recognition, core_logic, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (symbol, theme_id, clean_sub_theme, relevance, character, recognition, clean_logic, now),
                )
            except sqlite3.IntegrityError as exc:
                raise FileExistsError(f"标的 {symbol} 已存在于该主题中") from exc

            conn.execute("UPDATE themes SET updated_at = ? WHERE id = ?", (now, theme_id))
            conn.commit()
            created = self._fetch_theme_stock_row(conn, int(cur.lastrowid))
            assert created is not None
            return created

    def batch_add_stocks_to_theme(
        self,
        theme_id: int,
        items: list[dict[str, Any]],
    ) -> dict[str, Any]:
        now = _now_iso()
        with self._lock, self._connect() as conn:
            theme_row = conn.execute(
                "SELECT id, market FROM themes WHERE id = ?",
                (theme_id,),
            ).fetchone()
            if theme_row is None:
                raise LookupError("主题不存在")
            theme_market = str(theme_row["market"])

            existing_rows = conn.execute(
                "SELECT symbol FROM stock_themes WHERE theme_id = ?",
                (theme_id,),
            ).fetchall()
            existing_symbols = {str(r["symbol"]) for r in existing_rows}

            added_ids: list[int] = []
            skipped_symbols: list[str] = []

            for item in items:
                symbol = str(item["symbol"])
                market = str(item["market"])
                if market != theme_market:
                    raise ValueError(
                        f"标的 {symbol}（{market}）与目标主题市场（{theme_market}）不一致"
                    )
                if symbol in existing_symbols:
                    skipped_symbols.append(symbol)
                    continue
                existing_symbols.add(symbol)

                conn.execute(
                    """
                    INSERT INTO stocks (symbol, name, market, created_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(symbol) DO UPDATE SET name = excluded.name
                    """,
                    (symbol, str(item["name"]), market, now),
                )
                cur = conn.execute(
                    """
                    INSERT INTO stock_themes (
                        symbol, theme_id, sub_theme, relevance, character, recognition, core_logic, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        symbol,
                        theme_id,
                        str(item.get("sub_theme") or "").strip(),
                        item.get("relevance"),
                        item.get("character"),
                        item.get("recognition"),
                        str(item.get("core_logic") or "").strip(),
                        now,
                    ),
                )
                added_ids.append(int(cur.lastrowid))

            if added_ids:
                conn.execute("UPDATE themes SET updated_at = ? WHERE id = ?", (now, theme_id))
            conn.commit()

            added_items = [
                row
                for link_id in added_ids
                if (row := self._fetch_theme_stock_row(conn, link_id)) is not None
            ]
            return {
                "added_count": len(added_items),
                "skipped_count": len(skipped_symbols),
                "added_items": added_items,
                "skipped_symbols": skipped_symbols,
            }

    def update_stock_theme(
        self,
        theme_id: int,
        link_id: int,
        sub_theme: Any = UNSET,
        relevance: Any = UNSET,
        character: Any = UNSET,
        recognition: Any = UNSET,
        core_logic: Any = UNSET,
    ) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            existing = conn.execute(
                "SELECT id FROM stock_themes WHERE id = ? AND theme_id = ?",
                (link_id, theme_id),
            ).fetchone()
            if existing is None:
                return None

            sets: list[str] = []
            params: list[Any] = []
            if sub_theme is not UNSET:
                sets.append("sub_theme = ?")
                params.append(str(sub_theme or "").strip())
            if relevance is not UNSET:
                sets.append("relevance = ?")
                params.append(relevance)
            if character is not UNSET:
                sets.append("character = ?")
                params.append(character)
            if recognition is not UNSET:
                sets.append("recognition = ?")
                params.append(recognition)
            if core_logic is not UNSET:
                sets.append("core_logic = ?")
                params.append(str(core_logic or "").strip())

            if sets:
                now = _now_iso()
                sets.append("updated_at = ?")
                params.append(now)
                params.extend([link_id, theme_id])
                conn.execute(
                    f"UPDATE stock_themes SET {', '.join(sets)} WHERE id = ? AND theme_id = ?",
                    params,
                )
                conn.execute("UPDATE themes SET updated_at = ? WHERE id = ?", (now, theme_id))
                conn.commit()

            return self._fetch_theme_stock_row(conn, link_id)

    def delete_stock_theme(self, theme_id: int, link_id: int) -> bool:
        with self._lock, self._connect() as conn:
            existing = conn.execute(
                "SELECT symbol FROM stock_themes WHERE id = ? AND theme_id = ?",
                (link_id, theme_id),
            ).fetchone()
            if existing is None:
                return False
            symbol = str(existing["symbol"])
            conn.execute(
                "DELETE FROM stock_themes WHERE id = ? AND theme_id = ?",
                (link_id, theme_id),
            )
            conn.execute(
                """
                DELETE FROM stocks
                WHERE symbol = ?
                  AND NOT EXISTS (SELECT 1 FROM stock_themes WHERE symbol = ?)
                """,
                (symbol, symbol),
            )
            conn.execute("UPDATE themes SET updated_at = ? WHERE id = ?", (_now_iso(), theme_id))
            conn.commit()
            return True

    def import_themes(
        self,
        themes_payload: list[dict[str, Any]],
        market: str,
        on_duplicate: str = "skip",
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Preview or transactionally import standardized themes and stock links."""
        now = _now_iso()
        theme_reports: list[dict[str, Any]] = []
        created_themes = 0
        merged_themes = 0
        added_stocks = 0
        updated_stocks = 0
        skipped_stocks = 0
        error_count = 0
        last_theme_id: int | None = None

        with self._lock, self._connect() as conn:
            for t in themes_payload:
                theme_name = str(t["name"]).strip()
                theme_desc = str(t.get("description") or "").strip()
                stocks = t.get("stocks") or []
                row_errors = list(t.get("errors") or [])
                warnings = list(t.get("warnings") or [])
                error_count += len(row_errors)

                existing_theme = conn.execute(
                    "SELECT id, description, is_archived FROM themes WHERE name = ? AND market = ?",
                    (theme_name, market),
                ).fetchone()

                if existing_theme is not None:
                    theme_id = int(existing_theme["id"])
                    action = "merge"
                    merged_themes += 1
                    existing_links = {
                        str(r["symbol"]): int(r["id"])
                        for r in conn.execute(
                            "SELECT id, symbol FROM stock_themes WHERE theme_id = ?",
                            (theme_id,),
                        ).fetchall()
                    }
                    if not dry_run:
                        if theme_desc and not str(existing_theme["description"] or "").strip():
                            conn.execute(
                                "UPDATE themes SET description = ?, updated_at = ? WHERE id = ?",
                                (theme_desc, now, theme_id),
                            )
                        else:
                            conn.execute(
                                "UPDATE themes SET updated_at = ? WHERE id = ?",
                                (now, theme_id),
                            )
                else:
                    action = "create"
                    created_themes += 1
                    existing_links = {}
                    if not dry_run:
                        cur = conn.execute(
                            """
                            INSERT INTO themes (name, market, description, is_archived, created_at, updated_at)
                            VALUES (?, ?, ?, 0, ?, ?)
                            """,
                            (theme_name, market, theme_desc, now, now),
                        )
                        theme_id = int(cur.lastrowid)
                    else:
                        theme_id = None

                if theme_id is not None:
                    last_theme_id = theme_id

                t_added = 0
                t_updated = 0
                t_skipped = 0
                stock_reports: list[dict[str, Any]] = []

                for s in stocks:
                    symbol = str(s["symbol"])
                    name = str(s["name"]).strip() or symbol
                    sub_theme = str(s.get("sub_theme") or "").strip()
                    rel = s.get("relevance")
                    char = s.get("character")
                    rec = s.get("recognition")
                    logic = str(s.get("core_logic") or "").strip()

                    if symbol in existing_links:
                        link_id = existing_links[symbol]
                        if on_duplicate == "update":
                            t_updated += 1
                            updated_stocks += 1
                            s_status = "update"
                            if not dry_run:
                                conn.execute(
                                    """
                                    INSERT INTO stocks (symbol, name, market, created_at)
                                    VALUES (?, ?, ?, ?)
                                    ON CONFLICT(symbol) DO UPDATE SET name = excluded.name
                                    """,
                                    (symbol, name, market, now),
                                )
                                sets: list[str] = ["updated_at = ?"]
                                params: list[Any] = [now]
                                if sub_theme:
                                    sets.append("sub_theme = ?")
                                    params.append(sub_theme)
                                if rel is not None:
                                    sets.append("relevance = ?")
                                    params.append(rel)
                                if char is not None:
                                    sets.append("character = ?")
                                    params.append(char)
                                if rec is not None:
                                    sets.append("recognition = ?")
                                    params.append(rec)
                                if logic:
                                    sets.append("core_logic = ?")
                                    params.append(logic)
                                params.append(link_id)
                                conn.execute(
                                    f"UPDATE stock_themes SET {', '.join(sets)} WHERE id = ?",
                                    params,
                                )
                        else:
                            t_skipped += 1
                            skipped_stocks += 1
                            s_status = "skip"
                    else:
                        t_added += 1
                        added_stocks += 1
                        s_status = "add"
                        if not dry_run and theme_id is not None:
                            conn.execute(
                                """
                                INSERT INTO stocks (symbol, name, market, created_at)
                                VALUES (?, ?, ?, ?)
                                ON CONFLICT(symbol) DO UPDATE SET name = excluded.name
                                """,
                                (symbol, name, market, now),
                            )
                            conn.execute(
                                """
                                INSERT INTO stock_themes (
                                    symbol, theme_id, sub_theme, relevance, character, recognition, core_logic, updated_at
                                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                                """,
                                (symbol, theme_id, sub_theme, rel, char, rec, logic, now),
                            )

                    stock_reports.append(
                        {
                            "symbol": symbol,
                            "name": name,
                            "status": s_status,
                            "sub_theme": sub_theme,
                            "relevance": rel,
                            "character": char,
                            "recognition": rec,
                            "core_logic": logic,
                        }
                    )

                theme_reports.append(
                    {
                        "theme_id": theme_id,
                        "name": theme_name,
                        "description": theme_desc,
                        "action": action,
                        "added_count": t_added,
                        "updated_count": t_updated,
                        "skipped_count": t_skipped,
                        "error_count": len(row_errors),
                        "stocks": stock_reports,
                        "errors": row_errors,
                        "warnings": warnings,
                    }
                )

            if not dry_run:
                conn.commit()

        return {
            "dry_run": dry_run,
            "market": market,
            "on_duplicate": on_duplicate,
            "created_themes": created_themes,
            "merged_themes": merged_themes,
            "added_stocks": added_stocks,
            "updated_stocks": updated_stocks,
            "skipped_stocks": skipped_stocks,
            "error_count": error_count,
            "last_theme_id": last_theme_id,
            "themes": theme_reports,
        }
