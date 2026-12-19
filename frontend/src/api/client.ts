import type {
  AShareRunParams,
  CharacterType,
  KlineResponse,
  LongbridgeStatus,
  LongbridgeSyncResponse,
  MarketType,
  RecognitionType,
  RelevanceType,
  RunDetail,
  RunSummary,
  StockLookupResponse,
  TaskStatus,
  Theme,
  ThemeImportDuplicatePolicy,
  ThemeImportFormat,
  ThemeImportResponse,
  ThemeMarketType,
  ThemePushLongbridgeResponse,
  ThemeStockBatchCreateResponse,
  ThemeStockBatchItem,
  ThemeStockItem,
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

  lookupStock: (symbol: string, market: ThemeMarketType) => {
    const qs = new URLSearchParams({ symbol, market });
    return apiFetch<StockLookupResponse>(`/api/stocks/lookup?${qs.toString()}`);
  },

  listThemes: (market?: ThemeMarketType, includeArchived = false) => {
    const qs = new URLSearchParams();
    if (market) qs.set('market', market);
    if (includeArchived) qs.set('include_archived', 'true');
    const query = qs.toString();
    return apiFetch<Theme[]>(`/api/themes${query ? `?${query}` : ''}`);
  },

  createTheme: (payload: { name: string; market: ThemeMarketType; description?: string }) =>
    apiFetch<Theme>('/api/themes', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  updateTheme: (
    themeId: number,
    payload: { name?: string; description?: string; is_archived?: boolean },
  ) =>
    apiFetch<Theme>(`/api/themes/${themeId}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),

  deleteTheme: (themeId: number) =>
    apiFetch<{ deleted: boolean }>(`/api/themes/${themeId}`, { method: 'DELETE' }),

  listThemeStocks: (
    themeId: number,
    filters?: {
      search?: string;
      relevance?: RelevanceType | '';
      character?: CharacterType | '';
      recognition?: RecognitionType | '';
    },
  ) => {
    const qs = new URLSearchParams();
    if (filters?.search?.trim()) qs.set('search', filters.search.trim());
    if (filters?.relevance) qs.set('relevance', filters.relevance);
    if (filters?.character) qs.set('character', filters.character);
    if (filters?.recognition) qs.set('recognition', filters.recognition);
    const query = qs.toString();
    return apiFetch<ThemeStockItem[]>(
      `/api/themes/${themeId}/stocks${query ? `?${query}` : ''}`,
    );
  },

  addThemeStock: (
    themeId: number,
    payload: {
      symbol: string;
      sub_theme?: string;
      relevance?: RelevanceType | null;
      character?: CharacterType | null;
      recognition?: RecognitionType | null;
      core_logic?: string;
    },
  ) =>
    apiFetch<ThemeStockItem>(`/api/themes/${themeId}/stocks`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  batchAddThemeStocks: (themeId: number, items: ThemeStockBatchItem[]) =>
    apiFetch<ThemeStockBatchCreateResponse>(`/api/themes/${themeId}/stocks/batch`, {
      method: 'POST',
      body: JSON.stringify({ items }),
    }),

  updateThemeStock: (
    themeId: number,
    linkId: number,
    payload: {
      sub_theme?: string;
      relevance?: RelevanceType | null;
      character?: CharacterType | null;
      recognition?: RecognitionType | null;
      core_logic?: string;
    },
  ) =>
    apiFetch<ThemeStockItem>(`/api/themes/${themeId}/stocks/${linkId}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),

  deleteThemeStock: (themeId: number, linkId: number) =>
    apiFetch<{ deleted: boolean }>(`/api/themes/${themeId}/stocks/${linkId}`, {
      method: 'DELETE',
    }),

  pushThemeToLongbridge: (themeId: number) =>
    apiFetch<ThemePushLongbridgeResponse>(`/api/themes/${themeId}/push-longbridge`, {
      method: 'POST',
    }),

  importThemes: (payload: {
    content: string;
    market: ThemeMarketType;
    format?: ThemeImportFormat;
    on_duplicate?: ThemeImportDuplicatePolicy;
    dry_run: boolean;
  }) =>
    apiFetch<ThemeImportResponse>('/api/themes/import', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
};
