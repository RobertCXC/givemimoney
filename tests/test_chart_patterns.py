"""Unit & integration tests for all 5 pure-chart strategies, chart quality filter, and weekly K-line API."""

from __future__ import annotations

import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

import ashare_screener
import livermore_sync
from backend.main import create_app
from backend.schemas import AShareRunParams, USRunParams
from backend.services.screener_service import (
    execute_ashare_batch_screening,
    execute_us_batch_screening,
)
from chart_patterns import (
    ALL_STRATEGIES,
    CHART_STRATEGIES,
    evaluate_chart_quality,
    evaluate_ep_htf,
    evaluate_n_pullback,
    evaluate_pocket_pivot,
    evaluate_vcp,
    evaluate_weekly_breakout,
    resample_to_weekly,
)


PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _df_from_ohlcv(
    opens: list[float],
    highs: list[float],
    lows: list[float],
    closes: list[float],
    volumes: list[float],
    start: str = "2024-06-03",
) -> pd.DataFrame:
    n = len(closes)
    dates = pd.date_range(start, periods=n, freq="B").strftime("%Y-%m-%d").tolist()
    amounts = [c * v * 100.0 for c, v in zip(closes, volumes)]
    return pd.DataFrame(
        {
            "date": dates,
            "open": opens,
            "high": highs,
            "low": lows,
            "close": closes,
            "volume": volumes,
            "amount": amounts,
        }
    )


def _make_vcp_df(breakout_today: bool = False) -> pd.DataFrame:
    """Construct a textbook Stage 2 VCP: rising trend + progressive contractions (-18% -> -8% -> -2.5%) + dry volume."""
    n = 260
    closes = [10.0] * n
    # Days 0..194: clean Stage 2 uptrend 10 -> 30
    for i in range(195):
        closes[i] = 10.0 + i * (20.0 / 194.0)

    # Days 195..229 (early base, 35d): pullback -18% (30 -> 24.6 -> 29.8)
    for j in range(18):
        closes[195 + j] = 30.0 - (5.4 * j / 17.0)
    for j in range(17):
        closes[213 + j] = 24.6 + (5.2 * (j + 1) / 17.0)

    # Days 230..249 (mid base, 20d): tighter pullback -8% (29.8 -> 27.4 -> 29.5)
    for j in range(10):
        closes[230 + j] = 29.8 - (2.4 * j / 9.0)
    for j in range(10):
        closes[240 + j] = 27.4 + (2.1 * (j + 1) / 10.0)

    # Days 250..259 (right tight base, 10d): ultra tight 29.1..29.6
    tight = [29.4, 29.2, 29.3, 29.5, 29.3, 29.4, 29.35, 29.45, 29.4, 29.5]
    for j, val in enumerate(tight):
        closes[250 + j] = val

    opens = [c * 0.996 for c in closes]
    highs = [c * 1.008 for c in closes]
    lows = [c * 0.992 for c in closes]
    volumes = [200_000.0] * 250 + [110_000.0] * 5 + [85_000.0] * 5

    if breakout_today:
        closes[-1] = 30.4
        opens[-1] = 29.55
        highs[-1] = 30.55
        lows[-1] = 29.5
        volumes[-1] = 320_000.0

    return _df_from_ohlcv(opens, highs, lows, closes, volumes)


def _make_pocket_pivot_df(valid_volume: bool = True) -> pd.DataFrame:
    """Construct a textbook MA-squeezed Pocket Pivot above SMA200."""
    n = 230
    closes = [12.0 + i * 0.05 for i in range(190)]
    # 39 days tight flat consolidation around 21.5 so MA5/10/20/30 squeeze tightly
    for k in range(39):
        closes.append(21.5 + (0.22 if k % 2 == 0 else -0.18))
    # Final day: clean bullish ignition
    closes.append(22.25)

    opens = [c * 0.997 for c in closes]
    highs = [c * 1.009 for c in closes]
    lows = [c * 0.991 for c in closes]
    volumes = [120_000.0] * n
    # Make down days in [-11:-1] have max vol 150_000
    for idx in range(n - 11, n - 1):
        if closes[idx] < closes[idx - 1]:
            volumes[idx] = 150_000.0

    opens[-1] = 21.55
    lows[-1] = 21.48
    highs[-1] = 22.35
    volumes[-1] = 240_000.0 if valid_volume else 110_000.0
    return _df_from_ohlcv(opens, highs, lows, closes, volumes)


