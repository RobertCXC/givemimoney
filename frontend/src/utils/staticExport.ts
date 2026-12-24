import type {
  AppearanceDayEntry,
  AppearanceRunEntry,
  BatchDetail,
  BatchSummary,
  CandlePoint,
  KlineIntervalType,
  KlineResponse,
  MaPoint,
  MarketType,
  ResonanceStockRow,
  RunDetail,
  StockAppearanceHistoryResponse,
  StockRow,
} from '../types/screener';

export interface StaticManifest {
  updated_at: string;
  ashare: StaticBatchSummary[];
  us: StaticBatchSummary[];
}

export interface StaticBatchSummary extends BatchSummary {
  trade_date: string;
  session: 'post_close' | 'intraday' | string;
  file: string;
}

export interface StaticBatchDetail extends BatchDetail {
  trade_date: string;
  session: 'post_close' | 'intraday' | string;
  generated_at?: string;
}

export interface StaticAppearanceEntry {
  date: string;
  run_id: number;
  batch_id: number;
  strategy: string;
  pattern_tag: string;
  close: number | null;
  change_pct: number | null;
  rs_score: number | null;
  created_at: string;
}

export interface StaticAppearancesIndex {
  market: MarketType;
  updated_at: string;
  window_days: number;
  history_days: number;
  observed_dates: string[];
  history_by_symbol: Record<string, StaticAppearanceEntry[]>;
}

export interface StaticKlineFile {
  m: MarketType;
  s: string;
  src: string;
  d: string;
  bars: [string, number, number, number, number, number][];
}

const DAILY_MA_WINDOWS = [5, 10, 20, 30, 50, 150, 200];
const WEEKLY_MA_WINDOWS = [5, 10, 20, 30, 40, 50];

function getWeekEndingFridayKey(isoDate: string): string {
  const parts = isoDate.slice(0, 10).split('-').map(Number);
  if (parts.length !== 3 || parts.some((n) => Number.isNaN(n))) return isoDate;
  const d = new Date(Date.UTC(parts[0], parts[1] - 1, parts[2]));
  const day = d.getUTCDay(); // 0=Sun, 1=Mon, ..., 5=Fri, 6=Sat
  const deltaToFriday = day <= 5 ? 5 - day : 6;
  d.setUTCDate(d.getUTCDate() + deltaToFriday);
  return d.toISOString().slice(0, 10);
}

export function resampleCandlesToWeekly(candles: CandlePoint[]): CandlePoint[] {
  const buckets = new Map<string, CandlePoint>();
  for (const bar of candles) {
    const weekKey = getWeekEndingFridayKey(bar.time);
    const prev = buckets.get(weekKey);
    if (!prev) {
      buckets.set(weekKey, { ...bar });
    } else {
      prev.high = Math.max(prev.high, bar.high);
      prev.low = Math.min(prev.low, bar.low);
      prev.close = bar.close;
      prev.volume += bar.volume;
      if (bar.time >= prev.time) {
        prev.time = bar.time;
      }
    }
  }
  return Array.from(buckets.values()).sort((a, b) => a.time.localeCompare(b.time));
}

function roundTo(val: number, decimals: number): number {
  const factor = 10 ** decimals;
  return Math.round(val * factor) / factor;
}

export function buildKlineResponseFromStatic(
  payload: StaticKlineFile,
  interval: KlineIntervalType,
): KlineResponse {
  const seen = new Map<string, CandlePoint>();
  for (const tuple of payload.bars || []) {
    if (!Array.isArray(tuple) || tuple.length < 6) continue;
    const [rawTime, open, high, low, close, volume] = tuple;
    const time = String(rawTime || '').slice(0, 10);
    if (!time) continue;
    seen.set(time, {
      time,
      open: Number(open),
      high: Number(high),
      low: Number(low),
      close: Number(close),
      volume: Number(volume),
    });
  }
  const daily = Array.from(seen.values()).sort((a, b) => a.time.localeCompare(b.time));
  const candles = interval === 'weekly' ? resampleCandlesToWeekly(daily) : daily;
  const windows = interval === 'weekly' ? WEEKLY_MA_WINDOWS : DAILY_MA_WINDOWS;

  const ma: Record<string, MaPoint[]> = {};
  for (const w of windows) {
    const pts: MaPoint[] = [];
    let runningSum = 0;
    for (let i = 0; i < candles.length; i += 1) {
      runningSum += candles[i].close;
      if (i >= w) {
        runningSum -= candles[i - w].close;
      }
      if (i >= w - 1) {
        pts.push({
          time: candles[i].time,
          value: roundTo(runningSum / w, 3),
        });
      }
    }
    ma[`ma${w}`] = pts;
  }

  const latestClose =
    candles.length > 0 ? roundTo(candles[candles.length - 1].close, 2) : null;
  const stopLoss = latestClose !== null ? roundTo(latestClose * 0.93, 2) : null;
  const baseSource = payload.src || '静态快照';
  const source =
    interval === 'weekly'
      ? baseSource.includes(')')
        ? baseSource.replace(')', '·周线)')
        : `${baseSource}(周线)`
      : baseSource;

  return {
    market: payload.m,
    symbol: payload.s,
    interval,
    source,
    candles,
    ma,
    latest_close: latestClose,
    stop_loss_7pct: stopLoss,
  };
}

