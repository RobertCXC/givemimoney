"""Automated tests for 30-day rolling screening appearance tracking."""

from __future__ import annotations

import csv
import io
from datetime import date, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from backend.db import Database
from backend.main import create_app


def _make_row(
    code: str,
    name: str,
    trade_date: str | None = None,
    pattern_tag: str = "放量突破",
    rs_score: float = 80.0,
    market: str = "ashare",
) -> dict[str, object]:
    key = "code" if market == "ashare" else "symbol"
    row: dict[str, object] = {
        key: code,
        "name": name,
        "close": 20.0,
        "change_pct": 2.5,
        "rs_score": rs_score,
        "pattern_tag": pattern_tag,
        "stop_loss_7pct": 18.6,
    }
    if trade_date is not None:
        row["trade_date"] = trade_date
    return row


def test_appearance_deduplication_window_and_point_in_time(tmp_path: Path) -> None:
    app = create_app(db_path=tmp_path / "appear.db", seed_csv=False)
    db: Database = app.state.db
    client = TestClient(app)

    # 31 days before 2026-12-23 -> 2026-11-22 (MUST be excluded from 30-day window 11-24..12-23)
    db.create_run(
        market="ashare",
        strategy="stage2",
        params={"strategy": "stage2"},
        created_at="2026-11-22T20:00:00+08:00",
        results=[_make_row("600428", "中远海特", trade_date="2026-11-22")],
    )

    # Exactly 30th day inclusive (window_start = 2026-11-24)
    db.create_run(
        market="ashare",
        strategy="stage2",
        params={"strategy": "stage2"},
        created_at="2026-11-24T20:00:00+08:00",
        results=[_make_row("600428", "中远海特", trade_date="2026-11-24")],
    )

    # Weekend rerun deduplication: Saturday & Sunday runs both report Friday 2026-12-18
    db.create_run(
        market="ashare",
        strategy="stage2",
        params={"strategy": "stage2"},
        created_at="2026-12-19T12:00:00+08:00",
        results=[_make_row("600428", "中远海特", trade_date="2026-12-18")],
    )
    b_sun, _ = db.create_batch(
        market="ashare",
        strategies=["stage2", "vcp"],
        params={},
        created_at="2026-12-20T22:00:00+08:00",
        run_payloads=[
            {
                "market": "ashare",
                "strategy": "stage2",
                "params": {},
                "results": [
                    _make_row("600428", "中远海特", trade_date="2026-12-18"),
                    _make_row("000001", "平安银行", trade_date="2026-12-18"),
                ],
            },
            {
                "market": "ashare",
                "strategy": "vcp",
                "params": {},
                "results": [
                    _make_row("600428", "中远海特", trade_date="2026-12-18", pattern_tag="VCP临界潜伏"),
                ],
            },
        ],
    )

    # Empty completed day (2026-12-21): breaks streak for stocks missing on 12-21, increments denominator
    db.create_run(
        market="ashare",
        strategy="stage2",
        params={},
        created_at="2026-12-21T20:00:00+08:00",
        results=[],
    )

    # Failed run on 2026-12-22 MUST be ignored
    db.create_run(
        market="ashare",
        strategy="stage2",
        params={},
        status="failed",
        created_at="2026-12-22T20:00:00+08:00",
        results=[_make_row("600428", "中远海特", trade_date="2026-12-22")],
    )

    # Latest day 2026-12-23: multi-strategy batch + standalone rerun of same strategy
    b_latest, _ = db.create_batch(
        market="ashare",
        strategies=["stage2", "livermore"],
        params={},
        created_at="2026-12-23T20:00:00+08:00",
        run_payloads=[
            {
                "market": "ashare",
                "strategy": "stage2",
                "params": {},
                "results": [
                    _make_row("600428", "中远海特", trade_date="2026-12-23"),
                    _make_row("300750", "宁德时代", trade_date="2026-12-23"),
                ],
            },
            {
                "market": "ashare",
                "strategy": "livermore",
                "params": {},
                "results": [_make_row("600428", "中远海特", trade_date="2026-12-23")],
            },
        ],
    )

    # Inspect latest batch detail
    detail = client.get(f"/api/batches/{b_latest}").json()
    meta = detail["appearance_meta"]
    assert meta["window_start"] == "2026-11-24"
    assert meta["window_end"] == "2026-12-23"
    # Observed days: 11-24, 12-18, 12-21 (empty), 12-23 => 4 (11-22 out of window, 12-22 failed)
    assert meta["observed_days_30d"] == 4

    by_code = {r["code"]: r["appearance_30d"] for r in detail["resonance_results"]}
    app_600428 = by_code["600428"]
    # Appeared on 11-24, 12-18 (deduped across sat+sun), 12-23 (deduped across 2 strats) => 3 days
    assert app_600428["days_30d"] == 3
    assert app_600428["observed_days_30d"] == 4
    # Distinct (date, strategy): (11-24, stage2), (12-18, stage2), (12-18, vcp), (12-23, stage2), (12-23, livermore) => 5
    assert app_600428["strategy_hits_30d"] == 5
    assert app_600428["distinct_strategies_30d"] == 3
    assert app_600428["streak_days"] == 1  # empty 12-21 broke the streak
    assert app_600428["first_seen"] == "2026-11-24"
    assert app_600428["last_seen"] == "2026-12-23"
    assert app_600428["is_first_appearance"] is False

    app_300750 = by_code["300750"]
    assert app_300750["days_30d"] == 1
    assert app_300750["is_first_appearance"] is True
    assert app_300750["streak_days"] == 1

    # Point-in-time historical batch (2026-12-20): window slides to 2026-11-21..2026-12-20
    # So 11-22 IS included here, while future 12-21 and 12-23 are excluded!
    hist_detail = client.get(f"/api/batches/{b_sun}").json()
    assert hist_detail["appearance_meta"]["window_start"] == "2026-11-21"
    assert hist_detail["appearance_meta"]["window_end"] == "2026-12-20"
    assert hist_detail["appearance_meta"]["observed_days_30d"] == 3
    hist_by_code = {r["code"]: r["appearance_30d"] for r in hist_detail["resonance_results"]}
    assert hist_by_code["600428"]["days_30d"] == 3
    assert hist_by_code["600428"]["streak_days"] == 3  # 11-22, 11-24, 12-18 all observed

    # Timeline endpoint
    tl_resp = client.get(
        "/api/stocks/appearances?market=ashare&symbol=600428.SH&as_of=2026-12-23&days=30"
    )
    assert tl_resp.status_code == 200
    tl = tl_resp.json()
    assert tl["symbol"] == "600428"
    assert tl["summary"]["days_30d"] == 3
    assert [d["date"] for d in tl["daily_history"]] == ["2026-12-23", "2026-12-18", "2026-11-24"]
    assert len(tl["daily_history"][0]["runs"]) == 2
    assert len(tl["daily_history"][1]["runs"]) == 2

    # CSV export flattens appearance_30d instead of dumping a dict repr
    csv_resp = client.get(f"/api/batches/{b_latest}/export?format=csv&min_hits=1")
    assert csv_resp.status_code == 200
    reader = list(csv.DictReader(io.StringIO(csv_resp.text.lstrip("\ufeff"))))
    assert "appearance_30d" not in reader[0]
    row_600428 = next(r for r in reader if r["code"] == "600428")
    assert row_600428["appear_days_30d"] == "3"
    assert row_600428["appear_observed_days_30d"] == "4"
    assert row_600428["appear_strategy_hits_30d"] == "5"


