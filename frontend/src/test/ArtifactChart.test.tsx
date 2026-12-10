import { fireEvent, render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { ArtifactChart } from '../components/agent/ArtifactChart';
import type { ChartArtifact } from '../components/agent/types';

const ACCENT = 'rgb(15, 118, 110)';
const MUTED = 'rgb(148, 163, 184)';

function artifact(overrides: Partial<ChartArtifact> = {}): ChartArtifact {
  return {
    id: 'art_1',
    type: 'chart',
    title: '按模态汇总',
    chart: {
      kind: 'hbar',
      category_label: '模态',
      value_label: '药物数',
      series: [
        { name: 'SMALL_MOLECULE', value: 4060, emphasized: false },
        { name: 'MONOCLONAL_ANTIBODY', value: 1163, emphasized: false },
        { name: 'CELL_THERAPY', value: 0, emphasized: false },
      ],
    },
    note: '检索条件：无；按模态分组。',
    source_refs: ['t1'],
    ...overrides,
  };
}

function bars(): HTMLElement[] {
  return Array.from(document.querySelectorAll<HTMLElement>('[data-bar]'));
}

describe('ArtifactChart', () => {
  it('renders the title, category count, values and note', () => {
    render(<ArtifactChart artifact={artifact()} />);

    expect(screen.getByRole('heading', { name: '按模态汇总' })).toBeInTheDocument();
    expect(screen.getByText('3 个类别 · 药物数')).toBeInTheDocument();
    expect(screen.getByText('4,060')).toBeInTheDocument();
    expect(screen.getByText('1,163')).toBeInTheDocument();
    expect(screen.getByText('检索条件：无；按模态分组。')).toBeInTheDocument();
    expect(screen.getByRole('listitem', { name: 'SMALL_MOLECULE：药物数 4,060' })).toBeInTheDocument();
  });

  it('scales bars against the largest value', () => {
    render(<ArtifactChart artifact={artifact()} />);

    expect(bars().map((bar) => bar.style.width)).toEqual(['100%', '28.645320197044335%', '0%']);
    expect(bars().every((bar) => bar.style.backgroundColor === ACCENT)).toBe(true);
  });

  it('emphasizes the highlighted category and mutes the rest', () => {
    render(
      <ArtifactChart
        artifact={artifact({
          chart: {
            kind: 'hbar',
            category_label: '模态',
            value_label: '药物数',
            series: [
              { name: 'A', value: 10, emphasized: false },
              { name: 'B', value: 5, emphasized: true },
            ],
          },
        })}
      />,
    );

    expect(bars().map((bar) => bar.style.backgroundColor)).toEqual([MUTED, ACCENT]);
  });

  it('shows a tooltip on hover and on keyboard focus, value first', () => {
    render(<ArtifactChart artifact={artifact()} />);
    const row = screen.getByRole('listitem', { name: 'MONOCLONAL_ANTIBODY：药物数 1,163' });

    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();

    fireEvent.pointerEnter(row);
    const tooltip = screen.getByRole('tooltip');
    expect(tooltip).toHaveTextContent('1,163 药物数 · MONOCLONAL_ANTIBODY');
    expect(tooltip.firstElementChild?.tagName).toBe('STRONG');
    expect(tooltip.firstElementChild).toHaveTextContent('1,163');

    fireEvent.pointerLeave(row);
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();

    fireEvent.focus(row);
    expect(screen.getByRole('tooltip')).toBeInTheDocument();
    fireEvent.blur(row);
    expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();
  });

  it('switches to a table view with the same numbers', () => {
    render(<ArtifactChart artifact={artifact()} />);

    fireEvent.click(screen.getByRole('button', { name: '数据表' }));

    const table = screen.getByRole('table');
    expect(within(table).getByRole('columnheader', { name: '模态' })).toBeInTheDocument();
    expect(within(table).getByRole('columnheader', { name: '药物数' })).toBeInTheDocument();
    const rows = within(table).getAllByRole('row');
    expect(rows).toHaveLength(4);
    expect(within(rows[1]).getAllByRole('cell').map((cell) => cell.textContent)).toEqual([
      'SMALL_MOLECULE',
      '4,060',
    ]);
    expect(document.querySelector('[data-bar]')).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: '返回图表' }));
    expect(screen.queryByRole('table')).not.toBeInTheDocument();
    expect(bars()).toHaveLength(3);
  });

  it('draws columns for the bar kind', () => {
    render(
      <ArtifactChart
        artifact={artifact({
          title: '每年试验数',
          chart: {
            kind: 'bar',
            category_label: '开始年份',
            value_label: '试验数',
            series: [
              { name: '2025', value: 438, emphasized: false },
              { name: '2026', value: 219, emphasized: false },
            ],
          },
        })}
      />,
    );

    expect(document.querySelector('[data-chart-kind="bar"]')).toBeInTheDocument();
    expect(bars().map((bar) => bar.style.height)).toEqual(['100%', '50%']);
    expect(screen.getByRole('listitem', { name: '2025：试验数 438' })).toBeInTheDocument();
    expect(screen.getByText('2026')).toBeInTheDocument();
  });
});
