"""Automated tests for extensible strategy registry, shared-data batch screening, and resonance views."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd
from fastapi.testclient import TestClient

import ashare_screener
from backend.main import create_app
from backend.schemas import AShareRunParams
from backend.services.screener_service import execute_ashare_batch_screening
from backend.strategies.registry import StrategySpec, _REGISTRY, register_strategy


def _make_mock_kdf() -> pd.DataFrame:
    """Create a 260-day rising K-line DataFrame that satisfies both stage2 and livermore rules."""
    dates = pd.date_range("2025-01-02", periods=260, freq="B").strftime("%Y-%m-%d").tolist()
    closes = [10.0 + i * 0.08 for i in range(260)]
    # Slight acceleration at the tail so MA5 > MA10 > MA20 > MA30 > MA60 strictly rises
    for k in range(20):
        idx = 240 + k
        closes[idx] = closes[239] + (k + 1) * 0.25
    opens = [c * 0.995 for c in closes]
    highs = [c * 1.01 for c in closes]
    lows = [c * 0.99 for c in closes]
    volumes = [100_000.0] * 259 + [280_000.0]  # final day rel_vol_10d = 2.8 >= 1.5
    amounts = [c * v * 100.0 for c, v in zip(closes, volumes)]
    return pd.DataFrame(
        {
            "date": dates,
            "open": opens,
            "close": closes,
            "high": highs,
            "low": lows,
            "volume": volumes,
            "amount": amounts,
        }
    )


def _make_mock_snapshot_rows() -> list[dict[str, Any]]:
    return [
        {
            "code": "000001",
            "tx_symbol": "sz000001",
            "em_secid": "0.000001",
            "name": "共振龙头",
            "board": "深主板",
            "industry": "电子",
            "close": 34.0,
            "change_pct": 3.5,
            "amplitude_pct": 4.2,
            "high": 34.5,
            "low": 33.0,
            "volume_hand": 280_000.0,
            "amount_yuan": 9.5e8,
            "turnover_pct": 3.2,
            "vol_ratio": 2.5,
            "mcap_yuan": 200e8,
            "float_mcap_yuan": 180e8,
            "perf_60d": 28.0,
            "perf_52w": 65.0,
            "list_date": 20150101,
            "state": "",
        },
        {
            "code": "600002",
            "tx_symbol": "sh600002",
            "em_secid": "1.600002",
            "name": "趋势稳健",
            "board": "沪主板",
            "industry": "机械",
            "close": 25.0,
            "change_pct": 1.2,
            "amplitude_pct": 2.1,
            "high": 25.3,
            "low": 24.7,
            "volume_hand": 100_000.0,
            "amount_yuan": 3.5e8,
            "turnover_pct": 1.5,
            "vol_ratio": 0.9,  # filtered out by livermore prefilter (< 1.5), kept by stage2
            "mcap_yuan": 150e8,
            "float_mcap_yuan": 120e8,
            "perf_60d": 20.0,
            "perf_52w": 50.0,
            "list_date": 20150101,
            "state": "",
        },
    ]


def test_list_strategies_endpoint(tmp_path: Path) -> None:
    app = create_app(db_path=tmp_path / "strat.db", seed_csv=False)
    client = TestClient(app)

    resp = client.get("/api/strategies")
    assert resp.status_code == 200
    items = resp.json()
    ids = [s["id"] for s in items]
    for expected in (
        "stage2",
        "livermore",
        "vcp",
        "pocket_pivot",
        "n_pullback",
        "ep_htf",
        "weekly_breakout",
    ):
        assert expected in ids

    ashare_resp = client.get("/api/strategies?market=ashare")
    assert ashare_resp.status_code == 200
    assert all("ashare" in s["markets"] for s in ashare_resp.json())


def test_ashare_batch_fetches_snapshot_and_kline_once_across_strategies(monkeypatch) -> None:
    """Verify multi-strategy A-share batch deduplicates snapshot & K-line requests."""
    snapshot_calls = 0
    kline_calls: dict[str, int] = {}
    mock_kdf_resonant = _make_mock_kdf()
    # Second stock has flat volume (rel_vol = 1.0) so it hits stage2 but NOT livermore
    mock_kdf_stage2_only = _make_mock_kdf()
    mock_kdf_stage2_only.loc[mock_kdf_stage2_only.index[-1], "volume"] = 100_000.0
    mock_kdf_stage2_only["amount"] = (
        mock_kdf_stage2_only["close"] * mock_kdf_stage2_only["volume"] * 100.0
    )

    def fake_snapshot(*args, **kwargs):
        nonlocal snapshot_calls
        snapshot_calls += 1
        return _make_mock_snapshot_rows(), "Mock腾讯"

    def fake_kline(item, days=320, cancel_event=None):
        code = item["code"]
        kline_calls[code] = kline_calls.get(code, 0) + 1
        df = mock_kdf_resonant if code == "000001" else mock_kdf_stage2_only
        return item, df.copy(), "tx"

    monkeypatch.setattr(ashare_screener, "fetch_market_snapshot", fake_snapshot)
    monkeypatch.setattr(ashare_screener, "fetch_kline_with_fallback", fake_kline)

    import threading

    logs: list[str] = []
    batch_out = execute_ashare_batch_screening(
        strategies=["stage2", "livermore"],
        params=AShareRunParams(scan_limit=100, workers=2),
        emit=lambda stage, pct, done, total, kept, log, counts: logs.append(log) if log else None,
        cancel_event=threading.Event(),
    )

    assert snapshot_calls == 1
    assert kline_calls == {"000001": 1, "600002": 1}
    assert batch_out["dedup_saved_requests"] == 1
    assert len(batch_out["runs"]) == 2

    by_strat = {r["strategy"]: r for r in batch_out["runs"]}
    assert [row["code"] for row in by_strat["stage2"]["results"]] == ["000001", "600002"]
    assert [row["code"] for row in by_strat["livermore"]["results"]] == ["000001"]


def test_batch_api_sse_resonance_export_longbridge_and_delete(tmp_path: Path, monkeypatch) -> None:
    import backend.task_manager as tm_mod

    def fake_us_batch(strategies, params, emit, cancel_event):
        emit("扫描 TradingView 美股", 40.0, 1, 2, 0, "模拟 US 批量扫描", {s: 0 for s in strategies})
        emit("完成", 100.0, 2, 2, 3, "模拟 US 批量完成", {"stage2": 2, "livermore": 2})
        return {
            "market": "us",
            "strategies": list(strategies),
            "data_source": "TradingView + yfinance",
            "duration_sec": 1.2,
            "runs": [
                {
                    "market": "us",
                    "strategy": "stage2",
                    "params": {**params.model_dump(), "strategy": "stage2"},
                    "data_source": "TradingView + yfinance",
                    "duration_sec": 1.2,
                    "stats": {
                        "funnel_steps": [{"name": "总计", "count": 20, "dropped": 0, "note": ""}],
                        "pattern_counts": [{"tag": "放量突破", "count": 2}],
                    },
                    "results": [
                        {
                            "symbol": "APP",
                            "longbridge_symbol": "APP.US",
                            "name": "AppLovin",
                            "exchange": "NASDAQ",
                            "close": 320.0,
                            "change_pct": 4.5,
                            "rs_score": 95.0,
                            "relative_volume_10d": 2.4,
                            "dist_sma10_pct": 2.1,
                            "market_cap_b": 110.0,
                            "pattern_tag": "放量突破",
                            "stop_loss_7pct": 297.6,
                        },
                        {
                            "symbol": "GEV",
                            "longbridge_symbol": "GEV.US",
                            "name": "GE Vernova",
                            "exchange": "NYSE",
                            "close": 380.0,
                            "change_pct": 1.8,
                            "rs_score": 82.0,
                            "relative_volume_10d": 1.1,
                            "dist_sma10_pct": 1.2,
                            "market_cap_b": 102.0,
                            "pattern_tag": "第二阶段多头",
                            "stop_loss_7pct": 353.4,
                        },
                    ],
                },
                {
                    "market": "us",
                    "strategy": "livermore",
                    "params": {**params.model_dump(), "strategy": "livermore"},
                    "data_source": "TradingView",
                    "duration_sec": 1.2,
                    "stats": {
                        "funnel_steps": [{"name": "总计", "count": 15, "dropped": 0, "note": ""}],
                        "pattern_counts": [{"tag": "放量突破", "count": 2}],
                    },
                    "results": [
                        {
                            "symbol": "APP",
                            "longbridge_symbol": "APP.US",
                            "name": "AppLovin",
                            "exchange": "NASDAQ",
                            "close": 320.0,
                            "change_pct": 4.5,
                            "relative_volume_10d": 2.4,
                            "dist_sma10_pct": 2.1,
                            "market_cap_b": 110.0,
                            "pattern_tag": "放量突破",
                            "stop_loss_7pct": 297.6,
                        },
                        {
                            "symbol": "SMCI",
                            "longbridge_symbol": "SMCI.US",
                            "name": "Super Micro",
                            "exchange": "NASDAQ",
                            "close": 45.0,
                            "change_pct": 8.2,
                            "relative_volume_10d": 3.1,
                            "dist_sma10_pct": 5.0,
                            "market_cap_b": 26.0,
                            "pattern_tag": "放量突破",
                            "stop_loss_7pct": 41.85,
                        },
                    ],
                },
            ],
        }

    monkeypatch.setattr(tm_mod, "execute_us_batch_screening", fake_us_batch)

    app = create_app(db_path=tmp_path / "batch_api.db", seed_csv=False)
    client = TestClient(app)

    # Unknown strategy should return 400
    bad_resp = client.post(
        "/api/batches",
        json={"market": "us", "strategies": ["nonexistent_strat"]},
    )
    assert bad_resp.status_code == 400

    start_resp = client.post(
        "/api/batches",
        json={
            "market": "us",
            "strategies": ["stage2", "livermore"],
            "us_params": {"top": 30, "align_days": 7, "use_yfinance": True},
        },
    )
    assert start_resp.status_code == 202
    task_payload = start_resp.json()
    assert task_payload["is_batch"] is True
    assert task_payload["strategies"] == ["stage2", "livermore"]
    task_id = task_payload["task_id"]

    events = []
    with client.stream("GET", f"/api/tasks/{task_id}/events") as stream:
        for line in stream.iter_lines():
            if line.startswith("data: "):
                events.append(json.loads(line[6:]))

    assert events[-1]["status"] == "completed"
    batch_id = events[-1]["batch_id"]
    assert batch_id is not None
    assert len(events[-1]["run_ids"]) == 2

    batches_list = client.get("/api/batches").json()
    assert len(batches_list) == 1
    assert batches_list[0]["total_unique_count"] == 3
    assert batches_list[0]["resonance_count"] == 1
    assert len(batches_list[0]["runs"]) == 2

    detail = client.get(f"/api/batches/{batch_id}").json()
    assert len(detail["run_details"]) == 2
    assert len(detail["resonance_results"]) == 3
    # Top row must be the resonant stock APP (2/2)
    top_row = detail["resonance_results"][0]
    assert top_row["symbol"] == "APP"
    assert top_row["match_count"] == 2
    assert top_row["matched_strategies"] == ["stage2", "livermore"]
    assert top_row["rs_score"] == 95.0

    # Export resonance-only codes (min_hits=2) -> only APP
    codes_res = client.get(f"/api/batches/{batch_id}/export?format=codes&min_hits=2")
    assert codes_res.status_code == 200
    assert codes_res.text.strip() == "APP"

    csv_res = client.get(f"/api/batches/{batch_id}/export?format=csv&min_hits=1")
    assert csv_res.status_code == 200
    assert "APP" in csv_res.text and "GEV" in csv_res.text and "SMCI" in csv_res.text

    # Longbridge dry-run sync for batch resonance (min_hits=2)
    lb_sync = client.post(
        "/api/longbridge/sync",
        json={
            "batch_id": batch_id,
            "min_hits": 2,
            "group_name": "Resonance",
            "top_n": 20,
            "dry_run": True,
        },
    )
    assert lb_sync.status_code == 200
    assert lb_sync.json()["symbols"] == ["APP.US"]

    # Delete batch cascades child runs
    del_resp = client.delete(f"/api/batches/{batch_id}")
    assert del_resp.status_code == 200
    assert client.get(f"/api/batches/{batch_id}").status_code == 404
    assert client.get("/api/runs").json() == []


def test_dynamic_third_strategy_registration_works_automatically(tmp_path: Path) -> None:
    """Confirm adding a new StrategySpec automatically plugs into /api/strategies and batch resonance."""
    demo_id = "_test_custom_vcp"
    try:
        register_strategy(
            StrategySpec(
                id=demo_id,
                name="测试 VCP 缩量突破",
                short_name="测试VCP",
                description="自动化测试动态注册策略",
                markets=("ashare",),
                default_sort_key="relative_volume_10d",
                order=999,
            )
        )
        app = create_app(db_path=tmp_path / "custom.db", seed_csv=False)
        client = TestClient(app)

        ashare_strats = client.get("/api/strategies?market=ashare").json()
        assert any(s["id"] == demo_id and s["name"] == "测试 VCP 缩量突破" for s in ashare_strats)

        us_strats = client.get("/api/strategies?market=us").json()
        assert all(s["id"] != demo_id for s in us_strats)
    finally:
        _REGISTRY.pop(demo_id, None)


def test_ashare_cache_downward_slicing_and_cst_timezone(monkeypatch) -> None:
    """Longer cached A-share K-lines slice cleanly for shorter requests and honor CST timezone."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    # 10:00 UTC == 18:00 CST (market closed), regardless of host local TZ
    utc_10 = datetime(2026, 12, 25, 10, 0, tzinfo=ZoneInfo("UTC"))
    assert ashare_screener._is_ashare_market_closed(utc_10) is True
    utc_02 = datetime(2026, 12, 25, 2, 0, tzinfo=ZoneInfo("UTC"))  # 10:00 CST (market open)
    assert ashare_screener._is_ashare_market_closed(utc_02) is False

    # Force closed-market branch and write 420-bar cache
    monkeypatch.setattr(ashare_screener, "_is_ashare_market_closed", lambda now=None: True)
    with ashare_screener._KLINE_CACHE_LOCK:
        ashare_screener._KLINE_CACHE.clear()

    dates = pd.date_range("2025-01-02", periods=420, freq="B").strftime("%Y-%m-%d").tolist()
    df_420 = pd.DataFrame(
        {
            "date": dates,
            "open": [10.0] * 420,
            "close": [10.5] * 420,
            "high": [10.8] * 420,
            "low": [9.9] * 420,
            "volume": [1000.0] * 420,
            "amount": [1e7] * 420,
        }
    )
    ashare_screener._set_cached_kline("sh600999", 420, df_420)

    got_280 = ashare_screener._get_cached_kline("sh600999", 280)
    assert got_280 is not None
    assert len(got_280) == 280
    assert got_280["date"].iloc[-1] == dates[-1]

    got_12 = ashare_screener._get_cached_kline("sh600999", 12)
    assert got_12 is not None
    assert len(got_12) == 12
    assert got_12["date"].iloc[0] == dates[-12]


