import React, { useCallback, useEffect, useRef, useState } from 'react';
import { BarChart3, Layers, Radar, Sparkles, TrendingUp } from 'lucide-react';
import { api } from './api/client';
import { AddToThemeModal, type PendingThemeStock } from './components/AddToThemeModal';
import { FunnelAndCharts } from './components/FunnelAndCharts';
import { HistorySidebar } from './components/HistorySidebar';
import { KlineModal } from './components/KlineModal';
import { LongbridgeSyncModal } from './components/LongbridgeSyncModal';
import { ParameterPanel } from './components/ParameterPanel';
import { ResultsTable } from './components/ResultsTable';
import { TaskProgressBar } from './components/TaskProgressBar';
import { ThemeReviewWorkspace } from './components/ThemeReviewWorkspace';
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
  type ThemeMarketType,
  type USRunParams,
} from './types/screener';

type WorkspaceTab = 'screener' | 'themes';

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

  const [activeTab, setActiveTab] = useState<WorkspaceTab>('screener');
  const [pendingThemeStocks, setPendingThemeStocks] = useState<{
    market: ThemeMarketType;
    stocks: PendingThemeStock[];
  } | null>(null);
  const [themeTarget, setThemeTarget] = useState<{
    market: ThemeMarketType;
    themeId: number;
  } | null>(null);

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
    <div className="h-screen flex flex-col overflow-hidden bg-slate-950 text-slate-100">
      {/* Top Workspace Bar */}
      <header className="h-13 shrink-0 border-b border-slate-800/80 bg-slate-900/90 px-4 flex items-center justify-between gap-4">
        <div className="flex items-center gap-2.5">
          <div className="w-8 h-8 rounded-lg bg-gradient-to-br from-indigo-500 to-cyan-500 flex items-center justify-center shadow-lg shadow-indigo-500/20">
            <TrendingUp className="w-4 h-4 text-white" />
          </div>
          <div>
            <h1 className="text-sm font-bold tracking-wide text-slate-100 leading-tight">
              GiveMiMoney
            </h1>
            <p className="text-[11px] text-slate-400 leading-tight">
              趋势选股 · 细分题材复盘胶水层
            </p>
          </div>
        </div>

        <nav className="inline-flex rounded-lg bg-slate-950 p-1 border border-slate-800">
          <button
            type="button"
            onClick={() => setActiveTab('screener')}
            className={`inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-md text-xs font-semibold transition-all cursor-pointer ${
              activeTab === 'screener'
                ? 'bg-indigo-600/25 text-indigo-200 border border-indigo-500/40 shadow-sm'
                : 'text-slate-400 hover:text-slate-200 border border-transparent'
            }`}
          >
            <Radar className="w-3.5 h-3.5" />
            趋势选股看板
          </button>
          <button
            type="button"
            onClick={() => setActiveTab('themes')}
            className={`inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-md text-xs font-semibold transition-all cursor-pointer ${
              activeTab === 'themes'
                ? 'bg-indigo-600/25 text-indigo-200 border border-indigo-500/40 shadow-sm'
                : 'text-slate-400 hover:text-slate-200 border border-transparent'
            }`}
          >
            <Layers className="w-3.5 h-3.5" />
            细分领域复盘
          </button>
        </nav>

        <div className="hidden sm:block text-[11px] text-slate-500">
          本地 SQLite · 东财外链 / 长桥动态复盘
        </div>
      </header>

      {activeTab === 'themes' ? (
        <ThemeReviewWorkspace
          initialTarget={themeTarget}
          onConsumeInitialTarget={() => setThemeTarget(null)}
        />
      ) : (
        <div className="flex-1 flex overflow-hidden">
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
                      点击表格任意行查看交互式 K 线与 MA5~MA200 均线，或勾选加入细分主题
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
                    onAddStocksToTheme={(stocks) =>
                      setPendingThemeStocks({
                        market: runDetail.market === 'ashare' ? 'CN' : 'US',
                        stocks,
                      })
                    }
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
        </div>
      )}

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

      {/* Add To Theme Modal */}
      {pendingThemeStocks && (
        <AddToThemeModal
          market={pendingThemeStocks.market}
          stocks={pendingThemeStocks.stocks}
          onClose={() => setPendingThemeStocks(null)}
          onNavigateToTheme={(targetMarket, targetThemeId) => {
            setThemeTarget({ market: targetMarket, themeId: targetThemeId });
            setActiveTab('themes');
          }}
        />
      )}
    </div>
  );
};

export default App;
