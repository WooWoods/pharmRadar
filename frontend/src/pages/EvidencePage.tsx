import { ExternalLink, Search } from 'lucide-react';
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';
import { WorkbenchLayout } from '../components/layout/WorkbenchLayout';
import { EmptyState, ErrorState, StatusBadge, TableSkeleton } from '../components/ui/AsyncState';
import { useClinicalResults, useEvidence } from '../hooks/usePharmQueries';
import { formatDate, formatNumber, getDocTypeLabel } from '../i18n/formatters';
import { useLocale } from '../i18n/localeContext';
import type { EvidenceDocOut } from '../types/api';

export function EvidencePage() {
  const { t } = useTranslation();
  const { locale } = useLocale();
  const [rawSearch, setRawSearch] = useState('');
  const [debouncedQ, setDebouncedQ] = useState('');
  const [isComposing, setIsComposing] = useState(false);
  const [docType, setDocType] = useState('');
  const [preprintFilter, setPreprintFilter] = useState<'ALL' | 'ONLY' | 'EXCLUDE'>('ALL');
  const [selectedDocId, setSelectedDocId] = useState<number | null>(null);

  useEffect(() => {
    if (isComposing) return;
    const timer = window.setTimeout(() => setDebouncedQ(rawSearch.trim()), 240);
    return () => window.clearTimeout(timer);
  }, [rawSearch, isComposing]);

  const isPreprintParam =
    preprintFilter === 'ALL' ? undefined : preprintFilter === 'ONLY';

  const evidenceQuery = useEvidence({
    q: debouncedQ || undefined,
    docType: docType || undefined,
    isPreprint: isPreprintParam,
    limit: 30,
  });
  const resultsQuery = useClinicalResults(30);

  const docs = evidenceQuery.data?.items ?? [];
  const selectedDoc: EvidenceDocOut | null =
    docs.find((d) => d.id === selectedDocId) ?? docs[0] ?? null;

  const resolveTitle = (doc: EvidenceDocOut) =>
    doc.display_title || (locale === 'zh' ? doc.zh_title || doc.title : doc.en_title || doc.title);

  const resolveSummary = (doc: EvidenceDocOut) =>
    doc.display_summary || (locale === 'zh' ? doc.zh_summary : doc.en_summary) || null;

  return (
    <WorkbenchLayout
      title={t('evidence.title')}
      subtitle={t('evidence.subtitle')}
    >
      {/* Filter Strip */}
      <div className="bg-panel-white border-b border-hairline-border px-4 lg:px-6 py-3 flex flex-wrap items-center gap-3">
        <div className="relative flex-1 min-w-[220px] max-w-md">
          <Search className="w-4 h-4 text-slate-muted absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" strokeWidth={1.5} />
          <input
            id="evidence-search"
            name="evidence_search"
            type="search"
            aria-label={t('evidence.searchAria')}
            value={rawSearch}
            onChange={(e) => setRawSearch(e.target.value)}
            onCompositionStart={() => setIsComposing(true)}
            onCompositionEnd={(e) => {
              setIsComposing(false);
              setDebouncedQ(e.currentTarget.value.trim());
            }}
            placeholder={t('evidence.searchPlaceholder')}
            className="w-full pl-9 pr-3 py-1.5 rounded border border-hairline-border bg-lab-canvas text-[13px] text-slate-ink placeholder:text-slate-muted focus:border-deep-teal focus:outline-none"
          />
        </div>

        <select
          id="evidence-doc-type"
          name="doc_type"
          aria-label={t('evidence.docTypeAria')}
          value={docType}
          onChange={(e) => setDocType(e.target.value)}
          className="rounded border border-hairline-border bg-lab-canvas py-1.5 pl-3 pr-8 text-[13px] text-slate-ink focus:border-deep-teal focus:outline-none"
        >
          <option value="">{t('evidence.allDocTypes')}</option>
          <option value="PUBMED">{t('enums.docType.PUBMED')}</option>
          <option value="PREPRINT">{t('enums.docType.PREPRINT')} (PREPRINT)</option>
          <option value="SEC_FILING">{t('enums.docType.SEC_FILING')} (SEC_FILING)</option>
          <option value="HKEX_FILING">{t('enums.docType.HKEX_FILING')} (HKEX_FILING)</option>
          <option value="CONFERENCE">{t('enums.docType.CONFERENCE')} (CONFERENCE)</option>
          <option value="WECHAT_NEWS">{t('enums.docType.WECHAT_NEWS')} (WECHAT_NEWS)</option>
          <option value="REGULATORY">{t('enums.docType.REGULATORY')} (REGULATORY)</option>
          <option value="PATENT">{t('enums.docType.PATENT')} (PATENT)</option>
        </select>

        <div className="inline-flex items-center rounded border border-hairline-border bg-lab-canvas p-0.5" role="group" aria-label={t('evidence.preprintAria')}>
          {[
            { id: 'ALL' as const, label: t('common.all') },
            { id: 'EXCLUDE' as const, label: t('evidence.peerPublished') },
            { id: 'ONLY' as const, label: t('evidence.preprintOnly') },
          ].map((opt) => (
            <button
              key={opt.id}
              type="button"
              onClick={() => setPreprintFilter(opt.id)}
              className={`px-2.5 py-1 rounded-sm text-[12px] font-medium ${
                preprintFilter === opt.id
                  ? 'bg-panel-white text-slate-ink border border-hairline-border'
                  : 'text-slate-muted hover:text-slate-ink'
              }`}
            >
              {opt.label}
            </button>
          ))}
        </div>

        <span className="text-[12px] text-slate-muted tabular-nums ml-auto">
          {t('evidence.matchedCount', { count: formatNumber(evidenceQuery.data?.total ?? 0, locale) })}
        </span>
      </div>

      {/* 50/50 Split Screen */}
      <div className="flex-1 grid grid-cols-1 xl:grid-cols-12 min-h-0">
        {/* Left: Literature List + Clinical Results Table */}
        <section className="xl:col-span-6 p-4 lg:p-6 flex flex-col gap-5 border-b xl:border-b-0 xl:border-r border-hairline-border bg-lab-canvas">
          <div className="bg-panel-white border border-hairline-border rounded-lg overflow-hidden">
            <div className="px-4 py-3 border-b border-hairline-border bg-light-surface-variant flex items-center justify-between">
              <h2 className="text-[14px] font-semibold text-slate-ink">{t('evidence.listTitle')}</h2>
              <span className="text-[12px] text-slate-muted">{t('evidence.listHint')}</span>
            </div>

            {evidenceQuery.isLoading ? (
              <TableSkeleton rows={5} cols={3} />
            ) : evidenceQuery.isError ? (
              <ErrorState message={evidenceQuery.error.message} onRetry={() => void evidenceQuery.refetch()} />
            ) : docs.length === 0 ? (
              <EmptyState title={t('evidence.emptyTitle')} />
            ) : (
              <ul className="divide-y divide-hairline-border max-h-[380px] overflow-y-auto">
                {docs.map((doc) => {
                  const active = selectedDoc?.id === doc.id;
                  return (
                    <li
                      key={doc.id}
                      onClick={() => setSelectedDocId(doc.id)}
                      className={`p-3.5 cursor-pointer transition-colors duration-150 ease-out ${
                        active ? 'bg-light-primary-container' : 'hover:bg-lab-canvas'
                      }`}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2 mb-1">
                        <div className="flex items-center gap-2">
                          <StatusBadge label={doc.evidence_tier} variant="teal" />
                          {doc.is_preprint ? <StatusBadge label={t('common.preprint')} variant="warning" /> : null}
                          <span className="text-[12px] text-slate-muted">{doc.source_name}</span>
                        </div>
                        <span className="font-mono text-[12px] text-slate-muted tabular-nums">
                          {doc.external_id}
                        </span>
                      </div>
                      <p className="text-[13px] font-medium text-slate-ink line-clamp-2">
                        {resolveTitle(doc)}
                      </p>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>

          <div className="bg-panel-white border border-hairline-border rounded-lg overflow-hidden">
            <div className="px-4 py-3 border-b border-hairline-border bg-light-surface-variant flex items-center justify-between">
              <h2 className="text-[14px] font-semibold text-slate-ink">{t('evidence.endpointsTitle')}</h2>
              <span className="font-mono text-[12px] text-slate-muted">tabular-nums</span>
            </div>

            {resultsQuery.isLoading ? (
              <TableSkeleton rows={4} cols={4} />
            ) : resultsQuery.isError ? (
              <ErrorState message={resultsQuery.error.message} onRetry={() => void resultsQuery.refetch()} />
            ) : !resultsQuery.data || resultsQuery.data.items.length === 0 ? (
              <EmptyState title={t('evidence.noEndpoints')} />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left border-collapse">
                  <thead className="bg-lab-canvas border-b border-hairline-border">
                    <tr>
                      <th scope="col" className="px-3 py-2 text-[12px] font-medium text-slate-muted">{t('evidence.endpointsColumns.nct')}</th>
                      <th scope="col" className="px-3 py-2 text-[12px] font-medium text-slate-muted">{t('evidence.endpointsColumns.type')}</th>
                      <th scope="col" className="px-3 py-2 text-[12px] font-medium text-slate-muted text-right">{t('evidence.endpointsColumns.value')}</th>
                      <th scope="col" className="px-3 py-2 text-[12px] font-medium text-slate-muted text-right">{t('evidence.endpointsColumns.hrP')}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-hairline-border">
                    {resultsQuery.data.items.map((res) => (
                      <tr key={res.id} className="hover:bg-lab-canvas">
                        <td className="px-3 py-2 font-mono text-[12px]">
                          <Link to={`/trials?nct=${res.nct_id}`} className="text-deep-teal hover:underline">
                            {res.nct_id}
                          </Link>
                        </td>
                        <td className="px-3 py-2 text-[13px] font-medium text-slate-ink">
                          {res.endpoint_type}
                        </td>
                        <td className="px-3 py-2 text-right font-mono text-[13px] tabular-nums">
                          {res.metric_value ?? '—'} {res.unit ?? ''}
                        </td>
                        <td className="px-3 py-2 text-right font-mono text-[12px] text-slate-muted tabular-nums">
                          {res.hazard_ratio ? `HR ${res.hazard_ratio}` : '—'}
                          {res.p_value ? ` · p=${res.p_value}` : ''}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </section>

        {/* Right: Document Detail & Provenance */}
        <section className="xl:col-span-6 p-4 lg:p-6 flex flex-col gap-4 bg-panel-white">
          <div className="flex items-center justify-between border-b border-hairline-border pb-3">
            <h2 className="text-[14px] font-semibold text-slate-ink">{t('evidence.detailTitle')}</h2>
            {selectedDoc?.url ? (
              <a
                href={selectedDoc.url}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1 text-[13px] font-medium text-deep-teal hover:underline"
              >
                <span>{t('common.viewOriginal')}</span>
                <ExternalLink className="w-3.5 h-3.5" strokeWidth={1.5} />
              </a>
            ) : null}
          </div>

          {selectedDoc ? (
            <article className="flex flex-col gap-4">
              <div className="flex flex-wrap items-center gap-2">
                <StatusBadge label={selectedDoc.evidence_tier} variant="teal" />
                <StatusBadge label={getDocTypeLabel(t, selectedDoc.doc_type)} variant="neutral" />
                {selectedDoc.is_preprint ? <StatusBadge label={t('common.preprint')} variant="warning" /> : null}
                <span className="font-mono text-[12px] text-slate-muted">{selectedDoc.external_id}</span>
                {selectedDoc.published_at ? (
                  <span className="font-mono text-[12px] text-slate-muted tabular-nums">
                    {formatDate(selectedDoc.published_at, locale)}
                  </span>
                ) : null}
              </div>

              <div>
                <h3 className="text-[16px] leading-[24px] font-semibold text-slate-ink">
                  {resolveTitle(selectedDoc)}
                </h3>
                {resolveTitle(selectedDoc) !== selectedDoc.title ? (
                  <p className="text-[13px] text-slate-muted mt-1">{selectedDoc.title}</p>
                ) : null}
              </div>

              {resolveSummary(selectedDoc) ? (
                <div className="p-4 rounded bg-light-primary-container border border-primary-90 flex flex-col gap-1">
                  <span className="text-[12px] font-semibold text-light-on-primary-container">{t('evidence.summaryLabel')}</span>
                  <p className="text-[13px] text-primary-20 leading-relaxed">{resolveSummary(selectedDoc)}</p>
                </div>
              ) : null}

              <div className="p-4 rounded bg-lab-canvas border border-hairline-border flex flex-col gap-1.5">
                <span className="text-[12px] font-semibold text-slate-muted">{t('evidence.abstractLabel')}</span>
                <p className="text-[13px] text-slate-ink leading-relaxed whitespace-pre-line">
                  {selectedDoc.abstract || t('evidence.noAbstract')}
                </p>
              </div>
            </article>
          ) : (
            <EmptyState title={t('evidence.unselectedTitle')} description={t('evidence.unselectedDesc')} />
          )}
        </section>
      </div>
    </WorkbenchLayout>
  );
}
