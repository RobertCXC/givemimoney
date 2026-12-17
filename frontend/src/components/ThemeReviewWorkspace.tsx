import React, { useCallback, useEffect, useState } from 'react';
import {
  AlertCircle,
  Archive,
  ArchiveRestore,
  CheckCircle2,
  ExternalLink,
  FolderPlus,
  Layers,
  Loader2,
  Pencil,
  Plus,
  Search,
  Send,
  ShieldAlert,
  Tag,
  Trash2,
  X,
} from 'lucide-react';
import { api } from '../api/client';
import {
  CHARACTER_OPTIONS,
  RECOGNITION_OPTIONS,
  RELEVANCE_OPTIONS,
  type CharacterType,
  type LongbridgeStatus,
  type RecognitionType,
  type RelevanceType,
  type StockLookupResponse,
  type Theme,
  type ThemeMarketType,
  type ThemePushLongbridgeResponse,
  type ThemeStockItem,
} from '../types/screener';

interface ThemeReviewWorkspaceProps {
  initialTarget?: { market: ThemeMarketType; themeId: number } | null;
  onConsumeInitialTarget?: () => void;
}

function formatDateTime(iso: string): string {
  try {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso.slice(0, 16);
    const yyyy = d.getFullYear();
    const mm = String(d.getMonth() + 1).padStart(2, '0');
    const dd = String(d.getDate()).padStart(2, '0');
    const hh = String(d.getHours()).padStart(2, '0');
    const mi = String(d.getMinutes()).padStart(2, '0');
    return `${yyyy}-${mm}-${dd} ${hh}:${mi}`;
  } catch {
    return iso.slice(0, 16);
  }
}

const RELEVANCE_STYLE: Record<RelevanceType, string> = {
  核心正宗: 'bg-rose-500/15 text-rose-300 border-rose-500/40',
  产业链受益: 'bg-amber-500/15 text-amber-300 border-amber-500/40',
  纯情绪蹭概念: 'bg-slate-700/60 text-slate-300 border-slate-600',
};

const CHARACTER_STYLE: Record<CharacterType, string> = {
  连板妖股: 'bg-fuchsia-500/15 text-fuchsia-300 border-fuchsia-500/40',
  趋势中军: 'bg-indigo-500/15 text-indigo-300 border-indigo-500/40',
  '20cm弹性': 'bg-cyan-500/15 text-cyan-300 border-cyan-500/40',
  跟风老庄: 'bg-slate-700/60 text-slate-300 border-slate-600',
};

const RECOGNITION_STYLE: Record<RecognitionType, string> = {
  老龙头: 'bg-amber-500/15 text-amber-300 border-amber-500/40',
  核心前排: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/40',
  补涨小弟: 'bg-slate-700/60 text-slate-300 border-slate-600',
};

