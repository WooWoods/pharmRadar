import { ArrowDown, ArrowUp, ArrowUpDown, ChevronLeft, ChevronRight, Download } from 'lucide-react';
import { useMemo, useState } from 'react';
import { compareCells, formatCell, toCsv } from './tableFormat';
import type { TableArtifact } from './types';

const PAGE_SIZE = 50;

type SortDirection = 'asc' | 'desc';

interface SortState {
  key: string;
  direction: SortDirection;
}


function safeFileName(title: string): string {
  const cleaned = title.replace(/[/\\:*?"<>|]/g, '_').trim();
  return `${cleaned || 'pharmradar-table'}.csv`;
}

function downloadCsv(artifact: TableArtifact): void {
  const blob = new Blob([toCsv(artifact)], { type: 'text/csv;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = safeFileName(artifact.title);
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

function SortIcon({ state }: { state: SortState | null }) {
  if (!state) return <ArrowUpDown className="w-3 h-3 opacity-40" strokeWidth={1.5} />;
  return state.direction === 'asc' ? (
    <ArrowUp className="w-3 h-3 text-deep-teal" strokeWidth={2} />
  ) : (
    <ArrowDown className="w-3 h-3 text-deep-teal" strokeWidth={2} />
  );
}

export function ArtifactTable({ artifact }: { artifact: TableArtifact }) {
  const [sort, setSort] = useState<SortState | null>(null);
  const [page, setPage] = useState(0);

  const sorted = useMemo(() => {
    if (!sort) return artifact.rows;
    const factor = sort.direction === 'asc' ? 1 : -1;
    return [...artifact.rows].sort((a, b) => compareCells(a[sort.key], b[sort.key]) * factor);
  }, [artifact.rows, sort]);

  const pageCount = Math.max(1, Math.ceil(sorted.length / PAGE_SIZE));
  const safePage = Math.min(page, pageCount - 1);
  const visible = sorted.slice(safePage * PAGE_SIZE, safePage * PAGE_SIZE + PAGE_SIZE);

  const toggleSort = (key: string) => {
    setPage(0);
    setSort((prev) => {
      if (!prev || prev.key !== key) return { key, direction: 'asc' };
      if (prev.direction === 'asc') return { key, direction: 'desc' };
      return null;
    });
  };

  return (
    <section className="flex flex-col gap-2" aria-label={artifact.title}>
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <h3 className="text-[14px] leading-[20px] font-semibold text-slate-ink break-words">
            {artifact.title}
          </h3>
          <p className="text-[12px] leading-[16px] text-slate-muted">
            {artifact.rows.length} 行 · {artifact.columns.length} 列
          </p>
        </div>
        <button
          type="button"
          onClick={() => downloadCsv(artifact)}
          className="shrink-0 inline-flex items-center gap-1 px-2 py-1 rounded border border-hairline-border text-[12px] text-slate-muted hover:text-slate-ink hover:bg-neutral-95 transition-colors duration-150 ease-out"
        >
          <Download className="w-3 h-3" strokeWidth={1.5} />
          <span>导出 CSV</span>
        </button>
      </div>

      <div className="overflow-x-auto rounded border border-hairline-border bg-panel-white">
        <table className="w-full border-collapse text-[12px] leading-[18px]">
          <thead>
            <tr className="bg-neutral-95">
              {artifact.columns.map((column) => {
                const state = sort?.key === column.key ? sort : null;
                return (
                  <th
                    key={column.key}
                    scope="col"
                    aria-sort={state ? (state.direction === 'asc' ? 'ascending' : 'descending') : 'none'}
                    className={`px-2.5 py-2 font-medium text-slate-ink whitespace-nowrap border-b border-hairline-border ${
                      column.align === 'right' ? 'text-right' : 'text-left'
                    }`}
                  >
                    <button
                      type="button"
                      onClick={() => toggleSort(column.key)}
                      className={`inline-flex items-center gap-1 hover:text-deep-teal transition-colors duration-150 ease-out ${
                        column.align === 'right' ? 'flex-row-reverse' : ''
                      }`}
                    >
                      <span>{column.label}</span>
                      <SortIcon state={state} />
                    </button>
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {visible.map((row, index) => (
              <tr
                key={`${safePage}-${index}`}
                className="border-b border-hairline-border last:border-b-0 hover:bg-lab-canvas"
              >
                {artifact.columns.map((column) => (
                  <td
                    key={column.key}
                    className={`px-2.5 py-1.5 align-top text-slate-ink ${
                      column.align === 'right' ? 'text-right tabular-nums' : 'text-left'
                    }`}
                  >
                    {formatCell(row[column.key])}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {pageCount > 1 ? (
        <div className="flex items-center justify-between text-[12px] text-slate-muted">
          <span>
            第 {safePage + 1} / {pageCount} 页
          </span>
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={() => setPage(safePage - 1)}
              disabled={safePage === 0}
              aria-label="上一页"
              className="w-7 h-7 rounded border border-hairline-border flex items-center justify-center hover:bg-neutral-95 disabled:opacity-40 disabled:pointer-events-none"
            >
              <ChevronLeft className="w-3.5 h-3.5" strokeWidth={1.5} />
            </button>
            <button
              type="button"
              onClick={() => setPage(safePage + 1)}
              disabled={safePage >= pageCount - 1}
              aria-label="下一页"
              className="w-7 h-7 rounded border border-hairline-border flex items-center justify-center hover:bg-neutral-95 disabled:opacity-40 disabled:pointer-events-none"
            >
              <ChevronRight className="w-3.5 h-3.5" strokeWidth={1.5} />
            </button>
          </div>
        </div>
      ) : null}

      <p className="text-[12px] leading-[18px] text-slate-muted break-words">{artifact.note}</p>
    </section>
  );
}
