import { BarChart3, FileDown, FlaskConical, Target } from 'lucide-react';
import { Link } from 'react-router-dom';
import { WorkbenchLayout } from '../components/layout/WorkbenchLayout';
import { EmptyState, ErrorState, StatusBadge, TableSkeleton } from '../components/ui/AsyncState';
import { getSeverityVariant } from '../components/ui/statusVariants';
import { useAdminAuth, useDashboardOverview } from '../hooks/usePharmQueries';

const MODALITY_LABELS: Record<string, string> = {
  SMALL_MOLECULE: '小分子靶向',
  MONOCLONAL_ANTIBODY: '单克隆抗体',
  CELL_THERAPY: '细胞治疗',
  VACCINE: '肿瘤疫苗',
  BISPECIFIC: '双抗 / 多抗',
  ADC: '偶联药物 (ADC)',
  PROTAC: '蛋白降解剂',
  NUCLEIC_ACID: '核酸药物',
  OTHER: '其他',
};

export function DashboardPage() {
  const overviewQuery = useDashboardOverview();
  const adminAuthQuery = useAdminAuth();
  const isAdmin = Boolean(adminAuthQuery.data?.authenticated && adminAuthQuery.data?.role === 'admin');
  const data = overviewQuery.data;

  const totalPhaseCount = Math.max(
    (data?.phase_dist ?? []).reduce((acc, item) => acc + item.value, 0),
    1,
  );

  const kpis = [
    { label: '抗癌药物主档', value: data ? data.counts.drug_count.toLocaleString('en-US') : '—', to: '/drugs' },
    { label: '活跃肿瘤靶点', value: data ? data.counts.target_count.toLocaleString('en-US') : '—', to: '/targets' },
    { label: '肿瘤临床试验', value: data ? data.counts.trial_count.toLocaleString('en-US') : '—', to: '/trials' },
    { label: '雷达异动事件', value: data ? data.counts.event_count.toLocaleString('en-US') : '—', to: '/radar' },
    { label: '监管获批记录', value: data ? data.counts.approval_count.toLocaleString('en-US') : '—', to: '/approvals' },
    {
      label: '文献与待复核',
      value: data ? `${data.counts.evidence_count.toLocaleString('en-US')} / ${data.counts.pending_review_count}` : '—',
      to: isAdmin ? '/admin' : '/evidence',
    },
  ];

  return (
    <WorkbenchLayout
      title="全球抗癌药研发态势概览"
      subtitle="实时聚合药物管线、靶点热度、临床试验、监管获批与信源健康度"
      actions={
        <a
          href="/api/v1/reports/weekly.md?days=7"
          download
          className="inline-flex items-center gap-1.5 bg-deep-teal text-on-deep-teal px-3 py-1.5 rounded border border-deep-teal text-[13px] font-medium hover:bg-primary-40 transition-colors duration-150 ease-out"
        >
          <FileDown className="w-4 h-4" strokeWidth={1.5} />
          <span>下载情报周报</span>
        </a>
      }
    >
      <main className="p-4 lg:p-6 flex flex-col gap-5">
        {/* 6-Column Core Asset KPI Strip */}
        <section
          aria-label="核心资产大盘统计"
          className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 bg-panel-white border border-hairline-border rounded-lg divide-y md:divide-y-0 md:divide-x divide-hairline-border"
        >
          {kpis.map((item) => (
            <Link
              key={item.label}
              to={item.to}
              className="p-4 flex flex-col gap-1 hover:bg-lab-canvas transition-colors duration-150 ease-out"
            >
              <span className="text-[12px] font-medium text-slate-muted">{item.label}</span>
              <span className="text-[20px] leading-[28px] font-semibold text-slate-ink font-mono tabular-nums">
                {item.value}
              </span>
            </Link>
          ))}
        </section>

        {overviewQuery.isLoading ? (
          <div className="bg-panel-white border border-hairline-border rounded-lg">
            <TableSkeleton rows={6} cols={4} />
          </div>
        ) : overviewQuery.isError ? (
          <div className="bg-panel-white border border-hairline-border rounded-lg">
            <ErrorState message={overviewQuery.error.message} onRetry={() => void overviewQuery.refetch()} />
          </div>
        ) : data ? (
          <>
            {/* Phase, Modality & Top Targets */}
            <section className="grid grid-cols-1 lg:grid-cols-12 gap-5">
              <article className="lg:col-span-4 bg-panel-white border border-hairline-border rounded-lg p-5 flex flex-col gap-4">
                <header className="flex items-center justify-between border-b border-hairline-border pb-3">
                  <div className="flex items-center gap-2">
                    <BarChart3 className="w-4 h-4 text-deep-teal" strokeWidth={1.5} />
                    <h2 className="text-[16px] leading-[24px] font-semibold text-slate-ink">临床阶段分布</h2>
                  </div>
                </header>
                {data.phase_dist.length === 0 ? (
                  <EmptyState title="暂无阶段统计" />
                ) : (
                  <div className="flex flex-col gap-3">
                    {data.phase_dist.map((item) => {
                      const pct = Math.round((item.value / totalPhaseCount) * 100);
                      return (
                        <div key={item.name} className="flex flex-col gap-1">
                          <div className="flex items-center justify-between text-[13px]">
                            <span className="font-medium text-slate-ink">{item.name}</span>
                            <span className="font-mono text-slate-muted tabular-nums">
                              {item.value.toLocaleString('en-US')} ({pct}%)
                            </span>
                          </div>
                          <div className="w-full h-2 rounded-full bg-lab-canvas border border-hairline-border overflow-hidden">
                            <div
                              className="h-full bg-deep-teal rounded-full transition-[width] duration-150 ease-out"
                              style={{ width: `${Math.max(pct, 4)}%` }}
                            />
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </article>

              <article className="lg:col-span-4 bg-panel-white border border-hairline-border rounded-lg p-5 flex flex-col gap-4">
                <header className="flex items-center justify-between border-b border-hairline-border pb-3">
                  <div className="flex items-center gap-2">
                    <FlaskConical className="w-4 h-4 text-deep-teal" strokeWidth={1.5} />
                    <h2 className="text-[16px] leading-[24px] font-semibold text-slate-ink">药物模态分布</h2>
                  </div>
                  <Link to="/drugs" className="text-[13px] font-medium text-deep-teal hover:underline">
                    管线库 ↗
                  </Link>
                </header>
                {data.modality_dist.length === 0 ? (
                  <EmptyState title="暂无模态统计" />
                ) : (
                  <div className="grid grid-cols-2 gap-3">
                    {data.modality_dist.map((item) => (
                      <Link
                        key={item.name}
                        to={`/drugs?modality=${encodeURIComponent(item.name)}`}
                        className="p-3 rounded bg-lab-canvas border border-hairline-border hover:border-deep-teal flex flex-col gap-1 transition-colors duration-150 ease-out"
                      >
                        <span className="text-[12px] text-slate-muted leading-snug" title={item.name}>
                          {MODALITY_LABELS[item.name] ?? item.name}
                        </span>
                        <span className="text-[16px] font-semibold text-slate-ink font-mono tabular-nums">
                          {item.value.toLocaleString('en-US')}
                        </span>
                      </Link>
                    ))}
                  </div>
                )}
              </article>

              <article className="lg:col-span-4 bg-panel-white border border-hairline-border rounded-lg p-5 flex flex-col gap-4">
                <header className="flex items-center justify-between border-b border-hairline-border pb-3">
                  <div className="flex items-center gap-2">
                    <Target className="w-4 h-4 text-deep-teal" strokeWidth={1.5} />
                    <h2 className="text-[16px] leading-[24px] font-semibold text-slate-ink">热门肿瘤靶点 Top 12</h2>
                  </div>
                  <Link to="/targets" className="text-[13px] font-medium text-deep-teal hover:underline">
                    格局图 ↗
                  </Link>
                </header>
                {data.top_targets.length === 0 ? (
                  <EmptyState title="暂无靶点统计" />
                ) : (
                  <div className="flex flex-wrap gap-2">
                    {data.top_targets.map((tgt) => (
                      <Link
                        key={tgt.name}
                        to={`/drugs?target=${encodeURIComponent(tgt.name)}`}
                        className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded bg-lab-canvas border border-hairline-border hover:border-deep-teal text-[13px] transition-colors duration-150 ease-out"
                      >
                        <span className="font-medium text-slate-ink">{tgt.name}</span>
                        <span className="font-mono text-[12px] text-deep-teal tabular-nums">{tgt.value}</span>
                      </Link>
                    ))}
                  </div>
                )}
              </article>
            </section>

            {/* Recent Radar Events + Source Health */}
            <section className="grid grid-cols-1 lg:grid-cols-12 gap-5">
              <div className="lg:col-span-7 bg-panel-white border border-hairline-border rounded-lg overflow-hidden">
                <div className="px-5 py-3 border-b border-hairline-border bg-light-surface-variant flex items-center justify-between">
                  <h2 className="text-[16px] leading-[24px] font-semibold text-slate-ink">近期重大突破与风险预警</h2>
                  <Link to="/radar" className="text-[13px] font-medium text-deep-teal hover:underline">
                    进入雷达 ↗
                  </Link>
                </div>
                {data.recent_events.length === 0 ? (
                  <EmptyState title="暂无雷达事件" />
                ) : (
                  <ul className="divide-y divide-hairline-border">
                    {data.recent_events.map((ev) => (
                      <li key={ev.id} className="px-5 py-3 flex flex-col sm:flex-row sm:items-center justify-between gap-2 hover:bg-lab-canvas">
                        <div className="min-w-0 flex flex-col gap-1">
                          <div className="flex flex-wrap items-center gap-2">
                            <StatusBadge label={`${ev.event_type} · ${ev.severity}`} variant={getSeverityVariant(ev.severity)} />
                            <StatusBadge label={ev.evidence_tier} variant="neutral" />
                          </div>
                          <p className="text-[14px] font-medium text-slate-ink truncate">{ev.zh_title || ev.title}</p>
                        </div>
                        <span className="font-mono text-[13px] text-slate-muted tabular-nums shrink-0">
                          {ev.event_date ?? ev.updated_at.slice(0, 10)}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </div>

              <div className="lg:col-span-5 bg-panel-white border border-hairline-border rounded-lg overflow-hidden">
                <div className="px-5 py-3 border-b border-hairline-border bg-light-surface-variant flex items-center justify-between">
                  <h2 className="text-[16px] leading-[24px] font-semibold text-slate-ink">核心信源健康度</h2>
                  {isAdmin ? (
                    <Link to="/admin" className="text-[13px] font-medium text-deep-teal hover:underline">
                      采集台 ↗
                    </Link>
                  ) : null}
                </div>
                {data.source_health.length === 0 ? (
                  <EmptyState title="暂无已启用信源" />
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left border-collapse">
                      <thead className="bg-lab-canvas border-b border-hairline-border">
                        <tr>
                          <th scope="col" className="px-4 py-2 text-[12px] font-medium text-slate-muted">信源</th>
                          <th scope="col" className="px-4 py-2 text-[12px] font-medium text-slate-muted">级别</th>
                          <th scope="col" className="px-4 py-2 text-[12px] font-medium text-slate-muted">最近状态</th>
                          <th scope="col" className="px-4 py-2 text-[12px] font-medium text-slate-muted text-right">拉取数</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-hairline-border">
                        {data.source_health.map((src) => (
                          <tr key={src.code} className="hover:bg-lab-canvas">
                            <td className="px-4 py-2 text-[13px] font-medium text-slate-ink">{src.name}</td>
                            <td className="px-4 py-2 font-mono text-[12px] text-slate-muted">{src.collection_level}</td>
                            <td className="px-4 py-2">
                              <StatusBadge
                                label={src.latest_status}
                                variant={
                                  src.latest_status === 'SUCCESS'
                                    ? 'teal'
                                    : src.latest_status === 'RUNNING'
                                      ? 'info'
                                      : src.latest_status === 'FAILED'
                                        ? 'error'
                                        : 'neutral'
                                }
                              />
                            </td>
                            <td className="px-4 py-2 text-right font-mono text-[13px] tabular-nums">
                              {src.latest_fetched}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            </section>
          </>
        ) : null}
      </main>
    </WorkbenchLayout>
  );
}
