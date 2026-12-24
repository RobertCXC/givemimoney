import React, { useEffect, useState } from 'react';
import {
  AlertCircle,
  CalendarDays,
  CandlestickChart,
  Loader2,
  Sparkles,
  X,
} from 'lucide-react';
import { api } from '../api/client';
import { PATTERN_BADGE_CLASSES } from '../styles/tokens';
import {
  FALLBACK_STRATEGIES,
  getStrategyShortName,
  type ColorScheme,
  type MarketType,
  type StockAppearanceHistoryResponse,
  type StrategyInfo,
  type ThemeMarketType,
} from '../types/screener';
import { getAppearanceBadgeTone } from './AppearanceBadge';

interface AppearanceHistoryModalProps {
  market: MarketType | ThemeMarketType;
  symbol: string;
  name: string;
  asOf?: string;
  strategies?: StrategyInfo[];
  colorScheme: ColorScheme;
  onClose: () => void;
  onOpenKline?: () => void;
  klineButtonLabel?: string;
  staticHistoryLoader?: () => Promise<StockAppearanceHistoryResponse>;
}

export const AppearanceHistoryModal: React.FC<AppearanceHistoryModalProps> = ({
  market,
  symbol,
  name,
  asOf,
  strategies = FALLBACK_STRATEGIES,
  colorScheme,
  onClose,
  onOpenKline,
  klineButtonLabel = '查看交互式 K 线',
  staticHistoryLoader,
}) => {
  const [data, setData] = useState<StockAppearanceHistoryResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);
    const promise = staticHistoryLoader
      ? staticHistoryLoader()
      : api.getStockAppearances(market, symbol, asOf, 30);
    promise
      .then((res) => {
        if (active) setData(res);
      })
      .catch((err: unknown) => {
        if (active) setError(err instanceof Error ? err.message : '加载 30 天上榜记录失败');
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [market, symbol, asOf, staticHistoryLoader]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [onClose]);

  const upText = colorScheme === 'cn' ? 'text-crimson' : 'text-emerald';
  const downText = colorScheme === 'cn' ? 'text-emerald' : 'text-crimson';
  const isAshare = market === 'ashare' || market === 'CN';
  const summary = data?.summary;

  return (
    <div
      className="fixed inset-0 z-50 bg-zinc-900/30 flex items-center justify-center p-4"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label={`${symbol} ${name} 近30天上榜记录`}
    >
      <div
        className="w-full max-w-2xl max-h-[85vh] flex flex-col rounded-xl bg-surface shadow-modal overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="px-5 py-3.5 border-b border-hairline flex items-center justify-between gap-4 shrink-0">
          <div className="flex items-center gap-2.5 flex-wrap min-w-0">
            <CalendarDays className="w-4 h-4 text-ink-secondary shrink-0" />
            <span className="font-mono text-base font-bold text-ink">{symbol}</span>
            <span className="text-sm font-medium text-ink-secondary truncate">{name}</span>
            <span className="text-[11px] font-mono px-2 py-0.5 rounded-full bg-subtle text-ink-secondary">
              {isAshare ? 'A股' : '美股'}
            </span>
            {summary && (
              <span
                className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-[11px] font-mono tabular-nums ${getAppearanceBadgeTone(summary.days_30d)}`}
              >
                近30天上榜 {summary.days_30d}
                {summary.observed_days_30d > 0 ? `/${summary.observed_days_30d}` : ''} 天
              </span>
            )}
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="关闭上榜记录弹窗"
            className="p-1.5 rounded-lg text-ink-muted hover:text-ink hover:bg-subtle transition-colors cursor-pointer shrink-0"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto p-5 space-y-4">
          {loading ? (
            <div className="py-16 flex flex-col items-center justify-center gap-2 text-ink-secondary text-xs">
              <Loader2 className="w-5 h-5 animate-spin text-brand" />
              正在统计近 30 天上榜记录...
            </div>
          ) : error ? (
            <div className="py-12 flex flex-col items-center justify-center gap-2 text-crimson text-xs text-center">
              <AlertCircle className="w-5 h-5" />
              {error}
            </div>
          ) : data && summary ? (
            <>
              {/* Window & Rule Strip */}
              <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-ink-muted px-3 py-2 rounded-lg bg-canvas/80 border border-hairline">
                <span className="font-mono tabular-nums">
                  统计窗口：{summary.window_start} ~ {summary.window_end}（共{' '}
                  {summary.observed_days_30d} 个选股日 / {summary.observed_sessions_30d} 次运行）
                </span>
                <span>按交易日去重计天数；同日重跑同策略只计 1 次</span>
              </div>

              {/* 4 Compact Summary KPIs */}
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                <div className="rounded-lg bg-canvas/70 border border-hairline px-3.5 py-2.5">
                  <div className="text-[11px] text-ink-secondary">上榜天数</div>
                  <div className="mt-0.5 text-lg font-bold font-mono tabular-nums text-ink">
                    {summary.days_30d}
                    <span className="text-xs font-normal text-ink-muted">
                      /{summary.observed_days_30d}天
                    </span>
                  </div>
                </div>
                <div className="rounded-lg bg-canvas/70 border border-hairline px-3.5 py-2.5">
                  <div className="text-[11px] text-ink-secondary">连续上榜</div>
                  <div className="mt-0.5 text-lg font-bold font-mono tabular-nums text-emerald">
                    {summary.streak_days > 0 ? `${summary.streak_days}天` : '0天'}
                  </div>
                </div>
                <div className="rounded-lg bg-canvas/70 border border-hairline px-3.5 py-2.5">
                  <div className="text-[11px] text-ink-secondary">策略命中次</div>
                  <div className="mt-0.5 text-lg font-bold font-mono tabular-nums text-ink">
                    {summary.strategy_hits_30d}
                    <span className="text-xs font-normal text-ink-muted">次</span>
                  </div>
                </div>
                <div className="rounded-lg bg-canvas/70 border border-hairline px-3.5 py-2.5">
                  <div className="text-[11px] text-ink-secondary">覆盖策略数</div>
                  <div className="mt-0.5 text-lg font-bold font-mono tabular-nums text-ink">
                    {summary.distinct_strategies_30d}
                    <span className="text-xs font-normal text-ink-muted">个</span>
                  </div>
                </div>
              </div>

              {/* Covered Strategies */}
              {summary.strategies_30d.length > 0 && (
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="text-[11px] text-ink-muted mr-1">命中策略：</span>
                  {summary.strategies_30d.map((sid) => (
                    <span
                      key={sid}
                      className="inline-flex items-center px-2 py-0.5 rounded-md text-[11px] font-medium bg-subtle text-ink"
                    >
                      {getStrategyShortName(sid, strategies)}
                    </span>
                  ))}
                </div>
              )}

              {/* Daily Timeline */}
              {data.daily_history.length === 0 ? (
                <div className="py-10 text-center text-xs text-ink-muted rounded-lg border border-dashed border-hairline">
                  近 30 天内该标的尚未被任何已完成的选股策略命中
                </div>
              ) : (
                <div className="space-y-2.5">
                  <div className="text-xs font-semibold text-ink">
                    逐日上榜明细（{data.daily_history.length} 天）
                  </div>
                  <div className="divide-y divide-hairline rounded-lg border border-hairline overflow-hidden">
                    {data.daily_history.map((day) => {
                      const isResonant = day.runs.length >= 2;
                      return (
                        <div key={day.date} className="px-4 py-3 bg-surface space-y-2">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <div className="flex items-center gap-2">
                              <span className="font-mono text-xs font-semibold tabular-nums text-ink">
                                {day.date}
                              </span>
                              {isResonant ? (
                                <span className="inline-flex items-center gap-0.5 px-2 py-0.5 rounded-full text-[10px] font-semibold bg-emerald-bg text-emerald">
                                  <Sparkles className="w-2.5 h-2.5" />
                                  共振 {day.runs.length} 策略
                                </span>
                              ) : (
                                <span className="text-[11px] text-ink-muted">1 策略命中</span>
                              )}
                            </div>
                          </div>

                          <div className="space-y-1.5">
                            {day.runs.map((entry) => {
                              const badgeClass =
                                PATTERN_BADGE_CLASSES[entry.pattern_tag] ||
                                'bg-subtle text-ink-secondary';
                              const chg =
                                typeof entry.change_pct === 'number' ? entry.change_pct : null;
                              const chgClass =
                                chg === null
                                  ? 'text-ink-muted'
                                  : chg > 0
                                    ? upText
                                    : chg < 0
                                      ? downText
                                      : 'text-ink-secondary';
                              return (
                                <div
                                  key={`${entry.date}-${entry.strategy}-${entry.run_id}`}
                                  className="flex flex-wrap items-center justify-between gap-2 rounded-md bg-canvas/60 px-3 py-1.5 text-[11px]"
                                >
                                  <div className="flex flex-wrap items-center gap-1.5 min-w-0">
                                    <span className="px-1.5 py-0.5 rounded bg-surface border border-hairline font-medium text-ink">
                                      {getStrategyShortName(entry.strategy, strategies)}
                                    </span>
                                    {entry.pattern_tag && (
                                      <span
                                        className={`px-2 py-0.5 rounded-full font-medium ${badgeClass}`}
                                      >
                                        {entry.pattern_tag}
                                      </span>
                                    )}
                                  </div>
                                  <div className="flex items-center gap-3 font-mono tabular-nums text-ink-secondary shrink-0">
                                    {typeof entry.close === 'number' && (
                                      <span className="text-ink font-medium">
                                        {entry.close.toFixed(2)}
                                      </span>
                                    )}
                                    {chg !== null && (
                                      <span className={chgClass}>
                                        {chg > 0 ? `+${chg.toFixed(2)}%` : `${chg.toFixed(2)}%`}
                                      </span>
                                    )}
                                    {typeof entry.rs_score === 'number' && (
                                      <span className="text-ink-muted">
                                        RS {entry.rs_score.toFixed(1)}
                                      </span>
                                    )}
                                  </div>
                                </div>
                              );
                            })}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}
            </>
          ) : null}
        </div>

        {/* Footer */}
        {onOpenKline && (
          <div className="px-5 py-3 border-t border-hairline bg-canvas/50 flex justify-end shrink-0">
            <button
              type="button"
              onClick={() => {
                onClose();
                onOpenKline();
              }}
              className="inline-flex items-center gap-1.5 h-8 px-3.5 rounded-lg text-xs font-semibold bg-brand hover:bg-brand-hover text-white transition-colors cursor-pointer"
            >
              <CandlestickChart className="w-3.5 h-3.5" />
              {klineButtonLabel}
            </button>
          </div>
        )}
      </div>
    </div>
  );
};
