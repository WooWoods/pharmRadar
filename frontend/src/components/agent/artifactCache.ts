import type { Artifact, ChartSpec } from './types';

export const ARTIFACT_CACHE_KEY = 'pharmradar.agent.artifacts';
/** Newest artifacts kept in the cache; older ones fall out. */
export const MAX_CACHED_ARTIFACTS = 20;

function isArtifact(value: unknown): value is Artifact {
  if (!value || typeof value !== 'object') return false;
  const record = value as Record<string, unknown>;
  if (
    typeof record.id !== 'string' ||
    typeof record.title !== 'string' ||
    typeof record.note !== 'string' ||
    !Array.isArray(record.source_refs)
  ) {
    return false;
  }
  if (record.type === 'table') {
    return Array.isArray(record.columns) && Array.isArray(record.rows);
  }
  if (record.type === 'chart') {
    const chart = record.chart as ChartSpec | undefined;
    return Boolean(chart) && Array.isArray(chart?.series);
  }
  return false;
}

/** Artifacts saved by earlier runs, oldest first. Anything unreadable is skipped. */
export function loadCachedArtifacts(): Artifact[] {
  try {
    const raw = localStorage.getItem(ARTIFACT_CACHE_KEY);
    if (!raw) return [];
    const parsed: unknown = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed.filter(isArtifact).slice(-MAX_CACHED_ARTIFACTS) : [];
  } catch {
    // Storage unavailable or the cache is not valid JSON: start empty.
    return [];
  }
}

/**
 * Save the artifacts, oldest first. When the quota is exceeded the oldest are
 * dropped until the rest fit; if nothing fits, the cache is left empty and the
 * artifacts stay in memory for this page view only.
 */
export function saveCachedArtifacts(artifacts: Artifact[]): void {
  const kept = artifacts.slice(-MAX_CACHED_ARTIFACTS);
  for (let count = kept.length; count > 0; count -= 1) {
    try {
      localStorage.setItem(ARTIFACT_CACHE_KEY, JSON.stringify(kept.slice(kept.length - count)));
      return;
    } catch {
      // Quota exceeded: try again without the oldest artifact.
    }
  }
  try {
    localStorage.removeItem(ARTIFACT_CACHE_KEY);
  } catch {
    // Storage unavailable: nothing to clean up.
  }
}
