"""Plugin-style strategy registry so new strategies auto-integrate with batch runs and UI.

To add a new strategy in the future:
1. Define its A-share prefilter / evaluate / funnel functions (and/or US prepare/finalize hooks).
2. Call `register_strategy(StrategySpec(...))`.
It will automatically appear in `GET /api/strategies`, support multi-select batch runs,
reuse shared market snapshots & K-lines, and participate in multi-strategy resonance views.
"""

from __future__ import annotations

from dataclasses import dataclass
import threading
from typing import Any, Callable

import pandas as pd

import ashare_screener
import livermore_sync

try:
    from chart_patterns import evaluate_chart_quality, evaluate_chart_strategy
except ImportError:
    evaluate_chart_quality = None  # type: ignore[assignment]
    evaluate_chart_strategy = None  # type: ignore[assignment]


ASharePrefilterFn = Callable[
    [list[dict[str, Any]], Any],
    tuple[list[dict[str, Any]], dict[str, int]],
]
AShareEvaluateFn = Callable[
    [dict[str, Any], pd.DataFrame, Any],
    tuple[dict[str, Any] | None, str],
]
AShareFunnelFn = Callable[
    [dict[str, int], dict[str, int], Any],
    list[dict[str, Any]],
]
USPrepareFn = Callable[
    [Any, Callable[[str], None] | None, threading.Event | None],
    dict[str, Any],
]
USFinalizeFn = Callable[
    [
        dict[str, Any],
        Any,
        dict[str, pd.DataFrame] | pd.DataFrame | None,
        Callable[[str], None] | None,
        threading.Event | None,
    ],
    tuple[pd.DataFrame, dict[str, int], list[dict[str, Any]], str],
]


def _normalize_shared_ohlcv(
    shared_data: dict[str, pd.DataFrame] | pd.DataFrame | None,
    tickers: list[str],
) -> dict[str, pd.DataFrame] | None:
    """Accept either a ticker->OHLCV dict or a raw yf.download DataFrame and normalize to dict."""
    if shared_data is None:
        return None
    if isinstance(shared_data, dict):
        return shared_data
    if shared_data.empty:
        return {}
    is_multi = isinstance(shared_data.columns, pd.MultiIndex)
    out: dict[str, pd.DataFrame] = {}
    unique_tickers = list(dict.fromkeys(tickers))
    for sym in unique_tickers:
        try:
            if is_multi:
                if sym not in shared_data["Close"].columns:
                    continue
                sub = pd.DataFrame(
                    {
                        "open": shared_data["Open"][sym],
                        "high": shared_data["High"][sym],
                        "low": shared_data["Low"][sym],
                        "close": shared_data["Close"][sym],
                        "volume": shared_data["Volume"][sym],
                    }
                )
            else:
                if len(unique_tickers) > 1:
                    continue
                sub = pd.DataFrame(
                    {
                        "open": shared_data["Open"],
                        "high": shared_data["High"],
                        "low": shared_data["Low"],
                        "close": shared_data["Close"],
                        "volume": shared_data["Volume"],
                    }
                )
            sub = sub.dropna()
            if sub.empty:
                continue
            sub = sub.reset_index()
            date_col = sub.columns[0]
            clean_df = pd.DataFrame(
                {
                    "date": pd.to_datetime(sub[date_col]).dt.strftime("%Y-%m-%d"),
                    "open": sub["open"].astype(float),
                    "high": sub["high"].astype(float),
                    "low": sub["low"].astype(float),
                    "close": sub["close"].astype(float),
                    "volume": sub["volume"].astype(float),
                }
            ).dropna()
            if not clean_df.empty:
                out[sym] = clean_df
        except KeyError:
            continue
    return out


@dataclass(frozen=True)
class StrategySpec:
    """Metadata and execution hooks for a registered screening strategy."""

    id: str
    name: str
    short_name: str
    description: str
    markets: tuple[str, ...]
    default_sort_key: str
    category: str = "trend"
    has_rs_metrics: bool = False
    uses_align_days: bool = False
    uses_yfinance: bool = False
    ashare_kline_days: int = 320
    us_yf_period: str = "18mo"
    order: int = 100
    ashare_prefilter: ASharePrefilterFn | None = None
    ashare_evaluate: AShareEvaluateFn | None = None
    ashare_funnel: AShareFunnelFn | None = None
    us_prepare: USPrepareFn | None = None
    us_finalize: USFinalizeFn | None = None

    def to_public_dict(self) -> dict[str, Any]:
        """Serialize metadata for the frontend `/api/strategies` endpoint."""
        return {
            "id": self.id,
            "name": self.name,
            "short_name": self.short_name,
            "description": self.description,
            "markets": list(self.markets),
            "category": self.category,
            "default_sort_key": self.default_sort_key,
            "has_rs_metrics": self.has_rs_metrics,
            "uses_align_days": self.uses_align_days,
            "uses_yfinance": self.uses_yfinance,
            "order": self.order,
        }


_REGISTRY: dict[str, StrategySpec] = {}


def register_strategy(spec: StrategySpec) -> StrategySpec:
    """Register or replace a strategy specification by id."""
    _REGISTRY[spec.id] = spec
    return spec


def get_strategy(strategy_id: str) -> StrategySpec | None:
    """Look up a registered strategy by id."""
    return _REGISTRY.get(strategy_id)


