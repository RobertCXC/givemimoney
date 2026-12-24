import React, { useEffect, useMemo, useState } from 'react';
import {
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  CandlestickChart,
  Download,
  FileText,
  FolderPlus,
  Plus,
  Search,
  Send,
} from 'lucide-react';
import { api } from '../api/client';
import { PATTERN_BADGE_CLASSES } from '../styles/tokens';
import { downloadRunCodes, downloadRunCsv } from '../utils/staticExport';
import { AppearanceBadge } from './AppearanceBadge';
import {
  FALLBACK_STRATEGIES,
  findStrategyInfo,
  type ColorScheme,
  type RunDetail,
  type StockRow,
  type StrategyInfo,
} from '../types/screener';

interface ResultsTableProps {
  run: RunDetail;
  strategies?: StrategyInfo[];
  colorScheme: ColorScheme;
  staticMode?: boolean;
  onSelectStock: (stock: StockRow) => void;
  onInspectAppearance?: (stock: StockRow) => void;
  onOpenLongbridgeSync?: () => void;
  onAddStocksToTheme?: (stocks: { symbol: string; name: string }[]) => void;
}

type SortKey =
  | 'days_30d'
  | 'close'
  | 'change_pct'
  | 'setup_score'
  | 'chart_quality_score'
  | 'rs_score'
  | 'aligned_days'
  | 'pct_from_52w_high'
  | 'relative_volume_10d'
  | 'market_cap'
  | 'dist_sma10_pct';

type AppearanceFilter = 'ALL' | 'FIRST' | '2' | '3' | '5';