def _make_n_pullback_df(
    market: str = "ashare",
    reversal_today: bool = True,
    break_pillar: bool = False,
) -> pd.DataFrame:
    """Construct a breakout pillar 4 days ago + dry pullback + reversal/low-suck today."""
    n = 220
    closes = [10.0 + i * 0.04 for i in range(n - 5)]  # reaches ~18.56
    base = closes[-1]
    p_open = base * 1.005
    p_close = base * (1.10 if market == "ashare" else 1.065)

    closes.append(p_close)  # pillar day (offset=4)
    if break_pillar:
        # Breaks below pillar open (~18.65 -> 17.95) while still above SMA50 (~17.6)
        closes.extend([p_open * 0.99, p_open * 0.965, p_open * 0.97, p_open * 0.975])
    else:
        pb1 = p_close * 0.985
        pb2 = p_close * 0.968
        pb3 = p_close * 0.962
        today = p_close * (0.988 if reversal_today else 0.965)
        closes.extend([pb1, pb2, pb3, today])

    opens = [c * 0.996 for c in closes]
    highs = [c * 1.008 for c in closes]
    lows = [c * 0.992 for c in closes]
    volumes = [120_000.0] * n

    p_idx = n - 5
    opens[p_idx] = p_open
    lows[p_idx] = p_open * 0.998
    highs[p_idx] = p_close * 1.002
    volumes[p_idx] = 360_000.0  # 3x pillar volume

    # Dry pullback volumes (< 40% of pillar volume)
    volumes[p_idx + 1] = 150_000.0
    volumes[p_idx + 2] = 110_000.0
    volumes[p_idx + 3] = 95_000.0
    if reversal_today:
        opens[-1] = closes[-2] * 0.998
        lows[-1] = closes[-2] * 0.995
        highs[-1] = closes[-1] * 1.004
        volumes[-1] = 180_000.0
    else:
        opens[-1] = closes[-1] * 1.002
        lows[-1] = closes[-1] * 0.992
        highs[-1] = closes[-1] * 1.008
        volumes[-1] = 90_000.0

    return _df_from_ohlcv(opens, highs, lows, closes, volumes)


def _make_ep_htf_df(mode: str = "fresh_ep") -> pd.DataFrame:
    """Construct either a fresh EP gap+volume surge or a 6-day post-EP unfilled tight flag."""
    n = 160
    closes = [18.0 + (0.01 * i) for i in range(n)]
    opens = [c * 0.997 for c in closes]
    highs = [c * 1.008 for c in closes]
    lows = [c * 0.992 for c in closes]
    volumes = [100_000.0] * n

    if mode == "fresh_ep":
        prev = closes[-2]
        opens[-1] = prev * 1.075
        lows[-1] = prev * 1.068
        closes[-1] = prev * 1.125
        highs[-1] = prev * 1.132
        volumes[-1] = 420_000.0
    elif mode == "ep_htf":
        e_idx = n - 7
        prev = closes[e_idx - 1]
        opens[e_idx] = prev * 1.065
        lows[e_idx] = prev * 1.055
        closes[e_idx] = prev * 1.11
        highs[e_idx] = prev * 1.118
        volumes[e_idx] = 400_000.0
        # 6 days tight sideways flag strictly above gap
        flag_vals = [1.105, 1.095, 1.088, 1.092, 1.098, 1.102]
        for k, mult in enumerate(flag_vals, start=1):
            idx = e_idx + k
            closes[idx] = prev * mult
            opens[idx] = prev * (mult - 0.004)
            highs[idx] = prev * (mult + 0.009)
            lows[idx] = prev * (mult - 0.01)
            volumes[idx] = 110_000.0
    else:
        # Gap completely filled & crashed
        e_idx = n - 7
        prev = closes[e_idx - 1]
        opens[e_idx] = prev * 1.065
        closes[e_idx] = prev * 1.10
        volumes[e_idx] = 400_000.0
        for k in range(1, 7):
            idx = e_idx + k
            closes[idx] = prev * (1.0 - 0.02 * k)
            opens[idx] = closes[idx] * 1.01
            lows[idx] = closes[idx] * 0.98
            highs[idx] = closes[idx] * 1.02
            volumes[idx] = 250_000.0

    return _df_from_ohlcv(opens, highs, lows, closes, volumes)


