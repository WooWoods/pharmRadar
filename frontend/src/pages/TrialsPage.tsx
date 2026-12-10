import { ChevronRight, Download, ExternalLink, Search } from 'lucide-react';
import { useEffect, useState } from 'react';
import { Link, useLocation, useSearchParams } from 'react-router-dom';
import { buildQueryUrl } from '../api/client';
import { WorkbenchLayout } from '../components/layout/WorkbenchLayout';
import {
  EmptyState,
  ErrorState,
  PaginationBar,
  StatusBadge,
  TableSkeleton,
} from '../components/ui/AsyncState';
import { getPhaseVariant } from '../components/ui/statusVariants';
import { useTrialDetail, useTrials } from '../hooks/usePharmQueries';

const PAGE_SIZE = 60;

const TRIAL_STATUS_LABELS: Record<string, string> = {
  RECRUITING: '招募中',
  NOT_YET_RECRUITING: '尚未招募',
  ACTIVE_NOT_RECRUITING: '停招随访',
  COMPLETED: '已完成',
  ENROLLING_BY_INVITATION: '受邀入组',
  SUSPENDED: '已暂停',
  TERMINATED: '已终止',
  WITHDRAWN: '已撤回',
  UNKNOWN: '未知',
};

export function TrialsPage() {
  const location = useLocation();
  const [searchParams] = useSearchParams();
  const initialMode = location.pathname.endsWith('/diff') ? 'diff' : 'registry';

  const [mode, setMode] = useState<'registry' | 'diff'>(initialMode);
  const [rawSearch, setRawSearch] = useState(searchParams.get('nct') ?? '');
  const [debouncedQ, setDebouncedQ] = useState(searchParams.get('nct') ?? '');
  const [isComposing, setIsComposing] = useState(false);
  const [phaseFilter, setPhaseFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [resultsFilter, setResultsFilter] = useState<'ALL' | 'YES' | 'NO'>('ALL');
  const [offset, setOffset] = useState(0);
  const [selectedNct, setSelectedNct] = useState<string | null>(searchParams.get('nct'));

  useEffect(() => {
    setMode(location.pathname.endsWith('/diff') ? 'diff' : 'registry');
  }, [location.pathname]);

  useEffect(() => {
    if (isComposing) return;
    const timer = window.setTimeout(() => {
      setDebouncedQ(rawSearch.trim());
    }, 240);
    return () => window.clearTimeout(timer);
  }, [rawSearch, isComposing]);

  const hasResultsParam =
    resultsFilter === 'ALL' ? undefined : resultsFilter === 'YES';
  const hasFilter = Boolean(
    debouncedQ || phaseFilter || statusFilter || hasResultsParam !== undefined,
  );

  useEffect(() => {
    setOffset(0);
  }, [debouncedQ, phaseFilter, statusFilter, resultsFilter]);

  const trialsQuery = useTrials({
    q: debouncedQ || undefined,
    phase: phaseFilter || undefined,
    overallStatus: statusFilter || undefined,
    hasResults: hasResultsParam,
    limit: PAGE_SIZE,
    offset,
  });

  const items = trialsQuery.data?.items ?? [];
  const activeNct = selectedNct ?? items[0]?.nct_id ?? null;
  const detailQuery = useTrialDetail(activeNct);

  const exportUrl = buildQueryUrl('/api/v1/exports/trials', {
    format: 'xlsx',
    q: debouncedQ || undefined,
    phase: phaseFilter || undefined,
    overall_status: statusFilter || undefined,
    has_results: hasResultsParam,
  });

  return (
    <WorkbenchLayout
      title="临床试验追踪与快照 Diff"
      subtitle="ClinicalTrials.gov 肿瘤试验检索与字段级变更留痕"
      actions={
        <div className="flex items-center gap-2">
          <div className="hidden sm:inline-flex items-center rounded border border-hairline-border bg-lab-canvas p-0.5" role="group" aria-label="试验视图切换">
            <button
              type="button"
              onClick={() => setMode('registry')}
              className={`px-2.5 py-1 rounded-sm text-[12px] font-medium ${
                mode === 'registry' ? 'bg-panel-white text-slate-ink border border-hairline-border' : 'text-slate-muted'
              }`}
            >
              全量试验检索
            </button>
            <button
              type="button"
              onClick={() => setMode('diff')}
              className={`px-2.5 py-1 rounded-sm text-[12px] font-medium ${
                mode === 'diff' ? 'bg-panel-white text-slate-ink border border-hairline-border' : 'text-slate-muted'
              }`}
            >
              快照 Diff 追踪
            </button>
          </div>

          <a
            href={exportUrl}
            download
            className="inline-flex items-center gap-1.5 bg-panel-white text-slate-ink px-3 py-1.5 rounded border border-hairline-border text-[13px] font-medium hover:bg-neutral-95 transition-colors duration-150 ease-out"
          >
            <Download className="w-4 h-4 text-slate-muted" strokeWidth={1.5} />
            <span>导出 Excel</span>
          </a>
        </div>
      }
    >
      {/* Filter Bar */}
      <div className="bg-panel-white border-b border-hairline-border px-4 lg:px-6 py-3 flex flex-wrap items-center gap-3">
        <div className="relative flex-1 min-w-[220px] max-w-md">
          <Search className="w-4 h-4 text-slate-muted absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" strokeWidth={1.5} />
          <input
            id="trials-search"
            name="trials_search"
            type="search"
            aria-label="搜索 NCT 编号前缀、试验标题或申办方"
            value={rawSearch}
            onChange={(e) => setRawSearch(e.target.value)}
            onCompositionStart={() => setIsComposing(true)}
            onCompositionEnd={(e) => {
              setIsComposing(false);
              setDebouncedQ(e.currentTarget.value.trim());
            }}
            placeholder="搜索 NCT 编号前缀、试验标题或申办方..."
            className="w-full pl-9 pr-3 py-1.5 rounded border border-hairline-border bg-lab-canvas text-[13px] text-slate-ink placeholder:text-slate-muted focus:border-deep-teal focus:outline-none"
          />
        </div>

        <select
          id="trials-phase-filter"
          name="phase_filter"
          aria-label="临床阶段筛选"
          value={phaseFilter}
          onChange={(e) => setPhaseFilter(e.target.value)}
          className="rounded border border-hairline-border bg-lab-canvas py-1.5 pl-3 pr-8 text-[13px] text-slate-ink focus:border-deep-teal focus:outline-none"
        >
          <option value="">全部阶段</option>
          <option value="PHASE1">Phase I</option>
          <option value="PHASE2">Phase II</option>
          <option value="PHASE3">Phase III</option>
          <option value="PHASE4">Phase IV</option>
        </select>

        <select
          id="trials-status-filter"
          name="status_filter"
          aria-label="招募状态筛选"
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="rounded border border-hairline-border bg-lab-canvas py-1.5 pl-3 pr-8 text-[13px] text-slate-ink focus:border-deep-teal focus:outline-none"
        >
          <option value="">全部招募状态</option>
          <option value="RECRUITING">Recruiting</option>
          <option value="ACTIVE_NOT_RECRUITING">Active, not recruiting</option>
          <option value="COMPLETED">Completed</option>
          <option value="SUSPENDED">Suspended</option>
          <option value="TERMINATED">Terminated</option>
        </select>

        <div className="inline-flex items-center rounded border border-hairline-border bg-lab-canvas p-0.5" role="group" aria-label="结果公布筛选">
          {[
            { id: 'ALL' as const, label: '全部' },
            { id: 'YES' as const, label: '已公布结果' },
            { id: 'NO' as const, label: '未公布' },
          ].map((opt) => (
            <button
              key={opt.id}
              type="button"
              onClick={() => setResultsFilter(opt.id)}
              className={`px-2.5 py-1 rounded-sm text-[12px] font-medium ${
                resultsFilter === opt.id
                  ? 'bg-panel-white text-slate-ink border border-hairline-border'
                  : 'text-slate-muted hover:text-slate-ink'
              }`}
            >
              {opt.label}
            </button>
          ))}
        </div>

        <span className="text-[12px] text-slate-muted tabular-nums ml-auto">
          显示 {items.length} / {trialsQuery.data?.total ?? 0} 项
        </span>
      </div>

      {/* Split Workspace */}
      <div className="flex-1 flex flex-col xl:flex-row min-h-0">
        <main className="flex-1 min-w-0 p-4 lg:p-6">
          <section className="bg-panel-white border border-hairline-border rounded-lg overflow-hidden">
            {trialsQuery.isLoading ? (
              <TableSkeleton rows={8} cols={5} />
            ) : trialsQuery.isError ? (
              <ErrorState
                message={trialsQuery.error.message}
                error={trialsQuery.error}
                onRetry={() => void trialsQuery.refetch()}
              />
            ) : items.length === 0 ? (
              <EmptyState title="未找到匹配的临床试验" />
            ) : (
              <>
                <div className="overflow-x-auto">
                  <table className="w-full table-fixed text-left border-collapse">
                    <thead className="bg-lab-canvas border-b border-hairline-border">
                      <tr>
                        <th scope="col" className="w-[116px] px-3 py-2.5 text-[12px] font-medium text-slate-muted whitespace-nowrap">NCT 编号</th>
                        <th scope="col" className="px-3 py-2.5 text-[12px] font-medium text-slate-muted whitespace-nowrap">试验标题与申办方</th>
                        <th scope="col" className="w-[104px] px-3 py-2.5 text-[12px] font-medium text-slate-muted whitespace-nowrap">阶段</th>
                        <th scope="col" className="w-[96px] px-3 py-2.5 text-[12px] font-medium text-slate-muted whitespace-nowrap">招募状态</th>
                        <th scope="col" className="w-[68px] px-3 py-2.5 text-[12px] font-medium text-slate-muted text-right whitespace-nowrap">入组</th>
                        <th scope="col" className="hidden 2xl:table-cell w-[100px] px-3 py-2.5 text-[12px] font-medium text-slate-muted text-right whitespace-nowrap">更新日期</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-hairline-border">
                      {items.map((tr) => {
                        const active = activeNct === tr.nct_id;
                        const statusLabel = tr.overall_status
                          ? (TRIAL_STATUS_LABELS[tr.overall_status] ?? tr.overall_status)
                          : '未知';
                        return (
                          <tr
                            key={tr.nct_id}
                            onClick={() => setSelectedNct(tr.nct_id)}
                            className={`cursor-pointer transition-colors duration-150 ease-out ${
                              active ? 'bg-light-primary-container' : 'hover:bg-lab-canvas'
                            }`}
                          >
                            <td className="px-3 py-2.5 font-mono text-[13px] text-deep-teal font-medium tabular-nums whitespace-nowrap">
                              {tr.nct_id}
                            </td>
                            <td className="px-3 py-2.5 min-w-0">
                              <div className="text-[13px] font-medium text-slate-ink truncate">{tr.brief_title}</div>
                              <div className="text-[12px] text-slate-muted truncate">{tr.lead_sponsor_name ?? '—'}</div>
                            </td>
                            <td className="px-3 py-2.5 text-[12px] truncate" title={tr.phase ?? undefined}>
                              {tr.phase ?? '—'}
                            </td>
                            <td className="px-3 py-2.5 whitespace-nowrap" title={tr.overall_status ?? undefined}>
                              <StatusBadge
                                label={statusLabel}
                                variant={getPhaseVariant(tr.overall_status)}
                              />
                            </td>
                            <td className="px-3 py-2.5 text-right font-mono text-[13px] tabular-nums whitespace-nowrap">
                              {tr.enrollment_count ?? '—'}
                            </td>
                            <td className="hidden 2xl:table-cell px-3 py-2.5 text-right font-mono text-[13px] text-slate-muted tabular-nums whitespace-nowrap">
                              {tr.last_update_posted_date ?? '—'}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
                <PaginationBar
                  offset={offset}
                  limit={PAGE_SIZE}
                  total={trialsQuery.data?.total ?? 0}
                  hasFilter={hasFilter}
                  onPageChange={setOffset}
                />
              </>
            )}
          </section>
        </main>

        {/* Right Trial Detail & Changelog Inspector */}
        <aside className="w-full xl:w-[360px] 2xl:w-[400px] shrink-0 bg-panel-white border-t xl:border-t-0 xl:border-l border-hairline-border p-5 flex flex-col gap-5">
          {!activeNct ? (
            <EmptyState title="未选中临床试验" description="点击左侧试验行即可查看详情与字段变更时间轴。" />
          ) : detailQuery.isLoading ? (
            <TableSkeleton rows={6} cols={2} />
          ) : detailQuery.isError ? (
            <ErrorState message={detailQuery.error.message} onRetry={() => void detailQuery.refetch()} />
          ) : detailQuery.data ? (
            <>
              <header className="border-b border-hairline-border pb-4 flex flex-col gap-2">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="px-2 py-0.5 rounded bg-slate-ink text-on-deep-teal font-mono text-[12px] tabular-nums">
                      {detailQuery.data.nct_id}
                    </span>
                    <StatusBadge label={detailQuery.data.phase ?? '未分期'} variant="teal" />
                  </div>
                  <a
                    href={`https://clinicaltrials.gov/study/${detailQuery.data.nct_id}`}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1 text-[12px] font-medium text-deep-teal hover:underline"
                  >
                    <span>原文</span>
                    <ExternalLink className="w-3.5 h-3.5" strokeWidth={1.5} />
                  </a>
                </div>
                <h2 className="text-[15px] leading-[22px] font-semibold text-slate-ink">
                  {detailQuery.data.brief_title}
                </h2>
                {detailQuery.data.official_title ? (
                  <p className="text-[12px] text-slate-muted line-clamp-3">{detailQuery.data.official_title}</p>
                ) : null}
              </header>

              <dl className="grid grid-cols-2 border border-hairline-border rounded-lg divide-x divide-y divide-hairline-border bg-lab-canvas">
                <div className="p-3">
                  <dt className="text-[12px] text-slate-muted">主申办方</dt>
                  <dd className="text-[13px] font-medium text-slate-ink mt-0.5 truncate">
                    {detailQuery.data.lead_sponsor_name ?? '—'}
                  </dd>
                </div>
                <div className="p-3">
                  <dt className="text-[12px] text-slate-muted">入组人数</dt>
                  <dd className="font-mono text-[13px] font-medium text-slate-ink tabular-nums mt-0.5">
                    {detailQuery.data.enrollment_count ?? '—'}
                  </dd>
                </div>
                <div className="p-3">
                  <dt className="text-[12px] text-slate-muted">主要完成日期</dt>
                  <dd className="font-mono text-[13px] font-medium text-slate-ink tabular-nums mt-0.5">
                    {detailQuery.data.primary_completion_date ?? '—'}
                  </dd>
                </div>
                <div className="p-3">
                  <dt className="text-[12px] text-slate-muted">最近更新</dt>
                  <dd className="font-mono text-[13px] font-medium text-slate-ink tabular-nums mt-0.5">
                    {detailQuery.data.last_update_posted_date ?? '—'}
                  </dd>
                </div>
              </dl>

              <section className="flex flex-col gap-2">
                <h3 className="text-[13px] font-semibold text-slate-ink">
                  关联抗癌药物 ({detailQuery.data.drugs.length})
                </h3>
                {detailQuery.data.drugs.length === 0 ? (
                  <p className="text-[13px] text-slate-muted">暂无关联药物</p>
                ) : (
                  <div className="border border-hairline-border rounded-lg divide-y divide-hairline-border">
                    {detailQuery.data.drugs.map((d) => (
                      <Link
                        key={d.drug_id}
                        to={`/drugs/${d.drug_id}`}
                        className="flex items-center justify-between px-3 py-2.5 hover:bg-lab-canvas transition-colors duration-150 ease-out"
                      >
                        <div>
                          <div className="text-[13px] font-medium text-deep-teal">{d.canonical_name}</div>
                          <div className="text-[12px] text-slate-muted">
                            {d.modality} · {d.intervention_name ?? '—'}
                          </div>
                        </div>
                        <ChevronRight className="w-4 h-4 text-slate-muted" strokeWidth={1.5} />
                      </Link>
                    ))}
                  </div>
                )}
              </section>

              <section className="flex flex-col gap-2">
                <h3 className="text-[13px] font-semibold text-slate-ink">
                  字段变更审计时间轴 ({detailQuery.data.changelogs.length})
                </h3>
                {detailQuery.data.changelogs.length === 0 ? (
                  <p className="text-[13px] text-slate-muted">首次入库后暂未检测到追踪字段变更</p>
                ) : (
                  <div className="flex flex-col gap-3 border-l-2 border-deep-teal pl-3 ml-1">
                    {detailQuery.data.changelogs.map((log) => (
                      <div key={log.id} className="flex flex-col gap-1">
                        <span className="font-mono text-[12px] text-slate-muted tabular-nums">
                          {log.detected_at.slice(0, 10)} · {log.field_name}
                        </span>
                        <div className="flex flex-wrap items-center gap-1.5 font-mono text-[12px]">
                          <span className="px-1.5 py-0.5 rounded bg-error-95 text-error-30 line-through">
                            {log.old_value ?? 'None'}
                          </span>
                          <span className="text-slate-muted">→</span>
                          <span className="px-1.5 py-0.5 rounded bg-light-primary-container text-light-on-primary-container font-medium">
                            {log.new_value ?? 'None'}
                          </span>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </section>
            </>
          ) : null}
        </aside>
      </div>
    </WorkbenchLayout>
  );
}
