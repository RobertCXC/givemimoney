"""Background screening task manager with single/batch execution, SSE fan-out, and cancellation."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import threading
import time
from typing import Any
import uuid

import ashare_screener
import livermore_sync
from backend.db import Database
from backend.schemas import AShareRunParams, USRunParams
from backend.services.screener_service import (
    execute_ashare_batch_screening,
    execute_ashare_screening,
    execute_us_batch_screening,
    execute_us_screening,
)
from backend.services.wednesday_service import execute_wednesday_screening
from backend.strategies.registry import resolve_strategies


@dataclass
class TaskState:
    task_id: str
    market: str
    strategy: str
    params: dict[str, Any]
    is_batch: bool = False
    strategies: list[str] = field(default_factory=list)
    status: str = "running"
    stage: str = "初始化"
    progress: float = 0.0
    done: int = 0
    total: int = 0
    kept: int = 0
    started_at: float = field(default_factory=time.time)
    finished_at: float | None = None
    run_id: int | None = None
    batch_id: int | None = None
    run_ids: list[int] = field(default_factory=list)
    strategy_counts: dict[str, int] = field(default_factory=dict)
    error: str | None = None
    logs: list[str] = field(default_factory=list)
    cancel_event: threading.Event = field(default_factory=threading.Event)

    def to_payload(self) -> dict[str, Any]:
        end_ts = self.finished_at if self.finished_at is not None else time.time()
        return {
            "task_id": self.task_id,
            "market": self.market,
            "strategy": self.strategy,
            "is_batch": self.is_batch,
            "strategies": list(self.strategies),
            "status": self.status,
            "stage": self.stage,
            "progress": self.progress,
            "done": self.done,
            "total": self.total,
            "kept": self.kept,
            "elapsed_sec": round(max(0.0, end_ts - self.started_at), 1),
            "run_id": self.run_id,
            "batch_id": self.batch_id,
            "run_ids": list(self.run_ids),
            "strategy_counts": dict(self.strategy_counts),
            "error": self.error,
            "logs": list(self.logs[-100:]),
        }


class TaskManager:
    """Manages a single active screening task (single or multi-strategy batch) with thread-safe SSE broadcast."""

    def __init__(self, db: Database) -> None:
        self.db = db
        self._lock = threading.Lock()
        self._tasks: dict[str, TaskState] = {}
        self._active_task_id: str | None = None
        self._subscribers: dict[
            str, list[tuple[asyncio.AbstractEventLoop, asyncio.Queue[dict[str, Any]]]]
        ] = {}

    def get_active_task(self) -> dict[str, Any] | None:
        with self._lock:
            if self._active_task_id is None:
                return None
            state = self._tasks.get(self._active_task_id)
            if state is None or state.status != "running":
                return None
            return state.to_payload()

    def get_task(self, task_id: str) -> dict[str, Any] | None:
        with self._lock:
            state = self._tasks.get(task_id)
            return state.to_payload() if state else None

    def start_task(
        self,
        market: str,
        ashare_params: AShareRunParams | None = None,
        us_params: USRunParams | None = None,
    ) -> dict[str, Any]:
        if market == "ashare":
            eff_params: AShareRunParams | USRunParams = ashare_params or AShareRunParams()
            strategy = eff_params.strategy
            params_dict = eff_params.model_dump()
        elif market == "us":
            eff_params = us_params or USRunParams()
            strategy = eff_params.strategy
            params_dict = eff_params.model_dump()
        else:
            raise ValueError(f"不支持的市场类型：{market}")

        resolve_strategies(market, [strategy])

        with self._lock:
            if self._active_task_id is not None:
                active = self._tasks.get(self._active_task_id)
                if active is not None and active.status == "running":
                    raise RuntimeError("已有选股任务正在运行，请等待完成或先点击「取消任务」。")

            task_id = uuid.uuid4().hex[:12]
            state = TaskState(
                task_id=task_id,
                market=market,
                strategy=strategy,
                params=params_dict,
                is_batch=False,
                strategies=[strategy],
                strategy_counts={strategy: 0},
            )
            self._tasks[task_id] = state
            self._active_task_id = task_id
            self._subscribers[task_id] = []

        worker = threading.Thread(
            target=self._run_worker,
            args=(state, eff_params),
            daemon=True,
            name=f"screener-{task_id}",
        )
        worker.start()
        return state.to_payload()

    def start_batch_task(
        self,
        market: str,
        strategies: list[str],
        ashare_params: AShareRunParams | None = None,
        us_params: USRunParams | None = None,
    ) -> dict[str, Any]:
        if market not in ("ashare", "us"):
            raise ValueError(f"不支持的市场类型：{market}")

        specs = resolve_strategies(market, strategies)
        strategy_ids = [s.id for s in specs]

        if market == "ashare":
            eff_params: AShareRunParams | USRunParams = (
                ashare_params or AShareRunParams()
            ).model_copy(update={"strategy": strategy_ids[0]})
        else:
            eff_params = (us_params or USRunParams()).model_copy(
                update={"strategy": strategy_ids[0]}
            )

        params_dict = eff_params.model_dump()
        params_dict["strategies"] = strategy_ids

        with self._lock:
            if self._active_task_id is not None:
                active = self._tasks.get(self._active_task_id)
                if active is not None and active.status == "running":
                    raise RuntimeError("已有选股任务正在运行，请等待完成或先点击「取消任务」。")

            task_id = uuid.uuid4().hex[:12]
            state = TaskState(
                task_id=task_id,
                market=market,
                strategy="batch" if len(strategy_ids) > 1 else strategy_ids[0],
                params=params_dict,
                is_batch=True,
                strategies=strategy_ids,
                strategy_counts={sid: 0 for sid in strategy_ids},
            )
            self._tasks[task_id] = state
            self._active_task_id = task_id
            self._subscribers[task_id] = []

        worker = threading.Thread(
            target=self._run_batch_worker,
            args=(state, strategy_ids, eff_params),
            daemon=True,
            name=f"screener-batch-{task_id}",
        )
        worker.start()
        return state.to_payload()

    def cancel_task(self, task_id: str) -> dict[str, Any] | None:
        with self._lock:
            state = self._tasks.get(task_id)
            if state is None:
                return None
            if state.status == "running":
                state.cancel_event.set()
                state.logs.append("[系统] 已收到取消指令，正在安全停止任务...")
        self._broadcast(task_id)
        return self.get_task(task_id)

    def subscribe(
        self,
        task_id: str,
        loop: asyncio.AbstractEventLoop,
    ) -> asyncio.Queue[dict[str, Any]] | None:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=200)
        with self._lock:
            state = self._tasks.get(task_id)
            if state is None:
                return None
            queue.put_nowait(state.to_payload())
            if state.status == "running":
                self._subscribers.setdefault(task_id, []).append((loop, queue))
        return queue

    def unsubscribe(self, task_id: str, queue: asyncio.Queue[dict[str, Any]]) -> None:
        with self._lock:
            subs = self._subscribers.get(task_id)
            if not subs:
                return
            self._subscribers[task_id] = [(lp, q) for lp, q in subs if q is not queue]

    def _broadcast(self, task_id: str) -> None:
        with self._lock:
            state = self._tasks.get(task_id)
            if state is None:
                return
            payload = state.to_payload()
            subs = list(self._subscribers.get(task_id, []))

        for loop, queue in subs:
            def _push(
                q: asyncio.Queue[dict[str, Any]] = queue,
                data: dict[str, Any] = payload,
            ) -> None:
                if q.full():
                    try:
                        q.get_nowait()
                    except asyncio.QueueEmpty:
                        pass
                try:
                    q.put_nowait(data)
                except asyncio.QueueFull:
                    pass

            if not loop.is_closed():
                loop.call_soon_threadsafe(_push)

    def _run_worker(
        self,
        state: TaskState,
        eff_params: AShareRunParams | USRunParams,
    ) -> None:
        def _emit(
            stage: str,
            progress: float,
            done: int,
            total: int,
            kept: int,
            log_line: str | None,
        ) -> None:
            with self._lock:
                state.stage = stage
                state.progress = max(state.progress, min(100.0, progress))
                if total > 0:
                    state.total = total
                if done > 0 or total > 0:
                    state.done = max(state.done, done)
                state.kept = kept
                state.strategy_counts[state.strategy] = kept
                if log_line:
                    ts = time.strftime("%H:%M:%S")
                    state.logs.append(f"[{ts}] {log_line}")
            self._broadcast(state.task_id)

        try:
            if state.market == "ashare":
                assert isinstance(eff_params, AShareRunParams)
                output = execute_ashare_screening(eff_params, _emit, state.cancel_event)
            else:
                assert isinstance(eff_params, USRunParams)
                output = execute_us_screening(eff_params, _emit, state.cancel_event)

            run_id = self.db.create_run(
                market=output["market"],
                strategy=output["strategy"],
                params=output["params"],
                status="completed",
                stats=output["stats"],
                data_source=output["data_source"],
                duration_sec=output["duration_sec"],
                results=output["results"],
            )
            with self._lock:
                state.status = "completed"
                state.stage = "已完成"
                state.progress = 100.0
                state.kept = len(output["results"])
                state.strategy_counts[state.strategy] = len(output["results"])
                state.run_id = run_id
                state.run_ids = [run_id]
                state.finished_at = time.time()
                if self._active_task_id == state.task_id:
                    self._active_task_id = None
        except (ashare_screener.ScreeningCancelled, livermore_sync.ScreeningCancelled):
            with self._lock:
                state.status = "cancelled"
                state.stage = "已取消"
                state.error = "任务已被用户取消"
                state.finished_at = time.time()
                state.logs.append(f"[{time.strftime('%H:%M:%S')}] 任务已取消。")
                if self._active_task_id == state.task_id:
                    self._active_task_id = None
        except Exception as exc:
            err_msg = str(exc) or exc.__class__.__name__
            with self._lock:
                state.status = "failed"
                state.stage = "运行失败"
                state.error = err_msg
                state.finished_at = time.time()
                state.logs.append(f"[{time.strftime('%H:%M:%S')}] [错误] {err_msg}")
                if self._active_task_id == state.task_id:
                    self._active_task_id = None
        finally:
            self._broadcast(state.task_id)

    def _run_batch_worker(
        self,
        state: TaskState,
        strategies: list[str],
        eff_params: AShareRunParams | USRunParams,
    ) -> None:
        def _emit(
            stage: str,
            progress: float,
            done: int,
            total: int,
            kept: int,
            log_line: str | None,
            strategy_counts: dict[str, int] | None = None,
        ) -> None:
            with self._lock:
                state.stage = stage
                state.progress = max(state.progress, min(100.0, progress))
                if total > 0:
                    state.total = total
                if done > 0 or total > 0:
                    state.done = done
                state.kept = kept
                if strategy_counts is not None:
                    state.strategy_counts.update(strategy_counts)
                if log_line:
                    ts = time.strftime("%H:%M:%S")
                    state.logs.append(f"[{ts}] {log_line}")
            self._broadcast(state.task_id)

        try:
            if state.market == "ashare":
                assert isinstance(eff_params, AShareRunParams)
                batch_out = execute_ashare_batch_screening(
                    strategies, eff_params, _emit, state.cancel_event
                )
            else:
                assert isinstance(eff_params, USRunParams)
                batch_out = execute_us_batch_screening(
                    strategies, eff_params, _emit, state.cancel_event
                )

            run_payloads = batch_out["runs"]
            batch_id, run_ids = self.db.create_batch(
                market=batch_out["market"],
                strategies=batch_out["strategies"],
                params=state.params,
                run_payloads=run_payloads,
                status="completed",
                data_source=batch_out["data_source"],
                duration_sec=batch_out["duration_sec"],
            )
            final_counts = {
                str(r["strategy"]): len(r.get("results") or []) for r in run_payloads
            }
            unique_syms = {
                str(item.get("code") or item.get("symbol") or "").upper()
                for r in run_payloads
                for item in (r.get("results") or [])
                if item.get("code") or item.get("symbol")
            }

            with self._lock:
                state.status = "completed"
                state.stage = "已完成"
                state.progress = 100.0
                state.kept = len(unique_syms)
                state.strategy_counts = final_counts
                state.batch_id = batch_id
                state.run_ids = run_ids
                state.run_id = run_ids[0] if run_ids else None
                state.finished_at = time.time()
                if self._active_task_id == state.task_id:
                    self._active_task_id = None
        except (ashare_screener.ScreeningCancelled, livermore_sync.ScreeningCancelled):
            with self._lock:
                state.status = "cancelled"
                state.stage = "已取消"
                state.error = "任务已被用户取消"
                state.finished_at = time.time()
                state.logs.append(f"[{time.strftime('%H:%M:%S')}] 任务已取消。")
                if self._active_task_id == state.task_id:
                    self._active_task_id = None
        except Exception as exc:
            err_msg = str(exc) or exc.__class__.__name__
            with self._lock:
                state.status = "failed"
                state.stage = "运行失败"
                state.error = err_msg
                state.finished_at = time.time()
                state.logs.append(f"[{time.strftime('%H:%M:%S')}] [错误] {err_msg}")
                if self._active_task_id == state.task_id:
                    self._active_task_id = None
        finally:
            self._broadcast(state.task_id)

    def start_wednesday_task(
        self,
        use_proxy: bool = False,
        workers: int = 24,
        week_monday: str | None = None,
    ) -> dict[str, Any]:
        params_dict = {
            "use_proxy": use_proxy,
            "workers": workers,
            "week_monday": week_monday,
        }
        with self._lock:
            if self._active_task_id is not None:
                active = self._tasks.get(self._active_task_id)
                if active is not None and active.status == "running":
                    raise RuntimeError("已有选股任务正在运行，请等待完成或先点击「取消任务」。")

            task_id = uuid.uuid4().hex[:12]
            state = TaskState(
                task_id=task_id,
                market="ashare",
                strategy="wednesday_see",
                params=params_dict,
                is_batch=False,
                strategies=["wednesday_see"],
                strategy_counts={"wednesday_see": 0},
            )
            self._tasks[task_id] = state
            self._active_task_id = task_id
            self._subscribers[task_id] = []

        worker = threading.Thread(
            target=self._run_wednesday_worker,
            args=(state, use_proxy, workers, week_monday),
            daemon=True,
            name=f"wednesday-{task_id}",
        )
        worker.start()
        return state.to_payload()

    def _run_wednesday_worker(
        self,
        state: TaskState,
        use_proxy: bool,
        workers: int,
        week_monday: str | None,
    ) -> None:
        def _emit(
            stage: str,
            progress: float,
            done: int,
            total: int,
            kept: int,
            log_line: str | None,
        ) -> None:
            with self._lock:
                state.stage = stage
                state.progress = max(state.progress, min(100.0, progress))
                if total > 0:
                    state.total = total
                if done > 0 or total > 0:
                    state.done = done
                state.kept = kept
                if log_line:
                    ts = time.strftime("%H:%M:%S")
                    state.logs.append(f"[{ts}] {log_line}")
            self._broadcast(state.task_id)

        try:
            output = execute_wednesday_screening(
                use_proxy=use_proxy,
                workers=workers,
                week_monday=week_monday,
                emit=_emit,
                cancel_event=state.cancel_event,
            )
            wed_run_id = self.db.save_wednesday_run(output)
            overlap_cnt = len(output.get("overlap_pool") or [])
            with self._lock:
                state.status = "completed"
                state.stage = "已完成"
                state.progress = 100.0
                state.kept = overlap_cnt
                state.strategy_counts["wednesday_see"] = overlap_cnt
                state.run_id = wed_run_id
                state.run_ids = [wed_run_id]
                state.finished_at = time.time()
                if self._active_task_id == state.task_id:
                    self._active_task_id = None
        except ashare_screener.ScreeningCancelled:
            with self._lock:
                state.status = "cancelled"
                state.stage = "已取消"
                state.error = "任务已被用户取消"
                state.finished_at = time.time()
                state.logs.append(f"[{time.strftime('%H:%M:%S')}] 任务已取消。")
                if self._active_task_id == state.task_id:
                    self._active_task_id = None
        except Exception as exc:
            err_msg = str(exc) or exc.__class__.__name__
            with self._lock:
                state.status = "failed"
                state.stage = "运行失败"
                state.error = err_msg
                state.finished_at = time.time()
                state.logs.append(f"[{time.strftime('%H:%M:%S')}] [错误] {err_msg}")
                if self._active_task_id == state.task_id:
                    self._active_task_id = None
        finally:
            self._broadcast(state.task_id)

