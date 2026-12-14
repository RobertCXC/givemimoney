import React, { useEffect, useState } from 'react';
import { AlertTriangle, CheckCircle2, Eye, Loader2, Send, ShieldCheck, X } from 'lucide-react';
import { api } from '../api/client';
import type { LongbridgeStatus, LongbridgeSyncResponse, RunDetail } from '../types/screener';

interface LongbridgeSyncModalProps {
  run: RunDetail;
  onClose: () => void;
}

export const LongbridgeSyncModal: React.FC<LongbridgeSyncModalProps> = ({ run, onClose }) => {
  const [status, setStatus] = useState<LongbridgeStatus | null>(null);
  const [groupName, setGroupName] = useState('Livermore');
  const [topN, setTopN] = useState(30);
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

  const handleAction = async (dryRun: boolean) => {
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const res = await api.syncLongbridge({
        run_id: run.id,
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

  return (
    <div
      className="fixed inset-0 z-50 bg-black/75 backdrop-blur-sm flex items-center justify-center p-4"
      onClick={onClose}
    >
      <div
        className="w-full max-w-xl rounded-2xl border border-slate-700/80 bg-slate-900 shadow-2xl overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="px-5 py-4 border-b border-slate-800 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <ShieldCheck className="w-5 h-5 text-emerald-400" />
            <h2 className="text-sm font-bold text-slate-100">同步至长桥（Longbridge）自选分组</h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1 rounded-lg text-slate-400 hover:text-slate-100 hover:bg-slate-800 cursor-pointer"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <div className="p-5 space-y-4">
          {/* Status banner */}
          {status && (
            <div
              className={`rounded-lg border px-3.5 py-2.5 text-xs flex items-start gap-2.5 ${
                status.configured
                  ? 'bg-emerald-950/30 border-emerald-500/30 text-emerald-200'
                  : 'bg-amber-950/30 border-amber-500/30 text-amber-200'
              }`}
            >
              {status.configured ? (
                <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0 mt-0.5" />
              ) : (
                <AlertTriangle className="w-4 h-4 text-amber-400 shrink-0 mt-0.5" />
              )}
              <div>
                <div className="font-semibold">
                  {status.configured ? '长桥凭证已就绪' : '仅支持 Dry-Run 预览'}
                </div>
                <div className="text-[11px] opacity-90 mt-0.5">{status.message}</div>
              </div>
            </div>
          )}

          {/* Form */}
          <div className="grid grid-cols-2 gap-3">
            <label className="block">
              <span className="text-xs text-slate-400">目标自选分组名称</span>
              <input
                type="text"
                value={groupName}
                onChange={(e) => setGroupName(e.target.value)}
                className="mt-1 w-full rounded-lg bg-slate-950 border border-slate-700 px-3 py-2 text-xs text-slate-100 focus:border-indigo-500 focus:outline-none"
              />
            </label>
            <label className="block">
              <span className="text-xs text-slate-400">同步数量 Top N (0=全部)</span>
              <input
                type="number"
                min={0}
                max={500}
                value={topN}
                onChange={(e) => setTopN(Math.max(0, Number(e.target.value) || 0))}
                className="mt-1 w-full rounded-lg bg-slate-950 border border-slate-700 px-3 py-2 text-xs text-slate-100 tabular-nums focus:border-indigo-500 focus:outline-none"
              />
            </label>
          </div>

          <p className="text-[11px] text-slate-400">
            注意：真实同步会先清空目标分组原有的标的，再写入本次选股结果。建议先点击「Dry-Run 预览」核对清单。
          </p>

          {/* Actions */}
          <div className="flex items-center justify-end gap-2.5 pt-1">
            <button
              type="button"
              disabled={busy}
              onClick={() => handleAction(true)}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg text-xs font-medium bg-slate-800 hover:bg-slate-700 text-slate-100 border border-slate-700 cursor-pointer disabled:opacity-50"
            >
              {busy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Eye className="w-3.5 h-3.5" />}
              Dry-Run 预览
            </button>

            <button
              type="button"
              disabled={busy || !status?.configured}
              onClick={() => handleAction(false)}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg text-xs font-semibold bg-emerald-600 hover:bg-emerald-500 text-white cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed"
            >
              {busy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Send className="w-3.5 h-3.5" />}
              确认覆盖同步到长桥
            </button>
          </div>

          {error && (
            <div className="rounded-lg bg-rose-950/40 border border-rose-500/30 p-3 text-xs text-rose-200">
              {error}
            </div>
          )}

          {result && (
            <div className="rounded-lg bg-slate-950 border border-slate-800 p-3.5 space-y-2">
              <div className="text-xs font-semibold text-emerald-300">{result.message}</div>
              {result.symbols.length > 0 && (
                <div className="flex flex-wrap gap-1.5 max-h-36 overflow-y-auto pt-1">
                  {result.symbols.map((sym) => (
                    <span
                      key={sym}
                      className="px-2 py-0.5 rounded bg-slate-800 text-[11px] font-mono text-slate-200 border border-slate-700"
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
