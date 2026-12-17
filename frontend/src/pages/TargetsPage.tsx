import { useQueryClient } from '@tanstack/react-query';
import { ExternalLink, Search, ShieldAlert } from 'lucide-react';
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';
import { WorkbenchLayout } from '../components/layout/WorkbenchLayout';
import { EmptyState, ErrorState, StatusBadge, TableSkeleton } from '../components/ui/AsyncState';
import type { BadgeVariant } from '../components/ui/statusVariants';
import { prefetchTargets, useTargets } from '../hooks/usePharmQueries';
import { formatNumber, getModalityLabel, getPhaseLabel } from '../i18n/formatters';
import { useLocale } from '../i18n/localeContext';
import type { TargetSummary } from '../types/api';

const TRACTABILITY_IDS = ['ALL', 'SM', 'AB', 'PR', 'OC'] as const;

function getTractabilityBadge(code: string, tier: string | null | undefined) {
  if (!tier) return null;
  const variant: BadgeVariant =
    tier === 'Approved Drug' ? 'teal' : tier === 'Clinical' ? 'info' : 'neutral';
  return <StatusBadge key={code} label={`${code}: ${tier}`} variant={variant} />;
}

function getTtdStatusVariant(status: string | null | undefined): BadgeVariant {
  if (!status) return 'neutral';
  if (status === 'Approved') return 'teal';
  if (status === 'Clinical Trial') return 'info';
  if (status === 'Patented') return 'warning';
  if (status === 'Discontinued') return 'error';
  return 'neutral';
}

function formatScore(score: number | null | undefined): string {
  if (score === null || score === undefined) return '—';
  return score.toFixed(3);
}

