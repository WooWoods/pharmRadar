import { buildApiUrl } from '../../api/client';
import { getStoredLocale, type Locale } from '../../i18n/localeContext';
import type { RequestMessage } from './requestMessages';

export const CHAT_STREAM_PATH = '/api/v1/chat/stream';

export class ChatStreamError extends Error {
  public readonly code: string;

  constructor(code: string, message: string) {
    super(message);
    this.name = 'ChatStreamError';
    this.code = code;
  }
}

export interface StreamChatParams {
  messages: RequestMessage[];
  temperature: number;
  locale?: Locale;
  signal: AbortSignal;
  onDelta: (delta: string) => void;
}

interface StreamEvent {
  delta?: string;
  done?: boolean;
  error?: { code?: string; message?: string };
}

export function isAbortError(error: unknown): boolean {
  return error instanceof Error && error.name === 'AbortError';
}

async function readHttpError(response: Response): Promise<ChatStreamError> {
  try {
    const body: unknown = await response.json();
    if (body && typeof body === 'object') {
      const record = body as Record<string, unknown>;
      if (typeof record.error_code === 'string' && typeof record.message === 'string') {
        return new ChatStreamError(record.error_code, record.message);
      }
      if (Array.isArray(record.detail)) {
        const messages = record.detail
          .map((item) => (item && typeof item === 'object' ? (item as { msg?: unknown }).msg : null))
          .filter((msg): msg is string => typeof msg === 'string');
        if (messages.length > 0) {
          return new ChatStreamError('VALIDATION_ERROR', messages.join('; '));
        }
      }
    }
  } catch {
    // Ignore non-JSON error body
  }
  return new ChatStreamError('HTTP_ERROR', `请求失败 (${response.status})`);
}

function readFrame(frame: string, onDelta: (delta: string) => void): boolean {
  let finished = false;
  for (const line of frame.split('\n')) {
    if (!line.startsWith('data:')) continue;
    const payload = JSON.parse(line.slice(5).trim()) as StreamEvent;
    if (payload.error) {
      throw new ChatStreamError(
        payload.error.code ?? 'LLM_UPSTREAM_ERROR',
        payload.error.message ?? '生成回复时出错',
      );
    }
    if (typeof payload.delta === 'string') onDelta(payload.delta);
    if (payload.done) finished = true;
  }
  return finished;
}

/**
 * POST the conversation to the backend and invoke `onDelta` for every text
 * chunk. Resolves once the server sends its `done` event; rejects with
 * `ChatStreamError` on HTTP or upstream failures, or with an `AbortError`
 * when the signal is aborted.
 */
export async function streamChat({
  messages,
  temperature,
  locale,
  signal,
  onDelta,
}: StreamChatParams): Promise<void> {
  const effectiveLocale = locale ?? getStoredLocale();
  const response = await fetch(buildApiUrl(CHAT_STREAM_PATH), {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'Accept-Language': effectiveLocale,
    },
    body: JSON.stringify({ messages, temperature, locale: effectiveLocale }),
    signal,
  });

  if (!response.ok) {
    throw await readHttpError(response);
  }
  if (!response.body) {
    throw new ChatStreamError('NO_STREAM', '服务端未返回可读流');
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let finished = false;

  const drain = (): void => {
    let boundary = buffer.indexOf('\n\n');
    while (boundary !== -1) {
      const frame = buffer.slice(0, boundary);
      buffer = buffer.slice(boundary + 2);
      if (readFrame(frame, onDelta)) finished = true;
      boundary = buffer.indexOf('\n\n');
    }
  };

  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    drain();
  }
  buffer += decoder.decode();
  if (buffer.trim()) finished = readFrame(buffer, onDelta) || finished;

  if (!finished) {
    throw new ChatStreamError('STREAM_INTERRUPTED', '连接中断，回复可能不完整');
  }
}