def test_us_mixed_null_trade_date_batch_and_theme_symbol_matching(tmp_path: Path) -> None:
    app = create_app(db_path=tmp_path / "us_theme.db", seed_csv=False)
    db: Database = app.state.db
    client = TestClient(app)

    today = date.today()
    day1 = (today - timedelta(days=2)).isoformat()
    day2 = today.isoformat()
    day1_iso = f"{day1}T22:00:00+08:00"
    day2_iso = f"{day2}T22:00:00+08:00"

    # Mixed trade_date batch: stage2 has NULL trade_date, vcp has explicit trade_date = day1
    db.create_batch(
        market="us",
        strategies=["stage2", "vcp"],
        params={},
        created_at=day1_iso,
        run_payloads=[
            {
                "market": "us",
                "strategy": "stage2",
                "params": {},
                "results": [_make_row("BRK.B", "Berkshire Hathaway", trade_date=None, market="us")],
            },
            {
                "market": "us",
                "strategy": "vcp",
                "params": {},
                "results": [_make_row("BRK.B", "Berkshire Hathaway", trade_date=day1, market="us")],
            },
        ],
    )

    # Batch on day2 with trade_date = day2 - 1 (simulating yfinance lag!) while previous day1 had day1
    run_id = db.create_run(
        market="us",
        strategy="livermore",
        params={},
        created_at=day2_iso,
        results=[_make_row("BRK.B", "Berkshire Hathaway", trade_date=None, market="us")],
    )

    run_detail = client.get(f"/api/runs/{run_id}").json()
    assert run_detail["appearance_meta"]["observed_days_30d"] == 2
    brk_stats = run_detail["results"][0]["appearance_30d"]
    assert brk_stats["days_30d"] == 2
    assert brk_stats["streak_days"] == 2
    assert brk_stats["strategy_hits_30d"] == 3  # (day1, stage2), (day1, vcp), (day2, livermore)

    # Single-run CSV export also flattens appearance stats
    run_csv = client.get(f"/api/runs/{run_id}/export?format=csv")
    assert run_csv.status_code == 200
    rows = list(csv.DictReader(io.StringIO(run_csv.text.lstrip("\ufeff"))))
    assert "appearance_30d" not in rows[0]
    assert rows[0]["appear_days_30d"] == "2"

    # Theme stock pool uses BRK.B.US and must still match run_results symbol BRK.B
    theme = db.create_theme(name="价值龙头", market="US")
    db.batch_add_stocks_to_theme(
        theme_id=theme["id"],
        items=[
            {"symbol": "BRK.B.US", "name": "Berkshire Hathaway", "market": "US"},
            {"symbol": "NVDA.US", "name": "NVIDIA", "market": "US"},
        ],
    )
    theme_stocks = client.get(f"/api/themes/{theme['id']}/stocks").json()
    by_sym = {s["symbol"]: s["appearance_30d"] for s in theme_stocks}
    assert by_sym["BRK.B.US"]["days_30d"] == 2
    assert by_sym["BRK.B.US"]["observed_days_30d"] == 2
    assert by_sym["NVDA.US"]["days_30d"] == 0
    assert by_sym["NVDA.US"]["observed_days_30d"] == 2
