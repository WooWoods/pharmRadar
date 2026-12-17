import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ChatPanel } from '../components/chat/ChatPanel';
import { formatBytes } from '../components/chat/fileParser';
import { toRequestMessages } from '../components/chat/requestMessages';
import type { Attachment, ChatMessage } from '../components/chat/types';

const encoder = new TextEncoder();
const PIXEL_PNG =
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==';

function frame(payload: object): string {
  return `data: ${JSON.stringify(payload)}\n\n`;
}

interface FakeResponse {
  ok: boolean;
  status: number;
  body?: ReadableStream<Uint8Array>;
  json?: () => Promise<unknown>;
}

/**
 * Stream that emits `chunks` and then closes. With `keepOpen` it stays open
 * until the request is aborted, which is how a response still being generated
 * looks to the client.
 */
function streamResponse(
  chunks: string[],
  options: { signal?: AbortSignal | null; keepOpen?: boolean } = {},
): FakeResponse {
  const body = new ReadableStream<Uint8Array>({
    start(controller: ReadableStreamDefaultController<Uint8Array>) {
      for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
      if (options.keepOpen) {
        options.signal?.addEventListener('abort', () => {
          controller.error(new DOMException('The operation was aborted.', 'AbortError'));
        });
      } else {
        controller.close();
      }
    },
  });
  return { ok: true, status: 200, body };
}

function errorResponse(status: number, body: unknown): FakeResponse {
  return { ok: false, status, json: async () => body };
}

/** Stub fetch; `/api/v1/chat/status` is answered first so tests only handle the chat stream. */
function mockFetch(
  implementation: (url: string, init: RequestInit) => FakeResponse,
  options: { configured?: boolean } = {},
) {
  const fetchMock = vi.fn((url: string | URL | Request, init?: RequestInit) => {
    const target = String(url);
    if (target.startsWith('/api/v1/chat/status')) {
      return Promise.resolve({
        ok: true,
        status: 200,
        json: async () => ({ configured: options.configured ?? true, model: 'gpt-4o-mini' }),
      } satisfies FakeResponse);
    }
    return Promise.resolve(implementation(target, init ?? {}));
  });
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

function streamCalls(fetchMock: ReturnType<typeof mockFetch>) {
  return fetchMock.mock.calls.filter(([url]) => String(url) === '/api/v1/chat/stream');
}

function requestBody(fetchMock: ReturnType<typeof mockFetch>, call = 0): Record<string, unknown> {
  const [, init] = streamCalls(fetchMock)[call];
  return JSON.parse(String(init?.body)) as Record<string, unknown>;
}

function renderPanel() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={queryClient}>
      <ChatPanel />
    </QueryClientProvider>,
  );
}

function fileInput(): HTMLInputElement {
  const input = document.querySelector('input[type="file"]');
  if (!input) throw new Error('file input not found');
  return input as HTMLInputElement;
}

async function attach(files: File[]) {
  fireEvent.change(fileInput(), { target: { files } });
}

