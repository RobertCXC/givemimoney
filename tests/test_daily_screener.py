"""Unit tests for headless daily screener snapshot & 30-day appearance logic."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pandas as pd

from scripts import daily_screener


def _make_batch_out(market: str, trade_date: str, stage2_rows: list[dict], vcp_rows: list[dict]) -> dict:
    return {
        "market": market,
        "strategies": ["stage2", "vcp"],
        "data_source": "mock_source",
        "duration_sec": 3.5,
        "runs": [
            {
                "market": market,
                "strategy": "stage2",
                "params": {"strategy": "stage2"},
                "data_source": "mock_source",
                "duration_sec": 3.5,
                "stats": {
                    "funnel_steps": [{"name": "最终命中", "count": len(stage2_rows), "dropped": 0, "note": ""}],
                    "pattern_counts": [{"tag": "第二阶段多头", "count": len(stage2_rows)}],
                },
                "results": stage2_rows,
            },
            {
                "market": market,
                "strategy": "vcp",
                "params": {"strategy": "vcp"},
                "data_source": "mock_source",
                "duration_sec": 3.5,
                "stats": {
                    "funnel_steps": [{"name": "最终命中", "count": len(vcp_rows), "dropped": 0, "note": ""}],
                    "pattern_counts": [{"tag": "VCP放量突破", "count": len(vcp_rows)}],
                },
                "results": vcp_rows,
            },
        ],
    }


def test_persist_batch_computes_resonance_and_rolling_30d(tmp_path: Path) -> None:
    day1_out = _make_batch_out(
        "ashare",
        "2026-12-22",
        stage2_rows=[
            {
                "code": "002832",
                "name": "比音勒芬",
                "board": "深主板",
                "trade_date": "2026-12-22",
                "close": 31.0,
                "change_pct": 1.5,
                "rs_score": 55.0,
                "pattern_tag": "第二阶段多头",
                "stop_loss_7pct": 28.83,
            }
        ],
        vcp_rows=[
            {
                "code": "002832",
                "name": "比音勒芬",
                "board": "深主板",
                "trade_date": "2026-12-22",
                "close": 31.0,
                "change_pct": 1.5,
                "setup_score": 82.0,
                "pattern_tag": "VCP放量突破",
                "stop_loss_7pct": 28.83,
            },
            {
                "code": "603233",
                "name": "大参林",
                "board": "沪主板",
                "trade_date": "2026-12-22",
                "close": 23.0,
                "change_pct": 0.9,
                "setup_score": 76.0,
                "pattern_tag": "VCP放量突破",
                "stop_loss_7pct": 21.39,
            },
        ],
    )
    day1_payload = daily_screener.build_batch_payload(
        "ashare", day1_out, "2026-12-22", "post_close", "2026-12-22T15:30:00+08:00"
    )
    daily_screener.persist_batch(tmp_path, day1_payload)

    day2_out = _make_batch_out(
        "ashare",
        "2026-12-23",
        stage2_rows=[
            {
                "code": "002832",
                "name": "比音勒芬",
                "board": "深主板",
                "trade_date": "2026-12-23",
                "close": 31.8,
                "change_pct": 2.58,
                "rs_score": 59.0,
                "pattern_tag": "第二阶段多头",
                "stop_loss_7pct": 29.57,
            },
            {
                "code": "600398",
                "name": "海澜之家",
                "board": "沪主板",
                "trade_date": "2026-12-23",
                "close": 6.8,
                "change_pct": 1.1,
                "rs_score": 25.0,
                "pattern_tag": "第二阶段多头",
                "stop_loss_7pct": 6.32,
            },
        ],
        vcp_rows=[],
    )
    day2_payload = daily_screener.build_batch_payload(
        "ashare", day2_out, "2026-12-23", "post_close", "2026-12-23T15:30:00+08:00"
    )
    daily_screener.persist_batch(tmp_path, day2_payload)

    # Check manifest order (newest first)
    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert [m["trade_date"] for m in manifest["ashare"]] == ["2026-12-23", "2026-12-22"]
    assert manifest["ashare"][1]["resonance_count"] == 1
    assert manifest["ashare"][1]["total_unique_count"] == 2
    assert manifest["ashare"][0]["resonance_count"] == 0
    assert manifest["ashare"][0]["total_unique_count"] == 2

    # Check rolling 30d stats on day 2
    day2_saved = json.loads((tmp_path / "ashare/batches/2026-12-23.json").read_text(encoding="utf-8"))
    by_code = {r["code"]: r for r in day2_saved["resonance_results"]}
    assert by_code["002832"]["appearance_30d"]["days_30d"] == 2
    assert by_code["002832"]["appearance_30d"]["observed_days_30d"] == 2
    assert by_code["002832"]["appearance_30d"]["streak_days"] == 2
    assert by_code["002832"]["appearance_30d"]["strategy_hits_30d"] == 3
    assert by_code["002832"]["appearance_30d"]["distinct_strategies_30d"] == 2
    assert by_code["600398"]["appearance_30d"]["days_30d"] == 1
    assert by_code["600398"]["appearance_30d"]["is_first_appearance"] is True

    # Check appearance timeline index & exports
    app_idx = json.loads((tmp_path / "ashare/appearances.json").read_text(encoding="utf-8"))
    assert app_idx["observed_dates"] == ["2026-12-22", "2026-12-23"]
    assert len(app_idx["history_by_symbol"]["002832"]) == 3

    csv_text = (tmp_path / "ashare/exports/latest-resonance.csv").read_text(encoding="utf-8-sig")
    assert "002832" in csv_text and "600398" in csv_text
    codes_text = (tmp_path / "ashare/exports/latest-codes.txt").read_text(encoding="utf-8")
    assert codes_text.splitlines() == ["002832", "600398"]
    strategies = json.loads((tmp_path / "strategies.json").read_text(encoding="utf-8"))
    assert len(strategies) >= 7


def test_persist_batch_prunes_expired_snapshots(tmp_path: Path) -> None:
    old_out = _make_batch_out("us", "2026-01-05", [], [])
    new_out = _make_batch_out("us", "2026-12-23", [], [])
    daily_screener.persist_batch(
        tmp_path,
        daily_screener.build_batch_payload("us", old_out, "2026-01-05", "intraday", "2026-01-05T09:45:00-05:00"),
        keep_days=180,
    )
    daily_screener.persist_batch(
        tmp_path,
        daily_screener.build_batch_payload("us", new_out, "2026-12-23", "intraday", "2026-12-23T09:45:00-05:00"),
        keep_days=180,
    )
    assert not (tmp_path / "us/batches/2026-01-05.json").exists()
    assert (tmp_path / "us/batches/2026-12-23.json").exists()


def test_ashare_holiday_check_skips_stale_date() -> None:
    fake_df = pd.DataFrame({"date": ["2026-12-23"], "close": [3400.0]})
    with patch.object(daily_screener.ashare_screener, "fetch_kline_tencent", return_value=fake_df):
        with patch.object(daily_screener, "datetime") as mock_dt:
            mock_dt.now.return_value = pd.Timestamp("2026-12-24 15:30:00", tz="Asia/Shanghai").to_pydatetime()
            is_open, reason = daily_screener._check_ashare_trading_day()
            assert is_open is False
            assert "2026-12-24" in reason


def test_cli_skips_gracefully_on_holiday(tmp_path: Path) -> None:
    with patch.object(daily_screener, "check_trading_day", return_value=(False, "休市测试")):
        rc = daily_screener.main(["--market", "ashare", "--data-dir", str(tmp_path)])
    assert rc == 0
    assert not (tmp_path / "manifest.json").exists()


def test_derive_batch_trade_date_uses_latest_iso_date() -> None:
    runs = [
        {"results": [{"trade_date": "2026-12-22"}, {"trade_date": "2026-12-23"}]},
        {"results": [{"trade_date": ""}, {}]},
    ]
    assert daily_screener._derive_batch_trade_date("us", runs, fallback_date="2026-12-24") == "2026-12-23"
    assert daily_screener._derive_batch_trade_date("us", [], fallback_date="2026-12-24") == "2026-12-24"


def test_export_kline_snapshots_ashare_and_us(tmp_path: Path) -> None:
    sample_df = pd.DataFrame(
        {
            "date": ["2026-12-22", "2026-12-23", "2026-12-23"],
            "open": [10.0, 10.2, 10.3],
            "high": [10.5, 10.8, 10.9],
            "low": [9.9, 10.1, 10.2],
            "close": [10.2, 10.6, 10.75],
            "volume": [1000.0, 1500.0, 1600.0],
        }
    )

    as_batch = {
        "market": "ashare",
        "trade_date": "2026-12-23",
        "resonance_results": [{"code": "002832"}, {"code": "600519"}],
    }

    def _mock_as_fetch(item: dict, days: int = 420):
        if item["code"] == "002832":
            return item, sample_df, "cache"
        return item, None, "fail"

    with patch.object(daily_screener.ashare_screener, "fetch_kline_with_fallback", side_effect=_mock_as_fetch):
        info = daily_screener.export_kline_snapshots("ashare", tmp_path, as_batch, max_bars=420, workers=2)
    assert info == {"requested": 2, "exported": 1, "failed": 1}
    saved = json.loads((tmp_path / "ashare/kline/002832.json").read_text(encoding="utf-8"))
    assert saved["s"] == "002832"
    assert saved["src"] == "腾讯财经(前复权)"
    assert len(saved["bars"]) == 2
    assert saved["bars"][-1] == ["2026-12-23", 10.3, 10.9, 10.2, 10.75, 1600.0]

    us_batch = {
        "market": "us",
        "trade_date": "2026-12-23",
        "resonance_results": [{"symbol": "BRK.B"}, {"symbol": "MISS"}],
    }
    with patch.object(
        daily_screener.livermore_sync,
        "fetch_yfinance_ohlcv_batch",
        return_value={"BRK-B": sample_df},
    ):
        us_info = daily_screener.export_kline_snapshots("us", tmp_path, us_batch, max_bars=420)
    assert us_info == {"requested": 2, "exported": 1, "failed": 1}
    us_saved = json.loads((tmp_path / "us/kline/BRK.B.json").read_text(encoding="utf-8"))
    assert us_saved["s"] == "BRK.B"
    assert us_saved["src"] == "yfinance (复权)"
    assert len(us_saved["bars"]) == 2
