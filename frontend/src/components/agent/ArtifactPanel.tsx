import { ChevronLeft, ChevronRight, Maximize2, Minimize2, Table2, X } from 'lucide-react';
import { useEffect, useState } from 'react';
import { ArtifactChart } from './ArtifactChart';
import { ArtifactTable } from './ArtifactTable';
import { MAIN_MIN_WIDTH, PANEL_MIN_WIDTH, clampPanelWidth } from './panelWidth';
import { useAgentWorkspace } from './workspaceContext';
import type { Artifact } from './types';

const SIDEBAR_WIDTH = 208;
const RESIZE_STEP_PX = 16;

/** Width of the chat rail the panel sits beside; mirrors WorkbenchLayout. */
function chatRailWidth(viewport: number, chatRailOpen: boolean): number {
  if (!chatRailOpen) return 0;
  return viewport >= 1536 ? 430 : 390;
}

/** "2 张表 · 1 张图", skipping a kind that is not there. */
function artifactSummary(artifacts: Artifact[]): string {
  const tables = artifacts.filter((artifact) => artifact.type === 'table').length;
  const charts = artifacts.length - tables;
  return [tables > 0 ? `${tables} 张表` : '', charts > 0 ? `${charts} 张图` : '']
    .filter(Boolean)
    .join(' · ');
}

/** How wide the panel may get before the main content is squeezed too far. */
function availableWidth(viewport: number, chatRailOpen: boolean): number {
  return viewport - SIDEBAR_WIDTH - chatRailWidth(viewport, chatRailOpen) - MAIN_MIN_WIDTH;
}

/**
 * Shows the tables an agent run produced, beside the chat.
 *
 * `rail` is the docked panel: it pushes the main content aside and can be
 * dragged wider or expanded to cover the main area. `drawer` is the same panel
 * full-screen, for widths where the chat itself is a drawer.
 */