def list_strategies(market: str | None = None) -> list[StrategySpec]:
    """List registered strategies sorted by display order, optionally filtered by market."""
    specs = sorted(_REGISTRY.values(), key=lambda s: (s.order, s.id))
    if market:
        specs = [s for s in specs if market in s.markets]
    return specs


def resolve_strategies(market: str, strategy_ids: list[str]) -> list[StrategySpec]:
    """Validate and deduplicate requested strategy IDs for a given market."""
    if not strategy_ids:
        raise ValueError("请至少选择一个选股策略。")
    resolved: list[StrategySpec] = []
    seen: set[str] = set()
    for raw_id in strategy_ids:
        sid = str(raw_id).strip()
        if not sid or sid in seen:
            continue
        spec = _REGISTRY.get(sid)
        if spec is None:
            raise ValueError(f"未注册的选股策略：{sid}")
        if market not in spec.markets:
            raise ValueError(f"策略「{spec.name}」暂不支持 {market} 市场。")
        seen.add(sid)
        resolved.append(spec)
    if not resolved:
        raise ValueError("请至少选择一个有效的选股策略。")
    return resolved


# ---------------------------------------------------------------------------
# Built-in A-share funnel builders & hooks
# ---------------------------------------------------------------------------

def _build_ashare_common_funnel(
    pre_stats: dict[str, int],
    k_stats: dict[str, int],
) -> tuple[list[dict[str, Any]], int, int]:
    raw = pre_stats.get("raw", 0)
    after_board_st = max(
        0,
        raw
        - pre_stats.get("drop_board", 0)
        - pre_stats.get("drop_st_new", 0)
        - pre_stats.get("drop_invalid", 0),
    )
    after_mcap_liq = max(
        0,
        after_board_st
        - pre_stats.get("drop_mcap_price", 0)
        - pre_stats.get("drop_liquidity", 0),
    )
    pool = pre_stats.get("pool", 0)
    kline_ok = (
        k_stats.get("kline_tx", 0)
        + k_stats.get("kline_em", 0)
        + k_stats.get("kline_cache", 0)
    )
    after_basic_k = max(
        0,
        kline_ok - k_stats.get("drop_kline_short", 0) - k_stats.get("drop_avg_amount", 0),
    )
    after_ma = max(0, after_basic_k - k_stats.get("drop_ma_align", 0))
    kept = k_stats.get("kept", 0)

    steps = [
        {"name": "全市场快照拉取", "count": raw, "dropped": 0, "note": "活跃 A 股初始快照"},
        {
            "name": "剔除板块 / ST / 次新",
            "count": after_board_st,
            "dropped": raw - after_board_st,
            "note": f"板块-{pre_stats.get('drop_board', 0)} / ST次新-{pre_stats.get('drop_st_new', 0)}",
        },
        {
            "name": "市值 / 股价 / 流动性",
            "count": after_mcap_liq,
            "dropped": after_board_st - after_mcap_liq,
            "note": f"市值股价-{pre_stats.get('drop_mcap_price', 0)} / 成交额-{pre_stats.get('drop_liquidity', 0)}",
        },
        {
            "name": "进入 K 线精筛池",
            "count": pool,
            "dropped": max(0, after_mcap_liq - pool),
            "note": "风控/动量过滤 + 扫描上限",
        },
        {
            "name": "日线有效 & 20日均额",
            "count": after_basic_k,
            "dropped": max(0, pool - after_basic_k),
            "note": f"拉取成功 {kline_ok}，均额不足-{k_stats.get('drop_avg_amount', 0)}",
        },
        {
            "name": "均线多头排列校验",
            "count": after_ma,
            "dropped": max(0, after_basic_k - after_ma),
            "note": f"排列不符-{k_stats.get('drop_ma_align', 0)}",
        },
    ]
    return steps, after_ma, kept


def _make_ashare_prefilter(strategy_id: str) -> ASharePrefilterFn:
    def _fn(raw_rows: list[dict[str, Any]], params: Any) -> tuple[list[dict[str, Any]], dict[str, int]]:
        return ashare_screener.prefilter_snapshot(
            raw_rows,
            strategy=strategy_id,
            min_mcap_yi=params.min_mcap,
            min_avg_amount_yi=params.min_avg_amount,
            min_price=params.min_price,
            include_gem=params.include_gem,
            include_star=params.include_star,
            scan_limit=params.scan_limit,
        )

    return _fn


def _stage2_ashare_evaluate(
    item: dict[str, Any],
    kdf: pd.DataFrame,
    params: Any,
) -> tuple[dict[str, Any] | None, str]:
    return ashare_screener.evaluate_stage2_stock(
        item,
        kdf,
        align_days=params.align_days,
        min_avg_amount_yi=params.min_avg_amount,
    )


def _stage2_ashare_funnel(
    pre_stats: dict[str, int],
    k_stats: dict[str, int],
    _params: Any,
) -> list[dict[str, Any]]:
    steps, after_ma, kept = _build_ashare_common_funnel(pre_stats, k_stats)
    steps.append(
        {
            "name": "52周位置 & 斜率 & 齐头向上",
            "count": kept,
            "dropped": max(0, after_ma - kept),
            "note": (
                f"52周-{k_stats.get('drop_52w_pos', 0)} / "
                f"斜率-{k_stats.get('drop_sma_slope', 0)} / "
                f"均线缠绕-{k_stats.get('drop_ma_chop', 0)}"
            ),
        }
    )
    return steps


