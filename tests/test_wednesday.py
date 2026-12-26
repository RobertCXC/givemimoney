"""Unit & API tests for the '周三见' Wednesday turnover amount breakout screener."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock
import pandas as pd
from fastapi.testclient import TestClient

import ashare_screener
from backend.main import create_app
from backend.services import wednesday_service


def _make_kline_df(
    amt_mon: float,
    amt_tue: float,
    amt_wed: float,
    vol_mon: float = 1000.0,
    vol_tue: float = 1000.0,
    vol_wed: float = 1000.0,
    high_prev: float = 10.2,
    high_mon: float = 10.6,
    high_tue: float = 10.9,
    high_wed: float = 11.3,
) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {"date": "2026-12-18", "open": 10.0, "close": 10.0, "high": high_prev, "low": 9.8, "volume": 1000.0, "amount": 1e8},
            {"date": "2026-12-21", "open": 10.0, "close": 10.5, "high": high_mon, "low": 9.9, "volume": vol_mon, "amount": amt_mon},
            {"date": "2026-12-22", "open": 10.5, "close": 10.8, "high": high_tue, "low": 10.4, "volume": vol_tue, "amount": amt_tue},
            {"date": "2026-12-23", "open": 10.8, "close": 11.2, "high": high_wed, "low": 10.7, "volume": vol_wed, "amount": amt_wed},
        ]
    )


def test_wednesday_screening_by_amount_and_exclusions(monkeypatch, tmp_path: Path):
    raw_rows = [
        {"code": "600001", "tx_symbol": "sh600001", "em_secid": "1.600001", "name": "主板重合", "board": "沪主板", "state": "", "mcap_yuan": 1e10},
        {"code": "600002", "tx_symbol": "sh600002", "em_secid": "1.600002", "name": "周一未新高", "board": "沪主板", "state": "", "mcap_yuan": 1e10},
        {"code": "300001", "tx_symbol": "sz300001", "em_secid": "0.300001", "name": "创业仅周二", "board": "创业板", "state": "", "mcap_yuan": 1e10},
        {"code": "688001", "tx_symbol": "sh688001", "em_secid": "1.688001", "name": "科创仅周三", "board": "科创板", "state": "", "mcap_yuan": 1e10},
        {"code": "000001", "tx_symbol": "sz000001", "em_secid": "0.000001", "name": "*ST风险", "board": "深主板", "state": "", "mcap_yuan": 1e10},
        {"code": "830001", "tx_symbol": "bj830001", "em_secid": "0.830001", "name": "北交测试", "board": "北交所", "state": "", "mcap_yuan": 1e10},
    ]

    # Note: 600001 has shrinking share volume (5000 -> 4000 -> 3000) but rising turnover amount (5e8 -> 7e8 -> 8e8),
    # and does NOT require high_wed > high_tue > high_mon (e.g. high_tue < high_mon, high_wed < high_tue is fine).
    # 600002 has rising turnover (5.5e8 -> 8e8 -> 9e8) but mon_high <= prev_high, so excluded from Monday pool.
    kline_map = {
        "sh000001": _make_kline_df(1e11, 1e11, 1e11),
        "sh600001": _make_kline_df(
            5e8, 7e8, 8e8,
            vol_mon=5000.0, vol_tue=4000.0, vol_wed=3000.0,
            high_prev=10.2, high_mon=10.6, high_tue=10.4, high_wed=10.3,
        ),
        "sh600002": _make_kline_df(
            5.5e8, 8e8, 9e8,
            high_prev=10.8, high_mon=10.8, high_tue=11.0, high_wed=11.2,
        ),
        "sz300001": _make_kline_df(6e8, 9e8, 4e8, vol_mon=9000.0, vol_tue=5000.0, vol_wed=12000.0),
        "sh688001": _make_kline_df(4e8, 3e8, 6e8),
        "sz000001": _make_kline_df(9e8, 12e8, 15e8),  # ST excluded
        "bj830001": _make_kline_df(9e8, 12e8, 15e8),  # BSE excluded
    }

    monkeypatch.setattr("ashare_screener.fetch_tencent_snapshot", lambda min_day_amount_yuan=0.0: raw_rows)
    monkeypatch.setattr(
        "ashare_screener.fetch_kline_tencent",
        lambda sym, days=40: kline_map.get(sym),
    )
    monkeypatch.setattr(
        "ashare_screener.fetch_kline_with_fallback",
        lambda item, days=20, cancel_event=None: (item, kline_map.get(item["tx_symbol"]), "tx"),
    )

    res = wednesday_service.execute_wednesday_screening(use_proxy=False, workers=2)

    assert res["mon_date"] == "2026-12-21"
    assert res["tue_date"] == "2026-12-22"
    assert res["wed_date"] == "2026-12-23"
    assert res["stats"]["universe_count"] == 4
    assert res["stats"]["monday_top_count"] == 4
    assert res["stats"]["monday_pool_count"] == 3  # 600002 excluded since mon_high <= prev_high
    assert [r["code"] for r in res["overlap_pool"]] == ["600001"]
    assert res["overlap_pool"][0]["mon_amount"] == 5e8
    assert res["overlap_pool"][0]["mon_amount_rank"] == 3  # ranked behind 300001 (6e8) and 600002 (5.5e8)
    assert res["overlap_pool"][0]["prev_high"] == 10.2
    assert res["overlap_pool"][0]["mon_high"] == 10.6
    assert res["overlap_pool"][0]["tue_vs_mon_ratio"] == 1.4
    assert res["overlap_pool"][0]["wed_vs_mon_ratio"] == 1.6
    assert sorted(r["code"] for r in res["tuesday_pool"]) == ["300001", "600001"]
    assert sorted(r["code"] for r in res["wednesday_pool"]) == ["600001", "688001"]


def test_fetch_kline_tencent_uses_exact_amount_row8(monkeypatch):
    payload = {
        "code": 0,
        "data": {
            "sh688981": {
                "day": [
                    ["2026-12-24", "111.62", "113.50", "113.59", "109.50", "30630174.00", {}, "1.53", "342925.93", "0.00", "0.00"],
                ]
            }
        },
    }
    mock_resp = MagicMock(status_code=200)
    mock_resp.json.return_value = payload
    mock_sess = MagicMock()
    mock_sess.get.return_value = mock_resp
    monkeypatch.setattr(ashare_screener, "_get_thread_session", lambda: mock_sess)

    df = ashare_screener.fetch_kline_tencent("sh688981", days=5)
    assert df is not None
    assert len(df) == 1
    assert abs(float(df["amount"].iloc[0]) - 342925.93 * 10000.0) < 1e-3


def test_wednesday_api_and_export(tmp_path: Path):
    app = create_app(db_path=tmp_path / "test.db", seed_csv=False)
    client = TestClient(app)

    assert client.get("/api/wednesday/latest").json() is None

    run_id = app.state.db.save_wednesday_run(
        {
            "week_monday": "2026-12-21",
            "mon_date": "2026-12-21",
            "tue_date": "2026-12-22",
            "wed_date": "2026-12-23",
            "data_source": "腾讯财经",
            "duration_sec": 3.2,
            "stats": {"universe_count": 5000, "monday_top_count": 1000, "overlap_count": 1},
            "available_weeks": [],
            "overlap_pool": [
                {
                    "code": "600001",
                    "symbol": "600001.SH",
                    "tx_symbol": "sh600001",
                    "name": "主板重合",
                    "board": "沪主板",
                    "close": 11.2,
                    "change_pct": 3.7,
                    "mon_date": "2026-12-21",
                    "tue_date": "2026-12-22",
                    "wed_date": "2026-12-23",
                    "mon_amount_rank": 10,
                    "mon_amount": 500000000,
                    "tue_amount": 700000000,
                    "wed_amount": 800000000,
                    "tue_vs_mon_ratio": 1.4,
                    "wed_vs_mon_ratio": 1.6,
                    "mon_change_pct": 1.0,
                    "tue_change_pct": 2.0,
                    "wed_change_pct": 3.7,
                    "in_tuesday_pool": True,
                    "in_wednesday_pool": True,
                    "mcap_yi": 100.0,
                }
            ],
            "tuesday_pool": [],
            "wednesday_pool": [],
        }
    )

    latest = client.get("/api/wednesday/latest")
    assert latest.status_code == 200
    assert latest.json()["id"] == run_id
    assert len(latest.json()["overlap_pool"]) == 1

    csv_resp = client.get(f"/api/wednesday/{run_id}/export?pool=overlap&format=csv")
    assert csv_resp.status_code == 200
    assert "mon_amount_rank" in csv_resp.text
    assert "600001" in csv_resp.text

    codes_resp = client.get(f"/api/wednesday/{run_id}/export?pool=overlap&format=codes")
    assert codes_resp.status_code == 200
    assert codes_resp.text.strip() == "600001"


def test_daily_wednesday_script(monkeypatch, tmp_path: Path):
    from scripts import daily_wednesday

    monkeypatch.setattr(
        "scripts.daily_wednesday.execute_wednesday_screening",
        lambda **kwargs: {
            "week_monday": "2026-12-21",
            "mon_date": "2026-12-21",
            "tue_date": "2026-12-22",
            "wed_date": "2026-12-23",
            "available_weeks": [],
            "data_source": "腾讯财经",
            "duration_sec": 1.2,
            "stats": {
                "universe_count": 5000,
                "monday_top_count": 1000,
                "tuesday_pool_count": 1,
                "wednesday_pool_count": 1,
                "overlap_count": 1,
            },
            "overlap_pool": [{"code": "600001", "name": "主板重合", "board": "沪主板", "mon_amount_rank": 1, "close": 11.2, "tue_vs_mon_ratio": 1.4, "wed_vs_mon_ratio": 1.6}],
            "tuesday_pool": [],
            "wednesday_pool": [],
        },
    )
    monkeypatch.setattr(
        "ashare_screener.fetch_kline_with_fallback",
        lambda item, days=420, cancel_event=None: (item, _make_kline_df(5e8, 7e8, 8e8), "tx"),
    )

    data_dir = tmp_path / "data"
    rc = daily_wednesday.main(["--data-dir", str(data_dir), "--skip-holiday-check"])
    assert rc == 0
    assert (data_dir / "wednesday" / "2026-12-21.json").is_file()
    assert (data_dir / "wednesday_manifest.json").is_file()
    assert (data_dir / "ashare" / "kline" / "600001.json").is_file()


def test_core_theme_noise_filtering():
    assert wednesday_service._is_noise_theme("安徽板块") is True
    assert wednesday_service._is_noise_theme("融资融券") is True
    assert wednesday_service._is_noise_theme("专精特新") is True
    assert wednesday_service._is_noise_theme("有色金属") is False
    assert wednesday_service._is_noise_theme("磁性材料") is False


def test_wednesday_two_phase_pruning_skips_low_turnover(monkeypatch):
    """Verify two-phase pruning skips tail stocks whose Wed turnover <= 98% of sample Mon Top1000 floor."""
    # Build 1700 valid stocks:
    # - Top 1400 by Wednesday amount_yuan (20e8 down to 6.01e8):
    #   each has mon_amount = 10e8 (for first 1000) or 3e8 (for next 400), so mon_floor = 10e8.
    #   Index 0 qualifies for overlap_pool (mon=10e8, tue=12e8, wed=20e8).
    # - Remaining 300:
    #   5 stocks have wed_amount = 9.9e8 (> 10e8 * 0.98) -> not pruned, fetched in phase 2 (Wait: phase1 top 1400 must have >= 9.9e8 if sorted desc!)
    # So give phase1 top 1400 wed_amount from 20e8 down to 9.85e8 (and mon_amount = 10e8 for first 1000, 3e8 for 1000..1399),
    # then rest[0:5] have wed_amount = 9.82e8 (> 9.8e8 cutoff -> fetched in phase 2),
    # and rest[5:300] have wed_amount = 2e8 (<= 9.8e8 cutoff -> pruned!).
    raw_rows = []
    kline_map = {"sh000001": _make_kline_df(1e11, 1e11, 1e11)}
    for i in range(1700):
        code = f"{600000 + i:06d}"
        tx_sym = f"sh{code}"
        if i < 1400:
            wed_amt = 20e8 - i * ((20e8 - 9.85e8) / 1399.0)
            mon_amt = 10e8 if i < 1000 else 3e8
            tue_amt = mon_amt * 1.2 if i == 0 else mon_amt * 0.8
        elif i < 1405:
            wed_amt = 9.82e8
            mon_amt = 3e8
            tue_amt = 2e8
        else:
            wed_amt = 2e8
            mon_amt = 50e8  # Even if Mon was huge, Wed=2e8 can never satisfy wed > mon >= 10e8
            tue_amt = 60e8

        raw_rows.append(
            {
                "code": code,
                "tx_symbol": tx_sym,
                "em_secid": f"1.{code}",
                "name": f"测试{code}",
                "board": "沪主板",
                "state": "",
                "amount_yuan": wed_amt,
                "mcap_yuan": 1e10,
            }
        )
        kline_map[tx_sym] = _make_kline_df(mon_amt, tue_amt, wed_amt)

    fetched_codes: list[str] = []

    def _fake_kline(item, days=20, cancel_event=None):
        fetched_codes.append(item["code"])
        assert days == 12  # current week optimization
        return item, kline_map.get(item["tx_symbol"]), "tx"

    monkeypatch.setattr("ashare_screener.fetch_tencent_snapshot", lambda min_day_amount_yuan=0.0: raw_rows)
    monkeypatch.setattr("ashare_screener.fetch_kline_tencent", lambda sym, days=40: kline_map.get(sym))
    monkeypatch.setattr("ashare_screener.fetch_kline_with_fallback", _fake_kline)

    res = wednesday_service.execute_wednesday_screening(use_proxy=False, workers=4)
    assert res["stats"]["universe_count"] == 1700
    assert res["stats"]["pruned_count"] == 295
    assert res["stats"]["kline_fetched"] == 1405
    assert len(fetched_codes) == 1405
    assert [r["code"] for r in res["overlap_pool"]] == ["600000"]



