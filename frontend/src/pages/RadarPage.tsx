import { Download, ExternalLink, Search } from 'lucide-react';
import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { buildQueryUrl } from '../api/client';
import { WorkbenchLayout } from '../components/layout/WorkbenchLayout';
import {
  EmptyState,
  ErrorState,
  StatusBadge,
  TableSkeleton,
} from '../components/ui/AsyncState';
import { getSeverityVariant } from '../components/ui/statusVariants';
import { useRadarEvents } from '../hooks/usePharmQueries';
import type { RdEventSummary } from '../types/api';

export function RadarPage() {
  const [rawSearch, setRawSearch] = useState('');
  const [debouncedQ, setDebouncedQ] = useState('');
  const [isComposing, setIsComposing] = useState(false);
  const [eventType, setEventType] = useState('');
  const [severity, setSeverity] = useState('');
  const [evidenceTier, setEvidenceTier] = useState('');
  const [riskOnly, setRiskOnly] = useState(false);
  const [aiPharmaOnly, setAiPharmaOnly] = useState(false);
  const [selectedId, setSelectedId] = useState<number | null>(null);

  useEffect(() => {
    if (isComposing) return;
    const timer = window.setTimeout(() => setDebouncedQ(rawSearch.trim()), 240);
    return () => window.clearTimeout(timer);
  }, [rawSearch, isComposing]);

  const eventsQuery = useRadarEvents({
    eventType: eventType || undefined,
    severity: severity || undefined,
    evidenceTier: evidenceTier || undefined,
    riskOnly,
    aiPharmaOnly,
    q: debouncedQ || undefined,
    limit: 50,
  });

  const items = eventsQuery.data?.items ?? [];
  const selectedEvent: RdEventSummary | null =
    items.find((ev) => ev.id === selectedId) ?? items[0] ?? null;

  const exportUrl = buildQueryUrl('/api/v1/exports/events', {
    format: 'xlsx',
    event_type: riskOnly ? undefined : eventType || undefined,
    severity: severity || undefined,
    evidence_tier: evidenceTier || undefined,
    risk_only: riskOnly ? true : undefined,
    ai_pharma_only: aiPharmaOnly ? true : undefined,
  });

  return (
    <WorkbenchLayout
      title="重大突破与失败预警雷达"
      subtitle="覆盖监管获批、期中数据读出、临床暂停与管线终止信号"
      actions={
        <a
          href={exportUrl}
          download
          className="inline-flex items-center gap-1.5 bg-panel-white text-slate-ink px-3 py-1.5 rounded border border-hairline-border text-[13px] font-medium hover:bg-neutral-95 transition-colors duration-150 ease-out"
        >
          <Download className="w-4 h-4 text-slate-muted" strokeWidth={1.5} />
          <span>导出事件表</span>
        </a>
      }
    >
      {/* Filter Bar */}
      <div className="bg-panel-white border-b border-hairline-border px-4 lg:px-6 py-3 flex flex-wrap items-center gap-3">
        <div className="relative min-w-[200px] flex-1 max-w-xs">
          <Search className="w-4 h-4 text-slate-muted absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" strokeWidth={1.5} />
          <input
            id="radar-search"
            name="radar_search"
            type="search"
            aria-label="搜索事件标题或中文摘要"
            value={rawSearch}
            onChange={(e) => setRawSearch(e.target.value)}
            onCompositionStart={() => setIsComposing(true)}
            onCompositionEnd={(e) => {
              setIsComposing(false);
              setDebouncedQ(e.currentTarget.value.trim());
            }}
            placeholder="搜索事件标题或中文摘要..."
            className="w-full pl-9 pr-3 py-1.5 rounded border border-hairline-border bg-lab-canvas text-[13px] text-slate-ink placeholder:text-slate-muted focus:border-deep-teal focus:outline-none"
          />
        </div>

        <div className="inline-flex items-center rounded border border-hairline-border bg-lab-canvas p-0.5" role="group" aria-label="信号极性筛选">
          <button
            type="button"
            onClick={() => setRiskOnly(false)}
            className={`px-2.5 py-1 rounded-sm text-[12px] font-medium ${
              !riskOnly ? 'bg-panel-white text-slate-ink border border-hairline-border' : 'text-slate-muted'
            }`}
          >
            全部信号
          </button>
          <button
            type="button"
            onClick={() => setRiskOnly(true)}
            className={`px-2.5 py-1 rounded-sm text-[12px] font-medium ${
              riskOnly ? 'bg-error-95 text-error-30 border border-error-90' : 'text-slate-muted'
            }`}
          >
            仅风险与终止
          </button>
        </div>

        <select
          id="radar-event-type"
          name="event_type"
          aria-label="事件类型筛选"
          value={eventType}
          disabled={riskOnly}
          onChange={(e) => setEventType(e.target.value)}
          className="rounded border border-hairline-border bg-lab-canvas py-1.5 pl-3 pr-8 text-[13px] text-slate-ink disabled:opacity-50 focus:border-deep-teal focus:outline-none"
        >
          <option value="">全部事件类型</option>
          <option value="APPROVAL">监管获批 (APPROVAL)</option>
          <option value="PHASE_ADVANCE">阶段跃升 (PHASE_ADVANCE)</option>
          <option value="RESULT_READOUT">临床读出 (RESULT_READOUT)</option>
          <option value="SAFETY_HOLD">安全性搁置 (SAFETY_HOLD)</option>
          <option value="TRIAL_TERMINATED">试验终止 (TRIAL_TERMINATED)</option>
          <option value="BD_DEAL">BD 交易 (BD_DEAL)</option>
          <option value="DISCOVERY">早期发现 (DISCOVERY)</option>
        </select>

        <div className="inline-flex items-center rounded border border-hairline-border bg-lab-canvas p-0.5" role="group" aria-label="重要度筛选">
          {[
            { value: '', label: '全部重要度' },
            { value: 'P0', label: 'P0' },
            { value: 'P1', label: 'P1' },
            { value: 'P2', label: 'P2' },
          ].map((opt) => (
            <button
              key={opt.label}
              type="button"
              onClick={() => setSeverity(opt.value)}
              className={`px-2.5 py-1 rounded-sm text-[12px] font-medium transition-colors duration-150 ease-out ${
                severity === opt.value
                  ? 'bg-deep-teal text-on-deep-teal'
                  : 'text-slate-muted hover:text-slate-ink'
              }`}
            >
              {opt.label}
            </button>
          ))}
        </div>

        <select
          id="radar-evidence-tier"
          name="evidence_tier"
          aria-label="证据等级筛选"
          value={evidenceTier}
          onChange={(e) => setEvidenceTier(e.target.value)}
          className="rounded border border-hairline-border bg-lab-canvas py-1.5 pl-3 pr-8 text-[13px] text-slate-ink focus:border-deep-teal focus:outline-none"
        >
          <option value="">全部证据等级</option>
          <option value="L1">L1 官方监管</option>
          <option value="L2">L2 临床注册 / 顶刊</option>
          <option value="L3">L3 企业披露</option>
          <option value="L4">L4 会议 / 媒体快讯</option>
        </select>

        <button
          type="button"
          aria-pressed={aiPharmaOnly}
          onClick={() => setAiPharmaOnly((prev) => !prev)}
          className={`px-3 py-1.5 rounded border text-[12px] font-medium transition-colors duration-150 ease-out ${
            aiPharmaOnly
              ? 'bg-deep-teal text-on-deep-teal border-deep-teal'
              : 'bg-lab-canvas text-slate-ink border-hairline-border hover:border-deep-teal'
          }`}
        >
          AI 制药
        </button>

        <span className="text-[12px] text-slate-muted tabular-nums ml-auto">
          共 {eventsQuery.data?.total ?? 0} 条信号
        </span>
      </div>

      {/* Split Workspace */}
      <div className="flex-1 flex flex-col xl:flex-row min-h-0">
        <main className="flex-1 min-w-0 p-4 lg:p-6 flex flex-col gap-3">
          {eventsQuery.isLoading ? (
            <div className="bg-panel-white border border-hairline-border rounded-lg">
              <TableSkeleton rows={6} cols={3} />
            </div>
          ) : eventsQuery.isError ? (
            <div className="bg-panel-white border border-hairline-border rounded-lg">
              <ErrorState message={eventsQuery.error.message} onRetry={() => void eventsQuery.refetch()} />
            </div>
          ) : items.length === 0 ? (
            <div className="bg-panel-white border border-hairline-border rounded-lg">
              <EmptyState title="未检索到匹配预警事件" />
            </div>
          ) : (
            items.map((ev) => {
              const active = selectedEvent?.id === ev.id;
              return (
                <article
                  key={ev.id}
                  onClick={() => setSelectedId(ev.id)}
                  className={`p-4 rounded-lg border cursor-pointer flex flex-col gap-1.5 transition-colors duration-150 ease-out ${
                    active
                      ? 'bg-light-primary-container border-primary-90'
                      : 'bg-panel-white border-hairline-border hover:border-deep-teal'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <StatusBadge label={`${ev.event_type} · ${ev.severity}`} variant={getSeverityVariant(ev.severity)} />
                      <StatusBadge label={ev.evidence_tier} variant="neutral" />
                      {ev.is_ai_pharma ? <StatusBadge label="AI 制药" variant="teal" /> : null}
                      {ev.ai_tags.includes('ai_bd_deal') ? <StatusBadge label="AI BD" variant="info" /> : null}
                    </div>
                    <span className="font-mono text-[12px] text-slate-muted tabular-nums">
                      {ev.event_date ?? ev.updated_at.slice(0, 10)}
                    </span>
                  </div>
                  <h2 className="text-[15px] font-semibold text-slate-ink">{ev.zh_title || ev.title}</h2>
                  {ev.zh_summary ? (
                    <p className="text-[13px] text-slate-muted line-clamp-2">{ev.zh_summary}</p>
                  ) : null}
                </article>
              );
            })
          )}
        </main>

        {/* Right Event Detail & Provenance Inspector */}
        <aside className="w-full xl:w-[390px] shrink-0 bg-panel-white border-t xl:border-t-0 xl:border-l border-hairline-border p-5 flex flex-col gap-4">
          {selectedEvent ? (
            <>
              <header className="border-b border-hairline-border pb-4 flex flex-col gap-2">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <StatusBadge
                      label={`${selectedEvent.event_type} · ${selectedEvent.severity}`}
                      variant={getSeverityVariant(selectedEvent.severity)}
                    />
                    {selectedEvent.is_ai_pharma ? <StatusBadge label="AI 制药" variant="teal" /> : null}
                    {selectedEvent.ai_tags.includes('ai_bd_deal') ? <StatusBadge label="AI BD" variant="info" /> : null}
                  </div>
                  <span className="font-mono text-[12px] text-slate-muted tabular-nums">
                    {selectedEvent.event_date ?? selectedEvent.updated_at.slice(0, 10)}
                  </span>
                </div>
                <h2 className="text-[16px] leading-[24px] font-semibold text-slate-ink">
                  {selectedEvent.zh_title || selectedEvent.title}
                </h2>
                <p className="text-[12px] text-slate-muted">{selectedEvent.title}</p>
              </header>

              <div className="flex flex-col gap-2">
                <span className="text-[13px] font-semibold text-deep-teal">结构化研判摘要</span>
                <p className="text-[13px] text-slate-ink leading-relaxed p-3 rounded bg-lab-canvas border border-hairline-border">
                  {selectedEvent.zh_summary || '暂无中文结构化摘要，请查阅原始出处链接。'}
                </p>
              </div>

              <div className="flex flex-wrap items-center gap-3 pt-2 border-t border-hairline-border">
                {selectedEvent.drug_id ? (
                  <Link
                    to={`/drugs/${selectedEvent.drug_id}`}
                    className="text-[13px] font-medium text-deep-teal hover:underline"
                  >
                    查看关联药物档案 ↗
                  </Link>
                ) : null}
                {selectedEvent.source_url ? (
                  <a
                    href={selectedEvent.source_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1 text-[13px] font-medium text-slate-ink hover:text-deep-teal hover:underline"
                  >
                    <span>原始出处</span>
                    <ExternalLink className="w-3.5 h-3.5" strokeWidth={1.5} />
                  </a>
                ) : null}
              </div>
            </>
          ) : (
            <EmptyState title="未选中预警事件" description="点击左侧事件卡片即可查看研判要点与出处溯源。" />
          )}
        </aside>
      </div>
    </WorkbenchLayout>
  );
}
