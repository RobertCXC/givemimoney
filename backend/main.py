"""FastAPI entrypoint for the A-share & US stock screener web dashboard."""

from __future__ import annotations

import asyncio
import csv
import io
import json
from pathlib import Path
from typing import AsyncGenerator

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

import livermore_sync
from backend.db import Database, DEFAULT_DB_PATH, PROJECT_ROOT
from backend.schemas import (
    CreateRunRequest,
    KlineResponse,
    LongbridgeStatusResponse,
    LongbridgeSyncRequest,
    LongbridgeSyncResponse,
    RunDetail,
    RunSummary,
    TaskStatusResponse,
)
from backend.services.kline_service import get_kline_data
from backend.services.longbridge_service import (
    get_longbridge_status,
    sync_run_to_longbridge,
)
from backend.task_manager import TaskManager


load_dotenv(PROJECT_ROOT / ".env", override=False)


def create_app(db_path: Path | str = DEFAULT_DB_PATH, seed_csv: bool = True) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    db = Database(db_path=db_path)
    if seed_csv:
        db.seed_from_existing_csv()
    task_manager = TaskManager(db=db)

    app = FastAPI(
        title="GiveMiMoney 选股交易看板 API",
        version="1.0.0",
        description="A 股 + 美股 Stage 2 / 利弗莫尔趋势选股 Web 后端服务",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.state.db = db
    app.state.task_manager = task_manager

    @app.get("/api/health")
    def health() -> dict[str, object]:
        lb = get_longbridge_status()
        return {
            "status": "ok",
            "yfinance_installed": livermore_sync.yf is not None,
            "longbridge_installed": lb["sdk_installed"],
            "longbridge_configured": lb["configured"],
        }

    @app.get("/api/tasks/active", response_model=TaskStatusResponse | None)
    def get_active_task() -> dict[str, object] | None:
        return task_manager.get_active_task()

    @app.post("/api/runs", response_model=TaskStatusResponse, status_code=202)
    def create_run_task(req: CreateRunRequest) -> dict[str, object]:
        try:
            return task_manager.start_task(
                market=req.market,
                ashare_params=req.ashare_params,
                us_params=req.us_params,
            )
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/tasks/{task_id}", response_model=TaskStatusResponse)
    def get_task_status(task_id: str) -> dict[str, object]:
        payload = task_manager.get_task(task_id)
        if payload is None:
            raise HTTPException(status_code=404, detail="任务不存在")
        return payload

    @app.post("/api/tasks/{task_id}/cancel", response_model=TaskStatusResponse)
    def cancel_task(task_id: str) -> dict[str, object]:
        payload = task_manager.cancel_task(task_id)
        if payload is None:
            raise HTTPException(status_code=404, detail="任务不存在")
        return payload

    @app.get("/api/tasks/{task_id}/events")
    async def stream_task_events(task_id: str) -> StreamingResponse:
        loop = asyncio.get_running_loop()
        queue = task_manager.subscribe(task_id, loop)
        if queue is None:
            raise HTTPException(status_code=404, detail="任务不存在")

        async def event_generator() -> AsyncGenerator[str, None]:
            try:
                while True:
                    try:
                        payload = await asyncio.wait_for(queue.get(), timeout=15.0)
                        yield f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
                        if payload.get("status") in ("completed", "failed", "cancelled"):
                            break
                    except asyncio.TimeoutError:
                        yield ": keep-alive\n\n"
            finally:
                task_manager.unsubscribe(task_id, queue)

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.get("/api/runs", response_model=list[RunSummary])
    def list_runs(
        limit: int = Query(default=50, ge=1, le=200),
        market: str | None = Query(default=None),
    ) -> list[dict[str, object]]:
        return db.list_runs(limit=limit, market=market)

    @app.get("/api/runs/{run_id}", response_model=RunDetail)
    def get_run_detail(run_id: int) -> dict[str, object]:
        detail = db.get_run_detail(run_id)
        if detail is None:
            raise HTTPException(status_code=404, detail="运行记录不存在")
        return detail

    @app.delete("/api/runs/{run_id}")
    def delete_run(run_id: int) -> dict[str, bool]:
        deleted = db.delete_run(run_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="运行记录不存在")
        return {"deleted": True}

    @app.get("/api/runs/{run_id}/export")
    def export_run(
        run_id: int,
        fmt: str = Query(default="csv", alias="format", pattern="^(csv|codes)$"),
    ) -> StreamingResponse:
        detail = db.get_run_detail(run_id)
        if detail is None:
            raise HTTPException(status_code=404, detail="运行记录不存在")

        results = detail.get("results") or []
        market = detail["market"]
        strategy = detail["strategy"]

        if fmt == "codes":
            codes = [str(r.get("code") or r.get("symbol") or "") for r in results]
            codes = [c for c in codes if c]
            text = "\n".join(codes) + ("\n" if codes else "")
            filename = f"{market}_{strategy}_run{run_id}_codes.txt"
            return StreamingResponse(
                io.BytesIO(text.encode("utf-8")),
                media_type="text/plain; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="{filename}"'},
            )

        buf = io.StringIO()
        if results:
            fieldnames = list(results[0].keys())
            writer = csv.DictWriter(buf, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(results)
        csv_bytes = buf.getvalue().encode("utf-8-sig")
        filename = f"{market}_{strategy}_run{run_id}.csv"
        return StreamingResponse(
            io.BytesIO(csv_bytes),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @app.get("/api/kline/{market}/{symbol}", response_model=KlineResponse)
    def get_kline(market: str, symbol: str) -> dict[str, object]:
        try:
            return get_kline_data(market=market, symbol=symbol)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.get("/api/longbridge/status", response_model=LongbridgeStatusResponse)
    def longbridge_status() -> dict[str, object]:
        return get_longbridge_status()

    @app.post("/api/longbridge/sync", response_model=LongbridgeSyncResponse)
    def longbridge_sync(req: LongbridgeSyncRequest) -> dict[str, object]:
        detail = db.get_run_detail(req.run_id)
        if detail is None:
            raise HTTPException(status_code=404, detail="运行记录不存在")
        try:
            return sync_run_to_longbridge(
                run_detail=detail,
                group_name=req.group_name,
                top_n=req.top_n,
                dry_run=req.dry_run,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    # Mount built React SPA if frontend/dist exists
    dist_dir = PROJECT_ROOT / "frontend" / "dist"
    if dist_dir.is_dir():
        assets_dir = dist_dir / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        def serve_spa(full_path: str) -> FileResponse:
            if full_path.startswith("api/"):
                raise HTTPException(status_code=404, detail="Not Found")
            candidate = dist_dir / full_path
            if full_path and candidate.is_file():
                return FileResponse(str(candidate))
            return FileResponse(str(dist_dir / "index.html"))

    return app


app = create_app()