export const ThemeReviewWorkspace: React.FC<ThemeReviewWorkspaceProps> = ({
  initialTarget,
  onConsumeInitialTarget,
}) => {
  const [market, setMarket] = useState<ThemeMarketType>(initialTarget?.market ?? 'CN');
  const [includeArchived, setIncludeArchived] = useState(false);
  const [themes, setThemes] = useState<Theme[]>([]);
  const [selectedThemeId, setSelectedThemeId] = useState<number | null>(
    initialTarget?.themeId ?? null,
  );
  const [loadingThemes, setLoadingThemes] = useState(false);

  // Theme creation / edit / delete states
  const [showCreateForm, setShowCreateForm] = useState(false);
  const [newThemeName, setNewThemeName] = useState('');
  const [newThemeDesc, setNewThemeDesc] = useState('');
  const [creatingTheme, setCreatingTheme] = useState(false);

  const [editingThemeId, setEditingThemeId] = useState<number | null>(null);
  const [editThemeName, setEditThemeName] = useState('');
  const [editThemeDesc, setEditThemeDesc] = useState('');
  const [confirmDeleteThemeId, setConfirmDeleteThemeId] = useState<number | null>(null);

  // Theme stocks & filters
  const [stocks, setStocks] = useState<ThemeStockItem[]>([]);
  const [loadingStocks, setLoadingStocks] = useState(false);
  const [searchFilter, setSearchFilter] = useState('');
  const [relevanceFilter, setRelevanceFilter] = useState<RelevanceType | ''>('');
  const [characterFilter, setCharacterFilter] = useState<CharacterType | ''>('');
  const [recognitionFilter, setRecognitionFilter] = useState<RecognitionType | ''>('');

  // Quick-add form
  const [symbolInput, setSymbolInput] = useState('');
  const [lookupResult, setLookupResult] = useState<StockLookupResponse | null>(null);
  const [lookupError, setLookupError] = useState<string | null>(null);
  const [lookingUp, setLookingUp] = useState(false);
  const lookupSeqRef = React.useRef(0);
  const [addRelevance, setAddRelevance] = useState<RelevanceType | ''>('');
  const [addCharacter, setAddCharacter] = useState<CharacterType | ''>('');
  const [addRecognition, setAddRecognition] = useState<RecognitionType | ''>('');
  const [addLogic, setAddLogic] = useState('');
  const [showUsExtraTags, setShowUsExtraTags] = useState(false);
  const [addingStock, setAddingStock] = useState(false);

  // Inline logic edits keyed by link id
  const [logicDrafts, setLogicDrafts] = useState<Record<number, string>>({});
  const [expandedUsRowTags, setExpandedUsRowTags] = useState<Record<number, boolean>>({});

  // Longbridge status & direct push
  const [lbStatus, setLbStatus] = useState<LongbridgeStatus | null>(null);
  const [pushingLb, setPushingLb] = useState(false);
  const [pushResult, setPushResult] = useState<ThemePushLongbridgeResponse | null>(null);

  const [bannerError, setBannerError] = useState<string | null>(null);

  const selectedTheme = themes.find((t) => t.id === selectedThemeId) || null;

  // Apply external navigation target (e.g. jump from AddToThemeModal)
  useEffect(() => {
    if (initialTarget) {
      setMarket(initialTarget.market);
      setSelectedThemeId(initialTarget.themeId);
      onConsumeInitialTarget?.();
    }
  }, [initialTarget, onConsumeInitialTarget]);

  const loadThemes = useCallback(
    async (preferThemeId?: number | null) => {
      setLoadingThemes(true);
      try {
        const list = await api.listThemes(market, includeArchived);
        setThemes(list);
        setSelectedThemeId((prev) => {
          const targetId = preferThemeId !== undefined ? preferThemeId : prev;
          if (targetId && list.some((t) => t.id === targetId)) {
            return targetId;
          }
          return list.length > 0 ? list[0].id : null;
        });
      } catch (err: unknown) {
        setBannerError(err instanceof Error ? err.message : '加载主题列表失败');
      } finally {
        setLoadingThemes(false);
      }
    },
    [market, includeArchived],
  );

  useEffect(() => {
    loadThemes();
    setPushResult(null);
    setSymbolInput('');
    setLookupResult(null);
    setLookupError(null);
    setAddRelevance('');
    setAddCharacter('');
    setAddRecognition('');
    setAddLogic('');
    setShowUsExtraTags(false);
    setSearchFilter('');
    setRelevanceFilter('');
    setCharacterFilter('');
    setRecognitionFilter('');
  }, [loadThemes]);

  useEffect(() => {
    if (market === 'US') {
      api
        .getLongbridgeStatus()
        .then(setLbStatus)
        .catch(() => {
          // ignore status fetch error
        });
    }
  }, [market]);

  const loadStocks = useCallback(async () => {
    if (!selectedThemeId) {
      setStocks([]);
      return;
    }
    setLoadingStocks(true);
    try {
      const rows = await api.listThemeStocks(selectedThemeId, {
        search: searchFilter,
        relevance: relevanceFilter,
        character: characterFilter,
        recognition: recognitionFilter,
      });
      setStocks(rows);
      setLogicDrafts(Object.fromEntries(rows.map((r) => [r.id, r.core_logic || ''])));
    } catch (err: unknown) {
      setBannerError(err instanceof Error ? err.message : '加载主题标的失败');
    } finally {
      setLoadingStocks(false);
    }
  }, [selectedThemeId, searchFilter, relevanceFilter, characterFilter, recognitionFilter]);

  useEffect(() => {
    loadStocks();
  }, [loadStocks]);

  useEffect(() => {
    setPushResult(null);
    setLookupResult(null);
    setLookupError(null);
    setSymbolInput('');
    setAddLogic('');
  }, [selectedThemeId]);

  const handleCreateTheme = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newThemeName.trim()) return;
    setCreatingTheme(true);
    setBannerError(null);
    try {
      const created = await api.createTheme({
        name: newThemeName.trim(),
        market,
        description: newThemeDesc.trim(),
      });
      setNewThemeName('');
      setNewThemeDesc('');
      setShowCreateForm(false);
      await loadThemes(created.id);
    } catch (err: unknown) {
      setBannerError(err instanceof Error ? err.message : '创建主题失败');
    } finally {
      setCreatingTheme(false);
    }
  };

  const handleSaveThemeEdit = async (themeId: number) => {
    if (!editThemeName.trim()) return;
    setBannerError(null);
    try {
      await api.updateTheme(themeId, {
        name: editThemeName.trim(),
        description: editThemeDesc.trim(),
      });
      setEditingThemeId(null);
      await loadThemes(themeId);
    } catch (err: unknown) {
      setBannerError(err instanceof Error ? err.message : '更新主题失败');
    }
  };

  const handleToggleArchive = async (theme: Theme) => {
    setBannerError(null);
    try {
      await api.updateTheme(theme.id, { is_archived: !theme.is_archived });
      await loadThemes();
    } catch (err: unknown) {
      setBannerError(err instanceof Error ? err.message : '切换归档状态失败');
    }
  };

  const handleDeleteTheme = async (themeId: number) => {
    setBannerError(null);
    try {
      await api.deleteTheme(themeId);
      setConfirmDeleteThemeId(null);
      await loadThemes();
    } catch (err: unknown) {
      setBannerError(err instanceof Error ? err.message : '删除主题失败');
    }
  };

  const handleLookupSymbol = async (raw: string) => {
    const trimmed = raw.trim();
    const seq = ++lookupSeqRef.current;
    if (!trimmed) {
      setLookupResult(null);
      setLookupError(null);
      return;
    }
    setLookingUp(true);
    setLookupError(null);
    try {
      const res = await api.lookupStock(trimmed, market);
      if (seq === lookupSeqRef.current) {
        setLookupResult(res);
      }
    } catch (err: unknown) {
      if (seq === lookupSeqRef.current) {
        setLookupResult(null);
        setLookupError(err instanceof Error ? err.message : '行情校验失败');
      }
    } finally {
      if (seq === lookupSeqRef.current) {
        setLookingUp(false);
      }
    }
  };

  const handleAddStock = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedThemeId || !symbolInput.trim()) return;
    lookupSeqRef.current += 1;
    setLookingUp(false);
    setAddingStock(true);
    setBannerError(null);
    setLookupError(null);
    try {
      await api.addThemeStock(selectedThemeId, {
        symbol: symbolInput.trim(),
        relevance: addRelevance || null,
        character: addCharacter || null,
        recognition: addRecognition || null,
        core_logic: addLogic.trim(),
      });
      lookupSeqRef.current += 1;
      setSymbolInput('');
      setLookupResult(null);
      setAddRelevance('');
      setAddCharacter('');
      setAddRecognition('');
      setAddLogic('');
      await Promise.all([loadStocks(), loadThemes(selectedThemeId)]);
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : '添加标的失败';
      setLookupError(msg);
    } finally {
      setAddingStock(false);
    }
  };

  const handleUpdateStockField = async (
    linkId: number,
    patch: {
      relevance?: RelevanceType | null;
      character?: CharacterType | null;
      recognition?: RecognitionType | null;
      core_logic?: string;
    },
  ) => {
    if (!selectedThemeId) return;
    setBannerError(null);
    try {
      const updated = await api.updateThemeStock(selectedThemeId, linkId, patch);
      setStocks((prev) => prev.map((row) => (row.id === linkId ? updated : row)));
      setLogicDrafts((prev) => ({ ...prev, [linkId]: updated.core_logic || '' }));
    } catch (err: unknown) {
      setBannerError(err instanceof Error ? err.message : '更新标的信息失败');
    }
  };

  const handleRemoveStock = async (linkId: number) => {
    if (!selectedThemeId) return;
    setBannerError(null);
    try {
      await api.deleteThemeStock(selectedThemeId, linkId);
      await Promise.all([loadStocks(), loadThemes(selectedThemeId)]);
    } catch (err: unknown) {
      setBannerError(err instanceof Error ? err.message : '移出标的失败');
    }
  };

  const handlePushLongbridge = async () => {
    if (!selectedTheme || selectedTheme.market !== 'US') return;
    setPushingLb(true);
    setBannerError(null);
    setPushResult(null);
    try {
      const res = await api.pushThemeToLongbridge(selectedTheme.id);
      setPushResult(res);
    } catch (err: unknown) {
      setBannerError(err instanceof Error ? err.message : '推送长桥失败');
    } finally {
      setPushingLb(false);
    }
  };

  const hasActiveFilters = Boolean(
    searchFilter.trim() || relevanceFilter || characterFilter || recognitionFilter,
  );

  return (
    <div className="flex-1 flex overflow-hidden">
      {/* Left Theme Sidebar */}
      <aside className="w-72 shrink-0 border-r border-slate-800/80 bg-slate-900/60 flex flex-col h-full">
        {/* Market Switcher */}
        <div className="p-3 border-b border-slate-800/80 space-y-2.5">
          <div className="grid grid-cols-2 rounded-lg bg-slate-950 p-1 border border-slate-800">
            <button
              type="button"
              onClick={() => setMarket('CN')}
              className={`py-1.5 rounded-md text-xs font-semibold transition-all cursor-pointer ${
                market === 'CN'
                  ? 'bg-rose-500/20 text-rose-200 border border-rose-500/40'
                  : 'text-slate-400 hover:text-slate-200 border border-transparent'
              }`}
            >
              🇨🇳 A 股题材
            </button>
            <button
              type="button"
              onClick={() => setMarket('US')}
              className={`py-1.5 rounded-md text-xs font-semibold transition-all cursor-pointer ${
                market === 'US'
                  ? 'bg-sky-500/20 text-sky-200 border border-sky-500/40'
                  : 'text-slate-400 hover:text-slate-200 border border-transparent'
              }`}
            >
              🇺🇸 美股赛道
            </button>
          </div>

          <button
            type="button"
            onClick={() => setShowCreateForm((v) => !v)}
            className="w-full inline-flex items-center justify-center gap-1.5 py-2 px-3 rounded-lg text-xs font-semibold bg-indigo-600/90 hover:bg-indigo-500 text-white transition-colors cursor-pointer"
          >
            <FolderPlus className="w-3.5 h-3.5" />
            新建{market === 'CN' ? ' A 股' : '美股'}主题
          </button>

          {showCreateForm && (
            <form
              onSubmit={handleCreateTheme}
              className="rounded-lg bg-slate-950 border border-slate-700/80 p-2.5 space-y-2"
            >
              <input
                type="text"
                placeholder={market === 'CN' ? '主题名称（如：稳定币）' : '主题名称（如：量子计算）'}
                value={newThemeName}
                onChange={(e) => setNewThemeName(e.target.value)}
                autoFocus
                className="w-full rounded bg-slate-900 border border-slate-700 px-2.5 py-1.5 text-xs text-slate-100 placeholder:text-slate-500 focus:border-indigo-500 focus:outline-none"
              />
              <input
                type="text"
                placeholder="简要说明（可选）"
                value={newThemeDesc}
                onChange={(e) => setNewThemeDesc(e.target.value)}
                className="w-full rounded bg-slate-900 border border-slate-700 px-2.5 py-1.5 text-xs text-slate-100 placeholder:text-slate-500 focus:border-indigo-500 focus:outline-none"
              />
              <div className="flex items-center justify-end gap-1.5">
                <button
                  type="button"
                  onClick={() => setShowCreateForm(false)}
                  className="px-2 py-1 rounded text-[11px] text-slate-400 hover:text-slate-200 cursor-pointer"
                >
                  取消
                </button>
                <button
                  type="submit"
                  disabled={creatingTheme || !newThemeName.trim()}
                  className="px-2.5 py-1 rounded bg-indigo-600 hover:bg-indigo-500 text-[11px] font-semibold text-white disabled:opacity-50 cursor-pointer"
                >
                  {creatingTheme ? '创建中...' : '创建'}
                </button>
              </div>
            </form>
          )}
        </div>

        {/* Theme List */}
        <div className="flex-1 overflow-y-auto p-2 space-y-1.5">
          {loadingThemes && themes.length === 0 ? (
            <div className="py-10 flex justify-center text-slate-500">
              <Loader2 className="w-4 h-4 animate-spin" />
            </div>
          ) : themes.length === 0 ? (
            <div className="text-center py-10 px-4 text-xs text-slate-500">
              暂无{market === 'CN' ? ' A 股' : '美股'}主题，点击上方按钮创建一个细分赛道。
            </div>
          ) : (
            themes.map((t) => {
              const active = t.id === selectedThemeId;
              const isEditing = editingThemeId === t.id;
              const isConfirmDelete = confirmDeleteThemeId === t.id;

              if (isEditing) {
                return (
                  <div
                    key={t.id}
                    className="rounded-lg bg-slate-950 border border-indigo-500/50 p-2.5 space-y-2"
                  >
                    <input
                      type="text"
                      value={editThemeName}
                      onChange={(e) => setEditThemeName(e.target.value)}
                      className="w-full rounded bg-slate-900 border border-slate-700 px-2 py-1 text-xs text-slate-100 focus:border-indigo-500 focus:outline-none"
                    />
                    <input
                      type="text"
                      placeholder="主题说明（可选）"
                      value={editThemeDesc}
                      onChange={(e) => setEditThemeDesc(e.target.value)}
                      className="w-full rounded bg-slate-900 border border-slate-700 px-2 py-1 text-xs text-slate-100 focus:border-indigo-500 focus:outline-none"
                    />
                    <div className="flex justify-end gap-1.5">
                      <button
                        type="button"
                        onClick={() => setEditingThemeId(null)}
                        className="px-2 py-0.5 text-[11px] text-slate-400 hover:text-slate-200 cursor-pointer"
                      >
                        取消
                      </button>
                      <button
                        type="button"
                        onClick={() => handleSaveThemeEdit(t.id)}
                        className="px-2 py-0.5 rounded bg-indigo-600 text-[11px] text-white cursor-pointer"
                      >
                        保存
                      </button>
                    </div>
                  </div>
                );
              }

              return (
                <div
                  key={t.id}
                  onClick={() => {
                    setSelectedThemeId(t.id);
                    setConfirmDeleteThemeId(null);
                  }}
                  className={`group rounded-lg p-2.5 cursor-pointer transition-all border ${
                    active
                      ? 'bg-indigo-500/15 border-indigo-500/40 shadow-sm'
                      : 'bg-slate-900/40 border-transparent hover:bg-slate-800/70 hover:border-slate-700/60'
                  } ${t.is_archived ? 'opacity-65' : ''}`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-1.5 min-w-0">
                      <span className="text-xs font-semibold text-slate-100 truncate">
                        {t.name}
                      </span>
                      {t.is_archived && (
                        <span className="text-[10px] px-1.5 py-0.2 rounded bg-slate-800 text-slate-400 border border-slate-700 shrink-0">
                          已归档
                        </span>
                      )}
                    </div>
                    <span className="text-[11px] font-mono tabular-nums px-1.5 py-0.5 rounded bg-slate-800/90 text-slate-300 shrink-0">
                      {t.stock_count}
                    </span>
                  </div>

                  {t.description && (
                    <p className="text-[11px] text-slate-400 truncate mt-1">{t.description}</p>
                  )}

                  {/* Row Actions */}
                  <div
                    className={`mt-2 pt-1.5 border-t border-slate-800/60 flex items-center justify-end gap-1 ${
                      active || isConfirmDelete
                        ? 'opacity-100'
                        : 'opacity-0 group-hover:opacity-100'
                    } transition-opacity`}
                    onClick={(e) => e.stopPropagation()}
                  >
                    {isConfirmDelete ? (
                      <>
                        <span className="text-[10px] text-rose-300 mr-auto">确认删除？</span>
                        <button
                          type="button"
                          onClick={() => handleDeleteTheme(t.id)}
                          className="px-2 py-0.5 rounded bg-rose-600 hover:bg-rose-500 text-[10px] text-white cursor-pointer"
                        >
                          确定
                        </button>
                        <button
                          type="button"
                          onClick={() => setConfirmDeleteThemeId(null)}
                          className="px-2 py-0.5 rounded bg-slate-800 text-[10px] text-slate-300 cursor-pointer"
                        >
                          取消
                        </button>
                      </>
                    ) : (
                      <>
                        <button
                          type="button"
                          title="重命名 / 编辑说明"
                          onClick={() => {
                            setEditingThemeId(t.id);
                            setEditThemeName(t.name);
                            setEditThemeDesc(t.description);
                          }}
                          className="p-1 rounded text-slate-400 hover:text-slate-100 hover:bg-slate-800 cursor-pointer"
                        >
                          <Pencil className="w-3 h-3" />
                        </button>
                        <button
                          type="button"
                          title={t.is_archived ? '取消归档' : '归档主题'}
                          onClick={() => handleToggleArchive(t)}
                          className="p-1 rounded text-slate-400 hover:text-amber-300 hover:bg-slate-800 cursor-pointer"
                        >
                          {t.is_archived ? (
                            <ArchiveRestore className="w-3 h-3" />
                          ) : (
                            <Archive className="w-3 h-3" />
                          )}
                        </button>
                        <button
                          type="button"
                          title="删除主题"
                          onClick={() => setConfirmDeleteThemeId(t.id)}
                          className="p-1 rounded text-slate-400 hover:text-rose-400 hover:bg-slate-800 cursor-pointer"
                        >
                          <Trash2 className="w-3 h-3" />
                        </button>
                      </>
                    )}
                  </div>
                </div>
              );
            })
          )}
        </div>

        {/* Footer Archive Toggle */}
        <div className="px-3 py-2.5 border-t border-slate-800/80">
          <label className="inline-flex items-center gap-2 text-xs text-slate-400 cursor-pointer">
            <input
              type="checkbox"
              checked={includeArchived}
              onChange={(e) => setIncludeArchived(e.target.checked)}
              className="rounded border-slate-600 bg-slate-950 text-indigo-500 focus:ring-0"
            />
            显示已归档主题
          </label>
        </div>
      </aside>

      {/* Main Content */}
      <main className="flex-1 overflow-y-auto">
        <div className="max-w-[1440px] mx-auto p-5 space-y-4">
          {bannerError && (
            <div className="rounded-xl border border-rose-500/40 bg-rose-950/40 px-4 py-3 text-xs text-rose-200 flex items-center justify-between">
              <span className="flex items-center gap-2">
                <AlertCircle className="w-4 h-4 text-rose-400 shrink-0" />
                {bannerError}
              </span>
              <button
                type="button"
                onClick={() => setBannerError(null)}
                className="text-rose-300 hover:text-white ml-4 cursor-pointer"
              >
                关闭
              </button>
            </div>
          )}

          {!selectedTheme ? (
            <div className="rounded-2xl border border-dashed border-slate-800 bg-slate-900/30 py-24 text-center space-y-3">
              <Layers className="w-8 h-8 text-indigo-400 mx-auto" />
              <div className="text-sm font-semibold text-slate-200">
                请选择或创建一个{market === 'CN' ? ' A 股' : '美股'}细分主题
              </div>
              <p className="text-xs text-slate-400 max-w-md mx-auto">
                {market === 'CN'
                  ? '沉淀每个 A 股题材的核心正宗标的、股性与历史辨识度，盘中一键直达东方财富看盘。'
                  : '归类美股细分赛道，复盘时点击「推送到长桥」即可一键覆盖写入【动态复盘】分组。'}
              </p>
            </div>
          ) : (
            <>
              {/* Theme Header */}
              <section className="rounded-xl border border-slate-800/80 bg-slate-900/70 p-4 flex flex-wrap items-center justify-between gap-4">
                <div className="space-y-1">
                  <div className="flex items-center gap-2.5 flex-wrap">
                    <span
                      className={`text-[11px] font-semibold px-2 py-0.5 rounded border ${
                        selectedTheme.market === 'CN'
                          ? 'bg-rose-500/20 text-rose-300 border-rose-500/30'
                          : 'bg-sky-500/20 text-sky-300 border-sky-500/30'
                      }`}
                    >
                      {selectedTheme.market === 'CN' ? 'A 股 CN' : '美股 US'}
                    </span>
                    <h2 className="text-base font-bold text-slate-100">{selectedTheme.name}</h2>
                    <span className="text-xs text-slate-400 tabular-nums">
                      ({selectedTheme.stock_count} 只标的)
                    </span>
                    {selectedTheme.is_archived && (
                      <span className="text-[11px] px-2 py-0.5 rounded bg-slate-800 text-slate-400 border border-slate-700">
                        已归档
                      </span>
                    )}
                  </div>
                  {selectedTheme.description && (
                    <p className="text-xs text-slate-400">{selectedTheme.description}</p>
                  )}
                </div>

                {selectedTheme.market === 'US' && (
                  <div className="flex items-center gap-3 flex-wrap">
                    {lbStatus && (
                      <span
                        title={lbStatus.message}
                        className={`inline-flex items-center gap-1.5 text-[11px] px-2.5 py-1 rounded-lg border ${
                          lbStatus.configured
                            ? 'bg-emerald-950/30 border-emerald-500/30 text-emerald-300'
                            : 'bg-amber-950/30 border-amber-500/30 text-amber-300'
                        }`}
                      >
                        <span
                          className={`w-1.5 h-1.5 rounded-full ${
                            lbStatus.configured ? 'bg-emerald-400' : 'bg-amber-400'
                          }`}
                        />
                        {lbStatus.configured ? '长桥已就绪 · 目标组【动态复盘】' : '长桥未就绪'}
                      </span>
                    )}

                    <button
                      type="button"
                      disabled={pushingLb || (lbStatus !== null && !lbStatus.configured)}
                      onClick={handlePushLongbridge}
                      className="inline-flex items-center gap-2 px-4 py-2 rounded-lg text-xs font-semibold bg-emerald-600 hover:bg-emerald-500 text-white shadow-lg shadow-emerald-900/30 transition-all cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed"
                    >
                      {pushingLb ? (
                        <Loader2 className="w-3.5 h-3.5 animate-spin" />
                      ) : (
                        <Send className="w-3.5 h-3.5" />
                      )}
                      推送到长桥【动态复盘】
                    </button>
                  </div>
                )}
              </section>

              {/* Longbridge Push Result Banner */}
              {pushResult && (
                <div
                  className={`rounded-xl border px-4 py-3 text-xs space-y-2 ${
                    pushResult.failed_count === 0
                      ? 'border-emerald-500/40 bg-emerald-950/30 text-emerald-200'
                      : pushResult.success_count > 0
                        ? 'border-amber-500/40 bg-amber-950/30 text-amber-200'
                        : 'border-rose-500/40 bg-rose-950/40 text-rose-200'
                  }`}
                >
                  <div className="flex items-center justify-between gap-3">
                    <div className="flex items-center gap-2 font-semibold">
                      {pushResult.failed_count === 0 ? (
                        <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0" />
                      ) : (
                        <ShieldAlert className="w-4 h-4 text-amber-400 shrink-0" />
                      )}
                      <span>{pushResult.message}</span>
                    </div>
                    <button
                      type="button"
                      onClick={() => setPushResult(null)}
                      className="p-0.5 text-slate-400 hover:text-white cursor-pointer"
                    >
                      <X className="w-4 h-4" />
                    </button>
                  </div>

                  {pushResult.succeeded_symbols.length > 0 && (
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="text-[11px] opacity-80">
                        成功 ({pushResult.success_count})：
                      </span>
                      {pushResult.succeeded_symbols.map((sym) => (
                        <span
                          key={sym}
                          className="px-2 py-0.5 rounded bg-slate-900/80 border border-slate-700 font-mono text-[11px]"
                        >
                          {sym}
                        </span>
                      ))}
                    </div>
                  )}

                  {pushResult.failed_symbols.length > 0 && (
                    <div className="space-y-1">
                      <span className="text-[11px] text-rose-300 font-semibold">
                        失败代码 ({pushResult.failed_count})：
                      </span>
                      <div className="flex flex-wrap gap-2">
                        {pushResult.failed_symbols.map((f) => (
                          <span
                            key={f.symbol}
                            className="px-2 py-0.5 rounded bg-rose-950/60 border border-rose-500/40 text-[11px] font-mono text-rose-200"
                          >
                            {f.symbol} ({f.reason})
                          </span>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              )}

              {/* 3-Second Quick-Add Bar */}
              <section className="rounded-xl border border-slate-800/80 bg-slate-900/70 p-4 space-y-3">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-semibold text-slate-200 flex items-center gap-1.5">
                    <Plus className="w-3.5 h-3.5 text-indigo-400" />
                    3 秒极速入库（自动调用现有行情接口校验代码并补全名称）
                  </span>
                  {selectedTheme.market === 'US' && (
                    <button
                      type="button"
                      onClick={() => setShowUsExtraTags((v) => !v)}
                      className="inline-flex items-center gap-1 text-[11px] text-slate-400 hover:text-indigo-300 cursor-pointer"
                    >
                      <Tag className="w-3 h-3" />
                      {showUsExtraTags ? '收起基因标签' : '补充基因标签（可选）'}
                    </button>
                  )}
                </div>

                <form onSubmit={handleAddStock} className="flex flex-wrap items-center gap-2.5">
                  <div className="flex items-center gap-1.5">
                    <input
                      type="text"
                      value={symbolInput}
                      onChange={(e) => {
                        setSymbolInput(e.target.value);
                        if (lookupResult) setLookupResult(null);
                        if (lookupError) setLookupError(null);
                      }}
                      onBlur={() => handleLookupSymbol(symbolInput)}
                      placeholder={
                        selectedTheme.market === 'CN'
                          ? '输入代码如 600519 / 300750'
                          : '输入代码如 NVDA / BRK.B'
                      }
                      className="w-48 rounded-lg bg-slate-950 border border-slate-700 px-3 py-1.5 text-xs font-mono text-slate-100 placeholder:text-slate-500 placeholder:font-sans focus:border-indigo-500 focus:outline-none"
                    />
                    <button
                      type="button"
                      disabled={lookingUp || !symbolInput.trim()}
                      onClick={() => handleLookupSymbol(symbolInput)}
                      className="px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-[11px] text-slate-200 disabled:opacity-40 cursor-pointer"
                    >
                      {lookingUp ? '校验中...' : '校验'}
                    </button>
                  </div>

                  {(selectedTheme.market === 'CN' || showUsExtraTags) && (
                    <>
                      <select
                        value={addRelevance}
                        onChange={(e) => setAddRelevance(e.target.value as RelevanceType | '')}
                        className="rounded-lg bg-slate-950 border border-slate-700 px-2.5 py-1.5 text-xs text-slate-200 focus:border-indigo-500 focus:outline-none"
                      >
                        <option value="">相关度（可选）</option>
                        {RELEVANCE_OPTIONS.map((opt) => (
                          <option key={opt} value={opt}>
                            {opt}
                          </option>
                        ))}
                      </select>

                      <select
                        value={addCharacter}
                        onChange={(e) => setAddCharacter(e.target.value as CharacterType | '')}
                        className="rounded-lg bg-slate-950 border border-slate-700 px-2.5 py-1.5 text-xs text-slate-200 focus:border-indigo-500 focus:outline-none"
                      >
                        <option value="">股性（可选）</option>
                        {CHARACTER_OPTIONS.map((opt) => (
                          <option key={opt} value={opt}>
                            {opt}
                          </option>
                        ))}
                      </select>

                      <select
                        value={addRecognition}
                        onChange={(e) => setAddRecognition(e.target.value as RecognitionType | '')}
                        className="rounded-lg bg-slate-950 border border-slate-700 px-2.5 py-1.5 text-xs text-slate-200 focus:border-indigo-500 focus:outline-none"
                      >
                        <option value="">辨识度（可选）</option>
                        {RECOGNITION_OPTIONS.map((opt) => (
                          <option key={opt} value={opt}>
                            {opt}
                          </option>
                        ))}
                      </select>
                    </>
                  )}

                  <input
                    type="text"
                    maxLength={200}
                    value={addLogic}
                    onChange={(e) => setAddLogic(e.target.value)}
                    placeholder={
                      selectedTheme.market === 'CN'
                        ? '一句话实锤（如：供货核心模组占营收40%）'
                        : '一句话逻辑备注（可选）'
                    }
                    className="flex-1 min-w-[220px] rounded-lg bg-slate-950 border border-slate-700 px-3 py-1.5 text-xs text-slate-100 placeholder:text-slate-500 focus:border-indigo-500 focus:outline-none"
                  />

                  <button
                    type="submit"
                    disabled={addingStock || !symbolInput.trim()}
                    className="inline-flex items-center gap-1.5 px-4 py-1.5 rounded-lg text-xs font-semibold bg-indigo-600 hover:bg-indigo-500 text-white disabled:opacity-40 cursor-pointer"
                  >
                    {addingStock ? (
                      <Loader2 className="w-3.5 h-3.5 animate-spin" />
                    ) : (
                      <Plus className="w-3.5 h-3.5" />
                    )}
                    加入主题
                  </button>
                </form>

                {/* Live lookup status */}
                {(lookupResult || lookupError) && (
                  <div className="text-xs">
                    {lookupResult ? (
                      <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md bg-emerald-950/40 border border-emerald-500/30 text-emerald-300">
                        <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400" />
                        校验通过：
                        <strong className="font-mono">{lookupResult.symbol}</strong>
                        <span>{lookupResult.name}</span>
                        <span className="text-[11px] opacity-75">（数据源：{lookupResult.source}）</span>
                      </span>
                    ) : (
                      <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md bg-rose-950/40 border border-rose-500/30 text-rose-300">
                        <AlertCircle className="w-3.5 h-3.5 text-rose-400" />
                        {lookupError}
                      </span>
                    )}
                  </div>
                )}
              </section>

              {/* Filter & Stocks Table */}
              <section className="rounded-xl border border-slate-800/80 bg-slate-900/70 overflow-hidden">
                <div className="p-4 border-b border-slate-800/80 flex flex-wrap items-center justify-between gap-3">
                  <div className="flex flex-wrap items-center gap-2.5">
                    <div className="relative">
                      <Search className="w-3.5 h-3.5 text-slate-500 absolute left-2.5 top-1/2 -translate-y-1/2" />
                      <input
                        type="text"
                        placeholder="搜索代码、名称或逻辑..."
                        value={searchFilter}
                        onChange={(e) => setSearchFilter(e.target.value)}
                        className="pl-8 pr-3 py-1.5 w-56 rounded-lg bg-slate-950 border border-slate-700/80 text-xs text-slate-100 placeholder:text-slate-500 focus:border-indigo-500 focus:outline-none"
                      />
                    </div>

                    {selectedTheme.market === 'CN' && (
                      <>
                        <select
                          value={relevanceFilter}
                          onChange={(e) =>
                            setRelevanceFilter(e.target.value as RelevanceType | '')
                          }
                          className="rounded-lg bg-slate-950 border border-slate-700/80 px-2.5 py-1.5 text-xs text-slate-200 focus:border-indigo-500 focus:outline-none"
                        >
                          <option value="">全部相关度</option>
                          {RELEVANCE_OPTIONS.map((opt) => (
                            <option key={opt} value={opt}>
                              {opt}
                            </option>
                          ))}
                        </select>

                        <select
                          value={characterFilter}
                          onChange={(e) =>
                            setCharacterFilter(e.target.value as CharacterType | '')
                          }
                          className="rounded-lg bg-slate-950 border border-slate-700/80 px-2.5 py-1.5 text-xs text-slate-200 focus:border-indigo-500 focus:outline-none"
                        >
                          <option value="">全部股性</option>
                          {CHARACTER_OPTIONS.map((opt) => (
                            <option key={opt} value={opt}>
                              {opt}
                            </option>
                          ))}
                        </select>

                        <select
                          value={recognitionFilter}
                          onChange={(e) =>
                            setRecognitionFilter(e.target.value as RecognitionType | '')
                          }
                          className="rounded-lg bg-slate-950 border border-slate-700/80 px-2.5 py-1.5 text-xs text-slate-200 focus:border-indigo-500 focus:outline-none"
                        >
                          <option value="">全部辨识度</option>
                          {RECOGNITION_OPTIONS.map((opt) => (
                            <option key={opt} value={opt}>
                              {opt}
                            </option>
                          ))}
                        </select>
                      </>
                    )}

                    {hasActiveFilters && (
                      <button
                        type="button"
                        onClick={() => {
                          setSearchFilter('');
                          setRelevanceFilter('');
                          setCharacterFilter('');
                          setRecognitionFilter('');
                        }}
                        className="px-2.5 py-1.5 rounded-lg text-xs text-slate-400 hover:text-slate-100 bg-slate-800/70 border border-slate-700 cursor-pointer"
                      >
                        重置筛选
                      </button>
                    )}
                  </div>

                  <span className="text-xs text-slate-400 tabular-nums">
                    当前显示 {stocks.length} 只
                  </span>
                </div>

                <div className="overflow-x-auto">
                  <table className="w-full text-left border-collapse">
                    <thead>
                      <tr className="border-b border-slate-800/80 bg-slate-950/60 text-[11px] font-semibold text-slate-400 whitespace-nowrap">
                        <th className="py-2.5 px-3">#</th>
                        <th className="py-2.5 px-3">代码 / 名称</th>
                        {selectedTheme.market === 'CN' && (
                          <>
                            <th className="py-2.5 px-3">相关度（纯度）</th>
                            <th className="py-2.5 px-3">股性（弹性）</th>
                            <th className="py-2.5 px-3">历史辨识度</th>
                          </>
                        )}
                        <th className="py-2.5 px-3 min-w-[240px]">
                          {selectedTheme.market === 'CN' ? '一句话实锤' : '一句话逻辑'}
                        </th>
                        <th className="py-2.5 px-3 whitespace-nowrap">更新时间</th>
                        <th className="py-2.5 px-3 text-right whitespace-nowrap">操作</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-800/60 text-xs">
                      {loadingStocks ? (
                        <tr>
                          <td
                            colSpan={selectedTheme.market === 'CN' ? 8 : 5}
                            className="py-12 text-center text-slate-500"
                          >
                            <Loader2 className="w-5 h-5 animate-spin inline mr-2" />
                            正在加载标的列表...
                          </td>
                        </tr>
                      ) : stocks.length === 0 ? (
                        <tr>
                          <td
                            colSpan={selectedTheme.market === 'CN' ? 8 : 5}
                            className="py-12 text-center text-slate-500"
                          >
                            {hasActiveFilters
                              ? '没有符合当前筛选条件的标的'
                              : '该主题下暂无标的，请在上方输入股票代码快速添加'}
                          </td>
                        </tr>
                      ) : (
                        stocks.map((row, idx) => {
                          const logicDraft = logicDrafts[row.id] ?? row.core_logic ?? '';
                          const usExpanded = Boolean(expandedUsRowTags[row.id]);
                          const hasUsTags = Boolean(
                            row.relevance || row.character || row.recognition,
                          );

                          return (
                            <tr
                              key={row.id}
                              className="hover:bg-slate-800/40 transition-colors align-middle"
                            >
                              <td className="py-2.5 px-3 tabular-nums text-slate-500">
                                {idx + 1}
                              </td>

                              <td className="py-2.5 px-3">
                                <div className="font-mono font-semibold text-slate-100">
                                  {row.symbol}
                                </div>
                                <div className="text-[11px] text-slate-300 mt-0.5">
                                  {row.name}
                                </div>
                                {row.other_themes.length > 0 && (
                                  <div className="flex flex-wrap gap-1 mt-1">
                                    {row.other_themes.map((ot) => (
                                      <button
                                        key={ot.id}
                                        type="button"
                                        title={`切换至主题「${ot.name}」`}
                                        onClick={() => setSelectedThemeId(ot.id)}
                                        className="px-1.5 py-0.2 rounded bg-slate-800 hover:bg-indigo-500/25 text-[10px] text-slate-400 hover:text-indigo-200 border border-slate-700 cursor-pointer"
                                      >
                                        +{ot.name}
                                      </button>
                                    ))}
                                  </div>
                                )}
                              </td>

                              {selectedTheme.market === 'CN' && (
                                <>
                                  <td className="py-2.5 px-3">
                                    <select
                                      value={row.relevance || ''}
                                      onChange={(e) =>
                                        handleUpdateStockField(row.id, {
                                          relevance:
                                            (e.target.value as RelevanceType) || null,
                                        })
                                      }
                                      className={`rounded-md border px-2 py-1 text-[11px] font-medium focus:outline-none cursor-pointer ${
                                        row.relevance
                                          ? RELEVANCE_STYLE[row.relevance]
                                          : 'bg-slate-950 border-slate-700 text-slate-400'
                                      }`}
                                    >
                                      <option value="">未标注</option>
                                      {RELEVANCE_OPTIONS.map((opt) => (
                                        <option key={opt} value={opt}>
                                          {opt}
                                        </option>
                                      ))}
                                    </select>
                                  </td>

                                  <td className="py-2.5 px-3">
                                    <select
                                      value={row.character || ''}
                                      onChange={(e) =>
                                        handleUpdateStockField(row.id, {
                                          character:
                                            (e.target.value as CharacterType) || null,
                                        })
                                      }
                                      className={`rounded-md border px-2 py-1 text-[11px] font-medium focus:outline-none cursor-pointer ${
                                        row.character
                                          ? CHARACTER_STYLE[row.character]
                                          : 'bg-slate-950 border-slate-700 text-slate-400'
                                      }`}
                                    >
                                      <option value="">未标注</option>
                                      {CHARACTER_OPTIONS.map((opt) => (
                                        <option key={opt} value={opt}>
                                          {opt}
                                        </option>
                                      ))}
                                    </select>
                                  </td>

                                  <td className="py-2.5 px-3">
                                    <select
                                      value={row.recognition || ''}
                                      onChange={(e) =>
                                        handleUpdateStockField(row.id, {
                                          recognition:
                                            (e.target.value as RecognitionType) || null,
                                        })
                                      }
                                      className={`rounded-md border px-2 py-1 text-[11px] font-medium focus:outline-none cursor-pointer ${
                                        row.recognition
                                          ? RECOGNITION_STYLE[row.recognition]
                                          : 'bg-slate-950 border-slate-700 text-slate-400'
                                      }`}
                                    >
                                      <option value="">未标注</option>
                                      {RECOGNITION_OPTIONS.map((opt) => (
                                        <option key={opt} value={opt}>
                                          {opt}
                                        </option>
                                      ))}
                                    </select>
                                  </td>
                                </>
                              )}

                              <td className="py-2.5 px-3 space-y-1.5">
                                <input
                                  type="text"
                                  maxLength={200}
                                  value={logicDraft}
                                  placeholder={
                                    selectedTheme.market === 'CN'
                                      ? '点击补充一句话实锤...'
                                      : '点击补充一句话逻辑...'
                                  }
                                  onChange={(e) =>
                                    setLogicDrafts((prev) => ({
                                      ...prev,
                                      [row.id]: e.target.value,
                                    }))
                                  }
                                  onBlur={() => {
                                    if (logicDraft.trim() !== (row.core_logic || '').trim()) {
                                      handleUpdateStockField(row.id, {
                                        core_logic: logicDraft.trim(),
                                      });
                                    }
                                  }}
                                  onKeyDown={(e) => {
                                    if (e.key === 'Enter') {
                                      e.currentTarget.blur();
                                    }
                                  }}
                                  className="w-full rounded-md bg-slate-950/70 border border-slate-800 hover:border-slate-700 focus:border-indigo-500 px-2.5 py-1 text-xs text-slate-200 placeholder:text-slate-600 focus:outline-none"
                                />

                                {selectedTheme.market === 'US' && (hasUsTags || usExpanded) && (
                                  <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
                                    <select
                                      value={row.relevance || ''}
                                      onChange={(e) =>
                                        handleUpdateStockField(row.id, {
                                          relevance:
                                            (e.target.value as RelevanceType) || null,
                                        })
                                      }
                                      className="rounded bg-slate-950 border border-slate-800 px-1.5 py-0.5 text-[10px] text-slate-300"
                                    >
                                      <option value="">相关度</option>
                                      {RELEVANCE_OPTIONS.map((opt) => (
                                        <option key={opt} value={opt}>
                                          {opt}
                                        </option>
                                      ))}
                                    </select>
                                    <select
                                      value={row.character || ''}
                                      onChange={(e) =>
                                        handleUpdateStockField(row.id, {
                                          character:
                                            (e.target.value as CharacterType) || null,
                                        })
                                      }
                                      className="rounded bg-slate-950 border border-slate-800 px-1.5 py-0.5 text-[10px] text-slate-300"
                                    >
                                      <option value="">股性</option>
                                      {CHARACTER_OPTIONS.map((opt) => (
                                        <option key={opt} value={opt}>
                                          {opt}
                                        </option>
                                      ))}
                                    </select>
                                    <select
                                      value={row.recognition || ''}
                                      onChange={(e) =>
                                        handleUpdateStockField(row.id, {
                                          recognition:
                                            (e.target.value as RecognitionType) || null,
                                        })
                                      }
                                      className="rounded bg-slate-950 border border-slate-800 px-1.5 py-0.5 text-[10px] text-slate-300"
                                    >
                                      <option value="">辨识度</option>
                                      {RECOGNITION_OPTIONS.map((opt) => (
                                        <option key={opt} value={opt}>
                                          {opt}
                                        </option>
                                      ))}
                                    </select>
                                  </div>
                                )}
                              </td>

                              <td className="py-2.5 px-3 text-[11px] tabular-nums text-slate-400 whitespace-nowrap">
                                {formatDateTime(row.updated_at)}
                              </td>

                              <td className="py-2.5 px-3 text-right whitespace-nowrap">
                                <div className="inline-flex items-center gap-1.5">
                                  {selectedTheme.market === 'CN' && row.eastmoney_url && (
                                    <a
                                      href={row.eastmoney_url}
                                      target="_blank"
                                      rel="noopener noreferrer"
                                      className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-slate-800/90 hover:bg-indigo-500/30 text-[11px] text-indigo-300 border border-slate-700/80 transition-colors"
                                    >
                                      东财K线
                                      <ExternalLink className="w-3 h-3" />
                                    </a>
                                  )}

                                  {selectedTheme.market === 'US' && !hasUsTags && (
                                    <button
                                      type="button"
                                      title="补充基因标签"
                                      onClick={() =>
                                        setExpandedUsRowTags((prev) => ({
                                          ...prev,
                                          [row.id]: !prev[row.id],
                                        }))
                                      }
                                      className="p-1.5 rounded-md text-slate-400 hover:text-indigo-300 hover:bg-slate-800 cursor-pointer"
                                    >
                                      <Tag className="w-3.5 h-3.5" />
                                    </button>
                                  )}

                                  <button
                                    type="button"
                                    title="从当前主题移出"
                                    onClick={() => handleRemoveStock(row.id)}
                                    className="p-1.5 rounded-md text-slate-400 hover:text-rose-400 hover:bg-slate-800 cursor-pointer"
                                  >
                                    <Trash2 className="w-3.5 h-3.5" />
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
            </>
          )}
        </div>
      </main>
    </div>
  );
};
