import React, { useEffect, useMemo, useState } from 'react';
import {
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  CandlestickChart,
  Download,
  FileText,
  FolderPlus,
  Palette,
  Plus,
  Search,
  Send,
} from 'lucide-react';
import { api } from '../api/client';
import type { ColorScheme, RunDetail, StockRow } from '../types/screener';

interface ResultsTableProps {
  run: RunDetail;
  colorScheme: ColorScheme;
  onToggleColorScheme: () => void;
  onSelectStock: (stock: StockRow) => void;
  onOpenLongbridgeSync: () => void;
  onAddStocksToTheme: (stocks: { symbol: string; name: string }[]) => void;
}

type SortKey =
  | 'close'
  | 'change_pct'
  | 'rs_score'
  | 'aligned_days'
  | 'pct_from_52w_high'
  | 'relative_volume_10d'
  | 'market_cap'
  | 'dist_sma10_pct';

const PATTERN_BADGE_STYLE: Record<string, string> = {
  涨停突破: 'bg-rose-500/20 text-rose-300 border-rose-500/40',
  放量突破: 'bg-amber-500/20 text-amber-300 border-amber-500/40',
  '缩量整理(VCP潜力)': 'bg-cyan-500/20 text-cyan-300 border-cyan-500/40',
  回踩10日线: 'bg-violet-500/20 text-violet-300 border-violet-500/40',
  第二阶段多头: 'bg-emerald-500/20 text-emerald-300 border-emerald-500/40',
};

