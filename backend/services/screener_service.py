"""Service wrapping ashare_screener.py and livermore_sync.py for background execution."""

from __future__ import annotations

import math
import threading
import time
from typing import Any, Callable

import pandas as pd

import ashare_screener
import livermore_sync
from backend.schemas import AShareRunParams, USRunParams


def _sanitize_value(val: Any) -> Any:
    if val is None:
        return None
    if isinstance(val, float):
        if math.isnan(val) or math.isinf(val):
            return None
        return val
    if hasattr(val, "item"):
        try:
            py_val = val.item()
            if isinstance(py_val, float) and (math.isnan(py_val) or math.isinf(py_val)):
                return None
            return py_val
        except Exception:
            return str(val)
    return val


def _df_to_records(df: pd.DataFrame) -> list[dict[str, Any]]:
    if df is None or df.empty:
        return []
    records = df.to_dict(orient="records")
    return [{str(k): _sanitize_value(v) for k, v in row.items()} for row in records]


def _compute_pattern_counts(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    counts: dict[str, int] = {}
    for row in results:
        tag = str(row.get("pattern_tag") or "未分类")
        counts[tag] = counts.get(tag, 0) + 1
    return [
        {"tag": tag, "count": cnt}
        for tag, cnt in sorted(counts.items(), key=lambda kv: kv[1], reverse=True)
    ]


def _build_ashare_funnel(
    pre_stats: dict[str, int],
    k_stats: dict[str, int],
    strategy: str,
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
    kline_ok = k_stats.get("kline_tx", 0) + k_stats.get("kline_em", 0)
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
            "note": f"风控/动量过滤 + 扫描上限",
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
    if strategy == "stage2":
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
    else:
        steps.append(
            {
                "name": "10日相对量能 >= 1.5",
                "count": kept,
                "dropped": max(0, after_ma - kept),
                "note": f"量能不足-{k_stats.get('drop_rel_vol', 0)}",
            }
        )
    return steps


def _build_us_funnel(
    total_count: int,
    stats: dict[str, int],
    strategy: str,
    use_yfinance: bool,
) -> list[dict[str, Any]]:
    raw = stats.get("raw", 0)
    after_bl = max(0, raw - stats.get("blacklisted", 0) - stats.get("invalid_data", 0))
    kept = stats.get("kept", 0)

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
    ]
    if strategy == "stage2":
        after_tv_rules = max(
            0,
            after_bl
            - stats.get("drop_ma_align", 0)
            - stats.get("drop_52w_pos", 0)
            - stats.get("drop_crash", 0)
            - stats.get("drop_spike", 0),
        )
        steps.append(
            {
                "name": "多头排列 & 52周位置 & 风控",
                "count": after_tv_rules,
                "dropped": max(0, after_bl - after_tv_rules),
                "note": (
                    f"均线-{stats.get('drop_ma_align', 0)} / "
                    f"52周-{stats.get('drop_52w_pos', 0)} / "
                    f"涨跌风控-{stats.get('drop_crash', 0) + stats.get('drop_spike', 0)}"
                ),
            }
        )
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
    else:
        steps.append(
            {
                "name": "涨跌风控过滤",
                "count": kept,
                "dropped": max(0, after_bl - kept),
                "note": f"暴跌-{stats.get('drop_crash', 0)} / 脉冲-{stats.get('drop_spike', 0)}",
            }
        )
    return steps


def execute_ashare_screening(
    params: AShareRunParams,
    emit: Callable[[str, float, int, int, int, str | None], None],
    cancel_event: threading.Event,
) -> dict[str, Any]:
    """Run A-share screening end-to-end and return normalized payload for persistence."""
    t0 = time.time()
    ashare_screener.configure_network(use_proxy=params.use_proxy)

    emit("拉取全市场快照", 5.0, 0, 0, 0, "开始拉取 A 股全市场初筛快照（腾讯主力 / 东财 / 新浪回退）...")
    raw_rows, snapshot_source = ashare_screener.fetch_market_snapshot(
        strategy=params.strategy,
        min_avg_amount_yi=params.min_avg_amount,
        log_callback=lambda msg: emit("拉取全市场快照", 8.0, 0, 0, 0, msg),
        cancel_event=cancel_event,
    )

    if cancel_event.is_set():
        raise ashare_screener.ScreeningCancelled("任务已取消")

    emit(
        "初筛过滤",
        15.0,
        0,
        len(raw_rows),
        0,
        f"快照获取成功（数据源：{snapshot_source}，原始 {len(raw_rows)} 只），正在执行第一层快速初筛...",
    )

    candidates, pre_stats = ashare_screener.prefilter_snapshot(
        raw_rows,
        strategy=params.strategy,
        min_mcap_yi=params.min_mcap,
        min_avg_amount_yi=params.min_avg_amount,
        min_price=params.min_price,
        include_gem=params.include_gem,
        include_star=params.include_star,
        scan_limit=params.scan_limit,
    )

    emit(
        "历史日线精筛",
        20.0,
        0,
        len(candidates),
        0,
        f"初筛完成，进入 K 线精筛池：{len(candidates)} 只（并发线程={params.workers}）",
    )

    def _on_progress(done: int, total: int, k_stats: dict[str, int]) -> None:
        pct = 20.0 + (75.0 * done / total) if total > 0 else 95.0
        emit("历史日线精筛", round(pct, 1), done, total, k_stats.get("kept", 0), None)

    df, k_stats = ashare_screener.run_kline_screening(
        candidates=candidates,
        strategy=params.strategy,
        align_days=params.align_days,
        min_avg_amount_yi=params.min_avg_amount,
        workers=params.workers,
        progress_callback=_on_progress,
        log_callback=lambda msg: emit("历史日线精筛", 50.0, 0, len(candidates), 0, msg),
        cancel_event=cancel_event,
    )

    if params.top > 0 and not df.empty:
        df = df.head(params.top).reset_index(drop=True)

    results = _df_to_records(df)
    funnel_steps = _build_ashare_funnel(pre_stats, k_stats, params.strategy)
    pattern_counts = _compute_pattern_counts(results)
    duration_sec = round(time.time() - t0, 2)

    emit(
        "完成",
        100.0,
        len(candidates),
        len(candidates),
        len(results),
        f"A 股选股完成！最终命中 {len(results)} 只标的，总耗时 {duration_sec:.1f}s。",
    )

    return {
        "market": "ashare",
        "strategy": params.strategy,
        "params": params.model_dump(),
        "data_source": snapshot_source,
        "duration_sec": duration_sec,
        "stats": {
            "pre_stats": pre_stats,
            "k_stats": k_stats,
            "funnel_steps": funnel_steps,
            "pattern_counts": pattern_counts,
        },
        "results": results,
    }


def execute_us_screening(
    params: USRunParams,
    emit: Callable[[str, float, int, int, int, str | None], None],
    cancel_event: threading.Event,
) -> dict[str, Any]:
    """Run US stock screening end-to-end and return normalized payload for persistence."""
    t0 = time.time()
    effective_top = params.top if params.top > 0 else None

    if cancel_event.is_set():
        raise livermore_sync.ScreeningCancelled("任务已取消")

    emit("扫描 TradingView 美股", 15.0, 0, 0, 0, f"正在请求 TradingView 美股扫描接口（策略={params.strategy}）...")
    raw_rows, total_count = livermore_sync.fetch_tradingview_candidates(strategy=params.strategy)

    if cancel_event.is_set():
        raise livermore_sync.ScreeningCancelled("任务已取消")

    emit(
        "技术面与趋势校验",
        40.0,
        0,
        len(raw_rows),
        0,
        f"TradingView 命中总数 {total_count}，拉取前 {len(raw_rows)} 只，正在执行风控与均线校验...",
    )

    if params.strategy == "stage2":
        df, stats = livermore_sync.filter_stage2_candidates(
            raw_rows,
            top_n=effective_top,
            use_yfinance=params.use_yfinance,
            align_days=params.align_days,
            log_callback=lambda msg: emit("yfinance 均线与 VCP 校验", 65.0, 0, len(raw_rows), 0, msg),
            cancel_event=cancel_event,
        )
    else:
        df, stats = livermore_sync.filter_livermore_candidates(raw_rows)

    if effective_top is not None and not df.empty:
        df = df.head(effective_top).reset_index(drop=True)

    results = _df_to_records(df)
    funnel_steps = _build_us_funnel(total_count, stats, params.strategy, params.use_yfinance)
    pattern_counts = _compute_pattern_counts(results)
    duration_sec = round(time.time() - t0, 2)
    data_source = "TradingView + yfinance" if (params.strategy == "stage2" and params.use_yfinance) else "TradingView"

    emit(
        "完成",
        100.0,
        len(raw_rows),
        len(raw_rows),
        len(results),
        f"美股选股完成！最终命中 {len(results)} 只标的，总耗时 {duration_sec:.1f}s。",
    )

    return {
        "market": "us",
        "strategy": params.strategy,
        "params": params.model_dump(),
        "data_source": data_source,
        "duration_sec": duration_sec,
        "stats": {
            "total_count": total_count,
            "filter_stats": stats,
            "funnel_steps": funnel_steps,
            "pattern_counts": pattern_counts,
        },
        "results": results,
    }
