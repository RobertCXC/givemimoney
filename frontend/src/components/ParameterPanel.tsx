import React, { useState } from 'react';
import { ChevronDown, ChevronUp, Play, SlidersHorizontal, Square } from 'lucide-react';
import type {
  AShareRunParams,
  MarketType,
  StrategyType,
  USRunParams,
} from '../types/screener';

interface ParameterPanelProps {
  market: MarketType;
  onMarketChange: (market: MarketType) => void;
  ashareParams: AShareRunParams;
  onAshareParamsChange: (next: AShareRunParams) => void;
  usParams: USRunParams;
  onUsParamsChange: (next: USRunParams) => void;
  isRunning: boolean;
  onStartRun: () => void;
  onCancelRun: () => void;
}

export const ParameterPanel: React.FC<ParameterPanelProps> = ({
  market,
  onMarketChange,
  ashareParams,
  onAshareParamsChange,
  usParams,
  onUsParamsChange,
  isRunning,
  onStartRun,
  onCancelRun,
}) => {
  const [showAdvanced, setShowAdvanced] = useState(false);

  const currentStrategy: StrategyType =
    market === 'ashare' ? ashareParams.strategy : usParams.strategy;

  const setStrategy = (strategy: StrategyType) => {
    if (market === 'ashare') {
      onAshareParamsChange({ ...ashareParams, strategy });
    } else {
      onUsParamsChange({ ...usParams, strategy });
    }
  };

  return (
    <section className="rounded-xl border border-slate-800/80 bg-slate-900/70 p-4 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-3">
        {/* Market Switcher */}
        <div className="flex items-center gap-3 flex-wrap">
          <div className="inline-flex rounded-lg bg-slate-950 p-1 border border-slate-800">
            <button
              type="button"
              disabled={isRunning}
              onClick={() => onMarketChange('ashare')}
              className={`px-3.5 py-1.5 rounded-md text-xs font-semibold transition-all ${
                market === 'ashare'
                  ? 'bg-rose-500/20 text-rose-200 border border-rose-500/40 shadow-sm'
                  : 'text-slate-400 hover:text-slate-200 border border-transparent'
              }`}
            >
              🇨🇳 A 股市场
            </button>
            <button
              type="button"
              disabled={isRunning}
              onClick={() => onMarketChange('us')}
              className={`px-3.5 py-1.5 rounded-md text-xs font-semibold transition-all ${
                market === 'us'
                  ? 'bg-sky-500/20 text-sky-200 border border-sky-500/40 shadow-sm'
                  : 'text-slate-400 hover:text-slate-200 border border-transparent'
              }`}
            >
              🇺🇸 美股市场
            </button>
          </div>

          {/* Strategy Switcher */}
          <div className="inline-flex rounded-lg bg-slate-950 p-1 border border-slate-800">
            <button
              type="button"
              disabled={isRunning}
              onClick={() => setStrategy('stage2')}
              className={`px-3 py-1.5 rounded-md text-xs font-medium transition-all ${
                currentStrategy === 'stage2'
                  ? 'bg-indigo-500/25 text-indigo-200 border border-indigo-500/40'
                  : 'text-slate-400 hover:text-slate-200 border border-transparent'
              }`}
            >
              Stage 2 趋势模板
            </button>
            <button
              type="button"
              disabled={isRunning}
              onClick={() => setStrategy('livermore')}
              className={`px-3 py-1.5 rounded-md text-xs font-medium transition-all ${
                currentStrategy === 'livermore'
                  ? 'bg-amber-500/20 text-amber-200 border border-amber-500/40'
                  : 'text-slate-400 hover:text-slate-200 border border-transparent'
              }`}
            >
              Livermore 放量波段
            </button>
          </div>

          <button
            type="button"
            onClick={() => setShowAdvanced((v) => !v)}
            className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs text-slate-300 bg-slate-800/70 hover:bg-slate-800 border border-slate-700/70 transition-colors"
          >
            <SlidersHorizontal className="w-3.5 h-3.5 text-slate-400" />
            参数微调
            {showAdvanced ? (
              <ChevronUp className="w-3.5 h-3.5" />
            ) : (
              <ChevronDown className="w-3.5 h-3.5" />
            )}
          </button>
        </div>

        {/* Action Button */}
        <div className="flex items-center gap-2">
          {isRunning ? (
            <button
              type="button"
              onClick={onCancelRun}
              className="inline-flex items-center gap-2 px-4 py-2 rounded-lg text-xs font-semibold bg-rose-600 hover:bg-rose-500 text-white shadow-lg shadow-rose-900/30 transition-all cursor-pointer"
            >
              <Square className="w-3.5 h-3.5 fill-current" />
              取消任务
            </button>
          ) : (
            <button
              type="button"
              onClick={onStartRun}
              className="inline-flex items-center gap-2 px-5 py-2 rounded-lg text-xs font-semibold bg-indigo-600 hover:bg-indigo-500 text-white shadow-lg shadow-indigo-900/40 transition-all cursor-pointer"
            >
              <Play className="w-3.5 h-3.5 fill-current" />
              开始在线选股
            </button>
          )}
        </div>
      </div>

      {/* Expandable Parameters Grid */}
      {showAdvanced && (
        <div className="mt-4 pt-4 border-t border-slate-800/80">
          {market === 'ashare' ? (
            <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
              <label className="block">
                <span className="text-[11px] text-slate-400">最低总市值 (亿)</span>
                <input
                  type="number"
                  min={0}
                  step={10}
                  disabled={isRunning}
                  value={ashareParams.min_mcap}
                  onChange={(e) =>
                    onAshareParamsChange({
                      ...ashareParams,
                      min_mcap: Number(e.target.value) || 0,
                    })
                  }
                  className="mt-1 w-full rounded-md bg-slate-950 border border-slate-700/80 px-2.5 py-1.5 text-xs text-slate-100 tabular-nums focus:border-indigo-500 focus:outline-none"
                />
              </label>

              <label className="block">
                <span className="text-[11px] text-slate-400">20日均额下限 (亿)</span>
                <input
                  type="number"
                  min={0}
                  step={0.5}
                  disabled={isRunning}
                  value={ashareParams.min_avg_amount}
                  onChange={(e) =>
                    onAshareParamsChange({
                      ...ashareParams,
                      min_avg_amount: Number(e.target.value) || 0,
                    })
                  }
                  className="mt-1 w-full rounded-md bg-slate-950 border border-slate-700/80 px-2.5 py-1.5 text-xs text-slate-100 tabular-nums focus:border-indigo-500 focus:outline-none"
                />
              </label>

              <label className="block">
                <span className="text-[11px] text-slate-400">最低股价 (元)</span>
                <input
                  type="number"
                  min={0}
                  step={1}
                  disabled={isRunning}
                  value={ashareParams.min_price}
                  onChange={(e) =>
                    onAshareParamsChange({
                      ...ashareParams,
                      min_price: Number(e.target.value) || 0,
                    })
                  }
                  className="mt-1 w-full rounded-md bg-slate-950 border border-slate-700/80 px-2.5 py-1.5 text-xs text-slate-100 tabular-nums focus:border-indigo-500 focus:outline-none"
                />
              </label>

              <label className="block">
                <span className="text-[11px] text-slate-400">均线齐头天数</span>
                <input
                  type="number"
                  min={1}
                  max={60}
                  disabled={isRunning || ashareParams.strategy !== 'stage2'}
                  value={ashareParams.align_days}
                  onChange={(e) =>
                    onAshareParamsChange({
                      ...ashareParams,
                      align_days: Math.max(1, Number(e.target.value) || 7),
                    })
                  }
                  className="mt-1 w-full rounded-md bg-slate-950 border border-slate-700/80 px-2.5 py-1.5 text-xs text-slate-100 tabular-nums focus:border-indigo-500 focus:outline-none disabled:opacity-40"
                />
              </label>

              <label className="block">
                <span className="text-[11px] text-slate-400">K线扫描上限 (0=不限)</span>
                <input
                  type="number"
                  min={0}
                  max={5000}
                  step={50}
                  disabled={isRunning}
                  value={ashareParams.scan_limit}
                  onChange={(e) =>
                    onAshareParamsChange({
                      ...ashareParams,
                      scan_limit: Math.max(0, Number(e.target.value) || 0),
                    })
                  }
                  className="mt-1 w-full rounded-md bg-slate-950 border border-slate-700/80 px-2.5 py-1.5 text-xs text-slate-100 tabular-nums focus:border-indigo-500 focus:outline-none"
                />
              </label>

              <label className="block">
                <span className="text-[11px] text-slate-400">并发线程 (1~16)</span>
                <input
                  type="number"
                  min={1}
                  max={16}
                  disabled={isRunning}
                  value={ashareParams.workers}
                  onChange={(e) =>
                    onAshareParamsChange({
                      ...ashareParams,
                      workers: Math.min(16, Math.max(1, Number(e.target.value) || 4)),
                    })
                  }
                  className="mt-1 w-full rounded-md bg-slate-950 border border-slate-700/80 px-2.5 py-1.5 text-xs text-slate-100 tabular-nums focus:border-indigo-500 focus:outline-none"
                />
              </label>

              <div className="col-span-2 sm:col-span-3 lg:col-span-6 flex flex-wrap items-center gap-5 pt-1">
                <label className="inline-flex items-center gap-2 text-xs text-slate-300 cursor-pointer">
                  <input
                    type="checkbox"
                    disabled={isRunning}
                    checked={ashareParams.include_gem}
                    onChange={(e) =>
                      onAshareParamsChange({ ...ashareParams, include_gem: e.target.checked })
                    }
                    className="rounded border-slate-600 bg-slate-950 text-indigo-500 focus:ring-0"
                  />
                  包含创业板 (300/301)
                </label>
                <label className="inline-flex items-center gap-2 text-xs text-slate-300 cursor-pointer">
                  <input
                    type="checkbox"
                    disabled={isRunning}
                    checked={ashareParams.include_star}
                    onChange={(e) =>
                      onAshareParamsChange({ ...ashareParams, include_star: e.target.checked })
                    }
                    className="rounded border-slate-600 bg-slate-950 text-indigo-500 focus:ring-0"
                  />
                  包含科创板 (688/689)
                </label>
                <label className="inline-flex items-center gap-2 text-xs text-slate-300 cursor-pointer">
                  <input
                    type="checkbox"
                    disabled={isRunning}
                    checked={ashareParams.use_proxy}
                    onChange={(e) =>
                      onAshareParamsChange({ ...ashareParams, use_proxy: e.target.checked })
                    }
                    className="rounded border-slate-600 bg-slate-950 text-indigo-500 focus:ring-0"
                  />
                  使用系统代理（默认直连国内节点）
                </label>
              </div>
            </div>
          ) : (
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 items-end">
              <label className="block">
                <span className="text-[11px] text-slate-400">保留头部数量 Top N (0=全部)</span>
                <input
                  type="number"
                  min={0}
                  max={500}
                  disabled={isRunning}
                  value={usParams.top}
                  onChange={(e) =>
                    onUsParamsChange({
                      ...usParams,
                      top: Math.max(0, Number(e.target.value) || 0),
                    })
                  }
                  className="mt-1 w-full rounded-md bg-slate-950 border border-slate-700/80 px-2.5 py-1.5 text-xs text-slate-100 tabular-nums focus:border-indigo-500 focus:outline-none"
                />
              </label>

              <label className="block">
                <span className="text-[11px] text-slate-400">MA5/10/20/30 齐头向上天数</span>
                <input
                  type="number"
                  min={1}
                  max={60}
                  disabled={isRunning || usParams.strategy !== 'stage2'}
                  value={usParams.align_days}
                  onChange={(e) =>
                    onUsParamsChange({
                      ...usParams,
                      align_days: Math.max(1, Number(e.target.value) || 7),
                    })
                  }
                  className="mt-1 w-full rounded-md bg-slate-950 border border-slate-700/80 px-2.5 py-1.5 text-xs text-slate-100 tabular-nums focus:border-indigo-500 focus:outline-none disabled:opacity-40"
                />
              </label>

              <label className="inline-flex items-center gap-2 text-xs text-slate-300 cursor-pointer pb-2">
                <input
                  type="checkbox"
                  disabled={isRunning || usParams.strategy !== 'stage2'}
                  checked={usParams.use_yfinance}
                  onChange={(e) =>
                    onUsParamsChange({ ...usParams, use_yfinance: e.target.checked })
                  }
                  className="rounded border-slate-600 bg-slate-950 text-indigo-500 focus:ring-0"
                />
                启用 yfinance 均线斜率与 VCP 收敛校验
              </label>
            </div>
          )}
        </div>
      )}
    </section>
  );
};
