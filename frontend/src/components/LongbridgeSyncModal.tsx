import React, { useEffect, useState } from 'react';
import { AlertTriangle, CheckCircle2, Eye, Loader2, Send, ShieldCheck, X } from 'lucide-react';
import { api } from '../api/client';
import type {
  BatchDetail,
  LongbridgeStatus,
  LongbridgeSyncResponse,
  RunDetail,
} from '../types/screener';

interface LongbridgeSyncModalProps {
  run?: RunDetail;
  batch?: BatchDetail;
  initialMinHits?: number;
  onClose: () => void;
}

export const LongbridgeSyncModal: React.FC<LongbridgeSyncModalProps> = ({
  run,
  batch,
  initialMinHits = 1,
  onClose,
}) => {
  const [status, setStatus] = useState<LongbridgeStatus | null>(null);
  const [groupName, setGroupName] = useState('Livermore');
  const [topN, setTopN] = useState(30);
  const [minHits, setMinHits] = useState(initialMinHits);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<LongbridgeSyncResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .getLongbridgeStatus()
      .then(setStatus)
      .catch((err: unknown) => {
        setError(err instanceof Error ? err.message : '无法获取长桥配置状态');
      });
  }, []);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [onClose]);

  const handleAction = async (dryRun: boolean) => {
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const res = await api.syncLongbridge({
        run_id: batch ? undefined : run?.id,
        batch_id: batch?.id,
        min_hits: batch ? minHits : undefined,
        group_name: groupName.trim() || 'Livermore',
        top_n: topN,
        dry_run: dryRun,
      });
      setResult(res);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : '长桥同步失败');
    } finally {
      setBusy(false);
    }
  };

  const maxStrategies = batch ? Math.max(1, batch.strategies.length) : 1;

  return (
    <div
      className="fixed inset-0 z-50 bg-zinc-900/30 flex items-center justify-center p-4"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="同步至长桥自选分组"
    >
      <div
        className="w-full max-w-xl rounded-xl bg-surface shadow-modal overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="px-5 py-3.5 border-b border-hairline flex items-center justify-between">
          <div className="flex items-center gap-2">
            <ShieldCheck className="w-4 h-4 text-brand" />
            <h2 className="text-sm font-semibold text-ink">
              {batch
                ? `同步批次 #${batch.id} 汇总标的至长桥自选分组`
                : '同步至长桥（Longbridge）自选分组'}
            </h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="关闭弹窗"
            className="p-1.5 rounded-lg text-ink-muted hover:text-ink hover:bg-subtle transition-colors cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="p-5 space-y-4">
          {/* Status banner */}
          {status && (
            <div
              className={`rounded-lg px-3.5 py-2.5 text-xs flex items-start gap-2.5 ${
                status.configured ? 'bg-emerald-bg text-ink' : 'bg-ochre-bg text-ink'
              }`}
            >
              {status.configured ? (
                <CheckCircle2 className="w-4 h-4 text-emerald shrink-0 mt-0.5" />
              ) : (
                <AlertTriangle className="w-4 h-4 text-ochre shrink-0 mt-0.5" />
              )}
              <div>
                <div className="font-semibold">
                  {status.configured ? '长桥凭证已就绪' : '仅支持 Dry-Run 预览'}
                </div>
                <div className="text-[11px] text-ink-secondary mt-0.5">{status.message}</div>
              </div>
            </div>
          )}

          {/* Form */}
          <div className={`grid gap-3 ${batch ? 'grid-cols-3' : 'grid-cols-2'}`}>
            <label className="block">
              <span className="text-xs font-medium text-ink-secondary">目标自选分组名称</span>
              <input
                type="text"
                value={groupName}
                onChange={(e) => setGroupName(e.target.value)}
                className="mt-1 h-8 w-full rounded-lg bg-surface border border-control px-3 text-xs text-ink focus:border-brand focus:outline-none"
              />
            </label>
            <label className="block">
              <span className="text-xs font-medium text-ink-secondary">
                同步数量 Top N (0=全部)
              </span>
              <input
                type="number"
                min={0}
                max={500}
                value={topN}
                onChange={(e) => setTopN(Math.max(0, Number(e.target.value) || 0))}
                className="mt-1 h-8 w-full rounded-lg bg-surface border border-control px-3 text-xs font-mono text-ink tabular-nums focus:border-brand focus:outline-none"
              />
            </label>
            {batch && (
              <label className="block">
                <span className="text-xs font-medium text-ink-secondary">最低命中策略数</span>
                <select
                  value={minHits}
                  onChange={(e) => setMinHits(Number(e.target.value) || 1)}
                  className="mt-1 h-8 w-full rounded-lg bg-surface border border-control px-2.5 text-xs text-ink focus:border-brand focus:outline-none cursor-pointer"
                >
                  <option value={1}>全部去重 (&gt;= 1)</option>
                  {Array.from({ length: Math.max(0, maxStrategies - 1) }, (_, idx) => idx + 2).map(
                    (n) => (
                      <option key={n} value={n}>
                        共振标的 (&gt;= {n} 策略)
                      </option>
                    ),
                  )}
                </select>
              </label>
            )}
          </div>

          <p className="text-[11px] text-ink-muted">
            注意：真实同步会先清空目标分组原有的标的，再写入本次选股结果。建议先点击「Dry-Run 预览」核对清单。
          </p>

          {/* Actions */}
          <div className="flex items-center justify-end gap-2 pt-1">
            <button
              type="button"
              disabled={busy}
              onClick={() => handleAction(true)}
              className="inline-flex items-center gap-1.5 h-8 px-3.5 rounded-lg text-xs font-medium bg-surface hover:bg-row-hover text-ink border border-control cursor-pointer disabled:opacity-40"
            >
              {busy ? (
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
              ) : (
                <Eye className="w-3.5 h-3.5" />
              )}
              Dry-Run 预览
            </button>

            <button
              type="button"
              disabled={busy || !status?.configured}
              onClick={() => handleAction(false)}
              className="inline-flex items-center gap-1.5 h-8 px-4 rounded-lg text-xs font-semibold bg-brand hover:bg-brand-hover text-white cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed"
            >
              {busy ? (
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
              ) : (
                <Send className="w-3.5 h-3.5" />
              )}
              确认覆盖同步到长桥
            </button>
          </div>

          {error && (
            <div className="rounded-lg bg-crimson-bg p-3 text-xs text-crimson">{error}</div>
          )}

          {result && (
            <div className="rounded-lg bg-canvas p-3.5 space-y-2">
              <div className="text-xs font-semibold text-emerald">{result.message}</div>
              {result.symbols.length > 0 && (
                <div className="flex flex-wrap gap-1.5 max-h-36 overflow-y-auto pt-1">
                  {result.symbols.map((sym) => (
                    <span
                      key={sym}
                      className="px-2 py-0.5 rounded-md bg-surface text-[11px] font-mono text-ink border border-hairline"
                    >
                      {sym}
                    </span>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
