import React, { useEffect, useState } from 'react';
import {
  AlertCircle,
  AlertTriangle,
  Check,
  CheckCircle2,
  ClipboardCopy,
  FileCode2,
  FileText,
  Loader2,
  Sparkles,
  Upload,
  X,
} from 'lucide-react';
import { api } from '../api/client';
import {
  CHARACTER_OPTIONS,
  RECOGNITION_OPTIONS,
  RELEVANCE_OPTIONS,
  type ThemeImportDuplicatePolicy,
  type ThemeImportFormat,
  type ThemeImportResponse,
  type ThemeMarketType,
} from '../types/screener';

interface ThemeImportModalProps {
  initialMarket: ThemeMarketType;
  onClose: () => void;
  onImported: (market: ThemeMarketType, targetThemeId: number | null) => void;
}

function buildJsonExample(market: ThemeMarketType): string {
  if (market === 'CN') {
    return JSON.stringify(
      {
        version: '1.0',
        market: 'CN',
        themes: [
          {
            name: '固态电池',
            description: '半固态/全固态电解质与设备核心链',
            stocks: [
              {
                symbol: '300750.SZ',
                name: '宁德时代',
                sub_theme: '硫化物电解质',
                relevance: '核心正宗',
                character: '趋势中军',
                recognition: '核心前排',
                core_logic: '硫化物全固态电池中试线推进领先',
              },
              {
                symbol: '688005.SH',
                name: '容百科技',
                sub_theme: '高镍正极',
                relevance: '产业链受益',
                character: '20cm弹性',
                recognition: '补涨小弟',
                core_logic: '高镍正极适配固态电解质体系',
              },
            ],
          },
        ],
      },
      null,
      2,
    );
  }
  return JSON.stringify(
    {
      version: '1.0',
      market: 'US',
      themes: [
        {
          name: '量子计算',
          description: 'Quantum computing hardware & annealing leaders',
          stocks: [
            {
              symbol: 'IONQ.US',
              name: 'IonQ',
              sub_theme: '离子阱路线',
              core_logic: '离子阱路线商业化领先，云端合作密集',
            },
            {
              symbol: 'RGTI.US',
              name: 'Rigetti Computing',
              sub_theme: '超导路线',
              core_logic: '超导量子比特平台，高弹性情绪标的',
            },
          ],
        },
      ],
    },
    null,
    2,
  );
}

function buildTextExample(market: ThemeMarketType): string {
  if (market === 'CN') {
    return [
      '【固态电池】半固态/全固态电解质与设备核心链',
      '> 硫化物电解质',
      '300750.SZ | 宁德时代 | 核心正宗 | 趋势中军 | 核心前排 | 硫化物全固态电池中试线推进领先',
      '> 高镍正极',
      '688005.SH | 容百科技 | 产业链受益 | 20cm弹性 | 补涨小弟 | 高镍正极适配固态电解质体系',
    ].join('\n');
  }
  return [
    '【量子计算】Quantum computing hardware & annealing leaders',
    '> 离子阱路线',
    'IONQ.US | IonQ | 离子阱路线商业化领先，云端合作密集',
    '> 超导路线',
    'RGTI.US | Rigetti Computing | 超导量子比特平台，高弹性情绪标的',
  ].join('\n');
}

