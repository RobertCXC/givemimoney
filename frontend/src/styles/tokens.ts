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
