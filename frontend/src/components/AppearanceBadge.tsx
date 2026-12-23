import React from 'react';
import type { AppearanceStats } from '../types/screener';

interface AppearanceBadgeProps {
  stats?: AppearanceStats | null;
  onClick?: () => void;
  showSubLabel?: boolean;
}

export function getAppearanceBadgeTone(days: number): string {
  if (days >= 5) {
    return 'bg-[#FFFBEB] text-[#B45309] ring-1 ring-[#FDE68A] font-semibold';
  }
  if (days >= 3) {
    return 'bg-[#ECFDF5] text-[#047857] font-semibold';
  }
  if (days === 2) {
    return 'bg-[#F0F9FF] text-[#0369A1] font-medium';
  }
  if (days === 1) {
    return 'bg-subtle text-ink-secondary font-medium';
  }
  return 'bg-transparent text-ink-muted';
}

export const AppearanceBadge: React.FC<AppearanceBadgeProps> = ({
  stats,
  onClick,
  showSubLabel = true,
}) => {
  if (!stats) {
    return <span className="text-ink-muted font-mono">—</span>;
  }

  const {
    days_30d: days,
    observed_days_30d: observedDays,
    strategy_hits_30d: stratHits,
    distinct_strategies_30d: distinctStrats,
    streak_days: streak,
    first_seen: firstSeen,
    last_seen: lastSeen,
    window_start: windowStart,
    window_end: windowEnd,
  } = stats;

  const tooltipLines = [
    `统计窗口：${windowStart} ~ ${windowEnd}（共 ${observedDays} 个选股日）`,
    days > 0
      ? `去重上榜 ${days} 天 · 覆盖 ${distinctStrats} 个策略 · 累计 ${stratHits} 策略次`
      : '近 30 天内未出现在选股结果中',
    streak >= 2 ? `连续上榜：${streak} 天` : null,
    firstSeen && lastSeen
      ? firstSeen === lastSeen
        ? `上榜日期：${firstSeen}`
        : `首次：${firstSeen} · 最近：${lastSeen}`
      : null,
    '口径：按交易日去重，同日多策略/重跑计 1 天',
    onClick ? '点击查看近 30 天详细上榜记录' : null,
  ]
    .filter(Boolean)
    .join('\n');

  if (days <= 0) {
    return (
      <span
        className="inline-flex items-center justify-end text-xs font-mono text-ink-muted whitespace-nowrap"
        title={tooltipLines}
      >
        —
      </span>
    );
  }

  const primaryLabel = observedDays > 0 ? `${days}/${observedDays}天` : `${days}天`;
  const subLabel =
    days === 1
      ? '首次'
      : streak >= 2
        ? `连${streak}天·${distinctStrats}策略`
        : `${stratHits}次·${distinctStrats}策略`;
  const tone = getAppearanceBadgeTone(days);

  const inner = (
    <span className="inline-flex flex-col items-end gap-0.5 leading-tight">
      <span
        className={`inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-mono tabular-nums whitespace-nowrap transition-opacity ${tone}`}
      >
        {primaryLabel}
      </span>
      {showSubLabel && (
        <span className="text-[10px] font-mono tabular-nums text-ink-muted whitespace-nowrap">
          {subLabel}
        </span>
      )}
    </span>
  );

  if (!onClick) {
    return (
      <span className="inline-flex justify-end" title={tooltipLines}>
        {inner}
      </span>
    );
  }

  return (
    <button
      type="button"
      onClick={(e) => {
        e.stopPropagation();
        onClick();
      }}
      title={tooltipLines}
      className="inline-flex justify-end rounded-lg px-1 py-0.5 -mx-1 -my-0.5 hover:bg-subtle/80 transition-colors cursor-pointer"
    >
      {inner}
    </button>
  );
};
