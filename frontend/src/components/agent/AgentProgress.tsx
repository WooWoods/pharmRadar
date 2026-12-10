import { CheckCircle2, CircleDashed, XCircle } from 'lucide-react';
import { useState } from 'react';
import type { AgentRunRecord, AgentStopReason } from './types';

const STOP_REASON_LABELS: Record<AgentStopReason, string> = {
  completed: '已完成',
  max_steps: '达到步数上限，未完成',
  wall_clock: '超过时间上限，未完成',
  max_rework: '工具调用连续失败，未完成',
};

const TOOL_LABELS: Record<string, string> = {
  search_drugs: '检索药物',
  aggregate_drugs: '分组统计',
  get_drug_profile: '读取药物主档',
  render_table: '生成表格',
  search_trials: '检索试验',
  aggregate_trials: '试验分组统计',
  get_target_landscape: '读取靶点格局',
  rank_targets: '靶点排行',
  render_chart: '生成图表',
};

function toolSummary(record: AgentRunRecord): string {
  if (record.tools.length === 0) return '';
  const ok = record.tools.filter((tool) => tool.status === 'ok').length;
  const failed = record.tools.filter((tool) => tool.status === 'error').length;
  const parts = [`${record.tools.length} 次工具调用`];
  if (ok > 0) parts.push(`${ok} 次成功`);
  if (failed > 0) parts.push(`${failed} 次失败`);
  return parts.join(' · ');
}

/**
 * The run's process log: one line per step in the fixed
 * 动作 / 依据 / 结果 / 下一步 format, followed by the tool calls it made.
 * Open while the run is in flight, collapsed once the answer is in.
 */
export function AgentProgress({ record, running }: { record: AgentRunRecord; running: boolean }) {
  const [open, setOpen] = useState(running);

  const summaryParts = [`${record.steps.length} 个阶段`];
  const tools = toolSummary(record);
  if (tools) summaryParts.push(tools);
  if (record.done) summaryParts.push(STOP_REASON_LABELS[record.done.stop_reason]);
  if (record.done) summaryParts.push(`${(record.done.elapsed_ms / 1000).toFixed(1)} 秒`);

  return (
    <details
      open={open}
      onToggle={(event) => setOpen(event.currentTarget.open)}
      className="w-full rounded border border-hairline-border bg-lab-canvas text-[12px] leading-[18px]"
    >
      <summary className="cursor-pointer select-none px-2.5 py-1.5 text-slate-muted hover:text-slate-ink">
        Agent 过程 · {summaryParts.join(' · ')}
      </summary>

      <div className="flex flex-col gap-2 border-t border-hairline-border px-2.5 py-2">
        <ol className="flex flex-col gap-1.5">
          {record.steps.map((step, index) => (
            <li key={`${step.phase}-${index}`} className="flex flex-col gap-0.5">
              <div className="flex flex-wrap items-baseline gap-1.5">
                <span className="shrink-0 rounded bg-light-primary-container px-1.5 py-0.5 font-medium text-light-on-primary-container">
                  {step.phase}
                </span>
                <span className="text-slate-ink">{step.action}</span>
              </div>
              <p className="text-slate-muted break-words">
                依据：{step.basis} ｜ 结果：{step.result} ｜ 下一步：{step.next}
              </p>
            </li>
          ))}
        </ol>

        {record.tools.length > 0 ? (
          <ul className="flex flex-col gap-1 border-t border-hairline-border pt-2">
            {record.tools.map((tool) => (
              <li key={tool.ref} className="flex items-start gap-1.5">
                {tool.status === 'running' ? (
                  <CircleDashed className="mt-0.5 w-3.5 h-3.5 shrink-0 animate-spin text-slate-muted" strokeWidth={1.5} />
                ) : tool.status === 'ok' ? (
                  <CheckCircle2 className="mt-0.5 w-3.5 h-3.5 shrink-0 text-deep-teal" strokeWidth={1.5} />
                ) : (
                  <XCircle className="mt-0.5 w-3.5 h-3.5 shrink-0 text-error-30" strokeWidth={1.5} />
                )}
                <span className="min-w-0 break-words text-slate-ink">
                  <span className="text-slate-muted">{tool.ref} </span>
                  {TOOL_LABELS[tool.name] ?? tool.name}
                  {tool.status === 'running' ? ' · 执行中' : null}
                  {tool.status === 'ok' ? ` · ${tool.rows ?? 0} 行 · ${tool.ms ?? 0} ms` : null}
                  {tool.status === 'error' ? ` · 失败：${tool.error ?? '未知错误'}` : null}
                </span>
              </li>
            ))}
          </ul>
        ) : null}
      </div>
    </details>
  );
}
