import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ArtifactPanel } from '../components/agent/ArtifactPanel';
import { AgentWorkspaceProvider } from '../components/agent/workspace';
import { useAgentWorkspace } from '../components/agent/workspaceContext';
import { ChatPanel } from '../components/chat/ChatPanel';

const encoder = new TextEncoder();

function frame(payload: object): string {
  return `data: ${JSON.stringify(payload)}\n\n`;
}

interface FakeResponse {
  ok: boolean;
  status: number;
  body?: ReadableStream<Uint8Array>;
  json?: () => Promise<unknown>;
}

function streamResponse(chunks: string[]): FakeResponse {
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
      controller.close();
    },
  });
  return { ok: true, status: 200, body };
}

function errorResponse(status: number, body: unknown): FakeResponse {
  return { ok: false, status, json: async () => body };
}

function mockFetch(implementation: (url: string, init: RequestInit) => FakeResponse) {
  const fetchMock = vi.fn((url: string | URL | Request, init?: RequestInit) => {
    const target = String(url);
    if (target.startsWith('/api/v1/chat/status')) {
      return Promise.resolve({
        ok: true,
        status: 200,
        json: async () => ({ configured: true, model: 'deepseek-flash' }),
      } satisfies FakeResponse);
    }
    return Promise.resolve(implementation(target, init ?? {}));
  });
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

const ARTIFACT = {
  id: 'art_1',
  type: 'table',
  title: '按模态汇总',
  columns: [
    { key: 'name', label: '模态', align: 'left' },
    { key: 'count', label: '药物数', align: 'right' },
  ],
  rows: [
    { name: 'SMALL_MOLECULE', count: 4060 },
    { name: 'MONOCLONAL_ANTIBODY', count: 1163 },
  ],
  note: '检索条件：无；按模态分组。',
  source_refs: ['t1'],
};

const DONE = {
  stop_reason: 'completed',
  steps: 3,
  elapsed_ms: 1200,
  artifacts: 1,
  prompt_version: 'v1.0.0',
  usage: { prompt_tokens: 100, completion_tokens: 20, total_tokens: 120 },
};

function successfulRun(): string[] {
  return [
    frame({ step: { phase: 'S1 规划', action: '解析任务', basis: '任务', result: '规划', next: '调用 LLM' } }),
    frame({ tool: { ref: 't1', name: 'aggregate_drugs', args: { group_by: 'modality' }, status: 'running' } }),
    frame({ tool: { ref: 't1', name: 'aggregate_drugs', args: { group_by: 'modality' }, status: 'ok', rows: 2, ms: 8 } }),
    frame({ artifact: ARTIFACT }),
    frame({ delta: '共 2 个模态。' }),
    frame({ done: DONE }),
  ];
}

/** Mirrors the layout: the panel is mounted only while the workspace says it is open. */
function PanelSlot() {
  const { open } = useAgentWorkspace();
  return open ? <ArtifactPanel variant="rail" /> : null;
}

function renderAgent() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={queryClient}>
      <AgentWorkspaceProvider>
        <ChatPanel />
        <PanelSlot />
      </AgentWorkspaceProvider>
    </QueryClientProvider>,
  );
}

async function sendText(task: string) {
  const input = screen.getByLabelText('输入问题');
  fireEvent.change(input, { target: { value: task } });
  fireEvent.keyDown(input, { key: 'Enter' });
}

async function sendTask(task: string) {
  fireEvent.click(screen.getByRole('button', { name: 'Agent 制表模式' }));
  await sendText(task);
}

