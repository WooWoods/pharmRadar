import type { ArtifactCell, TableArtifact } from './types';

export function formatCell(value: ArtifactCell | undefined): string {
  if (value === null || value === undefined) return '—';
  if (typeof value === 'boolean') return value ? '是' : '否';
  if (typeof value === 'number') return value.toLocaleString('zh-CN');
  if (Array.isArray(value)) return value.length > 0 ? value.join('、') : '—';
  return value || '—';
}

export function formatNumber(value: number): string {
  return value.toLocaleString('zh-CN');
}

/** Cells sort by their own type; empty cells always go last. */
export function compareCells(a: ArtifactCell | undefined, b: ArtifactCell | undefined): number {
  const aEmpty = a === null || a === undefined;
  const bEmpty = b === null || b === undefined;
  if (aEmpty && bEmpty) return 0;
  if (aEmpty) return 1;
  if (bEmpty) return -1;
  if (typeof a === 'number' && typeof b === 'number') return a - b;
  if (typeof a === 'boolean' && typeof b === 'boolean') return Number(a) - Number(b);
  return formatCell(a).localeCompare(formatCell(b), 'zh-CN');
}

function rawCell(value: ArtifactCell | undefined): string {
  if (value === null || value === undefined) return '';
  if (typeof value === 'boolean') return value ? '是' : '否';
  if (Array.isArray(value)) return value.join(';');
  return String(value);
}

function escapeCsv(value: string): string {
  return /[",\r\n]/.test(value) ? `"${value.replace(/"/g, '""')}"` : value;
}

/** UTF-8 with a BOM, so Excel opens the Chinese headers without mojibake. */
export function toCsv(artifact: TableArtifact): string {
  const header = artifact.columns.map((column) => escapeCsv(column.label)).join(',');
  const lines = artifact.rows.map((row) =>
    artifact.columns.map((column) => escapeCsv(rawCell(row[column.key]))).join(','),
  );
  return `\uFEFF${[header, ...lines].join('\r\n')}`;
}
