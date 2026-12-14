"""Automated tests for FastAPI backend, SQLite store, SSE task flow, and CLI compatibility."""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

from fastapi.testclient import TestClient

from backend.main import create_app


PROJECT_ROOT = Path(__file__).resolve().parent.parent


def test_cli_backward_compatibility() -> None:
    for script in ("ashare_screener.py", "livermore_sync.py"):
        res = subprocess.run(
            [sys.executable, str(PROJECT_ROOT / script), "--help"],
            capture_output=True,
            text=True,
            check=False,
        )
        assert res.returncode == 0, f"{script} --help failed: {res.stderr}"
        assert "--strategy" in res.stdout


def test_seed_list_detail_export_and_delete(tmp_path: Path) -> None:
    app = create_app(db_path=tmp_path / "test.db", seed_csv=True)
    client = TestClient(app)

    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    runs_resp = client.get("/api/runs")
    assert runs_resp.status_code == 200
    runs = runs_resp.json()
    assert len(runs) == 1
    run_id = runs[0]["id"]
    assert runs[0]["market"] == "ashare"
    assert runs[0]["result_count"] >= 1

    detail_resp = client.get(f"/api/runs/{run_id}")
    assert detail_resp.status_code == 200
    detail = detail_resp.json()
    assert len(detail["results"]) == runs[0]["result_count"]
    assert len(detail["funnel_steps"]) >= 1

    csv_resp = client.get(f"/api/runs/{run_id}/export?format=csv")
    assert csv_resp.status_code == 200
    assert "code,name" in csv_resp.text

    codes_resp = client.get(f"/api/runs/{run_id}/export?format=codes")
    assert codes_resp.status_code == 200
    assert "002832" in codes_resp.text

    del_resp = client.delete(f"/api/runs/{run_id}")
    assert del_resp.status_code == 200
    assert client.get(f"/api/runs/{run_id}").status_code == 404


def test_longbridge_status_and_dry_run_sync(tmp_path: Path) -> None:
    app = create_app(db_path=tmp_path / "lb.db", seed_csv=False)
    run_id = app.state.db.create_run(
        market="us",
        strategy="stage2",
        params={"strategy": "stage2"},
        results=[
            {
                "symbol": "PLTR",
                "longbridge_symbol": "PLTR.US",
                "name": "Palantir Technologies",
                "close": 75.5,
                "change_pct": 3.2,
                "rs_score": 88.4,
                "pct_from_52w_high": -1.2,
                "relative_volume_10d": 1.8,
                "pattern_tag": "放量突破",
                "stop_loss_7pct": 70.22,
            }
        ],
    )
    client = TestClient(app)

    status_resp = client.get("/api/longbridge/status")
    assert status_resp.status_code == 200
    status_data = status_resp.json()
    assert "sdk_installed" in status_data
    assert "LONGBRIDGE_APP_SECRET" not in json.dumps(status_data)

    sync_resp = client.post(
        "/api/longbridge/sync",
        json={
            "run_id": run_id,
            "group_name": "Livermore",
            "top_n": 10,
            "dry_run": True,
        },
    )
    assert sync_resp.status_code == 200
    sync_data = sync_resp.json()
    assert sync_data["dry_run"] is True
    assert sync_data["symbols"] == ["PLTR.US"]
    assert sync_data["count"] == 1


def test_background_task_and_sse_stream(tmp_path: Path, monkeypatch) -> None:
    import backend.task_manager as tm_mod

    def fake_ashare(params, emit, cancel_event):
        emit("拉取全市场快照", 20.0, 0, 10, 0, "模拟拉取快照...")
        time.sleep(0.05)
        emit("历史日线精筛", 80.0, 10, 10, 1, "模拟精筛完成")
        return {
            "market": "ashare",
            "strategy": params.strategy,
            "params": params.model_dump(),
            "data_source": "Mock源",
            "duration_sec": 0.1,
            "stats": {
                "funnel_steps": [{"name": "总计", "count": 10, "dropped": 0, "note": ""}],
                "pattern_counts": [{"tag": "放量突破", "count": 1}],
            },
            "results": [
                {
                    "code": "002032",
                    "name": "苏泊尔",
                    "board": "深主板",
                    "close": 56.07,
                    "change_pct": 6.13,
                    "rs_score": 35.47,
                    "pattern_tag": "放量突破",
                    "stop_loss_7pct": 52.15,
                }
            ],
        }

    monkeypatch.setattr(tm_mod, "execute_ashare_screening", fake_ashare)

    app = create_app(db_path=tmp_path / "task.db", seed_csv=False)
    client = TestClient(app)

    start_resp = client.post(
        "/api/runs",
        json={"market": "ashare", "ashare_params": {"strategy": "stage2", "scan_limit": 10}},
    )
    assert start_resp.status_code == 202
    task_id = start_resp.json()["task_id"]

    events = []
    with client.stream("GET", f"/api/tasks/{task_id}/events") as stream:
        for line in stream.iter_lines():
            if line.startswith("data: "):
                events.append(json.loads(line[6:]))

    assert len(events) >= 1
    final_evt = events[-1]
    assert final_evt["status"] == "completed"
    assert final_evt["run_id"] is not None

    detail = client.get(f"/api/runs/{final_evt['run_id']}").json()
    assert detail["result_count"] == 1
    assert detail["results"][0]["code"] == "002032"
