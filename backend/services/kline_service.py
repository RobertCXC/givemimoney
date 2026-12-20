"""Daily OHLCV + multi-MA K-line service with TTL caching for A-share and US stocks."""

from __future__ import annotations

import threading
import time
from typing import Any

import pandas as pd

import ashare_screener
from chart_patterns import resample_to_weekly
import livermore_sync


DAILY_MA_WINDOWS = (5, 10, 20, 30, 50, 150, 200)
WEEKLY_MA_WINDOWS = (5, 10, 20, 30, 40, 50)
CACHE_TTL_SECONDS = 600

_CACHE_LOCK = threading.Lock()
_KLINE_CACHE: dict[tuple[str, str, str], tuple[float, dict[str, Any]]] = {}


def _build_kline_payload(
    market: str,
    symbol: str,
    source: str,
    df: pd.DataFrame,
    interval: str = "daily",
) -> dict[str, Any]:
    work = resample_to_weekly(df) if interval == "weekly" else df.copy()
    work["date"] = work["date"].astype(str).str.slice(0, 10)
    work = work.drop_duplicates(subset=["date"], keep="last").sort_values("date").reset_index(drop=True)

    close_s = work["close"].astype(float)
    candles: list[dict[str, Any]] = []
    for row in work.itertuples(index=False):
        candles.append(
            {
                "time": str(row.date),
                "open": round(float(row.open), 3),
                "high": round(float(row.high), 3),
                "low": round(float(row.low), 3),
                "close": round(float(row.close), 3),
                "volume": round(float(row.volume), 2),
            }
        )

    ma_windows = WEEKLY_MA_WINDOWS if interval == "weekly" else DAILY_MA_WINDOWS
    ma_dict: dict[str, list[dict[str, Any]]] = {}
    dates = work["date"].tolist()
    for w in ma_windows:
        sma = close_s.rolling(w).mean()
        points = []
        for dt, val in zip(dates, sma.tolist()):
            if pd.notna(val):
                points.append({"time": dt, "value": round(float(val), 3)})
        ma_dict[f"ma{w}"] = points

    latest_close = round(float(close_s.iloc[-1]), 2) if len(close_s) > 0 else None
    stop_loss = round(latest_close * 0.93, 2) if latest_close is not None else None

    return {
        "market": market,
        "symbol": symbol,
        "interval": interval,
        "source": source,
        "candles": candles,
        "ma": ma_dict,
        "latest_close": latest_close,
        "stop_loss_7pct": stop_loss,
    }


def _fetch_ashare_kline(symbol: str, interval: str = "daily") -> tuple[pd.DataFrame, str]:
    code = symbol.strip().zfill(6)
    mkt_prefix, mkt_flag = ashare_screener.get_market_prefix(code)
    item = {
        "code": code,
        "tx_symbol": f"{mkt_prefix}{code}",
        "em_secid": f"{mkt_flag}.{code}",
    }
    ashare_screener.configure_network(use_proxy=False)
    days = ashare_screener.WEEKLY_KLINE_DAYS if interval == "weekly" else 320
    _, df, src = ashare_screener.fetch_kline_with_fallback(item, days=days)
    if df is None or df.empty:
        raise RuntimeError(f"未能拉取 A 股 {code} 的历史 K 线数据（腾讯/东财均无返回）。")
    suffix = "前复权·周线" if interval == "weekly" else "前复权"
    source_name = f"腾讯财经({suffix})" if src in ("tx", "cache") else f"东方财富({suffix})"
    return df, source_name


def _fetch_us_kline(symbol: str, interval: str = "daily") -> tuple[pd.DataFrame, str]:
    if livermore_sync.yf is None:
        raise RuntimeError("后端未安装 yfinance，无法拉取美股历史 K 线。")
    yf_sym = symbol.strip().upper().replace(".", "-")
    ticker = livermore_sync.yf.Ticker(yf_sym)
    period = "2y" if interval == "weekly" else "18mo"
    hist = ticker.history(period=period, auto_adjust=True)
    if hist is None or hist.empty:
        raise RuntimeError(f"未能从 yfinance 拉取美股 {symbol} 的历史 K 线数据。")

    hist = hist.reset_index()
    date_col = "Date" if "Date" in hist.columns else hist.columns[0]
    df = pd.DataFrame(
        {
            "date": pd.to_datetime(hist[date_col]).dt.strftime("%Y-%m-%d"),
            "open": hist["Open"].astype(float),
            "high": hist["High"].astype(float),
            "low": hist["Low"].astype(float),
            "close": hist["Close"].astype(float),
            "volume": hist["Volume"].astype(float),
        }
    ).dropna()
    if df.empty:
        raise RuntimeError(f"美股 {symbol} 清洗后的历史 K 线为空。")
    source_label = "yfinance (复权·周线)" if interval == "weekly" else "yfinance (复权)"
    return df, source_label


def get_kline_data(market: str, symbol: str, interval: str = "daily") -> dict[str, Any]:
    """Fetch (or serve cached) daily or weekly OHLCV + MA series for a stock."""
    if interval not in ("daily", "weekly"):
        raise ValueError(f"不支持的 K 线周期：{interval}")
    norm_symbol = symbol.strip().upper()
    cache_key = (market, norm_symbol, interval)
    now = time.time()

    with _CACHE_LOCK:
        cached = _KLINE_CACHE.get(cache_key)
        if cached is not None and (now - cached[0]) < CACHE_TTL_SECONDS:
            return cached[1]

    if market == "ashare":
        df, source = _fetch_ashare_kline(norm_symbol, interval=interval)
    elif market == "us":
        df, source = _fetch_us_kline(norm_symbol, interval=interval)
    else:
        raise ValueError(f"不支持的市场类型：{market}")

    payload = _build_kline_payload(market, norm_symbol, source, df, interval=interval)
    with _CACHE_LOCK:
        _KLINE_CACHE[cache_key] = (now, payload)
    return payload
