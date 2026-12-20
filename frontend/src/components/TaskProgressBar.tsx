import React, { useState } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Loader2,
  Terminal,
  XCircle,
} from 'lucide-react';
import {
  FALLBACK_STRATEGIES,
  getStrategyShortName,
  type StrategyInfo,
  type TaskStatus,
} from '../types/screener';

interface TaskProgressBarProps {
  task: TaskStatus;
  strategies?: StrategyInfo[];
  onDismiss?: () => void;
}

export const TaskProgressBar: React.FC<TaskProgressBarProps> = ({
  task,
  strategies = FALLBACK_STRATEGIES,
  onDismiss,
}) => {
  const [showLogs, setShowLogs] = useState(true);

  const isRunning = task.status === 'running';
  const isDone = task.status === 'completed';
  const isFailed = task.status === 'failed';
  const isBatch = Boolean(task.is_batch || (task.strategies && task.strategies.length > 1));
  const taskStrategies = task.strategies && task.strategies.length > 0 ? task.strategies : [task.strategy];

  const barColor = isRunning
    ? 'bg-brand'
    : isDone
      ? 'bg-emerald'
      : isFailed
        ? 'bg-crimson'
        : 'bg-ochre';

  const titleLabel = isBatch
    ? `批量选股 (${taskStrategies.length} 策略)`
    : getStrategyShortName(task.strategy, strategies);

  return (
    <div className="rounded-xl bg-surface p-4 shadow-card transition-colors">
      <div className="flex flex-wrap items-center justify-between gap-2 mb-2.5">
        <div className="flex items-center gap-2">
          {isRunning && <Loader2 className="w-4 h-4 text-brand animate-spin" />}
          {isDone && <CheckCircle2 className="w-4 h-4 text-emerald" />}
          {isFailed && <AlertCircle className="w-4 h-4 text-crimson" />}
          {!isRunning && !isDone && !isFailed && <XCircle className="w-4 h-4 text-ochre" />}
          <span className="text-xs font-semibold text-ink">
            {task.market === 'ashare' ? 'A 股' : '美股'} · {titleLabel} — {task.stage}
          </span>
        </div>

        <div className="flex items-center gap-4 text-xs font-mono tabular-nums text-ink-secondary">
          {task.total > 0 && (
            <span>
              扫描 <strong className="text-ink font-semibold">{task.done}</strong>/{task.total}
            </span>
          )}
          <span>
            {isBatch ? '去重命中' : '命中'}{' '}
            <strong className="text-brand font-semibold">{task.kept}</strong>
          </span>
          <span>
            耗时 <strong className="text-ink font-semibold">{task.elapsed_sec.toFixed(1)}s</strong>
          </span>
          <span className="font-semibold text-brand">{task.progress.toFixed(0)}%</span>

          <button
            type="button"
            onClick={() => setShowLogs((v) => !v)}
            className="inline-flex items-center gap-1 font-sans text-[11px] font-medium text-ink-secondary hover:text-ink cursor-pointer"
          >
            <Terminal className="w-3.5 h-3.5" />
            日志
            {showLogs ? <ChevronUp className="w-3 h-3" /> : <ChevronDown className="w-3 h-3" />}
          </button>

          {!isRunning && onDismiss && (
            <button
              type="button"
              onClick={onDismiss}
              className="font-sans text-[11px] font-medium text-ink-muted hover:text-ink cursor-pointer"
            >
              关闭
            </button>
          )}
        </div>
      </div>

      {/* Live Per-Strategy Hit Counts (for Batch Mode) */}
      {isBatch && taskStrategies.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5 mb-2.5">
          {taskStrategies.map((sid) => {
            const cnt = task.strategy_counts?.[sid] ?? 0;
            return (
              <span
                key={sid}
                className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-md bg-subtle text-[11px] text-ink-secondary"
              >
                <span className="font-medium text-ink">
                  {getStrategyShortName(sid, strategies)}
                </span>
                <span className="font-mono tabular-nums text-ink-muted">{cnt} 只</span>
              </span>
            );
          })}
        </div>
      )}

      {/* Progress Bar */}
      <div className="h-2 w-full rounded-full bg-subtle overflow-hidden">
        <div
          className={`h-full rounded-full transition-all duration-300 ${barColor}`}
          style={{ width: `${Math.min(100, Math.max(2, task.progress))}%` }}
        />
      </div>

      {task.error && (
        <div className="mt-2.5 text-xs text-crimson bg-crimson-bg rounded-lg px-3 py-2">
          {task.error}
        </div>
      )}

      {showLogs && task.logs.length > 0 && (
        <div className="mt-3 rounded-lg bg-canvas p-3 max-h-36 overflow-y-auto font-mono text-[11px] leading-relaxed text-ink-secondary space-y-0.5">
          {task.logs.map((line, i) => (
            <div key={i} className="whitespace-pre-wrap break-all">
              {line}
            </div>
          ))}
        </div>
      )}
    </div>
  );
};
