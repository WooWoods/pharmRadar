import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import { AppRoutes } from '../App';
import { EmptyState, ErrorState, TableSkeleton } from '../components/ui/AsyncState';

function renderWithRoute(route: string) {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
    },
  });

  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[route]}>
        <AppRoutes />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('AsyncState UI primitives', () => {
  it('renders loading, empty, and error states with retry callback', () => {
    const onRetry = vi.fn();
    render(
      <div>
        <TableSkeleton rows={2} cols={2} />
        <EmptyState title="暂无记录" />
        <ErrorState message="网络超时" onRetry={onRetry} />
      </div>,
    );

    expect(screen.getByRole('status', { name: '正在加载数据' })).toBeInTheDocument();
    expect(screen.getByText('暂无记录')).toBeInTheDocument();
    expect(screen.getByText('网络超时')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '重新加载' }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });
});

describe('Workbench routing', () => {
  it('renders dashboard overview route and navigation links', async () => {
    const overviewPayload = {
      counts: {
        drug_count: 10,
        target_count: 4,
        trial_count: 20,
        event_count: 3,
        approval_count: 2,
        evidence_count: 15,
        result_count: 5,
        pending_review_count: 1,
      },
      phase_dist: [],
      modality_dist: [],
      top_targets: [],
      event_type_dist: [],
      recent_events: [],
      source_health: [],
    };

    vi.stubGlobal(
      'fetch',
      vi.fn().mockImplementation(async (input: string | URL) => {
        const url = String(input);
        if (url.includes('/api/v1/auth/admin/me')) {
          return { ok: true, json: async () => ({ authenticated: false, username: null, role: null, configured: true }) };
        }
        if (url.includes('/api/v1/dashboard/overview')) {
          return { ok: true, json: async () => overviewPayload };
        }
        return { ok: true, json: async () => ({ status: 'ok', database: 'ok', environment: 'local' }) };
      }),
    );

    renderWithRoute('/');
    expect(screen.getByRole('heading', { name: '全球抗癌药研发态势概览' })).toBeInTheDocument();
    expect(await screen.findByText('核心信源健康度')).toBeInTheDocument();
    vi.unstubAllGlobals();
  });

  it('renders evidence page wired to live endpoints', () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockImplementation(async (input: string | URL) => {
        const url = String(input);
        if (url.includes('/api/v1/auth/admin/me')) {
          return { ok: true, json: async () => ({ authenticated: false, username: null, role: null, configured: true }) };
        }
        if (url.includes('/api/v1/evidence/clinical-results')) {
          return { ok: true, json: async () => ({ items: [] }) };
        }
        if (url.includes('/api/v1/evidence')) {
          return { ok: true, json: async () => ({ total: 0, items: [] }) };
        }
        return { ok: true, json: async () => ({ status: 'ok', database: 'ok', environment: 'local' }) };
      }),
    );

    renderWithRoute('/evidence');
    expect(screen.getByRole('heading', { name: '医学证据研判与结构化终点' })).toBeInTheDocument();
    vi.unstubAllGlobals();
  });

  it('toggles AI 制药 filter and renders AI badges on RadarPage and DrugsPage', async () => {
    const fetchMock = vi.fn().mockImplementation(async (input: string | URL) => {
      const url = String(input);
      if (url.includes('/api/v1/auth/admin/me')) {
        return { ok: true, json: async () => ({ authenticated: false, username: null, role: null, configured: true }) };
      }
      if (url.includes('/api/v1/intelligence/events')) {
        return {
          ok: true,
          json: async () => ({
            total: 1,
            items: [
              {
                id: 11,
                event_type: 'BD_DEAL',
                severity: 'P1',
                title: 'Recursion AI Deal',
                zh_title: 'Recursion 达成 AI 肿瘤合作',
                zh_summary: '测试 AI 制药摘要',
                event_date: '2026-12-01',
                drug_id: 21,
                clinical_trial_id: null,
                evidence_doc_id: null,
                evidence_tier: 'L3',
                source_url: null,
                review_status: 'AUTO',
                is_ai_pharma: true,
                ai_tags: ['ai_pharma', 'ai_bd_deal'],
                updated_at: '2026-12-01T00:00:00Z',
              },
            ],
          }),
        };
      }
      if (url.includes('/api/v1/drugs/21')) {
        return {
          ok: true,
          json: async () => ({
            id: 21,
            canonical_name: 'ISM-AI-001',
            inn_name: null,
            modality: 'SMALL_MOLECULE',
            highest_phase: 'PHASE2',
            chembl_id: null,
            fda_unii: null,
            pubchem_cid: null,
            review_status: 'VERIFIED',
            is_ai_pharma: true,
            ai_tags: ['ai_pharma'],
            updated_at: '2026-12-01T00:00:00Z',
            trial_count: 1,
            description: null,
            extra_meta: null,
            created_at: '2026-12-01T00:00:00Z',
            targets: [],
            aliases: [],
            approvals: [],
            trials: [],
            evidence_docs: [],
          }),
        };
      }
      if (url.includes('/api/v1/drugs')) {
        return {
          ok: true,
          json: async () => ({
            total: 1,
            items: [
              {
                id: 21,
                canonical_name: 'ISM-AI-001',
                inn_name: null,
                modality: 'SMALL_MOLECULE',
                highest_phase: 'PHASE2',
                chembl_id: null,
                fda_unii: null,
                pubchem_cid: null,
                review_status: 'VERIFIED',
                is_ai_pharma: true,
                ai_tags: ['ai_pharma'],
                updated_at: '2026-12-01T00:00:00Z',
                trial_count: 1,
                targets: ['KAT6A'],
              },
            ],
          }),
        };
      }
      return { ok: true, json: async () => ({ status: 'ok', database: 'ok', environment: 'local' }) };
    });
    vi.stubGlobal('fetch', fetchMock);

    renderWithRoute('/radar');
    const radarAiBtn = screen.getByRole('button', { name: 'AI 制药' });
    fireEvent.click(radarAiBtn);
    expect((await screen.findAllByText('Recursion 达成 AI 肿瘤合作')).length).toBeGreaterThan(0);
    expect(screen.getAllByText('AI 制药').length).toBeGreaterThan(1);
    expect(screen.getAllByText('AI BD').length).toBeGreaterThan(0);
    expect(
      fetchMock.mock.calls.some(([callUrl]) =>
        String(callUrl).includes('/api/v1/intelligence/events') &&
        String(callUrl).includes('ai_pharma_only=true'),
      ),
    ).toBe(true);

    renderWithRoute('/drugs');
    const drugsAiBtn = screen.getByRole('button', { name: '仅 AI 制药' });
    fireEvent.click(drugsAiBtn);
    expect((await screen.findAllByText('ISM-AI-001')).length).toBeGreaterThan(0);
    expect(
      fetchMock.mock.calls.some(([callUrl]) =>
        String(callUrl).includes('/api/v1/drugs') &&
        String(callUrl).includes('ai_pharma_only=true'),
      ),
    ).toBe(true);
    vi.unstubAllGlobals();
  });

  it('renders AIDD Frontier workbench, filters by subtopic, and switches tabs', async () => {
    const aiddPayload = {
      total: 2,
      subtopic_counts: [
        { key: 'aidd_molecule_gen', count: 1 },
        { key: 'aidd_protein_design', count: 1 },
      ],
      source_group_counts: [
        { key: 'arxiv', count: 1 },
        { key: 'biorxiv', count: 1 },
      ],
      items: [
        {
          id: 101,
          external_id: 'arxiv:2612.00101',
          source_name: 'arXiv q-bio.BM',
          source_group: 'arxiv',
          feed_code: 'arxiv_qbio_bm',
          title: 'DiffPocket: Structure-Based Ligand Generation',
          zh_title: 'DiffPocket：基于结构的配体分子生成',
          abstract: 'Diffusion model for pocket-conditioned generation.',
          zh_summary: '针对蛋白结合口袋的条件扩散分子生成框架。',
          published_at: '2026-12-06T00:00:00Z',
          url: 'https://arxiv.org/abs/2612.00101',
          evidence_tier: 'L3',
          is_preprint: true,
          aidd_score: 86,
          aidd_subtopics: ['aidd_molecule_gen'],
          ai_tags: ['ai_pharma'],
          has_oncology_context: true,
          authors: 'Zhang Wei',
          doi: null,
        },
        {
          id: 102,
          external_id: 'doi:10.1101/2026.12.01',
          source_name: 'bioRxiv Bioinformatics',
          source_group: 'biorxiv',
          feed_code: 'biorxiv_bioinformatics',
          title: 'De Novo Antibody CDR Loop Optimization',
          zh_title: '从头抗体 CDR 环区结构优化方法',
          abstract: 'Generative antibody design.',
          zh_summary: '用于高亲和力抗体设计的生成式结构建模。',
          published_at: '2026-12-05T00:00:00Z',
          url: 'https://doi.org/10.1101/2026.12.01',
          evidence_tier: 'L3',
          is_preprint: true,
          aidd_score: 74,
          aidd_subtopics: ['aidd_protein_design'],
          ai_tags: ['ai_pharma'],
          has_oncology_context: false,
          authors: 'Li Ming',
          doi: '10.1101/2026.12.01',
        },
      ],
    };

    const fetchMock = vi.fn().mockImplementation(async (input: string | URL) => {
      const url = String(input);
      if (url.includes('/api/v1/intelligence/aidd-papers')) {
        return { ok: true, json: async () => aiddPayload };
      }
      if (url.includes('/api/v1/auth/admin/me')) {
        return { ok: true, json: async () => ({ authenticated: false, username: null, role: null, configured: true }) };
      }
      if (url.includes('/api/v1/intelligence/events')) {
        return { ok: true, json: async () => ({ total: 0, items: [] }) };
      }
      return { ok: true, json: async () => ({ status: 'ok', database: 'ok', environment: 'local' }) };
    });
    vi.stubGlobal('fetch', fetchMock);

    renderWithRoute('/aidd');
    expect(screen.getByRole('heading', { name: 'AIDD 前沿情报工作台' })).toBeInTheDocument();
    expect(
      (await screen.findAllByText('DiffPocket：基于结构的配体分子生成')).length,
    ).toBeGreaterThan(0);
    expect(screen.getByText('从头抗体 CDR 环区结构优化方法')).toBeInTheDocument();

    const moleculePill = screen.getByRole('button', { name: /分子生成/ });
    fireEvent.click(moleculePill);
    expect(
      fetchMock.mock.calls.some(([callUrl]) =>
        String(callUrl).includes('/api/v1/intelligence/aidd-papers') &&
        String(callUrl).includes('subtopic=aidd_molecule_gen'),
      ),
    ).toBe(true);

    const resourcesTab = screen.getByRole('tab', { name: '开源基准与知识库' });
    fireEvent.click(resourcesTab);
    expect(await screen.findByText('awesome-AIDD')).toBeInTheDocument();
    expect(screen.getByText('Open Targets Platform')).toBeInTheDocument();

    vi.unstubAllGlobals();
  });

  it('hides 采集与复核台 from non-admin visitors and gates /admin behind login', async () => {
    let isAuthenticated = false;
    const fetchMock = vi.fn().mockImplementation(async (input: string | URL) => {
      const url = String(input);
      if (url.includes('/api/v1/auth/admin/me')) {
        return {
          ok: true,
          json: async () => ({
            authenticated: isAuthenticated,
            username: isAuthenticated ? 'admin' : null,
            role: isAuthenticated ? 'admin' : null,
            configured: true,
          }),
        };
      }
      if (url.includes('/api/v1/auth/admin/login')) {
        isAuthenticated = true;
        return {
          ok: true,
          json: async () => ({
            authenticated: true,
            username: 'admin',
            role: 'admin',
            configured: true,
          }),
        };
      }
      if (url.includes('/api/v1/admin/overview')) {
        return {
          ok: true,
          json: async () => ({ sources: [], runs: [], pending_drugs: [] }),
        };
      }
      if (url.includes('/api/v1/sources')) {
        return { ok: true, json: async () => ({ total: 0, items: [] }) };
      }
      if (url.includes('/api/v1/admin/security/overview')) {
        return {
          ok: true,
          json: async () => ({
            config: {
              enabled: true,
              rate_limit_window_seconds: 60,
              rate_limit_max_requests: 120,
              sensitive_rate_limit_max_requests: 20,
              burst_window_seconds: 10,
              burst_max_requests: 40,
              violation_window_seconds: 300,
              auto_ban_violation_threshold: 3,
              auto_ban_duration_seconds: 3600,
              max_ban_duration_seconds: 604800,
              max_offset_without_filter: 1000,
              honeypot_enabled: true,
              block_bad_user_agents: true,
              block_missing_user_agent: true,
            },
            active_blacklist_count: 0,
            events_last_24h: 0,
            event_breakdown: [],
            top_offenders: [],
          }),
        };
      }
      if (url.includes('/api/v1/admin/security/blacklist')) {
        return { ok: true, json: async () => ({ total: 0, items: [] }) };
      }
      if (url.includes('/api/v1/admin/security/events')) {
        return { ok: true, json: async () => ({ total: 0, items: [] }) };
      }
      return { ok: true, json: async () => ({ status: 'ok', database: 'ok', environment: 'local' }) };
    });
    vi.stubGlobal('fetch', fetchMock);

    renderWithRoute('/admin');

    // Unauthenticated visitor sees login form, not 采集与复核台 nav link, and never fetches /api/v1/admin/overview
    expect(await screen.findByRole('heading', { name: '管理员登录' })).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: '采集与复核台' })).not.toBeInTheDocument();
    expect(
      fetchMock.mock.calls.some(([callUrl]) => String(callUrl).includes('/api/v1/admin/overview')),
    ).toBe(false);

    fireEvent.change(screen.getByLabelText('管理员密码'), {
      target: { value: 'test-admin-password' },
    });
    fireEvent.click(screen.getByRole('button', { name: '登录采集与复核台' }));

    expect(
      await screen.findByRole('heading', { name: '采集监控与人工复核台' }),
    ).toBeInTheDocument();
    expect(screen.getAllByRole('link', { name: '采集与复核台' }).length).toBeGreaterThan(0);

    vi.unstubAllGlobals();
  });

  it('collapses and expands the desktop AI 情报助手 rail with localStorage persistence', async () => {
    localStorage.removeItem('pharmradar.chat.railOpen');
    vi.stubGlobal(
      'matchMedia',
      vi.fn().mockImplementation((query: string) => ({
        matches: query === '(min-width: 1280px)',
        media: query,
        onchange: null,
        addListener: vi.fn(),
        removeListener: vi.fn(),
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
        dispatchEvent: vi.fn(),
      })),
    );
    vi.stubGlobal(
      'fetch',
      vi.fn().mockImplementation(async (input: string | URL) => {
        const url = String(input);
        if (url.includes('/api/v1/auth/admin/me')) {
          return { ok: true, json: async () => ({ authenticated: false, username: null, role: null, configured: true }) };
        }
        if (url.includes('/api/v1/chat/status')) {
          return { ok: true, json: async () => ({ configured: true, model: 'test-model' }) };
        }
        if (url.includes('/api/v1/dashboard/overview')) {
          return {
            ok: true,
            json: async () => ({
              counts: {
                drug_count: 1,
                target_count: 1,
                trial_count: 1,
                event_count: 0,
                approval_count: 0,
                evidence_count: 0,
                result_count: 0,
                pending_review_count: 0,
              },
              phase_dist: [],
              modality_dist: [],
              top_targets: [],
              event_type_dist: [],
              recent_events: [],
              source_health: [],
            }),
          };
        }
        return { ok: true, json: async () => ({ status: 'ok', database: 'ok', environment: 'local' }) };
      }),
    );

    try {
      renderWithRoute('/');

      const collapseBtn = await screen.findByRole('button', { name: '收起 AI 情报助手' });
      const chatRail = document.querySelector('[data-slot="chat"]');
      expect(chatRail).not.toBeNull();
      expect(chatRail).toHaveClass('xl:flex');
      expect(chatRail).toHaveAttribute('aria-hidden', 'false');

      fireEvent.click(collapseBtn);

      expect(localStorage.getItem('pharmradar.chat.railOpen')).toBe('false');
      expect(chatRail).toHaveClass('hidden');
      expect(chatRail).not.toHaveClass('xl:flex');
      expect(chatRail).toHaveAttribute('aria-hidden', 'true');

      const expandBtn = screen.getByRole('button', { name: '展开 AI 情报助手' });
      fireEvent.click(expandBtn);

      expect(localStorage.getItem('pharmradar.chat.railOpen')).toBe('true');
      expect(chatRail).toHaveClass('xl:flex');
      expect(chatRail).toHaveAttribute('aria-hidden', 'false');
    } finally {
      localStorage.removeItem('pharmradar.chat.railOpen');
      vi.unstubAllGlobals();
    }
  });
});
