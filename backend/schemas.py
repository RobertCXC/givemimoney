"""Pydantic schemas for the stock screener Web API."""

from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field


MarketType = Literal["ashare", "us"]
StrategyType = str
ThemeMarketType = Literal["CN", "US"]
RelevanceType = Literal["核心正宗", "产业链受益", "纯情绪蹭概念"]
CharacterType = Literal["连板妖股", "趋势中军", "20cm弹性", "跟风老庄"]
RecognitionType = Literal["老龙头", "核心前排", "补涨小弟"]


class AShareRunParams(BaseModel):
    strategy: StrategyType = "stage2"
    min_mcap: float = Field(default=50.0, ge=0, description="最低总市值（亿元）")
    min_avg_amount: float = Field(default=1.0, ge=0, description="近 20 日均额下限（亿元）")
    min_price: float = Field(default=5.0, ge=0, description="最低收盘价（元）")
    align_days: int = Field(default=7, ge=1, le=60, description="MA5/10/20/30/60 连续齐头向上天数")
    include_gem: bool = Field(default=True, description="是否包含创业板")
    include_star: bool = Field(default=True, description="是否包含科创板")
    scan_limit: int = Field(default=800, ge=0, le=5000, description="最多拉取K线的候选数（0表示不限）")
    workers: int = Field(default=12, ge=1, le=24, description="并发线程数")
    top: int = Field(default=0, ge=0, le=1000, description="仅保留前 N 只（0 表示全部）")
    use_proxy: bool = Field(default=False, description="是否使用系统代理")
    clean_chart_filter: bool = Field(
        default=True,
        description="是否开启画质过滤（剔除满屏长上影/宽幅毛刺/重套牢区）",
    )


class USRunParams(BaseModel):
    strategy: StrategyType = "stage2"
    top: int = Field(default=30, ge=0, le=500, description="保留/同步前 N 只（0 表示全部）")
    align_days: int = Field(default=7, ge=1, le=60, description="MA5/10/20/30 连续齐头向上天数")
    use_yfinance: bool = Field(default=True, description="是否启用 yfinance 均线斜率与 VCP 校验")
    clean_chart_filter: bool = Field(
        default=True,
        description="是否开启画质过滤（剔除满屏长上影/宽幅毛刺/重套牢区）",
    )


class StrategyInfo(BaseModel):
    id: str
    name: str
    short_name: str
    description: str
    markets: list[MarketType]
    category: str = "trend"
    default_sort_key: str = "rs_score"
    has_rs_metrics: bool = False
    uses_align_days: bool = False
    uses_yfinance: bool = False
    order: int = 100


class CreateRunRequest(BaseModel):
    market: MarketType
    ashare_params: AShareRunParams | None = None
    us_params: USRunParams | None = None


class CreateBatchRequest(BaseModel):
    market: MarketType
    strategies: list[str] = Field(..., min_length=1, max_length=50)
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
    batch_id: int | None = None
    status: str
    params: dict[str, Any]
    data_source: str | None = None
    result_count: int = 0
    duration_sec: float = 0.0
    error_message: str | None = None
    created_at: str


class AppearanceStats(BaseModel):
    days_30d: int = 0
    observed_days_30d: int = 0
    sessions_30d: int = 0
    observed_sessions_30d: int = 0
    strategy_hits_30d: int = 0
    distinct_strategies_30d: int = 0
    strategies_30d: list[str] = Field(default_factory=list)
    streak_days: int = 0
    first_seen: str | None = None
    last_seen: str | None = None
    is_first_appearance: bool = False
    window_start: str
    window_end: str
    window_days: int = 30


class AppearanceMeta(BaseModel):
    market: MarketType
    window_days: int = 30
    window_start: str
    window_end: str
    observed_days_30d: int = 0
    observed_sessions_30d: int = 0


class AppearanceRunEntry(BaseModel):
    date: str
    run_id: int
    batch_id: int | None = None
    strategy: str
    pattern_tag: str = ""
    close: float | None = None
    change_pct: float | None = None
    rs_score: float | None = None
    created_at: str


class AppearanceDayEntry(BaseModel):
    date: str
    strategies: list[str] = Field(default_factory=list)
    pattern_tags: list[str] = Field(default_factory=list)
    runs: list[AppearanceRunEntry] = Field(default_factory=list)


class StockAppearanceHistoryResponse(BaseModel):
    market: MarketType
    symbol: str
    summary: AppearanceStats
    daily_history: list[AppearanceDayEntry] = Field(default_factory=list)


class RunDetail(RunSummary):
    appearance_meta: AppearanceMeta | None = None
    stats: dict[str, Any] = Field(default_factory=dict)
    funnel_steps: list[FunnelStep] = Field(default_factory=list)
    pattern_counts: list[PatternCount] = Field(default_factory=list)
    results: list[dict[str, Any]] = Field(default_factory=list)


class BatchChildRunBrief(BaseModel):
    id: int
    strategy: StrategyType
    status: str
    result_count: int = 0
    duration_sec: float = 0.0
    error_message: str | None = None


class BatchSummary(BaseModel):
    id: int
    market: MarketType
    strategies: list[str] = Field(default_factory=list)
    status: str
    params: dict[str, Any] = Field(default_factory=dict)
    data_source: str | None = None
    total_unique_count: int = 0
    resonance_count: int = 0
    duration_sec: float = 0.0
    error_message: str | None = None
    created_at: str
    runs: list[BatchChildRunBrief] = Field(default_factory=list)


class BatchDetail(BatchSummary):
    appearance_meta: AppearanceMeta | None = None
    run_details: list[RunDetail] = Field(default_factory=list)
    resonance_results: list[dict[str, Any]] = Field(default_factory=list)