def test_ashare_batch_uses_per_stock_kline_days(monkeypatch) -> None:
    """Stocks not in weekly_breakout pool should fetch 280 days instead of 420."""
    import threading

    rows = _make_mock_snapshot_rows()
    # Make 600002 exceed weekly_breakout's perf_52w <= 95.0 cap so it only enters stage2
    rows[1]["perf_52w"] = 120.0
    requested_days: dict[str, int] = {}
    mock_kdf = _make_mock_kdf()

    def fake_snapshot(*args, **kwargs):
        return rows, "Mock腾讯"

    def fake_kline(item, days=320, cancel_event=None):
        requested_days[item["code"]] = days
        return item, mock_kdf.copy(), "tx"

    monkeypatch.setattr(ashare_screener, "fetch_market_snapshot", fake_snapshot)
    monkeypatch.setattr(ashare_screener, "fetch_kline_with_fallback", fake_kline)

    execute_ashare_batch_screening(
        strategies=["stage2", "weekly_breakout"],
        params=AShareRunParams(scan_limit=100, workers=2),
        emit=lambda *args: None,
        cancel_event=threading.Event(),
    )
    assert requested_days["000001"] == 420
    assert requested_days["600002"] == 280


def test_us_yfinance_cache_downward_slicing_and_period_grouping(monkeypatch) -> None:
    """2y yfinance cache slices cleanly to 18mo, and US batch groups downloads by ticker period."""
    import threading
    import livermore_sync
    from backend.schemas import USRunParams
    from backend.services.screener_service import execute_us_batch_screening

    with livermore_sync._YF_CACHE_LOCK:
        livermore_sync._YF_OHLCV_CACHE.clear()

    dates_2y = pd.date_range("2025-01-02", periods=480, freq="B")
    download_calls: list[tuple[tuple[str, ...], str]] = []

    class _FakeYF:
        @staticmethod
        def download(tickers, period="18mo", **kwargs):
            t_list = [tickers] if isinstance(tickers, str) else list(tickers)
            download_calls.append((tuple(sorted(t_list)), period))
            n = 480 if period == "2y" else 360
            idx = dates_2y[-n:]
            frames = {}
            for sym in t_list:
                for col in ("Open", "High", "Low", "Close", "Volume"):
                    frames[(col, sym)] = pd.Series([100.0] * n, index=idx)
            df = pd.DataFrame(frames)
            df.columns = pd.MultiIndex.from_tuples(df.columns)
            return df

    monkeypatch.setattr(livermore_sync, "yf", _FakeYF)

    # First call downloads 2y; second call for 18mo hits cache with zero downloads
    res_2y = livermore_sync.fetch_yfinance_ohlcv_batch(["AAPL"], period="2y")
    assert len(res_2y["AAPL"]) == 480
    res_18m = livermore_sync.fetch_yfinance_ohlcv_batch(["AAPL"], period="18mo")
    assert len(res_18m["AAPL"]) == 395
    assert len(download_calls) == 1

    # Batch with stage2 (18mo only for STG2) + weekly_breakout (2y only for WKLY)
    download_calls.clear()
    with livermore_sync._YF_CACHE_LOCK:
        livermore_sync._YF_OHLCV_CACHE.clear()

    def _fake_tv(strategy="stage2", limit=None, timeout=15):
        if strategy == "weekly_breakout":
            return (
                [
                    {
                        "name": "WKLY",
                        "description": "Weekly Corp",
                        "exchange": "NYSE",
                        "close": 50.0,
                        "change": 3.0,
                        "volume": 200_000,
                        "average_volume_30d_calc": 500_000,
                        "relative_volume_10d_calc": 2.0,
                        "market_cap_basic": 10e9,
                        "price_52_week_high": 52.0,
                        "price_52_week_low": 30.0,
                    }
                ],
                1,
            )
        return (
            [
                {
                    "name": "STG2",
                    "description": "Stage2 Corp",
                    "exchange": "NASDAQ",
                    "close": 60.0,
                    "change": 2.0,
                    "volume": 300_000,
                    "average_volume_30d_calc": 500_000,
                    "relative_volume_10d_calc": 1.2,
                    "market_cap_basic": 10e9,
                    "SMA10": 59.0,
                    "SMA50": 55.0,
                    "SMA150": 50.0,
                    "SMA200": 45.0,
                    "price_52_week_high": 62.0,
                    "price_52_week_low": 30.0,
                    "Perf.3M": 20.0,
                    "Perf.6M": 35.0,
                    "Perf.Y": 60.0,
                }
            ],
            1,
        )

    monkeypatch.setattr(livermore_sync, "fetch_tradingview_candidates", _fake_tv)
    execute_us_batch_screening(
        strategies=["stage2", "weekly_breakout"],
        params=USRunParams(top=30, use_yfinance=True),
        emit=lambda *args: None,
        cancel_event=threading.Event(),
    )
    assert (("WKLY",), "2y") in download_calls
    assert (("STG2",), "18mo") in download_calls

