import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  ChevronDown,
  ChevronRight,
  ChevronsDownUp,
  ChevronsUpDown,
  ExternalLink,
  Maximize2,
  Minimize2,
  RotateCcw,
  Trash2,
  ZoomIn,
  ZoomOut,
} from 'lucide-react';
import type {
  CharacterType,
  RecognitionType,
  RelevanceType,
  Theme,
  ThemeStockItem,
} from '../types/screener';

interface ThemeMindMapProps {
  theme: Theme;
  stocks: ThemeStockItem[];
  onRemoveStock: (linkId: number) => void;
  onSelectOtherTheme?: (themeId: number) => void;
}

const UNGROUPED_KEY = '__UNGROUPED__';
const MIN_ZOOM = 0.4;
const MAX_ZOOM = 2.0;
const ZOOM_STEP = 0.1;

function clampZoom(value: number): number {
  return Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, Math.round(value * 100) / 100));
}

const RELEVANCE_PILL: Record<RelevanceType, string> = {
  核心正宗: 'bg-[#FEF2F2] text-[#B91C1C]',
  产业链受益: 'bg-subtle text-ink-secondary',
  纯情绪蹭概念: 'bg-surface border border-hairline text-ink-muted',
};

const CHARACTER_PILL: Record<CharacterType, string> = {
  连板妖股: 'bg-[#FFFBEB] text-[#B45309]',
  趋势中军: 'bg-subtle text-ink-secondary',
  '20cm弹性': 'bg-[#ECFDF5] text-[#047857]',
  跟风老庄: 'bg-surface border border-hairline text-ink-muted',
};

const RECOGNITION_PILL: Record<RecognitionType, string> = {
  老龙头: 'bg-[#FFFBEB] text-[#B45309]',
  核心前排: 'bg-[#ECFDF5] text-[#047857]',
  补涨小弟: 'bg-surface border border-hairline text-ink-muted',
};

