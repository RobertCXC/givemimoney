"""Stock symbol normalization and strict market quote lookup using existing project data sources."""

from __future__ import annotations

import re
import threading
import time
from typing import Any

import requests

import ashare_screener
import livermore_sync


CACHE_TTL_SECONDS = 300
_CACHE_LOCK = threading.Lock()
_LOOKUP_CACHE: dict[tuple[str, str], tuple[float, dict[str, Any]]] = {}

_CN_SYMBOL_RE = re.compile(r"^(?:(SH|SZ)(\d{6})|(\d{6})(?:\.(SH|SZ))?)$")
_US_TICKER_RE = re.compile(r"^[A-Z][A-Z0-9]{0,7}(?:\.[A-Z0-9]{1,3})?$")
_US_EXCHANGE_PREFIX_RE = re.compile(r"^(?:NASDAQ|NYSE|AMEX|ARCA|BATS|OTC):")


def normalize_symbol(raw_symbol: str, market: str) -> dict[str, str]:
    """Normalize user-entered stock code into standardized DB and upstream quote formats."""
    cleaned = raw_symbol.strip().upper()
    if not cleaned:
        raise ValueError("请输入股票代码。")

    if market == "CN":
        match = _CN_SYMBOL_RE.fullmatch(cleaned)
        if not match:
            raise ValueError(
                f"无效的 A 股代码格式：{raw_symbol}（请输入 6 位沪深代码，如 600519 或 300750.SZ）。"
            )
        prefix_part, code_from_prefix, code_from_suffix, suffix_part = match.groups()
        code = code_from_prefix or code_from_suffix
        explicit_mkt = (prefix_part or suffix_part or "").lower()

        if not code.startswith(("60", "688", "689", "00", "30")):
            raise ValueError(
                f"暂不支持的 A 股代码前缀：{code}（仅支持沪深主板/创业板/科创板）。"
            )

        tx_prefix, em_flag = ashare_screener.get_market_prefix(code)
        if explicit_mkt and explicit_mkt != tx_prefix:
            raise ValueError(
                f"A 股代码 {code} 归属交易所应为 .{tx_prefix.upper()}，而非 .{explicit_mkt.upper()}。"
            )

        tx_symbol = f"{tx_prefix}{code}"
        return {
            "symbol": f"{code}.{tx_prefix.upper()}",
            "code": code,
            "tx_symbol": tx_symbol,
            "em_secid": f"{em_flag}.{code}",
            "eastmoney_url": f"https://quote.eastmoney.com/{tx_symbol}.html",
        }

    if market == "US":
        ticker = _US_EXCHANGE_PREFIX_RE.sub("", cleaned)
        if ticker.endswith(".US"):
            ticker = ticker[:-3]
        ticker = ticker.replace("-", ".")
        if not _US_TICKER_RE.fullmatch(ticker):
            raise ValueError(
                f"无效的美股代码格式：{raw_symbol}（示例：NVDA、NVDA.US、BRK.B）。"
            )
        return {
            "symbol": f"{ticker}.US",
            "ticker": ticker,
            "yf_symbol": ticker.replace(".", "-"),
        }

    raise ValueError(f"不支持的市场类型：{market}")


def _lookup_cn_tencent(norm: dict[str, str], timeout: int = 8) -> tuple[str | None, bool]:
    """Primary CN lookup via Tencent quote/kline endpoint. Returns (name_or_none, network_ok)."""
    ashare_screener.configure_network(use_proxy=False)
    sess = ashare_screener._create_session(referer="https://gu.qq.com/")
    tx_symbol = norm["tx_symbol"]
    resp = sess.get(
        ashare_screener.TENCENT_KLINE_URL,
        params={"param": f"{tx_symbol},day,,,5,qfq", "type": "rtjson"},
        timeout=timeout,
    )
    if resp.status_code != 200:
        return None, False
    body = resp.json()
    if body.get("code") != 0:
        return None, False

    node = (body.get("data") or {}).get(tx_symbol)
    if not isinstance(node, dict):
        return None, True
    qt = (node.get("qt") or {}).get(tx_symbol)
    kline_rows = node.get("qfqday") or node.get("day") or []
    if isinstance(qt, list) and len(qt) >= 2:
        name = str(qt[1] or "").strip()
        if name and (kline_rows or (len(qt) > 3 and str(qt[3] or "").strip())):
            return name, True
    return None, True