export const ResultsTable: React.FC<ResultsTableProps> = ({
  run,
  colorScheme,
  onToggleColorScheme,
  onSelectStock,
  onOpenLongbridgeSync,
  onAddStocksToTheme,
}) => {
  const [search, setSearch] = useState('');
  const [selectedPattern, setSelectedPattern] = useState<string>('ALL');
  const [selectedBoard, setSelectedBoard] = useState<string>('ALL');
  const [sortKey, setSortKey] = useState<SortKey>(
    run.strategy === 'stage2' ? 'rs_score' : 'relative_volume_10d',
  );
  const [sortAsc, setSortAsc] = useState(false);
  const [selectedCodes, setSelectedCodes] = useState<Set<string>>(new Set());

  useEffect(() => {
    setSelectedCodes(new Set());
  }, [run.id]);

  const isAshare = run.market === 'ashare';
  const isStage2 = run.strategy === 'stage2';

  const upColor = colorScheme === 'cn' ? 'text-rose-400' : 'text-emerald-400';
  const downColor = colorScheme === 'cn' ? 'text-emerald-400' : 'text-rose-400';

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
      if (kw) {
        const code = String(row.code || row.symbol || '').toLowerCase();
        const name = String(row.name || '').toLowerCase();
        if (!code.includes(kw) && !name.includes(kw)) return false;
      }
      return true;
    });

    const getVal = (row: StockRow, key: SortKey): number => {
      if (key === 'market_cap') {
        const v = isAshare ? row.market_cap_yi : row.market_cap_b;
        return typeof v === 'number' ? v : -1e9;
      }
      const v = row[key];
      return typeof v === 'number' ? v : -1e9;
    };

    return [...list].sort((a, b) => {
      const diff = getVal(a, sortKey) - getVal(b, sortKey);
      return sortAsc ? diff : -diff;
    });
  }, [run.results, search, selectedPattern, selectedBoard, sortKey, sortAsc, isAshare]);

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
    if (chosen.length > 0) {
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
    if (sortKey !== key) return <ArrowUpDown className="w-3 h-3 text-slate-600" />;
    return sortAsc ? (
      <ArrowUp className="w-3 h-3 text-indigo-400" />
    ) : (
      <ArrowDown className="w-3 h-3 text-indigo-400" />
    );
  };

  return (
    <section className="rounded-xl border border-slate-800/80 bg-slate-900/70 overflow-hidden">
      {/* Toolbar */}
      <div className="p-4 border-b border-slate-800/80 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2.5">
          <div className="relative">
            <Search className="w-3.5 h-3.5 text-slate-500 absolute left-2.5 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              placeholder="搜索代码或名称..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="pl-8 pr-3 py-1.5 w-48 rounded-lg bg-slate-950 border border-slate-700/80 text-xs text-slate-100 placeholder:text-slate-500 focus:border-indigo-500 focus:outline-none"
            />
          </div>

          {boards.length > 0 && (
            <select
              value={selectedBoard}
              onChange={(e) => setSelectedBoard(e.target.value)}
              className="rounded-lg bg-slate-950 border border-slate-700/80 px-2.5 py-1.5 text-xs text-slate-200 focus:border-indigo-500 focus:outline-none"
            >
              <option value="ALL">全部{isAshare ? '板块' : '交易所'}</option>
              {boards.map((b) => (
                <option key={b} value={b}>
                  {b}
                </option>
              ))}
            </select>
          )}

          {/* Pattern filter pills */}
          <div className="flex flex-wrap items-center gap-1.5">
            <button
              type="button"
              onClick={() => setSelectedPattern('ALL')}
              className={`px-2.5 py-1 rounded-full text-[11px] font-medium border transition-colors ${
                selectedPattern === 'ALL'
                  ? 'bg-indigo-500/20 text-indigo-200 border-indigo-500/40'
                  : 'bg-slate-950 text-slate-400 border-slate-800 hover:text-slate-200'
              }`}
            >
              全部 ({run.results.length})
            </button>
            {patterns.map((tag) => (
              <button
                key={tag}
                type="button"
                onClick={() => setSelectedPattern(tag === selectedPattern ? 'ALL' : tag)}
                className={`px-2.5 py-1 rounded-full text-[11px] font-medium border transition-colors ${
                  selectedPattern === tag
                    ? PATTERN_BADGE_STYLE[tag] || 'bg-indigo-500/20 text-indigo-200 border-indigo-500/40'
                    : 'bg-slate-950 text-slate-400 border-slate-800 hover:text-slate-200'
                }`}
              >
                {tag}
              </button>
            ))}
          </div>
        </div>

        {/* Right Actions */}
        <div className="flex flex-wrap items-center gap-2">
          {selectedCodes.size > 0 && (
            <button
              type="button"
              onClick={handleBatchAddSelected}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-indigo-600 hover:bg-indigo-500 text-white shadow-sm cursor-pointer"
            >
              <FolderPlus className="w-3.5 h-3.5" />
              批量加入主题 ({selectedCodes.size})
            </button>
          )}

          <button
            type="button"
            onClick={onToggleColorScheme}
            title="切换红涨绿跌 / 绿涨红跌"
            className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs bg-slate-800/80 hover:bg-slate-800 text-slate-300 border border-slate-700/80 cursor-pointer"
          >
            <Palette className="w-3.5 h-3.5 text-slate-400" />
            {colorScheme === 'cn' ? '红涨绿跌' : '绿涨红跌'}
          </button>

          <a
            href={api.getExportUrl(run.id, 'csv')}
            className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs bg-slate-800/80 hover:bg-slate-800 text-slate-200 border border-slate-700/80"
          >
            <Download className="w-3.5 h-3.5 text-cyan-400" />
            导出 CSV
          </a>

          <a
            href={api.getExportUrl(run.id, 'codes')}
            className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs bg-slate-800/80 hover:bg-slate-800 text-slate-200 border border-slate-700/80"
          >
            <FileText className="w-3.5 h-3.5 text-indigo-400" />
            导出代码
          </a>

          {run.market === 'us' && (
            <button
              type="button"
              onClick={onOpenLongbridgeSync}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-emerald-600 hover:bg-emerald-500 text-white shadow-sm cursor-pointer"
            >
              <Send className="w-3.5 h-3.5" />
              同步到长桥自选
            </button>
          )}
        </div>
      </div>

      {/* Table */}
      <div className="overflow-x-auto">
        <table className="w-full text-left border-collapse">
          <thead>
            <tr className="border-b border-slate-800/80 bg-slate-950/60 text-[11px] font-semibold text-slate-400 whitespace-nowrap">
              <th className="py-2.5 px-3 w-8">
                <input
                  type="checkbox"
                  checked={allFilteredSelected}
                  onChange={toggleSelectAllFiltered}
                  title="全选当前列表"
                  className="rounded border-slate-600 bg-slate-950 text-indigo-500 focus:ring-0 cursor-pointer"
                />
              </th>
              <th className="py-2.5 px-3">#</th>
              <th className="py-2.5 px-3">代码 / 名称</th>
              <th className="py-2.5 px-3">{isAshare ? '板块' : '交易所'}</th>
              <th
                className="py-2.5 px-3 text-right cursor-pointer hover:text-slate-200"
                onClick={() => toggleSort('close')}
              >
                <span className="inline-flex items-center gap-1">
                  收盘价 {renderSortIcon('close')}
                </span>
              </th>
              <th
                className="py-2.5 px-3 text-right cursor-pointer hover:text-slate-200"
                onClick={() => toggleSort('change_pct')}
              >
                <span className="inline-flex items-center gap-1">
                  涨跌幅 {renderSortIcon('change_pct')}
                </span>
              </th>
              {isStage2 && (
                <th
                  className="py-2.5 px-3 text-right cursor-pointer hover:text-slate-200"
                  onClick={() => toggleSort('rs_score')}
                >
                  <span className="inline-flex items-center gap-1">
                    RS评分 {renderSortIcon('rs_score')}
                  </span>
                </th>
              )}
              {isStage2 && (
                <th
                  className="py-2.5 px-3 text-right cursor-pointer hover:text-slate-200"
                  onClick={() => toggleSort('aligned_days')}
                >
                  <span className="inline-flex items-center gap-1">
                    齐头天数 {renderSortIcon('aligned_days')}
                  </span>
                </th>
              )}
              {isStage2 && (
                <th
                  className="py-2.5 px-3 text-right cursor-pointer hover:text-slate-200"
                  onClick={() => toggleSort('pct_from_52w_high')}
                >
                  <span className="inline-flex items-center gap-1">
                    距52周高 {renderSortIcon('pct_from_52w_high')}
                  </span>
                </th>
              )}
              <th
                className="py-2.5 px-3 text-right cursor-pointer hover:text-slate-200"
                onClick={() => toggleSort('relative_volume_10d')}
              >
                <span className="inline-flex items-center gap-1">
                  10日量比 {renderSortIcon('relative_volume_10d')}
                </span>
              </th>
              <th
                className="py-2.5 px-3 text-right cursor-pointer hover:text-slate-200"
                onClick={() => toggleSort('dist_sma10_pct')}
              >
                <span className="inline-flex items-center gap-1">
                  偏离MA10 {renderSortIcon('dist_sma10_pct')}
                </span>
              </th>
              <th
                className="py-2.5 px-3 text-right cursor-pointer hover:text-slate-200"
                onClick={() => toggleSort('market_cap')}
              >
                <span className="inline-flex items-center gap-1">
                  市值({isAshare ? '亿' : 'B'}) {renderSortIcon('market_cap')}
                </span>
              </th>
              <th className="py-2.5 px-3">形态标签</th>
              <th className="py-2.5 px-3 text-right">7%止损价</th>
              <th className="py-2.5 px-3 text-center">操作</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-800/60 text-xs">
            {filteredRows.length === 0 ? (
              <tr>
                <td colSpan={15} className="py-12 text-center text-slate-500">
                  没有符合当前过滤条件的标的
                </td>
              </tr>
            ) : (
              filteredRows.map((row, idx) => {
                const code = String(row.code || row.symbol || '');
                const chg = Number(row.change_pct ?? 0);
                const chgClass = chg > 0 ? upColor : chg < 0 ? downColor : 'text-slate-300';
                const mcap = isAshare ? row.market_cap_yi : row.market_cap_b;

                return (
                  <tr
                    key={`${code}-${idx}`}
                    onClick={() => onSelectStock(row)}
                    className="hover:bg-indigo-500/10 cursor-pointer transition-colors"
                  >
                    <td
                      className="py-2.5 px-3"
                      onClick={(e) => e.stopPropagation()}
                    >
                      <input
                        type="checkbox"
                        checked={selectedCodes.has(code)}
                        onChange={() => toggleSelectCode(code)}
                        className="rounded border-slate-600 bg-slate-950 text-indigo-500 focus:ring-0 cursor-pointer"
                      />
                    </td>
                    <td className="py-2.5 px-3 tabular-nums text-slate-500">{idx + 1}</td>
                    <td className="py-2.5 px-3">
                      <div className="font-mono font-semibold text-slate-100">{code}</div>
                      <div className="text-[11px] text-slate-400 truncate max-w-[150px]">
                        {row.name}
                      </div>
                    </td>
                    <td className="py-2.5 px-3 text-slate-400">
                      {String((isAshare ? row.board : row.exchange) || '—')}
                    </td>
                    <td className="py-2.5 px-3 text-right font-semibold tabular-nums text-slate-100">
                      {typeof row.close === 'number' ? row.close.toFixed(2) : '—'}
                    </td>
                    <td className={`py-2.5 px-3 text-right font-semibold tabular-nums ${chgClass}`}>
                      {chg > 0 ? `+${chg.toFixed(2)}%` : `${chg.toFixed(2)}%`}
                    </td>
                    {isStage2 && (
                      <td className="py-2.5 px-3 text-right font-semibold tabular-nums text-amber-300">
                        {typeof row.rs_score === 'number' ? row.rs_score.toFixed(1) : '—'}
                      </td>
                    )}
                    {isStage2 && (
                      <td className="py-2.5 px-3 text-right tabular-nums text-cyan-300">
                        {typeof row.aligned_days === 'number' ? `${row.aligned_days}日` : '—'}
                      </td>
                    )}
                    {isStage2 && (
                      <td className="py-2.5 px-3 text-right tabular-nums text-slate-300">
                        {typeof row.pct_from_52w_high === 'number'
                          ? `${row.pct_from_52w_high.toFixed(1)}%`
                          : '—'}
                      </td>
                    )}
                    <td className="py-2.5 px-3 text-right tabular-nums text-slate-200">
                      {typeof row.relative_volume_10d === 'number'
                        ? row.relative_volume_10d.toFixed(2)
                        : '—'}
                    </td>
                    <td className="py-2.5 px-3 text-right tabular-nums text-slate-300">
                      {typeof row.dist_sma10_pct === 'number'
                        ? `${row.dist_sma10_pct > 0 ? '+' : ''}${row.dist_sma10_pct.toFixed(2)}%`
                        : '—'}
                    </td>
                    <td className="py-2.5 px-3 text-right tabular-nums text-slate-300">
                      {typeof mcap === 'number' ? mcap.toFixed(1) : '—'}
                    </td>
                    <td className="py-2.5 px-3 whitespace-nowrap">
                      <span
                        className={`inline-block whitespace-nowrap px-2 py-0.5 rounded-full text-[11px] font-medium border ${
                          PATTERN_BADGE_STYLE[row.pattern_tag] ||
                          'bg-slate-800 text-slate-300 border-slate-700'
                        }`}
                      >
                        {row.pattern_tag || '—'}
                      </span>
                    </td>
                    <td className="py-2.5 px-3 text-right tabular-nums text-rose-300">
                      {typeof row.stop_loss_7pct === 'number' ? row.stop_loss_7pct.toFixed(2) : '—'}
                    </td>
                    <td className="py-2.5 px-3 text-center whitespace-nowrap">
                      <div className="inline-flex items-center gap-1.5">
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            onAddStocksToTheme([{ symbol: code, name: String(row.name || code) }]);
                          }}
                          className="inline-flex items-center gap-0.5 px-2 py-1 rounded-md bg-slate-800/80 hover:bg-emerald-500/25 text-[11px] text-emerald-300 border border-slate-700/70 transition-colors cursor-pointer"
                          title="加入细分主题"
                        >
                          <Plus className="w-3 h-3" />
                          主题
                        </button>
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            onSelectStock(row);
                          }}
                          className="p-1.5 rounded-md bg-slate-800/80 hover:bg-indigo-500/30 text-indigo-300 transition-colors cursor-pointer"
                          title="查看交互式 K 线与多均线"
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
