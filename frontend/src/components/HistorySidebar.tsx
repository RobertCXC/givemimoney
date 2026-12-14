import React from 'react';
import { Clock, History, Trash2, TrendingUp } from 'lucide-react';
import type { RunSummary } from '../types/screener';

interface HistorySidebarProps {
  runs: RunSummary[];
  selectedRunId: number | null;
  onSelectRun: (runId: number) => void;
  onDeleteRun: (runId: number) => void;
}

function formatShortTime(iso: string): string {
  try {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso.slice(0, 16);
    const mm = String(d.getMonth() + 1).padStart(2, '0');
    const dd = String(d.getDate()).padStart(2, '0');
    const hh = String(d.getHours()).padStart(2, '0');
    const mi = String(d.getMinutes()).padStart(2, '0');
    return `${mm}-${dd} ${hh}:${mi}`;
  } catch {
    return iso.slice(0, 16);
  }
}

export const HistorySidebar: React.FC<HistorySidebarProps> = ({
  runs,
  selectedRunId,
  onSelectRun,
  onDeleteRun,
}) => {
  return (
    <aside className="w-72 shrink-0 border-r border-slate-800/80 bg-slate-900/60 flex flex-col h-full">
      <div className="px-4 py-4 border-b border-slate-800/80 flex items-center gap-2.5">
        <div className="w-8 h-8 rounded-lg bg-gradient-to-br from-indigo-500 to-cyan-500 flex items-center justify-center shadow-lg shadow-indigo-500/20">
          <TrendingUp className="w-4 h-4 text-white" />
        </div>
        <div>
          <h1 className="text-sm font-bold tracking-wide text-slate-100">GiveMiMoney</h1>
          <p className="text-[11px] text-slate-400">趋势模板 · 量化选股看板</p>
        </div>
      </div>

      <div className="px-4 py-2.5 flex items-center justify-between border-b border-slate-800/60">
        <span className="text-xs font-medium text-slate-400 flex items-center gap-1.5">
          <History className="w-3.5 h-3.5" />
          历史运行记录 ({runs.length})
        </span>
      </div>

      <div className="flex-1 overflow-y-auto p-2 space-y-1.5">
        {runs.length === 0 ? (
          <div className="text-center py-10 px-4 text-xs text-slate-500">
            暂无历史记录，请在右侧配置参数并点击「开始选股」。
          </div>
        ) : (
          runs.map((run) => {
            const active = run.id === selectedRunId;
            return (
              <div
                key={run.id}
                onClick={() => onSelectRun(run.id)}
                className={`group relative rounded-lg p-2.5 cursor-pointer transition-all border ${
                  active
                    ? 'bg-indigo-500/15 border-indigo-500/40 shadow-sm'
                    : 'bg-slate-900/40 border-transparent hover:bg-slate-800/70 hover:border-slate-700/60'
                }`}
              >
                <div className="flex items-center justify-between gap-2 mb-1.5">
                  <div className="flex items-center gap-1.5">
                    <span
                      className={`text-[10px] font-semibold px-1.5 py-0.5 rounded ${
                        run.market === 'ashare'
                          ? 'bg-rose-500/20 text-rose-300 border border-rose-500/30'
                          : 'bg-sky-500/20 text-sky-300 border border-sky-500/30'
                      }`}
                    >
                      {run.market === 'ashare' ? 'A股' : '美股'}
                    </span>
                    <span className="text-[11px] font-medium text-slate-200">
                      {run.strategy === 'stage2' ? 'Stage 2' : 'Livermore'}
                    </span>
                  </div>
                  <span className="text-xs font-bold tabular-nums text-emerald-400">
                    {run.result_count} 只
                  </span>
                </div>

                <div className="flex items-center justify-between text-[11px] text-slate-400">
                  <span className="flex items-center gap-1 tabular-nums">
                    <Clock className="w-3 h-3 text-slate-500" />
                    {formatShortTime(run.created_at)}
                  </span>
                  <span className="tabular-nums text-slate-500">
                    {run.duration_sec > 0 ? `${run.duration_sec.toFixed(1)}s` : 'CSV导入'}
                  </span>
                </div>

                <button
                  type="button"
                  title="删除记录"
                  onClick={(e) => {
                    e.stopPropagation();
                    onDeleteRun(run.id);
                  }}
                  className="opacity-0 group-hover:opacity-100 absolute top-2 right-2 p-1 rounded bg-slate-900/90 text-slate-400 hover:text-rose-400 hover:bg-slate-800 transition-opacity"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                </button>
              </div>
            );
          })
        )}
      </div>
    </aside>
  );
};