export const ResultsTable: React.FC<ResultsTableProps> = ({
  run,
  strategies = FALLBACK_STRATEGIES,
  colorScheme,
  staticMode = false,
  onSelectStock,
  onInspectAppearance,
  onOpenLongbridgeSync,
  onAddStocksToTheme,
}) => {
  const strategyInfo = findStrategyInfo(run.strategy, strategies);
  const hasSetupMetrics =
    strategyInfo?.default_sort_key === 'setup_score' ||
    run.results.some((r) => typeof r.setup_score === 'number');
  const hasQualityMetrics = run.results.some((r) => typeof r.chart_quality_score === 'number');
  const hasAlignedDays =
    run.strategy === 'stage2' || run.results.some((r) => typeof r.aligned_days === 'number');
  const hasRsMetrics =
    strategyInfo?.has_rs_metrics ??
    run.results.some((r) => typeof r.rs_score === 'number');
  const hasStructStop = run.results.some((r) => typeof r.stop_loss_struct === 'number');

  const defaultSortKey: SortKey = hasSetupMetrics
    ? 'setup_score'
    : strategyInfo?.default_sort_key === 'rs_score' || hasRsMetrics
      ? 'rs_score'
      : 'relative_volume_10d';

  const [search, setSearch] = useState('');
  const [selectedPattern, setSelectedPattern] = useState<string>('ALL');
  const [selectedBoard, setSelectedBoard] = useState<string>('ALL');
  const [appearanceFilter, setAppearanceFilter] = useState<AppearanceFilter>('ALL');
  const [sortKey, setSortKey] = useState<SortKey>(defaultSortKey);
  const [sortAsc, setSortAsc] = useState(false);
  const [selectedCodes, setSelectedCodes] = useState<Set<string>>(new Set());

  useEffect(() => {
    setSelectedCodes(new Set());
    setSelectedPattern('ALL');
    setSelectedBoard('ALL');
    setAppearanceFilter('ALL');
    setSortKey(defaultSortKey);
    setSortAsc(false);
  }, [run.id, defaultSortKey]);

  const isAshare = run.market === 'ashare';
  const isStage2 = hasRsMetrics;

  // Pure text coloring only (no full-cell/pill color wash)
  const upColor = colorScheme === 'cn' ? 'text-crimson' : 'text-emerald';
  const downColor = colorScheme === 'cn' ? 'text-emerald' : 'text-crimson';

  const boards = useMemo(() => {
    const set = new Set<string>();
    for (const r of run.results) {
      const b = isAshare ? r.board : r.exchange;
      if (b) set.add(String(b));
    }
    return Array.from(set);
  }, [run.results, isAshare]);

  const patterns = useMemo(() => {
    return run.pattern_counts.map((p) => p.tag);
  }, [run.pattern_counts]);

  const filteredRows = useMemo(() => {
    const kw = search.trim().toLowerCase();
    const list = run.results.filter((row) => {
      if (selectedPattern !== 'ALL' && row.pattern_tag !== selectedPattern) return false;
      const boardVal = String((isAshare ? row.board : row.exchange) || '');
      if (selectedBoard !== 'ALL' && boardVal !== selectedBoard) return false;
      if (appearanceFilter !== 'ALL') {
        const days = row.appearance_30d?.days_30d ?? 0;
        if (appearanceFilter === 'FIRST' && days !== 1) return false;
        if (appearanceFilter === '2' && days < 2) return false;
        if (appearanceFilter === '3' && days < 3) return false;
        if (appearanceFilter === '5' && days < 5) return false;
      }
      if (kw) {
        const code = String(row.code || row.symbol || '').toLowerCase();
        const name = String(row.name || '').toLowerCase();
        if (!code.includes(kw) && !name.includes(kw)) return false;
      }
      return true;
    });

    const getVal = (row: StockRow, key: SortKey): number => {
      if (key === 'days_30d') {
        return row.appearance_30d?.days_30d ?? -1;
      }
      if (key === 'market_cap') {
        const v = isAshare ? row.market_cap_yi : row.market_cap_b;
        return typeof v === 'number' ? v : -1e9;
      }
      const v = row[key];
      return typeof v === 'number' ? v : -1e9;
    };

    return [...list].sort((a, b) => {
      const diff = getVal(a, sortKey) - getVal(b, sortKey);
      if (diff !== 0) return sortAsc ? diff : -diff;
      if (sortKey === 'days_30d') {
        const streakDiff = (b.appearance_30d?.streak_days ?? 0) - (a.appearance_30d?.streak_days ?? 0);
        if (streakDiff !== 0) return streakDiff;
        return (
          (b.appearance_30d?.strategy_hits_30d ?? 0) -
          (a.appearance_30d?.strategy_hits_30d ?? 0)
        );
      }
      return 0;
    });
  }, [
    run.results,
    search,
    selectedPattern,
    selectedBoard,
    appearanceFilter,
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
    const chosen = run.results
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

  const toggleSort = (key: SortKey) => {
    if (sortKey === key) {
      setSortAsc((v) => !v);
    } else {
      setSortKey(key);
      setSortAsc(false);
    }
  };

  const renderSortIcon = (key: SortKey) => {
    if (sortKey !== key) return <ArrowUpDown className="w-3 h-3 text-ink-muted/60" />;
    return sortAsc ? (
      <ArrowUp className="w-3 h-3 text-brand" />
    ) : (
      <ArrowDown className="w-3 h-3 text-brand" />
    );
  };

  return (
    <section className="rounded-xl bg-surface shadow-card overflow-hidden">
      {/* Toolbar */}
      <div className="px-4 py-3.5 border-b border-hairline flex flex-wrap items-center justify-between gap-2.5">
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

          {/* Pattern filter pills (low-saturation pastel capsules) */}
          <div className="flex flex-wrap items-center gap-1.5">
            <button
              type="button"
              onClick={() => setSelectedPattern('ALL')}
              className={`px-3 py-1 rounded-full text-[11px] font-medium transition-all cursor-pointer ${
                selectedPattern === 'ALL'
                  ? 'bg-ink text-white font-semibold'
                  : 'bg-subtle text-ink-secondary hover:text-ink'
              }`}
            >
              全部 <span className="font-mono tabular-nums">({run.results.length})</span>
            </button>
            {patterns.map((tag) => {
              const active = selectedPattern === tag;
              const badgeClass =
                PATTERN_BADGE_CLASSES[tag] || 'bg-subtle text-ink-secondary';
              return (
                <button
                  key={tag}
                  type="button"
                  onClick={() => setSelectedPattern(active ? 'ALL' : tag)}
                  className={`px-3 py-1 rounded-full text-[11px] font-medium transition-all cursor-pointer ${badgeClass} ${
                    active
                      ? 'ring-1 ring-current font-semibold'
                      : 'opacity-80 hover:opacity-100'
                  }`}
                >
                  {tag}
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
                onClick={() => downloadRunCsv(run)}
                className="inline-flex items-center gap-1.5 h-8 px-3 rounded-lg text-xs font-medium bg-surface hover:bg-row-hover text-ink-secondary hover:text-ink border border-control transition-colors cursor-pointer"
              >
                <Download className="w-3.5 h-3.5" />
                导出 CSV
              </button>
              <button
                type="button"
                onClick={() => downloadRunCodes(run)}
                className="inline-flex items-center gap-1.5 h-8 px-3 rounded-lg text-xs font-medium bg-surface hover:bg-row-hover text-ink-secondary hover:text-ink border border-control transition-colors cursor-pointer"
              >
                <FileText className="w-3.5 h-3.5" />
                导出代码
              </button>
            </>
          ) : (
            <>
              <a
                href={api.getExportUrl(run.id, 'csv')}
                className="inline-flex items-center gap-1.5 h-8 px-3 rounded-lg text-xs font-medium bg-surface hover:bg-row-hover text-ink-secondary hover:text-ink border border-control transition-colors"
              >
                <Download className="w-3.5 h-3.5" />
                导出 CSV
              </a>

              <a
                href={api.getExportUrl(run.id, 'codes')}
                className="inline-flex items-center gap-1.5 h-8 px-3 rounded-lg text-xs font-medium bg-surface hover:bg-row-hover text-ink-secondary hover:text-ink border border-control transition-colors"
              >
                <FileText className="w-3.5 h-3.5" />
                导出代码
              </a>

              {run.market === 'us' && onOpenLongbridgeSync && (
                <button
                  type="button"
                  onClick={onOpenLongbridgeSync}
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

      {/* Data Table */}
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
              {hasSetupMetrics && (
                <th
                  className="py-3 px-3.5 text-right cursor-pointer hover:text-ink select-none"
                  onClick={() => toggleSort('setup_score')}
                >
                  <span className="inline-flex items-center justify-end gap-1">
                    形态评分 {renderSortIcon('setup_score')}
                  </span>
                </th>
              )}
              {hasQualityMetrics && (
                <th
                  className="py-3 px-3.5 text-right cursor-pointer hover:text-ink select-none"
                  onClick={() => toggleSort('chart_quality_score')}
                >
                  <span className="inline-flex items-center justify-end gap-1">
                    画质 {renderSortIcon('chart_quality_score')}
                  </span>
                </th>
              )}
              {isStage2 && (
                <th
                  className="py-3 px-3.5 text-right cursor-pointer hover:text-ink select-none"
                  onClick={() => toggleSort('rs_score')}
                >
                  <span className="inline-flex items-center justify-end gap-1">
                    RS评分 {renderSortIcon('rs_score')}
                  </span>
                </th>
              )}
              {hasAlignedDays && (
                <th
                  className="py-3 px-3.5 text-right cursor-pointer hover:text-ink select-none"
                  onClick={() => toggleSort('aligned_days')}
                >
                  <span className="inline-flex items-center justify-end gap-1">
                    齐头天数 {renderSortIcon('aligned_days')}
                  </span>
                </th>
              )}
              {isStage2 && (
                <th
                  className="py-3 px-3.5 text-right cursor-pointer hover:text-ink select-none"
                  onClick={() => toggleSort('pct_from_52w_high')}
                >
                  <span className="inline-flex items-center justify-end gap-1">
                    距52周高 {renderSortIcon('pct_from_52w_high')}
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
              <th className="py-3 px-3.5 text-right">
                {hasStructStop ? '结构止损' : '7%止损价'}
              </th>
              <th className="py-3 px-3.5 text-center">操作</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-[#F1F3F5] text-xs bg-surface">
            {filteredRows.length === 0 ? (
              <tr>
                <td colSpan={18} className="py-12 text-center text-ink-muted">
                  没有符合当前过滤条件的标的
                </td>
              </tr>
            ) : (
              filteredRows.map((row, idx) => {
                const code = String(row.code || row.symbol || '');
                const chg = Number(row.change_pct ?? 0);
                const chgClass = chg > 0 ? upColor : chg < 0 ? downColor : 'text-ink-secondary';
                const mcap = isAshare ? row.market_cap_yi : row.market_cap_b;
                const checked = selectedCodes.has(code);
                const badgeClass =
                  PATTERN_BADGE_CLASSES[row.pattern_tag] || 'bg-subtle text-ink-secondary';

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
                      <div className="font-mono font-semibold text-ink leading-tight">{code}</div>
                      <div className="text-[11px] text-ink-secondary truncate max-w-[140px] leading-tight mt-0.5">
                        {row.name}
                      </div>
                    </td>
                    <td className="py-3 px-3.5 text-right">
                      <AppearanceBadge
                        stats={row.appearance_30d}
                        onClick={onInspectAppearance ? () => onInspectAppearance(row) : undefined}
                      />
                    </td>
                    <td className="py-3 px-3.5 text-ink-secondary whitespace-nowrap">
                      {String((isAshare ? row.board : row.exchange) || '—')}
                    </td>
                    <td className="py-3 px-3.5 text-right font-mono font-semibold tabular-nums text-ink">
                      {typeof row.close === 'number' ? row.close.toFixed(2) : '—'}
                    </td>
                    {/* Change %: pure text coloring, zero background fill */}
                    <td className={`py-3 px-3.5 text-right font-mono font-medium tabular-nums ${chgClass}`}>
                      {chg > 0 ? `+${chg.toFixed(2)}%` : `${chg.toFixed(2)}%`}
                    </td>
                    {hasSetupMetrics && (
                      <td className="py-3 px-3.5 text-right font-mono font-semibold tabular-nums text-brand">
                        {typeof row.setup_score === 'number' ? row.setup_score.toFixed(1) : '—'}
                      </td>
                    )}
                    {hasQualityMetrics && (
                      <td
                        className={`py-3 px-3.5 text-right font-mono tabular-nums ${
                          typeof row.chart_quality_score === 'number'
                            ? row.chart_quality_score >= 78
                              ? 'text-emerald font-medium'
                              : row.chart_quality_score >= 60
                                ? 'text-ink-secondary'
                                : 'text-ochre'
                            : 'text-ink-muted'
                        }`}
                        title={
                          typeof row.overhead_supply_pct === 'number'
                            ? `上方套牢占比 ${row.overhead_supply_pct.toFixed(0)}%`
                            : undefined
                        }
                      >
                        {typeof row.chart_quality_score === 'number'
                          ? row.chart_quality_score.toFixed(0)
                          : '—'}
                      </td>
                    )}
                    {isStage2 && (
                      <td className="py-3 px-3.5 text-right font-mono font-medium tabular-nums text-ink">
                        {typeof row.rs_score === 'number' ? row.rs_score.toFixed(1) : '—'}
                      </td>
                    )}
                    {hasAlignedDays && (
                      <td className="py-3 px-3.5 text-right font-mono tabular-nums text-ink-secondary">
                        {typeof row.aligned_days === 'number' ? `${row.aligned_days}日` : '—'}
                      </td>
                    )}
                    {isStage2 && (
                      <td className="py-3 px-3.5 text-right font-mono tabular-nums text-ink-secondary">
                        {typeof row.pct_from_52w_high === 'number'
                          ? `${row.pct_from_52w_high.toFixed(1)}%`
                          : '—'}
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
                      <div className="flex flex-col gap-0.5">
                        {row.pattern_tag ? (
                          <span
                            className={`inline-flex items-center self-start whitespace-nowrap px-2.5 py-0.5 rounded-full text-[11px] font-medium ${badgeClass}`}
                          >
                            {row.pattern_tag}
                          </span>
                        ) : (
                          <span className="text-ink-muted">—</span>
                        )}
                        {row.setup_detail && (
                          <span
                            className="text-[10px] text-ink-muted truncate max-w-[240px]"
                            title={String(row.setup_detail)}
                          >
                            {String(row.setup_detail)}
                          </span>
                        )}
                      </div>
                    </td>
                    <td className="py-3 px-3.5 text-right font-mono tabular-nums">
                      {typeof row.stop_loss_struct === 'number' ? (
                        <div className="leading-tight">
                          <div className="text-crimson font-medium">
                            {row.stop_loss_struct.toFixed(2)}
                          </div>
                          {typeof row.stop_loss_7pct === 'number' && (
                            <div className="text-[10px] text-ink-muted">
                              7%:{row.stop_loss_7pct.toFixed(2)}
                            </div>
                          )}
                        </div>
                      ) : (
                        <span className="text-crimson">
                          {typeof row.stop_loss_7pct === 'number'
                            ? row.stop_loss_7pct.toFixed(2)
                            : '—'}
                        </span>
                      )}
                    </td>
                    <td className="py-3 px-3.5 text-center whitespace-nowrap">
                      <div className="inline-flex items-center gap-1.5">
                        {!staticMode && onAddStocksToTheme && (
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              onAddStocksToTheme([{ symbol: code, name: String(row.name || code) }]);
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
  );
};
