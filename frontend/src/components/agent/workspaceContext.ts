import { createContext, useContext } from 'react';
import { PANEL_DEFAULT_WIDTH } from './panelWidth';
import type { Artifact } from './types';

export interface AgentWorkspace {
  artifacts: Artifact[];
  /** Artifact the panel should scroll to; null when nothing was picked yet. */
  activeId: string | null;
  open: boolean;
  expanded: boolean;
  width: number;
  addArtifact: (artifact: Artifact) => void;
  showArtifact: (id: string) => void;
  close: () => void;
  setExpanded: (expanded: boolean) => void;
  setWidth: (width: number) => void;
  clear: () => void;
}

const NOOP = (): void => {};

/** Used when the panel is not mounted, e.g. a standalone ChatPanel in tests. */
export const INERT_WORKSPACE: AgentWorkspace = {
  artifacts: [],
  activeId: null,
  open: false,
  expanded: false,
  width: PANEL_DEFAULT_WIDTH,
  addArtifact: NOOP,
  showArtifact: NOOP,
  close: NOOP,
  setExpanded: NOOP,
  setWidth: NOOP,
  clear: NOOP,
};

export const WorkspaceContext = createContext<AgentWorkspace>(INERT_WORKSPACE);

export function useAgentWorkspace(): AgentWorkspace {
  return useContext(WorkspaceContext);
}
