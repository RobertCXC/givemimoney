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
from backend.db import Database, DEFAULT_DB_PATH, PROJECT_ROOT, UNSET
from backend.schemas import (
    BatchDetail,
    BatchSummary,
    CharacterType,
    CreateBatchRequest,
    CreateRunRequest,
    KlineResponse,
    LongbridgeStatusResponse,
    LongbridgeSyncRequest,
    LongbridgeSyncResponse,
    MarketType,
    RecognitionType,
    RelevanceType,
    RunDetail,
    RunSummary,
    StockAppearanceHistoryResponse,
    StockLookupResponse,
    StrategyInfo,
    TaskStatusResponse,
    ThemeCreateRequest,
    ThemeImportRequest,
    ThemeImportResponse,
    ThemeMarketType,
    ThemePushLongbridgeResponse,
    ThemeResponse,
    ThemeStockBatchCreateRequest,
    ThemeStockBatchCreateResponse,
    ThemeStockCreateRequest,
    ThemeStockItem,
    ThemeStockUpdateRequest,
    ThemeUpdateRequest,
    WednesdayRunDetail,
    WednesdayRunRequest,
)
from backend.services.kline_service import get_kline_data
from backend.services.longbridge_service import (
    get_longbridge_status,
    push_theme_to_longbridge,
    sync_batch_to_longbridge,
    sync_run_to_longbridge,
)
from backend.services.quote_lookup_service import lookup_stock, normalize_symbol
from backend.services.theme_import_service import parse_and_validate_themes
from backend.strategies.registry import list_strategies as registry_list_strategies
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

    @app.get("/api/strategies", response_model=list[StrategyInfo])
    def list_strategies_endpoint(
        market: MarketType | None = Query(default=None),
    ) -> list[dict[str, object]]:
        return [s.to_public_dict() for s in registry_list_strategies(market=market)]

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

    @app.post("/api/batches", response_model=TaskStatusResponse, status_code=202)
    def create_batch_task(req: CreateBatchRequest) -> dict[str, object]:
        try:
            return task_manager.start_batch_task(
                market=req.market,
                strategies=req.strategies,
                ashare_params=req.ashare_params,
                us_params=req.us_params,
            )
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/batches", response_model=list[BatchSummary])
    def list_batches(
        limit: int = Query(default=50, ge=1, le=200),
        market: str | None = Query(default=None),
    ) -> list[dict[str, object]]:
        return db.list_batches(limit=limit, market=market)

    @app.get("/api/batches/{batch_id}", response_model=BatchDetail)
    def get_batch_detail(batch_id: int) -> dict[str, object]:
        detail = db.get_batch_detail(batch_id)
        if detail is None:
            raise HTTPException(status_code=404, detail="批量运行记录不存在")
        return detail

    @app.delete("/api/batches/{batch_id}")
    def delete_batch(batch_id: int) -> dict[str, bool]:
        deleted = db.delete_batch(batch_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="批量运行记录不存在")
        return {"deleted": True}

    @app.get("/api/batches/{batch_id}/export")
    def export_batch(
        batch_id: int,
        fmt: str = Query(default="csv", alias="format", pattern="^(csv|codes)$"),
        min_hits: int = Query(default=1, ge=1, le=50),
    ) -> StreamingResponse:
        detail = db.get_batch_detail(batch_id)
        if detail is None:
            raise HTTPException(status_code=404, detail="批量运行记录不存在")

        results = [
            r
            for r in (detail.get("resonance_results") or [])
            if int(r.get("match_count") or 0) >= min_hits
        ]
        market = detail["market"]
        suffix = f"_hits{min_hits}" if min_hits > 1 else ""

        if fmt == "codes":
            codes = [str(r.get("code") or r.get("symbol") or "") for r in results]
            codes = [c for c in codes if c]
            text = "\n".join(codes) + ("\n" if codes else "")
            filename = f"{market}_batch{batch_id}{suffix}_codes.txt"
            return StreamingResponse(
                io.BytesIO(text.encode("utf-8")),
                media_type="text/plain; charset=utf-8",
                headers={"Content-Disposition": f'attachment; filename="{filename}"'},
            )

        buf = io.StringIO()
        if results:
            flat_rows: list[dict[str, object]] = []
            field_order: list[str] = []
            seen_fields: set[str] = set()
            for row in results:
                flat: dict[str, object] = {}
                for k, v in row.items():
                    if k in ("strategy_patterns", "appearance_30d"):
                        continue
                    if isinstance(v, list):
                        flat[k] = " | ".join(str(x) for x in v)
                    else:
                        flat[k] = v
                    if k not in seen_fields:
                        seen_fields.add(k)
                        field_order.append(k)
                app_stats = row.get("appearance_30d")
                if isinstance(app_stats, dict):
                    for ak, col_name in (
                        ("days_30d", "appear_days_30d"),
                        ("observed_days_30d", "appear_observed_days_30d"),
                        ("strategy_hits_30d", "appear_strategy_hits_30d"),
                        ("distinct_strategies_30d", "appear_distinct_strategies_30d"),
                        ("streak_days", "appear_streak_days"),
                    ):
                        flat[col_name] = app_stats.get(ak)
                        if col_name not in seen_fields:
                            seen_fields.add(col_name)
                            field_order.append(col_name)
                flat_rows.append(flat)
            writer = csv.DictWriter(buf, fieldnames=field_order)
            writer.writeheader()
            writer.writerows(flat_rows)
        csv_bytes = buf.getvalue().encode("utf-8-sig")
        filename = f"{market}_batch{batch_id}{suffix}_summary.csv"
        return StreamingResponse(
            io.BytesIO(csv_bytes),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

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
            flat_rows: list[dict[str, object]] = []
            field_order: list[str] = []
            seen_fields: set[str] = set()
            for row in results:
                flat: dict[str, object] = {}
                for k, v in row.items():
                    if k == "appearance_30d":
                        continue
                    flat[k] = v
                    if k not in seen_fields:
                        seen_fields.add(k)
                        field_order.append(k)
                app_stats = row.get("appearance_30d")
                if isinstance(app_stats, dict):
                    for ak, col_name in (
                        ("days_30d", "appear_days_30d"),
                        ("observed_days_30d", "appear_observed_days_30d"),
                        ("strategy_hits_30d", "appear_strategy_hits_30d"),
                        ("distinct_strategies_30d", "appear_distinct_strategies_30d"),
                        ("streak_days", "appear_streak_days"),
                    ):
                        flat[col_name] = app_stats.get(ak)
                        if col_name not in seen_fields:
                            seen_fields.add(col_name)
                            field_order.append(col_name)
                flat_rows.append(flat)
            writer = csv.DictWriter(buf, fieldnames=field_order)
            writer.writeheader()
            writer.writerows(flat_rows)
        csv_bytes = buf.getvalue().encode("utf-8-sig")
        filename = f"{market}_{strategy}_run{run_id}.csv"
        return StreamingResponse(
            io.BytesIO(csv_bytes),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @app.get("/api/kline/{market}/{symbol}", response_model=KlineResponse)
    def get_kline(
        market: str,
        symbol: str,
        interval: str = Query(default="daily", pattern="^(daily|weekly)$"),
    ) -> dict[str, object]:
        try:
            return get_kline_data(market=market, symbol=symbol, interval=interval)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.get("/api/longbridge/status", response_model=LongbridgeStatusResponse)
    def longbridge_status() -> dict[str, object]:
        return get_longbridge_status()

    @app.post("/api/longbridge/sync", response_model=LongbridgeSyncResponse)
    def longbridge_sync(req: LongbridgeSyncRequest) -> dict[str, object]:
        if req.run_id is None and req.batch_id is None:
            raise HTTPException(status_code=400, detail="请指定 run_id 或 batch_id")
        if req.batch_id is not None:
            batch_detail = db.get_batch_detail(req.batch_id)
            if batch_detail is None:
                raise HTTPException(status_code=404, detail="批量运行记录不存在")
            try:
                return sync_batch_to_longbridge(
                    batch_detail=batch_detail,
                    min_hits=req.min_hits,
                    group_name=req.group_name,
                    top_n=req.top_n,
                    dry_run=req.dry_run,
                )
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            except RuntimeError as exc:
                raise HTTPException(status_code=502, detail=str(exc)) from exc

        assert req.run_id is not None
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

    # --- Theme & Stock Tagging Review Endpoints ---

    @app.get("/api/stocks/lookup", response_model=StockLookupResponse)
    def lookup_stock_endpoint(
        symbol: str = Query(..., min_length=1, max_length=24),
        market: ThemeMarketType = Query(...),
    ) -> dict[str, object]:
        try:
            return lookup_stock(raw_symbol=symbol, market=market)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.get("/api/stocks/appearances", response_model=StockAppearanceHistoryResponse)
    def get_stock_appearances_endpoint(
        symbol: str = Query(..., min_length=1, max_length=24),
        market: str = Query(...),
        as_of: str | None = Query(default=None),
        days: int = Query(default=30, ge=1, le=365),
    ) -> dict[str, object]:
        try:
            return db.get_stock_appearance_history(
                market=market,
                symbol=symbol,
                as_of=as_of,
                window_days=days,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/themes", response_model=list[ThemeResponse])
    def list_themes_endpoint(
        market: ThemeMarketType | None = Query(default=None),
        include_archived: bool = Query(default=False),
    ) -> list[dict[str, object]]:
        return db.list_themes(market=market, include_archived=include_archived)

    @app.post("/api/themes", response_model=ThemeResponse, status_code=201)
    def create_theme_endpoint(req: ThemeCreateRequest) -> dict[str, object]:
        try:
            return db.create_theme(
                name=req.name,
                market=req.market,
                description=req.description,
            )
        except ValueError as exc:
            msg = str(exc)
            status = 409 if "已存在" in msg else 400
            raise HTTPException(status_code=status, detail=msg) from exc

    @app.post("/api/themes/import", response_model=ThemeImportResponse)
    def import_themes_endpoint(req: ThemeImportRequest) -> dict[str, object]:
        try:
            detected_fmt, parsed_themes, global_warnings = parse_and_validate_themes(
                raw_content=req.content,
                target_market=req.market,
                requested_format=req.format,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        report = db.import_themes(
            themes_payload=parsed_themes,
            market=req.market,
            on_duplicate=req.on_duplicate,
            dry_run=req.dry_run,
        )
        return {
            "detected_format": detected_fmt,
            "warnings": global_warnings,
            **report,
        }

    @app.patch("/api/themes/{theme_id}", response_model=ThemeResponse)
    def update_theme_endpoint(theme_id: int, req: ThemeUpdateRequest) -> dict[str, object]:
        try:
            updated = db.update_theme(
                theme_id=theme_id,
                name=req.name,
                description=req.description,
                is_archived=req.is_archived,
            )
        except ValueError as exc:
            msg = str(exc)
            status = 409 if "已存在" in msg else 400
            raise HTTPException(status_code=status, detail=msg) from exc
        if updated is None:
            raise HTTPException(status_code=404, detail="主题不存在")
        return updated

    @app.delete("/api/themes/{theme_id}")
    def delete_theme_endpoint(theme_id: int) -> dict[str, bool]:
        if not db.delete_theme(theme_id):
            raise HTTPException(status_code=404, detail="主题不存在")
        return {"deleted": True}

    @app.get("/api/themes/{theme_id}/stocks", response_model=list[ThemeStockItem])
    def list_theme_stocks_endpoint(
        theme_id: int,
        search: str | None = Query(default=None),
        relevance: RelevanceType | None = Query(default=None),
        character: CharacterType | None = Query(default=None),
        recognition: RecognitionType | None = Query(default=None),
    ) -> list[dict[str, object]]:
        if db.get_theme(theme_id) is None:
            raise HTTPException(status_code=404, detail="主题不存在")
        return db.list_theme_stocks(
            theme_id=theme_id,
            search=search,
            relevance=relevance,
            character=character,
            recognition=recognition,
        )

    @app.post("/api/themes/{theme_id}/stocks", response_model=ThemeStockItem, status_code=201)
    def add_stock_to_theme_endpoint(
        theme_id: int,
        req: ThemeStockCreateRequest,
    ) -> dict[str, object]:
        theme = db.get_theme(theme_id)
        if theme is None:
            raise HTTPException(status_code=404, detail="主题不存在")
        try:
            stock_info = lookup_stock(raw_symbol=req.symbol, market=str(theme["market"]))
            return db.add_stock_to_theme(
                theme_id=theme_id,
                symbol=str(stock_info["symbol"]),
                name=str(stock_info["name"]),
                market=str(theme["market"]),
                sub_theme=req.sub_theme,
                relevance=req.relevance,
                character=req.character,
                recognition=req.recognition,
                core_logic=req.core_logic,
            )
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except FileExistsError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    @app.post(
        "/api/themes/{theme_id}/stocks/batch",
        response_model=ThemeStockBatchCreateResponse,
    )
    def batch_add_stocks_to_theme_endpoint(
        theme_id: int,
        req: ThemeStockBatchCreateRequest,
    ) -> dict[str, object]:
        theme = db.get_theme(theme_id)
        if theme is None:
            raise HTTPException(status_code=404, detail="主题不存在")
        market = str(theme["market"])
        try:
            normalized_items: list[dict[str, object]] = []
            for item in req.items:
                norm = normalize_symbol(item.symbol, market)
                normalized_items.append(
                    {
                        "symbol": norm["symbol"],
                        "name": item.name.strip() or norm["symbol"],
                        "market": market,
                        "sub_theme": item.sub_theme,
                        "relevance": item.relevance,
                        "character": item.character,
                        "recognition": item.recognition,
                        "core_logic": item.core_logic,
                    }
                )
            return db.batch_add_stocks_to_theme(theme_id=theme_id, items=normalized_items)
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.patch("/api/themes/{theme_id}/stocks/{link_id}", response_model=ThemeStockItem)
    def update_theme_stock_endpoint(
        theme_id: int,
        link_id: int,
        req: ThemeStockUpdateRequest,
    ) -> dict[str, object]:
        fields = req.model_fields_set
        updated = db.update_stock_theme(
            theme_id=theme_id,
            link_id=link_id,
            sub_theme=req.sub_theme if "sub_theme" in fields else UNSET,
            relevance=req.relevance if "relevance" in fields else UNSET,
            character=req.character if "character" in fields else UNSET,
            recognition=req.recognition if "recognition" in fields else UNSET,
            core_logic=req.core_logic if "core_logic" in fields else UNSET,
        )
        if updated is None:
            raise HTTPException(status_code=404, detail="主题关联标的记录不存在")
        return updated

    @app.delete("/api/themes/{theme_id}/stocks/{link_id}")
    def delete_theme_stock_endpoint(theme_id: int, link_id: int) -> dict[str, bool]:
        if not db.delete_stock_theme(theme_id=theme_id, link_id=link_id):
            raise HTTPException(status_code=404, detail="主题关联标的记录不存在")
        return {"deleted": True}

    @app.post(
        "/api/themes/{theme_id}/push-longbridge",
        response_model=ThemePushLongbridgeResponse,
    )
    def push_theme_to_longbridge_endpoint(theme_id: int) -> dict[str, object]:
        theme = db.get_theme(theme_id)
        if theme is None:
            raise HTTPException(status_code=404, detail="主题不存在")
        stocks = db.list_theme_stocks(theme_id=theme_id)
        try:
            return push_theme_to_longbridge(theme=theme, stocks=stocks)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    # ------------------------------------------------------------------
    # Wednesday ("周三见") volume breakout endpoints
    # ------------------------------------------------------------------

    @app.post("/api/wednesday/run", response_model=TaskStatusResponse, status_code=202)
    def create_wednesday_task(req: WednesdayRunRequest | None = None) -> dict[str, object]:
        payload = req or WednesdayRunRequest()
        try:
            return task_manager.start_wednesday_task(
                use_proxy=payload.use_proxy,
                workers=payload.workers,
                week_monday=payload.week_monday,
            )
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/wednesday/latest", response_model=WednesdayRunDetail | None)
    def get_latest_wednesday_run() -> dict[str, object] | None:
        return db.get_latest_wednesday_run()

    @app.get("/api/wednesday/{run_id}", response_model=WednesdayRunDetail)
    def get_wednesday_run_detail(run_id: int) -> dict[str, object]:
        detail = db.get_wednesday_run(run_id)
        if detail is None:
            raise HTTPException(status_code=404, detail="周三见记录不存在")
        return detail

    @app.get("/api/wednesday/{run_id}/export")
    def export_wednesday_run(
        run_id: int,
        pool: str = Query(default="overlap", pattern="^(overlap|tuesday|wednesday)$"),
        format: str = Query(default="csv", pattern="^(csv|codes)$"),
    ) -> StreamingResponse:
        detail = db.get_wednesday_run(run_id)
        if detail is None:
            raise HTTPException(status_code=404, detail="周三见记录不存在")
        pool_key = {
            "overlap": "overlap_pool",
            "tuesday": "tuesday_pool",
            "wednesday": "wednesday_pool",
        }[pool]
        rows = detail.get(pool_key) or []
        if format == "codes":
            content = "\n".join(str(r.get("code") or r.get("symbol") or "") for r in rows)
            return StreamingResponse(
                io.BytesIO(content.encode("utf-8")),
                media_type="text/plain; charset=utf-8",
                headers={
                    "Content-Disposition": f'attachment; filename="wednesday_{pool}_{detail["week_monday"]}.txt"'
                },
            )

        buf = io.StringIO()
        fieldnames = [
            "code",
            "name",
            "board",
            "close",
            "change_pct",
            "mon_amount_rank",
            "prev_high",
            "mon_high",
            "mon_amount",
            "tue_amount",
            "wed_amount",
            "tue_vs_mon_ratio",
            "wed_vs_mon_ratio",
            "mon_change_pct",
            "tue_change_pct",
            "wed_change_pct",
            "mcap_yi",
        ]
        writer = csv.DictWriter(buf, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for r in rows:
            writer.writerow(r)
        return StreamingResponse(
            io.BytesIO(buf.getvalue().encode("utf-8-sig")),
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="wednesday_{pool}_{detail["week_monday"]}.csv"'
            },
        )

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