describe('ChatPanel agent mode', () => {
  beforeEach(() => {
    localStorage.clear();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('runs the agent and opens the generated table from the chat card', async () => {
    const fetchMock = mockFetch(() => streamResponse(successfulRun()));
    renderAgent();

    expect(screen.queryByLabelText('数据产出')).not.toBeInTheDocument();
    await sendTask('按模态汇总药物');

    // The run posts plain text only, with no system role.
    const [url, init] = fetchMock.mock.calls.find(([target]) => String(target) === '/api/v1/agent/run') as unknown as [string, RequestInit];
    expect(url).toBe('/api/v1/agent/run');
    expect(JSON.parse(String(init.body))).toEqual({
      messages: [{ role: 'user', content: '按模态汇总药物' }],
      locale: 'zh',
    });

    await waitFor(() => expect(screen.getByText('共 2 个模态。')).toBeInTheDocument());
    expect(
      screen.getByText(/Agent 过程 · 1 个阶段 · 1 次工具调用 · 1 次成功 · 已完成 · 1\.2 秒/),
    ).toBeInTheDocument();

    // The card is in the chat; the table itself waits in the panel.
    const card = screen.getByRole('button', { name: /2 行 · 2 列/ });
    expect(card).toHaveTextContent('按模态汇总');
    expect(card).toHaveTextContent('点击查看');
    expect(screen.queryByLabelText('数据产出')).not.toBeInTheDocument();

    fireEvent.click(card);

    const panel = await screen.findByLabelText('数据产出');
    expect(panel).toHaveTextContent('1 张表');
    expect(screen.getByRole('heading', { name: '按模态汇总' })).toBeInTheDocument();
    expect(screen.getByText('SMALL_MOLECULE')).toBeInTheDocument();
    expect(screen.getByText('4,060')).toBeInTheDocument();
    expect(screen.getByText('检索条件：无；按模态分组。')).toBeInTheDocument();
  });

  it('reopens a cached table from the restored conversation', async () => {
    mockFetch(() => streamResponse(successfulRun()));
    const first = renderAgent();
    await sendTask('按模态汇总药物');
    await waitFor(() => expect(screen.getByText('共 2 个模态。')).toBeInTheDocument());
    first.unmount();

    renderAgent();

    expect(screen.getByText('共 2 个模态。')).toBeInTheDocument();
    expect(screen.getByText(/Agent 过程/)).toBeInTheDocument();
    // The table came back from the cache, but the panel waits to be asked for.
    expect(screen.queryByLabelText('数据产出')).not.toBeInTheDocument();
    const card = screen.getByRole('button', { name: /2 行 · 2 列/ });
    expect(card).toBeEnabled();
    expect(card).toHaveTextContent('点击查看');

    fireEvent.click(card);

    const panel = await screen.findByLabelText('数据产出');
    expect(within(panel).getByRole('heading', { name: '按模态汇总' })).toBeInTheDocument();
    expect(within(panel).getByText('SMALL_MOLECULE')).toBeInTheDocument();
    expect(within(panel).getByText('4,060')).toBeInTheDocument();
  });

  it('keeps tables from different runs apart', async () => {
    let calls = 0;
    mockFetch(() => {
      calls += 1;
      const artifact =
        calls === 1
          ? ARTIFACT
          : {
              ...ARTIFACT,
              id: 'run-b-1',
              rows: [{ name: 'ADC', count: 45 }],
            };
      return streamResponse([
        frame({ artifact }),
        frame({ delta: '好了。' }),
        frame({ done: DONE }),
      ]);
    });
    renderAgent();

    await sendTask('第一次');
    await waitFor(() => expect(screen.getByRole('button', { name: /2 行 · 2 列/ })).toBeInTheDocument());
    await sendText('第二次');
    await waitFor(() => expect(screen.getByRole('button', { name: /1 行 · 2 列/ })).toBeInTheDocument());

    // Each card opens the panel on its own table only; neither run overwrote
    // the other even though both tables carry the same title.
    fireEvent.click(screen.getByRole('button', { name: /2 行 · 2 列/ }));
    let panel = await screen.findByLabelText('数据产出');
    expect(within(panel).getByText('SMALL_MOLECULE')).toBeInTheDocument();
    expect(within(panel).queryByText('ADC')).not.toBeInTheDocument();
    expect(within(panel).getByRole('heading', { name: '按模态汇总' })).toBeInTheDocument();
    expect(within(panel).getByText('1 / 2 · 2 张表')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /1 行 · 2 列/ }));
    panel = await screen.findByLabelText('数据产出');
    expect(within(panel).getByText('ADC')).toBeInTheDocument();
    expect(within(panel).queryByText('SMALL_MOLECULE')).not.toBeInTheDocument();
    expect(within(panel).getAllByRole('heading', { name: '按模态汇总' })).toHaveLength(1);
    expect(within(panel).getByText('2 / 2 · 2 张表')).toBeInTheDocument();
  });

  it('shows a mid-stream error and retries the same task', async () => {
    let calls = 0;
    mockFetch(() => {
      calls += 1;
      if (calls === 1) {
        return streamResponse([
          frame({ error: { code: 'LLM_UPSTREAM_ERROR', message: '上游不可用' } }),
          frame({ done: { ...DONE, artifacts: 0, stop_reason: 'completed' } }),
        ]);
      }
      return streamResponse(successfulRun());
    });
    renderAgent();

    await sendTask('按模态汇总药物');

    await waitFor(() => expect(screen.getByText('上游不可用')).toBeInTheDocument());
    expect(screen.getByText('LLM_UPSTREAM_ERROR')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '重试' }));

    await waitFor(() => expect(screen.getByText('共 2 个模态。')).toBeInTheDocument());
    expect(screen.queryByText('上游不可用')).not.toBeInTheDocument();
  });

  it('clears the tables together with the conversation', async () => {
    mockFetch(() => streamResponse(successfulRun()));
    renderAgent();

    await sendTask('按模态汇总药物');
    await waitFor(() => expect(screen.getByText('共 2 个模态。')).toBeInTheDocument());
    fireEvent.click(screen.getByRole('button', { name: /2 行 · 2 列/ }));
    await screen.findByLabelText('数据产出');

    fireEvent.click(screen.getByRole('button', { name: '清空对话' }));

    expect(screen.queryByLabelText('数据产出')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /2 行 · 2 列/ })).not.toBeInTheDocument();
    expect(localStorage.getItem('pharmradar.agent.artifacts')).toBeNull();
  });

  it('reports an HTTP failure from the agent endpoint', async () => {
    mockFetch(() =>
      errorResponse(400, {
        error_code: 'LLM_NOT_CONFIGURED',
        message: 'LLM is not configured: set openai_apikey in .env first.',
      }),
    );
    renderAgent();

    await sendTask('按模态汇总药物');

    await waitFor(() =>
      expect(
        screen.getByText('LLM is not configured: set openai_apikey in .env first.'),
      ).toBeInTheDocument(),
    );
  });

  it('remembers agent mode and disables file upload while it is on', async () => {
    mockFetch(() => streamResponse(successfulRun()));
    const first = renderAgent();

    const toggle = screen.getByRole('button', { name: 'Agent 制表模式' });
    expect(toggle).toHaveAttribute('aria-pressed', 'false');
    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByRole('button', { name: '上传文件' })).toBeDisabled();
    expect(screen.getByPlaceholderText('描述要整理的数据…')).toBeInTheDocument();

    first.unmount();
    renderAgent();

    expect(screen.getByRole('button', { name: 'Agent 制表模式' })).toHaveAttribute(
      'aria-pressed',
      'true',
    );
  });
});