export function ArtifactPanel({
  variant,
  chatRailOpen = true,
}: {
  variant: 'rail' | 'drawer';
  chatRailOpen?: boolean;
}) {
  const { artifacts, activeId, expanded, width, showArtifact, setExpanded, setWidth, close } =
    useAgentWorkspace();
  const [viewport, setViewport] = useState(() => window.innerWidth);
  // A stored width may be too wide for the current window; never squeeze the
  // main content below its minimum.
  const shownWidth = clampPanelWidth(width, availableWidth(viewport, chatRailOpen));

  useEffect(() => {
    const onResize = () => setViewport(window.innerWidth);
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, []);

  const startResize = (event: React.PointerEvent<HTMLDivElement>) => {
    event.preventDefault();
    const onMove = (move: PointerEvent) => {
      const next =
        window.innerWidth - move.clientX - chatRailWidth(window.innerWidth, chatRailOpen);
      setWidth(clampPanelWidth(next, availableWidth(window.innerWidth, chatRailOpen)));
    };
    const onUp = () => {
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onUp);
    };
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp);
  };

  const resizeByKey = (event: React.KeyboardEvent<HTMLDivElement>) => {
    if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
    event.preventDefault();
    const delta = event.key === 'ArrowLeft' ? RESIZE_STEP_PX : -RESIZE_STEP_PX;
    // Step from what is on screen: the stored width may be clamped for this window.
    setWidth(clampPanelWidth(shownWidth + delta, availableWidth(viewport, chatRailOpen)));
  };

  // One artifact at a time: the panel shows whichever one was picked in the
  // chat (or the newest, when the picked one is gone).
  const activeIndex = artifacts.findIndex((artifact) => artifact.id === activeId);
  const shownIndex = activeIndex === -1 ? artifacts.length - 1 : activeIndex;
  const shown = artifacts[shownIndex];
  const stepTo = (offset: number) => {
    const target = artifacts[shownIndex + offset];
    if (target) showArtifact(target.id);
  };

  let containerClass: string;
  let style: React.CSSProperties | undefined;
  if (variant === 'drawer') {
    containerClass = 'fixed inset-0 z-[60] flex flex-col bg-panel-white';
  } else if (expanded) {
    // Covers the main content, stopping at the sidebar and the chat rail (if open).
    containerClass = chatRailOpen
      ? 'fixed inset-y-0 right-[390px] 2xl:right-[430px] z-30 w-[calc(100vw-598px)] 2xl:w-[calc(100vw-638px)] flex flex-col bg-panel-white border-l border-hairline-border shadow-xl'
      : 'fixed inset-y-0 right-0 z-30 w-[calc(100vw-208px)] flex flex-col bg-panel-white border-l border-hairline-border shadow-xl';
  } else {
    containerClass =
      'shrink-0 self-start sticky top-0 h-screen flex flex-col bg-panel-white border-l border-hairline-border';
    style = { width: shownWidth };
  }

  return (
    <aside aria-label="数据产出" data-slot="agent-artifacts" className={containerClass} style={style}>
      {variant === 'rail' ? (
        <div
          role="separator"
          aria-orientation="vertical"
          aria-label="调整产出面板宽度"
          aria-valuenow={shownWidth}
          aria-valuemin={PANEL_MIN_WIDTH}
          aria-valuemax={Math.max(PANEL_MIN_WIDTH, availableWidth(viewport, chatRailOpen))}
          tabIndex={0}
          onPointerDown={startResize}
          onKeyDown={resizeByKey}
          className="absolute inset-y-0 left-0 z-10 w-1.5 -ml-0.5 cursor-col-resize hover:bg-primary-90 focus-visible:bg-primary-90 outline-none"
        />
      ) : null}

      <div className="h-14 shrink-0 px-4 border-b border-hairline-border flex items-center justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0">
          <div className="w-7 h-7 rounded bg-deep-teal text-on-deep-teal flex items-center justify-center shrink-0">
            <Table2 className="w-4 h-4" strokeWidth={1.5} />
          </div>
          <div className="flex flex-col min-w-0">
            <span className="text-[14px] leading-none font-semibold truncate">数据产出</span>
            <span className="text-[12px] leading-[16px] text-slate-muted truncate">
              {shown
                ? `${shownIndex + 1} / ${artifacts.length} · ${artifactSummary(artifacts)}`
                : 'Agent 生成的表和图会出现在这里'}
            </span>
          </div>
        </div>

        <div className="flex items-center gap-1 shrink-0">
          {artifacts.length > 1 ? (
            <>
              <button
                type="button"
                onClick={() => stepTo(-1)}
                disabled={shownIndex <= 0}
                aria-label="上一个产出"
                className="w-8 h-8 rounded border border-hairline-border flex items-center justify-center text-slate-muted hover:text-slate-ink hover:bg-neutral-95 disabled:opacity-40 disabled:pointer-events-none transition-colors duration-150 ease-out"
              >
                <ChevronLeft className="w-4 h-4" strokeWidth={1.5} />
              </button>
              <button
                type="button"
                onClick={() => stepTo(1)}
                disabled={shownIndex >= artifacts.length - 1}
                aria-label="下一个产出"
                className="w-8 h-8 rounded border border-hairline-border flex items-center justify-center text-slate-muted hover:text-slate-ink hover:bg-neutral-95 disabled:opacity-40 disabled:pointer-events-none transition-colors duration-150 ease-out"
              >
                <ChevronRight className="w-4 h-4" strokeWidth={1.5} />
              </button>
            </>
          ) : null}
          {variant === 'rail' ? (
            <button
              type="button"
              onClick={() => setExpanded(!expanded)}
              aria-label={expanded ? '还原面板宽度' : '展开面板'}
              className="w-8 h-8 rounded border border-hairline-border flex items-center justify-center text-slate-muted hover:text-slate-ink hover:bg-neutral-95 transition-colors duration-150 ease-out"
            >
              {expanded ? (
                <Minimize2 className="w-4 h-4" strokeWidth={1.5} />
              ) : (
                <Maximize2 className="w-4 h-4" strokeWidth={1.5} />
              )}
            </button>
          ) : null}
          <button
            type="button"
            onClick={close}
            aria-label="关闭产出面板"
            className="w-8 h-8 rounded border border-hairline-border flex items-center justify-center text-slate-muted hover:text-slate-ink hover:bg-neutral-95 transition-colors duration-150 ease-out"
          >
            <X className="w-4 h-4" strokeWidth={1.5} />
          </button>
        </div>
      </div>

      <div className="flex-1 min-h-0 overflow-y-auto">
        {artifacts.length === 0 ? (
          <div className="h-full min-h-[240px] flex flex-col items-center justify-center gap-2 px-6 text-center">
            <div className="w-10 h-10 rounded-full bg-light-primary-container text-deep-teal flex items-center justify-center">
              <Table2 className="w-5 h-5" strokeWidth={1.5} />
            </div>
            <p className="text-[13px] text-slate-muted">
              在对话区打开「Agent 制表」，描述你想整理的数据，生成的表和图会出现在这里。
            </p>
          </div>
        ) : (
          <div className="p-4">
            {shown.type === 'chart' ? (
              <ArtifactChart key={shown.id} artifact={shown} />
            ) : (
              <ArtifactTable key={shown.id} artifact={shown} />
            )}
          </div>
        )}
      </div>
    </aside>
  );
}