def _livermore_ashare_evaluate(
    item: dict[str, Any],
    kdf: pd.DataFrame,
    params: Any,
) -> tuple[dict[str, Any] | None, str]:
    return ashare_screener.evaluate_livermore_stock(
        item,
        kdf,
        min_avg_amount_yi=params.min_avg_amount,
    )


def _livermore_ashare_funnel(
    pre_stats: dict[str, int],
    k_stats: dict[str, int],
    _params: Any,
) -> list[dict[str, Any]]:
    steps, after_ma, kept = _build_ashare_common_funnel(pre_stats, k_stats)
    steps.append(
        {
            "name": "10日相对量能 >= 1.5",
            "count": kept,
            "dropped": max(0, after_ma - kept),
            "note": f"量能不足-{k_stats.get('drop_rel_vol', 0)}",
        }
    )
    return steps


def _make_chart_ashare_evaluate(strategy_id: str) -> AShareEvaluateFn:
    def _fn(
        item: dict[str, Any],
        kdf: pd.DataFrame,
        params: Any,
    ) -> tuple[dict[str, Any] | None, str]:
        clean_filter = bool(getattr(params, "clean_chart_filter", True))
        return ashare_screener.evaluate_chart_pattern_stock(
            item,
            kdf,
            strategy=strategy_id,
            min_avg_amount_yi=params.min_avg_amount,
            clean_chart_filter=clean_filter,
        )

    return _fn


def _make_chart_ashare_funnel(step_label: str, pattern_drop_keys: tuple[str, ...]) -> AShareFunnelFn:
    def _fn(
        pre_stats: dict[str, int],
        k_stats: dict[str, int],
        params: Any,
    ) -> list[dict[str, Any]]:
        raw = pre_stats.get("raw", 0)
        after_board_st = max(
            0,
            raw
            - pre_stats.get("drop_board", 0)
            - pre_stats.get("drop_st_new", 0)
            - pre_stats.get("drop_invalid", 0),
        )
        after_mcap_liq = max(
            0,
            after_board_st
            - pre_stats.get("drop_mcap_price", 0)
            - pre_stats.get("drop_liquidity", 0),
        )
        pool = pre_stats.get("pool", 0)
        kline_ok = (
            k_stats.get("kline_tx", 0)
            + k_stats.get("kline_em", 0)
            + k_stats.get("kline_cache", 0)
        )
        after_basic_k = max(
            0,
            kline_ok - k_stats.get("drop_kline_short", 0) - k_stats.get("drop_avg_amount", 0),
        )
        after_trend = max(0, after_basic_k - k_stats.get("drop_trend_base", 0))
        pattern_drops = sum(k_stats.get(k, 0) for k in pattern_drop_keys)
        after_pattern = max(0, after_trend - pattern_drops)
        kept = k_stats.get("kept", 0)

        steps = [
            {"name": "全市场快照拉取", "count": raw, "dropped": 0, "note": "活跃 A 股初始快照"},
            {
                "name": "剔除板块 / ST / 次新",
                "count": after_board_st,
                "dropped": raw - after_board_st,
                "note": f"板块-{pre_stats.get('drop_board', 0)} / ST次新-{pre_stats.get('drop_st_new', 0)}",
            },
            {
                "name": "市值 / 股价 / 流动性",
                "count": after_mcap_liq,
                "dropped": after_board_st - after_mcap_liq,
                "note": f"市值股价-{pre_stats.get('drop_mcap_price', 0)} / 成交额-{pre_stats.get('drop_liquidity', 0)}",
            },
            {
                "name": "进入 K 线精筛池",
                "count": pool,
                "dropped": max(0, after_mcap_liq - pool),
                "note": "风控/初筛排序 + 扫描上限",
            },
            {
                "name": "日线有效 & 20日均额",
                "count": after_basic_k,
                "dropped": max(0, pool - after_basic_k),
                "note": f"拉取成功 {kline_ok}，均额不足-{k_stats.get('drop_avg_amount', 0)}",
            },
            {
                "name": "趋势底座校验",
                "count": after_trend,
                "dropped": max(0, after_basic_k - after_trend),
                "note": f"趋势底座不符-{k_stats.get('drop_trend_base', 0)}",
            },
            {
                "name": step_label,
                "count": after_pattern,
                "dropped": max(0, after_trend - after_pattern),
                "note": f"形态未达标-{pattern_drops}",
            },
        ]
        if bool(getattr(params, "clean_chart_filter", True)):
            steps.append(
                {
                    "name": "画质过滤（去毛刺/重套牢）",
                    "count": kept,
                    "dropped": max(0, after_pattern - kept),
                    "note": f"画质淘汰-{k_stats.get('drop_chart_quality', 0)}",
                }
            )
        return steps

    return _fn


# ---------------------------------------------------------------------------
# Built-in US strategy prepare & finalize hooks (support shared yfinance OHLCV map)
# ---------------------------------------------------------------------------