def _make_weekly_breakout_df(breakout: bool = True, midweek_days: int = 2) -> pd.DataFrame:
    """Construct ~76 weeks of daily data with a 40-week Stage 1 box followed by a fresh weekly breakout."""
    # Start on a Monday so business-day alignment into W-FRI weeks is exact
    total_weeks = 75
    n_days = (total_weeks - 1) * 5 + midweek_days
    dates = pd.date_range("2024-01-01", periods=n_days, freq="B").strftime("%Y-%m-%d").tolist()

    closes: list[float] = []
    volumes: list[float] = []
    for d in range(n_days):
        w = d // 5
        if w < 25:
            # Earlier gentle decline into bottom
            c = 28.0 - w * 0.25 + (0.3 if d % 2 == 0 else -0.3)
            v = 110_000.0
        elif w < total_weeks - 2:
            # Long ~48-week Stage 1 sideways box between 20.5 and 26.8
            phase = np.sin((w - 25) * 0.45)
            drift = (w - 25) * 0.06  # very slight upward bias so 30-week MA flattens & turns up
            c = 22.8 + phase * 1.9 + drift
            v = 100_000.0
        else:
            # Final 2 weeks: fresh breakout above box ceiling (~27.8)
            if breakout:
                c = 28.4 if w == total_weeks - 2 else 29.2
                # Even on a 2-day partial week, daily vol is elevated (190k/day -> est 950k/wk vs 500k/wk avg)
                v = 190_000.0
            else:
                c = 22.0
                v = 90_000.0
        closes.append(round(float(c), 2))
        volumes.append(v)

    opens = [round(c * 0.996, 2) for c in closes]
    highs = [round(c * 1.008, 2) for c in closes]
    lows = [round(c * 0.992, 2) for c in closes]
    amounts = [c * v * 100.0 for c, v in zip(closes, volumes)]
    return pd.DataFrame(
        {
            "date": dates,
            "open": opens,
            "high": highs,
            "low": lows,
            "close": closes,
            "volume": volumes,
            "amount": amounts,
        }
    )


def test_vcp_tight_and_breakout_and_negative() -> None:
    res_tight, reason_tight = evaluate_vcp(_make_vcp_df(breakout_today=False), market="us")
    assert reason_tight == "kept", f"Expected kept, got {reason_tight}"
    assert res_tight is not None
    assert res_tight["pattern_tag"] in ("VCP临界潜伏", "VCP缩量收敛")
    assert res_tight["setup_score"] > 50
    assert res_tight["stop_loss_struct"] < res_tight["close"]

    res_bo, reason_bo = evaluate_vcp(_make_vcp_df(breakout_today=True), market="ashare")
    assert reason_bo == "kept"
    assert res_bo is not None
    assert res_bo["pattern_tag"] == "VCP放量突破"

    # Negative: downtrend should fail trend base
    down_closes = [30.0 - i * 0.06 for i in range(250)]
    down_df = _df_from_ohlcv(
        [c * 1.003 for c in down_closes],
        [c * 1.01 for c in down_closes],
        [c * 0.99 for c in down_closes],
        down_closes,
        [100_000.0] * 250,
    )
    res_down, reason_down = evaluate_vcp(down_df, market="us")
    assert res_down is None
    assert reason_down == "drop_trend_base"


