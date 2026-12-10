import { useCallback, useEffect, useMemo, useState } from 'react';
import type { ReactNode } from 'react';
import { loadCachedArtifacts, saveCachedArtifacts } from './artifactCache';
import { PANEL_DEFAULT_WIDTH } from './panelWidth';
import { WorkspaceContext } from './workspaceContext';
import type { AgentWorkspace } from './workspaceContext';
import type { Artifact } from './types';

const WIDTH_STORAGE_KEY = 'pharmradar.agent.panelWidth';

function loadWidth(): number {
  try {
    const stored = Number.parseInt(localStorage.getItem(WIDTH_STORAGE_KEY) ?? '', 10);
    return Number.isFinite(stored) ? stored : PANEL_DEFAULT_WIDTH;
  } catch {
    return PANEL_DEFAULT_WIDTH;
  }
}

function saveWidth(width: number): void {
  try {
    localStorage.setItem(WIDTH_STORAGE_KEY, String(width));
  } catch {
    // Storage unavailable: the width simply is not remembered.
  }
}

/**
 * Holds the artifacts an agent run produced and the state of the panel that
 * shows them. Lives above the chat so the panel and the chat can both reach it.
 *
 * Artifacts are cached in localStorage, so a card in the restored conversation
 * still opens its table or chart after a reload.
 */
export function AgentWorkspaceProvider({ children }: { children: ReactNode }) {
  const [artifacts, setArtifacts] = useState<Artifact[]>(loadCachedArtifacts);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [width, setWidthState] = useState<number>(loadWidth);

  useEffect(() => {
    saveCachedArtifacts(artifacts);
  }, [artifacts]);

  const addArtifact = useCallback((artifact: Artifact) => {
    setArtifacts((prev) => {
      const index = prev.findIndex((item) => item.id === artifact.id);
      if (index === -1) return [...prev, artifact];
      const next = [...prev];
      next[index] = artifact;
      return next;
    });
    setActiveId(artifact.id);
    // Opening on arrival only works where the panel sits beside the chat; on
    // narrow screens the chat card opens the drawer instead.
    const docked = typeof window.matchMedia === 'function' && window.matchMedia('(min-width: 1280px)').matches;
    setOpen((prev) => prev || docked);
  }, []);

  const showArtifact = useCallback((id: string) => {
    setActiveId(id);
    setOpen(true);
  }, []);

  const close = useCallback(() => {
    setOpen(false);
    setExpanded(false);
  }, []);

  const setWidth = useCallback((next: number) => {
    setWidthState(next);
    saveWidth(next);
  }, []);

  const clear = useCallback(() => {
    setArtifacts([]);
    setActiveId(null);
    setOpen(false);
    setExpanded(false);
  }, []);

  const value = useMemo<AgentWorkspace>(
    () => ({
      artifacts,
      activeId,
      open,
      expanded,
      width,
      addArtifact,
      showArtifact,
      close,
      setExpanded,
      setWidth,
      clear,
    }),
    [artifacts, activeId, open, expanded, width, addArtifact, showArtifact, close, setWidth, clear],
  );

  return <WorkspaceContext.Provider value={value}>{children}</WorkspaceContext.Provider>;
}
