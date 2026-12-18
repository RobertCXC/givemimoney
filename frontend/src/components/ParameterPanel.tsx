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
    <section className="rounded-xl bg-surface px-4 py-3.5 shadow-card">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2.5 flex-wrap">
          {/* Market Segmented Switcher */}
          <div
            className="inline-flex rounded-lg bg-subtle p-1"
            role="group"
            aria-label="选择市场"
          >
            <button
              type="button"
              disabled={isRunning}
              onClick={() => onMarketChange('ashare')}
              className={`px-3 py-1 rounded-md text-xs transition-all cursor-pointer disabled:opacity-50 ${
                market === 'ashare'
                  ? 'bg-surface text-brand font-semibold shadow-xs'
                  : 'text-ink-secondary hover:text-ink font-medium'
              }`}
            >
              A 股市场
            </button>
            <button
              type="button"
              disabled={isRunning}
              onClick={() => onMarketChange('us')}
              className={`px-3 py-1 rounded-md text-xs transition-all cursor-pointer disabled:opacity-50 ${
                market === 'us'
                  ? 'bg-surface text-brand font-semibold shadow-xs'
                  : 'text-ink-secondary hover:text-ink font-medium'
              }`}
            >
              美股市场
            </button>
          </div>

          {/* Strategy Segmented Switcher */}
          <div
            className="inline-flex rounded-lg bg-subtle p-1"
            role="group"
            aria-label="选择选股策略"
          >
            <button
              type="button"
              disabled={isRunning}
              onClick={() => setStrategy('stage2')}
              className={`px-3 py-1 rounded-md text-xs transition-all cursor-pointer disabled:opacity-50 ${
                currentStrategy === 'stage2'
                  ? 'bg-surface text-brand font-semibold shadow-xs'
                  : 'text-ink-secondary hover:text-ink font-medium'
              }`}
            >
              Stage 2 趋势模板
            </button>
            <button
              type="button"
              disabled={isRunning}
              onClick={() => setStrategy('livermore')}
              className={`px-3 py-1 rounded-md text-xs transition-all cursor-pointer disabled:opacity-50 ${
                currentStrategy === 'livermore'
                  ? 'bg-surface text-brand font-semibold shadow-xs'
                  : 'text-ink-secondary hover:text-ink font-medium'
              }`}
            >
              Livermore 放量波段
            </button>
          </div>

          <button
            type="button"
            onClick={() => setShowAdvanced((v) => !v)}
            aria-expanded={showAdvanced}
            className={`inline-flex items-center gap-1.5 h-8 px-3 rounded-lg text-xs font-medium border transition-colors cursor-pointer ${
              showAdvanced
                ? 'bg-brand-tint text-brand border-brand-border'
                : 'bg-surface text-ink-secondary hover:text-ink border-control hover:bg-row-hover'
            }`}
          >
            <SlidersHorizontal className="w-3.5 h-3.5" />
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
              className="inline-flex items-center gap-1.5 h-8 px-4 rounded-lg text-xs font-semibold bg-crimson hover:opacity-90 text-white transition-opacity cursor-pointer"
            >
              <Square className="w-3 h-3 fill-current" />
              取消任务
            </button>
          ) : (
            <button
              type="button"
              onClick={onStartRun}
              className="inline-flex items-center gap-1.5 h-8 px-4 rounded-lg text-xs font-semibold bg-brand hover:bg-brand-hover text-white transition-colors cursor-pointer"
            >
              <Play className="w-3 h-3 fill-current" />
              开始在线选股
            </button>
          )}
        </div>
      </div>

      {/* Expandable Parameters Grid */}
      {showAdvanced && (
        <div className="mt-3.5 pt-3.5 border-t border-hairline">
          {market === 'ashare' ? (
            <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
              <label className="block">
                <span className="text-[11px] font-medium text-ink-secondary">
                  最低总市值 (亿)
                </span>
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
                  className="mt-1 h-8 w-full rounded-lg bg-surface border border-control px-2.5 text-xs font-mono text-ink tabular-nums focus:border-brand focus:outline-none"
                />
              </label>

              <label className="block">
                <span className="text-[11px] font-medium text-ink-secondary">
                  20日均额下限 (亿)
                </span>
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
                  className="mt-1 h-8 w-full rounded-lg bg-surface border border-control px-2.5 text-xs font-mono text-ink tabular-nums focus:border-brand focus:outline-none"
                />
              </label>

              <label className="block">
                <span className="text-[11px] font-medium text-ink-secondary">最低股价 (元)</span>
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
                  className="mt-1 h-8 w-full rounded-lg bg-surface border border-control px-2.5 text-xs font-mono text-ink tabular-nums focus:border-brand focus:outline-none"
                />
              </label>

              <label className="block">
                <span className="text-[11px] font-medium text-ink-secondary">均线齐头天数</span>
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
                  className="mt-1 h-8 w-full rounded-lg bg-surface border border-control px-2.5 text-xs font-mono text-ink tabular-nums focus:border-brand focus:outline-none disabled:bg-subtle disabled:text-ink-muted"
                />
              </label>

              <label className="block">
                <span className="text-[11px] font-medium text-ink-secondary">
                  K线扫描上限 (0=不限)
                </span>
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
                  className="mt-1 h-8 w-full rounded-lg bg-surface border border-control px-2.5 text-xs font-mono text-ink tabular-nums focus:border-brand focus:outline-none"
                />
              </label>

              <label className="block">
                <span className="text-[11px] font-medium text-ink-secondary">
                  并发线程 (1~16)
                </span>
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
                  className="mt-1 h-8 w-full rounded-lg bg-surface border border-control px-2.5 text-xs font-mono text-ink tabular-nums focus:border-brand focus:outline-none"
                />
              </label>

              <div className="col-span-2 sm:col-span-3 lg:col-span-6 flex flex-wrap items-center gap-5 pt-1">
                <label className="inline-flex items-center gap-2 text-xs text-ink-secondary cursor-pointer">
                  <input
                    type="checkbox"
                    disabled={isRunning}
                    checked={ashareParams.include_gem}
                    onChange={(e) =>
                      onAshareParamsChange({ ...ashareParams, include_gem: e.target.checked })
                    }
                    className="rounded border-control accent-brand cursor-pointer"
                  />
                  包含创业板 (300/301)
                </label>
                <label className="inline-flex items-center gap-2 text-xs text-ink-secondary cursor-pointer">
                  <input
                    type="checkbox"
                    disabled={isRunning}
                    checked={ashareParams.include_star}
                    onChange={(e) =>
                      onAshareParamsChange({ ...ashareParams, include_star: e.target.checked })
                    }
                    className="rounded border-control accent-brand cursor-pointer"
                  />
                  包含科创板 (688/689)
                </label>
                <label className="inline-flex items-center gap-2 text-xs text-ink-secondary cursor-pointer">
                  <input
                    type="checkbox"
                    disabled={isRunning}
                    checked={ashareParams.use_proxy}
                    onChange={(e) =>
                      onAshareParamsChange({ ...ashareParams, use_proxy: e.target.checked })
                    }
                    className="rounded border-control accent-brand cursor-pointer"
                  />
                  使用系统代理（默认直连国内节点）
                </label>
              </div>
            </div>
          ) : (
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 items-end">
              <label className="block">
                <span className="text-[11px] font-medium text-ink-secondary">
                  保留头部数量 Top N (0=全部)
                </span>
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
                  className="mt-1 h-8 w-full rounded-lg bg-surface border border-control px-2.5 text-xs font-mono text-ink tabular-nums focus:border-brand focus:outline-none"
                />
              </label>

              <label className="block">
                <span className="text-[11px] font-medium text-ink-secondary">
                  MA5/10/20/30 齐头向上天数
                </span>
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
                  className="mt-1 h-8 w-full rounded-lg bg-surface border border-control px-2.5 text-xs font-mono text-ink tabular-nums focus:border-brand focus:outline-none disabled:bg-subtle disabled:text-ink-muted"
                />
              </label>

              <label className="inline-flex items-center gap-2 text-xs text-ink-secondary cursor-pointer pb-1.5">
                <input
                  type="checkbox"
                  disabled={isRunning || usParams.strategy !== 'stage2'}
                  checked={usParams.use_yfinance}
                  onChange={(e) =>
                    onUsParamsChange({ ...usParams, use_yfinance: e.target.checked })
                  }
                  className="rounded border-control accent-brand cursor-pointer"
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
