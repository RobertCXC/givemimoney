/**
 * Shared crisp Apple/Notion light-mode palette tokens for UI & chart libraries.
 * Primary accent is restrained charcoal #18181B; color is reserved for price moves
 * and compact status pills.
 */
export const UI_TOKENS = {
  fontSans:
    '"Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif',
  fontMono:
    '"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", monospace',

  canvas: '#F5F6F8',
  surface: '#FFFFFF',
  subtle: '#F4F4F5',
  hairline: '#E4E4E7',
  control: '#D4D4D8',

  ink: '#18181B',
  inkSecondary: '#52525B',
  inkMuted: '#71717A',

  brand: '#18181B',
  brandHover: '#27272A',
  brandMid: '#52525B',
  brandLight: '#A1A1AA',
  brandTint: '#F4F4F5',

  crimson: '#DC2626',
  emerald: '#059669',
  ochre: '#B45309',
} as const;

/**
 * Restrained chart colors for pattern distribution (used only when 2+ tags exist).
 */
export const PATTERN_CHART_COLORS: Record<string, string> = {
  第二阶段多头: '#10B981',
  回踩10日线: '#52525B',
  放量突破: '#F59E0B',
  涨停突破: '#EF4444',
  '缩量整理(VCP潜力)': '#71717A',
  VCP放量突破: '#D97706',
  VCP临界潜伏: '#059669',
  VCP缩量收敛: '#0284C7',
  均线粘合口袋支点: '#7C3AED',
  回踩均线口袋支点: '#2563EB',
  平台内部口袋支点: '#475569',
  涨停后N字回踩: '#DC2626',
  N字反包启动: '#EA580C',
  缩量回踩低吸: '#0D9488',
  EP放量跳空: '#E11D48',
  EP缺口不补HTF: '#B45309',
  高位紧绷旗形: '#6D28D9',
  周线放量破大底: '#047857',
  周线突破回踩确认: '#0369A1',
  周线大箱体临破: '#52525B',
};

/**
 * Compact low-saturation status pills for pattern tags.
 */
export const PATTERN_BADGE_CLASSES: Record<string, string> = {
  第二阶段多头: 'bg-[#ECFDF5] text-[#047857]',
  回踩10日线: 'bg-[#F4F4F5] text-[#27272A]',
  放量突破: 'bg-[#FFFBEB] text-[#B45309]',
  涨停突破: 'bg-[#FEF2F2] text-[#B91C1C]',
  '缩量整理(VCP潜力)': 'bg-[#F1F5F9] text-[#475569]',
  VCP放量突破: 'bg-[#FFFBEB] text-[#B45309]',
  VCP临界潜伏: 'bg-[#ECFDF5] text-[#047857]',
  VCP缩量收敛: 'bg-[#F0F9FF] text-[#0369A1]',
  均线粘合口袋支点: 'bg-[#F5F3FF] text-[#6D28D9]',
  回踩均线口袋支点: 'bg-[#EFF6FF] text-[#1D4ED8]',
  平台内部口袋支点: 'bg-[#F1F5F9] text-[#334155]',
  涨停后N字回踩: 'bg-[#FEF2F2] text-[#B91C1C]',
  N字反包启动: 'bg-[#FFF7ED] text-[#C2410C]',
  缩量回踩低吸: 'bg-[#F0FDFA] text-[#0F766E]',
  EP放量跳空: 'bg-[#FFF1F2] text-[#BE123C]',
  EP缺口不补HTF: 'bg-[#FFFBEB] text-[#B45309]',
  高位紧绷旗形: 'bg-[#F5F3FF] text-[#6D28D9]',
  周线放量破大底: 'bg-[#ECFDF5] text-[#047857]',
  周线突破回踩确认: 'bg-[#F0F9FF] text-[#0369A1]',
  周线大箱体临破: 'bg-[#F4F4F5] text-[#27272A]',
};

/**
 * Distinct moving average line colors tuned for a pure white #FFFFFF K-line chart.
 */
export const KLINE_MA_CONFIG: {
  key: string;
  label: string;
  color: string;
  defaultOn: boolean;
}[] = [
  { key: 'ma5', label: 'MA5', color: '#18181B', defaultOn: true },
  { key: 'ma10', label: 'MA10', color: '#D97706', defaultOn: true },
  { key: 'ma20', label: 'MA20', color: '#E11D48', defaultOn: true },
  { key: 'ma30', label: 'MA30', color: '#0284C7', defaultOn: false },
  { key: 'ma50', label: 'MA50', color: '#7C3AED', defaultOn: true },
  { key: 'ma150', label: 'MA150', color: '#059669', defaultOn: true },
  { key: 'ma200', label: 'MA200', color: '#52525B', defaultOn: true },
];

export const WEEKLY_KLINE_MA_CONFIG: {
  key: string;
  label: string;
  color: string;
  defaultOn: boolean;
}[] = [
  { key: 'ma5', label: 'WMA5', color: '#18181B', defaultOn: false },
  { key: 'ma10', label: 'WMA10', color: '#D97706', defaultOn: true },
  { key: 'ma20', label: 'WMA20', color: '#E11D48', defaultOn: false },
  { key: 'ma30', label: 'WMA30', color: '#059669', defaultOn: true },
  { key: 'ma40', label: 'WMA40', color: '#7C3AED', defaultOn: true },
  { key: 'ma50', label: 'WMA50', color: '#52525B', defaultOn: false },
];
