"""Longbridge watchlist status check and sync service (reads credentials strictly from local env/.env)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pandas as pd

import livermore_sync


PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent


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
    df = pd.DataFrame(results)
    if not df.empty and "longbridge_symbol" not in df.columns and "symbol" in df.columns:
        df["longbridge_symbol"] = df["symbol"].astype(str).apply(
            lambda s: s if s.endswith(".US") else f"{s}.US"
        )

    effective_top = top_n if top_n > 0 else None
    return livermore_sync.sync_to_longbridge(
        df=df,
        top_n=effective_top,
        group_name=group_name.strip(),
        dry_run=dry_run,
    )
