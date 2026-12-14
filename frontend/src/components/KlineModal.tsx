import React, { useEffect, useRef, useState } from 'react';
import { createChart, ColorType, LineStyle } from 'lightweight-charts';
import { AlertCircle, Loader2, X } from 'lucide-react';
import { api } from '../api/client';
import type { ColorScheme, KlineResponse, MarketType, StockRow } from '../types/screener';

interface KlineModalProps {
  market: MarketType;
  stock: StockRow;
  colorScheme: ColorScheme;
  onClose: () => void;
}

const MA_CONFIG: { key: string; label: string; color: string; defaultOn: boolean }[] = [
  { key: 'ma5', label: 'MA5', color: '#f8fafc', defaultOn: true },
  { key: 'ma10', label: 'MA10', color: '#facc15', defaultOn: true },
  { key: 'ma20', label: 'MA20', color: '#f472b6', defaultOn: true },
  { key: 'ma30', label: 'MA30', color: '#38bdf8', defaultOn: false },
  { key: 'ma50', label: 'MA50', color: '#a78bfa', defaultOn: true },
  { key: 'ma150', label: 'MA150', color: '#fb923c', defaultOn: true },
  { key: 'ma200', label: 'MA200', color: '#22d3ee', defaultOn: true },
];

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
    Object.fromEntries(MA_CONFIG.map((m) => [m.key, m.defaultOn])),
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

    const upHex = colorScheme === 'cn' ? '#f43f5e' : '#10b981';
    const downHex = colorScheme === 'cn' ? '#10b981' : '#f43f5e';

    const chart = createChart(chartContainerRef.current, {
      layout: {
        background: { type: ColorType.Solid, color: '#020617' },
        textColor: '#94a3b8',
      },
      grid: {
        vertLines: { color: '#1e293b' },
        horzLines: { color: '#1e293b' },
      },
      crosshair: { mode: 0 },
      rightPriceScale: { borderColor: '#334155' },
      timeScale: { borderColor: '#334155', timeVisible: false },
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
        color: '#f43f5e',
        lineWidth: 1,
        lineStyle: LineStyle.Dashed,
        axisLabelVisible: true,
        title: `7%止损 ${stopPrice.toFixed(2)}`,
      });
    }

    // Volume histogram overlay at bottom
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
        color: c.close >= c.open ? `${upHex}55` : `${downHex}55`,
      })),
    );

    // Moving average lines
    for (const cfg of MA_CONFIG) {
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

  return (
    <div
      className="fixed inset-0 z-50 bg-black/75 backdrop-blur-sm flex items-center justify-center p-4"
      onClick={onClose}
    >
      <div
        className="w-full max-w-5xl rounded-2xl border border-slate-700/80 bg-slate-900 shadow-2xl overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="px-5 py-4 border-b border-slate-800 flex items-center justify-between gap-4">
          <div className="flex items-center gap-3 flex-wrap">
            <span className="font-mono text-lg font-bold text-slate-100">{symbol}</span>
            <span className="text-sm font-medium text-slate-300">{stock.name}</span>
            <span className="text-xs px-2 py-0.5 rounded-full bg-indigo-500/20 text-indigo-300 border border-indigo-500/30">
              {stock.pattern_tag}
            </span>
            {data && (
              <span className="text-[11px] text-slate-500">数据源：{data.source}</span>
            )}
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg text-slate-400 hover:text-slate-100 hover:bg-slate-800 cursor-pointer"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Metrics strip */}
        <div className="px-5 py-2.5 bg-slate-950/60 border-b border-slate-800/80 flex flex-wrap items-center gap-x-6 gap-y-1.5 text-xs tabular-nums">
          <span>
            收盘：<strong className="text-slate-100">{stock.close}</strong>
          </span>
          <span>
            涨跌：<strong className="text-slate-100">{stock.change_pct}%</strong>
          </span>
          {typeof stock.rs_score === 'number' && (
            <span>
              RS评分：<strong className="text-amber-300">{stock.rs_score}</strong>
            </span>
          )}
          {typeof stock.aligned_days === 'number' && (
            <span>
              均线齐头：<strong className="text-cyan-300">{stock.aligned_days}日</strong>
            </span>
          )}
          {typeof stock.pct_from_52w_high === 'number' && (
            <span>
              距52周高：<strong className="text-slate-200">{stock.pct_from_52w_high}%</strong>
            </span>
          )}
          {typeof stock.vol_contraction_ratio === 'number' && (
            <span>
              VCP收敛比：<strong className="text-indigo-300">{stock.vol_contraction_ratio}</strong>
            </span>
          )}
          <span>
            7%止损：<strong className="text-rose-400">{stock.stop_loss_7pct}</strong>
          </span>
        </div>

        {/* MA toggles */}
        <div className="px-5 py-2.5 border-b border-slate-800/80 flex flex-wrap items-center gap-2">
          <span className="text-[11px] text-slate-400 mr-1">均线叠加：</span>
          {MA_CONFIG.map((m) => (
            <button
              key={m.key}
              type="button"
              onClick={() => setEnabledMa((prev) => ({ ...prev, [m.key]: !prev[m.key] }))}
              className={`inline-flex items-center gap-1.5 px-2 py-1 rounded text-[11px] font-mono border transition-all cursor-pointer ${
                enabledMa[m.key]
                  ? 'bg-slate-800 text-slate-100 border-slate-600'
                  : 'bg-slate-950 text-slate-500 border-slate-800'
              }`}
            >
              <span
                className="w-2 h-2 rounded-full"
                style={{ backgroundColor: enabledMa[m.key] ? m.color : '#475569' }}
              />
              {m.label}
            </button>
          ))}
        </div>

        {/* Chart Area */}
        <div className="p-4 bg-slate-950">
          {loading ? (
            <div className="h-[440px] flex flex-col items-center justify-center gap-2 text-slate-400 text-xs">
              <Loader2 className="w-6 h-6 animate-spin text-indigo-400" />
              正在拉取历史日线并计算多周期均线...
            </div>
          ) : error ? (
            <div className="h-[440px] flex flex-col items-center justify-center gap-2 text-rose-300 text-xs px-6 text-center">
              <AlertCircle className="w-6 h-6 text-rose-400" />
              {error}
            </div>
          ) : (
            <div ref={chartContainerRef} className="w-full h-[440px]" />
          )}
        </div>
      </div>
    </div>
  );
};
