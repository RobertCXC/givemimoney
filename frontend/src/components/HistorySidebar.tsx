import React, { useState } from 'react';
import { Clock, History, PanelLeftClose, PanelLeftOpen, Trash2 } from 'lucide-react';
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
  const [collapsed, setCollapsed] = useState(false);

  if (collapsed) {
    return (
      <aside className="w-11 shrink-0 border-r border-hairline bg-surface flex flex-col items-center py-3 gap-3">
        <button
          type="button"
          onClick={() => setCollapsed(false)}
          title="展开运行历史"
          aria-label="展开运行历史"
          className="p-1.5 rounded-lg text-ink-secondary hover:text-ink hover:bg-subtle transition-colors cursor-pointer"
        >
          <PanelLeftOpen className="w-4 h-4" />
        </button>
        <span className="text-[11px] font-mono tabular-nums text-ink-muted">
          {runs.length}
        </span>
      </aside>
    );
  }

  return (
    <aside className="w-64 shrink-0 border-r border-hairline bg-surface flex flex-col h-full">
      <div className="h-11 px-3.5 flex items-center justify-between border-b border-hairline shrink-0">
        <span className="text-xs font-semibold text-ink flex items-center gap-1.5">
          <History className="w-3.5 h-3.5 text-brand" />
          运行历史
          <span className="text-[11px] font-mono font-medium tabular-nums text-ink-muted">
            ({runs.length})
          </span>
        </span>

        <button
          type="button"
          onClick={() => setCollapsed(true)}
          title="收起运行历史"
          aria-label="收起运行历史"
          className="p-1 rounded-lg text-ink-muted hover:text-ink hover:bg-subtle transition-colors cursor-pointer"
        >
          <PanelLeftClose className="w-3.5 h-3.5" />
        </button>
      </div>

      <div className="flex-1 overflow-y-auto p-2.5 space-y-1.5">
        {runs.length === 0 ? (
          <div className="text-center py-10 px-4 text-xs text-ink-muted leading-relaxed">
            暂无历史记录，请在右侧配置参数并点击「开始在线选股」。
          </div>
        ) : (
          runs.map((run) => {
            const active = run.id === selectedRunId;
            return (
              <div
                key={run.id}
                role="button"
                tabIndex={0}
                onClick={() => onSelectRun(run.id)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault();
                    onSelectRun(run.id);
                  }
                }}
                className={`group relative rounded-lg px-3 py-2.5 cursor-pointer transition-colors overflow-hidden ${
                  active
                    ? 'bg-brand-tint'
                    : 'bg-transparent hover:bg-row-hover'
                }`}
              >
                {active && (
                  <span
                    className="absolute left-0 top-1.5 bottom-1.5 w-[3px] rounded-r bg-brand"
                    aria-hidden="true"
                  />
                )}

                <div className="flex items-center justify-between gap-2 mb-1.5 pr-5">
                  <div className="flex items-center gap-1.5 min-w-0">
                    <span
                      className={`text-[10px] font-mono font-medium px-1.5 py-0.5 rounded-md shrink-0 ${
                        active
                          ? 'bg-white/80 text-brand'
                          : 'bg-subtle text-ink-secondary'
                      }`}
                    >
                      {run.market === 'ashare' ? 'A股' : '美股'}
                    </span>
                    <span
                      className={`text-xs truncate ${
                        active ? 'font-semibold text-ink' : 'font-medium text-ink'
                      }`}
                    >
                      {run.strategy === 'stage2' ? 'Stage 2' : 'Livermore'}
                    </span>
                  </div>
                  <span
                    className={`text-xs font-mono font-semibold tabular-nums shrink-0 ${
                      active ? 'text-brand' : 'text-ink-secondary'
                    }`}
                  >
                    {run.result_count} 只
                  </span>
                </div>

                <div className="flex items-center justify-between text-[11px] text-ink-muted font-mono tabular-nums">
                  <span className="flex items-center gap-1">
                    <Clock className="w-3 h-3 text-ink-muted" />
                    {formatShortTime(run.created_at)}
                  </span>
                  <span>
                    {run.duration_sec > 0 ? `${run.duration_sec.toFixed(1)}s` : 'CSV导入'}
                  </span>
                </div>

                <button
                  type="button"
                  title="删除记录"
                  aria-label={`删除记录 #${run.id}`}
                  onClick={(e) => {
                    e.stopPropagation();
                    onDeleteRun(run.id);
                  }}
                  className="opacity-0 group-hover:opacity-100 focus:opacity-100 absolute top-2 right-2 p-1 rounded-md text-ink-muted hover:text-crimson hover:bg-white/80 transition-opacity cursor-pointer"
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
