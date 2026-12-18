import React, { useEffect, useState } from 'react';
import { CheckCircle2, FolderPlus, Layers, Loader2, X } from 'lucide-react';
import { api } from '../api/client';
import {
  CHARACTER_OPTIONS,
  RECOGNITION_OPTIONS,
  RELEVANCE_OPTIONS,
  type CharacterType,
  type RecognitionType,
  type RelevanceType,
  type Theme,
  type ThemeMarketType,
  type ThemeStockBatchCreateResponse,
} from '../types/screener';

export interface PendingThemeStock {
  symbol: string;
  name: string;
}

interface AddToThemeModalProps {
  market: ThemeMarketType;
  stocks: PendingThemeStock[];
  onClose: () => void;
  onNavigateToTheme?: (market: ThemeMarketType, themeId: number) => void;
}

export const AddToThemeModal: React.FC<AddToThemeModalProps> = ({
  market,
  stocks,
  onClose,
  onNavigateToTheme,
}) => {
  const [themes, setThemes] = useState<Theme[]>([]);
  const [selectedThemeId, setSelectedThemeId] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<ThemeStockBatchCreateResponse | null>(null);

  // Optional inline new theme creation
  const [createMode, setCreateMode] = useState(false);
  const [newThemeName, setNewThemeName] = useState('');
  const [newThemeDesc, setNewThemeDesc] = useState('');

  // Optional tags (shown for CN, or optional for single US)
  const [relevance, setRelevance] = useState<RelevanceType | ''>('');
  const [character, setCharacter] = useState<CharacterType | ''>('');
  const [recognition, setRecognition] = useState<RecognitionType | ''>('');
  const [coreLogic, setCoreLogic] = useState('');

  useEffect(() => {
    let active = true;
    setLoading(true);
    api
      .listThemes(market, false)
      .then((list) => {
        if (!active) return;
        setThemes(list);
        if (list.length > 0) {
          setSelectedThemeId(list[0].id);
          setCreateMode(false);
        } else {
          setCreateMode(true);
        }
      })
      .catch((err: unknown) => {
        if (active) setError(err instanceof Error ? err.message : '加载主题列表失败');
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [market]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [onClose]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    setResult(null);

    try {
      let targetThemeId = selectedThemeId;
      if (createMode) {
        if (!newThemeName.trim()) {
          throw new Error('请输入新主题名称');
        }
        const created = await api.createTheme({
          name: newThemeName.trim(),
          market,
          description: newThemeDesc.trim(),
        });
        targetThemeId = created.id;
        setThemes((prev) => [created, ...prev]);
        setSelectedThemeId(created.id);
        setCreateMode(false);
      }

      if (!targetThemeId) {
        throw new Error('请先选择一个目标主题');
      }

      const items = stocks.map((s) => ({
        symbol: s.symbol,
        name: s.name,
        relevance: relevance || null,
        character: character || null,
        recognition: recognition || null,
        core_logic: stocks.length === 1 ? coreLogic.trim() : '',
      }));

      const res = await api.batchAddThemeStocks(targetThemeId, items);
      setResult(res);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : '加入主题失败');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 bg-zinc-900/30 flex items-center justify-center p-4"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="将选股标的加入细分主题"
    >
      <div
        className="w-full max-w-lg rounded-xl bg-surface shadow-modal overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="px-5 py-3.5 border-b border-hairline flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Layers className="w-4 h-4 text-brand" />
            <h2 className="text-sm font-semibold text-ink">
              将选股标的加入{market === 'CN' ? ' A 股' : '美股'}细分主题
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

        <form onSubmit={handleSubmit} className="p-5 space-y-4">
          {/* Selected stocks preview */}
          <div className="rounded-lg bg-canvas p-3 space-y-1.5">
            <div className="text-[11px] font-medium text-ink-secondary tabular-nums">
              待加入标的（共 {stocks.length} 只）：
            </div>
            <div className="flex flex-wrap gap-1.5 max-h-24 overflow-y-auto">
              {stocks.map((s) => (
                <span
                  key={s.symbol}
                  className="px-2 py-0.5 rounded-md bg-surface text-[11px] font-mono text-ink border border-hairline"
                >
                  {s.symbol} {s.name}
                </span>
              ))}
            </div>
          </div>

          {loading ? (
            <div className="py-6 text-center text-xs text-ink-muted">
              <Loader2 className="w-4 h-4 animate-spin inline mr-1.5" />
              加载主题列表...
            </div>
          ) : (
            <div className="space-y-3">
              <div className="flex items-center justify-between">
                <span className="text-xs font-medium text-ink-secondary">目标主题</span>
                {themes.length > 0 && (
                  <button
                    type="button"
                    onClick={() => setCreateMode((v) => !v)}
                    className="inline-flex items-center gap-1 text-[11px] font-medium text-brand hover:underline cursor-pointer"
                  >
                    <FolderPlus className="w-3.5 h-3.5" />
                    {createMode ? '选择已有主题' : '新建主题'}
                  </button>
                )}
              </div>

              {createMode ? (
                <div className="space-y-2 rounded-lg bg-canvas p-3">
                  <input
                    type="text"
                    placeholder="输入新主题名称..."
                    value={newThemeName}
                    onChange={(e) => setNewThemeName(e.target.value)}
                    className="h-8 w-full rounded-lg bg-surface border border-control px-3 text-xs text-ink placeholder:text-ink-muted focus:border-brand focus:outline-none"
                  />
                  <input
                    type="text"
                    placeholder="简要说明（可选）"
                    value={newThemeDesc}
                    onChange={(e) => setNewThemeDesc(e.target.value)}
                    className="h-8 w-full rounded-lg bg-surface border border-control px-3 text-xs text-ink placeholder:text-ink-muted focus:border-brand focus:outline-none"
                  />
                </div>
              ) : (
                <select
                  value={selectedThemeId ?? ''}
                  onChange={(e) => setSelectedThemeId(Number(e.target.value))}
                  className="h-8 w-full rounded-lg bg-surface border border-control px-3 text-xs text-ink focus:border-brand focus:outline-none cursor-pointer"
                >
                  {themes.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.name} ({t.stock_count} 只)
                    </option>
                  ))}
                </select>
              )}

              {/* Optional CN gene fields */}
              {market === 'CN' && (
                <div className="grid grid-cols-3 gap-2 pt-1">
                  <select
                    value={relevance}
                    onChange={(e) => setRelevance(e.target.value as RelevanceType | '')}
                    className="h-8 rounded-lg bg-surface border border-control px-2 text-xs text-ink focus:border-brand focus:outline-none cursor-pointer"
                  >
                    <option value="">相关度（可选）</option>
                    {RELEVANCE_OPTIONS.map((opt) => (
                      <option key={opt} value={opt}>
                        {opt}
                      </option>
                    ))}
                  </select>
                  <select
                    value={character}
                    onChange={(e) => setCharacter(e.target.value as CharacterType | '')}
                    className="h-8 rounded-lg bg-surface border border-control px-2 text-xs text-ink focus:border-brand focus:outline-none cursor-pointer"
                  >
                    <option value="">股性（可选）</option>
                    {CHARACTER_OPTIONS.map((opt) => (
                      <option key={opt} value={opt}>
                        {opt}
                      </option>
                    ))}
                  </select>
                  <select
                    value={recognition}
                    onChange={(e) => setRecognition(e.target.value as RecognitionType | '')}
                    className="h-8 rounded-lg bg-surface border border-control px-2 text-xs text-ink focus:border-brand focus:outline-none cursor-pointer"
                  >
                    <option value="">辨识度（可选）</option>
                    {RECOGNITION_OPTIONS.map((opt) => (
                      <option key={opt} value={opt}>
                        {opt}
                      </option>
                    ))}
                  </select>
                </div>
              )}

              {stocks.length === 1 && (
                <input
                  type="text"
                  maxLength={200}
                  value={coreLogic}
                  onChange={(e) => setCoreLogic(e.target.value)}
                  placeholder={market === 'CN' ? '一句话实锤（可选）' : '一句话逻辑备注（可选）'}
                  className="h-8 w-full rounded-lg bg-surface border border-control px-3 text-xs text-ink placeholder:text-ink-muted focus:border-brand focus:outline-none"
                />
              )}
            </div>
          )}

          {error && (
            <div className="rounded-lg bg-crimson-bg p-3 text-xs text-crimson">
              {error}
            </div>
          )}

          {result && (
            <div className="rounded-lg bg-emerald-bg p-3 text-xs text-ink flex items-center justify-between gap-2">
              <span className="flex items-center gap-2">
                <CheckCircle2 className="w-4 h-4 text-emerald shrink-0" />
                已加入 <strong className="font-mono">{result.added_count}</strong> 只标的
                {result.skipped_count > 0 ? `，跳过 ${result.skipped_count} 只已存在标的` : ''}。
              </span>
              {selectedThemeId && onNavigateToTheme && (
                <button
                  type="button"
                  onClick={() => {
                    onNavigateToTheme(market, selectedThemeId);
                    onClose();
                  }}
                  className="px-2.5 py-1 rounded-lg bg-brand hover:bg-brand-hover text-white text-[11px] font-semibold shrink-0 cursor-pointer"
                >
                  前往查看
                </button>
              )}
            </div>
          )}

          <div className="flex items-center justify-end gap-2 pt-1">
            <button
              type="button"
              onClick={onClose}
              className="h-8 px-3.5 rounded-lg text-xs font-medium text-ink-secondary hover:text-ink bg-surface hover:bg-row-hover border border-control cursor-pointer"
            >
              {result ? '关闭' : '取消'}
            </button>
            <button
              type="submit"
              disabled={loading || submitting || stocks.length === 0}
              className="inline-flex items-center gap-1.5 h-8 px-4 rounded-lg text-xs font-semibold bg-brand hover:bg-brand-hover text-white disabled:opacity-40 cursor-pointer"
            >
              {submitting && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
              确认加入主题
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
