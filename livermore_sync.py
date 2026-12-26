#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""美股第二阶段（《股票魔法师》趋势模板）/ 利弗莫尔强势波段选股 + 导出 CSV + 同步至长桥自选分组。

默认策略为 `stage2`（Mark Minervini 第二阶段趋势模板 + 均线齐头向上）：
  1. 股价位于 50/150/200 日均线之上，且严格多头排列 SMA10 > SMA50 > SMA150 > SMA200，
     同时收盘价不大幅跌破 10 日线（偏离 SMA10 >= -2%）；
  2. 股价高出 52 周最低点至少 30%，且距 52 周最高点在 25% 以内；
  3. 结合 yfinance 精确校验中长线（SMA50/150/200）向上，且近 N 个交易日（默认 7 日）
     日线常用均线 MA5 > MA10 > MA20 > MA30 > MA60 连续严格排列并逐日抬升（无中途缠绕拐头，且不跌破 MA5 超 2%）；
  4. 计算综合相对强弱（RS 代理）排序，并标注“缩量整理(VCP潜力)”、“放量突破”、“回踩10日线”；
  5. 支持 --strategy livermore 切换回原版放量波段筛选逻辑。

默认以安全模式（--dry-run）运行；传入 --sync 参数后会清空目标分组原有标的并写入本次筛选结果。
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable

from chart_patterns import (
    ALL_STRATEGIES,
    CHART_STRATEGIES,
    STRATEGY_TITLES,
    evaluate_chart_quality,
    evaluate_chart_strategy,
)


class ScreeningCancelled(Exception):
    """Raised when a screening task is cancelled via cancel_event."""

try:
    import pandas as pd
    import requests
except ImportError as exc:
    print(
        f"[依赖缺失] 缺少基础依赖库：{exc.name}。\n"
        "请先执行安装命令：pip install requests pandas yfinance longbridge",
        file=sys.stderr,
    )
    sys.exit(1)

try:
    import yfinance as yf
except ImportError:
    yf = None  # type: ignore[assignment]

try:
    from longbridge.openapi import (
        Config,
        ErrorKind,
        OAuthBuilder,
        OpenApiException,
        QuoteContext,
        SecuritiesUpdateMode,
    )
except ImportError:
    Config = None  # type: ignore[assignment]
    ErrorKind = None  # type: ignore[assignment]
    OAuthBuilder = None  # type: ignore[assignment]
    OpenApiException = Exception  # type: ignore[assignment,misc]
    QuoteContext = None  # type: ignore[assignment]
    SecuritiesUpdateMode = None  # type: ignore[assignment]


TRADINGVIEW_SCAN_URL = "https://scanner.tradingview.com/america/scan"
DEFAULT_STRATEGY = "stage2"
DEFAULT_LIVERMORE_LIMIT = 80
DEFAULT_STAGE2_SCAN_LIMIT = 300
DEFAULT_STAGE2_TOP_N = 30
DEFAULT_ALIGN_DAYS = 7
DEFAULT_GROUP_NAME = "Livermore"
DEFAULT_OUTPUT_CSV = "livermore_candidates.csv"
YF_CACHE_TTL_SECONDS = 1800

_YF_CACHE_LOCK = threading.Lock()
_YF_OHLCV_CACHE: dict[tuple[str, str], tuple[float, pd.DataFrame]] = {}

# 剔除与 QQQM 定投底仓重叠的权重核心股
BLACKLIST_SYMBOLS: set[str] = {
    "AAPL",
    "MSFT",
    "NVDA",
    "AMZN",
    "MU",
    "META",
    "TSLA",
    "AMD",
    "WMT",
    "GOOGL",
    "GOOG",
    "SPCX",
    "AVGO",
    "COST",
    "CSCO",
    "PLTR",
}

TV_COLUMNS: list[str] = [
    "name",
    "description",
    "exchange",
    "close",
    "change",
    "volume",
    "average_volume_30d_calc",
    "relative_volume_10d_calc",
    "market_cap_basic",
    "SMA10",
    "SMA50",
    "SMA150",
    "SMA200",
    "price_52_week_high",
    "price_52_week_low",
    "Perf.1M",
    "Perf.3M",
    "Perf.6M",
    "Perf.Y",
]


def build_tradingview_payload(strategy: str, limit: int) -> dict[str, Any]:
    """根据策略类型构造 TradingView 美股扫描请求体。"""
    base_filters = [
        {"left": "exchange", "operation": "in_range", "right": ["NYSE", "NASDAQ"]},
        {"left": "close", "operation": "greater", "right": 10},
        {"left": "average_volume_30d_calc", "operation": "greater", "right": 300_000},
    ]
    if strategy == "stage2":
        filters = [
            *base_filters,
            {"left": "market_cap_basic", "operation": "greater", "right": 2_000_000_000},
            {"left": "close", "operation": "greater", "right": "SMA50"},
            {"left": "SMA10", "operation": "greater", "right": "SMA50"},
            {"left": "SMA50", "operation": "greater", "right": "SMA150"},
            {"left": "SMA150", "operation": "greater", "right": "SMA200"},
            {"left": "Perf.6M", "operation": "greater", "right": 0},
            {"left": "Perf.Y", "operation": "greater", "right": 0},
        ]
        sort_by = "Perf.6M"
    elif strategy == "livermore":
        filters = [
            {"left": "exchange", "operation": "in_range", "right": ["NYSE", "NASDAQ"]},
            {"left": "close", "operation": "greater", "right": 10},
            {"left": "average_volume_30d_calc", "operation": "greater", "right": 500_000},
            {"left": "market_cap_basic", "operation": "greater", "right": 2_000_000_000},
            {"left": "close", "operation": "greater", "right": "SMA50"},
            {"left": "SMA50", "operation": "greater", "right": "SMA200"},
            {"left": "relative_volume_10d_calc", "operation": "greater", "right": 1.5},
        ]
        sort_by = "relative_volume_10d_calc"
    elif strategy == "vcp":
        filters = [
            *base_filters,
            {"left": "market_cap_basic", "operation": "greater", "right": 2_000_000_000},
            {"left": "close", "operation": "greater", "right": "SMA50"},
            {"left": "SMA50", "operation": "greater", "right": "SMA150"},
            {"left": "SMA150", "operation": "greater", "right": "SMA200"},
            {"left": "Perf.6M", "operation": "greater", "right": 0},
        ]
        sort_by = "Perf.3M"
    elif strategy == "pocket_pivot":
        filters = [
            *base_filters,
            {"left": "market_cap_basic", "operation": "greater", "right": 2_000_000_000},
            {"left": "close", "operation": "greater", "right": "SMA50"},
            {"left": "close", "operation": "greater", "right": "SMA200"},
            {"left": "change", "operation": "in_range", "right": [1.0, 15.0]},
            {"left": "relative_volume_10d_calc", "operation": "greater", "right": 0.8},
        ]
        sort_by = "relative_volume_10d_calc"
    elif strategy == "n_pullback":
        filters = [
            *base_filters,
            {"left": "market_cap_basic", "operation": "greater", "right": 2_000_000_000},
            {"left": "close", "operation": "greater", "right": "SMA50"},
            {"left": "SMA50", "operation": "greater", "right": "SMA200"},
            {"left": "Perf.1M", "operation": "greater", "right": 2},
            {"left": "change", "operation": "in_range", "right": [-3.0, 9.0]},
        ]
        sort_by = "Perf.1M"
    elif strategy == "ep_htf_fresh":
        filters = [
            *base_filters,
            {"left": "market_cap_basic", "operation": "greater", "right": 1_000_000_000},
            {"left": "close", "operation": "greater", "right": "SMA50"},
            {"left": "change", "operation": "greater", "right": 5.5},
            {"left": "relative_volume_10d_calc", "operation": "greater", "right": 1.8},
        ]
        sort_by = "change"
    elif strategy == "ep_htf":
        filters = [
            *base_filters,
            {"left": "market_cap_basic", "operation": "greater", "right": 1_000_000_000},
            {"left": "close", "operation": "greater", "right": "SMA50"},
            {"left": "Perf.1M", "operation": "greater", "right": 8},
            {"left": "change", "operation": "greater", "right": -3.5},
        ]
        sort_by = "Perf.1M"
    elif strategy == "weekly_breakout":
        filters = [
            *base_filters,
            {"left": "market_cap_basic", "operation": "greater", "right": 2_000_000_000},
            {"left": "close", "operation": "greater", "right": "SMA50"},
            {"left": "close", "operation": "greater", "right": "SMA200"},
            {"left": "Perf.1M", "operation": "greater", "right": 0},
            {"left": "Perf.6M", "operation": "greater", "right": -15},
            {"left": "Perf.6M", "operation": "less", "right": 85},
        ]
        sort_by = "relative_volume_10d_calc"
    else:
        raise ValueError(f"不支持的美股选股策略：{strategy}")

    return {
        "filter": filters,
        "options": {"lang": "en"},
        "markets": ["america"],
        "symbols": {"query": {"types": []}, "tickers": []},
        "columns": TV_COLUMNS,
        "sort": {"sortBy": sort_by, "sortOrder": "desc"},
        "range": [0, limit],
    }


