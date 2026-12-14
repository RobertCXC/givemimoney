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