def _lookup_cn_eastmoney(norm: dict[str, str], timeout: int = 8) -> tuple[str | None, bool]:
    """Fallback CN lookup via Eastmoney kline endpoint. Returns (name_or_none, network_ok)."""
    ashare_screener.configure_network(use_proxy=False)
    sess = ashare_screener._create_session(referer="https://quote.eastmoney.com/")
    resp = sess.get(
        ashare_screener.EASTMONEY_KLINE_URL,
        params={
            "secid": norm["em_secid"],
            "fields1": "f1,f2,f3,f4,f5,f6",
            "fields2": "f51,f52,f53",
            "klt": "101",
            "fqt": "1",
            "end": "20500101",
            "lmt": "5",
        },
        timeout=timeout,
    )
    if resp.status_code != 200:
        return None, False
    body = resp.json()
    data = body.get("data")
    if not isinstance(data, dict):
        return None, True
    name = str(data.get("name") or "").strip()
    klines = data.get("klines") or []
    if name and klines:
        return name, True
    return None, True


def _lookup_cn_stock(norm: dict[str, str]) -> tuple[str, str]:
    network_ok = False
    last_err: Exception | None = None

    for source_name, fn in (
        ("腾讯财经", _lookup_cn_tencent),
        ("东方财富", _lookup_cn_eastmoney),
    ):
        try:
            name, ok = fn(norm)
            network_ok = network_ok or ok
            if name:
                return name, source_name
        except Exception as exc:
            last_err = exc

    if not network_ok:
        detail = f"（{last_err}）" if last_err else ""
        raise RuntimeError(f"A 股行情接口请求失败，无法校验代码 {norm['symbol']}{detail}")
    raise ValueError(f"未查询到有效的 A 股标的：{norm['symbol']}")


def _lookup_us_tradingview(norm: dict[str, str], timeout: int = 10) -> tuple[str | None, bool]:
    """Primary US lookup via TradingView America scanner."""
    ticker = norm["ticker"]
    payload = {
        "filter": [{"left": "name", "operation": "equal", "right": ticker}],
        "options": {"lang": "en"},
        "markets": ["america"],
        "symbols": {"query": {"types": []}, "tickers": []},
        "columns": ["name", "description", "exchange", "close"],
        "range": [0, 5],
    }
    headers = {
        "User-Agent": ashare_screener.USER_AGENT,
        "Content-Type": "application/json",
    }
    resp = requests.post(
        livermore_sync.TRADINGVIEW_SCAN_URL,
        json=payload,
        headers=headers,
        timeout=timeout,
    )
    if resp.status_code != 200:
        return None, False
    body = resp.json()
    for item in body.get("data") or []:
        values = item.get("d") or []
        if len(values) >= 2 and str(values[0] or "").strip().upper() == ticker:
            desc = str(values[1] or "").strip()
            return (desc or ticker), True
    return None, True


def _lookup_us_yfinance(norm: dict[str, str]) -> tuple[str | None, bool]:
    """Fallback US lookup via yfinance."""
    if livermore_sync.yf is None:
        return None, False
    ticker_obj = livermore_sync.yf.Ticker(norm["yf_symbol"])
    hist = ticker_obj.history(period="5d")
    if hist is None or hist.empty:
        return None, True
    name = norm["ticker"]
    try:
        info = ticker_obj.info or {}
        candidate = str(info.get("shortName") or info.get("longName") or "").strip()
        if candidate:
            name = candidate
    except Exception:
        pass
    return name, True


def _lookup_us_stock(norm: dict[str, str]) -> tuple[str, str]:
    network_ok = False
    last_err: Exception | None = None

    for source_name, fn in (
        ("TradingView", _lookup_us_tradingview),
        ("yfinance", _lookup_us_yfinance),
    ):
        try:
            name, ok = fn(norm)
            network_ok = network_ok or ok
            if name:
                return name, source_name
        except Exception as exc:
            last_err = exc

    if not network_ok:
        detail = f"（{last_err}）" if last_err else ""
        raise RuntimeError(f"美股行情接口请求失败，无法校验代码 {norm['symbol']}{detail}")
    raise ValueError(f"未查询到有效的美股标的：{norm['symbol']}")


def lookup_stock(raw_symbol: str, market: str) -> dict[str, Any]:
    """Validate a symbol via existing market quote APIs and return standardized metadata."""
    norm = normalize_symbol(raw_symbol, market)
    cache_key = (market, norm["symbol"])
    now = time.time()

    with _CACHE_LOCK:
        cached = _LOOKUP_CACHE.get(cache_key)
        if cached is not None and (now - cached[0]) < CACHE_TTL_SECONDS:
            return dict(cached[1])

    if market == "CN":
        name, source = _lookup_cn_stock(norm)
    elif market == "US":
        name, source = _lookup_us_stock(norm)
    else:
        raise ValueError(f"不支持的市场类型：{market}")

    payload = {
        "symbol": norm["symbol"],
        "name": name,
        "market": market,
        "source": source,
        "eastmoney_url": norm.get("eastmoney_url"),
    }
    with _CACHE_LOCK:
        _LOOKUP_CACHE[cache_key] = (now, dict(payload))
    return payload