def _post_tradingview_scan(payload: dict[str, Any], timeout: int = 15) -> tuple[list[dict[str, Any]], int]:
    """执行单次 TradingView 扫描请求并解析候选行。"""
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        ),
        "Content-Type": "application/json",
    }

    try:
        resp = requests.post(
            TRADINGVIEW_SCAN_URL,
            json=payload,
            headers=headers,
            timeout=timeout,
        )
    except requests.exceptions.Timeout as exc:
        raise RuntimeError(
            f"请求 TradingView 扫描接口超时（>{timeout}s），请检查网络连接或代理设置。"
        ) from exc
    except requests.exceptions.ConnectionError as exc:
        raise RuntimeError(
            "无法连接到 TradingView 扫描接口（网络异常或 DNS/代理不可达）。"
        ) from exc
    except requests.exceptions.RequestException as exc:
        raise RuntimeError(f"请求 TradingView 扫描接口失败：{exc}") from exc

    if resp.status_code == 429:
        raise RuntimeError("TradingView 扫描接口触发频率限制（HTTP 429），请稍后再试。")
    if resp.status_code >= 400:
        raise RuntimeError(
            f"TradingView 扫描接口返回异常状态码 HTTP {resp.status_code}：{resp.text[:200]}"
        )

    try:
        body = resp.json()
    except ValueError as exc:
        raise RuntimeError("TradingView 扫描接口返回非 JSON 响应，解析失败。") from exc

    raw_items = body.get("data") or []
    total_count = int(body.get("totalCount") or len(raw_items))
    rows: list[dict[str, Any]] = []
    for item in raw_items:
        values = item.get("d") or []
        if len(values) < len(TV_COLUMNS):
            continue
        row = dict(zip(TV_COLUMNS, values))
        row["tv_symbol"] = item.get("s", "")
        rows.append(row)

    return rows, total_count


def fetch_tradingview_candidates(
    strategy: str = DEFAULT_STRATEGY,
    limit: int | None = None,
    timeout: int = 15,
) -> tuple[list[dict[str, Any]], int]:
    """请求 TradingView 扫描接口并返回原始候选列表与总命中数。"""
    if strategy == "ep_htf":
        # 并发合并“当日放量跳空新鲜 EP”与“近 1 月强势旗形池”，去重覆盖两阶段
        p_fresh = build_tradingview_payload("ep_htf_fresh", limit=min(120, limit or 120))
        p_htf = build_tradingview_payload("ep_htf", limit=min(200, limit or 200))
        with ThreadPoolExecutor(max_workers=2) as executor:
            fut_fresh = executor.submit(_post_tradingview_scan, p_fresh, timeout)
            fut_htf = executor.submit(_post_tradingview_scan, p_htf, timeout)
            fresh_rows, fresh_total = fut_fresh.result()
            htf_rows, htf_total = fut_htf.result()
        seen: set[str] = set()
        merged: list[dict[str, Any]] = []
        for row in (*fresh_rows, *htf_rows):
            sym = str(row.get("name") or "").strip().upper()
            if not sym or sym in seen:
                continue
            seen.add(sym)
            merged.append(row)
        return merged, max(fresh_total + htf_total, len(merged))

    default_lim = DEFAULT_LIVERMORE_LIMIT if strategy == "livermore" else DEFAULT_STAGE2_SCAN_LIMIT
    scan_limit = limit or default_lim
    payload = build_tradingview_payload(strategy=strategy, limit=scan_limit)
    return _post_tradingview_scan(payload, timeout=timeout)


def _to_float(val: Any, default: float | None = None) -> float | None:
    """安全转换为浮点数。"""
    if val is None:
        return default
    try:
        num = float(val)
        return None if pd.isna(num) else num
    except (TypeError, ValueError):
        return default


def filter_livermore_candidates(
    rows: list[dict[str, Any]],
) -> tuple[pd.DataFrame, dict[str, int]]:
    """原版利弗莫尔放量趋势过滤与形态打标。"""
    stats = {
        "raw": len(rows),
        "blacklisted": 0,
        "invalid_data": 0,
        "drop_crash": 0,
        "drop_spike": 0,
        "kept": 0,
    }

    filtered: list[dict[str, Any]] = []
    for row in rows:
        ticker = str(row.get("name") or "").strip().upper()
        if not ticker:
            stats["invalid_data"] += 1
            continue
        if ticker in BLACKLIST_SYMBOLS:
            stats["blacklisted"] += 1
            continue

        close_f = _to_float(row.get("close"))
        change_f = _to_float(row.get("change"))
        sma10_f = _to_float(row.get("SMA10"))
        sma50_f = _to_float(row.get("SMA50"))
        sma200_f = _to_float(row.get("SMA200"))
        rel_vol_f = _to_float(row.get("relative_volume_10d_calc"))
        avg_vol_f = _to_float(row.get("average_volume_30d_calc"), 0.0) or 0.0
        mcap_f = _to_float(row.get("market_cap_basic"), 0.0) or 0.0

        if None in (close_f, change_f, sma10_f, sma50_f, sma200_f, rel_vol_f):
            stats["invalid_data"] += 1
            continue
        assert close_f is not None and change_f is not None and sma10_f is not None
        assert sma50_f is not None and sma200_f is not None and rel_vol_f is not None

        if close_f <= 0 or sma10_f <= 0:
            stats["invalid_data"] += 1
            continue
        if change_f < -2.0:
            stats["drop_crash"] += 1
            continue
        if change_f > 25.0:
            stats["drop_spike"] += 1
            continue

        dist_sma10_pct = round((close_f - sma10_f) / sma10_f * 100, 2)
        pattern_tag = "回踩10日线" if abs(dist_sma10_pct) <= 3.0 else "放量突破"
        stop_loss_7pct = round(close_f * 0.93, 2)

        filtered.append(
            {
                "symbol": ticker,
                "longbridge_symbol": f"{ticker}.US",
                "name": row.get("description") or "",
                "exchange": row.get("exchange") or "",
                "close": round(close_f, 2),
                "change_pct": round(change_f, 2),
                "relative_volume_10d": round(rel_vol_f, 2),
                "avg_volume_30d": int(round(avg_vol_f)),
                "market_cap_b": round(mcap_f / 1e9, 2),
                "SMA10": round(sma10_f, 2),
                "SMA50": round(sma50_f, 2),
                "SMA200": round(sma200_f, 2),
                "dist_sma10_pct": dist_sma10_pct,
                "pattern_tag": pattern_tag,
                "stop_loss_7pct": stop_loss_7pct,
            }
        )

    stats["kept"] = len(filtered)
    df = pd.DataFrame(filtered)
    if not df.empty:
        df = df.sort_values(by="relative_volume_10d", ascending=False).reset_index(drop=True)
    return df, stats


