import { useQueryClient } from '@tanstack/react-query';
import { ArrowUpRight, Download, FileDown, Search, X } from 'lucide-react';
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link, useSearchParams } from 'react-router-dom';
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
import { type DrugScope, type DrugSortBy, prefetchDrugs, useDrugDetail, useDrugs } from '../hooks/usePharmQueries';
import { formatNumber, getModalityLabel, getPhaseLabel } from '../i18n/formatters';
import { useLocale } from '../i18n/localeContext';

const PAGE_SIZE = 60;
const VALID_SCOPES: readonly DrugScope[] = ['pipeline', 'innovative', 'all'];
const VALID_SORTS: readonly DrugSortBy[] = ['activity', 'latest_activity', 'primary_trials', 'total_trials', 'phase'];

function resolveInitialScope(params: URLSearchParams): DrugScope {
  const raw = params.get('scope') as DrugScope | null;
  if (raw && VALID_SCOPES.includes(raw)) return raw;
  const phase = params.get('phase');
  if (phase === 'APPROVED' || phase === 'PHASE4') return 'innovative';
  return 'pipeline';
}

function resolveInitialSort(params: URLSearchParams): DrugSortBy {
  const raw = params.get('sort_by') as DrugSortBy | null;
  if (raw && VALID_SORTS.includes(raw)) return raw;
  return 'activity';
}

