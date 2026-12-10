import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { ArtifactTable } from '../components/agent/ArtifactTable';
import { toCsv } from '../components/agent/tableFormat';
import type { TableArtifact } from '../components/agent/types';

function artifact(overrides: Partial<TableArtifact> = {}): TableArtifact {
  return {
    id: 'art_1',
    type: 'table',
    title: '药物清单',
    columns: [
      { key: 'canonical_name', label: '药物', align: 'left' },
      { key: 'trial_count', label: '试验数', align: 'right' },
      { key: 'is_ai_pharma', label: 'AI 药企', align: 'left' },
      { key: 'targets', label: '靶点', align: 'left' },
      { key: 'highest_phase', label: '最高阶段', align: 'left' },
    ],
    rows: [
      {
        canonical_name: 'Pembrolizumab',
        trial_count: 525,
        is_ai_pharma: false,
        targets: ['PDCD1'],
        highest_phase: 'APPROVED',
      },
      {
        canonical_name: 'XYZ-001',
        trial_count: 12,
        is_ai_pharma: true,
        targets: [],
        highest_phase: null,
      },
    ],
    note: '检索条件：无；匹配 2 条。',
    source_refs: ['t1'],
    ...overrides,
  };
}

describe('ArtifactTable', () => {
  it('renders the title, row count, cells and note', () => {
    render(<ArtifactTable artifact={artifact()} />);

    expect(screen.getByRole('heading', { name: '药物清单' })).toBeInTheDocument();
    expect(screen.getByText('2 行 · 5 列')).toBeInTheDocument();
    expect(screen.getByText('Pembrolizumab')).toBeInTheDocument();
    expect(screen.getByText('525')).toBeInTheDocument();
    expect(screen.getByText('检索条件：无；匹配 2 条。')).toBeInTheDocument();
  });

  it('formats booleans, empty arrays and missing values', () => {
    render(<ArtifactTable artifact={artifact()} />);

    const rows = screen.getAllByRole('row');
    const first = within(rows[1]).getAllByRole('cell').map((cell) => cell.textContent);
    const second = within(rows[2]).getAllByRole('cell').map((cell) => cell.textContent);

    expect(first).toEqual(['Pembrolizumab', '525', '否', 'PDCD1', 'APPROVED']);
    expect(second).toEqual(['XYZ-001', '12', '是', '—', '—']);
  });

  it('sorts numerically and keeps empty cells last in both directions', () => {
    render(<ArtifactTable artifact={artifact()} />);
    const header = screen.getByRole('button', { name: '试验数' });
    const names = () =>
      screen
        .getAllByRole('row')
        .slice(1)
        .map((row) => within(row).getAllByRole('cell')[0].textContent);

    expect(names()).toEqual(['Pembrolizumab', 'XYZ-001']);

    fireEvent.click(header);
    expect(names()).toEqual(['XYZ-001', 'Pembrolizumab']);
    expect(screen.getByRole('columnheader', { name: '试验数' })).toHaveAttribute(
      'aria-sort',
      'ascending',
    );

    fireEvent.click(header);
    expect(names()).toEqual(['Pembrolizumab', 'XYZ-001']);
    expect(screen.getByRole('columnheader', { name: '试验数' })).toHaveAttribute(
      'aria-sort',
      'descending',
    );

    fireEvent.click(header);
    expect(names()).toEqual(['Pembrolizumab', 'XYZ-001']);
    expect(screen.getByRole('columnheader', { name: '试验数' })).toHaveAttribute('aria-sort', 'none');
  });

  it('paginates long tables', () => {
    const rows = Array.from({ length: 120 }, (_, index) => ({
      canonical_name: `Drug-${index}`,
      trial_count: index,
      is_ai_pharma: false,
      targets: [],
      highest_phase: 'PHASE1',
    }));
    render(<ArtifactTable artifact={artifact({ rows })} />);

    expect(screen.getByText('Drug-0')).toBeInTheDocument();
    expect(screen.queryByText('Drug-60')).not.toBeInTheDocument();
    expect(screen.getByText('第 1 / 3 页')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: '下一页' }));

    expect(screen.getByText('Drug-50')).toBeInTheDocument();
    expect(screen.queryByText('Drug-0')).not.toBeInTheDocument();
  });
});

describe('toCsv', () => {
  it('writes a BOM, the column labels and raw values', () => {
    const csv = toCsv(artifact());
    const lines = csv.split('\r\n');

    expect(csv.startsWith('\uFEFF')).toBe(true);
    expect(lines[0]).toBe('\uFEFF药物,试验数,AI 药企,靶点,最高阶段');
    expect(lines[1]).toBe('Pembrolizumab,525,否,PDCD1,APPROVED');
    expect(lines[2]).toBe('XYZ-001,12,是,,');
  });

  it('quotes values that contain commas or quotes', () => {
    const csv = toCsv(
      artifact({
        columns: [{ key: 'canonical_name', label: '药物,名称', align: 'left' }],
        rows: [{ canonical_name: 'A "B", C' }],
      }),
    );

    expect(csv.split('\r\n')[0]).toBe('\uFEFF"药物,名称"');
    expect(csv.split('\r\n')[1]).toBe('"A ""B"", C"');
  });
});
