import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { AppRoutes } from '../App';

describe('Bilingual locale switching and display_* rendering', () => {
  afterEach(() => {
    localStorage.removeItem('pharmradar.locale');
    vi.unstubAllGlobals();
  });

  it('switches UI and API Accept-Language between zh and en and renders display_* fields', async () => {
    localStorage.setItem('pharmradar.locale', 'zh');
    const fetchMock = vi.fn().mockImplementation(async (input: string | URL, init?: RequestInit) => {
      const url = String(input);
      const headers = (init?.headers ?? {}) as Record<string, string>;
      const lang = headers['Accept-Language'] ?? 'zh';

      if (url.includes('/api/v1/auth/admin/me')) {
        return { ok: true, json: async () => ({ authenticated: false, username: null, role: null, configured: true }) };
      }
      if (url.includes('/api/v1/drugs')) {
        return {
          ok: true,
          json: async () => ({
            total: 1,
            items: [
              {
                id: 47,
                canonical_name: 'Pembrolizumab',
                inn_name: 'pembrolizumab',
                zh_name: '帕博利珠单抗',
                display_name: lang === 'en' ? 'Pembrolizumab' : '帕博利珠单抗',
                modality: 'MONOCLONAL_ANTIBODY',
                highest_phase: 'APPROVED',
                chembl_id: null,
                fda_unii: null,
                pubchem_cid: null,
                review_status: 'VERIFIED',
                is_ai_pharma: false,
                ai_tags: [],
                updated_at: '2026-12-10T00:00:00Z',
                trial_count: 545,
                targets: ['PDCD1'],
              },
            ],
          }),
        };
      }
      if (url.includes('/api/v1/drugs/47')) {
        return {
          ok: true,
          json: async () => ({
            id: 47,
            canonical_name: 'Pembrolizumab',
            inn_name: 'pembrolizumab',
            zh_name: '帕博利珠单抗',
            display_name: lang === 'en' ? 'Pembrolizumab' : '帕博利珠单抗',
            modality: 'MONOCLONAL_ANTIBODY',
            highest_phase: 'APPROVED',
            chembl_id: null,
            fda_unii: null,
            pubchem_cid: null,
            review_status: 'VERIFIED',
            is_ai_pharma: false,
            ai_tags: [],
            updated_at: '2026-12-10T00:00:00Z',
            trial_count: 545,
            targets: [],
            aliases: [],
            approvals: [],
            trials: [],
            evidence_docs: [],
          }),
        };
      }
      return { ok: true, json: async () => ({ status: 'ok', database: 'ok', environment: 'local' }) };
    });
    vi.stubGlobal('fetch', fetchMock);

    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={['/drugs']}>
          <AppRoutes />
        </MemoryRouter>
      </QueryClientProvider>,
    );

    expect(screen.getByRole('heading', { name: '抗癌药物与管线资料库' })).toBeInTheDocument();
    expect((await screen.findAllByText('帕博利珠单抗')).length).toBeGreaterThan(0);

    const toggleBtn = screen.getByTestId('locale-toggle');
    fireEvent.click(toggleBtn);

    expect(localStorage.getItem('pharmradar.locale')).toBe('en');
    expect(document.documentElement.lang).toBe('en');
    expect(await screen.findByRole('heading', { name: 'Oncology Drug & Pipeline Repository' })).toBeInTheDocument();

    await waitFor(() => {
      const hasEnHeader = fetchMock.mock.calls.some(([callUrl, callInit]) => {
        const h = (callInit?.headers ?? {}) as Record<string, string>;
        return String(callUrl).includes('/api/v1/drugs') && h['Accept-Language'] === 'en';
      });
      expect(hasEnHeader).toBe(true);
    });
  });
});
