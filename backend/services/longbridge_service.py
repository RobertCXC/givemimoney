"""Longbridge watchlist status check and sync service (reads credentials strictly from local env/.env)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pandas as pd

import livermore_sync


PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
THEME_DYNAMIC_REVIEW_GROUP = "【动态复盘】"


def get_longbridge_status() -> dict[str, Any]:
    """Return non-sensitive Longbridge SDK and credential configuration status."""
    sdk_installed = (
        livermore_sync.Config is not None
        and livermore_sync.QuoteContext is not None
        and livermore_sync.SecuritiesUpdateMode is not None
    )
    api_keys = (
        "LONGBRIDGE_APP_KEY",
        "LONGBRIDGE_APP_SECRET",
        "LONGBRIDGE_ACCESS_TOKEN",
    )
    has_api_env = all(bool(os.environ.get(k, "").strip()) for k in api_keys)
    has_oauth_env = bool(os.environ.get("LONGBRIDGE_OAUTH_CLIENT_ID", "").strip())
    has_dotenv = (PROJECT_ROOT / ".env").is_file()

    if has_api_env:
        auth_mode = "apikey"
        configured = True
    elif has_oauth_env:
        auth_mode = "oauth"
        configured = True
    else:
        auth_mode = "none"
        configured = False

    if not sdk_installed:
        msg = "未安装 longbridge Python SDK（可执行 pip install longbridge），当前仅支持 Dry-Run 预览。"
    elif not configured:
        msg = "未检测到长桥凭证环境变量，请在项目根目录 .env 中配置 LONGBRIDGE_APP_KEY / APP_SECRET / ACCESS_TOKEN。"
    else:
        msg = f"长桥 SDK 已就绪（认证模式：{auth_mode}），可执行真实同步。"

    return {
        "sdk_installed": sdk_installed,
        "configured": configured and sdk_installed,
        "auth_mode": auth_mode,
        "has_dotenv": has_dotenv,
        "message": msg,
    }


def _normalize_longbridge_df(results: list[dict[str, Any]]) -> pd.DataFrame:
    """Normalize arbitrary strategy / resonance result rows for livermore_sync.sync_to_longbridge."""
    df = pd.DataFrame(results)
    if df.empty:
        return df
    if "longbridge_symbol" not in df.columns and "symbol" in df.columns:
        df["longbridge_symbol"] = df["symbol"].astype(str).apply(
            lambda s: s if s.endswith(".US") else f"{s}.US"
        )
    if "rs_score" in df.columns:
        df["rs_score"] = pd.to_numeric(df["rs_score"], errors="coerce").fillna(0.0)
        if "pct_from_52w_high" not in df.columns:
            df["pct_from_52w_high"] = 0.0
        else:
            df["pct_from_52w_high"] = pd.to_numeric(
                df["pct_from_52w_high"], errors="coerce"
            ).fillna(0.0)
    if "dist_sma10_pct" not in df.columns:
        df["dist_sma10_pct"] = 0.0
    else:
        df["dist_sma10_pct"] = pd.to_numeric(df["dist_sma10_pct"], errors="coerce").fillna(0.0)
    for col in ("close", "change_pct", "relative_volume_10d", "stop_loss_7pct"):
        if col not in df.columns:
            df[col] = 0.0
        else:
            df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0.0)
    if "pattern_tag" not in df.columns:
        df["pattern_tag"] = ""
    else:
        df["pattern_tag"] = df["pattern_tag"].fillna("").astype(str)
    return df


def sync_run_to_longbridge(
    run_detail: dict[str, Any],
    group_name: str,
    top_n: int,
    dry_run: bool,
) -> dict[str, Any]:
    """Sync a US screening run's results to a Longbridge watchlist group."""
    if run_detail.get("market") != "us":
        raise ValueError("仅支持将美股选股结果同步至长桥自选分组。")

    results = run_detail.get("results") or []
    df = _normalize_longbridge_df(results)

    effective_top = top_n if top_n > 0 else None
    return livermore_sync.sync_to_longbridge(
        df=df,
        top_n=effective_top,
        group_name=group_name.strip(),
        dry_run=dry_run,
    )


def sync_batch_to_longbridge(
    batch_detail: dict[str, Any],
    min_hits: int,
    group_name: str,
    top_n: int,
    dry_run: bool,
) -> dict[str, Any]:
    """Sync a US batch's resonance/summary results (filtered by min_hits) to Longbridge."""
    if batch_detail.get("market") != "us":
        raise ValueError("仅支持将美股批量选股结果同步至长桥自选分组。")

    rows = [
        row
        for row in (batch_detail.get("resonance_results") or [])
        if int(row.get("match_count") or 0) >= min_hits
    ]
    df = _normalize_longbridge_df(rows)

    effective_top = top_n if top_n > 0 else None
    return livermore_sync.sync_to_longbridge(
        df=df,
        top_n=effective_top,
        group_name=group_name.strip(),
        dry_run=dry_run,
    )


def _is_fatal_longbridge_error(exc: Exception) -> bool:
    """Return True for auth/network/rate-limit errors where per-symbol retry makes no sense."""
    kind = getattr(exc, "kind", None)
    code = getattr(exc, "code", None)
    msg_lower = str(getattr(exc, "message", "") or exc).lower()
    if livermore_sync.ErrorKind is not None and kind == livermore_sync.ErrorKind.OAuth:
        return True
    if code in (401, 403, 429):
        return True
    if "missing environment variable" in msg_lower:
        return True
    if any(k in msg_lower for k in ("expired", "invalid token", "unauthorized", "rate limit", "too many", "timeout", "timed out", "connect", "network")):
        return True
    return False