def test_pocket_pivot_positive_and_negative() -> None:
    res_ok, reason_ok = evaluate_pocket_pivot(_make_pocket_pivot_df(valid_volume=True), market="ashare")
    assert reason_ok == "kept"
    assert res_ok is not None
    assert res_ok["pattern_tag"] == "均线粘合口袋支点"
    assert res_ok["stop_loss_struct"] < res_ok["close"]

    res_bad, reason_bad = evaluate_pocket_pivot(_make_pocket_pivot_df(valid_volume=False), market="ashare")
    assert res_bad is None
    assert reason_bad == "drop_pocket_vol"


def test_n_pullback_positive_and_negative() -> None:
    res_cn, reason_cn = evaluate_n_pullback(_make_n_pullback_df(market="ashare", reversal_today=True), market="ashare")
    assert reason_cn == "kept"
    assert res_cn is not None
    assert res_cn["pattern_tag"] == "涨停后N字回踩"

    res_us_rev, reason_us_rev = evaluate_n_pullback(_make_n_pullback_df(market="us", reversal_today=True), market="us")
    assert reason_us_rev == "kept"
    assert res_us_rev is not None
    assert res_us_rev["pattern_tag"] == "N字反包启动"

    res_dip, reason_dip = evaluate_n_pullback(_make_n_pullback_df(market="us", reversal_today=False), market="us")
    assert reason_dip == "kept"
    assert res_dip is not None
    assert res_dip["pattern_tag"] == "缩量回踩低吸"

    res_broken, reason_broken = evaluate_n_pullback(_make_n_pullback_df(break_pillar=True), market="ashare")
    assert res_broken is None
    assert reason_broken == "drop_n_pullback"


def test_ep_htf_fresh_flag_and_filled_gap() -> None:
    res_ep, reason_ep = evaluate_ep_htf(_make_ep_htf_df("fresh_ep"), market="us")
    assert reason_ep == "kept"
    assert res_ep is not None
    assert res_ep["pattern_tag"] == "EP放量跳空"

    res_htf, reason_htf = evaluate_ep_htf(_make_ep_htf_df("ep_htf"), market="ashare")
    assert reason_htf == "kept"
    assert res_htf is not None
    assert res_htf["pattern_tag"] == "EP缺口不补HTF"

    res_fail, reason_fail = evaluate_ep_htf(_make_ep_htf_df("filled"), market="ashare")
    assert res_fail is None
    assert reason_fail in ("drop_trend_base", "drop_ep_signal")


def test_weekly_breakout_positive_midweek_and_negative() -> None:
    df_bo = _make_weekly_breakout_df(breakout=True, midweek_days=2)
    wdf = resample_to_weekly(df_bo)
    assert len(wdf) >= 70
    assert int(wdf["bar_days"].iloc[-1]) == 2

    res_ok, reason_ok = evaluate_weekly_breakout(df_bo, market="ashare")
    assert reason_ok == "kept"
    assert res_ok is not None
    assert res_ok["pattern_tag"] in ("周线放量破大底", "周线突破回踩确认")
    assert res_ok["pivot_price"] > 0

    res_no, reason_no = evaluate_weekly_breakout(_make_weekly_breakout_df(breakout=False), market="ashare")
    assert res_no is None
    assert reason_no in ("drop_trend_base", "drop_weekly_breakout")


def test_chart_quality_filter_catches_dirty_wicks_and_toggle() -> None:
    df_dirty = _make_vcp_df(breakout_today=True)
    # Inject 8 shooting-star long upper shadow bars in the last 18 days
    for offset in range(2, 10):
        idx = len(df_dirty) - offset
        c = float(df_dirty.loc[idx, "close"])
        df_dirty.loc[idx, "open"] = c * 1.001
        df_dirty.loc[idx, "low"] = c * 0.995
        df_dirty.loc[idx, "high"] = c * 1.055  # huge 5.5% upper shadow

    q = evaluate_chart_quality(df_dirty, market="ashare", strategy="vcp")
    assert q["long_wick_days"] >= 6
    assert q["passed"] is False

    res_strict, reason_strict = evaluate_vcp(df_dirty, market="ashare", clean_chart_filter=True)
    assert res_strict is None
    assert reason_strict == "drop_chart_quality"

    res_relaxed, reason_relaxed = evaluate_vcp(df_dirty, market="ashare", clean_chart_filter=False)
    assert reason_relaxed == "kept"
    assert res_relaxed is not None


