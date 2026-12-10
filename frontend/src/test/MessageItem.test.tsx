import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { MessageItem } from '../components/chat/MessageItem';
import type { ChatMessage } from '../components/chat/types';

const writeText = vi.fn(async () => {});

function setClipboard(available: boolean): void {
  Object.defineProperty(navigator, 'clipboard', {
    configurable: true,
    value: available ? { writeText } : undefined,
  });
}

function copyButton(): HTMLElement {
  return screen.getByRole('button', { name: '复制' });
}

describe('MessageItem copy button', () => {
  beforeEach(() => {
    writeText.mockClear();
    setClipboard(true);
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it('copies an assistant message as written', async () => {
    const message: ChatMessage = { role: 'assistant', content: '奥希替尼是 **EGFR** 抑制剂。' };
    render(<MessageItem message={message} />);

    fireEvent.click(copyButton());

    await screen.findByRole('button', { name: '已复制' });
    expect(writeText).toHaveBeenCalledWith('奥希替尼是 **EGFR** 抑制剂。');
  });

  it('copies a user message', async () => {
    render(<MessageItem message={{ role: 'user', content: '按模态汇总药物' }} />);

    fireEvent.click(copyButton());

    await screen.findByRole('button', { name: '已复制' });
    expect(writeText).toHaveBeenCalledWith('按模态汇总药物');
  });

  it('shows the confirmation for a moment and then goes back', async () => {
    vi.useFakeTimers();
    render(<MessageItem message={{ role: 'user', content: '你好' }} />);

    await act(async () => {
      fireEvent.click(copyButton());
    });
    expect(screen.getByRole('button', { name: '已复制' })).toBeInTheDocument();

    act(() => {
      vi.advanceTimersByTime(1200);
    });
    expect(screen.getByRole('button', { name: '复制' })).toBeInTheDocument();
  });

  it('keeps the label when the clipboard is denied', async () => {
    writeText.mockRejectedValueOnce(new Error('denied'));
    render(<MessageItem message={{ role: 'user', content: '你好' }} />);

    fireEvent.click(copyButton());

    await act(async () => {});
    expect(screen.getByRole('button', { name: '复制' })).toBeInTheDocument();
  });

  it('falls back to execCommand where the clipboard API is absent', async () => {
    setClipboard(false);
    const execCommand = vi.fn(() => true);
    Object.defineProperty(document, 'execCommand', { configurable: true, value: execCommand });
    render(<MessageItem message={{ role: 'user', content: '你好' }} />);

    fireEvent.click(copyButton());

    await screen.findByRole('button', { name: '已复制' });
    expect(execCommand).toHaveBeenCalledWith('copy');
    expect(document.querySelector('textarea')).toBeNull();
  });

  it('sits next to the retry button on the last answer', () => {
    render(
      <MessageItem
        message={{ role: 'assistant', content: '答案' }}
        showRetry
        onRetry={() => {}}
      />,
    );

    expect(copyButton()).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '重新生成' })).toBeInTheDocument();
  });

  it('is not offered for a message that has no text', () => {
    render(<MessageItem message={{ role: 'assistant', content: '' }} />);

    expect(screen.queryByRole('button', { name: '复制' })).not.toBeInTheDocument();
  });
});
