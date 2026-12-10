import { BarChart3, Table2 } from 'lucide-react';
import { useAgentWorkspace } from './workspaceContext';
import type { AgentArtifactRef } from './types';

/**
 * The chat-side entry to an artifact. Clicking it opens the panel and scrolls
 * to the table; when the table is no longer in the workspace (a reloaded page)
 * the card is shown but cannot be opened.
 */
export function ArtifactCard({ artifact }: { artifact: AgentArtifactRef }) {
  const { artifacts, showArtifact } = useAgentWorkspace();
  const available = artifacts.some((item) => item.id === artifact.id);
  const isChart = artifact.kind === 'chart';
  const detail = isChart ? `${artifact.rows} 个类别` : `${artifact.rows} 行 · ${artifact.columns} 列`;
  const Icon = isChart ? BarChart3 : Table2;

  return (
    <button
      type="button"
      onClick={() => showArtifact(artifact.id)}
      disabled={!available}
      title={available ? '在产出面板中查看' : '这张表已不在当前会话'}
      className="w-full max-w-[320px] flex items-center gap-2.5 px-2.5 py-2 rounded border border-hairline-border bg-lab-canvas text-left hover:border-deep-teal disabled:opacity-60 disabled:hover:border-hairline-border disabled:cursor-default transition-colors duration-150 ease-out"
    >
      <span
        className="w-7 h-7 rounded bg-light-primary-container text-deep-teal flex items-center justify-center shrink-0"
        aria-hidden="true"
      >
        <Icon className="w-4 h-4" strokeWidth={1.5} />
      </span>
      <span className="min-w-0 flex flex-col">
        <span className="text-[13px] leading-[18px] font-medium text-slate-ink truncate">
          {artifact.title}
        </span>
        <span className="text-[12px] leading-[16px] text-slate-muted">
          {available ? `${detail} · 点击查看` : `${detail} · 已不在当前会话`}
        </span>
      </span>
    </button>
  );
}
