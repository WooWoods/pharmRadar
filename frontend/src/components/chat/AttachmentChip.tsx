import { FileSpreadsheet, FileText, Image, Loader2, Paperclip, X } from 'lucide-react';
import { formatBytes } from './fileParser';
import type { Attachment, AttachmentKind } from './types';

const KIND_ICONS: Record<AttachmentKind, React.ComponentType<{ className?: string; strokeWidth?: number }>> = {
  text: FileText,
  pdf: FileText,
  word: FileText,
  excel: FileSpreadsheet,
  image: Image,
  unknown: Paperclip,
};

function statusText(attachment: Attachment): string {
  if (attachment.status === 'loading') return '解析中…';
  if (attachment.status === 'error') return attachment.error ?? '解析失败';
  return attachment.summary ?? formatBytes(attachment.size);
}

export function AttachmentChip({
  attachment,
  onRemove,
}: {
  attachment: Attachment;
  onRemove?: () => void;
}) {
  const Icon = KIND_ICONS[attachment.kind];
  const isError = attachment.status === 'error';

  return (
    <div
      className={`inline-flex items-center gap-1.5 max-w-full px-2 py-1 rounded border text-[12px] leading-[16px] ${
        isError
          ? 'border-error-90 bg-error-95 text-error-30'
          : 'border-hairline-border bg-panel-white text-slate-ink'
      }`}
    >
      {attachment.status === 'loading' ? (
        <Loader2 className="w-3.5 h-3.5 shrink-0 animate-spin text-slate-muted" strokeWidth={1.5} />
      ) : (
        <Icon className="w-3.5 h-3.5 shrink-0 text-slate-muted" strokeWidth={1.5} />
      )}
      <span className="truncate" title={attachment.name}>
        {attachment.name}
      </span>
      <span className={`shrink-0 ${isError ? '' : 'text-slate-muted'}`}>{statusText(attachment)}</span>
      {onRemove ? (
        <button
          type="button"
          onClick={onRemove}
          aria-label={`移除 ${attachment.name}`}
          className="shrink-0 w-4 h-4 rounded flex items-center justify-center text-slate-muted hover:text-slate-ink"
        >
          <X className="w-3 h-3" strokeWidth={1.5} />
        </button>
      ) : null}
    </div>
  );
}