def _is_sma_rising(
    close_s: pd.Series,
    window: int,
    lookbacks: tuple[int, ...],
    require_monotonic: bool = False,
) -> tuple[bool, pd.Series]:
    """计算指定周期简单均线并校验其相对多个回溯交易日是否呈上升趋势。"""
    sma = close_s.rolling(window).mean().dropna()
    max_lb = max(lookbacks)
    if len(sma) <= max_lb:
        return False, sma

    now_val = float(sma.iloc[-1])
    if now_val <= 0:
        return False, sma

    prev_vals = [float(sma.iloc[-1 - lb]) for lb in lookbacks]
    if any(v <= 0 or now_val <= v for v in prev_vals):
        return False, sma

    if require_monotonic:
        # lookbacks 按近到远排列，要求值依次递减（即均线随时间单调抬升）
        ordered = [now_val, *prev_vals]
        if any(ordered[i] <= ordered[i + 1] for i in range(len(ordered) - 1)):
            return False, sma

    return True, sma


def _count_sustained_ma_alignment(close_s: pd.Series) -> tuple[int, float | None]:
    """计算日线 MA5 > MA10 > MA20 > MA30 > MA60 且 MA5/10/20/30 连续逐日向上的天数，以及收盘偏离 MA5 百分比。"""
    ma5 = close_s.rolling(5).mean()
    ma10 = close_s.rolling(10).mean()
    ma20 = close_s.rolling(20).mean()
    ma30 = close_s.rolling(30).mean()
    ma60 = close_s.rolling(60).mean()

    latest_close = float(close_s.iloc[-1])
    latest_ma5 = float(ma5.iloc[-1]) if pd.notna(ma5.iloc[-1]) else None
    dist_ma5_pct = (
        round((latest_close - latest_ma5) / latest_ma5 * 100, 2)
        if latest_ma5 and latest_ma5 > 0
        else None
    )

    valid_mask = (
        (ma5 > ma10)
        & (ma10 > ma20)
        & (ma20 > ma30)
        & (ma30 > ma60)
        & (ma5.diff() > 0)
        & (ma10.diff() > 0)
        & (ma20.diff() > 0)
        & (ma30.diff() > 0)
    )

    streak = 0
    for ok in reversed(valid_mask.tolist()):
        if ok:
            streak += 1
        else:
            break
    return streak, dist_ma5_pct


_YF_PERIOD_BARS: dict[str, int] = {
    "6mo": 135,
    "1y": 260,
    "15mo": 330,
    "18mo": 395,
    "2y": 520,
    "5y": 1300,
}


def _period_rank(period: str) -> int:
    return _YF_PERIOD_BARS.get(period, 395)


