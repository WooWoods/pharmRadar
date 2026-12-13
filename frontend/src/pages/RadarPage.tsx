import { Download, ExternalLink, Search } from 'lucide-react';
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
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
import { formatDate, formatNumber, getEventTypeLabel } from '../i18n/formatters';
import { useLocale } from '../i18n/localeContext';
import type { RdEventSummary } from '../types/api';

export function RadarPage() {
  const { t } = useTranslation();
  const { locale } = useLocale();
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
    lang: locale,
  });

  const resolveTitle = (ev: RdEventSummary) =>
    ev.display_title || (locale === 'zh' ? ev.zh_title || ev.title : ev.en_title || ev.title);

  const resolveSummary = (ev: RdEventSummary) =>
    ev.display_summary || (locale === 'zh' ? ev.zh_summary : ev.en_summary) || null;

  return (
    <WorkbenchLayout
      title={t('radar.title')}
      subtitle={t('radar.subtitle')}
      actions={
        <a
          href={exportUrl}
          download
          className="inline-flex items-center gap-1.5 bg-panel-white text-slate-ink px-3 py-1.5 rounded border border-hairline-border text-[13px] font-medium hover:bg-neutral-95 transition-colors duration-150 ease-out"
        >
          <Download className="w-4 h-4 text-slate-muted" strokeWidth={1.5} />
          <span>{t('radar.exportEvents')}</span>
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
            aria-label={t('radar.searchAria')}
            value={rawSearch}
            onChange={(e) => setRawSearch(e.target.value)}
            onCompositionStart={() => setIsComposing(true)}
            onCompositionEnd={(e) => {
              setIsComposing(false);
              setDebouncedQ(e.currentTarget.value.trim());
            }}
            placeholder={t('radar.searchPlaceholder')}
            className="w-full pl-9 pr-3 py-1.5 rounded border border-hairline-border bg-lab-canvas text-[13px] text-slate-ink placeholder:text-slate-muted focus:border-deep-teal focus:outline-none"
          />
        </div>

        <div className="inline-flex items-center rounded border border-hairline-border bg-lab-canvas p-0.5" role="group" aria-label={t('radar.polarityAria')}>
          <button
            type="button"
            onClick={() => setRiskOnly(false)}
            className={`px-2.5 py-1 rounded-sm text-[12px] font-medium ${
              !riskOnly ? 'bg-panel-white text-slate-ink border border-hairline-border' : 'text-slate-muted'
            }`}
          >
            {t('radar.allSignals')}
          </button>
          <button
            type="button"
            onClick={() => setRiskOnly(true)}
            className={`px-2.5 py-1 rounded-sm text-[12px] font-medium ${
              riskOnly ? 'bg-error-95 text-error-30 border border-error-90' : 'text-slate-muted'
            }`}
          >
            {t('radar.riskOnly')}
          </button>
        </div>

        <select
          id="radar-event-type"
          name="event_type"
          aria-label={t('radar.eventTypeAria')}
          value={eventType}
          disabled={riskOnly}
          onChange={(e) => setEventType(e.target.value)}
          className="rounded border border-hairline-border bg-lab-canvas py-1.5 pl-3 pr-8 text-[13px] text-slate-ink disabled:opacity-50 focus:border-deep-teal focus:outline-none"
        >
          <option value="">{t('radar.allEventTypes')}</option>
          <option value="APPROVAL">{t('enums.eventType.APPROVAL')} (APPROVAL)</option>
          <option value="PHASE_ADVANCE">{t('enums.eventType.PHASE_ADVANCE')} (PHASE_ADVANCE)</option>
          <option value="RESULT_READOUT">{t('enums.eventType.RESULT_READOUT')} (RESULT_READOUT)</option>
          <option value="SAFETY_HOLD">{t('enums.eventType.SAFETY_HOLD')} (SAFETY_HOLD)</option>
          <option value="TRIAL_TERMINATED">{t('enums.eventType.TRIAL_TERMINATED')} (TRIAL_TERMINATED)</option>
          <option value="BD_DEAL">{t('enums.eventType.BD_DEAL')} (BD_DEAL)</option>
          <option value="DISCOVERY">{t('enums.eventType.DISCOVERY')} (DISCOVERY)</option>
        </select>

        <div className="inline-flex items-center rounded border border-hairline-border bg-lab-canvas p-0.5" role="group" aria-label={t('radar.severityAria')}>
          {[
            { value: '', label: t('radar.allSeverities') },
            { value: 'P0', label: 'P0' },
            { value: 'P1', label: 'P1' },
            { value: 'P2', label: 'P2' },
          ].map((opt) => (
            <button
              key={opt.value || 'all'}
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
          aria-label={t('radar.tierAria')}
          value={evidenceTier}
          onChange={(e) => setEvidenceTier(e.target.value)}
          className="rounded border border-hairline-border bg-lab-canvas py-1.5 pl-3 pr-8 text-[13px] text-slate-ink focus:border-deep-teal focus:outline-none"
        >
          <option value="">{t('radar.allTiers')}</option>
          <option value="L1">{t('enums.evidenceTier.L1')}</option>
          <option value="L2">{t('enums.evidenceTier.L2')}</option>
          <option value="L3">{t('enums.evidenceTier.L3')}</option>
          <option value="L4">{t('enums.evidenceTier.L4')}</option>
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
          {t('common.aiPharma')}
        </button>

        <span className="text-[12px] text-slate-muted tabular-nums ml-auto">
          {t('radar.totalSignals', { total: formatNumber(eventsQuery.data?.total ?? 0, locale) })}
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
              <EmptyState title={t('radar.emptyTitle')} />
            </div>
          ) : (
            items.map((ev) => {
              const active = selectedEvent?.id === ev.id;
              const summary = resolveSummary(ev);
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
                      <StatusBadge label={`${getEventTypeLabel(t, ev.event_type)} · ${ev.severity}`} variant={getSeverityVariant(ev.severity)} />
                      <StatusBadge label={ev.evidence_tier} variant="neutral" />
                      {ev.is_ai_pharma ? <StatusBadge label={t('common.aiPharma')} variant="teal" /> : null}
                      {ev.ai_tags.includes('ai_bd_deal') ? <StatusBadge label={t('common.aiBd')} variant="info" /> : null}
                    </div>
                    <span className="font-mono text-[12px] text-slate-muted tabular-nums">
                      {formatDate(ev.event_date ?? ev.updated_at, locale)}
                    </span>
                  </div>
                  <h2 className="text-[15px] font-semibold text-slate-ink">{resolveTitle(ev)}</h2>
                  {summary ? (
                    <p className="text-[13px] text-slate-muted line-clamp-2">{summary}</p>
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
                      label={`${getEventTypeLabel(t, selectedEvent.event_type)} · ${selectedEvent.severity}`}
                      variant={getSeverityVariant(selectedEvent.severity)}
                    />
                    {selectedEvent.is_ai_pharma ? <StatusBadge label={t('common.aiPharma')} variant="teal" /> : null}
                    {selectedEvent.ai_tags.includes('ai_bd_deal') ? <StatusBadge label={t('common.aiBd')} variant="info" /> : null}
                  </div>
                  <span className="font-mono text-[12px] text-slate-muted tabular-nums">
                    {formatDate(selectedEvent.event_date ?? selectedEvent.updated_at, locale)}
                  </span>
                </div>
                <h2 className="text-[16px] leading-[24px] font-semibold text-slate-ink">
                  {resolveTitle(selectedEvent)}
                </h2>
                {resolveTitle(selectedEvent) !== selectedEvent.title ? (
                  <p className="text-[12px] text-slate-muted">{selectedEvent.title}</p>
                ) : null}
              </header>

              <div className="flex flex-col gap-2">
                <span className="text-[13px] font-semibold text-deep-teal">{t('radar.summaryHeading')}</span>
                <p className="text-[13px] text-slate-ink leading-relaxed p-3 rounded bg-lab-canvas border border-hairline-border">
                  {resolveSummary(selectedEvent) || t('radar.noSummary')}
                </p>
              </div>

              <div className="flex flex-wrap items-center gap-3 pt-2 border-t border-hairline-border">
                {selectedEvent.drug_id ? (
                  <Link
                    to={`/drugs/${selectedEvent.drug_id}`}
                    className="text-[13px] font-medium text-deep-teal hover:underline"
                  >
                    {t('radar.viewDrug')}
                  </Link>
                ) : null}
                {selectedEvent.source_url ? (
                  <a
                    href={selectedEvent.source_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1 text-[13px] font-medium text-slate-ink hover:text-deep-teal hover:underline"
                  >
                    <span>{t('common.originalSource')}</span>
                    <ExternalLink className="w-3.5 h-3.5" strokeWidth={1.5} />
                  </a>
                ) : null}
              </div>
            </>
          ) : (
            <EmptyState title={t('radar.unselectedTitle')} description={t('radar.unselectedDesc')} />
          )}
        </aside>
      </div>
    </WorkbenchLayout>
  );
}
