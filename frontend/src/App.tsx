import React, { useCallback, useEffect, useRef, useState } from 'react';
import { BarChart3, Layers, Radar, TrendingUp } from 'lucide-react';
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
    <div className="h-screen flex flex-col overflow-hidden bg-canvas text-ink">
      {/* Top Modern Header */}
      <header className="h-12 shrink-0 border-b border-hairline bg-surface px-4 flex items-center justify-between gap-4">
        <div className="flex items-center gap-6 h-full">
          <div className="flex items-center gap-2.5">
            <div className="w-7 h-7 rounded-lg bg-brand flex items-center justify-center">
              <TrendingUp className="w-4 h-4 text-white" />
            </div>
            <div className="flex items-baseline gap-2">
              <h1 className="text-sm font-semibold tracking-tight text-ink">GiveMiMoney</h1>
              <span className="hidden md:inline text-[11px] text-ink-muted">
                趋势选股与题材复盘终端
              </span>
            </div>
          </div>

          <nav className="flex items-center h-full gap-1" aria-label="主工作区导航">
            <button
              type="button"
              onClick={() => setActiveTab('screener')}
              className={`h-full inline-flex items-center gap-1.5 px-3 text-xs transition-colors border-b-2 cursor-pointer ${
                activeTab === 'screener'
                  ? 'border-brand text-brand font-semibold'
                  : 'border-transparent text-ink-secondary hover:text-ink font-medium'
              }`}
            >
              <Radar className="w-3.5 h-3.5" />
              趋势选股看板
            </button>
            <button
              type="button"
              onClick={() => setActiveTab('themes')}
              className={`h-full inline-flex items-center gap-1.5 px-3 text-xs transition-colors border-b-2 cursor-pointer ${
                activeTab === 'themes'
                  ? 'border-brand text-brand font-semibold'
                  : 'border-transparent text-ink-secondary hover:text-ink font-medium'
              }`}
            >
              <Layers className="w-3.5 h-3.5" />
              细分领域复盘
            </button>
          </nav>
        </div>

        {/* Global Quote Convention Toggle */}
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setColorScheme((prev) => (prev === 'cn' ? 'us' : 'cn'))}
            title="切换涨跌配色习惯（红涨绿跌 / 绿涨红跌）"
            className="inline-flex items-center gap-2 h-8 px-3 rounded-lg border border-control bg-surface hover:bg-row-hover text-xs font-medium text-ink-secondary hover:text-ink transition-colors cursor-pointer"
          >
            <span className="inline-flex items-center gap-1" aria-hidden="true">
              <span
                className={`w-1.5 h-1.5 rounded-full ${
                  colorScheme === 'cn' ? 'bg-crimson' : 'bg-emerald'
                }`}
              />
              <span
                className={`w-1.5 h-1.5 rounded-full ${
                  colorScheme === 'cn' ? 'bg-emerald' : 'bg-crimson'
                }`}
              />
            </span>
            <span>{colorScheme === 'cn' ? '红涨绿跌' : '绿涨红跌'}</span>
          </button>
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
            <div className="max-w-[1480px] mx-auto p-4 space-y-3.5">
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
                <div className="rounded-xl bg-crimson-bg px-4 py-3 text-xs text-crimson shadow-card flex items-center justify-between">
                  <span>{errorBanner}</span>
                  <button
                    type="button"
                    onClick={() => setErrorBanner(null)}
                    className="text-crimson hover:underline ml-4 font-medium cursor-pointer"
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
                <div className="space-y-3.5">
                  <div className="flex flex-wrap items-center justify-between gap-2 px-0.5">
                    <div className="flex items-center gap-2">
                      <BarChart3 className="w-4 h-4 text-ink-secondary" />
                      <h2 className="text-sm font-semibold text-ink tabular-nums">
                        运行记录 #{runDetail.id} ·{' '}
                        {runDetail.market === 'ashare' ? 'A 股' : '美股'}{' '}
                        {runDetail.strategy === 'stage2' ? 'Stage 2 趋势模板' : 'Livermore 放量波段'}
                      </h2>
                    </div>
                    <span className="text-xs text-ink-muted">
                      点击表格任意行查看交互式 K 线与 MA5~MA200 均线，或勾选加入细分主题
                    </span>
                  </div>

                  <FunnelAndCharts run={runDetail} />

                  <ResultsTable
                    run={runDetail}
                    colorScheme={colorScheme}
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
                <div className="rounded-xl bg-surface shadow-card py-20 text-center space-y-2.5">
                  <Radar className="w-7 h-7 text-brand mx-auto" />
                  <div className="text-sm font-semibold text-ink">
                    尚未选定运行记录
                  </div>
                  <p className="text-xs text-ink-secondary max-w-md mx-auto leading-relaxed">
                    在上方选择 A 股或美股市场及策略参数，点击「开始在线选股」，系统将拉取最新行情并生成筛选漏斗与多均线 K 线看板。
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