def _build_us_stage2_funnel(
    total_count: int,
    stats: dict[str, int],
    use_yfinance: bool,
) -> list[dict[str, Any]]:
    raw = stats.get("raw", 0)
    after_bl = max(0, raw - stats.get("blacklisted", 0) - stats.get("invalid_data", 0))
    kept = stats.get("kept", 0)
    after_tv_rules = max(
        0,
        after_bl
        - stats.get("drop_ma_align", 0)
        - stats.get("drop_52w_pos", 0)
        - stats.get("drop_crash", 0)
        - stats.get("drop_spike", 0),
    )
    steps = [
        {
            "name": "TradingView 扫描命中",
            "count": total_count,
            "dropped": 0,
            "note": f"拉取头部 {raw} 只",
        },
        {
            "name": "剔除黑名单 / 缺失数据",
            "count": after_bl,
            "dropped": max(0, raw - after_bl),
            "note": f"黑名单-{stats.get('blacklisted', 0)}",
        },
        {
            "name": "多头排列 & 52周位置 & 风控",
            "count": after_tv_rules,
            "dropped": max(0, after_bl - after_tv_rules),
            "note": (
                f"均线-{stats.get('drop_ma_align', 0)} / "
                f"52周-{stats.get('drop_52w_pos', 0)} / "
                f"涨跌风控-{stats.get('drop_crash', 0) + stats.get('drop_spike', 0)}"
            ),
        },
    ]
    if use_yfinance:
        steps.append(
            {
                "name": "yfinance 斜率 & 齐头向上",
                "count": kept,
                "dropped": max(0, after_tv_rules - kept),
                "note": (
                    f"斜率-{stats.get('drop_sma_slope', 0)} / "
                    f"缠绕-{stats.get('drop_ma_chop', 0)}"
                ),
            }
        )
    return steps


def _build_us_livermore_funnel(
    total_count: int,
    stats: dict[str, int],
) -> list[dict[str, Any]]:
    raw = stats.get("raw", 0)
    after_bl = max(0, raw - stats.get("blacklisted", 0) - stats.get("invalid_data", 0))
    kept = stats.get("kept", 0)
    return [
        {
            "name": "TradingView 扫描命中",
            "count": total_count,
            "dropped": 0,
            "note": f"拉取头部 {raw} 只",
        },
        {
            "name": "剔除黑名单 / 缺失数据",
            "count": after_bl,
            "dropped": max(0, raw - after_bl),
            "note": f"黑名单-{stats.get('blacklisted', 0)}",
        },
        {
            "name": "涨跌风控过滤",
            "count": kept,
            "dropped": max(0, after_bl - kept),
            "note": f"暴跌-{stats.get('drop_crash', 0)} / 脉冲-{stats.get('drop_spike', 0)}",
        },
    ]


def _verify_stage2_from_ohlcv_map(
    candidates: list[dict[str, Any]],
    ohlcv_map: dict[str, pd.DataFrame],
    align_days: int,
    clean_chart_filter: bool = False,
) -> tuple[list[dict[str, Any]], int, int, int, int]:
    """Evaluate Stage 2 yfinance slope/alignment/VCP rules against a shared OHLCV map."""
    verified: list[dict[str, Any]] = []
    dropped_sma_not_rising = 0
    dropped_ma_chop = 0
    dropped_yf_missing = 0
    dropped_chart_quality = 0

    for item in candidates:
        yf_sym = str(item["symbol"]).replace(".", "-")
        kdf = ohlcv_map.get(yf_sym)
        if kdf is None or len(kdf) < 225:
            dropped_yf_missing += 1
            continue

        close_s = kdf["close"].astype(float)
        high_s = kdf["high"].astype(float)
        low_s = kdf["low"].astype(float)
        vol_s = kdf["volume"].astype(float)

        ok_200, sma200 = livermore_sync._is_sma_rising(close_s, 200, (5, 20), require_monotonic=True)
        ok_150, _ = livermore_sync._is_sma_rising(close_s, 150, (5, 10), require_monotonic=True)
        ok_50, _ = livermore_sync._is_sma_rising(close_s, 50, (5, 10), require_monotonic=True)
        if not (ok_200 and ok_150 and ok_50):
            dropped_sma_not_rising += 1
            continue

        aligned_days, dist_ma5_pct = livermore_sync._count_sustained_ma_alignment(close_s)
        if aligned_days < align_days or dist_ma5_pct is None or dist_ma5_pct < -2.0:
            dropped_ma_chop += 1
            continue

        quality: dict[str, Any] | None = None
        if evaluate_chart_quality is not None:
            quality = evaluate_chart_quality(kdf, market="us", strategy="stage2")
            if clean_chart_filter and not quality["passed"]:
                dropped_chart_quality += 1
                continue

        sma200_now = float(sma200.iloc[-1])
        sma200_1m_ago = float(sma200.iloc[-21])
        sma200_1m_chg_pct = round((sma200_now - sma200_1m_ago) / sma200_1m_ago * 100, 2)

        daily_range_pct = ((high_s - low_s) / close_s * 100).dropna()
        atr10_pct = float(daily_range_pct.tail(10).mean()) if len(daily_range_pct) >= 10 else None
        atr40_pct = float(daily_range_pct.tail(40).mean()) if len(daily_range_pct) >= 40 else None
        contraction_ratio = (
            round(atr10_pct / atr40_pct, 2)
            if atr10_pct is not None and atr40_pct and atr40_pct > 0
            else None
        )

        vol5 = float(vol_s.tail(5).mean()) if len(vol_s) >= 5 else None
        vol30 = float(vol_s.tail(30).mean()) if len(vol_s) >= 30 else None
        vol_5_30_ratio = round(vol5 / vol30, 2) if vol5 is not None and vol30 and vol30 > 0 else None

        enriched = dict(item)
        enriched["aligned_days"] = aligned_days
        enriched["dist_ma5_pct"] = dist_ma5_pct
        enriched["sma200_1m_chg_pct"] = sma200_1m_chg_pct
        enriched["vol_contraction_ratio"] = contraction_ratio
        enriched["vol_5_30_ratio"] = vol_5_30_ratio
        if quality is not None:
            enriched["chart_quality_score"] = quality["chart_quality_score"]
            enriched["overhead_supply_pct"] = quality["overhead_supply_pct"]
        enriched["pattern_tag"] = livermore_sync.classify_stage2_pattern(enriched)
        verified.append(enriched)

    return verified, dropped_sma_not_rising, dropped_ma_chop, dropped_yf_missing, dropped_chart_quality


