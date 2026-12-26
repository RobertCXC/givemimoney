#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A股纯国内数据源版：第二阶段（《股票魔法师》趋势模板）/ 利弗莫尔强势波段选股 + 导出 CSV（不同步外部账户）。

纯国内免费数据源架构（强制直连国内节点、绕过海外代理与 IPv6 卡顿，无需付费库）：
  1. 全市场初筛快照：优先使用腾讯财经行情排行接口（proxy.finance.qq.com），异常时自动回退至东方财富 / 新浪财经；
  2. 前复权历史日线：优先使用腾讯财经前复权日线接口（proxy.finance.qq.com/.../newfqkline/get），单股失败时自动回退至东方财富历史日线接口；
  3. 仅导出本地 CSV（可选 --codes-out 导出纯 6 位代码文本），不做任何外部账户同步。

默认策略为 `stage2`（Mark Minervini 第二阶段趋势模板 + 均线齐头向上）：
  1. 剔除 ST/*ST/退市/北交所/次新股（上市不满 1 年）/停牌/一字涨停买不进标的，默认覆盖沪深主板、创业板、科创板（可用 --no-gem / --no-star 过滤）；
  2. 股价位于 50/150/200 日均线之上，且严格多头排列 SMA10 > SMA50 > SMA150 > SMA200，收盘价不大幅跌破 10 日线（偏离 SMA10 >= -2%）；
  3. 股价高出 52 周（250 交易日）最低点 >= 30%，且距 52 周最高点 <= 25%，近半年与近一年动量均为正；
  4. 校验中长线（SMA50/150/200）单调抬升，且近 N 个交易日（默认 7 日）MA5 > MA10 > MA20 > MA30 > MA60 连续严格排列并逐日抬升，且不跌破 MA5 超 2%；
  5. 计算综合相对强弱（RS 代理）降序排序，并标注“涨停突破”、“放量突破”、“缩量整理(VCP潜力)”、“回踩10日线”、“第二阶段多头”；
  6. 支持 --strategy livermore 切换为利弗莫尔放量趋势波段筛选。
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta
from pathlib import Path
import socket
import sys
import threading
import time
from typing import Any, Callable
from zoneinfo import ZoneInfo


class ScreeningCancelled(Exception):
    """Raised when a screening task is cancelled via cancel_event."""

try:
    import pandas as pd
    import requests
    import urllib3.util.connection as urllib3_cn
except ImportError as exc:
    print(
        f"[依赖缺失] 缺少基础依赖库：{exc.name}。\n"
        "请先执行安装命令：pip install requests pandas",
        file=sys.stderr,
    )
    sys.exit(1)

from chart_patterns import (
    ALL_STRATEGIES,
    CHART_STRATEGIES,
    STRATEGY_TITLES,
    evaluate_chart_quality,
    evaluate_chart_strategy,
)


TENCENT_RANK_URL = "https://proxy.finance.qq.com/cgi/cgi-bin/rank/hs/getBoardRankList"
TENCENT_KLINE_URL = "https://proxy.finance.qq.com/ifzqgtimg/appstock/app/newfqkline/get"
EASTMONEY_CLIST_URL = "https://push2.eastmoney.com/api/qt/clist/get"
EASTMONEY_KLINE_URL = "https://push2his.eastmoney.com/api/qt/stock/kline/get"
SINA_LIST_URL = (
    "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
    "Market_Center.getHQNodeData"
)

# 沪深主板 + 创业板 + 科创板（不含北交所、B股）
EASTMONEY_FS_ASHARE = "m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23"
EASTMONEY_CLIST_FIELDS = (
    "f2,f3,f5,f6,f7,f8,f10,f12,f13,f14,f15,f16,f17,f18,f20,f21,f24,f25,f26,f100"
)

DEFAULT_STRATEGY = "stage2"
DEFAULT_MIN_MCAP_YI = 50.0          # 最低总市值（亿元）
DEFAULT_MIN_AVG_AMOUNT_YI = 1.0     # 近 20 日日均成交额下限（亿元）
DEFAULT_MIN_PRICE = 5.0             # 最低收盘价（元）
DEFAULT_ALIGN_DAYS = 7              # MA5/10/20/30/60 连续齐头向上最少交易日数
DEFAULT_SCAN_LIMIT = 800            # 最多拉取历史K线的初筛候选数（0 表示不限制）
DEFAULT_WORKERS = 12                # 并发拉取K线线程数
DEFAULT_KLINE_DAYS = 320            # 拉取最近 320 个交易日前复权日线（约 16 个月）
WEEKLY_KLINE_DAYS = 420             # 周线大底突破拉取 420 个交易日（约 84 周）
DEFAULT_OUTPUT_CSV = "ashare_candidates.csv"
CST = ZoneInfo("Asia/Shanghai")

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

_THREAD_LOCAL = threading.local()
_USE_ENV_PROXY = False

# 盘后/非交易时段按日有效的内存 K 线缓存: tx_symbol -> (date_str, cached_days, df)
# 支持长周期缓存向下切片复用给短周期请求（如 420 日缓存可直接服务 320/260/12 日请求）
_KLINE_CACHE: dict[str, tuple[str, int, pd.DataFrame]] = {}
_KLINE_CACHE_LOCK = threading.Lock()


def _is_ashare_market_closed(now: datetime | None = None) -> bool:
    """判断当前是否为 A 股非交易时段（按北京时间判定周末或盘前/盘后），用于决定是否读写日线缓存。"""
    if now is None:
        cur = datetime.now(CST)
    elif now.tzinfo is None:
        cur = now.replace(tzinfo=CST)
    else:
        cur = now.astimezone(CST)
    if cur.weekday() >= 5:
        return True
    hm = cur.hour * 60 + cur.minute
    return hm < (9 * 60 + 15) or hm >= (15 * 60 + 5)


def _get_cached_kline(tx_symbol: str, days: int) -> pd.DataFrame | None:
    """读取当日非交易时段缓存的日线 DataFrame 副本；长周期缓存可切片复用给短周期；跨日自动清理。"""
    now = datetime.now(CST)
    if not _is_ashare_market_closed(now):
        return None
    today_str = now.strftime("%Y-%m-%d")
    with _KLINE_CACHE_LOCK:
        entry = _KLINE_CACHE.get(tx_symbol)
        if entry is None:
            return None
        cached_date, cached_days, cached_df = entry
        if cached_date != today_str:
            _KLINE_CACHE.clear()
            return None
        if cached_days < days:
            return None
        if cached_days == days or len(cached_df) <= days:
            return cached_df.copy()
        return cached_df.tail(days).reset_index(drop=True).copy()


def _set_cached_kline(tx_symbol: str, days: int, df: pd.DataFrame) -> None:
    """在非交易时段写入当日日线缓存（保留当日最长周期）；跨日时先清空旧数据。"""
    now = datetime.now(CST)
    if not _is_ashare_market_closed(now) or df.empty:
        return
    today_str = now.strftime("%Y-%m-%d")
    with _KLINE_CACHE_LOCK:
        if _KLINE_CACHE:
            sample_date = next(iter(_KLINE_CACHE.values()))[0]
            if sample_date != today_str:
                _KLINE_CACHE.clear()
        existing = _KLINE_CACHE.get(tx_symbol)
        if existing is not None and existing[0] == today_str:
            _, prev_days, prev_df = existing
            if prev_days > days and len(prev_df) >= len(df):
                return
        _KLINE_CACHE[tx_symbol] = (today_str, days, df.copy())


def configure_network(use_proxy: bool) -> None:
    """配置直连国内网络环境（默认禁用系统代理并强制 IPv4，避免国内接口绕海外代理或 IPv6 超时）。"""
    global _USE_ENV_PROXY
    _USE_ENV_PROXY = use_proxy
    if not use_proxy:
        urllib3_cn.allowed_gai_family = lambda: socket.AF_INET


def _create_session(referer: str | None = None) -> requests.Session:
    sess = requests.Session()
    sess.trust_env = _USE_ENV_PROXY
    headers = {"User-Agent": USER_AGENT}
    if referer:
        headers["Referer"] = referer
    sess.headers.update(headers)
    return sess


def _get_thread_session() -> requests.Session:
    """获取当前线程复用的 requests.Session。"""
    sess = getattr(_THREAD_LOCAL, "session", None)
    if sess is None:
        sess = _create_session(referer="https://gu.qq.com/")
        _THREAD_LOCAL.session = sess
    return sess


def _to_float(val: Any, default: float | None = None) -> float | None:
    """安全转换为浮点数。"""
    if val is None or val == "" or val == "-":
        return default
    try:
        num = float(val)
        return None if pd.isna(num) else num
    except (TypeError, ValueError):
        return default


def _to_int(val: Any, default: int | None = None) -> int | None:
    """安全转换为整数。"""
    if val is None or val == "" or val == "-":
        return default
    try:
        return int(float(val))
    except (TypeError, ValueError):
        return default


def classify_board(code: str) -> str:
    """根据 6 位股票代码判定所属板块。"""
    if code.startswith(("688", "689")):
        return "科创板"
    if code.startswith(("300", "301")):
        return "创业板"
    if code.startswith("60"):
        return "沪主板"
    if code.startswith("00"):
        return "深主板"
    return "其他"


def get_market_prefix(code: str, market_flag: int | None = None) -> tuple[str, int]:
    """返回 (tx/sina市场前缀 'sh'|'sz', 东财market码 1|0)。"""
    if market_flag in (0, 1):
        return ("sh" if market_flag == 1 else "sz"), market_flag
    if code.startswith(("6", "9")):
        return "sh", 1
    return "sz", 0


def is_excluded_name(name: str) -> bool:
    """剔除 ST / *ST / 退市 / PT / 首日新股 N / C 等风险或次新标的。"""
    upper = name.strip().upper()
    if not upper:
        return True
    if any(tag in upper for tag in ("ST", "退", "PT")):
        return True
    if upper.startswith(("N", "C")):
        return True
    return False


def _fetch_tencent_rank_page(
    offset: int,
    page_size: int,
    timeout: int,
) -> list[dict[str, Any]]:
    """拉取腾讯行情排行单页。"""
    sess = _get_thread_session()
    params = {
        "_appver": "11.17.0",
        "board_code": "aStock",
        "sort_type": "turnover",
        "direct": "down",
        "offset": str(offset),
        "count": str(page_size),
    }
    last_err: Exception | None = None
    for attempt in range(3):
        try:
            resp = sess.get(TENCENT_RANK_URL, params=params, timeout=timeout)
            if resp.status_code == 200:
                payload = resp.json()
                if payload.get("code") == 0:
                    return (payload.get("data") or {}).get("rank_list") or []
        except Exception as exc:
            last_err = exc
        time.sleep(0.2 * (attempt + 1))
    raise RuntimeError(f"腾讯行情排行接口不可用（offset={offset}）：{last_err}")


def fetch_tencent_snapshot(
    min_day_amount_yuan: float,
    timeout: int = 10,
) -> list[dict[str, Any]]:
    """主力初筛源：从腾讯财经排行接口按当日成交额降序分页拉取活跃 A 股，支持波次并发与跌破门槛早停。"""
    rows: list[dict[str, Any]] = []
    seen_codes: set[str] = set()
    page_size = 200
    min_turnover_wan = min_day_amount_yuan / 1e4

    def _append_page(rank_list: list[dict[str, Any]]) -> bool:
        for item in rank_list:
            raw_code = str(item.get("code") or "").strip().lower()
            if len(raw_code) != 8 or not raw_code.startswith(("sh", "sz")):
                continue
            mkt_prefix = raw_code[:2]
            code = raw_code[2:]
            if code in seen_codes:
                continue
            seen_codes.add(code)

            mkt_flag = 1 if mkt_prefix == "sh" else 0
            turnover_wan = _to_float(item.get("turnover"))
            zsz_yi = _to_float(item.get("zsz"))
            ltsz_yi = _to_float(item.get("ltsz"))
            zf = _to_float(item.get("zf"))

            rows.append(
                {
                    "code": code,
                    "tx_symbol": raw_code,
                    "em_secid": f"{mkt_flag}.{code}",
                    "name": str(item.get("name") or "").strip(),
                    "board": classify_board(code),
                    "industry": "",
                    "close": _to_float(item.get("zxj")),
                    "change_pct": _to_float(item.get("zdf")),
                    "amplitude_pct": zf,
                    "high": None,
                    "low": None,
                    "volume_hand": _to_float(item.get("volume")),
                    "amount_yuan": (turnover_wan * 1e4) if turnover_wan is not None else None,
                    "turnover_pct": _to_float(item.get("hsl")),
                    "vol_ratio": _to_float(item.get("lb")),
                    "mcap_yuan": (zsz_yi * 1e8) if zsz_yi is not None else None,
                    "float_mcap_yuan": (ltsz_yi * 1e8) if ltsz_yi is not None else None,
                    "perf_60d": _to_float(item.get("zdf_d60")),
                    "perf_52w": _to_float(item.get("zdf_w52")),
                    "list_date": None,
                    "state": str(item.get("state") or "").strip(),
                }
            )

        if not rank_list or len(rank_list) < page_size:
            return True
        if min_turnover_wan > 0:
            last_turnover_wan = _to_float(rank_list[-1].get("turnover"))
            if last_turnover_wan is not None and last_turnover_wan < min_turnover_wan:
                return True
        return False

    first_page = _fetch_tencent_rank_page(0, page_size, timeout)
    if not first_page or _append_page(first_page):
        return rows

    wave_size = 6 if min_turnover_wan <= 0 else 4
    offsets = list(range(page_size, 6000, page_size))
    with ThreadPoolExecutor(max_workers=wave_size) as executor:
        for i in range(0, len(offsets), wave_size):
            batch_offsets = offsets[i : i + wave_size]
            fut_map = {
                off: executor.submit(_fetch_tencent_rank_page, off, page_size, timeout)
                for off in batch_offsets
            }
            should_stop = False
            for off in batch_offsets:
                try:
                    page_data = fut_map[off].result()
                except Exception:
                    should_stop = True
                    break
                if not page_data or _append_page(page_data):
                    should_stop = True
                    break
            if should_stop:
                break

    return rows


def fetch_eastmoney_snapshot(
    strategy: str,
    timeout: int = 10,
) -> list[dict[str, Any]]:
    """备用源 1：从东方财富拉取 A 股初筛快照。"""
    session = _create_session(referer="https://quote.eastmoney.com/")
    if strategy == "livermore":
        fid = "f10"
        stop_threshold = 1.5
    elif strategy == "pocket_pivot":
        fid = "f10"
        stop_threshold = 0.8
    elif strategy in ("ep_htf", "weekly_breakout"):
        fid = "f6"
        stop_threshold = 2e7
    elif strategy in ("vcp", "n_pullback"):
        fid = "f24"
        stop_threshold = -5.0
    else:
        fid = "f24"
        stop_threshold = 0.0

    rows: list[dict[str, Any]] = []
    seen_codes: set[str] = set()

    for page in range(1, 65):
        params = {
            "pn": str(page),
            "pz": "100",
            "po": "1",
            "np": "1",
            "ut": "bd1d9ddb04089700cf9c27f6f7426281",
            "fltt": "2",
            "invt": "2",
            "fid": fid,
            "fs": EASTMONEY_FS_ASHARE,
            "fields": EASTMONEY_CLIST_FIELDS,
        }

        data = None
        last_err: Exception | None = None
        for attempt in range(2):
            try:
                resp = session.get(EASTMONEY_CLIST_URL, params=params, timeout=timeout)
                if resp.status_code == 200:
                    payload = resp.json()
                    data = (payload.get("data") or {}).get("diff")
                    if data is not None:
                        break
            except Exception as exc:
                last_err = exc
            time.sleep(0.3 * (attempt + 1))

        if data is None:
            if page == 1:
                raise RuntimeError(f"东方财富快照接口不可用：{last_err}")
            break
        if not data:
            break

        for item in data:
            code = str(item.get("f12") or "").strip()
            if len(code) != 6 or code in seen_codes:
                continue
            seen_codes.add(code)

            mkt_prefix, mkt_flag = get_market_prefix(code, _to_int(item.get("f13")))
            rows.append(
                {
                    "code": code,
                    "tx_symbol": f"{mkt_prefix}{code}",
                    "em_secid": f"{mkt_flag}.{code}",
                    "name": str(item.get("f14") or "").strip(),
                    "board": classify_board(code),
                    "industry": str(item.get("f100") or "").strip(),
                    "close": _to_float(item.get("f2")),
                    "change_pct": _to_float(item.get("f3")),
                    "amplitude_pct": _to_float(item.get("f7")),
                    "high": _to_float(item.get("f15")),
                    "low": _to_float(item.get("f16")),
                    "volume_hand": _to_float(item.get("f5")),
                    "amount_yuan": _to_float(item.get("f6")),
                    "turnover_pct": _to_float(item.get("f8")),
                    "vol_ratio": _to_float(item.get("f10")),
                    "mcap_yuan": _to_float(item.get("f20")),
                    "float_mcap_yuan": _to_float(item.get("f21")),
                    "perf_60d": _to_float(item.get("f24")),
                    "perf_52w": None,
                    "list_date": _to_int(item.get("f26")),
                    "state": "",
                }
            )

        last_sort_val = _to_float(data[-1].get(fid))
        if last_sort_val is not None and last_sort_val <= stop_threshold:
            break

    return rows


def fetch_sina_snapshot(
    min_day_amount_yuan: float,
    timeout: int = 10,
) -> list[dict[str, Any]]:
    """备用源 2：从新浪财经拉取沪深 A 股按成交额降序的活跃标的快照。"""
    session = _create_session(referer="https://vip.stock.finance.sina.com.cn/")
    rows: list[dict[str, Any]] = []
    seen_codes: set[str] = set()

    for page in range(1, 50):
        params = {
            "page": str(page),
            "num": "80",
            "sort": "amount",
            "asc": "0",
            "node": "hs_a",
            "symbol": "",
        }
        try:
            resp = session.get(SINA_LIST_URL, params=params, timeout=timeout)
            if resp.status_code != 200:
                break
            items = resp.json()
            if not isinstance(items, list) or not items:
                break
        except Exception:
            if page == 1:
                raise
            break

        for item in items:
            code = str(item.get("code") or "").strip()
            if len(code) != 6 or code in seen_codes:
                continue
            seen_codes.add(code)

            mkt_prefix, mkt_flag = get_market_prefix(code)
            mktcap_wan = _to_float(item.get("mktcap"))
            nmc_wan = _to_float(item.get("nmc"))
            vol_shares = _to_float(item.get("volume"))
            rows.append(
                {
                    "code": code,
                    "tx_symbol": f"{mkt_prefix}{code}",
                    "em_secid": f"{mkt_flag}.{code}",
                    "name": str(item.get("name") or "").strip(),
                    "board": classify_board(code),
                    "industry": "",
                    "close": _to_float(item.get("trade")),
                    "change_pct": _to_float(item.get("changepercent")),
                    "amplitude_pct": None,
                    "high": _to_float(item.get("high")),
                    "low": _to_float(item.get("low")),
                    "volume_hand": (vol_shares / 100.0) if vol_shares is not None else None,
                    "amount_yuan": _to_float(item.get("amount")),
                    "turnover_pct": _to_float(item.get("turnoverratio")),
                    "vol_ratio": None,
                    "mcap_yuan": (mktcap_wan * 1e4) if mktcap_wan is not None else None,
                    "float_mcap_yuan": (nmc_wan * 1e4) if nmc_wan is not None else None,
                    "perf_60d": None,
                    "perf_52w": None,
                    "list_date": None,
                    "state": "",
                }
            )

        last_amt = _to_float(items[-1].get("amount"))
        if last_amt is not None and last_amt < min_day_amount_yuan:
            break
        time.sleep(0.05)

    return rows


def fetch_market_snapshot(
    strategy: str,
    min_avg_amount_yi: float,
    log_callback: Callable[[str], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> tuple[list[dict[str, Any]], str]:
    """获取 A 股全市场初筛快照：腾讯主力 → 东方财富备用 → 新浪财经兜底。"""
    def _log(msg: str) -> None:
        if log_callback is not None:
            log_callback(msg)
        else:
            print(msg)

    if cancel_event is not None and cancel_event.is_set():
        raise ScreeningCancelled("任务已取消")

    min_day_amount_yuan = max(2e7, min_avg_amount_yi * 1e8 * 0.30)

    try:
        rows = fetch_tencent_snapshot(min_day_amount_yuan=min_day_amount_yuan)
        if rows:
            return rows, "腾讯财经"
    except Exception as exc:
        _log(f"[提示] 腾讯快照接口异常（{exc}），自动切换至东方财富备用接口...")

    if cancel_event is not None and cancel_event.is_set():
        raise ScreeningCancelled("任务已取消")

    try:
        rows = fetch_eastmoney_snapshot(strategy=strategy)
        if rows:
            return rows, "东方财富(备用)"
    except Exception as exc:
        _log(f"[提示] 东方财富快照接口异常（{exc}），自动切换至新浪财经备用接口...")

    if cancel_event is not None and cancel_event.is_set():
        raise ScreeningCancelled("任务已取消")

    try:
        rows = fetch_sina_snapshot(min_day_amount_yuan=min_day_amount_yuan)
        if rows:
            return rows, "新浪财经(备用)"
    except Exception as exc:
        raise RuntimeError(f"腾讯、东方财富与新浪财经快照接口均不可用：{exc}") from exc

    raise RuntimeError("未能获取到任何 A 股市场快照数据，请检查网络连接。")


def prefilter_snapshot(
    rows: list[dict[str, Any]],
    strategy: str,
    min_mcap_yi: float,
    min_avg_amount_yi: float,
    min_price: float,
    include_gem: bool,
    include_star: bool,
    scan_limit: int,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """基于全市场快照做第一层快速过滤，生成待拉取历史K线的候选池。"""
    stats = {
        "raw": len(rows),
        "drop_board": 0,
        "drop_st_new": 0,
        "drop_invalid": 0,
        "drop_mcap_price": 0,
        "drop_liquidity": 0,
        "drop_crash_limit": 0,
        "drop_momentum": 0,
        "pool": 0,
    }

    cutoff_ymd = int((date.today() - timedelta(days=365)).strftime("%Y%m%d"))
    min_mcap_yuan = min_mcap_yi * 1e8
    # 快照当日成交额下限放宽到目标 20 日均额的 30%（最低 2000 万），避免误杀 VCP 缩量整理日
    min_day_amount_yuan = max(2e7, min_avg_amount_yi * 1e8 * 0.30)

    candidates: list[dict[str, Any]] = []
    for row in rows:
        board = row["board"]
        if board not in ("沪主板", "深主板", "创业板", "科创板"):
            stats["drop_board"] += 1
            continue
        if not include_gem and board == "创业板":
            stats["drop_board"] += 1
            continue
        if not include_star and board == "科创板":
            stats["drop_board"] += 1
            continue

        if is_excluded_name(row["name"]):
            stats["drop_st_new"] += 1
            continue
        if row.get("state") in ("S", "D"):  # 停牌 / 退市状态
            stats["drop_invalid"] += 1
            continue
        list_date = row.get("list_date")
        if list_date is not None and list_date > cutoff_ymd:
            stats["drop_st_new"] += 1
            continue

        close_f = row.get("close")
        chg_f = row.get("change_pct")
        amt_f = row.get("amount_yuan")
        mcap_f = row.get("mcap_yuan")
        vol_f = row.get("volume_hand")
        if None in (close_f, chg_f, amt_f, mcap_f, vol_f):
            stats["drop_invalid"] += 1
            continue
        assert close_f is not None and chg_f is not None and amt_f is not None
        assert mcap_f is not None and vol_f is not None

        if close_f <= 0 or vol_f <= 0 or amt_f <= 0:
            stats["drop_invalid"] += 1
            continue

        if close_f < min_price or mcap_f < min_mcap_yuan:
            stats["drop_mcap_price"] += 1
            continue

        if amt_f < min_day_amount_yuan:
            stats["drop_liquidity"] += 1
            continue

        # 温和风控：剔除明显下杀，或无量一字涨停（振幅==0 或 最高==最低 且 涨幅>=9.5%，买不进去）
        if strategy == "n_pullback":
            crash_limit = -3.0
        elif strategy == "vcp":
            crash_limit = -4.5
        elif strategy in ("ep_htf", "weekly_breakout"):
            crash_limit = -3.5
        elif strategy == "pocket_pivot":
            crash_limit = 1.0
        elif strategy == "stage2":
            crash_limit = -3.0
        else:
            crash_limit = -2.0

        amp_f = row.get("amplitude_pct")
        high_f = row.get("high")
        low_f = row.get("low")
        is_one_word_limit_up = chg_f >= 9.5 and (
            (amp_f is not None and amp_f <= 0.01)
            or (high_f is not None and low_f is not None and high_f == low_f)
        )
        if chg_f < crash_limit or is_one_word_limit_up:
            stats["drop_crash_limit"] += 1
            continue

        if strategy == "stage2":
            perf60 = row.get("perf_60d")
            perf52w = row.get("perf_52w")
            if perf60 is not None and perf60 <= 0:
                stats["drop_momentum"] += 1
                continue
            if perf52w is not None and perf52w <= 0:
                stats["drop_momentum"] += 1
                continue
        elif strategy == "livermore":
            vr = row.get("vol_ratio")
            perf60 = row.get("perf_60d")
            if (vr is not None and vr < 1.5) or (perf60 is not None and perf60 < -15.0):
                stats["drop_momentum"] += 1
                continue
        elif strategy == "vcp":
            perf60 = row.get("perf_60d")
            perf52w = row.get("perf_52w")
            if perf60 is not None and perf60 < -8.0:
                stats["drop_momentum"] += 1
                continue
            if perf52w is not None and perf52w <= 0:
                stats["drop_momentum"] += 1
                continue
        elif strategy == "pocket_pivot":
            vr = row.get("vol_ratio")
            perf60 = row.get("perf_60d")
            perf52w = row.get("perf_52w")
            if (
                chg_f > 12.0
                or (vr is not None and vr < 0.75)
                or (perf60 is not None and perf60 < -20.0)
                or (perf52w is not None and perf52w < -25.0)
            ):
                stats["drop_momentum"] += 1
                continue
        elif strategy == "n_pullback":
            perf60 = row.get("perf_60d")
            if chg_f > 7.5 or (perf60 is not None and perf60 <= -2.0):
                stats["drop_momentum"] += 1
                continue
        elif strategy == "ep_htf":
            perf60 = row.get("perf_60d")
            vr = row.get("vol_ratio")
            # 非当日跳空大阳(>=6.5%)时，只能走 Phase B HTF 路径，要求近 60 日已有明显强势涨幅
            if chg_f < 6.5 and perf60 is not None and perf60 < 5.0:
                stats["drop_momentum"] += 1
                continue
            if chg_f >= 6.5 and vr is not None and vr < 1.2:
                stats["drop_momentum"] += 1
                continue
        elif strategy == "weekly_breakout":
            perf60 = row.get("perf_60d")
            perf52w = row.get("perf_52w")
            if perf60 is not None and perf60 < -6.0:
                stats["drop_momentum"] += 1
                continue
            if perf52w is not None and perf52w > 95.0:
                stats["drop_momentum"] += 1
                continue

        candidates.append(row)

    if strategy in ("stage2", "vcp", "n_pullback"):
        candidates.sort(
            key=lambda x: (
                x.get("perf_60d") if x.get("perf_60d") is not None else -999.0,
                x.get("perf_52w") if x.get("perf_52w") is not None else -999.0,
                x.get("amount_yuan") or 0.0,
            ),
            reverse=True,
        )
    elif strategy in ("livermore", "pocket_pivot"):
        candidates.sort(
            key=lambda x: (
                x.get("vol_ratio") if x.get("vol_ratio") is not None else 0.0,
                x.get("amount_yuan") or 0.0,
            ),
            reverse=True,
        )
    elif strategy == "ep_htf":
        candidates.sort(
            key=lambda x: (
                max(
                    (x.get("change_pct") or 0.0) * 3.5,
                    x.get("perf_60d") if x.get("perf_60d") is not None else -999.0,
                ),
                x.get("amount_yuan") or 0.0,
            ),
            reverse=True,
        )
    else:
        # weekly_breakout: 优先活跃成交额 + 近期启动动量
        candidates.sort(
            key=lambda x: (
                (x.get("vol_ratio") or 1.0) * (1.0 if (x.get("perf_60d") or 0.0) > 2.0 else 0.5),
                x.get("perf_60d") if x.get("perf_60d") is not None else -999.0,
                x.get("amount_yuan") or 0.0,
            ),
            reverse=True,
        )

    if scan_limit > 0 and len(candidates) > scan_limit:
        candidates = candidates[:scan_limit]

    stats["pool"] = len(candidates)
    return candidates, stats


def fetch_kline_tencent(
    tx_symbol: str,
    days: int = DEFAULT_KLINE_DAYS,
    timeout: int = 5,
) -> pd.DataFrame | None:
    """主力历史源：从腾讯 proxy.finance.qq.com 获取前复权日线（qfqday）。"""
    sess = _get_thread_session()
    params = {"param": f"{tx_symbol},day,,,{days},qfq", "type": "rtjson"}
    for attempt in range(2):
        try:
            resp = sess.get(TENCENT_KLINE_URL, params=params, timeout=timeout)
            if resp.status_code != 200:
                time.sleep(0.15 * (attempt + 1))
                continue
            body = resp.json()
            if body.get("code") != 0:
                return None
            stock_node = (body.get("data") or {}).get(tx_symbol) or {}
            raw = stock_node.get("qfqday") or stock_node.get("day")
            if not raw or not isinstance(raw, list):
                return None

            parsed = []
            is_star = tx_symbol[2:].startswith(("688", "689"))
            for row in raw:
                if not isinstance(row, list) or len(row) < 6:
                    continue
                o = _to_float(row[1])
                c = _to_float(row[2])
                h = _to_float(row[3])
                l = _to_float(row[4])
                v = _to_float(row[5])
                if None in (o, c, h, l, v):
                    continue
                # Tencent kline row[8] is exact daily turnover amount in 万元 (10,000 yuan)
                amt_wan = _to_float(row[8]) if len(row) > 8 else None
                if amt_wan is not None:
                    amt_yuan = amt_wan * 10000.0
                else:
                    # Fallback estimate: STAR market row[5] is shares, others are hands (100 shares)
                    amt_yuan = c * v if is_star else c * v * 100.0
                parsed.append((str(row[0]), o, c, h, l, v, amt_yuan))

            if not parsed:
                return None
            df = pd.DataFrame(
                parsed, columns=["date", "open", "close", "high", "low", "volume", "amount"]
            )
            return df
        except Exception:
            time.sleep(0.15 * (attempt + 1))
    return None


def fetch_kline_eastmoney(
    em_secid: str,
    days: int = DEFAULT_KLINE_DAYS,
    timeout: int = 8,
) -> pd.DataFrame | None:
    """备用历史源：从东方财富获取单只股票前复权日线（fqt=1）。"""
    sess = _get_thread_session()
    params = {
        "secid": em_secid,
        "fields1": "f1,f2,f3,f4,f5,f6",
        "fields2": "f51,f52,f53,f54,f55,f56,f57",
        "klt": "101",
        "fqt": "1",
        "end": "20500101",
        "lmt": str(days),
    }
    try:
        resp = sess.get(
            EASTMONEY_KLINE_URL,
            params=params,
            headers={"Referer": "https://quote.eastmoney.com/"},
            timeout=timeout,
        )
        if resp.status_code != 200:
            return None
        klines = ((resp.json().get("data") or {}).get("klines")) or []
        if not klines:
            return None

        parsed = []
        for line in klines:
            parts = str(line).split(",")
            if len(parts) < 7:
                continue
            o = _to_float(parts[1])
            c = _to_float(parts[2])
            h = _to_float(parts[3])
            l = _to_float(parts[4])
            v = _to_float(parts[5])
            amt = _to_float(parts[6])
            if None in (o, c, h, l, v, amt):
                continue
            parsed.append((parts[0], o, c, h, l, v, amt))

        if not parsed:
            return None
        return pd.DataFrame(
            parsed,
            columns=["date", "open", "close", "high", "low", "volume", "amount"],
        )
    except Exception:
        return None


def fetch_kline_with_fallback(
    item: dict[str, Any],
    days: int = DEFAULT_KLINE_DAYS,
    cancel_event: threading.Event | None = None,
) -> tuple[dict[str, Any], pd.DataFrame | None, str]:
    """拉取单股前复权日线：非交易时段优先读当日内存缓存，未命中则腾讯主力、失败回退东财。"""
    if cancel_event is not None and cancel_event.is_set():
        return item, None, "cancelled"

    tx_symbol = item["tx_symbol"]
    cached_df = _get_cached_kline(tx_symbol, days)
    if cached_df is not None and not cached_df.empty:
        return item, cached_df, "cache"

    df = fetch_kline_tencent(tx_symbol, days=days)
    if df is not None and not df.empty:
        _set_cached_kline(tx_symbol, days, df)
        return item, df, "tx"

    if cancel_event is not None and cancel_event.is_set():
        return item, None, "cancelled"

    df = fetch_kline_eastmoney(item["em_secid"], days=days)
    if df is not None and not df.empty:
        _set_cached_kline(tx_symbol, days, df)
        return item, df, "em"

    return item, None, "none"


def _is_sma_rising(
    close_s: pd.Series,
    window: int,
    lookbacks: tuple[int, ...],
    require_monotonic: bool = False,
) -> tuple[bool, pd.Series]:
    """计算指定周期简单均线并校验其相对多个回溯交易日是否呈上升趋势。"""
    sma = close_s.rolling(window).mean().dropna()
    max_lb = max(lookbacks)
    if len(sma) <= max_lb:
        return False, sma

    now_val = float(sma.iloc[-1])
    if now_val <= 0:
        return False, sma

    prev_vals = [float(sma.iloc[-1 - lb]) for lb in lookbacks]
    if any(v <= 0 or now_val <= v for v in prev_vals):
        return False, sma

    if require_monotonic:
        ordered = [now_val, *prev_vals]
        if any(ordered[i] <= ordered[i + 1] for i in range(len(ordered) - 1)):
            return False, sma

    return True, sma


def _count_sustained_ma_alignment(close_s: pd.Series) -> tuple[int, float | None]:
    """计算 MA5 > MA10 > MA20 > MA30 > MA60 且 MA5/10/20/30 连续逐日向上的天数，以及偏离 MA5 百分比。"""
    ma5 = close_s.rolling(5).mean()
    ma10 = close_s.rolling(10).mean()
    ma20 = close_s.rolling(20).mean()
    ma30 = close_s.rolling(30).mean()
    ma60 = close_s.rolling(60).mean()

    latest_close = float(close_s.iloc[-1])
    latest_ma5 = float(ma5.iloc[-1]) if pd.notna(ma5.iloc[-1]) else None
    dist_ma5_pct = (
        round((latest_close - latest_ma5) / latest_ma5 * 100, 2)
        if latest_ma5 and latest_ma5 > 0
        else None
    )

    valid_mask = (
        (ma5 > ma10)
        & (ma10 > ma20)
        & (ma20 > ma30)
        & (ma30 > ma60)
        & (ma5.diff() > 0)
        & (ma10.diff() > 0)
        & (ma20.diff() > 0)
        & (ma30.diff() > 0)
    )

    streak = 0
    for ok in reversed(valid_mask.tolist()):
        if ok:
            streak += 1
        else:
            break
    return streak, dist_ma5_pct


def classify_stage2_pattern(item: dict[str, Any]) -> str:
    """为 A 股第二阶段标的标注形态标签。"""
    rel_vol = float(item.get("relative_volume_10d") or 0.0)
    change_pct = float(item.get("change_pct") or 0.0)
    dist_sma10 = float(item.get("dist_sma10_pct") or 0.0)
    pct_from_hi = float(item.get("pct_from_52w_high") or -99.0)
    contraction = item.get("vol_contraction_ratio")
    vol_ratio = item.get("vol_5_30_ratio")

    if change_pct >= 9.8:
        return "涨停突破"
    if rel_vol >= 1.5 and change_pct > 0:
        return "放量突破"
    if (
        contraction is not None
        and vol_ratio is not None
        and contraction < 0.85
        and vol_ratio < 0.90
        and pct_from_hi >= -15.0
    ):
        return "缩量整理(VCP潜力)"
    if abs(dist_sma10) <= 3.0:
        return "回踩10日线"
    return "第二阶段多头"


def evaluate_stage2_stock(
    item: dict[str, Any],
    kdf: pd.DataFrame,
    align_days: int,
    min_avg_amount_yi: float,
    clean_chart_filter: bool = False,
) -> tuple[dict[str, Any] | None, str]:
    """对单只 A 股执行《股票魔法师》Stage 2 完整校验与打标。"""
    if len(kdf) < 230:
        return None, "drop_kline_short"

    close_s = kdf["close"].astype(float)
    high_s = kdf["high"].astype(float)
    low_s = kdf["low"].astype(float)
    vol_s = kdf["volume"].astype(float)
    amt_s = kdf["amount"].astype(float)

    latest_close = float(close_s.iloc[-1])
    prev_close = float(close_s.iloc[-2])
    if latest_close <= 0 or prev_close <= 0:
        return None, "drop_kline_short"

    # 近 20 日均成交额校验（亿元）
    avg_amt_20d_yi = float(amt_s.tail(20).mean()) / 1e8
    if avg_amt_20d_yi < min_avg_amount_yi:
        return None, "drop_avg_amount"

    sma10 = float(close_s.rolling(10).mean().iloc[-1])
    sma50 = float(close_s.rolling(50).mean().iloc[-1])
    sma150 = float(close_s.rolling(150).mean().iloc[-1])
    sma200 = float(close_s.rolling(200).mean().iloc[-1])

    if any(pd.isna(x) or x <= 0 for x in (sma10, sma50, sma150, sma200)):
        return None, "drop_kline_short"

    # 1. 严格多头排列 & 未大幅跌破 10 日线
    dist_sma10_pct = round((latest_close - sma10) / sma10 * 100, 2)
    if not (
        latest_close > sma50
        and sma10 > sma50 > sma150 > sma200
        and dist_sma10_pct >= -2.0
    ):
        return None, "drop_ma_align"

    # 2. 52 周（近 250 个交易日）高低点位置
    window_52w = min(250, len(close_s))
    hi52 = float(high_s.tail(window_52w).max())
    lo52 = float(low_s.tail(window_52w).min())
    if hi52 <= 0 or lo52 <= 0:
        return None, "drop_kline_short"
    if latest_close < lo52 * 1.30 or latest_close < hi52 * 0.75:
        return None, "drop_52w_pos"

    # 3. 中长线动量（3M=60日、6M=120日、1Y=240日，要求 6M 和 1Y 为正）
    idx_3m = max(0, len(close_s) - 61)
    idx_6m = max(0, len(close_s) - 121)
    idx_1y = max(0, len(close_s) - 241)
    c_3m = float(close_s.iloc[idx_3m])
    c_6m = float(close_s.iloc[idx_6m])
    c_1y = float(close_s.iloc[idx_1y])
    if c_3m <= 0 or c_6m <= 0 or c_1y <= 0:
        return None, "drop_kline_short"

    perf_3m = (latest_close - c_3m) / c_3m * 100
    perf_6m = (latest_close - c_6m) / c_6m * 100
    perf_1y = (latest_close - c_1y) / c_1y * 100
    if perf_6m <= 0 or perf_1y <= 0:
        return None, "drop_perf_neg"

    # 4. 中长线均线单调抬升：SMA200 / SMA150 / SMA50
    ok_200, sma200_valid = _is_sma_rising(close_s, 200, (5, 20), require_monotonic=True)
    ok_150, _ = _is_sma_rising(close_s, 150, (5, 10), require_monotonic=True)
    ok_50, _ = _is_sma_rising(close_s, 50, (5, 10), require_monotonic=True)
    if not (ok_200 and ok_150 and ok_50):
        return None, "drop_sma_slope"

    # 5. 近 N 日 MA5 > MA10 > MA20 > MA30 > MA60 连续严格齐头向上且不破 MA5 超 2%
    aligned_days, dist_ma5_pct = _count_sustained_ma_alignment(close_s)
    if aligned_days < align_days or dist_ma5_pct is None or dist_ma5_pct < -2.0:
        return None, "drop_ma_chop"

    sma200_now = float(sma200_valid.iloc[-1])
    sma200_1m_ago = float(sma200_valid.iloc[-21])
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

    prev10_vol = float(vol_s.iloc[-11:-1].mean()) if len(vol_s) >= 11 else 0.0
    rel_vol_10d = round(float(vol_s.iloc[-1]) / prev10_vol, 2) if prev10_vol > 0 else 0.0

    change_pct = (
        float(item["change_pct"])
        if item.get("change_pct") is not None
        else round((latest_close - prev_close) / prev_close * 100, 2)
    )
    pct_from_52w_high = round((latest_close - hi52) / hi52 * 100, 2)
    pct_above_52w_low = round((latest_close - lo52) / lo52 * 100, 2)
    rs_score = round(0.4 * perf_3m + 0.3 * perf_6m + 0.3 * perf_1y, 2)

    quality = evaluate_chart_quality(kdf, market="ashare", strategy="stage2")
    if clean_chart_filter and not quality["passed"]:
        return None, "drop_chart_quality"

    result = {
        "code": item["code"],
        "name": item["name"],
        "board": item["board"],
        "trade_date": str(kdf["date"].iloc[-1]),
        "close": round(latest_close, 2),
        "change_pct": round(change_pct, 2),
        "rs_score": rs_score,
        "perf_3m_pct": round(perf_3m, 2),
        "perf_6m_pct": round(perf_6m, 2),
        "perf_1y_pct": round(perf_1y, 2),
        "pct_from_52w_high": pct_from_52w_high,
        "pct_above_52w_low": pct_above_52w_low,
        "relative_volume_10d": rel_vol_10d,
        "turnover_pct": round(float(item["turnover_pct"]), 2)
        if item.get("turnover_pct") is not None
        else None,
        "amount_20d_avg_yi": round(avg_amt_20d_yi, 2),
        "market_cap_yi": round(float(item["mcap_yuan"]) / 1e8, 2)
        if item.get("mcap_yuan")
        else None,
        "SMA10": round(sma10, 2),
        "SMA50": round(sma50, 2),
        "SMA150": round(sma150, 2),
        "SMA200": round(sma200, 2),
        "aligned_days": aligned_days,
        "dist_ma5_pct": dist_ma5_pct,
        "dist_sma10_pct": dist_sma10_pct,
        "sma200_1m_chg_pct": sma200_1m_chg_pct,
        "vol_contraction_ratio": contraction_ratio,
        "vol_5_30_ratio": vol_5_30_ratio,
        "chart_quality_score": quality["chart_quality_score"],
        "overhead_supply_pct": quality["overhead_supply_pct"],
        "pattern_tag": "",
        "stop_loss_7pct": round(latest_close * 0.93, 2),
    }
    result["pattern_tag"] = classify_stage2_pattern(result)
    return result, "kept"


def evaluate_livermore_stock(
    item: dict[str, Any],
    kdf: pd.DataFrame,
    min_avg_amount_yi: float,
    clean_chart_filter: bool = False,
) -> tuple[dict[str, Any] | None, str]:
    """对单只 A 股执行利弗莫尔放量趋势筛选（close > SMA50 > SMA200 + 放量）。"""
    if len(kdf) < 205:
        return None, "drop_kline_short"

    close_s = kdf["close"].astype(float)
    vol_s = kdf["volume"].astype(float)
    amt_s = kdf["amount"].astype(float)

    latest_close = float(close_s.iloc[-1])
    prev_close = float(close_s.iloc[-2])
    if latest_close <= 0 or prev_close <= 0:
        return None, "drop_kline_short"

    avg_amt_20d_yi = float(amt_s.tail(20).mean()) / 1e8
    if avg_amt_20d_yi < min_avg_amount_yi:
        return None, "drop_avg_amount"

    sma10 = float(close_s.rolling(10).mean().iloc[-1])
    sma50 = float(close_s.rolling(50).mean().iloc[-1])
    sma200 = float(close_s.rolling(200).mean().iloc[-1])
    if any(pd.isna(x) or x <= 0 for x in (sma10, sma50, sma200)):
        return None, "drop_kline_short"

    if not (latest_close > sma50 and sma50 > sma200):
        return None, "drop_ma_align"

    prev10_vol = float(vol_s.iloc[-11:-1].mean()) if len(vol_s) >= 11 else 0.0
    rel_vol_10d = round(float(vol_s.iloc[-1]) / prev10_vol, 2) if prev10_vol > 0 else 0.0
    if rel_vol_10d < 1.5:
        return None, "drop_rel_vol"

    change_pct = (
        float(item["change_pct"])
        if item.get("change_pct") is not None
        else round((latest_close - prev_close) / prev_close * 100, 2)
    )
    dist_sma10_pct = round((latest_close - sma10) / sma10 * 100, 2)
    if change_pct >= 9.8:
        pattern_tag = "涨停突破"
    elif abs(dist_sma10_pct) <= 3.0:
        pattern_tag = "回踩10日线"
    else:
        pattern_tag = "放量突破"

    quality = evaluate_chart_quality(kdf, market="ashare", strategy="livermore")
    if clean_chart_filter and not quality["passed"]:
        return None, "drop_chart_quality"

    result = {
        "code": item["code"],
        "name": item["name"],
        "board": item["board"],
        "trade_date": str(kdf["date"].iloc[-1]),
        "close": round(latest_close, 2),
        "change_pct": round(change_pct, 2),
        "relative_volume_10d": rel_vol_10d,
        "turnover_pct": round(float(item["turnover_pct"]), 2)
        if item.get("turnover_pct") is not None
        else None,
        "amount_20d_avg_yi": round(avg_amt_20d_yi, 2),
        "market_cap_yi": round(float(item["mcap_yuan"]) / 1e8, 2)
        if item.get("mcap_yuan")
        else None,
        "SMA10": round(sma10, 2),
        "SMA50": round(sma50, 2),
        "SMA200": round(sma200, 2),
        "dist_sma10_pct": dist_sma10_pct,
        "chart_quality_score": quality["chart_quality_score"],
        "overhead_supply_pct": quality["overhead_supply_pct"],
        "pattern_tag": pattern_tag,
        "stop_loss_7pct": round(latest_close * 0.93, 2),
    }
    return result, "kept"


def evaluate_chart_pattern_stock(
    item: dict[str, Any],
    kdf: pd.DataFrame,
    strategy: str,
    min_avg_amount_yi: float,
    clean_chart_filter: bool = True,
) -> tuple[dict[str, Any] | None, str]:
    """对单只 A 股执行 5 套纯图像形态策略（VCP / 口袋支点 / N字回踩 / EP旗形 / 周线大底）。"""
    if len(kdf) < 120:
        return None, "drop_kline_short"

    amt_s = kdf["amount"].astype(float)
    avg_amt_20d_yi = float(amt_s.tail(20).mean()) / 1e8
    if avg_amt_20d_yi < min_avg_amount_yi:
        return None, "drop_avg_amount"

    chart_res, reason = evaluate_chart_strategy(
        strategy=strategy,
        df=kdf,
        market="ashare",
        clean_chart_filter=clean_chart_filter,
    )
    if chart_res is None:
        return None, reason

    change_pct = (
        round(float(item["change_pct"]), 2)
        if item.get("change_pct") is not None
        else chart_res["change_pct"]
    )
    result = {
        "code": item["code"],
        "name": item["name"],
        "board": item["board"],
        **chart_res,
        "change_pct": change_pct,
        "turnover_pct": round(float(item["turnover_pct"]), 2)
        if item.get("turnover_pct") is not None
        else None,
        "amount_20d_avg_yi": round(avg_amt_20d_yi, 2),
        "market_cap_yi": round(float(item["mcap_yuan"]) / 1e8, 2)
        if item.get("mcap_yuan")
        else None,
    }
    return result, "kept"


def run_kline_screening(
    candidates: list[dict[str, Any]],
    strategy: str,
    align_days: int,
    min_avg_amount_yi: float,
    workers: int,
    clean_chart_filter: bool = True,
    progress_callback: Callable[[int, int, dict[str, int]], None] | None = None,
    log_callback: Callable[[str], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> tuple[pd.DataFrame, dict[str, int]]:
    """并发拉取历史前复权日线并执行精确策略校验。"""
    def _log(msg: str) -> None:
        if log_callback is not None:
            log_callback(msg)
        else:
            print(msg)

    stats = {
        "total": len(candidates),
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

    if not candidates:
        return pd.DataFrame(), stats

    kline_days = WEEKLY_KLINE_DAYS if strategy == "weekly_breakout" else DEFAULT_KLINE_DAYS
    _log(
        f"[历史日线精筛] 正在并发拉取 {len(candidates)} 只初筛标的近 {kline_days} 交易日前复权日线"
        f"（腾讯主力 + 东财备用，线程数={workers}）..."
    )
    t0 = time.time()
    kept_rows: list[dict[str, Any]] = []
    done_count = 0

    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures = [
            executor.submit(fetch_kline_with_fallback, item, kline_days, cancel_event)
            for item in candidates
        ]
        for fut in as_completed(futures):
            if cancel_event is not None and cancel_event.is_set():
                for pending in futures:
                    pending.cancel()
                raise ScreeningCancelled("任务已取消")

            done_count += 1
            item, kdf, source = fut.result()
            if source == "cancelled":
                raise ScreeningCancelled("任务已取消")
            if source == "tx":
                stats["kline_tx"] += 1
            elif source == "em":
                stats["kline_em"] += 1
            elif source == "cache":
                stats["kline_cache"] += 1
            else:
                stats["kline_fail"] += 1
                if progress_callback is not None and (done_count % 5 == 0 or done_count == len(candidates)):
                    progress_callback(done_count, len(candidates), dict(stats))
                continue

            assert kdf is not None
            if strategy == "stage2":
                row, reason = evaluate_stage2_stock(
                    item,
                    kdf,
                    align_days=align_days,
                    min_avg_amount_yi=min_avg_amount_yi,
                    clean_chart_filter=clean_chart_filter,
                )
            elif strategy == "livermore":
                row, reason = evaluate_livermore_stock(
                    item,
                    kdf,
                    min_avg_amount_yi=min_avg_amount_yi,
                    clean_chart_filter=clean_chart_filter,
                )
            else:
                row, reason = evaluate_chart_pattern_stock(
                    item,
                    kdf,
                    strategy=strategy,
                    min_avg_amount_yi=min_avg_amount_yi,
                    clean_chart_filter=clean_chart_filter,
                )

            if row is not None:
                kept_rows.append(row)
                stats["kept"] += 1
            elif reason in stats:
                stats[reason] += 1

            if progress_callback is not None and (done_count % 5 == 0 or done_count == len(candidates)):
                progress_callback(done_count, len(candidates), dict(stats))

            if done_count % 150 == 0 or done_count == len(candidates):
                ok_total = stats["kline_tx"] + stats["kline_em"] + stats["kline_cache"]
                cache_note = f"，缓存 {stats['kline_cache']}" if stats["kline_cache"] > 0 else ""
                _log(
                    f"  进度：{done_count}/{len(candidates)} "
                    f"（耗时 {time.time() - t0:.1f}s，成功 {ok_total}{cache_note}，命中 {stats['kept']}）"
                )

    df = pd.DataFrame(kept_rows)
    if not df.empty:
        if strategy in CHART_STRATEGIES and "setup_score" in df.columns:
            df = df.sort_values(by=["setup_score", "rs_score"], ascending=[False, False]).reset_index(drop=True)
        else:
            sort_col = "rs_score" if strategy == "stage2" else "relative_volume_10d"
            df = df.sort_values(by=sort_col, ascending=False).reset_index(drop=True)
    return df, stats


def save_outputs_and_preview(
    df: pd.DataFrame,
    output_csv: Path,
    codes_out: Path | None,
    strategy: str,
    top_n: int,
    preview_count: int = 20,
) -> None:
    """保存 CSV（可选导出纯代码列表）并在终端打印结果预览。"""
    export_df = df.head(top_n).copy() if top_n > 0 else df.copy()
    export_df.to_csv(output_csv, index=False, encoding="utf-8-sig")
    print(f"\n[CSV 导出] 已保存筛选结果（共 {len(export_df)} 条）至：{output_csv.resolve()}")

    if codes_out is not None:
        codes = export_df["code"].tolist() if not export_df.empty else []
        codes_out.write_text("\n".join(codes) + ("\n" if codes else ""), encoding="utf-8")
        print(f"[代码导出] 已保存纯 6 位代码清单（共 {len(codes)} 只）至：{codes_out.resolve()}")

    if export_df.empty:
        print("[预览] 本次无符合全部筛选与风控条件的 A 股标的。")
        return

    if strategy == "stage2":
        preview_cols = [
            "code",
            "name",
            "board",
            "close",
            "change_pct",
            "rs_score",
            "aligned_days",
            "dist_ma5_pct",
            "pct_from_52w_high",
            "relative_volume_10d",
            "chart_quality_score",
            "pattern_tag",
            "stop_loss_7pct",
        ]
        order_desc = "按 RS 相对强弱代理评分降序"
    elif strategy == "livermore":
        preview_cols = [
            "code",
            "name",
            "board",
            "close",
            "change_pct",
            "relative_volume_10d",
            "amount_20d_avg_yi",
            "market_cap_yi",
            "dist_sma10_pct",
            "chart_quality_score",
            "pattern_tag",
            "stop_loss_7pct",
        ]
        order_desc = "按 10 日相对量能降序"
    else:
        preview_cols = [
            "code",
            "name",
            "board",
            "close",
            "change_pct",
            "setup_score",
            "chart_quality_score",
            "rs_score",
            "relative_volume_10d",
            "pattern_tag",
            "stop_loss_struct",
            "setup_detail",
        ]
        order_desc = "按形态综合评分降序"

    preview_cols = [c for c in preview_cols if c in export_df.columns]

    show_n = min(preview_count, len(export_df))
    print(f"\n[筛选结果预览] 前 {show_n} 条（{order_desc}）：")
    with pd.option_context(
        "display.max_columns",
        None,
        "display.width",
        220,
        "display.unicode.east_asian_width",
        True,
    ):
        print(export_df[preview_cols].head(show_n).to_string(index=True))


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """解析命令行参数。"""
    parser = argparse.ArgumentParser(
        description="A股纯国内数据源版：《股票魔法师》第二阶段趋势模板 / 利弗莫尔放量波段选股（导出 CSV，不同步外部账户）",
    )
    parser.add_argument(
        "--strategy",
        choices=ALL_STRATEGIES,
        default=DEFAULT_STRATEGY,
        help=(
            "选股策略：stage2（第二阶段趋势模板）、livermore（放量波段）、"
            "vcp（真·VCP波动收缩）、pocket_pivot（口袋支点+均线粘合）、"
            "n_pullback（N字回踩二波）、ep_htf（EP跳空/高位旗形）、weekly_breakout（周线大底突破）"
        ),
    )
    parser.add_argument(
        "--no-clean-filter",
        action="store_true",
        help="关闭图像画质过滤（默认对 5 套纯图像形态策略开启，用于剔除满屏长上影/毛刺/重套牢）",
    )
    parser.add_argument(
        "--min-mcap",
        type=float,
        default=DEFAULT_MIN_MCAP_YI,
        help=f"最低总市值（亿元，默认：{DEFAULT_MIN_MCAP_YI}）",
    )
    parser.add_argument(
        "--min-avg-amount",
        type=float,
        default=DEFAULT_MIN_AVG_AMOUNT_YI,
        help=f"近 20 日日均成交额下限（亿元，默认：{DEFAULT_MIN_AVG_AMOUNT_YI}）",
    )
    parser.add_argument(
        "--min-price",
        type=float,
        default=DEFAULT_MIN_PRICE,
        help=f"最低收盘价（元，默认：{DEFAULT_MIN_PRICE}）",
    )
    parser.add_argument(
        "--align-days",
        type=int,
        default=DEFAULT_ALIGN_DAYS,
        help=f"stage2 模式下要求 MA5/10/20/30/60 连续齐头向上的最少交易日数（默认：{DEFAULT_ALIGN_DAYS}）",
    )
    parser.add_argument(
        "--no-gem",
        action="store_true",
        help="排除创业板（300/301 开头）",
    )
    parser.add_argument(
        "--no-star",
        action="store_true",
        help="排除科创板（688/689 开头）",
    )
    parser.add_argument(
        "--scan-limit",
        type=int,
        default=DEFAULT_SCAN_LIMIT,
        help=f"最多拉取历史K线的初筛候选数量（默认：{DEFAULT_SCAN_LIMIT}，传 0 表示不限制）",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=DEFAULT_WORKERS,
        help=f"拉取历史K线的并发线程数（默认：{DEFAULT_WORKERS}）",
    )
    parser.add_argument(
        "--top",
        type=int,
        default=0,
        help="仅保留排序最靠前的 Top N 只写入 CSV（默认 0 表示保留全部命中标的）",
    )
    parser.add_argument(
        "--output",
        type=str,
        default=DEFAULT_OUTPUT_CSV,
        help=f"导出 CSV 文件路径（默认：{DEFAULT_OUTPUT_CSV}）",
    )
    parser.add_argument(
        "--codes-out",
        type=str,
        default=None,
        help="可选：同时导出纯 6 位股票代码文本文件路径（如 ashare_codes.txt），便于手动导入看盘软件",
    )
    parser.add_argument(
        "--use-proxy",
        action="store_true",
        help="使用系统环境变量中的代理（默认直连国内行情节点，推荐不开启）",
    )
    args = parser.parse_args(argv)
    if args.align_days < 1:
        parser.error("--align-days 必须 >= 1")
    if args.workers < 1 or args.workers > 24:
        parser.error("--workers 必须在 1~24 之间")
    if args.scan_limit < 0 or args.top < 0:
        parser.error("--scan-limit 和 --top 必须 >= 0")
    return args


def main(argv: list[str] | None = None) -> int:
    """主流程入口。"""
    args = parse_args(argv)
    configure_network(use_proxy=args.use_proxy)

    strategy_title = f"A股 {STRATEGY_TITLES.get(args.strategy, args.strategy)}"
    print(f"========== 第一步：{strategy_title}（纯国内快照初筛） ==========")
    t_start = time.time()

    try:
        raw_rows, snapshot_source = fetch_market_snapshot(
            strategy=args.strategy,
            min_avg_amount_yi=args.min_avg_amount,
        )
    except RuntimeError as exc:
        print(f"\n[筛选失败] {exc}", file=sys.stderr)
        return 1

    candidates, pre_stats = prefilter_snapshot(
        raw_rows,
        strategy=args.strategy,
        min_mcap_yi=args.min_mcap,
        min_avg_amount_yi=args.min_avg_amount,
        min_price=args.min_price,
        include_gem=not args.no_gem,
        include_star=not args.no_star,
        scan_limit=args.scan_limit,
    )
    print(
        f"[快照初筛完成] 数据源={snapshot_source} | "
        f"拉取={pre_stats['raw']} | "
        f"板块剔除={pre_stats['drop_board']} | "
        f"ST/次新剔除={pre_stats['drop_st_new']} | "
        f"市值/股价剔除={pre_stats['drop_mcap_price']} | "
        f"低成交额剔除={pre_stats['drop_liquidity']} | "
        f"大跌/一字涨停剔除={pre_stats['drop_crash_limit']} | "
        f"动量/量比不符={pre_stats['drop_momentum']} | "
        f"进入K线精筛池={pre_stats['pool']}"
    )

    print("\n========== 第二步：前复权日线精确校验 ==========")
    clean_filter = (not args.no_clean_filter) and (args.strategy in CHART_STRATEGIES)
    df, k_stats = run_kline_screening(
        candidates=candidates,
        strategy=args.strategy,
        align_days=args.align_days,
        min_avg_amount_yi=args.min_avg_amount,
        workers=args.workers,
        clean_chart_filter=clean_filter,
    )

    if args.strategy == "stage2":
        print(
            "[日线精筛统计] "
            f"腾讯成功={k_stats['kline_tx']} | 东财回退={k_stats['kline_em']} | 拉取失败={k_stats['kline_fail']} | "
            f"数据不足={k_stats['drop_kline_short']} | 20日均额不足={k_stats['drop_avg_amount']} | "
            f"均线排列/破10日线={k_stats['drop_ma_align']} | 52周位置不符={k_stats['drop_52w_pos']} | "
            f"半年/一年动量为负={k_stats['drop_perf_neg']} | 中长线未抬升={k_stats['drop_sma_slope']} | "
            f"近{args.align_days}日均线缠绕/破MA5={k_stats['drop_ma_chop']} | "
            f"最终命中={k_stats['kept']}"
        )
    elif args.strategy == "livermore":
        print(
            "[日线精筛统计] "
            f"腾讯成功={k_stats['kline_tx']} | 东财回退={k_stats['kline_em']} | 拉取失败={k_stats['kline_fail']} | "
            f"数据不足={k_stats['drop_kline_short']} | 20日均额不足={k_stats['drop_avg_amount']} | "
            f"均线不符={k_stats['drop_ma_align']} | 10日相对量能<1.5={k_stats['drop_rel_vol']} | "
            f"最终命中={k_stats['kept']}"
        )
    else:
        print(
            "[图像形态精筛统计] "
            f"腾讯成功={k_stats['kline_tx']} | 东财回退={k_stats['kline_em']} | 拉取失败={k_stats['kline_fail']} | "
            f"数据不足={k_stats['drop_kline_short']} | 20日均额不足={k_stats['drop_avg_amount']} | "
            f"趋势底座不符={k_stats['drop_trend_base']} | "
            f"形态未达标={k_stats['drop_vcp_contraction'] + k_stats['drop_pocket_vol'] + k_stats['drop_n_pillar'] + k_stats['drop_n_pullback'] + k_stats['drop_ep_signal'] + k_stats['drop_weekly_base'] + k_stats['drop_weekly_breakout']} | "
            f"画质过滤淘汰={k_stats['drop_chart_quality']} | "
            f"最终命中={k_stats['kept']}"
        )

    save_outputs_and_preview(
        df=df,
        output_csv=Path(args.output),
        codes_out=Path(args.codes_out) if args.codes_out else None,
        strategy=args.strategy,
        top_n=args.top,
    )
    print(f"\n[全部完成] 总耗时：{time.time() - t_start:.1f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
