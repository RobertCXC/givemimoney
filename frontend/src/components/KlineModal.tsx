import React, { useEffect, useRef, useState } from 'react';
import { createChart, ColorType, LineStyle } from 'lightweight-charts';
import { AlertCircle, Loader2, X } from 'lucide-react';
import { api } from '../api/client';
import {
  KLINE_MA_CONFIG,
  PATTERN_BADGE_CLASSES,
  UI_TOKENS,
} from '../styles/tokens';
import type { ColorScheme, KlineResponse, MarketType, StockRow } from '../types/screener';

interface KlineModalProps {
  market: MarketType;
  stock: StockRow;
  colorScheme: ColorScheme;
  onClose: () => void;
}

export const KlineModal: React.FC<KlineModalProps> = ({
  market,
  stock,
  colorScheme,
  onClose,
}) => {
  const symbol = String(stock.code || stock.symbol || '');
  const chartContainerRef = useRef<HTMLDivElement | null>(null);
  const [data, setData] = useState<KlineResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [enabledMa, setEnabledMa] = useState<Record<string, boolean>>(() =>
    Object.fromEntries(KLINE_MA_CONFIG.map((m) => [m.key, m.defaultOn])),
  );

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);
    api
      .getKline(market, symbol)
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
  }, [market, symbol]);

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
    for (const cfg of KLINE_MA_CONFIG) {
      if (!enabledMa[cfg.key]) continue;
      const pts = data.ma[cfg.key];
      if (!pts || pts.length === 0) continue;
      const line = chart.addLineSeries({
        color: cfg.color,
        lineWidth: cfg.key === 'ma200' || cfg.key === 'ma50' ? 2 : 1,
        priceLineVisible: false,
        lastValueVisible: false,
      });
      line.setData(pts);
    }

    // Show latest ~130 trading days by default
    const len = data.candles.length;
    if (len > 130) {
      chart.timeScale().setVisibleLogicalRange({ from: len - 130, to: len + 4 });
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
  }, [data, enabledMa, colorScheme, stock.stop_loss_7pct]);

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
          <button
            type="button"
            onClick={onClose}
            aria-label="关闭 K 线弹窗"
            className="p-1.5 rounded-lg text-ink-muted hover:text-ink hover:bg-subtle transition-colors cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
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
          <span>
            <span className="font-sans text-ink-muted">7%止损：</span>
            <strong className="text-crimson font-semibold">
              {typeof stock.stop_loss_7pct === 'number'
                ? stock.stop_loss_7pct.toFixed(2)
                : stock.stop_loss_7pct}
            </strong>
          </span>
        </div>

        {/* MA toggles */}
        <div className="px-5 py-2.5 border-b border-hairline flex flex-wrap items-center gap-1.5 bg-surface">
          <span className="text-[11px] font-medium text-ink-muted mr-1">均线叠加：</span>
          {KLINE_MA_CONFIG.map((m) => (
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
              className="h-[440px] flex flex-col items-center justify-center gap-2 text-crimson text-xs px-6 text-center"
            >
              <AlertCircle className="w-5 h-5" />
              {error}
            </div>
          ) : (
            <div key="kline-chart" ref={chartContainerRef} className="w-full h-[440px]" />
          )}
        </div>
      </div>
    </div>
  );
};
