import { Search, X } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useDrugs } from '../hooks/usePharmQueries';
import { EmptyState, ErrorState, StatusBadge, TableSkeleton } from './ui/AsyncState';
import { getPhaseVariant } from './ui/statusVariants';

export function CommandSearchModal({
  open,
  onClose,
}: {
  open: boolean;
  onClose: () => void;
}) {
  const navigate = useNavigate();
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [rawInput, setRawInput] = useState('');
  const [debouncedQuery, setDebouncedQuery] = useState('');
  const [isComposing, setIsComposing] = useState(false);

  useEffect(() => {
    if (!open) return;
    const timer = window.setTimeout(() => {
      inputRef.current?.focus();
    }, 30);
    return () => window.clearTimeout(timer);
  }, [open]);

  useEffect(() => {
    if (isComposing) return;
    const timer = window.setTimeout(() => {
      setDebouncedQuery(rawInput.trim());
    }, 220);
    return () => window.clearTimeout(timer);
  }, [rawInput, isComposing]);

  useEffect(() => {
    if (!open) return;
    const handleKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        onClose();
      }
    };
    window.addEventListener('keydown', handleKey);
    return () => window.removeEventListener('keydown', handleKey);
  }, [open, onClose]);

  const drugsQuery = useDrugs({
    q: debouncedQuery || undefined,
    limit: 8,
  });

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 bg-slate-ink/30 flex items-start justify-center pt-20 px-4"
      role="dialog"
      aria-modal="true"
      aria-label="全局药物与靶点检索"
      onClick={onClose}
    >
      <div
        className="w-full max-w-xl bg-panel-white border border-hairline-border rounded-lg overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="px-4 py-3 border-b border-hairline-border flex items-center gap-2.5">
          <Search className="w-4 h-4 text-deep-teal shrink-0" strokeWidth={1.5} />
          <input
            id="command-search-input"
            name="command_search"
            ref={inputRef}
            type="text"
            value={rawInput}
            onChange={(e) => setRawInput(e.target.value)}
            onCompositionStart={() => setIsComposing(true)}
            onCompositionEnd={(e) => {
              setIsComposing(false);
              setDebouncedQuery(e.currentTarget.value.trim());
            }}
            placeholder="输入药物代号（DS-8201）、通用名或靶点..."
            className="w-full border-0 bg-transparent p-0 text-[14px] text-slate-ink placeholder:text-slate-muted focus:ring-0 focus:outline-none"
          />
          <button
            type="button"
            onClick={onClose}
            aria-label="关闭检索弹窗"
            className="inline-flex items-center justify-center px-2 py-0.5 rounded border border-hairline-border text-[12px] font-mono text-slate-muted hover:text-slate-ink"
          >
            <X className="w-3.5 h-3.5" strokeWidth={1.5} />
          </button>
        </div>

        <div className="max-h-96 overflow-y-auto">
          {drugsQuery.isLoading ? (
            <TableSkeleton rows={4} cols={3} />
          ) : drugsQuery.isError ? (
            <ErrorState
              title="检索服务暂不可用"
              message={drugsQuery.error.message}
              onRetry={() => void drugsQuery.refetch()}
            />
          ) : !drugsQuery.data || drugsQuery.data.items.length === 0 ? (
            <EmptyState
              title="未匹配到相关药物"
              description="尝试输入英文代号、INN 通用名或靶点基因缩写。"
            />
          ) : (
            <ul className="divide-y divide-hairline-border">
              {drugsQuery.data.items.map((drug) => (
                <li key={drug.id}>
                  <button
                    type="button"
                    onClick={() => {
                      onClose();
                      navigate(`/drugs/${drug.id}`);
                    }}
                    className="w-full px-4 py-2.5 text-left hover:bg-light-primary-container flex items-center justify-between gap-3 transition-colors duration-150 ease-out"
                  >
                    <div className="min-w-0">
                      <div className="text-[14px] font-medium text-slate-ink truncate">
                        {drug.canonical_name}
                        {drug.inn_name ? (
                          <span className="text-slate-muted font-normal ml-2">({drug.inn_name})</span>
                        ) : null}
                      </div>
                      <div className="text-[12px] text-slate-muted truncate">
                        {drug.modality}
                        {drug.targets.length > 0 ? ` · ${drug.targets.join(', ')}` : ''}
                      </div>
                    </div>
                    <StatusBadge
                      label={drug.highest_phase ?? '未知阶段'}
                      variant={getPhaseVariant(drug.highest_phase)}
                    />
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </div>
  );
}
