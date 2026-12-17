import { useQueryClient } from '@tanstack/react-query';
import { ExternalLink, FileDown } from 'lucide-react';
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';
import { buildQueryUrl } from '../api/client';
import { WorkbenchLayout } from '../components/layout/WorkbenchLayout';
import { EmptyState, ErrorState, StatusBadge, TableSkeleton } from '../components/ui/AsyncState';
import { prefetchApprovals, useApprovals } from '../hooks/usePharmQueries';
import { formatDate, formatNumber } from '../i18n/formatters';
import { useLocale } from '../i18n/localeContext';

const AGENCY_VALUES = ['', 'FDA', 'EMA', 'NMPA', 'PMDA'] as const;

export function ApprovalsReportsPage() {
  const { t } = useTranslation();
  const { locale } = useLocale();
  const queryClient = useQueryClient();
  const [activeTab, setActiveTab] = useState<'approvals' | 'reports' | 'watchlist'>('approvals');
  const [agency, setAgency] = useState<string>('');
  const [reportDays, setReportDays] = useState<number>(7);
  const [marketFilter, setMarketFilter] = useState<string>('ALL');

  const approvalsQuery = useApprovals({
    agency: agency || undefined,
    limit: 50,
  });

  useEffect(() => {
    if (!approvalsQuery.isSuccess) return;
    let idleId: number | null = null;
    const prewarm = () => {
      for (const value of AGENCY_VALUES) {
        if (value === agency) continue;
        prefetchApprovals(queryClient, locale, {
          agency: value || undefined,
          limit: 50,
        });
      }
    };
    const timer = window.setTimeout(() => {
      if (typeof window.requestIdleCallback === 'function') {
        idleId = window.requestIdleCallback(prewarm);
      } else {
        prewarm();
      }
    }, 600);

    return () => {
      window.clearTimeout(timer);
      if (idleId !== null && typeof window.cancelIdleCallback === 'function') {
        window.cancelIdleCallback(idleId);
      }
    };
  }, [approvalsQuery.isSuccess, queryClient, locale, agency]);

  const watchlist = [
    {
      name: locale === 'zh' ? '礼来 (Eli Lilly)' : 'Eli Lilly',
      market: 'US',
      code: 'NYSE: LLY',
      channel: locale === 'zh' ? 'SEC 8-K/10-K + 官方 IR RSS' : 'SEC 8-K/10-K + Official IR RSS',
      status: locale === 'zh' ? '2026 Q3 已对账一致' : '2026 Q3 Reconciled',
      isAlert: false,
      date: '2026-12-04',
    },
    {
      name: locale === 'zh' ? '默沙东 (Merck & Co.)' : 'Merck & Co.',
      market: 'US',
      code: 'NYSE: MRK',
      channel: locale === 'zh' ? 'SEC 8-K/10-K + 官方 IR RSS' : 'SEC 8-K/10-K + Official IR RSS',
      status: locale === 'zh' ? '发现 1 项静默移除' : '1 Silent Removal Detected',
      isAlert: true,
      date: '2026-12-04',
    },
    {
      name: locale === 'zh' ? '第一三共 (Daiichi Sankyo)' : 'Daiichi Sankyo',
      market: 'EUJP',
      code: 'TYO: 4568',
      channel: locale === 'zh' ? '全球新闻稿 RSS + 季报快照' : 'Global PR RSS + Quarterly Snapshot',
      status: locale === 'zh' ? '2026 Q3 已对账一致' : '2026 Q3 Reconciled',
      isAlert: false,
      date: '2026-12-03',
    },
    {
      name: locale === 'zh' ? '科伦博泰 (Kelun-Biotech)' : 'Kelun-Biotech',
      market: 'HKCN',
      code: 'HKEX: 06990.HK',
      channel: locale === 'zh' ? '港交所披露易 18A + 官网新闻' : 'HKEX 18A Filings + Official News',
      status: locale === 'zh' ? '2026 H1 已对账一致' : '2026 H1 Reconciled',
      isAlert: false,
      date: '2026-12-04',
    },
    {
      name: locale === 'zh' ? '康方生物 (Akeso)' : 'Akeso',
      market: 'HKCN',
      code: 'HKEX: 09926.HK',
      channel: locale === 'zh' ? '港交所披露易 18A + 官网新闻' : 'HKEX 18A Filings + Official News',
      status: locale === 'zh' ? '2026 H1 已对账一致' : '2026 H1 Reconciled',
      isAlert: false,
      date: '2026-12-04',
    },
  ].filter((row) => marketFilter === 'ALL' || row.market === marketFilter);

  return (
    <WorkbenchLayout
      title={t('approvals.title')}
      subtitle={t('approvals.subtitle')}
      actions={
        <a
          href={buildQueryUrl('/api/v1/reports/weekly.md', { days: reportDays, lang: locale })}
          download
          className="inline-flex items-center gap-1.5 bg-deep-teal text-on-deep-teal px-3 py-1.5 rounded border border-deep-teal text-[13px] font-medium hover:bg-primary-40 transition-colors duration-150 ease-out"
        >
          <FileDown className="w-4 h-4" strokeWidth={1.5} />
          <span>{t('approvals.downloadWeekly')}</span>
        </a>
      }
    >
      <main className="p-4 lg:p-6 flex flex-col gap-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="inline-flex items-center rounded-md border border-hairline-border bg-panel-white p-1 gap-1" role="tablist">
            {[
              { id: 'approvals' as const, label: t('approvals.tabs.approvals') },
              { id: 'reports' as const, label: t('approvals.tabs.reports') },
              { id: 'watchlist' as const, label: t('approvals.tabs.watchlist') },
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
              <div className="inline-flex items-center rounded border border-hairline-border bg-panel-white p-0.5" role="group" aria-label={t('approvals.agencyAria')}>
                {[
                  { value: '', label: t('approvals.allAgencies') },
                  { value: 'FDA', label: 'FDA' },
                  { value: 'EMA', label: 'EMA' },
                  { value: 'NMPA', label: 'NMPA' },
                  { value: 'PMDA', label: 'PMDA' },
                ].map((opt) => (
                  <button
                    key={opt.value || 'all'}
                    type="button"
                    onClick={() => setAgency(opt.value)}
                    onMouseEnter={() =>
                      prefetchApprovals(queryClient, locale, {
                        agency: opt.value || undefined,
                        limit: 50,
                      })
                    }
                    onFocus={() =>
                      prefetchApprovals(queryClient, locale, {
                        agency: opt.value || undefined,
                        limit: 50,
                      })
                    }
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
                {t('approvals.totalRecords', { total: formatNumber(approvalsQuery.data?.total ?? 0, locale) })}
              </span>
            </div>

            {approvalsQuery.isLoading ? (
              <TableSkeleton rows={6} cols={5} />
            ) : approvalsQuery.isError ? (
              <ErrorState message={approvalsQuery.error.message} onRetry={() => void approvalsQuery.refetch()} />
            ) : !approvalsQuery.data || approvalsQuery.data.items.length === 0 ? (
              <EmptyState title={t('approvals.emptyTitle')} description={t('approvals.emptyDesc')} />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left border-collapse">
                  <thead className="bg-lab-canvas border-b border-hairline-border">
                    <tr>
                      <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted whitespace-nowrap">{t('approvals.columns.date')}</th>
                      <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted whitespace-nowrap">{t('approvals.columns.agency')}</th>
                      <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted whitespace-nowrap">{t('approvals.columns.drugName')}</th>
                      <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted whitespace-nowrap">{t('approvals.columns.indication')}</th>
                      <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted whitespace-nowrap">{t('approvals.columns.appNumber')}</th>
                      <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted text-right whitespace-nowrap">{t('approvals.columns.doc')}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-hairline-border">
                    {approvalsQuery.data.items.map((app) => {
                      const summaryText =
                        app.display_indication_summary ||
                        (locale === 'zh' ? app.zh_indication_summary || app.indication_summary : app.indication_summary);
                      return (
                      <tr key={app.id} className="hover:bg-lab-canvas">
                        <td className="px-4 py-2.5 font-mono text-[13px] text-slate-muted tabular-nums whitespace-nowrap">
                          {formatDate(app.approval_date, locale)}
                        </td>
                        <td className="px-4 py-2.5 text-[13px] font-semibold text-deep-teal whitespace-nowrap">
                          {app.agency}
                        </td>
                        <td className="px-4 py-2.5 whitespace-nowrap">
                          {app.drug_id ? (
                            <Link to={`/drugs/${app.drug_id}`} className="text-[13px] font-medium text-deep-teal hover:underline">
                              {app.brand_name || app.generic_name || t('approvals.drugFallback', { id: app.drug_id })}
                            </Link>
                          ) : (
                            <span className="text-[13px] text-slate-ink">{app.brand_name || app.generic_name || '—'}</span>
                          )}
                        </td>
                        <td className="px-4 py-2.5 text-[13px] text-slate-ink">
                          {app.approval_type ? `${app.approval_type}: ` : ''}
                          {summaryText ?? '—'}
                        </td>
                        <td className="px-4 py-2.5 font-mono text-[13px] text-slate-muted whitespace-nowrap">
                          {app.application_number}
                        </td>
                        <td className="px-4 py-2.5 text-right whitespace-nowrap">
                          {app.source_url ? (
                            <a href={app.source_url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-[13px] text-deep-teal hover:underline">
                              <span>{t('common.view')}</span>
                              <ExternalLink className="w-3.5 h-3.5" strokeWidth={1.5} />
                            </a>
                          ) : (
                            '—'
                          )}
                        </td>
                      </tr>
                      );
                    })}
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
              <h2 className="text-[16px] leading-[24px] font-semibold text-slate-ink">{t('approvals.reports.periodTitle')}</h2>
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
                    {t('approvals.reports.lastDays', { days: d })}
                  </button>
                ))}
              </div>
              <p className="text-[13px] text-slate-muted">
                {t('approvals.reports.hint', { days: reportDays, lang: locale })}
              </p>
            </div>

            <div className="lg:col-span-8 bg-panel-white border border-hairline-border rounded-lg p-5 flex flex-col gap-3">
              <h2 className="text-[16px] leading-[24px] font-semibold text-slate-ink">
                {t('approvals.reports.previewTitle', { days: reportDays })}
              </h2>
              <div className="p-4 rounded bg-lab-canvas border border-hairline-border text-[13px] text-slate-ink flex flex-col gap-2">
                <p className="font-semibold">{t('approvals.reports.sec1Title')}</p>
                <p className="text-slate-muted">{t('approvals.reports.sec1Desc')}</p>
                <p className="font-semibold mt-2">{t('approvals.reports.sec2Title')}</p>
                <p className="text-slate-muted">{t('approvals.reports.sec2Desc')}</p>
              </div>
            </div>
          </section>
        ) : null}

        {/* TAB 3: Pharma Watchlist */}
        {activeTab === 'watchlist' ? (
          <section className="bg-panel-white border border-hairline-border rounded-lg overflow-hidden">
            <div className="px-4 py-3 border-b border-hairline-border bg-light-surface-variant flex flex-wrap items-center justify-between gap-3">
              <h2 className="text-[16px] leading-[24px] font-semibold text-slate-ink">{t('approvals.watchlist.title')}</h2>
              <select
                id="watchlist-market-filter"
                name="market_filter"
                aria-label={t('approvals.watchlist.marketAria')}
                value={marketFilter}
                onChange={(e) => setMarketFilter(e.target.value)}
                className="rounded border border-hairline-border bg-panel-white py-1 pl-2.5 pr-8 text-[13px] text-slate-ink focus:border-deep-teal focus:outline-none"
              >
                <option value="ALL">{t('approvals.watchlist.allMarkets')}</option>
                <option value="US">{t('approvals.watchlist.usMarket')}</option>
                <option value="EUJP">{t('approvals.watchlist.eujpMarket')}</option>
                <option value="HKCN">{t('approvals.watchlist.hkcnMarket')}</option>
              </select>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse">
                <thead className="bg-lab-canvas border-b border-hairline-border">
                  <tr>
                    <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">{t('approvals.watchlist.columns.company')}</th>
                    <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">{t('approvals.watchlist.columns.code')}</th>
                    <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">{t('approvals.watchlist.columns.channel')}</th>
                    <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">{t('approvals.watchlist.columns.status')}</th>
                    <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted text-right">{t('approvals.watchlist.columns.lastSync')}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-hairline-border">
                  {watchlist.map((row) => (
                    <tr key={row.code} className="hover:bg-lab-canvas">
                      <td className="px-4 py-2.5 text-[13px] font-medium text-slate-ink">{row.name}</td>
                      <td className="px-4 py-2.5 font-mono text-[13px] text-slate-muted">{row.code}</td>
                      <td className="px-4 py-2.5 text-[13px] text-slate-ink">{row.channel}</td>
                      <td className="px-4 py-2.5">
                        <StatusBadge
                          label={row.status}
                          variant={row.isAlert ? 'warning' : 'teal'}
                        />
                      </td>
                      <td className="px-4 py-2.5 text-right font-mono text-[13px] text-slate-muted tabular-nums">
                        {formatDate(row.date, locale)}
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