describe('ChatPanel', () => {
  beforeEach(() => {
    localStorage.clear();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('sends the system role and user message, then renders the streamed reply', async () => {
    const fetchMock = mockFetch(() =>
      streamResponse([
        frame({ delta: '奥希替尼' }),
        frame({ delta: '是 EGFR 抑制剂。' }),
        frame({ done: true }),
      ]),
    );

    renderPanel();
    const input = screen.getByLabelText('输入问题');
    fireEvent.change(input, { target: { value: '奥希替尼是什么？' } });
    fireEvent.keyDown(input, { key: 'Enter' });

    await waitFor(() => expect(screen.getByText('奥希替尼是 EGFR 抑制剂。')).toBeInTheDocument());
    expect(screen.getByText('奥希替尼是什么？')).toBeInTheDocument();

    const body = requestBody(fetchMock);
    const messages = body.messages as { role: string; content: string }[];
    expect(messages[0].role).toBe('system');
    expect(messages[1]).toEqual({ role: 'user', content: '奥希替尼是什么？' });
    expect(body.temperature).toBe(0.6);

    // The reply shows while it streams; it is archived and persisted once the stream ends.
    await waitFor(() => {
      const stored = JSON.parse(localStorage.getItem('pharmradar.chat.messages') ?? '[]');
      expect(stored).toEqual([
        { role: 'user', content: '奥希替尼是什么？' },
        { role: 'assistant', content: '奥希替尼是 EGFR 抑制剂。' },
      ]);
    });
  });

  it('shows the backend error and retries without the failed answer', async () => {
    const fetchMock = mockFetch(() => {
      if (streamCalls(fetchMock).length === 1) {
        return errorResponse(400, {
          error_code: 'LLM_NOT_CONFIGURED',
          message: 'LLM is not configured: set openai_apikey in .env first.',
        });
      }
      return streamResponse([frame({ delta: '已配置' }), frame({ done: true })]);
    });

    renderPanel();
    const input = screen.getByLabelText('输入问题');
    fireEvent.change(input, { target: { value: '你好' } });
    fireEvent.keyDown(input, { key: 'Enter' });

    await waitFor(() =>
      expect(
        screen.getByText('LLM is not configured: set openai_apikey in .env first.'),
      ).toBeInTheDocument(),
    );
    expect(screen.getByText('LLM_NOT_CONFIGURED')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '重试' }));

    await waitFor(() => expect(screen.getByText('已配置')).toBeInTheDocument());
    expect(screen.queryByText('LLM_NOT_CONFIGURED')).not.toBeInTheDocument();
    expect(requestBody(fetchMock, 1).messages).toEqual([
      expect.objectContaining({ role: 'system' }),
      { role: 'user', content: '你好' },
    ]);
  });

  it('keeps the partial answer when generation is stopped', async () => {
    mockFetch((_url, init) =>
      streamResponse([frame({ delta: '部分回答' })], {
        signal: init.signal as AbortSignal | undefined,
        keepOpen: true,
      }),
    );

    renderPanel();
    const input = screen.getByLabelText('输入问题');
    fireEvent.change(input, { target: { value: '讲慢一点' } });
    fireEvent.keyDown(input, { key: 'Enter' });

    await waitFor(() => expect(screen.getByText('部分回答')).toBeInTheDocument());
    fireEvent.click(screen.getByRole('button', { name: '停止生成' }));

    await waitFor(() => expect(screen.getByRole('button', { name: '发送' })).toBeInTheDocument());
    expect(screen.getByText('部分回答')).toBeInTheDocument();
    await waitFor(() => {
      const stored = JSON.parse(localStorage.getItem('pharmradar.chat.messages') ?? '[]');
      expect(stored.at(-1)).toEqual({ role: 'assistant', content: '部分回答' });
    });
  });

  it('restores the saved conversation and clears it on demand', async () => {
    localStorage.setItem(
      'pharmradar.chat.messages',
      JSON.stringify([{ role: 'user', content: '之前的问题' }]),
    );
    mockFetch(() => streamResponse([frame({ done: true })]));

    renderPanel();
    expect(screen.getByText('之前的问题')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '清空对话' }));

    await waitFor(() => expect(screen.queryByText('之前的问题')).not.toBeInTheDocument());
    expect(localStorage.getItem('pharmradar.chat.messages')).toBe('[]');
  });

  it('renders desktop collapse button when onCollapse is provided and invokes it on click', () => {
    mockFetch(() => streamResponse([frame({ done: true })]));
    const onCollapse = vi.fn();
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={queryClient}>
        <ChatPanel onCollapse={onCollapse} />
      </QueryClientProvider>,
    );

    fireEvent.click(screen.getByRole('button', { name: '收起 AI 情报助手' }));
    expect(onCollapse).toHaveBeenCalledTimes(1);
  });

  it('disables upload until the backend reports a configured LLM', async () => {
    mockFetch(() => streamResponse([frame({ done: true })]), { configured: false });

    renderPanel();

    await waitFor(() =>
      expect(screen.getByRole('button', { name: '上传文件' })).toBeDisabled(),
    );
    expect(screen.getByRole('button', { name: '上传文件' })).toHaveAttribute(
      'title',
      '请先在 backend/.env 配置 openai_apikey',
    );
    expect(screen.getByText(/LLM 未配置/)).toBeInTheDocument();
  });

  it('sends the extracted text of a text file with the message', async () => {
    const fetchMock = mockFetch(() => streamResponse([frame({ done: true })]));

    renderPanel();
    await waitFor(() => expect(screen.getByRole('button', { name: '上传文件' })).toBeEnabled());

    const text = 'EGFR 耐药机制\n1. T790M';
    await attach([new File([text], 'notes.txt', { type: 'text/plain' })]);
    await waitFor(() => expect(screen.getByText(`${text.length} 字`)).toBeInTheDocument());

    fireEvent.click(screen.getByRole('button', { name: '发送' }));

    await waitFor(() => expect(streamCalls(fetchMock)).toHaveLength(1));
    const messages = requestBody(fetchMock).messages as { role: string; content: string }[];
    expect(messages[1].content).toContain(`【附件 1：notes.txt（文本，${text.length} 字）】`);
    expect(messages[1].content).toContain(text);
    // No typed question: a default instruction is added.
    expect(messages[1].content).toContain('请阅读并总结以上附件内容。');

    await waitFor(() => {
      const stored = JSON.parse(localStorage.getItem('pharmradar.chat.messages') ?? '[]');
      expect(stored[0].attachments[0]).toMatchObject({
        name: 'notes.txt',
        kind: 'text',
        status: 'ready',
        text: 'EGFR 耐药机制\n1. T790M',
      });
    });
  });

  it('sends images as image parts and leaves their data out of storage', async () => {
    const fetchMock = mockFetch(() => streamResponse([frame({ done: true })]));

    renderPanel();
    await waitFor(() => expect(screen.getByRole('button', { name: '上传文件' })).toBeEnabled());

    const image = new File([Uint8Array.from(atob(PIXEL_PNG), (c) => c.charCodeAt(0))], 'chart.png', {
      type: 'image/png',
    });
    await attach([image]);
    await waitFor(() => expect(screen.getByText(formatBytes(image.size))).toBeInTheDocument());

    fireEvent.change(screen.getByLabelText('输入问题'), { target: { value: '这张图说明了什么？' } });
    fireEvent.click(screen.getByRole('button', { name: '发送' }));

    await waitFor(() => expect(streamCalls(fetchMock)).toHaveLength(1));
    const messages = requestBody(fetchMock).messages as {
      role: string;
      content: { type: string; text?: string; image_url?: { url: string } }[];
    }[];
    expect(messages[1].content[0].type).toBe('text');
    expect(messages[1].content[0].text).toContain(
      `【附件 1：chart.png（图片，${formatBytes(image.size)}）】`,
    );
    expect(messages[1].content[1]).toEqual({
      type: 'image_url',
      image_url: { url: expect.stringMatching(/^data:image\/png;base64,/) },
    });

    await waitFor(() => {
      const stored = JSON.parse(localStorage.getItem('pharmradar.chat.messages') ?? '[]');
      expect(stored[0].attachments[0]).toMatchObject({ name: 'chart.png', kind: 'image' });
      expect(stored[0].attachments[0].dataUrl).toBeUndefined();
    });
  });

  it('blocks sending until a failed attachment is removed', async () => {
    mockFetch(() => streamResponse([frame({ done: true })]));

    renderPanel();
    await waitFor(() => expect(screen.getByRole('button', { name: '上传文件' })).toBeEnabled());

    await attach([new File(['binary'], 'archive.zip', { type: 'application/zip' })]);

    await waitFor(() => expect(screen.getByText('不支持的文件类型')).toBeInTheDocument());
    expect(screen.getByRole('button', { name: '发送' })).toBeDisabled();

    fireEvent.click(screen.getByRole('button', { name: '移除 archive.zip' }));
    await waitFor(() => expect(screen.queryByText('不支持的文件类型')).not.toBeInTheDocument());
    expect(screen.getByRole('button', { name: '发送' })).toBeDisabled();

    fireEvent.change(screen.getByLabelText('输入问题'), { target: { value: '你好' } });
    expect(screen.getByRole('button', { name: '发送' })).toBeEnabled();
  });
});

