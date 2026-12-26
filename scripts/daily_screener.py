#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Headless daily screener runner for GitHub Actions + GitHub Pages.

Reuses the existing 7-strategy batch screening engines (single data fetch per
market) and writes compact static JSON/CSV artifacts for the GitHub Pages web
dashboard, preserving rolling 30-day appearance history across runs without
committing binary SQLite databases or polluting the default branch.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import csv
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sys
import threading
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import ashare_screener
from backend.db import (
    Database,
    _empty_appearance_stats,
    normalize_history_symbol,
    normalize_screener_market,
)
from backend.schemas import AShareRunParams, USRunParams
from backend.services.screener_service import (
    execute_ashare_batch_screening,
    execute_us_batch_screening,
)
from backend.strategies.registry import list_strategies
import livermore_sync


CST = ZoneInfo("Asia/Shanghai")
NY_TZ = ZoneInfo("America/New_York")

DEFAULT_WINDOW_DAYS = 30
DEFAULT_KEEP_DAYS = 180
DEFAULT_APPEARANCE_HISTORY_DAYS = 60
DEFAULT_KLINE_BARS = 420

MARKET_LABELS = {
    "ashare": "A 股",
    "us": "美股",
}

CSV_COLUMNS_ASHARE = [
    "code",
    "name",
    "board",
    "match_count",
    "matched_strategy_names",
    "days_30d",
    "streak_days",
    "close",
    "change_pct",
    "rs_score",
    "setup_score",
    "chart_quality_score",
    "aligned_days",
    "relative_volume_10d",
    "dist_sma10_pct",
    "pct_from_52w_high",
    "market_cap_yi",
    "pattern_tag",
    "stop_loss_7pct",
    "trade_date",
]

CSV_COLUMNS_US = [
    "symbol",
    "name",
    "exchange",
    "match_count",
    "matched_strategy_names",
    "days_30d",
    "streak_days",
    "close",
    "change_pct",
    "rs_score",
    "setup_score",
    "chart_quality_score",
    "aligned_days",
    "relative_volume_10d",
    "dist_sma10_pct",
    "pct_from_52w_high",
    "market_cap_b",
    "pattern_tag",
    "stop_loss_7pct",
    "trade_date",
]


def _parse_iso_date(raw: Any) -> date | None:
    text = str(raw or "").strip()[:10]
    if len(text) != 10:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def _market_now(market: str) -> datetime:
    tz = CST if market == "ashare" else NY_TZ
    return datetime.now(tz)


def _detect_session(market: str, now_dt: datetime | None = None) -> str:
    cur = now_dt or _market_now(market)
    hm = cur.hour * 60 + cur.minute
    if market == "ashare":
        if cur.weekday() >= 5 or hm >= 15 * 60 or hm < 9 * 60 + 15:
            return "post_close"
        return "intraday"
    if cur.weekday() >= 5 or hm >= 16 * 60 or hm < 9 * 60 + 30:
        return "post_close"
    return "intraday"


def _check_ashare_trading_day(use_proxy: bool = False) -> tuple[bool, str]:
    """Return (is_trading_today, detail_message) for A-share via SSE index bar."""
    ashare_screener.configure_network(use_proxy=use_proxy)
    today_cst = datetime.now(CST).date()
    if today_cst.weekday() >= 5:
        return False, f"今日为周末（{today_cst.isoformat()}），A 股休市。"

    df = ashare_screener.fetch_kline_tencent("sh000001", days=5)
    source = "腾讯"
    if df is None or df.empty:
        df = ashare_screener.fetch_kline_eastmoney("1.000001", days=5)
        source = "东财"
    if df is None or df.empty:
        # Avoid silently skipping a real trading day on a transient probe error.
        return True, "无法探测上证指数日线（网络暂不可用），继续尝试主选股流程。"

    latest_date = _parse_iso_date(df["date"].iloc[-1])
    if latest_date is None:
        return True, f"{source}指数日线日期解析异常，继续执行。"
    if latest_date != today_cst:
        return (
            False,
            f"今日（{today_cst.isoformat()}）A 股未开市或尚未产生当日 K 线"
            f"（{source}上证指数最新交易日：{latest_date.isoformat()}）。",
        )
    return True, f"确认 A 股开市：{latest_date.isoformat()}（数据源：{source}）。"


