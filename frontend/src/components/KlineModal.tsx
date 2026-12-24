import React, { useEffect, useRef, useState } from 'react';
import { createChart, ColorType, LineStyle } from 'lightweight-charts';
import { AlertCircle, CalendarDays, ExternalLink, Loader2, X } from 'lucide-react';
import { api } from '../api/client';
import {
  KLINE_MA_CONFIG,
  PATTERN_BADGE_CLASSES,
  UI_TOKENS,
  WEEKLY_KLINE_MA_CONFIG,
} from '../styles/tokens';
import type {
  AppearanceStats,
  ColorScheme,
  KlineIntervalType,
  KlineResponse,
  MarketType,
  StockRow,
} from '../types/screener';
import { getAppearanceBadgeTone } from './AppearanceBadge';

interface KlineModalProps {
  market: MarketType;
  stock: StockRow;
  asOf?: string;
  colorScheme: ColorScheme;
  onClose: () => void;
  onInspectAppearance?: () => void;
  staticKlineLoader?: (interval: KlineIntervalType) => Promise<KlineResponse>;
  externalUrl?: string;
  externalLabel?: string;
  hideAppearanceFetch?: boolean;
}

export const KlineModal: React.FC<KlineModalProps> = ({
  market,
  stock,
  asOf,
  colorScheme,
  onClose,
  onInspectAppearance,
  staticKlineLoader,
  externalUrl,
  externalLabel = '外部行情',
  hideAppearanceFetch = false,
}) => {
  const symbol = String(stock.code || stock.symbol || '');
  const defaultInterval: KlineIntervalType = String(stock.pattern_tag || '').startsWith('周线')
    ? 'weekly'
    : 'daily';
  const chartContainerRef = useRef<HTMLDivElement | null>(null);
  const [interval, setInterval] = useState<KlineIntervalType>(defaultInterval);
  const [data, setData] = useState<KlineResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [enabledDailyMa, setEnabledDailyMa] = useState<Record<string, boolean>>(() =>
    Object.fromEntries(KLINE_MA_CONFIG.map((m) => [m.key, m.defaultOn])),
  );
  const [enabledWeeklyMa, setEnabledWeeklyMa] = useState<Record<string, boolean>>(() =>
    Object.fromEntries(WEEKLY_KLINE_MA_CONFIG.map((m) => [m.key, m.defaultOn])),
  );
  const [fetchedAppearance, setFetchedAppearance] = useState<AppearanceStats | null>(null);
  const appearanceStats = stock.appearance_30d ?? fetchedAppearance;

  useEffect(() => {
    if (stock.appearance_30d || hideAppearanceFetch) return;
    let active = true;
    api
      .getStockAppearances(market, symbol, asOf, 30)
      .then((res) => {
        if (active) setFetchedAppearance(res.summary);
      })
      .catch(() => {
        // non-blocking enrichment
      });
    return () => {
      active = false;
    };
  }, [market, symbol, asOf, stock.appearance_30d, hideAppearanceFetch]);

  const maConfig = interval === 'weekly' ? WEEKLY_KLINE_MA_CONFIG : KLINE_MA_CONFIG;
  const enabledMa = interval === 'weekly' ? enabledWeeklyMa : enabledDailyMa;
  const setEnabledMa = interval === 'weekly' ? setEnabledWeeklyMa : setEnabledDailyMa;

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);
    const promise = staticKlineLoader
      ? staticKlineLoader(interval)
      : api.getKline(market, symbol, interval);
    promise
      .then((res) => {
        if (active) setData(res);
      })
      .catch((err: unknown) => {
        if (active) setError(err instanceof Error ? err.message : '加载 K 线失败');
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [market, symbol, interval, staticKlineLoader]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [onClose]);

  useEffect(() => {
    if (!data || !chartContainerRef.current) return;

    const upHex = colorScheme === 'cn' ? UI_TOKENS.crimson : UI_TOKENS.emerald;
    const downHex = colorScheme === 'cn' ? UI_TOKENS.emerald : UI_TOKENS.crimson;

    const chart = createChart(chartContainerRef.current, {
      layout: {
        background: { type: ColorType.Solid, color: UI_TOKENS.surface },
        textColor: UI_TOKENS.inkSecondary,
        fontFamily: UI_TOKENS.fontMono,
      },
      grid: {
        vertLines: { color: '#F4F4F5' },
        horzLines: { color: '#F4F4F5' },
      },
      crosshair: {
        mode: 0,
        vertLine: { color: '#A1A1AA', labelBackgroundColor: UI_TOKENS.brand },
        horzLine: { color: '#A1A1AA', labelBackgroundColor: UI_TOKENS.brand },
      },
      rightPriceScale: { borderColor: UI_TOKENS.hairline },
      timeScale: { borderColor: UI_TOKENS.hairline, timeVisible: false },
      width: chartContainerRef.current.clientWidth,
      height: 440,
    });

    const candleSeries = chart.addCandlestickSeries({
      upColor: upHex,
      downColor: downHex,
      borderVisible: false,
      wickUpColor: upHex,
      wickDownColor: downHex,
    });

    candleSeries.setData(
      data.candles.map((c) => ({
        time: c.time,
        open: c.open,
        high: c.high,
        low: c.low,
        close: c.close,
      })),
    );

    // Structural stop-loss & pivot horizontal price lines
    const structStop =
      typeof stock.stop_loss_struct === 'number' ? stock.stop_loss_struct : null;
    if (structStop) {
      candleSeries.createPriceLine({
        price: structStop,
        color: UI_TOKENS.ochre,
        lineWidth: 2,
        lineStyle: LineStyle.Dashed,
        axisLabelVisible: true,
        title: `结构止损 ${structStop.toFixed(2)}`,
      });
    }

    const pivotPrice = typeof stock.pivot_price === 'number' ? stock.pivot_price : null;
    if (pivotPrice) {
      candleSeries.createPriceLine({
        price: pivotPrice,
        color: '#0284C7',
        lineWidth: 1,
        lineStyle: LineStyle.Dotted,
        axisLabelVisible: true,
        title: `关键枢轴 ${pivotPrice.toFixed(2)}`,
      });
    }

    // 7% stop-loss horizontal price line
    const stopPrice =
      typeof stock.stop_loss_7pct === 'number' ? stock.stop_loss_7pct : data.stop_loss_7pct;
    if (stopPrice) {
      candleSeries.createPriceLine({
        price: stopPrice,
        color: UI_TOKENS.crimson,
        lineWidth: 1,
        lineStyle: LineStyle.Dashed,
        axisLabelVisible: true,
        title: `7%止损 ${stopPrice.toFixed(2)}`,
      });
    }

    // Volume histogram overlay at bottom (soft opacity on pure white)
    const volSeries = chart.addHistogramSeries({
      priceFormat: { type: 'volume' },
      priceScaleId: '',
    });
    volSeries.priceScale().applyOptions({
      scaleMargins: { top: 0.82, bottom: 0 },
    });
    volSeries.setData(
      data.candles.map((c) => ({
        time: c.time,
        value: c.volume,
        color: c.close >= c.open ? `${upHex}40` : `${downHex}40`,
      })),
    );

    // Moving average lines
    for (const cfg of maConfig) {
      if (!enabledMa[cfg.key]) continue;
      const pts = data.ma[cfg.key];
      if (!pts || pts.length === 0) continue;
      const line = chart.addLineSeries({
        color: cfg.color,
        lineWidth: cfg.key === 'ma200' || cfg.key === 'ma50' || cfg.key === 'ma30' ? 2 : 1,
        priceLineVisible: false,
        lastValueVisible: false,
      });
      line.setData(pts);
    }

    // Show latest ~130 daily bars or ~75 weekly bars by default
    const len = data.candles.length;
    const defaultSpan = interval === 'weekly' ? 75 : 130;
    if (len > defaultSpan) {
      chart.timeScale().setVisibleLogicalRange({ from: len - defaultSpan, to: len + 4 });
    } else {
      chart.timeScale().fitContent();
    }

    const handleResize = () => {
      if (chartContainerRef.current) {
        chart.applyOptions({ width: chartContainerRef.current.clientWidth });
      }
    };
    window.addEventListener('resize', handleResize);
    return () => {
      window.removeEventListener('resize', handleResize);
      chart.remove();
    };
  }, [
    data,
    enabledMa,
    maConfig,
    interval,
    colorScheme,
    stock.stop_loss_7pct,
    stock.stop_loss_struct,
    stock.pivot_price,
  ]);

  const chg = Number(stock.change_pct ?? 0);
  const upText = colorScheme === 'cn' ? 'text-crimson' : 'text-emerald';
  const downText = colorScheme === 'cn' ? 'text-emerald' : 'text-crimson';
  const chgClass = chg > 0 ? upText : chg < 0 ? downText : 'text-ink-secondary';
  const badgeClass =
    PATTERN_BADGE_CLASSES[stock.pattern_tag] || 'bg-subtle text-ink-secondary';

  return (
    <div
      className="fixed inset-0 z-50 bg-zinc-900/30 flex items-center justify-center p-4"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label={`${symbol} ${stock.name} K线详情`}
    >
      <div
        className="w-full max-w-5xl rounded-xl bg-surface shadow-modal overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="px-5 py-3.5 border-b border-hairline flex items-center justify-between gap-4">
          <div className="flex items-center gap-3 flex-wrap">
            <span className="font-mono text-base font-bold text-ink">{symbol}</span>
            <span className="text-sm font-medium text-ink-secondary">{stock.name}</span>
            {stock.pattern_tag && (
              <span
                className={`inline-flex items-center text-[11px] font-medium px-2.5 py-0.5 rounded-full ${badgeClass}`}
              >
                {stock.pattern_tag}
              </span>
            )}
            {data && (
              <span className="text-[11px] text-ink-muted">数据源：{data.source}</span>
            )}
          </div>
          <div className="flex items-center gap-1.5 shrink-0">
            {externalUrl && (
              <a
                href={externalUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1 h-7 px-2.5 rounded-lg border border-control bg-surface hover:bg-row-hover text-[11px] font-medium text-ink-secondary hover:text-ink transition-colors"
              >
                {externalLabel}
                <ExternalLink className="w-3 h-3" />
              </a>
            )}
            <button
              type="button"
              onClick={onClose}
              aria-label="关闭 K 线弹窗"
              className="p-1.5 rounded-lg text-ink-muted hover:text-ink hover:bg-subtle transition-colors cursor-pointer"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        {/* Metrics strip */}
        <div className="px-5 py-2.5 bg-canvas/70 border-b border-hairline flex flex-wrap items-center gap-x-6 gap-y-1 text-xs font-mono tabular-nums text-ink-secondary">
          <span>
            <span className="font-sans text-ink-muted">收盘：</span>
            <strong className="text-ink font-semibold">
              {typeof stock.close === 'number' ? stock.close.toFixed(2) : stock.close}
            </strong>
          </span>
          <span>
            <span className="font-sans text-ink-muted">涨跌：</span>
            <strong className={`font-semibold ${chgClass}`}>
              {chg > 0 ? `+${chg.toFixed(2)}%` : `${chg.toFixed(2)}%`}
            </strong>
          </span>
          {typeof stock.setup_score === 'number' && (
            <span>
              <span className="font-sans text-ink-muted">形态评分：</span>
              <strong className="text-brand font-semibold">{stock.setup_score.toFixed(1)}</strong>
            </span>
          )}
          {typeof stock.chart_quality_score === 'number' && (
            <span>
              <span className="font-sans text-ink-muted">画质：</span>
              <strong className="text-emerald font-semibold">
                {stock.chart_quality_score.toFixed(0)}
              </strong>
            </span>
          )}
          {typeof stock.rs_score === 'number' && (
            <span>
              <span className="font-sans text-ink-muted">RS评分：</span>
              <strong className="text-ink font-semibold">{stock.rs_score.toFixed(1)}</strong>
            </span>
          )}
          {typeof stock.aligned_days === 'number' && (
            <span>
              <span className="font-sans text-ink-muted">均线齐头：</span>
              <strong className="text-ink font-semibold">{stock.aligned_days}日</strong>
            </span>
          )}
          {typeof stock.pct_from_52w_high === 'number' && (
            <span>
              <span className="font-sans text-ink-muted">距52周高：</span>
              <strong className="text-ink font-semibold">
                {stock.pct_from_52w_high.toFixed(1)}%
              </strong>
            </span>
          )}
          {typeof stock.vol_contraction_ratio === 'number' && (
            <span>
              <span className="font-sans text-ink-muted">VCP收敛比：</span>
              <strong className="text-brand font-semibold">{stock.vol_contraction_ratio}</strong>
            </span>
          )}
          {typeof stock.stop_loss_struct === 'number' && (
            <span>
              <span className="font-sans text-ink-muted">结构止损：</span>
              <strong className="text-ochre font-semibold">
                {stock.stop_loss_struct.toFixed(2)}
              </strong>
            </span>
          )}
          <span>
            <span className="font-sans text-ink-muted">7%止损：</span>
            <strong className="text-crimson font-semibold">
              {typeof stock.stop_loss_7pct === 'number'
                ? stock.stop_loss_7pct.toFixed(2)
                : stock.stop_loss_7pct}
            </strong>
          </span>
          {appearanceStats && appearanceStats.days_30d > 0 && (
            <button
              type="button"
              onClick={onInspectAppearance}
              title={`近 30 天去重上榜 ${appearanceStats.days_30d} 天 · 累计 ${appearanceStats.strategy_hits_30d} 策略次（点击查看明细）`}
              className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-mono tabular-nums transition-opacity hover:opacity-90 ${getAppearanceBadgeTone(appearanceStats.days_30d)} ${onInspectAppearance ? 'cursor-pointer' : 'cursor-default'}`}
            >
              <CalendarDays className="w-3 h-3" />
              30日 {appearanceStats.days_30d}
              {appearanceStats.observed_days_30d > 0
                ? `/${appearanceStats.observed_days_30d}`
                : ''}
              天
              {appearanceStats.streak_days >= 2 ? ` · 连${appearanceStats.streak_days}` : ''}
            </button>
          )}
          {stock.setup_detail && (
            <span className="font-sans text-[11px] text-ink-secondary">
              {String(stock.setup_detail)}
            </span>
          )}
        </div>

        {/* Interval & MA toggles */}
        <div className="px-5 py-2.5 border-b border-hairline flex flex-wrap items-center justify-between gap-2 bg-surface">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="text-[11px] font-medium text-ink-muted mr-1">均线叠加：</span>
            {maConfig.map((m) => (
              <button
                key={m.key}
                type="button"
                onClick={() => setEnabledMa((prev) => ({ ...prev, [m.key]: !prev[m.key] }))}
                className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-[11px] font-mono border transition-colors cursor-pointer ${
                  enabledMa[m.key]
                    ? 'bg-subtle text-ink border-control font-medium'
                    : 'bg-surface text-ink-muted border-hairline hover:text-ink-secondary'
                }`}
              >
                <span
                  className="w-2 h-2 rounded-full"
                  style={{ backgroundColor: enabledMa[m.key] ? m.color : '#CBD5E1' }}
                />
                {m.label}
              </button>
            ))}
          </div>

          <div
            className="inline-flex rounded-lg bg-subtle p-0.5"
            role="group"
            aria-label="切换K线周期"
          >
            <button
              type="button"
              onClick={() => setInterval('daily')}
              className={`px-2.5 py-1 rounded-md text-[11px] transition-all cursor-pointer ${
                interval === 'daily'
                  ? 'bg-surface text-brand font-semibold shadow-xs'
                  : 'text-ink-secondary hover:text-ink font-medium'
              }`}
            >
              日线
            </button>
            <button
              type="button"
              onClick={() => setInterval('weekly')}
              className={`px-2.5 py-1 rounded-md text-[11px] transition-all cursor-pointer ${
                interval === 'weekly'
                  ? 'bg-surface text-brand font-semibold shadow-xs'
                  : 'text-ink-secondary hover:text-ink font-medium'
              }`}
            >
              周线
            </button>
          </div>
        </div>

        {/* Chart Area */}
        <div className="p-4 bg-surface">
          {loading ? (
            <div
              key="kline-loading"
              className="h-[440px] flex flex-col items-center justify-center gap-2 text-ink-secondary text-xs"
            >
              <Loader2 className="w-5 h-5 animate-spin text-brand" />
              正在拉取历史日线并计算多周期均线...
            </div>
          ) : error ? (
            <div
              key="kline-error"
              className="h-[440px] flex flex-col items-center justify-center gap-3 text-crimson text-xs px-6 text-center"
            >
              <AlertCircle className="w-5 h-5" />
              <div>{error}</div>
              {externalUrl && (
                <a
                  href={externalUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1.5 h-8 px-3.5 rounded-lg bg-brand hover:bg-brand-hover text-white text-xs font-medium transition-colors"
                >
                  {externalLabel}
                  <ExternalLink className="w-3.5 h-3.5" />
                </a>
              )}
            </div>
          ) : (
            <div key="kline-chart" ref={chartContainerRef} className="w-full h-[440px]" />
          )}
        </div>
      </div>
    </div>
  );
};