function buildAiPrompt(market: ThemeMarketType, specFormat: 'json' | 'text'): string {
  if (specFormat === 'json') {
    const example = buildJsonExample(market);
    if (market === 'CN') {
      return `请把我上面提到的 A 股题材和个股，严格整理成下面这个 JSON 格式（不要多余解释，只输出一个 json 代码块）：

规则：
- version 固定 "1.0"，market 固定 "CN"
- symbol 尽量带 .SH 或 .SZ（如 600519.SH、300750.SZ）
- sub_theme（细分方向，可选）：如果这个题材本身有明确的细分环节/分支，就填 sub_theme 按细分分类；没有细分就留空字符串 "" 或不填，不要硬凑、不要勉强分类
- relevance 只能选：${RELEVANCE_OPTIONS.join(' / ')}（不确定填 null）
- character 只能选：${CHARACTER_OPTIONS.join(' / ')}（不确定填 null）
- recognition 只能选：${RECOGNITION_OPTIONS.join(' / ')}（不确定填 null）
- core_logic：一句话实锤逻辑，不超过200字

示例：
\`\`\`json
${example}
\`\`\``;
    }
    return `请把我上面提到的美股赛道和个股，严格整理成下面这个 JSON 格式（不要多余解释，只输出一个 json 代码块）：

规则：
- version 固定 "1.0"，market 固定 "US"
- symbol 用美股代码（如 NVDA.US、IONQ.US、BRK.B.US）
- sub_theme（细分方向，可选）：如果这个赛道本身有明确的细分环节/技术路线，就填 sub_theme 按细分分类；没有细分就留空字符串 "" 或不填，不要硬凑、不要勉强分类
- core_logic：一句话核心逻辑，不超过200字

示例：
\`\`\`json
${example}
\`\`\``;
  }

  const example = buildTextExample(market);
  if (market === 'CN') {
    return `请把我上面提到的 A 股题材和个股，严格按以下固定文本格式导出（不要多余解释）：

格式规则：
- 每个题材以 【题材名称】一句话说明 开头
- 细分方向（可选）：有明确细分环节时，可在对应股票上方加一行「> 细分方向名」；没有细分就不写这一行，不要硬凑、不要勉强分类
- 每只股票一行，用竖线 | 分隔：
  代码 | 名称 | 相关度 | 股性 | 辨识度 | 一句话实锤
- 相关度只能选：${RELEVANCE_OPTIONS.join(' / ')}（不确定可留空）
- 股性只能选：${CHARACTER_OPTIONS.join(' / ')}（不确定可留空）
- 辨识度只能选：${RECOGNITION_OPTIONS.join(' / ')}（不确定可留空）

示例：
${example}`;
  }
  return `请把我上面提到的美股赛道和个股，严格按以下固定文本格式导出（不要多余解释）：

格式规则：
- 每个赛道以 【赛道名称】一句话说明 开头
- 细分方向（可选）：有明确细分环节时，可在对应股票上方加一行「> 细分方向名」；没有细分就不写这一行，不要硬凑、不要勉强分类
- 每只股票一行，用竖线 | 分隔：
  代码 | 名称 | 一句话核心逻辑

示例：
${example}`;
}

