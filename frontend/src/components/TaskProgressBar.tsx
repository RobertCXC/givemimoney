import React, { useState } from 'react';
import { AlertCircle, CheckCircle2, ChevronDown, ChevronUp, Loader2, Terminal, XCircle } from 'lucide-react';
import type { TaskStatus } from '../types/screener';

interface TaskProgressBarProps {
  task: TaskStatus;
  onDismiss?: () => void;
}

export const TaskProgressBar: React.FC<TaskProgressBarProps> = ({ task, onDismiss }) => {
  const [showLogs, setShowLogs] = useState(true);

  const isRunning = task.status === 'running';
  const isDone = task.status === 'completed';
  const isFailed = task.status === 'failed';
  const isCancelled = task.status === 'cancelled';

  const borderClass = isRunning
    ? 'border-indigo-500/40 bg-indigo-950/20'
    : isDone
      ? 'border-emerald-500/40 bg-emerald-950/20'
      : isFailed
        ? 'border-rose-500/40 bg-rose-950/20'
        : 'border-amber-500/40 bg-amber-950/20';

  const barColor = isRunning
    ? 'bg-gradient-to-r from-indigo-500 to-cyan-400'
    : isDone
      ? 'bg-emerald-500'
      : isFailed
        ? 'bg-rose-500'
        : 'bg-amber-500';

  return (
    <div className={`rounded-xl border p-4 transition-all ${borderClass}`}>
      <div className="flex flex-wrap items-center justify-between gap-2 mb-2.5">
        <div className="flex items-center gap-2">
          {isRunning && <Loader2 className="w-4 h-4 text-indigo-400 animate-spin" />}
          {isDone && <CheckCircle2 className="w-4 h-4 text-emerald-400" />}
          {isFailed && <AlertCircle className="w-4 h-4 text-rose-400" />}
          {isCancelled && <XCircle className="w-4 h-4 text-amber-400" />}
          <span className="text-xs font-semibold text-slate-100">
            {task.market === 'ashare' ? 'A股' : '美股'} ·{' '}
            {task.strategy === 'stage2' ? 'Stage 2' : 'Livermore'} — {task.stage}
          </span>
        </div>

        <div className="flex items-center gap-4 text-xs tabular-nums text-slate-300">
          {task.total > 0 && (
            <span>
              扫描：<strong className="text-slate-100">{task.done}</strong> / {task.total}
            </span>
          )}
          <span>
            命中：<strong className="text-emerald-400">{task.kept}</strong>
          </span>
          <span>
            耗时：<strong className="text-slate-100">{task.elapsed_sec.toFixed(1)}s</strong>
          </span>
          <span className="font-bold text-indigo-300">{task.progress.toFixed(0)}%</span>

          <button
            type="button"
            onClick={() => setShowLogs((v) => !v)}
            className="inline-flex items-center gap-1 text-[11px] text-slate-400 hover:text-slate-200"
          >
            <Terminal className="w-3.5 h-3.5" />
            日志
            {showLogs ? <ChevronUp className="w-3 h-3" /> : <ChevronDown className="w-3 h-3" />}
          </button>

          {!isRunning && onDismiss && (
            <button
              type="button"
              onClick={onDismiss}
              className="text-[11px] text-slate-400 hover:text-slate-200"
            >
              关闭
            </button>
          )}
        </div>
      </div>

      {/* Progress Bar */}
      <div className="h-2 w-full rounded-full bg-slate-900 overflow-hidden border border-slate-800">
        <div
          className={`h-full transition-all duration-300 ${barColor}`}
          style={{ width: `${Math.min(100, Math.max(2, task.progress))}%` }}
        />
      </div>

      {task.error && (
        <div className="mt-2.5 text-xs text-rose-300 bg-rose-950/40 border border-rose-500/30 rounded-lg px-3 py-2">
          {task.error}
        </div>
      )}

      {showLogs && task.logs.length > 0 && (
        <div className="mt-3 rounded-lg bg-slate-950/90 border border-slate-800/80 p-2.5 max-h-36 overflow-y-auto font-mono text-[11px] leading-relaxed text-slate-300 space-y-0.5">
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
