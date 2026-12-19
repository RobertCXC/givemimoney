export type MarketType = 'ashare' | 'us';
export type StrategyType = 'stage2' | 'livermore';
export type ColorScheme = 'cn' | 'us'; // cn = 红涨绿跌, us = 绿涨红跌

export interface AShareRunParams {
  strategy: StrategyType;
  min_mcap: number;
  min_avg_amount: number;
  min_price: number;
  align_days: number;
  include_gem: boolean;
  include_star: boolean;
  scan_limit: number;
  workers: number;
  top: number;
  use_proxy: boolean;
}

export interface USRunParams {
  strategy: StrategyType;
  top: number;
  align_days: number;
  use_yfinance: boolean;
}

export interface FunnelStep {
  name: string;
  count: number;
  dropped: number;
  note: string;
}

export interface PatternCount {
  tag: string;
  count: number;
}

export interface RunSummary {
  id: number;
  market: MarketType;
  strategy: StrategyType;
  status: string;
  params: Record<string, unknown>;
  data_source: string | null;
  result_count: number;
  duration_sec: number;
  error_message: string | null;
  created_at: string;
}

export interface StockRow {
  code?: string;
  symbol?: string;
  longbridge_symbol?: string;
  name: string;
  board?: string;
  exchange?: string;
  trade_date?: string;
  close: number;
  change_pct: number;
  rs_score?: number | null;
  perf_3m_pct?: number | null;
  perf_6m_pct?: number | null;
  perf_1y_pct?: number | null;
  pct_from_52w_high?: number | null;
  pct_above_52w_low?: number | null;
  relative_volume_10d?: number | null;
  turnover_pct?: number | null;
  amount_20d_avg_yi?: number | null;
  market_cap_yi?: number | null;
  market_cap_b?: number | null;
  SMA10?: number | null;
  SMA50?: number | null;
  SMA150?: number | null;
  SMA200?: number | null;
  aligned_days?: number | null;
  dist_ma5_pct?: number | null;
  dist_sma10_pct?: number | null;
  sma200_1m_chg_pct?: number | null;
  vol_contraction_ratio?: number | null;
  vol_5_30_ratio?: number | null;
  pattern_tag: string;
  stop_loss_7pct: number;
  [key: string]: unknown;
}

export interface RunDetail extends RunSummary {
  stats: Record<string, unknown>;
  funnel_steps: FunnelStep[];
  pattern_counts: PatternCount[];
  results: StockRow[];
}

export interface TaskStatus {
  task_id: string;
  market: MarketType;
  strategy: StrategyType;
  status: 'running' | 'completed' | 'failed' | 'cancelled';
  stage: string;
  progress: number;
  done: number;
  total: number;
  kept: number;
  elapsed_sec: number;
  run_id: number | null;
  error: string | null;
  logs: string[];
}

export interface CandlePoint {
  time: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

export interface MaPoint {
  time: string;
  value: number;
}

export interface KlineResponse {
  market: MarketType;
  symbol: string;
  source: string;
  candles: CandlePoint[];
  ma: Record<string, MaPoint[]>;
  latest_close: number | null;
  stop_loss_7pct: number | null;
}

export interface LongbridgeStatus {
  sdk_installed: boolean;
  configured: boolean;
  auth_mode: string;
  has_dotenv: boolean;
  message: string;
}

export interface LongbridgeSyncResponse {
  group_name: string;
  dry_run: boolean;
  action: string;
  count: number;
  previous_count: number | null;
  symbols: string[];
  message: string;
}

export const DEFAULT_ASHARE_PARAMS: AShareRunParams = {
  strategy: 'stage2',
  min_mcap: 50,
  min_avg_amount: 1.0,
  min_price: 5.0,
  align_days: 7,
  include_gem: true,
  include_star: true,
  scan_limit: 800,
  workers: 4,
  top: 0,
  use_proxy: false,
};

export const DEFAULT_US_PARAMS: USRunParams = {
  strategy: 'stage2',
  top: 30,
  align_days: 7,
  use_yfinance: true,
};

export type ThemeMarketType = 'CN' | 'US';
export type RelevanceType = '核心正宗' | '产业链受益' | '纯情绪蹭概念';
export type CharacterType = '连板妖股' | '趋势中军' | '20cm弹性' | '跟风老庄';
export type RecognitionType = '老龙头' | '核心前排' | '补涨小弟';

export const RELEVANCE_OPTIONS: RelevanceType[] = [
  '核心正宗',
  '产业链受益',
  '纯情绪蹭概念',
];

export const CHARACTER_OPTIONS: CharacterType[] = [
  '连板妖股',
  '趋势中军',
  '20cm弹性',
  '跟风老庄',
];

export const RECOGNITION_OPTIONS: RecognitionType[] = [
  '老龙头',
  '核心前排',
  '补涨小弟',
];

export interface StockLookupResponse {
  symbol: string;
  name: string;
  market: ThemeMarketType;
  source: string;
  eastmoney_url: string | null;
}

export interface Theme {
  id: number;
  name: string;
  market: ThemeMarketType;
  description: string;
  is_archived: boolean;
  stock_count: number;
  created_at: string;
  updated_at: string;
}

export interface ThemeRefItem {
  id: number;
  name: string;
}

export interface ThemeStockItem {
  id: number;
  theme_id: number;
  symbol: string;
  name: string;
  market: ThemeMarketType;
  sub_theme: string;
  relevance: RelevanceType | null;
  character: CharacterType | null;
  recognition: RecognitionType | null;
  core_logic: string;
  updated_at: string;
  eastmoney_url: string | null;
  other_themes: ThemeRefItem[];
}

export interface ThemeStockBatchItem {
  symbol: string;
  name: string;
  sub_theme?: string;
  relevance?: RelevanceType | null;
  character?: CharacterType | null;
  recognition?: RecognitionType | null;
  core_logic?: string;
}

export interface ThemeStockBatchCreateResponse {
  added_count: number;
  skipped_count: number;
  added_items: ThemeStockItem[];
  skipped_symbols: string[];
}

export interface LongbridgeFailedSymbol {
  symbol: string;
  reason: string;
}

export interface ThemePushLongbridgeResponse {
  group_name: string;
  action: string;
  success_count: number;
  failed_count: number;
  previous_count: number;
  succeeded_symbols: string[];
  failed_symbols: LongbridgeFailedSymbol[];
  message: string;
}

export type ThemeImportFormat = 'auto' | 'json' | 'text';
export type ThemeImportDuplicatePolicy = 'skip' | 'update';

export interface ThemeImportStockError {
  symbol: string;
  reason: string;
}

export interface ThemeImportStockReport {
  symbol: string;
  name: string;
  status: 'add' | 'update' | 'skip';
  sub_theme: string;
  relevance: RelevanceType | null;
  character: CharacterType | null;
  recognition: RecognitionType | null;
  core_logic: string;
}

export interface ThemeImportThemeReport {
  theme_id: number | null;
  name: string;
  description: string;
  action: 'create' | 'merge';
  added_count: number;
  updated_count: number;
  skipped_count: number;
  error_count: number;
  stocks: ThemeImportStockReport[];
  errors: ThemeImportStockError[];
  warnings: string[];
}

export interface ThemeImportResponse {
  detected_format: 'json' | 'text';
  dry_run: boolean;
  market: ThemeMarketType;
  on_duplicate: ThemeImportDuplicatePolicy;
  created_themes: number;
  merged_themes: number;
  added_stocks: number;
  updated_stocks: number;
  skipped_stocks: number;
  error_count: number;
  last_theme_id: number | null;
  warnings: string[];
  themes: ThemeImportThemeReport[];
}