def _stage2_us_prepare(
    params: Any,
    _log_cb: Callable[[str], None] | None,
    cancel_event: threading.Event | None,
) -> dict[str, Any]:
    if cancel_event is not None and cancel_event.is_set():
        raise livermore_sync.ScreeningCancelled("任务已取消")
    raw_rows, total_count = livermore_sync.fetch_tradingview_candidates(strategy="stage2")
    effective_top = params.top if params.top > 0 else None
    pre_df, stats = livermore_sync.filter_stage2_candidates(
        raw_rows,
        top_n=effective_top,
        use_yfinance=False,
        align_days=params.align_days,
        cancel_event=cancel_event,
    )
    pre_list = pre_df.to_dict(orient="records") if not pre_df.empty else []
    pool_limit = max(effective_top * 5, 140) if effective_top else 250
    yf_candidates = pre_list[:pool_limit] if params.use_yfinance else []
    yf_tickers = [str(c["symbol"]).replace(".", "-") for c in yf_candidates]
    return {
        "raw_rows": raw_rows,
        "total_count": total_count,
        "pre_list": pre_list,
        "yf_candidates": yf_candidates,
        "yf_tickers": yf_tickers,
        "stats": stats,
    }


def _stage2_us_finalize(
    prep: dict[str, Any],
    params: Any,
    shared_ohlcv: dict[str, pd.DataFrame] | pd.DataFrame | None,
    log_cb: Callable[[str], None] | None,
    cancel_event: threading.Event | None,
) -> tuple[pd.DataFrame, dict[str, int], list[dict[str, Any]], str]:
    stats = dict(prep["stats"])
    effective_top = params.top if params.top > 0 else None
    ohlcv_map = _normalize_shared_ohlcv(shared_ohlcv, prep.get("yf_tickers") or [])

    if params.use_yfinance and prep["yf_candidates"]:
        if ohlcv_map is not None:
            verified, drop_slope, drop_chop, drop_missing, drop_quality = (
                _verify_stage2_from_ohlcv_map(
                    prep["yf_candidates"],
                    ohlcv_map,
                    align_days=params.align_days,
                    clean_chart_filter=False,
                )
            )
        else:
            res = livermore_sync.verify_sma200_and_vcp_with_yfinance(
                prep["yf_candidates"],
                align_days=params.align_days,
                log_callback=log_cb,
                cancel_event=cancel_event,
            )
            verified, drop_slope, drop_chop, drop_missing = res[0], res[1], res[2], res[3]
            drop_quality = res[4] if len(res) > 4 else 0
        stats["drop_sma_slope"] = drop_slope
        stats["drop_ma_chop"] = drop_chop
        stats["drop_yf_missing"] = drop_missing
        stats["drop_chart_quality"] = drop_quality
        final_rows = verified
        data_source = "TradingView + yfinance"
    else:
        final_rows = prep["pre_list"]
        data_source = "TradingView"

    stats["kept"] = len(final_rows)
    df = pd.DataFrame(final_rows)
    if not df.empty:
        df = df.sort_values(by="rs_score", ascending=False).reset_index(drop=True)
        if effective_top is not None:
            df = df.head(effective_top).reset_index(drop=True)

    funnel_steps = _build_us_stage2_funnel(prep["total_count"], stats, params.use_yfinance)
    return df, stats, funnel_steps, data_source


def _livermore_us_prepare(
    _params: Any,
    _log_cb: Callable[[str], None] | None,
    cancel_event: threading.Event | None,
) -> dict[str, Any]:
    if cancel_event is not None and cancel_event.is_set():
        raise livermore_sync.ScreeningCancelled("任务已取消")
    raw_rows, total_count = livermore_sync.fetch_tradingview_candidates(strategy="livermore")
    return {
        "raw_rows": raw_rows,
        "total_count": total_count,
        "yf_tickers": [],
    }


def _livermore_us_finalize(
    prep: dict[str, Any],
    params: Any,
    _shared_ohlcv: dict[str, pd.DataFrame] | pd.DataFrame | None,
    _log_cb: Callable[[str], None] | None,
    _cancel_event: threading.Event | None,
) -> tuple[pd.DataFrame, dict[str, int], list[dict[str, Any]], str]:
    effective_top = params.top if params.top > 0 else None
    df, stats = livermore_sync.filter_livermore_candidates(prep["raw_rows"])
    if effective_top is not None and not df.empty:
        df = df.head(effective_top).reset_index(drop=True)
    funnel_steps = _build_us_livermore_funnel(prep["total_count"], stats)
    return df, stats, funnel_steps, "TradingView"


