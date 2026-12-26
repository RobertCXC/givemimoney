"""Wednesday ("周三见") A-share turnover amount breakout screening service.

Rules:
- Universe: All A-shares (Main Board, ChiNext, STAR Market), excluding ST/*ST/delisted/suspended and BSE (北交所).
- Weekly reset: For the target week, rank all valid stocks by Monday's trading turnover amount (成交金额) descending and take the Top 1000.
- Monday pool: Stocks in the Monday Top 1000 whose Monday high > previous trading day high (typically Friday).
- Tuesday pool: Stocks in the Monday pool whose Tuesday turnover amount > Monday turnover amount.
- Wednesday pool: Stocks in the Monday pool whose Wednesday turnover amount > Monday turnover amount.
- Final result: Intersection of Tuesday pool and Wednesday pool (stocks in Monday pool with both Tuesday and Wednesday turnover > Monday).
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
import threading
import time
from typing import Any, Callable

import pandas as pd

import ashare_screener


EmitFn = Callable[[str, float, int, int, int, str | None], None]

ALLOWED_BOARDS = ("沪主板", "深主板", "创业板", "科创板")

_THEME_NOISE_SUBSTRINGS = (
    "融资融券",
    "转融券",
    "深股通",
    "沪股通",
    "陆股通",
    "MSCI",
    "富时罗素",
    "标普",
    "标准普尔",
    "HS300",
    "沪深300",
    "上证",
    "深证",
    "中证",
    "创业板综",
    "创业蓝筹",
    "科创板",
    "科创50",
    "基金",
    "社保",
    "机构",
    "QFII",
    "证金",
    "汇金",
    "增持",
    "减持",
    "回购",
    "分红",
    "高股息",
    "破净",
    "百元股",
    "昨日",
    "连板",
    "涨停",
    "次新",
    "ST股",
    "可转债",
    "AB股",
    "AH股",
    "专精特新",
    "预盈",
    "预亏",
    "股权激励",
    "举牌",
    "送转",
    "高送转",
    "新股",
)


def _is_noise_theme(name: str) -> bool:
    s = name.strip()
    if not s:
        return True
    if s.endswith("板块"):
        return True
    if s.endswith("_"):
        return True
    return any(tok in s for tok in _THEME_NOISE_SUBSTRINGS)


def _fetch_stock_core_themes(tx_symbol: str, max_themes: int = 2) -> list[str]:
    """Fetch top 1-2 core industry/concept tags from Eastmoney F10 CoreConception."""
    code_upper = tx_symbol.strip().upper()
    if len(code_upper) != 8 or not code_upper.startswith(("SH", "SZ")):
        return []
    url = "https://emweb.securities.eastmoney.com/PC_HSF10/CoreConception/PageAjax"
    sess = ashare_screener._get_thread_session()
    try:
        resp = sess.get(
            url,
            params={"code": code_upper},
            headers={"Referer": "https://emweb.securities.eastmoney.com/"},
            timeout=6,
        )
        if resp.status_code != 200:
            return []
        payload = resp.json()
        boards = payload.get("ssbk") or []
        picked: list[str] = []
        for entry in boards:
            bname = str(entry.get("BOARD_NAME") or "").strip()
            if not bname or _is_noise_theme(bname) or bname in picked:
                continue
            picked.append(bname)
            if len(picked) >= max_themes:
                break
        return picked
    except Exception:
        return []


def _attach_core_themes(
    rows: list[dict[str, Any]],
    workers: int = 12,
    cancel_event: threading.Event | None = None,
) -> dict[str, list[str]]:
    """Concurrently fetch top 1-2 core themes for a list of stock records."""
    unique_syms = list({str(r["tx_symbol"]): r for r in rows if r.get("tx_symbol")}.keys())
    if not unique_syms:
        return {}
    theme_map: dict[str, list[str]] = {}
    with ThreadPoolExecutor(max_workers=max(1, min(16, workers))) as executor:
        futures = {
            executor.submit(_fetch_stock_core_themes, sym): sym
            for sym in unique_syms
        }
        for fut in as_completed(futures):
            if cancel_event is not None and cancel_event.is_set():
                break
            sym = futures[fut]
            try:
                theme_map[sym] = fut.result()
            except Exception:
                theme_map[sym] = []
    for row in rows:
        sym = str(row.get("tx_symbol") or "")
        row["core_themes"] = theme_map.get(sym, [])
    return theme_map


def _fetch_full_ashare_universe(
    log_callback: Callable[[str], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> tuple[list[dict[str, Any]], str]:
    """Fetch full A-share snapshot without turnover early-stop, keeping Main/ChiNext/STAR & non-ST."""
    if cancel_event is not None and cancel_event.is_set():
        raise ashare_screener.ScreeningCancelled("任务已取消")

    raw_rows: list[dict[str, Any]] = []
    source = ""

    try:
        raw_rows = ashare_screener.fetch_tencent_snapshot(min_day_amount_yuan=0.0)
        if raw_rows:
            source = "腾讯财经"
    except Exception as exc:
        if log_callback:
            log_callback(f"[提示] 腾讯全市场快照异常（{exc}），尝试东方财富备用接口...")

    if not raw_rows:
        if cancel_event is not None and cancel_event.is_set():
            raise ashare_screener.ScreeningCancelled("任务已取消")
        try:
            raw_rows = ashare_screener.fetch_eastmoney_snapshot(strategy="stage2")
            if raw_rows:
                source = "东方财富(备用)"
        except Exception as exc:
            if log_callback:
                log_callback(f"[提示] 东方财富全市场快照异常（{exc}），尝试新浪财经备用接口...")

    if not raw_rows:
        if cancel_event is not None and cancel_event.is_set():
            raise ashare_screener.ScreeningCancelled("任务已取消")
        try:
            raw_rows = ashare_screener.fetch_sina_snapshot(min_day_amount_yuan=0.0)
            if raw_rows:
                source = "新浪财经(备用)"
        except Exception as exc:
            raise RuntimeError(f"腾讯、东方财富与新浪财经快照接口均不可用：{exc}") from exc

    if not raw_rows:
        raise RuntimeError("未能获取到任何 A 股市场快照数据，请检查网络连接。")

    universe: list[dict[str, Any]] = []
    for row in raw_rows:
        board = row.get("board")
        if board not in ALLOWED_BOARDS:
            continue
        name = str(row.get("name") or "")
        if ashare_screener.is_excluded_name(name):
            continue
        if row.get("state") in ("S", "D"):
            continue
        universe.append(row)

    return universe, source


def _resolve_week_context(
    week_monday: str | None = None,
) -> tuple[str, str, str, list[dict[str, Any]], str]:
    """Resolve (mon_date, tue_date, wed_date, available_weeks, latest_market_date) from SSE Composite Index."""
    idx_df = ashare_screener.fetch_kline_tencent("sh000001", days=40)
    if idx_df is None or idx_df.empty:
        idx_df = ashare_screener.fetch_kline_eastmoney("1.000001", days=40)
    if idx_df is None or idx_df.empty:
        raise RuntimeError("无法获取上证指数交易日历，请检查网络连接。")

    dates = sorted({str(d)[:10] for d in idx_df["date"].tolist() if d})
    latest_market_date = dates[-1] if dates else ""
    weeks_map: dict[tuple[int, int], list[str]] = {}
    for d_str in dates:
        try:
            d_obj = date.fromisoformat(d_str)
        except ValueError:
            continue
        iso = d_obj.isocalendar()
        key = (iso[0], iso[1])
        weeks_map.setdefault(key, []).append(d_str)

    available_weeks: list[dict[str, Any]] = []
    for key in sorted(weeks_map.keys(), reverse=True):
        w_dates = sorted(weeks_map[key])
        if len(w_dates) >= 3:
            available_weeks.append(
                {
                    "week_monday": w_dates[0],
                    "mon_date": w_dates[0],
                    "tue_date": w_dates[1],
                    "wed_date": w_dates[2],
                    "label": f"{w_dates[0]} ~ {w_dates[2]}",
                }
            )

    if not available_weeks:
        raise RuntimeError("近期交易日历中暂无包含完整周一至周三的交易周。")

    target = available_weeks[0]
    if week_monday:
        matched = next((w for w in available_weeks if w["week_monday"] == week_monday), None)
        if matched is None:
            raise ValueError(f"未找到基准日为 {week_monday} 的完整周（需包含周三数据）。")
        target = matched

    return target["mon_date"], target["tue_date"], target["wed_date"], available_weeks, latest_market_date


def _resolve_week_trading_days(
    week_monday: str | None = None,
) -> tuple[str, str, str, list[dict[str, Any]]]:
    """Resolve (mon_date, tue_date, wed_date, available_weeks) from SSE Composite Index trading calendar."""
    mon_date, tue_date, wed_date, available_weeks, _ = _resolve_week_context(week_monday=week_monday)
    return mon_date, tue_date, wed_date, available_weeks


def _extract_day_metrics(kdf: pd.DataFrame, target_date: str) -> dict[str, Any] | None:
    """Extract OHLCV + high/prev_high + daily change% for `target_date` from a daily K-line DataFrame."""
    if kdf is None or kdf.empty:
        return None
    matches = kdf.index[kdf["date"].astype(str).str[:10] == target_date].tolist()
    if not matches:
        return None
    idx = matches[-1]
    row = kdf.iloc[idx]
    vol = float(row["volume"])
    close = float(row["close"])
    high = float(row["high"]) if "high" in kdf.columns and pd.notna(row["high"]) else None
    amount = float(row["amount"]) if "amount" in kdf.columns and pd.notna(row["amount"]) else close * vol * 100.0
    prev_row = kdf.iloc[idx - 1] if idx > 0 else None
    prev_close = float(prev_row["close"]) if prev_row is not None else None
    prev_high = (
        float(prev_row["high"])
        if prev_row is not None and "high" in kdf.columns and pd.notna(prev_row["high"])
        else None
    )
    change_pct = ((close / prev_close - 1.0) * 100.0) if prev_close and prev_close > 0 else None
    return {
        "volume": vol,
        "close": close,
        "high": high,
        "prev_high": prev_high,
        "amount": amount,
        "change_pct": round(change_pct, 2) if change_pct is not None else None,
    }


def _build_pool_record(
    item: dict[str, Any],
    rank: int,
    mon: dict[str, Any],
    tue: dict[str, Any] | None,
    wed: dict[str, Any] | None,
    mon_date: str,
    tue_date: str,
    wed_date: str,
    in_tuesday_pool: bool,
    in_wednesday_pool: bool,
) -> dict[str, Any]:
    code = str(item["code"])
    suffix = "SH" if str(item.get("tx_symbol", "")).startswith("sh") else "SZ"
    mon_amt = mon["amount"]
    tue_amt = tue["amount"] if tue else None
    wed_amt = wed["amount"] if wed else None
    tue_ratio = round(tue_amt / mon_amt, 2) if (tue_amt is not None and mon_amt > 0) else None
    wed_ratio = round(wed_amt / mon_amt, 2) if (wed_amt is not None and mon_amt > 0) else None

    latest_close = (wed or tue or mon)["close"]
    latest_chg = (wed or tue or mon).get("change_pct")

    return {
        "code": code,
        "symbol": f"{code}.{suffix}",
        "tx_symbol": item["tx_symbol"],
        "name": item["name"],
        "board": item["board"],
        "close": round(latest_close, 2),
        "change_pct": latest_chg,
        "mon_date": mon_date,
        "tue_date": tue_date,
        "wed_date": wed_date,
        "mon_amount_rank": rank,
        "prev_high": round(mon["prev_high"], 2) if mon.get("prev_high") is not None else None,
        "mon_high": round(mon["high"], 2) if mon.get("high") is not None else None,
        "mon_amount": round(mon_amt, 0),
        "tue_amount": round(tue_amt, 0) if tue_amt is not None else None,
        "wed_amount": round(wed_amt, 0) if wed_amt is not None else None,
        "tue_vs_mon_ratio": tue_ratio,
        "wed_vs_mon_ratio": wed_ratio,
        "mon_change_pct": mon.get("change_pct"),
        "tue_change_pct": tue.get("change_pct") if tue else None,
        "wed_change_pct": wed.get("change_pct") if wed else None,
        "in_tuesday_pool": in_tuesday_pool,
        "in_wednesday_pool": in_wednesday_pool,
        "mcap_yi": round(item["mcap_yuan"] / 1e8, 2) if item.get("mcap_yuan") else None,
    }


def execute_wednesday_screening(
    use_proxy: bool = False,
    workers: int = 24,
    week_monday: str | None = None,
    emit: EmitFn | None = None,
    cancel_event: threading.Event | None = None,
) -> dict[str, Any]:
    """Run the full '周三见' pipeline and return structured pools + stats."""
    t0 = time.time()
    ashare_screener.configure_network(use_proxy=use_proxy)

    def _emit(
        stage: str,
        progress: float,
        done: int,
        total: int,
        kept: int,
        log: str | None = None,
    ) -> None:
        if emit is not None:
            emit(stage, progress, done, total, kept, log)

    _emit("解析交易周日历", 3.0, 0, 0, 0, "正在获取上证指数交易日历，定位周一/周二/周三基准日...")
    mon_date, tue_date, wed_date, available_weeks, latest_market_date = _resolve_week_context(
        week_monday=week_monday
    )

    _emit(
        "拉取全 A 股快照",
        8.0,
        0,
        0,
        0,
        f"锁定基准周：{mon_date}（周一）~ {wed_date}（周三）。正在拉取全 A 股快照（剔除 ST 与北交所）...",
    )
    universe, snapshot_source = _fetch_full_ashare_universe(
        log_callback=lambda msg: _emit("拉取全 A 股快照", 10.0, 0, 0, 0, msg),
        cancel_event=cancel_event,
    )

    if cancel_event is not None and cancel_event.is_set():
        raise ashare_screener.ScreeningCancelled("任务已取消")

    total_universe = len(universe)
    is_current_wednesday = bool(latest_market_date and wed_date == latest_market_date)
    kline_days = 12 if is_current_wednesday else 20
    has_snap_amounts = sum(1 for r in universe if (r.get("amount_yuan") or 0) > 0) >= max(
        1, int(total_universe * 0.5)
    )
    can_two_phase_prune = is_current_wednesday and has_snap_amounts and total_universe > 1500

    extracted: list[tuple[dict[str, Any], dict[str, float], dict[str, float] | None, dict[str, float] | None]] = []
    done_count = 0
    kline_ok = 0
    kline_fail = 0
    pruned_count = 0

    def _fetch_batch(batch_items: list[dict[str, Any]], total_target: int, base_done: int) -> int:
        nonlocal kline_ok, kline_fail
        local_done = 0
        with ThreadPoolExecutor(max_workers=workers) as executor:
            futures = [
                executor.submit(
                    ashare_screener.fetch_kline_with_fallback,
                    item,
                    kline_days,
                    cancel_event,
                )
                for item in batch_items
            ]
            for fut in as_completed(futures):
                if cancel_event is not None and cancel_event.is_set():
                    for pending in futures:
                        pending.cancel()
                    raise ashare_screener.ScreeningCancelled("任务已取消")

                local_done += 1
                cur_done = base_done + local_done
                item, kdf, source = fut.result()
                if source == "cancelled":
                    raise ashare_screener.ScreeningCancelled("任务已取消")

                if source in ("tx", "em", "cache") and kdf is not None and not kdf.empty:
                    kline_ok += 1
                    mon_m = _extract_day_metrics(kdf, mon_date)
                    if mon_m is not None and mon_m["amount"] > 0:
                        tue_m = _extract_day_metrics(kdf, tue_date)
                        wed_m = _extract_day_metrics(kdf, wed_date)
                        extracted.append((item, mon_m, tue_m, wed_m))
                else:
                    kline_fail += 1

                if cur_done % 50 == 0 or local_done == len(batch_items):
                    pct = 15.0 + 78.0 * (cur_done / max(1, total_target))
                    _emit(
                        "并发拉取周内日线",
                        round(pct, 1),
                        cur_done,
                        total_target,
                        len(extracted),
                        f"日线进度 {cur_done}/{total_target}（成功 {kline_ok}，含周一有效成交额 {len(extracted)}）"
                        if (cur_done % 250 == 0 or local_done == len(batch_items))
                        else None,
                    )
        return local_done

    if can_two_phase_prune:
        sorted_universe = sorted(
            universe,
            key=lambda r: float(r.get("amount_yuan") or 0.0),
            reverse=True,
        )
        phase1_size = 1400
        phase1 = sorted_universe[:phase1_size]
        rest = sorted_universe[phase1_size:]

        _emit(
            "并发拉取周内日线",
            15.0,
            0,
            total_universe,
            0,
            f"全 A 股有效池共 {total_universe} 只（数据源：{snapshot_source}），当周模式启用成交额两段剪枝：先拉取周三成交额前 {len(phase1)} 只（近 {kline_days} 日，线程={workers}）...",
        )
        done_count += _fetch_batch(phase1, total_universe, done_count)

        if len(extracted) >= 1000:
            mon_amounts = sorted((e[1]["amount"] for e in extracted), reverse=True)
            mon_floor = mon_amounts[999]
            prune_cutoff = mon_floor * 0.98
            phase2 = [
                item for item in rest if float(item.get("amount_yuan") or 0.0) > prune_cutoff
            ]
            pruned_count = len(rest) - len(phase2)
            _emit(
                "并发拉取周内日线",
                round(15.0 + 78.0 * (done_count / max(1, total_universe)), 1),
                done_count,
                len(phase1) + len(phase2),
                len(extracted),
                f"剪枝生效：周一 Top1000 样本下限 {mon_floor / 1e8:.2f} 亿，跳过 {pruned_count} 只低成交额标的，仅补拉 {len(phase2)} 只...",
            )
        else:
            phase2 = rest

        if phase2:
            done_count += _fetch_batch(phase2, len(phase1) + len(phase2), done_count)
    else:
        _emit(
            "并发拉取周内日线",
            15.0,
            0,
            total_universe,
            0,
            f"全 A 股有效池共 {total_universe} 只（数据源：{snapshot_source}），开始并发拉取近 {kline_days} 日 K 线（线程={workers}）...",
        )
        done_count += _fetch_batch(universe, total_universe, done_count)

    _emit(
        "筛选周一池与最终结果",
        95.0,
        done_count,
        max(1, done_count),
        0,
        "正在按周一成交金额排序取 Top 1000，筛选周一最高价 > 上一交易日最高价，并匹配周二/周三放量结果...",
    )

    extracted.sort(key=lambda entry: entry[1]["amount"], reverse=True)
    top1000 = extracted[:1000]

    monday_pool_count = 0
    tuesday_pool: list[dict[str, Any]] = []
    wednesday_pool: list[dict[str, Any]] = []
    overlap_pool: list[dict[str, Any]] = []

    for rank, (item, mon_m, tue_m, wed_m) in enumerate(top1000, start=1):
        mon_high = mon_m.get("high")
        prev_high = mon_m.get("prev_high")
        if mon_high is None or prev_high is None or mon_high <= prev_high:
            continue
        monday_pool_count += 1

        in_tue = tue_m is not None and tue_m["amount"] > mon_m["amount"]
        in_wed = wed_m is not None and wed_m["amount"] > mon_m["amount"]
        if not in_tue and not in_wed:
            continue

        rec = _build_pool_record(
            item=item,
            rank=rank,
            mon=mon_m,
            tue=tue_m,
            wed=wed_m,
            mon_date=mon_date,
            tue_date=tue_date,
            wed_date=wed_date,
            in_tuesday_pool=in_tue,
            in_wednesday_pool=in_wed,
        )
        if in_tue:
            tuesday_pool.append(rec)
        if in_wed:
            wednesday_pool.append(rec)
        if in_tue and in_wed:
            overlap_pool.append(rec)

    tuesday_pool.sort(key=lambda r: (r.get("tue_vs_mon_ratio") or 0.0), reverse=True)
    wednesday_pool.sort(key=lambda r: (r.get("wed_vs_mon_ratio") or 0.0), reverse=True)
    overlap_pool.sort(
        key=lambda r: ((r.get("wed_vs_mon_ratio") or 0.0), (r.get("tue_vs_mon_ratio") or 0.0)),
        reverse=True,
    )

    if overlap_pool:
        _emit(
            "提取核心主题",
            97.0,
            total_universe,
            total_universe,
            len(overlap_pool),
            f"正在为 {len(overlap_pool)} 只最终入选标的提取最硬核心主题/概念（每只最多 2 个）...",
        )
        theme_map = _attach_core_themes(
            overlap_pool,
            workers=min(16, workers),
            cancel_event=cancel_event,
        )
        for row in tuesday_pool:
            row["core_themes"] = theme_map.get(str(row.get("tx_symbol") or ""), [])
        for row in wednesday_pool:
            row["core_themes"] = theme_map.get(str(row.get("tx_symbol") or ""), [])

    duration = round(time.time() - t0, 2)
    _emit(
        "完成",
        100.0,
        total_universe,
        total_universe,
        len(overlap_pool),
        f"周三见筛选完成：周一 Top {len(top1000)} → 周一池 {monday_pool_count} 只 → 最终入选 {len(overlap_pool)} 只（剪枝跳过 {pruned_count} 只，耗时 {duration}s）。",
    )

    return {
        "week_monday": mon_date,
        "mon_date": mon_date,
        "tue_date": tue_date,
        "wed_date": wed_date,
        "available_weeks": available_weeks,
        "data_source": snapshot_source,
        "duration_sec": duration,
        "stats": {
            "universe_count": total_universe,
            "kline_fetched": done_count,
            "pruned_count": pruned_count,
            "kline_ok": kline_ok,
            "kline_fail": kline_fail,
            "monday_top_count": len(top1000),
            "monday_pool_count": monday_pool_count,
            "tuesday_pool_count": len(tuesday_pool),
            "wednesday_pool_count": len(wednesday_pool),
            "overlap_count": len(overlap_pool),
        },
        "overlap_pool": overlap_pool,
        "tuesday_pool": tuesday_pool,
        "wednesday_pool": wednesday_pool,
    }