describe('ChatPanel agent mode with a chart', () => {
  beforeEach(() => {
    localStorage.clear();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('opens the generated chart from the chat card', async () => {
    const chart = {
      id: 'art_1',
      type: 'chart',
      title: '试验阶段分布',
      chart: {
        kind: 'hbar',
        category_label: '阶段',
        value_label: '试验数',
        series: [
          { name: 'PHASE2', value: 3111, emphasized: false },
          { name: 'PHASE3', value: 1217, emphasized: true },
        ],
      },
      note: '检索条件：无；按阶段分组。',
      source_refs: ['t1'],
    };
    mockFetch(() =>
      streamResponse([
        frame({ tool: { ref: 't1', name: 'aggregate_trials', args: {}, status: 'ok', rows: 2, ms: 7 } }),
        frame({ artifact: chart }),
        frame({ delta: '共 2 个阶段。' }),
        frame({ done: DONE }),
      ]),
    );
    renderAgent();

    await sendTask('按阶段画一张试验分布图');

    await waitFor(() => expect(screen.getByText('共 2 个阶段。')).toBeInTheDocument());
    expect(screen.getByText('试验分组统计 · 2 行 · 7 ms')).toBeInTheDocument();
    const card = screen.getByRole('button', { name: /2 个类别/ });
    expect(card).toHaveTextContent('试验阶段分布');

    fireEvent.click(card);

    await screen.findByLabelText('数据产出');
    expect(screen.getByRole('heading', { name: '试验阶段分布' })).toBeInTheDocument();
    expect(screen.getByText('2 个类别 · 试验数')).toBeInTheDocument();
    expect(screen.getByText('3,111')).toBeInTheDocument();
    expect(document.querySelectorAll('[data-bar]')).toHaveLength(2);
  });
});
