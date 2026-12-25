/**
 * Browser-side live A-share quote fetcher using HTTPS <script> / JSONP
 * so it works directly on static GitHub Pages without CORS issues.
 *
 * Primary: Tencent Finance (`https://qt.gtimg.cn/q=sh600519,sz000001,...`)
 * Fallback: Eastmoney (`https://push2.eastmoney.com/api/qt/ulist.np/get`)
 */

export interface LiveQuote {
  code: string;
  price: number;
  changePct: number;
  amountYuan: number;
}

function chunkArray<T>(items: T[], size: number): T[][] {
  const out: T[][] = [];
  for (let i = 0; i < items.length; i += size) {
    out.push(items.slice(i, i + size));
  }
  return out;
}

function fetchTencentBatch(txSymbols: string[], timeoutMs = 8000): Promise<Record<string, LiveQuote>> {
  return new Promise((resolve, reject) => {
    const script = document.createElement('script');
    const url = `https://qt.gtimg.cn/q=${txSymbols.join(',')}&_=${Date.now()}`;
    let settled = false;

    const cleanup = () => {
      if (script.parentNode) {
        script.parentNode.removeChild(script);
      }
    };

    const timer = window.setTimeout(() => {
      if (settled) return;
      settled = true;
      cleanup();
      reject(new Error('腾讯实时行情请求超时'));
    }, timeoutMs);

    script.src = url;
    script.async = true;
    script.onload = () => {
      if (settled) return;
      settled = true;
      window.clearTimeout(timer);
      cleanup();

      const out: Record<string, LiveQuote> = {};
      const win = window as unknown as Record<string, unknown>;
      for (const sym of txSymbols) {
        const raw = win[`v_${sym}`];
        if (typeof raw !== 'string' || !raw) continue;
        const parts = raw.split('~');
        // Tencent qt format:
        // [2]=code, [3]=price, [32]=change_pct,
        // [35]="price/volume/amount_yuan", [37]=amount_wan (万元) across all boards
        if (parts.length < 38) continue;
        const code = (parts[2] || sym.slice(2)).trim();
        const price = Number.parseFloat(parts[3]);
        const changePct = Number.parseFloat(parts[32]);
        const exactAmtStr = (parts[35] || '').split('/')[2];
        const exactAmt = exactAmtStr ? Number.parseFloat(exactAmtStr) : Number.NaN;
        const amtWan = Number.parseFloat(parts[37]);
        const amountYuan = Number.isFinite(exactAmt) && exactAmt >= 0
          ? exactAmt
          : Number.isFinite(amtWan)
            ? amtWan * 10000
            : 0;
        if (Number.isFinite(price) && price > 0) {
          out[code] = {
            code,
            price,
            changePct: Number.isFinite(changePct) ? changePct : 0,
            amountYuan,
          };
        }
        try {
          delete win[`v_${sym}`];
        } catch {
          win[`v_${sym}`] = undefined;
        }
      }
      resolve(out);
    };

    script.onerror = () => {
      if (settled) return;
      settled = true;
      window.clearTimeout(timer);
      cleanup();
      reject(new Error('腾讯实时行情脚本加载失败'));
    };

    document.head.appendChild(script);
  });
}

function fetchEastmoneyBatch(
  items: Array<{ code: string; tx_symbol: string }>,
  timeoutMs = 8000,
): Promise<Record<string, LiveQuote>> {
  return new Promise((resolve, reject) => {
    const cbName = `__emQuoteCb_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
    const secids = items
      .map((it) => `${it.tx_symbol.startsWith('sh') ? '1' : '0'}.${it.code}`)
      .join(',');
    const url =
      `https://push2.eastmoney.com/api/qt/ulist.np/get` +
      `?fltt=2&fields=f12,f2,f3,f6&secids=${encodeURIComponent(secids)}&cb=${cbName}`;

    const script = document.createElement('script');
    let settled = false;
    const win = window as unknown as Record<string, unknown>;

    const cleanup = () => {
      try {
        delete win[cbName];
      } catch {
        win[cbName] = undefined;
      }
      if (script.parentNode) {
        script.parentNode.removeChild(script);
      }
    };

    const timer = window.setTimeout(() => {
      if (settled) return;
      settled = true;
      cleanup();
      reject(new Error('东方财富实时行情请求超时'));
    }, timeoutMs);

    win[cbName] = (payload: unknown) => {
      if (settled) return;
      settled = true;
      window.clearTimeout(timer);
      cleanup();

      const out: Record<string, LiveQuote> = {};
      const diff = (payload as { data?: { diff?: Array<Record<string, unknown>> } })?.data?.diff;
      if (Array.isArray(diff)) {
        for (const row of diff) {
          const code = String(row.f12 ?? '').trim();
          const price = Number(row.f2);
          const changePct = Number(row.f3);
          const amountYuan = Number(row.f6);
          if (code && Number.isFinite(price) && price > 0) {
            out[code] = {
              code,
              price,
              changePct: Number.isFinite(changePct) ? changePct : 0,
              amountYuan: Number.isFinite(amountYuan) ? amountYuan : 0,
            };
          }
        }
      }
      resolve(out);
    };

    script.src = url;
    script.async = true;
    script.onerror = () => {
      if (settled) return;
      settled = true;
      window.clearTimeout(timer);
      cleanup();
      reject(new Error('东方财富实时行情脚本加载失败'));
    };

    document.head.appendChild(script);
  });
}

export async function fetchLiveQuotes(
  items: Array<{ code: string; tx_symbol: string }>,
): Promise<{ quotes: Record<string, LiveQuote>; source: string }> {
  if (items.length === 0) {
    return { quotes: {}, source: 'none' };
  }

  const batches = chunkArray(items, 60);
  const quotes: Record<string, LiveQuote> = {};

  try {
    const results = await Promise.all(
      batches.map((batch) => fetchTencentBatch(batch.map((b) => b.tx_symbol))),
    );
    for (const part of results) {
      Object.assign(quotes, part);
    }
    if (Object.keys(quotes).length > 0) {
      return { quotes, source: '腾讯实时' };
    }
  } catch {
    // fallback to Eastmoney JSONP
  }

  const emResults = await Promise.all(batches.map((batch) => fetchEastmoneyBatch(batch)));
  for (const part of emResults) {
    Object.assign(quotes, part);
  }
  if (Object.keys(quotes).length === 0) {
    throw new Error('未能获取到实时行情，请检查网络或稍后重试。');
  }
  return { quotes, source: '东财实时' };
}
