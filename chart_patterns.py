#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""纯图像/量价结构选股引擎（A股 + 美股共用）。

实现 5 套高盈亏比图像形态策略与统一的“画质过滤器”：
  1. vcp             : 真·VCP（波动率逐级收缩 + 右侧紧绷地量 + 突破/临界潜伏）
  2. pocket_pivot    : 口袋支点 + 均线粘合发散（平台内部机构抢筹点火）
  3. n_pullback      : N 字回踩二波（标志性放量突破大阳/涨停 + 2~7日缩量回踩不破底）
  4. ep_htf          : EP 跳空天量 + 高位紧绷旗形（缺口不补 / 紧凑整理再启动）
  5. weekly_breakout : 周线大底突破（Stage 1 -> Stage 2 长周期箱体放量破左峰）
"""

from __future__ import annotations

from typing import Any

import pandas as pd


CHART_STRATEGIES: tuple[str, ...] = (
    "vcp",
    "pocket_pivot",
    "n_pullback",
    "ep_htf",
    "weekly_breakout",
)

ALL_STRATEGIES: tuple[str, ...] = (
    "stage2",
    "livermore",
    *CHART_STRATEGIES,
)

STRATEGY_TITLES: dict[str, str] = {
    "stage2": "Stage 2 趋势模板",
    "livermore": "Livermore 放量波段",
    "vcp": "真·VCP 波动收缩",
    "pocket_pivot": "口袋支点 + 均线粘合",
    "n_pullback": "N字回踩二波",
    "ep_htf": "EP 跳空 / 高位旗形",
    "weekly_breakout": "周线大底突破",
}


def _safe_float(val: Any) -> float | None:
    if val is None:
        return None
    try:
        f = float(val)
        return None if pd.isna(f) else f
    except (TypeError, ValueError):
        return None


def _clean_ohlcv(df: pd.DataFrame) -> pd.DataFrame:
    """规范化 OHLCV DataFrame，确保数值有效且按日期升序。"""
    work = df.copy()
    cols = ["open", "high", "low", "close", "volume"]
    for c in cols:
        work[c] = pd.to_numeric(work[c], errors="coerce")
    work = work.dropna(subset=cols)
    work = work[(work["close"] > 0) & (work["high"] >= work["low"]) & (work["volume"] >= 0)]
    if "date" in work.columns:
        work["date"] = work["date"].astype(str).str.slice(0, 10)
        work = work.drop_duplicates(subset=["date"], keep="last").sort_values("date")
    return work.reset_index(drop=True)


def resample_to_weekly(df: pd.DataFrame) -> pd.DataFrame:
    """将前复权日线重采样为标准周线（每周五收口，同时记录当周交易日数用于周中量能折算）。"""
    work = _clean_ohlcv(df)
    if work.empty or "date" not in work.columns:
        return pd.DataFrame(columns=["date", "open", "high", "low", "close", "volume", "bar_days"])

    work["_dt"] = pd.to_datetime(work["date"], errors="coerce")
    work = work.dropna(subset=["_dt"]).set_index("_dt").sort_index()
    if work.empty:
        return pd.DataFrame(columns=["date", "open", "high", "low", "close", "volume", "bar_days"])

    agg = work.resample("W-FRI").agg(
        open=("open", "first"),
        high=("high", "max"),
        low=("low", "min"),
        close=("close", "last"),
        volume=("volume", "sum"),
        bar_days=("close", "count"),
        last_date=("date", "last"),
    )
    agg = agg[agg["bar_days"] > 0].dropna(subset=["open", "high", "low", "close"])
    agg = agg.reset_index(drop=True)
    agg["date"] = agg["last_date"].astype(str)
    return agg[["date", "open", "high", "low", "close", "volume", "bar_days"]].reset_index(drop=True)


def compute_common_metrics(df: pd.DataFrame) -> dict[str, Any]:
    """计算通用价格、均线、52周位置、RS 相对强弱与量能指标。"""
    close_s = df["close"].astype(float)
    high_s = df["high"].astype(float)
    low_s = df["low"].astype(float)
    vol_s = df["volume"].astype(float)
    n = len(df)

    latest_close = float(close_s.iloc[-1])
    prev_close = float(close_s.iloc[-2]) if n >= 2 else latest_close
    change_pct = round((latest_close - prev_close) / prev_close * 100.0, 2) if prev_close > 0 else 0.0

    def _sma_last(w: int) -> float | None:
        if n < w:
            return None
        v = close_s.rolling(w).mean().iloc[-1]
        return round(float(v), 2) if pd.notna(v) and float(v) > 0 else None

    sma5 = _sma_last(5)
    sma10 = _sma_last(10)
    sma20 = _sma_last(20)
    sma30 = _sma_last(30)
    sma50 = _sma_last(50)
    sma150 = _sma_last(150)
    sma200 = _sma_last(200)

    dist_ma5_pct = round((latest_close - sma5) / sma5 * 100.0, 2) if sma5 else None
    dist_sma10_pct = round((latest_close - sma10) / sma10 * 100.0, 2) if sma10 else None
    dist_ma20_pct = round((latest_close - sma20) / sma20 * 100.0, 2) if sma20 else None

    win_52w = min(250, n)
    hi52 = float(high_s.tail(win_52w).max())
    lo52 = float(low_s.tail(win_52w).min())
    pct_from_52w_high = round((latest_close - hi52) / hi52 * 100.0, 2) if hi52 > 0 else None
    pct_above_52w_low = round((latest_close - lo52) / lo52 * 100.0, 2) if lo52 > 0 else None

    def _perf(days: int) -> float | None:
        if n <= 1:
            return None
        idx = max(0, n - 1 - days)
        base = float(close_s.iloc[idx])
        if base <= 0:
            return None
        return round((latest_close - base) / base * 100.0, 2)

    perf_3m = _perf(60)
    perf_6m = _perf(120)
    perf_1y = _perf(240)
    if perf_3m is not None and perf_6m is not None and perf_1y is not None:
        rs_score = round(0.4 * perf_3m + 0.3 * perf_6m + 0.3 * perf_1y, 2)
    elif perf_3m is not None and perf_6m is not None:
        rs_score = round(0.55 * perf_3m + 0.45 * perf_6m, 2)
    else:
        rs_score = perf_3m or 0.0

    prev10_vol = float(vol_s.iloc[-11:-1].mean()) if n >= 11 else float(vol_s.mean())
    rel_vol_10d = round(float(vol_s.iloc[-1]) / prev10_vol, 2) if prev10_vol > 0 else 0.0

    daily_range_pct = ((high_s - low_s) / close_s * 100.0).dropna()
    atr10_pct = float(daily_range_pct.tail(10).mean()) if len(daily_range_pct) >= 10 else None
    atr40_pct = float(daily_range_pct.tail(40).mean()) if len(daily_range_pct) >= 40 else None
    contraction_ratio = (
        round(atr10_pct / atr40_pct, 2)
        if atr10_pct is not None and atr40_pct and atr40_pct > 0
        else None
    )

    vol5 = float(vol_s.tail(5).mean()) if n >= 5 else None
    vol30 = float(vol_s.tail(30).mean()) if n >= 30 else None
    vol_5_30_ratio = round(vol5 / vol30, 2) if vol5 is not None and vol30 and vol30 > 0 else None

    sma200_1m_chg_pct: float | None = None
    if n >= 221:
        sma200_s = close_s.rolling(200).mean().dropna()
        if len(sma200_s) >= 21:
            v_now = float(sma200_s.iloc[-1])
            v_old = float(sma200_s.iloc[-21])
            if v_old > 0:
                sma200_1m_chg_pct = round((v_now - v_old) / v_old * 100.0, 2)

    return {
        "trade_date": str(df["date"].iloc[-1]) if "date" in df.columns else "",
        "close": round(latest_close, 2),
        "change_pct": change_pct,
        "rs_score": rs_score,
        "perf_3m_pct": perf_3m,
        "perf_6m_pct": perf_6m,
        "perf_1y_pct": perf_1y,
        "pct_from_52w_high": pct_from_52w_high,
        "pct_above_52w_low": pct_above_52w_low,
        "relative_volume_10d": rel_vol_10d,
        "SMA10": sma10,
        "SMA20": sma20,
        "SMA50": sma50,
        "SMA150": sma150,
        "SMA200": sma200,
        "dist_ma5_pct": dist_ma5_pct,
        "dist_sma10_pct": dist_sma10_pct,
        "dist_ma20_pct": dist_ma20_pct,
        "sma200_1m_chg_pct": sma200_1m_chg_pct,
        "vol_contraction_ratio": contraction_ratio,
        "vol_5_30_ratio": vol_5_30_ratio,
        "stop_loss_7pct": round(latest_close * 0.93, 2),
    }


def evaluate_chart_quality(
    df: pd.DataFrame,
    market: str = "ashare",
    strategy: str = "vcp",
) -> dict[str, Any]:
    """图像画质过滤器：检测长上影避雷针、宽幅锯齿毛刺、上方套牢密集成交区与均线乖离率。"""
    n = len(df)
    recent = df.tail(min(20, n))
    open_r = recent["open"].astype(float)
    high_r = recent["high"].astype(float)
    low_r = recent["low"].astype(float)
    close_r = recent["close"].astype(float)

    latest_close = float(close_r.iloc[-1])
    is_ashare = market == "ashare"

    upper_wick_price_thr = 2.2 if is_ashare else 2.0
    long_wick_days = 0
    choppy_days = 0
    up_close_positions: list[float] = []
    today_shooting_star = False

    prev_closes = df["close"].astype(float).shift(1).tail(len(recent))

    for idx in range(len(recent)):
        o = float(open_r.iloc[idx])
        h = float(high_r.iloc[idx])
        l = float(low_r.iloc[idx])
        c = float(close_r.iloc[idx])
        pc = float(prev_closes.iloc[idx]) if pd.notna(prev_closes.iloc[idx]) else o
        rng = h - l
        if rng <= 0 or c <= 0:
            continue

        top_body = max(o, c)
        upper_wick = h - top_body
        upper_wick_ratio = upper_wick / rng
        upper_wick_price_pct = upper_wick / c * 100.0
        body_ratio = abs(c - o) / rng
        bar_amp_pct = rng / c * 100.0
        close_pos = (c - l) / rng

        if upper_wick_ratio >= 0.48 and upper_wick_price_pct >= upper_wick_price_thr:
            long_wick_days += 1
        if bar_amp_pct >= (8.5 if is_ashare else 8.0) and body_ratio < 0.25:
            choppy_days += 1
        if c > pc:
            up_close_positions.append(close_pos)

        if idx == len(recent) - 1:
            if (
                upper_wick_ratio >= 0.56
                and upper_wick_price_pct >= (2.6 if is_ashare else 2.4)
                and close_pos <= 0.44
            ):
                today_shooting_star = True

    avg_up_close_pos = (
        sum(up_close_positions) / len(up_close_positions) if up_close_positions else 0.55
    )

    # 上方历史套牢成交量占比（近 1 年排除近 20 日）
    overhead_supply_pct = 0.0
    if n > 30:
        lookback_df = df.iloc[max(0, n - 250) : n - 20]
        total_vol = float(lookback_df["volume"].astype(float).sum())
        if total_vol > 0:
            above_vol = float(
                lookback_df.loc[
                    lookback_df["close"].astype(float) > latest_close * 1.03, "volume"
                ]
                .astype(float)
                .sum()
            )
            overhead_supply_pct = round(above_vol / total_vol * 100.0, 1)

    ma20 = float(df["close"].astype(float).rolling(20).mean().iloc[-1]) if n >= 20 else latest_close
    ext_ma20_pct = round((latest_close - ma20) / ma20 * 100.0, 2) if ma20 > 0 else 0.0

    # 按策略定制乖离率与上方套牢容忍上限
    if strategy == "ep_htf":
        max_ext_ma20 = 55.0
        max_overhead = 45.0
    elif strategy == "weekly_breakout":
        max_ext_ma20 = 28.0
        max_overhead = 42.0
    elif strategy in ("pocket_pivot", "n_pullback"):
        max_ext_ma20 = 20.0 if is_ashare else 22.0
        max_overhead = 55.0
    else:
        max_ext_ma20 = 22.0 if is_ashare else 25.0
        max_overhead = 45.0

    score = 100.0
    if long_wick_days > 2:
        score -= (long_wick_days - 2) * 7.0
    if today_shooting_star:
        score -= 18.0
    if choppy_days > 1:
        score -= (choppy_days - 1) * 7.0
    if avg_up_close_pos < 0.55:
        score -= (0.55 - avg_up_close_pos) * 45.0
    if overhead_supply_pct > 15.0:
        score -= min(28.0, (overhead_supply_pct - 15.0) * 0.7)
    if ext_ma20_pct > max_ext_ma20 * 0.75:
        score -= min(18.0, (ext_ma20_pct - max_ext_ma20 * 0.75) * 1.2)

    score = round(max(0.0, min(100.0, score)), 1)

    flags: list[str] = []
    if long_wick_days >= 6:
        flags.append(f"长上影偏多({long_wick_days}天)")
    if today_shooting_star and strategy != "n_pullback":
        flags.append("当日避雷针")
    if choppy_days >= 5:
        flags.append(f"毛刺锯齿({choppy_days}天)")
    if overhead_supply_pct > max_overhead:
        flags.append(f"上方套牢重({overhead_supply_pct:.0f}%)")
    if ext_ma20_pct > max_ext_ma20:
        flags.append(f"偏离MA20过大(+{ext_ma20_pct:.1f}%)")
    if score < 52.0 and not flags:
        flags.append(f"画质偏低({score:.0f})")

    passed = len(flags) == 0 and score >= 52.0
    note = "画质干净" if passed and score >= 78 else ("画质良好" if passed else " / ".join(flags))

    return {
        "chart_quality_score": score,
        "long_wick_days": long_wick_days,
        "choppy_days": choppy_days,
        "overhead_supply_pct": overhead_supply_pct,
        "today_shooting_star": today_shooting_star,
        "passed": passed,
        "quality_note": note,
    }


def _extract_swing_contractions(df_win: pd.DataFrame, min_swing_pct: float = 3.0) -> list[float]:
    """用轻量级局部极值法提取窗口内依次出现的回撤幅度百分比序列（用于 VCP 逐级收缩判定）。"""
    highs = df_win["high"].astype(float).tolist()
    lows = df_win["low"].astype(float).tolist()
    n = len(highs)
    if n < 12:
        return []

    # 识别局部波峰（前后 2 根 K 线最高）与波谷（前后 2 根最低）
    pivots: list[tuple[int, str, float]] = []
    for i in range(2, n - 2):
        h = highs[i]
        l = lows[i]
        if h >= max(highs[i - 2 : i + 3]):
            pivots.append((i, "H", h))
        elif l <= min(lows[i - 2 : i + 3]):
            pivots.append((i, "L", l))

    # 合并相邻同类极值，保留更高波峰或更低波谷
    cleaned: list[tuple[int, str, float]] = []
    for idx, kind, val in pivots:
        if not cleaned:
            cleaned.append((idx, kind, val))
            continue
        last_idx, last_kind, last_val = cleaned[-1]
        if kind == last_kind:
            if (kind == "H" and val >= last_val) or (kind == "L" and val <= last_val):
                cleaned[-1] = (idx, kind, val)
        else:
            cleaned.append((idx, kind, val))

    contractions: list[float] = []
    for i in range(len(cleaned) - 1):
        _, k1, v1 = cleaned[i]
        _, k2, v2 = cleaned[i + 1]
        if k1 == "H" and k2 == "L" and v1 > 0:
            depth_pct = (v1 - v2) / v1 * 100.0
            if depth_pct >= min_swing_pct:
                contractions.append(round(depth_pct, 1))
    return contractions


def _safe_struct_stop(latest_close: float, raw_stop: float, max_loss_pct: float = 0.095) -> float:
    """将形态结构止损位限制在合理风控区间内（低于现价，且最大止损不超过 max_loss_pct）。"""
    floor_stop = latest_close * (1.0 - max_loss_pct)
    ceil_stop = latest_close * 0.985
    bounded = max(floor_stop, min(ceil_stop, raw_stop))
    return round(bounded, 2)


def evaluate_vcp(
    df: pd.DataFrame,
    market: str = "ashare",
    clean_chart_filter: bool = True,
) -> tuple[dict[str, Any] | None, str]:
    """策略 1：真·VCP（波动率逐级收缩 + 右侧地量紧绷，不锁死 MA5/MA10 缠绕）。"""
    work = _clean_ohlcv(df)
    if len(work) < 225:
        return None, "drop_kline_short"

    metrics = compute_common_metrics(work)
    close_s = work["close"].astype(float)
    high_s = work["high"].astype(float)
    low_s = work["low"].astype(float)
    vol_s = work["volume"].astype(float)
    latest_close = float(close_s.iloc[-1])

    sma50 = metrics["SMA50"]
    sma150 = metrics["SMA150"]
    sma200 = metrics["SMA200"]
    if None in (sma50, sma150, sma200):
        return None, "drop_kline_short"
    assert sma50 is not None and sma150 is not None and sma200 is not None

    # 1. Stage 2 大趋势底座（允许 MA5/MA10 在横盘蓄势中轻微缠绕或贴近 MA20）
    sma200_series = close_s.rolling(200).mean().dropna()
    sma150_series = close_s.rolling(150).mean().dropna()
    if len(sma200_series) < 21 or len(sma150_series) < 11:
        return None, "drop_kline_short"

    sma200_rising = float(sma200_series.iloc[-1]) > float(sma200_series.iloc[-21])
    sma150_steady = float(sma150_series.iloc[-1]) >= float(sma150_series.iloc[-11]) * 0.997

    pct_from_hi = metrics["pct_from_52w_high"]
    pct_above_lo = metrics["pct_above_52w_low"]
    perf_6m = metrics["perf_6m_pct"]
    if (
        latest_close < sma50 * 0.985
        or not (sma50 > sma150 > sma200)
        or not (sma200_rising and sma150_steady)
        or pct_above_lo is None
        or pct_above_lo < 25.0
        or pct_from_hi is None
        or pct_from_hi < -22.0
        or perf_6m is None
        or perf_6m <= 0.0
    ):
        return None, "drop_trend_base"

    # 2. 波动率逐级收缩校验（分段振幅收窄 + 局部回撤序列 + 右侧紧绷）
    is_ashare = market == "ashare"
    win = work.tail(75)
    seg_early = work.iloc[-65:-30]
    seg_mid = work.iloc[-30:-10]
    seg_right = work.iloc[-10:]

    def _range_depth(seg: pd.DataFrame) -> float:
        hi = float(seg["high"].astype(float).max())
        lo = float(seg["low"].astype(float).min())
        return (hi - lo) / hi * 100.0 if hi > 0 else 99.0

    r_early = _range_depth(seg_early)
    r_mid = _range_depth(seg_mid)
    r_right = _range_depth(seg_right)

    contractions = _extract_swing_contractions(win, min_swing_pct=3.0)
    zigzag_contracting = (
        len(contractions) >= 2
        and contractions[-1] < contractions[0] * 0.78
        and contractions[-1] <= (13.0 if is_ashare else 11.5)
    )

    atr_ratio = metrics["vol_contraction_ratio"]
    max_right_depth = 13.5 if is_ashare else 11.5
    segment_contracting = (
        r_right <= max_right_depth
        and r_right < r_early * 0.78
        and (r_right < r_mid * 0.92 or (atr_ratio is not None and atr_ratio <= 0.80))
    )

    if not (zigzag_contracting or segment_contracting):
        return None, "drop_vcp_contraction"

    # 3. 右侧紧绷区 + 地量 / 刚放量突破枢轴
    pivot_window = high_s.iloc[-16:-1]
    pivot_price = float(pivot_window.max())
    dist_pivot_pct = (latest_close - pivot_price) / pivot_price * 100.0 if pivot_price > 0 else -99.0

    close_spread_5d = (
        (float(close_s.tail(5).max()) - float(close_s.tail(5).min())) / latest_close * 100.0
    )
    prev_close_spread_5d = (
        (float(close_s.iloc[-6:-1].max()) - float(close_s.iloc[-6:-1].min())) / latest_close * 100.0
    )

    vol30 = float(vol_s.tail(30).mean())
    vol5_now = float(vol_s.tail(5).mean())
    vol5_prev = float(vol_s.iloc[-6:-1].mean())
    vol_dry_now = vol30 > 0 and (vol5_now / vol30) <= 0.88
    vol_dry_prev = vol30 > 0 and (vol5_prev / vol30) <= 0.92

    rel_vol = float(metrics["relative_volume_10d"] or 0.0)
    chg = float(metrics["change_pct"] or 0.0)

    max_tight_spread = 7.0 if is_ashare else 5.8
    is_breakout_today = (
        latest_close >= pivot_price * 0.992
        and chg > 0.5
        and rel_vol >= 1.30
        and (vol_dry_prev or prev_close_spread_5d <= max_tight_spread * 1.15)
    )
    is_tight_cheat = (
        close_spread_5d <= max_tight_spread
        and vol_dry_now
        and dist_pivot_pct >= -10.0
        and chg >= -3.5
    )

    if not (is_breakout_today or is_tight_cheat):
        return None, "drop_vcp_contraction"

    # 4. 画质过滤
    quality = evaluate_chart_quality(work, market=market, strategy="vcp")
    if clean_chart_filter and not quality["passed"]:
        return None, "drop_chart_quality"

    if is_breakout_today:
        pattern_tag = "VCP放量突破"
    elif dist_pivot_pct >= -4.5 and close_spread_5d <= (5.0 if is_ashare else 4.2) and (
        vol30 > 0 and vol5_now / vol30 <= 0.78
    ):
        pattern_tag = "VCP临界潜伏"
    else:
        pattern_tag = "VCP缩量收敛"

    # 计算形态综合评分（0-100）
    tight_bonus = max(0.0, (max_tight_spread - min(close_spread_5d, prev_close_spread_5d)) * 4.0)
    dry_ratio = (vol5_prev / vol30) if is_breakout_today and vol30 > 0 else (vol5_now / vol30 if vol30 > 0 else 1.0)
    dry_bonus = max(0.0, (1.0 - dry_ratio) * 35.0)
    pivot_bonus = max(0.0, 20.0 - abs(dist_pivot_pct) * 1.5)
    breakout_bonus = 12.0 if is_breakout_today else 4.0
    setup_score = round(
        min(
            100.0,
            25.0 + tight_bonus + dry_bonus + pivot_bonus + breakout_bonus + quality["chart_quality_score"] * 0.15,
        ),
        1,
    )

    raw_stop = float(low_s.tail(10).min()) * 0.99
    stop_struct = _safe_struct_stop(latest_close, raw_stop, max_loss_pct=0.085)

    seq_desc = (
        "→".join(f"-{c:.0f}%" for c in contractions[-3:])
        if len(contractions) >= 2
        else f"振幅{r_early:.0f}%→{r_mid:.0f}%→{r_right:.0f}%"
    )
    setup_detail = f"收缩{seq_desc} | 5日紧绷{min(close_spread_5d, prev_close_spread_5d):.1f}% | 枢轴{pivot_price:.2f}"

    result = {
        **metrics,
        "setup_score": setup_score,
        "chart_quality_score": quality["chart_quality_score"],
        "overhead_supply_pct": quality["overhead_supply_pct"],
        "pivot_price": round(pivot_price, 2),
        "stop_loss_struct": stop_struct,
        "setup_detail": setup_detail,
        "pattern_tag": pattern_tag,
    }
    return result, "kept"


def evaluate_pocket_pivot(
    df: pd.DataFrame,
    market: str = "ashare",
    clean_chart_filter: bool = True,
) -> tuple[dict[str, Any] | None, str]:
    """策略 2：口袋支点（Pocket Pivot）+ 均线粘合发散。"""
    work = _clean_ohlcv(df)
    if len(work) < 205:
        return None, "drop_kline_short"

    metrics = compute_common_metrics(work)
    close_s = work["close"].astype(float)
    open_s = work["open"].astype(float)
    high_s = work["high"].astype(float)
    low_s = work["low"].astype(float)
    vol_s = work["volume"].astype(float)

    latest_close = float(close_s.iloc[-1])
    latest_open = float(open_s.iloc[-1])
    latest_high = float(high_s.iloc[-1])
    latest_low = float(low_s.iloc[-1])
    latest_vol = float(vol_s.iloc[-1])
    prev_close = float(close_s.iloc[-2])

    sma10 = metrics["SMA10"]
    sma20 = metrics["SMA20"]
    sma50 = metrics["SMA50"]
    sma200 = metrics["SMA200"]
    if None in (sma10, sma20, sma50, sma200):
        return None, "drop_kline_short"
    assert sma10 is not None and sma20 is not None and sma50 is not None and sma200 is not None

    # 1. 大势底座：站在 50 日与 200 日线上方（不要求均线已拉得很开，抓刚起爆的平台）
    sma50_series = close_s.rolling(50).mean().dropna()
    sma50_not_falling = len(sma50_series) >= 11 and float(sma50_series.iloc[-1]) >= float(sma50_series.iloc[-11]) * 0.985
    if not (latest_close > sma50 and latest_close > sma200 and sma50_not_falling):
        return None, "drop_trend_base"

    # 2. 今日阳线质量（拒绝追极端大暴涨和冲高回落假阳）
    is_ashare = market == "ashare"
    chg = float(metrics["change_pct"] or 0.0)
    rng = latest_high - latest_low
    close_pos = (latest_close - latest_low) / rng if rng > 0 else 0.5
    max_chg = 12.0 if is_ashare else 15.0
    if chg < 1.0 or chg > max_chg or latest_close < latest_open * 0.995 or close_pos < 0.50:
        return None, "drop_pocket_vol"

    # 3. 口袋支点核心量能规则：今日量 > 过去 10 个交易日所有下跌日的最大成交量
    prev10_close = close_s.iloc[-11:-1].tolist()
    prev10_prev = close_s.iloc[-12:-2].tolist()
    prev10_vol = vol_s.iloc[-11:-1].tolist()

    down_vols = [
        v for c_cur, c_pre, v in zip(prev10_close, prev10_prev, prev10_vol) if c_cur < c_pre
    ]
    vol20_avg = float(vol_s.tail(20).mean())
    if vol20_avg <= 0:
        return None, "drop_pocket_vol"

    if down_vols:
        max_down_vol = max(down_vols)
        if max_down_vol <= 0 or latest_vol <= max_down_vol:
            return None, "drop_pocket_vol"
        pocket_ratio = latest_vol / max_down_vol
    else:
        # 若近 10 日连涨无阴线，则要求今日明显放量
        if latest_vol < vol20_avg * 1.35:
            return None, "drop_pocket_vol"
        pocket_ratio = latest_vol / vol20_avg

    if latest_vol < vol20_avg * 1.10:
        return None, "drop_pocket_vol"

    # 4. 贴近均线起爆 + 均线粘合度检测（避免高位追涨）
    dist_ma10 = float(metrics["dist_sma10_pct"] or 99.0)
    dist_ma20 = float(metrics["dist_ma20_pct"] or 99.0)
    if dist_ma10 > 6.8 or dist_ma20 > 9.8:
        return None, "drop_pocket_vol"

    near_ma = any(
        (latest_low <= ma * 1.032 and latest_close >= ma * 0.992)
        or (prev_close <= ma * 1.035 and latest_close >= ma)
        for ma in (sma10, sma20, sma50)
    )

    ma5_prev = float(close_s.rolling(5).mean().iloc[-2])
    ma10_prev = float(close_s.rolling(10).mean().iloc[-2])
    ma20_prev = float(close_s.rolling(20).mean().iloc[-2])
    ma30_prev = float(close_s.rolling(30).mean().iloc[-2])
    ma_bundle = [ma5_prev, ma10_prev, ma20_prev, ma30_prev]
    ma_squeeze_pct = (max(ma_bundle) - min(ma_bundle)) / prev_close * 100.0 if prev_close > 0 else 99.0
    is_squeezed = ma_squeeze_pct <= (5.2 if is_ashare else 4.6)

    box_high_40d = float(high_s.iloc[-41:-1].max())
    in_base_launch = latest_close <= box_high_40d * 1.05 and latest_close >= box_high_40d * 0.84

    if not (near_ma or is_squeezed):
        return None, "drop_pocket_vol"

    # 5. 画质过滤
    quality = evaluate_chart_quality(work, market=market, strategy="pocket_pivot")
    if clean_chart_filter and not quality["passed"]:
        return None, "drop_chart_quality"

    if is_squeezed:
        pattern_tag = "均线粘合口袋支点"
    elif in_base_launch and latest_close < box_high_40d * 1.005:
        pattern_tag = "平台内部口袋支点"
    else:
        pattern_tag = "回踩均线口袋支点"

    squeeze_bonus = max(0.0, (8.0 - ma_squeeze_pct) * 3.5)
    vol_bonus = min(25.0, (pocket_ratio - 1.0) * 18.0 + (latest_vol / vol20_avg - 1.0) * 8.0)
    tight_entry_bonus = max(0.0, (7.0 - max(0.0, dist_ma10)) * 2.5)
    setup_score = round(
        min(100.0, 32.0 + squeeze_bonus + vol_bonus + tight_entry_bonus + quality["chart_quality_score"] * 0.15),
        1,
    )

    raw_stop = min(latest_low, min(sma10, sma20)) * 0.99
    stop_struct = _safe_struct_stop(latest_close, raw_stop, max_loss_pct=0.075)
    setup_detail = (
        f"量超10日最大阴量{pocket_ratio:.2f}x | 均线粘合{ma_squeeze_pct:.1f}% | 40日箱顶{box_high_40d:.2f}"
    )

    result = {
        **metrics,
        "setup_score": setup_score,
        "chart_quality_score": quality["chart_quality_score"],
        "overhead_supply_pct": quality["overhead_supply_pct"],
        "pivot_price": round(box_high_40d, 2),
        "stop_loss_struct": stop_struct,
        "setup_detail": setup_detail,
        "pattern_tag": pattern_tag,
    }
    return result, "kept"


def evaluate_n_pullback(
    df: pd.DataFrame,
    market: str = "ashare",
    clean_chart_filter: bool = True,
) -> tuple[dict[str, Any] | None, str]:
    """策略 3：突破—缩量回踩—反包（N字二波 / 阳后双阴，A股极强）。"""
    work = _clean_ohlcv(df)
    if len(work) < 120:
        return None, "drop_kline_short"

    metrics = compute_common_metrics(work)
    close_s = work["close"].astype(float)
    open_s = work["open"].astype(float)
    high_s = work["high"].astype(float)
    low_s = work["low"].astype(float)
    vol_s = work["volume"].astype(float)
    n = len(work)

    latest_close = float(close_s.iloc[-1])
    latest_open = float(open_s.iloc[-1])
    latest_high = float(high_s.iloc[-1])
    latest_low = float(low_s.iloc[-1])
    latest_vol = float(vol_s.iloc[-1])
    prev_close = float(close_s.iloc[-2])
    prev_high = float(high_s.iloc[-2])

    sma10 = metrics["SMA10"]
    sma20 = metrics["SMA20"]
    sma50 = metrics["SMA50"]
    sma200 = metrics["SMA200"]
    if None in (sma10, sma20, sma50):
        return None, "drop_kline_short"
    assert sma10 is not None and sma20 is not None and sma50 is not None

    # 1. 中短期上升通道
    ma20_series = close_s.rolling(20).mean().dropna()
    ma20_rising = len(ma20_series) >= 10 and float(ma20_series.iloc[-1]) > float(ma20_series.iloc[-10])
    above_long = sma200 is None or (latest_close > sma200 and sma50 >= sma200 * 0.96)
    if not (latest_close > sma50 and ma20_rising and above_long):
        return None, "drop_trend_base"

    # 2. 在过去 2~7 个交易日内寻找标志性放量启动大阳线 / 涨停立柱日
    is_ashare = market == "ashare"
    min_pillar_chg = 4.5 if is_ashare else 4.0
    best_pillar: dict[str, Any] | None = None
    found_any_pillar = False

    for offset in range(2, 8):
        p_idx = n - 1 - offset
        if p_idx < 21:
            continue
        p_open = float(open_s.iloc[p_idx])
        p_close = float(close_s.iloc[p_idx])
        p_high = float(high_s.iloc[p_idx])
        p_low = float(low_s.iloc[p_idx])
        p_vol = float(vol_s.iloc[p_idx])
        p_prev_close = float(close_s.iloc[p_idx - 1])
        if p_prev_close <= 0 or p_vol <= 0:
            continue

        p_chg = (p_close - p_prev_close) / p_prev_close * 100.0
        p_rng = p_high - p_low
        p_close_pos = (p_close - p_low) / p_rng if p_rng > 0 else 0.5
        pre10_vol = float(vol_s.iloc[p_idx - 10 : p_idx].mean())
        p_vol_mult = p_vol / pre10_vol if pre10_vol > 0 else 0.0
        prior_20_high = float(close_s.iloc[p_idx - 20 : p_idx].max())

        is_pillar = (
            p_chg >= min_pillar_chg
            and p_close > p_open
            and p_close_pos >= 0.58
            and p_vol_mult >= 1.45
            and p_close >= prior_20_high * 0.985
        )
        if not is_pillar:
            continue
        found_any_pillar = True

        # 校验立柱日之后的回踩洗盘段（缩量 + 不破立柱底 + 温和回撤）
        pb_slice = work.iloc[p_idx + 1 :]
        pb_vols = pb_slice["volume"].astype(float)
        pb_closes = pb_slice["close"].astype(float)
        pb_lows = pb_slice["low"].astype(float)

        # 若今日是反包确认日，缩量主要看立柱日到昨日；若今日仍在缩量低吸，含今日
        is_reversal_today = (
            latest_close > latest_open
            and latest_close > prev_close
            and (latest_close >= prev_high * 0.995 or float(metrics["change_pct"] or 0.0) >= 1.5)
        )
        dry_vols = pb_vols.iloc[:-1] if (is_reversal_today and len(pb_vols) >= 2) else pb_vols
        dry_avg_ratio = float(dry_vols.mean()) / p_vol
        dry_min_ratio = float(dry_vols.min()) / p_vol

        post_peak = float(high_s.iloc[p_idx:].max())
        drawdown_from_peak = (latest_close - post_peak) / post_peak * 100.0 if post_peak > 0 else -99.0
        held_pillar_base = (
            float(pb_closes.min()) >= p_open * 0.985
            and float(pb_lows.min()) >= p_low * 0.985
            and latest_close >= sma20 * 0.98
        )

        max_dd = -13.0 if is_ashare else -11.0
        if not (
            dry_avg_ratio <= 0.68
            and dry_min_ratio <= 0.58
            and held_pillar_base
            and max_dd <= drawdown_from_peak <= -1.0
        ):
            continue

        # 今日买点状态：反包启动 OR 缩量贴线低吸
        near_support = (
            abs((latest_close - sma10) / sma10 * 100.0) <= 4.0
            or abs((latest_close - sma20) / sma20 * 100.0) <= 4.5
            or latest_low <= sma10 * 1.015
        )
        is_dry_dip_today = (
            latest_vol <= p_vol * 0.58
            and float(metrics["change_pct"] or 0.0) >= -3.0
            and float(metrics["change_pct"] or 0.0) <= 3.5
            and near_support
        )
        if not (is_reversal_today or is_dry_dip_today):
            continue

        cand = {
            "offset": offset,
            "p_chg": p_chg,
            "p_vol_mult": p_vol_mult,
            "p_low": p_low,
            "p_high": p_high,
            "post_peak": post_peak,
            "dry_avg_ratio": dry_avg_ratio,
            "dry_min_ratio": dry_min_ratio,
            "drawdown": drawdown_from_peak,
            "is_reversal": is_reversal_today,
            "pb_min_low": float(pb_lows.min()),
        }
        if best_pillar is None or (cand["p_chg"] + (1.0 - cand["dry_min_ratio"]) * 20.0) > (
            best_pillar["p_chg"] + (1.0 - best_pillar["dry_min_ratio"]) * 20.0
        ):
            best_pillar = cand

    if best_pillar is None:
        return None, "drop_n_pullback" if found_any_pillar else "drop_n_pillar"

    # 3. 画质过滤
    quality = evaluate_chart_quality(work, market=market, strategy="n_pullback")
    if clean_chart_filter and not quality["passed"]:
        return None, "drop_chart_quality"

    if is_ashare and best_pillar["p_chg"] >= 9.5:
        pattern_tag = "涨停后N字回踩"
    elif best_pillar["is_reversal"]:
        pattern_tag = "N字反包启动"
    else:
        pattern_tag = "缩量回踩低吸"

    pillar_bonus = min(22.0, best_pillar["p_chg"] * 2.0)
    dry_bonus = max(0.0, (0.70 - best_pillar["dry_min_ratio"]) * 55.0)
    rev_bonus = 12.0 if best_pillar["is_reversal"] else 6.0
    setup_score = round(
        min(100.0, 30.0 + pillar_bonus + dry_bonus + rev_bonus + quality["chart_quality_score"] * 0.15),
        1,
    )

    raw_stop = min(best_pillar["p_low"], best_pillar["pb_min_low"]) * 0.99
    stop_struct = _safe_struct_stop(latest_close, raw_stop, max_loss_pct=0.085)
    setup_detail = (
        f"{best_pillar['offset']}日前阳柱+{best_pillar['p_chg']:.1f}%({best_pillar['p_vol_mult']:.1f}x量) | "
        f"缩量至{best_pillar['dry_min_ratio'] * 100:.0f}% | 回撤{best_pillar['drawdown']:.1f}%"
    )

    result = {
        **metrics,
        "setup_score": setup_score,
        "chart_quality_score": quality["chart_quality_score"],
        "overhead_supply_pct": quality["overhead_supply_pct"],
        "pivot_price": round(best_pillar["post_peak"], 2),
        "stop_loss_struct": stop_struct,
        "setup_detail": setup_detail,
        "pattern_tag": pattern_tag,
    }
    return result, "kept"


def evaluate_ep_htf(
    df: pd.DataFrame,
    market: str = "ashare",
    clean_chart_filter: bool = True,
) -> tuple[dict[str, Any] | None, str]:
    """策略 4：EP（标志性放量跳空突破）+ 高位紧绷旗形（HTF / 缺口不补）。"""
    work = _clean_ohlcv(df)
    if len(work) < 120:
        return None, "drop_kline_short"

    metrics = compute_common_metrics(work)
    close_s = work["close"].astype(float)
    open_s = work["open"].astype(float)
    high_s = work["high"].astype(float)
    low_s = work["low"].astype(float)
    vol_s = work["volume"].astype(float)
    n = len(work)

    latest_close = float(close_s.iloc[-1])
    latest_open = float(open_s.iloc[-1])
    latest_high = float(high_s.iloc[-1])
    latest_low = float(low_s.iloc[-1])
    latest_vol = float(vol_s.iloc[-1])
    prev_close = float(close_s.iloc[-2])

    sma10 = metrics["SMA10"]
    sma50 = metrics["SMA50"]
    if sma10 is None or sma50 is None or latest_close < sma50:
        return None, "drop_trend_base"

    is_ashare = market == "ashare"
    vol20_prev = float(vol_s.iloc[-21:-1].mean())
    if vol20_prev <= 0:
        return None, "drop_ep_signal"

    # Phase A: 当日新鲜 EP 放量跳空
    gap_pct_today = (latest_open - prev_close) / prev_close * 100.0 if prev_close > 0 else 0.0
    chg_today = float(metrics["change_pct"] or 0.0)
    vol_mult_today = latest_vol / vol20_prev
    rng_today = latest_high - latest_low
    close_pos_today = (latest_close - latest_low) / rng_today if rng_today > 0 else 1.0
    prior_40_high = float(high_s.iloc[-41:-1].max())
    prior_20_gain = (prev_close - float(close_s.iloc[-22])) / float(close_s.iloc[-22]) * 100.0 if float(close_s.iloc[-22]) > 0 else 0.0

    is_one_word = is_ashare and rng_today <= 1e-6 and chg_today >= 9.5
    is_fresh_ep = (
        not is_one_word
        and (
            (gap_pct_today >= (4.0 if is_ashare else 5.5) and chg_today >= (6.5 if is_ashare else 7.5))
            or (gap_pct_today >= 2.5 and chg_today >= (8.5 if is_ashare else 10.0))
        )
        and vol_mult_today >= (2.1 if is_ashare else 2.4)
        and latest_close >= latest_open * 0.985
        and close_pos_today >= 0.55
        and latest_close >= prior_40_high * 0.975
        and prior_20_gain <= 35.0
    )

    matched_mode: str | None = None
    pivot_price = latest_high
    raw_stop = latest_low * 0.99
    setup_detail = ""
    setup_bonus = 0.0

    if is_fresh_ep:
        matched_mode = "EP放量跳空"
        pivot_price = latest_high
        raw_stop = latest_low * 0.99
        setup_bonus = min(38.0, gap_pct_today * 2.5 + vol_mult_today * 5.0)
        setup_detail = f"当日跳空+{gap_pct_today:.1f}% | 涨幅+{chg_today:.1f}% | 天量{vol_mult_today:.1f}x"
    else:
        # Phase B: 3~12 个交易日前出现 EP 跳空或旗杆暴涨，随后缩量高位横盘且缺口不补
        best_htf: dict[str, Any] | None = None
        for offset in range(3, 13):
            e_idx = n - 1 - offset
            if e_idx < 25:
                continue
            e_open = float(open_s.iloc[e_idx])
            e_close = float(close_s.iloc[e_idx])
            e_low = float(low_s.iloc[e_idx])
            e_vol = float(vol_s.iloc[e_idx])
            e_prev = float(close_s.iloc[e_idx - 1])
            if e_prev <= 0 or e_vol <= 0:
                continue

            e_gap = (e_open - e_prev) / e_prev * 100.0
            e_chg = (e_close - e_prev) / e_prev * 100.0
            e_pre20_vol = float(vol_s.iloc[e_idx - 20 : e_idx].mean())
            e_vol_mult = e_vol / e_pre20_vol if e_pre20_vol > 0 else 0.0

            # 方式 1：单日 EP 跳空放量
            is_ep_bar = (
                e_gap >= (3.2 if is_ashare else 4.5)
                and e_chg >= (5.5 if is_ashare else 6.5)
                and e_vol_mult >= 1.9
            )
            # 方式 2：旗杆段急涨（10 日内涨 >= 22%/25%）
            pole_base = float(low_s.iloc[max(0, e_idx - 10) : e_idx + 1].min())
            pole_gain = (e_close - pole_base) / pole_base * 100.0 if pole_base > 0 else 0.0
            is_htf_pole = pole_gain >= (22.0 if is_ashare else 25.0) and e_vol_mult >= 1.5

            if not (is_ep_bar or is_htf_pole):
                continue

            flag_slice = work.iloc[e_idx + 1 :]
            flag_low = float(flag_slice["low"].astype(float).min())
            flag_high = float(flag_slice["high"].astype(float).max())
            flag_peak = max(float(high_s.iloc[e_idx]), flag_high)
            flag_dd = (flag_low - flag_peak) / flag_peak * 100.0 if flag_peak > 0 else -99.0
            flag_vol_avg = float(flag_slice["volume"].astype(float).tail(min(5, len(flag_slice))).mean())
            vol_dry_ratio = flag_vol_avg / e_vol

            gap_held = (not is_ep_bar) or (flag_low >= e_prev * 1.005 and flag_low >= e_open * 0.965)
            max_flag_dd = -13.5 if is_ashare else -12.0

            if (
                gap_held
                and flag_dd >= max_flag_dd
                and vol_dry_ratio <= 0.72
                and latest_close >= sma10 * 0.97
                and chg_today >= -3.5
            ):
                cand = {
                    "offset": offset,
                    "is_ep_bar": is_ep_bar,
                    "e_gap": e_gap,
                    "e_chg": e_chg,
                    "pole_gain": pole_gain,
                    "flag_dd": flag_dd,
                    "flag_low": flag_low,
                    "flag_peak": flag_peak,
                    "vol_dry_ratio": vol_dry_ratio,
                }
                if best_htf is None or (cand["is_ep_bar"] and not best_htf["is_ep_bar"]) or (
                    cand["vol_dry_ratio"] < best_htf["vol_dry_ratio"]
                ):
                    best_htf = cand

        if best_htf is None:
            return None, "drop_ep_signal"

        matched_mode = "EP缺口不补HTF" if best_htf["is_ep_bar"] else "高位紧绷旗形"
        pivot_price = best_htf["flag_peak"]
        raw_stop = best_htf["flag_low"] * 0.99
        setup_bonus = min(
            38.0,
            max(0.0, (0.75 - best_htf["vol_dry_ratio"]) * 40.0)
            + max(0.0, (14.0 + best_htf["flag_dd"]) * 1.8),
        )
        if best_htf["is_ep_bar"]:
            setup_detail = (
                f"{best_htf['offset']}日前EP跳空+{best_htf['e_gap']:.1f}% | "
                f"缺口未补回撤{best_htf['flag_dd']:.1f}% | 缩量至{best_htf['vol_dry_ratio'] * 100:.0f}%"
            )
        else:
            setup_detail = (
                f"旗杆+{best_htf['pole_gain']:.0f}%后{best_htf['offset']}日紧绷横盘 | "
                f"回撤{best_htf['flag_dd']:.1f}% | 缩量至{best_htf['vol_dry_ratio'] * 100:.0f}%"
            )

    quality = evaluate_chart_quality(work, market=market, strategy="ep_htf")
    if clean_chart_filter and not quality["passed"]:
        return None, "drop_chart_quality"

    setup_score = round(
        min(100.0, 38.0 + setup_bonus + quality["chart_quality_score"] * 0.18),
        1,
    )
    stop_struct = _safe_struct_stop(latest_close, raw_stop, max_loss_pct=0.09)

    result = {
        **metrics,
        "setup_score": setup_score,
        "chart_quality_score": quality["chart_quality_score"],
        "overhead_supply_pct": quality["overhead_supply_pct"],
        "pivot_price": round(pivot_price, 2),
        "stop_loss_struct": stop_struct,
        "setup_detail": setup_detail,
        "pattern_tag": matched_mode,
    }
    return result, "kept"


def evaluate_weekly_breakout(
    df: pd.DataFrame,
    market: str = "ashare",
    clean_chart_filter: bool = True,
) -> tuple[dict[str, Any] | None, str]:
    """策略 5：周线大底突破（Stage 1 长期箱体 -> Stage 2 放量破左峰）。"""
    work = _clean_ohlcv(df)
    if len(work) < 220:
        return None, "drop_kline_short"

    wdf = resample_to_weekly(work)
    if len(wdf) < 42:
        return None, "drop_kline_short"

    metrics = compute_common_metrics(work)
    w_close = wdf["close"].astype(float)
    w_high = wdf["high"].astype(float)
    w_low = wdf["low"].astype(float)
    w_vol = wdf["volume"].astype(float)
    w_days = wdf["bar_days"].astype(int)

    wn = len(wdf)
    cur_w_close = float(w_close.iloc[-1])
    wma30_s = w_close.rolling(30).mean().dropna()
    if len(wma30_s) < 10:
        return None, "drop_kline_short"

    wma30_now = float(wma30_s.iloc[-1])
    wma30_4w = float(wma30_s.iloc[-5])
    wma30_10w = float(wma30_s.iloc[-min(11, len(wma30_s))])

    # 1. 30 周均线走平转多 + 股价站稳 30 周线且未过度透支
    if not (
        cur_w_close > wma30_now
        and cur_w_close <= wma30_now * 1.38
        and wma30_now >= wma30_4w * 1.001
        and wma30_now >= wma30_10w * 0.965
    ):
        return None, "drop_trend_base"

    # 2. 识别过去 26~52 周的大箱体底座（排除已暴涨翻倍的老趋势股，聚焦 Stage 1->2 源头）
    base_len = min(52, wn - 2)
    if base_len < 24:
        return None, "drop_kline_short"
    base_slice = wdf.iloc[wn - 2 - base_len : wn - 2]
    base_high = float(base_slice["high"].astype(float).max())
    base_low = float(base_slice["low"].astype(float).min())
    base_close_ceil = float(base_slice["close"].astype(float).max())
    if base_high <= 0 or base_low <= 0:
        return None, "drop_weekly_base"

    base_depth_pct = (base_high - base_low) / base_high * 100.0
    # 长期箱体深度一般在 15%~52%（太深说明是深熊腰斩，太窄或前期早已翻倍也不符）
    if base_depth_pct > 52.0 or base_depth_pct < 10.0:
        return None, "drop_weekly_base"

    # 突破阻力位以过去 26~52 周周线收盘/上沿锚定
    box_resistance = max(base_close_ceil, base_high * 0.97)
    dist_box_pct = (cur_w_close - box_resistance) / box_resistance * 100.0

    # 必须是新鲜突破或临门一脚（-2.5% ~ +16%），且 4 周前仍在箱体内部
    prev_4w_close = float(w_close.iloc[-5])
    if not (-2.5 <= dist_box_pct <= 16.0 and prev_4w_close <= box_resistance * 1.015):
        return None, "drop_weekly_breakout"

    # 3. 周线放量确认（对本周未满 5 个交易日的周成交量按交易日比例折算，防止周一周二误杀）
    cur_days = max(1, min(5, int(w_days.iloc[-1])))
    est_cur_w_vol = float(w_vol.iloc[-1]) * (5.0 / cur_days)
    prev_w_vol = float(w_vol.iloc[-2])
    avg_10w_vol = float(w_vol.iloc[-12:-2].mean()) if wn >= 12 else float(w_vol.iloc[:-2].mean())
    if avg_10w_vol <= 0:
        return None, "drop_weekly_breakout"

    w_vol_ratio_cur = est_cur_w_vol / avg_10w_vol
    w_vol_ratio_prev = prev_w_vol / avg_10w_vol
    peak_w_vol_ratio = max(w_vol_ratio_cur, w_vol_ratio_prev)
    if peak_w_vol_ratio < 1.25:
        return None, "drop_weekly_breakout"

    # 4. 画质过滤
    quality = evaluate_chart_quality(work, market=market, strategy="weekly_breakout")
    if clean_chart_filter and not quality["passed"]:
        return None, "drop_chart_quality"

    prev_w_close = float(w_close.iloc[-2])
    if dist_box_pct < 0.0:
        pattern_tag = "周线大箱体临破"
    elif prev_w_close >= box_resistance * 0.995 and dist_box_pct <= 6.0:
        pattern_tag = "周线突破回踩确认"
    else:
        pattern_tag = "周线放量破大底"

    vol_bonus = min(28.0, (peak_w_vol_ratio - 1.0) * 18.0)
    fresh_bonus = max(0.0, 20.0 - abs(dist_box_pct - 3.0) * 1.5)
    base_bonus = min(14.0, base_len / 52.0 * 14.0)
    setup_score = round(
        min(100.0, 26.0 + vol_bonus + fresh_bonus + base_bonus + quality["chart_quality_score"] * 0.15),
        1,
    )

    latest_close = float(metrics["close"])
    raw_stop = max(wma30_now * 0.97, min(float(w_low.iloc[-1]), float(w_low.iloc[-2])) * 0.985)
    stop_struct = _safe_struct_stop(latest_close, raw_stop, max_loss_pct=0.095)

    setup_detail = (
        f"{base_len}周大箱体(深{base_depth_pct:.0f}%) | 30周线{wma30_now:.2f}拐头 | "
        f"周量{peak_w_vol_ratio:.1f}x | 箱顶{box_resistance:.2f}"
    )

    result = {
        **metrics,
        "setup_score": setup_score,
        "chart_quality_score": quality["chart_quality_score"],
        "overhead_supply_pct": quality["overhead_supply_pct"],
        "pivot_price": round(box_resistance, 2),
        "stop_loss_struct": stop_struct,
        "setup_detail": setup_detail,
        "pattern_tag": pattern_tag,
    }
    return result, "kept"


def evaluate_chart_strategy(
    strategy: str,
    df: pd.DataFrame,
    market: str = "ashare",
    clean_chart_filter: bool = True,
) -> tuple[dict[str, Any] | None, str]:
    """统一分发 5 套纯图像形态策略。"""
    if strategy == "vcp":
        return evaluate_vcp(df, market=market, clean_chart_filter=clean_chart_filter)
    if strategy == "pocket_pivot":
        return evaluate_pocket_pivot(df, market=market, clean_chart_filter=clean_chart_filter)
    if strategy == "n_pullback":
        return evaluate_n_pullback(df, market=market, clean_chart_filter=clean_chart_filter)
    if strategy == "ep_htf":
        return evaluate_ep_htf(df, market=market, clean_chart_filter=clean_chart_filter)
    if strategy == "weekly_breakout":
        return evaluate_weekly_breakout(df, market=market, clean_chart_filter=clean_chart_filter)
    raise ValueError(f"不支持的图像策略：{strategy}")