export const ThemeImportModal: React.FC<ThemeImportModalProps> = ({
  initialMarket,
  onClose,
  onImported,
}) => {
  const [activeTab, setActiveTab] = useState<'import' | 'spec'>('import');
  const [market, setMarket] = useState<ThemeMarketType>(initialMarket);
  const [format, setFormat] = useState<ThemeImportFormat>('auto');
  const [specFormat, setSpecFormat] = useState<'json' | 'text'>('json');
  const [onDuplicate, setOnDuplicate] = useState<ThemeImportDuplicatePolicy>('skip');
  const [content, setContent] = useState('');

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [report, setReport] = useState<ThemeImportResponse | null>(null);
  const [committed, setCommitted] = useState(false);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [onClose]);

  const copyText = async (text: string, key: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedKey(key);
      setTimeout(() => {
        setCopiedKey((prev) => (prev === key ? null : prev));
      }, 1800);
    } catch {
      setError('复制到剪贴板失败，请手动选中复制');
    }
  };

  const runImport = async (dryRun: boolean) => {
    if (!content.trim()) {
      setError('请先粘贴 AI 导出的 JSON 或固定格式文本');
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const res = await api.importThemes({
        content,
        market,
        format,
        on_duplicate: onDuplicate,
        dry_run: dryRun,
      });
      setReport(res);
      if (!dryRun) {
        setCommitted(true);
        onImported(market, res.last_theme_id);
      }
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : dryRun ? '预览校验失败' : '导入失败');
    } finally {
      setLoading(false);
    }
  };

  const canCommit =
    report !== null &&
    report.dry_run &&
    !committed &&
    (report.created_themes > 0 || report.added_stocks > 0 || report.updated_stocks > 0);

  return (
    <div
      className="fixed inset-0 z-50 bg-zinc-900/30 flex items-center justify-center p-4"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="标准格式导入题材"
    >
      <div
        className="w-full max-w-3xl max-h-[88vh] rounded-xl bg-surface shadow-modal flex flex-col overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="px-5 py-3.5 border-b border-hairline flex items-center justify-between shrink-0">
          <div className="flex items-center gap-2.5">
            <Upload className="w-4 h-4 text-brand" />
            <h2 className="text-sm font-semibold text-ink">题材库标准格式与快速导入</h2>
            <span className="text-[11px] font-mono px-2 py-0.5 rounded-full bg-subtle text-ink-secondary">
              {market === 'CN' ? 'A股 CN' : '美股 US'}
            </span>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="关闭弹窗"
            className="p-1.5 rounded-lg text-ink-muted hover:text-ink hover:bg-subtle transition-colors cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Mode Tabs & Market Switcher */}
        <div className="px-5 py-2.5 border-b border-hairline bg-canvas flex flex-wrap items-center justify-between gap-2 shrink-0">
          <div className="inline-flex rounded-lg bg-subtle p-1">
            <button
              type="button"
              onClick={() => setActiveTab('import')}
              className={`inline-flex items-center gap-1.5 px-3 py-1 rounded-md text-xs transition-all cursor-pointer ${
                activeTab === 'import'
                  ? 'bg-surface text-ink font-semibold shadow-xs'
                  : 'text-ink-secondary hover:text-ink font-medium'
              }`}
            >
              <Upload className="w-3.5 h-3.5" />
              粘贴导入
            </button>
            <button
              type="button"
              onClick={() => setActiveTab('spec')}
              className={`inline-flex items-center gap-1.5 px-3 py-1 rounded-md text-xs transition-all cursor-pointer ${
                activeTab === 'spec'
                  ? 'bg-surface text-ink font-semibold shadow-xs'
                  : 'text-ink-secondary hover:text-ink font-medium'
              }`}
            >
              <Sparkles className="w-3.5 h-3.5" />
              AI 导出规范与提示词
            </button>
          </div>

          <div className="inline-flex items-center gap-1.5">
            <span className="text-[11px] text-ink-muted">目标市场：</span>
            <div className="inline-flex rounded-lg bg-subtle p-0.5">
              {(['CN', 'US'] as ThemeMarketType[]).map((m) => (
                <button
                  key={m}
                  type="button"
                  onClick={() => {
                    setMarket(m);
                    setReport(null);
                    setCommitted(false);
                    setError(null);
                  }}
                  className={`px-2.5 py-0.5 rounded-md text-[11px] transition-all cursor-pointer ${
                    market === m
                      ? 'bg-surface text-ink font-semibold shadow-xs'
                      : 'text-ink-secondary hover:text-ink'
                  }`}
                >
                  {m === 'CN' ? 'A 股' : '美股'}
                </button>
              ))}
            </div>
          </div>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto p-5 space-y-4">
          {activeTab === 'import' ? (
            <>
              {/* Options row */}
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <select
                    value={format}
                    onChange={(e) => {
                      setFormat(e.target.value as ThemeImportFormat);
                      setReport(null);
                      setCommitted(false);
                    }}
                    aria-label="输入格式"
                    className="h-8 rounded-lg bg-surface border border-control px-2.5 text-xs text-ink focus:border-brand focus:outline-none cursor-pointer"
                  >
                    <option value="auto">格式：自动识别</option>
                    <option value="json">格式：标准 JSON</option>
                    <option value="text">格式：固定文本</option>
                  </select>

                  <select
                    value={onDuplicate}
                    onChange={(e) => {
                      setOnDuplicate(e.target.value as ThemeImportDuplicatePolicy);
                      setReport(null);
                      setCommitted(false);
                    }}
                    aria-label="重复标的处理策略"
                    className="h-8 rounded-lg bg-surface border border-control px-2.5 text-xs text-ink focus:border-brand focus:outline-none cursor-pointer"
                  >
                    <option value="skip">重复标的：跳过保留原数据</option>
                    <option value="update">重复标的：更新标签与逻辑</option>
                  </select>
                </div>

                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => copyText(buildAiPrompt(market, 'json'), 'quick-prompt')}
                    className="inline-flex items-center gap-1 h-8 px-2.5 rounded-lg bg-surface hover:bg-row-hover border border-control text-[11px] font-medium text-ink-secondary hover:text-ink cursor-pointer"
                  >
                    {copiedKey === 'quick-prompt' ? (
                      <>
                        <Check className="w-3.5 h-3.5 text-emerald" />
                        已复制提示词
                      </>
                    ) : (
                      <>
                        <ClipboardCopy className="w-3.5 h-3.5" />
                        复制 AI 提示词
                      </>
                    )}
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setContent(
                        format === 'text' ? buildTextExample(market) : buildJsonExample(market),
                      );
                      setReport(null);
                      setCommitted(false);
                      setError(null);
                    }}
                    className="h-8 px-2.5 rounded-lg bg-subtle hover:bg-hairline text-[11px] font-medium text-ink-secondary hover:text-ink cursor-pointer"
                  >
                    填入示例
                  </button>
                </div>
              </div>

              {/* Paste box */}
              <textarea
                value={content}
                onChange={(e) => {
                  setContent(e.target.value);
                  setReport(null);
                  setCommitted(false);
                  if (error) setError(null);
                }}
                rows={9}
                spellCheck={false}
                placeholder={
                  market === 'CN'
                    ? '直接粘贴 AI 导出的 JSON（支持带 ```json 代码块）或固定格式文本：\n\n【固态电池】简要说明\n300750.SZ | 宁德时代 | 核心正宗 | 趋势中军 | 核心前排 | 一句话实锤'
                    : '直接粘贴 AI 导出的 JSON（支持带 ```json 代码块）或固定格式文本：\n\n【量子计算】简要说明\nIONQ.US | IonQ | 一句话核心逻辑'
                }
                className="w-full rounded-lg bg-canvas border border-control p-3 text-xs font-mono text-ink placeholder:text-ink-muted placeholder:font-sans focus:bg-surface focus:border-brand focus:outline-none resize-y leading-relaxed"
              />

              {/* Error banner */}
              {error && (
                <div className="rounded-lg bg-crimson-bg p-3 text-xs text-crimson flex items-start gap-2">
                  <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
                  <span>{error}</span>
                </div>
              )}

              {/* Preview / Result report */}
              {report && (
                <div className="rounded-xl border border-hairline bg-canvas p-3.5 space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2 text-xs font-semibold text-ink">
                      {committed ? (
                        <CheckCircle2 className="w-4 h-4 text-emerald shrink-0" />
                      ) : (
                        <FileCode2 className="w-4 h-4 text-brand shrink-0" />
                      )}
                      <span>
                        {committed ? '导入完成' : '校验预览'}（已识别为{' '}
                        {report.detected_format === 'json' ? 'JSON' : '固定文本'}）
                      </span>
                    </div>

                    <div className="flex flex-wrap items-center gap-1.5 text-[11px] font-mono tabular-nums">
                      {report.created_themes > 0 && (
                        <span className="px-2 py-0.5 rounded-full bg-emerald-bg text-emerald">
                          新建题材 {report.created_themes}
                        </span>
                      )}
                      {report.merged_themes > 0 && (
                        <span className="px-2 py-0.5 rounded-full bg-subtle text-ink-secondary">
                          合并题材 {report.merged_themes}
                        </span>
                      )}
                      <span className="px-2 py-0.5 rounded-full bg-emerald-bg text-emerald">
                        新增标的 {report.added_stocks}
                      </span>
                      {report.updated_stocks > 0 && (
                        <span className="px-2 py-0.5 rounded-full bg-ochre-bg text-ochre">
                          更新 {report.updated_stocks}
                        </span>
                      )}
                      {report.skipped_stocks > 0 && (
                        <span className="px-2 py-0.5 rounded-full bg-subtle text-ink-secondary">
                          跳过 {report.skipped_stocks}
                        </span>
                      )}
                      {report.error_count > 0 && (
                        <span className="px-2 py-0.5 rounded-full bg-crimson-bg text-crimson">
                          异常 {report.error_count}
                        </span>
                      )}
                    </div>
                  </div>

                  {report.warnings.length > 0 && (
                    <div className="rounded-lg bg-ochre-bg px-3 py-2 text-[11px] text-ochre space-y-0.5">
                      {report.warnings.map((w, i) => (
                        <div key={i} className="flex items-start gap-1.5">
                          <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-0.5" />
                          <span>{w}</span>
                        </div>
                      ))}
                    </div>
                  )}

                  <div className="space-y-2 max-h-60 overflow-y-auto pr-1">
                    {report.themes.map((t) => (
                      <div
                        key={t.name}
                        className="rounded-lg bg-surface border border-hairline p-3 space-y-2"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex items-center gap-2">
                            <span
                              className={`text-[10px] px-2 py-0.5 rounded-full font-semibold ${
                                t.action === 'create'
                                  ? 'bg-emerald-bg text-emerald'
                                  : 'bg-subtle text-ink-secondary'
                              }`}
                            >
                              {t.action === 'create' ? '新建题材' : '合并已有'}
                            </span>
                            <span className="text-xs font-semibold text-ink">{t.name}</span>
                            {t.description && (
                              <span className="text-[11px] text-ink-muted truncate max-w-[240px]">
                                {t.description}
                              </span>
                            )}
                          </div>
                          <span className="text-[11px] font-mono tabular-nums text-ink-muted">
                            +{t.added_count} / 更新{t.updated_count} / 跳过{t.skipped_count}
                            {t.error_count > 0 ? ` / 异常${t.error_count}` : ''}
                          </span>
                        </div>

                        {t.stocks.length > 0 && (
                          <div className="flex flex-wrap gap-1.5">
                            {t.stocks.map((s) => (
                              <span
                                key={s.symbol}
                                title={s.core_logic || undefined}
                                className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[11px] font-mono border ${
                                  s.status === 'add'
                                    ? 'bg-emerald-bg/70 border-emerald-border text-ink'
                                    : s.status === 'update'
                                      ? 'bg-ochre-bg/70 border-ochre-border text-ink'
                                      : 'bg-subtle border-hairline text-ink-muted line-through'
                                }`}
                              >
                                {s.symbol}
                                <span className="font-sans text-[10px] text-ink-secondary">
                                  {s.name !== s.symbol ? s.name : ''}
                                </span>
                                {s.sub_theme && (
                                  <span className="font-sans text-[10px] px-1 py-0.2 rounded bg-subtle text-ink-muted">
                                    {s.sub_theme}
                                  </span>
                                )}
                              </span>
                            ))}
                          </div>
                        )}

                        {t.warnings.length > 0 && (
                          <div className="text-[11px] text-ochre space-y-0.5">
                            {t.warnings.map((w, i) => (
                              <div key={i}>• {w}</div>
                            ))}
                          </div>
                        )}

                        {t.errors.length > 0 && (
                          <div className="text-[11px] text-crimson space-y-0.5">
                            {t.errors.map((err, i) => (
                              <div key={i}>
                                • {err.symbol || '(空代码)'}：{err.reason}
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </>
          ) : (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="inline-flex rounded-lg bg-subtle p-1">
                  <button
                    type="button"
                    onClick={() => setSpecFormat('json')}
                    className={`inline-flex items-center gap-1.5 px-3 py-1 rounded-md text-xs cursor-pointer ${
                      specFormat === 'json'
                        ? 'bg-surface text-ink font-semibold shadow-xs'
                        : 'text-ink-secondary hover:text-ink'
                    }`}
                  >
                    <FileCode2 className="w-3.5 h-3.5" />
                    JSON 规范（推荐）
                  </button>
                  <button
                    type="button"
                    onClick={() => setSpecFormat('text')}
                    className={`inline-flex items-center gap-1.5 px-3 py-1 rounded-md text-xs cursor-pointer ${
                      specFormat === 'text'
                        ? 'bg-surface text-ink font-semibold shadow-xs'
                        : 'text-ink-secondary hover:text-ink'
                    }`}
                  >
                    <FileText className="w-3.5 h-3.5" />
                    固定文本规范
                  </button>
                </div>

                <button
                  type="button"
                  onClick={() => copyText(buildAiPrompt(market, specFormat), 'spec-prompt')}
                  className="inline-flex items-center gap-1.5 h-8 px-3.5 rounded-lg bg-brand hover:bg-brand-hover text-white text-xs font-semibold cursor-pointer"
                >
                  {copiedKey === 'spec-prompt' ? (
                    <>
                      <Check className="w-3.5 h-3.5" />
                      已复制 AI 提示词
                    </>
                  ) : (
                    <>
                      <ClipboardCopy className="w-3.5 h-3.5" />
                      一键复制 AI 提示词
                    </>
                  )}
                </button>
              </div>

              <div className="rounded-lg bg-canvas p-3.5 text-xs text-ink-secondary space-y-1.5 leading-relaxed">
                <div className="font-semibold text-ink">使用方式（3 步）：</div>
                <div>1. 点击「一键复制 AI 提示词」，发给你正在对话的任意 AI，并把你聊出来的题材内容附在最后。</div>
                <div>2. AI 会严格按平台格式吐出一段 JSON 或固定文本。</div>
                <div>3. 回到「粘贴导入」页签直接粘贴（带不带 ``` 代码块都可以），先预览校验再确认入库。</div>
              </div>

              {market === 'CN' && (
                <div className="rounded-lg border border-hairline p-3 text-[11px] text-ink-secondary space-y-1">
                  <div className="font-semibold text-ink">A 股基因标签标准枚举（不匹配时自动留空不报错）：</div>
                  <div>相关度：{RELEVANCE_OPTIONS.join(' / ')}</div>
                  <div>股性：{CHARACTER_OPTIONS.join(' / ')}</div>
                  <div>辨识度：{RECOGNITION_OPTIONS.join(' / ')}</div>
                </div>
              )}

              <div className="space-y-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-xs font-semibold text-ink">
                    完整 AI 提示词（可直接复制发给任意 AI）
                  </span>
                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      onClick={() => copyText(buildAiPrompt('CN', specFormat), 'prompt-cn')}
                      className={`inline-flex items-center gap-1 h-7 px-2.5 rounded-lg text-[11px] font-medium border cursor-pointer ${
                        market === 'CN'
                          ? 'bg-brand text-white border-brand hover:bg-brand-hover'
                          : 'bg-surface text-ink-secondary border-control hover:text-ink hover:bg-row-hover'
                      }`}
                    >
                      {copiedKey === 'prompt-cn' ? (
                        <>
                          <Check className="w-3 h-3" />
                          已复制 A 股
                        </>
                      ) : (
                        <>
                          <ClipboardCopy className="w-3 h-3" />
                          复制 A 股提示词
                        </>
                      )}
                    </button>
                    <button
                      type="button"
                      onClick={() => copyText(buildAiPrompt('US', specFormat), 'prompt-us')}
                      className={`inline-flex items-center gap-1 h-7 px-2.5 rounded-lg text-[11px] font-medium border cursor-pointer ${
                        market === 'US'
                          ? 'bg-brand text-white border-brand hover:bg-brand-hover'
                          : 'bg-surface text-ink-secondary border-control hover:text-ink hover:bg-row-hover'
                      }`}
                    >
                      {copiedKey === 'prompt-us' ? (
                        <>
                          <Check className="w-3 h-3" />
                          已复制美股
                        </>
                      ) : (
                        <>
                          <ClipboardCopy className="w-3 h-3" />
                          复制美股提示词
                        </>
                      )}
                    </button>
                  </div>
                </div>
                <pre className="rounded-lg bg-canvas border border-hairline p-3 text-[11px] font-mono text-ink overflow-x-auto max-h-60 overflow-y-auto whitespace-pre-wrap leading-relaxed">
                  {buildAiPrompt(market, specFormat)}
                </pre>
              </div>

              <div className="space-y-1.5">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-medium text-ink-secondary">
                    纯示例内容（{market === 'CN' ? 'A 股' : '美股'} · {specFormat === 'json' ? 'JSON' : '固定文本'}）
                  </span>
                  <button
                    type="button"
                    onClick={() =>
                      copyText(
                        specFormat === 'json' ? buildJsonExample(market) : buildTextExample(market),
                        'example',
                      )
                    }
                    className="text-[11px] font-medium text-brand hover:underline cursor-pointer"
                  >
                    {copiedKey === 'example' ? '已复制示例' : '复制示例'}
                  </button>
                </div>
                <pre className="rounded-lg bg-canvas border border-hairline p-3 text-[11px] font-mono text-ink overflow-x-auto leading-relaxed">
                  {specFormat === 'json' ? buildJsonExample(market) : buildTextExample(market)}
                </pre>
              </div>
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="px-5 py-3.5 border-t border-hairline bg-surface flex items-center justify-end gap-2 shrink-0">
          <button
            type="button"
            onClick={onClose}
            className="h-8 px-3.5 rounded-lg text-xs font-medium text-ink-secondary hover:text-ink bg-surface hover:bg-row-hover border border-control cursor-pointer"
          >
            {committed ? '完成' : '取消'}
          </button>

          {activeTab === 'import' && !committed && (
            <>
              <button
                type="button"
                disabled={loading || !content.trim()}
                onClick={() => runImport(true)}
                className="inline-flex items-center gap-1.5 h-8 px-3.5 rounded-lg text-xs font-medium text-ink bg-subtle hover:bg-hairline disabled:opacity-40 cursor-pointer"
              >
                {loading && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                预览校验
              </button>
              <button
                type="button"
                disabled={loading || !canCommit}
                onClick={() => runImport(false)}
                className="inline-flex items-center gap-1.5 h-8 px-4 rounded-lg text-xs font-semibold bg-brand hover:bg-brand-hover text-white disabled:opacity-40 cursor-pointer"
              >
                {loading && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                确认导入
              </button>
            </>
          )}
        </div>
      </div>
    </div>
  );
};
