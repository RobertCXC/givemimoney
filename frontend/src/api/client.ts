import type {
  AShareRunParams,
  KlineResponse,
  LongbridgeStatus,
  LongbridgeSyncResponse,
  MarketType,
  RunDetail,
  RunSummary,
  TaskStatus,
  USRunParams,
} from '../types/screener';

async function apiFetch<T>(url: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(url, {
    headers: {
      'Content-Type': 'application/json',
      ...(init?.headers || {}),
    },
    ...init,
  });

  if (!resp.ok) {
    let detail = `HTTP ${resp.status}`;
    try {
      const body = await resp.json();
      if (body?.detail) {
        detail = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail);
      }
    } catch {
      // ignore non-json error body
    }
    throw new Error(detail);
  }
  return resp.json() as Promise<T>;
}

export const api = {
  getActiveTask: () => apiFetch<TaskStatus | null>('/api/tasks/active'),

  startRun: (
    market: MarketType,
    ashareParams?: AShareRunParams,
    usParams?: USRunParams,
  ) =>
    apiFetch<TaskStatus>('/api/runs', {
      method: 'POST',
      body: JSON.stringify({
        market,
        ashare_params: market === 'ashare' ? ashareParams : undefined,
        us_params: market === 'us' ? usParams : undefined,
      }),
    }),

  cancelTask: (taskId: string) =>
    apiFetch<TaskStatus>(`/api/tasks/${taskId}/cancel`, { method: 'POST' }),

  listRuns: (limit = 50, market?: MarketType) => {
    const qs = new URLSearchParams({ limit: String(limit) });
    if (market) qs.set('market', market);
    return apiFetch<RunSummary[]>(`/api/runs?${qs.toString()}`);
  },

  getRunDetail: (runId: number) => apiFetch<RunDetail>(`/api/runs/${runId}`),

  deleteRun: (runId: number) =>
    apiFetch<{ deleted: boolean }>(`/api/runs/${runId}`, { method: 'DELETE' }),

  getExportUrl: (runId: number, format: 'csv' | 'codes') =>
    `/api/runs/${runId}/export?format=${format}`,

  getKline: (market: MarketType, symbol: string) =>
    apiFetch<KlineResponse>(`/api/kline/${market}/${encodeURIComponent(symbol)}`),

  getLongbridgeStatus: () => apiFetch<LongbridgeStatus>('/api/longbridge/status'),

  syncLongbridge: (payload: {
    run_id: number;
    group_name: string;
    top_n: number;
    dry_run: boolean;
  }) =>
    apiFetch<LongbridgeSyncResponse>('/api/longbridge/sync', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  subscribeTaskEvents: (
    taskId: string,
    onUpdate: (status: TaskStatus) => void,
    onError?: () => void,
  ): (() => void) => {
    const es = new EventSource(`/api/tasks/${taskId}/events`);
    es.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data) as TaskStatus;
        onUpdate(data);
        if (data.status !== 'running') {
          es.close();
        }
      } catch {
        // ignore parse errors
      }
    };
    es.onerror = () => {
      es.close();
      onError?.();
    };
    return () => es.close();
  },
};
