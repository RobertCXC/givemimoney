import React, { useEffect, useRef } from 'react';
import * as echarts from 'echarts';
import { Award, Filter, Layers, Timer } from 'lucide-react';
import type { RunDetail } from '../types/screener';

interface FunnelAndChartsProps {
  run: RunDetail;
}

const PATTERN_COLORS: Record<string, string> = {
  涨停突破: '#f43f5e',
  放量突破: '#f59e0b',
  '缩量整理(VCP潜力)': '#06b6d4',
  回踩10日线: '#8b5cf6',
  第二阶段多头: '#10b981',
};

export const FunnelAndCharts: React.FC<FunnelAndChartsProps> = ({ run }) => {
  const funnelRef = useRef<HTMLDivElement | null>(null);
  const patternRef = useRef<HTMLDivElement | null>(null);

  const topRs = run.results.reduce<number | null>((best, r) => {
    const val = typeof r.rs_score === 'number' ? r.rs_score : null;
    if (val === null) return best;
    return best === null || val > best ? val : best;
  }, null);

  const initialCount = run.funnel_steps.length > 0 ? run.funnel_steps[0].count : run.result_count;

  useEffect(() => {
    if (!funnelRef.current) return;
    const chart = echarts.init(funnelRef.current);

    const steps = run.funnel_steps.length > 0
      ? run.funnel_steps
      : [{ name: '最终命中', count: run.result_count, dropped: 0, note: '' }];

    const maxVal = Math.max(...steps.map((s) => s.count), 1);

    chart.setOption({
      backgroundColor: 'transparent',
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'shadow' },
        backgroundColor: '#0f172a',
        borderColor: '#334155',
        textStyle: { color: '#f1f5f9', fontSize: 12 },
        formatter: (params: unknown) => {
          const arr = Array.isArray(params) ? params : [params];
          const idx = (arr[0] as { dataIndex?: number })?.dataIndex ?? 0;
          const step = steps[idx];
          if (!step) return '';
          const noteLine = step.note ? `<br/><span style="color:#94a3b8">${step.note}</span>` : '';
          const dropLine = step.dropped > 0 ? `<br/>本步淘汰：<b style="color:#fb7185">-${step.dropped}</b>` : '';
          return `<b>${step.name}</b><br/>剩余标的：<b style="color:#38bdf8">${step.count}</b>${dropLine}${noteLine}`;
        },
      },
      grid: { left: 148, right: 48, top: 10, bottom: 24 },
      xAxis: {
        type: 'value',
        max: maxVal,
        splitLine: { lineStyle: { color: '#1e293b' } },
        axisLabel: { color: '#64748b', fontSize: 10 },
      },
      yAxis: {
        type: 'category',
        inverse: true,
        data: steps.map((s) => s.name),
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: { color: '#cbd5e1', fontSize: 11 },
      },
      series: [
        {
          type: 'bar',
          barWidth: 16,
          data: steps.map((s, idx) => ({
            value: s.count,
            itemStyle: {
              borderRadius: [0, 6, 6, 0],
              color:
                idx === steps.length - 1
                  ? '#10b981'
                  : new echarts.graphic.LinearGradient(0, 0, 1, 0, [
                      { offset: 0, color: '#4f46e5' },
                      { offset: 1, color: '#06b6d4' },
                    ]),
            },
          })),
          label: {
            show: true,
            position: 'right',
            color: '#e2e8f0',
            fontSize: 11,
            fontWeight: 600,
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
  }, [run]);

  useEffect(() => {
    if (!patternRef.current) return;
    const chart = echarts.init(patternRef.current);

    const data = run.pattern_counts.map((p) => ({
      name: p.tag,
      value: p.count,
      itemStyle: { color: PATTERN_COLORS[p.tag] || '#6366f1' },
    }));

    chart.setOption({
      backgroundColor: 'transparent',
      tooltip: {
        trigger: 'item',
        backgroundColor: '#0f172a',
        borderColor: '#334155',
        textStyle: { color: '#f1f5f9', fontSize: 12 },
        formatter: '{b}: <b>{c}</b> 只 ({d}%)',
      },
      legend: {
        orient: 'vertical',
        right: 8,
        top: 'middle',
        textStyle: { color: '#cbd5e1', fontSize: 11 },
        itemWidth: 10,
        itemHeight: 10,
      },
      series: [
        {
          name: '形态分布',
          type: 'pie',
          radius: ['46%', '74%'],
          center: ['34%', '50%'],
          avoidLabelOverlap: true,
          itemStyle: { borderRadius: 5, borderColor: '#0f172a', borderWidth: 2 },
          label: { show: false },
          data: data.length > 0 ? data : [{ name: '暂无命中', value: 1, itemStyle: { color: '#334155' } }],
        },
      ],
    });

    const handleResize = () => chart.resize();
    window.addEventListener('resize', handleResize);
    return () => {
      window.removeEventListener('resize', handleResize);
      chart.dispose();
    };
  }, [run]);

  return (
    <div className="space-y-4">
      {/* KPI Cards */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <div className="rounded-xl border border-slate-800/80 bg-slate-900/70 p-3.5">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>初筛扫描总量</span>
            <Filter className="w-4 h-4 text-indigo-400" />
          </div>
          <div className="mt-1.5 text-2xl font-bold tabular-nums text-slate-100">
            {initialCount}
          </div>
          <div className="mt-0.5 text-[11px] text-slate-500 truncate">
            数据源：{run.data_source || '未知'}
          </div>
        </div>

        <div className="rounded-xl border border-slate-800/80 bg-slate-900/70 p-3.5">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>最终命中标的</span>
            <Layers className="w-4 h-4 text-emerald-400" />
          </div>
          <div className="mt-1.5 text-2xl font-bold tabular-nums text-emerald-400">
            {run.result_count}
          </div>
          <div className="mt-0.5 text-[11px] text-slate-500">
            命中率：{initialCount > 0 ? ((run.result_count / initialCount) * 100).toFixed(2) : '0.00'}%
          </div>
        </div>

        <div className="rounded-xl border border-slate-800/80 bg-slate-900/70 p-3.5">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>最高 RS 强弱评分</span>
            <Award className="w-4 h-4 text-amber-400" />
          </div>
          <div className="mt-1.5 text-2xl font-bold tabular-nums text-amber-300">
            {topRs !== null ? topRs.toFixed(1) : '—'}
          </div>
          <div className="mt-0.5 text-[11px] text-slate-500">
            策略：{run.strategy === 'stage2' ? 'Stage 2 趋势模板' : 'Livermore 放量波段'}
          </div>
        </div>

        <div className="rounded-xl border border-slate-800/80 bg-slate-900/70 p-3.5">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>筛选总耗时</span>
            <Timer className="w-4 h-4 text-cyan-400" />
          </div>
          <div className="mt-1.5 text-2xl font-bold tabular-nums text-slate-100">
            {run.duration_sec > 0 ? `${run.duration_sec.toFixed(1)}s` : '已缓存'}
          </div>
          <div className="mt-0.5 text-[11px] text-slate-500">
            运行时间：{run.created_at.slice(0, 19).replace('T', ' ')}
          </div>
        </div>
      </div>

      {/* Funnel + Pattern Charts */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        <div className="lg:col-span-7 rounded-xl border border-slate-800/80 bg-slate-900/70 p-4">
          <h3 className="text-xs font-semibold text-slate-200 mb-2">
            多因子风控筛选漏斗
          </h3>
          <div ref={funnelRef} className="w-full h-56" />
        </div>

        <div className="lg:col-span-5 rounded-xl border border-slate-800/80 bg-slate-900/70 p-4">
          <h3 className="text-xs font-semibold text-slate-200 mb-2">
            命中形态标签分布
          </h3>
          <div ref={patternRef} className="w-full h-56" />
        </div>
      </div>
    </div>
  );
};
