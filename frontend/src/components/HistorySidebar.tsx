import React, { useMemo, useState } from 'react';
import {
  Clock,
  History,
  Layers,
  PanelLeftClose,
  PanelLeftOpen,
  Sparkles,
  Trash2,
} from 'lucide-react';
import {
  FALLBACK_STRATEGIES,
  getStrategyShortName,
  type BatchSummary,
  type RunSummary,
  type StrategyInfo,
} from '../types/screener';

export type HistorySelection =
  | { kind: 'batch'; id: number }
  | { kind: 'run'; id: number };

interface HistorySidebarProps {
  batches: BatchSummary[];
  standaloneRuns: RunSummary[];
  strategies?: StrategyInfo[];
  selection: HistorySelection | null;
  onSelectBatch: (batchId: number, initialTab?: 'resonance' | number) => void;
  onSelectRun: (runId: number) => void;
  onDeleteBatch: (batchId: number) => void;
  onDeleteRun: (runId: number) => void;
}

type HistoryEntry =
  | { kind: 'batch'; created_at: string; id: number; batch: BatchSummary }
  | { kind: 'run'; created_at: string; id: number; run: RunSummary };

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
  batches,
  standaloneRuns,
  strategies = FALLBACK_STRATEGIES,
  selection,
  onSelectBatch,
  onSelectRun,
  onDeleteBatch,
  onDeleteRun,
}) => {
  const [collapsed, setCollapsed] = useState(false);

  const timeline = useMemo<HistoryEntry[]>(() => {
    const items: HistoryEntry[] = [
      ...batches.map((b) => ({
        kind: 'batch' as const,
        created_at: b.created_at,
        id: b.id,
        batch: b,
      })),
      ...standaloneRuns.map((r) => ({
        kind: 'run' as const,
        created_at: r.created_at,
        id: r.id,
        run: r,
      })),
    ];
    return items.sort((a, b) => {
      const timeCmp = b.created_at.localeCompare(a.created_at);
      if (timeCmp !== 0) return timeCmp;
      if (a.kind !== b.kind) return a.kind === 'batch' ? -1 : 1;
      return b.id - a.id;
    });
  }, [batches, standaloneRuns]);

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
          {timeline.length}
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
            ({timeline.length})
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
        {timeline.length === 0 ? (
          <div className="text-center py-10 px-4 text-xs text-ink-muted leading-relaxed">
            暂无历史记录，请在右侧勾选策略并点击「开始在线选股」或「一键运行」。
          </div>
        ) : (
          timeline.map((entry) => {
            if (entry.kind === 'batch') {
              const batch = entry.batch;
              const active = selection?.kind === 'batch' && selection.id === batch.id;
              return (
                <div
                  key={`batch-${batch.id}`}
                  role="button"
                  tabIndex={0}
                  onClick={() => onSelectBatch(batch.id, 'resonance')}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' || e.key === ' ') {
                      e.preventDefault();
                      onSelectBatch(batch.id, 'resonance');
                    }
                  }}
                  className={`group relative rounded-lg px-3 py-2.5 cursor-pointer transition-colors overflow-hidden ${
                    active ? 'bg-brand-tint' : 'bg-transparent hover:bg-row-hover'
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
                          active ? 'bg-white/80 text-brand' : 'bg-subtle text-ink-secondary'
                        }`}
                      >
                        {batch.market === 'ashare' ? 'A股' : '美股'}
                      </span>
                      <span className="inline-flex items-center gap-1 text-xs font-semibold text-ink truncate">
                        <Layers className="w-3 h-3 text-ink-secondary shrink-0" />
                        批量 · {batch.strategies.length} 策略
                      </span>
                    </div>
                    <span
                      className={`text-xs font-mono font-semibold tabular-nums shrink-0 ${
                        active ? 'text-brand' : 'text-ink-secondary'
                      }`}
                    >
                      {batch.total_unique_count} 只
                    </span>
                  </div>

                  {/* Resonance & Per-Strategy Mini Chips */}
                  <div className="flex flex-wrap items-center gap-1 mb-1.5">
                    {batch.resonance_count > 0 && (
                      <span className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded text-[10px] font-mono font-semibold bg-emerald-bg text-emerald">
                        <Sparkles className="w-2.5 h-2.5" />
                        共振 {batch.resonance_count}
                      </span>
                    )}
                    {batch.runs.map((child) => (
                      <button
                        key={child.id}
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          onSelectBatch(batch.id, child.id);
                        }}
                        title={`直接查看 ${getStrategyShortName(child.strategy, strategies)} 明细`}
                        className={`inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[10px] font-mono transition-colors cursor-pointer ${
                          active
                            ? 'bg-white/80 text-ink-secondary hover:text-ink'
                            : 'bg-subtle text-ink-secondary hover:text-ink'
                        }`}
                      >
                        <span className="font-sans">
                          {getStrategyShortName(child.strategy, strategies)}
                        </span>
                        <span className="tabular-nums text-ink-muted">{child.result_count}</span>
                      </button>
                    ))}
                  </div>

                  <div className="flex items-center justify-between text-[11px] text-ink-muted font-mono tabular-nums">
                    <span className="flex items-center gap-1">
                      <Clock className="w-3 h-3 text-ink-muted" />
                      {formatShortTime(batch.created_at)}
                    </span>
                    <span>{batch.duration_sec > 0 ? `${batch.duration_sec.toFixed(1)}s` : '已缓存'}</span>
                  </div>

                  <button
                    type="button"
                    title="删除该批次记录"
                    aria-label={`删除批次 #${batch.id}`}
                    onClick={(e) => {
                      e.stopPropagation();
                      onDeleteBatch(batch.id);
                    }}
                    className="opacity-0 group-hover:opacity-100 focus:opacity-100 absolute top-2 right-2 p-1 rounded-md text-ink-muted hover:text-crimson hover:bg-white/80 transition-opacity cursor-pointer"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
              );
            }

            const run = entry.run;
            const active = selection?.kind === 'run' && selection.id === run.id;
            return (
              <div
                key={`run-${run.id}`}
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
                  active ? 'bg-brand-tint' : 'bg-transparent hover:bg-row-hover'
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
                        active ? 'bg-white/80 text-brand' : 'bg-subtle text-ink-secondary'
                      }`}
                    >
                      {run.market === 'ashare' ? 'A股' : '美股'}
                    </span>
                    <span
                      className={`text-xs truncate ${
                        active ? 'font-semibold text-ink' : 'font-medium text-ink'
                      }`}
                    >
                      {getStrategyShortName(run.strategy, strategies)}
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
