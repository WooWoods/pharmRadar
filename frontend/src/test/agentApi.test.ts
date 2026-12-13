import { afterEach, describe, expect, it, vi } from 'vitest';
import { AgentStreamError, runAgent } from '../components/agent/agentApi';
import type { AgentEvent } from '../components/agent/types';

const encoder = new TextEncoder();

function frame(payload: object): string {
  return `data: ${JSON.stringify(payload)}\n\n`;
}

function streamResponse(chunks: string[]): Response {
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
      controller.close();
    },
  });
  return { ok: true, status: 200, body } as Response;
}

function errorResponse(status: number, body: unknown): Response {
  return { ok: false, status, json: async () => body } as Response;
}

async function collect(response: Response): Promise<AgentEvent[]> {
  vi.stubGlobal('fetch', vi.fn(async () => response));
  const events: AgentEvent[] = [];
  await runAgent({
    messages: [{ role: 'user', content: '整理药品数据' }],
    signal: new AbortController().signal,
    onEvent: (event) => events.push(event),
  });
  return events;
}

describe('runAgent', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('posts plain-text messages and yields every event in order', async () => {
    const artifact = {
      id: 'art_1',
      type: 'table',
      title: '药物清单',
      columns: [{ key: 'canonical_name', label: '药物', align: 'left' }],
      rows: [{ canonical_name: 'Pembrolizumab' }],
      note: '检索条件：无。',
      source_refs: ['t1'],
    };
    const chunks = [
      frame({ step: { phase: 'S1 规划', action: 'a', basis: 'b', result: 'c', next: 'd' } }),
      frame({ tool: { ref: 't1', name: 'search_drugs', args: {}, status: 'running' } }),
      frame({ tool: { ref: 't1', name: 'search_drugs', args: {}, status: 'ok', rows: 1, ms: 3 } }),
      frame({ artifact }),
      frame({ delta: '共 1 个药物。' }),
      frame({ done: { stop_reason: 'completed', steps: 3, elapsed_ms: 10, artifacts: 1, prompt_version: 'v1.0.0', usage: { prompt_tokens: 1, completion_tokens: 1, total_tokens: 2 } } }),
    ];
    const fetchMock = vi.fn(async () => streamResponse(chunks));
    vi.stubGlobal('fetch', fetchMock);

    const events: AgentEvent[] = [];
    await runAgent({
      messages: [{ role: 'user', content: '整理药品数据' }],
      signal: new AbortController().signal,
      onEvent: (event) => events.push(event),
    });

    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe('/api/v1/agent/run');
    expect(JSON.parse(String(init.body))).toEqual({
      messages: [{ role: 'user', content: '整理药品数据' }],
      locale: 'zh',
    });
    expect(events.map((event) => Object.keys(event)[0])).toEqual([
      'step',
      'tool',
      'tool',
      'artifact',
      'delta',
      'done',
    ]);
    expect(events[3]).toEqual({ artifact });
  });

  it('keeps a mid-stream error event and still finishes on done', async () => {
    const events = await collect(
      streamResponse([
        frame({ delta: '部分总结' }),
        frame({ error: { code: 'LLM_UPSTREAM_ERROR', message: '上游不可用' } }),
        frame({ done: { stop_reason: 'completed', steps: 2, elapsed_ms: 5, artifacts: 0, prompt_version: 'v1.0.0', usage: { prompt_tokens: 0, completion_tokens: 0, total_tokens: 0 } } }),
      ]),
    );

    expect(events[1]).toEqual({ error: { code: 'LLM_UPSTREAM_ERROR', message: '上游不可用' } });
    expect(events[2]).toHaveProperty('done');
  });

  it('rejects with the backend error code', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        errorResponse(400, { error_code: 'LLM_NOT_CONFIGURED', message: 'LLM is not configured' }),
      ),
    );

    await expect(
      runAgent({
        messages: [{ role: 'user', content: 'x' }],
        signal: new AbortController().signal,
        onEvent: () => {},
      }),
    ).rejects.toMatchObject({ code: 'LLM_NOT_CONFIGURED', message: 'LLM is not configured' });
  });

  it('rejects when the stream ends without a done event', async () => {
    await expect(collect(streamResponse([frame({ delta: '半截' })]))).rejects.toBeInstanceOf(
      AgentStreamError,
    );
  });
});
