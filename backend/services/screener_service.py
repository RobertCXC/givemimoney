"""Service wrapping ashare_screener.py, livermore_sync.py, and strategy registry for single & batch runs."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import math
import threading
import time
from typing import Any, Callable

import pandas as pd

import ashare_screener
from chart_patterns import CHART_STRATEGIES
import livermore_sync
from backend.schemas import AShareRunParams, USRunParams
from backend.strategies.registry import StrategySpec, resolve_strategies


EmitFn = Callable[[str, float, int, int, int, str | None], None]
BatchEmitFn = Callable[
    [str, float, int, int, int, str | None, dict[str, int] | None],
    None,
]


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


def _new_kline_stats(total: int) -> dict[str, int]:
    return {
        "total": total,
        "kline_tx": 0,
        "kline_em": 0,
        "kline_cache": 0,
        "kline_fail": 0,
        "drop_kline_short": 0,
        "drop_avg_amount": 0,
        "drop_ma_align": 0,
        "drop_52w_pos": 0,
        "drop_perf_neg": 0,
        "drop_sma_slope": 0,
        "drop_ma_chop": 0,
        "drop_rel_vol": 0,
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


def _sort_records_df(rows: list[dict[str, Any]], sort_key: str, top: int) -> pd.DataFrame:
    df = pd.DataFrame(rows)
    if not df.empty:
        if sort_key in df.columns:
            df = df.sort_values(by=sort_key, ascending=False, na_position="last").reset_index(
                drop=True
            )
        if top > 0:
            df = df.head(top).reset_index(drop=True)
    return df


def _run_ashare_for_specs(
    specs: list[StrategySpec],
    params: AShareRunParams,
    emit: BatchEmitFn,
    cancel_event: threading.Event,
) -> dict[str, Any]:
    """Core A-share engine: fetch snapshot once & K-lines once across any number of strategies."""
    t0 = time.time()
    ashare_screener.configure_network(use_proxy=params.use_proxy)

    strategy_names = " / ".join(s.short_name for s in specs)
    emit(
        "拉取全市场快照",
        5.0,
        0,
        0,
        0,
        f"开始拉取 A 股全市场初筛快照（策略：{strategy_names}；腾讯主力 / 东财 / 新浪回退）...",
        {s.id: 0 for s in specs},
    )

    primary_strategy = "weekly_breakout" if len(specs) > 1 else specs[0].id
    raw_rows, snapshot_source = ashare_screener.fetch_market_snapshot(
        strategy=primary_strategy,
        min_avg_amount_yi=params.min_avg_amount,
        log_callback=lambda msg: emit("拉取全市场快照", 8.0, 0, 0, 0, msg, None),
        cancel_event=cancel_event,
    )

    if cancel_event.is_set():
        raise ashare_screener.ScreeningCancelled("任务已取消")

    emit(
        "初筛过滤",
        14.0,
        0,
        len(raw_rows),
        0,
        f"快照获取成功（数据源：{snapshot_source}，原始 {len(raw_rows)} 只），正在为 {len(specs)} 个策略执行快速初筛...",
        None,
    )

    pre_stats_map: dict[str, dict[str, int]] = {}
    union_items: dict[str, dict[str, Any]] = {}
    code_to_specs: dict[str, list[StrategySpec]] = {}
    code_to_kline_days: dict[str, int] = {}
    total_pre_candidates = 0

    for spec in specs:
        if cancel_event.is_set():
            raise ashare_screener.ScreeningCancelled("任务已取消")
        assert spec.ashare_prefilter is not None
        cands, pre_stats = spec.ashare_prefilter(raw_rows, params)
        pre_stats_map[spec.id] = pre_stats
        total_pre_candidates += len(cands)
        spec_days = max(120, int(getattr(spec, "ashare_kline_days", ashare_screener.DEFAULT_KLINE_DAYS)))
        for item in cands:
            code = str(item["code"])
            if code not in union_items:
                union_items[code] = item
                code_to_specs[code] = []
                code_to_kline_days[code] = spec_days
            else:
                if spec_days > code_to_kline_days[code]:
                    code_to_kline_days[code] = spec_days
            code_to_specs[code].append(spec)

    union_candidates = list(union_items.values())
    saved_requests = max(0, total_pre_candidates - len(union_candidates))

    if len(specs) > 1:
        pool_summary = "、".join(
            f"{s.short_name}({pre_stats_map[s.id]['pool']}只)" for s in specs
        )
        dedup_note = (
            f"，去重后共需拉取 {len(union_candidates)} 只（复用节省 {saved_requests} 次日线请求）"
        )
        log_msg = f"多策略初筛完成：{pool_summary}{dedup_note}，并发线程={params.workers}"
    else:
        log_msg = f"初筛完成，进入 K 线精筛池：{len(union_candidates)} 只（并发线程={params.workers}）"

    emit(
        "历史日线精筛",
        20.0,
        0,
        len(union_candidates),
        0,
        log_msg,
        {s.id: 0 for s in specs},
    )

    k_stats_map: dict[str, dict[str, int]] = {
        spec.id: _new_kline_stats(pre_stats_map[spec.id]["pool"]) for spec in specs
    }
    kept_rows_map: dict[str, list[dict[str, Any]]] = {spec.id: [] for spec in specs}
    unique_kept_codes: set[str] = set()

    if union_candidates:
        t_k = time.time()
        done_count = 0
        total_union = len(union_candidates)

        with ThreadPoolExecutor(max_workers=params.workers) as executor:
            futures = [
                executor.submit(
                    ashare_screener.fetch_kline_with_fallback,
                    item,
                    code_to_kline_days[str(item["code"])],
                    cancel_event,
                )
                for item in union_candidates
            ]
            for fut in as_completed(futures):
                if cancel_event.is_set():
                    for pending in futures:
                        pending.cancel()
                    raise ashare_screener.ScreeningCancelled("任务已取消")

                done_count += 1
                item, kdf, source = fut.result()
                if source == "cancelled":
                    raise ashare_screener.ScreeningCancelled("任务已取消")

                code = str(item["code"])
                target_specs = code_to_specs[code]

                if source in ("tx", "em", "cache") and kdf is not None:
                    stat_key = f"kline_{source}"
                    for spec in target_specs:
                        k_stats_map[spec.id][stat_key] += 1
                        assert spec.ashare_evaluate is not None
                        row, reason = spec.ashare_evaluate(item, kdf, params)
                        if row is not None:
                            kept_rows_map[spec.id].append(row)
                            k_stats_map[spec.id]["kept"] += 1
                            unique_kept_codes.add(code)
                        else:
                            k_stats_map[spec.id][reason] = k_stats_map[spec.id].get(reason, 0) + 1
                else:
                    for spec in target_specs:
                        k_stats_map[spec.id]["kline_fail"] += 1

                if done_count % 5 == 0 or done_count == total_union:
                    pct = 20.0 + (75.0 * done_count / total_union)
                    strategy_counts = {s.id: k_stats_map[s.id]["kept"] for s in specs}
                    kept_display = (
                        len(unique_kept_codes)
                        if len(specs) > 1
                        else k_stats_map[specs[0].id]["kept"]
                    )
                    log_line: str | None = None
                    if done_count % 150 == 0 or done_count == total_union:
                        if len(specs) > 1:
                            hit_str = " / ".join(
                                f"{s.short_name}:{strategy_counts[s.id]}" for s in specs
                            )
                            log_line = (
                                f"进度：{done_count}/{total_union} "
                                f"（耗时 {time.time() - t_k:.1f}s，去重命中 {len(unique_kept_codes)} 只 | {hit_str}）"
                            )
                        else:
                            ks = k_stats_map[specs[0].id]
                            ok_total = ks["kline_tx"] + ks["kline_em"] + ks["kline_cache"]
                            cache_note = f"，缓存 {ks['kline_cache']}" if ks["kline_cache"] > 0 else ""
                            log_line = (
                                f"进度：{done_count}/{total_union} "
                                f"（耗时 {time.time() - t_k:.1f}s，成功 {ok_total}{cache_note}，命中 {ks['kept']}）"
                            )
                    emit(
                        "历史日线精筛",
                        round(pct, 1),
                        done_count,
                        total_union,
                        kept_display,
                        log_line,
                        strategy_counts,
                    )

    duration_sec = round(time.time() - t0, 2)
    run_outputs: list[dict[str, Any]] = []
    final_counts: dict[str, int] = {}

    for spec in specs:
        df = _sort_records_df(kept_rows_map[spec.id], spec.default_sort_key, params.top)
        results = _df_to_records(df)
        assert spec.ashare_funnel is not None
        funnel_steps = spec.ashare_funnel(pre_stats_map[spec.id], k_stats_map[spec.id], params)
        pattern_counts = _compute_pattern_counts(results)
        per_params = params.model_dump()
        per_params["strategy"] = spec.id
        final_counts[spec.id] = len(results)
        run_outputs.append(
            {
                "market": "ashare",
                "strategy": spec.id,
                "params": per_params,
                "data_source": snapshot_source,
                "duration_sec": duration_sec,
                "stats": {
                    "pre_stats": pre_stats_map[spec.id],
                    "k_stats": k_stats_map[spec.id],
                    "funnel_steps": funnel_steps,
                    "pattern_counts": pattern_counts,
                },
                "results": results,
            }
        )

    all_final_codes = {
        str(r.get("code") or r.get("symbol") or "")
        for out in run_outputs
        for r in out["results"]
        if r.get("code") or r.get("symbol")
    }
    if len(specs) > 1:
        summary_str = " / ".join(f"{s.short_name} {final_counts[s.id]} 只" for s in specs)
        done_msg = (
            f"A 股批量选股完成！去重共命中 {len(all_final_codes)} 只"
            f"（{summary_str}），总耗时 {duration_sec:.1f}s。"
        )
    else:
        done_msg = f"A 股选股完成！最终命中 {len(run_outputs[0]['results'])} 只标的，总耗时 {duration_sec:.1f}s。"

    emit(
        "完成",
        100.0,
        len(union_candidates),
        len(union_candidates),
        len(all_final_codes) if len(specs) > 1 else len(run_outputs[0]["results"]),
        done_msg,
        final_counts,
    )

    return {
        "market": "ashare",
        "strategies": [s.id for s in specs],
        "data_source": snapshot_source,
        "duration_sec": duration_sec,
        "dedup_saved_requests": saved_requests,
        "runs": run_outputs,
    }


def _run_us_for_specs(
    specs: list[StrategySpec],
    params: USRunParams,
    emit: BatchEmitFn,
    cancel_event: threading.Event,
) -> dict[str, Any]:
    """Core US engine: scan TradingView per strategy, share one deduplicated yfinance download."""
    t0 = time.time()
    if cancel_event.is_set():
        raise livermore_sync.ScreeningCancelled("任务已取消")

    strategy_names = " / ".join(s.short_name for s in specs)
    emit(
        "扫描 TradingView 美股",
        10.0,
        0,
        len(specs),
        0,
        f"正在请求 TradingView 美股扫描接口（策略：{strategy_names}）...",
        {s.id: 0 for s in specs},
    )

    prep_map: dict[str, dict[str, Any]] = {}
    union_yf_tickers: list[str] = []
    seen_yf: set[str] = set()
    ticker_period: dict[str, str] = {}
    total_yf_requests = 0

    def _run_prepare(spec_obj: StrategySpec) -> dict[str, Any]:
        assert spec_obj.us_prepare is not None
        return spec_obj.us_prepare(
            params,
            lambda msg: emit("扫描 TradingView 美股", 20.0, 0, len(specs), 0, msg, None),
            cancel_event,
        )

    if len(specs) > 1:
        with ThreadPoolExecutor(max_workers=min(4, len(specs))) as executor:
            fut_to_spec = {executor.submit(_run_prepare, spec): spec for spec in specs}
            done_tv = 0
            for fut in as_completed(fut_to_spec):
                if cancel_event.is_set():
                    for pending in fut_to_spec:
                        pending.cancel()
                    raise livermore_sync.ScreeningCancelled("任务已取消")
                spec = fut_to_spec[fut]
                prep = fut.result()
                prep_map[spec.id] = prep
                done_tv += 1
                emit(
                    "扫描 TradingView 美股",
                    round(10.0 + 30.0 * done_tv / len(specs), 1),
                    done_tv,
                    len(specs),
                    0,
                    f"策略「{spec.short_name}」TradingView 命中 {prep.get('total_count', 0)}，拉取头部 {len(prep.get('raw_rows') or [])} 只。",
                    None,
                )
    else:
        spec = specs[0]
        if cancel_event.is_set():
            raise livermore_sync.ScreeningCancelled("任务已取消")
        prep = _run_prepare(spec)
        prep_map[spec.id] = prep
        emit(
            "扫描 TradingView 美股",
            40.0,
            1,
            1,
            0,
            f"策略「{spec.short_name}」TradingView 命中 {prep.get('total_count', 0)}，拉取头部 {len(prep.get('raw_rows') or [])} 只。",
            None,
        )

    for spec in specs:
        prep = prep_map[spec.id]
        tickers = prep.get("yf_tickers") or []
        spec_period = getattr(spec, "us_yf_period", "18mo") or "18mo"
        total_yf_requests += len(tickers)
        for tk in tickers:
            if tk not in seen_yf:
                seen_yf.add(tk)
                union_yf_tickers.append(tk)
            prev_p = ticker_period.get(tk)
            if prev_p is None or livermore_sync._period_rank(spec_period) > livermore_sync._period_rank(prev_p):
                ticker_period[tk] = spec_period

    shared_ohlcv: dict[str, pd.DataFrame] | None = None
    needs_chart_yf = any(s.id in CHART_STRATEGIES for s in specs)
    if (params.use_yfinance or needs_chart_yf) and union_yf_tickers:
        if cancel_event.is_set():
            raise livermore_sync.ScreeningCancelled("任务已取消")
        tickers_by_period: dict[str, list[str]] = {}
        for tk in union_yf_tickers:
            p = ticker_period.get(tk, "18mo")
            tickers_by_period.setdefault(p, []).append(tk)

        saved_yf = max(0, total_yf_requests - len(union_yf_tickers))
        saved_note = f"（多策略去重节省 {saved_yf} 次下载）" if saved_yf > 0 else ""
        period_desc = " / ".join(
            f"{p}:{len(tks)}只"
            for p, tks in sorted(
                tickers_by_period.items(),
                key=lambda kv: livermore_sync._period_rank(kv[0]),
                reverse=True,
            )
        )
        emit(
            "yfinance 历史 K 线校验",
            55.0,
            0,
            len(union_yf_tickers),
            0,
            f"正在按需拉取 {len(union_yf_tickers)} 只美股复权日线（{period_desc}）{saved_note}...",
            None,
        )
        shared_ohlcv = {}
        for p, group_tickers in sorted(
            tickers_by_period.items(),
            key=lambda kv: livermore_sync._period_rank(kv[0]),
            reverse=True,
        ):
            part = livermore_sync.fetch_yfinance_ohlcv_batch(
                group_tickers,
                period=p,
                log_callback=lambda msg: emit(
                    "yfinance 历史 K 线校验", 60.0, 0, len(union_yf_tickers), 0, msg, None
                ),
                cancel_event=cancel_event,
            )
            shared_ohlcv.update(part)

    run_outputs: list[dict[str, Any]] = []
    final_counts: dict[str, int] = {}
    used_sources: list[str] = []

    for idx, spec in enumerate(specs, start=1):
        if cancel_event.is_set():
            raise livermore_sync.ScreeningCancelled("任务已取消")
        assert spec.us_finalize is not None
        df, stats, funnel_steps, data_source = spec.us_finalize(
            prep_map[spec.id],
            params,
            shared_ohlcv,
            lambda msg: emit("技术面与趋势校验", 75.0, idx, len(specs), 0, msg, None),
            cancel_event,
        )
        if data_source not in used_sources:
            used_sources.append(data_source)
        results = _df_to_records(df)
        pattern_counts = _compute_pattern_counts(results)
        per_params = params.model_dump()
        per_params["strategy"] = spec.id
        final_counts[spec.id] = len(results)
        run_outputs.append(
            {
                "market": "us",
                "strategy": spec.id,
                "params": per_params,
                "data_source": data_source,
                "duration_sec": round(time.time() - t0, 2),
                "stats": {
                    "total_count": prep_map[spec.id].get("total_count", 0),
                    "filter_stats": stats,
                    "funnel_steps": funnel_steps,
                    "pattern_counts": pattern_counts,
                },
                "results": results,
            }
        )
        emit(
            "技术面与趋势校验",
            round(75.0 + 20.0 * idx / len(specs), 1),
            idx,
            len(specs),
            sum(final_counts.values()),
            f"策略「{spec.short_name}」完成，命中 {len(results)} 只。",
            dict(final_counts),
        )

    duration_sec = round(time.time() - t0, 2)
    for out in run_outputs:
        out["duration_sec"] = duration_sec

    combined_source = (
        "TradingView + yfinance"
        if "TradingView + yfinance" in used_sources
        else (used_sources[0] if used_sources else "TradingView")
    )
    all_final_syms = {
        str(r.get("symbol") or r.get("code") or "")
        for out in run_outputs
        for r in out["results"]
        if r.get("symbol") or r.get("code")
    }

    if len(specs) > 1:
        summary_str = " / ".join(f"{s.short_name} {final_counts[s.id]} 只" for s in specs)
        done_msg = (
            f"美股批量选股完成！去重共命中 {len(all_final_syms)} 只"
            f"（{summary_str}），总耗时 {duration_sec:.1f}s。"
        )
    else:
        done_msg = f"美股选股完成！最终命中 {len(run_outputs[0]['results'])} 只标的，总耗时 {duration_sec:.1f}s。"

    emit(
        "完成",
        100.0,
        len(specs),
        len(specs),
        len(all_final_syms) if len(specs) > 1 else len(run_outputs[0]["results"]),
        done_msg,
        final_counts,
    )

    return {
        "market": "us",
        "strategies": [s.id for s in specs],
        "data_source": combined_source,
        "duration_sec": duration_sec,
        "runs": run_outputs,
    }


def execute_ashare_screening(
    params: AShareRunParams,
    emit: EmitFn,
    cancel_event: threading.Event,
) -> dict[str, Any]:
    """Run a single A-share strategy end-to-end (backward-compatible entrypoint)."""
    specs = resolve_strategies("ashare", [params.strategy])

    def _adapter(
        stage: str,
        progress: float,
        done: int,
        total: int,
        kept: int,
        log_line: str | None,
        _counts: dict[str, int] | None,
    ) -> None:
        emit(stage, progress, done, total, kept, log_line)

    batch_out = _run_ashare_for_specs(specs, params, _adapter, cancel_event)
    return batch_out["runs"][0]


def execute_us_screening(
    params: USRunParams,
    emit: EmitFn,
    cancel_event: threading.Event,
) -> dict[str, Any]:
    """Run a single US strategy end-to-end (backward-compatible entrypoint)."""
    specs = resolve_strategies("us", [params.strategy])

    def _adapter(
        stage: str,
        progress: float,
        done: int,
        total: int,
        kept: int,
        log_line: str | None,
        _counts: dict[str, int] | None,
    ) -> None:
        emit(stage, progress, done, total, kept, log_line)

    batch_out = _run_us_for_specs(specs, params, _adapter, cancel_event)
    return batch_out["runs"][0]


def execute_ashare_batch_screening(
    strategies: list[str],
    params: AShareRunParams,
    emit: BatchEmitFn,
    cancel_event: threading.Event,
) -> dict[str, Any]:
    """Run multiple A-share strategies in a single pass with shared snapshot & K-line fetching."""
    specs = resolve_strategies("ashare", strategies)
    return _run_ashare_for_specs(specs, params, emit, cancel_event)


def execute_us_batch_screening(
    strategies: list[str],
    params: USRunParams,
    emit: BatchEmitFn,
    cancel_event: threading.Event,
) -> dict[str, Any]:
    """Run multiple US strategies in a single pass with shared yfinance data fetching."""
    specs = resolve_strategies("us", strategies)
    return _run_us_for_specs(specs, params, emit, cancel_event)
