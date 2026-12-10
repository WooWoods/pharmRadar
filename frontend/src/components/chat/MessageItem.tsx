import { Bot, Check, Copy, RotateCcw, User } from 'lucide-react';
import { useEffect, useMemo, useRef, useState } from 'react';
import { AgentProgress } from '../agent/AgentProgress';
import { ArtifactCard } from '../agent/ArtifactCard';
import { AttachmentChip } from './AttachmentChip';
import { renderMarkdown } from './markdown';
import type { ChatMessage } from './types';

const COPY_RESET_MS = 1200;

async function copyText(text: string): Promise<void> {
  if (navigator.clipboard?.writeText) {
    await navigator.clipboard.writeText(text);
    return;
  }
  // Fallback for non-secure contexts where the async clipboard API is absent.
  const helper = document.createElement('textarea');
  helper.value = text;
  helper.setAttribute('readonly', '');
  helper.style.position = 'fixed';
  helper.style.opacity = '0';
  document.body.appendChild(helper);
  helper.select();
  document.execCommand('copy');
  document.body.removeChild(helper);
}

export function MessageItem({
  message,
  showRetry = false,
  onRetry,
  running = false,
}: {
  message: ChatMessage;
  showRetry?: boolean;
  onRetry?: () => void;
  /** True while this message is still being streamed by an agent run. */
  running?: boolean;
}) {
  const html = useMemo(() => renderMarkdown(message.content), [message.content]);
  const isUser = message.role === 'user';
  const [copied, setCopied] = useState(false);
  const copyTimerRef = useRef<number | null>(null);

  useEffect(
    () => () => {
      if (copyTimerRef.current !== null) window.clearTimeout(copyTimerRef.current);
    },
    [],
  );

  const handleCopyMessage = () => {
    void copyText(message.content)
      .then(() => {
        setCopied(true);
        if (copyTimerRef.current !== null) window.clearTimeout(copyTimerRef.current);
        copyTimerRef.current = window.setTimeout(() => {
          copyTimerRef.current = null;
          setCopied(false);
        }, COPY_RESET_MS);
      })
      .catch(() => {
        // Clipboard access denied: leave the button label unchanged.
      });
  };

  // The copy button lives inside rendered HTML, so handle its clicks by delegation.
  const handleClick = (event: React.MouseEvent<HTMLDivElement>) => {
    const target = event.target;
    if (!(target instanceof Element)) return;
    const button = target.closest('[data-copy-code]');
    if (!button) return;
    const encoded = button.getAttribute('data-copy-code');
    if (!encoded) return;

    void copyText(decodeURIComponent(encoded))
      .then(() => {
        button.setAttribute('data-copied', 'true');
        window.setTimeout(() => {
          if (button.isConnected) button.removeAttribute('data-copied');
        }, COPY_RESET_MS);
      })
      .catch(() => {
        // Clipboard access denied: leave the button label unchanged.
      });
  };

  return (
    <div className={`flex gap-2.5 py-3 ${isUser ? 'flex-row-reverse' : ''}`}>
      <div
        className={`w-7 h-7 rounded-full shrink-0 flex items-center justify-center mt-0.5 ${
          isUser ? 'bg-neutral-95 text-slate-muted' : 'bg-deep-teal text-on-deep-teal'
        }`}
        aria-hidden="true"
      >
        {isUser ? (
          <User className="w-3.5 h-3.5" strokeWidth={1.5} />
        ) : (
          <Bot className="w-3.5 h-3.5" strokeWidth={1.5} />
        )}
      </div>

      <div className={`min-w-0 flex flex-col gap-1 ${isUser ? 'items-end' : 'items-start'}`}>
        {message.agent ? <AgentProgress record={message.agent} running={running} /> : null}
        {message.attachments && message.attachments.length > 0 ? (
          <div className={`flex flex-wrap gap-1 ${isUser ? 'justify-end' : ''}`}>
            {message.attachments.map((attachment) => (
              <AttachmentChip key={attachment.id} attachment={attachment} />
            ))}
          </div>
        ) : null}
        {message.content ? (
          <div
            onClick={handleClick}
            className={
              isUser
                ? 'max-w-[85%] rounded-lg rounded-tr-sm px-3 py-2 bg-light-primary-container border border-primary-90 text-light-on-primary-container'
                : 'min-w-0'
            }
          >
            <div className="chat-message" dangerouslySetInnerHTML={{ __html: html }} />
          </div>
        ) : null}

        {message.agent?.artifacts.map((artifact) => (
          <ArtifactCard key={artifact.id} artifact={artifact} />
        ))}

        {message.content || (showRetry && onRetry) ? (
          <div className={`flex items-center gap-1 ${isUser ? 'justify-end' : ''}`}>
            {message.content ? (
              <button
                type="button"
                onClick={handleCopyMessage}
                className="inline-flex items-center gap-1 px-2 py-0.5 rounded border border-hairline-border text-[12px] text-slate-muted hover:text-slate-ink hover:bg-neutral-95 transition-colors duration-150 ease-out"
              >
                {copied ? (
                  <Check className="w-3 h-3 text-deep-teal" strokeWidth={2} />
                ) : (
                  <Copy className="w-3 h-3" strokeWidth={1.5} />
                )}
                <span>{copied ? '已复制' : '复制'}</span>
              </button>
            ) : null}
            {showRetry && onRetry ? (
              <button
                type="button"
                onClick={onRetry}
                className="inline-flex items-center gap-1 px-2 py-0.5 rounded border border-hairline-border text-[12px] text-slate-muted hover:text-slate-ink hover:bg-neutral-95 transition-colors duration-150 ease-out"
              >
                <RotateCcw className="w-3 h-3" strokeWidth={1.5} />
                <span>重新生成</span>
              </button>
            ) : null}
          </div>
        ) : null}
      </div>
    </div>
  );
}
