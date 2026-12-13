import { AlertTriangle, ChevronLeft, ChevronRight, Inbox, RotateCw } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { ApiError } from '../../api/client';
import { formatNumber } from '../../i18n/formatters';
import { useLocale } from '../../i18n/localeContext';
import type { BadgeVariant } from './statusVariants';

export function TableSkeleton({ rows = 6, cols = 5 }: { rows?: number; cols?: number }) {
  const { t } = useTranslation();
  return (
    <div className="p-4 flex flex-col gap-3" role="status" aria-label={t('common.loading')}>
      {Array.from({ length: rows }).map((_, rowIdx) => (
        <div key={rowIdx} className="grid gap-3" style={{ gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))` }}>
          {Array.from({ length: cols }).map((__, colIdx) => (
            <div key={colIdx} className="h-5 rounded bg-neutral-95 animate-pulse" />
          ))}
        </div>
      ))}
    </div>
  );
}

export function EmptyState({
  title,
  description,
  action,
}: {
  title?: string;
  description?: string;
  action?: React.ReactNode;
}) {
  const { t } = useTranslation();
  const resolvedTitle = title ?? t('common.emptyTitle');
  const resolvedDescription = description ?? t('common.emptyDescription');

  return (
    <div className="py-12 px-6 flex flex-col items-center justify-center text-center gap-2">
      <div className="w-10 h-10 rounded-full bg-lab-canvas border border-hairline-border flex items-center justify-center text-slate-muted">
        <Inbox className="w-5 h-5" strokeWidth={1.5} />
      </div>
      <p className="text-[14px] font-semibold text-slate-ink mt-1">{resolvedTitle}</p>
      <p className="text-[13px] text-slate-muted max-w-md">{resolvedDescription}</p>
      {action ? <div className="mt-2">{action}</div> : null}
    </div>
  );
}

export function ErrorState({
  title,
  message,
  error,
  onRetry,
}: {
  title?: string;
  message?: string;
  error?: unknown;
  onRetry?: () => void;
}) {
  const { t } = useTranslation();
  const isOffsetLimit =
    error instanceof ApiError && error.errorCode === 'ANTI_SCRAPE_OFFSET_LIMIT';
  const resolvedTitle = title ?? t('common.errorTitle');
  const displayMessage = isOffsetLimit
    ? t('common.errorOffsetLimit')
    : (message ?? t('common.errorDefault'));
  return (
    <div className="py-10 px-6 flex flex-col items-center justify-center text-center gap-2" role="alert">
      <div className="w-10 h-10 rounded-full bg-error-95 border border-error-90 flex items-center justify-center text-error-30">
        <AlertTriangle className="w-5 h-5" strokeWidth={1.5} />
      </div>
      <p className="text-[14px] font-semibold text-slate-ink mt-1">{resolvedTitle}</p>
      <p className="text-[13px] text-slate-muted max-w-md">{displayMessage}</p>
      {onRetry ? (
        <button
          type="button"
          onClick={onRetry}
          className="mt-2 inline-flex items-center gap-1.5 px-3 py-1.5 rounded bg-panel-white border border-hairline-border text-[13px] font-medium text-slate-ink hover:bg-neutral-95 transition-colors duration-150 ease-out"
        >
          <RotateCw className="w-3.5 h-3.5 text-slate-muted" strokeWidth={1.5} />
          <span>{t('common.retry')}</span>
        </button>
      ) : null}
    </div>
  );
}

export function PaginationBar({
  offset,
  limit,
  total,
  hasFilter,
  maxUnfilteredOffset = 1000,
  onPageChange,
}: {
  offset: number;
  limit: number;
  total: number;
  hasFilter: boolean;
  maxUnfilteredOffset?: number;
  onPageChange: (nextOffset: number) => void;
}) {
  const { t } = useTranslation();
  const { locale } = useLocale();
  if (total === 0) return null;
  const start = offset + 1;
  const end = Math.min(offset + limit, total);
  const canPrev = offset > 0;
  const nextOffset = offset + limit;
  const reachedUnfilteredLimit =
    !hasFilter && nextOffset >= maxUnfilteredOffset && total > maxUnfilteredOffset;
  const canNext = nextOffset < total && !reachedUnfilteredLimit;

  return (
    <div className="px-4 py-2.5 border-t border-hairline-border bg-lab-canvas flex flex-wrap items-center justify-between gap-2 text-[12px]">
      <div className="flex flex-wrap items-center gap-2 text-slate-muted tabular-nums">
        <span>
          {t('common.paginationRange', {
            start: formatNumber(start, locale),
            end: formatNumber(end, locale),
            total: formatNumber(total, locale),
          })}
        </span>
        {reachedUnfilteredLimit ? (
          <span className="text-warning-30 bg-warning-95 border border-warning-90 px-2 py-0.5 rounded">
            {t('common.paginationLimitHint', { max: formatNumber(maxUnfilteredOffset, locale) })}
          </span>
        ) : null}
      </div>
      <div className="inline-flex items-center gap-1.5">
        <button
          type="button"
          disabled={!canPrev}
          onClick={() => onPageChange(Math.max(0, offset - limit))}
          className="inline-flex items-center gap-1 px-2.5 py-1 rounded border border-hairline-border bg-panel-white text-slate-ink font-medium hover:bg-neutral-95 disabled:opacity-40 disabled:cursor-not-allowed transition-colors duration-150 ease-out"
        >
          <ChevronLeft className="w-3.5 h-3.5" strokeWidth={1.5} />
          <span>{t('common.prevPage')}</span>
        </button>
        <button
          type="button"
          disabled={!canNext}
          onClick={() => onPageChange(nextOffset)}
          className="inline-flex items-center gap-1 px-2.5 py-1 rounded border border-hairline-border bg-panel-white text-slate-ink font-medium hover:bg-neutral-95 disabled:opacity-40 disabled:cursor-not-allowed transition-colors duration-150 ease-out"
        >
          <span>{t('common.nextPage')}</span>
          <ChevronRight className="w-3.5 h-3.5" strokeWidth={1.5} />
        </button>
      </div>
    </div>
  );
}

export function StatusBadge({ label, variant = 'neutral' }: { label: string; variant?: BadgeVariant }) {
  const styles: Record<BadgeVariant, string> = {
    teal: 'bg-light-primary-container text-light-on-primary-container border border-primary-90',
    info: 'bg-info-95 text-info-30 border border-info-90',
    warning: 'bg-warning-95 text-warning-30 border border-warning-90',
    error: 'bg-error-95 text-error-30 border border-error-90',
    neutral: 'bg-lab-canvas text-slate-muted border border-hairline-border',
  };
  return (
    <span className={`inline-flex items-center px-2 py-0.5 rounded-full text-[12px] font-medium whitespace-nowrap ${styles[variant]}`}>
      {label}
    </span>
  );
}