def _make_chart_us_prepare(strategy_id: str) -> USPrepareFn:
    def _fn(
        params: Any,
        _log_cb: Callable[[str], None] | None,
        cancel_event: threading.Event | None,
    ) -> dict[str, Any]:
        if cancel_event is not None and cancel_event.is_set():
            raise livermore_sync.ScreeningCancelled("任务已取消")
        raw_rows, total_count = livermore_sync.fetch_tradingview_candidates(strategy=strategy_id)
        stats: dict[str, int] = {
            "raw": len(raw_rows),
            "blacklisted": 0,
            "invalid_data": 0,
            "drop_pre_filter": 0,
            "drop_yf_missing": 0,
            "drop_kline_short": 0,
            "drop_trend_base": 0,
            "drop_vcp_contraction": 0,
            "drop_pocket_vol": 0,
            "drop_n_pillar": 0,
            "drop_n_pullback": 0,
            "drop_ep_signal": 0,
            "drop_weekly_base": 0,
            "drop_weekly_breakout": 0,
            "drop_chart_quality": 0,
            "kept": 0,
        }
        pre_filtered: list[dict[str, Any]] = []
        for row in raw_rows:
            ticker = str(row.get("name") or "").strip().upper()
            if not ticker:
                stats["invalid_data"] += 1
                continue
            if ticker in livermore_sync.BLACKLIST_SYMBOLS:
                stats["blacklisted"] += 1
                continue

            close_f = livermore_sync._to_float(row.get("close"))
            change_f = livermore_sync._to_float(row.get("change"), 0.0)
            hi52_f = livermore_sync._to_float(row.get("price_52_week_high"))
            lo52_f = livermore_sync._to_float(row.get("price_52_week_low"))
            avg_vol_f = livermore_sync._to_float(row.get("average_volume_30d_calc"), 0.0) or 0.0
            mcap_f = livermore_sync._to_float(row.get("market_cap_basic"), 0.0) or 0.0

            if close_f is None or close_f <= 0 or change_f is None:
                stats["invalid_data"] += 1
                continue

            if strategy_id == "vcp":
                sma50_f = livermore_sync._to_float(row.get("SMA50"))
                sma150_f = livermore_sync._to_float(row.get("SMA150"))
                sma200_f = livermore_sync._to_float(row.get("SMA200"))
                if hi52_f and lo52_f and (close_f < lo52_f * 1.22 or close_f < hi52_f * 0.76):
                    stats["drop_pre_filter"] += 1
                    continue
                if (
                    sma50_f is not None
                    and sma150_f is not None
                    and sma200_f is not None
                    and not (close_f >= sma50_f * 0.985 and sma50_f > sma150_f > sma200_f)
                ):
                    stats["drop_pre_filter"] += 1
                    continue
            elif strategy_id == "pocket_pivot":
                if change_f < 1.0 or change_f > 15.0:
                    stats["drop_pre_filter"] += 1
                    continue
            elif strategy_id == "n_pullback":
                if change_f < -3.0 or change_f > 9.0:
                    stats["drop_pre_filter"] += 1
                    continue
            elif strategy_id == "ep_htf":
                if change_f < -3.5:
                    stats["drop_pre_filter"] += 1
                    continue
            elif strategy_id == "weekly_breakout":
                if hi52_f and close_f < hi52_f * 0.78:
                    stats["drop_pre_filter"] += 1
                    continue

            pre_filtered.append(
                {
                    "symbol": ticker,
                    "longbridge_symbol": f"{ticker}.US",
                    "name": row.get("description") or "",
                    "exchange": row.get("exchange") or "",
                    "tv_change_pct": round(change_f, 2),
                    "avg_volume_30d": int(round(avg_vol_f)),
                    "market_cap_b": round(mcap_f / 1e9, 2),
                }
            )

        effective_top = params.top if params.top > 0 else None
        pool_limit = max(effective_top * 5, 120) if effective_top else 220
        pool = pre_filtered[:pool_limit]
        yf_tickers = [c["symbol"].replace(".", "-") for c in pool]
        return {
            "raw_rows": raw_rows,
            "total_count": total_count,
            "pool": pool,
            "yf_tickers": yf_tickers,
            "stats": stats,
        }

    return _fn


