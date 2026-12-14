import React, { useCallback, useEffect, useRef, useState } from 'react';
import { BarChart3, Sparkles } from 'lucide-react';
import { api } from './api/client';
import { FunnelAndCharts } from './components/FunnelAndCharts';
import { HistorySidebar } from './components/HistorySidebar';
import { KlineModal } from './components/KlineModal';
import { LongbridgeSyncModal } from './components/LongbridgeSyncModal';
import { ParameterPanel } from './components/ParameterPanel';
import { ResultsTable } from './components/ResultsTable';
import { TaskProgressBar } from './components/TaskProgressBar';
import {
  DEFAULT_ASHARE_PARAMS,
  DEFAULT_US_PARAMS,
  type AShareRunParams,
  type ColorScheme,
  type MarketType,
  type RunDetail,
  type RunSummary,
  type StockRow,
  type TaskStatus,
  type USRunParams,
} from './types/screener';

export const App: React.FC = () => {
  const [market, setMarket] = useState<MarketType>('ashare');
  const [ashareParams, setAshareParams] = useState<AShareRunParams>(DEFAULT_ASHARE_PARAMS);
  const [usParams, setUsParams] = useState<USRunParams>(DEFAULT_US_PARAMS);

  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [selectedRunId, setSelectedRunId] = useState<number | null>(null);
  const [runDetail, setRunDetail] = useState<RunDetail | null>(null);
  const [activeTask, setActiveTask] = useState<TaskStatus | null>(null);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);

  const [colorScheme, setColorScheme] = useState<ColorScheme>('cn');
  const [klineStock, setKlineStock] = useState<StockRow | null>(null);
  const [showLongbridgeModal, setShowLongbridgeModal] = useState(false);

  const sseCleanupRef = useRef<(() => void) | null>(null);

  const loadRunDetail = useCallback(async (runId: number) => {
    try {
      const detail = await api.getRunDetail(runId);
      setSelectedRunId(runId);
      setRunDetail(detail);
      setColorScheme(detail.market === 'ashare' ? 'cn' : 'us');
    } catch (err: unknown) {
      setErrorBanner(err instanceof Error ? err.message : '加载历史详情失败');
    }
  }, []);

  const refreshRuns = useCallback(
    async (selectFirstIfEmpty = false) => {
      try {
        const list = await api.listRuns(50);
        setRuns(list);
        if (selectFirstIfEmpty && list.length > 0) {
          await loadRunDetail(list[0].id);
        }
      } catch (err: unknown) {
        setErrorBanner(err instanceof Error ? err.message : '加载历史列表失败');
      }
    },
    [loadRunDetail],
  );

  const attachTaskStream = useCallback(
    (taskId: string) => {
      sseCleanupRef.current?.();
      sseCleanupRef.current = api.subscribeTaskEvents(taskId, (status) => {
        setActiveTask(status);
        if (status.status === 'completed' && status.run_id) {
          refreshRuns(false).then(() => {
            if (status.run_id) {
              loadRunDetail(status.run_id);
            }
          });
        }
      });
    },
    [loadRunDetail, refreshRuns],
  );

  // Initial load: fetch runs + check if a task is currently running
  useEffect(() => {
    refreshRuns(true);
    api
      .getActiveTask()
      .then((task) => {
        if (task && task.status === 'running') {
          setActiveTask(task);
          attachTaskStream(task.task_id);
        }
      })
      .catch(() => {
        // ignore
      });

    return () => {
      sseCleanupRef.current?.();
    };
  }, [attachTaskStream, refreshRuns]);

  const handleStartRun = async () => {
    setErrorBanner(null);
    try {
      const task = await api.startRun(market, ashareParams, usParams);
      setActiveTask(task);
      attachTaskStream(task.task_id);
    } catch (err: unknown) {
      setErrorBanner(err instanceof Error ? err.message : '启动选股任务失败');
    }
  };

  const handleCancelRun = async () => {
    if (!activeTask) return;
    try {
      const updated = await api.cancelTask(activeTask.task_id);
      setActiveTask(updated);
    } catch (err: unknown) {
      setErrorBanner(err instanceof Error ? err.message : '取消任务失败');
    }
  };

  const handleDeleteRun = async (runId: number) => {
    try {
      await api.deleteRun(runId);
      const nextRuns = runs.filter((r) => r.id !== runId);
      setRuns(nextRuns);
      if (selectedRunId === runId) {
        if (nextRuns.length > 0) {
          await loadRunDetail(nextRuns[0].id);
        } else {
          setSelectedRunId(null);
          setRunDetail(null);
        }
      }
    } catch (err: unknown) {
      setErrorBanner(err instanceof Error ? err.message : '删除历史记录失败');
    }
  };

  const isRunning = activeTask?.status === 'running';

  return (
    <div className="h-screen flex overflow-hidden bg-slate-950 text-slate-100">
      <HistorySidebar
        runs={runs}
        selectedRunId={selectedRunId}
        onSelectRun={loadRunDetail}
        onDeleteRun={handleDeleteRun}
      />

      <main className="flex-1 overflow-y-auto">
        <div className="max-w-[1440px] mx-auto p-5 space-y-5">
          {/* Top Parameter Control Panel */}
          <ParameterPanel
            market={market}
            onMarketChange={setMarket}
            ashareParams={ashareParams}
            onAshareParamsChange={setAshareParams}
            usParams={usParams}
            onUsParamsChange={setUsParams}
            isRunning={isRunning}
            onStartRun={handleStartRun}
            onCancelRun={handleCancelRun}
          />

          {/* Error Banner */}
          {errorBanner && (
            <div className="rounded-xl border border-rose-500/40 bg-rose-950/40 px-4 py-3 text-xs text-rose-200 flex items-center justify-between">
              <span>{errorBanner}</span>
              <button
                type="button"
                onClick={() => setErrorBanner(null)}
                className="text-rose-300 hover:text-white ml-4"
              >
                关闭
              </button>
            </div>
          )}

          {/* Live Task Progress */}
          {activeTask && (
            <TaskProgressBar
              task={activeTask}
              onDismiss={() => setActiveTask(null)}
            />
          )}

          {/* Dashboard Body */}
          {runDetail ? (
            <div className="space-y-5">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <BarChart3 className="w-4 h-4 text-indigo-400" />
                  <h2 className="text-sm font-bold text-slate-100">
                    运行记录 #{runDetail.id} ·{' '}
                    {runDetail.market === 'ashare' ? 'A 股' : '美股'}{' '}
                    {runDetail.strategy === 'stage2' ? 'Stage 2 趋势模板' : 'Livermore 放量波段'}
                  </h2>
                </div>
                <span className="text-xs text-slate-500">
                  点击表格任意行查看交互式 K 线与 MA5~MA200 均线
                </span>
              </div>

              <FunnelAndCharts run={runDetail} />

              <ResultsTable
                run={runDetail}
                colorScheme={colorScheme}
                onToggleColorScheme={() =>
                  setColorScheme((prev) => (prev === 'cn' ? 'us' : 'cn'))
                }
                onSelectStock={(stock) => setKlineStock(stock)}
                onOpenLongbridgeSync={() => setShowLongbridgeModal(true)}
              />
            </div>
          ) : (
            <div className="rounded-2xl border border-dashed border-slate-800 bg-slate-900/30 py-20 text-center space-y-3">
              <Sparkles className="w-8 h-8 text-indigo-400 mx-auto" />
              <div className="text-sm font-semibold text-slate-200">
                准备好开始你的趋势选股了吗？
              </div>
              <p className="text-xs text-slate-400 max-w-md mx-auto">
                在上方选择 A 股或美股市场及策略参数，点击「开始在线选股」，后台将实时拉取行情并生成可视化漏斗与交互式多均线 K 线看板。
              </p>
            </div>
          )}
        </div>
      </main>

      {/* K-Line Modal */}
      {klineStock && runDetail && (
        <KlineModal
          market={runDetail.market}
          stock={klineStock}
          colorScheme={colorScheme}
          onClose={() => setKlineStock(null)}
        />
      )}

      {/* Longbridge Sync Modal */}
      {showLongbridgeModal && runDetail && runDetail.market === 'us' && (
        <LongbridgeSyncModal
          run={runDetail}
          onClose={() => setShowLongbridgeModal(false)}
        />
      )}
    </div>
  );
};

export default App;
