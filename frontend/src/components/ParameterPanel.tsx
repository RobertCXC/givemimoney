import React, { useMemo, useState } from 'react';
import {
  Check,
  ChevronDown,
  ChevronUp,
  Layers,
  Play,
  SlidersHorizontal,
  Square,
} from 'lucide-react';
import type {
  AShareRunParams,
  MarketType,
  StrategyInfo,
  USRunParams,
} from '../types/screener';

interface ParameterPanelProps {
  market: MarketType;
  onMarketChange: (market: MarketType) => void;
  strategies: StrategyInfo[];
  selectedStrategies: string[];
  onSelectedStrategiesChange: (next: string[]) => void;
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
  strategies,
  selectedStrategies,
  onSelectedStrategiesChange,
  ashareParams,
  onAshareParamsChange,
  usParams,
  onUsParamsChange,
  isRunning,
  onStartRun,
  onCancelRun,
}) => {
  const [showAdvanced, setShowAdvanced] = useState(false);

  const marketStrategies = useMemo(
    () => strategies.filter((s) => s.markets.includes(market)),
    [strategies, market],
  );

  const selectedSet = useMemo(() => new Set(selectedStrategies), [selectedStrategies]);
  const selectedStrategyObjs = useMemo(
    () => marketStrategies.filter((s) => selectedSet.has(s.id)),
    [marketStrategies, selectedSet],
  );

  const allSelected =
    marketStrategies.length > 0 && selectedStrategyObjs.length === marketStrategies.length;
  const anyUsesAlignDays = selectedStrategyObjs.some((s) => s.uses_align_days);
  const anyUsesYfinance = selectedStrategyObjs.some((s) => s.uses_yfinance);

  const toggleStrategy = (strategyId: string) => {
    if (selectedSet.has(strategyId)) {
      const next = selectedStrategies.filter((id) => id !== strategyId);
      onSelectedStrategiesChange(next);
    } else {
      // Preserve registry display order
      const nextSet = new Set([...selectedStrategies, strategyId]);
      const ordered = marketStrategies.filter((s) => nextSet.has(s.id)).map((s) => s.id);
      onSelectedStrategiesChange(ordered);
    }
  };

  const handleToggleAll = () => {
    if (allSelected) {
      if (marketStrategies.length > 0) {
        onSelectedStrategiesChange([marketStrategies[0].id]);
      }
    } else {
      onSelectedStrategiesChange(marketStrategies.map((s) => s.id));
    }
  };

  const chartStrategyIds = useMemo(
    () =>
      marketStrategies
        .filter((s) => s.category === 'pattern' || s.category === 'weekly')
        .map((s) => s.id),
    [marketStrategies],
  );

  const handleSelectChartBundle = () => {
    if (chartStrategyIds.length > 0) {
      onSelectedStrategiesChange(chartStrategyIds);
    }
  };

  const selectedCount = selectedStrategyObjs.length;
  const singleSelectedDesc =
    selectedStrategyObjs.length === 1 ? selectedStrategyObjs[0].description : null;

  return (
    <section className="rounded-xl bg-surface px-4 py-3.5 shadow-card space-y-3">
      {/* Row 1: Market Switcher + Controls + Action Button */}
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

          {selectedCount >= 2 && (
            <span className="hidden sm:inline-flex items-center gap-1 text-[11px] text-ink-muted">
              <Layers className="w-3 h-3" />
              多策略联合模式：行情与日线共享复用，自动生成共振汇总
            </span>
          )}
        </div>

        {/* Primary Action Button */}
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
              disabled={selectedCount === 0}
              onClick={onStartRun}
              className="inline-flex items-center gap-1.5 h-8 px-4 rounded-lg text-xs font-semibold bg-brand hover:bg-brand-hover text-white transition-colors cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed"
            >
              <Play className="w-3 h-3 fill-current" />
              {selectedCount >= 2
                ? `一键运行 ${selectedCount} 个策略`
                : '开始在线选股'}
            </button>
          )}
        </div>
      </div>

      {/* Row 2: Extensible Multi-Select Strategy Pills */}
      <div
        className="flex flex-wrap items-center gap-2 pt-2.5 border-t border-hairline"
        role="group"
        aria-label="勾选要运行的选股策略"
      >
        <span className="text-[11px] font-medium text-ink-muted shrink-0 mr-0.5">
          策略组合
          <span className="font-mono tabular-nums ml-1">
            ({selectedCount}/{marketStrategies.length})
          </span>
        </span>

        {marketStrategies.map((s) => {
          const active = selectedSet.has(s.id);
          return (
            <button
              key={s.id}
              type="button"
              disabled={isRunning}
              onClick={() => toggleStrategy(s.id)}
              title={s.description}
              aria-pressed={active}
              className={`inline-flex items-center gap-1.5 h-7 px-2.5 rounded-lg text-xs border transition-all cursor-pointer disabled:opacity-50 ${
                active
                  ? 'bg-brand-tint border-brand text-ink font-semibold'
                  : 'bg-surface border-control text-ink-secondary hover:text-ink hover:bg-row-hover font-medium'
              }`}
            >
              <span
                className={`w-3.5 h-3.5 rounded-[4px] flex items-center justify-center transition-colors ${
                  active
                    ? 'bg-brand text-white'
                    : 'border border-control bg-surface text-transparent'
                }`}
                aria-hidden="true"
              >
                <Check className="w-2.5 h-2.5 stroke-[3]" />
              </span>
              <span>{s.name}</span>
            </button>
          );
        })}

        {marketStrategies.length > 1 && (
          <div className="ml-auto flex items-center gap-1">
            {chartStrategyIds.length >= 2 && (
              <button
                type="button"
                disabled={isRunning}
                onClick={handleSelectChartBundle}
                title="一键勾选全部 5 套纯图像形态策略"
                className="inline-flex items-center h-7 px-2.5 rounded-lg text-[11px] font-medium text-ink-secondary hover:text-ink hover:bg-subtle transition-colors cursor-pointer disabled:opacity-50"
              >
                全选图像5策
              </button>
            )}
            <button
              type="button"
              disabled={isRunning}
              onClick={handleToggleAll}
              className="inline-flex items-center h-7 px-2.5 rounded-lg text-[11px] font-medium text-ink-secondary hover:text-ink hover:bg-subtle transition-colors cursor-pointer disabled:opacity-50"
            >
              {allSelected ? '仅选首个策略' : `全选全部 (${marketStrategies.length})`}
            </button>
          </div>
        )}
      </div>

      {singleSelectedDesc && (
        <div className="text-[11px] text-ink-muted leading-relaxed -mt-1">
          {singleSelectedDesc}
        </div>
      )}

      {/* Expandable Parameters Grid */}
      {showAdvanced && (
        <div className="pt-3 border-t border-hairline">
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
                  disabled={isRunning || !anyUsesAlignDays}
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
                  并发线程 (1~24)
                </span>
                <input
                  type="number"
                  min={1}
                  max={24}
                  disabled={isRunning}
                  value={ashareParams.workers}
                  onChange={(e) =>
                    onAshareParamsChange({
                      ...ashareParams,
                      workers: Math.min(24, Math.max(1, Number(e.target.value) || 12)),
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
                <label
                  className="inline-flex items-center gap-2 text-xs text-ink-secondary cursor-pointer"
                  title="过滤近期满屏长上影避雷针、宽幅锯齿毛刺、过度乖离与上方重度套牢区"
                >
                  <input
                    type="checkbox"
                    disabled={isRunning}
                    checked={ashareParams.clean_chart_filter}
                    onChange={(e) =>
                      onAshareParamsChange({
                        ...ashareParams,
                        clean_chart_filter: e.target.checked,
                      })
                    }
                    className="rounded border-control accent-brand cursor-pointer"
                  />
                  画质过滤（剔除长上影/毛刺/重套牢）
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
                  disabled={isRunning || !anyUsesAlignDays}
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
                  disabled={isRunning || !anyUsesYfinance}
                  checked={usParams.use_yfinance}
                  onChange={(e) =>
                    onUsParamsChange({ ...usParams, use_yfinance: e.target.checked })
                  }
                  className="rounded border-control accent-brand cursor-pointer"
                />
                启用 yfinance 均线斜率与 VCP 收敛校验
              </label>

              <label
                className="sm:col-span-3 inline-flex items-center gap-2 text-xs text-ink-secondary cursor-pointer pt-0.5"
                title="过滤近期满屏长上影避雷针、宽幅锯齿毛刺、过度乖离与上方重度套牢区"
              >
                <input
                  type="checkbox"
                  disabled={isRunning}
                  checked={usParams.clean_chart_filter}
                  onChange={(e) =>
                    onUsParamsChange({ ...usParams, clean_chart_filter: e.target.checked })
                  }
                  className="rounded border-control accent-brand cursor-pointer"
                />
                画质过滤（剔除满屏长上影避雷针、宽幅毛刺与重套牢区）
              </label>
            </div>
          )}
        </div>
      )}
    </section>
  );
};