def _make_chart_us_finalize(
    strategy_id: str,
    step_label: str,
    pattern_drop_keys: tuple[str, ...],
) -> USFinalizeFn:
    def _fn(
        prep: dict[str, Any],
        params: Any,
        shared_ohlcv: dict[str, pd.DataFrame] | pd.DataFrame | None,
        log_cb: Callable[[str], None] | None,
        cancel_event: threading.Event | None,
    ) -> tuple[pd.DataFrame, dict[str, int], list[dict[str, Any]], str]:
        assert evaluate_chart_strategy is not None
        stats = dict(prep["stats"])
        pool: list[dict[str, Any]] = prep["pool"]
        clean_filter = bool(getattr(params, "clean_chart_filter", True))
        effective_top = params.top if params.top > 0 else None

        ohlcv_map = _normalize_shared_ohlcv(shared_ohlcv, prep.get("yf_tickers") or [])
        if ohlcv_map is None and pool:
            period = "2y" if strategy_id == "weekly_breakout" else "18mo"
            ohlcv_map = livermore_sync.fetch_yfinance_ohlcv_batch(
                prep["yf_tickers"],
                period=period,
                log_callback=log_cb,
                cancel_event=cancel_event,
            )
        ohlcv_map = ohlcv_map or {}

        kept_rows: list[dict[str, Any]] = []
        for meta in pool:
            if cancel_event is not None and cancel_event.is_set():
                raise livermore_sync.ScreeningCancelled("任务已取消")
            yf_sym = str(meta["symbol"]).replace(".", "-")
            kdf = ohlcv_map.get(yf_sym)
            if kdf is None or kdf.empty:
                stats["drop_yf_missing"] += 1
                continue
            chart_res, reason = evaluate_chart_strategy(
                strategy=strategy_id,
                df=kdf,
                market="us",
                clean_chart_filter=clean_filter,
            )
            if chart_res is None:
                stats[reason] = stats.get(reason, 0) + 1
                continue
            kept_rows.append(
                {
                    "symbol": meta["symbol"],
                    "longbridge_symbol": meta["longbridge_symbol"],
                    "name": meta["name"],
                    "exchange": meta["exchange"],
                    **chart_res,
                    "avg_volume_30d": meta["avg_volume_30d"],
                    "market_cap_b": meta["market_cap_b"],
                }
            )

        stats["kept"] = len(kept_rows)
        df = pd.DataFrame(kept_rows)
        if not df.empty:
            sort_cols = [c for c in ("setup_score", "rs_score") if c in df.columns]
            if sort_cols:
                df = df.sort_values(by=sort_cols, ascending=[False] * len(sort_cols)).reset_index(
                    drop=True
                )
            if effective_top is not None:
                df = df.head(effective_top).reset_index(drop=True)

        raw = stats.get("raw", 0)
        after_bl = max(0, raw - stats.get("blacklisted", 0) - stats.get("invalid_data", 0))
        after_pre = max(0, after_bl - stats.get("drop_pre_filter", 0))
        after_yf = max(0, len(pool) - stats.get("drop_yf_missing", 0) - stats.get("drop_kline_short", 0))
        after_trend = max(0, after_yf - stats.get("drop_trend_base", 0))
        pattern_drops = sum(stats.get(k, 0) for k in pattern_drop_keys)
        after_pattern = max(0, after_trend - pattern_drops)
        kept = stats["kept"]

        funnel_steps = [
            {
                "name": "TradingView 扫描命中",
                "count": prep["total_count"],
                "dropped": 0,
                "note": f"拉取头部 {raw} 只",
            },
            {
                "name": "黑名单 & 轻量前置初筛",
                "count": after_pre,
                "dropped": max(0, raw - after_pre),
                "note": f"黑名单-{stats.get('blacklisted', 0)} / 前置-{stats.get('drop_pre_filter', 0)}",
            },
            {
                "name": "yfinance 行情 & 趋势底座",
                "count": after_trend,
                "dropped": max(0, len(pool) - after_trend),
                "note": f"缺失-{stats.get('drop_yf_missing', 0) + stats.get('drop_kline_short', 0)} / 趋势-{stats.get('drop_trend_base', 0)}",
            },
            {
                "name": step_label,
                "count": after_pattern,
                "dropped": max(0, after_trend - after_pattern),
                "note": f"形态未达标-{pattern_drops}",
            },
        ]
        if clean_filter:
            funnel_steps.append(
                {
                    "name": "画质过滤（去毛刺/重套牢）",
                    "count": kept,
                    "dropped": max(0, after_pattern - kept),
                    "note": f"画质淘汰-{stats.get('drop_chart_quality', 0)}",
                }
            )
        return df, stats, funnel_steps, "TradingView + yfinance"

    return _fn


# ---------------------------------------------------------------------------
# Register built-in strategies (classic + chart patterns)
# ---------------------------------------------------------------------------

register_strategy(
    StrategySpec(
        id="stage2",
        name="Stage 2 趋势模板",
        short_name="Stage 2",
        description="《股票魔法师》第二阶段趋势模板：严格多头排列、52周强度、中长线斜率与连续齐头向上。",
        markets=("ashare", "us"),
        default_sort_key="rs_score",
        category="trend",
        has_rs_metrics=True,
        uses_align_days=True,
        uses_yfinance=True,
        ashare_kline_days=280,
        us_yf_period="18mo",
        order=10,
        ashare_prefilter=_make_ashare_prefilter("stage2"),
        ashare_evaluate=_stage2_ashare_evaluate,
        ashare_funnel=_stage2_ashare_funnel,
        us_prepare=_stage2_us_prepare,
        us_finalize=_stage2_us_finalize,
    )
)

register_strategy(
    StrategySpec(
        id="livermore",
        name="Livermore 放量波段",
        short_name="Livermore",
        description="利弗莫尔强势放量波段：站稳50/200日均线多头上方，叠加10日相对放量突破信号。",
        markets=("ashare", "us"),
        default_sort_key="relative_volume_10d",
        category="momentum",
        has_rs_metrics=False,
        uses_align_days=False,
        uses_yfinance=False,
        ashare_kline_days=260,
        order=20,
        ashare_prefilter=_make_ashare_prefilter("livermore"),
        ashare_evaluate=_livermore_ashare_evaluate,
        ashare_funnel=_livermore_ashare_funnel,
        us_prepare=_livermore_us_prepare,
        us_finalize=_livermore_us_finalize,
    )
)