export function DrugsPage() {
  const { t } = useTranslation();
  const { locale } = useLocale();
  const queryClient = useQueryClient();
  const [searchParams] = useSearchParams();
  const [rawSearch, setRawSearch] = useState('');
  const [debouncedQuery, setDebouncedQuery] = useState('');
  const [isComposing, setIsComposing] = useState(false);
  const [phaseFilter, setPhaseFilter] = useState(searchParams.get('phase') ?? '');
  const [modalityFilter, setModalityFilter] = useState(searchParams.get('modality') ?? '');
  const [targetFilter, setTargetFilter] = useState(searchParams.get('target') ?? '');
  const [aiPharmaOnly, setAiPharmaOnly] = useState(searchParams.get('ai_pharma_only') === 'true');
  const [scope, setScope] = useState<DrugScope>(() => resolveInitialScope(searchParams));
  const [sortBy, setSortBy] = useState<DrugSortBy>(() => resolveInitialSort(searchParams));
  const [density, setDensity] = useState<'compact' | 'standard'>('compact');
  const [offset, setOffset] = useState(0);
  const [selectedDrugId, setSelectedDrugId] = useState<number | null>(null);

  useEffect(() => {
    setTargetFilter(searchParams.get('target') ?? '');
    if (searchParams.get('modality')) setModalityFilter(searchParams.get('modality') ?? '');
    if (searchParams.get('phase')) setPhaseFilter(searchParams.get('phase') ?? '');
    if (searchParams.get('ai_pharma_only')) {
      setAiPharmaOnly(searchParams.get('ai_pharma_only') === 'true');
    }
    if (searchParams.get('scope')) {
      const nextScope = searchParams.get('scope') as DrugScope;
      if (VALID_SCOPES.includes(nextScope)) setScope(nextScope);
    } else if (searchParams.get('phase') === 'APPROVED' || searchParams.get('phase') === 'PHASE4') {
      setScope('innovative');
    }
    if (searchParams.get('sort_by')) {
      const nextSort = searchParams.get('sort_by') as DrugSortBy;
      if (VALID_SORTS.includes(nextSort)) setSortBy(nextSort);
    }
  }, [searchParams]);

  useEffect(() => {
    if (isComposing) return;
    const timer = window.setTimeout(() => {
      setDebouncedQuery(rawSearch.trim());
    }, 240);
    return () => window.clearTimeout(timer);
  }, [rawSearch, isComposing]);

  const hasFilter = Boolean(
    debouncedQuery || modalityFilter || phaseFilter || targetFilter.trim() || aiPharmaOnly,
  );

  useEffect(() => {
    setOffset(0);
  }, [debouncedQuery, modalityFilter, phaseFilter, targetFilter, aiPharmaOnly, scope, sortBy]);

  const drugsQuery = useDrugs({
    q: debouncedQuery || undefined,
    modality: modalityFilter || undefined,
    phase: phaseFilter || undefined,
    target: targetFilter.trim() || undefined,
    aiPharmaOnly,
    scope,
    sortBy,
    limit: PAGE_SIZE,
    offset,
  });

  useEffect(() => {
    if (!drugsQuery.isSuccess) return;
    let idleId: number | null = null;
    const prewarm = () => {
      for (const sc of VALID_SCOPES) {
        if (sc === scope) continue;
        prefetchDrugs(queryClient, locale, {
          q: debouncedQuery || undefined,
          modality: modalityFilter || undefined,
          phase: phaseFilter || undefined,
          target: targetFilter.trim() || undefined,
          aiPharmaOnly,
          scope: sc,
          sortBy,
          limit: PAGE_SIZE,
          offset: 0,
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
  }, [
    drugsQuery.isSuccess,
    queryClient,
    locale,
    debouncedQuery,
    modalityFilter,
    phaseFilter,
    targetFilter,
    aiPharmaOnly,
    scope,
    sortBy,
  ]);

  const items = drugsQuery.data?.items ?? [];
  const activeDrugId = selectedDrugId ?? items[0]?.id ?? null;
  const detailQuery = useDrugDetail(activeDrugId);
  const rowPad = density === 'compact' ? 'py-2' : 'py-3';

  const exportUrl = buildQueryUrl('/api/v1/exports/drugs', {
    format: 'xlsx',
    q: debouncedQuery || undefined,
    modality: modalityFilter || undefined,
    phase: phaseFilter || undefined,
    target: targetFilter.trim() || undefined,
    ai_pharma_only: aiPharmaOnly ? true : undefined,
    scope,
    sort_by: sortBy,
    lang: locale,
  });

  return (
    <WorkbenchLayout
      title={t('drugs.title')}
      subtitle={t('drugs.subtitle')}
      actions={
        <div className="flex items-center gap-2">
          <div className="hidden md:inline-flex items-center rounded border border-hairline-border bg-lab-canvas p-0.5" role="group" aria-label={t('drugs.densityAria')}>
            <button
              type="button"
              onClick={() => setDensity('compact')}
              className={`px-2 py-1 rounded-sm text-[12px] font-medium ${
                density === 'compact' ? 'bg-panel-white text-slate-ink border border-hairline-border' : 'text-slate-muted'
              }`}
            >
              {t('drugs.compact')}
            </button>
            <button
              type="button"
              onClick={() => setDensity('standard')}
              className={`px-2 py-1 rounded-sm text-[12px] font-medium ${
                density === 'standard' ? 'bg-panel-white text-slate-ink border border-hairline-border' : 'text-slate-muted'
              }`}
            >
              {t('drugs.standard')}
            </button>
          </div>
          <a
            href={exportUrl}
            download
            className="inline-flex items-center gap-1.5 bg-panel-white text-slate-ink px-3 py-1.5 rounded border border-hairline-border text-[13px] font-medium hover:bg-neutral-95 transition-colors duration-150 ease-out"
          >
            <Download className="w-4 h-4 text-slate-muted" strokeWidth={1.5} />
            <span>{t('common.exportExcel')}</span>
          </a>
        </div>
      }
    >
      {/* Faceted Filter Bar */}
      <div className="bg-panel-white border-b border-hairline-border px-4 lg:px-6 py-3 flex flex-col gap-2.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div
            className="inline-flex items-center rounded border border-hairline-border bg-lab-canvas p-0.5"
            role="group"
            aria-label={t('drugs.scopeAria')}
          >
            {VALID_SCOPES.map((sc) => (
              <button
                key={sc}
                type="button"
                aria-pressed={scope === sc}
                onClick={() => setScope(sc)}
                onMouseEnter={() =>
                  prefetchDrugs(queryClient, locale, {
                    q: debouncedQuery || undefined,
                    modality: modalityFilter || undefined,
                    phase: phaseFilter || undefined,
                    target: targetFilter.trim() || undefined,
                    aiPharmaOnly,
                    scope: sc,
                    sortBy,
                    limit: PAGE_SIZE,
                    offset: 0,
                  })
                }
                onFocus={() =>
                  prefetchDrugs(queryClient, locale, {
                    q: debouncedQuery || undefined,
                    modality: modalityFilter || undefined,
                    phase: phaseFilter || undefined,
                    target: targetFilter.trim() || undefined,
                    aiPharmaOnly,
                    scope: sc,
                    sortBy,
                    limit: PAGE_SIZE,
                    offset: 0,
                  })
                }
                className={`px-3 py-1 rounded-sm text-[12px] font-medium transition-colors duration-150 ease-out ${
                  scope === sc
                    ? 'bg-deep-teal text-on-deep-teal'
                    : 'text-slate-muted hover:text-slate-ink'
                }`}
              >
                {t(`drugs.scopes.${sc}`)}
              </button>
            ))}
          </div>

          <div className="flex items-center gap-3 ml-auto">
            <select
              id="drugs-sort-by"
              name="sort_by"
              aria-label={t('drugs.sortAria')}
              value={sortBy}
              onChange={(e) => setSortBy(e.target.value as DrugSortBy)}
              className="rounded border border-hairline-border bg-lab-canvas py-1.5 pl-3 pr-8 text-[12px] font-medium text-slate-ink focus:border-deep-teal focus:outline-none"
            >
              {VALID_SORTS.map((s) => (
                <option key={s} value={s}>
                  {t(`drugs.sorts.${s}`)}
                </option>
              ))}
            </select>
            <span className="text-[12px] text-slate-muted tabular-nums">
              {t('drugs.countSummary', {
                shown: formatNumber(items.length, locale),
                total: formatNumber(drugsQuery.data?.total ?? 0, locale),
              })}
            </span>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-3">
        <div className="relative flex-1 min-w-[200px] max-w-sm">
          <Search className="w-4 h-4 text-slate-muted absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" strokeWidth={1.5} />
          <input
            id="drugs-search"
            name="drugs_search"
            type="search"
            aria-label={t('drugs.searchAria')}
            value={rawSearch}
            onChange={(e) => setRawSearch(e.target.value)}
            onCompositionStart={() => setIsComposing(true)}
            onCompositionEnd={(e) => {
              setIsComposing(false);
              setDebouncedQuery(e.currentTarget.value.trim());
            }}
            placeholder={t('drugs.searchPlaceholder')}
            className="w-full pl-9 pr-3 py-1.5 rounded border border-hairline-border bg-lab-canvas text-[13px] text-slate-ink placeholder:text-slate-muted focus:border-deep-teal focus:outline-none"
          />
        </div>

        <input
          id="drugs-target-filter"
          name="target_filter"
          type="text"
          aria-label={t('drugs.targetAria')}
          value={targetFilter}
          onChange={(e) => setTargetFilter(e.target.value)}
          placeholder={t('drugs.targetPlaceholder')}
          className="w-40 rounded border border-hairline-border bg-lab-canvas px-3 py-1.5 text-[13px] text-slate-ink placeholder:text-slate-muted focus:border-deep-teal focus:outline-none"
        />

        <select
          id="drugs-phase-filter"
          name="phase_filter"
          aria-label={t('drugs.phaseAria')}
          value={phaseFilter}
          onChange={(e) => {
            const nextPhase = e.target.value;
            setPhaseFilter(nextPhase);
            if ((nextPhase === 'APPROVED' || nextPhase === 'PHASE4') && scope === 'pipeline') {
              setScope('innovative');
            }
          }}
          className="rounded border border-hairline-border bg-lab-canvas py-1.5 pl-3 pr-8 text-[13px] text-slate-ink focus:border-deep-teal focus:outline-none"
        >
          <option value="">{t('drugs.allPhases')}</option>
          <option value="APPROVED">{t('enums.phase.APPROVED')}</option>
          <option value="PHASE3">{t('enums.phase.PHASE3')}</option>
          <option value="PHASE2">{t('enums.phase.PHASE2')}</option>
          <option value="PHASE1">{t('enums.phase.PHASE1')}</option>
          <option value="PRECLINICAL">{t('enums.phase.PRECLINICAL')}</option>
        </select>

        <select
          id="drugs-modality-filter"
          name="modality_filter"
          aria-label={t('drugs.modalityAria')}
          value={modalityFilter}
          onChange={(e) => setModalityFilter(e.target.value)}
          className="rounded border border-hairline-border bg-lab-canvas py-1.5 pl-3 pr-8 text-[13px] text-slate-ink focus:border-deep-teal focus:outline-none"
        >
          <option value="">{t('drugs.allModalities')}</option>
          <option value="SMALL_MOLECULE">{t('enums.modality.SMALL_MOLECULE')} (SMALL_MOLECULE)</option>
          <option value="MONOCLONAL_ANTIBODY">{t('enums.modality.MONOCLONAL_ANTIBODY')} (MONOCLONAL_ANTIBODY)</option>
          <option value="BISPECIFIC">{t('enums.modality.BISPECIFIC')} (BISPECIFIC)</option>
          <option value="ADC">{t('enums.modality.ADC')}</option>
          <option value="PROTAC">{t('enums.modality.PROTAC')} (PROTAC)</option>
          <option value="CELL_THERAPY">{t('enums.modality.CELL_THERAPY')} (CELL_THERAPY)</option>
          <option value="VACCINE">{t('enums.modality.VACCINE')} (VACCINE)</option>
          <option value="NUCLEIC_ACID">{t('enums.modality.NUCLEIC_ACID')} (NUCLEIC_ACID)</option>
          <option value="OTHER">{t('enums.modality.OTHER')} (OTHER)</option>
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
          {t('common.aiPharmaOnly')}
        </button>
        </div>
      </div>

      {/* Split Workspace */}
      <div className="flex-1 flex flex-col xl:flex-row min-h-0">
        <main className="flex-1 min-w-0 p-4 lg:p-6">
          <section className="bg-panel-white border border-hairline-border rounded-lg overflow-hidden">
            {drugsQuery.isLoading ? (
              <TableSkeleton rows={8} cols={6} />
            ) : drugsQuery.isError ? (
              <ErrorState
                message={drugsQuery.error.message}
                error={drugsQuery.error}
                onRetry={() => void drugsQuery.refetch()}
              />
            ) : items.length === 0 ? (
              <EmptyState title={t('drugs.emptyTitle')} />
            ) : (
              <>
                <div className="overflow-x-auto">
                  <table className="w-full text-left border-collapse">
                    <thead className="bg-lab-canvas border-b border-hairline-border">
                      <tr>
                        <th scope="col" className="px-3 py-2.5 text-[12px] font-medium text-slate-muted whitespace-nowrap">{t('drugs.columns.name')}</th>
                        <th scope="col" className="px-3 py-2.5 text-[12px] font-medium text-slate-muted whitespace-nowrap">{t('drugs.columns.modality')}</th>
                        <th scope="col" className="px-3 py-2.5 text-[12px] font-medium text-slate-muted whitespace-nowrap">{t('drugs.columns.targets')}</th>
                        <th scope="col" className="px-3 py-2.5 text-[12px] font-medium text-slate-muted whitespace-nowrap">{t('drugs.columns.phase')}</th>
                        <th scope="col" className="px-3 py-2.5 text-[12px] font-medium text-slate-muted whitespace-nowrap">{t('drugs.columns.recentActivity')}</th>
                        <th scope="col" className="px-3 py-2.5 text-[12px] font-medium text-slate-muted text-right whitespace-nowrap">{t('drugs.columns.trials')}</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-hairline-border">
                      {items.map((drug) => {
                        const active = activeDrugId === drug.id;
                        const primaryName = drug.display_name || (locale === 'zh' ? drug.zh_name || drug.canonical_name : drug.canonical_name);
                        const secondaryName =
                          primaryName !== drug.canonical_name
                            ? drug.canonical_name
                            : drug.inn_name;
                        return (
                          <tr
                            key={drug.id}
                            onClick={() => setSelectedDrugId(drug.id)}
                            className={`cursor-pointer transition-colors duration-150 ease-out ${
                              active ? 'bg-light-primary-container' : 'hover:bg-lab-canvas'
                            }`}
                          >
                            <td className={`px-3 ${rowPad}`}>
                              <div className="flex items-center gap-1.5 whitespace-nowrap">
                                <span className="text-[13px] font-medium text-slate-ink">{primaryName}</span>
                                {drug.is_ai_pharma ? <StatusBadge label={t('common.aiPharma')} variant="teal" /> : null}
                                {drug.drug_role && drug.drug_role !== 'INNOVATIVE' ? (
                                  <StatusBadge
                                    label={t(`drugs.roles.${drug.drug_role}`)}
                                    variant="neutral"
                                  />
                                ) : null}
                              </div>
                              {secondaryName ? (
                                <div className="text-[12px] text-slate-muted whitespace-nowrap">{secondaryName}</div>
                              ) : null}
                            </td>
                            <td className={`px-3 ${rowPad} text-[13px] text-slate-ink whitespace-nowrap`}>
                              {getModalityLabel(t, drug.modality)}
                            </td>
                            <td className={`px-3 ${rowPad} text-[13px] text-slate-muted whitespace-nowrap`}>
                              {drug.targets.length > 0 ? drug.targets.join(', ') : '—'}
                            </td>
                            <td className={`px-3 ${rowPad} whitespace-nowrap`}>
                              <StatusBadge
                                label={getPhaseLabel(t, drug.highest_phase)}
                                variant={getPhaseVariant(drug.highest_phase)}
                              />
                            </td>
                            <td className={`px-3 ${rowPad} whitespace-nowrap`}>
                              {drug.recent_event_count > 0 || drug.latest_activity_date ? (
                                <div className="flex flex-col">
                                  {drug.recent_event_count > 0 ? (
                                    <span className="text-[12px] font-medium text-deep-teal">
                                      {t('drugs.recentEventsBadge', {
                                        count: formatNumber(drug.recent_event_count, locale),
                                      })}
                                    </span>
                                  ) : null}
                                  {drug.latest_activity_date ? (
                                    <span className="font-mono text-[11px] text-slate-muted tabular-nums">
                                      {drug.latest_activity_date}
                                    </span>
                                  ) : null}
                                </div>
                              ) : (
                                <span className="text-[12px] text-slate-muted">—</span>
                              )}
                            </td>
                            <td className={`px-3 ${rowPad} text-right font-mono text-[13px] text-slate-ink tabular-nums whitespace-nowrap`}>
                              <div>{formatNumber(drug.primary_trial_count, locale)}</div>
                              {drug.trial_count > drug.primary_trial_count ? (
                                <div className="text-[11px] text-slate-muted font-sans">
                                  {t('drugs.totalTrialsCaption', {
                                    count: formatNumber(drug.trial_count, locale),
                                  })}
                                </div>
                              ) : null}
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
                  total={drugsQuery.data?.total ?? 0}
                  hasFilter={hasFilter}
                  onPageChange={setOffset}
                />
              </>
            )}
          </section>
        </main>

        {/* Right Slide-Over Detail Drawer */}
        <aside className="w-full xl:w-[390px] shrink-0 bg-panel-white border-t xl:border-t-0 xl:border-l border-hairline-border flex flex-col justify-between">
          {activeDrugId === null ? (
            <EmptyState title={t('drugs.drawer.unselectedTitle')} description={t('drugs.drawer.unselectedDesc')} />
          ) : detailQuery.isLoading ? (
            <TableSkeleton rows={6} cols={2} />
          ) : detailQuery.isError ? (
            <ErrorState message={detailQuery.error.message} onRetry={() => void detailQuery.refetch()} />
          ) : detailQuery.data ? (
            <>
              <div className="p-5 flex flex-col gap-4 overflow-y-auto">
                <header className="border-b border-hairline-border pb-4 flex items-start justify-between gap-2">
                  <div>
                    <div className="flex flex-wrap items-center gap-2 mb-1.5">
                      <StatusBadge
                        label={getPhaseLabel(t, detailQuery.data.highest_phase)}
                        variant={getPhaseVariant(detailQuery.data.highest_phase)}
                      />
                      {detailQuery.data.is_ai_pharma ? <StatusBadge label={t('common.aiPharma')} variant="teal" /> : null}
                      {detailQuery.data.chembl_id ? (
                        <span className="font-mono text-[12px] text-slate-muted">{detailQuery.data.chembl_id}</span>
                      ) : null}
                    </div>
                    <h2 className="text-[16px] leading-[24px] font-semibold text-slate-ink">
                      {detailQuery.data.display_name || detailQuery.data.canonical_name}
                    </h2>
                    <p className="text-[13px] text-slate-muted mt-0.5">
                      {getModalityLabel(t, detailQuery.data.modality)}
                      {detailQuery.data.inn_name ? ` · ${detailQuery.data.inn_name}` : ''}
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => setSelectedDrugId(null)}
                    aria-label={t('drugs.drawer.resetAria')}
                    className="w-8 h-8 rounded border border-hairline-border flex items-center justify-center text-slate-muted hover:text-slate-ink"
                  >
                    <X className="w-4 h-4" strokeWidth={1.5} />
                  </button>
                </header>

                <section className="flex flex-col gap-2">
                  <h3 className="text-[13px] font-semibold text-slate-ink">
                    {t('drugs.drawer.targets', { count: detailQuery.data.targets.length })}
                  </h3>
                  {detailQuery.data.targets.length === 0 ? (
                    <p className="text-[13px] text-slate-muted">{t('drugs.drawer.noTargets')}</p>
                  ) : (
                    <div className="border border-hairline-border rounded-lg divide-y divide-hairline-border bg-lab-canvas">
                      {detailQuery.data.targets.map((tgt) => (
                        <div key={tgt.id} className="p-3">
                          <div className="flex items-center justify-between">
                            <span className="text-[13px] font-semibold text-deep-teal">{tgt.hgnc_symbol}</span>
                            <span className="font-mono text-[12px] text-slate-muted">{tgt.uniprot_accession ?? '—'}</span>
                          </div>
                          {tgt.mechanism_of_action ? (
                            <p className="text-[12px] text-slate-muted mt-1">{tgt.mechanism_of_action}</p>
                          ) : null}
                        </div>
                      ))}
                    </div>
                  )}
                </section>

                <section className="flex flex-col gap-2">
                  <h3 className="text-[13px] font-semibold text-slate-ink">
                    {t('drugs.drawer.approvals', { count: detailQuery.data.approvals.length })}
                  </h3>
                  {detailQuery.data.approvals.length === 0 ? (
                    <p className="text-[13px] text-slate-muted">{t('drugs.drawer.noApprovals')}</p>
                  ) : (
                    <ul className="border border-hairline-border rounded-lg divide-y divide-hairline-border">
                      {detailQuery.data.approvals.slice(0, 4).map((app, idx) => (
                        <li key={`${app.application_number}-${idx}`} className="p-3 text-[13px]">
                          <div className="flex items-center justify-between">
                            <span className="font-semibold text-slate-ink">{app.agency} · {app.application_number}</span>
                            <span className="font-mono text-[12px] text-slate-muted tabular-nums">{app.approval_date ?? '—'}</span>
                          </div>
                          <div className="text-[12px] text-slate-muted mt-0.5">
                            {app.brand_name || app.approval_type || '—'}
                          </div>
                        </li>
                      ))}
                    </ul>
                  )}
                </section>

                <section className="flex flex-col gap-2">
                  <h3 className="text-[13px] font-semibold text-slate-ink">
                    {t('drugs.drawer.trials', { count: detailQuery.data.trials.length })}
                  </h3>
                  {detailQuery.data.trials.length === 0 ? (
                    <p className="text-[13px] text-slate-muted">{t('drugs.drawer.noTrials')}</p>
                  ) : (
                    <ul className="border border-hairline-border rounded-lg divide-y divide-hairline-border">
                      {detailQuery.data.trials.slice(0, 4).map((tr) => (
                        <li key={tr.nct_id} className="p-3 text-[13px]">
                          <div className="flex items-center justify-between">
                            <Link to={`/trials?nct=${tr.nct_id}`} className="font-mono text-[12px] font-medium text-deep-teal hover:underline">
                              {tr.nct_id}
                            </Link>
                            <span className="text-[12px] text-slate-muted">{tr.phase ?? '—'}</span>
                          </div>
                          <p className="text-[12px] text-slate-ink line-clamp-2 mt-0.5">
                            {tr.display_title || tr.brief_title}
                          </p>
                        </li>
                      ))}
                    </ul>
                  )}
                </section>
              </div>

              <div className="p-4 border-t border-hairline-border bg-lab-canvas flex items-center gap-2">
                <a
                  href={buildQueryUrl(`/api/v1/drugs/${detailQuery.data.id}/export.md`, { lang: locale })}
                  download
                  className="flex-1 inline-flex items-center justify-center gap-1.5 bg-panel-white text-slate-ink px-3 py-2 rounded border border-hairline-border text-[13px] font-medium hover:bg-neutral-95 transition-colors duration-150 ease-out"
                >
                  <FileDown className="w-4 h-4 text-slate-muted" strokeWidth={1.5} />
                  <span>{t('drugs.drawer.exportProfile')}</span>
                </a>
                <Link
                  to={`/drugs/${detailQuery.data.id}`}
                  className="flex-1 inline-flex items-center justify-center gap-1.5 bg-deep-teal text-on-deep-teal px-3 py-2 rounded border border-deep-teal text-[13px] font-medium hover:bg-primary-40 transition-colors duration-150 ease-out"
                >
                  <span>{t('drugs.drawer.fullProfile')}</span>
                  <ArrowUpRight className="w-4 h-4" strokeWidth={1.5} />
                </Link>
              </div>
            </>
          ) : null}
        </aside>
      </div>
    </WorkbenchLayout>
  );
}
