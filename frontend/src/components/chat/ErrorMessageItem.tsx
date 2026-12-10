import { RotateCcw } from 'lucide-react';
import type { ChatError } from './types';

export function ErrorMessageItem({
  error,
  onRetry,
}: {
  error: ChatError;
  onRetry?: () => void;
}) {
  return (
    <div className="my-3 px-3 py-2.5 rounded border border-error-90 bg-error-95 text-error-30">
      {error.code ? <div className="text-[12px] font-medium mb-0.5">{error.code}</div> : null}
      <div className="text-[13px] leading-[20px] break-words">{error.message}</div>
      {onRetry ? (
        <button
          type="button"
          onClick={onRetry}
          className="mt-2 inline-flex items-center gap-1 px-2 py-0.5 rounded border border-error-90 text-[12px] hover:bg-error-90 transition-colors duration-150 ease-out"
        >
          <RotateCcw className="w-3 h-3" strokeWidth={1.5} />
          <span>重试</span>
        </button>
      ) : null}
    </div>
  );
}