def fetch_yfinance_ohlcv_batch(
    yf_tickers: list[str],
    period: str = "18mo",
    log_callback: Callable[[str], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> dict[str, pd.DataFrame]:
    """批量拉取美股复权日线 OHLCV，带 30 分钟内存缓存（支持长周期切片向下复用）与大列表分批下载。"""
    def _log(msg: str) -> None:
        if log_callback is not None:
            log_callback(msg)
        else:
            print(msg)

    if yf is None:
        raise RuntimeError(
            "未检测到 yfinance 库，无法执行日线/周线形态校验。\n"
            "请先安装：pip install yfinance"
        )
    if not yf_tickers:
        return {}
    if cancel_event is not None and cancel_event.is_set():
        raise ScreeningCancelled("任务已取消")

    now = time.time()
    req_rank = _period_rank(period)
    result: dict[str, pd.DataFrame] = {}
    missing: list[str] = []

    with _YF_CACHE_LOCK:
        for sym in dict.fromkeys(yf_tickers):
            # 优先匹配精确 period，再向下复用更长周期的缓存
            matched_df: pd.DataFrame | None = None
            cached_exact = _YF_OHLCV_CACHE.get((sym, period))
            if cached_exact is not None and (now - cached_exact[0]) < YF_CACHE_TTL_SECONDS:
                matched_df = cached_exact[1].copy()
            else:
                for (c_sym, c_period), (ts, c_df) in _YF_OHLCV_CACHE.items():
                    if c_sym == sym and (now - ts) < YF_CACHE_TTL_SECONDS and _period_rank(c_period) >= req_rank:
                        matched_df = (
                            c_df.tail(req_rank).reset_index(drop=True).copy()
                            if len(c_df) > req_rank
                            else c_df.copy()
                        )
                        break
            if matched_df is not None:
                result[sym] = matched_df
            else:
                missing.append(sym)

    if missing:
        cache_note = f"（已命中缓存 {len(result)} 只）" if result else ""
        _log(f"[yfinance 拉取] 正在批量下载 {len(missing)} 只美股近 {period} 复权日线{cache_note}...")
        chunk_size = 100 if len(missing) > 120 else len(missing)
        for i in range(0, len(missing), chunk_size):
            if cancel_event is not None and cancel_event.is_set():
                raise ScreeningCancelled("任务已取消")
            chunk = missing[i : i + chunk_size]
            try:
                hist = yf.download(
                    chunk,
                    period=period,
                    progress=False,
                    auto_adjust=True,
                    threads=True,
                )
            except Exception as exc:
                raise RuntimeError(f"yfinance 拉取历史日线失败：{exc}") from exc

            if cancel_event is not None and cancel_event.is_set():
                raise ScreeningCancelled("任务已取消")

            if hist is None or hist.empty:
                continue

            is_multi = isinstance(hist.columns, pd.MultiIndex)
            fresh_cache: dict[tuple[str, str], tuple[float, pd.DataFrame]] = {}
            for sym in chunk:
                try:
                    if is_multi:
                        if sym not in hist["Close"].columns:
                            continue
                        sub = pd.DataFrame(
                            {
                                "open": hist["Open"][sym],
                                "high": hist["High"][sym],
                                "low": hist["Low"][sym],
                                "close": hist["Close"][sym],
                                "volume": hist["Volume"][sym],
                            }
                        )
                    else:
                        if len(chunk) > 1:
                            continue
                        sub = pd.DataFrame(
                            {
                                "open": hist["Open"],
                                "high": hist["High"],
                                "low": hist["Low"],
                                "close": hist["Close"],
                                "volume": hist["Volume"],
                            }
                        )
                    sub = sub.dropna()
                    if sub.empty:
                        continue
                    sub = sub.reset_index()
                    date_col = sub.columns[0]
                    clean_df = pd.DataFrame(
                        {
                            "date": pd.to_datetime(sub[date_col]).dt.strftime("%Y-%m-%d"),
                            "open": sub["open"].astype(float),
                            "high": sub["high"].astype(float),
                            "low": sub["low"].astype(float),
                            "close": sub["close"].astype(float),
                            "volume": sub["volume"].astype(float),
                        }
                    ).dropna()
                    if not clean_df.empty:
                        result[sym] = clean_df
                        fresh_cache[(sym, period)] = (now, clean_df.copy())
                except KeyError:
                    continue

            if fresh_cache:
                with _YF_CACHE_LOCK:
                    _YF_OHLCV_CACHE.update(fresh_cache)
    else:
        _log(f"[yfinance 缓存] 已全部命中本地缓存（{len(result)} 只），直接执行形态校验...")

    return result


def verify_sma200_and_vcp_with_yfinance(
    candidates: list[dict[str, Any]],
    align_days: int = DEFAULT_ALIGN_DAYS,
    clean_chart_filter: bool = False,
    log_callback: Callable[[str], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> tuple[list[dict[str, Any]], int, int, int, int]:
    """使用 yfinance 校验中长线斜率与连续多日 MA5/10/20/30 齐头向上，并补充 VCP 与画质指标。"""
    if not candidates:
        return [], 0, 0, 0, 0

    yf_map = {c["symbol"].replace(".", "-"): c for c in candidates}
    ohlcv_map = fetch_yfinance_ohlcv_batch(
        list(yf_map.keys()),
        period="18mo",
        log_callback=log_callback,
        cancel_event=cancel_event,
    )

    verified: list[dict[str, Any]] = []
    dropped_sma_not_rising = 0
    dropped_ma_chop = 0
    dropped_yf_missing = 0
    dropped_chart_quality = 0

    for yf_sym, item in yf_map.items():
        kdf = ohlcv_map.get(yf_sym)
        if kdf is None or len(kdf) < 225:
            dropped_yf_missing += 1
            continue

        close_s = kdf["close"].astype(float)
        high_s = kdf["high"].astype(float)
        low_s = kdf["low"].astype(float)
        vol_s = kdf["volume"].astype(float)

        # 1. 中长线上升趋势校验：SMA200 / SMA150 / SMA50 均处于抬升通道
        ok_200, sma200 = _is_sma_rising(close_s, 200, (5, 20), require_monotonic=True)
        ok_150, _ = _is_sma_rising(close_s, 150, (5, 10), require_monotonic=True)
        ok_50, _ = _is_sma_rising(close_s, 50, (5, 10), require_monotonic=True)

        if not (ok_200 and ok_150 and ok_50):
            dropped_sma_not_rising += 1
            continue

        # 2. 连续多日 MA5/10/20/30 齐头向上校验（过滤中途缠绕走乱或冲高跌破 5 日线）
        aligned_days, dist_ma5_pct = _count_sustained_ma_alignment(close_s)
        if aligned_days < align_days or dist_ma5_pct is None or dist_ma5_pct < -2.0:
            dropped_ma_chop += 1
            continue

        quality = evaluate_chart_quality(kdf, market="us", strategy="stage2")
        if clean_chart_filter and not quality["passed"]:
            dropped_chart_quality += 1
            continue

        sma200_now = float(sma200.iloc[-1])
        sma200_1m_ago = float(sma200.iloc[-21])
        sma200_1m_chg_pct = round((sma200_now - sma200_1m_ago) / sma200_1m_ago * 100, 2)

        # VCP 波动收敛 & 缩量整理指标：对比近 10 日与近 40 日振幅、近 5 日与近 30 日均量
        daily_range_pct = ((high_s - low_s) / close_s * 100).dropna()
        atr10_pct = float(daily_range_pct.tail(10).mean()) if len(daily_range_pct) >= 10 else None
        atr40_pct = float(daily_range_pct.tail(40).mean()) if len(daily_range_pct) >= 40 else None
        contraction_ratio = (
            round(atr10_pct / atr40_pct, 2)
            if atr10_pct is not None and atr40_pct and atr40_pct > 0
            else None
        )

        vol5 = float(vol_s.tail(5).mean()) if len(vol_s) >= 5 else None
        vol30 = float(vol_s.tail(30).mean()) if len(vol_s) >= 30 else None
        vol_5_30_ratio = round(vol5 / vol30, 2) if vol5 is not None and vol30 and vol30 > 0 else None

        enriched = dict(item)
        enriched["aligned_days"] = aligned_days
        enriched["dist_ma5_pct"] = dist_ma5_pct
        enriched["sma200_1m_chg_pct"] = sma200_1m_chg_pct
        enriched["vol_contraction_ratio"] = contraction_ratio
        enriched["vol_5_30_ratio"] = vol_5_30_ratio
        enriched["chart_quality_score"] = quality["chart_quality_score"]
        enriched["overhead_supply_pct"] = quality["overhead_supply_pct"]
        enriched["pattern_tag"] = classify_stage2_pattern(enriched)
        verified.append(enriched)

    return verified, dropped_sma_not_rising, dropped_ma_chop, dropped_yf_missing, dropped_chart_quality


def classify_stage2_pattern(item: dict[str, Any]) -> str:
    """为第二阶段股票标注形态标签：放量突破 / 缩量整理(VCP潜力) / 回踩10日线 / 第二阶段多头。"""
    rel_vol = float(item.get("relative_volume_10d") or 0.0)
    change_pct = float(item.get("change_pct") or 0.0)
    dist_sma10 = float(item.get("dist_sma10_pct") or 0.0)
    pct_from_hi = float(item.get("pct_from_52w_high") or -99.0)
    contraction = item.get("vol_contraction_ratio")
    vol_ratio = item.get("vol_5_30_ratio")

    if rel_vol >= 1.5 and change_pct > 0:
        return "放量突破"
    if (
        contraction is not None
        and vol_ratio is not None
        and contraction < 0.85
        and vol_ratio < 0.90
        and pct_from_hi >= -15.0
    ):
        return "缩量整理(VCP潜力)"
    if abs(dist_sma10) <= 3.0:
        return "回踩10日线"
    return "第二阶段多头"


def filter_stage2_candidates(
    rows: list[dict[str, Any]],
    top_n: int | None,
    use_yfinance: bool = True,
    align_days: int = DEFAULT_ALIGN_DAYS,
    clean_chart_filter: bool = False,
    log_callback: Callable[[str], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> tuple[pd.DataFrame, dict[str, int]]:
    """执行《股票魔法师》第二阶段趋势模板筛选、RS 排序与连续均线齐头向上验证。"""
    stats = {
        "raw": len(rows),
        "blacklisted": 0,
        "invalid_data": 0,
        "drop_ma_align": 0,
        "drop_52w_pos": 0,
        "drop_crash": 0,
        "drop_spike": 0,
        "drop_sma_slope": 0,
        "drop_ma_chop": 0,
        "drop_yf_missing": 0,
        "drop_chart_quality": 0,
        "kept": 0,
    }

    pre_filtered: list[dict[str, Any]] = []
    for row in rows:
        ticker = str(row.get("name") or "").strip().upper()
        if not ticker:
            stats["invalid_data"] += 1
            continue
        if ticker in BLACKLIST_SYMBOLS:
            stats["blacklisted"] += 1
            continue

        close_f = _to_float(row.get("close"))
        change_f = _to_float(row.get("change"))
        sma10_f = _to_float(row.get("SMA10"))
        sma50_f = _to_float(row.get("SMA50"))
        sma150_f = _to_float(row.get("SMA150"))
        sma200_f = _to_float(row.get("SMA200"))
        hi52_f = _to_float(row.get("price_52_week_high"))
        lo52_f = _to_float(row.get("price_52_week_low"))
        rel_vol_f = _to_float(row.get("relative_volume_10d_calc"), 0.0) or 0.0
        avg_vol_f = _to_float(row.get("average_volume_30d_calc"), 0.0) or 0.0
        mcap_f = _to_float(row.get("market_cap_basic"), 0.0) or 0.0
        perf_3m = _to_float(row.get("Perf.3M"), 0.0) or 0.0
        perf_6m = _to_float(row.get("Perf.6M"), 0.0) or 0.0
        perf_y = _to_float(row.get("Perf.Y"), 0.0) or 0.0

        if None in (close_f, change_f, sma10_f, sma50_f, sma150_f, sma200_f, hi52_f, lo52_f):
            stats["invalid_data"] += 1
            continue
        assert close_f is not None and change_f is not None and sma10_f is not None
        assert sma50_f is not None and sma150_f is not None and sma200_f is not None
        assert hi52_f is not None and lo52_f is not None

        if close_f <= 0 or sma10_f <= 0 or hi52_f <= 0 or lo52_f <= 0:
            stats["invalid_data"] += 1
            continue

        # 严格确认均线多头齐头排列：SMA10 > SMA50 > SMA150 > SMA200，且收盘价站在 50 日线上方、未大幅跌破 10 日线
        dist_sma10_pct = round((close_f - sma10_f) / sma10_f * 100, 2)
        if not (
            close_f > sma50_f
            and sma10_f > sma50_f > sma150_f > sma200_f
            and dist_sma10_pct >= -2.0
        ):
            stats["drop_ma_align"] += 1
            continue

        # Minervini 第 6、7 条：高出 52 周最低点 >= 30%，距 52 周最高点 <= 25%
        if close_f < lo52_f * 1.30 or close_f < hi52_f * 0.75:
            stats["drop_52w_pos"] += 1
            continue

        # 温和风控：剔除明显放量下杀（<-3%）或极端单日暴涨脉冲（>25%）
        if change_f < -3.0:
            stats["drop_crash"] += 1
            continue
        if change_f > 25.0:
            stats["drop_spike"] += 1
            continue

        pct_from_52w_high = round((close_f - hi52_f) / hi52_f * 100, 2)
        pct_above_52w_low = round((close_f - lo52_f) / lo52_f * 100, 2)
        # IBD 风格综合相对强弱代理评分（侧重近 3 个月与 6 个月、1 年动量）
        rs_score = round(0.4 * perf_3m + 0.3 * perf_6m + 0.3 * perf_y, 2)

        item = {
            "symbol": ticker,
            "longbridge_symbol": f"{ticker}.US",
            "name": row.get("description") or "",
            "exchange": row.get("exchange") or "",
            "close": round(close_f, 2),
            "change_pct": round(change_f, 2),
            "rs_score": rs_score,
            "perf_3m_pct": round(perf_3m, 2),
            "perf_6m_pct": round(perf_6m, 2),
            "perf_1y_pct": round(perf_y, 2),
            "pct_from_52w_high": pct_from_52w_high,
            "pct_above_52w_low": pct_above_52w_low,
            "relative_volume_10d": round(rel_vol_f, 2),
            "avg_volume_30d": int(round(avg_vol_f)),
            "market_cap_b": round(mcap_f / 1e9, 2),
            "SMA10": round(sma10_f, 2),
            "SMA50": round(sma50_f, 2),
            "SMA150": round(sma150_f, 2),
            "SMA200": round(sma200_f, 2),
            "aligned_days": None,
            "dist_ma5_pct": None,
            "sma200_1m_chg_pct": None,
            "vol_contraction_ratio": None,
            "vol_5_30_ratio": None,
            "dist_sma10_pct": dist_sma10_pct,
            "pattern_tag": "",
            "stop_loss_7pct": round(close_f * 0.93, 2),
        }
        item["pattern_tag"] = classify_stage2_pattern(item)
        pre_filtered.append(item)

    # 先按 RS 代理得分降序排序，聚焦头部领涨股
    pre_filtered.sort(key=lambda x: x["rs_score"], reverse=True)

    if use_yfinance and pre_filtered:
        pool_limit = max(top_n * 5, 140) if top_n else 250
        verified, drop_slope, drop_chop, drop_missing, drop_quality = verify_sma200_and_vcp_with_yfinance(
            pre_filtered[:pool_limit],
            align_days=align_days,
            clean_chart_filter=clean_chart_filter,
            log_callback=log_callback,
            cancel_event=cancel_event,
        )
        stats["drop_sma_slope"] = drop_slope
        stats["drop_ma_chop"] = drop_chop
        stats["drop_yf_missing"] = drop_missing
        stats["drop_chart_quality"] = drop_quality
        final_rows = verified
    else:
        final_rows = pre_filtered

    stats["kept"] = len(final_rows)
    df = pd.DataFrame(final_rows)
    if not df.empty:
        df = df.sort_values(by="rs_score", ascending=False).reset_index(drop=True)
    return df, stats


def filter_chart_strategy_candidates(
    rows: list[dict[str, Any]],
    strategy: str,
    top_n: int | None = None,
    clean_chart_filter: bool = True,
    log_callback: Callable[[str], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> tuple[pd.DataFrame, dict[str, int]]:
    """美股 5 套纯图像形态策略统一筛选管线（TradingView 初筛 + yfinance OHLCV 精筛）。"""
    stats: dict[str, int] = {
        "raw": len(rows),
        "blacklisted": 0,
        "invalid_data": 0,
        "drop_pre_filter": 0,
        "drop_yf_missing": 0,
        "drop_kline_short": 0,
        "drop_trend_base": 0,
        "drop_vcp_contraction": 0,
        "drop_pocket_vol": 0,
        "drop_n_pillar": 0,
        "drop_n_pullback": 0,
        "drop_ep_signal": 0,
        "drop_weekly_base": 0,
        "drop_weekly_breakout": 0,
        "drop_chart_quality": 0,
        "kept": 0,
    }

    pre_filtered: list[dict[str, Any]] = []
    for row in rows:
        ticker = str(row.get("name") or "").strip().upper()
        if not ticker:
            stats["invalid_data"] += 1
            continue
        if ticker in BLACKLIST_SYMBOLS:
            stats["blacklisted"] += 1
            continue

        close_f = _to_float(row.get("close"))
        change_f = _to_float(row.get("change"), 0.0)
        hi52_f = _to_float(row.get("price_52_week_high"))
        lo52_f = _to_float(row.get("price_52_week_low"))
        avg_vol_f = _to_float(row.get("average_volume_30d_calc"), 0.0) or 0.0
        mcap_f = _to_float(row.get("market_cap_basic"), 0.0) or 0.0

        if close_f is None or close_f <= 0 or change_f is None:
            stats["invalid_data"] += 1
            continue

        # 轻量前置初筛，提升 yfinance 批处理有效命中率
        if strategy == "vcp":
            sma50_f = _to_float(row.get("SMA50"))
            sma150_f = _to_float(row.get("SMA150"))
            sma200_f = _to_float(row.get("SMA200"))
            if hi52_f and lo52_f and (close_f < lo52_f * 1.22 or close_f < hi52_f * 0.76):
                stats["drop_pre_filter"] += 1
                continue
            if (
                sma50_f is not None
                and sma150_f is not None
                and sma200_f is not None
                and not (close_f >= sma50_f * 0.985 and sma50_f > sma150_f > sma200_f)
            ):
                stats["drop_pre_filter"] += 1
                continue
        elif strategy == "pocket_pivot":
            if change_f < 1.0 or change_f > 15.0:
                stats["drop_pre_filter"] += 1
                continue
        elif strategy == "n_pullback":
            if change_f < -3.0 or change_f > 9.0:
                stats["drop_pre_filter"] += 1
                continue
        elif strategy == "ep_htf":
            if change_f < -3.5:
                stats["drop_pre_filter"] += 1
                continue
        elif strategy == "weekly_breakout":
            if hi52_f and close_f < hi52_f * 0.78:
                stats["drop_pre_filter"] += 1
                continue

        pre_filtered.append(
            {
                "symbol": ticker,
                "longbridge_symbol": f"{ticker}.US",
                "name": row.get("description") or "",
                "exchange": row.get("exchange") or "",
                "tv_change_pct": round(change_f, 2),
                "avg_volume_30d": int(round(avg_vol_f)),
                "market_cap_b": round(mcap_f / 1e9, 2),
            }
        )

    if not pre_filtered:
        return pd.DataFrame(), stats

    pool_limit = max(top_n * 5, 120) if top_n else 220
    pool = pre_filtered[:pool_limit]
    yf_map = {c["symbol"].replace(".", "-"): c for c in pool}
    period = "2y" if strategy == "weekly_breakout" else "18mo"

    ohlcv_map = fetch_yfinance_ohlcv_batch(
        list(yf_map.keys()),
        period=period,
        log_callback=log_callback,
        cancel_event=cancel_event,
    )

    kept_rows: list[dict[str, Any]] = []
    for yf_sym, meta in yf_map.items():
        if cancel_event is not None and cancel_event.is_set():
            raise ScreeningCancelled("任务已取消")
        kdf = ohlcv_map.get(yf_sym)
        if kdf is None or kdf.empty:
            stats["drop_yf_missing"] += 1
            continue

        chart_res, reason = evaluate_chart_strategy(
            strategy=strategy,
            df=kdf,
            market="us",
            clean_chart_filter=clean_chart_filter,
        )
        if chart_res is None:
            if reason in stats:
                stats[reason] += 1
            continue

        row_item = {
            "symbol": meta["symbol"],
            "longbridge_symbol": meta["longbridge_symbol"],
            "name": meta["name"],
            "exchange": meta["exchange"],
            **chart_res,
            "avg_volume_30d": meta["avg_volume_30d"],
            "market_cap_b": meta["market_cap_b"],
        }
        kept_rows.append(row_item)

    stats["kept"] = len(kept_rows)
    df = pd.DataFrame(kept_rows)
    if not df.empty:
        df = df.sort_values(by=["setup_score", "rs_score"], ascending=[False, False]).reset_index(drop=True)
    return df, stats


def save_and_preview_csv(
    df: pd.DataFrame,
    output_path: Path,
    strategy: str,
    preview_count: int = 15,
) -> None:
    """保存筛选结果至 CSV（utf-8-sig），并在终端打印前 N 条预览。"""
    df.to_csv(output_path, index=False, encoding="utf-8-sig")
    print(f"\n[CSV 导出] 已保存完整筛选结果（共 {len(df)} 条）至：{output_path.resolve()}")

    if df.empty:
        print("[预览] 本次无符合所有筛选与风控条件的标的。")
        return

    if strategy == "stage2":
        preview_cols = [
            "symbol",
            "close",
            "change_pct",
            "rs_score",
            "aligned_days",
            "dist_ma5_pct",
            "pct_from_52w_high",
            "sma200_1m_chg_pct",
            "relative_volume_10d",
            "chart_quality_score",
            "pattern_tag",
            "stop_loss_7pct",
            "name",
        ]
        order_desc = "按 RS 相对强弱代理评分降序"
    elif strategy == "livermore":
        preview_cols = [
            "symbol",
            "exchange",
            "close",
            "change_pct",
            "relative_volume_10d",
            "market_cap_b",
            "dist_sma10_pct",
            "pattern_tag",
            "stop_loss_7pct",
            "name",
        ]
        order_desc = "按 10 日相对量能降序"
    else:
        preview_cols = [
            "symbol",
            "close",
            "change_pct",
            "setup_score",
            "chart_quality_score",
            "rs_score",
            "relative_volume_10d",
            "pattern_tag",
            "stop_loss_struct",
            "setup_detail",
            "name",
        ]
        order_desc = "按形态综合评分降序"

    preview_cols = [c for c in preview_cols if c in df.columns]
    preview_df = df[preview_cols].head(preview_count)
    print(f"\n[筛选结果预览] 前 {min(preview_count, len(df))} 条（{order_desc}）：")
    with pd.option_context(
        "display.max_columns",
        None,
        "display.width",
        200,
        "display.max_colwidth",
        26,
    ):
        print(preview_df.to_string(index=True))


def ensure_longbridge_sdk() -> None:
    """检查 longbridge SDK 是否可用。"""
    if Config is None or QuoteContext is None or SecuritiesUpdateMode is None:
        raise RuntimeError(
            "未检测到 longbridge Python SDK。请先执行安装命令：\n"
            "  pip install longbridge"
        )


def explain_longbridge_exception(exc: OpenApiException) -> str:
    """将长桥 OpenApiException 转换为清晰的中文错误提示。"""
    kind = getattr(exc, "kind", None)
    code = getattr(exc, "code", None)
    message = str(getattr(exc, "message", "") or exc)
    trace_id = getattr(exc, "trace_id", None)
    msg_lower = message.lower()

    hint_prefix = "[长桥 API 错误]"
    if "missing environment variable" in msg_lower:
        detail = (
            "缺少长桥 OpenAPI 认证环境变量（LONGBRIDGE_APP_KEY / "
            "LONGBRIDGE_APP_SECRET / LONGBRIDGE_ACCESS_TOKEN），\n"
            "请先在环境变量或当前目录 .env 文件中配置上述三项，"
            "或传入 --oauth-client-id（/ 设置 LONGBRIDGE_OAUTH_CLIENT_ID）使用 OAuth 认证。"
        )
    elif (
        code in (401, 403)
        or "token" in msg_lower
        and any(k in msg_lower for k in ("expired", "invalid", "unauthorized", "auth"))
    ):
        detail = (
            "长桥 Access Token 已过期、无效或权限不足。"
            "请前往长桥开放平台重新生成 LONGBRIDGE_ACCESS_TOKEN，或重新完成 OAuth 授权。"
        )
    elif code == 429 or any(k in msg_lower for k in ("rate limit", "too many", "frequency")):
        detail = "触发长桥 OpenAPI 请求频率限制（限流），请稍后重试或减少高频调用。"
    elif any(k in msg_lower for k in ("timeout", "timed out", "connect", "network")):
        detail = "连接长桥 OpenAPI 网络超时或连接失败，请检查网络环境后重试。"
    elif ErrorKind is not None and kind == ErrorKind.OAuth:
        detail = f"长桥 OAuth 2.0 认证失败（code={code}）：{message}"
    else:
        detail = f"调用长桥接口失败（kind={kind}, code={code}）：{message}"

    if trace_id:
        detail += f"（trace_id={trace_id}）"
    return f"{hint_prefix} {detail}"


def init_longbridge_config(
    oauth_client_id: str | None = None,
    oauth_port: int | None = None,
) -> Config:
    """初始化长桥 Config：优先环境变量 / .env API Key，其次 OAuth 2.0。"""
    ensure_longbridge_sdk()

    api_env_keys = (
        "LONGBRIDGE_APP_KEY",
        "LONGBRIDGE_APP_SECRET",
        "LONGBRIDGE_ACCESS_TOKEN",
    )
    has_all_env = all(os.environ.get(k) for k in api_env_keys)
    has_dotenv = Path(".env").is_file()

    if has_all_env or (has_dotenv and not oauth_client_id):
        try:
            return Config.from_apikey_env()
        except OpenApiException as exc:
            if not oauth_client_id:
                raise RuntimeError(explain_longbridge_exception(exc)) from exc

    client_id = oauth_client_id or os.environ.get("LONGBRIDGE_OAUTH_CLIENT_ID")
    if client_id:
        try:
            builder = OAuthBuilder(client_id, callback_port=oauth_port)
            oauth = builder.build(
                lambda url: print(f"\n[OAuth 授权] 请在浏览器中打开以下链接完成授权：\n{url}\n")
            )
            return Config.from_oauth(oauth)
        except OpenApiException as exc:
            raise RuntimeError(explain_longbridge_exception(exc)) from exc

    try:
        return Config.from_apikey_env()
    except OpenApiException as exc:
        raise RuntimeError(explain_longbridge_exception(exc)) from exc


def sync_to_longbridge(
    df: pd.DataFrame,
    top_n: int | None,
    group_name: str,
    dry_run: bool = True,
    oauth_client_id: str | None = None,
    oauth_port: int | None = None,
) -> dict[str, Any]:
    """将筛选标的同步至长桥自选分组（同步前清空该分组原有标的，默认 dry-run 安全模式）。"""
    sync_df = df.head(top_n).copy() if top_n is not None and top_n > 0 else df.copy()
    target_symbols = (
        list(dict.fromkeys(sync_df["longbridge_symbol"].tolist()))
        if not sync_df.empty and "longbridge_symbol" in sync_df.columns
        else []
    )

    if target_symbols:
        scope_label = (
            f"Top {len(target_symbols)}"
            if top_n is not None and top_n > 0
            else f"全部 {len(target_symbols)}"
        )
        print(
            f"\n[待同步清单] 目标自选分组：{group_name!r} | 选取 {scope_label} 只标的（写入前将清空该分组原有标的）："
        )
        for idx, row in enumerate(sync_df.itertuples(index=False), start=1):
            extra = (
                f"RS={row.rs_score:<6.1f} 距新高={row.pct_from_52w_high:>+5.1f}%"
                if hasattr(row, "rs_score")
                else f"偏离10日线={row.dist_sma10_pct:>+6.2f}%"
            )
            print(
                f"  {idx:>2}. {row.longbridge_symbol:<9} "
                f"收盘={row.close:<7} 涨跌={row.change_pct:>+6.2f}% "
                f"量比={row.relative_volume_10d:<4.2f} {extra} "
                f"[{row.pattern_tag}] 止损={row.stop_loss_7pct}"
            )
    else:
        print(f"\n[待同步清单] 目标自选分组：{group_name!r} | 当前无符合条件的候选标的。")

    if dry_run:
        msg = (
            f"Dry-Run 预览完成：拟同步 {len(target_symbols)} 只标的至分组「{group_name}」（未修改长桥账户）。"
            if target_symbols
            else f"Dry-Run 预览完成：当前无符合条件标的，若真实同步将清空分组「{group_name}」。"
        )
        print(
            "\n[DRY-RUN 安全模式] 当前处于预览模式，未对长桥账户自选分组做任何修改。\n"
            "如需实际清空原分组并写入本次筛选结果，请追加参数：--sync"
        )
        return {
            "group_name": group_name,
            "dry_run": True,
            "action": "preview",
            "count": len(target_symbols),
            "previous_count": None,
            "symbols": target_symbols,
            "message": msg,
        }

    print(f"\n[长桥同步] 正在连接长桥 OpenAPI 并检查自选分组 {group_name!r}...")
    config = init_longbridge_config(
        oauth_client_id=oauth_client_id,
        oauth_port=oauth_port,
    )

    try:
        ctx = QuoteContext(config)
        groups = ctx.watchlist()
        target_group = next((g for g in groups if g.name == group_name), None)

        if target_group is None:
            if not target_symbols:
                msg = f"分组「{group_name}」不存在且本次无候选标的，未创建空分组。"
                print(f"[长桥同步完成] {msg}")
                return {
                    "group_name": group_name,
                    "dry_run": False,
                    "action": "noop",
                    "count": 0,
                    "previous_count": 0,
                    "symbols": [],
                    "message": msg,
                }
            group_id = ctx.create_watchlist_group(
                name=group_name,
                securities=target_symbols,
            )
            msg = f"已新建分组「{group_name}」(group_id={group_id}) 并写入 {len(target_symbols)} 只标的。"
            print(
                f"[长桥同步成功] 未找到分组 {group_name!r}，已自动创建（group_id={group_id}）。"
            )
            print(f"[本次写入标的 ({len(target_symbols)} 只)]：{', '.join(target_symbols)}")
            return {
                "group_name": group_name,
                "dry_run": False,
                "action": "created",
                "count": len(target_symbols),
                "previous_count": 0,
                "symbols": target_symbols,
                "message": msg,
            }

        existing_symbols = [sec.symbol for sec in target_group.securities]

        if not target_symbols:
            if existing_symbols:
                ctx.update_watchlist_group(
                    id=target_group.id,
                    securities=existing_symbols,
                    mode=SecuritiesUpdateMode.Remove,
                )
                msg = f"本次无符合条件标的，已清空分组「{group_name}」原有 {len(existing_symbols)} 只标的。"
                print(f"[长桥同步完成] {msg}")
                return {
                    "group_name": group_name,
                    "dry_run": False,
                    "action": "cleared",
                    "count": 0,
                    "previous_count": len(existing_symbols),
                    "symbols": [],
                    "message": msg,
                }
            msg = f"分组「{group_name}」本身为空，本次无新增标的。"
            print(f"[长桥同步完成] {msg}")
            return {
                "group_name": group_name,
                "dry_run": False,
                "action": "noop",
                "count": 0,
                "previous_count": 0,
                "symbols": [],
                "message": msg,
            }

        ctx.update_watchlist_group(
            id=target_group.id,
            securities=target_symbols,
            mode=SecuritiesUpdateMode.Replace,
        )
        msg = (
            f"已清空分组「{group_name}」原有 {len(existing_symbols)} 只标的，"
            f"并写入本次 {len(target_symbols)} 只标的。"
        )
        print(
            f"[长桥同步成功] 已清空分组 {group_name!r}（group_id={target_group.id}）原有 {len(existing_symbols)} 只标的，"
            f"并写入本次全部 {len(target_symbols)} 只标的。"
        )
        print(f"[本次写入标的 ({len(target_symbols)} 只)]：{', '.join(target_symbols)}")
        return {
            "group_name": group_name,
            "dry_run": False,
            "action": "replaced",
            "count": len(target_symbols),
            "previous_count": len(existing_symbols),
            "symbols": target_symbols,
            "message": msg,
        }

    except OpenApiException as exc:
        raise RuntimeError(explain_longbridge_exception(exc)) from exc
    except Exception as exc:
        raise RuntimeError(f"[长桥同步异常] 发生未预期错误：{exc}") from exc


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """解析命令行参数。"""
    parser = argparse.ArgumentParser(
        description="美股第二阶段趋势模板（《股票魔法师》）/ 利弗莫尔波段选股 + 导出 CSV + 同步至长桥自选分组",
    )
    parser.add_argument(
        "--strategy",
        choices=ALL_STRATEGIES,
        default=DEFAULT_STRATEGY,
        help=(
            "选股策略：stage2（第二阶段趋势模板）、livermore（放量波段）、"
            "vcp（真·VCP波动收缩）、pocket_pivot（口袋支点+均线粘合）、"
            "n_pullback（N字回踩二波）、ep_htf（EP跳空/高位旗形）、weekly_breakout（周线大底突破）"
        ),
    )
    parser.add_argument(
        "--no-clean-filter",
        action="store_true",
        help="关闭图像画质过滤（默认对 5 套纯图像形态策略开启，用于剔除满屏长上影/毛刺/重套牢）",
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--dry-run",
        action="store_true",
        help="安全预览模式（默认开启）：仅打印准备同步的标的列表，不修改账户自选",
    )
    mode_group.add_argument(
        "--sync",
        action="store_true",
        help="关闭安全模式，清空长桥目标分组原有标的并写入本次筛选结果",
    )
    parser.add_argument(
        "--top",
        type=int,
        default=None,
        help=f"同步排序最靠前的 Top N 只标的（stage2 默认 {DEFAULT_STAGE2_TOP_N}，livermore 默认全部；传 0 表示全部同步）",
    )
    parser.add_argument(
        "--align-days",
        type=int,
        default=DEFAULT_ALIGN_DAYS,
        help=f"stage2 模式下要求 MA5/10/20/30 连续齐头向上的最少交易日数（默认：{DEFAULT_ALIGN_DAYS}）",
    )
    parser.add_argument(
        "--no-yf",
        action="store_true",
        help="跳过 stage2 模式下的 yfinance 均线斜率、连续齐头向上与 VCP 波动收敛校验",
    )
    parser.add_argument(
        "--group",
        type=str,
        default=DEFAULT_GROUP_NAME,
        help=f"长桥目标自选分组名称（默认：{DEFAULT_GROUP_NAME}）",
    )
    parser.add_argument(
        "--output",
        type=str,
        default=DEFAULT_OUTPUT_CSV,
        help=f"导出 CSV 文件路径（默认：{DEFAULT_OUTPUT_CSV}）",
    )
    parser.add_argument(
        "--oauth-client-id",
        type=str,
        default=None,
        help="可选：长桥 OAuth 2.0 Client ID（未配置 API Key 环境变量时使用）",
    )
    parser.add_argument(
        "--oauth-port",
        type=int,
        default=None,
        help="可选：OAuth 2.0 本地回调端口（默认由 SDK 使用 60355）",
    )
    args = parser.parse_args(argv)
    if args.top is not None and args.top < 0:
        parser.error("--top 必须为大于等于 0 的整数（0 表示全部同步）。")
    if args.align_days < 1:
        parser.error("--align-days 必须为大于等于 1 的整数。")
    if not args.group.strip():
        parser.error("--group 不能为空。")
    return args


def main(argv: list[str] | None = None) -> int:
    """主流程入口。"""
    args = parse_args(argv)
    dry_run = not args.sync

    if args.top is None:
        effective_top = DEFAULT_STAGE2_TOP_N if args.strategy != "livermore" else None
    elif args.top == 0:
        effective_top = None
    else:
        effective_top = args.top

    strategy_title = f"美股 {STRATEGY_TITLES.get(args.strategy, args.strategy)}"
    print(f"========== 第一步：{strategy_title} 筛选 ==========")
    try:
        raw_rows, total_count = fetch_tradingview_candidates(strategy=args.strategy)
        print(
            f"[扫描完成] TradingView 符合初筛条件总数：{total_count}，本次拉取前 {len(raw_rows)} 条。"
        )
        clean_filter = (not args.no_clean_filter) and (args.strategy in CHART_STRATEGIES)
        if args.strategy == "stage2":
            df, stats = filter_stage2_candidates(
                raw_rows,
                top_n=effective_top,
                use_yfinance=not args.no_yf,
                align_days=args.align_days,
                clean_chart_filter=clean_filter,
            )
            print(
                "[风控与趋势校验统计] "
                f"原始={stats['raw']} | "
                f"黑名单剔除={stats['blacklisted']} | "
                f"均线排列/破10日线剔除={stats['drop_ma_align']} | "
                f"52周高低位置不符={stats['drop_52w_pos']} | "
                f"暴跌(<-3%)剔除={stats['drop_crash']} | "
                f"暴涨脉冲(>25%)剔除={stats['drop_spike']} | "
                f"中长线未抬升剔除={stats['drop_sma_slope']} | "
                f"近{args.align_days}日均线缠绕/拐头剔除={stats['drop_ma_chop']} | "
                f"数据缺失剔除={stats['invalid_data'] + stats['drop_yf_missing']} | "
                f"最终保留={stats['kept']}"
            )
        elif args.strategy == "livermore":
            df, stats = filter_livermore_candidates(raw_rows)
            print(
                "[风控过滤统计] "
                f"原始={stats['raw']} | "
                f"黑名单剔除={stats['blacklisted']} | "
                f"暴跌(<-2%)剔除={stats['drop_crash']} | "
                f"暴涨脉冲(>25%)剔除={stats['drop_spike']} | "
                f"数据缺失剔除={stats['invalid_data']} | "
                f"最终保留={stats['kept']}"
            )
        else:
            df, stats = filter_chart_strategy_candidates(
                raw_rows,
                strategy=args.strategy,
                top_n=effective_top,
                clean_chart_filter=clean_filter,
            )
            pattern_drops = (
                stats["drop_vcp_contraction"]
                + stats["drop_pocket_vol"]
                + stats["drop_n_pillar"]
                + stats["drop_n_pullback"]
                + stats["drop_ep_signal"]
                + stats["drop_weekly_base"]
                + stats["drop_weekly_breakout"]
            )
            print(
                "[图像形态精筛统计] "
                f"原始={stats['raw']} | 黑名单={stats['blacklisted']} | 前置初筛淘汰={stats['drop_pre_filter']} | "
                f"行情缺失={stats['drop_yf_missing'] + stats['drop_kline_short']} | 趋势底座不符={stats['drop_trend_base']} | "
                f"形态未达标={pattern_drops} | 画质过滤淘汰={stats['drop_chart_quality']} | "
                f"最终保留={stats['kept']}"
            )

        save_and_preview_csv(df, Path(args.output), strategy=args.strategy, preview_count=15)
    except RuntimeError as exc:
        print(f"\n[筛选失败] {exc}", file=sys.stderr)
        return 1

    print("\n========== 第二步：长桥（Longbridge）自选分组同步 ==========")
    try:
        sync_to_longbridge(
            df=df,
            top_n=effective_top,
            group_name=args.group.strip(),
            dry_run=dry_run,
            oauth_client_id=args.oauth_client_id,
            oauth_port=args.oauth_port,
        )
    except RuntimeError as exc:
        print(f"\n{exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