def test_all_seven_strategies_registered_and_cli_help() -> None:
    for script in ("ashare_screener.py", "livermore_sync.py"):
        res = subprocess.run(
            [sys.executable, str(PROJECT_ROOT / script), "--help"],
            capture_output=True,
            text=True,
            check=False,
        )
        assert res.returncode == 0
        for strat in ALL_STRATEGIES:
            assert strat in res.stdout, f"{strat} missing in {script} --help"
        assert "--no-clean-filter" in res.stdout


def test_api_strategies_and_weekly_kline_and_batch_execution(tmp_path: Path, monkeypatch) -> None:
    app = create_app(db_path=tmp_path / "charts.db", seed_csv=False)
    client = TestClient(app)

    # 1. All 7 strategies exposed in /api/strategies
    resp = client.get("/api/strategies")
    assert resp.status_code == 200
    ids = [item["id"] for item in resp.json()]
    for strat in ALL_STRATEGIES:
        assert strat in ids

    # 2. Weekly K-line API returns weekly resampled candles + wma30/40
    mock_daily = _make_weekly_breakout_df(breakout=True, midweek_days=3)
    monkeypatch.setattr(
        ashare_screener,
        "fetch_kline_with_fallback",
        lambda item, days=320, cancel_event=None: (item, mock_daily.copy(), "tx"),
    )
    wk_resp = client.get("/api/kline/ashare/000001?interval=weekly")
    assert wk_resp.status_code == 200
    wk_data = wk_resp.json()
    assert wk_data["interval"] == "weekly"
    assert len(wk_data["candles"]) >= 70
    assert "ma30" in wk_data["ma"]
    assert "ma40" in wk_data["ma"]

    # 3. A-share batch across all 5 chart strategies fetches 420 days once per stock
    seen_days: list[int] = []
    kline_map = {
        "000001": _make_vcp_df(breakout_today=True),
        "000002": _make_pocket_pivot_df(valid_volume=True),
        "000003": _make_n_pullback_df(market="ashare", reversal_today=True),
        "000004": _make_ep_htf_df("ep_htf"),
        "000005": _make_weekly_breakout_df(breakout=True, midweek_days=2),
    }

    def fake_snapshot(*args, **kwargs):
        rows: list[dict[str, Any]] = []
        for code, kdf in kline_map.items():
            last_c = float(kdf["close"].iloc[-1])
            prev_c = float(kdf["close"].iloc[-2])
            chg = round((last_c - prev_c) / prev_c * 100.0, 2)
            rows.append(
                {
                    "code": code,
                    "tx_symbol": f"sz{code}",
                    "em_secid": f"0.{code}",
                    "name": f"测试股{code}",
                    "board": "深主板",
                    "industry": "电子",
                    "close": last_c,
                    "change_pct": chg,
                    "amplitude_pct": 3.5,
                    "high": float(kdf["high"].iloc[-1]),
                    "low": float(kdf["low"].iloc[-1]),
                    "volume_hand": float(kdf["volume"].iloc[-1]),
                    "amount_yuan": float(kdf["amount"].iloc[-1]),
                    "turnover_pct": 2.5,
                    "vol_ratio": 1.6,
                    "mcap_yuan": 180e8,
                    "float_mcap_yuan": 150e8,
                    "perf_60d": 18.0,
                    "perf_52w": 35.0,
                    "list_date": 20160101,
                    "state": "",
                }
            )
        return rows, "Mock腾讯"

    def fake_kline_batch(item, days=320, cancel_event=None):
        seen_days.append(days)
        return item, kline_map[item["code"]].copy(), "tx"

    monkeypatch.setattr(ashare_screener, "fetch_market_snapshot", fake_snapshot)
    monkeypatch.setattr(ashare_screener, "fetch_kline_with_fallback", fake_kline_batch)

    batch_out = execute_ashare_batch_screening(
        strategies=list(CHART_STRATEGIES),
        params=AShareRunParams(scan_limit=100, workers=2, clean_chart_filter=True),
        emit=lambda *args: None,
        cancel_event=threading.Event(),
    )
    assert all(d == ashare_screener.WEEKLY_KLINE_DAYS for d in seen_days)
    assert len(batch_out["runs"]) == 5
    by_strat = {r["strategy"]: [row["code"] for row in r["results"]] for r in batch_out["runs"]}
    assert "000001" in by_strat["vcp"]
    assert "000002" in by_strat["pocket_pivot"]
    assert "000003" in by_strat["n_pullback"]
    assert "000004" in by_strat["ep_htf"]
    assert "000005" in by_strat["weekly_breakout"]

    # 4. US batch across VCP + weekly_breakout shares a single 2y yfinance download
    us_vcp = _make_vcp_df(breakout_today=True)
    us_wk = _make_weekly_breakout_df(breakout=True, midweek_days=2)
    # Build MultiIndex yfinance-like DataFrame
    idx_dates = pd.to_datetime(us_wk["date"])
    vcp_padded = us_vcp.tail(len(us_vcp)).copy()
    vcp_idx = idx_dates[-len(vcp_padded) :]
    frames: dict[tuple[str, str], pd.Series] = {}
    for col_src, col_dst in [("open", "Open"), ("high", "High"), ("low", "Low"), ("close", "Close"), ("volume", "Volume")]:
        frames[(col_dst, "VCPX")] = pd.Series(vcp_padded[col_src].values, index=vcp_idx)
        frames[(col_dst, "WKBO")] = pd.Series(us_wk[col_src].values, index=idx_dates)
    mock_yf_hist = pd.DataFrame(frames)
    mock_yf_hist.columns = pd.MultiIndex.from_tuples(mock_yf_hist.columns)

    downloaded_periods: list[str] = []

    class _FakeYF:
        @staticmethod
        def download(tickers, period="18mo", **kwargs):
            downloaded_periods.append(period)
            return mock_yf_hist

    def fake_tv(strategy="stage2", limit=None, timeout=15):
        return (
            [
                {
                    "name": "VCPX",
                    "description": "VCP Corp",
                    "exchange": "NASDAQ",
                    "close": float(us_vcp["close"].iloc[-1]),
                    "change": 3.0,
                    "volume": 320_000,
                    "average_volume_30d_calc": 200_000,
                    "relative_volume_10d_calc": 2.1,
                    "market_cap_basic": 12e9,
                    "price_52_week_high": float(us_vcp["high"].max()),
                    "price_52_week_low": float(us_vcp["low"].min()),
                },
                {
                    "name": "WKBO",
                    "description": "Weekly Breakout Inc",
                    "exchange": "NYSE",
                    "close": float(us_wk["close"].iloc[-1]),
                    "change": 2.5,
                    "volume": 190_000,
                    "average_volume_30d_calc": 100_000,
                    "relative_volume_10d_calc": 1.9,
                    "market_cap_basic": 18e9,
                    "price_52_week_high": float(us_wk["high"].max()),
                    "price_52_week_low": float(us_wk["low"].min()),
                },
            ],
            2,
        )

    monkeypatch.setattr(livermore_sync, "fetch_tradingview_candidates", fake_tv)
    monkeypatch.setattr(livermore_sync, "yf", _FakeYF)

    us_batch = execute_us_batch_screening(
        strategies=["vcp", "weekly_breakout"],
        params=USRunParams(top=30, use_yfinance=True, clean_chart_filter=True),
        emit=lambda *args: None,
        cancel_event=threading.Event(),
    )
    assert downloaded_periods == ["2y"]
    us_by_strat = {r["strategy"]: [row["symbol"] for row in r["results"]] for r in us_batch["runs"]}
    assert "VCPX" in us_by_strat["vcp"]
    assert "WKBO" in us_by_strat["weekly_breakout"]
