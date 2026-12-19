"""Parser, validator, and AI prompt templates for standardized theme library import."""

from __future__ import annotations

import json
import re
from typing import Any

from backend.services.quote_lookup_service import normalize_symbol


THEME_IMPORT_SCHEMA_VERSION = "1.0"

VALID_RELEVANCE = ("核心正宗", "产业链受益", "纯情绪蹭概念")
VALID_CHARACTER = ("连板妖股", "趋势中军", "20cm弹性", "跟风老庄")
VALID_RECOGNITION = ("老龙头", "核心前排", "补涨小弟")

_FENCE_RE = re.compile(r"^\s*```(?:json|text|txt|markdown|md)?\s*\n(.*?)\n\s*```\s*$", re.DOTALL | re.IGNORECASE)
_BRACKET_HEADER_RE = re.compile(r"^【\s*(.+?)\s*】\s*(?:[:：\-—|｜]\s*)?(.*)$")
_MD_HEADER_RE = re.compile(r"^#{1,3}\s+(.+?)(?:\s*[|｜\-—]\s*(.*))?$")
_SUB_THEME_HEADER_RE = re.compile(r"^(?:>\s*|[-*]\s*\[(.+?)\]\s*$|\[([^\[\]]+)\]\s*$)")


def _strip_code_fence(raw: str) -> str:
    text = raw.strip()
    m = _FENCE_RE.match(text)
    if m:
        return m.group(1).strip()
    return text


def _detect_format(text: str, requested: str) -> str:
    if requested in ("json", "text"):
        return requested
    stripped = text.lstrip()
    if stripped.startswith("{") or stripped.startswith("["):
        return "json"
    return "text"


def _normalize_optional_enum(
    value: Any,
    allowed: tuple[str, ...],
    field_label: str,
    warnings: list[str],
) -> str | None:
    if value is None:
        return None
    s = str(value).strip()
    if not s or s in ("无", "空", "未标注", "-", "N/A", "null", "None"):
        return None
    if s in allowed:
        return s
    warnings.append(f"{field_label}「{s}」不在标准枚举中，已自动留空")
    return None


def _clean_text(value: Any, max_len: int) -> str:
    if value is None:
        return ""
    s = str(value).strip()
    if len(s) > max_len:
        return s[:max_len]
    return s


def _parse_json_themes(text: str, default_market: str) -> list[dict[str, Any]]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"JSON 格式解析失败（第 {exc.lineno} 行第 {exc.colno} 列）：{exc.msg}") from exc

    raw_themes: list[Any]
    global_market = default_market

    if isinstance(data, dict):
        if isinstance(data.get("market"), str) and data["market"].strip().upper() in ("CN", "US"):
            global_market = data["market"].strip().upper()
        if isinstance(data.get("themes"), list):
            raw_themes = data["themes"]
        elif "name" in data and isinstance(data.get("stocks"), list):
            raw_themes = [data]
        else:
            raise ValueError(
                "JSON 结构不符合规范：请提供包含 themes 数组的对象，或单个包含 name 和 stocks 的题材对象。"
            )
    elif isinstance(data, list):
        raw_themes = data
    else:
        raise ValueError("JSON 顶层必须是对象或数组。")

    parsed: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_themes, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"第 {idx} 个题材项不是有效的 JSON 对象。")
        name = _clean_text(item.get("name"), 60)
        if not name:
            raise ValueError(f"第 {idx} 个题材缺少 name（题材名称）。")
        desc = _clean_text(item.get("description") or item.get("desc") or "", 200)
        raw_market = item.get("market")
        theme_market = (
            raw_market.strip().upper()
            if isinstance(raw_market, str) and raw_market.strip().upper() in ("CN", "US")
            else global_market
        )
        raw_stocks = item.get("stocks") or []
        if not isinstance(raw_stocks, list):
            raise ValueError(f"题材「{name}」的 stocks 必须是数组。")

        stocks: list[dict[str, Any]] = []
        for s_item in raw_stocks:
            if isinstance(s_item, str):
                stocks.append({"symbol": s_item.strip(), "name": ""})
            elif isinstance(s_item, dict):
                stocks.append(
                    {
                        "symbol": s_item.get("symbol") or s_item.get("code") or "",
                        "name": s_item.get("name") or "",
                        "sub_theme": (
                            s_item.get("sub_theme")
                            or s_item.get("segment")
                            or s_item.get("branch")
                            or s_item.get("sub_category")
                            or ""
                        ),
                        "relevance": s_item.get("relevance"),
                        "character": s_item.get("character"),
                        "recognition": s_item.get("recognition"),
                        "core_logic": s_item.get("core_logic") or s_item.get("logic") or "",
                    }
                )
            else:
                stocks.append({"symbol": "", "name": "", "_invalid_item": str(s_item)})

        parsed.append(
            {
                "name": name,
                "description": desc,
                "market": theme_market,
                "stocks": stocks,
            }
        )

    return parsed