const ASHARE_CSV_COLUMNS = [
  'code',
  'name',
  'board',
  'trade_date',
  'close',
  'change_pct',
  'rs_score',
  'setup_score',
  'chart_quality_score',
  'aligned_days',
  'relative_volume_10d',
  'dist_sma10_pct',
  'pct_from_52w_high',
  'market_cap_yi',
  'pattern_tag',
  'stop_loss_struct',
  'stop_loss_7pct',
];

const US_CSV_COLUMNS = [
  'symbol',
  'name',
  'exchange',
  'trade_date',
  'close',
  'change_pct',
  'rs_score',
  'setup_score',
  'chart_quality_score',
  'aligned_days',
  'relative_volume_10d',
  'dist_sma10_pct',
  'pct_from_52w_high',
  'market_cap_b',
  'pattern_tag',
  'stop_loss_struct',
  'stop_loss_7pct',
];

function csvCell(val: unknown): string {
  if (val === null || val === undefined) return '';
  const text = Array.isArray(val) ? val.join(' / ') : String(val);
  if (/[",\n\r]/.test(text)) {
    return `"${text.replace(/"/g, '""')}"`;
  }
  return text;
}

function triggerDownload(filename: string, content: string, mimeType: string): void {
  const blob = new Blob([content], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function dateStampFromDetail(detail: { trade_date?: string; created_at: string }): string {
  return (detail.trade_date || detail.created_at || '').slice(0, 10) || 'latest';
}

export function downloadRunCsv(run: RunDetail, dateStamp?: string): void {
  const baseCols = run.market === 'ashare' ? ASHARE_CSV_COLUMNS : US_CSV_COLUMNS;
  const cols = [...baseCols, 'days_30d', 'streak_days'];
  const header = cols.join(',');
  const lines = run.results.map((row) =>
    cols
      .map((col) => {
        if (col === 'days_30d') return csvCell(row.appearance_30d?.days_30d ?? 0);
        if (col === 'streak_days') return csvCell(row.appearance_30d?.streak_days ?? 0);
        return csvCell(row[col]);
      })
      .join(','),
  );
  const stamp = dateStamp || run.created_at.slice(0, 10);
  triggerDownload(
    `${run.market}_${run.strategy}_${stamp}.csv`,
    `\uFEFF${[header, ...lines].join('\r\n')}\r\n`,
    'text/csv;charset=utf-8;',
  );
}

export function downloadRunCodes(run: RunDetail, dateStamp?: string): void {
  const codes = run.results
    .map((r) => String(r.code || r.symbol || '').trim())
    .filter(Boolean);
  const stamp = dateStamp || run.created_at.slice(0, 10);
  triggerDownload(
    `${run.market}_${run.strategy}_${stamp}_codes.txt`,
    `${codes.join('\n')}${codes.length ? '\n' : ''}`,
    'text/plain;charset=utf-8;',
  );
}

export function downloadBatchCsv(
  batch: BatchDetail & { trade_date?: string },
  minHits: number,
): void {
  const baseCols = batch.market === 'ashare' ? ASHARE_CSV_COLUMNS : US_CSV_COLUMNS;
  const cols = [
    baseCols[0],
    baseCols[1],
    baseCols[2],
    'match_count',
    'matched_strategy_names',
    'days_30d',
    'streak_days',
    ...baseCols.slice(3),
  ];
  const rows: ResonanceStockRow[] = batch.resonance_results.filter(
    (r) => r.match_count >= minHits,
  );
  const header = cols.join(',');
  const lines = rows.map((row) =>
    cols
      .map((col) => {
        if (col === 'days_30d') return csvCell(row.appearance_30d?.days_30d ?? 0);
        if (col === 'streak_days') return csvCell(row.appearance_30d?.streak_days ?? 0);
        return csvCell(row[col]);
      })
      .join(','),
  );
  const stamp = dateStampFromDetail(batch);
  const suffix = minHits > 1 ? `_min${minHits}` : '';
  triggerDownload(
    `${batch.market}_resonance_${stamp}${suffix}.csv`,
    `\uFEFF${[header, ...lines].join('\r\n')}\r\n`,
    'text/csv;charset=utf-8;',
  );
}

export function downloadBatchCodes(
  batch: BatchDetail & { trade_date?: string },
  minHits: number,
): void {
  const codes = batch.resonance_results
    .filter((r) => r.match_count >= minHits)
    .map((r) => String(r.code || r.symbol || '').trim())
    .filter(Boolean);
  const stamp = dateStampFromDetail(batch);
  const suffix = minHits > 1 ? `_min${minHits}` : '';
  triggerDownload(
    `${batch.market}_resonance_${stamp}${suffix}_codes.txt`,
    `${codes.join('\n')}${codes.length ? '\n' : ''}`,
    'text/plain;charset=utf-8;',
  );
}

export function normalizeSymbolForMarket(raw: string, market: MarketType): string {
  const clean = raw.trim().toUpperCase();
  if (!clean) return '';
  if (market === 'ashare') {
    const code = clean.includes('.') ? clean.split('.')[0] : clean;
    return /^\d{6}$/.test(code) ? code : clean;
  }
  return clean.replace(/\.US$/, '');
}

export function buildExternalKlineUrl(market: MarketType, stock: StockRow): string {
  const raw = String(stock.code || stock.symbol || '').trim();
  if (market === 'ashare') {
    const code = raw.split('.')[0].trim();
    const prefix = code.startsWith('6') || code.startsWith('9') ? 'sh' : 'sz';
    return `https://quote.eastmoney.com/${prefix}${code}.html`;
  }
  const ticker = raw.replace(/\.US$/i, '').toUpperCase();
  const exchange = String(stock.exchange || '').toUpperCase();
  if (exchange === 'NASDAQ' || exchange === 'NYSE' || exchange === 'AMEX') {
    return `https://www.tradingview.com/chart/?symbol=${encodeURIComponent(`${exchange}:${ticker}`)}`;
  }
  return `https://www.tradingview.com/symbols/${encodeURIComponent(ticker)}/`;
}

function shiftIsoDate(iso: string, deltaDays: number): string {
  const d = new Date(`${iso}T00:00:00Z`);
  if (Number.isNaN(d.getTime())) return iso;
  d.setUTCDate(d.getUTCDate() + deltaDays);
  return d.toISOString().slice(0, 10);
}

export function computeStaticAppearanceHistory(
  index: StaticAppearancesIndex | null,
  market: MarketType,
  rawSymbol: string,
  asOf?: string,
  windowDays = 30,
): StockAppearanceHistoryResponse {
  const symbol = normalizeSymbolForMarket(rawSymbol, market);
  const allObserved = (index?.observed_dates || []).slice().sort();
  const anchorRaw = (asOf || '').slice(0, 10);
  const endDate =
    /^\d{4}-\d{2}-\d{2}$/.test(anchorRaw)
      ? anchorRaw
      : allObserved[allObserved.length - 1] || new Date().toISOString().slice(0, 10);
  const startDate = shiftIsoDate(endDate, -(windowDays - 1));

  const observedDates = allObserved.filter((d) => d >= startDate && d <= endDate);
  const rawEntries = index?.history_by_symbol[symbol] || [];
  const entries = rawEntries.filter((e) => e.date >= startDate && e.date <= endDate);

  const daySet = new Set<string>();
  const stratSet = new Set<string>();
  const stratDaySet = new Set<string>();
  const grouped = new Map<string, AppearanceRunEntry[]>();

  for (const e of entries) {
    daySet.add(e.date);
    stratSet.add(e.strategy);
    stratDaySet.add(`${e.date}::${e.strategy}`);
    const list = grouped.get(e.date) || [];
    list.push({
      date: e.date,
      run_id: e.run_id,
      batch_id: e.batch_id,
      strategy: e.strategy,
      pattern_tag: e.pattern_tag,
      close: e.close,
      change_pct: e.change_pct,
      rs_score: e.rs_score,
      created_at: e.created_at,
    });
    grouped.set(e.date, list);
  }

  const sortedDays = Array.from(daySet).sort();
  let streak = 0;
  for (let i = observedDates.length - 1; i >= 0; i -= 1) {
    if (daySet.has(observedDates[i])) {
      streak += 1;
    } else {
      break;
    }
  }

  const dailyHistory: AppearanceDayEntry[] = Array.from(grouped.keys())
    .sort((a, b) => b.localeCompare(a))
    .map((date) => {
      const runs = (grouped.get(date) || []).sort((a, b) =>
        b.strategy.localeCompare(a.strategy),
      );
      const strategies = runs.map((r) => r.strategy);
      const patternTags: string[] = [];
      for (const r of runs) {
        if (r.pattern_tag && !patternTags.includes(r.pattern_tag)) {
          patternTags.push(r.pattern_tag);
        }
      }
      return {
        date,
        strategies,
        pattern_tags: patternTags,
        runs,
      };
    });

  return {
    market,
    symbol,
    summary: {
      days_30d: sortedDays.length,
      observed_days_30d: observedDates.length,
      sessions_30d: sortedDays.length,
      observed_sessions_30d: observedDates.length,
      strategy_hits_30d: stratDaySet.size,
      distinct_strategies_30d: stratSet.size,
      strategies_30d: Array.from(stratSet).sort(),
      streak_days: streak,
      first_seen: sortedDays[0] || null,
      last_seen: sortedDays[sortedDays.length - 1] || null,
      is_first_appearance: sortedDays.length === 1,
      window_start: startDate,
      window_end: endDate,
      window_days: windowDays,
    },
    daily_history: dailyHistory,
  };
}
