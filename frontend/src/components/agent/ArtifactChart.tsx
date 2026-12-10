import { BarChart3, Table2 } from 'lucide-react';
import { useState } from 'react';
import { formatNumber } from './tableFormat';
import type { ChartArtifact, ChartPoint } from './types';

// One series, one hue. The accent is the workbench teal; when the agent
// emphasizes a category the rest step back to a neutral gray. Checked with the
// dataviz palette validator: teal vs gray is separable under protan/tritan
// (ΔE 18.1 / 19.9) and normal vision (ΔE 21.6). The gray sits at 2.56:1 on
// white, so every bar also carries its value as text and a table view exists.
const ACCENT = '#0F766E';
const MUTED = '#94A3B8';

function barColor(point: ChartPoint, anyEmphasized: boolean): string {
  return !anyEmphasized || point.emphasized ? ACCENT : MUTED;
}

function share(point: ChartPoint, max: number): number {
  if (max <= 0) return 0;
  return Math.min(100, Math.max(0, (point.value / max) * 100));
}

/** Value first, then what it is: the reader already knows the category. */
function Tooltip({ point, valueLabel }: { point: ChartPoint; valueLabel: string }) {
  return (
    <span
      role="tooltip"
      className="pointer-events-none absolute bottom-full mb-1 z-10 whitespace-nowrap rounded bg-slate-ink px-2 py-1 text-[11px] leading-[16px] text-panel-white shadow"
    >
      <strong className="font-semibold">{formatNumber(point.value)}</strong> {valueLabel} · {point.name}
    </span>
  );
}

function RankedBars({ artifact }: { artifact: ChartArtifact }) {
  const { series, value_label: valueLabel } = artifact.chart;
  const [active, setActive] = useState<number | null>(null);
  const max = Math.max(...series.map((point) => point.value), 0);
  const anyEmphasized = series.some((point) => point.emphasized);

  return (
    <ul className="flex flex-col">
      {series.map((point, index) => (
        <li
          key={point.name}
          tabIndex={0}
          aria-label={`${point.name}：${valueLabel} ${formatNumber(point.value)}`}
          onPointerEnter={() => setActive(index)}
          onPointerLeave={() => setActive(null)}
          onFocus={() => setActive(index)}
          onBlur={() => setActive(null)}
          className="group flex items-center gap-2 py-1 rounded outline-none focus-visible:ring-1 focus-visible:ring-deep-teal"
        >
          <span
            className="w-36 shrink-0 text-[12px] leading-[16px] text-slate-ink line-clamp-2 break-words"
            title={point.name}
          >
            {point.name}
          </span>
          {/* The left border is the baseline every bar grows from; the right
              padding keeps room for the value at the longest bar's tip. */}
          <span className="flex-1 min-w-0 self-stretch flex items-center gap-1.5 pr-14 border-l border-hairline-border">
            <span
              data-bar
              className="relative h-4 shrink-0 rounded-r-[4px] transition-opacity group-hover:opacity-80"
              style={{ width: `${share(point, max)}%`, backgroundColor: barColor(point, anyEmphasized) }}
            >
              {active === index ? <Tooltip point={point} valueLabel={valueLabel} /> : null}
            </span>
            <span className="text-[12px] leading-[16px] tabular-nums text-slate-ink">
              {formatNumber(point.value)}
            </span>
          </span>
        </li>
      ))}
    </ul>
  );
}

