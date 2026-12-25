import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertCircle,
  CalendarDays,
  Clock,
  ExternalLink,
  Loader2,
  PanelLeftClose,
  PanelLeftOpen,
  Radar,
  Sparkles,
} from 'lucide-react';
import { AppearanceHistoryModal } from './components/AppearanceHistoryModal';
import { BatchDashboard } from './components/BatchDashboard';
import { KlineModal } from './components/KlineModal';
import { WednesdayWorkspace } from './components/WednesdayWorkspace';
import {
  FALLBACK_STRATEGIES,
  type ColorScheme,
  type KlineIntervalType,
  type MarketType,
  type StockRow,
  type StrategyInfo,
  type WednesdayRunDetail,
} from './types/screener';
import {
  buildExternalKlineUrl,
  buildKlineResponseFromStatic,
  computeStaticAppearanceHistory,
  normalizeSymbolForMarket,
  type StaticAppearancesIndex,
  type StaticBatchDetail,
  type StaticBatchSummary,
  type StaticKlineFile,
  type StaticManifest,
} from './utils/staticExport';

const REPO_URL = 'https://github.com/RobertCXC/givemimoney';

function formatCstTime(iso?: string | null): string {
  if (!iso) return '—';
  try {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso.slice(0, 16).replace('T', ' ');
    return new Intl.DateTimeFormat('zh-CN', {
      timeZone: 'Asia/Shanghai',
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      hour12: false,
    })
      .format(d)
      .replace(/\//g, '-');
  } catch {
    return iso.slice(0, 16).replace('T', ' ');
  }
}

async function fetchJson<T>(url: string): Promise<T> {
  const resp = await fetch(url, { cache: 'no-cache' });
  if (!resp.ok) {
    throw new Error(`加载数据失败 (${resp.status}): ${url}`);
  }
  return resp.json() as Promise<T>;
}

type PagesMode = MarketType | 'wednesday';

interface WednesdayManifestItem {
  week_monday: string;
  mon_date: string;
  tue_date: string;
  wed_date: string;
  overlap_count: number;
  tuesday_count: number;
  wednesday_count: number;
  monday_top_count: number;
  monday_pool_count?: number;
  created_at: string;
}

export const PagesApp: React.FC = () => {
  const [manifest, setManifest] = useState<StaticManifest | null>(null);
  const [strategies, setStrategies] = useState<StrategyInfo[]>(FALLBACK_STRATEGIES);
  const [pagesMode, setPagesMode] = useState<PagesMode>('ashare');
  const [market, setMarket] = useState<MarketType>('ashare');
  const [selectedDateByMarket, setSelectedDateByMarket] = useState<
    Record<MarketType, string | null>
  >({ ashare: null, us: null });

  const [wednesdayManifest, setWednesdayManifest] = useState<WednesdayManifestItem[]>([]);
  const [selectedWednesdayWeek, setSelectedWednesdayWeek] = useState<string | null>(null);
  const [wednesdayCache, setWednesdayCache] = useState<Record<string, WednesdayRunDetail>>({});
  const [loadingWednesday, setLoadingWednesday] = useState(false);

  const [batchCache, setBatchCache] = useState<Record<string, StaticBatchDetail>>({});
  const [appearancesCache, setAppearancesCache] = useState<
    Partial<Record<MarketType, StaticAppearancesIndex | null>>
  >({});

  const [loadingManifest, setLoadingManifest] = useState(true);
  const [loadingBatch, setLoadingBatch] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [activeTab, setActiveTab] = useState<'resonance' | number>('resonance');
  const [colorScheme, setColorScheme] = useState<ColorScheme>('cn');
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);

  const [klineTarget, setKlineTarget] = useState<{
    market: MarketType;
    stock: StockRow;
    asOf: string;
  } | null>(null);
  const klineCacheRef = useRef<Record<string, StaticKlineFile>>({});

  const [appearanceTarget, setAppearanceTarget] = useState<{
    market: MarketType;
    symbol: string;
    name: string;
    asOf: string;
    stock: StockRow;
  } | null>(null);

  useEffect(() => {
    let active = true;
    setLoadingManifest(true);
    setError(null);

    Promise.all([
      fetchJson<StaticManifest>('./data/manifest.json'),
      fetchJson<StrategyInfo[]>('./data/strategies.json').catch(() => FALLBACK_STRATEGIES),
      fetchJson<WednesdayManifestItem[]>('./data/wednesday_manifest.json').catch(() => []),
    ])
      .then(([mf, stratList, wedMf]) => {
        if (!active) return;
        setManifest(mf);
        if (Array.isArray(stratList) && stratList.length > 0) {
          setStrategies(stratList);
        }
        if (Array.isArray(wedMf)) {
          setWednesdayManifest(wedMf);
          if (wedMf.length > 0) {
            setSelectedWednesdayWeek(wedMf[0].week_monday);
          }
        }
        const initialMarket: MarketType =
          mf.ashare.length > 0 ? 'ashare' : mf.us.length > 0 ? 'us' : 'ashare';
        setMarket(initialMarket);
        setPagesMode(initialMarket);
        setColorScheme(initialMarket === 'ashare' ? 'cn' : 'us');
        setSelectedDateByMarket({
          ashare: mf.ashare[0]?.trade_date ?? null,
          us: mf.us[0]?.trade_date ?? null,
        });
      })
      .catch((err: unknown) => {
        if (!active) return;
        setError(
          err instanceof Error
            ? err.message
            : '尚未检测到每日选股数据，请先在 GitHub Actions 运行一次工作流。',
        );
      })
      .finally(() => {
        if (active) setLoadingManifest(false);
      });

    return () => {
      active = false;
    };
  }, []);

  const activeWednesdayWeek =
    selectedWednesdayWeek ?? wednesdayManifest[0]?.week_monday ?? null;
  const activeWednesdayDetail = activeWednesdayWeek
    ? wednesdayCache[activeWednesdayWeek] || null
    : null;

  useEffect(() => {
    if (pagesMode !== 'wednesday' || !activeWednesdayWeek) return;
    if (wednesdayCache[activeWednesdayWeek]) return;

    let active = true;
    setLoadingWednesday(true);
    fetchJson<WednesdayRunDetail>(`./data/wednesday/${activeWednesdayWeek}.json`)
      .then((detail) => {
        if (!active) return;
        setWednesdayCache((prev) => ({ ...prev, [activeWednesdayWeek]: detail }));
      })
      .catch(() => {
        // ignore missing week file
      })
      .finally(() => {
        if (active) setLoadingWednesday(false);
      });

    return () => {
      active = false;
    };
  }, [pagesMode, activeWednesdayWeek, wednesdayCache]);

  const marketSummaries = useMemo<StaticBatchSummary[]>(() => {
    if (!manifest) return [];
    return manifest[market] || [];
  }, [manifest, market]);

  const activeDate = selectedDateByMarket[market] ?? marketSummaries[0]?.trade_date ?? null;
  const activeSummary = useMemo(
    () => marketSummaries.find((s) => s.trade_date === activeDate) || marketSummaries[0] || null,
    [marketSummaries, activeDate],
  );
  const activeCacheKey = activeSummary ? `${market}:${activeSummary.trade_date}` : null;
  const activeBatch = activeCacheKey ? batchCache[activeCacheKey] || null : null;

  useEffect(() => {
    if (!activeSummary || !activeCacheKey) return;
    if (batchCache[activeCacheKey]) return;

    let active = true;
    setLoadingBatch(true);
    fetchJson<StaticBatchDetail>(`./data/${activeSummary.file}`)
      .then((detail) => {
        if (!active) return;
        setBatchCache((prev) => ({ ...prev, [activeCacheKey]: detail }));
        setActiveTab('resonance');
      })
      .catch((err: unknown) => {
        if (!active) return;
        setError(err instanceof Error ? err.message : '加载选股快照失败');
      })
      .finally(() => {
        if (active) setLoadingBatch(false);
      });

    return () => {
      active = false;
    };
  }, [activeSummary, activeCacheKey, batchCache]);

  useEffect(() => {
    if (appearancesCache[market] !== undefined) return;
    let active = true;
    fetchJson<StaticAppearancesIndex>(`./data/${market}/appearances.json`)
      .then((idx) => {
        if (active) {
          setAppearancesCache((prev) => ({ ...prev, [market]: idx }));
        }
      })
      .catch(() => {
        if (active) {
          setAppearancesCache((prev) => ({ ...prev, [market]: null }));
        }
      });
    return () => {
      active = false;
    };
  }, [market, appearancesCache]);

  const handleMarketChange = (next: PagesMode) => {
    setPagesMode(next);
    if (next === 'wednesday') {
      setMarket('ashare');
      setColorScheme('cn');
    } else {
      setMarket(next);
      setColorScheme(next === 'ashare' ? 'cn' : 'us');
      setActiveTab('resonance');
    }
    setError(null);
  };

  const handleSelectDate = (tradeDate: string) => {
    setSelectedDateByMarket((prev) => ({ ...prev, [market]: tradeDate }));
    setActiveTab('resonance');
  };

  const handleOpenKline = useCallback(
    (stock: StockRow) => {
      if (!activeBatch) return;
      setKlineTarget({
        market,
        stock,
        asOf: activeBatch.trade_date,
      });
    },
    [activeBatch, market],
  );

  const staticKlineLoader = useMemo(() => {
    if (!klineTarget) return undefined;
    const { market: targetMarket, stock } = klineTarget;
    const rawSym = String(stock.code || stock.symbol || '').trim();
    const normSym = normalizeSymbolForMarket(rawSym, targetMarket);
    const cacheKey = `${targetMarket}:${normSym}`;
    return async (interval: KlineIntervalType) => {
      let cached = klineCacheRef.current[cacheKey];
      if (!cached) {
        try {
          cached = await fetchJson<StaticKlineFile>(
            `./data/${targetMarket}/kline/${encodeURIComponent(normSym)}.json`,
          );
          klineCacheRef.current[cacheKey] = cached;
        } catch {
          throw new Error(
            '该标的暂无离线 K 线快照（可能来自旧版本或已更新前生成），可点击下方按钮前往外部行情查看。',
          );
        }
      }
      return buildKlineResponseFromStatic(cached, interval);
    };
  }, [klineTarget]);

  const handleInspectAppearance = useCallback(
    (stock: StockRow) => {
      if (!activeBatch) return;
      const symbol = String(stock.code || stock.symbol || '').trim();
      if (!symbol) return;
      setAppearanceTarget({
        market,
        symbol,
        name: String(stock.name || symbol),
        asOf: activeBatch.trade_date,
        stock,
      });
    },
    [activeBatch, market],
  );

  const staticHistoryLoader = useMemo(() => {
    if (!appearanceTarget) return undefined;
    const { market: targetMarket, symbol, asOf } = appearanceTarget;
    return async () => {
      let idx = appearancesCache[targetMarket];
      if (idx === undefined) {
        idx = await fetchJson<StaticAppearancesIndex>(
          `./data/${targetMarket}/appearances.json`,
        ).catch(() => null);
        setAppearancesCache((prev) => ({ ...prev, [targetMarket]: idx }));
      }
      return computeStaticAppearanceHistory(idx ?? null, targetMarket, symbol, asOf, 30);
    };
  }, [appearanceTarget, appearancesCache]);

  return (
    <div className="min-h-screen bg-canvas text-ink flex flex-col">
      {/* Top Header */}
      <header className="sticky top-0 z-30 h-14 bg-surface/95 backdrop-blur border-b border-hairline px-4 lg:px-6 flex items-center justify-between gap-3">
        <div className="flex items-center gap-2.5 min-w-0">
          <span className="w-8 h-8 rounded-lg bg-brand text-white flex items-center justify-center shrink-0">
            <Radar className="w-4 h-4" />
          </span>
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <span className="text-sm font-bold tracking-tight text-ink">GiveMiMoney</span>
              <span className="hidden sm:inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-medium bg-subtle text-ink-secondary">
                每日选股日报
              </span>
            </div>
            <div className="hidden md:block text-[10px] text-ink-muted font-mono tabular-nums truncate">
              A股开市 15:30 · 美股开市 22:45（北京时间自动更新）
            </div>
          </div>
        </div>

        {/* Market Switcher */}
        <div
          className="inline-flex items-center rounded-lg bg-subtle p-0.5 shrink-0"
          role="tablist"
          aria-label="切换市场"
        >
          {(['ashare', 'us'] as MarketType[]).map((m) => {
            const active = pagesMode === m;
            const count = manifest?.[m]?.length ?? 0;
            return (
              <button
                key={m}
                type="button"
                role="tab"
                aria-selected={active}
                onClick={() => handleMarketChange(m)}
                className={`px-3 py-1.5 rounded-md text-xs font-semibold transition-all cursor-pointer inline-flex items-center gap-1.5 ${
                  active
                    ? 'bg-surface text-ink shadow-sm'
                    : 'text-ink-secondary hover:text-ink'
                }`}
              >
                <span>{m === 'ashare' ? 'A 股' : '美股'}</span>
                <span className="text-[10px] font-mono tabular-nums text-ink-muted">
                  {count}
                </span>
              </button>
            );
          })}
          <button
            type="button"
            role="tab"
            aria-selected={pagesMode === 'wednesday'}
            onClick={() => handleMarketChange('wednesday')}
            className={`px-3 py-1.5 rounded-md text-xs font-semibold transition-all cursor-pointer inline-flex items-center gap-1.5 ${
              pagesMode === 'wednesday'
                ? 'bg-surface text-brand shadow-sm'
                : 'text-ink-secondary hover:text-ink'
            }`}
          >
            <span>周三见</span>
            <span className="text-[10px] font-mono tabular-nums text-ink-muted">
              {wednesdayManifest.length}
            </span>
          </button>
        </div>

        {/* Right Controls */}
        <div className="flex items-center gap-2 shrink-0">
          <button
            type="button"
            onClick={() => setColorScheme((prev) => (prev === 'cn' ? 'us' : 'cn'))}
            className="h-8 px-2.5 rounded-lg border border-control bg-surface hover:bg-row-hover text-[11px] font-medium text-ink-secondary hover:text-ink transition-colors cursor-pointer"
            title="切换涨跌配色"
          >
            {colorScheme === 'cn' ? (
              <span>
                <span className="text-crimson font-semibold">红涨</span>
                <span className="text-emerald font-semibold">绿跌</span>
              </span>
            ) : (
              <span>
                <span className="text-emerald font-semibold">绿涨</span>
                <span className="text-crimson font-semibold">红跌</span>
              </span>
            )}
          </button>

          <a
            href={REPO_URL}
            target="_blank"
            rel="noopener noreferrer"
            className="hidden sm:inline-flex items-center gap-1 h-8 px-2.5 rounded-lg border border-control bg-surface hover:bg-row-hover text-[11px] font-medium text-ink-secondary hover:text-ink transition-colors"
          >
            GitHub
            <ExternalLink className="w-3 h-3" />
          </a>
        </div>
      </header>

      {/* Body Layout */}
      {pagesMode === 'wednesday' ? (
        <div className="flex-1 flex min-h-0">
          {wednesdayManifest.length > 0 && (
            <aside className="hidden lg:flex w-64 shrink-0 border-r border-hairline bg-surface flex-col">
              <div className="h-11 px-3.5 flex items-center justify-between border-b border-hairline shrink-0">
                <span className="text-xs font-semibold text-ink flex items-center gap-1.5">
                  <CalendarDays className="w-3.5 h-3.5 text-brand" />
                  周三见归档周
                  <span className="text-[11px] font-mono font-medium tabular-nums text-ink-muted">
                    ({wednesdayManifest.length})
                  </span>
                </span>
              </div>
              <div className="flex-1 overflow-y-auto p-2.5 space-y-1.5">
                {wednesdayManifest.map((item) => {
                  const active = activeWednesdayWeek === item.week_monday;
                  return (
                    <button
                      key={item.week_monday}
                      type="button"
                      onClick={() => setSelectedWednesdayWeek(item.week_monday)}
                      className={`w-full text-left relative rounded-lg px-3 py-2.5 transition-colors cursor-pointer overflow-hidden ${
                        active ? 'bg-brand-tint' : 'bg-transparent hover:bg-row-hover'
                      }`}
                    >
                      {active && (
                        <span
                          className="absolute left-0 top-1.5 bottom-1.5 w-[3px] rounded-r bg-brand"
                          aria-hidden="true"
                        />
                      )}
                      <div className="flex items-center justify-between gap-2 mb-1">
                        <span className="font-mono text-xs font-semibold tabular-nums text-ink">
                          {item.mon_date} ~ {item.wed_date}
                        </span>
                      </div>
                      <div className="flex items-center justify-between gap-2 text-[11px] font-mono tabular-nums text-ink-secondary">
                        <span>周一池 {item.monday_pool_count ?? item.monday_top_count}</span>
                        <span className="inline-flex items-center gap-0.5 px-1.5 py-0.2 rounded-full text-[10px] font-semibold bg-brand/10 text-brand">
                          入选 {item.overlap_count}
                        </span>
                      </div>
                    </button>
                  );
                })}
              </div>
            </aside>
          )}

          {loadingManifest || loadingWednesday ? (
            <main className="flex-1 min-w-0 p-4 lg:p-6">
              <div className="py-24 flex flex-col items-center justify-center gap-2 text-ink-secondary text-sm">
                <Loader2 className="w-6 h-6 animate-spin text-brand" />
                正在加载「周三见」数据...
              </div>
            </main>
          ) : wednesdayManifest.length === 0 ? (
            <main className="flex-1 min-w-0 p-4 lg:p-6">
              <div className="max-w-xl mx-auto mt-10 rounded-xl bg-surface shadow-card p-6 text-center space-y-2">
                <CalendarDays className="w-7 h-7 text-ink-muted mx-auto" />
                <h2 className="text-base font-semibold text-ink">暂无「周三见」归档数据</h2>
                <p className="text-xs text-ink-secondary leading-relaxed">
                  每周三北京时间 15:35 自动运行发布；也可前往 GitHub 仓库的 Actions 页面手动触发一次
                  <span className="font-mono text-ink"> Weekly Wednesday (&quot;周三见&quot;) Screener </span>
                  生成首份周报。
                </p>
              </div>
            </main>
          ) : (
            <WednesdayWorkspace
              detail={activeWednesdayDetail}
              colorScheme={colorScheme}
              isStatic
              onOpenKline={(stock) =>
                setKlineTarget({
                  market: 'ashare',
                  stock,
                  asOf: activeWednesdayDetail?.wed_date || '',
                })
              }
            />
          )}
        </div>
      ) : (
        <div className="flex-1 flex min-h-0">
          {/* Desktop History Sidebar */}
          {!loadingManifest && marketSummaries.length > 0 && (
            sidebarCollapsed ? (
              <aside className="hidden lg:flex w-11 shrink-0 border-r border-hairline bg-surface flex-col items-center py-3 gap-3">
                <button
                  type="button"
                  onClick={() => setSidebarCollapsed(false)}
                  title="展开历史日期"
                  aria-label="展开历史日期"
                  className="p-1.5 rounded-lg text-ink-secondary hover:text-ink hover:bg-subtle transition-colors cursor-pointer"
                >
                  <PanelLeftOpen className="w-4 h-4" />
                </button>
                <span className="text-[11px] font-mono tabular-nums text-ink-muted">
                  {marketSummaries.length}
                </span>
              </aside>
            ) : (
              <aside className="hidden lg:flex w-64 shrink-0 border-r border-hairline bg-surface flex-col">
                <div className="h-11 px-3.5 flex items-center justify-between border-b border-hairline shrink-0">
                  <span className="text-xs font-semibold text-ink flex items-center gap-1.5">
                    <CalendarDays className="w-3.5 h-3.5 text-brand" />
                    历史交易日
                    <span className="text-[11px] font-mono font-medium tabular-nums text-ink-muted">
                      ({marketSummaries.length})
                    </span>
                  </span>
                  <button
                    type="button"
                    onClick={() => setSidebarCollapsed(true)}
                    title="收起历史日期"
                    aria-label="收起历史日期"
                    className="p-1 rounded-lg text-ink-muted hover:text-ink hover:bg-subtle transition-colors cursor-pointer"
                  >
                    <PanelLeftClose className="w-3.5 h-3.5" />
                  </button>
                </div>
                <div className="flex-1 overflow-y-auto p-2.5 space-y-1.5">
                  {marketSummaries.map((item) => {
                    const active = activeSummary?.trade_date === item.trade_date;
                    const isIntraday = item.session === 'intraday';
                    return (
                      <button
                        key={`${item.market}-${item.trade_date}`}
                        type="button"
                        onClick={() => handleSelectDate(item.trade_date)}
                        className={`w-full text-left relative rounded-lg px-3 py-2.5 transition-colors cursor-pointer overflow-hidden ${
                          active ? 'bg-brand-tint' : 'bg-transparent hover:bg-row-hover'
                        }`}
                      >
                        {active && (
                          <span
                            className="absolute left-0 top-1.5 bottom-1.5 w-[3px] rounded-r bg-brand"
                            aria-hidden="true"
                          />
                        )}
                        <div className="flex items-center justify-between gap-2 mb-1">
                          <span className="font-mono text-xs font-semibold tabular-nums text-ink">
                            {item.trade_date}
                          </span>
                          <span
                            className={`text-[10px] px-1.5 py-0.5 rounded font-medium ${
                              isIntraday
                                ? 'bg-[#FFFBEB] text-[#B45309]'
                                : 'bg-subtle text-ink-secondary'
                            }`}
                          >
                            {isIntraday ? '盘中' : '盘后'}
                          </span>
                        </div>
                        <div className="flex items-center justify-between gap-2 text-[11px] font-mono tabular-nums text-ink-secondary">
                          <span>去重 {item.total_unique_count} 只</span>
                          {item.resonance_count > 0 && (
                            <span className="inline-flex items-center gap-0.5 px-1.5 py-0.2 rounded-full text-[10px] font-semibold bg-emerald-bg text-emerald">
                              <Sparkles className="w-2.5 h-2.5" />
                              共振 {item.resonance_count}
                            </span>
                          )}
                        </div>
                      </button>
                    );
                  })}
                </div>
              </aside>
            )
          )}

          {/* Main Content */}
          <main className="flex-1 min-w-0 p-4 lg:p-6 space-y-4">
            {loadingManifest ? (
              <div className="py-24 flex flex-col items-center justify-center gap-2 text-ink-secondary text-sm">
                <Loader2 className="w-6 h-6 animate-spin text-brand" />
                正在加载每日选股数据...
              </div>
            ) : error && !activeBatch ? (
              <div className="max-w-xl mx-auto mt-10 rounded-xl bg-surface shadow-card p-6 text-center space-y-3">
                <AlertCircle className="w-7 h-7 text-ochre mx-auto" />
                <h2 className="text-base font-semibold text-ink">暂无可展示的选股快照</h2>
                <p className="text-xs text-ink-secondary leading-relaxed">{error}</p>
                <p className="text-[11px] text-ink-muted leading-relaxed">
                  首次部署后，可前往 GitHub 仓库的 Actions 页面手动触发一次
                  <span className="font-mono text-ink"> Daily A-Share Screener </span>
                  或
                  <span className="font-mono text-ink"> Daily US Screener </span>
                  生成首份日报。
                </p>
              </div>
            ) : marketSummaries.length === 0 ? (
              <div className="max-w-xl mx-auto mt-10 rounded-xl bg-surface shadow-card p-6 text-center space-y-2">
                <CalendarDays className="w-7 h-7 text-ink-muted mx-auto" />
                <h2 className="text-base font-semibold text-ink">
                  {market === 'ashare' ? 'A 股' : '美股'}暂无已归档日报
                </h2>
                <p className="text-xs text-ink-secondary">
                {market === 'ashare'
                  ? '每个开市日北京时间 15:30 自动运行 7 套策略并发布。'
                  : '每个开市日北京时间 22:45 自动运行 7 套策略并发布。'}
              </p>
            </div>
          ) : (
            <>
              {/* Mobile Date Picker & Status Strip */}
              <div className="rounded-xl bg-surface shadow-card px-4 py-3 flex flex-wrap items-center justify-between gap-2.5">
                <div className="flex flex-wrap items-center gap-2">
                  <label className="lg:hidden inline-flex items-center gap-1.5 text-xs text-ink-secondary">
                    <CalendarDays className="w-3.5 h-3.5" />
                    <select
                      value={activeSummary?.trade_date || ''}
                      onChange={(e) => handleSelectDate(e.target.value)}
                      className="h-8 rounded-lg bg-surface border border-control px-2 text-xs font-mono text-ink focus:border-brand focus:outline-none"
                    >
                      {marketSummaries.map((item) => (
                        <option key={item.trade_date} value={item.trade_date}>
                          {item.trade_date}（{item.session === 'intraday' ? '盘中' : '盘后'} ·{' '}
                          {item.total_unique_count}只）
                        </option>
                      ))}
                    </select>
                  </label>

                  {activeSummary && (
                    <div className="flex flex-wrap items-center gap-2 text-xs">
                      <span className="font-mono font-semibold tabular-nums text-ink">
                        {market === 'ashare' ? 'A 股' : '美股'} · {activeSummary.trade_date}
                      </span>
                      <span
                        className={`px-2 py-0.5 rounded-full text-[11px] font-medium ${
                          activeSummary.session === 'intraday'
                            ? 'bg-[#FFFBEB] text-[#B45309]'
                            : 'bg-[#ECFDF5] text-[#047857]'
                        }`}
                      >
                        {activeSummary.session === 'intraday' ? '盘中快照（未收盘）' : '盘后定盘'}
                      </span>
                    </div>
                  )}
                </div>

                <div className="flex flex-wrap items-center gap-3 text-[11px] text-ink-muted font-mono tabular-nums">
                  {activeSummary && (
                    <span className="inline-flex items-center gap-1">
                      <Clock className="w-3 h-3" />
                      更新：{formatCstTime(activeSummary.created_at)}
                    </span>
                  )}
                  <a
                    href={`./data/${market}/exports/latest-resonance.csv`}
                    className="text-ink-secondary hover:text-ink underline underline-offset-2"
                  >
                    最新汇总 CSV
                  </a>
                </div>
              </div>

              {loadingBatch || !activeBatch ? (
                <div className="py-20 flex flex-col items-center justify-center gap-2 text-ink-secondary text-xs">
                  <Loader2 className="w-5 h-5 animate-spin text-brand" />
                  正在加载 {activeSummary?.trade_date} 选股结果...
                </div>
              ) : (
                <BatchDashboard
                  batch={activeBatch}
                  strategies={strategies}
                  colorScheme={colorScheme}
                  staticMode
                  activeTab={activeTab}
                  onActiveTabChange={setActiveTab}
                  onSelectStock={handleOpenKline}
                  onInspectAppearance={handleInspectAppearance}
                />
              )}
            </>
          )}
        </main>
      </div>
      )}

      {/* Footer */}
      <footer className="border-t border-hairline bg-surface/70 px-4 py-3 text-center text-[11px] text-ink-muted">
        本页面展示的所有选股结果、形态标签、评分与参考止损价，仅用于个人行情复盘与学习交流，不构成任何投资建议。
      </footer>

      {/* Interactive K-line Modal (computed client-side from compact JSON) */}
      {klineTarget && (
        <KlineModal
          market={klineTarget.market}
          stock={klineTarget.stock}
          asOf={klineTarget.asOf}
          colorScheme={colorScheme}
          hideAppearanceFetch
          staticKlineLoader={staticKlineLoader}
          externalUrl={buildExternalKlineUrl(klineTarget.market, klineTarget.stock)}
          externalLabel={klineTarget.market === 'ashare' ? '在东方财富打开' : '在 TradingView 打开'}
          onClose={() => setKlineTarget(null)}
          onInspectAppearance={() => {
            const target = klineTarget;
            setKlineTarget(null);
            const symbol = String(target.stock.code || target.stock.symbol || '').trim();
            if (symbol) {
              setAppearanceTarget({
                market: target.market,
                symbol,
                name: String(target.stock.name || symbol),
                asOf: target.asOf,
                stock: target.stock,
              });
            }
          }}
        />
      )}

      {/* 30-day Appearance History Modal (fully client-side) */}
      {appearanceTarget && (
        <AppearanceHistoryModal
          market={appearanceTarget.market}
          symbol={appearanceTarget.symbol}
          name={appearanceTarget.name}
          asOf={appearanceTarget.asOf}
          strategies={strategies}
          colorScheme={colorScheme}
          staticHistoryLoader={staticHistoryLoader}
          klineButtonLabel="查看交互式 K 线"
          onClose={() => setAppearanceTarget(null)}
          onOpenKline={() =>
            setKlineTarget({
              market: appearanceTarget.market,
              stock: appearanceTarget.stock,
              asOf: appearanceTarget.asOf,
            })
          }
        />
      )}
    </div>
  );
};

export default PagesApp;