def _parse_text_themes(text: str, default_market: str) -> list[dict[str, Any]]:
    themes: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    current_sub_theme = ""

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("//") or line.startswith("```"):
            continue

        m_bracket = _BRACKET_HEADER_RE.match(line)
        m_md = _MD_HEADER_RE.match(line) if not m_bracket else None
        if m_bracket or m_md:
            match = m_bracket or m_md
            assert match is not None
            name = _clean_text(match.group(1), 60)
            desc = _clean_text(match.group(2) or "", 200)
            if not name:
                continue
            current = {
                "name": name,
                "description": desc,
                "market": default_market,
                "stocks": [],
            }
            current_sub_theme = ""
            themes.append(current)
            continue

        # Ignore single '#' comments that aren't theme headings when no name
        if line.startswith("#"):
            continue

        if current is None:
            raise ValueError(
                f"未找到题材标题行。请以「【题材名称】简要说明」开头（出错行：{line[:40]}）。"
            )

        # Optional sub-theme branch header: "> 细分方向" or "[细分方向]"
        m_sub = _SUB_THEME_HEADER_RE.match(line)
        if m_sub:
            sub_label = m_sub.group(1) or m_sub.group(2) or line.lstrip(">").strip()
            current_sub_theme = _clean_text(sub_label, 60)
            continue

        # Split by pipe '|' or full-width '｜'
        parts = [p.strip() for p in re.split(r"[|｜]", line)]
        if not parts or not parts[0]:
            continue

        raw_symbol = parts[0]
        raw_name = parts[1] if len(parts) >= 2 else ""

        if len(parts) == 3:
            # Shorthand: symbol | name | core_logic (or relevance)
            if parts[2] in VALID_RELEVANCE:
                rel, char, rec, logic = parts[2], None, None, ""
            else:
                rel, char, rec, logic = None, None, None, parts[2]
        else:
            rel = parts[2] if len(parts) >= 3 else None
            char = parts[3] if len(parts) >= 4 else None
            rec = parts[4] if len(parts) >= 5 else None
            logic = " | ".join(parts[5:]) if len(parts) >= 6 else ""

        current["stocks"].append(
            {
                "symbol": raw_symbol,
                "name": raw_name,
                "sub_theme": current_sub_theme,
                "relevance": rel,
                "character": char,
                "recognition": rec,
                "core_logic": logic,
            }
        )

    if not themes:
        raise ValueError("未解析出任何题材，请检查输入格式是否为【题材名称】+ 标的列表。")
    return themes


def parse_and_validate_themes(
    raw_content: str,
    target_market: str,
    requested_format: str = "auto",
) -> tuple[str, list[dict[str, Any]], list[str]]:
    """Parse raw JSON or fixed-format text and validate every theme and stock item.

    Returns (detected_format, validated_themes, global_warnings).
    """
    cleaned = _strip_code_fence(raw_content)
    if not cleaned:
        raise ValueError("请先粘贴 AI 导出的 JSON 或固定格式文本。")

    detected = _detect_format(cleaned, requested_format)
    raw_themes = (
        _parse_json_themes(cleaned, target_market)
        if detected == "json"
        else _parse_text_themes(cleaned, target_market)
    )

    if not raw_themes:
        raise ValueError("导入内容中没有包含任何题材。")

    global_warnings: list[str] = []
    validated_themes: list[dict[str, Any]] = []
    seen_theme_names: set[str] = set()

    for raw_t in raw_themes:
        theme_name = raw_t["name"]
        theme_market = raw_t["market"]
        if theme_market != target_market:
            global_warnings.append(
                f"题材「{theme_name}」标注市场为 {theme_market}，已按当前导入市场 {target_market} 校验。"
            )
            theme_market = target_market

        if theme_name in seen_theme_names:
            global_warnings.append(f"输入中存在重复题材「{theme_name}」，将自动合并。")
            target_theme = next(t for t in validated_themes if t["name"] == theme_name)
        else:
            seen_theme_names.add(theme_name)
            target_theme = {
                "name": theme_name,
                "description": raw_t["description"],
                "market": theme_market,
                "stocks": [],
                "errors": [],
                "warnings": [],
            }
            validated_themes.append(target_theme)

        existing_in_payload = {s["symbol"] for s in target_theme["stocks"]}
        for raw_s in raw_t["stocks"]:
            if "_invalid_item" in raw_s:
                target_theme["errors"].append(
                    {"symbol": raw_s["_invalid_item"][:24], "reason": "标的项格式不正确"}
                )
                continue

            raw_sym = str(raw_s.get("symbol") or "").strip()
            if not raw_sym:
                target_theme["errors"].append({"symbol": "", "reason": "缺少股票代码 symbol"})
                continue

            try:
                norm = normalize_symbol(raw_sym, theme_market)
            except ValueError as exc:
                target_theme["errors"].append({"symbol": raw_sym, "reason": str(exc)})
                continue

            symbol = norm["symbol"]
            if symbol in existing_in_payload:
                target_theme["warnings"].append(f"输入内重复代码 {symbol}，已自动去重")
                continue
            existing_in_payload.add(symbol)

            stock_warnings: list[str] = []
            rel = _normalize_optional_enum(
                raw_s.get("relevance"), VALID_RELEVANCE, f"{symbol} 相关度", stock_warnings
            )
            char = _normalize_optional_enum(
                raw_s.get("character"), VALID_CHARACTER, f"{symbol} 股性", stock_warnings
            )
            rec = _normalize_optional_enum(
                raw_s.get("recognition"), VALID_RECOGNITION, f"{symbol} 辨识度", stock_warnings
            )
            target_theme["warnings"].extend(stock_warnings)

            name = _clean_text(raw_s.get("name"), 100) or symbol
            sub_theme = _clean_text(raw_s.get("sub_theme"), 60)
            core_logic = _clean_text(raw_s.get("core_logic"), 200)

            target_theme["stocks"].append(
                {
                    "symbol": symbol,
                    "name": name,
                    "market": theme_market,
                    "sub_theme": sub_theme,
                    "relevance": rel,
                    "character": char,
                    "recognition": rec,
                    "core_logic": core_logic,
                }
            )

    return detected, validated_themes, global_warnings
