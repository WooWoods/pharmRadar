import { afterEach, describe, expect, it, vi } from 'vitest';
import { ApiError, apiGet, apiSend, buildApiUrl, buildQueryUrl } from '../api/client';
import { LOCALE_STORAGE_KEY } from '../i18n/localeContext';
import {
  DashboardOverviewResponseSchema,
  DrugListResponseSchema,
  HealthResponseSchema,
  ManualArticleImportResponseSchema,
} from '../types/api';

describe('API client and Zod schemas', () => {
  afterEach(() => {
    localStorage.removeItem(LOCALE_STORAGE_KEY);
    vi.unstubAllGlobals();
    vi.unstubAllEnvs();
  });

  it('builds relative paths when VITE_API_BASE_URL is empty and prefixes when set', () => {
    vi.stubEnv('VITE_API_BASE_URL', '');
    expect(buildApiUrl('/api/v1/drugs')).toBe('/api/v1/drugs');
    expect(buildQueryUrl('/api/v1/drugs', { q: 'HER2' })).toBe('/api/v1/drugs?q=HER2');

    vi.stubEnv('VITE_API_BASE_URL', 'https://api.example.com/');
    expect(buildApiUrl('/api/v1/drugs')).toBe('https://api.example.com/api/v1/drugs');
    expect(buildQueryUrl('/api/v1/drugs', { q: 'HER2' })).toBe(
      'https://api.example.com/api/v1/drugs?q=HER2',
    );
  });

  it('parses valid DrugListResponse payloads', async () => {
    const payload = {
      total: 1,
      items: [
        {
          id: 10,
          canonical_name: 'DS-8201',
          inn_name: 'Trastuzumab deruxtecan',
          modality: 'ADC',
          highest_phase: 'APPROVED',
          chembl_id: 'CHEMBL4297637',
          fda_unii: '5384H86P12',
          pubchem_cid: null,
          review_status: 'VERIFIED',
          updated_at: '2026-12-04T00:00:00Z',
          trial_count: 12,
          targets: ['ERBB2'],
        },
      ],
    };

    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => payload,
    });
    vi.stubGlobal('fetch', fetchMock);

    const data = await apiGet('/api/v1/drugs', DrugListResponseSchema, { q: 'DS-8201' });
    expect(data.total).toBe(1);
    expect(data.items[0].canonical_name).toBe('DS-8201');
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/v1/drugs?q=DS-8201&_lang=zh',
      expect.objectContaining({
        headers: expect.objectContaining({ Accept: 'application/json', 'Accept-Language': 'zh' }),
      }),
    );
    vi.unstubAllGlobals();
  });

  it('appends _lang=en for /api/v1 requests when locale is en', async () => {
    localStorage.setItem(LOCALE_STORAGE_KEY, 'en');
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({ total: 0, items: [] }),
    });
    vi.stubGlobal('fetch', fetchMock);

    await apiGet('/api/v1/drugs', DrugListResponseSchema, { limit: 20 });
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/v1/drugs?limit=20&_lang=en',
      expect.objectContaining({
        headers: expect.objectContaining({ Accept: 'application/json', 'Accept-Language': 'en' }),
      }),
    );
  });

  it('parses DashboardOverviewResponse and posts JSON payloads via apiSend', async () => {
    const overviewPayload = {
      counts: {
        drug_count: 100,
        target_count: 25,
        trial_count: 300,
        event_count: 42,
        approval_count: 18,
        evidence_count: 95,
        result_count: 30,
        pending_review_count: 3,
      },
      phase_dist: [{ name: 'PHASE3', value: 80 }],
      modality_dist: [{ name: 'ADC', value: 12 }],
      top_targets: [{ name: 'ERBB2', value: 9 }],
      event_type_dist: [{ name: 'APPROVAL', value: 5 }],
      recent_events: [],
      source_health: [],
    };

    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce({ ok: true, json: async () => overviewPayload })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({
          created: true,
          doc_id: 102,
          event_created: true,
          matched_drugs: 1,
          endpoints_inserted: 0,
        }),
      });
    vi.stubGlobal('fetch', fetchMock);

    const overview = await apiGet('/api/v1/dashboard/overview', DashboardOverviewResponseSchema);
    expect(overview.counts.drug_count).toBe(100);

    const imported = await apiSend(
      'POST',
      '/api/v1/admin/import/article',
      { title: 'Test Article', content: 'Test oncology content' },
      ManualArticleImportResponseSchema,
    );
    expect(imported.doc_id).toBe(102);
    vi.unstubAllGlobals();
  });

  it('throws ApiError with structured backend error_code', async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: false,
      status: 404,
      json: async () => ({ error_code: 'DRUG_NOT_FOUND', message: 'Drug not found' }),
    });
    vi.stubGlobal('fetch', fetchMock);

    await expect(apiGet('/api/v1/drugs/999', HealthResponseSchema)).rejects.toMatchObject({
      name: 'ApiError',
      status: 404,
      errorCode: 'DRUG_NOT_FOUND',
      message: 'Drug not found',
    } satisfies Partial<ApiError>);

    vi.unstubAllGlobals();
  });
});
