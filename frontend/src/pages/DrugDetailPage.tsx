import { ArrowLeft, ExternalLink, FileDown } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { Link, useParams } from 'react-router-dom';
import { buildQueryUrl } from '../api/client';
import { WorkbenchLayout } from '../components/layout/WorkbenchLayout';
import {
  EmptyState,
  ErrorState,
  StatusBadge,
  TableSkeleton,
} from '../components/ui/AsyncState';
import { getPhaseVariant } from '../components/ui/statusVariants';
import { useDrugDetail } from '../hooks/usePharmQueries';
import { formatDate, formatNumber, getModalityLabel, getOverallStatusLabel, getPhaseLabel, getReviewStatusLabel } from '../i18n/formatters';
import { useLocale } from '../i18n/localeContext';

export function DrugDetailPage() {
  const { t } = useTranslation();
  const { locale } = useLocale();
  const { drugId } = useParams<{ drugId: string }>();
  const parsedId = drugId ? Number(drugId) : NaN;
  const validId = Number.isFinite(parsedId) && parsedId > 0 ? parsedId : null;

  const detailQuery = useDrugDetail(validId);
  const drug = detailQuery.data;
  const displayName = drug ? (drug.display_name || drug.canonical_name) : t('drugDetail.defaultTitle');
  const displayDescription = drug ? (drug.display_description || drug.description) : null;

  return (
    <WorkbenchLayout
      title={displayName}
      subtitle={t('drugDetail.subtitle')}
      actions={
        validId ? (
          <a
            href={buildQueryUrl(`/api/v1/drugs/${validId}/export.md`, { lang: locale })}
            download
            className="inline-flex items-center gap-1.5 bg-deep-teal text-on-deep-teal px-3 py-1.5 rounded border border-deep-teal text-[13px] font-medium hover:bg-primary-40 transition-colors duration-150 ease-out"
          >
            <FileDown className="w-4 h-4" strokeWidth={1.5} />
            <span>{t('drugDetail.downloadMd')}</span>
          </a>
        ) : null
      }
    >
      <main className="p-4 lg:p-6 max-w-6xl w-full mx-auto flex flex-col gap-5">
        <div>
          <Link to="/drugs" className="inline-flex items-center gap-1 text-[13px] font-medium text-deep-teal hover:underline">
            <ArrowLeft className="w-4 h-4" strokeWidth={1.5} />
            <span>{t('drugDetail.backToDrugs')}</span>
          </Link>
        </div>

        {validId === null ? (
          <div className="bg-panel-white border border-hairline-border rounded-lg">
            <ErrorState title={t('drugDetail.invalidTitle')} message={t('drugDetail.invalidMessage')} />
          </div>
        ) : detailQuery.isLoading ? (
          <div className="bg-panel-white border border-hairline-border rounded-lg">
            <TableSkeleton rows={8} cols={4} />
          </div>
        ) : detailQuery.isError ? (
          <div className="bg-panel-white border border-hairline-border rounded-lg">
            <ErrorState message={detailQuery.error.message} onRetry={() => void detailQuery.refetch()} />
          </div>
        ) : !drug ? (
          <div className="bg-panel-white border border-hairline-border rounded-lg">
            <EmptyState title={t('drugDetail.notFound')} />
          </div>
        ) : (
          <>
            {/* Drug Identity Header Panel */}
            <section className="bg-panel-white border border-hairline-border rounded-lg p-5 flex flex-col gap-4">
              <div className="flex flex-col md:flex-row md:items-start justify-between gap-4">
                <div>
                  <h2 className="text-[20px] leading-[28px] font-semibold text-slate-ink">
                    {displayName}
                  </h2>
                  {displayName !== drug.canonical_name ? (
                    <p className="text-[13px] text-slate-muted mt-0.5">{drug.canonical_name}</p>
                  ) : null}
                  <p className="text-[14px] text-slate-muted mt-1">
                    {drug.inn_name ?? t('drugDetail.noInn')} · {getModalityLabel(t, drug.modality)}
                  </p>
                  {displayDescription ? (
                    <p className="text-[13px] text-slate-ink mt-2 leading-relaxed">{displayDescription}</p>
                  ) : null}
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <StatusBadge
                    label={t('drugDetail.highestPhase', { phase: getPhaseLabel(t, drug.highest_phase) })}
                    variant={getPhaseVariant(drug.highest_phase)}
                  />
                  <StatusBadge label={t('drugDetail.review', { status: getReviewStatusLabel(t, drug.review_status) })} variant="neutral" />
                </div>
              </div>

              <dl className="grid grid-cols-2 sm:grid-cols-4 border-t border-hairline-border pt-4 gap-4">
                <div>
                  <dt className="text-[12px] text-slate-muted">{t('drugDetail.chemblId')}</dt>
                  <dd className="font-mono text-[13px] font-medium text-slate-ink mt-0.5">
                    {drug.chembl_id ?? '—'}
                  </dd>
                </div>
                <div>
                  <dt className="text-[12px] text-slate-muted">{t('drugDetail.fdaUnii')}</dt>
                  <dd className="font-mono text-[13px] font-medium text-slate-ink mt-0.5">
                    {drug.fda_unii ?? '—'}
                  </dd>
                </div>
                <div>
                  <dt className="text-[12px] text-slate-muted">{t('drugDetail.pubchemCid')}</dt>
                  <dd className="font-mono text-[13px] font-medium text-slate-ink tabular-nums mt-0.5">
                    {drug.pubchem_cid ?? '—'}
                  </dd>
                </div>
                <div>
                  <dt className="text-[12px] text-slate-muted">{t('drugDetail.totalTrials')}</dt>
                  <dd className="font-mono text-[13px] font-medium text-slate-ink tabular-nums mt-0.5">
                    {formatNumber(drug.trial_count, locale)}
                  </dd>
                </div>
              </dl>
            </section>

            {/* Targets & Aliases */}
            <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
              <section className="lg:col-span-7 bg-panel-white border border-hairline-border rounded-lg overflow-hidden">
                <div className="px-4 py-3 border-b border-hairline-border bg-light-surface-variant flex items-center justify-between">
                  <h2 className="text-[16px] leading-[24px] font-semibold text-slate-ink">
                    {t('drugDetail.targetsSection', { count: drug.targets.length })}
                  </h2>
                  <Link to="/targets" className="text-[13px] font-medium text-deep-teal hover:underline">
                    {t('drugDetail.targetsHeatmap')}
                  </Link>
                </div>
                {drug.targets.length === 0 ? (
                  <EmptyState title={t('drugDetail.noTargets')} />
                ) : (
                  <div className="divide-y divide-hairline-border">
                    {drug.targets.map((tgt) => (
                      <div key={tgt.id} className="p-4 flex flex-col gap-1">
                        <div className="flex items-center justify-between">
                          <span className="text-[14px] font-semibold text-deep-teal">{tgt.hgnc_symbol}</span>
                          <span className="font-mono text-[12px] text-slate-muted">{tgt.uniprot_accession ?? '—'}</span>
                        </div>
                        <div className="text-[13px] text-slate-ink">{tgt.name ?? '—'}</div>
                        <p className="text-[13px] text-slate-muted">
                          {tgt.action_type ?? '—'} · {tgt.mechanism_of_action ?? t('drugDetail.noMoa')}
                        </p>
                      </div>
                    ))}
                  </div>
                )}
              </section>

              <section className="lg:col-span-5 bg-panel-white border border-hairline-border rounded-lg overflow-hidden">
                <div className="px-4 py-3 border-b border-hairline-border bg-light-surface-variant">
                  <h2 className="text-[16px] leading-[24px] font-semibold text-slate-ink">
                    {t('drugDetail.aliasesSection', { count: drug.aliases.length })}
                  </h2>
                </div>
                {drug.aliases.length === 0 ? (
                  <EmptyState title={t('drugDetail.noAliases')} />
                ) : (
                  <table className="w-full text-left border-collapse">
                    <thead className="bg-lab-canvas border-b border-hairline-border">
                      <tr>
                        <th scope="col" className="px-4 py-2 text-[12px] font-medium text-slate-muted">{t('drugDetail.aliasName')}</th>
                        <th scope="col" className="px-4 py-2 text-[12px] font-medium text-slate-muted text-right">{t('drugDetail.aliasType')}</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-hairline-border">
                      {drug.aliases.map((al, idx) => (
                        <tr key={`${al.alias}-${idx}`}>
                          <td className="px-4 py-2.5 text-[13px] font-medium text-slate-ink">{al.alias}</td>
                          <td className="px-4 py-2.5 text-[12px] text-slate-muted text-right">{al.alias_type}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </section>
            </div>

            {/* Regulatory Approvals */}
            <section className="bg-panel-white border border-hairline-border rounded-lg overflow-hidden">
              <div className="px-4 py-3 border-b border-hairline-border bg-light-surface-variant flex items-center justify-between">
                <h2 className="text-[16px] leading-[24px] font-semibold text-slate-ink">
                  {t('drugDetail.approvalsSection', { count: drug.approvals.length })}
                </h2>
                <Link to="/approvals" className="text-[13px] font-medium text-deep-teal hover:underline">
                  {t('drugDetail.approvalsLink')}
                </Link>
              </div>
              {drug.approvals.length === 0 ? (
                <EmptyState title={t('drugDetail.noApprovals')} />
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left border-collapse">
                    <thead className="bg-lab-canvas border-b border-hairline-border">
                      <tr>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">{t('drugDetail.agency')}</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">{t('drugDetail.appNumber')}</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">{t('drugDetail.approvalDate')}</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">{t('drugDetail.brandName')}</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">{t('drugDetail.approvalType')}</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted text-right">{t('common.officialDoc')}</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-hairline-border">
                      {drug.approvals.map((app, idx) => (
                        <tr key={`${app.application_number}-${idx}`} className="hover:bg-lab-canvas">
                          <td className="px-4 py-2.5 text-[13px] font-semibold text-slate-ink">{app.agency}</td>
                          <td className="px-4 py-2.5 font-mono text-[13px] text-slate-ink">
                            {app.application_number} {app.submission_number ? `(S${app.submission_number})` : ''}
                          </td>
                          <td className="px-4 py-2.5 font-mono text-[13px] text-slate-muted tabular-nums">
                            {formatDate(app.approval_date, locale)}
                          </td>
                          <td className="px-4 py-2.5 text-[13px] text-slate-ink">{app.brand_name ?? '—'}</td>
                          <td className="px-4 py-2.5 text-[13px] text-slate-muted">
                            {app.approval_type || '—'}
                          </td>
                          <td className="px-4 py-2.5 text-right">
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
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>

            {/* Linked Trials */}
            <section className="bg-panel-white border border-hairline-border rounded-lg overflow-hidden">
              <div className="px-4 py-3 border-b border-hairline-border bg-light-surface-variant">
                <h2 className="text-[16px] leading-[24px] font-semibold text-slate-ink">
                  {t('drugDetail.trialsSection', { count: drug.trials.length })}
                </h2>
              </div>
              {drug.trials.length === 0 ? (
                <EmptyState title={t('drugDetail.noTrials')} />
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left border-collapse">
                    <thead className="bg-lab-canvas border-b border-hairline-border">
                      <tr>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">{t('drugDetail.nctId')}</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">{t('drugDetail.phase')}</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">{t('drugDetail.status')}</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">{t('drugDetail.lastUpdated')}</th>
                        <th scope="col" className="px-4 py-2.5 text-[12px] font-medium text-slate-muted">{t('drugDetail.trialTitle')}</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-hairline-border">
                      {drug.trials.map((tr) => (
                        <tr key={tr.nct_id} className="hover:bg-lab-canvas">
                          <td className="px-4 py-2.5 font-mono text-[13px]">
                            <Link to={`/trials?nct=${tr.nct_id}`} className="text-deep-teal hover:underline font-medium">
                              {tr.nct_id}
                            </Link>
                          </td>
                          <td className="px-4 py-2.5 text-[13px]">{tr.phase ?? '—'}</td>
                          <td className="px-4 py-2.5 text-[13px]">{getOverallStatusLabel(t, tr.overall_status)}</td>
                          <td className="px-4 py-2.5 font-mono text-[13px] text-slate-muted tabular-nums">
                            {formatDate(tr.last_update_posted_date, locale)}
                          </td>
                          <td className="px-4 py-2.5 text-[13px] text-slate-ink">
                            {tr.display_title || tr.brief_title}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>

            {/* Linked Evidence */}
            <section className="bg-panel-white border border-hairline-border rounded-lg overflow-hidden">
              <div className="px-4 py-3 border-b border-hairline-border bg-light-surface-variant">
                <h2 className="text-[16px] leading-[24px] font-semibold text-slate-ink">
                  {t('drugDetail.evidenceSection', { count: drug.evidence_docs.length })}
                </h2>
              </div>
              {drug.evidence_docs.length === 0 ? (
                <EmptyState title={t('drugDetail.noEvidence')} />
              ) : (
                <ul className="divide-y divide-hairline-border">
                  {drug.evidence_docs.map((doc) => {
                    const docTitle = doc.display_title || doc.title;
                    return (
                    <li key={doc.id} className="p-4 flex flex-col gap-1">
                      <div className="flex flex-wrap items-center gap-2 text-[12px] text-slate-muted">
                        <StatusBadge label={doc.evidence_tier} variant="teal" />
                        {doc.is_preprint ? <StatusBadge label={t('common.preprint')} variant="warning" /> : null}
                        <span>{doc.source_name}</span>
                        <span className="font-mono">{doc.external_id}</span>
                      </div>
                      {doc.url ? (
                        <a href={doc.url} target="_blank" rel="noopener noreferrer" className="text-[14px] font-medium text-deep-teal hover:underline">
                          {docTitle}
                        </a>
                      ) : (
                        <span className="text-[14px] font-medium text-slate-ink">{docTitle}</span>
                      )}
                    </li>
                    );
                  })}
                </ul>
              )}
            </section>
          </>
        )}
      </main>
    </WorkbenchLayout>
  );
}
