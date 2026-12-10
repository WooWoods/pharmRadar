import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  ARTIFACT_CACHE_KEY,
  MAX_CACHED_ARTIFACTS,
  loadCachedArtifacts,
  saveCachedArtifacts,
} from '../components/agent/artifactCache';
import type { Artifact, TableArtifact } from '../components/agent/types';

function table(id: string, rows = 1): TableArtifact {
  return {
    id,
    type: 'table',
    title: `表 ${id}`,
    columns: [{ key: 'name', label: '名称', align: 'left' }],
    rows: Array.from({ length: rows }, (_, index) => ({ name: `Row-${index}` })),
    note: '口径。',
    source_refs: ['t1'],
  };
}

const CHART: Artifact = {
  id: 'c1',
  type: 'chart',
  title: '图',
  chart: {
    kind: 'hbar',
    category_label: '模态',
    value_label: '药物数',
    series: [{ name: 'ADC', value: 45, emphasized: false }],
  },
  note: '口径。',
  source_refs: ['t1'],
};

describe('artifact cache', () => {
  beforeEach(() => {
    localStorage.clear();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('round-trips tables and charts', () => {
    saveCachedArtifacts([table('a'), CHART]);
    expect(loadCachedArtifacts()).toEqual([table('a'), CHART]);
  });

  it('starts empty when nothing was saved or the cache is not valid JSON', () => {
    expect(loadCachedArtifacts()).toEqual([]);
    localStorage.setItem(ARTIFACT_CACHE_KEY, '{not json');
    expect(loadCachedArtifacts()).toEqual([]);
    localStorage.setItem(ARTIFACT_CACHE_KEY, JSON.stringify({ id: 'a' }));
    expect(loadCachedArtifacts()).toEqual([]);
  });

  it('skips entries that are not artifacts', () => {
    localStorage.setItem(
      ARTIFACT_CACHE_KEY,
      JSON.stringify([table('a'), { id: 'b', type: 'table', title: 'x' }, 42, null, CHART]),
    );
    expect(loadCachedArtifacts().map((artifact) => artifact.id)).toEqual(['a', 'c1']);
  });

  it('keeps only the newest artifacts', () => {
    const many = Array.from({ length: MAX_CACHED_ARTIFACTS + 5 }, (_, index) =>
      table(`t${index}`),
    );
    saveCachedArtifacts(many);

    const cached = loadCachedArtifacts();
    expect(cached).toHaveLength(MAX_CACHED_ARTIFACTS);
    expect(cached[0].id).toBe('t5');
    expect(cached.at(-1)?.id).toBe(`t${MAX_CACHED_ARTIFACTS + 4}`);
  });

  it('drops the oldest artifacts until the rest fit the quota', () => {
    const original = Storage.prototype.setItem;
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(function (
      this: Storage,
      key: string,
      value: string,
    ) {
      // Room for two of these tables, not three.
      if (value.length > 2000) throw new DOMException('QuotaExceededError');
      original.call(this, key, value);
    });

    saveCachedArtifacts([table('old', 40), table('mid', 40), table('new', 40)]);

    expect(loadCachedArtifacts().map((artifact) => artifact.id)).toEqual(['mid', 'new']);
  });

  it('leaves the cache empty when not even one artifact fits', () => {
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new DOMException('QuotaExceededError');
    });

    saveCachedArtifacts([table('a', 40)]);

    expect(localStorage.getItem(ARTIFACT_CACHE_KEY)).toBeNull();
    expect(loadCachedArtifacts()).toEqual([]);
  });
});
