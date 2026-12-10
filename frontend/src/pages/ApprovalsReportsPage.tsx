import { ExternalLink, FileDown } from 'lucide-react';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { buildQueryUrl } from '../api/client';
import { WorkbenchLayout } from '../components/layout/WorkbenchLayout';
import { EmptyState, ErrorState, StatusBadge, TableSkeleton } from '../components/ui/AsyncState';
import { useApprovals } from '../hooks/usePharmQueries';

export function ApprovalsReportsPage() {
  const [activeTab, setActiveTab] = useState<'approvals' | 'reports' | 'watchlist'>('approvals');
  const [agency, setAgency] = useState<string>('');
  const [reportDays, setReportDays] = useState<number>(7);
  const [marketFilter, setMarketFilter] = useState<string>('ALL');

  const approvalsQuery = useApprovals({
    agency: agency || undefined,
    limit: 50,
  });

  const watchlist = [
    { name: '礼来 (Eli Lilly)', market: 'US', code: 'NYSE: LLY', channel: 'SEC 8-K/10-K + 官方 IR RSS', status: '2026 Q3 已对账一致', date: '2026-12-04' },
    { name: '默沙东 (Merck & Co.)', market: 'US', code: 'NYSE: MRK', channel: 'SEC 8-K/10-K + 官方 IR RSS', status: '发现 1 项静默移除', date: '2026-12-04' },
    { name: '第一三共 (Daiichi Sankyo)', market: 'EUJP', code: 'TYO: 4568', channel: '全球新闻稿 RSS + 季报快照', status: '2026 Q3 已对账一致', date: '2026-12-03' },
    { name: '科伦博泰 (Kelun-Biotech)', market: 'HKCN', code: 'HKEX: 06990.HK', channel: '港交所披露易 18A + 官网新闻', status: '2026 H1 已对账一致', date: '2026-12-04' },
    { name: '康方生物 (Akeso)', market: 'HKCN', code: 'HKEX: 09926.HK', channel: '港交所披露易 18A + 官网新闻', status: '2026 H1 已对账一致', date: '2026-12-04' },
  ].filter((row) => marketFilter === 'ALL' || row.market === marketFilter);

  return (
    <WorkbenchLayout
      title="监管获批、情报周报与药企监控"
      subtitle="FDA / EMA / NMPA / PMDA 肿瘤获批记录、自动化周报与药企披露监控"
      actions={
        <a
          href={buildQueryUrl('/api/v1/reports/weekly.md', { days: reportDays })}
          download
          className="inline-flex items-center gap-1.5 bg-deep-teal text-on-deep-teal px-3 py-1.5 rounded border border-deep-teal text-[13px] font-medium hover:bg-primary-40 transition-colors duration-150 ease-out"
        >
          <FileDown className="w-4 h-4" strokeWidth={1.5} />
          <span>下载本周周报 (.md)</span>
        </a>
      }
    >
      <main className="p-4 lg:p-6 flex flex-col gap-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="inline-flex items-center rounded-md border border-hairline-border bg-panel-white p-1 gap-1" role="tablist">
            {[
              { id: 'approvals' as const, label: '全球监管获批库' },
              { id: 'reports' as const, label: '自动化情报周报' },
              { id: 'watchlist' as const, label: '头部药企监控清单' },
            ].map((tab) => (
              <button
                key={tab.id}
                type="button"
                role="tab"
                aria-selected={activeTab === tab.id}
                onClick={() => setActiveTab(tab.id)}
                className={`px-3 py-1.5 rounded text-[13px] font-medium transition-colors duration-150 ease-out ${
                  activeTab === tab.id ? 'bg-deep-teal text-on-deep-teal' : 'text-slate-muted hover:text-slate-ink'
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>
        </div>

        {/* TAB 1: Approvals */}
        {activeTab === 'approvals' ? (
          <section className="bg-panel-white border border-hairline-border rounded-lg overflow-hidden">
            <div className="px-4 py-3 border-b border-hairline-border bg-light-surface-variant flex flex-wrap items-center justify-between gap-3">
              <div className="inline-flex items-center rounded border border-hairline-border bg-panel-white p-0.5" role="group" aria-label="监管机构筛选">
                {[
                  { value: '', label: '全部机构' },
                  { value: 'FDA', label: 'FDA' },
                  { value: 'EMA', label: 'EMA' },
                  { value: 'NMPA', label: 'NMPA' },
                  { value: 'PMDA', label: 'PMDA' },
                ].map((opt) => (
                  <button
                    key={opt.label}
                    type="button"
                    onClick={() => setAgency(opt.value)}
                    className={`px-2.5 py-1 rounded-sm text-[12px] font-medium ${
                      agency === opt.value
                        ? 'bg-deep-teal text-on-deep-teal'
                        : 'text-slate-muted hover:text-slate-ink'
                    }`}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
              <span className="text-[12px] text-slate-muted tabular-nums">
                共 {approvalsQuery.data?.total ?? 0} 条监管记录
              </span>
            </div>

            {approvalsQuery.isLoading ? (
              <TableSkeleton rows={6} cols={5} />
            ) : approvalsQuery.isError ? (
              <ErrorState message={approvalsQuery.error.message} onRetry={() => void approvalsQuery.refetch()} />
            ) : !approvalsQuery.data || approvalsQuery.data.items.length === 0 ? (
              <EmptyState title="暂无监管获批记录" description="同步 openFDA 或 EMA 数据源后将自动汇入抗癌药获批记录。" />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left border-collapse">
                  <thead className="bg-lab-canvas border-b border-hairline-border">
                    <tr>
                      <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted whitespace-nowrap">批准日期</th>
                      <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted whitespace-nowrap">机构</th>
                      <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted whitespace-nowrap">商品名 / 通用名</th>
                      <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted whitespace-nowrap">适应症与审评类型</th>
                      <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted whitespace-nowrap">申请号</th>
                      <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted text-right whitespace-nowrap">官方文件</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-hairline-border">
                    {approvalsQuery.data.items.map((app) => (
                      <tr key={app.id} className="hover:bg-lab-canvas">
                        <td className="px-4 py-2.5 font-mono text-[13px] text-slate-muted tabular-nums whitespace-nowrap">
                          {app.approval_date ?? '—'}
                        </td>
                        <td className="px-4 py-2.5 text-[13px] font-semibold text-deep-teal whitespace-nowrap">
                          {app.agency}
                        </td>
                        <td className="px-4 py-2.5 whitespace-nowrap">
                          {app.drug_id ? (
                            <Link to={`/drugs/${app.drug_id}`} className="text-[13px] font-medium text-deep-teal hover:underline">
                              {app.brand_name || app.generic_name || `药物 #${app.drug_id}`}
                            </Link>
                          ) : (
                            <span className="text-[13px] text-slate-ink">{app.brand_name || app.generic_name || '—'}</span>
                          )}
                        </td>
                        <td className="px-4 py-2.5 text-[13px] text-slate-ink">
                          {app.approval_type ? `${app.approval_type}：` : ''}
                          {app.indication_summary ?? '—'}
                        </td>
                        <td className="px-4 py-2.5 font-mono text-[13px] text-slate-muted whitespace-nowrap">
                          {app.application_number}
                        </td>
                        <td className="px-4 py-2.5 text-right whitespace-nowrap">
                          {app.source_url ? (
                            <a href={app.source_url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-[13px] text-deep-teal hover:underline">
                              <span>原文</span>
                              <ExternalLink className="w-3.5 h-3.5" strokeWidth={1.5} />
                            </a>
                          ) : (
                            '—'
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        ) : null}

        {/* TAB 2: Reports */}
        {activeTab === 'reports' ? (
          <section className="grid grid-cols-1 lg:grid-cols-12 gap-5">
            <div className="lg:col-span-4 bg-panel-white border border-hairline-border rounded-lg p-5 flex flex-col gap-4">
              <h2 className="text-[16px] leading-[24px] font-semibold text-slate-ink">周报统计周期</h2>
              <div className="inline-flex items-center rounded border border-hairline-border bg-lab-canvas p-0.5 self-start" role="group">
                {[7, 14, 30].map((d) => (
                  <button
                    key={d}
                    type="button"
                    onClick={() => setReportDays(d)}
                    className={`px-3 py-1 rounded-sm text-[13px] font-medium ${
                      reportDays === d ? 'bg-panel-white text-slate-ink border border-hairline-border' : 'text-slate-muted'
                    }`}
                  >
                    近 {d} 天
                  </button>
                ))}
              </div>
              <p className="text-[13px] text-slate-muted">
                点击右上角「下载本周周报 (.md)」将直接请求 `/api/v1/reports/weekly.md?days={reportDays}` 实时导出 Markdown 报告。
              </p>
            </div>

            <div className="lg:col-span-8 bg-panel-white border border-hairline-border rounded-lg p-5 flex flex-col gap-3">
              <h2 className="text-[16px] leading-[24px] font-semibold text-slate-ink">
                全球抗癌药研发情报周报模板预览（近 {reportDays} 天）
              </h2>
              <div className="p-4 rounded bg-lab-canvas border border-hairline-border text-[13px] text-slate-ink flex flex-col gap-2">
                <p className="font-semibold">一、监管获批与突破性推进（L1 / L2）</p>
                <p className="text-slate-muted">自动按重要度排序展示期内 FDA/EMA 抗癌药批准、适应症扩展与 III 期试验推进。</p>
                <p className="font-semibold mt-2">二、临床风险、暂停与终止预警</p>
                <p className="text-slate-muted">自动聚合同期试验暂停（Suspended）、终止（Terminated）及企业季度管线对账静默移除信号。</p>
              </div>
            </div>
          </section>
        ) : null}

        {/* TAB 3: Pharma Watchlist */}
        {activeTab === 'watchlist' ? (
          <section className="bg-panel-white border border-hairline-border rounded-lg overflow-hidden">
            <div className="px-4 py-3 border-b border-hairline-border bg-light-surface-variant flex flex-wrap items-center justify-between gap-3">
              <h2 className="text-[16px] leading-[24px] font-semibold text-slate-ink">头部药企一手披露监控清单</h2>
              <select
                id="watchlist-market-filter"
                name="market_filter"
                aria-label="药企市场筛选"
                value={marketFilter}
                onChange={(e) => setMarketFilter(e.target.value)}
                className="rounded border border-hairline-border bg-panel-white py-1 pl-2.5 pr-8 text-[13px] text-slate-ink focus:border-deep-teal focus:outline-none"
              >
                <option value="ALL">全部市场</option>
                <option value="US">美股 (SEC EDGAR)</option>
                <option value="EUJP">欧日头部药企</option>
                <option value="HKCN">港股 18A / A 股</option>
              </select>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse">
                <thead className="bg-lab-canvas border-b border-hairline-border">
                  <tr>
                    <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">药企名称</th>
                    <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">代码</th>
                    <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">接入披露渠道</th>
                    <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">季度对账状态</th>
                    <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted text-right">最近同步</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-hairline-border">
                  {watchlist.map((row) => (
                    <tr key={row.name} className="hover:bg-lab-canvas">
                      <td className="px-4 py-2.5 text-[13px] font-medium text-slate-ink">{row.name}</td>
                      <td className="px-4 py-2.5 font-mono text-[13px] text-slate-muted">{row.code}</td>
                      <td className="px-4 py-2.5 text-[13px] text-slate-ink">{row.channel}</td>
                      <td className="px-4 py-2.5">
                        <StatusBadge
                          label={row.status}
                          variant={row.status.includes('静默') ? 'warning' : 'teal'}
                        />
                      </td>
                      <td className="px-4 py-2.5 text-right font-mono text-[13px] text-slate-muted tabular-nums">
                        {row.date}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        ) : null}
      </main>
    </WorkbenchLayout>
  );
}
