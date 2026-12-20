import React, { useEffect, useRef, useState } from 'react';
import * as echarts from 'echarts';
import { Award, ChevronDown, ChevronUp, Filter, Layers, Timer } from 'lucide-react';
import {
  PATTERN_BADGE_CLASSES,
  PATTERN_CHART_COLORS,
  UI_TOKENS,
} from '../styles/tokens';
import {
  FALLBACK_STRATEGIES,
  getStrategyName,
  type RunDetail,
  type StrategyInfo,
} from '../types/screener';

interface FunnelAndChartsProps {
  run: RunDetail;
  strategies?: StrategyInfo[];
}

const FALLBACK_CHART_PALETTE = ['#18181B', '#52525B', '#71717A', '#A1A1AA', '#D4D4D8'];

export const FunnelAndCharts: React.FC<FunnelAndChartsProps> = ({
  run,
  strategies = FALLBACK_STRATEGIES,
}) => {
  const [chartsOpen, setChartsOpen] = useState(true);
  const funnelRef = useRef<HTMLDivElement | null>(null);
  const patternRef = useRef<HTMLDivElement | null>(null);

  const topRs = run.results.reduce<number | null>((best, r) => {
    const val = typeof r.rs_score === 'number' ? r.rs_score : null;
    if (val === null) return best;
    return best === null || val > best ? val : best;
  }, null);

  const initialCount =
    run.funnel_steps.length > 0 ? run.funnel_steps[0].count : run.result_count;
  const hitRate =
    initialCount > 0 ? ((run.result_count / initialCount) * 100).toFixed(2) : '0.00';

  const hasMultiPatterns = run.pattern_counts.length > 1;
  const singlePattern = run.pattern_counts.length === 1 ? run.pattern_counts[0] : null;

  useEffect(() => {
    if (!chartsOpen || !funnelRef.current) return;
    const chart = echarts.init(funnelRef.current);

    const steps =
      run.funnel_steps.length > 0
        ? run.funnel_steps
        : [{ name: '最终命中', count: run.result_count, dropped: 0, note: '' }];

    const maxVal = Math.max(...steps.map((s) => s.count), 1);

    chart.setOption({
      backgroundColor: 'transparent',
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'shadow', shadowStyle: { color: 'rgba(24, 24, 27, 0.04)' } },
        backgroundColor: UI_TOKENS.surface,
        borderColor: UI_TOKENS.hairline,
        borderWidth: 1,
        textStyle: {
          color: UI_TOKENS.ink,
          fontSize: 12,
          fontFamily: UI_TOKENS.fontSans,
        },
        formatter: (params: unknown) => {
          const arr = Array.isArray(params) ? params : [params];
          const idx = (arr[0] as { dataIndex?: number })?.dataIndex ?? 0;
          const step = steps[idx];
          if (!step) return '';
          const noteLine = step.note
            ? `<div style="color:${UI_TOKENS.inkMuted};font-size:11px;margin-top:2px">${step.note}</div>`
            : '';
          const dropLine =
            step.dropped > 0
              ? `<div>本步淘汰：<b style="color:${UI_TOKENS.crimson};font-variant-numeric:tabular-nums">-${step.dropped}</b></div>`
              : '';
          return `<div style="font-weight:600;margin-bottom:4px">${step.name}</div><div>剩余标的：<b style="color:${UI_TOKENS.ink};font-variant-numeric:tabular-nums">${step.count}</b></div>${dropLine}${noteLine}`;
        },
      },
      grid: { left: 132, right: 44, top: 4, bottom: 20 },
      xAxis: {
        type: 'value',
        max: maxVal,
        minInterval: 1,
        splitLine: { lineStyle: { color: '#F4F4F5' } },
        axisLabel: {
          color: UI_TOKENS.inkMuted,
          fontSize: 10,
          fontFamily: UI_TOKENS.fontMono,
        },
      },
      yAxis: {
        type: 'category',
        inverse: true,
        data: steps.map((s) => s.name),
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: {
          color: UI_TOKENS.inkSecondary,
          fontSize: 11,
          fontFamily: UI_TOKENS.fontSans,
        },
      },
      series: [
        {
          type: 'bar',
          barWidth: 8,
          showBackground: true,
          backgroundStyle: {
            color: '#F4F4F5',
            borderRadius: 4,
          },
          data: steps.map((s, idx) => ({
            value: s.count,
            itemStyle: {
              borderRadius: 4,
              color:
                idx === steps.length - 1
                  ? UI_TOKENS.brand
                  : idx === 0
                    ? '#D4D4D8'
                    : '#71717A',
            },
          })),
          label: {
            show: true,
            position: 'right',
            color: UI_TOKENS.ink,
            fontSize: 11,
            fontWeight: 600,
            fontFamily: UI_TOKENS.fontMono,
          },
        },
      ],
    });

    const handleResize = () => chart.resize();
    window.addEventListener('resize', handleResize);
    return () => {
      window.removeEventListener('resize', handleResize);
      chart.dispose();
    };
  }, [run, chartsOpen]);

  useEffect(() => {
    if (!chartsOpen || !hasMultiPatterns || !patternRef.current) return;
    const chart = echarts.init(patternRef.current);

    const data = run.pattern_counts.map((p, idx) => ({
      name: p.tag,
      value: p.count,
      itemStyle: {
        color:
          PATTERN_CHART_COLORS[p.tag] ||
          FALLBACK_CHART_PALETTE[idx % FALLBACK_CHART_PALETTE.length],
      },
    }));

    chart.setOption({
      backgroundColor: 'transparent',
      tooltip: {
        trigger: 'item',
        backgroundColor: UI_TOKENS.surface,
        borderColor: UI_TOKENS.hairline,
        borderWidth: 1,
        textStyle: {
          color: UI_TOKENS.ink,
          fontSize: 12,
          fontFamily: UI_TOKENS.fontSans,
        },
        formatter: '{b}: <b>{c}</b> 只 ({d}%)',
      },
      legend: {
        orient: 'vertical',
        right: 4,
        top: 'middle',
        icon: 'circle',
        textStyle: {
          color: UI_TOKENS.inkSecondary,
          fontSize: 11,
          fontFamily: UI_TOKENS.fontSans,
        },
        itemWidth: 8,
        itemHeight: 8,
        itemGap: 8,
      },
      series: [
        {
          name: '形态分布',
          type: 'pie',
          radius: ['60%', '78%'],
          center: ['32%', '50%'],
          avoidLabelOverlap: true,
          itemStyle: { borderRadius: 3, borderColor: UI_TOKENS.surface, borderWidth: 2 },
          label: { show: false },
          data,
        },
      ],
    });

    const handleResize = () => chart.resize();
    window.addEventListener('resize', handleResize);
    return () => {
      window.removeEventListener('resize', handleResize);
      chart.dispose();
    };
  }, [run, chartsOpen, hasMultiPatterns]);

  return (
    <div className="space-y-3.5">
      {/* 4 Independent KPI Cards (neutral light-grey icons, clean white surfaces) */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="rounded-xl bg-surface px-4 py-3.5 shadow-card">
          <div className="flex items-start justify-between gap-2">
            <span className="text-xs font-medium text-ink-secondary">初筛扫描总量</span>
            <span className="w-7 h-7 rounded-full bg-subtle text-ink-muted flex items-center justify-center shrink-0">
              <Filter className="w-3.5 h-3.5" />
            </span>
          </div>
          <div className="mt-1 text-2xl font-bold font-mono tabular-nums text-ink tracking-tight">
            {initialCount}
          </div>
          <div className="mt-1 text-[11px] text-ink-muted truncate">
            数据源：{run.data_source || '未知'}
          </div>
        </div>

        <div className="rounded-xl bg-surface px-4 py-3.5 shadow-card">
          <div className="flex items-start justify-between gap-2">
            <span className="text-xs font-medium text-ink-secondary">最终命中标的</span>
            <span className="w-7 h-7 rounded-full bg-subtle text-ink-muted flex items-center justify-center shrink-0">
              <Layers className="w-3.5 h-3.5" />
            </span>
          </div>
          <div className="mt-1 text-2xl font-bold font-mono tabular-nums text-ink tracking-tight">
            {run.result_count}
          </div>
          <div className="mt-1 text-[11px] text-ink-muted tabular-nums">
            命中率：<span className="font-mono font-medium text-ink-secondary">{hitRate}%</span>
          </div>
        </div>

        <div className="rounded-xl bg-surface px-4 py-3.5 shadow-card">
          <div className="flex items-start justify-between gap-2">
            <span className="text-xs font-medium text-ink-secondary">最高 RS 强弱评分</span>
            <span className="w-7 h-7 rounded-full bg-subtle text-ink-muted flex items-center justify-center shrink-0">
              <Award className="w-3.5 h-3.5" />
            </span>
          </div>
          <div className="mt-1 text-2xl font-bold font-mono tabular-nums text-ink tracking-tight">
            {topRs !== null ? topRs.toFixed(1) : '—'}
          </div>
          <div className="mt-1 text-[11px] text-ink-muted truncate">
            策略：{getStrategyName(run.strategy, strategies)}
          </div>
        </div>

        <div className="rounded-xl bg-surface px-4 py-3.5 shadow-card">
          <div className="flex items-start justify-between gap-2">
            <span className="text-xs font-medium text-ink-secondary">筛选总耗时</span>
            <span className="w-7 h-7 rounded-full bg-subtle text-ink-muted flex items-center justify-center shrink-0">
              <Timer className="w-3.5 h-3.5" />
            </span>
          </div>
          <div className="mt-1 text-2xl font-bold font-mono tabular-nums text-ink tracking-tight">
            {run.duration_sec > 0 ? `${run.duration_sec.toFixed(1)}s` : '已缓存'}
          </div>
          <div className="mt-1 text-[11px] font-mono tabular-nums text-ink-muted truncate">
            {run.created_at.slice(0, 19).replace('T', ' ')}
          </div>
        </div>
      </div>

      {/* Collapsible Compact Charts Panel */}
      <div className="space-y-2.5">
        <div className="flex items-center justify-between px-0.5">
          <div className="flex items-center gap-2 text-xs text-ink-secondary">
            <span className="font-semibold text-ink">漏斗与形态概览</span>
            {!chartsOpen && (
              <span className="font-mono tabular-nums text-[11px] text-ink-muted">
                初筛 {initialCount} → 命中 {run.result_count} 只
                {singlePattern ? ` · ${singlePattern.tag}` : ''}
              </span>
            )}
          </div>
          <button
            type="button"
            onClick={() => setChartsOpen((v) => !v)}
            aria-expanded={chartsOpen}
            className="inline-flex items-center gap-1 text-[11px] font-medium text-ink-muted hover:text-ink transition-colors cursor-pointer"
          >
            {chartsOpen ? (
              <>
                收起图表 <ChevronUp className="w-3.5 h-3.5" />
              </>
            ) : (
              <>
                展开图表 <ChevronDown className="w-3.5 h-3.5" />
              </>
            )}
          </button>
        </div>

        {chartsOpen && (
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
            <div className="lg:col-span-7 rounded-xl bg-surface px-4 py-3 shadow-card">
              <h3 className="text-xs font-semibold text-ink mb-1.5">多因子风控筛选漏斗</h3>
              <div ref={funnelRef} className="w-full h-[132px]" />
            </div>

            <div className="lg:col-span-5 rounded-xl bg-surface px-4 py-3 shadow-card flex flex-col">
              <h3 className="text-xs font-semibold text-ink mb-1.5">命中形态标签分布</h3>
              {hasMultiPatterns ? (
                <div key="pattern-multi" className="relative w-full h-[132px]">
                  <div key="pattern-chart-canvas" ref={patternRef} className="w-full h-full" />
                  <div
                    className="pointer-events-none absolute -translate-x-1/2 -translate-y-1/2 text-center"
                    style={{ left: '32%', top: '50%' }}
                  >
                    <div className="text-lg font-bold font-mono tabular-nums text-ink leading-tight">
                      {run.result_count}
                    </div>
                    <div className="text-[10px] font-medium text-ink-muted">命中标的</div>
                  </div>
                </div>
              ) : singlePattern ? (
                <div key="pattern-single" className="flex-1 flex items-center py-2">
                  <div className="w-full rounded-lg bg-subtle/70 px-3.5 py-2.5 flex items-center justify-between gap-3">
                    <div className="flex items-center gap-2 min-w-0">
                      <span className="text-xs text-ink-secondary shrink-0">命中形态</span>
                      <span
                        className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-[11px] font-medium ${
                          PATTERN_BADGE_CLASSES[singlePattern.tag] ||
                          'bg-surface text-ink-secondary'
                        }`}
                      >
                        {singlePattern.tag}
                      </span>
                    </div>
                    <span className="font-mono tabular-nums text-xs font-semibold text-ink shrink-0">
                      {singlePattern.count} 只
                      <span className="font-normal text-ink-muted ml-1">(100%)</span>
                    </span>
                  </div>
                </div>
              ) : (
                <div key="pattern-empty" className="flex-1 flex items-center py-2">
                  <div className="w-full rounded-lg bg-subtle/70 px-3.5 py-2.5 text-xs text-ink-muted text-center">
                    暂无命中形态标签
                  </div>
                </div>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
};
