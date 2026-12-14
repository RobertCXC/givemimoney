"""Pydantic schemas for the stock screener Web API."""

from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field


MarketType = Literal["ashare", "us"]
StrategyType = Literal["stage2", "livermore"]


class AShareRunParams(BaseModel):
    strategy: StrategyType = "stage2"
    min_mcap: float = Field(default=50.0, ge=0, description="最低总市值（亿元）")
    min_avg_amount: float = Field(default=1.0, ge=0, description="近 20 日均额下限（亿元）")
    min_price: float = Field(default=5.0, ge=0, description="最低收盘价（元）")
    align_days: int = Field(default=7, ge=1, le=60, description="MA5/10/20/30/60 连续齐头向上天数")
    include_gem: bool = Field(default=True, description="是否包含创业板")
    include_star: bool = Field(default=True, description="是否包含科创板")
    scan_limit: int = Field(default=800, ge=0, le=5000, description="最多拉取K线的候选数（0表示不限）")
    workers: int = Field(default=4, ge=1, le=16, description="并发线程数")
    top: int = Field(default=0, ge=0, le=1000, description="仅保留前 N 只（0 表示全部）")
    use_proxy: bool = Field(default=False, description="是否使用系统代理")


class USRunParams(BaseModel):
    strategy: StrategyType = "stage2"
    top: int = Field(default=30, ge=0, le=500, description="保留/同步前 N 只（0 表示全部）")
    align_days: int = Field(default=7, ge=1, le=60, description="MA5/10/20/30 连续齐头向上天数")
    use_yfinance: bool = Field(default=True, description="是否启用 yfinance 均线斜率与 VCP 校验")


class CreateRunRequest(BaseModel):
    market: MarketType
    ashare_params: AShareRunParams | None = None
    us_params: USRunParams | None = None


class FunnelStep(BaseModel):
    name: str
    count: int
    dropped: int = 0
    note: str = ""


class PatternCount(BaseModel):
    tag: str
    count: int


class RunSummary(BaseModel):
    id: int
    market: MarketType
    strategy: StrategyType
    status: str
    params: dict[str, Any]
    data_source: str | None = None
    result_count: int = 0
    duration_sec: float = 0.0
    error_message: str | None = None
    created_at: str


class RunDetail(RunSummary):
    stats: dict[str, Any] = Field(default_factory=dict)
    funnel_steps: list[FunnelStep] = Field(default_factory=list)
    pattern_counts: list[PatternCount] = Field(default_factory=list)
    results: list[dict[str, Any]] = Field(default_factory=list)


class TaskStatusResponse(BaseModel):
    task_id: str
    market: MarketType
    strategy: StrategyType
    status: Literal["running", "completed", "failed", "cancelled"]
    stage: str
    progress: float
    done: int = 0
    total: int = 0
    kept: int = 0
    elapsed_sec: float = 0.0
    run_id: int | None = None
    error: str | None = None
    logs: list[str] = Field(default_factory=list)


class CandlePoint(BaseModel):
    time: str
    open: float
    high: float
    low: float
    close: float
    volume: float


class MaPoint(BaseModel):
    time: str
    value: float


class KlineResponse(BaseModel):
    market: MarketType
    symbol: str
    source: str
    candles: list[CandlePoint]
    ma: dict[str, list[MaPoint]]
    latest_close: float | None = None
    stop_loss_7pct: float | None = None


class LongbridgeStatusResponse(BaseModel):
    sdk_installed: bool
    configured: bool
    auth_mode: str
    has_dotenv: bool
    message: str


class LongbridgeSyncRequest(BaseModel):
    run_id: int
    group_name: str = Field(default="Livermore", min_length=1, max_length=64)
    top_n: int = Field(default=30, ge=0, le=500)
    dry_run: bool = True


class LongbridgeSyncResponse(BaseModel):
    group_name: str
    dry_run: bool
    action: str
    count: int
    previous_count: int | None = None
    symbols: list[str]
    message: str
