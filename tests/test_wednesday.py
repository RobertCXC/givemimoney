"""Unit & API tests for the '周三见' Wednesday volume breakout screener."""

from __future__ import annotations

from pathlib import Path
import pandas as pd
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.services import wednesday_service


def _make_kline_df(vol_mon: float, vol_tue: float, vol_wed: float) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {"date": "2026-12-18", "open": 10.0, "close": 10.0, "high": 10.2, "low": 9.8, "volume": 1000.0, "amount": 1e6},
            {"date": "2026-12-21", "open": 10.0, "close": 10.5, "high": 10.6, "low": 9.9, "volume": vol_mon, "amount": vol_mon * 1000},
            {"date": "2026-12-22", "open": 10.5, "close": 10.8, "high": 10.9, "low": 10.4, "volume": vol_tue, "amount": vol_tue * 1000},
            {"date": "2026-12-23", "open": 10.8, "close": 11.2, "high": 11.3, "low": 10.7, "volume": vol_wed, "amount": vol_wed * 1000},
        ]
    )


def test_wednesday_screening_logic_and_exclusions(monkeypatch, tmp_path: Path):
    raw_rows = [
        {"code": "600001", "tx_symbol": "sh600001", "em_secid": "1.600001", "name": "主板重合", "board": "沪主板", "state": "", "mcap_yuan": 1e10},
        {"code": "300001", "tx_symbol": "sz300001", "em_secid": "0.300001", "name": "创业仅周二", "board": "创业板", "state": "", "mcap_yuan": 1e10},
        {"code": "688001", "tx_symbol": "sh688001", "em_secid": "1.688001", "name": "科创仅周三", "board": "科创板", "state": "", "mcap_yuan": 1e10},
        {"code": "000001", "tx_symbol": "sz000001", "em_secid": "0.000001", "name": "*ST风险", "board": "深主板", "state": "", "mcap_yuan": 1e10},
        {"code": "830001", "tx_symbol": "bj830001", "em_secid": "0.830001", "name": "北交测试", "board": "北交所", "state": "", "mcap_yuan": 1e10},
    ]

    kline_map = {
        "sh000001": _make_kline_df(1e6, 1e6, 1e6),
        "sh600001": _make_kline_df(5000.0, 7000.0, 8000.0),  # Mon=5000, Tue>Mon, Wed>Mon -> overlap
        "sz300001": _make_kline_df(6000.0, 9000.0, 4000.0),  # Tue>Mon only
        "sh688001": _make_kline_df(4000.0, 3000.0, 6000.0),  # Wed>Mon only
        "sz000001": _make_kline_df(9999.0, 12000.0, 15000.0),  # ST excluded
        "bj830001": _make_kline_df(9999.0, 12000.0, 15000.0),  # BSE excluded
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
    assert res["stats"]["universe_count"] == 3
    assert [r["code"] for r in res["overlap_pool"]] == ["600001"]
    assert sorted(r["code"] for r in res["tuesday_pool"]) == ["300001", "600001"]
    assert sorted(r["code"] for r in res["wednesday_pool"]) == ["600001", "688001"]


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
                    "mon_vol_rank": 10,
                    "mon_vol": 5000,
                    "tue_vol": 7000,
                    "wed_vol": 8000,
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
            "overlap_pool": [{"code": "600001", "name": "主板重合", "board": "沪主板", "mon_vol_rank": 1, "close": 11.2, "tue_vs_mon_ratio": 1.4, "wed_vs_mon_ratio": 1.6}],
            "tuesday_pool": [],
            "wednesday_pool": [],
        },
    )
    monkeypatch.setattr(
        "ashare_screener.fetch_kline_with_fallback",
        lambda item, days=420, cancel_event=None: (item, _make_kline_df(5000.0, 7000.0, 8000.0), "tx"),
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