function Columns({ artifact }: { artifact: ChartArtifact }) {
  const { series, value_label: valueLabel } = artifact.chart;
  const [active, setActive] = useState<number | null>(null);
  const max = Math.max(...series.map((point) => point.value), 0);
  const anyEmphasized = series.some((point) => point.emphasized);

  return (
    <ul className="flex items-end">
      {series.map((point, index) => (
        <li
          key={point.name}
          tabIndex={0}
          aria-label={`${point.name}：${valueLabel} ${formatNumber(point.value)}`}
          onPointerEnter={() => setActive(index)}
          onPointerLeave={() => setActive(null)}
          onFocus={() => setActive(index)}
          onBlur={() => setActive(null)}
          className="group flex-1 min-w-0 flex flex-col items-center rounded outline-none focus-visible:ring-1 focus-visible:ring-deep-teal"
        >
          {/* The track holds the column and the cap label; its bottom border is
              the shared baseline. The name sits below it. */}
          <div className="w-full h-40 flex flex-col justify-end border-b border-hairline-border">
            <div
              data-bar
              className="relative mx-auto w-full max-w-[24px] rounded-t-[4px] transition-opacity group-hover:opacity-80"
              style={{ height: `${share(point, max)}%`, backgroundColor: barColor(point, anyEmphasized) }}
            >
              <span className="absolute left-1/2 -translate-x-1/2 bottom-full mb-1 text-[11px] leading-[14px] tabular-nums text-slate-ink">
                {formatNumber(point.value)}
              </span>
              {active === index ? <Tooltip point={point} valueLabel={valueLabel} /> : null}
            </div>
          </div>
          <span
            className="mt-1.5 mb-1 max-w-full truncate text-[11px] leading-[14px] text-slate-muted"
            title={point.name}
          >
            {point.name}
          </span>
        </li>
      ))}
    </ul>
  );
}

function DataTable({ artifact }: { artifact: ChartArtifact }) {
  const { series, category_label: categoryLabel, value_label: valueLabel } = artifact.chart;
  return (
    <div className="overflow-x-auto rounded border border-hairline-border">
      <table className="w-full border-collapse text-[12px] leading-[18px]">
        <thead>
          <tr className="bg-neutral-95">
            <th scope="col" className="px-2.5 py-2 text-left font-medium text-slate-ink border-b border-hairline-border">
              {categoryLabel}
            </th>
            <th scope="col" className="px-2.5 py-2 text-right font-medium text-slate-ink border-b border-hairline-border">
              {valueLabel}
            </th>
          </tr>
        </thead>
        <tbody>
          {series.map((point) => (
            <tr key={point.name} className="border-b border-hairline-border last:border-b-0">
              <td className="px-2.5 py-1.5 text-slate-ink break-words">{point.name}</td>
              <td className="px-2.5 py-1.5 text-right tabular-nums text-slate-ink">
                {formatNumber(point.value)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/**
 * A single-series chart of the agent's aggregated counts: ranked horizontal
 * bars for categories, columns for ordered ones. Every value is labelled, so
 * there is no value axis; hovering or focusing a mark repeats its value and
 * name, and the table view carries the same numbers without hovering.
 */
export function ArtifactChart({ artifact }: { artifact: ChartArtifact }) {
  const [showTable, setShowTable] = useState(false);
  const { kind, series, value_label: valueLabel } = artifact.chart;

  return (
    <section className="flex flex-col gap-2" aria-label={artifact.title}>
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <h3 className="text-[14px] leading-[20px] font-semibold text-slate-ink break-words">
            {artifact.title}
          </h3>
          <p className="text-[12px] leading-[16px] text-slate-muted">
            {series.length} 个类别 · {valueLabel}
          </p>
        </div>
        <button
          type="button"
          onClick={() => setShowTable((prev) => !prev)}
          aria-pressed={showTable}
          className="shrink-0 inline-flex items-center gap-1 px-2 py-1 rounded border border-hairline-border text-[12px] text-slate-muted hover:text-slate-ink hover:bg-neutral-95 transition-colors duration-150 ease-out"
        >
          {showTable ? (
            <>
              <BarChart3 className="w-3 h-3" strokeWidth={1.5} />
              <span>返回图表</span>
            </>
          ) : (
            <>
              <Table2 className="w-3 h-3" strokeWidth={1.5} />
              <span>数据表</span>
            </>
          )}
        </button>
      </div>

      {showTable ? (
        <DataTable artifact={artifact} />
      ) : (
        <div data-chart-kind={kind} className="pt-1">
          {kind === 'bar' ? <Columns artifact={artifact} /> : <RankedBars artifact={artifact} />}
        </div>
      )}

      <p className="text-[12px] leading-[18px] text-slate-muted break-words">{artifact.note}</p>
    </section>
  );
}
