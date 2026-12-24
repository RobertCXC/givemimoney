import React, { useEffect, useMemo, useState } from 'react';
import {
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  BarChart3,
  CandlestickChart,
  Download,
  FileText,
  FolderPlus,
  Layers,
  Plus,
  Search,
  Send,
  Sparkles,
  Timer,
} from 'lucide-react';
import { api } from '../api/client';
import { PATTERN_BADGE_CLASSES } from '../styles/tokens';
import { downloadBatchCodes, downloadBatchCsv } from '../utils/staticExport';
import { AppearanceBadge } from './AppearanceBadge';
import {
  FALLBACK_STRATEGIES,
  getStrategyName,
  getStrategyShortName,
  type BatchDetail,
  type ColorScheme,
  type ResonanceStockRow,
  type RunDetail,
  type StockRow,
  type StrategyInfo,
} from '../types/screener';
import { FunnelAndCharts } from './FunnelAndCharts';
import { ResultsTable } from './ResultsTable';

interface BatchDashboardProps {
  batch: BatchDetail;
  strategies?: StrategyInfo[];
  colorScheme: ColorScheme;
  staticMode?: boolean;
  activeTab: 'resonance' | number;
  onActiveTabChange: (tab: 'resonance' | number) => void;
  onSelectStock: (stock: StockRow) => void;
  onInspectAppearance?: (stock: StockRow, asOf?: string) => void;
  onOpenLongbridgeSyncForRun?: (run: RunDetail) => void;
  onOpenLongbridgeSyncForBatch?: (minHits: number) => void;
  onAddStocksToTheme?: (stocks: { symbol: string; name: string }[]) => void;
}

type ResonanceSortKey =
  | 'match_count'
  | 'days_30d'
  | 'close'
  | 'change_pct'
  | 'rs_score'
  | 'relative_volume_10d'
  | 'dist_sma10_pct'
  | 'market_cap';

type AppearanceFilter = 'ALL' | 'FIRST' | '2' | '3' | '5';