export const ThemeMindMap: React.FC<ThemeMindMapProps> = ({
  theme,
  stocks,
  onRemoveStock,
  onSelectOtherTheme,
}) => {
  const [collapsedMap, setCollapsedMap] = useState<Record<string, boolean>>({});
  const [rootCollapsed, setRootCollapsed] = useState(false);
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const [isPanning, setIsPanning] = useState(false);
  const panStartRef = useRef<{ x: number; y: number; originX: number; originY: number } | null>(
    null,
  );
  const canvasRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const el = canvasRef.current;
    if (!el) return;
    const handleWheel = (e: WheelEvent) => {
      e.preventDefault();
      const direction = e.deltaY < 0 ? 1 : -1;
      setZoom((prev) => clampZoom(prev + direction * ZOOM_STEP));
    };
    el.addEventListener('wheel', handleWheel, { passive: false });
    return () => el.removeEventListener('wheel', handleWheel);
  }, []);

  useEffect(() => {
    if (!isFullscreen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setIsFullscreen(false);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [isFullscreen]);

  const handleResetView = () => {
    setZoom(1);
    setPan({ x: 0, y: 0 });
  };

  const handlePointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0) return;
    const target = e.target as HTMLElement;
    if (target.closest('button, a, input, select, textarea')) return;
    e.currentTarget.setPointerCapture(e.pointerId);
    setIsPanning(true);
    panStartRef.current = {
      x: e.clientX,
      y: e.clientY,
      originX: pan.x,
      originY: pan.y,
    };
  };

  const handlePointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!panStartRef.current) return;
    const dx = e.clientX - panStartRef.current.x;
    const dy = e.clientY - panStartRef.current.y;
    setPan({
      x: panStartRef.current.originX + dx,
      y: panStartRef.current.originY + dy,
    });
  };

  const handlePointerUp = (e: React.PointerEvent<HTMLDivElement>) => {
    if (panStartRef.current) {
      e.currentTarget.releasePointerCapture(e.pointerId);
    }
    panStartRef.current = null;
    setIsPanning(false);
  };

  const groups = useMemo(() => {
    const map = new Map<string, ThemeStockItem[]>();
    for (const s of stocks) {
      const key = s.sub_theme?.trim() ? s.sub_theme.trim() : UNGROUPED_KEY;
      const list = map.get(key) ?? [];
      list.push(s);
      map.set(key, list);
    }

    const entries = Array.from(map.entries()).map(([key, items]) => ({
      key,
      label: key === UNGROUPED_KEY ? '未细分归类' : key,
      isUngrouped: key === UNGROUPED_KEY,
      items,
    }));

    entries.sort((a, b) => {
      if (a.isUngrouped !== b.isUngrouped) return a.isUngrouped ? 1 : -1;
      if (b.items.length !== a.items.length) return b.items.length - a.items.length;
      return a.label.localeCompare(b.label, 'zh-CN');
    });

    return entries;
  }, [stocks]);

  const hasAnySubThemes = useMemo(
    () => groups.some((g) => !g.isUngrouped),
    [groups],
  );

  const namedBranchCount = groups.filter((g) => !g.isUngrouped).length;

  const toggleBranch = (key: string) => {
    setCollapsedMap((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  const expandAll = () => {
    setRootCollapsed(false);
    setCollapsedMap({});
  };

  const collapseAll = () => {
    const next: Record<string, boolean> = {};
    for (const g of groups) {
      next[g.key] = true;
    }
    setCollapsedMap(next);
  };

  const renderStockLeaf = (row: ThemeStockItem) => (
    <div
      key={row.id}
      className="group relative w-[290px] sm:w-[320px] rounded-xl bg-surface border border-hairline hover:border-control shadow-xs px-3.5 py-2.5 transition-all"
    >
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex items-center gap-1.5 flex-wrap">
            <span className="font-mono text-xs font-semibold text-ink">{row.symbol}</span>
            <span className="text-xs text-ink-secondary truncate">{row.name}</span>
          </div>
        </div>
        <div className="flex items-center gap-1 shrink-0 opacity-70 group-hover:opacity-100 transition-opacity">
          {theme.market === 'CN' && row.eastmoney_url && (
            <a
              href={row.eastmoney_url}
              target="_blank"
              rel="noopener noreferrer"
              title="打开东方财富 K 线"
              className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded-md bg-subtle hover:bg-brand-tint text-[10px] font-medium text-ink-secondary hover:text-brand"
            >
              东财
              <ExternalLink className="w-2.5 h-2.5" />
            </a>
          )}
          <button
            type="button"
            title="从当前主题移出"
            onClick={() => onRemoveStock(row.id)}
            className="p-1 rounded-md text-ink-muted hover:text-crimson hover:bg-crimson-bg cursor-pointer"
          >
            <Trash2 className="w-3 h-3" />
          </button>
        </div>
      </div>

      {(row.relevance || row.character || row.recognition) && (
        <div className="flex flex-wrap gap-1 mt-1.5">
          {row.relevance && (
            <span className={`text-[10px] font-medium px-1.5 py-0.5 rounded-full ${RELEVANCE_PILL[row.relevance]}`}>
              {row.relevance}
            </span>
          )}
          {row.character && (
            <span className={`text-[10px] font-medium px-1.5 py-0.5 rounded-full ${CHARACTER_PILL[row.character]}`}>
              {row.character}
            </span>
          )}
          {row.recognition && (
            <span className={`text-[10px] font-medium px-1.5 py-0.5 rounded-full ${RECOGNITION_PILL[row.recognition]}`}>
              {row.recognition}
            </span>
          )}
        </div>
      )}

      {row.core_logic && (
        <p className="text-[11px] text-ink-secondary mt-1.5 leading-relaxed line-clamp-2" title={row.core_logic}>
          {row.core_logic}
        </p>
      )}

      {row.other_themes.length > 0 && (
        <div className="flex flex-wrap gap-1 mt-1.5">
          {row.other_themes.map((ot) => (
            <button
              key={ot.id}
              type="button"
              onClick={() => onSelectOtherTheme?.(ot.id)}
              className="px-1.5 py-0.5 rounded-full bg-subtle hover:bg-brand-tint text-[10px] text-ink-muted hover:text-brand cursor-pointer"
            >
              +{ot.name}
            </button>
          ))}
        </div>
      )}
    </div>
  );

  return (
    <div
      className={
        isFullscreen
          ? 'fixed inset-0 z-50 bg-surface flex flex-col'
          : 'flex flex-col'
      }
    >
      {/* Mini control bar */}
      <div className="px-4 py-2 border-b border-hairline bg-[#FAFAFB] flex flex-wrap items-center justify-between gap-2 text-[11px] shrink-0">
        <div className="flex items-center gap-2 min-w-0">
          {isFullscreen && (
            <span className="font-semibold text-ink text-xs truncate">
              {theme.name}
            </span>
          )}
          <span className="text-ink-muted">
            {hasAnySubThemes
              ? `${namedBranchCount} 个细分方向 · 共 ${stocks.length} 只标的（滚轮缩放 · 拖动平移 · 点击节点展开/收起）`
              : `共 ${stocks.length} 只标的（滚轮缩放 · 拖动平移）`}
          </span>
        </div>
        <div className="flex items-center gap-1.5 flex-wrap">
          {/* Zoom controls */}
          <div className="inline-flex items-center rounded-md bg-surface border border-control overflow-hidden">
            <button
              type="button"
              title="缩小"
              aria-label="缩小思维导图"
              disabled={zoom <= MIN_ZOOM}
              onClick={() => setZoom((prev) => clampZoom(prev - ZOOM_STEP))}
              className="p-1 text-ink-secondary hover:text-ink hover:bg-subtle disabled:opacity-40 cursor-pointer"
            >
              <ZoomOut className="w-3.5 h-3.5" />
            </button>
            <button
              type="button"
              title="点击重置为 100%"
              onClick={handleResetView}
              className="px-2 py-0.5 font-mono tabular-nums text-[11px] text-ink border-x border-hairline hover:bg-subtle cursor-pointer min-w-[46px]"
            >
              {Math.round(zoom * 100)}%
            </button>
            <button
              type="button"
              title="放大"
              aria-label="放大思维导图"
              disabled={zoom >= MAX_ZOOM}
              onClick={() => setZoom((prev) => clampZoom(prev + ZOOM_STEP))}
              className="p-1 text-ink-secondary hover:text-ink hover:bg-subtle disabled:opacity-40 cursor-pointer"
            >
              <ZoomIn className="w-3.5 h-3.5" />
            </button>
          </div>

          {(zoom !== 1 || pan.x !== 0 || pan.y !== 0) && (
            <button
              type="button"
              title="重置视图位置与缩放"
              onClick={handleResetView}
              className="inline-flex items-center gap-1 px-2 py-1 rounded-md bg-surface border border-control text-ink-secondary hover:text-ink cursor-pointer"
            >
              <RotateCcw className="w-3 h-3" />
              重置
            </button>
          )}

          <button
            type="button"
            onClick={expandAll}
            className="inline-flex items-center gap-1 px-2 py-1 rounded-md bg-surface border border-control text-ink-secondary hover:text-ink cursor-pointer"
          >
            <ChevronsUpDown className="w-3 h-3" />
            全部展开
          </button>
          <button
            type="button"
            onClick={collapseAll}
            className="inline-flex items-center gap-1 px-2 py-1 rounded-md bg-surface border border-control text-ink-secondary hover:text-ink cursor-pointer"
          >
            <ChevronsDownUp className="w-3 h-3" />
            全部折叠
          </button>
          <button
            type="button"
            onClick={() => setIsFullscreen((v) => !v)}
            title={isFullscreen ? '退出全屏 (Esc)' : '全屏查看思维导图'}
            className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-md border font-medium cursor-pointer ${
              isFullscreen
                ? 'bg-brand text-white border-brand hover:bg-brand-hover'
                : 'bg-surface border-control text-ink-secondary hover:text-ink hover:bg-subtle'
            }`}
          >
            {isFullscreen ? (
              <>
                <Minimize2 className="w-3 h-3" />
                退出全屏
              </>
            ) : (
              <>
                <Maximize2 className="w-3 h-3" />
                全屏
              </>
            )}
          </button>
        </div>
      </div>

      {/* Dot-grid mind-map canvas */}
      <div
        ref={canvasRef}
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={handlePointerUp}
        onPointerCancel={handlePointerUp}
        className={`overflow-hidden select-none p-6 ${
          isFullscreen ? 'flex-1' : 'min-h-[400px] h-[62vh]'
        } ${isPanning ? 'cursor-grabbing' : 'cursor-grab'}`}
        style={{
          backgroundColor: '#FAFAFB',
          backgroundImage: 'radial-gradient(#E4E4E7 1px, transparent 1px)',
          backgroundSize: `${20 * zoom}px ${20 * zoom}px`,
          backgroundPosition: `${pan.x}px ${pan.y}px`,
        }}
      >
        {stocks.length === 0 ? (
          <div className="py-16 text-center text-xs text-ink-muted">
            暂无可展示的标的，请先添加或通过 AI 导入。
          </div>
        ) : (
          <div
            className="inline-flex items-center gap-0 min-w-max origin-top-left"
            style={{
              transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom})`,
            }}
          >
            {/* Level 0: Root Theme Node */}
            <button
              type="button"
              onClick={() => setRootCollapsed((v) => !v)}
              className="shrink-0 text-left rounded-2xl bg-brand text-white px-5 py-3.5 shadow-card hover:bg-brand-hover transition-colors cursor-pointer max-w-[240px]"
            >
              <div className="flex items-center gap-2">
                <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-white/15 text-white/90">
                  {theme.market === 'CN' ? 'A股' : '美股'}
                </span>
                <span className="text-[11px] font-mono tabular-nums text-white/80">
                  {stocks.length} 只
                </span>
                {rootCollapsed ? (
                  <ChevronRight className="w-3.5 h-3.5 ml-auto text-white/80" />
                ) : (
                  <ChevronDown className="w-3.5 h-3.5 ml-auto text-white/80" />
                )}
              </div>
              <div className="text-sm font-semibold mt-1.5 leading-snug">{theme.name}</div>
              {theme.description && (
                <div className="text-[11px] text-white/75 mt-1 line-clamp-2 leading-relaxed">
                  {theme.description}
                </div>
              )}
            </button>

            {!rootCollapsed && (
              <>
                {/* Horizontal stem out of Root */}
                <div className="w-8 h-[1.5px] bg-control shrink-0" aria-hidden="true" />

                {/* If no named sub-themes exist, branch stocks directly from root */}
                {!hasAnySubThemes ? (
                  <div className="relative flex flex-col gap-3">
                    {stocks.map((row, idx) => {
                      const isFirst = idx === 0;
                      const isLast = idx === stocks.length - 1;
                      const isOnly = stocks.length === 1;
                      return (
                        <div key={row.id} className="relative flex items-center pl-6">
                          {!isOnly && (
                            <span
                              aria-hidden="true"
                              className="absolute left-0 w-[1.5px] bg-control"
                              style={{
                                top: isFirst ? '50%' : '-6px',
                                bottom: isLast ? '50%' : '-6px',
                              }}
                            />
                          )}
                          <span
                            aria-hidden="true"
                            className="absolute left-0 top-1/2 -translate-y-1/2 w-6 h-[1.5px] bg-control"
                          />
                          {renderStockLeaf(row)}
                        </div>
                      );
                    })}
                  </div>
                ) : (
                  /* Level 1: Sub-theme branches */
                  <div className="relative flex flex-col gap-5">
                    {groups.map((group, gIdx) => {
                      const isFirstG = gIdx === 0;
                      const isLastG = gIdx === groups.length - 1;
                      const isOnlyG = groups.length === 1;
                      const isCollapsed = Boolean(collapsedMap[group.key]);

                      return (
                        <div key={group.key} className="relative flex items-center pl-6">
                          {!isOnlyG && (
                            <span
                              aria-hidden="true"
                              className="absolute left-0 w-[1.5px] bg-control"
                              style={{
                                top: isFirstG ? '50%' : '-10px',
                                bottom: isLastG ? '50%' : '-10px',
                              }}
                            />
                          )}
                          <span
                            aria-hidden="true"
                            className="absolute left-0 top-1/2 -translate-y-1/2 w-6 h-[1.5px] bg-control"
                          />

                          {/* Sub-theme Branch Node */}
                          <button
                            type="button"
                            onClick={() => toggleBranch(group.key)}
                            className={`shrink-0 inline-flex items-center gap-2 px-3.5 py-2 rounded-xl border shadow-xs transition-all cursor-pointer ${
                              group.isUngrouped
                                ? 'bg-subtle border-dashed border-control text-ink-secondary hover:text-ink'
                                : 'bg-surface border-hairline hover:border-brand text-ink'
                            }`}
                          >
                            <span className="text-xs font-semibold whitespace-nowrap">
                              {group.label}
                            </span>
                            <span className="text-[11px] font-mono tabular-nums px-1.5 py-0.5 rounded-md bg-subtle text-ink-secondary">
                              {group.items.length}
                            </span>
                            {isCollapsed ? (
                              <ChevronRight className="w-3.5 h-3.5 text-ink-muted" />
                            ) : (
                              <ChevronDown className="w-3.5 h-3.5 text-ink-muted" />
                            )}
                          </button>

                          {/* Level 2: Stock Leaf Nodes */}
                          {!isCollapsed && group.items.length > 0 && (
                            <>
                              <div className="w-6 h-[1.5px] bg-control shrink-0" aria-hidden="true" />
                              <div className="relative flex flex-col gap-2.5">
                                {group.items.map((row, sIdx) => {
                                  const isFirstS = sIdx === 0;
                                  const isLastS = sIdx === group.items.length - 1;
                                  const isOnlyS = group.items.length === 1;
                                  return (
                                    <div key={row.id} className="relative flex items-center pl-6">
                                      {!isOnlyS && (
                                        <span
                                          aria-hidden="true"
                                          className="absolute left-0 w-[1.5px] bg-control"
                                          style={{
                                            top: isFirstS ? '50%' : '-5px',
                                            bottom: isLastS ? '50%' : '-5px',
                                          }}
                                        />
                                      )}
                                      <span
                                        aria-hidden="true"
                                        className="absolute left-0 top-1/2 -translate-y-1/2 w-6 h-[1.5px] bg-control"
                                      />
                                      {renderStockLeaf(row)}
                                    </div>
                                  );
                                })}
                              </div>
                            </>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}
              </>
            )}
          </div>
        )}
      </div>
    </div>
  );
};