def _check_us_trading_day() -> tuple[bool, str]:
    """Return (is_trading_today, detail_message) for US market via SPY bar."""
    today_ny = datetime.now(NY_TZ).date()
    if today_ny.weekday() >= 5:
        return False, f"美东今日为周末（{today_ny.isoformat()}），美股休市。"

    try:
        import yfinance as yf

        hist = yf.Ticker("SPY").history(period="5d")
    except Exception as exc:
        return True, f"无法探测 SPY 日线（{exc}），继续尝试主选股流程。"

    if hist is None or hist.empty:
        return True, "SPY 返回空历史数据，继续尝试主选股流程。"

    latest_ts = hist.index[-1]
    latest_date = _parse_iso_date(str(latest_ts)[:10])
    if latest_date is None:
        return True, "SPY 日期解析异常，继续执行。"
    if latest_date != today_ny:
        return (
            False,
            f"美东今日（{today_ny.isoformat()}）美股休市或尚未产生当日 K 线"
            f"（SPY 最新交易日：{latest_date.isoformat()}）。",
        )
    return True, f"确认美股开市：{latest_date.isoformat()}（数据源：yfinance SPY）。"


def check_trading_day(market: str, use_proxy: bool = False) -> tuple[bool, str]:
    norm_market = normalize_screener_market(market)
    if norm_market == "ashare":
        return _check_ashare_trading_day(use_proxy=use_proxy)
    return _check_us_trading_day()


def _derive_batch_trade_date(
    market: str,
    run_outputs: list[dict[str, Any]],
    fallback_date: str | None = None,
) -> str:
    """Derive canonical trade_date from strategy outputs (max ISO date)."""
    latest: date | None = None
    for out in run_outputs:
        for row in out.get("results") or []:
            parsed = _parse_iso_date(row.get("trade_date"))
            if parsed is not None and (latest is None or parsed > latest):
                latest = parsed
    if latest is not None:
        return latest.isoformat()
    if fallback_date and _parse_iso_date(fallback_date) is not None:
        return str(fallback_date)[:10]
    return _market_now(market).date().isoformat()


def _numeric_batch_id(trade_date: str) -> int:
    parsed = _parse_iso_date(trade_date)
    if parsed is None:
        return int(datetime.now(timezone.utc).strftime("%Y%m%d"))
    return int(parsed.strftime("%Y%m%d"))