def _clear_watchlist_group(
    ctx: Any,
    group_id: Any,
    existing_symbols: list[str],
) -> None:
    if existing_symbols:
        ctx.update_watchlist_group(
            id=group_id,
            securities=existing_symbols,
            mode=livermore_sync.SecuritiesUpdateMode.Remove,
        )


def _push_symbols_individually(
    ctx: Any,
    group_name: str,
    target_group: Any,
    symbols: list[str],
) -> tuple[list[str], list[dict[str, str]]]:
    """Fallback per-symbol push so valid US symbols succeed and bad codes are reported."""
    if target_group is not None:
        existing = [sec.symbol for sec in target_group.securities]
        _clear_watchlist_group(ctx, target_group.id, existing)
        group_id = target_group.id
    else:
        group_id = None

    succeeded: list[str] = []
    failed: list[dict[str, str]] = []

    for sym in symbols:
        try:
            if group_id is None:
                group_id = ctx.create_watchlist_group(name=group_name, securities=[sym])
            else:
                ctx.update_watchlist_group(
                    id=group_id,
                    securities=[sym],
                    mode=livermore_sync.SecuritiesUpdateMode.Add,
                )
            succeeded.append(sym)
        except livermore_sync.OpenApiException as exc:
            if _is_fatal_longbridge_error(exc):
                raise RuntimeError(livermore_sync.explain_longbridge_exception(exc)) from exc
            reason = str(getattr(exc, "message", "") or exc)
            failed.append({"symbol": sym, "reason": reason})

    return succeeded, failed


def push_theme_to_longbridge(
    theme: dict[str, Any],
    stocks: list[dict[str, Any]],
    group_name: str = THEME_DYNAMIC_REVIEW_GROUP,
) -> dict[str, Any]:
    """Directly overwrite Longbridge's 【动态复盘】 group with all US symbols in a theme."""
    if theme.get("market") != "US":
        raise ValueError("仅支持将美股主题推送到长桥自选分组。")

    symbols = list(
        dict.fromkeys(str(item["symbol"]).strip().upper() for item in stocks if item.get("symbol"))
    )
    config = livermore_sync.init_longbridge_config()

    try:
        ctx = livermore_sync.QuoteContext(config)
        groups = ctx.watchlist()
        target_group = next((g for g in groups if g.name == group_name), None)
        previous_count = len(target_group.securities) if target_group is not None else 0

        if not symbols:
            if target_group is not None and previous_count > 0:
                existing = [sec.symbol for sec in target_group.securities]
                _clear_watchlist_group(ctx, target_group.id, existing)
                return {
                    "group_name": group_name,
                    "action": "cleared",
                    "success_count": 0,
                    "failed_count": 0,
                    "previous_count": previous_count,
                    "succeeded_symbols": [],
                    "failed_symbols": [],
                    "message": f"当前主题暂无标的，已清空长桥「{group_name}」原有 {previous_count} 只标的。",
                }
            return {
                "group_name": group_name,
                "action": "noop",
                "success_count": 0,
                "failed_count": 0,
                "previous_count": previous_count,
                "succeeded_symbols": [],
                "failed_symbols": [],
                "message": f"当前主题暂无标的，长桥「{group_name}」分组未作变更。",
            }

        try:
            if target_group is None:
                ctx.create_watchlist_group(name=group_name, securities=symbols)
                action = "created"
                msg = f"已新建长桥「{group_name}」分组并写入 {len(symbols)} 只美股标的。"
            else:
                ctx.update_watchlist_group(
                    id=target_group.id,
                    securities=symbols,
                    mode=livermore_sync.SecuritiesUpdateMode.Replace,
                )
                action = "replaced"
                msg = (
                    f"已清空「{group_name}」原有 {previous_count} 只标的，"
                    f"并成功推送 {len(symbols)} 只美股标的。"
                )
            return {
                "group_name": group_name,
                "action": action,
                "success_count": len(symbols),
                "failed_count": 0,
                "previous_count": previous_count,
                "succeeded_symbols": symbols,
                "failed_symbols": [],
                "message": msg,
            }
        except livermore_sync.OpenApiException as exc:
            if _is_fatal_longbridge_error(exc):
                raise RuntimeError(livermore_sync.explain_longbridge_exception(exc)) from exc
            succeeded, failed = _push_symbols_individually(ctx, group_name, target_group, symbols)
            if succeeded and not failed:
                action = "created" if target_group is None else "replaced"
                msg = f"已成功推送 {len(succeeded)} 只美股标的至「{group_name}」。"
            elif succeeded:
                action = "partial"
                failed_codes = ", ".join(item["symbol"] for item in failed)
                msg = (
                    f"部分推送完成：成功 {len(succeeded)} 只，失败 {len(failed)} 只"
                    f"（{failed_codes}）。"
                )
            else:
                action = "failed"
                failed_codes = ", ".join(item["symbol"] for item in failed)
                msg = f"推送失败：全部 {len(failed)} 只标的未能写入长桥（{failed_codes}）。"
            return {
                "group_name": group_name,
                "action": action,
                "success_count": len(succeeded),
                "failed_count": len(failed),
                "previous_count": previous_count,
                "succeeded_symbols": succeeded,
                "failed_symbols": failed,
                "message": msg,
            }
    except livermore_sync.OpenApiException as exc:
        raise RuntimeError(livermore_sync.explain_longbridge_exception(exc)) from exc
    except RuntimeError:
        raise
    except Exception as exc:
        raise RuntimeError(f"[长桥同步异常] 发生未预期错误：{exc}") from exc
