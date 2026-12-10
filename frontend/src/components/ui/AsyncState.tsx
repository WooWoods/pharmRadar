import { AlertTriangle, ChevronLeft, ChevronRight, Inbox, RotateCw } from 'lucide-react';
import { ApiError } from '../../api/client';
import type { BadgeVariant } from './statusVariants';

export function TableSkeleton({ rows = 6, cols = 5 }: { rows?: number; cols?: number }) {
  return (
    <div className="p-4 flex flex-col gap-3" role="status" aria-label="正在加载数据">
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
  title = '暂无匹配记录',
  description = '请调整筛选条件，或前往采集控制台同步最新数据。',
  action,
}: {
  title?: string;
  description?: string;
  action?: React.ReactNode;
}) {
  return (
    <div className="py-12 px-6 flex flex-col items-center justify-center text-center gap-2">
      <div className="w-10 h-10 rounded-full bg-lab-canvas border border-hairline-border flex items-center justify-center text-slate-muted">
        <Inbox className="w-5 h-5" strokeWidth={1.5} />
      </div>
      <p className="text-[14px] font-semibold text-slate-ink mt-1">{title}</p>
      <p className="text-[13px] text-slate-muted max-w-md">{description}</p>
      {action ? <div className="mt-2">{action}</div> : null}
    </div>
  );
}

export function ErrorState({
  title = '数据加载失败',
  message,
  error,
  onRetry,
}: {
  title?: string;
  message?: string;
  error?: unknown;
  onRetry?: () => void;
}) {
  const isOffsetLimit =
    error instanceof ApiError && error.errorCode === 'ANTI_SCRAPE_OFFSET_LIMIT';
  const displayMessage = isOffsetLimit
    ? '无筛选条件下最多浏览前 1,000 条记录，请输入关键词或选择筛选条件后再翻页。'
    : (message ?? '无法连接后端服务，请检查接口状态后重试。');
  return (
    <div className="py-10 px-6 flex flex-col items-center justify-center text-center gap-2" role="alert">
      <div className="w-10 h-10 rounded-full bg-error-95 border border-error-90 flex items-center justify-center text-error-30">
        <AlertTriangle className="w-5 h-5" strokeWidth={1.5} />
      </div>
      <p className="text-[14px] font-semibold text-slate-ink mt-1">{title}</p>
      <p className="text-[13px] text-slate-muted max-w-md">{displayMessage}</p>
      {onRetry ? (
        <button
          type="button"
          onClick={onRetry}
          className="mt-2 inline-flex items-center gap-1.5 px-3 py-1.5 rounded bg-panel-white border border-hairline-border text-[13px] font-medium text-slate-ink hover:bg-neutral-95 transition-colors duration-150 ease-out"
        >
          <RotateCw className="w-3.5 h-3.5 text-slate-muted" strokeWidth={1.5} />
          <span>重新加载</span>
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
          第 {start.toLocaleString('en-US')}–{end.toLocaleString('en-US')} 条 / 共{' '}
          {total.toLocaleString('en-US')} 条
        </span>
        {reachedUnfilteredLimit ? (
          <span className="text-warning-30 bg-warning-95 border border-warning-90 px-2 py-0.5 rounded">
            无筛选条件下最多翻阅前 {maxUnfilteredOffset.toLocaleString('en-US')} 条，请输入关键词或筛选条件继续浏览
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
          <span>上一页</span>
        </button>
        <button
          type="button"
          disabled={!canNext}
          onClick={() => onPageChange(nextOffset)}
          className="inline-flex items-center gap-1 px-2.5 py-1 rounded border border-hairline-border bg-panel-white text-slate-ink font-medium hover:bg-neutral-95 disabled:opacity-40 disabled:cursor-not-allowed transition-colors duration-150 ease-out"
        >
          <span>下一页</span>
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