def _compute_pattern_counts(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    counts: dict[str, int] = {}
    for row in results:
        tag = str(row.get("pattern_tag") or "未分类")
        counts[tag] = counts.get(tag, 0) + 1
    return [
        {"tag": tag, "count": cnt}
        for tag, cnt in sorted(counts.items(), key=lambda kv: kv[1], reverse=True)
    ]


def build_batch_payload(
    market: str,
    batch_out: dict[str, Any],
    trade_date: str,
    session: str,
    generated_at: str,
) -> dict[str, Any]:
    """Build a BatchDetail-compatible JSON object from batch screener output."""
    norm_market = normalize_screener_market(market)
    batch_id = _numeric_batch_id(trade_date)
    run_outputs = batch_out.get("runs") or []
    strategies = [str(s) for s in (batch_out.get("strategies") or [])]

    run_details: list[dict[str, Any]] = []
    run_briefs: list[dict[str, Any]] = []

    for idx, out in enumerate(run_outputs, start=1):
        run_id = batch_id * 100 + idx
        results = list(out.get("results") or [])
        stats = out.get("stats") or {}
        funnel_steps = list(stats.get("funnel_steps") or [])
        pattern_counts = list(stats.get("pattern_counts") or _compute_pattern_counts(results))
        strategy_id = str(out.get("strategy") or "")

        run_detail = {
            "id": run_id,
            "market": norm_market,
            "strategy": strategy_id,
            "batch_id": batch_id,
            "status": "completed",
            "params": out.get("params") or {},
            "data_source": out.get("data_source") or batch_out.get("data_source"),
            "result_count": len(results),
            "duration_sec": float(out.get("duration_sec") or batch_out.get("duration_sec") or 0.0),
            "error_message": None,
            "created_at": generated_at,
            "stats": {
                k: v for k, v in stats.items() if k not in ("funnel_steps", "pattern_counts")
            },
            "funnel_steps": funnel_steps,
            "pattern_counts": pattern_counts,
            "results": results,
        }
        run_details.append(run_detail)
        run_briefs.append(
            {
                "id": run_id,
                "strategy": strategy_id,
                "status": "completed",
                "result_count": len(results),
                "duration_sec": run_detail["duration_sec"],
                "error_message": None,
            }
        )

    resonance_results, resonance_count = Database._compute_resonance_results(run_details)

    return {
        "id": batch_id,
        "market": norm_market,
        "trade_date": trade_date,
        "session": session,
        "generated_at": generated_at,
        "strategies": strategies,
        "status": "completed",
        "params": run_details[0]["params"] if run_details else {},
        "data_source": batch_out.get("data_source"),
        "total_unique_count": len(resonance_results),
        "resonance_count": resonance_count,
        "duration_sec": float(batch_out.get("duration_sec") or 0.0),
        "error_message": None,
        "created_at": generated_at,
        "runs": run_briefs,
        "run_details": run_details,
        "resonance_results": resonance_results,
    }


def _batch_effective_date(batch: dict[str, Any]) -> str:
    parsed = _parse_iso_date(batch.get("trade_date"))
    if parsed is not None:
        return parsed.isoformat()
    parsed_created = _parse_iso_date(batch.get("created_at"))
    if parsed_created is not None:
        return parsed_created.isoformat()
    return date.today().isoformat()


def compute_appearance_snapshot_from_batches(
    market: str,
    batches: list[dict[str, Any]],
    anchor_trade_date: str,
    window_days: int = DEFAULT_WINDOW_DAYS,
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    """Compute rolling N-day appearance metrics matching backend/db.py semantics."""
    norm_market = normalize_screener_market(market)
    eff_window_days = max(1, min(int(window_days), 365))
    end_date = _parse_iso_date(anchor_trade_date) or date.today()
    start_date = end_date - timedelta(days=eff_window_days - 1)
    start_str = start_date.isoformat()
    end_str = end_date.isoformat()

    in_window: list[tuple[str, dict[str, Any]]] = []
    for b in batches:
        eff = _batch_effective_date(b)
        if start_str <= eff <= end_str:
            in_window.append((eff, b))
    in_window.sort(key=lambda pair: pair[0])

    observed_dates = sorted({eff for eff, _ in in_window})
    observed_days = len(observed_dates)
    observed_sessions = len(in_window)
    streak_end_idx = len(observed_dates) - 1

    agg: dict[str, dict[str, Any]] = {}
    for eff, b in in_window:
        session_key = f"b:{b.get('id', eff)}"
        for rd in b.get("run_details") or []:
            strat = str(rd.get("strategy") or "")
            for row in rd.get("results") or []:
                raw_sym = str(row.get("code") or row.get("symbol") or "").strip()
                norm_sym = normalize_history_symbol(raw_sym, norm_market)
                if not norm_sym:
                    continue
                bucket = agg.get(norm_sym)
                if bucket is None:
                    bucket = {
                        "days": set(),
                        "sessions": set(),
                        "strategy_days": set(),
                        "strategies": set(),
                    }
                    agg[norm_sym] = bucket
                bucket["days"].add(eff)
                bucket["sessions"].add(session_key)
                bucket["strategy_days"].add((eff, strat))
                bucket["strategies"].add(strat)

    by_symbol: dict[str, dict[str, Any]] = {}
    for norm_sym, bucket in agg.items():
        days_set: set[str] = bucket["days"]
        sorted_days = sorted(days_set)
        sorted_strats = sorted(bucket["strategies"])
        streak = 0
        if observed_dates and streak_end_idx >= 0:
            for i in range(streak_end_idx, -1, -1):
                if observed_dates[i] in days_set:
                    streak += 1
                else:
                    break
        days_count = len(sorted_days)
        by_symbol[norm_sym] = {
            "days_30d": days_count,
            "observed_days_30d": observed_days,
            "sessions_30d": len(bucket["sessions"]),
            "observed_sessions_30d": observed_sessions,
            "strategy_hits_30d": len(bucket["strategy_days"]),
            "distinct_strategies_30d": len(sorted_strats),
            "strategies_30d": sorted_strats,
            "streak_days": streak,
            "first_seen": sorted_days[0] if sorted_days else None,
            "last_seen": sorted_days[-1] if sorted_days else None,
            "is_first_appearance": days_count == 1,
            "window_start": start_str,
            "window_end": end_str,
            "window_days": eff_window_days,
        }

    meta = {
        "market": norm_market,
        "window_days": eff_window_days,
        "window_start": start_str,
        "window_end": end_str,
        "observed_days_30d": observed_days,
        "observed_sessions_30d": observed_sessions,
    }
    return meta, by_symbol


def attach_appearances_to_batch(
    batch: dict[str, Any],
    meta: dict[str, Any],
    by_symbol: dict[str, dict[str, Any]],
) -> None:
    """Attach appearance_meta and per-row appearance_30d stats in place."""
    norm_market = normalize_screener_market(str(batch["market"]))
    empty = _empty_appearance_stats(
        window_start=meta["window_start"],
        window_end=meta["window_end"],
        window_days=meta["window_days"],
        observed_days_30d=meta["observed_days_30d"],
        observed_sessions_30d=meta["observed_sessions_30d"],
    )
    batch["appearance_meta"] = dict(meta)

    def _apply(rows: list[dict[str, Any]]) -> None:
        for row in rows:
            raw_sym = str(row.get("code") or row.get("symbol") or "").strip()
            norm_sym = normalize_history_symbol(raw_sym, norm_market)
            stats = by_symbol.get(norm_sym)
            row["appearance_30d"] = dict(stats) if stats is not None else dict(empty)

    _apply(batch.get("resonance_results") or [])
    for rd in batch.get("run_details") or []:
        rd["appearance_meta"] = dict(meta)
        _apply(rd.get("results") or [])


def build_appearances_index(
    market: str,
    batches: list[dict[str, Any]],
    history_days: int = DEFAULT_APPEARANCE_HISTORY_DAYS,
    window_days: int = DEFAULT_WINDOW_DAYS,
) -> dict[str, Any]:
    """Build compact per-symbol appearance timeline index for instant modal lookup."""
    norm_market = normalize_screener_market(market)
    sorted_batches = sorted(batches, key=_batch_effective_date)
    all_dates = sorted({_batch_effective_date(b) for b in sorted_batches})

    cutoff_date: date | None = None
    if all_dates:
        latest_d = _parse_iso_date(all_dates[-1])
        if latest_d is not None:
            cutoff_date = latest_d - timedelta(days=max(window_days, history_days))

    cutoff_str = cutoff_date.isoformat() if cutoff_date is not None else "0000-01-01"
    kept_dates = [d for d in all_dates if d >= cutoff_str]
    history_by_symbol: dict[str, list[dict[str, Any]]] = {}

    for b in sorted_batches:
        eff = _batch_effective_date(b)
        if eff < cutoff_str:
            continue
        batch_id = b.get("id")
        created_at = str(b.get("created_at") or f"{eff}T00:00:00")
        for rd in b.get("run_details") or []:
            run_id = rd.get("id")
            strat = str(rd.get("strategy") or "")
            seen_in_run: set[str] = set()
            for row in rd.get("results") or []:
                raw_sym = str(row.get("code") or row.get("symbol") or "").strip()
                norm_sym = normalize_history_symbol(raw_sym, norm_market)
                if not norm_sym or norm_sym in seen_in_run:
                    continue
                seen_in_run.add(norm_sym)
                entry = {
                    "date": eff,
                    "run_id": run_id,
                    "batch_id": batch_id,
                    "strategy": strat,
                    "pattern_tag": str(row.get("pattern_tag") or ""),
                    "close": row.get("close"),
                    "change_pct": row.get("change_pct"),
                    "rs_score": row.get("rs_score"),
                    "created_at": created_at,
                }
                history_by_symbol.setdefault(norm_sym, []).append(entry)

    for entries in history_by_symbol.values():
        entries.sort(key=lambda e: (e["date"], e["strategy"]), reverse=True)

    return {
        "market": norm_market,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "window_days": window_days,
        "history_days": history_days,
        "observed_dates": kept_dates,
        "history_by_symbol": history_by_symbol,
    }


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    path.write_text(text, encoding="utf-8")


def _load_market_batches(market_dir: Path) -> list[dict[str, Any]]:
    batches_dir = market_dir / "batches"
    if not batches_dir.exists():
        return []
    items: list[dict[str, Any]] = []
    for p in sorted(batches_dir.glob("*.json")):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("market"):
                items.append(data)
        except Exception as exc:
            print(f"[警告] 读取历史快照失败 {p.name}：{exc}", file=sys.stderr)
    items.sort(key=_batch_effective_date)
    return items


def _prune_old_batches(
    market_dir: Path,
    batches: list[dict[str, Any]],
    keep_days: int,
) -> list[dict[str, Any]]:
    if keep_days <= 0 or not batches:
        return batches
    latest_d = _parse_iso_date(_batch_effective_date(batches[-1]))
    if latest_d is None:
        return batches
    cutoff_str = (latest_d - timedelta(days=keep_days)).isoformat()
    kept: list[dict[str, Any]] = []
    for b in batches:
        eff = _batch_effective_date(b)
        if eff >= cutoff_str:
            kept.append(b)
        else:
            old_file = market_dir / "batches" / f"{eff}.json"
            if old_file.exists():
                old_file.unlink()
    return kept


def _write_exports(market: str, market_dir: Path, batch: dict[str, Any]) -> None:
    exports_dir = market_dir / "exports"
    exports_dir.mkdir(parents=True, exist_ok=True)
    rows = batch.get("resonance_results") or []
    cols = CSV_COLUMNS_ASHARE if market == "ashare" else CSV_COLUMNS_US

    csv_path = exports_dir / "latest-resonance.csv"
    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(cols)
        for row in rows:
            app = row.get("appearance_30d") or {}
            out_row: list[Any] = []
            for col in cols:
                if col == "matched_strategy_names":
                    val = " / ".join(str(x) for x in (row.get(col) or []))
                elif col == "days_30d":
                    val = app.get("days_30d", 0)
                elif col == "streak_days":
                    val = app.get("streak_days", 0)
                else:
                    val = row.get(col, "")
                out_row.append("" if val is None else val)
            writer.writerow(out_row)

    codes_path = exports_dir / "latest-codes.txt"
    codes = [
        str(row.get("code") or row.get("symbol") or "").strip()
        for row in rows
        if str(row.get("code") or row.get("symbol") or "").strip()
    ]
    codes_path.write_text("\n".join(codes) + ("\n" if codes else ""), encoding="utf-8")


def _build_batch_summary_entry(batch: dict[str, Any]) -> dict[str, Any]:
    eff = _batch_effective_date(batch)
    return {
        "id": batch["id"],
        "market": batch["market"],
        "trade_date": eff,
        "session": batch.get("session") or "post_close",
        "file": f"{batch['market']}/batches/{eff}.json",
        "strategies": batch.get("strategies") or [],
        "status": batch.get("status") or "completed",
        "params": batch.get("params") or {},
        "data_source": batch.get("data_source"),
        "total_unique_count": int(batch.get("total_unique_count") or 0),
        "resonance_count": int(batch.get("resonance_count") or 0),
        "duration_sec": float(batch.get("duration_sec") or 0.0),
        "error_message": None,
        "created_at": batch.get("created_at") or f"{eff}T00:00:00+00:00",
        "runs": batch.get("runs") or [],
    }


def _update_manifest(data_dir: Path) -> dict[str, Any]:
    manifest: dict[str, Any] = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "ashare": [],
        "us": [],
    }
    for m in ("ashare", "us"):
        batches = _load_market_batches(data_dir / m)
        batches.sort(key=_batch_effective_date, reverse=True)
        manifest[m] = [_build_batch_summary_entry(b) for b in batches]
    _write_json(data_dir / "manifest.json", manifest)
    return manifest


def _write_strategies_json(data_dir: Path) -> None:
    specs = [spec.to_public_dict() for spec in list_strategies()]
    _write_json(data_dir / "strategies.json", specs)


def _df_to_compact_bars(df: pd.DataFrame, max_bars: int = DEFAULT_KLINE_BARS) -> list[list[Any]]:
    """Serialize an OHLCV DataFrame into compact [date, open, high, low, close, volume] rows."""
    if df is None or df.empty or "date" not in df.columns:
        return []
    work = df.copy()
    work["date"] = work["date"].astype(str).str.slice(0, 10)
    work = (
        work.drop_duplicates(subset=["date"], keep="last")
        .sort_values("date")
        .tail(max_bars)
    )
    bars: list[list[Any]] = []
    for row in work.itertuples(index=False):
        try:
            bars.append(
                [
                    str(row.date),
                    round(float(row.open), 3),
                    round(float(row.high), 3),
                    round(float(row.low), 3),
                    round(float(row.close), 3),
                    round(float(row.volume), 2),
                ]
            )
        except (TypeError, ValueError):
            continue
    return bars


def export_kline_snapshots(
    market: str,
    data_dir: Path,
    batch: dict[str, Any],
    max_bars: int = DEFAULT_KLINE_BARS,
    workers: int = 6,
    use_proxy: bool = False,
) -> dict[str, int]:
    """Export compact per-symbol daily OHLCV JSON files (reusing screening caches).

    Files are overwritten in place at `data/{market}/kline/{symbol}.json` so repo
    storage stays bounded while providing interactive daily/weekly charts on Pages.
    """
    norm_market = normalize_screener_market(market)
    rows = batch.get("resonance_results") or []
    symbols: list[str] = []
    seen: set[str] = set()
    for row in rows:
        raw_sym = str(row.get("code") or row.get("symbol") or "").strip()
        norm_sym = normalize_history_symbol(raw_sym, norm_market)
        if norm_sym and norm_sym not in seen:
            seen.add(norm_sym)
            symbols.append(norm_sym)

    if not symbols:
        return {"requested": 0, "exported": 0, "failed": 0}

    kline_dir = data_dir / norm_market / "kline"
    kline_dir.mkdir(parents=True, exist_ok=True)
    updated_date = _batch_effective_date(batch)
    batch_strategies = set(batch.get("strategies") or [])
    row_by_sym: dict[str, dict[str, Any]] = {}
    for row in rows:
        raw_sym = str(row.get("code") or row.get("symbol") or "").strip()
        norm_sym = normalize_history_symbol(raw_sym, norm_market)
        if norm_sym and norm_sym not in row_by_sym:
            row_by_sym[norm_sym] = row
    exported = 0
    failed = 0

    if norm_market == "ashare":
        ashare_screener.configure_network(use_proxy=use_proxy)

        def _fetch_one(code: str) -> tuple[str, pd.DataFrame | None, str]:
            padded = code.zfill(6)
            mkt_prefix, mkt_flag = ashare_screener.get_market_prefix(padded)
            item = {
                "code": padded,
                "tx_symbol": f"{mkt_prefix}{padded}",
                "em_secid": f"{mkt_flag}.{padded}",
            }
            row_meta = row_by_sym.get(padded) or {}
            row_strats = set(row_meta.get("matched_strategies") or [])
            if not batch_strategies or "weekly_breakout" in row_strats or (
                not row_strats and "weekly_breakout" in batch_strategies
            ):
                req_days = ashare_screener.WEEKLY_KLINE_DAYS
            else:
                req_days = 280
            _, df, src = ashare_screener.fetch_kline_with_fallback(item, days=req_days)
            return padded, df, src

        with ThreadPoolExecutor(max_workers=max(1, min(16, workers))) as executor:
            futures = [executor.submit(_fetch_one, sym) for sym in symbols]
            for fut in as_completed(futures):
                try:
                    code, df, src = fut.result()
                except Exception:
                    failed += 1
                    continue
                if df is None or df.empty:
                    failed += 1
                    continue
                bars = _df_to_compact_bars(df, max_bars=max_bars)
                if not bars:
                    failed += 1
                    continue
                source_label = "腾讯财经(前复权)" if src in ("tx", "cache") else "东方财富(前复权)"
                _write_json(
                    kline_dir / f"{code}.json",
                    {
                        "m": norm_market,
                        "s": code,
                        "src": source_label,
                        "d": updated_date,
                        "bars": bars,
                    },
                )
                exported += 1
    else:
        sym_by_yf = {sym.replace(".", "-"): sym for sym in symbols}
        tickers_2y: list[str] = []
        tickers_18m: list[str] = []
        for yf_sym, norm_sym in sym_by_yf.items():
            row_meta = row_by_sym.get(norm_sym) or {}
            row_strats = set(row_meta.get("matched_strategies") or [])
            if not batch_strategies or "weekly_breakout" in row_strats or (
                not row_strats and "weekly_breakout" in batch_strategies
            ):
                tickers_2y.append(yf_sym)
            else:
                tickers_18m.append(yf_sym)

        ohlcv_map: dict[str, pd.DataFrame] = {}
        try:
            if tickers_2y:
                ohlcv_map.update(
                    livermore_sync.fetch_yfinance_ohlcv_batch(tickers_2y, period="2y")
                )
            if tickers_18m:
                ohlcv_map.update(
                    livermore_sync.fetch_yfinance_ohlcv_batch(tickers_18m, period="18mo")
                )
        except Exception as exc:
            print(f"[警告] 导出美股 K 线快照失败：{exc}", file=sys.stderr)
            return {"requested": len(symbols), "exported": 0, "failed": len(symbols)}

        for yf_sym, norm_sym in sym_by_yf.items():
            df = ohlcv_map.get(yf_sym) if isinstance(ohlcv_map, dict) else None
            if df is None or df.empty:
                failed += 1
                continue
            bars = _df_to_compact_bars(df, max_bars=max_bars)
            if not bars:
                failed += 1
                continue
            _write_json(
                kline_dir / f"{norm_sym}.json",
                {
                    "m": norm_market,
                    "s": norm_sym,
                    "src": "yfinance (复权)",
                    "d": updated_date,
                    "bars": bars,
                },
            )
            exported += 1

    return {"requested": len(symbols), "exported": exported, "failed": failed}


def persist_batch(
    data_dir: Path,
    batch: dict[str, Any],
    keep_days: int = DEFAULT_KEEP_DAYS,
    window_days: int = DEFAULT_WINDOW_DAYS,
) -> dict[str, Any]:
    """Save batch snapshot, recompute 30-day rolling appearances, exports, and manifest."""
    norm_market = normalize_screener_market(str(batch["market"]))
    market_dir = data_dir / norm_market
    trade_date = _batch_effective_date(batch)

    existing_batches = [
        b for b in _load_market_batches(market_dir) if _batch_effective_date(b) != trade_date
    ]
    all_batches = sorted(existing_batches + [batch], key=_batch_effective_date)
    all_batches = _prune_old_batches(market_dir, all_batches, keep_days=keep_days)

    # Recompute rolling 30-day appearance stats for this date and any later dates
    # so backfilled or overwritten dates stay fully consistent.
    for b in all_batches:
        b_date = _batch_effective_date(b)
        if b_date >= trade_date:
            meta, by_symbol = compute_appearance_snapshot_from_batches(
                market=norm_market,
                batches=all_batches,
                anchor_trade_date=b_date,
                window_days=window_days,
            )
            attach_appearances_to_batch(b, meta, by_symbol)
            _write_json(market_dir / "batches" / f"{b_date}.json", b)

    # Write compact timeline index for instant client-side modal rendering.
    app_index = build_appearances_index(
        market=norm_market,
        batches=all_batches,
        history_days=DEFAULT_APPEARANCE_HISTORY_DAYS,
        window_days=window_days,
    )
    _write_json(market_dir / "appearances.json", app_index)

    # Refresh latest CSV / codes downloads from the newest snapshot.
    latest_batch = all_batches[-1]
    _write_exports(norm_market, market_dir, latest_batch)
    _write_strategies_json(data_dir)
    manifest = _update_manifest(data_dir)
    return {
        "trade_date": trade_date,
        "batch_path": str(market_dir / "batches" / f"{trade_date}.json"),
        "manifest_total": len(manifest[norm_market]),
    }


def _append_step_summary(batch: dict[str, Any]) -> None:
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not summary_path:
        return
    market_label = MARKET_LABELS.get(str(batch["market"]), str(batch["market"]))
    session_label = "盘中" if batch.get("session") == "intraday" else "盘后"
    trade_date = _batch_effective_date(batch)

    lines = [
        f"## {market_label} 选股日报 · {trade_date}（{session_label}）",
        "",
        f"- **运行策略**：{len(batch.get('strategies') or [])} 套",
        f"- **去重命中**：{batch.get('total_unique_count', 0)} 只",
        f"- **多策略共振（≥2）**：{batch.get('resonance_count', 0)} 只",
        f"- **数据源**：{batch.get('data_source') or '未知'}",
        f"- **耗时**：{batch.get('duration_sec', 0):.1f}s",
        "",
        "| 策略 | 命中数 |",
        "| :--- | ---: |",
    ]
    strat_names = {s.id: s.short_name for s in list_strategies()}
    for rd in batch.get("run_details") or []:
        sid = str(rd.get("strategy") or "")
        lines.append(f"| {strat_names.get(sid, sid)} | {rd.get('result_count', 0)} |")

    top_rows = (batch.get("resonance_results") or [])[:15]
    if top_rows:
        lines.extend(
            [
                "",
                "### 共振 / 前排标的预览（Top 15）",
                "",
                "| 代码 | 名称 | 命中 | 30日出现 | 收盘价 | 涨跌幅 | 形态 |",
                "| :--- | :--- | :--- | :--- | ---: | ---: | :--- |",
            ]
        )
        for row in top_rows:
            code = row.get("code") or row.get("symbol") or ""
            name = str(row.get("name") or "").replace("|", "/")
            hit = f"{row.get('match_count', 1)}/{row.get('total_strategies', 7)}"
            app = row.get("appearance_30d") or {}
            days_txt = f"{app.get('days_30d', 0)}/{app.get('observed_days_30d', 0)}天"
            close = f"{row['close']:.2f}" if isinstance(row.get("close"), (int, float)) else "—"
            chg = (
                f"{row['change_pct']:+.2f}%"
                if isinstance(row.get("change_pct"), (int, float))
                else "—"
            )
            tag = str(row.get("pattern_tag") or "—")
            lines.append(f"| `{code}` | {name} | {hit} | {days_txt} | {close} | {chg} | {tag} |")

    lines.append("")
    try:
        with open(summary_path, "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    except Exception as exc:
        print(f"[警告] 写入 GITHUB_STEP_SUMMARY 失败：{exc}", file=sys.stderr)


def _write_github_output(key: str, value: str) -> None:
    output_path = os.environ.get("GITHUB_OUTPUT")
    if not output_path:
        return
    try:
        with open(output_path, "a", encoding="utf-8") as f:
            f.write(f"{key}={value}\n")
    except Exception:
        pass


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run GiveMiMoney 7-strategy daily screening and export static JSON/CSV for GitHub Pages."
    )
    parser.add_argument(
        "--market",
        choices=("ashare", "us"),
        required=True,
        help="Target market to run.",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=PROJECT_ROOT / "pages-data",
        help="Directory holding persistent static JSON data (default: ./pages-data).",
    )
    parser.add_argument(
        "--strategies",
        type=str,
        default="",
        help="Comma-separated strategy IDs (default: all registered strategies for market).",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=12,
        help="Concurrent K-line worker threads for A-share (default: 12).",
    )
    parser.add_argument(
        "--scan-limit",
        type=int,
        default=800,
        help="A-share snapshot prefilter scan limit (default: 800, 0 = unlimited).",
    )
    parser.add_argument(
        "--top",
        type=int,
        default=None,
        help="Optional Top N override (default: 0 for A-share, 30 for US).",
    )
    parser.add_argument(
        "--use-proxy",
        action="store_true",
        help="Use environment proxy for A-share requests (default: direct connection).",
    )
    parser.add_argument(
        "--keep-days",
        type=int,
        default=DEFAULT_KEEP_DAYS,
        help=f"Calendar days of raw batch snapshots to retain (default: {DEFAULT_KEEP_DAYS}).",
    )
    parser.add_argument(
        "--skip-holiday-check",
        action="store_true",
        help="Bypass trading-day probe (useful for manual weekend/holiday tests).",
    )
    parser.add_argument(
        "--skip-kline-export",
        action="store_true",
        help="Skip writing compact per-symbol daily OHLCV JSON files for static K-line modal.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    market = args.market
    data_dir: Path = args.data_dir.resolve()
    data_dir.mkdir(parents=True, exist_ok=True)

    available_specs = list_strategies(market)
    if args.strategies.strip():
        strategy_ids = [s.strip() for s in args.strategies.split(",") if s.strip()]
    else:
        strategy_ids = [s.id for s in available_specs]

    if not strategy_ids:
        print(f"[失败] 市场 {market} 没有可用的策略。", file=sys.stderr)
        return 1

    if not args.skip_holiday_check:
        is_open, msg = check_trading_day(market, use_proxy=args.use_proxy)
        print(f"[开市检测] {msg}")
        if not is_open:
            _write_github_output("updated", "false")
            _write_github_output("skip_reason", msg)
            return 0
    else:
        print("[开市检测] 已跳过开市检测（手动强制执行模式）。")

    now_local = _market_now(market)
    session = _detect_session(market, now_local)
    generated_at = now_local.isoformat(timespec="seconds")
    cancel_event = threading.Event()

    def _emit(
        stage: str,
        progress: float,
        done: int,
        total: int,
        kept: int,
        log_line: str | None,
        _counts: dict[str, int] | None,
    ) -> None:
        if log_line:
            print(f"[{progress:5.1f}%] {stage}: {log_line}", flush=True)

    print(
        f"[开始选股] 市场={MARKET_LABELS[market]} | 策略={len(strategy_ids)}套 ({', '.join(strategy_ids)}) | "
        f"时段={session} | 输出目录={data_dir}",
        flush=True,
    )

    try:
        if market == "ashare":
            params_as = AShareRunParams(
                strategy=strategy_ids[0],
                workers=max(1, min(24, int(args.workers))),
                scan_limit=max(0, int(args.scan_limit)),
                top=0 if args.top is None else max(0, int(args.top)),
                use_proxy=bool(args.use_proxy),
            )
            batch_out = execute_ashare_batch_screening(
                strategies=strategy_ids,
                params=params_as,
                emit=_emit,
                cancel_event=cancel_event,
            )
        else:
            params_us = USRunParams(
                strategy=strategy_ids[0],
                top=30 if args.top is None else max(0, int(args.top)),
            )
            batch_out = execute_us_batch_screening(
                strategies=strategy_ids,
                params=params_us,
                emit=_emit,
                cancel_event=cancel_event,
            )
    except Exception as exc:
        print(f"[选股失败] {market}: {exc}", file=sys.stderr, flush=True)
        _write_github_output("updated", "false")
        return 1

    trade_date = _derive_batch_trade_date(
        market=market,
        run_outputs=batch_out.get("runs") or [],
        fallback_date=now_local.date().isoformat(),
    )
    batch_payload = build_batch_payload(
        market=market,
        batch_out=batch_out,
        trade_date=trade_date,
        session=session,
        generated_at=generated_at,
    )
    persist_info = persist_batch(
        data_dir=data_dir,
        batch=batch_payload,
        keep_days=max(30, int(args.keep_days)),
    )
    if not args.skip_kline_export:
        kline_info = export_kline_snapshots(
            market=market,
            data_dir=data_dir,
            batch=batch_payload,
            use_proxy=bool(args.use_proxy),
        )
        print(
            f"[K线快照] 已导出 {kline_info['exported']}/{kline_info['requested']} 只"
            + (f"（失败 {kline_info['failed']} 只）" if kline_info["failed"] else ""),
            flush=True,
        )
    _append_step_summary(batch_payload)
    _write_github_output("updated", "true")
    _write_github_output("trade_date", trade_date)

    print(
        f"[完成] {MARKET_LABELS[market]} {trade_date} 已写入 {persist_info['batch_path']} "
        f"| 去重={batch_payload['total_unique_count']} | 共振={batch_payload['resonance_count']} "
        f"| 历史快照数={persist_info['manifest_total']}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