export function TargetsPage() {
  const { t } = useTranslation();
  const { locale } = useLocale();
  const queryClient = useQueryClient();
  const [searchText, setSearchText] = useState('');
  const [tractability, setTractability] = useState<string>('ALL');
  const [enrichedOnly, setEnrichedOnly] = useState(false);
  const [selectedId, setSelectedId] = useState<number | null>(null);

  const { data, isLoading, isError, isSuccess, error, refetch } = useTargets({
    q: searchText.trim() || undefined,
    tractability,
    enrichedOnly,
    limit: 50,
  });

  useEffect(() => {
    if (!isSuccess) return;
    let idleId: number | null = null;
    const prewarm = () => {
      for (const id of TRACTABILITY_IDS) {
        if (id === tractability) continue;
        prefetchTargets(queryClient, locale, {
          q: searchText.trim() || undefined,
          tractability: id,
          enrichedOnly,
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
  }, [isSuccess, queryClient, locale, searchText, tractability, enrichedOnly]);

  const items = data?.items ?? [];
  const selectedTarget: TargetSummary | null =
    items.find((item) => item.id === selectedId) ?? items[0] ?? null;

  return (
    <WorkbenchLayout
      title={t('targets.title')}
      subtitle={t('targets.subtitle')}
      actions={
        <div className="hidden xl:flex items-center gap-2 text-[12px] text-slate-muted font-mono">
          <span>{t('targets.totalTargets')}</span>
          <span className="px-2 py-0.5 rounded bg-lab-canvas border border-hairline-border text-slate-ink">
            {data?.total !== undefined ? formatNumber(data.total, locale) : '—'}
          </span>
        </div>
      }
    >
      {/* Filter Bar */}
      <div className="bg-panel-white border-b border-hairline-border px-4 lg:px-6 py-3 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <div className="relative">
            <Search
              className="w-4 h-4 text-slate-muted absolute left-2.5 top-1/2 -translate-y-1/2"
              strokeWidth={1.5}
            />
            <input
              id="targets-search"
              name="targets_search"
              type="text"
              value={searchText}
              onChange={(e) => setSearchText(e.target.value)}
              placeholder={t('targets.searchPlaceholder')}
              aria-label={t('targets.searchAria')}
              className="w-64 pl-8 pr-3 py-1.5 rounded border border-hairline-border bg-lab-canvas text-[13px] text-slate-ink placeholder:text-slate-muted focus:outline-none focus:ring-2 focus:ring-deep-teal"
            />
          </div>

          <div
            className="inline-flex flex-wrap items-center rounded border border-hairline-border bg-lab-canvas p-0.5 gap-0.5"
            role="group"
            aria-label={t('targets.tractabilityAria')}
          >
            {TRACTABILITY_IDS.map((id) => (
              <button
                key={id}
                type="button"
                onClick={() => setTractability(id)}
                onMouseEnter={() =>
                  prefetchTargets(queryClient, locale, {
                    q: searchText.trim() || undefined,
                    tractability: id,
                    enrichedOnly,
                    limit: 50,
                  })
                }
                onFocus={() =>
                  prefetchTargets(queryClient, locale, {
                    q: searchText.trim() || undefined,
                    tractability: id,
                    enrichedOnly,
                    limit: 50,
                  })
                }
                className={`px-2.5 py-1 rounded-sm text-[12px] font-medium transition-colors duration-150 ease-out ${
                  tractability === id
                    ? 'bg-deep-teal text-on-deep-teal'
                    : 'text-slate-muted hover:text-slate-ink'
                }`}
              >
                {t(`targets.filters.${id}`)}
              </button>
            ))}
          </div>

          <label className="inline-flex items-center gap-2 text-[13px] text-slate-ink cursor-pointer select-none">
            <input
              id="targets-enriched-only"
              name="enriched_only"
              type="checkbox"
              checked={enrichedOnly}
              onChange={(e) => setEnrichedOnly(e.target.checked)}
              className="rounded border-hairline-border text-deep-teal focus:ring-deep-teal"
            />
            <span>{t('targets.enrichedOnly')}</span>
          </label>
        </div>

        <span className="text-[12px] text-slate-muted">
          {t('targets.hint')}
        </span>
      </div>

      {/* Split Workspace */}
      <div className="flex-1 flex flex-col xl:flex-row min-h-0">
        <main className="flex-1 min-w-0 p-4 lg:p-6">
          <section className="bg-panel-white border border-hairline-border rounded-lg overflow-hidden">
            <div className="px-4 py-3 border-b border-hairline-border bg-light-surface-variant flex items-center justify-between">
              <h2 className="text-[14px] font-semibold text-slate-ink">{t('targets.listTitle')}</h2>
              <span className="font-mono text-[12px] text-slate-muted tabular-nums">
                {t('targets.shownCount', {
                  shown: formatNumber(items.length, locale),
                  total: formatNumber(data?.total ?? 0, locale),
                })}
              </span>
            </div>

            {isLoading ? (
              <TableSkeleton rows={6} cols={6} />
            ) : isError ? (
              <ErrorState
                message={error instanceof Error ? error.message : t('targets.loadError')}
                onRetry={() => void refetch()}
              />
            ) : items.length === 0 ? (
              <EmptyState
                title={t('targets.emptyTitle')}
                description={t('targets.emptyDesc')}
              />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left border-collapse">
                  <thead className="bg-lab-canvas border-b border-hairline-border">
                    <tr>
                      <th scope="col" className="px-2.5 py-2.5 text-[12px] font-medium text-slate-muted whitespace-nowrap">
                        {t('targets.columns.target')}
                      </th>
                      <th scope="col" className="px-2.5 py-2.5 text-[12px] font-medium text-slate-muted whitespace-nowrap text-right">
                        {t('targets.columns.pipelines')}
                      </th>
                      <th scope="col" className="px-2.5 py-2.5 text-[12px] font-medium text-slate-muted whitespace-nowrap">
                        {t('targets.columns.otScore')}
                      </th>
                      <th scope="col" className="px-2.5 py-2.5 text-[12px] font-medium text-slate-muted whitespace-nowrap">
                        {t('targets.columns.tractability')}
                      </th>
                      <th scope="col" className="px-2.5 py-2.5 text-[12px] font-medium text-slate-muted whitespace-nowrap">
                        {t('targets.columns.ttdStage')}
                      </th>
                      <th scope="col" className="px-2.5 py-2.5 text-[12px] font-medium text-slate-muted whitespace-nowrap text-right">
                        {t('targets.columns.risk')}
                      </th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-hairline-border">
                    {items.map((tgt) => {
                      const isSelected = selectedTarget?.id === tgt.id;
                      const ot = tgt.opentargets;
                      const ttd = tgt.ttd;
                      const score = ot?.max_oncology_score;
                      const scorePct = score !== null && score !== undefined ? Math.min(Math.round(score * 100), 100) : 0;
                      const tractBadges = ot
                        ? [
                            getTractabilityBadge('SM', ot.tractability.sm),
                            getTractabilityBadge('AB', ot.tractability.ab),
                            getTractabilityBadge('PR', ot.tractability.pr),
                            getTractabilityBadge('OC', ot.tractability.oc),
                          ].filter(Boolean)
                        : [];

                      return (
                        <tr
                          key={tgt.id}
                          onClick={() => setSelectedId(tgt.id)}
                          className={`cursor-pointer transition-colors duration-150 ease-out ${
                            isSelected ? 'bg-light-primary-container/40' : 'hover:bg-lab-canvas'
                          }`}
                        >
                          <td className="px-2.5 py-2.5">
                            <div className="text-[13px] font-semibold text-slate-ink">{tgt.hgnc_symbol}</div>
                            <div className="text-[12px] text-slate-muted truncate max-w-[160px]">
                              {tgt.name ?? t('targets.unnamed')}
                            </div>
                            <div className="font-mono text-[11px] text-slate-muted">
                              {tgt.uniprot_accession ?? '—'}
                              {tgt.ensembl_id ? ` · ${tgt.ensembl_id}` : ''}
                            </div>
                          </td>
                          <td className="px-2.5 py-2.5 text-right font-mono text-[13px] font-semibold text-slate-ink tabular-nums">
                            {formatNumber(tgt.drug_count, locale)}
                          </td>
                          <td className="px-2.5 py-2.5 min-w-[115px]">
                            {score !== null && score !== undefined ? (
                              <div className="flex items-center gap-2">
                                <div className="w-12 h-1.5 rounded-full bg-lab-canvas border border-hairline-border overflow-hidden">
                                  <div
                                    className="h-full bg-deep-teal"
                                    style={{ width: `${scorePct}%` }}
                                  />
                                </div>
                                <span className="font-mono text-[12px] text-slate-ink tabular-nums">
                                  {formatScore(score)}
                                </span>
                              </div>
                            ) : (
                              <span className="text-[12px] text-slate-muted">{t('targets.pendingSync')}</span>
                            )}
                          </td>
                          <td className="px-2.5 py-2.5">
                            {tractBadges.length > 0 ? (
                              <div className="flex flex-wrap gap-1">{tractBadges}</div>
                            ) : (
                              <span className="text-[12px] text-slate-muted">—</span>
                            )}
                          </td>
                          <td className="px-2.5 py-2.5 whitespace-nowrap">
                            {ttd?.highest_status ? (
                              <StatusBadge
                                label={ttd.highest_status}
                                variant={getTtdStatusVariant(ttd.highest_status)}
                              />
                            ) : (
                              <span className="text-[12px] text-slate-muted">{t('targets.notImported')}</span>
                            )}
                          </td>
                          <td className="px-2.5 py-2.5 text-right whitespace-nowrap">
                            {ot ? (
                              <span
                                className={`inline-flex items-center gap-1 font-mono text-[12px] tabular-nums ${
                                  ot.safety_liability_count > 0 ? 'text-warning-30 font-semibold' : 'text-slate-muted'
                                }`}
                              >
                                {ot.safety_liability_count > 0 ? (
                                  <ShieldAlert className="w-3.5 h-3.5" strokeWidth={1.5} />
                                ) : null}
                                {ot.safety_liability_count}
                              </span>
                            ) : (
                              <span className="text-[12px] text-slate-muted">—</span>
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
        </main>

        {/* Right Drilldown Drawer */}
        <aside className="w-full xl:w-[360px] shrink-0 bg-panel-white border-t xl:border-t-0 xl:border-l border-hairline-border p-5 flex flex-col gap-4">
          {selectedTarget ? (
            <>
              <header className="border-b border-hairline-border pb-4 flex flex-col gap-1.5">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono text-[12px] text-deep-teal">
                    {selectedTarget.uniprot_accession ?? selectedTarget.ensembl_id ?? 'TARGET'}
                  </span>
                  {selectedTarget.ttd?.highest_status ? (
                    <StatusBadge
                      label={selectedTarget.ttd.highest_status}
                      variant={getTtdStatusVariant(selectedTarget.ttd.highest_status)}
                    />
                  ) : (
                    <StatusBadge label={t('targets.drawer.pipelineCount', { count: selectedTarget.drug_count })} variant="neutral" />
                  )}
                </div>
                <h2 className="text-[18px] leading-[26px] font-semibold text-slate-ink">
                  {selectedTarget.hgnc_symbol}
                </h2>
                <p className="text-[13px] text-slate-muted">
                  {selectedTarget.name ?? t('targets.drawer.noEnglishName')}
                  {selectedTarget.gene_family ? ` · ${selectedTarget.gene_family}` : ''}
                </p>
              </header>

              {/* Open Targets Evidence Card */}
              <section className="border border-hairline-border rounded-lg p-3.5 flex flex-col gap-2.5 bg-lab-canvas/40">
                <div className="flex items-center justify-between gap-2">
                  <h3 className="text-[13px] font-semibold text-slate-ink">{t('targets.drawer.otEvidence')}</h3>
                  {selectedTarget.opentargets?.url ? (
                    <a
                      href={selectedTarget.opentargets.url}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1 text-[12px] text-deep-teal hover:underline"
                    >
                      <span>{t('targets.drawer.officialSite')}</span>
                      <ExternalLink className="w-3 h-3" strokeWidth={1.5} />
                    </a>
                  ) : null}
                </div>

                {selectedTarget.opentargets ? (
                  <>
                    <div className="text-[12px] text-slate-muted flex flex-wrap gap-3 font-mono">
                      <span>{t('targets.drawer.associatedDiseases', { count: selectedTarget.opentargets.total_associated_diseases })}</span>
                      <span>{t('targets.drawer.maxOncologyScore', { score: formatScore(selectedTarget.opentargets.max_oncology_score) })}</span>
                    </div>

                    {selectedTarget.opentargets.top_oncology_diseases.length > 0 ? (
                      <ul className="flex flex-col gap-1.5">
                        {selectedTarget.opentargets.top_oncology_diseases.map((disease) => (
                          <li
                            key={disease.disease_id}
                            className="flex items-center justify-between gap-2 text-[12px] bg-panel-white border border-hairline-border rounded px-2.5 py-1.5"
                          >
                            <span className="text-slate-ink truncate">{disease.disease_name}</span>
                            <span className="font-mono text-deep-teal font-semibold tabular-nums shrink-0">
                              {disease.score.toFixed(3)}
                            </span>
                          </li>
                        ))}
                      </ul>
                    ) : (
                      <p className="text-[12px] text-slate-muted">{t('targets.drawer.noTopDiseases')}</p>
                    )}

                    {selectedTarget.opentargets.tractability.positive_labels.length > 0 ? (
                      <div className="flex flex-wrap gap-1 pt-1">
                        {selectedTarget.opentargets.tractability.positive_labels.slice(0, 6).map((lbl) => (
                          <span
                            key={lbl}
                            className="px-1.5 py-0.5 rounded bg-panel-white border border-hairline-border text-[11px] font-mono text-slate-muted"
                          >
                            {lbl}
                          </span>
                        ))}
                      </div>
                    ) : null}

                    {selectedTarget.opentargets.safety_events.length > 0 ? (
                      <div className="pt-1 border-t border-hairline-border">
                        <div className="text-[12px] font-medium text-warning-30 mb-1">
                          {t('targets.drawer.safetyAlerts', { count: selectedTarget.opentargets.safety_liability_count })}
                        </div>
                        <div className="flex flex-wrap gap-1">
                          {selectedTarget.opentargets.safety_events.map((ev) => (
                            <StatusBadge key={ev} label={ev} variant="warning" />
                          ))}
                        </div>
                      </div>
                    ) : null}
                  </>
                ) : (
                  <p className="text-[12px] text-slate-muted">
                    {t('targets.drawer.noOtData')}
                  </p>
                )}
              </section>

              {/* TTD Development Context Card */}
              <section className="border border-hairline-border rounded-lg p-3.5 flex flex-col gap-2 bg-lab-canvas/40">
                <div className="flex items-center justify-between gap-2">
                  <h3 className="text-[13px] font-semibold text-slate-ink">{t('targets.drawer.ttdHistory')}</h3>
                  {selectedTarget.ttd?.url ? (
                    <a
                      href={selectedTarget.ttd.url}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1 text-[12px] text-deep-teal hover:underline"
                    >
                      <span>{selectedTarget.ttd.ttd_id}</span>
                      <ExternalLink className="w-3 h-3" strokeWidth={1.5} />
                    </a>
                  ) : null}
                </div>

                {selectedTarget.ttd ? (
                  <>
                    <div className="text-[12px] text-slate-muted flex flex-wrap gap-3">
                      <span>{t('targets.drawer.ttdType', { type: selectedTarget.ttd.target_type ?? '—' })}</span>
                      <span className="font-mono">{t('targets.drawer.ttdDrugCount', { count: selectedTarget.ttd.drug_count })}</span>
                    </div>
                    {selectedTarget.ttd.indications.length > 0 ? (
                      <div className="flex flex-wrap gap-1">
                        {selectedTarget.ttd.indications.slice(0, 6).map((ind) => (
                          <span
                            key={ind}
                            className="px-2 py-0.5 rounded bg-panel-white border border-hairline-border text-[11px] text-slate-ink"
                          >
                            {ind}
                          </span>
                        ))}
                      </div>
                    ) : null}
                  </>
                ) : (
                  <p className="text-[12px] text-slate-muted">
                    {t('targets.drawer.noTtdData')}
                  </p>
                )}
              </section>

              {/* Linked Drugs */}
              <section className="flex flex-col gap-2">
                <h3 className="text-[13px] font-semibold text-slate-ink">
                  {t('targets.drawer.linkedPipelines', { count: selectedTarget.drug_count })}
                </h3>
                {selectedTarget.drugs.length === 0 ? (
                  <p className="text-[12px] text-slate-muted">{t('targets.drawer.noLinkedDrugs')}</p>
                ) : (
                  <ul className="border border-hairline-border rounded-lg divide-y divide-hairline-border">
                    {selectedTarget.drugs.map((drug) => (
                      <li key={drug.id}>
                        <Link
                          to={`/drugs/${drug.id}`}
                          className="p-2.5 flex items-center justify-between gap-2 hover:bg-lab-canvas transition-colors duration-150 ease-out"
                        >
                          <div className="min-w-0">
                            <div className="text-[13px] font-medium text-slate-ink truncate">
                              {drug.canonical_name}
                            </div>
                            <div className="text-[12px] text-slate-muted">{getModalityLabel(t, drug.modality)}</div>
                          </div>
                          <StatusBadge label={getPhaseLabel(t, drug.highest_phase)} variant="neutral" />
                        </Link>
                      </li>
                    ))}
                  </ul>
                )}
              </section>

              <Link
                to={`/drugs?target=${encodeURIComponent(selectedTarget.hgnc_symbol)}`}
                className="mt-auto inline-flex items-center justify-center px-3 py-2 rounded bg-deep-teal text-on-deep-teal text-[13px] font-medium hover:bg-primary-40 transition-colors duration-150 ease-out"
              >
                {t('targets.drawer.searchInDrugs', { symbol: selectedTarget.hgnc_symbol })}
              </Link>
            </>
          ) : (
            <EmptyState
              title={t('targets.drawer.unselectedTitle')}
              description={t('targets.drawer.unselectedDesc')}
            />
          )}
        </aside>
      </div>
    </WorkbenchLayout>
  );
}