export const BatchDashboard: React.FC<BatchDashboardProps> = ({
  batch,
  strategies = FALLBACK_STRATEGIES,
  colorScheme,
  staticMode = false,
  activeTab,
  onActiveTabChange,
  onSelectStock,
  onInspectAppearance,
  onOpenLongbridgeSyncForRun,
  onOpenLongbridgeSyncForBatch,
  onAddStocksToTheme,
}) => {
  const [search, setSearch] = useState('');
  const [minHits, setMinHits] = useState<number>(1);
  const [appearanceFilter, setAppearanceFilter] = useState<AppearanceFilter>('ALL');
  const [filterStrategy, setFilterStrategy] = useState<string>('ALL');
  const [selectedBoard, setSelectedBoard] = useState<string>('ALL');
  const [sortKey, setSortKey] = useState<ResonanceSortKey>('match_count');
  const [sortAsc, setSortAsc] = useState(false);
  const [selectedCodes, setSelectedCodes] = useState<Set<string>>(new Set());

  useEffect(() => {
    setSelectedCodes(new Set());
    setMinHits(1);
    setAppearanceFilter('ALL');
    setFilterStrategy('ALL');
    setSelectedBoard('ALL');
    setSearch('');
    setSortKey('match_count');
    setSortAsc(false);
  }, [batch.id]);

  const isAshare = batch.market === 'ashare';
  const upColor = colorScheme === 'cn' ? 'text-crimson' : 'text-emerald';
  const downColor = colorScheme === 'cn' ? 'text-emerald' : 'text-crimson';

  const activeChildRun = useMemo(() => {
    if (activeTab === 'resonance') return null;
    return batch.run_details.find((r) => r.id === activeTab) || null;
  }, [batch.run_details, activeTab]);

  const hasAnyRs = useMemo(
    () => batch.resonance_results.some((r) => typeof r.rs_score === 'number'),
    [batch.resonance_results],
  );

  const boards = useMemo(() => {
    const set = new Set<string>();
    for (const r of batch.resonance_results) {
      const b = isAshare ? r.board : r.exchange;
      if (b) set.add(String(b));
    }
    return Array.from(set);
  }, [batch.resonance_results, isAshare]);

  const hitThresholdCounts = useMemo(() => {
    const maxK = Math.max(2, batch.strategies.length);
    const items: { min: number; count: number; label: string }[] = [
      { min: 1, count: batch.resonance_results.length, label: '全部去重' },
      {
        min: 2,
        count: batch.resonance_results.filter((r) => r.match_count >= 2).length,
        label: '多策略共振 >=2',
      },
    ];
    if (maxK >= 3) {
      items.push({
        min: 3,
        count: batch.resonance_results.filter((r) => r.match_count >= 3).length,
        label: '强共振 >=3',
      });
    }
    if (maxK >= 4) {
      items.push({
        min: maxK,
        count: batch.resonance_results.filter((r) => r.match_count >= maxK).length,
        label: `全命中 (${maxK}/${maxK})`,
      });
    }
    return items;
  }, [batch.resonance_results, batch.strategies.length]);

  const filteredRows = useMemo(() => {
    const kw = search.trim().toLowerCase();
    const list = batch.resonance_results.filter((row) => {
      if (row.match_count < minHits) return false;
      if (appearanceFilter !== 'ALL') {
        const days = row.appearance_30d?.days_30d ?? 0;
        if (appearanceFilter === 'FIRST' && days !== 1) return false;
        if (appearanceFilter === '2' && days < 2) return false;
        if (appearanceFilter === '3' && days < 3) return false;
        if (appearanceFilter === '5' && days < 5) return false;
      }
      if (filterStrategy !== 'ALL' && !row.matched_strategies.includes(filterStrategy)) {
        return false;
      }
      const boardVal = String((isAshare ? row.board : row.exchange) || '');
      if (selectedBoard !== 'ALL' && boardVal !== selectedBoard) return false;
      if (kw) {
        const code = String(row.code || row.symbol || '').toLowerCase();
        const name = String(row.name || '').toLowerCase();
        if (!code.includes(kw) && !name.includes(kw)) return false;
      }
      return true;
    });

    const getVal = (row: ResonanceStockRow, key: ResonanceSortKey): number => {
      if (key === 'market_cap') {
        const v = isAshare ? row.market_cap_yi : row.market_cap_b;
        return typeof v === 'number' ? v : -1e9;
      }
      if (key === 'match_count') {
        return row.match_count;
      }
      if (key === 'days_30d') {
        return row.appearance_30d?.days_30d ?? -1;
      }
      const v = row[key];
      return typeof v === 'number' ? v : -1e9;
    };

    return [...list].sort((a, b) => {
      const diff = getVal(a, sortKey) - getVal(b, sortKey);
      if (diff !== 0) return sortAsc ? diff : -diff;
      // Tie-breaker: higher days_30d/streak then higher match_count then higher RS then higher rel_vol
      const daysDiff = (b.appearance_30d?.days_30d ?? 0) - (a.appearance_30d?.days_30d ?? 0);
      if (sortKey === 'days_30d') {
        const streakDiff = (b.appearance_30d?.streak_days ?? 0) - (a.appearance_30d?.streak_days ?? 0);
        if (streakDiff !== 0) return streakDiff;
      }
      const hitDiff = b.match_count - a.match_count;
      if (hitDiff !== 0) return hitDiff;
      if (daysDiff !== 0) return daysDiff;
      const rsDiff = (Number(b.rs_score ?? -1e9) - Number(a.rs_score ?? -1e9));
      if (rsDiff !== 0) return rsDiff;
      return Number(b.relative_volume_10d ?? -1e9) - Number(a.relative_volume_10d ?? -1e9);
    });
  }, [
    batch.resonance_results,
    minHits,
    appearanceFilter,
    filterStrategy,
    selectedBoard,
    search,
    sortKey,
    sortAsc,
    isAshare,
  ]);

  const filteredCodes = useMemo(
    () => filteredRows.map((r) => String(r.code || r.symbol || '')).filter(Boolean),
    [filteredRows],
  );
  const allFilteredSelected =
    filteredCodes.length > 0 && filteredCodes.every((c) => selectedCodes.has(c));

  const toggleSelectAllFiltered = () => {
    setSelectedCodes((prev) => {
      const next = new Set(prev);
      if (allFilteredSelected) {
        filteredCodes.forEach((c) => next.delete(c));
      } else {
        filteredCodes.forEach((c) => next.add(c));
      }
      return next;
    });
  };

  const toggleSelectCode = (code: string) => {
    setSelectedCodes((prev) => {
      const next = new Set(prev);
      if (next.has(code)) {
        next.delete(code);
      } else {
        next.add(code);
      }
      return next;
    });
  };

  const handleBatchAddSelected = () => {
    const chosen = batch.resonance_results
      .filter((r) => selectedCodes.has(String(r.code || r.symbol || '')))
      .map((r) => ({
        symbol: String(r.code || r.symbol || ''),
        name: String(r.name || ''),
      }))
      .filter((item) => item.symbol);
    if (chosen.length > 0 && onAddStocksToTheme) {
      onAddStocksToTheme(chosen);
    }
  };

  const toggleSort = (key: ResonanceSortKey) => {
    if (sortKey === key) {
      setSortAsc((v) => !v);
    } else {
      setSortKey(key);
      setSortAsc(false);
    }
  };

  const renderSortIcon = (key: ResonanceSortKey) => {
    if (sortKey !== key) return <ArrowUpDown className="w-3 h-3 text-ink-muted/60" />;
    return sortAsc ? (
      <ArrowUp className="w-3 h-3 text-brand" />
    ) : (
      <ArrowDown className="w-3 h-3 text-brand" />
    );
  };

  const maxStrategyResultCount = Math.max(
    1,
    ...batch.run_details.map((r) => r.result_count),
  );

  return (
    <div className="space-y-3.5">
      {/* Batch Title & Strategy Tabs Card */}
      <div className="rounded-xl bg-surface shadow-card overflow-hidden">
        <div className="px-4 pt-3.5 pb-2.5 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Layers className="w-4 h-4 text-ink-secondary" />
            <h2 className="text-sm font-semibold text-ink tabular-nums">
              批量运行 #{batch.id} · {isAshare ? 'A 股' : '美股'}多策略选股
            </h2>
            <span className="text-[11px] font-mono tabular-nums px-2 py-0.5 rounded-md bg-subtle text-ink-secondary">
              {batch.strategies.length} 个策略
            </span>
          </div>
          <span className="text-xs text-ink-muted">
            {staticMode
              ? `点击切换「共振汇总」或各策略独立漏斗，点击任意标的跳转${isAshare ? '东方财富' : 'TradingView'}查看 K 线`
              : '点击切换「共振汇总」或各策略独立漏斗，点击任意标的查看多均线 K 线'}
          </span>
        </div>

        {/* Sub-Navigation Tab Bar */}
        <div
          className="px-3 border-t border-hairline flex items-center gap-1 overflow-x-auto"
          role="tablist"
          aria-label="批次策略结果视图"
        >
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === 'resonance'}
            onClick={() => onActiveTabChange('resonance')}
            className={`shrink-0 inline-flex items-center gap-1.5 px-3 py-2.5 text-xs border-b-2 transition-colors cursor-pointer ${
              activeTab === 'resonance'
                ? 'border-brand text-brand font-semibold'
                : 'border-transparent text-ink-secondary hover:text-ink font-medium'
            }`}
          >
            <Sparkles className="w-3.5 h-3.5" />
            <span>多策略共振汇总</span>
            <span className="font-mono tabular-nums text-[11px] px-1.5 py-0.2 rounded bg-subtle text-ink-secondary">
              {batch.total_unique_count}
            </span>
            {batch.resonance_count > 0 && (
              <span className="font-mono tabular-nums text-[10px] font-semibold px-1.5 py-0.2 rounded-full bg-emerald-bg text-emerald">
                共振 {batch.resonance_count}
              </span>
            )}
          </button>

          {batch.run_details.map((childRun) => {
            const isTabActive = activeTab === childRun.id;
            return (
              <button
                key={childRun.id}
                type="button"
                role="tab"
                aria-selected={isTabActive}
                onClick={() => onActiveTabChange(childRun.id)}
                className={`shrink-0 inline-flex items-center gap-1.5 px-3 py-2.5 text-xs border-b-2 transition-colors cursor-pointer ${
                  isTabActive
                    ? 'border-brand text-brand font-semibold'
                    : 'border-transparent text-ink-secondary hover:text-ink font-medium'
                }`}
              >
                <BarChart3 className="w-3.5 h-3.5 opacity-70" />
                <span>{getStrategyName(childRun.strategy, strategies)}</span>
                <span className="font-mono tabular-nums text-[11px] px-1.5 py-0.2 rounded bg-subtle text-ink-secondary">
                  {childRun.result_count}
                </span>
              </button>
            );
          })}
        </div>
      </div>

      {/* Tab Body */}
      {activeTab === 'resonance' ? (
        <div className="space-y-3.5">
          {/* 4 KPI Cards */}
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
            <div className="rounded-xl bg-surface px-4 py-3.5 shadow-card">
              <div className="flex items-start justify-between gap-2">
                <span className="text-xs font-medium text-ink-secondary">联合运行策略</span>
                <span className="w-7 h-7 rounded-full bg-subtle text-ink-muted flex items-center justify-center shrink-0">
                  <Layers className="w-3.5 h-3.5" />
                </span>
              </div>
              <div className="mt-1 text-2xl font-bold font-mono tabular-nums text-ink tracking-tight">
                {batch.strategies.length}
              </div>
              <div className="mt-1 text-[11px] text-ink-muted truncate">
                {batch.strategies.map((sid) => getStrategyShortName(sid, strategies)).join(' · ')}
              </div>
            </div>

            <div className="rounded-xl bg-surface px-4 py-3.5 shadow-card">
              <div className="flex items-start justify-between gap-2">
                <span className="text-xs font-medium text-ink-secondary">去重命中总数</span>
                <span className="w-7 h-7 rounded-full bg-subtle text-ink-muted flex items-center justify-center shrink-0">
                  <BarChart3 className="w-3.5 h-3.5" />
                </span>
              </div>
              <div className="mt-1 text-2xl font-bold font-mono tabular-nums text-ink tracking-tight">
                {batch.total_unique_count}
              </div>
              <div className="mt-1 text-[11px] text-ink-muted truncate">
                数据源：{batch.data_source || '未知'}
              </div>
            </div>

            <div className="rounded-xl bg-surface px-4 py-3.5 shadow-card">
              <div className="flex items-start justify-between gap-2">
                <span className="text-xs font-medium text-ink-secondary">多策略共振标的</span>
                <span className="w-7 h-7 rounded-full bg-emerald-bg text-emerald flex items-center justify-center shrink-0">
                  <Sparkles className="w-3.5 h-3.5" />
                </span>
              </div>
              <div className="mt-1 text-2xl font-bold font-mono tabular-nums text-emerald tracking-tight">
                {batch.resonance_count}
              </div>
              <div className="mt-1 text-[11px] text-ink-muted tabular-nums">
                同时命中 &ge; 2 个策略的强信号
              </div>
            </div>

            <div className="rounded-xl bg-surface px-4 py-3.5 shadow-card">
              <div className="flex items-start justify-between gap-2">
                <span className="text-xs font-medium text-ink-secondary">批量总耗时</span>
                <span className="w-7 h-7 rounded-full bg-subtle text-ink-muted flex items-center justify-center shrink-0">
                  <Timer className="w-3.5 h-3.5" />
                </span>
              </div>
              <div className="mt-1 text-2xl font-bold font-mono tabular-nums text-ink tracking-tight">
                {batch.duration_sec > 0 ? `${batch.duration_sec.toFixed(1)}s` : '已缓存'}
              </div>
              <div className="mt-1 text-[11px] font-mono tabular-nums text-ink-muted truncate">
                {batch.created_at.slice(0, 19).replace('T', ' ')}
              </div>
            </div>
          </div>

          {/* Per-Strategy Hit Overview Strip */}
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
            {batch.run_details.map((childRun) => {
              const ratio = Math.round((childRun.result_count / maxStrategyResultCount) * 100);
              return (
                <button
                  key={childRun.id}
                  type="button"
                  onClick={() => onActiveTabChange(childRun.id)}
                  className="text-left rounded-xl bg-surface px-3.5 py-3 shadow-card hover:bg-row-hover transition-colors cursor-pointer group"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-semibold text-ink truncate group-hover:text-brand">
                      {getStrategyName(childRun.strategy, strategies)}
                    </span>
                    <span className="text-xs font-mono font-bold tabular-nums text-ink shrink-0">
                      {childRun.result_count} 只
                    </span>
                  </div>
                  <div className="mt-2 h-1.5 w-full rounded-full bg-subtle overflow-hidden">
                    <div
                      className="h-full rounded-full bg-brand/80 transition-all"
                      style={{ width: `${Math.max(4, ratio)}%` }}
                    />
                  </div>
                  <div className="mt-1.5 text-[11px] text-ink-muted flex items-center justify-between">
                    <span>点击查看独立漏斗与明细</span>
                    <span className="font-mono">#{childRun.id}</span>
                  </div>
                </button>
              );
            })}
          </div>

          {/* Resonance Summary Table */}
          <section className="rounded-xl bg-surface shadow-card overflow-hidden">
            {/* Toolbar */}
            <div className="px-4 py-3.5 border-b border-hairline space-y-2.5">
              <div className="flex flex-wrap items-center justify-between gap-2.5">
                <div className="flex flex-wrap items-center gap-2">
                  <div className="relative">
                    <Search className="w-3.5 h-3.5 text-ink-muted absolute left-2.5 top-1/2 -translate-y-1/2" />
                    <input
                      type="text"
                      placeholder="搜索代码或名称..."
                      value={search}
                      onChange={(e) => setSearch(e.target.value)}
                      className="h-8 pl-8 pr-3 w-44 rounded-lg bg-surface border border-control text-xs text-ink placeholder:text-ink-muted focus:border-brand focus:outline-none"
                    />
                  </div>

                  {boards.length > 0 && (
                    <select
                      value={selectedBoard}
                      onChange={(e) => setSelectedBoard(e.target.value)}
                      className="h-8 rounded-lg bg-surface border border-control px-2.5 text-xs text-ink focus:border-brand focus:outline-none cursor-pointer"
                    >
                      <option value="ALL">全部{isAshare ? '板块' : '交易所'}</option>
                      {boards.map((b) => (
                        <option key={b} value={b}>
                          {b}
                        </option>
                      ))}
                    </select>
                  )}

                  <select
                    value={appearanceFilter}
                    onChange={(e) => setAppearanceFilter(e.target.value as AppearanceFilter)}
                    title="按近 30 天去重上榜天数筛选"
                    aria-label="按近30天上榜天数筛选"
                    className="h-8 rounded-lg bg-surface border border-control px-2.5 text-xs text-ink focus:border-brand focus:outline-none cursor-pointer"
                  >
                    <option value="ALL">30日频次：不限</option>
                    <option value="2">复现 &ge; 2 天</option>
                    <option value="3">常驻 &ge; 3 天</option>
                    <option value="5">高频 &ge; 5 天</option>
                    <option value="FIRST">仅首次上榜</option>
                  </select>

                  {/* Hit Count Threshold Filter Pills */}
                  <div className="flex flex-wrap items-center gap-1.5">
                    {hitThresholdCounts.map((item) => {
                      const active = minHits === item.min;
                      const isResonanceBtn = item.min >= 2;
                      return (
                        <button
                          key={item.min}
                          type="button"
                          onClick={() => setMinHits(item.min)}
                          className={`px-3 py-1 rounded-full text-[11px] font-medium transition-all cursor-pointer ${
                            active
                              ? isResonanceBtn
                                ? 'bg-emerald text-white font-semibold'
                                : 'bg-ink text-white font-semibold'
                              : isResonanceBtn
                                ? 'bg-emerald-bg text-emerald hover:opacity-90'
                                : 'bg-subtle text-ink-secondary hover:text-ink'
                          }`}
                        >
                          {item.label}{' '}
                          <span className="font-mono tabular-nums">({item.count})</span>
                        </button>
                      );
                    })}
                  </div>
                </div>

                {/* Right Actions */}
                <div className="flex flex-wrap items-center gap-2">
                  {!staticMode && selectedCodes.size > 0 && onAddStocksToTheme && (
                    <button
                      type="button"
                      onClick={handleBatchAddSelected}
                      className="inline-flex items-center gap-1.5 h-8 px-3 rounded-lg text-xs font-semibold bg-brand hover:bg-brand-hover text-white transition-colors cursor-pointer"
                    >
                      <FolderPlus className="w-3.5 h-3.5" />
                      批量加入主题 ({selectedCodes.size})
                    </button>
                  )}

                  {staticMode ? (
                    <>
                      <button
                        type="button"
                        onClick={() => downloadBatchCsv(batch, minHits)}
                        className="inline-flex items-center gap-1.5 h-8 px-3 rounded-lg text-xs font-medium bg-surface hover:bg-row-hover text-ink-secondary hover:text-ink border border-control transition-colors cursor-pointer"
                      >
                        <Download className="w-3.5 h-3.5" />
                        导出汇总 CSV
                      </button>
                      <button
                        type="button"
                        onClick={() => downloadBatchCodes(batch, minHits)}
                        className="inline-flex items-center gap-1.5 h-8 px-3 rounded-lg text-xs font-medium bg-surface hover:bg-row-hover text-ink-secondary hover:text-ink border border-control transition-colors cursor-pointer"
                      >
                        <FileText className="w-3.5 h-3.5" />
                        导出代码
                      </button>
                    </>
                  ) : (
                    <>
                      <a
                        href={api.getBatchExportUrl(batch.id, 'csv', minHits)}
                        className="inline-flex items-center gap-1.5 h-8 px-3 rounded-lg text-xs font-medium bg-surface hover:bg-row-hover text-ink-secondary hover:text-ink border border-control transition-colors"
                      >
                        <Download className="w-3.5 h-3.5" />
                        导出汇总 CSV
                      </a>

                      <a
                        href={api.getBatchExportUrl(batch.id, 'codes', minHits)}
                        className="inline-flex items-center gap-1.5 h-8 px-3 rounded-lg text-xs font-medium bg-surface hover:bg-row-hover text-ink-secondary hover:text-ink border border-control transition-colors"
                      >
                        <FileText className="w-3.5 h-3.5" />
                        导出代码
                      </a>

                      {batch.market === 'us' && onOpenLongbridgeSyncForBatch && (
                        <button
                          type="button"
                          onClick={() => onOpenLongbridgeSyncForBatch(minHits)}
                          className="inline-flex items-center gap-1.5 h-8 px-3 rounded-lg text-xs font-semibold bg-brand-tint hover:bg-brand hover:text-white text-brand transition-colors cursor-pointer"
                        >
                          <Send className="w-3.5 h-3.5" />
                          同步到长桥自选
                        </button>
                      )}
                    </>
                  )}
                </div>
              </div>

              {/* Filter by Specific Strategy */}
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="text-[11px] text-ink-muted mr-1">包含策略：</span>
                  <button
                    type="button"
                    onClick={() => setFilterStrategy('ALL')}
                    className={`px-2.5 py-0.5 rounded-md text-[11px] transition-colors cursor-pointer ${
                      filterStrategy === 'ALL'
                        ? 'bg-brand-tint text-ink font-semibold border border-brand-border'
                        : 'text-ink-secondary hover:text-ink hover:bg-subtle'
                    }`}
                  >
                    不限
                  </button>
                  {batch.strategies.map((sid) => {
                    const active = filterStrategy === sid;
                    return (
                      <button
                        key={sid}
                        type="button"
                        onClick={() => setFilterStrategy(active ? 'ALL' : sid)}
                        className={`px-2.5 py-0.5 rounded-md text-[11px] transition-colors cursor-pointer ${
                          active
                            ? 'bg-brand-tint text-ink font-semibold border border-brand-border'
                            : 'text-ink-secondary hover:text-ink hover:bg-subtle'
                        }`}
                      >
                        {getStrategyShortName(sid, strategies)}
                      </button>
                    );
                  })}
                </div>
                {batch.appearance_meta && (
                  <span className="text-[11px] font-mono tabular-nums text-ink-muted">
                    30日窗口 {batch.appearance_meta.window_start.slice(5)} ~{' '}
                    {batch.appearance_meta.window_end.slice(5)} · 共{' '}
                    {batch.appearance_meta.observed_days_30d} 个选股日
                  </span>
                )}
              </div>
            </div>

            {/* Table */}
            <div className="overflow-x-auto max-h-[65vh]">
              <table className="w-full text-left border-collapse">
                <thead className="sticky top-0 z-10 bg-[#F9FAFB]">
                  <tr className="border-b border-hairline text-[11px] font-semibold text-ink-secondary whitespace-nowrap">
                    {!staticMode && (
                      <th className="py-3 px-3.5 w-8">
                        <input
                          type="checkbox"
                          checked={allFilteredSelected}
                          onChange={toggleSelectAllFiltered}
                          title="全选当前列表"
                          aria-label="全选当前列表"
                          className="rounded border-control accent-brand cursor-pointer"
                        />
                      </th>
                    )}
                    <th className="py-3 px-3.5">#</th>
                    <th className="py-3 px-3.5">代码 / 名称</th>
                    <th
                      className="py-3 px-3.5 cursor-pointer hover:text-ink select-none"
                      onClick={() => toggleSort('match_count')}
                    >
                      <span className="inline-flex items-center gap-1">
                        命中策略 {renderSortIcon('match_count')}
                      </span>
                    </th>
                    <th
                      className="py-3 px-3.5 text-right cursor-pointer hover:text-ink select-none"
                      onClick={() => toggleSort('days_30d')}
                      title="近 30 天内出现在选股结果中的去重交易日数（越高频通常越可靠）"
                    >
                      <span className="inline-flex items-center justify-end gap-1">
                        30日出现 {renderSortIcon('days_30d')}
                      </span>
                    </th>
                    <th className="py-3 px-3.5">{isAshare ? '板块' : '交易所'}</th>
                    <th
                      className="py-3 px-3.5 text-right cursor-pointer hover:text-ink select-none"
                      onClick={() => toggleSort('close')}
                    >
                      <span className="inline-flex items-center justify-end gap-1">
                        收盘价 {renderSortIcon('close')}
                      </span>
                    </th>
                    <th
                      className="py-3 px-3.5 text-right cursor-pointer hover:text-ink select-none"
                      onClick={() => toggleSort('change_pct')}
                    >
                      <span className="inline-flex items-center justify-end gap-1">
                        涨跌幅 {renderSortIcon('change_pct')}
                      </span>
                    </th>
                    {hasAnyRs && (
                      <th
                        className="py-3 px-3.5 text-right cursor-pointer hover:text-ink select-none"
                        onClick={() => toggleSort('rs_score')}
                      >
                        <span className="inline-flex items-center justify-end gap-1">
                          RS评分 {renderSortIcon('rs_score')}
                        </span>
                      </th>
                    )}
                    <th
                      className="py-3 px-3.5 text-right cursor-pointer hover:text-ink select-none"
                      onClick={() => toggleSort('relative_volume_10d')}
                    >
                      <span className="inline-flex items-center justify-end gap-1">
                        10日量比 {renderSortIcon('relative_volume_10d')}
                      </span>
                    </th>
                    <th
                      className="py-3 px-3.5 text-right cursor-pointer hover:text-ink select-none"
                      onClick={() => toggleSort('dist_sma10_pct')}
                    >
                      <span className="inline-flex items-center justify-end gap-1">
                        偏离MA10 {renderSortIcon('dist_sma10_pct')}
                      </span>
                    </th>
                    <th
                      className="py-3 px-3.5 text-right cursor-pointer hover:text-ink select-none"
                      onClick={() => toggleSort('market_cap')}
                    >
                      <span className="inline-flex items-center justify-end gap-1">
                        市值({isAshare ? '亿' : 'B'}) {renderSortIcon('market_cap')}
                      </span>
                    </th>
                    <th className="py-3 px-3.5">形态标签</th>
                    <th className="py-3 px-3.5 text-right">7%止损价</th>
                    <th className="py-3 px-3.5 text-center">操作</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#F1F3F5] text-xs bg-surface">
                  {filteredRows.length === 0 ? (
                    <tr>
                      <td colSpan={15} className="py-12 text-center text-ink-muted">
                        {minHits >= 2
                          ? '本批次暂无同时命中多个策略的共振标的，可点击「全部去重」查看全部结果'
                          : '没有符合当前过滤条件的标的'}
                      </td>
                    </tr>
                  ) : (
                    filteredRows.map((row, idx) => {
                      const code = String(row.code || row.symbol || '');
                      const chg = Number(row.change_pct ?? 0);
                      const chgClass = chg > 0 ? upColor : chg < 0 ? downColor : 'text-ink-secondary';
                      const mcap = isAshare ? row.market_cap_yi : row.market_cap_b;
                      const checked = selectedCodes.has(code);
                      const isResonant = row.match_count >= 2;
                      const tags =
                        row.pattern_tags && row.pattern_tags.length > 0
                          ? row.pattern_tags
                          : row.pattern_tag
                            ? [row.pattern_tag]
                            : [];

                      return (
                        <tr
                          key={`${code}-${idx}`}
                          onClick={() => onSelectStock(row)}
                          className={`cursor-pointer transition-colors ${
                            checked ? 'bg-brand-tint/50 hover:bg-brand-tint/70' : 'hover:bg-row-hover'
                          }`}
                        >
                          {!staticMode && (
                            <td className="py-3 px-3.5" onClick={(e) => e.stopPropagation()}>
                              <input
                                type="checkbox"
                                checked={checked}
                                onChange={() => toggleSelectCode(code)}
                                aria-label={`选择 ${code} ${row.name}`}
                                className="rounded border-control accent-brand cursor-pointer"
                              />
                            </td>
                          )}
                          <td className="py-3 px-3.5 font-mono tabular-nums text-ink-muted">
                            {idx + 1}
                          </td>
                          <td className="py-3 px-3.5">
                            <div className="font-mono font-semibold text-ink leading-tight">
                              {code}
                            </div>
                            <div className="text-[11px] text-ink-secondary truncate max-w-[140px] leading-tight mt-0.5">
                              {row.name}
                            </div>
                          </td>
                          <td className="py-3 px-3.5">
                            <div className="flex flex-wrap items-center gap-1">
                              <span
                                className={`inline-flex items-center px-1.5 py-0.5 rounded-md text-[10px] font-mono font-semibold tabular-nums ${
                                  isResonant
                                    ? 'bg-emerald-bg text-emerald'
                                    : 'bg-subtle text-ink-secondary'
                                }`}
                              >
                                {row.match_count}/{row.total_strategies}
                              </span>
                              {row.matched_strategies.map((sid) => (
                                <span
                                  key={sid}
                                  className="inline-flex items-center px-1.5 py-0.5 rounded-md text-[10px] font-medium bg-subtle text-ink"
                                >
                                  {getStrategyShortName(sid, strategies)}
                                </span>
                              ))}
                            </div>
                          </td>
                          <td className="py-3 px-3.5 text-right">
                            <AppearanceBadge
                              stats={row.appearance_30d}
                              onClick={
                                onInspectAppearance
                                  ? () => onInspectAppearance(row, batch.created_at)
                                  : undefined
                              }
                            />
                          </td>
                          <td className="py-3 px-3.5 text-ink-secondary whitespace-nowrap">
                            {String((isAshare ? row.board : row.exchange) || '—')}
                          </td>
                          <td className="py-3 px-3.5 text-right font-mono font-semibold tabular-nums text-ink">
                            {typeof row.close === 'number' ? row.close.toFixed(2) : '—'}
                          </td>
                          <td
                            className={`py-3 px-3.5 text-right font-mono font-medium tabular-nums ${chgClass}`}
                          >
                            {chg > 0 ? `+${chg.toFixed(2)}%` : `${chg.toFixed(2)}%`}
                          </td>
                          {hasAnyRs && (
                            <td className="py-3 px-3.5 text-right font-mono font-medium tabular-nums text-ink">
                              {typeof row.rs_score === 'number' ? row.rs_score.toFixed(1) : '—'}
                            </td>
                          )}
                          <td className="py-3 px-3.5 text-right font-mono tabular-nums text-ink">
                            {typeof row.relative_volume_10d === 'number'
                              ? row.relative_volume_10d.toFixed(2)
                              : '—'}
                          </td>
                          <td className="py-3 px-3.5 text-right font-mono tabular-nums text-ink-secondary">
                            {typeof row.dist_sma10_pct === 'number'
                              ? `${row.dist_sma10_pct > 0 ? '+' : ''}${row.dist_sma10_pct.toFixed(2)}%`
                              : '—'}
                          </td>
                          <td className="py-3 px-3.5 text-right font-mono tabular-nums text-ink-secondary">
                            {typeof mcap === 'number' ? mcap.toFixed(1) : '—'}
                          </td>
                          <td className="py-3 px-3.5">
                            <div className="flex flex-wrap gap-1">
                              {tags.length > 0 ? (
                                tags.map((tag) => {
                                  const badgeClass =
                                    PATTERN_BADGE_CLASSES[tag] || 'bg-subtle text-ink-secondary';
                                  return (
                                    <span
                                      key={tag}
                                      className={`inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-medium whitespace-nowrap ${badgeClass}`}
                                    >
                                      {tag}
                                    </span>
                                  );
                                })
                              ) : (
                                <span className="text-ink-muted">—</span>
                              )}
                            </div>
                          </td>
                          <td className="py-3 px-3.5 text-right font-mono tabular-nums text-crimson">
                            {typeof row.stop_loss_7pct === 'number'
                              ? row.stop_loss_7pct.toFixed(2)
                              : '—'}
                          </td>
                          <td className="py-3 px-3.5 text-center whitespace-nowrap">
                            <div className="inline-flex items-center gap-1.5">
                              {!staticMode && onAddStocksToTheme && (
                                <button
                                  type="button"
                                  onClick={(e) => {
                                    e.stopPropagation();
                                    onAddStocksToTheme([
                                      { symbol: code, name: String(row.name || code) },
                                    ]);
                                  }}
                                  className="inline-flex items-center gap-0.5 px-2.5 py-1 rounded-lg bg-surface hover:bg-brand-tint text-[11px] font-medium text-ink-secondary hover:text-brand border border-control hover:border-brand-border transition-colors cursor-pointer"
                                  title="加入细分主题"
                                >
                                  <Plus className="w-3 h-3" />
                                  主题
                                </button>
                              )}
                              <button
                                type="button"
                                onClick={(e) => {
                                  e.stopPropagation();
                                  onSelectStock(row);
                                }}
                                className="p-1.5 rounded-lg bg-surface hover:bg-brand-tint text-ink-secondary hover:text-brand border border-control hover:border-brand-border transition-colors cursor-pointer"
                                title={staticMode ? (isAshare ? '在东方财富打开行情 K 线' : '在 TradingView 打开行情 K 线') : '查看交互式 K 线与多均线'}
                                aria-label={`查看 ${code} K线`}
                              >
                                <CandlestickChart className="w-3.5 h-3.5" />
                              </button>
                            </div>
                          </td>
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>
          </section>
        </div>
      ) : activeChildRun ? (
        <div className="space-y-3.5">
          <FunnelAndCharts run={activeChildRun} strategies={strategies} />
          <ResultsTable
            run={activeChildRun}
            strategies={strategies}
            colorScheme={colorScheme}
            staticMode={staticMode}
            onSelectStock={onSelectStock}
            onInspectAppearance={
              onInspectAppearance
                ? (stock) => onInspectAppearance(stock, activeChildRun.created_at)
                : undefined
            }
            onOpenLongbridgeSync={
              onOpenLongbridgeSyncForRun
                ? () => onOpenLongbridgeSyncForRun(activeChildRun)
                : undefined
            }
            onAddStocksToTheme={onAddStocksToTheme}
          />
        </div>
      ) : null}
    </div>
  );
};