class TaskStatusResponse(BaseModel):
    task_id: str
    market: MarketType
    strategy: StrategyType
    is_batch: bool = False
    strategies: list[str] = Field(default_factory=list)
    status: Literal["running", "completed", "failed", "cancelled"]
    stage: str
    progress: float
    done: int = 0
    total: int = 0
    kept: int = 0
    elapsed_sec: float = 0.0
    run_id: int | None = None
    batch_id: int | None = None
    run_ids: list[int] = Field(default_factory=list)
    strategy_counts: dict[str, int] = Field(default_factory=dict)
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
    interval: Literal["daily", "weekly"] = "daily"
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
    run_id: int | None = None
    batch_id: int | None = None
    min_hits: int = Field(default=1, ge=1, le=50)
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


class StockLookupResponse(BaseModel):
    symbol: str
    name: str
    market: ThemeMarketType
    source: str
    eastmoney_url: str | None = None


class ThemeCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=60)
    market: ThemeMarketType
    description: str = Field(default="", max_length=200)


class ThemeUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=60)
    description: str | None = Field(default=None, max_length=200)
    is_archived: bool | None = None


class ThemeResponse(BaseModel):
    id: int
    name: str
    market: ThemeMarketType
    description: str
    is_archived: bool
    stock_count: int
    created_at: str
    updated_at: str


class ThemeRefItem(BaseModel):
    id: int
    name: str


class ThemeStockCreateRequest(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=24)
    sub_theme: str = Field(default="", max_length=60)
    relevance: RelevanceType | None = None
    character: CharacterType | None = None
    recognition: RecognitionType | None = None
    core_logic: str = Field(default="", max_length=200)


class ThemeStockBatchItem(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=24)
    name: str = Field(..., min_length=1, max_length=100)
    sub_theme: str = Field(default="", max_length=60)
    relevance: RelevanceType | None = None
    character: CharacterType | None = None
    recognition: RecognitionType | None = None
    core_logic: str = Field(default="", max_length=200)


class ThemeStockBatchCreateRequest(BaseModel):
    items: list[ThemeStockBatchItem] = Field(..., min_length=1, max_length=500)


class ThemeStockUpdateRequest(BaseModel):
    sub_theme: str | None = Field(default=None, max_length=60)
    relevance: RelevanceType | None = None
    character: CharacterType | None = None
    recognition: RecognitionType | None = None
    core_logic: str | None = Field(default=None, max_length=200)


class ThemeStockItem(BaseModel):
    id: int
    theme_id: int
    symbol: str
    name: str
    market: ThemeMarketType
    sub_theme: str = ""
    relevance: RelevanceType | None = None
    character: CharacterType | None = None
    recognition: RecognitionType | None = None
    core_logic: str
    updated_at: str
    eastmoney_url: str | None = None
    other_themes: list[ThemeRefItem] = Field(default_factory=list)
    appearance_30d: AppearanceStats | None = None


class ThemeStockBatchCreateResponse(BaseModel):
    added_count: int
    skipped_count: int
    added_items: list[ThemeStockItem]
    skipped_symbols: list[str]


class LongbridgeFailedSymbol(BaseModel):
    symbol: str
    reason: str


class ThemePushLongbridgeResponse(BaseModel):
    group_name: str
    action: str
    success_count: int
    failed_count: int
    previous_count: int
    succeeded_symbols: list[str]
    failed_symbols: list[LongbridgeFailedSymbol]
    message: str


class ThemeImportRequest(BaseModel):
    content: str = Field(..., min_length=1, max_length=200000)
    market: ThemeMarketType
    format: Literal["auto", "json", "text"] = "auto"
    on_duplicate: Literal["skip", "update"] = "skip"
    dry_run: bool = True


class ThemeImportStockError(BaseModel):
    symbol: str
    reason: str


class ThemeImportStockReport(BaseModel):
    symbol: str
    name: str
    status: Literal["add", "update", "skip"]
    sub_theme: str = ""
    relevance: RelevanceType | None = None
    character: CharacterType | None = None
    recognition: RecognitionType | None = None
    core_logic: str = ""


class ThemeImportThemeReport(BaseModel):
    theme_id: int | None = None
    name: str
    description: str = ""
    action: Literal["create", "merge"]
    added_count: int
    updated_count: int
    skipped_count: int
    error_count: int
    stocks: list[ThemeImportStockReport] = Field(default_factory=list)
    errors: list[ThemeImportStockError] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class ThemeImportResponse(BaseModel):
    detected_format: Literal["json", "text"]
    dry_run: bool
    market: ThemeMarketType
    on_duplicate: Literal["skip", "update"]
    created_themes: int
    merged_themes: int
    added_stocks: int
    updated_stocks: int
    skipped_stocks: int
    error_count: int
    last_theme_id: int | None = None
    warnings: list[str] = Field(default_factory=list)
    themes: list[ThemeImportThemeReport] = Field(default_factory=list)


class WednesdayRunRequest(BaseModel):
    use_proxy: bool = False
    workers: int = Field(default=24, ge=1, le=32)
    week_monday: str | None = None


class WednesdayRunDetail(BaseModel):
    id: int
    week_monday: str
    mon_date: str
    tue_date: str
    wed_date: str
    data_source: str | None = None
    duration_sec: float = 0.0
    stats: dict[str, Any] = Field(default_factory=dict)
    available_weeks: list[dict[str, Any]] = Field(default_factory=list)
    overlap_pool: list[dict[str, Any]] = Field(default_factory=list)
    tuesday_pool: list[dict[str, Any]] = Field(default_factory=list)
    wednesday_pool: list[dict[str, Any]] = Field(default_factory=list)
    created_at: str

