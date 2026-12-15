import { buildApiUrl } from '../../api/client';
import { getStoredLocale, type Locale } from '../../i18n/localeContext';
import type { AgentEvent, AgentMessage } from './types';

export const AGENT_RUN_PATH = '/api/v1/agent/run';

export class AgentStreamError extends Error {
  public readonly code: string;

  constructor(code: string, message: string) {
    super(message);
    this.name = 'AgentStreamError';
    this.code = code;
  }
}

export interface RunAgentParams {
  messages: AgentMessage[];
  locale?: Locale;
  signal: AbortSignal;
  onEvent: (event: AgentEvent) => void;
}

export function isAbortError(error: unknown): boolean {
  return error instanceof Error && error.name === 'AbortError';
}

async function readHttpError(response: Response): Promise<AgentStreamError> {
  try {
    const body: unknown = await response.json();
    if (body && typeof body === 'object') {
      const record = body as Record<string, unknown>;
      if (typeof record.error_code === 'string' && typeof record.message === 'string') {
        return new AgentStreamError(record.error_code, record.message);
      }
      if (Array.isArray(record.detail)) {
        const messages = record.detail
          .map((item) => (item && typeof item === 'object' ? (item as { msg?: unknown }).msg : null))
          .filter((msg): msg is string => typeof msg === 'string');
        if (messages.length > 0) {
          return new AgentStreamError('VALIDATION_ERROR', messages.join('; '));
        }
      }
    }
  } catch {
    // Ignore non-JSON error body
  }
  return new AgentStreamError('HTTP_ERROR', `请求失败 (${response.status})`);
}

function readFrame(frame: string, onEvent: (event: AgentEvent) => void): boolean {
  let finished = false;
  for (const line of frame.split('\n')) {
    if (!line.startsWith('data:')) continue;
    const payload = JSON.parse(line.slice(5).trim()) as AgentEvent & { error?: { code?: string } };
    if (payload.error) {
      // The run failed mid-stream; the backend sends `done` after it as well.
      onEvent(payload);
      continue;
    }
    onEvent(payload);
    if ('done' in payload) finished = true;
  }
  return finished;
}

/**
 * POST the task to the agent and invoke `onEvent` for every server-sent event.
 * Resolves once the server sends its `done` event; rejects with an
 * `AgentStreamError` on HTTP failures or a cut-off stream, or with an
 * `AbortError` when the signal is aborted.
 */
export async function runAgent({ messages, locale, signal, onEvent }: RunAgentParams): Promise<void> {
  const effectiveLocale = locale ?? getStoredLocale();
  const response = await fetch(buildApiUrl(AGENT_RUN_PATH), {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'Accept-Language': effectiveLocale,
    },
    body: JSON.stringify({ messages, locale: effectiveLocale }),
    signal,
  });

  if (!response.ok) {
    throw await readHttpError(response);
  }
  if (!response.body) {
    throw new AgentStreamError('NO_STREAM', '服务端未返回可读流');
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
      if (readFrame(frame, onEvent)) finished = true;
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
  if (buffer.trim()) finished = readFrame(buffer, onEvent) || finished;

  if (!finished) {
    throw new AgentStreamError('STREAM_INTERRUPTED', '连接中断，任务可能未完成');
  }
}
