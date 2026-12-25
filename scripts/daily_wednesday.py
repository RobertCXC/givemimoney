"""GitHub Actions / CLI entrypoint to generate static '周三见' reports for GitHub Pages."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import ashare_screener  # noqa: E402
from backend.services.wednesday_service import execute_wednesday_screening  # noqa: E402
from scripts.daily_screener import (  # noqa: E402
    _check_ashare_trading_day,
    _write_github_output,
    export_kline_snapshots,
)


def _write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _update_wednesday_manifest(wed_dir: Path) -> list[dict[str, object]]:
    entries: list[dict[str, object]] = []
    for f in sorted(wed_dir.glob("*.json"), reverse=True):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        stats = data.get("stats") or {}
        entries.append(
            {
                "week_monday": data.get("week_monday") or f.stem,
                "mon_date": data.get("mon_date") or f.stem,
                "tue_date": data.get("tue_date") or "",
                "wed_date": data.get("wed_date") or "",
                "overlap_count": int(stats.get("overlap_count") or len(data.get("overlap_pool") or [])),
                "tuesday_count": int(stats.get("tuesday_pool_count") or len(data.get("tuesday_pool") or [])),
                "wednesday_count": int(stats.get("wednesday_pool_count") or len(data.get("wednesday_pool") or [])),
                "monday_top_count": int(stats.get("monday_top_count") or 1000),
                "monday_pool_count": int(stats.get("monday_pool_count") or stats.get("monday_top_count") or 1000),
                "created_at": data.get("created_at") or "",
            }
        )
    entries.sort(key=lambda e: str(e.get("week_monday") or ""), reverse=True)
    return entries


def _append_step_summary(detail: dict[str, object]) -> None:
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not summary_path:
        return
    stats = detail.get("stats") or {}
    overlap = detail.get("overlap_pool") or []
    monday_top = stats.get("monday_top_count", 0)
    monday_pool = stats.get("monday_pool_count", monday_top)
    lines = [
        f"## 周三见 A 股筛选结果（{detail['mon_date']} ~ {detail['wed_date']}）",
        "",
        f"- **数据源**：{detail.get('data_source') or '-'} | **耗时**：{detail.get('duration_sec')}s",
        f"- **全 A 有效池**：{stats.get('universe_count', 0)} 只 → **周一成交额 Top {monday_top}** → **周一池（最高价 > 前交易日）**：{monday_pool} 只 → **最终入选**：**{len(overlap)} 只**",
        "",
    ]
    if overlap:
        lines.extend(
            [
                "| 代码 | 名称 | 板块 | 周一额排 | 周三收盘 | 周二/周一 | 周三/周一 |",
                "| :--- | :--- | :--- | :---: | :---: | :---: | :---: |",
            ]
        )
        for row in overlap[:30]:
            rank_val = row.get("mon_amount_rank") or row.get("mon_vol_rank") or "-"
            lines.append(
                f"| `{row['code']}` | {row['name']} | {row['board']} | #{rank_val} "
                f"| {row['close']} | {row['tue_vs_mon_ratio']}x | {row['wed_vs_mon_ratio']}x |"
            )
    with open(summary_path, "a", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="生成「周三见」静态日报数据")
    parser.add_argument("--data-dir", required=True, help="静态站点 data 目录路径")
    parser.add_argument("--workers", type=int, default=24, help="并发线程数")
    parser.add_argument("--week-monday", default="", help="指定基准周一日期 YYYY-MM-DD（留空取最新完整周）")
    parser.add_argument("--use-proxy", action="store_true", help="是否使用系统代理")
    parser.add_argument("--skip-holiday-check", action="store_true", help="跳过 A 股开市检测")
    parser.add_argument("--skip-kline-export", action="store_true", help="跳过个股 K 线缓存导出")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    ashare_screener.configure_network(use_proxy=args.use_proxy)

    if not args.skip_holiday_check:
        is_open, reason = _check_ashare_trading_day(use_proxy=args.use_proxy)
        if not is_open:
            print(f"[周三见] 今日非 A 股交易日（{reason}），跳过运行。")
            _write_github_output("updated", "false")
            return 0

    def _emit(stage: str, progress: float, done: int, total: int, kept: int, log: str | None) -> None:
        if log:
            print(f"[{stage}] ({progress:.1f}%) {log}")

    result = execute_wednesday_screening(
        use_proxy=args.use_proxy,
        workers=args.workers,
        week_monday=args.week_monday.strip() or None,
        emit=_emit,
    )

    now_iso = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    detail = {
        "id": int(result["week_monday"].replace("-", "")),
        "created_at": now_iso,
        **result,
    }

    data_dir = Path(args.data_dir)
    wed_dir = data_dir / "wednesday"
    week_monday = str(detail["week_monday"])
    _write_json(wed_dir / f"{week_monday}.json", detail)

    manifest = _update_wednesday_manifest(wed_dir)
    _write_json(data_dir / "wednesday_manifest.json", manifest)

    if not args.skip_kline_export:
        overlap_rows = detail.get("overlap_pool") or []
        if overlap_rows:
            export_kline_snapshots(
                market="ashare",
                data_dir=data_dir,
                batch={
                    "trade_date": detail["wed_date"],
                    "resonance_results": overlap_rows,
                },
                workers=min(12, args.workers),
                use_proxy=args.use_proxy,
            )

    _append_step_summary(detail)
    _write_github_output("updated", "true")
    _write_github_output("week_monday", week_monday)
    print(f"[周三见] 已写入 {wed_dir / f'{week_monday}.json'}，重合 {len(detail['overlap_pool'])} 只。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