function imageAttachment(id: string): Attachment {
  return {
    id,
    name: `${id}.png`,
    kind: 'image',
    mimeType: 'image/png',
    size: 10,
    status: 'ready',
    dataUrl: `data:image/png;base64,${PIXEL_PNG}`,
  };
}

describe('toRequestMessages', () => {
  it('sends only the four most recent images and notes the older ones', () => {
    const messages: ChatMessage[] = [1, 2, 3, 4, 5].map((n) => ({
      role: 'user' as const,
      content: `第 ${n} 张`,
      attachments: [imageAttachment(`img${n}`)],
    }));

    const result = toRequestMessages(messages, '', 40);

    const imageCounts = result.map((message) =>
      Array.isArray(message.content)
        ? message.content.filter((part) => part.type === 'image_url').length
        : 0,
    );
    expect(imageCounts).toEqual([0, 1, 1, 1, 1]);
    // An omitted image leaves only text, so the message stays a plain string.
    expect(result[0].content).toContain('（图片未随本次请求发送）');
    const last = result[4].content as { type: string; text: string }[];
    expect(last[0].text).toContain('图片内容见下方图片。');
  });

  it('drops the system role when it is blank and keeps plain messages as strings', () => {
    const result = toRequestMessages([{ role: 'user', content: '你好' }], '   ', 40);
    expect(result).toEqual([{ role: 'user', content: '你好' }]);
  });
});