if evaluate_chart_strategy is not None and hasattr(ashare_screener, "evaluate_chart_pattern_stock"):
    register_strategy(
        StrategySpec(
            id="vcp",
            name="真·VCP 波动收缩",
            short_name="真·VCP",
            description="波动率逐级收缩 + 右侧紧绷地量蓄势或突破枢轴。",
            markets=("ashare", "us"),
            default_sort_key="setup_score",
            category="pattern",
            has_rs_metrics=True,
            uses_align_days=False,
            uses_yfinance=True,
            ashare_kline_days=280,
            us_yf_period="18mo",
            order=30,
            ashare_prefilter=_make_ashare_prefilter("vcp"),
            ashare_evaluate=_make_chart_ashare_evaluate("vcp"),
            ashare_funnel=_make_chart_ashare_funnel("VCP 波动逐级收缩", ("drop_vcp_contraction",)),
            us_prepare=_make_chart_us_prepare("vcp"),
            us_finalize=_make_chart_us_finalize("vcp", "VCP 波动逐级收缩", ("drop_vcp_contraction",)),
        )
    )
    register_strategy(
        StrategySpec(
            id="pocket_pivot",
            name="口袋支点 + 均线粘合",
            short_name="口袋支点",
            description="平台内部机构抢筹点火：放量超过近10日最大阴量且贴近粘合均线。",
            markets=("ashare", "us"),
            default_sort_key="setup_score",
            category="pattern",
            has_rs_metrics=True,
            uses_align_days=False,
            uses_yfinance=True,
            ashare_kline_days=280,
            us_yf_period="18mo",
            order=40,
            ashare_prefilter=_make_ashare_prefilter("pocket_pivot"),
            ashare_evaluate=_make_chart_ashare_evaluate("pocket_pivot"),
            ashare_funnel=_make_chart_ashare_funnel("口袋支点量价点火", ("drop_pocket_vol",)),
            us_prepare=_make_chart_us_prepare("pocket_pivot"),
            us_finalize=_make_chart_us_finalize("pocket_pivot", "口袋支点量价点火", ("drop_pocket_vol",)),
        )
    )
    register_strategy(
        StrategySpec(
            id="n_pullback",
            name="N字回踩二波",
            short_name="N字回踩",
            description="标志性放量启动大阳/涨停立柱后 2~7 日缩量回踩不破底，低吸或反包二波。",
            markets=("ashare", "us"),
            default_sort_key="setup_score",
            category="pattern",
            has_rs_metrics=True,
            uses_align_days=False,
            uses_yfinance=True,
            ashare_kline_days=260,
            us_yf_period="18mo",
            order=50,
            ashare_prefilter=_make_ashare_prefilter("n_pullback"),
            ashare_evaluate=_make_chart_ashare_evaluate("n_pullback"),
            ashare_funnel=_make_chart_ashare_funnel(
                "阳柱启动 & 缩量回踩", ("drop_n_pillar", "drop_n_pullback")
            ),
            us_prepare=_make_chart_us_prepare("n_pullback"),
            us_finalize=_make_chart_us_finalize(
                "n_pullback", "阳柱启动 & 缩量回踩", ("drop_n_pillar", "drop_n_pullback")
            ),
        )
    )
    register_strategy(
        StrategySpec(
            id="ep_htf",
            name="EP 跳空 / 高位旗形",
            short_name="EP / 旗形",
            description="标志性放量跳空突破（EP）或旗杆急涨后缩量高位紧绷旗形（HTF）且缺口不补。",
            markets=("ashare", "us"),
            default_sort_key="setup_score",
            category="pattern",
            has_rs_metrics=True,
            uses_align_days=False,
            uses_yfinance=True,
            ashare_kline_days=260,
            us_yf_period="18mo",
            order=60,
            ashare_prefilter=_make_ashare_prefilter("ep_htf"),
            ashare_evaluate=_make_chart_ashare_evaluate("ep_htf"),
            ashare_funnel=_make_chart_ashare_funnel("EP 跳空 / 高位旗形", ("drop_ep_signal",)),
            us_prepare=_make_chart_us_prepare("ep_htf"),
            us_finalize=_make_chart_us_finalize("ep_htf", "EP 跳空 / 高位旗形", ("drop_ep_signal",)),
        )
    )
    register_strategy(
        StrategySpec(
            id="weekly_breakout",
            name="周线大底突破",
            short_name="周线大底",
            description="Stage 1 长期大箱体底部放量突破左峰，30周均线走平转多。",
            markets=("ashare", "us"),
            default_sort_key="setup_score",
            category="pattern",
            has_rs_metrics=True,
            uses_align_days=False,
            uses_yfinance=True,
            ashare_kline_days=getattr(ashare_screener, "WEEKLY_KLINE_DAYS", 420),
            us_yf_period="2y",
            order=70,
            ashare_prefilter=_make_ashare_prefilter("weekly_breakout"),
            ashare_evaluate=_make_chart_ashare_evaluate("weekly_breakout"),
            ashare_funnel=_make_chart_ashare_funnel(
                "周线大箱体放量破左峰", ("drop_weekly_base", "drop_weekly_breakout")
            ),
            us_prepare=_make_chart_us_prepare("weekly_breakout"),
            us_finalize=_make_chart_us_finalize(
                "weekly_breakout",
                "周线大箱体放量破左峰",
                ("drop_weekly_base", "drop_weekly_breakout"),
            ),
        )
    )
